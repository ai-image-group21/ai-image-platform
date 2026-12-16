"""SQS outbox and authenticated worker callbacks; worker never connects to RDS."""
import json
import os
import secrets
import threading
import time
import logging
import boto3
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from .store import db
from . import feed_rank

router = APIRouter(prefix='/internal')

def client(name): return boto3.client(name, region_name=os.environ.get('AWS_REGION'))
def enabled(): return bool(os.getenv('QUEUE_URL'))
def authorize(authorization: str = Header(default='')):
    expected=os.environ.get('WORKER_TOKEN','')
    if not expected or not secrets.compare_digest(authorization,'Bearer '+expected):
        raise HTTPException(403,'Worker authorization required')

class Heartbeat(BaseModel):
    ready: bool

@router.post('/heartbeat',dependencies=[Depends(authorize)])
def heartbeat(body: Heartbeat):
    # All deployed workers share the v1 heartbeat protocol. The newest ready
    # heartbeat expires after 30s. A cold or stopping peer cannot clear it.
    if body.ready:
        with db() as c:
            c.execute('INSERT OR REPLACE INTO worker VALUES(1,?,1)', (time.time(),))
    return {'ok':True}

class Claim(BaseModel):
    job: str = Field(pattern=r'^[0-9a-f-]{36}$')

@router.post('/claim',dependencies=[Depends(authorize)])
def claim(body: Claim):
    now=time.time()
    with db() as c:
        row=c.execute('SELECT * FROM jobs WHERE id=?',(body.job,)).fetchone()
        if not row or row['status']!='queued': return {'claimed':False}
        if row['attempt']>=3:
            c.execute("UPDATE jobs SET status='failed',error='已達重試上限' WHERE id=?",(body.job,))
            return {'claimed':False}
        token=secrets.token_hex(24)
        attempt=row['attempt']+1
        key=f'{body.job}/{attempt}/{token}.png'
        c.execute('INSERT OR REPLACE INTO leases VALUES(?,?,?,?)',(body.job,token,now+120,key))
        c.execute("UPDATE jobs SET status='running',attempt=?,updated=? WHERE id=?",(attempt,now,body.job))
        return {**dict(row),'claimed':True,'attempt':attempt,'token':token,'object_key':key}

class Lease(Claim):
    token: str

@router.post('/renew',dependencies=[Depends(authorize)])
def renew(body: Lease):
    with db() as c:
        row=c.execute('SELECT * FROM leases WHERE job=?',(body.job,)).fetchone()
        job=c.execute('SELECT status FROM jobs WHERE id=?',(body.job,)).fetchone()
        if not row or row['token']!=body.token or row['expires']<time.time() or not job or job['status']!='running':
            raise HTTPException(409,'Lease lost')
        c.execute('UPDATE leases SET expires=? WHERE job=?',(time.time()+120,body.job))
    return {'ok':True}

class Complete(Lease):
    succeeded: bool
    error: str = Field(default='推論失敗',max_length=200)

@router.post('/complete',dependencies=[Depends(authorize)])
def complete(body: Complete):
    with db() as c:
        lease=c.execute('SELECT * FROM leases WHERE job=?',(body.job,)).fetchone()
        job=c.execute('SELECT * FROM jobs WHERE id=?',(body.job,)).fetchone()
        if not lease or lease['token']!=body.token or not job: raise HTTPException(409,'Stale attempt')
        if job['status'] in ('succeeded','failed'): return {'ok':True}
        if job['status']!='running' or lease['expires']<time.time(): raise HTTPException(409,'Lease lost')
        if body.succeeded:
            s3=client('s3')
            source={'Bucket':os.environ['STAGING_BUCKET'],'Key':lease['object_key']}
            s3.head_object(**source)
            s3.copy_object(Bucket=os.environ['PUBLISHED_BUCKET'],Key=lease['object_key'],CopySource=source,ContentType='image/png',MetadataDirective='REPLACE')
        c.execute('UPDATE jobs SET status=?,error=?,updated=? WHERE id=?',('succeeded' if body.succeeded else 'failed',None if body.succeeded else body.error,time.time(),body.job))
    return {'ok':True}

def image_key(job):
    with db(read_only=True) as c: row=c.execute('SELECT object_key FROM leases WHERE job=?',(job,)).fetchone()
    if not row: raise HTTPException(404,'圖片不存在')
    return row['object_key']

def image_url(job):
    return client('s3').generate_presigned_url('get_object',Params={'Bucket':os.environ['PUBLISHED_BUCKET'],'Key':image_key(job)},ExpiresIn=300)

def tick():
    now=time.time()
    with db() as c:
        expired=c.execute("SELECT j.id,j.attempt FROM jobs j JOIN leases l ON l.job=j.id WHERE j.status='running' AND l.expires<?",(now,)).fetchall()
        for row in expired:
            c.execute('UPDATE jobs SET status=?,error=?,updated=? WHERE id=?',('failed' if row['attempt']>=3 else 'queued','工作者中斷，重新排程',now,row['id']))
            if row['attempt'] < 3:
                c.execute('UPDATE outbox SET sent=0 WHERE job=?', (row['id'],))
    sqs=client('sqs')
    # Claim before sending. A negative timestamp reserves a send across API
    # replicas. Successful messages stay in SQS instead of duplicating every minute.
    for _ in range(40):
        stamp = time.time()
        with db() as c:
            row = c.execute(
                """SELECT o.job FROM outbox o JOIN jobs j ON j.id=o.job
                   WHERE j.status='queued' AND (o.sent=0 OR (o.sent<0 AND o.sent>?)
                       OR (o.sent>0 AND o.sent<?)) ORDER BY j.created,j.id LIMIT 1""",
                (-(stamp-120), stamp-13*86400),
            ).fetchone()
            if not row:
                break
            c.execute('UPDATE outbox SET sent=? WHERE job=?', (-stamp, row['job']))
        sent = 0
        try:
            sqs.send_message(QueueUrl=os.environ['QUEUE_URL'], MessageBody=json.dumps({'job':row['job']}))
            sent = stamp
        finally:
            with db() as c:
                c.execute('UPDATE outbox SET sent=? WHERE job=? AND sent=?', (sent, row['job'], -stamp))
    if os.getenv('DLQ_URL'):
        for msg in sqs.receive_message(QueueUrl=os.environ['DLQ_URL'],MaxNumberOfMessages=10).get('Messages',[]):
            job=json.loads(msg['Body'])['job']
            with db() as c:
                c.execute("UPDATE jobs SET status='failed',error='佇列重試耗盡',updated=? WHERE id=? AND status='queued'",(now,job))
            sqs.delete_message(QueueUrl=os.environ['DLQ_URL'],ReceiptHandle=msg['ReceiptHandle'])
    with db() as c:
        c.execute("UPDATE jobs SET status='deleted' WHERE status IN ('succeeded','failed') AND created<?",(now-604800,))
        deleted=c.execute("SELECT l.object_key FROM leases l JOIN jobs j ON j.id=l.job WHERE j.status='deleted'").fetchall()
        c.execute('DELETE FROM shares WHERE expires<?',(now,))
        feed_rank.remove_expired(c, now)
    for row in deleted:
        for bucket in ('STAGING_BUCKET','PUBLISHED_BUCKET'):
            client('s3').delete_object(Bucket=os.environ[bucket],Key=row['object_key'])
        with db() as c:
            c.execute('DELETE FROM leases WHERE object_key=?', (row['object_key'],))

def start_dispatcher():
    stop=threading.Event()
    def loop():
        while not stop.is_set():
            try: tick()
            except Exception as exc: logging.error('Dispatcher failed: %s',type(exc).__name__)
            stop.wait(10)
    thread=threading.Thread(target=loop,daemon=True)
    thread.start()
    return stop
