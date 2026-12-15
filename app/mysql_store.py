"""RDS MySQL adapter. Only backend containers receive database credentials."""
import os
import re
from contextlib import contextmanager
import pymysql

class Connection:
    def __init__(self, connection): self.connection = connection
    def execute(self, sql, params=()):
        sql = sql.replace('INSERT OR REPLACE', 'REPLACE')
        sql = sql.replace('ON CONFLICT(key) DO UPDATE SET count=count+1', 'ON DUPLICATE KEY UPDATE count=count+1')
        # Do not quote an already quoted identifier twice; UNTIL is reserved too.
        sql = re.sub(r'(?<![\w`])(?:key|until)(?![\w`])', lambda m:'`'+m.group()+'`', sql)
        sql = sql.replace('?', '%s')
        cursor = self.connection.cursor()
        cursor.execute(sql, params)
        return cursor

@contextmanager
def database(*, read_only=False):
    options = dict(host=os.environ['DB_HOST'], port=int(os.getenv('DB_PORT','3306')),
                   user=os.environ['DB_USER'], password=os.environ['DB_PASSWORD'],
                   database=os.getenv('DB_NAME','studio'), charset='utf8mb4',
                   cursorclass=pymysql.cursors.DictCursor, connect_timeout=10,
                   read_timeout=30, write_timeout=30, autocommit=False)
    if os.getenv('DB_SSL_CA'):
        options['ssl'] = {'ca': os.environ['DB_SSL_CA'], 'check_hostname': True}
    connection = pymysql.connect(**options)
    locked = False
    try:
        if read_only:
            # Progress polling must not queue behind S3 publication and job claims.
            with connection.cursor() as cursor:
                cursor.execute('START TRANSACTION READ ONLY')
        else:
            with connection.cursor() as cursor:
                cursor.execute("SELECT GET_LOCK('studio-v1-mutations',30) AS acquired")
                locked = cursor.fetchone()['acquired'] == 1
            if not locked: raise TimeoutError('Database mutation lock timed out')
            connection.begin()
        yield Connection(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if locked:
            with connection.cursor() as cursor: cursor.execute("SELECT RELEASE_LOCK('studio-v1-mutations')")
        connection.close()

def init_mysql():
    statements = [
      'CREATE TABLE IF NOT EXISTS users(name VARCHAR(64) PRIMARY KEY,salt VARCHAR(64),password VARCHAR(256))',
      'CREATE TABLE IF NOT EXISTS sessions(token VARCHAR(64) PRIMARY KEY,owner VARCHAR(64),expires DOUBLE)',
      'CREATE TABLE IF NOT EXISTS login_attempts(`key` VARCHAR(64) PRIMARY KEY,count INTEGER,until DOUBLE)',
      '''CREATE TABLE IF NOT EXISTS jobs(id VARCHAR(36) PRIMARY KEY,owner VARCHAR(64),request_key VARCHAR(128),
         payload TEXT,prompt TEXT,seed BIGINT,status VARCHAR(16),created DOUBLE,updated DOUBLE,
         attempt INTEGER DEFAULT 0,error TEXT,model VARCHAR(128),revision VARCHAR(64),
         UNIQUE(owner,request_key),INDEX(status,created),INDEX(owner,created))''',
      'CREATE TABLE IF NOT EXISTS shares(token VARCHAR(64) PRIMARY KEY,job VARCHAR(36),expires DOUBLE)',
      'CREATE TABLE IF NOT EXISTS worker(id INTEGER PRIMARY KEY,heartbeat DOUBLE,ready INTEGER)',
      'CREATE TABLE IF NOT EXISTS leases(job VARCHAR(36) PRIMARY KEY,token VARCHAR(64),expires DOUBLE,object_key VARCHAR(256))',
      'CREATE TABLE IF NOT EXISTS outbox(job VARCHAR(36) PRIMARY KEY,sent DOUBLE DEFAULT 0)'
    ]
    with database() as c:
        for sql in statements: c.execute(sql+' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin')
