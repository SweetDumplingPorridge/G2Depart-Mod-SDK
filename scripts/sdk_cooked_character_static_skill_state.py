"""Register independent static learned-skill maps and native aggregation.

No donor's learned entries are copied. New Map<int,int> fields use the same
implicit empty construction default as the six native SaveS skill maps.
"""
from copy import deepcopy

from scripts.sdk_character_action_audit import C, expression_size
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph, audit_graph

GET = 'GSS_Spell_map_state_save_data'
SET = 'SSS_Spell_map_state_save_data'
MERGE = 'make_uint_spell_map_state_loco'
STOCK = 'Spell_map_save_state_data_AYA'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _export(asset, name):
    matches = [e for e in asset['Exports'] if e['ObjectName'] == name]
    _require(len(matches) == 1, 'expected one export: ' + name)
    return matches[0]


def field_name(role):
    return f'G2SDK_Spell_map_save_state_data_{role:03}'


def _rename_field(asset, value, role):
    count = 0
    for node in C.walk(value):
        if isinstance(node, dict) and node.get('Path') == [STOCK]:
            owner = node.get('ResolvedOwner', 0)
            _require(owner < 0 and asset['Imports'][-owner - 1]['ObjectName'] == 'GG_save_S_C',
                     'unexpected static skill map owner')
            node['Path'] = [field_name(role)]
            count += 1
    return count


def _extend_accessor(player, function, roles):
    fn = _export(player, function)
    code = fn['ScriptBytecode']
    _require(fn['ScriptBytecodeSize'] == 597 and len(code) == 26,
             'static skill accessor already extended or drifted: ' + function)
    for role in range(6):
        guard, jump = code[role * 2:role * 2 + 2]
        _require(C.type_name(guard) == 'EX_LetBool' and C.type_name(jump) == 'EX_JumpIfNot'
                 and guard['AssignmentExpression']['Parameters'][1]['Value'] == role
                 and jump['CodeOffset'] == 275 + 54 * role, 'native static skill guard drifted')
    _require(C.type_name(code[12]) == 'EX_Jump' and code[12]['CodeOffset'] == 594
             and C.type_name(code[24]) == 'EX_Return' and C.type_name(code[25]) == 'EX_EndOfScript',
             'native static skill accessor tail drifted')
    old = capture_graph(player, function)
    roots = list(code)
    guards, bodies, entries = [], [], []
    for role in roles:
        pair = deepcopy(roots[:2])
        pair[0]['AssignmentExpression']['Parameters'][1]['Value'] = role
        body = deepcopy(roots[13:15])
        expected = 2 if function == GET else 3
        _require(_rename_field(player, body[0], role) == expected, 'static skill assignment donor drifted')
        guards.extend(pair)
        bodies.extend(body)
        entries.append((pair[1], body[0]))
    # Native RES still falls through to its original Return. New bodies are
    # branch targets after Return and jump back to that Return, as other native
    # SDK accessors do. Serialization continues until EX_EndOfScript.
    fn['ScriptBytecode'] = roots[:12] + guards + roots[12:-1] + bodies + roots[-1:]
    relocate_graph(player, function, old)
    positions, offset = {}, 0
    for node in fn['ScriptBytecode']:
        positions[id(node)] = offset
        offset += expression_size(node)
    for jump, body in entries:
        jump['CodeOffset'] = positions[id(body)]
    _require(audit_graph(player, function)['exact'], 'static skill accessor transfer failed')


def _extend_aggregation(player, roles):
    fn = _export(player, MERGE)
    roots = list(fn['ScriptBytecode'])
    _require(fn['ScriptBytecodeSize'] == 6475 and len(roots) == 160,
             'static skill aggregation already extended or drifted')
    _require(C.type_name(roots[139]) == 'EX_Jump' and roots[139]['CodeOffset'] == 6472
             and C.type_name(roots[158]) == 'EX_Return' and C.type_name(roots[159]) == 'EX_EndOfScript',
             'native aggregate tail drifted')
    old = capture_graph(player, MERGE)
    additions, loops = [], []
    for role in roles:
        main = deepcopy(roots[1:24])
        counter = deepcopy(roots[140:143])
        _require(_rename_field(player, main, role) == 8, 'native aggregate map references drifted')
        comparison = main[17]
        _require(C.type_name(comparison) == 'EX_LetBool'
                 and comparison['AssignmentExpression']['Parameters'][1]['Value'] == 0,
                 'native aggregate own-role exclusion drifted')
        comparison['AssignmentExpression']['Parameters'][1]['Value'] = role
        _require(C.type_name(main[6]) == C.type_name(main[13]) == 'EX_JumpIfNot'
                 and C.type_name(main[8]) == 'EX_PushExecutionFlow'
                 and C.type_name(counter[2]) == 'EX_Jump', 'native aggregate loop layout drifted')
        additions.extend(main + counter)
        loops.append((main, counter))
    fn['ScriptBytecode'] = roots[:-1] + additions + roots[-1:]
    # First relocate every original transfer and copied donor transfer using
    # verified native anchors, then assign the cloned loop's explicit edges.
    # The copied AYA scratch variables are reset for each sequential loop.
    relocate_graph(player, MERGE, old)
    positions, offset = {}, 0
    for node in fn['ScriptBytecode']:
        positions[id(node)] = offset
        offset += expression_size(node)
    roots[139]['CodeOffset'] = positions[id(loops[0][0][0])]
    for index, (main, counter) in enumerate(loops):
        next_root = loops[index + 1][0][0] if index + 1 < len(loops) else roots[158]
        main[6]['CodeOffset'] = positions[id(next_root)]
        main[13]['CodeOffset'] = positions[id(main[17])]
        main[8]['PushingAddress'] = positions[id(counter[0])]
        counter[2]['CodeOffset'] = positions[id(main[4])]
    _require(audit_graph(player, MERGE)['exact'], 'static skill aggregation transfer failed')


def extend_static_skill_state(player, static_save, ordinals):
    """Return player/staticSave copies with independent registered spell maps.

    A collection of ordinals (or a mapping whose keys are ordinals) carries
    the registration contract. Every role owns its own map; donor values are
    never used to select saved map contents.
    """
    _require(isinstance(ordinals, (dict, list, tuple, set, frozenset))
             and all(type(role) is int and 6 <= role <= 254 for role in ordinals)
             and len(set(ordinals)) == len(ordinals), 'invalid static skill-state ordinals')
    roles = sorted(ordinals)
    player, save = deepcopy((player, static_save))
    if not roles:
        return dict(player=player, staticSave=save)
    cls, cdo = _export(save, 'GG_save_S_C'), _export(save, 'Default__GG_save_S_C')
    props = {p['Name']: p for p in cls['LoadedProperties']}
    donor = props.get(STOCK)
    _require(donor is not None and donor['SerializedType'] == 'MapProperty'
             and donor['KeyProp']['SerializedType'] == donor['ValueProp']['SerializedType'] == 'IntProperty',
             'missing native static skill Map<int,int> donor')
    _require(not any(p['Name'] == STOCK for p in cdo['Data']), 'unexpected populated native skill CDO')
    for role in roles:
        name = field_name(role)
        _require(name not in props, 'static skill map already registered: ' + name)
        prop = deepcopy(donor)
        prop['Name'] = name
        prop['KeyProp']['Name'] = name
        prop['ValueProp']['Name'] = name + '_Value'
        cls['LoadedProperties'].append(prop)
        props[name] = prop
        for asset in (player, save):
            for text in (name, name + '_Value'):
                if text not in asset['NameMap']:
                    asset['NameMap'].append(text)
    _extend_accessor(player, GET, roles)
    _extend_accessor(player, SET, roles)
    _extend_aggregation(player, roles)
    return dict(player=player, staticSave=save)
