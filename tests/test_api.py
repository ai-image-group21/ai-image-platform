import importlib
import time
import pytest
from fastapi.testclient import TestClient

@pytest.fixture
def studio(tmp_path,monkeypatch):
    monkeypatch.setenv('DATA_DIR',str(tmp_path))
    import app.store as store
    importlib.reload(store)
    import app.main as main
    importlib.reload(main)
    from app.admin import add_user
    with TestClient(main.app) as client:
        add_user('alice','long-password-123')
        add_user('bob','another-password-123')
        client.headers['X-Studio-Request']='1'
        with store.db() as c:
            c.execute('INSERT INTO worker VALUES(1,?,1)',(time.time(),))
        yield client,store

def login(c,name='alice'):
    password='long-password-123' if name=='alice' else 'another-password-123'
    assert c.post('/api/login',json={'username':name,'password':password}).status_code==200

def submit(c,key='key',prompt='A mountain'):
    return c.post('/api/jobs',json={'prompt':prompt,'seed':21},headers={'Idempotency-Key':key})

def test_auth_idempotency_and_quota(studio):
    c,s=studio
    assert c.get('/api/jobs').status_code==401
    login(c)
    first=submit(c)
    assert first.status_code==202
    assert submit(c).json()['id']==first.json()['id']
    assert submit(c,prompt='different').status_code==409
    assert submit(c,'new').status_code==429
    assert submit(c,'blank',' ').status_code==422
    c.post('/api/logout')
    assert c.get('/api/jobs').status_code==401

def test_isolation_share_revoke_delete(studio):
    c,s=studio
    login(c)
    job=submit(c).json()['id']
    with s.db() as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE id=?",(job,))
    (s.DATA/'images'/f'{job}.png').write_bytes(b'test-image')
    url=c.post(f'/api/jobs/{job}/share').json()['path']
    login(c,'bob')
    assert c.get(f'/api/jobs/{job}/image').status_code==404
    assert c.delete(f'/api/jobs/{job}').status_code==404
    assert c.get(url).status_code==200
    login(c)
    assert c.delete(f'/api/jobs/{job}/share').status_code==200
    assert c.get(url).status_code==404
    assert c.delete(f'/api/jobs/{job}').status_code==200
    assert c.get(f'/api/jobs/{job}/image').status_code==404

def test_offline_csrf_and_rate_limit(studio):
    c,s=studio
    login(c)
    with s.db() as db:
        db.execute('UPDATE worker SET ready=0')
    assert submit(c).status_code==503
    assert c.post('/api/logout',headers={'Origin':'https://evil.invalid'}).status_code==403
    for _ in range(10):
        c.post('/api/login',json={'username':'alice','password':'wrong'})
    assert c.post('/api/login',json={'username':'alice','password':'wrong'}).status_code==429

def test_recovery_and_attempt_fencing(studio):
    c,s=studio
    import app.worker as w
    importlib.reload(w)
    login(c)
    job=submit(c).json()['id']
    old=w.claim()
    w.recover()
    new=w.claim()
    assert new['attempt']==old['attempt']+1
    w.finish(old,'failed','stale')
    assert c.get('/api/jobs').json()[0]['status']=='running'
    w.finish(new,'failed','test failure')
    assert c.get('/api/jobs').json()[0]['status']=='failed'

def test_static_page(studio):
    c,_=studio
    assert c.get('/').status_code==200
    assert c.get('/app.js').status_code==200
    assert 'frame-ancestors' in c.get('/').headers['content-security-policy']

def test_concurrent_submissions_have_one_slot(studio):
    from concurrent.futures import ThreadPoolExecutor
    c,_=studio
    login(c)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=list(pool.map(lambda key:submit(c,key).status_code,['one','two']))
    assert sorted(codes)==[202,429]
    assert len(c.get('/api/jobs').json())==1

def test_daily_limit_and_expired_session(studio):
    c,s=studio
    login(c)
    for i in range(10):
        result=submit(c,str(i))
        assert result.status_code==202
        with s.db() as db:
            db.execute("UPDATE jobs SET status='failed' WHERE id=?",(result.json()['id'],))
    assert submit(c,'eleven').status_code==429
    with s.db() as db:
        db.execute('UPDATE sessions SET expires=0')
    assert c.get('/api/jobs').status_code==401
