"""Member accounts, email challenges, Google identities and public profiles."""

import base64
import hashlib
import hmac
import io
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from PIL import Image, ImageOps
from . import store
from .admin import password_hash

schema = [
    "profiles(owner VARCHAR(64) PRIMARY KEY, nickname VARCHAR(64), avatar TEXT)",
    "identities(owner VARCHAR(64) PRIMARY KEY, email VARCHAR(254) UNIQUE, google_sub VARCHAR(255) UNIQUE)",
    "email_codes(email VARCHAR(254) PRIMARY KEY, salt VARCHAR(32), verifier VARCHAR(128), issued DOUBLE, attempts INTEGER)",
    "posts(job VARCHAR(36) PRIMARY KEY, caption VARCHAR(500), published DOUBLE)",
    "post_likes(job VARCHAR(36), owner VARCHAR(64), PRIMARY KEY(job,owner))",
    "comments(id VARCHAR(36) PRIMARY KEY, job VARCHAR(36), owner VARCHAR(64), body VARCHAR(500), created DOUBLE)",
]


def initialize():
    suffix = (
        " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        if os.getenv("DB_HOST")
        else ""
    )
    with store.db() as c:
        for table in schema:
            c.execute("CREATE TABLE IF NOT EXISTS " + table + suffix)


def mail_mode():
    if os.getenv("SMTP_HOST") and os.getenv("MAIL_FROM"):
        return "smtp"
    if (
        os.getenv("PREVIEW_MAIL") == "1"
        and not os.getenv("DB_HOST")
        and not os.getenv("QUEUE_URL")
        and not os.getenv("PUBLIC_ORIGIN")
    ):
        return "local"
    return "disabled"


def deliver(email, code):
    message = EmailMessage()
    message["To"] = email
    message["From"] = os.getenv("MAIL_FROM", "studio@localhost")
    message["Subject"] = "Folio · Email verification"
    message.set_content(
        f"{code}\n\nYour verification code expires in 10 minutes.\n驗證碼於十分鐘後到期。",
        cte="quoted-printable",
    )
    if mail_mode() == "local":
        mailbox = store.DATA / "preview-mail"
        mailbox.mkdir(mode=0o700, exist_ok=True)
        (mailbox / (secrets.token_hex(12) + ".eml")).write_bytes(message.as_bytes())
        return
    with smtplib.SMTP(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=12
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


class Email(BaseModel):
    email: str = Field(
        max_length=254, pattern=r"^[^\s@<>(),;:]+@[^\s@<>(),;:]+\.[^\s@<>(),;:]+$"
    )


class Registration(Email):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: str = Field(min_length=12, max_length=256)
    code: str = Field(pattern=r"^[0-9]{6}$")


class Google(BaseModel):
    credential: str = Field(min_length=10, max_length=10000)


class Nickname(BaseModel):
    nickname: str = Field(min_length=1, max_length=48)


class Password(BaseModel):
    current: str = Field(default="", max_length=256)
    password: str = Field(min_length=12, max_length=256)


def google_claims(credential):
    from google.auth.exceptions import GoogleAuthError, TransportError
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest

    client = os.getenv("GOOGLE_CLIENT_ID")
    if not client:
        raise HTTPException(503, "google_unavailable")
    try:
        claims = id_token.verify_oauth2_token(credential, GoogleRequest(), client)
    except TransportError:
        raise HTTPException(503, "google_unavailable")
    except (GoogleAuthError, ValueError):
        raise HTTPException(401, "google_invalid")
    if (
        not claims.get("sub")
        or not claims.get("email")
        or claims.get("email_verified") is not True
    ):
        raise HTTPException(401, "google_invalid")
    return claims


def profile(c, owner):
    row = c.execute(
        "SELECT nickname,avatar FROM profiles WHERE owner=?", (owner,)
    ).fetchone()
    return {
        "username": owner,
        "nickname": row["nickname"] if row else owner,
        "avatar": ("/api/avatar/" + owner) if row and row["avatar"] else None,
    }


def ensure_profile(c, owner):
    if not c.execute("SELECT owner FROM profiles WHERE owner=?", (owner,)).fetchone():
        c.execute("INSERT INTO profiles VALUES(?,?,NULL)", (owner, owner))


def routes(user, session):
    router = APIRouter(prefix="/api")

    @router.get("/providers")
    def providers():
        return {"google": os.getenv("GOOGLE_CLIENT_ID"), "email": mail_mode()}

    @router.post("/register/code")
    def send_code(body: Email):
        if mail_mode() == "disabled":
            raise HTTPException(503, "email_unavailable")
        email = body.email.lower()
        code = f"{secrets.randbelow(1000000):06d}"
        salt = secrets.token_hex(16)
        now = time.time()
        with store.db() as c:
            c.execute("DELETE FROM email_codes WHERE issued<?", (now - 600,))
            old = c.execute(
                "SELECT issued FROM email_codes WHERE email=?", (email,)
            ).fetchone()
            total = c.execute("SELECT COUNT(*) AS n FROM email_codes").fetchone()["n"]
            if total >= 100 or (old and old["issued"] > now - 60):
                raise HTTPException(429, "slow_down")
            c.execute(
                "INSERT OR REPLACE INTO email_codes VALUES(?,?,?,?,0)",
                (email, salt, password_hash(code, salt), now),
            )
        try:
            deliver(email, code)
        except (OSError, smtplib.SMTPException):
            with store.db() as c:
                c.execute(
                    "DELETE FROM email_codes WHERE email=? AND salt=?", (email, salt)
                )
            raise HTTPException(503, "email_unavailable")
        return {"ok": True}

    @router.post("/register")
    def register(body: Registration, response: Response):
        email = body.email.lower()
        with store.db() as c:
            challenge = c.execute(
                "SELECT * FROM email_codes WHERE email=?", (email,)
            ).fetchone()
            if (
                not challenge
                or challenge["issued"] < time.time() - 600
                or challenge["attempts"] >= 5
            ):
                raise HTTPException(400, "code_invalid")
            valid = hmac.compare_digest(
                password_hash(body.code, challenge["salt"]), challenge["verifier"]
            )
            if not valid:
                c.execute(
                    "UPDATE email_codes SET attempts=attempts+1 WHERE email=?", (email,)
                )
            else:
                if (
                    c.execute(
                        "SELECT owner FROM identities WHERE email=?", (email,)
                    ).fetchone()
                    or c.execute(
                        "SELECT name FROM users WHERE name=?", (body.username,)
                    ).fetchone()
                ):
                    raise HTTPException(409, "account_exists")
                salt = secrets.token_hex(16)
                c.execute(
                    "INSERT INTO users VALUES(?,?,?)",
                    (body.username, salt, password_hash(body.password, salt)),
                )
                c.execute(
                    "INSERT INTO identities VALUES(?,?,NULL)", (body.username, email)
                )
                c.execute("DELETE FROM email_codes WHERE email=?", (email,))
        if not valid:
            raise HTTPException(400, "code_invalid")
        return session(body.username, response)

    @router.post("/google")
    def google(body: Google, response: Response):
        claims = google_claims(body.credential)
        with store.db() as c:
            row = c.execute(
                "SELECT owner FROM identities WHERE google_sub=?", (claims["sub"],)
            ).fetchone()
            if row:
                owner = row["owner"]
            else:
                email = claims["email"].lower()
                if c.execute(
                    "SELECT owner FROM identities WHERE email=?", (email,)
                ).fetchone():
                    raise HTTPException(409, "link_first")
                owner = "artist_" + secrets.token_hex(8)
                salt = secrets.token_hex(16)
                c.execute("INSERT INTO users VALUES(?,?,?)", (owner, salt, ""))
                c.execute(
                    "INSERT INTO identities VALUES(?,?,?)",
                    (owner, email, claims["sub"]),
                )
                c.execute(
                    "INSERT INTO profiles VALUES(?,?,NULL)",
                    (owner, (claims.get("name") or owner)[:48]),
                )
        return session(owner, response)

    @router.post("/profile/google")
    def link(body: Google, owner=Depends(user)):
        claims = google_claims(body.credential)
        with store.db() as c:
            other = c.execute(
                "SELECT owner FROM identities WHERE google_sub=?", (claims["sub"],)
            ).fetchone()
            if other and other["owner"] != owner:
                raise HTTPException(409, "account_exists")
            row = c.execute(
                "SELECT * FROM identities WHERE owner=?", (owner,)
            ).fetchone()
            if row and row["google_sub"] and row["google_sub"] != claims["sub"]:
                raise HTTPException(409, "account_exists")
            if row:
                c.execute(
                    "UPDATE identities SET google_sub=? WHERE owner=?",
                    (claims["sub"], owner),
                )
            else:
                c.execute(
                    "INSERT INTO identities VALUES(?,NULL,?)", (owner, claims["sub"])
                )
        return {"ok": True}

    @router.get("/profile")
    def get_profile(owner=Depends(user)):
        with store.db() as c:
            result = profile(c, owner)
            identity = c.execute(
                "SELECT google_sub FROM identities WHERE owner=?", (owner,)
            ).fetchone()
            has_password = bool(
                c.execute(
                    "SELECT password FROM users WHERE name=?", (owner,)
                ).fetchone()["password"]
            )
            return {
                **result,
                "hasPassword": has_password,
                "googleLinked": bool(identity and identity["google_sub"]),
            }

    @router.put("/profile")
    def nickname(body: Nickname, owner=Depends(user)):
        value = body.nickname.strip()
        if not value:
            raise HTTPException(422, "invalid_input")
        with store.db() as c:
            ensure_profile(c, owner)
            c.execute("UPDATE profiles SET nickname=? WHERE owner=?", (value, owner))
        return {"ok": True}

    @router.put("/profile/avatar")
    async def upload(request: Request, owner=Depends(user)):
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > 2_000_000:
                raise HTTPException(413, "avatar_size")
            data.extend(part)
        try:
            with Image.open(io.BytesIO(data)) as image:
                if (
                    image.format not in ("PNG", "JPEG", "WEBP")
                    or image.width * image.height > 12_000_000
                ):
                    raise ValueError()
                result = ImageOps.fit(
                    ImageOps.exif_transpose(image).convert("RGB"), (160, 160)
                )
                output = io.BytesIO()
                result.save(output, "WEBP", quality=80)
        except (ValueError, OSError, Image.DecompressionBombError):
            raise HTTPException(422, "avatar_size")
        with store.db() as c:
            ensure_profile(c, owner)
            c.execute(
                "UPDATE profiles SET avatar=? WHERE owner=?",
                (base64.b64encode(output.getvalue()).decode(), owner),
            )
        return {"ok": True}

    @router.get("/avatar/{owner}")
    def avatar(owner: str):
        with store.db() as c:
            row = c.execute(
                "SELECT avatar FROM profiles WHERE owner=?", (owner,)
            ).fetchone()
        if not row or not row["avatar"]:
            raise HTTPException(404)
        return Response(base64.b64decode(row["avatar"]), media_type="image/webp")

    @router.put("/profile/password")
    def password(body: Password, response: Response, owner=Depends(user)):
        with store.db() as c:
            row = c.execute(
                "SELECT salt,password FROM users WHERE name=?", (owner,)
            ).fetchone()
            if row["password"] and not hmac.compare_digest(
                row["password"], password_hash(body.current, row["salt"])
            ):
                raise HTTPException(403, "password_invalid")
            salt = secrets.token_hex(16)
            c.execute(
                "UPDATE users SET salt=?,password=? WHERE name=?",
                (salt, password_hash(body.password, salt), owner),
            )
            c.execute("DELETE FROM sessions WHERE owner=?", (owner,))
        return session(owner, response)

    return router
