import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from aws_deploy import Deploy
from infra.build_template import add_http_gateway, build


def test_http_api_preserves_private_resources_and_limits_access():
    base = build(private_only=True)
    gateway = build(http_api=True)
    assert gateway == add_http_gateway(build(private_only=True))
    r = gateway['Resources']
    for key in base['Resources'].keys() - {'ApiLaunch', 'ApiGroup', 'PrivateTargets'}:
        assert r[key] == base['Resources'][key], key
    assert r['PrivateTargets']['Properties'] == dict(
        base['Resources']['PrivateTargets']['Properties'], HealthCheckIntervalSeconds=10, HealthyThresholdCount=2)
    assert not any(v['Type'].startswith('AWS::CloudFront') for v in r.values())
    assert r['HttpLink']['Properties']['SubnetIds'] == {'Ref':'AppSubnets'}
    assert r['LinkSG']['Properties']['SecurityGroupEgress'] == [
        dict(IpProtocol='tcp', FromPort=80, ToPort=80, DestinationSecurityGroupId={'Ref':'AlbSG'})
    ]
    assert r['LinkIngress']['Properties'] == dict(GroupId={'Ref':'AlbSG'},
        SourceSecurityGroupId={'Ref':'LinkSG'}, IpProtocol='tcp', FromPort=80, ToPort=80)
    assert r['HttpStage']['Properties']['StageName'] == '$default'
    assert r['HttpStage']['Properties']['DefaultRouteSettings']['ThrottlingRateLimit'] > 0
    assert r['HttpRoute']['Properties']['RouteKey'] == '$default'
    proxy = r['HttpProxy']['Properties']
    assert proxy['IntegrationUri'] == {'Ref':'Listener'}
    assert proxy['ConnectionId'] == {'Ref':'HttpLink'}
    assert proxy['RequestParameters'] == {
        'overwrite:path':'$request.path', 'overwrite:header.X-Origin-Secret':{'Ref':'OriginSecret'}}
    assert gateway['Parameters']['OriginSecret']['NoEcho'] is True
    assert 'OriginSecret' not in json.dumps(gateway['Outputs'])
    assert gateway['Outputs']['Website']['Value'] == {'Fn::GetAtt':['HttpApi','ApiEndpoint']}
    data = r['ApiLaunch']['Properties']['LaunchTemplateData']['UserData']['Fn::Base64']['Fn::Join'][1]
    assert gateway['Outputs']['Website']['Value'] in data
    assert 'https://pending.invalid' not in data
    web = Path(__file__).resolve().parents[1] / 'web'
    paths = r['WebRule']['Properties']['Conditions'][0]['PathPatternConfig']['Values']
    assert len(paths) <= 5
    assert set(paths) == {'/'} | {'/' + p.name for p in web.iterdir() if p.is_file()}
    assert r['WebRule']['Properties']['ListenerArn'] == {'Ref':'Listener'}
    assert r['ListenerRule']['Properties']['Conditions'][0]['Values'] == ['/api/*','/share/*']
    assert r['WorkerListenerRule']['Properties']['Conditions'][0]['Values'] == ['/internal/*']


def test_gateway_rejects_dual_mode_and_live_endpoint_removal():
    with pytest.raises(ValueError):
        build(private_only=True, http_api=True)
    with pytest.raises(ValueError):
        add_http_gateway(build())
    d = Deploy.__new__(Deploy)
    d.c = {'parameters':{}}
    d.private_only = True
    d.name = 'example'
    d.cf = Mock()
    d.stack = Mock(return_value={'Outputs':[{'OutputKey':'HttpApiId'}]})
    with pytest.raises(ValueError, match='live endpoint'):
        d.apply('demo', True, 'unused')
    d.cf.update_stack.assert_not_called()


def test_connect_keeps_original_release_and_worker():
    d = Deploy.__new__(Deploy)
    d.c = {'parameters':{}, 'http_api':True}
    d.name = 'demo'
    d.preflight = Mock()
    d.stack = Mock(return_value={'StackStatus':'UPDATE_COMPLETE', 'Parameters':[
        {'ParameterKey':'Release','ParameterValue':'same-release'},
        {'ParameterKey':'EnableCompute','ParameterValue':'true'}]})
    d.cf = Mock()
    d.cf.get_template.return_value = {'TemplateBody':build(private_only=True)}
    d.status = Mock(return_value=True)
    d.secrets = Mock(return_value='dummy-value')
    d.wait_for_application = Mock(return_value=True)
    assert d.connect()
    args = d.cf.update_stack.call_args.kwargs
    assert args['Parameters'][0] == {'ParameterKey':'Release','UsePreviousValue':True}
    assert 'dummy-value' not in args['TemplateBody']
    assert json.loads(args['TemplateBody']) == build(http_api=True)
