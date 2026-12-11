'''Offline conformance tests for the 1.0.52 weapon data adapter.'''

from pathlib import Path

import pytest

from sdk.content_registry import compile_registry
from sdk.weapon_data_adapter import plan_weapon_data
from sdk.weapon_extension_sdk import OriginalAssets, merge_asset_operations
from sdk.weapon_id_allocator import rows, value

ROOT = Path(__file__).resolve().parents[2]
STOCK = ROOT / 'research' / 'PTRD' / 'json'

pytestmark = pytest.mark.skipif(
    not STOCK.is_dir(), reason='stock JSON exports are not available'
)

ALLOWED_ASSETS = {
    'gun_enum',
    'gun_data',
    'gun_select',
    'actor_scale',
    'hand_location',
}
LIMITS = {
    'character': 16,
    'weapon': 16,
    'attachment': 16,
    'talent': 16,
    'daily-quest': 16,
}
TABLES = {
    'gun_data': 'gunDataRow',
    'gun_select': 'selectRow',
    'actor_scale': 'scaleRow',
    'hand_location': 'handRow',
}
STOCK_ROWS = {
    'gun_data': 9,
    'gun_select': 10,
    'actor_scale': 12,
    'hand_location': 12,
}


@pytest.fixture(scope='module')
def provider():
    return OriginalAssets(STOCK)


def _table_rows(asset):
    return list(rows(asset))


def _row_by_name(asset, name):
    matches = [row for row in _table_rows(asset) if row['Name'] == str(name)]
    assert len(matches) == 1
    return matches[0]


def _type_column(table):
    if table in ('gun_data', 'gun_select'):
        return 'gun_type'
    return 'weapon_type'


def _weapon(owner, short, select=7):
    return {
        'id': f'{owner}:weapon/{short}',
        'kind': 'weapon',
        'detail': {
            'displayCN': f'{short} 示例',
            'displayEN': short.title(),
            'donorGunDataRow': 1,
            'donorGunSelectRow': select,
            'donorScaleRow': 2,
            'donorHandRow': 2,
        },
    }


def _descriptor(mod_id, name, registrations):
    return {
        'descriptorVersion': 1,
        'id': mod_id,
        'name': name,
        'version': '1.0.0',
        'target': {
            'gameId': 'g2depart',
            'gameVersion': '>=1.0.52 <1.0.53',
            'engineVersion': '4.27',
            'pakVersion': 'V11',
        },
        'artifact': {'sha256': 'a' * 64},
        'registrations': registrations,
    }


def _descriptors():
    return [
        _descriptor('mod.beta', 'Beta', [_weapon('mod.beta', 'example')]),
        _descriptor(
            'mod.alpha',
            'Alpha',
            [_weapon('mod.alpha', 'second'), _weapon('mod.alpha', 'example')],
        ),
    ]


def _plan(provider, descriptors, previous=None):
    registry = compile_registry(descriptors, previous=previous, limits=LIMITS)
    return registry, plan_weapon_data(registry, provider)


def _merge(provider, plan):
    entries = merge_asset_operations(
        provider, plan['operations'], allowed_assets=ALLOWED_ASSETS
    )
    return {entry.key: entry.json for entry in entries}


def test_stock_exports_are_the_allocator_baseline(provider):
    for table, count in STOCK_ROWS.items():
        table_rows = _table_rows(provider.raw_json(table))
        assert len(table_rows) == count
        assert table_rows[0]['Name'] == '1'
    names = provider.raw_json('gun_enum')['Exports'][0]['Enum']['Names']
    assert len(names) == 14
    assert {item['Item1'] for item in names[:13]} == {
        f'00_gun_type::NewEnumerator{n}' for n in range(13)
    }
    assert [item['Item2'] for item in names] == list(range(14))
    assert names[-1]['Item1'].endswith('_MAX')


def test_runtime_donor_routes_use_serialized_enum_values(provider):
    pistol = _weapon('mod.alpha', 'pistol')
    heavy = _weapon('mod.alpha', 'heavy', select=8)
    heavy['detail'].update(donorGunDataRow=2, donorScaleRow=3, donorHandRow=3)
    tube = _weapon('mod.alpha', 'tube', select=2)
    tube['detail'].update(donorGunDataRow=3, donorScaleRow=4, donorHandRow=4)
    _, plan = _plan(provider, [_descriptor('mod.alpha', 'Alpha', [pistol, heavy, tube])])

    assert plan['donorOrdinals'] == {
        plan['bindings'][pistol['id']]['ordinal']: 2,
        plan['bindings'][heavy['id']]['ordinal']: 3,
        plan['bindings'][tube['id']]['ordinal']: 4,
    }


def test_base_stats_apply_only_to_the_new_gun_data_row(provider):
    weapon = _weapon('mod.alpha', 'tuned')
    weapon['detail']['baseStats'] = {
        'damage': 265.625, 'shotIntervalSeconds': .09375, 'reloadSeconds': 3.75,
        'emptyReloadSeconds': 4.5, 'magazineCapacity': 26, 'spread': .8,
        'range': 2350, 'recoilUp': -6, 'recoilLeft': -1, 'recoilRight': 1,
    }
    stock = provider.raw_json('gun_data')
    _, plan = _plan(provider, [_descriptor('mod.alpha', 'Alpha', [weapon])])
    modified = _merge(provider, plan)['gun_data']
    assert rows(modified)[:len(rows(stock))] == rows(stock)
    row = _row_by_name(modified, plan['bindings'][weapon['id']]['gunDataRow'])
    for key, expected in {
            'gun_damage': 265.625, 'shooting_delay': .09375, 'reload_time': 3.75,
            'reload_time_on_hook': 4.5, 'ammo_max': 26, 'shooting_spread': .8,
            'shooting_range': 2350, 'shooting_recoil_up': -6,
            'shooting_recoil_left': -1, 'shooting_recoil_right': 1,
    }.items():
        assert value(row, key) == pytest.approx(expected)
    assert value(row, 'ammo_current') == value(_row_by_name(stock, 1), 'ammo_current')


@pytest.mark.parametrize('stats,field', [
    ({'shotIntervalSeconds': 0}, 'shotIntervalSeconds'),
    ({'shotIntervalSeconds': 1e-70}, 'shotIntervalSeconds'),
    ({'emptyReloadSeconds': True}, 'emptyReloadSeconds'),
    ({'damage': 1e100}, 'damage'),
    ({'spread': -1}, 'spread'),
    ({'magazineCapacity': 3.2}, 'magazineCapacity'),
    ({'magazineCapacity': 2**31}, 'magazineCapacity'),
    ({'gun_class_path': 'unsupported'}, 'gun_class_path'),
])
def test_invalid_base_stats_fail_before_writing_cooked_data(provider, stats, field):
    weapon = _weapon('mod.alpha', 'invalid')
    weapon['detail']['baseStats'] = stats
    with pytest.raises(ValueError, match=field):
        _plan(provider, [_descriptor('mod.alpha', 'Alpha', [weapon])])


def test_three_weapons_allocate_in_sorted_content_id_order(provider):
    source_names = list(
        provider.raw_json('gun_enum')['Exports'][0]['Enum']['Names']
    )
    original_rows = {
        table: {row['Name']: row for row in _table_rows(provider.raw_json(table))}
        for table in TABLES
    }

    _, plan = _plan(provider, _descriptors())
    assert plan['schema'] == 'g2.weapon-data-plan.1052.v1'
    bindings = plan['bindings']
    order = [
        'mod.alpha:weapon/example',
        'mod.alpha:weapon/second',
        'mod.beta:weapon/example',
    ]
    assert list(bindings) == order
    expected = {
        order[0]: (13, 13, 11, 13, 13),
        order[1]: (14, 14, 12, 14, 14),
        order[2]: (15, 15, 13, 15, 15),
    }
    for content_id, numbers in expected.items():
        binding = bindings[content_id]
        assert set(binding) == {
            'ordinal',
            'member',
            'gunDataRow',
            'selectRow',
            'scaleRow',
            'handRow',
        }
        ordinal, gun, select, scale, hand = numbers
        assert binding['ordinal'] == ordinal
        assert binding['member'] == f'00_gun_type::NewEnumerator{ordinal}'
        assert binding['gunDataRow'] == gun
        assert binding['selectRow'] == select
        assert binding['scaleRow'] == scale
        assert binding['handRow'] == hand

    merged = _merge(provider, plan)
    assert set(merged) == ALLOWED_ASSETS
    assert 'hud' in plan['missingRuntimeRoutes']
    assert 'model_animation' in plan['missingRuntimeRoutes']

    names = merged['gun_enum']['Exports'][0]['Enum']['Names']
    assert names[:13] == source_names[:13]
    assert {item['Item1']: item['Item2'] for item in names[13:16]} == {
        binding['member']: binding['ordinal'] for binding in bindings.values()
    }
    assert names[16] == {**source_names[13], 'Item2': 16}
    assert provider.raw_json('gun_enum')['Exports'][0]['Enum']['Names'] == source_names

    for table, rows_by_name in original_rows.items():
        for name, original in rows_by_name.items():
            assert _row_by_name(merged[table], name) == original
        assert {
            row['Name']: row for row in _table_rows(provider.raw_json(table))
        } == rows_by_name

    for binding in bindings.values():
        for table, field in TABLES.items():
            row = _row_by_name(merged[table], binding[field])
            assert value(row, _type_column(table)) == binding['member']


def test_disable_and_reenable_retains_ordinals_and_original_values(provider):
    descriptors = _descriptors()
    first_registry, first = _plan(provider, descriptors)
    target = 'mod.alpha:weapon/second'
    original = dict(first['bindings'][target])

    disabled = [
        descriptors[0],
        _descriptor('mod.alpha', 'Alpha', [_weapon('mod.alpha', 'example')]),
    ]
    disabled_registry, disabled_plan = _plan(
        provider, disabled, previous=first_registry['contentLock']
    )
    assert target not in disabled_plan['bindings']
    remaining = disabled_plan['bindings']
    assert remaining['mod.alpha:weapon/example']['ordinal'] == 13
    assert remaining['mod.beta:weapon/example']['ordinal'] == 15

    _, restored = _plan(
        provider, descriptors, previous=disabled_registry['contentLock']
    )
    assert restored['bindings'][target] == original


def test_inconsistent_donor_class_is_rejected(provider):
    descriptor = _descriptor(
        'mod.bad', 'Bad', [_weapon('mod.bad', 'broken', select=1)]
    )
    with pytest.raises(ValueError):
        _plan(provider, [descriptor])


def test_arbitrary_ordinal_override_is_rejected(provider):
    registration = _weapon('mod.bad', 'override')
    registration['detail']['ordinal'] = 99
    descriptor = _descriptor('mod.bad', 'Bad', [registration])
    with pytest.raises(ValueError):
        _plan(provider, [descriptor])


def test_skipped_kinds_do_not_reserve_weapon_ordinals(provider):
    skipped = [
        {
            'id': 'mod.mixed:character/one',
            'kind': 'character',
            'detail': {'displayCN': '角色', 'displayEN': 'Character'},
        },
        {
            'id': 'mod.mixed:attachment/one',
            'kind': 'attachment',
            'detail': {'displayCN': '配件', 'displayEN': 'Attachment'},
        },
    ]
    descriptor = _descriptor(
        'mod.mixed', 'Mixed', skipped + [_weapon('mod.mixed', 'only')]
    )
    _, plan = _plan(provider, [descriptor])
    assert list(plan['bindings']) == ['mod.mixed:weapon/only']
    assert plan['bindings']['mod.mixed:weapon/only']['ordinal'] == 13
    assert set(_merge(provider, plan)) == ALLOWED_ASSETS
