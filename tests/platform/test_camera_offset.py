'''Contract tests for the first-person attachment-rule helper and verify_view.

The generic helper maps a character camera route to UE4.27
EAttachmentRule values for Location, Rotation and Scale:

* custom (owned first-person anchor): SnapToTarget, KeepRelative, KeepRelative
* stock: KeepRelative, KeepRelative, KeepRelative
'''

from __future__ import annotations

from copy import deepcopy

import pytest

from scripts.sdk_cooked_character_animation_class import FUNCTION
from scripts.sdk_cooked_view_bones import (
    ATTACH,
    GRAPH,
    OWNER,
    PREFIX,
    _attach_rules,
    _enabled,
    _op,
    verify_view,
)


STOCK = 'head_cam'
ROUTES = {'7': 'head_cam_custom'}
PROFILES = {'6': False, '7': True}


def _var(name):
    return {'$type': PREFIX + 'EX_LocalVariable, UAssetAPI',
            'Variable': {'New': {'Path': [name]}}}


def _instance(name):
    return {'$type': PREFIX + 'EX_InstanceVariable, UAssetAPI',
            'Variable': {'New': {'Path': [name]}}}


def _site(stack_node):
    return {'ObjectExpression': _var('Mesh'),
            'ContextExpression': {'$type': PREFIX + 'EX_FinalFunction, UAssetAPI',
                                  'StackNode': stack_node,
                                  'Parameters': [_var('Head_bone_name')]}}


def _toggle(value):
    return {'ContextExpression': {'VirtualFunctionName': OWNER,
                                  'Parameters': [_op(value)]}}


def _skip(selector):
    return _op('JumpIfNot', CodeOffset=0,
               BooleanExpression=_enabled(selector, PROFILES))


def _attach(name, custom):
    return {'ObjectExpression': _var('SpringArm1'),
            'ContextExpression': {'VirtualFunctionName': ATTACH,
                                  'Parameters': [_var('Mesh'),
                                                 _op('NameConst', Value=name),
                                                 *_attach_rules(custom),
                                                 _op('False')]}}


def _set_mesh():
    return {'ObjectExpression': _var('Mesh'),
            'ContextExpression': {'VirtualFunctionName': 'SetSkeletalMesh'}}


def _previous(row):
    return {'VirtualFunctionName': 'A0_get_asset_table',
            'Parameters': [_op('NameConst', Value=row)]}


def _location(y, z):
    return {'ObjectExpression': _var('SpringArm1'),
            'ContextExpression': _op('FinalFunction', StackNode=-3, Parameters=[
                _op('VectorConst', Value={'X': 0, 'Y': y, 'Z': z}),
                _op('False'), _var('SweepHitResult'), _op('True')])}


def _fixture():
    selector = _instance('character_type')
    graph = [selector,
             _site(-1), _skip(selector), _toggle('True'), _op('PopExecutionFlow'),
             _site(-2), _skip(selector), _toggle('False'), _op('PopExecutionFlow')]
    body = [_previous('7'), _set_mesh(), _attach('head_cam_custom', True), _location(0, 0),
            _previous('6'), _set_mesh(), _attach(STOCK, False), _location(-7, 3),
            {}]
    exports = [
        {'ObjectName': 'SCS_Node_0', 'Data': [
            {'Name': 'InternalVariableName', 'Value': 'SpringArm1'},
            {'Name': 'ParentComponentOrVariableName', 'Value': 'CharacterMesh0'},
            {'Name': 'AttachToName', 'Value': STOCK},
            {'Name': 'ChildNodes', 'Value': [{'Value': 2}]},
        ]},
        {'ObjectName': 'SCS_Node_1', 'Data': [
            {'Name': 'InternalVariableName', 'Value': '1st_camera'},
        ]},
        {'$type': 'UAssetAPI.ExportTypes.FunctionExport, UAssetAPI',
         'ObjectName': GRAPH, 'ScriptBytecode': graph},
        {'$type': 'UAssetAPI.ExportTypes.FunctionExport, UAssetAPI',
         'ObjectName': FUNCTION, 'ScriptBytecode': body},
    ]
    exports.append({'ObjectName': 'SpringArm1_GEN_VARIABLE', 'Data': [
        {'Name': 'RelativeLocation', 'Value': [{'Value': {'X': 0, 'Y': -7, 'Z': 3}}]}]})
    return {'NameMap': [],
            'Imports': [{'ObjectName': 'HideBoneByName'},
                        {'ObjectName': 'UnHideBoneByName'}, {'ObjectName': 'K2_SetRelativeLocation'}],
            'Exports': exports}


def _body(asset):
    return next(export for export in asset['Exports']
                if export['ObjectName'] == FUNCTION)['ScriptBytecode']


@pytest.mark.parametrize('custom, rules', [
    (True, [2, 0, 0]),
    (False, [0, 0, 0]),
])
def test_attach_rules_nodes_are_ue4_byte_const_expressions(custom, rules):
    nodes = _attach_rules(custom)
    assert nodes == [_op('ByteConst', Value=value) for value in rules]
    assert all(node['$type'] == PREFIX + 'EX_ByteConst, UAssetAPI'
               for node in nodes)


def test_attach_rules_are_fresh_mutable_nodes():
    first = _attach_rules(True)
    second = _attach_rules(True)
    assert first == second
    assert first is not second
    assert all(left is not right for left, right in zip(first, second))
    assert len({id(node) for node in first}) == 3
    first[0]['Value'] = 99
    assert second[0]['Value'] == 2
    assert _attach_rules(True)[0]['Value'] == 2


def test_verify_view_accepts_realistic_source_graph():
    asset = _fixture()
    before = deepcopy(asset)

    verify_view(asset, ROUTES, PROFILES)

    assert asset == before


def test_verify_view_fixture_binds_custom_rules_to_owned_route():
    asset = _fixture()
    attach = _body(asset)[2]['ContextExpression']['Parameters']
    assert attach[1]['Value'] == ROUTES['7']
    assert [node['Value'] for node in attach[2:5]] == [2, 0, 0]


def test_verify_view_rejects_changed_attachment_name():
    asset = _fixture()
    _body(asset)[2]['ContextExpression']['Parameters'][1] = _op('NameConst', Value='wrong')

    with pytest.raises(ValueError, match='attachment'):
        verify_view(asset, ROUTES, PROFILES)


def test_verify_view_requires_every_owned_route_row():
    asset = _fixture()
    _body(asset)[0] = {}

    with pytest.raises(ValueError, match='missing camera mesh row'):
        verify_view(asset, ROUTES, PROFILES)


@pytest.mark.parametrize('index', [3, 7])
def test_rejects_wrong_relative_offset(index):
    asset = _fixture()
    _body(asset)[index]['ContextExpression']['Parameters'][0]['Value']['Y'] = 4
    with pytest.raises(ValueError, match='offset'):
        verify_view(asset, ROUTES, PROFILES)

@pytest.mark.parametrize('custom, expected', [(True, ['+0', '+0', '+0']), (False, ['+0', -7., 3.])])
def test_location_uses_cooked_vector_zero_format(custom, expected):
    from scripts.sdk_cooked_view_bones import _arm_location
    asset = _fixture()
    node = _arm_location(asset, {}, _instance('SpringArm1'),
                         [_var('CallFunc_K2_SetRelativeTransform_SweepHitResult')], custom)
    call = node['ContextExpression']
    assert call['StackNode'] == -3
    assert [call['Parameters'][0]['Value'][k] for k in 'XYZ'] == expected
