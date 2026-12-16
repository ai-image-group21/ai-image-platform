import time

from test_api import login, studio, submit


base = "/api/community/"
inbox = base + "notifications"
follow = base + "creators/alice/follow"


def publish(c, store, key="first"):
    job = submit(c, key, "Private words").json()["id"]
    with store.db() as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (job,))
    url = base + "posts/" + job
    assert c.get(url).status_code == 404
    assert c.put(url, json={"caption": "My print"}).status_code == 200
    return url


def test_notifications_and_privacy(studio):
    c, store = studio
    assert c.get(inbox).status_code == c.put(follow).status_code == 401
    login(c)
    post = publish(c, store)
    assert c.put(follow).status_code == 422
    assert c.put(post + "/like").status_code == 200
    assert c.post(post + "/comments", json={"body": "Me"}).status_code == 200
    assert c.get(inbox).json()["unread"] == 0
    c.post("/api/logout")
    data = c.get(post).json()
    assert data["style"] == "natural" and data["shape"] == "square" and data["steps"] == 1
    assert "Private words" not in str(data) and "seed" not in data and "payload" not in data
    login(c, "bob")
    for _ in range(2):
        assert c.put(follow).json()["following"]
        assert c.put(post + "/like").status_code == 200
    assert c.get(base + "following").json()[0]["username"] == "alice"
    assert c.get(post).json()["following"]
    assert c.post(post + "/comments", json={"body": "wow"}).status_code == 200
    login(c)
    assert c.get(inbox + "?count_only=true").json() == {"unread": 3}
    comment, like, follower = c.get(inbox).json()["items"]
    assert [comment["kind"], like["kind"], follower["kind"]] == ["comment", "like", "follow"]
    assert comment["actor"]["username"] == "bob"
    assert c.put(f"{inbox}/{like['id']}/read?through=true").status_code == 200
    assert c.get(inbox).json()["unread"] == 1
    second = publish(c, store, "two")
    c.put(second, json={"caption": "Edited"})
    login(c, "bob")
    assert c.put(f"{inbox}/{comment['id']}/read").status_code == 404
    event, = c.get(inbox).json()["items"]
    assert event["kind"] == "publish" and second.endswith(event["job"])
    assert c.put(f"{inbox}/{event['id']}/read").status_code == 200
    assert c.get(inbox).json()["unread"] == 0
    c.delete(post + "/like")
    login(c)
    assert len(c.get(inbox).json()["items"]) == 2
    c.delete(post)
    assert c.get(post).status_code == 404 and c.get(inbox).json()["unread"] == 0
    assert c.delete("/api/jobs/" + event["job"]).status_code == 200
    login(c, "bob")
    assert c.get(inbox).json()["items"] == []
    assert c.delete(follow).json() == {"following": False}
    login(c)
    publish(c, store, "third")
    assert c.get(inbox).json()["items"] == []
    login(c, "bob")
    assert c.get(inbox).json()["items"] == []


def test_feed_cursor_keeps_old_works(studio):
    c, store = studio
    login(c)
    post = publish(c, store)
    from app.activity import record
    with store.db() as db:
        for _ in range(21):
            record(db, "alice", "bob", "comment", post.split("/")[-1])
    data = c.get(inbox).json()
    assert data["more"] and len(data["items"]) == 20
    assert len(c.get(inbox + "?before=" + str(data["items"][-1]["id"])).json()["items"]) == 1
    with store.db() as db:
        db.execute("UPDATE jobs SET created=?", (time.time() - 604801,))
    assert c.get(inbox + "?count_only=true").json() == {"unread": 21}
    assert c.get(post).status_code == 200
    assert c.get(base + "creators/alice").status_code == 200
