from unittest.mock import Mock

import pytest

from aws_deploy import Deploy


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
