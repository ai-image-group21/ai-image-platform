"""Explicit AWS deployment entry point. No cloud changes on import/preflight."""
import argparse
import base64
import hashlib
from functools import cached_property
import json
import secrets
import subprocess
import time
import urllib.request
from pathlib import Path
import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound
from infra.build_template import build, add_http_gateway

ROOT=Path(__file__).resolve().parent

def new_secret(name):
    # RDS MySQL accepts 8–41 characters. 24 random bytes encode to 32 characters.
    return secrets.token_urlsafe(24 if name == 'db-password' else 36)

def run(args,**kwargs): return subprocess.run(args,cwd=ROOT,check=True,**kwargs)

class Deploy:
    def __init__(self,config):
        # Configs saved for the previous, public ALB can still be used.
        legacy = {'PublicSubnets', 'OriginDomain', 'CertificateArn'}
        self.c = {**config, 'parameters': {k:v for k,v in config['parameters'].items() if k not in legacy}}
        self.session=boto3.Session(profile_name=config.get('profile'),region_name=config['region'])
        self.cf=self.session.client('cloudformation')
        self.name=config['stack']
        self.private_only = config.get('private_only') is True
        if self.private_only and self.http_api:
            raise ValueError('Set private_only to false before enabling http_api')
    @property
    def http_api(self):
        return self.c.get('http_api') is True
    def template(self):
        return build(private_only=self.private_only, http_api=self.http_api)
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

    def check_lab(self):
        """Read-only inventory before choosing a VPC, profile and instance types."""
        self.verify_account()
        print(f"帳號核對成功，末四碼 {self.c['account'][-4:]}，區域 {self.c['region']}")
        checks = [
            ('VPC', lambda: [v['VpcId'] for v in self.client('ec2').describe_vpcs()['Vpcs']]),
            ('AZ', lambda: [f"{z['ZoneName']} ({z['ZoneId']})" for z in
                self.client('ec2').describe_availability_zones()['AvailabilityZones']
                if z['State'] == 'available']),
            ('EC2 instance profile', lambda: [p['InstanceProfileName'] for p in
                self.client('iam').list_instance_profiles()['InstanceProfiles']]),
            ('RDS MySQL 8.4', lambda: [v['EngineVersion'] for v in
                self.client('rds').describe_db_engine_versions(Engine='mysql')['DBEngineVersions']
                if v['EngineVersion'].startswith('8.4.')]),
            ('CloudFormation', lambda: [(self.stack() or {}).get('StackStatus', '尚未建立專案堆疊')]),
        ]
        if self.http_api:
            checks.extend([
                ('HTTP APIs', lambda: [str(len(self.client('apigatewayv2').get_apis()['Items']))]),
                ('VPC Links', lambda: [str(len(self.client('apigatewayv2').get_vpc_links()['Items']))]),
            ])
        elif not self.c.get('private_only'):
            checks.extend([
                ('CloudFront VPC Origins', lambda: [str(self.client('cloudfront').list_vpc_origins()['VpcOriginList']['Quantity'])]),
                ('CloudFront IPv4 prefix list', lambda: [self.cloudfront_prefix_list]),
            ])
        complete = True
        for label, read in checks:
            try:
                print(label, ', '.join(read()) or '查無結果')
            except (ClientError, BotoCoreError, ValueError) as exc:
                complete = False
                code = exc.response['Error']['Code'] if isinstance(exc, ClientError) else type(exc).__name__
                print(label, '未能確認', code)
        print('僅查詢現況，未建立資源。建立權限、課程限制和剩餘額度仍需另外確認。')
        return complete

    @cached_property
    def cloudfront_prefix_list(self):
        rows=self.client('ec2').describe_managed_prefix_lists(Filters=[{
            'Name':'prefix-list-name', 'Values':['com.amazonaws.global.cloudfront.origin-facing']
        }])['PrefixLists']
        for row in rows:
            if row['OwnerId']=='AWS' and row['AddressFamily']=='IPv4':
                return row['PrefixListId']
        raise ValueError('CloudFront origin-facing IPv4 prefix list unavailable in this region')

    def verify_network(self):
        p = self.c['parameters']
        ec2 = self.client('ec2')
        vpc = p['VpcId']
        gateways = ec2.describe_internet_gateways(Filters=[{'Name':'attachment.vpc-id','Values':[vpc]}])
        if not gateways['InternetGateways']:
            raise ValueError('The lab network requires an internet gateway for NAT egress')
        if not ec2.describe_vpc_attribute(VpcId=vpc, Attribute='enableDnsSupport')['EnableDnsSupport']['Value']:
            raise ValueError('Enable VPC DNS resolution for the worker and internal ALB')
        tables = ec2.describe_route_tables(Filters=[{'Name':'vpc-id','Values':[vpc]}])['RouteTables']
        by_subnet = {}
        main_table = None
        for table in tables:
            for association in table['Associations']:
                if association.get('Main'):
                    main_table = table
                elif 'SubnetId' in association:
                    by_subnet[association['SubnetId']] = table
        for key in ('AppSubnets', 'DatabaseSubnets'):
            ids = p[key].split(',')
            subnets = ec2.describe_subnets(SubnetIds=ids)['Subnets']
            if len(ids)!=len({s['AvailabilityZone'] for s in subnets}) or len(ids)<2:
                raise ValueError(key+' must use distinct availability zones (at least two)')
            for subnet in subnets:
                table = by_subnet.get(subnet['SubnetId'], main_table)
                if subnet['VpcId']!=vpc or not table or subnet['MapPublicIpOnLaunch'] or any(
                    route.get('GatewayId','').startswith('igw-') for route in table['Routes']
                ):
                    raise ValueError(key+' must use private subnets in the selected VPC')
                if key=='AppSubnets':
                    if not self.http_api and not self.c.get('private_only') and subnet.get('AvailabilityZoneId') in {'use1-az3','usw1-az2','apne1-az3','cac1-az3'}:
                        raise ValueError('CloudFront VPC origin unsupported in '+subnet['AvailabilityZoneId'])
                    prefix = int(subnet['CidrBlock'].split('/')[1])
                    if prefix>27 or subnet['AvailableIpAddressCount']<8:
                        raise ValueError('Each ALB subnet needs /27 or larger and at least eight free IPv4 addresses')

    def set_lab_nat(self, enabled):
        if not self.c.get('manage_lab_network'):
            return
        name = self.name + '-network'
        network = self.cf.describe_stacks(StackName=name)['Stacks'][0]
        outputs = {o['OutputKey']:o['OutputValue'] for o in network['Outputs']}
        if any(outputs.get(k) != self.c['parameters'][k] for k in ('VpcId','AppSubnets','DatabaseSubnets')):
            raise ValueError('Network stack does not match this deployment')
        if network['StackStatus'] not in {'CREATE_COMPLETE','UPDATE_COMPLETE','UPDATE_ROLLBACK_COMPLETE'}:
            raise ValueError('Check the network stack status before changing NAT')
        values = {p['ParameterKey']:p['ParameterValue'] for p in network['Parameters']}
        desired = 'true' if enabled else 'false'
        if values['EnableNat'] == desired:
            return
        print('Updating dedicated lab network, EnableNat =', desired, flush=True)
        params = [{'ParameterKey':k,'UsePreviousValue':True} for k in values if k != 'EnableNat']
        params.append({'ParameterKey':'EnableNat','ParameterValue':desired})
        self.cf.update_stack(StackName=name, UsePreviousTemplate=True, Parameters=params)
        self.cf.get_waiter('stack_update_complete').wait(
            StackName=name, WaiterConfig={'Delay':15, 'MaxAttempts':100})

    def preflight(self):
        account=self.client('sts').get_caller_identity()['Account']
        if account!=self.c['account']: raise ValueError('AWS account differs from config; refusing deployment')
        p=self.c['parameters']
        required=set(build()['Parameters'])-{'Release','EnableCompute','OriginSecret','CloudFrontPrefixListId','WorkerMax'}
        missing=required-set(p)
        if missing: raise ValueError('Missing parameters: '+','.join(sorted(missing)))
        if int(p['BackendCount'])>int(p['BackendMax']): raise ValueError('BackendCount exceeds BackendMax')
        if not self.c.get('lab_eligibility_confirmed'): raise ValueError('Confirm Lab allowed services/roles and CPU model benchmark first')
        budget=self.c['budget']
        if min(budget['remaining'],budget['hourly_estimate'],budget['hours'])<=0 or budget['hourly_estimate']*budget['hours']>budget['remaining']:
            raise ValueError('Missing/insufficient budget estimate; include ALB/RDS/EBS/network/ECR costs')
        ec2=self.client('ec2')
        self.verify_network()
        if self.http_api:
            api = self.client('apigatewayv2')
            api.get_apis(MaxResults='5')
            api.get_vpc_links(MaxResults='5')
        elif not self.private_only:
            print('CloudFront IPv4 prefix list:', self.cloudfront_prefix_list)
        types=ec2.describe_instance_types(InstanceTypes=list({p['BackendType'],p['WorkerType']}))['InstanceTypes']
        if any(t.get('GpuInfo') or 'x86_64' not in t['ProcessorInfo']['SupportedArchitectures'] for t in types): raise ValueError('Only x86 CPU instance types supported')
        image=ec2.describe_images(ImageIds=[p['ImageId']])['Images']
        if not image or image[0]['Architecture']!='x86_64': raise ValueError('AMI must be x86_64')
        options=self.client('rds').describe_orderable_db_instance_options(Engine='mysql',EngineVersion=p['MySQLEngineVersion'],DBInstanceClass=p['DatabaseClass'])['OrderableDBInstanceOptions']
        if not options: raise ValueError('MySQL engine version / class unavailable in this region')
        self.client('iam').get_instance_profile(InstanceProfileName=p['InstanceProfile'])
        self.cf.validate_template(TemplateBody=json.dumps(self.template()))
        print('Read checks passed. Resource creation, egress and inference require live verification.')
    def secrets(self,create=False):
        prefix=self.c['parameters']['SecretPrefix'];ssm=self.client('ssm')
        for name in ('db-password','worker-token','origin-secret'):
            try:
                current = ssm.get_parameter(Name=prefix+'/'+name,WithDecryption=True)['Parameter']['Value']
                if name == 'db-password' and not 8 <= len(current) <= 41:
                    raise ValueError('RDS MySQL requires an 8–41 character password. Check the existing SSM parameter.')
            except ssm.exceptions.ParameterNotFound:
                if not create: raise ValueError('Existing stack secret missing: '+name+'; restore it instead of silently rotating')
                value=new_secret(name)
                ssm.put_parameter(Name=prefix+'/'+name,Value=value,Type='SecureString',Overwrite=False)
        return ssm.get_parameter(Name=prefix+'/origin-secret',WithDecryption=True)['Parameter']['Value']

    def connect(self):
        """Add the HTTP API to an existing private release without republishing images."""
        if not self.http_api:
            raise ValueError('connect requires http_api=true and private_only=false')
        self.preflight()
        stack = self.stack()
        if not stack or stack['StackStatus'] not in {'CREATE_COMPLETE','UPDATE_COMPLETE','UPDATE_ROLLBACK_COMPLETE'}:
            raise ValueError('Expected a stable, deployed private stack')
        outputs = {o['OutputKey'] for o in stack.get('Outputs', [])}
        if 'HttpApiId' in outputs:
            return self.status()
        params = {p['ParameterKey']:p['ParameterValue'] for p in stack['Parameters']}
        if 'Website' in outputs or params.get('EnableCompute') != 'true':
            raise ValueError('Expected a private stack with compute enabled')
        for key, value in self.c['parameters'].items():
            if params.get(key) != str(value):
                raise ValueError('Local setting differs from stack: '+key)
        if not self.status():
            raise ValueError('Resume the private stack and wait for healthy targets first')
        current = self.cf.get_template(StackName=self.name, TemplateStage='Original')['TemplateBody']
        template = add_http_gateway(current)
        self.cf.validate_template(TemplateBody=json.dumps(template))
        values = [{'ParameterKey':k,'UsePreviousValue':True} for k in params]
        values.append({'ParameterKey':'OriginSecret','ParameterValue':self.secrets()})
        self.cf.update_stack(StackName=self.name, TemplateBody=json.dumps(template), Parameters=values)
        self.cf.get_waiter('stack_update_complete').wait(
            StackName=self.name, WaiterConfig={'Delay':15,'MaxAttempts':160})
        return self.wait_for_application()
    def apply(self,release,compute,origin):
        params={**self.c['parameters'],'Release':release,'EnableCompute':str(compute).lower()}
        if self.http_api:
            params.update(OriginSecret=origin)
        elif not self.private_only:
            params.update(CloudFrontPrefixListId=self.cloudfront_prefix_list, OriginSecret=origin)
        args=dict(StackName=self.name,TemplateBody=json.dumps(self.template()),Parameters=[{'ParameterKey':k,'ParameterValue':str(v)} for k,v in params.items()],Tags=[{'Key':'Project','Value':'ai-image-platform'}])
        exists=self.stack()
        if exists:
            outputs = {o['OutputKey'] for o in exists.get('Outputs',[])}
            if (('DistributionId' in outputs and (self.private_only or self.http_api))
                    or ('HttpApiId' in outputs and not self.http_api)):
                raise ValueError('Refusing to remove a live endpoint. Check http_api and private_only.')
            try: self.cf.update_stack(**args)
            except ClientError as e:
                if 'No updates are to be performed' in str(e): return
                raise
        else: self.cf.create_stack(**args,OnFailure='ROLLBACK',RetainExceptOnCreate=True)
        self.cf.get_waiter('stack_update_complete' if exists else 'stack_create_complete').wait(StackName=self.name,WaiterConfig={'Delay':30,'MaxAttempts':180})
    def build_images(self, release):
        sources=sorted([*(ROOT/'app').glob('*.py'),*(ROOT/'web').glob('*'),ROOT/'Dockerfile',ROOT/'requirements.txt',ROOT/'requirements-model.txt',ROOT/'benchmark.py'])
        digest=hashlib.sha256()
        for file in sources: digest.update(file.relative_to(ROOT).as_posix().encode()+b'\0'+file.read_bytes())
        source_tag='src-'+digest.hexdigest()
        # Build before creating any chargeable cloud resources.
        for target in ('api','worker'): run(['docker','build','--platform','linux/amd64','--target',target,'-t','studio-'+target+':'+release,'.'])
        return source_tag

    def publish_images(self, release, source_tag, out):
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

    def deploy(self,release):
        self.preflight()
        source_tag=self.build_images(release)
        prior=self.stack()
        origin=self.secrets(create=not bool(prior))
        previous=next((p['ParameterValue'] for p in prior['Parameters'] if p['ParameterKey']=='Release'),None) if prior else None
        if previous==release:
            record=ROOT/'.deployment'/(self.name+'.json')
            previous=json.loads(record.read_text())['previous'] if record.exists() else None
        if not prior: self.apply(release,False,origin)
        self.publish_images(release,source_tag,self.outputs())
        self.set_lab_nat(True)
        self.apply(release,True,origin)
        if not self.private_only and not self.http_api:
            self.client('cloudfront').create_invalidation(DistributionId=self.outputs()['DistributionId'],InvalidationBatch={'Paths':{'Quantity':1,'Items':['/*']},'CallerReference':str(time.time_ns())})
        manifest={'release':release,'previous':previous,'outputs':self.outputs()}
        directory=ROOT/'.deployment';directory.mkdir(exist_ok=True)
        (directory/(self.name+'.json')).write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        if self.private_only:
            print('Private stack updated. Check target health and worker heartbeat before connecting CloudFront.')
        elif not self.wait_for_application(): raise SystemExit(2)

    @staticmethod
    def application_ready(website):
        try:
            with urllib.request.urlopen(website+'/api/health',timeout=15) as response:
                health=json.load(response)
            print('Application health:',health)
            return health.get('api')=='ok' and health.get('workerReady') is True
        except (OSError,ValueError) as exc:
            print('Application not ready:',type(exc).__name__)
            return False

    def wait_for_application(self):
        website=self.outputs()['Website']
        print('Website:',website)
        print('Waiting up to 40 minutes for backend startup and the first CPU model download.')
        deadline=time.monotonic()+2400
        while time.monotonic()<deadline:
            if self.application_ready(website):
                return True
            time.sleep(30)
        print('Check the public endpoint, private integration, target health and worker logs, then run status again.')
        return False

    def status(self):
        stack=self.stack()
        if not stack:
            print('Stack does not exist')
            return False
        print('Stack:',stack['StackStatus'])
        outputs={item['OutputKey']:item['OutputValue'] for item in stack.get('Outputs',[])}
        print(json.dumps(outputs,indent=2))
        if stack['StackStatus'] not in {'CREATE_COMPLETE','UPDATE_COMPLETE'}:
            return False
        if 'Website' not in outputs:
            resources = {r['LogicalResourceId']:r['PhysicalResourceId'] for r in
                         self.cf.describe_stack_resources(StackName=self.name)['StackResources']}
            print('Private stage. Public endpoint pending.')
            if not {'ApiGroup','WorkerGroup'} <= resources.keys():
                print('Compute pending.')
                return False
            targets = self.client('elbv2').describe_target_health(
                TargetGroupArn=resources['PrivateTargets'])['TargetHealthDescriptions']
            healthy = sum(t['TargetHealth']['State']=='healthy' for t in targets)
            group = self.client('autoscaling').describe_auto_scaling_groups(
                AutoScalingGroupNames=[resources['WorkerGroup']])['AutoScalingGroups'][0]
            workers = sum(i['LifecycleState']=='InService' for i in group['Instances'])
            print('Healthy API targets:', healthy, 'Worker EC2 in service:', workers)
            print('Check /api/health from the VPC to confirm model readiness.')
            return healthy >= int(self.c['parameters']['BackendCount']) and workers >= 1
        return self.application_ready(outputs['Website'])

    def scale(self,resume):
        resources=self.cf.describe_stack_resources(StackName=self.name)['StackResources']
        groups={r['LogicalResourceId']:r['PhysicalResourceId'] for r in resources if r['ResourceType']=='AWS::AutoScaling::AutoScalingGroup'}
        database=self.outputs()['DatabaseId'];rds=self.client('rds')
        state=rds.describe_db_instances(DBInstanceIdentifier=database)['DBInstances'][0]['DBInstanceStatus']
        if resume:
            self.set_lab_nat(True)
            if state=='stopped': rds.start_db_instance(DBInstanceIdentifier=database)
            rds.get_waiter('db_instance_available').wait(DBInstanceIdentifier=database,WaiterConfig={'Delay':30,'MaxAttempts':120})
        # Respect the deployed caps even if another team member resumes from an old lab.json.
        caps = {p['ParameterKey']:p['ParameterValue'] for p in self.stack()['Parameters']} if resume else {}
        for name,group in groups.items():
            minimum = int(caps.get('BackendCount',1)) if name=='ApiGroup' else 1
            maximum = int(caps.get('BackendMax' if name=='ApiGroup' else 'WorkerMax',1))
            asg = self.client('autoscaling')
            current = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[group])['AutoScalingGroups'][0]
            desired = max(minimum, min(maximum, current['DesiredCapacity']))
            asg.update_auto_scaling_group(AutoScalingGroupName=group, MinSize=minimum if resume else 0,
                MaxSize=maximum if resume else 0, DesiredCapacity=desired if resume else 0)
        if not resume:
            if state=='available': rds.stop_db_instance(DBInstanceIdentifier=database)
            self.set_lab_nat(False)
        print('Compute resumed' if resume else 'Compute set to zero; RDS stop requested. ALB, storage and other resources still charge; RDS can auto-restart after 7 days.')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['check-lab','preflight','connect','deploy','status','stop','resume','rollback','destroy'])
    p.add_argument('--config',default='lab.json');p.add_argument('--release');p.add_argument('--confirm',action='store_true')
    args=p.parse_args()
    config=json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
    if args.command=='check-lab':
        try:
            if not Deploy(config).check_lab(): raise SystemExit(2)
        except (ProfileNotFound, NoCredentialsError):
            p.error('找不到 Lab 憑證。請依部署文件設定 ~/.aws/credentials 的 ['+config.get('profile','default')+']。')
        except ClientError as exc:
            p.error('無法確認登入身分，請檢查 Lab 是否啟動及三項臨時憑證。'+exc.response['Error']['Code'])
        except BotoCoreError as exc:
            p.error('請檢查憑證檔格式與網路連線。'+type(exc).__name__)
        except ValueError:
            p.error('帳號不符，已停止。請核對 lab.json 和課程頁上的 AWS 帳號。')
        return
    d=Deploy(config)
    d.verify_account()
    if args.command=='preflight': d.preflight()
    elif args.command=='connect':
        if not d.connect(): raise SystemExit(2)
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
        if not d.private_only and not d.http_api:
            d.client('cloudfront').create_invalidation(DistributionId=d.outputs()['DistributionId'],InvalidationBatch={'Paths':{'Quantity':1,'Items':['/*']},'CallerReference':str(time.time_ns())})
        if not d.status(): raise SystemExit(2)
    else:
        print('Preview: delete stack',d.name,'; S3/ECR retained; RDS snapshot retained; SSM secrets retained. Costs remain.')
        if args.confirm: d.cf.delete_stack(StackName=d.name)

if __name__=='__main__': main()
