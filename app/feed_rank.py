"""Indexed popular ordering. Posts and likes remain the authoritative records."""
import os
import time
from . import store

retention = 7 * 24 * 60 * 60
indexes = {
    "feed_popular": "likes DESC,published DESC,job",
    "feed_creator_popular": "owner,likes DESC,published DESC,job",
    "feed_expires": "expires",
}


def initialize():
    mysql = bool(os.getenv("DB_HOST"))
    suffix = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin" if mysql else ""
    index = "".join(f", INDEX {name}({columns})" for name, columns in indexes.items()) if mysql else ""
    with store.db() as c:
        c.execute(f"""CREATE TABLE IF NOT EXISTS feed_rank(
            job VARCHAR(36) PRIMARY KEY, owner VARCHAR(64) NOT NULL,
            published DOUBLE NOT NULL, expires DOUBLE NOT NULL, likes INTEGER NOT NULL,
            FOREIGN KEY(job) REFERENCES posts(job) ON DELETE CASCADE{index})""" + suffix)
        if mysql:
            dates = c.execute("SHOW INDEX FROM posts WHERE Key_name=?", ("feed_date",)).fetchone()
            if not dates:
                c.execute("CREATE INDEX feed_date ON posts(published DESC,job)")
            liked = c.execute("SHOW INDEX FROM post_likes WHERE Key_name=?", ("member_likes",)).fetchone()
            if not liked:
                c.execute("CREATE INDEX member_likes ON post_likes(owner,job)")
        else:
            c.execute("CREATE INDEX IF NOT EXISTS feed_date ON posts(published DESC,job)")
            c.execute("CREATE INDEX IF NOT EXISTS member_likes ON post_likes(owner,job)")
            for name, columns in indexes.items():
                c.execute(f"CREATE INDEX IF NOT EXISTS {name} ON feed_rank({columns})")
        fill_missing(c)


def fill_missing(c):
    c.execute("""INSERT INTO feed_rank(job,owner,published,expires,likes)
        SELECT p.job,j.owner,p.published,j.created+?,
               (SELECT COUNT(*) FROM post_likes l WHERE l.job=p.job)
        FROM posts p JOIN jobs j ON j.id=p.job
        WHERE j.status='succeeded' AND j.created>? AND NOT EXISTS
          (SELECT 1 FROM feed_rank r WHERE r.job=p.job)""",
        (retention, time.time() - retention))


def record_post(c, job, owner, published, created):
    c.execute("INSERT INTO feed_rank VALUES(?,?,?,?,0)",
              (job, owner, published, created + retention))


def refresh_one(c, job):
    c.execute("""UPDATE feed_rank SET likes=
        (SELECT COUNT(*) FROM post_likes l WHERE l.job=feed_rank.job) WHERE job=?""", (job,))
    if not c.execute("SELECT job FROM feed_rank WHERE job=?", (job,)).fetchone():
        # Covers publications arriving through a previous release during rollout.
        c.execute("""INSERT INTO feed_rank(job,owner,published,expires,likes)
            SELECT p.job,j.owner,p.published,j.created+?,
                (SELECT COUNT(*) FROM post_likes l WHERE l.job=p.job)
            FROM posts p JOIN jobs j ON p.job=j.id WHERE p.job=?""", (retention, job))


def remove_expired(c, now):
    c.execute("DELETE FROM feed_rank WHERE expires<=?", (now,))


def reconcile():
    """Refresh ranks once after every API instance has moved to the new writer."""
    with store.db() as c:
        remove_expired(c, time.time())
        fill_missing(c)
        c.execute("""UPDATE feed_rank SET likes=
            (SELECT COUNT(*) FROM post_likes l WHERE l.job=feed_rank.job)""")


if __name__ == "__main__":
    reconcile()
