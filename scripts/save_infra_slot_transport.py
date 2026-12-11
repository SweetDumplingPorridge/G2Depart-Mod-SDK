"""Cooked slot transport for the standalone Save Infrastructure Mod."""
from copy import deepcopy

import r71_ammo_shoot_bytecode as bytecode
from r7_heavy_dualammo_common import vm_size
from r7_merged_cooked_common import function_export, named_export
from r72_research_dropdown_widget import remap_import

ACTIVE_SLOT = 'G2Infra_ActiveSaveSlot'
GI_CLASS = 'MP_gameinstacne_C'
SETTINGS_SLOT = 'GG_save_S_G2InfraSettings'
TITLE_ROUTES = ('Load_S_Slot_Loco', 'save_S_slot_loco_start', 'save_S_slot_loco_end')
VM = 'UAssetAPI.Kismet.Bytecode.'


def _node(kind, **fields):
    return {'$type': f'{VM}Expressions.{kind}, UAssetAPI', **fields}


def _pointer(name, owner):
    return {'$type': f'{VM}KismetPropertyPointer, UAssetAPI', 'New': {
        '$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI', 'Path': [name], 'ResolvedOwner': owner,
    }}


def _import(asset, name, class_name=None):
    matches = [-i for i, entry in enumerate(asset['Imports'], 1) if entry['ObjectName'] == name
               and (class_name is None or entry.get('ClassName') == class_name)]
    if len(matches) != 1:
        raise ValueError(f'expected one stock import for {name}')
    return matches[0]


def _name(asset, name):
    if name not in asset['NameMap']:
        asset['NameMap'].append(name)


def _call(asset, name, *args):
    return _node('EX_CallMath', StackNode=_import(asset, name, 'Function'), Parameters=list(args))


def _native_context(asset, name, owner):
    ptr = _pointer(name, owner)
    field = _node('EX_InstanceVariable', Variable=ptr)
    gi = _node('EX_DynamicCast', ClassPtr=owner, Target=_call(asset, 'GetGameInstance', _node('EX_Self')))
    return _node('EX_Context', ObjectExpression=gi, ContextExpression=field, PropertyType=0,
                 RValuePointer=deepcopy(ptr), Offset=vm_size(field, asset))


def active_slot(asset):
    """Return a native int expression. Ensure its field name is serializable."""
    _name(asset, ACTIVE_SLOT)
    return _native_context(asset, ACTIVE_SLOT, _import(asset, GI_CLASS, 'BlueprintGeneratedClass'))


def set_active_slot(asset, slot_term):
    """Assign the selected int32 slot supplied by the title menu."""
    field = active_slot(asset)
    return _node('EX_Let', Value=deepcopy(field['RValuePointer']), Variable=field, Expression=deepcopy(slot_term))


def patch_game_instance(stock):
    result = deepcopy(stock)
    fields = named_export(result, GI_CLASS)['LoadedProperties']
    defaults = named_export(result, 'Default__' + GI_CLASS)['Data']
    if any(p['Name'] == ACTIVE_SLOT for p in fields + defaults):
        raise ValueError('active save slot field already exists')
    prop = next(p for p in fields if p['Name'] == 'player_number')
    default = next(p for p in defaults if p['Name'] == 'player_number')
    if prop['SerializedType'] != 'IntProperty' or default.get('Value') != 1:
        raise ValueError('unexpected stock GameInstance int-property donor')
    fields.append(dict(deepcopy(prop), Name=ACTIVE_SLOT, PropertyFlags='CPF_None'))
    defaults.append(dict(deepcopy(default), Name=ACTIVE_SLOT, Value=0))
    _name(result, ACTIVE_SLOT)
    return result


def _rewrite(asset, function, code, *, native_text=False):
    function['ScriptBytecode'] = code
    function['ScriptBytecodeSize'] = sum(vm_size(node, asset, native_text=native_text) for node in code)
    bytecode.decode(asset, function, native_text=native_text)


def patch_player_startup(stock):
    result = deepcopy(stock)
    # The startup sequence resets player_ID and then calls this small native
    # wrapper before either save bank is created or queried.
    graph = function_export(result, 'ExecuteUbergraph_Player_BP_Child')['ScriptBytecode']
    sites = [i for i, root in enumerate(graph) if root.get('VirtualFunctionName') == 'create_save_slot']
    if len(sites) != 1:
        raise ValueError('unexpected native local player startup')
    index = sites[0]
    if [bytecode.render(result, node) for node in graph[index - 2:index + 2]] != [
            'let player_ID := 0', 'GG_OnLine_Is_server_BP := true', 'create_save_slot()', 'load_player_type()']:
        raise ValueError('unexpected native local player startup sequence')
    donor = graph[index - 2]
    fn = function_export(result, 'create_save_slot')
    nodes = bytecode.decode(result, fn)['nodes']
    if [row['kind'] for row in nodes] != ['EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']:
        raise ValueError('unexpected native create_save_slot wrapper')
    code = fn['ScriptBytecode']
    assign = dict(deepcopy(donor), Expression=active_slot(result))
    branch = _node('EX_JumpIfNot', CodeOffset=0,
                   BooleanExpression=_call(result, 'IsStandalone', _node('EX_Self')))
    branch['CodeOffset'] = vm_size(branch, result) + vm_size(assign, result)
    _rewrite(result, fn, [branch, assign, *code])
    return result


def _route_title_loads(result):
    for name in TITLE_ROUTES:
        fn = function_export(result, name)
        info = bytecode.decode(result, fn)['nodes']
        if info[1]['text'] != 'let slot_ID_loco := Slot_ID':
            raise ValueError(f'unexpected stock title slot input in {name}')
        assignment = fn['ScriptBytecode'][1]
        term = active_slot(result)
        growth = vm_size(term, result) - vm_size(assignment['Expression'], result)
        bytecode.relocate(fn, info[2]['address'], growth)
        assignment['Expression'] = term
        bytecode.decode(result, fn)


def _replace_tail(asset, name, first, after, replacements):
    fn = function_export(asset, name)
    info = bytecode.decode(asset, fn)['nodes']
    begin, end = info[first]['address'], info[after]['address']
    for node in fn['ScriptBytecode']:
        if any(key in ('CodeOffset', 'PushingAddress') and begin <= val < end
               for key, val in bytecode.offset_fields(node)):
            raise ValueError(f'unexpected native target inside {name} save fallback')
    growth = sum(vm_size(n, asset) for n in replacements) - (end - begin)
    bytecode.relocate(fn, end, growth)
    fn['ScriptBytecode'][first:after] = replacements
    bytecode.decode(asset, fn)


def _prefer_private_settings(asset, name, from_kind, call_index, *, explicit_only):
    fn = function_export(asset, name)
    info = bytecode.decode(asset, fn)['nodes']
    code = fn['ScriptBytecode']
    let = deepcopy(code[call_index - 1])
    if 'Concat_StrStr' not in info[call_index - 1]['text'] or from_kind not in info[call_index]['text']:
        raise ValueError(f'unexpected title settings path in {name}')
    let['Expression'] = _node('EX_UnicodeStringConst', Value=SETTINGS_SLOT)
    guards = []
    if explicit_only:
        # Use the real argument, not slot_ID_loco after routing it.
        owner = next(i for i, e in enumerate(asset['Exports'], 1) if e is fn)
        slot_id = _node('EX_LocalVariable', Variable=_pointer('Slot_ID', owner))
        requested = _call(asset, 'EqualEqual_IntInt', slot_id, _node('EX_IntConst', Value=-1))
        guards.append(_node('EX_JumpIfNot', CodeOffset=0, BooleanExpression=requested))
    prefix = [*guards, let]
    if from_kind == 'LoadGameFromSlot':
        exists = _call(asset, 'DoesSaveGameExist', deepcopy(let['Variable']), _node('EX_IntConst', Value=0))
        probe = _node('EX_JumpIfNot', CodeOffset=0, BooleanExpression=exists)
        guards.append(probe)
        prefix.append(probe)
    goto = _node('EX_Jump', CodeOffset=0)
    prefix.append(goto)
    growth = sum(vm_size(node, asset) for node in prefix)
    for guard in guards:
        guard['CodeOffset'] = growth
    goto['CodeOffset'] = growth + info[call_index]['address']
    bytecode.relocate(fn, 0, growth)
    fn['ScriptBytecode'] = prefix + code
    bytecode.decode(asset, fn)


def _route_title_language(result):
    fn = function_export(result, 'Load_S_Slot_Loco')
    code = fn['ScriptBytecode']
    if bytecode.decode(result, fn)['nodes'][20]['text'].find('SaveGameToSlot(') < 0:
        raise ValueError('unexpected stock title static fallback')
    _replace_tail(result, 'Load_S_Slot_Loco', 18, 22,
                  [deepcopy(code[22]), deepcopy(code[14]), deepcopy(code[-2])])
    _prefer_private_settings(result, 'Load_S_Slot_Loco', 'LoadGameFromSlot', 8, explicit_only=True)
    _prefer_private_settings(result, 'save_S_slot_loco_end', 'SaveGameToSlot', 4, explicit_only=True)
    for name, expected in [('UI_load_set_language', 3), ('UI_select_set_language', 4)]:
        exprs = function_export(result, name)['ScriptBytecode']
        nodes = [node for node in exprs if node.get('VirtualFunctionName') in
                 {'Load_S_Slot_Loco', 'save_S_slot_loco_end'}]
        if len(nodes) != expected or any(node['Parameters'][0].get('Value') != 0 for node in nodes):
            raise ValueError(f'unexpected native language save route in {name}')
        for node in nodes:
            node['Parameters'][0]['Value'] = -1


def _title_save_exists(asset, prefix):
    cls = named_export(asset, 'UI_main_menu_start_001_C')
    owner = next(i for i, row in enumerate(asset['Exports'], 1) if row is cls)
    field = _node('EX_InstanceVariable', Variable=_pointer(prefix, owner))
    formatted = _call(asset, 'Conv_IntToString', active_slot(asset))
    bank = _call(asset, 'Concat_StrStr', field, formatted)
    return _call(asset, 'DoesSaveGameExist', bank, _node('EX_IntConst', Value=0))


def _protect_title_new_game(result):
    fn = function_export(result, 'UI_start_new_game_begin')
    old = fn['ScriptBytecode']
    if [n['kind'] for n in bytecode.decode(result, fn)['nodes']] != [
            'EX_LetValueOnPersistentFrame', 'EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']:
        raise ValueError('unexpected native new game wrapper')
    checks = []
    offset = 0
    for prefix in ('save_slot_name_S', 'save_slot_name_D'):
        condition = _title_save_exists(result, prefix)
        jump = _node('EX_JumpIfNot', CodeOffset=0, BooleanExpression=condition)
        offset += vm_size(jump, result) + vm_size(old[-2], result)
        jump['CodeOffset'] = offset
        checks.extend((jump, deepcopy(old[-2])))
    _rewrite(result, fn, checks + old)


def _make_title_presence_check_read_only(result):
    fn = function_export(result, 'UI_check_load_game_enable')
    old = fn['ScriptBytecode']
    nodes = bytecode.decode(result, fn)['nodes']
    if len(old) != 8 or nodes[1]['text'] != 'GG_is_new_game? := CallFunc_Load_S_Slot_Loco_GG_save_S.GG_is_new_game?':
        raise ValueError('unexpected title presence check')
    empty = dict(deepcopy(old[1]), AssignmentExpression=_node('EX_True'))
    guards = [_node('EX_JumpIfNot', CodeOffset=0, BooleanExpression=_title_save_exists(result, p))
              for p in ('save_slot_name_S', 'save_slot_name_D')]
    # When either bank is missing, do not call the native helper that creates
    # S on read. Reuse only the stock disable animation.
    growth = sum(vm_size(node, result) for node in guards)
    bytecode.relocate(fn, 0, growth)
    error = fn['ScriptBytecodeSize'] - vm_size(old[-1], result)
    for jump in guards:
        jump['CodeOffset'] = error
    _rewrite(result, fn, guards + old[:-1] + [empty, deepcopy(old[3]), deepcopy(old[-2]), old[-1]])


def patch_title_slots(stock):
    """Propagate the selected slot through native title continue and new game."""
    result = deepcopy(stock)
    _route_title_loads(result)
    _route_title_language(result)
    _protect_title_new_game(result)
    _make_title_presence_check_read_only(result)
    # This function implements permanent deletion of literal slot zero. The
    # infrastructure UI exposes the Windows recycle action through its host.
    clear = function_export(result, 'SL_clear_save_slot')
    code = clear['ScriptBytecode']
    if len(code) != 6 or not all('DeleteGameInSlot' in row['text'] for row in
                                bytecode.decode(result, clear, native_text=True)['nodes'][1:4:2]):
        raise ValueError('unexpected stock title slot deletion wrapper')
    _rewrite(result, clear, code[-2:])
    return result


def patch_menu_pawn_inheritance(stock, title_donor):
    """Keep stock settings inheritance with a destination in the selected slot."""
    result = deepcopy(stock)
    for name, kind in ((GI_CLASS, 'BlueprintGeneratedClass'), ('GetGameInstance', 'Function')):
        remap_import(result, title_donor, _import(title_donor, name, kind))
    for name in ('Load_S_Slot_Loco_backup', 'save_S_slot_loco_start_backup', 'save_S_slot_loco_end_backup'):
        fn = function_export(result, name)
        # The loader contains one opaque native-text byte beyond this exact
        # 50-byte prefix. All existing branch targets are after the prefix.
        exact = name != 'Load_S_Slot_Loco_backup'
        info = bytecode.decode(result, fn, native_text=True, measured=exact)
        if (info['nodes'][1]['text'] != 'let slot_ID_loco := Slot_ID'
                or info['nodes'][2]['address'] != 50 or '"NGBU_"' not in info['nodes'][2]['text']):
            raise ValueError(f'unexpected native inheritance input in {name}')
        assignment = fn['ScriptBytecode'][1]
        term = active_slot(result)
        growth = vm_size(term, result) - vm_size(assignment['Expression'], result)
        bytecode.relocate(fn, 50, growth)
        assignment['Expression'] = term
        after = bytecode.decode(result, fn, native_text=True, measured=exact)
        if not exact and after['unresolved'] != [dict(item, target=item['target'] + growth)
                                                 for item in info['unresolved']]:
            # The approximate source can change apparent address resolution,
            # but every original branch operand must still shift exactly.
            raise ValueError(f'unexpected inheritance address-model drift in {name}')

    fn = function_export(result, 'Load_S_Slot_Loco')
    code = fn['ScriptBytecode']
    if 'SaveGameToSlot(' not in bytecode.decode(result, fn)['nodes'][19]['text']:
        raise ValueError('unexpected menu pawn static fallback')
    _replace_tail(result, 'Load_S_Slot_Loco', 17, 21, [deepcopy(code[13]), deepcopy(code[-2])])
    _prefer_private_settings(result, 'Load_S_Slot_Loco', 'LoadGameFromSlot', 8, explicit_only=False)
    _prefer_private_settings(result, 'save_S_slot_loco_end', 'SaveGameToSlot', 4, explicit_only=False)

    fn = function_export(result, 'save_S_slot_loco_start')
    code = fn['ScriptBytecode']
    info = bytecode.decode(result, fn)['nodes']
    if (len(code) != 19 or 'IsValid(GG_save_S)' not in info[6]['text']
            or 'CreateSaveGameObject(' not in info[10]['text']):
        raise ValueError('unexpected menu pawn settings start')
    valid, branch, existing, create, cache, ret, end = map(deepcopy,
        (code[6], code[7], code[8], code[10], code[11], code[17], code[18]))
    branch['CodeOffset'] = sum(vm_size(n, result) for n in (valid, branch, existing, ret))
    _rewrite(result, fn, [valid, branch, existing, ret, create, cache, deepcopy(existing), deepcopy(ret), end])

    fn = function_export(result, 'load_D_slot_loco')
    code = fn['ScriptBytecode']
    if 'SaveGameToSlot(' not in bytecode.decode(result, fn)['nodes'][21]['text']:
        raise ValueError('unexpected menu pawn dynamic fallback')
    _replace_tail(result, 'load_D_slot_loco', 19, 23, [deepcopy(code[15])])
    return result
