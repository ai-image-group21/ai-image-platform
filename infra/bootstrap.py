"""Runs on EC2 via user-data. Secrets never appear in user-data or shell arguments."""
import base64
import json
import os
import subprocess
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
    for key in ('GOOGLE_CLIENT_ID','MAIL_FROM','SMTP_HOST','SMTP_PORT','SMTP_USER','SMTP_PASSWORD'):
        if key in member_auth:
            value=member_auth[key]
            if not isinstance(value,str) or any(char in value for char in ('\n','\r','\0')):
                raise ValueError('Invalid member-auth setting: '+key)
            env[key]=value
else: env.update(BACKEND_URL=c['backend'],HF_HOME='/models',CPU_THREADS='2')
path=Path('/opt/studio/runtime.env')
fd=os.open(path,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600)
with os.fdopen(fd,'w') as f: f.write('\n'.join(k+'='+v for k,v in env.items())+'\n')
auth=session.client('ecr').get_authorization_token()['authorizationData'][0]
user,password=base64.b64decode(auth['authorizationToken']).decode().split(':',1)
subprocess.run(['docker','login','--username',user,'--password-stdin',auth['proxyEndpoint']],input=password.encode(),check=True,stdout=subprocess.DEVNULL)
image=c['repo']+':'+c['release']
subprocess.run(['docker','pull',image],check=True)
Path('/opt/studio/certs').mkdir(exist_ok=True)
if c['role']=='api': subprocess.run(['curl','--fail','--proto','=https','-o','/opt/studio/certs/global-bundle.pem','https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem'],check=True)
subprocess.run(['docker','rm','-f','studio'],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
args=['docker','run','-d','--name','studio','--restart','unless-stopped','--env-file',str(path),
      '--log-driver','awslogs','--log-opt','awslogs-region='+c['region'],'--log-opt','awslogs-group='+c['log_group'],
      '--log-opt','awslogs-stream='+c['role']+'-'+os.uname().nodename,
      '-v','studio-data:/data','-v','model-cache:/models']
if c['role']=='api': args+=['-p','8000:8000','-v','/opt/studio/certs:/certs:ro',image]
else: args += [image,'python','-m','app.cloud_worker']
subprocess.run(args,check=True)
