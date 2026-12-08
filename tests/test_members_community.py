import io
import json
import re
from email import policy
from email.parser import BytesParser

from PIL import Image
from test_api import login, studio


def test_verified_registration_and_profile(studio, monkeypatch):
    client, store = studio
    monkeypatch.setenv("PREVIEW_MAIL", "1")
    email = "artist@example.org"
    request = {"email": email}
    assert client.post("/api/register/code", json=request).json() == {"ok": True}
    assert client.post("/api/register/code", json=request).status_code == 429
    message = BytesParser(policy=policy.default).parsebytes(
        next((store.DATA / "preview-mail").glob("*.eml")).read_bytes()
    )
    assert message["To"] == email
    code = re.match(r"\d{6}", message.get_body().get_content())[0]
    body = dict(email=email, username="artist", password="my-first-secret", code=code)
    assert (
        client.post(
            "/api/register",
            json={**body, "code": str((int(code) + 1) % 1000000).zfill(6)},
        ).status_code
        == 400
    )
    assert client.post("/api/register", json=body).status_code == 200
    assert client.post("/api/register", json=body).status_code == 400
    assert client.put("/api/profile", json={"nickname": "畫家"}).status_code == 200
    picture = io.BytesIO()
    Image.new("RGB", (200, 100), "red").save(picture, "PNG")
    assert (
        client.put("/api/profile/avatar", content=picture.getvalue()).status_code == 200
    )
    profile = client.get("/api/profile").json()
    assert profile["nickname"] == "畫家"
    with Image.open(io.BytesIO(client.get(profile["avatar"]).content)) as updated:
        assert updated.size == (160, 160)
    session = client.cookies.get("session")
    assert (
        client.put(
            "/api/profile/password",
            json={"current": "wrong", "password": "my-second-secret"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/profile/password",
            json={"current": body["password"], "password": "my-second-secret"},
        ).status_code
        == 200
    )
    assert client.cookies.get("session") != session
    assert (
        client.get("/api/profile", headers={"Cookie": "session=" + session}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/login", json={"username": "artist", "password": body["password"]}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/login", json={"username": "artist", "password": "my-second-secret"}
        ).status_code
        == 200
    )


def test_google_account_link_and_password(studio, monkeypatch):
    from app import members

    client, _ = studio
    claims = {
        "sub": "provider-id",
        "email": "artist@example.org",
        "email_verified": True,
        "name": "Artist",
    }
    monkeypatch.setattr(members, "google_claims", lambda _: claims)
    token = {"credential": "test-credential"}
    owner = client.post("/api/google", json=token).json()["username"]
    assert not client.get("/api/profile").json()["hasPassword"]
    assert (
        client.put(
            "/api/profile/password", json={"password": "my-google-password"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/login", json={"username": owner, "password": "my-google-password"}
        ).status_code
        == 200
    )
    claims["sub"] = "different-provider-id"
    assert client.post("/api/google", json=token).status_code == 409
    login(client)
    claims.update(email="alice@example.org", sub="alice-id")
    assert client.post("/api/profile/google", json=token).status_code == 200
    login(client, "bob")
    assert client.post("/api/profile/google", json=token).status_code == 409
    assert client.post("/api/google", json=token).json()["username"] == "alice"


def test_publish_interact_and_withdraw(studio):
    client, store = studio
    login(client)
    response = client.post(
        "/api/jobs",
        json={
            "prompt": "A red sun",
            "seed": 7,
            "shape": "portrait",
            "style": "woodcut",
            "steps": 2,
        },
        headers={"Idempotency-Key": "red-sun"},
    )
    job = response.json()["id"]
    assert json.loads(response.json()["payload"])[2] == {
        "shape": "portrait",
        "style": "woodcut",
        "steps": 2,
    }
    base = "/api/community/posts"
    post = base + "/" + job
    assert client.put(post, json={"caption": "Print"}).status_code == 404
    with store.db() as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (job,))
    (store.DATA / "images" / f"{job}.png").write_bytes(b"test-fixture")
    assert client.get(base).json() == []
    assert client.get(post + "/image").status_code == 404
    assert client.put(post, json={"caption": "Print"}).status_code == 200
    assert client.get("/api/jobs").json()[0]["published"]
    client.post("/api/logout")
    assert client.get(post + "/image").content == b"test-fixture"
    assert client.put(post + "/like").status_code == 401
    assert client.get(base + "?creator=alice").json()[0]["caption"] == "Print"
    assert client.get(base + "?creator=bob").json() == []
    login(client, "bob")
    assert client.delete(post).status_code == 403
    for _ in range(2):
        assert client.put(post + "/like").status_code == 200
    assert client.get(base).json()[0]["likes"] == 1
    assert client.delete(post + "/like").status_code == 200
    assert client.get(base).json()[0]["likes"] == 0
    assert (
        client.post(post + "/comments", json={"body": "Beautiful print"}).status_code
        == 200
    )
    assert client.get(post + "/comments").json()[0]["author"]["username"] == "bob"
    login(client)
    assert client.delete(post).status_code == 200
    assert client.get(post + "/image").status_code == 404
    assert client.get(post + "/comments").status_code == 404
    assert client.get(base).json() == []
    assert client.get("/api/jobs/" + job + "/image").status_code == 200


def test_google_verification_checks_audience_and_verified_email(studio, monkeypatch):
    from google.oauth2 import id_token

    client, _ = studio
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "expected-client")
    claims = dict(sub="a-stable-id", email="artist@example.org", email_verified=False)

    def verify(token, request, audience):
        assert audience == "expected-client"
        return claims

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    token = {"credential": "test-credential"}
    assert client.post("/api/google", json=token).status_code == 401
    claims["email_verified"] = True
    assert client.post("/api/google", json=token).status_code == 200
