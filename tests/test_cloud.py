import time
import pytest
from fastapi import HTTPException
from test_api import studio,login,submit
from app import cloud

class AWS:
    def __init__(self): self.events=[];self.fail_send=False;self.fail_copy=False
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
