"""An image is visible in the community only while its owner publishes it."""

import json
import time
import uuid
from typing import Literal
import base64
import binascii
import math
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, RedirectResponse
from . import store, cloud, previews, activity, feed_rank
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


def decode_cursor(value):
    try:
        published, likes, job = json.loads(base64.b64decode(value, validate=True))
        if not (type(published) in (int, float) and math.isfinite(published) and
                type(likes) is int and 0 <= likes <= 2_147_483_647 and
                isinstance(job, str) and 0 < len(job) <= 36):
            raise ValueError
        return published, likes, job
    except (ValueError, TypeError, OverflowError, binascii.Error):
        raise HTTPException(422, "invalid_cursor") from None


def routes(user):
    router = APIRouter(prefix="/api/community")

    router.include_router(activity.routes(user))

    @router.put("/posts/{job}")
    def publish(job: str, body: Caption, owner=Depends(user)):
        with store.db() as c:
            row = c.execute(
                "SELECT id,created FROM jobs WHERE id=? AND owner=? AND status='succeeded' AND created>?",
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
                published = time.time()
                c.execute("INSERT INTO posts VALUES(?,?,?)", (job, body.caption.strip(), published))
                feed_rank.record_post(c, job, owner, published, row["created"])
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

    def find_posts(request, creator=None, offset=0, limit=1, job=None,
                   sort="newest", scope="all", after=None):
        viewer = user(request) if scope == "liked" else optional_user(request)
        detail = ", j.payload" if job is not None else ""
        ranked = sort == "popular"
        cutoff = time.time() - feed_rank.retention
        liked = scope == "liked"
        if ranked:
            # Keep rank as the driving table so LIMIT can stop its ordered scan.
            source = ("post_likes mine JOIN feed_rank r ON r.job=mine.job"
                      if liked else "feed_rank r")
            selected = f"""SELECT r.job,r.likes,r.published
                          FROM {source} WHERE EXISTS (
                              SELECT 1 FROM jobs v WHERE v.id=r.job
                                      AND v.status='succeeded' AND v.created>?)"""
            sort_sql = "r.likes DESC,r.published DESC,r.job ASC"
            post_id, owner_column = "r.job", "r.owner"
            args = [cutoff]
        else:
            source = "post_likes mine JOIN posts p ON p.job=mine.job" if liked else "posts p"
            selected = f"""SELECT p.job,p.caption,p.published,j.owner{detail}
                           FROM {source} JOIN jobs j ON j.id=p.job
                           WHERE j.status='succeeded' AND j.created>? AND p.published>?"""
            sort_sql = ("p.published ASC,p.job DESC" if sort == "oldest"
                        else "p.published DESC,p.job ASC")
            post_id, owner_column = "p.job", "j.owner"
            args = [cutoff, cutoff]
        if creator:
            selected += f" AND {owner_column}=?"
            args.append(creator)
        if liked:
            selected += " AND mine.owner=?"
            args.append(viewer)
        if job is not None:
            selected += f" AND {post_id}=?"
            args.append(job)
        if after:
            if offset:
                raise HTTPException(422, "invalid_cursor")
            published, likes, post = decode_cursor(after)
            if ranked:
                selected += """ AND (r.likes<? OR (r.likes=? AND (r.published<?
                              OR (r.published=? AND r.job>?))))"""
                args.extend([likes, likes, published, published, post])
            else:
                time_op, job_op = ("<", ">") if sort == "newest" else (">", "<")
                selected += f" AND (p.published{time_op}? OR (p.published=? AND p.job{job_op}?))"
                args.extend([published, published, post])
        selected += f" ORDER BY {sort_sql} LIMIT ? OFFSET ?"
        likes_sql = "b.likes" if ranked else "(SELECT COUNT(*) FROM post_likes l WHERE l.job=b.job)"
        order = ("b.likes DESC,b.published DESC,b.job ASC" if ranked else
                 "b.published ASC,b.job DESC" if sort == "oldest" else "b.published DESC,b.job ASC")
        page = (f"""SELECT ranked.job,p.caption,ranked.published,j.owner,ranked.likes{detail}
                    FROM ({selected}) ranked JOIN posts p ON p.job=ranked.job
                    JOIN jobs j ON j.id=ranked.job""" if ranked else selected)
        query = f"""SELECT b.*,a.nickname,
                          CASE WHEN a.avatar IS NULL THEN 0 ELSE 1 END AS has_avatar,
                          {likes_sql} AS like_count,
                          EXISTS (SELECT 1 FROM post_likes l WHERE l.job=b.job AND l.owner=?) AS liked
                     FROM ({page}) b LEFT JOIN profiles a ON a.owner=b.owner
                     ORDER BY {order}"""
        with store.db(read_only=True) as c:
            rows = c.execute(query, (viewer, *args, limit, max(0, offset))).fetchall()
            return [
                {
                    "job": r["job"],
                    **({"following": activity.following(c, r["owner"], viewer),
                        **public_settings(r["payload"])} if job is not None else {}),
                    "caption": r["caption"],
                    "published": r["published"],
                    "likes": r["like_count"],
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
    def posts(request: Request, creator: str | None = None,
              offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=20),
              sort: Literal["newest", "oldest", "popular"] = "newest",
              scope: Literal["all", "liked"] = "all",
              after: str | None = Query(default=None, max_length=192)):
        return find_posts(request, creator, offset, limit, sort=sort, scope=scope, after=after)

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
            feed_rank.refresh_one(c, job)
            count = c.execute("SELECT likes FROM feed_rank WHERE job=?", (job,)).fetchone()
            return {"ok": True, "liked": request.method == "PUT", "likes": count["likes"]}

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
