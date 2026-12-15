"""Member-only activity. Events are committed alongside the community action."""
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from . import store


def actor(row):
    return {
        "username": row["actor"],
        "nickname": row["nickname"] or row["actor"],
        "avatar": "/api/avatar/" + row["actor"] if row["has_avatar"] else None,
    }


def record(c, recipient, sender, kind, job=None):
    if recipient != sender:
        c.execute(
            "INSERT INTO notifications(recipient,actor,kind,job,created) VALUES(?,?,?,?,?)",
            (recipient, sender, kind, job, time.time()),
        )


def following(c, creator, viewer):
    return bool(c.execute(
        "SELECT 1 FROM follows WHERE creator=? AND follower=?", (creator, viewer)
    ).fetchone())


def require_creator(c, creator, viewer):
    if following(c, creator, viewer) or following(c, viewer, creator):
        return
    active = c.execute(
        """SELECT 1 FROM posts p JOIN jobs j ON p.job=j.id
           WHERE j.status='succeeded' AND j.created>? AND (j.owner=? OR EXISTS (
             SELECT 1 FROM comments m WHERE m.job=p.job AND m.owner=?
           )) LIMIT 1""", (time.time() - 604800, creator, creator)
    ).fetchone()
    if not active:
        raise HTTPException(404, "post_missing")


# A withdrawn, deleted or expired work must disappear from both list and count.
inbox = """ FROM notifications n
            LEFT JOIN posts p ON p.job=n.job
            LEFT JOIN jobs j ON j.id=p.job
            LEFT JOIN profiles a ON a.owner=n.actor
            WHERE n.recipient=? AND (n.kind='follow' OR
                (j.status='succeeded' AND j.created>? AND n.created>=p.published))"""


def routes(user):
    router = APIRouter()

    @router.api_route("/creators/{creator}/follow", methods=["PUT", "DELETE"])
    def follow(creator: str, request: Request, owner=Depends(user)):
        if creator == owner:
            raise HTTPException(422, "invalid_input")
        desired = request.method == "PUT"
        with store.db() as c:
            if desired and not following(c, creator, owner):
                require_creator(c, creator, owner)
                c.execute("INSERT INTO follows VALUES(?,?)", (creator, owner))
                record(c, creator, owner, "follow")
            elif not desired:
                c.execute("DELETE FROM follows WHERE creator=? AND follower=?", (creator, owner))
                c.execute(
                    """DELETE FROM notifications WHERE
                       (recipient=? AND actor=? AND kind='follow') OR
                       (recipient=? AND actor=? AND kind='publish')""",
                    (creator, owner, owner, creator),
                )
        return {"following": desired}

    @router.get("/following")
    def subscriptions(offset: int = Query(0, ge=0), owner=Depends(user)):
        with store.db() as c:
            rows = c.execute(
                """SELECT f.creator AS actor, a.nickname,
                   CASE WHEN a.avatar IS NULL THEN 0 ELSE 1 END AS has_avatar
                   FROM follows f LEFT JOIN profiles a ON a.owner=f.creator
                   WHERE f.follower=? ORDER BY f.creator LIMIT 21 OFFSET ?""",
                (owner, offset),
            ).fetchall()
        return [actor(r) for r in rows]

    @router.get("/notifications")
    def notifications(before: int | None = Query(None, gt=0), count_only: bool = False,
                      owner=Depends(user)):
        args = (owner, time.time() - 604800)
        with store.db(read_only=True) as c:
            unread = c.execute("SELECT COUNT(*) AS n" + inbox + " AND n.seen=0", args).fetchone()["n"]
            if count_only:
                return {"unread": unread}
            query = """SELECT n.id,n.kind,n.job,n.created,n.seen,n.actor,a.nickname,
                       CASE WHEN a.avatar IS NULL THEN 0 ELSE 1 END AS has_avatar""" + inbox
            if before:
                query += " AND n.id<?"
                args += (before,)
            rows = c.execute(query + " ORDER BY n.id DESC LIMIT 21", args).fetchall()
        return {
            "unread": unread,
            "more": len(rows) > 20,
            "items": [
                {"id": r["id"], "kind": r["kind"], "job": r["job"], "created": r["created"],
                 "seen": bool(r["seen"]), "actor": actor(r)}
                for r in rows[:20]
            ],
        }

    @router.put("/notifications/{event_id}/read")
    def mark_read(event_id: int, through: bool = False, owner=Depends(user)):
        with store.db() as c:
            if not c.execute("SELECT 1 FROM notifications WHERE recipient=? AND id=?",
                             (owner, event_id)).fetchone():
                raise HTTPException(404, "post_missing")
            comparison = "<=" if through else "="
            c.execute(f"UPDATE notifications SET seen=1 WHERE recipient=? AND id{comparison}?",
                      (owner, event_id))
        return {"ok": True}

    return router
