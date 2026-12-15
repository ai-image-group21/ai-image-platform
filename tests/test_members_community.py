import io
import json

from PIL import Image
from test_api import login, studio


def test_password_registration_and_profile(studio):
    client, store = studio
    body = dict(
        username="artist",
        nickname="  雲朵  ",
        password="my-first-secret",
        confirmPassword="my-first-secret",
    )
    for invalid in (
        {**body, "confirmPassword": "different-password"},
        {**body, "nickname": "  "},
        {**body, "username": "a b"},
        {**body, "password": "short", "confirmPassword": "short"},
        {key: value for key, value in body.items() if key != "confirmPassword"},
    ):
        assert client.post("/api/register", json=invalid).status_code == 422
    assert client.get("/api/profile").status_code == 401
    assert client.post("/api/register", json=body).status_code == 200
    profile = client.get("/api/profile").json()
    assert profile["nickname"] == "雲朵"
    assert profile["hasPassword"] and not profile["googleLinked"]
    with store.db() as db:
        row = db.execute("SELECT password FROM users WHERE name=?", ("artist",)).fetchone()
        assert row["password"] != body["password"]
    client.post("/api/logout")
    duplicate = client.post("/api/register", json={**body, "nickname": "other"})
    assert duplicate.status_code == 409
    assert client.get("/api/profile").status_code == 401
    credentials = {"username": body["username"], "password": body["password"]}
    assert client.post("/api/login", json=credentials).status_code == 200
    assert client.get("/api/profile").json()["nickname"] == "雲朵"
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
    assert not client.get("/api/profile").json()["canChangePassword"]
    rejected = client.put(
        "/api/profile/password", json={"password": "my-google-password"}
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "password_unavailable"
    assert not client.get("/api/profile").json()["hasPassword"]
    assert (
        client.post(
            "/api/login", json={"username": owner, "password": "my-google-password"}
        ).status_code
        == 401
    )
    claims["sub"] = "different-provider-id"
    assert client.post("/api/google", json=token).status_code == 409
    login(client)
    claims.update(email="alice@example.org", sub="alice-id")
    assert client.post("/api/profile/google", json=token).status_code == 200
    assert client.get("/api/profile").json()["canChangePassword"]
    login(client, "bob")
    assert client.post("/api/profile/google", json=token).status_code == 409
    assert client.post("/api/google", json=token).json()["username"] == "alice"
    profile = client.get("/api/profile").json()
    assert profile["hasPassword"] and profile["googleLinked"]
    assert not profile["canChangePassword"]
    change = {
        "current": "long-password-123", "password": "changed-password-123"
    }
    assert client.put("/api/profile/password", json=change).status_code == 403
    token_value = client.cookies.get("session")
    forged = "password." + token_value.split(".", 1)[1]
    assert client.get("/api/profile", headers={"Cookie": "session=" + forged}).status_code == 401
    login(client, "alice")
    assert client.get("/api/profile").json()["canChangePassword"]
    assert client.put("/api/profile/password", json=change).status_code == 200
    assert client.get("/api/profile").json()["canChangePassword"]
    assert client.post("/api/google", json=token).json()["username"] == "alice"
    assert not client.get("/api/profile").json()["canChangePassword"]


def test_legacy_session_with_linked_google_requires_password_login(studio):
    import time
    from app.main import digest

    client, store = studio
    with store.db() as db:
        db.execute("INSERT INTO sessions VALUES(?,?,?)",
                   (digest("legacy"), "alice", time.time() + 600))
    client.cookies.set("session", "legacy")
    assert client.get("/api/profile").json()["canChangePassword"]
    with store.db() as db:
        db.execute("INSERT INTO identities VALUES(?,NULL,?)", ("alice", "google-id"))
    assert not client.get("/api/profile").json()["canChangePassword"]
    assert client.put("/api/profile/password", json={
        "current": "long-password-123", "password": "changed-password-123"
    }).status_code == 403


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


def test_authorized_preview_revalidation_and_public_profile(studio):
    client, store = studio
    login(client)
    job = client.post("/api/jobs", json={"prompt": "A red sun"},
                      headers={"Idempotency-Key": "cache"}).json()["id"]
    private = "/api/jobs/" + job
    public = "/api/community/posts/" + job
    assert client.get(private + "/status").json() == {"id": job, "status": "queued"}
    assert client.get(private + "/preview").status_code == 409
    with store.db() as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (job,))
    Image.new("RGB", (512, 384), "orange").save(store.DATA / "images" / (job + ".png"))
    result = client.get(private + "/preview")
    assert result.headers["content-type"] == "image/webp"
    assert result.headers["cache-control"] == "private, no-cache"
    headers = {"If-None-Match": result.headers["etag"]}
    hit = client.get(private + "/preview", headers=headers)
    assert hit.status_code == 304 and not hit.content
    assert client.get(public + "/preview", headers=headers).status_code == 404
    assert client.put(public, json={}).status_code == 200
    client.post("/api/logout")
    assert client.get(private + "/preview", headers=headers).status_code == 401
    assert client.get(public + "/preview", headers=headers).status_code == 304
    login(client, "bob")
    assert client.get(private + "/status").status_code == 404
    assert client.get(private + "/preview", headers=headers).status_code == 404
    assert client.get("/api/community/creators/bob").status_code == 404
    assert client.post(public + "/comments", json={"body": "Hello"}).status_code == 200
    def upload(color):
        picture = io.BytesIO()
        Image.new("RGB", (90, 80), color).save(picture, "PNG")
        assert client.put("/api/profile/avatar", content=picture.getvalue()).status_code == 200
    upload("red")
    author = client.get(public + "/comments").json()[0]["author"]
    assert author == client.get("/api/community/creators/bob").json()
    tag = client.get(author["avatar"]).headers["etag"]
    check = {"If-None-Match": tag}
    assert client.get(author["avatar"], headers=check).status_code == 304
    upload("blue")
    assert client.get(author["avatar"], headers=check).status_code == 200
    login(client)
    assert client.delete(public).status_code == 200
    assert client.get(public + "/preview", headers=headers).status_code == 404
    assert client.delete(private).status_code == 200
    assert client.get(private + "/preview", headers=headers).status_code == 404
    assert client.get("/api/jobs?limit=21").status_code == 422
    assert client.get("/api/community/posts?limit=0").status_code == 422
    assert client.get("/api/profile").headers["cache-control"] == "no-store"
