"""Keep the native weapon box draft alive across a research round trip."""

from copy import deepcopy
import re

from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_cooked_blink_module import _assign, _export, _op, _var
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names
from scripts.sdk_cooked_runtime_damage_events import _prop


BOX_GRAPH = 'ExecuteUbergraph_UI_main_weapon_box'
PLAYER_GRAPH = 'ExecuteUbergraph_Player_BP_Child'
PLAYER_PATH = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child.uasset'
PENDING = 'G2SDKWeaponBoxDraftPending'
RESUMING = 'G2SDKResumingWeaponBoxDraft'
WIDGET_FACTORY = re.compile(r'(CallFunc_Create_ReturnValue(?:_\d+)?) := EX_ObjectConst\.Create\(')


def _flag(asset, owner, donor, name):
    cls = _export(asset, owner)
    if any(prop['Name'] == name for prop in cls['LoadedProperties']):
        raise ValueError('weapon box draft state is already installed')
    prop = _prop(cls, donor, 'BoolProperty')
    cls['LoadedProperties'].append(dict(deepcopy(prop), Name=name, PropertyFlags='CPF_Transient'))
    add_names(asset, [name])
    return _var(name, asset['Exports'].index(cls) + 1)


def _condition(flag, destination):
    return _op('EX_JumpIfNot', BooleanExpression=deepcopy(flag), CodeOffset=destination)


def _insert_at_anchor(code, old, index, value):
    old[id(value)] = old.pop(id(code[index]))
    code.insert(index, value)


def _weapon_box(box):
    resume = _flag(box, 'UI_main_weapon_box_C', 'can_click', RESUMING)
    old = capture_graph(box, BOX_GRAPH)
    code = _export(box, BOX_GRAPH)['ScriptBytecode']
    names = tuple(op.get('VirtualFunctionName') for op in code)
    sequence = ('update_skill_same_weapon', 'update_player_weapon', 'update_AI_weapon',
                'update_player_weapon_attach', 'update_AI_weapon_attach', 'get_weapon_attach_store', 'update_ECO_bullet')
    index, = [i for i in range(len(code)) if names[i:i + len(sequence)] == sequence]
    first_load, store = index + 1, index + 5
    load_pc, store_pc = (old[id(code[i])][0] for i in (first_load, store))
    _insert_at_anchor(code, old, store, _assign(deepcopy(resume), _op('EX_False'), 'EX_LetBool'))
    code[first_load:first_load] = [_condition(resume, load_pc), _op('EX_Jump', CodeOffset=store_pc)]
    relocate_graph(box, BOX_GRAPH, old)


def _player(player):
    pending = _flag(player, 'Player_BP_Child_C', 'look_start', PENDING)
    add_names(player, [RESUMING])
    old = capture_graph(player, PLAYER_GRAPH)
    code = _export(player, PLAYER_GRAPH)['ScriptBytecode']
    remove, opened, research = ('UI_weapon_box.RemoveFromParent()', 'UI_weapon_box.AddToViewport(1)',
                                'UI_attach_box.AddToViewport(1)')
    lines = [render(player, op) for op in code]
    starts = []
    for i, line in enumerate(lines[:-5]):
        if line != remove:
            continue
        factory = WIDGET_FACTORY.match(lines[i + 1])
        if factory is not None and lines[i + 4] == f'UI_weapon_box := {factory[1]}':
            starts.append((i, factory[1]))
    if len(starts) != 1:
        raise ValueError('weapon box draft: expected one native widget factory')
    (start, local), = starts
    index = start + 1
    if (not lines[index + 2].startswith(f'SetBoolPropertyByName({local}, "is_switch_creat?",')
            or lines[index + 4] != opened):
        raise ValueError('weapon box draft: native widget factory has changed')
    research_index, = [i for i, line in enumerate(lines) if line == research]
    if (not lines[research_index - 2].startswith('SetBoolPropertyByName(')
            or '"is_switch_creat?", K2Node_Event_is_switch_creat_)' not in lines[research_index - 2]):
        raise ValueError('weapon box draft: native research switch has changed')
    create_pc, open_pc = (old[id(code[i])][0] for i in (index, index + 4))
    template = code[index + 2]
    incoming = deepcopy(template['Parameters'][2])
    research_switch = deepcopy(code[research_index - 2]['Parameters'][2])
    box_ref = code[start]['ObjectExpression']

    def set_flag(name):
        call = deepcopy(template)
        call['Parameters'][0] = deepcopy(box_ref)
        call['Parameters'][1]['Value'] = name
        call['Parameters'][2] = _op('EX_True')
        return call

    # The stock invalid-widget jump still reaches the factory. The reuse path
    # is only reachable after the original validity check and menu guards.
    resume = [_condition(incoming, create_pc), _condition(pending, create_pc),
              set_flag('is_switch_creat?'), set_flag(RESUMING), _op('EX_Jump', CodeOffset=open_pc)]
    research_entry = code[research_index]
    _insert_at_anchor(code, old, index + 4, _assign(deepcopy(pending), _op('EX_False'), 'EX_LetBool'))
    code[index:index] = resume
    _insert_at_anchor(code, old, code.index(research_entry),
                      _assign(deepcopy(pending), research_switch, 'EX_LetBool'))
    relocate_graph(player, PLAYER_GRAPH, old)


def extend_weapon_box_draft(box, player):
    """Reuse the same draft on return from research; direct opens create a fresh draft."""
    box, player = deepcopy((box, player))
    _weapon_box(box)
    _player(player)
    return box, player
