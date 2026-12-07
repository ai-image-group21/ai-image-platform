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
    assert resources['Listener']['Properties']['Port']==443
    assert all(resources[name]['DeletionPolicy']=='Retain' for name in ('Staging','Published','Frontend'))
    assert resources['Database']['DeletionPolicy']=='Snapshot'

def test_versioned_private_frontend_and_queue():
    resources=build()['Resources']
    origins=resources['Distribution']['Properties']['DistributionConfig']['Origins']
    assert origins[0]['OriginPath']=={'Fn::Sub':'/releases/${Release}'}
    assert origins[1]['CustomOriginConfig']['OriginProtocolPolicy']=='https-only'
    assert resources['Jobs']['Properties']['RedrivePolicy']['maxReceiveCount']==5
    assert resources['Staging']['Properties']['PublicAccessBlockConfiguration']['BlockPublicPolicy']
