"""Generate the reviewed CloudFormation template; no AWS calls."""
import json
from pathlib import Path
R=lambda name:{'Ref':name}
G=lambda name,attr:{'Fn::GetAtt':[name,attr]}
S=lambda value:{'Fn::Sub':value}

def build():
    p={
      'VpcId':{'Type':'AWS::EC2::VPC::Id'},
      'CloudFrontPrefixListId':{'Type':'String','Description':'Regional AWS-managed CloudFront origin-facing IPv4 prefix list (resolved by CLI)'},
      'AppSubnets':{'Type':'List<AWS::EC2::Subnet::Id>','Description':'Two private app subnets with existing outbound access (ECR, S3, SQS, SSM, apt, Hugging Face)'},
      'DatabaseSubnets':{'Type':'List<AWS::EC2::Subnet::Id>','Description':'Two private DB subnets in different AZs'},
      'ImageId':{'Type':'AWS::EC2::Image::Id','Description':'Ubuntu 24.04 amd64 with SSM agent'},
      'BackendType':{'Type':'String'},'WorkerType':{'Type':'String'},'DatabaseClass':{'Type':'String'},
      'InstanceProfile':{'Type':'String','Description':'Existing Lab EC2 instance profile name'},
      'SecretPrefix':{'Type':'String','AllowedPattern':'/[a-zA-Z0-9/_-]+'},
      'OriginSecret':{'Type':'String','NoEcho':True,'MinLength':32},
      'DbUser':{'Type':'String','Default':'studioadmin','AllowedPattern':'[a-zA-Z][a-zA-Z0-9]*'},
      'Release':{'Type':'String','Default':'bootstrap','AllowedPattern':'[a-zA-Z0-9_.-]+'},
      'EnableCompute':{'Type':'String','Default':'false','AllowedValues':['true','false']},
      'BackendCount':{'Type':'Number','Default':2,'MinValue':1,'MaxValue':2},
      'BackendMax':{'Type':'Number','Default':2,'MinValue':1,'MaxValue':4},
      'MultiAZ':{'Type':'String','Default':'false','AllowedValues':['true','false']},
      'MySQLEngineVersion':{'Type':'String','Default':'8.4','Description':'Confirm supported MySQL version and DB class in this Lab region'}
    }
    res={}
    def add(name,kind,props,**other): res[name]={'Type':'AWS::'+kind,'Properties':props,**other}
    def sg(name,description): add(name,'EC2::SecurityGroup',{'GroupDescription':description,'VpcId':R('VpcId')})
    sg('AlbSG','Private ALB from CloudFront and worker');sg('BackendSG','API from ALB only');sg('WorkerSG','CPU worker no inbound');sg('DatabaseSG','MySQL only from backend')
    for name,group,port,source in [('CloudFront','AlbSG',80,{'SourcePrefixListId':R('CloudFrontPrefixListId')}),('Worker','AlbSG',8080,{'SourceSecurityGroupId':R('WorkerSG')}),('Api','BackendSG',8000,{'SourceSecurityGroupId':R('AlbSG')}),('Db','DatabaseSG',3306,{'SourceSecurityGroupId':R('BackendSG')})]:
        add(name+'Ingress','EC2::SecurityGroupIngress',{'GroupId':R(group),'IpProtocol':'tcp','FromPort':port,'ToPort':port,**source})
    for name in ['Frontend','Staging','Published']:
        props={'PublicAccessBlockConfiguration':{'BlockPublicAcls':True,'BlockPublicPolicy':True,'IgnorePublicAcls':True,'RestrictPublicBuckets':True},'BucketEncryption':{'ServerSideEncryptionConfiguration':[{'ServerSideEncryptionByDefault':{'SSEAlgorithm':'AES256'}}]}}
        if name!='Frontend': props['LifecycleConfiguration']={'Rules':[{'Id':'expire','Status':'Enabled','ExpirationInDays':7,'AbortIncompleteMultipartUpload':{'DaysAfterInitiation':1}}]}
        add(name,'S3::Bucket',props,DeletionPolicy='Retain',UpdateReplacePolicy='Retain')
    add('DeadLetters','SQS::Queue',{'MessageRetentionPeriod':1209600,'SqsManagedSseEnabled':True})
    add('Jobs','SQS::Queue',{'VisibilityTimeout':120,'MessageRetentionPeriod':1209600,'SqsManagedSseEnabled':True,'RedrivePolicy':{'deadLetterTargetArn':G('DeadLetters','Arn'),'maxReceiveCount':5}})
    add('DbSubnets','RDS::DBSubnetGroup',{'DBSubnetGroupDescription':'Private database subnets','SubnetIds':R('DatabaseSubnets')})
    add('Database','RDS::DBInstance',{'Engine':'mysql','EngineVersion':R('MySQLEngineVersion'),'DBInstanceClass':R('DatabaseClass'),'AllocatedStorage':'20','StorageType':'gp3','StorageEncrypted':True,'DBName':'studio','MasterUsername':R('DbUser'),'MasterUserPassword':S('{{resolve:ssm-secure:${SecretPrefix}/db-password}}'),'DBSubnetGroupName':R('DbSubnets'),'VPCSecurityGroups':[R('DatabaseSG')],'PubliclyAccessible':False,'MultiAZ':{'Fn::Equals':[R('MultiAZ'),'true']},'BackupRetentionPeriod':1,'AutoMinorVersionUpgrade':True,'CopyTagsToSnapshot':True},DeletionPolicy='Snapshot',UpdateReplacePolicy='Snapshot')
    # Fn::Equals is only valid in Conditions, not directly in resource properties.
    res['Database']['Properties']['MultiAZ']={'Fn::If':['UseMultiAZ',True,False]}
    for name in ['ApiRepo','WorkerRepo']:
        add(name,'ECR::Repository',{'ImageTagMutability':'IMMUTABLE','ImageScanningConfiguration':{'ScanOnPush':False}},DeletionPolicy='Retain',UpdateReplacePolicy='Retain')
    add('Logs','Logs::LogGroup',{'RetentionInDays':7})
    add('Alb','ElasticLoadBalancingV2::LoadBalancer',{'Subnets':R('AppSubnets'),'SecurityGroups':[R('AlbSG')],'Scheme':'internal','Type':'application'})
    add('PrivateTargets','ElasticLoadBalancingV2::TargetGroup',{'VpcId':R('VpcId'),'Protocol':'HTTP','Port':8000,'HealthCheckPath':'/api/health','Matcher':{'HttpCode':'200'},'TargetType':'instance'})
    for listener, port, paths in [('Listener', 80, ['/api/*', '/share/*']),
                                  ('WorkerListener', 8080, ['/internal/*'])]:
        add(listener, 'ElasticLoadBalancingV2::Listener', {
            'LoadBalancerArn': R('Alb'), 'Protocol': 'HTTP', 'Port': port,
            'DefaultActions': [{'Type': 'fixed-response', 'FixedResponseConfig': {'StatusCode': '403'}}],
        })
        add(listener+'Rule', 'ElasticLoadBalancingV2::ListenerRule', {
            'ListenerArn': R(listener), 'Priority': 1,
            'Conditions': [{'Field': 'path-pattern', 'Values': paths}],
            'Actions': [{'Type': 'forward', 'TargetGroupArn': R('PrivateTargets')}],
        })
    add('VpcOrigin', 'CloudFront::VpcOrigin', {'VpcOriginEndpointConfig': {
        'Arn': R('Alb'), 'Name': R('AWS::StackName'), 'HTTPPort': 80,
        'HTTPSPort': 443, 'OriginProtocolPolicy': 'http-only', 'OriginSSLProtocols': ['TLSv1.2'],
    }}, DependsOn=['ListenerRule', 'CloudFrontIngress'])
    add('Oac','CloudFront::OriginAccessControl',{'OriginAccessControlConfig':{'Name':S('${AWS::StackName}-s3'),'OriginAccessControlOriginType':'s3','SigningBehavior':'always','SigningProtocol':'sigv4'}})
    no_cache='4135ea2d-6df8-44a3-9df3-4b5a84be39ad'
    def behavior(path): return {'PathPattern':path,'TargetOriginId':'api','ViewerProtocolPolicy':'redirect-to-https','AllowedMethods':['GET','HEAD','OPTIONS','PUT','PATCH','POST','DELETE'],'CachePolicyId':no_cache,'OriginRequestPolicyId':'b689b0a8-53d0-40ab-baf2-68738e2966ac'}
    add('Distribution','CloudFront::Distribution',{'DistributionConfig':{'Enabled':True,'DefaultRootObject':'index.html','PriceClass':'PriceClass_100','Origins':[{'Id':'web','DomainName':G('Frontend','RegionalDomainName'),'S3OriginConfig':{'OriginAccessIdentity':''},'OriginAccessControlId':R('Oac')},{'Id':'api','DomainName':G('Alb','DNSName'),'VpcOriginConfig':{'VpcOriginId':G('VpcOrigin','Id')},'OriginCustomHeaders':[{'HeaderName':'X-Origin-Secret','HeaderValue':R('OriginSecret')}]}],'DefaultCacheBehavior':{'TargetOriginId':'web','ViewerProtocolPolicy':'redirect-to-https','CachePolicyId':'658327ea-f89d-4fab-a63d-7e88639e58f6','Compress':True},'CacheBehaviors':[behavior('/api/*'),behavior('/share/*')],'ViewerCertificate':{'CloudFrontDefaultCertificate':True}}})
    res['Distribution']['Properties']['DistributionConfig']['Origins'][0]['OriginPath']=S('/releases/${Release}')
    add('FrontendPolicy','S3::BucketPolicy',{'Bucket':R('Frontend'),'PolicyDocument':{'Version':'2012-10-17','Statement':[{'Effect':'Allow','Principal':{'Service':'cloudfront.amazonaws.com'},'Action':'s3:GetObject','Resource':S('${Frontend.Arn}/*'),'Condition':{'StringEquals':{'AWS:SourceArn':S('arn:${AWS::Partition}:cloudfront::${AWS::AccountId}:distribution/${Distribution}')}}}]}})
    for role in ['api','worker']:
        cfg={'role':role,'region':R('AWS::Region'),'secret_prefix':R('SecretPrefix'),'repo':G('ApiRepo' if role=='api' else 'WorkerRepo','RepositoryUri'),'release':R('Release'),'queue':R('Jobs'),'dlq':R('DeadLetters'),'staging':R('Staging'),'published':R('Published'),'backend':S('http://${Alb.DNSName}:8080'),'public':S('https://${Distribution.DomainName}'),'db_host':G('Database','Endpoint.Address'),'db_user':R('DbUser'),'log_group':R('Logs')}
        # JSON encoded via CloudFormation join: every substituted value is a validated AWS identifier / constrained parameter.
        pieces=['#!/bin/bash\nset -euo pipefail\napt-get update\napt-get install -y docker.io python3-boto3 ca-certificates curl\nsystemctl enable --now docker\nmkdir -p /opt/studio\ncat > /opt/studio/config.json <<\'JSON\'\n{']
        for i,(k,v) in enumerate(cfg.items()):
            if i: pieces.append(',')
            pieces.extend([json.dumps(k)+':"',v if isinstance(v,dict) else v,'"'])
        pieces.append('}\nJSON\ncat > /opt/studio/bootstrap.py <<\'PY\'\n'+Path(__file__).with_name('bootstrap.py').read_text(encoding='utf-8')+'\nPY\npython3 /opt/studio/bootstrap.py\n')
        add(role.title()+'Launch','EC2::LaunchTemplate',{'LaunchTemplateData':{'ImageId':R('ImageId'),'InstanceType':R('BackendType' if role=='api' else 'WorkerType'),'IamInstanceProfile':{'Name':R('InstanceProfile')},'SecurityGroupIds':[R('BackendSG' if role=='api' else 'WorkerSG')],'MetadataOptions':{'HttpTokens':'required','HttpPutResponseHopLimit':2},'BlockDeviceMappings':[{'DeviceName':'/dev/sda1','Ebs':{'VolumeSize':40,'VolumeType':'gp3','Encrypted':True,'DeleteOnTermination':True}}],'UserData':{'Fn::Base64':{'Fn::Join':['',pieces]}}}},Condition='Compute')
        props={'VPCZoneIdentifier':R('AppSubnets'),'MinSize':'1','MaxSize':'2' if role=='api' else '1','DesiredCapacity':R('BackendCount') if role=='api' else '1','LaunchTemplate':{'LaunchTemplateId':R(role.title()+'Launch'),'Version':G(role.title()+'Launch','LatestVersionNumber')},'HealthCheckGracePeriod':900,'Tags':[{'Key':'Project','Value':R('AWS::StackName'),'PropagateAtLaunch':True}]}
        if role=='api': props.update(TargetGroupARNs=[R('PrivateTargets')],HealthCheckType='ELB',MinSize=R('BackendCount'),MaxSize=R('BackendMax'))
        add(role.title()+'Group','AutoScaling::AutoScalingGroup',props,Condition='Compute',DependsOn=['ListenerRule','WorkerListenerRule'],UpdatePolicy={'AutoScalingRollingUpdate':{'MinInstancesInService':{'Fn::If':['SingleBackendMax',0,1]} if role=='api' else 0,'MaxBatchSize':1,'PauseTime':'PT15M'}})
    add('ApiScaling','AutoScaling::ScalingPolicy',{'AutoScalingGroupName':R('ApiGroup'),'PolicyType':'TargetTrackingScaling','TargetTrackingConfiguration':{'TargetValue':60,'PredefinedMetricSpecification':{'PredefinedMetricType':'ASGAverageCPUUtilization'}}},Condition='Compute')
    outputs={k:{'Value':v} for k,v in {'Website':S('https://${Distribution.DomainName}'),'PrivateAlbDns':G('Alb','DNSName'),'VpcOriginId':G('VpcOrigin','Id'),'FrontendBucket':R('Frontend'),'StagingBucket':R('Staging'),'PublishedBucket':R('Published'),'QueueUrl':R('Jobs'),'DlqUrl':R('DeadLetters'),'DatabaseId':R('Database'),'ApiRepository':G('ApiRepo','RepositoryUri'),'WorkerRepository':G('WorkerRepo','RepositoryUri'),'DistributionId':R('Distribution')}.items()}
    return {'AWSTemplateFormatVersion':'2010-09-09','Description':'Group21 original architecture adapted to CPU images; existing network and IAM profile','Parameters':p,'Conditions':{'SingleBackendMax':{'Fn::Equals':[R('BackendMax'),'1']},'Compute':{'Fn::Equals':[R('EnableCompute'),'true']},'UseMultiAZ':{'Fn::Equals':[R('MultiAZ'),'true']}},'Resources':res,'Outputs':outputs}

if __name__=='__main__':
    Path(__file__).with_name('stack.json').write_text(json.dumps(build(),indent=2),encoding='utf-8')
