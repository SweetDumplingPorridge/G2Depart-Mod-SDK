import copy

import pytest


def test_equipped_laser_can_override_an_inherited_mesh():
    from sdk.attachment_presentation import select_mesh

    component = {'ObjectName': 'SM_LaserSight_GEN_VARIABLE', 'ClassIndex': -1, 'Data': []}
    actor = {'Imports': [{'ClassName': 'Class', 'ObjectName': 'StaticMeshComponent'}],
             'Exports': [component]}
    assert select_mesh(actor, 'laser', None, 'test:attachment/laser') is component

from sdk.asset_namespace import asset_namespace


OWNER = 'example.display'
CID = OWNER + ':attachment/lens'
PATH = asset_namespace(OWNER)['unrealRoot'] + '/Props/Lens.Lens'


def registry(path=PATH):
    return {'contents': {CID: {'kind': 'attachment', 'detail': {'displayMesh': path, 'donorAttachRow': 20},
                               'provenance': {'modId': OWNER}}}}


def test_display_declaration_requires_its_own_package():
    from sdk.attachment_display import display_mesh_assets

    header = asset_namespace(OWNER)['pakRoot'] + '/Props/Lens.uasset'
    assert display_mesh_assets(registry()) == {CID: (PATH, header, OWNER)}
    for path in ('/Game/Stock/Lens.Lens', PATH.replace('Lens.Lens', 'Lens.Other'), PATH + ':Component', None):
        with pytest.raises(ValueError, match='displayMesh'):
            display_mesh_assets(registry(path))


def test_only_public_native_static_mesh_is_accepted():
    from sdk.attachment_display import verify_display_mesh

    asset = {'Imports': [
        {'ClassName': 'Package', 'ObjectName': '/Script/Engine', 'OuterIndex': 0},
        {'ClassName': 'Class', 'ObjectName': 'StaticMesh', 'OuterIndex': -1},
    ], 'Exports': [{'ObjectName': 'Lens', 'OuterIndex': 0, 'ClassIndex': -2, 'ObjectFlags': 'RF_Public'}]}
    verify_display_mesh(asset, PATH)
    asset['Imports'][1]['ObjectName'] = 'Texture2D'
    with pytest.raises(ValueError, match='StaticMesh'):
        verify_display_mesh(asset, PATH)


def test_display_row_uses_allocated_attachment_id_and_preserves_stock_transform():
    from sdk.attachment_display import compile_display_table

    original_mesh = '/Game/Stock/Lens.Lens'
    transform = {'Name': 'attach_transform_1_' + 'A' * 32, 'Value': [1, 2, 3]}
    hard = {'Name': 'attach_mesh_1_' + 'A' * 32, 'Value': 0}
    soft = {'Name': 'attach_mesh_path_1_' + 'A' * 32, 'Value': [
        {'$type': 'UAssetAPI.PropertyTypes.Structs.SoftObjectPathPropertyData, UAssetAPI',
         'Value': {'AssetPath': {'PackageName': None, 'AssetName': original_mesh}, 'SubPathString': None}}]}
    stock = {'NameMap': [], 'Exports': [{'Table': {'Data': [{'Name': '20', 'Value': [hard, transform, soft]}]}}]}
    baseline = copy.deepcopy(stock)
    changed = compile_display_table(stock, registry(), {CID: {'attachRow': 108}}, {CID: PATH})
    old, new = changed['Exports'][0]['Table']['Data']
    assert stock == baseline and old == baseline['Exports'][0]['Table']['Data'][0]
    assert new['Name'] == '108'
    assert new['Value'][1] == transform
    assert new['Value'][2]['Value'][0]['Value']['AssetPath']['AssetName'] == PATH
    assert PATH in changed['NameMap'] and '108' in changed['NameMap']
    with pytest.raises(ValueError, match='108'):
        compile_display_table(changed, registry(), {CID: {'attachRow': 108}}, {CID: PATH})
