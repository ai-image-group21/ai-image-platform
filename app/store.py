import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.environ.get('DATA_DIR', 'data')).resolve()
MODEL = 'stabilityai/sd-turbo'
REVISION = 'b261bac6fd2cf515557d5d0707481eafa0485ec2'

@contextmanager
def db(*, read_only=False):
    if os.getenv('DB_HOST'):
        from .mysql_store import database
        with database(read_only=read_only) as c:
            yield c
        return
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DATA / 'studio.db', timeout=30)
    c.row_factory = sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys=ON')
        if read_only:
            c.execute('PRAGMA query_only=ON')
        c.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def init():
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'images').mkdir(exist_ok=True)
    if os.getenv('DB_HOST'):
        from .mysql_store import init_mysql
        init_mysql()
        return
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'images').mkdir(exist_ok=True)
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt TEXT, password TEXT);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, owner TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS login_attempts(key TEXT PRIMARY KEY, count INTEGER, until REAL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, owner TEXT, request_key TEXT,
          payload TEXT, prompt TEXT, seed INTEGER, status TEXT, created REAL,
          updated REAL, attempt INTEGER DEFAULT 0, error TEXT, model TEXT, revision TEXT,
          UNIQUE(owner,request_key));
        CREATE TABLE IF NOT EXISTS shares(token TEXT PRIMARY KEY, job TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS worker(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL, ready INTEGER);
        CREATE TABLE IF NOT EXISTS leases(job TEXT PRIMARY KEY,token TEXT,expires REAL,object_key TEXT);
        CREATE TABLE IF NOT EXISTS outbox(job TEXT PRIMARY KEY,sent REAL DEFAULT 0);
        ''')
