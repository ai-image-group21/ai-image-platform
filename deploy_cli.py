"""Local/EC2 Compose operations. Does not provision AWS resources implicitly."""
import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def run(*args):
    return subprocess.run(list(args), cwd=ROOT, check=True)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['preflight','deploy','status','stop','resume','logs','destroy'])
    p.add_argument('--delete-data', action='store_true')
    p.add_argument('--confirm', action='store_true')
    args = p.parse_args()
    if args.command == 'preflight':
        print('Docker:', shutil.which('docker') or '未安裝')
        if not shutil.which('docker'):
            return 1
        run('docker','compose','version')
        run('docker','info','--format','{{.OSType}} / {{.Architecture}} / RAM={{.MemTotal}}')
        run('docker','compose','config','--quiet')
        print('AWS 權限、Lab 預算、機型與 CPU 性能：尚未驗證。這不是雲端部署許可。')
    elif args.command == 'deploy':
        run('docker','compose','build')
        run('docker','compose','up','-d')
        print('服務已啟動；模型首次下載可能較久。執行 status 確認 workerReady。')
    elif args.command == 'status':
        run('docker','compose','ps')
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=5) as r:
                state=json.load(r)
            print(json.dumps(state,ensure_ascii=False,indent=2))
            return 0 if state['workerReady'] else 2
        except OSError as exc:
            print('API 無法連線:',type(exc).__name__)
            return 2
    elif args.command == 'stop':
        run('docker','compose','stop')
        print('容器停止。EC2 本身仍運行！請再停止 EC2；EBS、模型及資料卷保留並可能計費。')
    elif args.command == 'resume':
        run('docker','compose','up','-d')
    elif args.command == 'logs':
        run('docker','compose','logs','--tail','100','worker')
    else:
        print('範圍：此目錄 Compose 的容器／網路；資料卷'+('將刪除，無法還原' if args.delete_data else '保留'))
        if not args.confirm:
            print('僅預覽。執行時加 --confirm；刪資料另加 --delete-data。')
            return 0
        command=['docker','compose','down']
        if args.delete_data:
            command.append('--volumes')
        run(*command)
        print('此命令不會刪除 EC2、EBS 或 CloudFormation stack，須依部署指南清理。')
    return 0

if __name__=='__main__':
    try:
        sys.exit(main())
    except (subprocess.CalledProcessError,FileNotFoundError) as exc:
        print('操作失敗:',exc, file=sys.stderr)
        sys.exit(1)
