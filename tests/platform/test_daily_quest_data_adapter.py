"""Public daily quest data contract, exercised with real cooked donor structures."""
import copy
import importlib
import json
from pathlib import Path

import pytest

from sdk.content_lock import KINDS, allocate
from sdk.platform_sdk import canonical_json, sha256_text
from sdk.weapon_id_allocator import rows, value, key

STOCK = Path(__file__).resolve().parents[2] / 'build/Verification/SDK-Engineering/daily-quest-stock/json'
IDS = ['mod.alpha:daily-quest/first', 'mod.alpha:daily-quest/second', 'mod.beta:daily-quest/first']
LIMITS = {kind: 3999 for kind in KINDS}


def definition():
    return {'schemaVersion': 1, 'displayName': '清理敌人 🐱', 'description': '击败附近敌人。',
            'objective': {'type': 'kill-hostiles', 'count': 7},
            'rewards': {'experience': 10, 'credits': 20, 'research': 30, 'ammo': 40}}


def registry(ids=IDS, previous=None):
    lock = allocate(ids, LIMITS, previous)
    out = {'schema': 'g2.content-registry.v1', 'contentLock': lock,
           'contents': {cid: {'kind': 'daily-quest', 'slot': lock['slots'][cid], 'detail': definition(),
                             'provenance': {'modId': cid.split(':')[0]}} for cid in ids}}
    return out


@pytest.fixture
def tables():
    return [json.loads((STOCK / (name + '.json')).read_text(encoding='utf-8-sig')) for name in
            ('Table_quest_main', 'Table_quest_day_random_info', 'Table_day_quest_bunos')]


def compile_data(reg, tables):
    module = importlib.import_module('sdk.daily_quest_data_adapter')
    return module.compile_daily_quest_data(reg, *tables)


def prop(row, name):
    return next(p for p in row['Value'] if key(p['Name']) == name)


def test_compiles_two_authors_multiple_quests_without_mutating_stock(tables):
    before = copy.deepcopy(tables)
    reg = registry()
    reg_before = copy.deepcopy(reg)
    result = compile_data(reg, tables)
    assert tables == before and reg == reg_before
    assert list(result['bindings']) == IDS
    for table_key, original in zip(('questTable', 'poolTable', 'rewardTable'), before):
        assert rows(result[table_key])[:len(rows(original))] == rows(original)
        assert len(rows(result[table_key])) == len(rows(original)) + 3
    assert result == compile_data(registry(list(reversed(IDS))), tables)
    quest, pool, reward = [rows(result[k])[-3] for k in ('questTable', 'poolTable', 'rewardTable')]
    assert result['bindings'][IDS[0]] == {'runtimeId': 6001, 'slot': 1, 'objective': 'kill-hostiles',
                                        'count': 7, 'rewards': definition()['rewards'], 'sourceContentID': IDS[0]}
    assert value(quest, 'QS_quest_index') == value(pool, 'QS_day_quest_index') == value(reward, 'quest_type_index') == 6001
    assert value(pool, 'QS_day_type') == 'Enum_QS_quest_day_type::NewEnumerator4'
    assert value(pool, 'QS_day_quest_rank') == 1
    assert value(prop(pool, 'QS_day_accept_check'), 'player_LV') == 1
    assert value(prop(pool, 'QS_day_accept_check'), 'QS_quest_complete') == -1
    objective = prop(quest, 'QS_request_input_class')
    assert [p['Value'] for p in value(objective, 'QS_requist_input_index_array')] == [6001]
    assert value(objective, 'QS_requist_input_requist_target') == 7
    assert value(objective, 'QS_requist_input_requist_current') == 0
    assert value(prop(quest, 'QS_request_kill_class'), 'QS_requist_kill_requist_target') == 1
    assert value(quest, 'QS_Re_accept?') is True and value(quest, 'QS_auto_complete?') is True
    for field, body in [('QS_quest_name_text', '清理敌人 🐱'), ('QS_quest_info_text', '击败附近敌人。'),
                        ('QS_quest_info_simple_text', '击败附近敌人。')]:
        text = prop(quest, field)
        assert text['CultureInvariantString'] == body
        assert IDS[0] in text['Namespace'] + text['Value']
    for container in [prop(quest, 'QS_quest_bunos'), value(reward, 'quest_bunos_eco')[0]]:
        assert [value(container, field) for field in ('QS_bunos_EXP', 'QS_bunos_money', 'QS_bunos_TECH', 'QS_bunos_Ammo')] == [10, 20, 30, 40]
    assert value(prop(quest, 'QS_quest_bunos'), 'QS_bunos_item_index_array') == []
    assert value(prop(quest, 'QS_quest_bunos'), 'QS_bunos_item_index_array_random') == []
    assert [p['Value'] for p in value(reward, 'quest_bunos_item_index')] == [0]
    assert [p['Value'] for p in value(reward, 'quest_bunos_item_count')] == [0]
    assert any('kill' in p.lower() for p in result['pendingRoutes'])
    assert any('l4' in p.lower() for p in result['pendingRoutes'])


def test_sparse_slots_and_tombstones_are_preserved(tables):
    initial = allocate(IDS, LIMITS)
    out = compile_data(registry([IDS[2]], initial), tables)
    assert out['bindings'][IDS[2]]['runtimeId'] == 6003
    nextreg = registry([IDS[2], 'mod.zeta:daily-quest/new'], registry([IDS[2]], initial)['contentLock'])
    assert compile_data(nextreg, tables)['bindings']['mod.zeta:daily-quest/new']['runtimeId'] == 6004


def test_native_item_pool_uses_existing_daily_completion_reward_row(tables):
    reg = registry(IDS[:2])
    detail = reg['contents'][IDS[0]]['detail']
    detail['itemReward'] = {'pool': 3, 'count': 1, 'kind': 'equipment', 'grade': 5}
    detail['rewards'] = dict.fromkeys(detail['rewards'], 0)
    compiled = compile_data(reg, tables)
    first, second = rows(compiled['rewardTable'])[-2:]
    assert [entry['Value'] for entry in value(first, 'quest_bunos_item_index')] == [3]
    assert [entry['Value'] for entry in value(first, 'quest_bunos_item_count')] == [1]
    assert [entry['Value'] for entry in value(second, 'quest_bunos_item_count')] == [0]
    assert compiled['bindings'][IDS[0]]['itemReward'] == detail['itemReward']
    assert 'itemReward' not in compiled['bindings'][IDS[1]]
    quest = rows(compiled['questTable'])[-2]
    assert value(prop(quest, 'QS_quest_bunos'), 'QS_bunos_item_index_array') == []
    assert value(prop(quest, 'QS_quest_bunos'), 'QS_bunos_item_index_array_random') == []


def test_author_stages_use_the_native_progress_row(tables):
    from sdk.asset_namespace import asset_namespace

    reg = registry(IDS[:1])
    path = asset_namespace('mod.alpha')['unrealRoot'] + '/BP_Stages.BP_Stages_C'
    reg['contents'][IDS[0]]['detail']['objective'] = {'type': 'author-stages', 'count': 3, 'component': path}
    result = compile_data(reg, tables)
    binding = result['bindings'][IDS[0]]
    assert (binding['objective'], binding['component'], binding['count']) == ('author-stages', path, 3)
    row = rows(result['questTable'])[-1]
    progress = prop(row, 'QS_request_input_class')
    assert value(progress, 'QS_requist_input_requist_target') == 3
    assert value(progress, 'QS_requist_input_requist_current') == 0


@pytest.mark.parametrize('item_reward', [
    None, {'pool': 0, 'count': 1}, {'pool': 5, 'count': 1}, {'pool': True, 'count': 1},
    {'pool': 1, 'count': 0}, {'pool': 4, 'count': 4}, {'pool': 1, 'count': True},
    {'pool': 4}, {'pool': 4, 'count': 1, 'kind': 'unknown'},
    {'pool': 3, 'count': 1, 'grade': 5}, {'pool': 3, 'count': 1, 'kind': 'equipment', 'grade': True},
    {'pool': 3, 'count': 1, 'kind': 'equipment', 'grade': 7},
])
def test_native_item_reward_rejects_unsupported_pool_or_count(tables, item_reward):
    reg = registry(IDS[:1])
    reg['contents'][IDS[0]]['detail']['itemReward'] = item_reward
    with pytest.raises(ValueError, match='itemReward'):
        compile_data(reg, tables)


@pytest.mark.parametrize('mutate', [
    lambda d: d.update(extra=1), lambda d: d.update(schemaVersion=True), lambda d: d.update(schemaVersion=2),
    lambda d: d.update(displayName=' '), lambda d: d.update(description=''), lambda d: d.update(displayName='\ud800'),
    lambda d: d.update(refresh='daily'), lambda d: d.update(objective={'type': 'kill-class', 'count': 1}),
    lambda d: d['objective'].update(extra=1), lambda d: d['objective'].update(count=True),
    lambda d: d['objective'].update(count=0), lambda d: d['objective'].update(count=1000001),
    lambda d: d['rewards'].update(ammo=-1), lambda d: d['rewards'].update(ammo=2147483648),
    lambda d: d['rewards'].update(ammo=False), lambda d: d['rewards'].update(items=[]),
    lambda d: d.update(rewards=dict.fromkeys(('experience','credits','research','ammo'),0)),
    lambda d: d.update(eligibility={'minLevel': 0, 'completedQuest': -1}),
    lambda d: d.update(eligibility={'minLevel': 1, 'completedQuest': 999999}),
    lambda d: d.update(eligibility={'minLevel': 1, 'completedQuest': -1, 'extra': 1}),
])
def test_rejects_unsupported_definitions(tables, mutate):
    reg = registry([IDS[0]])
    mutate(reg['contents'][IDS[0]]['detail'])
    with pytest.raises(ValueError):
        compile_data(reg, tables)


@pytest.mark.parametrize('which,field', [(0, 'QS_quest_index'), (1, 'QS_day_quest_index'), (2, 'quest_type_index')])
def test_rejects_runtime_id_collision_in_each_stock_table(tables, which, field):
    prop(rows(tables[which])[0], field)['Value'] = 6001
    with pytest.raises(ValueError):
        compile_data(registry([IDS[0]]), tables)


@pytest.mark.parametrize('retired', [False, True])
def test_rejects_stock_input_route_reusing_frozen_daily_slot(tables, retired):
    stock_quest = next(r for r in rows(tables[0]) if value(r, 'QS_quest_index') == 4502)
    objective = prop(stock_quest, 'QS_request_input_class')
    value(objective, 'QS_requist_input_index_array')[0]['Value'] = 6001
    previous = allocate(IDS[:2], LIMITS)
    active = IDS[1:2] if retired else IDS[:2]
    with pytest.raises(ValueError, match='daily quest input ID 6001 collides with stock'):
        compile_data(registry(active, previous), tables)


@pytest.mark.parametrize('damage', ['slot', 'tombstone', 'fingerprint', 'limit', 'owner'])
def test_rejects_inconsistent_central_lock(tables, damage):
    reg = registry([IDS[0]])
    if damage == 'slot': reg['contents'][IDS[0]]['slot'] = 2
    elif damage == 'tombstone':
        reg['contentLock']['tombstones']['mod.old:daily-quest/removed'] = 1
        reg['contentLock']['fingerprint'] = sha256_text(canonical_json({k:v for k,v in reg['contentLock'].items() if k != 'fingerprint'}))
    elif damage == 'fingerprint': reg['contentLock']['fingerprint'] = 'bad'
    elif damage == 'limit': reg['contents'][IDS[0]]['slot'] = 4000
    else: reg['contents'][IDS[0]]['provenance']['modId'] = 'mod.beta'
    with pytest.raises(ValueError):
        compile_data(reg, tables)


def test_rejects_changed_donor_template(tables):
    donor = next(r for r in rows(tables[0]) if value(r, 'QS_quest_index') == 4501)
    prop(donor, 'QS_auto_complete?')['Value'] = False
    with pytest.raises(ValueError):
        compile_data(registry([IDS[0]]), tables)


def test_author_validation_normalizes_defaults_and_defers_stock_prerequisite_lookup():
    module = importlib.import_module('sdk.daily_quest_data_adapter')
    assert hasattr(module, 'validate_daily_quest_detail'), 'public author validation is missing'
    raw = definition()
    normalized = module.validate_daily_quest_detail(raw)
    assert normalized['eligibility'] == {'minLevel': 1, 'completedQuest': -1}
    assert normalized['refresh'] == 'stock'
    assert 'refresh' not in raw and 'eligibility' not in raw
    raw['eligibility'] = {'minLevel': 3, 'completedQuest': 123}
    assert module.validate_daily_quest_detail(raw)['eligibility']['completedQuest'] == 123
    raw['eligibility']['completedQuest'] = 0
    with pytest.raises(ValueError):
        module.validate_daily_quest_detail(raw)


@pytest.mark.parametrize('damage', ['input-id', 'input-target', 'kill-current', 'reward-rank', 'reward-count', 'extra-field'])
def test_rejects_unverified_donor_templates(tables, damage):
    quest = next(r for r in rows(tables[0]) if value(r, 'QS_quest_index') == 4501)
    reward = next(r for r in rows(tables[2]) if value(r, 'quest_type_index') == 4501)
    if damage == 'input-id':
        value(prop(quest, 'QS_request_input_class'), 'QS_requist_input_index_array')[0]['Value'] = 4502
    elif damage == 'input-target':
        prop(prop(quest, 'QS_request_input_class'), 'QS_requist_input_requist_target')['Value'] = 0
    elif damage == 'kill-current':
        prop(prop(quest, 'QS_request_kill_class'), 'QS_requist_kill_requist_current')['Value'] = 2
    elif damage == 'reward-rank': value(reward, 'quest_bunos_item_index')[0]['Value'] = 3
    elif damage == 'reward-count': value(reward, 'quest_bunos_item_count')[0]['Value'] = 2
    else:
        extra = copy.deepcopy(quest['Value'][0]); extra['Name'] = 'UnknownField'; quest['Value'].append(extra)
    with pytest.raises(ValueError):
        compile_data(registry([IDS[0]]), tables)
