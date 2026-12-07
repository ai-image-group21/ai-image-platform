from app.mysql_store import Connection

def test_mysql_reserved_columns_and_parameter_binding():
    calls=[]
    class Cursor:
        def execute(self,sql,params): calls.append((sql,params))
    class Raw:
        def cursor(self): return Cursor()
    c=Connection(Raw())
    c.execute('CREATE TABLE login_attempts(`key` VARCHAR(64),until DOUBLE)')
    assert calls[-1][0]=='CREATE TABLE login_attempts(`key` VARCHAR(64),`until` DOUBLE)'
    c.execute('DELETE FROM login_attempts WHERE until<? AND key=?',(100,'untrusted?value'))
    assert calls[-1]==('DELETE FROM login_attempts WHERE `until`<%s AND `key`=%s',(100,'untrusted?value'))
    c.execute('INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1',('a',100))
    assert 'ON DUPLICATE KEY UPDATE' in calls[-1][0]
