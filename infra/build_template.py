"""Generate the reviewed CloudFormation template; no AWS calls."""
import json
from pathlib import Path
R=lambda name:{'Ref':name}
G=lambda name,attr:{'Fn::GetAtt':[name,attr]}
S=lambda value:{'Fn::Sub':value}

def configure_scaling(template):
    """The API follows CPU. Workers scale on pending SQS work, never on HTTP traffic."""
    resources = template['Resources']
    template['Parameters']['WorkerMax'] = {
        'Type':'Number', 'Default':1, 'AllowedValues':[1,2,3,4],
    }
    template['Conditions']['ElasticWorkers'] = {
        'Fn::And':[{'Condition':'Compute'}, {'Fn::Not':[{'Fn::Equals':[R('WorkerMax'),'1']}]}]
    }
    resources['WorkerGroup']['Properties']['MaxSize'] = R('WorkerMax')
    # Give status requests and preview revalidation headroom during a class demo.
    if 'HttpStage' in resources:
        resources['HttpStage']['Properties']['DefaultRouteSettings'].update(
            ThrottlingRateLimit=80, ThrottlingBurstLimit=160)

    def elastic(name, kind, **props):
        resources[name] = dict(Type='AWS::'+kind, Condition='ElasticWorkers', Properties=props)

    group = R('WorkerGroup')
    elastic('WorkerScaleOut','AutoScaling::ScalingPolicy', AutoScalingGroupName=group,
            PolicyType='StepScaling', AdjustmentType='ChangeInCapacity',
            EstimatedInstanceWarmup=600, MetricAggregationType='Maximum',
            StepAdjustments=[
                dict(MetricIntervalLowerBound=0, MetricIntervalUpperBound=7, ScalingAdjustment=1),
                dict(MetricIntervalLowerBound=7, ScalingAdjustment=3)])
    elastic('WorkerScaleIn','AutoScaling::ScalingPolicy', AutoScalingGroupName=group,
            PolicyType='SimpleScaling', AdjustmentType='ExactCapacity', ScalingAdjustment=1,
            Cooldown=600)
    queue = [dict(Name='QueueName', Value=G('Jobs','QueueName'))]
    def metric(name):
        return dict(Namespace='AWS/SQS', MetricName='ApproximateNumberOfMessages'+name,
                    Dimensions=queue)
    elastic('WorkerBacklog','CloudWatch::Alarm', **metric('Visible'), Statistic='Maximum',
            Period=60, EvaluationPeriods=1, Threshold=3, ComparisonOperator='GreaterThanOrEqualToThreshold',
            TreatMissingData='notBreaching', AlarmActions=[R('WorkerScaleOut')])
    # Only shrink after both the waiting and in-flight counts are continuously zero.
    metrics = [dict(Id=name, ReturnData=False, MetricStat=dict(
        Metric=metric(suffix), Period=60, Stat='Maximum'))
        for name, suffix in [('waiting','Visible'), ('busy','NotVisible')]]
    metrics.append(dict(Id='total', Expression='waiting+busy', ReturnData=True))
    elastic('WorkerIdle','CloudWatch::Alarm', Metrics=metrics, EvaluationPeriods=12,
            DatapointsToAlarm=12, Threshold=1, ComparisonOperator='LessThanThreshold',
            TreatMissingData='notBreaching', AlarmActions=[R('WorkerScaleIn')])
    return template

def add_http_gateway(template):
    """Upgrade a private template in place, keeping the existing CPU worker and data resources."""
    resources = template['Resources']
    if 'Website' in template['Outputs'] or 'OriginSecret' in template['Parameters']:
        raise ValueError('Expected a private stack without a public endpoint')
    public = G('HttpApi', 'ApiEndpoint')
    data = resources['ApiLaunch']['Properties']['LaunchTemplateData']['UserData']['Fn::Base64']['Fn::Join'][1]
    data[data.index('https://pending.invalid')] = public
    # Allow for apt, ECR pull and target health checks before replacing the second node.
    resources['ApiGroup']['UpdatePolicy']['AutoScalingRollingUpdate']['PauseTime'] = 'PT6M'
    resources['PrivateTargets']['Properties'].update(HealthCheckIntervalSeconds=10, HealthyThresholdCount=2)
    template['Parameters']['OriginSecret'] = {'Type':'String', 'NoEcho':True, 'MinLength':32}
    def add(name, kind, **properties):
        if name in resources:
            raise ValueError('Duplicate gateway resource: ' + name)
        resources[name] = {'Type':'AWS::'+kind, 'Properties':properties}

    add('HttpApi','ApiGatewayV2::Api', Name=R('AWS::StackName'), ProtocolType='HTTP')
    add('LinkSG','EC2::SecurityGroup', VpcId=R('VpcId'),
        GroupDescription='HTTP API private link to the internal ALB only',
        SecurityGroupEgress=[dict(IpProtocol='tcp', FromPort=80, ToPort=80,
                                  DestinationSecurityGroupId=R('AlbSG'))])
    add('LinkIngress','EC2::SecurityGroupIngress', GroupId=R('AlbSG'),
        SourceSecurityGroupId=R('LinkSG'), IpProtocol='tcp', FromPort=80, ToPort=80)
    add('HttpLink','ApiGatewayV2::VpcLink', Name=R('AWS::StackName'),
        SecurityGroupIds=[R('LinkSG')], SubnetIds=R('AppSubnets'))
    # Keep the existing /api/* and /share/* rule. Never forward /internal/* on port 80.
    add('WebRule','ElasticLoadBalancingV2::ListenerRule', ListenerArn=R('Listener'), Priority=2,
        Conditions=[{'Field':'path-pattern','PathPatternConfig':{
            'Values':['/','/index.html','/app.js','/style.css','/ridgeline.webp']}}],
        Actions=[{'Type':'forward','TargetGroupArn':R('PrivateTargets')}])
    add('HttpProxy','ApiGatewayV2::Integration', ApiId=R('HttpApi'), IntegrationType='HTTP_PROXY',
        IntegrationMethod='ANY', IntegrationUri=R('Listener'), ConnectionType='VPC_LINK',
        ConnectionId=R('HttpLink'), PayloadFormatVersion='1.0', TimeoutInMillis=29000,
        RequestParameters={'overwrite:path':'$request.path','overwrite:header.X-Origin-Secret':R('OriginSecret')})
    add('HttpRoute','ApiGatewayV2::Route', ApiId=R('HttpApi'), RouteKey='$default',
        Target=S('integrations/${HttpProxy}'))
    add('HttpStage','ApiGatewayV2::Stage', ApiId=R('HttpApi'), StageName='$default', AutoDeploy=True,
        DefaultRouteSettings={'ThrottlingRateLimit':80, 'ThrottlingBurstLimit':160})
    resources['HttpStage']['DependsOn'] = ['HttpRoute','LinkIngress','WebRule']
    template['Outputs']['Website'] = {'Value':public}
    template['Outputs']['HttpApiId'] = {'Value':R('HttpApi')}
    return template

def build(private_only=False, http_api=False):
    if http_api:
        if private_only:
            raise ValueError('Choose private_only or http_api, not both')
        return add_http_gateway(build(private_only=True))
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
        if name != 'Frontend':
            rule = {'Id':'abort-incomplete-uploads','Status':'Enabled','AbortIncompleteMultipartUpload':{'DaysAfterInitiation':1}}
            if name == 'Staging':
                rule.update(Id='expire',ExpirationInDays=7)
            props['LifecycleConfiguration']={'Rules':[rule]}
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
        if private_only:
            # Keep browser writes closed until the HTTPS origin is provisioned.
            cfg['public'] = 'https://pending.invalid'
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
    if private_only:
        for name in ('VpcOrigin', 'Distribution', 'Oac', 'FrontendPolicy', 'CloudFrontIngress'):
            del res[name]
        for name in ('Website', 'VpcOriginId', 'DistributionId'):
            del outputs[name]
        del p['OriginSecret'], p['CloudFrontPrefixListId']
    return configure_scaling({'AWSTemplateFormatVersion':'2010-09-09','Description':'Group21 original architecture adapted to CPU images; existing network and IAM profile','Parameters':p,'Conditions':{'SingleBackendMax':{'Fn::Equals':[R('BackendMax'),'1']},'Compute':{'Fn::Equals':[R('EnableCompute'),'true']},'UseMultiAZ':{'Fn::Equals':[R('MultiAZ'),'true']}},'Resources':res,'Outputs':outputs})

if __name__=='__main__':
    Path(__file__).with_name('stack.json').write_text(json.dumps(build(),indent=2),encoding='utf-8')
