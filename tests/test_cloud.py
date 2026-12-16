import json
import time
import pytest
from fastapi import HTTPException
from test_api import studio,login,submit
from app import cloud

class AWS:
    def __init__(self): self.events=[];self.fail_send=False;self.fail_copy=False
    def generate_presigned_url(self,method,**kw):
        self.events.append((method,kw))
        return 'https://example.invalid/image.png'
    def send_message(self,**kw):
        if self.fail_send: raise OSError('unavailable')
        self.events.append(('send',kw))
    def head_object(self,**kw): self.events.append(('head',kw))
    def copy_object(self,**kw):
        if self.fail_copy: raise OSError('unavailable')
        self.events.append(('copy',kw))
    def delete_object(self,**kw): self.events.append(('delete',kw))
    def receive_message(self,**kw): return {}

def test_cloud_refuses_sqlite_fallback(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setenv('QUEUE_URL','queue')
    monkeypatch.delenv('DB_HOST',raising=False)
    with pytest.raises(RuntimeError,match='requires RDS MySQL'):
        with TestClient(app): pass

@pytest.fixture
def aws(studio,monkeypatch):
    fake=AWS()
    for key,value in {'QUEUE_URL':'queue','STAGING_BUCKET':'stage','PUBLISHED_BUCKET':'published','WORKER_TOKEN':'test-secret'}.items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(cloud,'client',lambda name:fake)
    return fake

@pytest.mark.parametrize("steps", [1, 2, 3, 4])
def test_sampling_steps_survive_worker_claim(studio, aws, steps):
    c, _ = studio
    login(c)
    response = c.post('/api/jobs', json={'prompt':'An orange sun','steps':steps},
                      headers={'Idempotency-Key':'landscape'})
    assert response.status_code == 202
    job = cloud.claim(cloud.Claim(job=response.json()['id']))
    payload = json.loads(job['payload'])
    assert (payload[2]['steps'] if len(payload) > 2 else 1) == steps
    assert c.get('/api/jobs').json()[0]['payload'] == job['payload']

def test_sampling_rejects_out_of_range_and_non_integer(studio, aws):
    c, _ = studio
    login(c)
    for steps in (0, 5, -1, 2.5, True, '3'):
        assert c.post('/api/jobs', json={'prompt':'An orange sun','steps':steps},
                      headers={'Idempotency-Key':'invalid'}).status_code == 422

def test_cloud_share_anonymous_access_and_expiry(studio,aws,monkeypatch):
    c,s=studio
    login(c)
    job=submit(c).json()['id']
    with s.db() as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE id=?",(job,))
        db.execute("INSERT INTO leases VALUES(?,?,?,?)",(job,'lease',0,'image.png'))
    monkeypatch.setenv('ORIGIN_SECRET','test-origin')
    monkeypatch.setenv('PUBLIC_ORIGIN','https://studio.example')
    headers={'X-Origin-Secret':'test-origin'}
    response=c.post(f'/api/jobs/{job}/share',headers={**headers,'Origin':'https://studio.example'})
    assert response.status_code==200 and response.json()['expiresIn']==86400
    path=response.json()['path']
    c.cookies.clear()
    assert c.get(path).status_code==403
    response=c.get(path,headers=headers,follow_redirects=False)
    assert response.status_code==307
    assert response.headers['cache-control']=='no-store'
    assert response.headers['location']=='https://example.invalid/image.png'
    with s.db() as db:
        db.execute('UPDATE shares SET expires=0 WHERE job=?',(job,))
    assert c.get(path,headers=headers,follow_redirects=False).status_code==404
    assert aws.events==[('get_object',{'Params':{'Bucket':'published','Key':'image.png'},'ExpiresIn':300})]


def test_old_completed_cloud_work_survives_cleanup(studio, aws, monkeypatch):
    import time
    from app import previews

    client, store = studio
    login(client)
    job = submit(client).json()['id']
    with store.db() as c:
        c.execute("UPDATE jobs SET status='succeeded',created=? WHERE id=?", (time.time() - 8*86400, job))
        c.execute("INSERT INTO leases VALUES(?,?,?,?)", (job, 'lease', 0, 'image.png'))
    def webp(bucket, key):
        assert (bucket, key) == ('published', 'image.png')
        return b'test-webp'
    monkeypatch.setattr(previews, '_webp', webp)

    cloud.tick()

    assert client.get(f'/api/jobs/{job}/status').json()['status'] == 'succeeded'
    assert not any(event == 'delete' for event, _ in aws.events)
    assert client.get(f'/api/jobs/{job}/preview').content == b'test-webp'
    post = f'/api/community/posts/{job}'
    assert client.put(post, json={'caption': 'Older work'}).status_code == 200
    assert client.get(post + '/preview').content == b'test-webp'
    assert client.delete(post).status_code == 200
    assert client.get(post).status_code == 404


def test_outbox_survives_queue_failure(studio,aws):
    c,s=studio;login(c);job=submit(c).json()['id']
    aws.fail_send=True
    with pytest.raises(OSError):cloud.tick()
    with s.db() as db:assert db.execute('SELECT sent FROM outbox WHERE job=?',(job,)).fetchone()['sent']==0
    aws.fail_send=False;cloud.tick()
    assert any(e[0]=='send' for e in aws.events)

def test_claim_lease_publish_fencing(studio,aws):
    c,s=studio;login(c);job=submit(c).json()['id']
    assert c.post('/internal/claim',json={'job':job}).status_code==403
    first=cloud.claim(cloud.Claim(job=job))
    assert cloud.claim(cloud.Claim(job=job))=={'claimed':False}
    with s.db() as db:db.execute('UPDATE leases SET expires=0 WHERE job=?',(job,))
    cloud.tick();second=cloud.claim(cloud.Claim(job=job))
    with pytest.raises(HTTPException):cloud.complete(cloud.Complete(job=job,token=first['token'],succeeded=True))
    aws.fail_copy=True
    with pytest.raises(OSError):cloud.complete(cloud.Complete(job=job,token=second['token'],succeeded=True))
    assert c.get('/api/jobs').json()[0]['status']=='running'
    aws.fail_copy=False
    cloud.complete(cloud.Complete(job=job,token=second['token'],succeeded=True))
    cloud.complete(cloud.Complete(job=job,token=second['token'],succeeded=True))
    assert c.get('/api/jobs').json()[0]['status']=='succeeded'
    assert len([e for e in aws.events if e[0]=='copy'])==1

def test_three_expired_attempts_terminate(studio,aws):
    c,s=studio;login(c);job=submit(c).json()['id']
    for _ in range(3):
        assert cloud.claim(cloud.Claim(job=job))['claimed']
        with s.db() as db:db.execute('UPDATE leases SET expires=0 WHERE job=?',(job,))
        cloud.tick()
    assert c.get('/api/jobs').json()[0]['status']=='failed'


def test_cloud_queue_capacity_and_concurrent_dispatch(studio, aws):
    from concurrent.futures import ThreadPoolExecutor
    from app.main import Generate, create_job, job_status
    c, store = studio
    cloud.heartbeat(cloud.Heartbeat(ready=True))
    cloud.heartbeat(cloud.Heartbeat(ready=False))
    assert c.get('/api/health').json()['workerReady']

    def request(index):
        return create_job(Generate(prompt="test"), "member"+str(index), "key")

    with ThreadPoolExecutor(max_workers=12) as pool:
        jobs = list(pool.map(request, range(100)))
    assert len({r['id'] for r in jobs}) == 100
    assert request(0)['id'] == jobs[0]['id']
    assert sorted(job_status(r['id'], r['owner'])['ahead'] for r in jobs) == list(range(100))
    with pytest.raises(HTTPException) as error:
        request(100)
    assert error.value.status_code == 429 and error.value.detail == 'queue_full'
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: cloud.tick(), range(3)))
    with store.db() as db:
        db.execute("UPDATE outbox SET sent=sent-180")
    cloud.tick()
    sent = [json.loads(params['MessageBody'])['job'] for action,params in aws.events if action=='send']
    assert sorted(sent) == sorted(r['id'] for r in jobs)
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = list(pool.map(lambda job: cloud.claim(cloud.Claim(job=job)), sent[:4]))
    assert all(r['claimed'] for r in claims)
    assert not cloud.claim(cloud.Claim(job=sent[0]))['claimed']


def test_dispatcher_recovers_abandoned_reservation(studio, aws):
    c, store = studio
    login(c)
    job = submit(c).json()['id']
    with store.db() as db:
        db.execute("UPDATE outbox SET sent=? WHERE job=?", (-time.time(),job))
    cloud.tick()
    assert not aws.events
    with store.db() as db:
        db.execute("UPDATE outbox SET sent=? WHERE job=?", (-(time.time()-125),job))
    cloud.tick()
    assert len(aws.events) == 1
