from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from aws_deploy import Deploy, new_secret


def test_rds_new_and_existing_secret_limits():
    assert 8 <= len(new_secret('db-password')) <= 41
    assert len(new_secret('origin-secret')) >= 32
    deploy = Deploy.__new__(Deploy)
    deploy.c = {'parameters':{'SecretPrefix':'/group21/images'}}
    ssm = Mock()
    ssm.get_parameter.return_value = {'Parameter':{'Value':'x'*48}}
    deploy.client = Mock(return_value=ssm)
    ssm.exceptions.ParameterNotFound = KeyError
    with pytest.raises(ValueError, match='RDS MySQL'):
        deploy.secrets(create=True)
    ssm.put_parameter.assert_not_called()


def test_check_lab_rejects_wrong_account_before_inventory():
    deploy = Deploy.__new__(Deploy)
    deploy.c = {'account': '111111111111'}
    deploy.client = Mock()
    deploy.client.return_value.get_caller_identity.return_value = {'Account':'222222222222'}
    with pytest.raises(ValueError, match='account differs'):
        deploy.check_lab()
    deploy.client.assert_called_once_with('sts')


@pytest.mark.parametrize('restricted', [True, False])
def test_check_lab_before_network_setup(restricted, capsys):
    deploy = Deploy.__new__(Deploy)
    deploy.c = {'account':'111111110123', 'region':'us-east-1'}
    aws = Mock()
    deploy.client = Mock(return_value=aws)
    aws.get_caller_identity.return_value = {'Account':deploy.c['account']}
    aws.describe_vpcs.return_value = {'Vpcs':[]}
    aws.describe_availability_zones.return_value = {'AvailabilityZones':[
        {'ZoneName':'us-east-1a','ZoneId':'use1-az1','State':'available'}]}
    aws.list_instance_profiles.return_value = {'InstanceProfiles':[]}
    aws.describe_db_engine_versions.return_value = {'DBEngineVersions':[{'EngineVersion':'8.4.1'}]}
    aws.list_vpc_origins.return_value = {'VpcOriginList':{'Quantity':0}}
    if restricted:
        aws.list_vpc_origins.side_effect = ClientError(
            {'Error':{'Code':'AccessDenied','Message':'private details'}}, 'ListVpcOrigins')
    aws.describe_managed_prefix_lists.return_value = {'PrefixLists':[
        {'OwnerId':'AWS','AddressFamily':'IPv4','PrefixListId':'pl-example'}]}
    deploy.stack = Mock(return_value=None)
    assert deploy.check_lab() is (not restricted)
    output = capsys.readouterr().out
    assert '0123' in output and deploy.c['account'] not in output
    assert 'use1-az1' in output and 'pl-example' in output and '8.4.1' in output
    assert ('AccessDenied' in output) == restricted and 'private details' not in output
    assert all(call[0].startswith(('describe_', 'list_', 'get_')) for call in aws.method_calls)


@pytest.fixture
def network():
    # Mock the read-only EC2 inventory used by preflight, including the main
    # route table fallback for subnets without an explicit association.
    deploy = Deploy.__new__(Deploy)
    deploy.c = {'parameters': {'VpcId': 'vpc-lab', 'AppSubnets': 'a,b', 'DatabaseSubnets': 'c,d'}}
    ec2 = Mock()
    deploy.client = Mock(return_value=ec2)
    ec2.describe_internet_gateways.return_value = {'InternetGateways': [{'InternetGatewayId': 'igw-lab'}]}
    ec2.describe_vpc_attribute.return_value = {'EnableDnsSupport': {'Value': True}}
    subnets = {
        name: dict(SubnetId=name, VpcId='vpc-lab', AvailabilityZone='zone-'+az,
                   AvailabilityZoneId='use1-az'+az, AvailableIpAddressCount=100,
                   MapPublicIpOnLaunch=False, CidrBlock=f'10.0.{i}.0/24')
        for i, (name, az) in enumerate(zip('abcd', '1212'))
    }
    ec2.describe_subnets.side_effect = lambda SubnetIds: {'Subnets': [subnets[k] for k in SubnetIds]}
    main = {'Associations': [{'Main': True}], 'Routes': [{'GatewayId': 'local'}]}
    apps = {'Associations': [{'SubnetId': 'a'}, {'SubnetId': 'b'}], 'Routes': [{'NatGatewayId': 'nat-lab'}]}
    ec2.describe_route_tables.return_value = {'RouteTables': [main, apps]}
    return deploy, ec2, subnets, apps


def test_private_network_and_prefix_selection(network):
    deploy, ec2, _, _ = network
    deploy.verify_network()
    ec2.describe_managed_prefix_lists.return_value = {'PrefixLists': [
        {'OwnerId':'AWS','AddressFamily':'IPv4','PrefixListId':'pl-example'},
    ]}
    assert deploy.cloudfront_prefix_list == 'pl-example'
    ec2.describe_managed_prefix_lists.assert_called_once_with(Filters=[
        {'Name':'prefix-list-name','Values':['com.amazonaws.global.cloudfront.origin-facing']}
    ])


@pytest.mark.parametrize('problem', ['missing_gateway','public_route','unsupported_az','too_few_ips'])
def test_unusable_app_network_fails_before_deployment(network, problem):
    deploy, ec2, subnets, apps = network
    if problem == 'missing_gateway':
        ec2.describe_internet_gateways.return_value = {'InternetGateways': []}
    elif problem == 'public_route':
        apps['Routes'].append({'GatewayId':'igw-lab'})
    elif problem == 'unsupported_az':
        subnets['a']['AvailabilityZoneId'] = 'use1-az3'
    else:
        subnets['a']['AvailableIpAddressCount'] = 7
    with pytest.raises(ValueError):
        deploy.verify_network()


def test_resume_uses_cloud_caps_and_keeps_existing_capacity():
    deploy = Deploy.__new__(Deploy)
    deploy.name = 'studio'
    deploy.c = {'parameters':{'BackendMax':'2'}}
    deploy.cf = Mock()
    deploy.cf.describe_stack_resources.return_value = {'StackResources':[
        {'ResourceType':'AWS::AutoScaling::AutoScalingGroup','PhysicalResourceId':name,
         'LogicalResourceId':name} for name in ('ApiGroup','WorkerGroup')]}
    deploy.stack = Mock(return_value={'Parameters':[
        {'ParameterKey':key,'ParameterValue':str(value)}
        for key,value in [('BackendCount',2),('BackendMax',3),('WorkerMax',4)]]})
    deploy.outputs = Mock(return_value={'DatabaseId':'studio'})
    deploy.set_lab_nat = Mock()
    aws = Mock()
    deploy.client = Mock(return_value=aws)
    aws.describe_db_instances.return_value = {'DBInstances':[{'DBInstanceStatus':'available'}]}
    aws.describe_auto_scaling_groups.side_effect = [
        {'AutoScalingGroups':[{'DesiredCapacity':n}]} for n in [0,3,2,1]]
    deploy.scale(True)
    deploy.scale(False)
    updates = [call.kwargs for call in aws.update_auto_scaling_group.call_args_list]
    assert updates[0] == dict(AutoScalingGroupName='ApiGroup',MinSize=2,MaxSize=3,DesiredCapacity=2)
    assert updates[1] == dict(AutoScalingGroupName='WorkerGroup',MinSize=1,MaxSize=4,DesiredCapacity=3)
    assert all(u['MinSize']==u['MaxSize']==u['DesiredCapacity']==0 for u in updates[2:])
