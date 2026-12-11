"""Route filtered author daily rewards through the stock completion transaction."""
from copy import deepcopy

from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _export, _import, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names


COMPLETE = 'QS_request_complete'
POOL_IDS = 'G2SDKDailyEquipmentQuestIds'
MATCHED = 'G2SDKDailyEquipmentMatched'
ROLL_INDEX = 'G2SDKDailyEquipmentRollIndex'


def _int(value):
    return _op('EX_IntConst', Value=value)


def extend_daily_equipment_rewards(master, by_pool, items):
    """Select one eligible item for each native roll of a declared filtered quest."""
    if not by_pool:
        return master
    asset = deepcopy(master)
    fn = _export(asset, COMPLETE)
    owner = asset['Exports'].index(fn) + 1
    old = capture_graph(asset, COMPLETE)
    code = fn['ScriptBytecode']
    roll, = [op for op in code if op.get('VirtualFunctionName') == 'get_random_item_bunos_array']
    index = code.index(roll)
    next_step = code[index + 1]
    if (render(asset, roll) != 'get_random_item_bunos_array(item_rank_cache, CallFunc_get_random_item_bunos_array_item_index)'
            or 'Array_Add(day_random_item_bunos_cache, CallFunc_get_random_item_bunos_array_item_index)'
            not in render(asset, next_step)
            or 'LessEqual_IntInt(___int_Variable, item_count_cache)' not in render(asset, code[index - 3])):
        raise ValueError('native daily reward sampler boundary changed')

    contains, = [op['AssignmentExpression'] for op in code
                 if 'Array_Contains(QS_quest_index_02_current, quest_index_cache)' in render(asset, op)
                 and 'AssignmentExpression' in op]
    props = {prop['Name']: prop for prop in fn['LoadedProperties']}
    for donor, name, kind in (
        ('day_random_item_bunos_cache', POOL_IDS, 'ArrayProperty'),
        ('CallFunc_Array_Contains_ReturnValue', MATCHED, 'BoolProperty'),
        ('CallFunc_get_random_item_bunos_array_item_index', ROLL_INDEX, 'IntProperty'),
    ):
        if name in props or props[donor]['SerializedType'] != kind:
            raise ValueError('native daily reward field template changed')
        fn['LoadedProperties'].append(dict(deepcopy(props[donor]), Name=name))
    quest_ids = _var(POOL_IDS, owner, local=True)
    matched = _var(MATCHED, owner, local=True)
    roll_index = _var(ROLL_INDEX, owner, local=True)
    random_int = _import(asset, 'RandomIntegerInRange')
    if random_int not in fn['CreateBeforeSerializationDependencies']:
        fn['CreateBeforeSerializationDependencies'].append(random_int)
    add_names(asset, (POOL_IDS, MATCHED, ROLL_INDEX))

    blocks, guards = [], []
    grant_pc = old[id(next_step)][0]
    roll_pc = old[id(roll)][0]
    for pool, registered in sorted(by_pool.items()):
        candidates = items[pool]
        test = deepcopy(contains)
        test['ContextExpression']['Parameters'][0] = deepcopy(quest_ids)
        test['RValuePointer'] = deepcopy(matched['Variable'])
        choose_index = _op('EX_CallMath', StackNode=random_int, Parameters=[_int(0), _int(len(candidates) - 1)])
        choose_item = _op('EX_SwitchValue', IndexTerm=deepcopy(roll_index), EndGotoOffset=0, DefaultTerm=_int(candidates[0]),
                         Cases=[{'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.FKismetSwitchCase, UAssetAPI',
                                 'CaseIndexValueTerm': _int(i), 'CaseTerm': _int(item), 'NextOffset': 0}
                                for i, item in enumerate(candidates)])
        guard = _op('EX_JumpIfNot', BooleanExpression=deepcopy(matched), CodeOffset=roll_pc)
        guards.append(guard)
        blocks.append([
            _op('EX_SetArray', AssigningProperty=deepcopy(quest_ids), ArrayInnerProp=None,
                Elements=[_int(rid) for rid in sorted(registered)]),
            _assign(deepcopy(matched), test, 'EX_LetBool'),
            guard,
            # UE4.27 evaluates the switch index as a property reference with no result buffer.
            _assign(deepcopy(roll_index), choose_index),
            _assign(deepcopy(roll['Parameters'][1]), choose_item),
            _op('EX_Jump', CodeOffset=grant_pc),
        ])
    code[index:index] = [node for block in blocks for node in block]
    relocate_graph(asset, COMPLETE, old)
    pc = sum(map(expression_size, code[:index]))
    for guard, block in zip(guards, blocks, strict=True):
        pc += sum(map(expression_size, block))
        guard['CodeOffset'] = pc
    if not audit_graph(asset, COMPLETE)['exact']:
        raise ValueError('filtered native daily roll failed VM verification')
    return asset
