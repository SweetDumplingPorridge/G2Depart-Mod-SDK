"""Extend the measured stock squad-hover role-to-trait-row dispatch."""
import copy

import r71_ammo_shoot_bytecode as D
from r7_merged_cooked_common import function_export
from sdk.character_ability_data_adapter import BLOCK_ROWS, FIRST_ROW, FIRST_ORDINAL


def _expect(actual, expected, label):
    if actual != expected:
        raise ValueError(f'{label}: {actual!r} != {expected!r}')


def extend_character_hover_range(asset, ordinals):
    asset = copy.deepcopy(asset)
    ordinals = list(ordinals)
    for ordinal in ordinals:
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or not FIRST_ORDINAL <= ordinal <= 254:
            raise ValueError('ordinal must be an int in 6..254')
    _expect(len(set(ordinals)), len(ordinals), 'unique ordinals')
    ordinals.sort()
    fn = function_export(asset, 'get_character_info')
    code = fn['ScriptBytecode']
    nodes = D.decode(asset, fn, native_text=True)['nodes']
    _expect((fn['ScriptBytecodeSize'], len(code)), (2952, 100), 'stock function')
    for role in range(6):
        i = 13 + role * 2
        _expect((nodes[i]['address'], nodes[i]['size'], nodes[i]['kind']),
                (369 + 45 * role, 31, 'EX_LetBool'), 'stock guard')
        _expect('NotEqual_ByteByte(character_type,' in nodes[i]['text'], True, 'guard variable')
        _expect(code[i]['AssignmentExpression']['Parameters'][1]['Value'], role, 'stock ordinal')
        _expect((nodes[i + 1]['size'], nodes[i + 1]['kind']), (14, 'EX_JumpIfNot'), 'guard jump')
    _expect((nodes[25]['address'], nodes[25]['kind']), (639, 'EX_PopExecutionFlow'), 'fallback')
    _expect((nodes[99]['address'], nodes[99]['kind']), (2951, 'EX_EndOfScript'), 'end')
    for i, address, size in ((53, 1649, 23), (54, 1672, 23), (55, 1695, 5)):
        _expect((nodes[i]['address'], nodes[i]['size']), (address, size), 'donor body')
    _expect(code[55]['CodeOffset'], 686, 'shared loop')
    for i, variable in ((53, 'loop_first_index'), (54, 'loop_last_index')):
        _expect((nodes[i]['kind'], D.C.variable_name(code[i]['Variable']),
                 D.type_name(code[i]['Expression'])), ('EX_Let', variable, 'EX_IntConst'), 'range assignment')
    count = len(ordinals)
    if not count:
        return asset
    arms, bodies = [], []
    for index, ordinal in enumerate(ordinals):
        arm = copy.deepcopy(code[13:15])
        arm[0]['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        arm[1]['CodeOffset'] = 2951 + 45 * count + 51 * index
        body = copy.deepcopy(code[53:56])
        first = FIRST_ROW + (ordinal - FIRST_ORDINAL) * BLOCK_ROWS
        body[0]['Expression']['Value'] = first
        body[1]['Expression']['Value'] = first + BLOCK_ROWS - 1
        body[2]['CodeOffset'] = 686 + 45 * count
        arms.extend(arm)
        bodies.extend(body)
    D.relocate(fn, 639, 45 * count)
    D.relocate(fn, 2951 + 45 * count, 51 * count)
    code[25:25] = arms
    code[-1:-1] = bodies
    D.decode(asset, fn, native_text=True)
    return asset
