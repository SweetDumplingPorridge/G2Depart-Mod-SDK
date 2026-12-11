"""Write the selected Mod Profile at the native dynamic-bank commit."""

from copy import deepcopy

from sdk.platform_sdk import canonical_json
from scripts import r7_heavy_dualammo_common as vm, r71_ammo_shoot_bytecode as bytecode
from scripts.sdk_cooked_blink_module import _context, _export, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import _entry_call, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names
from scripts.sdk_cooked_runtime_state import (
    BANK_CLASS, GRAPH, PLAYER_CLASS, _bind_ordinary_commit, _donors, _finish, _guard, _local_control_guards,
    _math, _property, _register_function, _require_refs, _return, _local_call,
)


PROFILE_FIELD = 'G2SDKWorldProfile'
PROFILE_WRITE = 'G2SDKWriteWorldProfile'
SAVE = 'save_D_slot_loco_end'
SAVE_ROUTES = (SAVE, 'save_D_slot_loco_start', 'load_D_slot_loco')


def _bind_new_world(player, writer):
    graph = _export(player, GRAPH)
    ref = player['Exports'].index(graph) + 1
    wrapper = _export(player, 'create_save_slot')
    entries = [node['Parameters'][0]['Value'] for node in wrapper['ScriptBytecode']
               if _entry_call(node, ref, GRAPH) and len(node.get('Parameters', ())) == 1
               and vm.type_name(node['Parameters'][0]) == 'EX_IntConst']
    if len(entries) != 1:
        raise ValueError('could not identify the native world creation entry')
    original = capture_graph(player, GRAPH)
    code = graph['ScriptBytecode']
    start, = (i for i, node in enumerate(code) if original[id(node)][0] == entries[0])
    window = [bytecode.render(player, op) for op in code[start:start + 26]]
    sites = [i for i, op in enumerate(window) if 'SaveGameToSlot(GG_save_D,' in op]
    if len(sites) != 1 or sites[0] < 4:
        raise ValueError('could not identify the native new-world dynamic bank write')
    i = sites[0]
    created, assigned, number, filename, commit = window[i - 4:i + 1]
    number_value = number.split(' := ')[0].removeprefix('let ')
    filename_value = filename.split(' := ')[0].removeprefix('let ')
    if (not created.split(' := ')[-1].startswith('CreateSaveGameObject(')
            or assigned != 'GG_save_D := ' + created.split(' := ')[0]
            or not number.endswith('Conv_IntToString(player_ID)')
            or not filename.endswith(f'Concat_StrStr(save_slot_name_D, {number_value})')
            or not commit.endswith(f'SaveGameToSlot(GG_save_D, {filename_value}, 0)')):
        raise ValueError('native new-world dynamic bank write changed')
    code.insert(start + i, _local_call(writer, _inherited(player, 'player_ID')))
    relocate_graph(player, GRAPH, original)
    if writer not in graph['CreateBeforeSerializationDependencies']:
        graph['CreateBeforeSerializationDependencies'].append(writer)


def extend_world_profile(player, dynamic_save, profile):
    """Apply the profile belonging to the effective Pak on a normal local save."""
    payload = canonical_json(profile)
    if not payload.isascii() or len(payload) > 65535:
        raise ValueError('world profile must fit in one ASCII Cooked string')
    player, bank = deepcopy((player, dynamic_save))
    bank_class = _export(bank, BANK_CLASS)
    if any(prop['Name'] == PROFILE_FIELD for prop in bank_class['LoadedProperties']):
        raise ValueError('world profile already installed in dynamic bank')
    native = _export(player, SAVE)
    donor, = (p for p in native['LoadedProperties'] if p['Name'] == 'CallFunc_Conv_IntToString_ReturnValue')
    if donor['SerializedType'] != 'StrProperty':
        raise ValueError('native world profile string donor changed type')
    bank_class['LoadedProperties'].append(_property(donor, PROFILE_FIELD, 'CPF_None'))
    add_names(bank, (PROFILE_FIELD, 'StrProperty'))
    add_names(player, (PROFILE_FIELD,))

    cls = _export(player, PLAYER_CLASS)
    donors, bank_type = _donors(player)
    expected_slot = 'ExpectedWorldSlot'
    fn, index = _register_function(player, cls, PROFILE_WRITE, [
        _property(donors['int'], expected_slot, 'CPF_BlueprintVisible, CPF_BlueprintReadOnly, CPF_Parm'),
    ])
    bank_obj = _inherited(player, 'GG_save_D')
    expected = _var(expected_slot, index, local=True)
    guards = [_guard(condition) for condition in (
        *_local_control_guards(player),
        _math(player, 'GreaterEqual_IntInt', deepcopy(expected), _op('EX_IntConst', Value=0)),
        _math(player, 'EqualEqual_IntInt', expected, _inherited(player, 'player_ID')),
        _math(player, 'IsValid', deepcopy(bank_obj)),
    )]
    field = _var(PROFILE_FIELD, bank_type)
    pointer = deepcopy(field['Variable'])
    assign = _op('EX_Let', Value=pointer,
                 Variable=_context(bank_obj, field, deepcopy(pointer)),
                 Expression=_op('EX_StringConst', Value=payload))
    _finish(fn, [*guards, assign, _return(), _op('EX_EndOfScript')],
            [(guard, len(guards) + 1) for guard in guards])
    _require_refs(fn, (bank_type,), vm.walk)
    for name in SAVE_ROUTES:
        _bind_ordinary_commit(player, index, name)
    _bind_new_world(player, index)
    return player, bank
