"""Compile schema-v1 daily quests into cloned stock cooked DataTable rows.

This pure adapter does not install assets or validate gameplay. Stock repeat /
auto-complete semantics are retained. Runtime kill dispatch and L4 remain gates.
"""
from __future__ import annotations

import copy

from .content_lock import ContentID, KINDS, allocate
from .asset_namespace import asset_namespace
from .content_registry import REGISTRY_SCHEMA
from .weapon_extension_sdk import _sync_namemap
from .weapon_id_allocator import key, rows, value

__all__ = ('DailyQuestAdapterError', 'compile_daily_quest_data', 'validate_daily_quest_detail')
PENDING_ROUTES = ('PlayerKillDispatcher', 'L4:real-game-ui-combat-reward-refresh')
_ECONOMY = {'experience': 'QS_bunos_EXP', 'credits': 'QS_bunos_money',
            'research': 'QS_bunos_TECH', 'ammo': 'QS_bunos_Ammo'}
_EQUIPMENT_GRADES = {1: 0, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7}
AUTHOR_STAGES = 'author-stages'


class DailyQuestAdapterError(ValueError):
    """Unsupported definition, inconsistent lock or incompatible stock donor."""


def _require(condition, message):
    if not condition:
        raise DailyQuestAdapterError(message)


def _int(raw, low, high, label):
    _require(type(raw) is int and low <= raw <= high, 'invalid ' + label)
    return raw


def _prop(container, name):
    matches = [p for p in container.get('Value', []) if key(p.get('Name')) == name]
    _require(len(matches) == 1, 'missing/duplicate donor property: ' + name)
    return matches[0]


def _set(container, name, body):
    _prop(container, name)['Value'] = body


def validate_daily_quest_detail(raw):
    """Validate author JSON without stock assets and return normalized copies."""
    required = {'schemaVersion', 'displayName', 'description', 'objective', 'rewards'}
    _require(isinstance(raw, dict) and required <= set(raw) <= required | {'eligibility', 'refresh', 'itemReward'},
             'unsupported daily-quest detail fields')
    _int(raw['schemaVersion'], 1, 1, 'schemaVersion')
    for field in ('displayName', 'description'):
        text = raw[field]
        _require(isinstance(text, str) and bool(text.strip()), 'invalid ' + field)
        try:
            text.encode('utf-8', errors='strict')
        except UnicodeError as exc:
            raise DailyQuestAdapterError('invalid UTF-8 ' + field) from exc
    objective = raw['objective']
    _require(isinstance(objective, dict) and {'type', 'count'} <= set(objective), 'objective fields')
    if objective['type'] == AUTHOR_STAGES:
        _require(set(objective) == {'type', 'count', 'component'} and isinstance(objective['component'], str),
                 'author-stages requires a component class')
    else:
        _require(set(objective) == {'type', 'count'}, 'objective fields')
        _require(objective['type'] == 'kill-hostiles', 'unsupported objective type')
    _int(objective['count'], 1, 1000000, 'objective count')
    rewards = raw['rewards']
    _require(isinstance(rewards, dict) and set(rewards) == set(_ECONOMY), 'reward fields')
    for name, amount in rewards.items():
        _int(amount, 0, 2147483647, 'reward ' + name)
    if 'itemReward' in raw:
        item = raw['itemReward']
        _require(isinstance(item, dict) and {'pool', 'count'} <= set(item) <= {'pool', 'count', 'kind', 'grade'},
                 'itemReward fields')
        _int(item['pool'], 1, 4, 'itemReward pool')
        _int(item['count'], 1, 3, 'itemReward count')
        _require('kind' not in item or item['kind'] == 'equipment', 'itemReward kind')
        if 'grade' in item:
            _require(item.get('kind') == 'equipment', 'itemReward grade requires equipment kind')
            _int(item['grade'], 1, 6, 'itemReward grade')
    else:
        _require(any(rewards.values()), 'rewards must include a positive amount when itemReward is absent')
    eligibility = raw.get('eligibility', {'minLevel': 1, 'completedQuest': -1})
    _require(isinstance(eligibility, dict) and set(eligibility) == {'minLevel', 'completedQuest'}, 'eligibility fields')
    _int(eligibility['minLevel'], 1, 999, 'minLevel')
    completed = _int(eligibility['completedQuest'], -1, 2147483647, 'completedQuest')
    _require(completed == -1 or completed > 0, 'completedQuest must be -1 or a positive stock quest ID')
    _require(raw.get('refresh', 'stock') == 'stock', 'unsupported refresh')
    result = copy.deepcopy(raw)
    result['eligibility'] = copy.deepcopy(eligibility)
    result['refresh'] = 'stock'
    return result


def equipment_pool(pool_table, item_catalog, *, grade=None):
    """Keep the native pool's row weights for entries in the equipment category."""
    catalog = {int(row['Name']): row for row in rows(item_catalog)}
    equipment = []
    grade_name = None
    if grade is not None:
        _int(grade, 1, 6, 'itemReward grade')
        grade_name = f'item_type_1_Equip_LV_Enum::NewEnumerator{_EQUIPMENT_GRADES[grade]}'
    for row in rows(pool_table):
        item = _int(value(row, 'item_index'), 1, 2147483647, 'native reward item index')
        _require(item in catalog, 'unknown item in native daily reward pool')
        if (value(catalog[item], 'item_class_main') == 'item_type_0_main_Enum::NewEnumerator0'
                and (grade_name is None or value(catalog[item], 'item_LV') == grade_name)):
            equipment.append(item)
    _require(bool(equipment), 'native daily reward pool has no equipment matching itemReward grade')
    return equipment


def _stock(table, id_field):
    data = rows(table)
    indexed = {}
    for row in data:
        rid = value(row, id_field)
        _int(rid, -2147483648, 2147483647, 'stock quest ID')
        # The stock main table carries 51 placeholder rows with quest index 0.
        _require(rid == 0 or rid not in indexed, 'duplicate stock quest ID')
        indexed[rid] = row
    _require(4501 in indexed, 'missing stock 4501 donor')
    return data, indexed


def _singleton(container, name, amount):
    prop = _prop(container, name)
    _require(isinstance(prop.get('Value'), list) and len(prop['Value']) == 1,
             'unsupported donor array: ' + name)
    _require('IntPropertyData' in prop['Value'][0].get('$type', ''), 'non-int donor array: ' + name)
    prop['Value'][0]['Value'] = amount


def _economy(container, rewards):
    for name, field in _ECONOMY.items():
        _set(container, field, rewards[name])


def _validate_donors(quest, pool, reward):
    layouts = (
        {'QS_quest_index', 'QS_quest_index_next', 'QS_Re_accept?', 'QS_auto_complete?',
         'QS_quest_name_text', 'QS_quest_info_text', 'QS_quest_info_simple_text',
         'QS_info_class', 'QS_main_chapter', 'QS_request_class', 'QS_request_input_class',
         'QS_request_kill_class', 'QS_quest_bunos', 'QS_quest_show_index', 'QS_show_at_begincomplete?'},
        {'QS_day_quest_index', 'QS_day_type', 'QS_day_quest_rank', 'QS_day_accept_check'},
        {'quest_type_index', 'quest_bunos_item_index', 'quest_bunos_eco', 'quest_bunos_item_count'},
    )
    for row, fields in zip((quest, pool, reward), layouts):
        actual = [key(p.get('Name')) for p in row.get('Value', [])]
        _require(set(actual) == fields and len(actual) == len(fields), 'unsupported donor field layout')
    _require(value(quest, 'QS_Re_accept?') is True and value(quest, 'QS_auto_complete?') is True,
             'unsupported donor completion template')
    _require(value(quest, 'QS_request_class') == 'Enum_QS_requist_class::NewEnumerator0', 'unsupported request template')
    _require(value(pool, 'QS_day_type') == 'Enum_QS_quest_day_type::NewEnumerator4'
             and value(pool, 'QS_day_quest_rank') == 1, 'unsupported pool template')
    _require(value(_prop(quest, 'QS_request_kill_class'), 'QS_requist_kill_requist_target') == 1,
             'unsupported rank template')
    kill = _prop(quest, 'QS_request_kill_class')
    _require(value(kill, 'QS_requist_kill_requist_current') == 0
             and value(kill, 'QS_requist_kill_index_array') == []
             and value(kill, 'rate') == 1.0, 'unsupported stock kill template')
    objective = _prop(quest, 'QS_request_input_class')
    indexes = value(objective, 'QS_requist_input_index_array')
    _require(isinstance(indexes, list) and len(indexes) == 1 and indexes[0].get('Value') == 4501
             and value(objective, 'QS_requist_input_requist_target') == 100
             and value(objective, 'QS_requist_input_requist_current') == 0,
             'unsupported stock input template')
    for name in ('QS_quest_name_text', 'QS_quest_info_text', 'QS_quest_info_simple_text'):
        _require('TextPropertyData' in _prop(quest, name).get('$type', ''), 'unsupported text template')
    eco = value(reward, 'quest_bunos_eco')
    _require(isinstance(eco, list) and len(eco) == 1 and isinstance(eco[0].get('Value'), list),
             'unsupported reward economy template')
    # The stock helper indexes these arrays at rank-1, even for a zero count.
    # Main-control AST evidence confirms count=0 bypasses item generation.
    for name in ('quest_bunos_item_index', 'quest_bunos_item_count'):
        _require(isinstance(value(reward, name), list) and len(value(reward, name)) == 1,
                 'unsupported reward item template')
    _require(value(reward, 'quest_bunos_item_index')[0].get('Value') == 2
             and value(reward, 'quest_bunos_item_count')[0].get('Value') == 1,
             'unverified stock reward item template')


def compile_daily_quest_data(registry, quest_table, pool_table, reward_table):
    """Return independent table copies and deterministic ContentID bindings.

    Central lock slots are authoritative; active and tombstone slots are checked
    together. The reserved runtime namespace is 6001..9999 (6000 + slot).
    """
    _require(isinstance(registry, dict) and registry.get('schema') == REGISTRY_SCHEMA, 'registry schema')
    contents = registry.get('contents')
    _require(isinstance(contents, dict), 'registry contents')
    lock = registry.get('contentLock')
    try:
        verified = allocate(list(contents), {kind: 3999 if kind == 'daily-quest' else 2147483647 for kind in KINDS}, lock)
    except (ValueError, TypeError, KeyError) as exc:
        raise DailyQuestAdapterError('invalid central content lock: ' + str(exc)) from exc
    _require(verified == lock, 'registry active contents and central lock disagree')
    ids = []
    for cid, item in contents.items():
        _require(isinstance(item, dict), 'registry content record')
        parsed = ContentID.parse(cid, owner=item.get('provenance', {}).get('modId'))
        _require(item.get('kind') == parsed.kind and item.get('slot') == lock['slots'][cid], 'registry slot/kind mismatch')
        if parsed.kind == 'daily-quest':
            _int(item['slot'], 1, 3999, 'daily quest slot')
            ids.append(cid)
    ids.sort()
    quest_rows, quest_ids = _stock(quest_table, 'QS_quest_index')
    pool_rows, pool_ids = _stock(pool_table, 'QS_day_quest_index')
    reward_rows, reward_ids = _stock(reward_table, 'quest_type_index')
    _validate_donors(quest_ids[4501], pool_ids[4501], reward_ids[4501])
    all_ids = set(quest_ids) | set(pool_ids) | set(reward_ids)
    all_names = {r['Name'] for rs in (quest_rows, pool_rows, reward_rows) for r in rs}
    # Native progress selects the first active quest matching an input ID.
    # A stock quest can use that input even when its own quest ID differs.
    stock_inputs = {
        entry['Value'] for row in quest_rows
        for entry in value(_prop(row, 'QS_request_input_class'), 'QS_requist_input_index_array')
    }
    for cid, slot in list(lock['slots'].items()) + list(lock['tombstones'].items()):
        if ContentID.parse(cid).kind == 'daily-quest':
            runtime_id = 6000 + slot
            _require(runtime_id not in all_ids and str(runtime_id) not in all_names,
                     'reserved daily quest runtime ID collides with stock')
            _require(runtime_id not in stock_inputs, f'daily quest input ID {runtime_id} collides with stock')
    # Pool entries mark daily quests. Positive quest IDs absent from the pool are
    # the verified stock main-quest prerequisites accepted by this schema.
    main_ids = {rid for rid in quest_ids if rid > 0 and rid not in pool_ids}
    definitions = {cid: validate_daily_quest_detail(contents[cid].get('detail')) for cid in ids}
    for cid, detail in definitions.items():
        objective = detail['objective']
        if objective['type'] == AUTHOR_STAGES:
            prefix = asset_namespace(ContentID.parse(cid).mod_id)['unrealRoot'] + '/'
            _require(objective['component'].startswith(prefix), f'{cid}: author-stages component must be owned')
        completed = detail['eligibility']['completedQuest']
        _require(completed == -1 or completed in main_ids, 'completedQuest must name a stock main quest')
    outputs = [copy.deepcopy(t) for t in (quest_table, pool_table, reward_table)]
    bindings = {}
    for cid in ids:
        detail = definitions[cid]
        eligibility = detail['eligibility']
        slot = contents[cid]['slot']
        rid = 6000 + slot
        quest, pool, reward = [copy.deepcopy(source[4501]) for source in (quest_ids, pool_ids, reward_ids)]
        for row in (quest, pool, reward):
            row['Name'] = str(rid)
        _set(quest, 'QS_quest_index', rid)
        for field, suffix, text in [('QS_quest_name_text', 'name', detail['displayName']),
                                    ('QS_quest_info_text', 'description', detail['description']),
                                    ('QS_quest_info_simple_text', 'summary', detail['description'])]:
            prop = _prop(quest, field)
            prop.update(HistoryType='Base', Namespace='G2ModSDK.' + cid,
                        Value=cid + '.' + suffix, CultureInvariantString=text)
        objective = _prop(quest, 'QS_request_input_class')
        _singleton(objective, 'QS_requist_input_index_array', rid)
        _set(objective, 'QS_requist_input_requist_target', detail['objective']['count'])
        _set(objective, 'QS_requist_input_requist_current', 0)
        bonus = _prop(quest, 'QS_quest_bunos')
        _economy(bonus, detail['rewards'])
        _set(bonus, 'QS_bunos_item_index_array', [])
        _set(bonus, 'QS_bunos_item_index_array_random', [])
        _set(pool, 'QS_day_quest_index', rid)
        check = _prop(pool, 'QS_day_accept_check')
        _set(check, 'player_LV', eligibility['minLevel'])
        _set(check, 'QS_quest_complete', eligibility['completedQuest'])
        _set(reward, 'quest_type_index', rid)
        _economy(value(reward, 'quest_bunos_eco')[0], detail['rewards'])
        item = detail.get('itemReward', {'pool': 0, 'count': 0})
        _singleton(reward, 'quest_bunos_item_index', item['pool'])
        _singleton(reward, 'quest_bunos_item_count', item['count'])
        for table, row in zip(outputs, (quest, pool, reward)):
            rows(table).append(row)
        bindings[cid] = {'runtimeId': rid, 'slot': slot, 'objective': detail['objective']['type'],
                         'count': detail['objective']['count'], 'rewards': copy.deepcopy(detail['rewards']),
                         'sourceContentID': cid}
        if detail['objective']['type'] == AUTHOR_STAGES:
            bindings[cid]['component'] = detail['objective']['component']
        if 'itemReward' in detail:
            bindings[cid]['itemReward'] = detail['itemReward']
    for table in outputs:
        _sync_namemap(table)
    return dict(zip(('questTable', 'poolTable', 'rewardTable'), outputs),
                bindings=bindings, pendingRoutes=PENDING_ROUTES)
