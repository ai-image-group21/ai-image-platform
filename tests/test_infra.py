from infra.build_template import build

def test_original_architecture_and_database_boundary():
    template=build();resources=template['Resources']
    types=[r['Type'] for r in resources.values()]
    assert 'AWS::RDS::DBInstance' in types
    assert not any('DynamoDB' in t or 'Lambda' in t or 'ApiGateway' in t for t in types)
    assert resources['DbIngress']['Properties']['SourceSecurityGroupId']=={'Ref':'BackendSG'}
    assert resources['Database']['Properties']['PubliclyAccessible'] is False
    assert resources['ApiGroup']['Properties']['MinSize']=={'Ref':'BackendCount'}
    assert resources['WorkerGroup']['Properties']['MaxSize']=='1'
    assert resources['Listener']['Properties']['Port']==80
    assert all(resources[name]['DeletionPolicy']=='Retain' for name in ('Staging','Published','Frontend'))
    assert resources['Database']['DeletionPolicy']=='Snapshot'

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
