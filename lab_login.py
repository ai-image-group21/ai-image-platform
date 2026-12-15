"""Import AWS Academy CLI text from stdin without echoing or logging it."""
import configparser
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


PROFILE = 'learner-lab'
KEYS = ('aws_access_key_id', 'aws_secret_access_key', 'aws_session_token')


def parse_lab(text):
    parsed = configparser.RawConfigParser()
    parsed.read_string(text.strip().lstrip('\ufeff'))
    if parsed.sections() not in (['default'], [PROFILE]) or parsed.defaults():
        raise ValueError
    fields = dict(parsed[parsed.sections()[0]])
    if set(fields) != set(KEYS) or not all(re.fullmatch(r'[A-Za-z0-9+/=]+', v) for v in fields.values()):
        raise ValueError
    if not re.fullmatch(r'ASIA[A-Z0-9]{16}', fields['aws_access_key_id']):
        raise ValueError
    return fields


def save_profile(path, fields):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    original = path.read_bytes() if path.exists() else b''
    text = original.decode('utf-8-sig')
    parsed = configparser.RawConfigParser()
    parsed.read_string(text)
    if parsed.has_section(PROFILE):
        if set(parsed[PROFILE]) - set(KEYS):
            raise ValueError
        text, count = re.subn(
            r'(?ms)^\[learner-lab\][ \t]*\r?\n.*?(?=^\[|\Z)', '', text)
        if count != 1:
            raise ValueError
    section = '[learner-lab]\n' + ''.join(f'{k} = {fields[k]}\n' for k in KEYS)
    result = (text.rstrip() + '\n\n' if text.strip() else '') + section
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        tmp_path.write_bytes(result.encode('utf-8'))
        if (path.read_bytes() if path.exists() else b'') != original:
            raise ValueError
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def login(text, config, path):
    if config.get('profile') != PROFILE or config.get('region') != 'us-east-1':
        raise ValueError
    fields = parse_lab(text)
    client = boto3.Session(**fields, region_name=config['region']).client(
        'sts', endpoint_url='https://sts.us-east-1.amazonaws.com',
        config=Config(connect_timeout=5, read_timeout=10, retries={'max_attempts':1}))
    if client.get_caller_identity()['Account'] != config['account']:
        raise SystemExit('AWS 帳號與 lab.json 不符，未寫入。')
    save_profile(path, fields)


def main():
    if sys.stdin.isatty():
        raise SystemExit('請在 PowerShell 執行 Get-Clipboard -Raw | .\\.venv\\Scripts\\python.exe -X utf8 lab_login.py')
    try:
        config = json.loads(Path(__file__).with_name('lab.json').read_text(encoding='utf-8-sig'))
        login(sys.stdin.read(32768), config, Path.home()/'.aws'/'credentials')
    except ClientError as exc:
        code = exc.response['Error']['Code']
        raise SystemExit(f'AWS 未通過身分驗證（{code}），未寫入。請重新取得 Lab 憑證。') from None
    except (KeyError, OSError, ValueError, configparser.Error, BotoCoreError):
        raise SystemExit('匯入失敗。請核對 AWS CLI 完整區塊、lab.json、憑證檔與網路。') from None
    print('AWS 身分核對成功，已更新 [learner-lab]。')


if __name__ == '__main__':
    main()
