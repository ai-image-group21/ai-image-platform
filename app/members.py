"""Password accounts, Google identities and public profiles."""

import base64
import hmac
import io
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from PIL import Image, ImageOps
from . import store, previews
from .admin import password_hash

schema = [
    "profiles(owner VARCHAR(64) PRIMARY KEY, nickname VARCHAR(64), avatar TEXT)",
    "identities(owner VARCHAR(64) PRIMARY KEY, email VARCHAR(254) UNIQUE, google_sub VARCHAR(255) UNIQUE)",
    "follows(creator VARCHAR(64), follower VARCHAR(64), PRIMARY KEY(creator,follower))",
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
        sequence = "BIGINT AUTO_INCREMENT PRIMARY KEY" if suffix else "INTEGER PRIMARY KEY AUTOINCREMENT"
        index = ", INDEX inbox(recipient,id)" if suffix else ""
        c.execute(f"""CREATE TABLE IF NOT EXISTS notifications(
            id {sequence},
            recipient VARCHAR(64) NOT NULL, actor VARCHAR(64) NOT NULL,
            kind VARCHAR(16) NOT NULL, job VARCHAR(36), created DOUBLE NOT NULL,
            seen INTEGER NOT NULL DEFAULT 0{index})""" + suffix)
        if not suffix:
            c.execute("CREATE INDEX IF NOT EXISTS inbox ON notifications(recipient,id)")


class Registration(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    nickname: str = Field(min_length=1, max_length=48)
    password: str = Field(min_length=12, max_length=256)
    confirmPassword: str = Field(max_length=256)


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


def password_access(c, owner, request):
    row = c.execute(
        """SELECT u.salt, u.password, i.google_sub
           FROM users u LEFT JOIN identities i ON i.owner=u.name
           WHERE u.name=?""",
        (owner,),
    ).fetchone()
    if not row:
        raise HTTPException(401, "account_missing")
    method = request.state.login_method
    # A legacy session is unambiguous only for a password-only account.
    password_login = method == "password" or (method is None and not row["google_sub"])
    return row, bool(row["password"]) and password_login


def routes(user, session):
    router = APIRouter(prefix="/api")

    @router.get("/providers")
    def providers():
        return {"google": os.getenv("GOOGLE_CLIENT_ID")}

    @router.post("/register")
    def register(body: Registration, response: Response):
        nickname = body.nickname.strip()
        if not nickname:
            raise HTTPException(422, "nickname_required")
        if body.password != body.confirmPassword:
            raise HTTPException(422, "password_mismatch")

        salt = secrets.token_hex(16)
        hashed = password_hash(body.password, salt)
        with store.db() as c:
            if c.execute("SELECT name FROM users WHERE name=?", (body.username,)).fetchone():
                raise HTTPException(409, "username_taken")
            c.execute("INSERT INTO users VALUES(?,?,?)", (body.username, salt, hashed))
            c.execute("INSERT INTO profiles VALUES(?,?,NULL)", (body.username, nickname))
        return session(body.username, response, method="password")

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
        return session(owner, response, method="google")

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
    def get_profile(request: Request, owner=Depends(user)):
        with store.db() as c:
            result = profile(c, owner)
            account, can_change = password_access(c, owner, request)
            return {
                **result,
                "hasPassword": bool(account["password"]),
                "googleLinked": bool(account["google_sub"]),
                "canChangePassword": can_change,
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
    def avatar(owner: str, request: Request):
        with store.db() as c:
            row = c.execute(
                "SELECT avatar FROM profiles WHERE owner=?", (owner,)
            ).fetchone()
        if not row or not row["avatar"]:
            raise HTTPException(404)
        return previews.cached_image(request, row["avatar"], lambda: base64.b64decode(row["avatar"]))

    @router.put("/profile/password")
    def password(body: Password, request: Request, response: Response, owner=Depends(user)):
        with store.db() as c:
            row, can_change = password_access(c, owner, request)
            if not can_change:
                raise HTTPException(403, "password_unavailable")
            if not hmac.compare_digest(
                row["password"], password_hash(body.current, row["salt"])
            ):
                raise HTTPException(403, "password_invalid")
            salt = secrets.token_hex(16)
            c.execute(
                "UPDATE users SET salt=?,password=? WHERE name=?",
                (salt, password_hash(body.password, salt), owner),
            )
            c.execute("DELETE FROM sessions WHERE owner=?", (owner,))
        return session(owner, response, method="password")

    return router
