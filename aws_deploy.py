"""Explicit AWS deployment entry point. No cloud changes on import/preflight."""
import argparse
import base64
import hashlib
import json
import secrets
import subprocess
import time
import urllib.request
from pathlib import Path
import boto3
from botocore.exceptions import ClientError
from infra.build_template import build

ROOT=Path(__file__).resolve().parent

def run(args,**kwargs): return subprocess.run(args,cwd=ROOT,check=True,**kwargs)

class Deploy:
    def __init__(self,config):
        self.c=config
        self.session=boto3.Session(profile_name=config.get('profile'),region_name=config['region'])
        self.cf=self.session.client('cloudformation')
        self.name=config['stack']
    def client(self,name): return self.session.client(name)
    def stack(self):
        try: return self.cf.describe_stacks(StackName=self.name)['Stacks'][0]
        except ClientError as e:
            if e.response['Error']['Code']=='ValidationError' and 'does not exist' in str(e): return None
            raise
    def outputs(self): return {x['OutputKey']:x['OutputValue'] for x in (self.stack() or {}).get('Outputs',[])}
    def verify_account(self):
        if self.client('sts').get_caller_identity()['Account']!=self.c['account']:
            raise ValueError('AWS account differs from config; refusing operation')
    def preflight(self):
        account=self.client('sts').get_caller_identity()['Account']
        if account!=self.c['account']: raise ValueError('AWS account differs from config; refusing deployment')
        p=self.c['parameters']
        required=set(build()['Parameters'])-{'Release','EnableCompute','OriginSecret'}
        missing=required-set(p)
        if missing: raise ValueError('Missing parameters: '+','.join(sorted(missing)))
        if int(p['BackendCount'])>int(p['BackendMax']): raise ValueError('BackendCount exceeds BackendMax')
        if not self.c.get('lab_eligibility_confirmed'): raise ValueError('Confirm Lab allowed services/roles and CPU model benchmark first')
        budget=self.c['budget']
        if min(budget['remaining'],budget['hourly_estimate'],budget['hours'])<=0 or budget['hourly_estimate']*budget['hours']>budget['remaining']:
            raise ValueError('Missing/insufficient budget estimate; include ALB/RDS/EBS/network/ECR costs')
        ec2=self.client('ec2')
        for key in ('PublicSubnets','AppSubnets','DatabaseSubnets'):
            subnets=ec2.describe_subnets(SubnetIds=p[key].split(','))['Subnets']
            if len({s['AvailabilityZone'] for s in subnets})<2 or any(s['VpcId']!=p['VpcId'] for s in subnets):
                raise ValueError(key+' must contain two AZs in selected VPC')
        types=ec2.describe_instance_types(InstanceTypes=list({p['BackendType'],p['WorkerType']}))['InstanceTypes']
        if any(t.get('GpuInfo') or 'x86_64' not in t['ProcessorInfo']['SupportedArchitectures'] for t in types): raise ValueError('Only x86 CPU instance types supported')
        cert=self.client('acm').describe_certificate(CertificateArn=p['CertificateArn'])['Certificate']
        if cert['Status']!='ISSUED': raise ValueError('ACM certificate not issued')
        domain=p['OriginDomain'].lower()
        names=[n.lower() for n in cert.get('SubjectAlternativeNames',[])]
        if not any(n==domain or (n.startswith('*.') and domain.endswith(n[1:]) and domain.count('.')==n.count('.')) for n in names):
            raise ValueError('OriginDomain is not covered by ACM certificate')
        image=ec2.describe_images(ImageIds=[p['ImageId']])['Images']
        if not image or image[0]['Architecture']!='x86_64': raise ValueError('AMI must be x86_64')
        options=self.client('rds').describe_orderable_db_instance_options(Engine='mysql',EngineVersion=p['MySQLEngineVersion'],DBInstanceClass=p['DatabaseClass'])['OrderableDBInstanceOptions']
        if not options: raise ValueError('MySQL engine version / class unavailable in this region')
        self.client('iam').get_instance_profile(InstanceProfileName=p['InstanceProfile'])
        self.cf.validate_template(TemplateBody=json.dumps(build()))
        print('Read checks passed. Create/PassRole, DNS, egress, RDS availability and actual inference are NOT proven by these checks.')
    def secrets(self,create=False):
        prefix=self.c['parameters']['SecretPrefix'];ssm=self.client('ssm')
        for name in ('db-password','worker-token','origin-secret'):
            try: ssm.get_parameter(Name=prefix+'/'+name,WithDecryption=True)
            except ssm.exceptions.ParameterNotFound:
                if not create: raise ValueError('Existing stack secret missing: '+name+'; restore it instead of silently rotating')
                value=secrets.token_urlsafe(36)
                ssm.put_parameter(Name=prefix+'/'+name,Value=value,Type='SecureString',Overwrite=False)
        return ssm.get_parameter(Name=prefix+'/origin-secret',WithDecryption=True)['Parameter']['Value']
    def apply(self,release,compute,origin):
        params={**self.c['parameters'],'OriginSecret':origin,'Release':release,'EnableCompute':str(compute).lower()}
        args=dict(StackName=self.name,TemplateBody=json.dumps(build()),Parameters=[{'ParameterKey':k,'ParameterValue':str(v)} for k,v in params.items()],Tags=[{'Key':'Project','Value':'ai-image-platform'}])
        exists=self.stack()
        if exists:
            try: self.cf.update_stack(**args)
            except ClientError as e:
                if 'No updates are to be performed' in str(e): return
                raise
        else: self.cf.create_stack(**args,OnFailure='ROLLBACK')
        self.cf.get_waiter('stack_update_complete' if exists else 'stack_create_complete').wait(StackName=self.name,WaiterConfig={'Delay':30,'MaxAttempts':180})
    def deploy(self,release):
        self.preflight()
        sources=sorted([*(ROOT/'app').glob('*.py'),*(ROOT/'web').glob('*'),ROOT/'Dockerfile',ROOT/'requirements.txt',ROOT/'requirements-model.txt',ROOT/'benchmark.py'])
        digest=hashlib.sha256()
        for file in sources: digest.update(file.relative_to(ROOT).as_posix().encode()+b'\0'+file.read_bytes())
        source_tag='src-'+digest.hexdigest()
        # Build before creating any chargeable cloud resources.
        for target in ('api','worker'): run(['docker','build','--platform','linux/amd64','--target',target,'-t','studio-'+target+':'+release,'.'])
        prior=self.stack()
        origin=self.secrets(create=not bool(prior))
        previous=next((p['ParameterValue'] for p in prior['Parameters'] if p['ParameterKey']=='Release'),None) if prior else None
        if previous==release:
            record=ROOT/'.deployment'/(self.name+'.json')
            previous=json.loads(record.read_text())['previous'] if record.exists() else None
        if not prior: self.apply(release,False,origin)
        out=self.outputs()
        auth=self.client('ecr').get_authorization_token()['authorizationData'][0]
        username,password=base64.b64decode(auth['authorizationToken']).decode().split(':',1)
        run(['docker','login','--username',username,'--password-stdin',auth['proxyEndpoint']],input=password.encode(),stdout=subprocess.DEVNULL)
        for target,key in [('api','ApiRepository'),('worker','WorkerRepository')]:
            destination=out[key]+':'+release
            repository=out[key].split('/',1)[1]
            try:
                existing=self.client('ecr').describe_images(repositoryName=repository,imageIds=[{'imageTag':release}])['imageDetails'][0]
                if source_tag not in existing['imageTags']: raise ValueError('Release already exists with different source; choose a new release')
                print('Reusing immutable image:',destination)
                continue
            except self.client('ecr').exceptions.ImageNotFoundException: pass
            source_image=out[key]+':'+source_tag
            run(['docker','tag','studio-'+target+':'+release,source_image])
            try: self.client('ecr').describe_images(repositoryName=repository,imageIds=[{'imageTag':source_tag}])
            except self.client('ecr').exceptions.ImageNotFoundException: run(['docker','push',source_image])
            # Tag the already stored source manifest, preserving immutable release tags.
            manifest=self.client('ecr').batch_get_image(repositoryName=repository,imageIds=[{'imageTag':source_tag}])['images'][0]['imageManifest']
            self.client('ecr').put_image(repositoryName=repository,imageManifest=manifest,imageTag=release)
        s3=self.client('s3')
        for file in (ROOT/'web').iterdir():
            mime={'.html':'text/html','.css':'text/css','.js':'application/javascript','.webp':'image/webp'}[file.suffix]
            s3.upload_file(str(file),out['FrontendBucket'],'releases/'+release+'/'+file.name,ExtraArgs={'ContentType':mime,'CacheControl':'max-age=300'})
        print('DNS CNAME required:',self.c['parameters']['OriginDomain'],'->',out['AlbDns'])
        self.apply(release,True,origin)
        self.client('cloudfront').create_invalidation(DistributionId=self.outputs()['DistributionId'],InvalidationBatch={'Paths':{'Quantity':1,'Items':['/*']},'CallerReference':str(time.time_ns())})
        manifest={'release':release,'previous':previous,'outputs':self.outputs()}
        directory=ROOT/'.deployment';directory.mkdir(exist_ok=True)
        (directory/(self.name+'.json')).write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        if not self.status(): raise SystemExit(2)
    def status(self):
        stack=self.stack()
        if not stack: print('Stack does not exist');return
        print('Stack:',stack['StackStatus']);print(json.dumps(self.outputs(),indent=2))
        print('Stack completion is NOT application readiness. Verify DNS, target health, /api/health.workerReady and a real generation.')
        try:
            with urllib.request.urlopen(self.outputs()['Website']+'/api/health',timeout=15) as response: health=json.load(response)
            print('Application health:',health)
            return health.get('workerReady',False)
        except Exception as exc:
            print('Application not ready:',type(exc).__name__)
            return False
    def scale(self,resume):
        resources=self.cf.describe_stack_resources(StackName=self.name)['StackResources']
        groups={r['LogicalResourceId']:r['PhysicalResourceId'] for r in resources if r['ResourceType']=='AWS::AutoScaling::AutoScalingGroup'}
        database=self.outputs()['DatabaseId'];rds=self.client('rds')
        state=rds.describe_db_instances(DBInstanceIdentifier=database)['DBInstances'][0]['DBInstanceStatus']
        if resume:
            if state=='stopped': rds.start_db_instance(DBInstanceIdentifier=database)
            rds.get_waiter('db_instance_available').wait(DBInstanceIdentifier=database,WaiterConfig={'Delay':30,'MaxAttempts':120})
        for name,group in groups.items():
            desired=int(self.c['parameters']['BackendCount']) if name=='ApiGroup' else 1
            self.client('autoscaling').update_auto_scaling_group(AutoScalingGroupName=group,MinSize=desired if resume else 0,MaxSize=(int(self.c['parameters']['BackendMax']) if name=='ApiGroup' else 1) if resume else 0,DesiredCapacity=desired if resume else 0)
        if not resume and state=='available': rds.stop_db_instance(DBInstanceIdentifier=database)
        print('Compute resumed' if resume else 'Compute set to zero; RDS stop requested. ALB, storage and other resources still charge; RDS can auto-restart after 7 days.')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['preflight','deploy','status','stop','resume','rollback','destroy'])
    p.add_argument('--config',default='lab.json');p.add_argument('--release');p.add_argument('--confirm',action='store_true')
    args=p.parse_args();d=Deploy(json.loads(Path(args.config).read_text(encoding='utf-8-sig')))
    d.verify_account()
    if args.command=='preflight': d.preflight()
    elif args.command=='status':
        if not d.status(): raise SystemExit(2)
    elif args.command=='deploy':
        if not args.release: p.error('--release is required; use a unique Git commit/tag')
        d.deploy(args.release)
    elif args.command in ('stop','resume'): d.scale(args.command=='resume')
    elif args.command=='rollback':
        manifest=json.loads((ROOT/'.deployment'/(d.name+'.json')).read_text())
        release=args.release or manifest['previous']
        if not release: p.error('No previous release recorded')
        d.apply(release,True,d.secrets())
        d.client('cloudfront').create_invalidation(DistributionId=d.outputs()['DistributionId'],InvalidationBatch={'Paths':{'Quantity':1,'Items':['/*']},'CallerReference':str(time.time_ns())})
        if not d.status(): raise SystemExit(2)
    else:
        print('Preview: delete stack',d.name,'; S3/ECR retained; RDS snapshot retained; SSM secrets retained. Costs remain.')
        if args.confirm: d.cf.delete_stack(StackName=d.name)

if __name__=='__main__': main()
