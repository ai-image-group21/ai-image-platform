"""Real MySQL integration, enabled explicitly by CI/service config."""
import os
import uuid
import pytest

@pytest.mark.skipif(not os.getenv('TEST_MYSQL_HOST'),reason='No real MySQL service configured')
def test_mysql_transactions_and_legacy_query_contract(monkeypatch):
    monkeypatch.setenv('DB_HOST',os.environ['TEST_MYSQL_HOST'])
    monkeypatch.setenv('DB_USER',os.getenv('TEST_MYSQL_USER','root'))
    monkeypatch.setenv('DB_PASSWORD',os.environ['TEST_MYSQL_PASSWORD'])
    monkeypatch.setenv('DB_NAME','studio')
    from app.mysql_store import init_mysql,database
    init_mysql();name='test-'+uuid.uuid4().hex
    with database() as c:
        c.execute('INSERT INTO users VALUES(?,?,?)',(name,'salt','hash'))
        c.execute('INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1',(name,123))
        c.execute('INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1',(name,123))
        assert c.execute('SELECT count FROM login_attempts WHERE key=?',(name,)).fetchone()['count']==2
    with pytest.raises(ValueError):
        with database() as c:
            c.execute('DELETE FROM users WHERE name=?',(name,));raise ValueError('rollback')
    with database() as c:
        assert c.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone()['name']==name
        c.execute('DELETE FROM users WHERE name=?',(name,))
        c.execute('DELETE FROM login_attempts WHERE key=?',(name,))
