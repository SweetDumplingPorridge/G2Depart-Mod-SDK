from copy import deepcopy
from hashlib import sha256
import json

import pytest

from sdk import stage_puerts
from sdk.visual_audit import audit_visuals, inspect_mesh
from sdk.weapon_presentation import weapon_presentation_requests, _location


def test_only_author_owned_appearances_warn():
    registry = {'contents': {
        'a': {'kind': 'character', 'detail': {'idleAnimation': 'clip', 'meshVariants': [{'body': 'mesh'}]}},
        'b': {'kind': 'attachment', 'detail': {'displayMesh': 'preview'}},
        'c': {'kind': 'character', 'detail': {'actionProfile': 'base'}},
    }}
    before = deepcopy(registry)
    assert [w['code'] for w in audit_visuals(registry)] == [
        'MISSING_PORTRAIT', 'SINGLE_IDLE_PREVIEW', 'MISSING_EQUIPPED_MESH']
    assert registry == before


def test_missing_socket_requires_evidence_from_both_packages():
    mesh = {'NameMap': ['Body'], 'Imports': [
        {'ClassName': 'Skeleton', 'ObjectName': 'Rig', 'OuterIndex': -2},
        {'ClassName': 'Package', 'ObjectName': '/Game/Rig', 'OuterIndex': 0}]}
    export = {'Data': [{'Name': 'Skeleton', 'Value': -1}]}

    def codes(skeleton):
        return [w['code'] for w in inspect_mesh('a', 'v.body', '/Game/B.B', 'SkeletalMesh',
                                                mesh, export, lambda _: skeleton)]
    assert codes(None) == ['NO_MATERIAL_IMPORT', 'EQUIPMENT_SOCKET_UNKNOWN']
    assert codes({'NameMap': ['Root']}) == ['NO_MATERIAL_IMPORT', 'MISSING_WEAPON_NAME']
    assert codes({'NameMap': ['WEAPON']}) == ['NO_MATERIAL_IMPORT']


def test_transform_template_does_not_mutate_donor():
    prop = {'Name': 'RelativeScale3D', 'Value': [{'Value': dict(X=4, Y=4, Z=4)}]}
    actor = {'Exports': [{'Data': [prop]}]}
    component = {'Data': []}
    _location(actor, component, [1, 1, 1], 'a', 'RelativeScale3D')
    assert component['Data'][0]['Value'][0]['Value'] == dict(X=1, Y=1, Z=1)
    assert prop['Value'][0]['Value']['X'] == 4


@pytest.mark.parametrize('scale', [[0, 1, 1], [-1, 1, 1], [1], [1, True, 1]])
def test_invalid_static_mesh_scale(scale):
    record = {'kind': 'weapon', 'detail': {'appearance': {'mesh': 'model', 'meshScale': scale}}}
    with pytest.raises(ValueError, match='meshScale'):
        weapon_presentation_requests({'contents': {'a': record}})


def test_stage_checks_every_hash_before_writing(tmp_path, monkeypatch):
    plugins = tmp_path / 'Plugins'
    plugins.mkdir()
    manifest = json.dumps({'files': {'a': sha256(b'ok').hexdigest(),
                                     'ThirdParty/nodejs_16/lib': sha256(b'lib').hexdigest()}}).encode()
    (plugins / 'Puerts.lock.json').write_bytes(manifest)
    monkeypatch.setattr(stage_puerts, 'LOCK', sha256(manifest).hexdigest())
    (tmp_path / 'a').write_bytes(b'ok')
    (tmp_path / 'lib').write_bytes(b'wrong')
    with pytest.raises(ValueError, match='pin mismatch'):
        stage_puerts.stage(tmp_path, tmp_path, tmp_path, True)
    assert not (plugins / 'Puerts').exists()
    (tmp_path / 'lib').write_bytes(b'lib')
    assert stage_puerts.stage(tmp_path, tmp_path, tmp_path, True) == 2
    assert (plugins / 'Puerts/ThirdParty/nodejs_16/lib').read_bytes() == b'lib'
    with pytest.raises(ValueError, match='unused'):
        stage_puerts.stage(tmp_path, tmp_path, tmp_path, True)


def test_hud_two_owned_characters_share_donor_and_keep_stock_default(monkeypatch):
    from scripts import sdk_cooked_hud_portrait as hud

    def expr(kind, **fields):
        return {'$type': hud.PREFIX + 'EX_' + kind + ', UAssetAPI', **fields}

    code = [{} for _ in range(251)]
    graph = {'ObjectName': hud.GRAPH, 'ScriptBytecode': code, 'CreateBeforeSerializationDependencies': []}
    cls = {'ObjectName': 'W_UI_main_right_C', 'SerializationBeforeSerializationDependencies': []}
    asset = {'Exports': [graph, cls], 'NameMap': [], 'Imports': [{'ObjectName': 'Player_profile_aya'}]}
    selector = {'ContextExpression': {'Variable': {'New': {'Path': ['character_type']}}}}
    for ordinal in range(8):
        code[235+ordinal*2] = {'AssignmentExpression': {'Parameters': [selector, expr('ByteConst', Value=ordinal)]}}
        code[236+ordinal*2] = expr('JumpIfNot', CodeOffset=ordinal if ordinal < 6 else 0)
    code[124] = expr('LetObj', AssignmentExpression=expr('ObjectConst', Value=-1))
    monkeypatch.setattr(hud, 'rewrite_vm_function', lambda a, name, mutate: mutate(graph))
    monkeypatch.setattr(hud, 'audit_player_asset', lambda a, name: {'exact': True})
    routes = {'7': '/Game/B.B', '6': '/Game/A.A'}
    hud.bind_hud_portraits(asset, routes)
    switch = code[124]['AssignmentExpression']
    assert switch['DefaultTerm'] == expr('ObjectConst', Value=-1)
    assert [c['CaseIndexValueTerm']['Value'] for c in switch['Cases']] == [6, 7]
    cls['SerializationBeforeSerializationDependencies'].clear()
    with pytest.raises(ValueError, match='dependency'):
        hud.verify_hud_portraits(asset, routes)
