import argparse
import getpass
import hashlib
import secrets
from .store import db, init

def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()

def add_user(name, password):
    if not name or len(name) > 64 or len(password) < 12:
        raise ValueError('帳號須為 1–64 字元，密碼至少 12 字元')
    salt = secrets.token_hex(16)
    with db() as c:
        c.execute('INSERT INTO users VALUES(?,?,?)', (name, salt, password_hash(password, salt)))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='建立示範帳戶；密碼不進入 shell history')
    parser.add_argument('username')
    args = parser.parse_args()
    init()
    password = getpass.getpass('Password (12+ characters): ')
    if password != getpass.getpass('Repeat password: '):
        raise SystemExit('密碼不一致')
    add_user(args.username, password)
    print('帳戶已建立')
