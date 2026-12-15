"""An image is visible in the community only while its owner publishes it."""

import json
import time
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, RedirectResponse
from . import store, cloud, previews, activity
from .members import profile


class Caption(BaseModel):
    caption: str = Field(default="", max_length=500)


class Comment(BaseModel):
    body: str = Field(min_length=1, max_length=500)


public = """ FROM posts p JOIN jobs j ON p.job=j.id
             WHERE j.status='succeeded' AND j.created>? """


def visible(c, job):
    row = c.execute(
        "SELECT j.owner,p.job" + public + " AND p.job=?", (time.time() - 604800, job)
    ).fetchone()
    if not row:
        raise HTTPException(404, "post_missing")
    return row


def public_settings(payload):
    # Never expose prompt, seed or the complete generation payload.
    values = json.loads(payload)
    options = values[2] if len(values) > 2 else {}
    return {k: options.get(k, v) for k, v in
            (("style", "natural"), ("shape", "square"), ("steps", 1))}


def routes(user):
    router = APIRouter(prefix="/api/community")

    router.include_router(activity.routes(user))

    @router.put("/posts/{job}")
    def publish(job: str, body: Caption, owner=Depends(user)):
        with store.db() as c:
            row = c.execute(
                "SELECT id FROM jobs WHERE id=? AND owner=? AND status='succeeded' AND created>?",
                (job, owner, time.time() - 604800),
            ).fetchone()
            if not row:
                raise HTTPException(404, "post_missing")
            old = c.execute("SELECT job FROM posts WHERE job=?", (job,)).fetchone()
            if old:
                c.execute(
                    "UPDATE posts SET caption=? WHERE job=?",
                    (body.caption.strip(), job),
                )
            else:
                c.execute(
                    "INSERT INTO posts VALUES(?,?,?)",
                    (job, body.caption.strip(), time.time()),
                )
                c.execute(
                    """INSERT INTO notifications(recipient,actor,kind,job,created)
                       SELECT follower, creator, 'publish', ?, ? FROM follows WHERE creator=?""",
                    (job, time.time(), owner),
                )
        return {"ok": True}

    @router.delete("/posts/{job}")
    def withdraw(job: str, owner=Depends(user)):
        with store.db() as c:
            if visible(c, job)["owner"] != owner:
                raise HTTPException(403)
            for table in ("notifications", "comments", "post_likes", "posts"):
                c.execute(f"DELETE FROM {table} WHERE job=?", (job,))
        return {"ok": True}

    def optional_user(request):
        try:
            return user(request)
        except HTTPException as error:
            if error.status_code != 401:
                raise
            return None

    def find_posts(request, creator=None, offset=0, limit=1, job=None):
        viewer = optional_user(request)
        detail = ", j.payload" if job is not None else ""
        query = f"""SELECT p.job, p.caption, p.published, j.owner, a.nickname,
                          CASE WHEN a.avatar IS NULL THEN 0 ELSE 1 END AS has_avatar,
                          (SELECT COUNT(*) FROM post_likes l WHERE l.job=p.job) AS likes,
                          EXISTS (SELECT 1 FROM post_likes l WHERE l.job=p.job AND l.owner=?) AS liked{detail}
                     FROM posts p JOIN jobs j ON p.job=j.id
                     LEFT JOIN profiles a ON a.owner=j.owner
                    WHERE j.status='succeeded' AND j.created>?"""
        args = [viewer, time.time() - 604800]
        if creator:
            query += " AND j.owner=?"
            args.append(creator)
        if job is not None:
            query += " AND p.job=?"
            args.append(job)
        with store.db(read_only=True) as c:
            rows = c.execute(
                query + " ORDER BY p.published DESC,p.job LIMIT ? OFFSET ?",
                (*args, limit, max(0, offset)),
            ).fetchall()
            return [
                {
                    "job": r["job"],
                    **({"following": activity.following(c, r["owner"], viewer),
                        **public_settings(r["payload"])} if job is not None else {}),
                    "caption": r["caption"],
                    "published": r["published"],
                    "likes": r["likes"],
                    "liked": bool(r["liked"]),
                    "author": {
                        "username": r["owner"],
                        "nickname": r["nickname"] or r["owner"],
                        "avatar": "/api/avatar/" + r["owner"]
                        if r["has_avatar"]
                        else None,
                    },
                }
                for r in rows
            ]

    @router.get("/posts")
    def posts(request: Request, creator: str | None = None, offset: int = 0,
              limit: int = Query(20, ge=1, le=20)):
        return find_posts(request, creator, offset, limit)

    @router.get("/posts/{job}")
    def detail(job: str, request: Request):
        rows = find_posts(request, job=job)
        if not rows:
            raise HTTPException(404, "post_missing")
        return rows[0]

    @router.get("/creators/{owner}")
    def creator_profile(owner: str, request: Request):
        viewer = optional_user(request)
        with store.db(read_only=True) as c:
            activity.require_creator(c, owner, viewer)
            person = profile(c, owner)
            if viewer and viewer != owner:
                person["following"] = activity.following(c, owner, viewer)
            return person

    @router.get("/posts/{job}/preview")
    def preview(job: str, request: Request):
        with store.db(read_only=True) as c:
            row = visible(c, job)
        return previews.preview(request, row['job'])

    @router.get("/posts/{job}/image")
    def image(job: str):
        with store.db(read_only=True) as c:
            visible(c, job)
        if cloud.enabled():
            return RedirectResponse(cloud.image_url(job), status_code=307)
        return FileResponse(
            store.DATA / "images" / f"{job}.png", media_type="image/png"
        )

    @router.api_route("/posts/{job}/like", methods=["PUT", "DELETE"])
    def like(job: str, request: Request, owner=Depends(user)):
        with store.db() as c:
            recipient = visible(c, job)["owner"]
            if request.method == "PUT":
                if not c.execute("SELECT 1 FROM post_likes WHERE job=? AND owner=?", (job, owner)).fetchone():
                    c.execute("INSERT INTO post_likes VALUES(?,?)", (job, owner))
                    activity.record(c, recipient, owner, "like", job)
            else:
                c.execute("DELETE FROM post_likes WHERE job=? AND owner=?", (job, owner))
                c.execute("DELETE FROM notifications WHERE kind='like' AND job=? AND actor=?", (job, owner))
            count = c.execute("SELECT COUNT(*) AS n FROM post_likes WHERE job=?", (job,)).fetchone()
            return {"ok": True, "liked": request.method == "PUT", "likes": count["n"]}

    @router.get("/posts/{job}/comments")
    def comments(job: str, offset: int = 0):
        with store.db(read_only=True) as c:
            visible(c, job)
            rows = c.execute(
                "SELECT * FROM comments WHERE job=? ORDER BY created DESC,id LIMIT 30 OFFSET ?",
                (job, max(0, offset)),
            ).fetchall()
            return [{**dict(r), "author": profile(c, r["owner"])} for r in rows]

    @router.post("/posts/{job}/comments")
    def comment(job: str, body: Comment, owner=Depends(user)):
        value = body.body.strip()
        if not value:
            raise HTTPException(422, "invalid_input")
        with store.db() as c:
            recipient = visible(c, job)["owner"]
            recent = c.execute(
                "SELECT COUNT(*) AS n FROM comments WHERE owner=? AND created>?",
                (owner, time.time() - 60),
            ).fetchone()["n"]
            if recent >= 8:
                raise HTTPException(429, "slow_down")
            c.execute(
                "INSERT INTO comments VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()), job, owner, value, time.time()),
            )
            activity.record(c, recipient, owner, "comment", job)
        return {"ok": True}

    return router
