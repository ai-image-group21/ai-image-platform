"""Dedicated two-AZ network. The NAT and its address can be removed between labs."""
import json
from pathlib import Path


def build_network():
    resources = {}
    outputs = {}

    def ref(name):
        return {'Ref': name}

    def add(name, kind, *, outbound=False, depends=None, **properties):
        resource = {'Type': 'AWS::EC2::' + kind, 'Properties': properties}
        if outbound:
            resource['Condition'] = 'Outbound'
        if depends:
            resource['DependsOn'] = depends
        resources[name] = resource

    def tags(suffix):
        return [{'Key': 'Name', 'Value': {'Fn::Sub': '${AWS::StackName}-' + suffix}}]

    add('Vpc', 'VPC', CidrBlock='10.42.0.0/16', EnableDnsSupport=True,
        EnableDnsHostnames=True, Tags=tags('vpc'))
    add('Gateway', 'InternetGateway', Tags=tags('igw'))
    add('Attachment', 'VPCGatewayAttachment', VpcId=ref('Vpc'), InternetGatewayId=ref('Gateway'))
    outputs['VpcId'] = {'Value': ref('Vpc')}
    for group, base in [('Public', 0), ('App', 10), ('Database', 20)]:
        table = group + 'Routes'
        add(table, 'RouteTable', VpcId=ref('Vpc'), Tags=tags(group))
        for index, zone in enumerate(('A', 'B')):
            subnet = group + zone
            add(subnet, 'Subnet', VpcId=ref('Vpc'), AvailabilityZone=ref('Zone'+zone),
                CidrBlock=f'10.42.{base+index}.0/24', MapPublicIpOnLaunch=False, Tags=tags(subnet))
            add(subnet+'Route', 'SubnetRouteTableAssociation',
                SubnetId=ref(subnet), RouteTableId=ref(table))
        if group != 'Public':
            outputs[group+'Subnets'] = {'Value': {'Fn::Join': [',', [ref(group+'A'), ref(group+'B')]]}}
    add('InternetRoute', 'Route', depends='Attachment', RouteTableId=ref('PublicRoutes'),
        DestinationCidrBlock='0.0.0.0/0', GatewayId=ref('Gateway'))
    add('Address', 'EIP', outbound=True, depends='Attachment', Domain='vpc', Tags=tags('eip'))
    add('Nat', 'NatGateway', outbound=True, depends=['InternetRoute', 'PublicARoute'],
        AllocationId={'Fn::GetAtt':['Address','AllocationId']}, SubnetId=ref('PublicA'), Tags=tags('nat'))
    add('AppDefault', 'Route', outbound=True, RouteTableId=ref('AppRoutes'),
        DestinationCidrBlock='0.0.0.0/0', NatGatewayId=ref('Nat'))
    return {
        'AWSTemplateFormatVersion': '2010-09-09',
        'Parameters': {
            'ZoneA': {'Type':'AWS::EC2::AvailabilityZone::Name'},
            'ZoneB': {'Type':'AWS::EC2::AvailabilityZone::Name'},
            'EnableNat': {'Type':'String', 'Default':'false', 'AllowedValues':['true','false']},
        },
        'Conditions': {'Outbound': {'Fn::Equals': [ref('EnableNat'), 'true']}},
        'Resources': resources, 'Outputs': outputs,
    }


if __name__ == '__main__':
    Path(__file__).with_name('network.json').write_text(json.dumps(build_network(),indent=2),encoding='utf-8')
