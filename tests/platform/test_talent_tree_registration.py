import json
from pathlib import Path

import pytest

from sdk.content_lock import ContentLockError
from sdk.content_registry import compile_registry
from sdk.talent_data_adapter import TalentAdapterError, compile_talent_table
from sdk.weapon_id_allocator import key, rows, value


OWNER = 'example.talent-trees'
TREE = f'{OWNER}:talent-tree/recon'
NODE = f'{OWNER}:talent/recon-training'
LEGACY_LIMITS = dict.fromkeys(('character', 'weapon', 'attachment', 'talent', 'daily-quest'), 8)
LIMITS = {**LEGACY_LIMITS, 'talent-tree': 8}


def descriptor(*registrations):
    return {
        'descriptorVersion': 1, 'id': OWNER, 'name': 'Talent trees', 'version': '1.0.0',
        'target': {'gameId': 'g2depart', 'gameVersion': '>=1.0.52 <1.0.53',
                   'engineVersion': '4.27', 'pakVersion': 'V11'},
        'artifact': {'sha256': 'a' * 64}, 'registrations': list(registrations),
    }


def node(category):
    return {'id': NODE, 'kind': 'talent', 'detail': {
        'category': category, 'floor': 1, 'maxLevel': 1, 'cost': 1,
        'name': 'Recon training', 'description': 'Move faster', 'requires': None,
        'gains': {'s01_movement_speed_gain%': 0.1},
    }}


TREE_REGISTRATION = {'id': TREE, 'kind': 'talent-tree', 'detail': {'name': 'Recon'}}


def test_tree_slot_survives_disable_and_restore():
    legacy = compile_registry([descriptor(node('02_battle'))], LEGACY_LIMITS)
    active = compile_registry([descriptor(TREE_REGISTRATION, node(TREE))], LIMITS,
                              previous=legacy['contentLock'])
    removed = compile_registry([descriptor()], LIMITS, previous=active['contentLock'])
    restored = compile_registry([descriptor(node(TREE), TREE_REGISTRATION)], LIMITS,
                                previous=removed['contentLock'])
    assert legacy['contents'][NODE]['slot'] == active['contents'][NODE]['slot']
    assert removed['contentLock']['tombstones'][TREE] == active['contents'][TREE]['slot']
    assert restored['contentLock'] == active['contentLock']


def test_legacy_limits_do_not_allow_new_trees():
    with pytest.raises(ContentLockError, match='talent-tree'):
        compile_registry([descriptor(TREE_REGISTRATION)], LEGACY_LIMITS)


@pytest.fixture
def assets():
    folder = Path(__file__).resolve().parents[2] / 'build/Verification/SDK-Engineering/talent-stock/json'
    paths = [folder / f'{name}.json' for name in ('table_spell_data', 'spell_class_Enum', 'spell_gain_type_Enum')]
    if not all(p.is_file() for p in paths):
        pytest.skip('Cooked talent data fixtures unavailable')
    return tuple(json.loads(path.read_bytes()) for path in paths)


def test_tree_compiles_to_independent_native_category(assets):
    table, stock_enum, _ = assets
    registry = compile_registry([descriptor(TREE_REGISTRATION, node(TREE))], LIMITS)
    result = compile_talent_table(registry, *assets)
    binding = result['treeBindings'][TREE]
    assert binding['ordinal'] == 6
    assert value(rows(result['table'])[-1], 'spill_class') == binding['member']
    assert rows(result['table'])[:-1] == rows(table)
    before, after = (data['Exports'][0]['Enum']['Names'] for data in (stock_enum, result['classEnum']))
    assert after[:6] == before[:6]
    assert after[-1]['Item2'] == 7


def test_missing_tree_never_falls_back_to_stock_category(assets):
    registry = compile_registry([descriptor(node(TREE))], LIMITS)
    with pytest.raises(TalentAdapterError, match='unknown talent tree'):
        compile_talent_table(registry, *assets)


def test_scripted_talent_can_omit_native_gains(assets):
    scripted = node(TREE)
    scripted['detail']['gains'] = {}
    registry = compile_registry([descriptor(TREE_REGISTRATION, scripted)], LIMITS)
    result = compile_talent_table(registry, *assets)
    cooked = rows(result['table'])[-1]
    assert value(cooked, 'spell_gain_typevalue_per_LV') == []
    assert value(cooked, 'spell_need_point') == 1
    gain_map, = [prop for prop in cooked['Value'] if key(prop['Name']) == 'spell_gain_typevalue_per_LV']
    assert (gain_map['KeyType'], gain_map['ValueType']) == ('ByteProperty', 'FloatProperty')


def test_tree_and_node_conditions_are_conjoined_in_compiled_rules(assets):
    tree_rule = {'type': 'story-milestone', 'quest': 13}
    node_rule = {'type': 'achievement-unlocked', 'index': 20}
    tree = dict(TREE_REGISTRATION, detail={'name': 'Recon', 'unlock': tree_rule})
    talent = node(TREE)
    talent['detail']['floor'] = 3
    talent['detail']['unlock'] = node_rule
    registry = compile_registry([descriptor(tree, talent)], LIMITS)
    data = compile_talent_table(registry, *assets)
    row = data['bindings'][NODE]
    assert data['unlockRules'][row] == {'type': 'all', 'conditions': [tree_rule, node_rule]}
    assert value(rows(data['table'])[-1], 'spill_floor') == 3

def test_author_talent_icon_requires_verified_package_and_sets_native_table(assets):
    from sdk.asset_namespace import asset_namespace

    package = asset_namespace(OWNER)['unrealRoot'] + '/UI/Recon'
    icon = package + '.Recon'
    talent = node('02_battle')
    talent['detail']['icon'] = icon
    registry = compile_registry([descriptor(talent)], LIMITS)
    with pytest.raises(TalentAdapterError, match='verified owned Texture2D'):
        compile_talent_table(registry, *assets)
    result = compile_talent_table(registry, *assets, verified_icons={NODE: icon})
    cooked = result['table']
    assert rows(cooked)[:-1] == rows(assets[0])
    ref = value(rows(cooked)[-1], 'spell_icon')
    image = cooked['Imports'][-ref - 1]
    assert (image['ObjectName'], image['ClassName'], image['ClassPackage']) == (
        'Recon', 'Texture2D', '/Script/Engine')
    assert cooked['Imports'][-image['OuterIndex'] - 1]['ObjectName'] == package
    assert ref in cooked['Exports'][0]['CreateBeforeSerializationDependencies']
