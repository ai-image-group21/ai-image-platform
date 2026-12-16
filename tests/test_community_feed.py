import base64
import json
import time

from test_api import login, studio, submit


def seed_post(client, store, key, published):
    job = submit(client, key).json()["id"]
    with store.db() as c:
        c.execute("UPDATE jobs SET status='succeeded',created=? WHERE id=?", (published-10, job))
    assert client.put("/api/community/posts/"+job, json={"caption":key}).status_code == 200
    with store.db() as c:
        c.execute("UPDATE posts SET published=? WHERE job=?", (published,job))
        c.execute("UPDATE feed_rank SET published=? WHERE job=?", (published,job))
    return job


def test_feed_order_cursor_and_private_liked_scope(studio):
    client, store = studio
    p = "/api/community/posts"
    assert client.get(p, params={"scope":"liked"}).status_code == 401
    login(client)
    now = time.time()
    old, middle, tie, new = [
        seed_post(client,store,key,now+off)
        for key,off in [("old",-8*86400),("middle",-300),("tie",-300),("new",-200)]
    ]
    assert client.put(f"{p}/{old}/like").json()["likes"] == 1
    assert client.put(f"{p}/{old}/like").json()["likes"] == 1
    assert client.put(f"{p}/{tie}/like").json()["likes"] == 1
    login(client,"bob")
    assert client.put(f"{p}/{old}/like").json()["likes"] == 2
    assert client.put(f"{p}/{middle}/like").json()["likes"] == 1
    def query(**params):
        r=client.get(p, params=params)
        assert r.status_code==200,r.text
        return r.json()
    def ids(rows):return [r["job"] for r in rows]
    def after(row):
        return base64.b64encode(json.dumps([row["published"],row["likes"],row["job"]]).encode()).decode()
    for sort, expected in [
        ("newest", [new,*sorted((tie,middle)),old]),
        ("oldest", [old,*sorted((tie,middle),reverse=True),new]),
        ("popular",[old,*sorted((tie,middle)),new]),
    ]:
        first = query(sort=sort,limit=2)
        assert ids(first)==expected[:2]
        assert ids(query(sort=sort,limit=2,after=after(first[-1])))==expected[2:]
    assert ids(query(scope="liked",sort="popular")) == [old,middle]
    own = query(scope="liked",sort="oldest",creator="alice",limit=1)
    assert ids(own)==[old] and own[0]["liked"]
    assert ids(query(scope="liked",sort="oldest",creator="alice",after=after(own[0])))==[middle]
    assert client.get(p,params={"after":"bad!"}).status_code == 422
    assert client.get(p,params={"after":after(own[0]),"offset":1}).status_code == 422
    assert client.delete(f"{p}/{old}/like").json()["likes"] == 1
    assert client.delete(f"{p}/{old}/like").json()["likes"] == 1
    assert ids(query(scope="liked")) == [middle]
    with store.db() as c:
        c.execute("UPDATE jobs SET created=? WHERE id=?",(now-8*86400,middle))
    assert ids(query(scope="liked")) == [middle]
    assert middle in ids(query(sort="popular"))
    login(client)
    assert ids(query(scope="liked")) == [tie,old]
    assert client.delete(f"{p}/{old}").status_code==200
    assert ids(query(scope="liked",sort="popular"))==[tie]
    with store.db(read_only=True) as c:
        assert not c.execute("SELECT job FROM feed_rank WHERE job=?", (old,)).fetchone()


def test_rank_backfill_after_older_writer(studio):
    from app.feed_rank import reconcile
    client,store=studio
    login(client)
    first=seed_post(client,store,"legacy-like",time.time()-5)
    second=seed_post(client,store,"legacy-post",time.time()-8*86400)
    with store.db() as c:
        c.execute("DELETE FROM feed_rank WHERE job=?",(second,))
        c.execute("INSERT INTO post_likes VALUES(?,?)",(first,"bob"))
    reconcile()
    rows=client.get("/api/community/posts?sort=popular").json()
    assert [(r["job"],r["likes"]) for r in rows]==[(first,1),(second,0)]
