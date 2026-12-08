import hashlib
import json
import os
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request, Response, Depends, Header
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .admin import password_hash
from .store import DATA, MODEL, REVISION, db, init
from . import cloud, members, community
from typing import Literal

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

@asynccontextmanager
async def lifespan(app):
    if cloud.enabled() and not os.getenv('DB_HOST'):
        raise RuntimeError('Cloud deployment requires RDS MySQL; refusing SQLite fallback')
    init()
    members.initialize()
    stop = cloud.start_dispatcher() if cloud.enabled() else None
    try:
        yield
    finally:
        if stop: stop.set()

app = FastAPI(title='Group21 CPU Studio', lifespan=lifespan)
app.include_router(cloud.router)

@app.middleware('http')
async def security(request, call_next):
    origin_secret=os.getenv('ORIGIN_SECRET')
    if origin_secret and not request.url.path.startswith(('/internal/','/api/health')):
        if not secrets.compare_digest(request.headers.get('x-origin-secret',''),origin_secret):
            return Response('Origin rejected',status_code=403)
    if request.method in {'POST', 'PUT', 'DELETE', 'PATCH'}:
        origin = request.headers.get('origin')
        allowed=os.getenv('PUBLIC_ORIGIN')
        if origin and (origin!=allowed if allowed else urlsplit(origin).netloc != request.headers.get('host')):
            return Response('Origin rejected', status_code=403)
        if request.headers.get('x-studio-request') != '1':
            return Response('Missing request header', status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' https://*.amazonaws.com; style-src 'self' https://accounts.google.com/gsi/style; script-src 'self' https://accounts.google.com/gsi/client; frame-src https://accounts.google.com; connect-src 'self' https://accounts.google.com; frame-ancestors 'none'"
    return response

def user(request: Request):
    token = request.cookies.get('session', '')
    if not token:
        raise HTTPException(401, '請先登入')
    with db() as c:
        row = c.execute('SELECT owner FROM sessions WHERE token=? AND expires>?', (digest(token), time.time())).fetchone()
    if not row:
        raise HTTPException(401, '請先登入')
    return row['owner']

class Login(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)

@app.post('/api/login')
def login(body: Login, request: Request, response: Response):
    key = digest(body.username)
    now = time.time()
    with db() as c:
        c.execute('DELETE FROM login_attempts WHERE until<?', (now,))
        attempt = c.execute('SELECT count FROM login_attempts WHERE key=?', (key,)).fetchone()
        if attempt and attempt['count'] >= 10:
            raise HTTPException(429, '登入嘗試過多，請 15 分鐘後重試')
        c.execute('INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1', (key, now+900))
        row = c.execute('SELECT * FROM users WHERE name=?', (body.username,)).fetchone()
    computed = password_hash(body.password, row['salt'] if row else '00'*16)
    if not row or not secrets.compare_digest(computed, row['password']):
        raise HTTPException(401, '帳號或密碼不正確')
    with db() as c:
        c.execute('DELETE FROM login_attempts WHERE key=?', (key,))
    return issue_session(body.username,response)

def issue_session(owner,response):
    now=time.time()
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute('DELETE FROM sessions WHERE expires<?', (now,))
        c.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), owner, now+28800))
    response.set_cookie('session', token, httponly=True, samesite='strict', secure=os.getenv('COOKIE_SECURE', '0') == '1', max_age=28800)
    return {'username': owner}

@app.post('/api/logout')
def logout(request: Request, response: Response):
    with db() as c:
        c.execute('DELETE FROM sessions WHERE token=?', (digest(request.cookies.get('session', '')),))
    response.delete_cookie('session')
    return {'ok': True}

@app.get('/api/me')
def me(owner=Depends(user)):
    return {'username': owner}

@app.get('/api/health')
def health():
    with db() as c:
        row = c.execute('SELECT * FROM worker WHERE id=1').fetchone()
    ready = bool(row and row['ready'] and time.time()-row['heartbeat'] < 30)
    return {'api': 'ok', 'workerReady': ready, 'model': MODEL, 'revision': REVISION}

class Generate(BaseModel):
    style: Literal['natural','cinematic','woodcut','watercolor'] = 'natural'
    shape: Literal['square','portrait','landscape'] = 'square'
    steps: Literal[1,2] = 1
    prompt: str = Field(min_length=1, max_length=500)
    seed: int = Field(default=0, ge=0, le=2147483647)

@app.post('/api/jobs', status_code=202)
def create_job(body: Generate, owner=Depends(user), idempotency_key: str = Header(min_length=1, max_length=128)):
    prompt = body.prompt.strip()
    if not prompt:
        raise HTTPException(422, '請輸入提示')
    params = [prompt, body.seed]
    if (body.style,body.shape,body.steps)!=('natural','square',1):
        params.append({'style':body.style,'shape':body.shape,'steps':body.steps})
    payload = json.dumps(params)
    now = time.time()
    with db() as c:
        old = c.execute('SELECT * FROM jobs WHERE owner=? AND request_key=?', (owner, idempotency_key)).fetchone()
        if old:
            if old['payload'] != payload:
                raise HTTPException(409, '同一請求識別碼不能用於不同內容')
            return dict(old)
        w = c.execute('SELECT * FROM worker WHERE id=1').fetchone()
        if not w or not w['ready'] or now-w['heartbeat'] >= 30:
            raise HTTPException(503, '模型載入中或工作者離線，請稍後再試')
        active = c.execute("SELECT owner FROM jobs WHERE status IN ('queued','running')").fetchall()
        daily = c.execute('SELECT count(*) AS n FROM jobs WHERE owner=? AND created>=?', (owner, now-now%86400)).fetchone()['n']
        if len(active) >= 5 or any(r['owner']==owner for r in active) or daily >= 10:
            raise HTTPException(429, '已達任務或每日額度，請等待後再試')
        job_id = str(uuid.uuid4())
        c.execute('INSERT INTO jobs(id,owner,request_key,payload,prompt,seed,status,created,updated,model,revision) VALUES(?,?,?,?,?,?,\'queued\',?,?,?,?)', (job_id,owner,idempotency_key,payload,prompt,body.seed,now,now,MODEL,REVISION))
        if cloud.enabled(): c.execute('INSERT INTO outbox VALUES(?,0)',(job_id,))
        return dict(c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())

@app.get('/api/jobs')
def jobs(offset: int = 0, owner=Depends(user)):
    with db() as c:
        rows = c.execute("SELECT jobs.*, EXISTS(SELECT 1 FROM posts WHERE job=jobs.id) AS published FROM jobs WHERE owner=? AND status!='deleted' ORDER BY created DESC LIMIT 20 OFFSET ?", (owner,max(0,offset))).fetchall()
    return [dict(r) for r in rows]

def owned(c, job_id, owner):
    row = c.execute("SELECT * FROM jobs WHERE id=? AND owner=? AND status!='deleted'", (job_id,owner)).fetchone()
    if not row:
        raise HTTPException(404, '找不到圖片或任務')
    return row

@app.get('/api/jobs/{job_id}/image')
def image(job_id: str, owner=Depends(user)):
    with db() as c:
        row = owned(c,job_id,owner)
    if row['status'] != 'succeeded':
        raise HTTPException(409, '圖片尚未完成')
    if cloud.enabled(): return RedirectResponse(cloud.image_url(row['id']),status_code=307)
    return FileResponse(DATA/'images'/f'{row["id"]}.png', media_type='image/png')

@app.post('/api/jobs/{job_id}/share')
def share(job_id: str, owner=Depends(user)):
    token = secrets.token_urlsafe(32)
    with db() as c:
        row = owned(c,job_id,owner)
        if row['status'] != 'succeeded':
            raise HTTPException(409, '圖片尚未完成')
        c.execute('INSERT INTO shares VALUES(?,?,?)', (digest(token),job_id,time.time()+86400))
    return {'path': '/share/'+token, 'expiresIn': 86400}

@app.delete('/api/jobs/{job_id}/share')
def revoke(job_id: str, owner=Depends(user)):
    with db() as c:
        owned(c,job_id,owner)
        c.execute('DELETE FROM shares WHERE job=?', (job_id,))
    return {'ok': True}

@app.get('/share/{token}')
def shared(token: str):
    with db() as c:
        row = c.execute("SELECT j.id FROM shares s JOIN jobs j ON j.id=s.job WHERE s.token=? AND s.expires>? AND j.status='succeeded'", (digest(token),time.time())).fetchone()
    if not row:
        raise HTTPException(404, '分享已到期或撤銷')
    if cloud.enabled(): return RedirectResponse(cloud.image_url(row['id']),status_code=307)
    return FileResponse(DATA/'images'/f'{row["id"]}.png', media_type='image/png')

@app.delete('/api/jobs/{job_id}')
def delete(job_id: str, owner=Depends(user)):
    with db() as c:
        row = owned(c,job_id,owner)
        if row['status'] in ('running','queued'):
            raise HTTPException(409, '請等待任務結束後刪除')
        c.execute("UPDATE jobs SET status='deleted' WHERE id=?", (job_id,))
        for table in ('posts','comments','post_likes'):
            c.execute(f'DELETE FROM {table} WHERE job=?',(job_id,))
        c.execute('DELETE FROM shares WHERE job=?', (job_id,))
    if not cloud.enabled(): (DATA/'images'/f'{job_id}.png').unlink(missing_ok=True)
    return {'ok': True}

app.include_router(members.routes(user,issue_session))
app.include_router(community.routes(user))
app.mount('/', StaticFiles(directory=Path(__file__).parent.parent/'web', html=True), name='web')
