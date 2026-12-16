from infra.build_template import build
from infra.lab_network import build_network


def test_private_stage_can_later_add_cloudfront_without_replacing_storage():
    private = build(private_only=True)
    full = build()
    resources = private['Resources']
    assert not any(r['Type'].startswith('AWS::CloudFront::') for r in resources.values())
    assert 'Website' not in private['Outputs']
    assert 'FrontendPolicy' not in resources and 'CloudFrontIngress' not in resources
    assert 'https://pending.invalid' in resources['ApiLaunch']['Properties']['LaunchTemplateData']['UserData']['Fn::Base64']['Fn::Join'][1]
    for name in ('Database','Staging','Published','Frontend','ApiRepo','WorkerRepo','Jobs','Logs','Alb'):
        assert resources[name] == full['Resources'][name]


def test_network_keeps_db_isolated_when_nat_is_enabled():
    network = build_network()
    resources = network['Resources']
    assert network['Parameters']['EnableNat']['Default']=='false'
    assert {k for k,v in resources.items() if v.get('Condition')=='Outbound'} == {'Nat','Address','AppDefault'}
    assert resources['AppDefault']['Properties']['NatGatewayId']=={'Ref':'Nat'}
    for zone in ('A','B'):
        assert resources['Database'+zone+'Route']['Properties']['RouteTableId']=={'Ref':'DatabaseRoutes'}
        assert resources['App'+zone]['Properties']['MapPublicIpOnLaunch'] is False
    assert all(r['Properties']['RouteTableId'] != {'Ref':'DatabaseRoutes'}
               for r in resources.values() if r['Type']=='AWS::EC2::Route')

def test_original_architecture_and_database_boundary():
    template=build();resources=template['Resources']
    types=[r['Type'] for r in resources.values()]
    assert 'AWS::RDS::DBInstance' in types
    assert not any('DynamoDB' in t or 'Lambda' in t or 'ApiGateway' in t for t in types)
    assert resources['DbIngress']['Properties']['SourceSecurityGroupId']=={'Ref':'BackendSG'}
    assert resources['Database']['Properties']['PubliclyAccessible'] is False
    assert resources['ApiGroup']['Properties']['MinSize']=={'Ref':'BackendCount'}
    assert resources['WorkerGroup']['Properties']['MaxSize']=={'Ref':'WorkerMax'}
    assert resources['Listener']['Properties']['Port']==80
    assert all(resources[name]['DeletionPolicy']=='Retain' for name in ('Staging','Published','Frontend'))
    assert resources['Database']['DeletionPolicy']=='Snapshot'

def test_only_staging_images_expire():
    resources = build(http_api=True)['Resources']
    staging = resources['Staging']['Properties']['LifecycleConfiguration']['Rules']
    published = resources['Published']['Properties']['LifecycleConfiguration']['Rules']
    assert [rule['ExpirationInDays'] for rule in staging] == [7]
    assert published == [{
        'Id': 'abort-incomplete-uploads',
        'Status': 'Enabled',
        'AbortIncompleteMultipartUpload': {'DaysAfterInitiation': 1},
    }]


def test_versioned_private_frontend_and_queue():
    resources=build()['Resources']
    origins=resources['Distribution']['Properties']['DistributionConfig']['Origins']
    assert origins[0]['OriginPath']=={'Fn::Sub':'/releases/${Release}'}
    assert origins[1]['VpcOriginConfig']['VpcOriginId']=={'Fn::GetAtt':['VpcOrigin','Id']}
    assert 'CustomOriginConfig' not in origins[1]
    assert resources['Jobs']['Properties']['RedrivePolicy']['maxReceiveCount']==5
    assert resources['Staging']['Properties']['PublicAccessBlockConfiguration']['BlockPublicPolicy']


def test_private_origin_paths_and_network_boundary():
    template = build()
    resources = template['Resources']
    def props(key):
        return resources[key]['Properties']
    assert props('Alb')['Scheme'] == 'internal'
    assert props('Alb')['Subnets'] == {'Ref':'AppSubnets'}
    assert props('VpcOrigin')['VpcOriginEndpointConfig']['Arn'] == {'Ref':'Alb'}
    assert props('VpcOrigin')['VpcOriginEndpointConfig']['OriginProtocolPolicy'] == 'http-only'
    assert 'ListenerRule' in resources['VpcOrigin']['DependsOn']
    assert props('CloudFrontIngress')['SourcePrefixListId'] == {'Ref':'CloudFrontPrefixListId'}
    assert props('WorkerIngress')['SourceSecurityGroupId'] == {'Ref':'WorkerSG'}
    assert props('CloudFrontIngress')['FromPort'] == props('Listener')['Port'] == 80
    assert props('WorkerIngress')['FromPort'] == props('WorkerListener')['Port'] == 8080
    dist = props('Distribution')['DistributionConfig']
    assert dist['ViewerCertificate']['CloudFrontDefaultCertificate']
    assert dist['Origins'][1]['DomainName'] == {'Fn::GetAtt':['Alb','DNSName']}
    assert dist['DefaultCacheBehavior']['ViewerProtocolPolicy'] == 'redirect-to-https'
    paths = props('ListenerRule')['Conditions'][0]['Values']
    assert sorted(paths) == sorted(b['PathPattern'] for b in dist['CacheBehaviors']) == ['/api/*','/share/*']
    for behavior in dist['CacheBehaviors']:
        assert behavior['ViewerProtocolPolicy'] == 'redirect-to-https'
        assert behavior['CachePolicyId'] == '4135ea2d-6df8-44a3-9df3-4b5a84be39ad'
    assert props('WorkerListenerRule')['Conditions'][0]['Values'] == ['/internal/*']
    for listener in ('Listener','WorkerListener'):
        assert props(listener)['DefaultActions'][0]['FixedResponseConfig']['StatusCode'] == '403'
    worker_config = props('WorkerLaunch')['LaunchTemplateData']['UserData']['Fn::Base64']['Fn::Join'][1]
    assert {'Fn::Sub':'http://${Alb.DNSName}:8080'} in worker_config
    assert not {'PublicSubnets','CertificateArn','OriginDomain'}.intersection(template['Parameters'])


def test_worker_scaling_tracks_queue_and_waits_for_running_jobs():
    t = build(http_api=True)
    r = t['Resources']
    assert r['WorkerGroup']['Properties']['MinSize']=='1'
    assert t['Parameters']['WorkerMax']['AllowedValues']==[1,2,3,4]
    assert r['WorkerScaleOut']['Properties']['StepAdjustments'][1]['ScalingAdjustment']==3
    assert r['WorkerBacklog']['Properties']['Threshold']==3
    idle = r['WorkerIdle']['Properties']
    assert idle['EvaluationPeriods']==12 and idle['TreatMissingData']=='notBreaching'
    assert {m['MetricStat']['Metric']['MetricName'] for m in idle['Metrics'] if 'MetricStat' in m} == {
        'ApproximateNumberOfMessagesVisible','ApproximateNumberOfMessagesNotVisible'}
    assert r['WorkerScaleIn']['Properties']['ScalingAdjustment']==1
    assert r['HttpStage']['Properties']['DefaultRouteSettings']['ThrottlingRateLimit']==80
