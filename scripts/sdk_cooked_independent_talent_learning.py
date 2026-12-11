"""Route registered passive-tree ranks into the native save transaction."""
from copy import deepcopy

from sdk.talent_unlocks import bind_unlock_conditions
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import FUNCTION
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph
from scripts.sdk_cooked_talent_predicates import bind_talent_query, call_query, _op


ROUTES = (
    ('K2Node_SwitchEnum_CmpSuccess_15', 'K2Node_Event_spell_class',
     'Spell_map_LOCO', 'SSS_Spell_map_save_data', 'Add_Spell_type', 'K2Node_Event_spell_type_1'),
    ('K2Node_SwitchEnum_CmpSuccess_19', 'K2Node_CustomEvent_spell_class',
     'Spell_map_LOCO_target', 'SSS_Spell_map_save_data_target',
     'Add_Spell_type_target', 'K2Node_CustomEvent_spell_type_3'),
)


def _only_index(values, condition, description):
    matches = [i for i, value in enumerate(values) if condition(value)]
    if len(matches) != 1:
        raise ValueError(f'expected one native {description}')
    return matches[0]


def extend_independent_talent_learning(player, ordinals, *, unlock_rules=None, daily_ids=None, condition_providers=None):
    """Reuse native debit, rank and persistence without changing stock tier counts."""
    ordinals = tuple(ordinals)
    if any(type(value) is not int or not 6 <= value < 255 for value in ordinals):
        raise ValueError('invalid independent talent tree ordinal')
    if len(set(ordinals)) != len(ordinals):
        raise ValueError('duplicate independent talent tree ordinal')
    rules = {row: bind_unlock_conditions(rule, condition_providers or {})
             for row, rule in (unlock_rules or {}).items()}
    if any(type(row) is not int or not 0 < row <= 2**31 - 1 for row in rules):
        raise ValueError('invalid unlock talent row')
    if rules and not ordinals:
        raise ValueError('unlock rules require registered independent trees')
    result = deepcopy(player)
    if not ordinals:
        return result

    original = capture_graph(result, FUNCTION)
    graph = next(e for e in result['Exports'] if e['ObjectName'] == FUNCTION)
    code = graph['ScriptBytecode']
    text = [render(result, op) for op in code]
    inserts = {}
    query = bind_talent_query(result, rules, daily_ids or {})
    for comparator, class_param, rank_map, save, rank_id, event_id in ROUTES:
        first = _only_index(
            text, lambda line: line == f'{comparator} := NotEqual_ByteByte({class_param}, 0)',
            'talent classification chain',
        )
        if (text[first:first + 8:2] != [
            f'{comparator} := NotEqual_ByteByte({class_param}, {category})'
            for category in range(4)
        ] or text[first + 8] != 'pop'):
            raise ValueError('native talent classification chain changed')
        rank_write = _only_index(
            text[first - 30:first], lambda line: line.startswith(f'EX_ObjectConst.Map_Add({rank_map}, '),
            'talent rank update',
        ) + first - 30
        gate = rank_write + 1
        if 'LessEqual_IntInt(' not in text[gate]:
            raise ValueError('native talent floor bookkeeping changed')
        save_rank = _only_index(text[first + 8:first + 65], lambda line: line.startswith(save + '('),
                                'talent rank persistence') + first + 8
        if not text[save_rank + 1].startswith('save_D_slot_loco_end('):
            raise ValueError('native talent rank save is not committed')
        destination = original[id(code[save_rank])][0]
        branch_pair = []
        for ordinal in sorted(ordinals):
            compare, branch = deepcopy(code[first:first + 2])
            compare['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
            branch['CodeOffset'] = destination
            branch_pair.extend((compare, branch))
        inserts[gate] = branch_pair
        if rules:
            assignment = _only_index(text, lambda line: line == f'let {rank_id} := {event_id}',
                                     'talent event ID')
            debit = _only_index(text[assignment - 12:assignment],
                                lambda line: 'Subtract_IntInt(' in line and 'Point_skill_current' in line,
                                'talent point debit') + assignment - 13
            if not text[debit].startswith('GSS_Point_skill_current'):
                raise ValueError('native pre-debit point read changed')
            scratch = deepcopy(code[first]['VariableExpression'])
            inserts[debit] = [
                _op('EX_LetBool', VariableExpression=deepcopy(scratch),
                    AssignmentExpression=call_query(query, deepcopy(code[assignment]['Expression']))),
                _op('EX_PopExecutionFlowIfNot', BooleanExpression=scratch),
            ]

    updated = []
    for index, original_op in enumerate(code):
        updated.extend(inserts.get(index, ()))
        updated.append(original_op)
    graph['ScriptBytecode'] = updated
    relocate_graph(result, FUNCTION, original)
    return result
