"""Native title-menu functions for the independent save infrastructure mod."""
from copy import deepcopy

import r71_ammo_shoot_bytecode as decoder
from r7_heavy_dualammo_common import vm_size
from r7_merged_cooked_common import function_export, named_export, property_value
from r72_research_dropdown_widget import add_names, native_function, pointer, string, type_node as node
from sdk_cooked_character_runtime_registration import _assign, _context, _jump_if_not, _owner, _variable

MENU = 'UI_main_menu_start_001_C'
GRAPH = 'ExecuteUbergraph_UI_main_menu_start_001'
STATE_SLOT = 'G2Infra_SaveMenuState'
REQUEST_SLOT = 'G2Infra_SaveMenuRequest'
PANEL = 'G2Infra_SavePanel'
LIST = 'G2Infra_SaveList'
STATUS = 'G2Infra_Status'
HINT = 'G2Infra_Hint'
PREVIEW = 'G2Infra_Preview'
OPERATIONS = {'Continue': 1, 'NewGame': 0, 'Backup': 1, 'Recycle': 1}
REQUEST_ACTIONS = {'Backup': 1, 'Recycle': 2, 'Refresh': 3, 'Continue': 4}
ACTION_HINTS = {
    'Continue': '从此存档的上次进度继续游戏。',
    'NewGame': '在这个空槽开始一段新的游戏。',
    'Backup': '将这个存档的两个文件打包备份。',
    'Recycle': '将这个存档移到系统回收站，可从回收站恢复。',
    'Back': '返回主菜单。',
}
START_HINT = '选择已有存档继续游戏，或在空槽开始新游戏。'


class Script:
    def __init__(self, asset):
        self.asset = asset
        self.code = []
        self.labels = {}
        self.branches = []
        self.address = 0

    def emit(self, *operations):
        for operation in operations:
            self.code.append(operation)
            self.address += vm_size(operation, self.asset)

    def mark(self, label):
        if label in self.labels:
            raise ValueError(f'duplicate bytecode label {label}')
        self.labels[label] = self.address

    def jump(self, label, when_false=None):
        operation = (node('EX_Jump', CodeOffset=0) if when_false is None
                     else _jump_if_not(when_false))
        self.branches.append((operation, label))
        self.emit(operation)

    def finish(self):
        for operation, label in self.branches:
            operation['CodeOffset'] = self.labels[label]
        return self.code


def int_value(value):
    return node('EX_IntConst', Value=value)


def boolean(value):
    return node('EX_True' if value else 'EX_False')


def return_none():
    return node('EX_Return', ReturnExpression=node('EX_Nothing'))


def _named_import(asset, name):
    candidates = [(-i, item) for i, item in enumerate(asset['Imports'], 1) if item['ObjectName'] == name]
    if len(candidates) != 1:
        raise ValueError(f'expected one native/import symbol {name}')
    return candidates[0][0]


def _old_button_functions(asset):
    wrappers = {}
    for name, expected in (('Button_load_game', 11994), ('Button_new_game', 12472)):
        fn, = [e for e in asset['Exports'] if name in e['ObjectName'] and 'OnButtonClickedEvent' in e['ObjectName']]
        operations = decoder.decode(asset, fn)['nodes']
        if operations[0]['text'] != f'call({expected})':
            raise ValueError(f'unexpected stock click wrapper for {name}')
        wrappers[name] = fn
    return wrappers


def wire_save_slot_title(asset, static_bank_schema):
    """Replace the two stock click entry points with one native slot submenu."""
    cls = named_export(asset, MENU)
    owner = _owner(asset, cls)
    wrappers = _old_button_functions(asset)
    prototype = deepcopy(wrappers['Button_load_game'])
    options_delegate = function_export(asset, next(
        e['ObjectName'] for e in asset['Exports'] if 'ComboBoxString_language' in e['ObjectName']
        and 'OnSelectionChangedEvent' in e['ObjectName']))
    fields = {p['Name']: p for p in cls['LoadedProperties']}
    stock_bank_fields = {p['Name']: p for p in named_export(static_bank_schema, 'GG_save_S_C')['LoadedProperties']}
    bank_owner = _named_import(asset, 'GG_save_S_C')
    instance_owner = _named_import(asset, 'MP_gameinstacne_C')
    native = {name: _named_import(asset, name) for name in (
        'LoadGameFromSlot', 'SaveGameToSlot', 'DoesSaveGameExist', 'IsValid', 'EqualEqual_IntInt',
        'Less_IntInt', 'Add_IntInt', 'Conv_StringToText', 'Array_Length', 'Array_Get',
        'KismetStringLibrary', 'KismetMathLibrary', 'GameplayStatics', 'Concat_StrStr', 'Conv_IntToString',
    )}
    combo_owner = fields[LIST]['PropertyClass']
    for name in ('ClearOptions', 'GetSelectedIndex', 'AddOption'):
        native[name] = native_function(asset, name, combo_owner)
    native['GetRealTimeSeconds'] = native_function(asset, 'GetRealTimeSeconds', native['GameplayStatics'])
    native['GreaterEqual_FloatFloat'] = native_function(asset, 'GreaterEqual_FloatFloat', native['KismetMathLibrary'])
    native['Add_FloatFloat'] = native_function(asset, 'Add_FloatFloat', native['KismetMathLibrary'])
    native['EqualEqual_StrStr'] = _named_import(asset, 'EqualEqual_StrStr')
    packet_name = 'G2Infra_CurrentPacket'
    next_poll = 'G2Infra_NextPoll'
    deadline = 'G2Infra_ReplyDeadline'
    request_action = 'G2Infra_RequestAction'
    request_slot = 'G2Infra_RequestSlot'
    for name, donor in ((packet_name, 'GG_save_S'), ('G2Infra_SelectedSlot', 'UI_layer_index'),
                        ('G2Infra_SelectionKind', 'UI_layer_index'), ('G2Infra_Pending', 'can_click?'),
                        ('G2Infra_MenuVisible', 'can_click?'), (next_poll, 'LT_light_loop_time'),
                        (deadline, 'LT_light_loop_time'), (request_action, 'UI_layer_index'),
                        (request_slot, 'UI_layer_index')):
        cls['LoadedProperties'].append(dict(deepcopy(fields[donor]), Name=name))
        add_names(asset, (name,))
    names = ('SetVisibility', 'SetText', 'G2Infra_ActiveSaveSlot',
             'MP_map_arrive_array', 'MP_map_first_enter_array', 'GG_storage_index_array', 'LT_loot_specal_item_array',
             'born_map', 'S_game_language', 'EQ_index', 'QS_quest_stage')
    add_names(asset, names)
    delegates = property_value(named_export(asset, 'ComponentDelegateBinding_0'), 'ComponentDelegateBindings')
    button_donor = next(row for row in delegates if any(
        f['Name'] == 'ComponentPropertyName' and f['Value'] == 'Button_load_game' for f in row['Value'])
        and any(f['Name'] == 'DelegatePropertyName' and f['Value'] == 'OnClicked' for f in row['Value']))
    select_donor = next(row for row in delegates if any(
        f['Name'] == 'DelegatePropertyName' and f['Value'] == 'OnSelectionChanged' for f in row['Value']))

    def inst(name):
        return _variable('EX_InstanceVariable', name, owner)

    def component_call(component, method, *parameters):
        return _context(asset, inst(component),
                        node('EX_VirtualFunction', VirtualFunctionName=method, Parameters=list(parameters)))

    def combo_call(method, *parameters, result=None):
        return _context(asset, inst(LIST), node('EX_FinalFunction', StackNode=native[method],
                                               Parameters=list(parameters)), result)

    def math(method, *parameters):
        return node('EX_CallMath', StackNode=native[method], Parameters=list(parameters))

    def prop(obj, prop_owner, name):
        return _context(asset, obj, _variable('EX_InstanceVariable', name, prop_owner), pointer(prop_owner, name))

    def let(target, value):
        if target.get('Variable'):
            return _assign(target, value)
        return node('EX_Let', Value=deepcopy(target['RValuePointer']), Variable=target, Expression=value)

    def flag(target, value):
        return node('EX_LetBool', VariableExpression=target, AssignmentExpression=boolean(value))

    def set_visibility(component, visible):
        return component_call(component, 'SetVisibility', node('EX_ByteConst', Value=4 if visible else 1))

    def actions_hidden(script):
        script.emit(*(set_visibility('G2Infra_' + kind + 'Row', False) for kind in OPERATIONS))

    def put_text(script, component, message, text_local):
        script.emit(let(text_local, math('Conv_StringToText', message)),
                    component_call(component, 'SetText', text_local))

    def put_status(script, message, text_local):
        put_text(script, STATUS, message, text_local)

    def await_reply(script):
        now = math('GetRealTimeSeconds', node('EX_Self'))
        script.emit(let(inst(request_action), packet_value('QS_quest_stage')),
                    let(inst(request_slot), packet_value('EQ_index')),
                    flag(inst('G2Infra_Pending'), True), let(inst(next_poll), now),
                    let(inst(deadline), math('Add_FloatFloat', now, node('EX_FloatConst', Value=8.0))))

    def cast_packet():
        return node('EX_DynamicCast', ClassPtr=bank_owner,
                    Target=math('LoadGameFromSlot', string(STATE_SLOT), int_value(0)))

    def packet_value(name, packet=None):
        return prop(inst(packet_name) if packet is None else packet, bank_owner, name)

    def array_library(method, *args, result=None):
        return _context(asset, node('EX_ObjectConst', Value=_named_import(asset, 'Default__KismetArrayLibrary')),
                        node('EX_FinalFunction', StackNode=native[method], Parameters=list(args)), result)

    def add_function(name, donor=prototype, locals_=()):
        fn = deepcopy(donor)
        ident = len(asset['Exports']) + 1
        fn.update(ObjectName=name, ScriptBytecodeRaw=None)
        fn['CreateBeforeSerializationDependencies'] = [x for x in fn['CreateBeforeSerializationDependencies'] if x < 0] + [owner]
        for local, donor_prop in locals_:
            clone = dict(deepcopy(donor_prop), Name=local, PropertyFlags='CPF_None', RepIndex=0)
            if clone.get('Inner'):
                clone['Inner']['Name'] = local
            fn['LoadedProperties'].append(clone)
        asset['Exports'].append(fn)
        asset['DependsMap'].append([])
        cls['FuncMap'].append([name, ident])
        cls['Children'].insert(0, ident)
        cls['CreateBeforeSerializationDependencies'].append(ident)
        add_names(asset, (name, *(local for local, _ in locals_)))
        return ident, fn

    def local(ident, name):
        return _variable('EX_LocalVariable', name, ident)

    def call(index, *parameters):
        return node('EX_LocalFinalFunction', StackNode=index, Parameters=list(parameters))

    def write(fn, script):
        instructions = script.finish()
        fn['ScriptBytecode'] = instructions + [node('EX_EndOfScript')]
        fn['ScriptBytecodeSize'] = sum(vm_size(op, asset) for op in fn['ScriptBytecode'])
        fn['ScriptBytecodeRaw'] = None
        decoder.decode(asset, fn, native_text=True)

    status_donor = next(p for f in asset['Exports'] for p in f.get('LoadedProperties', [])
                        if p.get('SerializedType') == 'TextProperty')
    int_donor = fields['UI_layer_index']
    str_donor = fields['S_Game_Language']
    bank_donor = fields['GG_save_S']
    open_id, open_fn = add_function('G2Infra_OpenSaveMenu', locals_=(
        ('G2Infra_ArrayLabels', stock_bank_fields['MP_map_arrive_array']),
        ('G2Infra_LoopIndex', int_donor), ('G2Infra_Length', int_donor),
        ('G2Infra_Label', str_donor), ('G2Infra_RenderedStatus', status_donor)))
    select_id, select_fn = add_function('G2Infra_SelectSaveSlot', donor=options_delegate, locals_=(
        ('G2Infra_Indices', stock_bank_fields['GG_storage_index_array']),
        ('G2Infra_Kinds', stock_bank_fields['LT_loot_specal_item_array']),
        ('G2Infra_Previews', stock_bank_fields['MP_map_first_enter_array']),
        ('G2Infra_PreviewString', str_donor), ('G2Infra_RenderedPreview', status_donor),
        ('G2Infra_Index', int_donor), ('G2Infra_Length', int_donor)))
    poll_id, poll_fn = add_function('G2Infra_PollSaveMenu', locals_=(
        ('G2Infra_IncomingPacket', bank_donor), ('G2Infra_RenderedStatus', status_donor)))
    graph = function_export(asset, GRAPH)
    graph_id = _owner(asset, graph)

    def enter_world(script, slot, *, new_game, failure):
        for bank in ('D', 'S'):
            filename = math('Concat_StrStr', string(f'GG_save_{bank}_'), math('Conv_IntToString', slot))
            exists = math('DoesSaveGameExist', filename, int_value(0))
            if new_game:
                next_check = 'no' + bank
                script.jump(next_check, exists)
                script.jump(failure)
                script.mark(next_check)
            else:
                script.jump(failure, exists)
        game_instance = inst('MP_Gameinstacne_REF')
        script.jump(failure, math('IsValid', game_instance))
        script.emit(let(prop(game_instance, instance_owner, 'G2Infra_ActiveSaveSlot'), slot),
                    flag(inst('G2Infra_Pending'), False), flag(inst('G2Infra_MenuVisible'), False),
                    set_visibility(PANEL, False), flag(inst('can_load_game?'), True),
                    flag(inst('GG_is_new_game?'), new_game),
                    call(graph_id, int_value(12472 if new_game else 11994)))

    grant_id, grant_fn = add_function('G2Infra_ContinueGranted')
    script = Script(asset)
    enter_world(script, inst(request_slot), new_game=False, failure='missing')
    script.emit(return_none())
    script.mark('missing')
    script.emit(call(open_id), return_none())
    write(grant_fn, script)

    script = Script(asset)
    labels, index, length, label, status = (local(open_id, n) for n in (
        'G2Infra_ArrayLabels', 'G2Infra_LoopIndex', 'G2Infra_Length', 'G2Infra_Label', 'G2Infra_RenderedStatus'))
    script.emit(set_visibility('CanvasPanel_buttom_child', False), set_visibility(PANEL, True),
                flag(inst('G2Infra_MenuVisible'), True), flag(inst('G2Infra_Pending'), False),
                let(inst('G2Infra_SelectionKind'), int_value(-1)), let(inst('G2Infra_SelectedSlot'), int_value(-1)),
                combo_call('ClearOptions'), let(inst(packet_name), cast_packet()))
    actions_hidden(script)
    put_text(script, HINT, string(''), status)
    put_text(script, PREVIEW, string(''), status)
    script.jump('missing', math('IsValid', inst(packet_name)))
    script.jump('status', math('EqualEqual_IntInt', packet_value('QS_quest_stage'),
                               int_value(REQUEST_ACTIONS['Continue'])))
    script.jump('list')
    script.mark('status')
    put_status(script, packet_value('born_map'), status)
    script.mark('list')
    script.emit(let(labels, packet_value('MP_map_arrive_array')),
                let(length, array_library('Array_Length', labels, result=length['Variable'])),
                let(index, int_value(0)))
    script.mark('loop')
    script.jump('done', math('Less_IntInt', index, length))
    script.emit(array_library('Array_Get', labels, index, label), combo_call('AddOption', label),
                let(index, math('Add_IntInt', index, int_value(1))))
    script.jump('loop')
    script.mark('missing')
    put_status(script, string('Save service unavailable. Launch the Save Infrastructure Mod.'), status)
    script.mark('done')
    script.emit(return_none())
    write(open_fn, script)

    script = Script(asset)
    indices, kinds, index, length = (local(select_id, n) for n in (
        'G2Infra_Indices', 'G2Infra_Kinds', 'G2Infra_Index', 'G2Infra_Length'))
    previews, preview_string, preview_text = (local(select_id, n) for n in (
        'G2Infra_Previews', 'G2Infra_PreviewString', 'G2Infra_RenderedPreview'))
    actions_hidden(script)
    put_text(script, PREVIEW, string(''), preview_text)
    script.emit(let(inst('G2Infra_SelectionKind'), int_value(-1)),
                let(inst('G2Infra_SelectedSlot'), int_value(-1)))
    script.jump('done', inst('G2Infra_MenuVisible'))
    script.jump('done', math('IsValid', inst(packet_name)))
    script.jump('available', inst('G2Infra_Pending'))
    script.jump('done')
    script.mark('available')
    script.emit(let(index, combo_call('GetSelectedIndex', result=index['Variable'])),
                let(indices, packet_value('GG_storage_index_array')),
                let(kinds, packet_value('LT_loot_specal_item_array')),
                let(length, array_library('Array_Length', indices, result=length['Variable'])))
    script.jump('done', math('Less_IntInt', int_value(-1), index))
    script.jump('done', math('Less_IntInt', index, length))
    script.emit(array_library('Array_Get', indices, index, inst('G2Infra_SelectedSlot')),
                array_library('Array_Get', kinds, index, inst('G2Infra_SelectionKind')))
    script.jump('empty', math('EqualEqual_IntInt', inst('G2Infra_SelectionKind'), int_value(1)))
    script.emit(*(set_visibility('G2Infra_' + op + 'Row', True) for op in ('Continue', 'Backup', 'Recycle')))
    script.emit(let(previews, packet_value('MP_map_first_enter_array')),
                let(length, array_library('Array_Length', previews, result=length['Variable'])))
    script.jump('done', math('Less_IntInt', index, length))
    script.emit(array_library('Array_Get', previews, index, preview_string))
    put_text(script, PREVIEW, preview_string, preview_text)
    script.jump('done')
    script.mark('empty')
    script.jump('done', math('EqualEqual_IntInt', inst('G2Infra_SelectionKind'), int_value(0)))
    script.emit(set_visibility('G2Infra_NewGameRow', True))
    script.mark('done')
    script.emit(return_none())
    write(select_fn, script)

    script = Script(asset)
    incoming = local(poll_id, 'G2Infra_IncomingPacket')
    now = math('GetRealTimeSeconds', node('EX_Self'))
    script.jump('done', inst('G2Infra_MenuVisible'))
    script.jump('done', inst('G2Infra_Pending'))
    script.jump('poll', math('GreaterEqual_FloatFloat', now, inst(deadline)))
    script.emit(call(open_id))
    put_status(script, string('存档服务没有及时回复。请重新选择槽位。'),
               local(poll_id, 'G2Infra_RenderedStatus'))
    script.jump('done')
    script.mark('poll')
    script.jump('done', math('GreaterEqual_FloatFloat', now, inst(next_poll)))
    script.emit(let(inst(next_poll), math('Add_FloatFloat', now, node('EX_FloatConst', Value=0.5))),
                let(incoming, cast_packet()))
    script.jump('done', math('IsValid', incoming))
    script.jump('updated', math('EqualEqual_StrStr', packet_value('S_game_language', incoming),
                                packet_value('S_game_language')))
    script.jump('done')
    script.mark('updated')
    continue_value = int_value(REQUEST_ACTIONS['Continue'])
    script.jump('refresh', math('EqualEqual_IntInt', inst(request_action), continue_value))
    script.jump('refresh', math('EqualEqual_IntInt', packet_value('QS_quest_stage', incoming), continue_value))
    script.jump('refresh', math('EqualEqual_IntInt', packet_value('EQ_index', incoming), inst(request_slot)))
    script.jump('refresh', math('EqualEqual_StrStr', packet_value('born_map', incoming),
                                packet_value('S_game_language')))
    script.emit(call(grant_id))
    script.jump('done')
    script.mark('refresh')
    script.emit(call(open_id))
    script.mark('done')
    script.emit(return_none())
    write(poll_fn, script)

    def bind(widget, event, function, donor):
        row = deepcopy(donor)
        for field in row['Value']:
            name = field['Name']
            if name == 'ComponentPropertyName':
                field['Value'] = widget
            elif name == 'DelegatePropertyName':
                field['Value'] = event
            elif name == 'FunctionNameToBind':
                field['Value'] = function
        delegates.append(row)

    bind(LIST, 'OnSelectionChanged', select_fn['ObjectName'], select_donor)
    for action in (*OPERATIONS, 'Back'):
        fn_id, fn = add_function('G2Infra_Do' + action, locals_=(
            ('G2Infra_RenderedStatus', status_donor),))
        script = Script(asset)
        if action == 'Back':
            script.emit(flag(inst('G2Infra_MenuVisible'), False), set_visibility(PANEL, False),
                        set_visibility('CanvasPanel_buttom_child', True))
        else:
            script.jump('done', inst('G2Infra_MenuVisible'))
            script.jump('available', inst('G2Infra_Pending'))
            script.jump('done')
            script.mark('available')
            script.jump('done', math('EqualEqual_IntInt', inst('G2Infra_SelectionKind'),
                                     int_value(OPERATIONS[action])))
            if action == 'NewGame':
                enter_world(script, inst('G2Infra_SelectedSlot'), new_game=True, failure='done')
            else:
                script.jump('done', math('IsValid', inst(packet_name)))
                script.emit(let(packet_value('EQ_index'), inst('G2Infra_SelectedSlot')),
                            let(packet_value('QS_quest_stage'), int_value(REQUEST_ACTIONS[action])))
                script.jump('failed', math('SaveGameToSlot', inst(packet_name), string(REQUEST_SLOT), int_value(0)))
                await_reply(script)
                actions_hidden(script)
                put_text(script, PREVIEW, string(''), local(fn_id, 'G2Infra_RenderedStatus'))
                put_status(script, string('Working...'), local(fn_id, 'G2Infra_RenderedStatus'))
                script.jump('done')
                script.mark('failed')
                put_status(script, string('Could not send the save request.'), local(fn_id, 'G2Infra_RenderedStatus'))
            script.mark('done')
        script.emit(return_none())
        write(fn, script)
        bind('G2Infra_' + action, 'OnClicked', fn['ObjectName'], button_donor)
    refresh_id, refresh_fn = add_function('G2Infra_OpenAndRefresh')
    script = Script(asset)
    script.emit(call(open_id))
    script.jump('done', math('IsValid', inst(packet_name)))
    script.emit(let(packet_value('QS_quest_stage'), int_value(REQUEST_ACTIONS['Refresh'])))
    script.jump('done', math('SaveGameToSlot', inst(packet_name), string(REQUEST_SLOT), int_value(0)))
    await_reply(script)
    script.mark('done')
    script.emit(return_none())
    write(refresh_fn, script)
    for fn in wrappers.values():
        script = Script(asset)
        script.emit(call(refresh_id), return_none())
        write(fn, script)
    for button in ('Button_new_game', 'Button_load_game'):
        hover, = [fn for fn in asset['Exports'] if button in fn['ObjectName'] and 'OnButtonHoverEvent' in fn['ObjectName']
                  and any(p['Value'] == fn['ObjectName'] for row in delegates for p in row['Value']
                          if p['Name'] == 'FunctionNameToBind'
                          and any(f['Name'] == 'DelegatePropertyName' and f['Value'] == 'OnHovered'
                                  for f in row['Value']))]
        decoder.decode(asset, hover)
        hover_id = _owner(asset, hover)
        hover['LoadedProperties'].append(dict(deepcopy(status_donor), Name='G2Infra_RenderedStatus',
                                              PropertyFlags='CPF_None', RepIndex=0))
        stock = hover['ScriptBytecode']
        script = Script(asset)
        script.emit(*stock[:-2])
        put_text(script, 'TextBlock_menu_info', string(START_HINT), local(hover_id, 'G2Infra_RenderedStatus'))
        script.emit(return_none())
        write(hover, script)
    for action, description in (*ACTION_HINTS.items(), ('Clear', '')):
        hint_id, hint_fn = add_function('G2Infra_Hint' + action, locals_=(('G2Infra_RenderedStatus', status_donor),))
        script = Script(asset)
        put_text(script, HINT, string(description), local(hint_id, 'G2Infra_RenderedStatus'))
        script.emit(return_none())
        write(hint_fn, script)
        for widget in ACTION_HINTS if action == 'Clear' else (action,):
            bind('G2Infra_' + widget, 'OnUnhovered' if action == 'Clear' else 'OnHovered',
                 hint_fn['ObjectName'], button_donor)
    check = function_export(asset, 'UI_check_load_game_enable')
    script = Script(asset)
    script.emit(return_none())
    write(check, script)
    tick = function_export(asset, 'Tick')
    decoder.decode(asset, tick)
    stock_tick = tick['ScriptBytecode']
    if [decoder.type_name(op) for op in stock_tick][-2:] != ['EX_Return', 'EX_EndOfScript']:
        raise ValueError('unexpected stock Tick layout')
    script = Script(asset)
    script.emit(*stock_tick[:-2], call(poll_id), stock_tick[-2])
    write(tick, script)
    return asset
