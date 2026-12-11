"""Extend the measured stock trait-page role-to-row dispatch."""

import copy
import r71_ammo_shoot_bytecode as D
from r7_merged_cooked_common import function_export
from sdk.character_ability_data_adapter import BLOCK_ROWS, FIRST_ROW, FIRST_ORDINAL
TARGET = 'get_player_character_type'
STOCK, ARM, BSIZE, FALLBACK, RETURN, END = 6, 45, 51, 550, 861, 863
BODY_SIZES, BODY_ADDRESSES = (23, 23, 5), (555, 578, 601)
MIN_ORD, MAX_ORD = FIRST_ORDINAL, 254
def _fail(message):
    raise ValueError(message)
def _expect(actual, expected, label):
    if actual != expected:
        _fail('%s: %r != %r' % (label, actual, expected))
def _range(ordinal):
    first = FIRST_ROW + (ordinal - FIRST_ORDINAL) * BLOCK_ROWS
    return first, first + BLOCK_ROWS - 1
def _check_stock(code, nodes, ordinals):
    _expect((len(code), len(nodes)), (41, 41), 'stock node count')
    for role in range(STOCK):
        cmp_i, jump_i = 8 + 2 * role, 9 + 2 * role
        address = 280 + ARM * role
        _expect((nodes[cmp_i]['address'], nodes[cmp_i]['size'], nodes[cmp_i]['kind']), (address, 31, 'EX_LetBool'), 'comparison layout')
        _expect('NotEqual_ByteByte(character_type_LOCO' in nodes[cmp_i]['text'], True, 'comparison text')
        _expect(code[cmp_i]['AssignmentExpression']['Parameters'][1]['Value'], role, 'stock ordinal')
        _expect((nodes[jump_i]['address'], nodes[jump_i]['size']), (address + 31, 14), 'branch layout')
    _expect((nodes[20]['address'], nodes[20]['size']), (FALLBACK, 5), 'fallback layout')
    _expect(code[20]['CodeOffset'], RETURN, 'fallback target')
    for offset, (address, size) in enumerate(zip(BODY_ADDRESSES, BODY_SIZES)):
        _expect((nodes[21 + offset]['address'], nodes[21 + offset]['size']), (address, size), 'body layout')
    _expect((nodes[39]['address'], nodes[39]['kind']), (RETURN, 'EX_Return'), 'return')
    _expect((nodes[40]['address'], nodes[40]['kind']), (END, 'EX_EndOfScript'), 'end')
    for ordinal in ordinals:
        if isinstance(ordinal, bool) or not isinstance(ordinal, int):
            _fail('ordinal must be an int')
        if not MIN_ORD <= ordinal <= MAX_ORD:
            _fail('ordinal outside supported range')
    _expect(len(set(ordinals)), len(ordinals), 'unique ordinals')
def extend_character_trait_range(asset, ordinals):
    asset = copy.deepcopy(asset)
    ordinals = list(ordinals)
    function = function_export(asset, TARGET)
    code = function['ScriptBytecode']
    nodes = D.decode(asset, function)['nodes']
    _check_stock(code, nodes, ordinals)
    ordinals.sort()
    count = len(ordinals)
    if not count:
        return asset
    return_offset = RETURN + ARM * count
    arms, bodies = [], []
    for index, ordinal in enumerate(ordinals):
        body_address = END + ARM * count + BSIZE * index
        arm = [copy.deepcopy(code[8]), copy.deepcopy(code[9])]
        arm[0]['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        arm[1]['CodeOffset'] = body_address
        body = copy.deepcopy(code[21:24])
        first, last = _range(ordinal)
        for slot, value in ((0, first), (1, last)):
            expression = body[slot]['Expression']
            _expect(D.type_name(expression), 'EX_IntConst', 'body constant')
            expression['Value'] = value
        body[2]['CodeOffset'] = return_offset
        arms.extend(arm)
        bodies.extend(body)
    D.relocate(function, FALLBACK, ARM * count)
    D.relocate(function, END + ARM * count, BSIZE * count)
    code[20:20] = arms
    code[len(code) - 1:len(code) - 1] = bodies
    patched = D.decode(asset, function)['nodes']
    _expect(len(patched), 41 + 5 * count, 'patched node count')
    for index in range(count):
        arm_address = FALLBACK + ARM * index
        _expect((patched[20 + 2 * index]['address'], patched[21 + 2 * index]['address']), (arm_address, arm_address + 31), 'patched arm')
        body_index = 40 + 2 * count + 3 * index
        body_address = END + ARM * count + BSIZE * index
        for offset, size in enumerate(BODY_SIZES):
            _expect((patched[body_index + offset]['address'], patched[body_index + offset]['size']), (body_address + sum(BODY_SIZES[:offset]), size), 'patched body')
        _expect(code[body_index + 2]['CodeOffset'], return_offset, 'patched return')
    return asset
