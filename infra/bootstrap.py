"""Runs on EC2 via user-data. Secrets never appear in user-data or shell arguments."""
import base64
import json
import os
import subprocess
import time
from pathlib import Path
import boto3

c=json.loads(Path('/opt/studio/config.json').read_text())
session=boto3.Session(region_name=c['region'])
ssm=session.client('ssm')
def secret(name): return ssm.get_parameter(Name=c['secret_prefix']+'/'+name,WithDecryption=True)['Parameter']['Value']
env={'AWS_REGION':c['region'],'QUEUE_URL':c['queue'],'STAGING_BUCKET':c['staging'],
     'WORKER_TOKEN':secret('worker-token'),'DATA_DIR':'/data'}
if c['role']=='api':
    env.update(DB_HOST=c['db_host'],DB_USER=c['db_user'],DB_NAME='studio',DB_PASSWORD=secret('db-password'),
               DB_SSL_CA='/certs/global-bundle.pem',PUBLISHED_BUCKET=c['published'],DLQ_URL=c['dlq'],
               COOKIE_SECURE='1',PUBLIC_ORIGIN=c['public'],ORIGIN_SECRET=secret('origin-secret'))
    try:
        member_auth=json.loads(secret('member-auth'))
    except ssm.exceptions.ParameterNotFound:
        member_auth={}
    if 'GOOGLE_CLIENT_ID' in member_auth:
        client_id = member_auth['GOOGLE_CLIENT_ID']
        if not isinstance(client_id, str) or any(char in client_id for char in ('\n', '\r', '\0')):
            raise ValueError('Invalid member-auth setting: GOOGLE_CLIENT_ID')
        env['GOOGLE_CLIENT_ID'] = client_id
else: env.update(BACKEND_URL=c['backend'],HF_HOME='/models',CPU_THREADS='2')
path=Path('/opt/studio/runtime.env')
fd=os.open(path,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600)
with os.fdopen(fd,'w') as f: f.write('\n'.join(k+'='+v for k,v in env.items())+'\n')
auth=session.client('ecr').get_authorization_token()['authorizationData'][0]
user,password=base64.b64decode(auth['authorizationToken']).decode().split(':',1)
subprocess.run(['docker','login','--username',user,'--password-stdin',auth['proxyEndpoint']],input=password.encode(),check=True,stdout=subprocess.DEVNULL)
image=c['repo']+':'+c['release']
for attempt in range(4):
    # A failed layer download can include a temporary signed URL in Docker's stderr.
    pull = subprocess.run(['docker','pull',image],stderr=subprocess.DEVNULL)
    if pull.returncode == 0:
        break
    if attempt == 3:
        raise RuntimeError('ECR pull failed after 4 attempts. Check NAT, ECR access and the image tag.')
    print('ECR download interrupted, retrying', flush=True)
    time.sleep(5 * 2**attempt)
Path('/opt/studio/certs').mkdir(exist_ok=True)
if c['role']=='api': subprocess.run(['curl','--fail','--retry','3','--proto','=https','-o','/opt/studio/certs/global-bundle.pem','https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem'],check=True)
subprocess.run(['docker','rm','-f','studio'],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
args=['docker','run','-d','--name','studio','--restart','unless-stopped','--env-file',str(path),
      '--log-driver','awslogs','--log-opt','awslogs-region='+c['region'],'--log-opt','awslogs-group='+c['log_group'],
      '--log-opt','awslogs-stream='+c['role']+'-'+os.uname().nodename,
      '-v','studio-data:/data','-v','model-cache:/models']
if c['role']=='api': args+=['-p','8000:8000','-v','/opt/studio/certs:/certs:ro',image]
else: args += [image,'python','-m','app.cloud_worker']
subprocess.run(args,check=True)
