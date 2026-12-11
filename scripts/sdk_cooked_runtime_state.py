"""Internal cooked host for world-scoped int32 state in the native dynamic bank."""

from copy import deepcopy
import re

from sdk.runtime import GAMEPLAY_EVENTS, WORLD_STATE_LOADED

from scripts import r71_ammo_shoot_bytecode as bytecode
from scripts.sdk_character_action_audit import audit_player_asset, expression_size
from scripts.sdk_cooked_blink_module import (
    _assign, _context, _default_property, _export, _finish_code, _import,
    _inherited, _op, _var,
)
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_imports import add_names
from scripts.sdk_cooked_runtime_components import verify_component_class
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function


FIELD = 'G2SDKWorldIntState'
READY_SLOT = 'G2SDKWorldStateReadySlot'
BANK_REF = 'G2SDKWorldStateBoundBank'
RELOADED_BANK = 'G2SDKWorldStateReloadedBank'
GET = 'G2SDKGetWorldIntState'
SET = 'G2SDKSetWorldIntState'
RESET = 'G2SDKResetWorldIntStateBank'
BIND = 'G2SDKBindWorldIntStateBank'
HYDRATE = 'G2SDKHydrateWorldIntStateComponents'
COMMIT = 'G2SDKCommitWorldIntStateComponents'
TRACK_READ = 'G2SDKTrackWorldIntStateRead'
HYDRATED_FIELDS = 'HydratedFields'
NATIVE_READ = 'load_D_slot_loco'
PLAYER_CLASS = 'Player_BP_Child_C'
BANK_CLASS = 'GG_save_D_C'
GRAPH = 'ExecuteUbergraph_Player_BP_Child'
WRAPPERS = ('create_save_slot', 'load_event')
_MIN_INT, _MAX_INT = -(1 << 31), (1 << 31) - 1
_INPUT = 'CPF_BlueprintVisible, CPF_BlueprintReadOnly, CPF_Parm'
_OUTPUT = 'CPF_Parm, CPF_OutParm'


def _int(value):
    return _op('EX_IntConst', Value=value)


def _return():
    return _op('EX_Return', ReturnExpression=_op('EX_Nothing'))


def _normalize(bindings):
    if not isinstance(bindings, dict):
        raise ValueError('world state bindings must be a mapping')
    for state_id, spec in bindings.items():
        if type(state_id) is not int or not 1 <= state_id <= _MAX_INT // 2:
            raise ValueError('world state ID must leave room for two int32 storage keys')
        if not isinstance(spec, dict) or set(spec) != {'version', 'default'}:
            raise ValueError('world state entry needs version and default')
        if type(spec['version']) is not int or not 1 <= spec['version'] <= _MAX_INT:
            raise ValueError('world state version must be a positive int32')
        if type(spec['default']) is not int or not _MIN_INT <= spec['default'] <= _MAX_INT:
            raise ValueError('world state default must be an int32')
    return {
        state_id: {**spec, 'versionKey': 2 * state_id, 'valueKey': 2 * state_id + 1}
        for state_id, spec in sorted(bindings.items())
    }


def _install_map(bank):
    cls = _export(bank, BANK_CLASS)
    fields = cls['LoadedProperties']
    if any(field['Name'] == FIELD for field in fields):
        raise ValueError('world state map already registered')
    donor, = [field for field in fields if field['Name'] == 'Spell_map_save_data_AYA']
    if (donor['SerializedType'], donor['KeyProp']['SerializedType'], donor['ValueProp']['SerializedType']) != (
            'MapProperty', 'IntProperty', 'IntProperty'):
        raise ValueError('world state map donor is not the verified int32 map')
    map_field = deepcopy(donor)
    map_field.update(Name=FIELD, PropertyFlags='CPF_None')
    map_field['KeyProp']['Name'] = FIELD
    map_field['ValueProp']['Name'] = FIELD + 'Value'
    fields.append(map_field)
    # Like the stock empty talent maps, this field needs no serialized CDO tag.
    add_names(bank, (FIELD, FIELD + 'Value'))


def _donors(player):
    native_load = _export(player, 'load_D_slot_loco')
    slot, = [field for field in native_load['LoadedProperties'] if field['Name'] == 'Slot_ID']
    bank, = [field for field in native_load['LoadedProperties'] if field['Name'] == 'GG_save_D']
    boolean = next(field for fn in player['Exports'] for field in fn.get('LoadedProperties', [])
                   if field['Name'] == 'ReturnValue' and field['SerializedType'] == 'BoolProperty')
    bank_index = _import(player, BANK_CLASS)
    if (slot['SerializedType'], bank['SerializedType'], bank['PropertyClass']) != (
            'IntProperty', 'ObjectProperty', bank_index):
        raise ValueError('world state native dynamic bank donor drift')
    return {'int': slot, 'object': bank, 'bool': boolean}, bank_index


def _property(donor, name, flags):
    return dict(deepcopy(donor), Name=name, PropertyFlags=flags, RepNotifyFunc='None')


def _add_latch_fields(player, cls, donors):
    fields = cls['LoadedProperties']
    cdo = player['Exports'][cls['ClassDefaultObject'] - 1]
    if any(field['Name'] in (READY_SLOT, BANK_REF, RELOADED_BANK) for field in (*fields, *cdo['Data'])):
        raise ValueError('world state latch fields already registered')
    for name, kind, value in ((READY_SLOT, 'Int', -1), (BANK_REF, 'Object', 0),
                              (RELOADED_BANK, 'Object', 0)):
        fields.append(_property(donors[kind.lower()], name, 'CPF_Transient'))
        cdo['Data'].append(_default_property(name, kind, value))
    add_names(player, (READY_SLOT, BANK_REF, RELOADED_BANK))


def _register_function(player, cls, name, properties, *, callable=False):
    if any(fn['ObjectName'] == name for fn in player['Exports']):
        raise ValueError(f'world state function already registered: {name}')
    fn = deepcopy(_export(player, 'reset_steamina_current_to_max'))
    flags = 'FUNC_Public, FUNC_BlueprintCallable, FUNC_HasOutParms' if callable else 'FUNC_Private'
    fn.update(ObjectName=name, LoadedProperties=properties, Children=[], SuperStruct=0, SuperIndex=0,
              FunctionFlags=flags)
    player['Exports'].append(fn)
    player['DependsMap'].append([])
    index = len(player['Exports'])
    cls['FuncMap'].append([name, index])
    cls['Children'].insert(0, index)
    cls['CreateBeforeSerializationDependencies'].append(index)
    add_names(player, (name, *(field['Name'] for field in properties)))
    return fn, index


def _math(asset, name, *args):
    return _op('EX_CallMath', StackNode=_import(asset, name), Parameters=list(args))


def _local_control_guards(asset):
    return (
        _op('EX_FinalFunction', StackNode=_import(asset, 'HasAuthority'), Parameters=[]),
        _op('EX_VirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]),
        _math(asset, 'IsStandalone', _op('EX_Self')),
    )


def _guard(condition):
    return _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0)


def _finish(fn, code, jumps):
    offsets = [0]
    for op in code:
        offsets.append(offsets[-1] + expression_size(op))
    for jump, position in jumps:
        jump['CodeOffset'] = offsets[position]
    _finish_code(fn, code)


def _declare_latch(player, cls, slot, bank):
    cls_index = player['Exports'].index(cls) + 1
    reset, reset_index = _register_function(player, cls, RESET, [])
    bind, bind_index = _register_function(player, cls, BIND, [])
    ready, stored = _var(READY_SLOT, cls_index), _var(BANK_REF, cls_index)
    clear = [_assign(deepcopy(ready), _int(-1)), _assign(deepcopy(stored), _op('EX_NoObject'), 'EX_LetObj'),
             _assign(_var(RELOADED_BANK, cls_index), _op('EX_NoObject'), 'EX_LetObj')]
    _finish_code(reset, [*clear, _return(), _op('EX_EndOfScript')])
    guards = [
        _guard(term) for term in (*_local_control_guards(player), _math(player, 'IsValid', deepcopy(bank)),
                                  _math(player, 'GreaterEqual_IntInt', deepcopy(slot), _int(0)))
    ]
    body = [*guards, _assign(deepcopy(stored), deepcopy(bank), 'EX_LetObj'),
            _assign(deepcopy(ready), deepcopy(slot))]
    _finish(bind, [*body, _return(), _op('EX_EndOfScript')], [(guard, len(body)) for guard in guards])
    return reset_index, bind_index


def _track_selected_bank_reload(player, cls, donors, slot):
    """Recognize the selected bank reloaded by a native save transaction."""
    names = ('LoadedWorldSlot', 'LoadedWorldBank')
    fn, index = _register_function(player, cls, TRACK_READ, [
        _property(donors['int'], names[0], _INPUT),
        _property(donors['object'], names[1], _INPUT),
    ])
    loaded_slot, loaded_bank = (_var(name, index, local=True) for name in names)
    cls_index = player['Exports'].index(cls) + 1
    guards = [_guard(term) for term in (
        *_local_control_guards(player),
        _math(player, 'GreaterEqual_IntInt', deepcopy(loaded_slot), _int(0)),
        _math(player, 'EqualEqual_IntInt', deepcopy(slot), deepcopy(loaded_slot)),
        _math(player, 'EqualEqual_IntInt', _var(READY_SLOT, cls_index), deepcopy(loaded_slot)),
        _math(player, 'IsValid', deepcopy(loaded_bank)),
    )]
    save_bank = _assign(_var(RELOADED_BANK, cls_index), loaded_bank, 'EX_LetObj')
    _finish(fn, [*guards, save_bank, _return(), _op('EX_EndOfScript')],
            [(guard, len(guards) + 1) for guard in guards])
    _require_refs(fn, (), bytecode.C.walk)

    native = _export(player, NATIVE_READ)
    owner = player['Exports'].index(native) + 1

    def hook(load):
        code = load['ScriptBytecode']
        rendered = [bytecode.render(player, node) for node in code]
        assignment = 'GG_save_D := K2Node_DynamicCast_AsGG_Save_D'
        if rendered.count(assignment) != 1:
            raise ValueError('world state transaction bank assignment drift')
        site = rendered.index(assignment)
        if (site < 7 or rendered[3:7] != [
                'let slot_ID_loco := Slot_ID',
                'let CallFunc_Conv_IntToString_ReturnValue_2 := Conv_IntToString(slot_ID_loco)',
                'let CallFunc_Concat_StrStr_ReturnValue_2 := Concat_StrStr(save_slot_name_D, CallFunc_Conv_IntToString_ReturnValue_2)',
                'CallFunc_DoesSaveGameExist_ReturnValue := DoesSaveGameExist(CallFunc_Concat_StrStr_ReturnValue_2, 0)',
            ] or rendered[site - 6:site - 1] != [
                'let CallFunc_Conv_IntToString_ReturnValue_1 := Conv_IntToString(slot_ID_loco)',
                'let CallFunc_Concat_StrStr_ReturnValue_1 := Concat_StrStr(save_slot_name_D, CallFunc_Conv_IntToString_ReturnValue_1)',
                'CallFunc_LoadGameFromSlot_ReturnValue := LoadGameFromSlot(CallFunc_Concat_StrStr_ReturnValue_1, 0)',
                'let K2Node_DynamicCast_AsGG_Save_D := cast(CallFunc_LoadGameFromSlot_ReturnValue)',
                'let K2Node_DynamicCast_bSuccess := EX_PrimitiveCast',
            ] or not rendered[site - 1].startswith('if !(K2Node_DynamicCast_bSuccess) goto ')
                or code[site - 3].get('Expression', {}).get('ClassPtr') != _import(player, BANK_CLASS)
                or code[site].get('AssignmentExpression') != code[site - 3].get('Variable')):
            raise ValueError('world state transaction load is not a verified selected-slot read')
        code.insert(site + 1, _local_call(index, _var('Slot_ID', owner, local=True),
                                         deepcopy(code[site]['AssignmentExpression'])))
        _require_refs(load, (index,), bytecode.C.walk)

    rewrite_vm_function(player, NATIVE_READ, hook)


def _read_site(player, graph, offsets, wrapper_name):
    wrapper = _export(player, wrapper_name)
    graph_index = player['Exports'].index(graph) + 1
    calls = [node for node in wrapper['ScriptBytecode']
             if bytecode.type_name(node) == 'EX_LocalFinalFunction' and node['StackNode'] == graph_index]
    if (len(calls) != 1 or len(calls[0]['Parameters']) != 1
            or bytecode.type_name(calls[0]['Parameters'][0]) != 'EX_IntConst'):
        raise ValueError(f'world state unknown native {wrapper_name} entry')
    start = offsets.index(calls[0]['Parameters'][0]['Value'])
    current = graph['ScriptBytecode'][start:start + 15]
    nodes = [bytecode.render(player, node) for node in current]
    cast = current[9].get('Expression', {})
    cast_valid = current[10].get('Expression', {})
    if (bytecode.type_name(current[11]) != 'EX_PopExecutionFlowIfNot'
            or bytecode.type_name(cast) != 'EX_DynamicCast'
            or cast.get('ClassPtr') != _import(player, BANK_CLASS)
            or cast.get('Target') != current[8].get('VariableExpression')
            or cast_valid.get('ConversionType') != 'ObjectToBool'
            or cast_valid.get('Target') != current[9].get('Variable')
            or current[11].get('BooleanExpression') != current[10].get('Variable')
            or current[12].get('AssignmentExpression') != current[9].get('Variable')
            or nodes[0].split(' := ')[-1] != 'IsLocallyControlled()'
            or not nodes[2].endswith('Conv_IntToString(player_ID)')
            or not nodes[3].split(' := ')[-1].startswith('Concat_StrStr(save_slot_name_D, ')
            or not nodes[6].endswith('Conv_IntToString(player_ID)')
            or not nodes[7].split(' := ')[-1].startswith('Concat_StrStr(save_slot_name_D, ')
            or nodes[8].split(' := ')[-1] != f'LoadGameFromSlot({nodes[7].split(" := ")[0][4:]}, 0)'
            or not nodes[12].startswith('GG_save_D := K2Node_DynamicCast_AsGG_Save_D')
            or nodes[13] != 'pop'):
        raise ValueError(f'world state native {wrapper_name} slot-load success path drift')
    return current[12]


def _bind_native_loads(player, reset, bind):
    graph = _export(player, GRAPH)
    proof = audit_player_asset(player, GRAPH)
    if not proof['exact']:
        raise ValueError('world state native load graph is not exact')
    sites = {id(_read_site(player, graph, proof['offsets'], name)) for name in WRAPPERS}
    if len(sites) != len(WRAPPERS):
        raise ValueError('world state native load wrappers overlap')

    def hook(fn):
        code = []
        for node in fn['ScriptBytecode']:
            code.append(node)
            if id(node) in sites:
                code.append(_op('EX_LocalFinalFunction', StackNode=bind, Parameters=[]))
        fn['ScriptBytecode'] = code

    rewrite_vm_function(player, GRAPH, hook)
    graph['CreateBeforeSerializationDependencies'].append(bind)

    def clear_before_load(fn):
        fn['ScriptBytecode'].insert(0, _op('EX_LocalFinalFunction', StackNode=reset, Parameters=[]))

    for name in WRAPPERS:
        rewrite_vm_function(player, name, clear_before_load)
        _export(player, name)['CreateBeforeSerializationDependencies'].append(reset)


def _map_call(player, name, arguments, result=None):
    library = _import(player, 'Default__BlueprintMapLibrary')
    fn = _op('EX_FinalFunction', StackNode=_import(player, name), Parameters=arguments)
    return _context(_op('EX_ObjectConst', Value=library), fn, result)


def _state_accessor(player, cls, donors, bank_type, slot, bank, specs, *, setter):
    name = SET if setter else GET
    signature = [(key, _INPUT) for key in ('ExpectedWorldSlot', 'StateId', 'SchemaVersion')]
    signature += [('Value', _INPUT if setter else _OUTPUT), ('Status', _OUTPUT)]
    signature += [(key, 'CPF_None') for key in ('StateVersionKey', 'StateValueKey', 'StateVersionFound', 'StateValueFound')]
    signature += [(key, 'CPF_None') for key in ('StoredVersion', 'StoredValue')]
    properties = [_property(donors['bool' if key.endswith('Found') else 'int'], key, flags)
                  for key, flags in signature]
    fn, owner = _register_function(player, cls, name, properties, callable=True)
    cls_index = player['Exports'].index(cls) + 1

    def local(key, out=False):
        value = _var(key, owner, local=True)
        if out:
            value['$type'] = 'UAssetAPI.Kismet.Bytecode.Expressions.EX_LocalOutVariable, UAssetAPI'
        return value

    def put(key, value, *, out=False, boolean=False):
        return _assign(local(key, out), value, 'EX_LetBool' if boolean else 'EX_Let')

    def eq(lhs, rhs):
        return _math(player, 'EqualEqual_IntInt', lhs, rhs)

    def make_map():
        state = _var(FIELD, bank_type)
        return _context(deepcopy(bank), state, state['Variable'])

    def find(key, value, found):
        result = local(found)
        return put(found, _map_call(player, 'Map_Find', [make_map(), local(key), local(value)],
                                    result['Variable']), boolean=True)

    code = [put('Status', _int(0), out=True)]
    if not setter:
        code.append(put('Value', _int(0), out=True))
    bank_matches = _math(player, 'EqualEqual_ObjectObject', deepcopy(bank), _var(BANK_REF, cls_index))
    if setter:
        bank_matches = _math(player, 'BooleanOR', bank_matches, _math(
            player, 'EqualEqual_ObjectObject', deepcopy(bank), _var(RELOADED_BANK, cls_index)))
    guards = [
        _guard(term) for term in (*_local_control_guards(player),
            eq(deepcopy(slot), local('ExpectedWorldSlot')),
            eq(_var(READY_SLOT, cls_index), local('ExpectedWorldSlot')),
            _math(player, 'GreaterEqual_IntInt', local('ExpectedWorldSlot'), _int(0)),
            _math(player, 'IsValid', deepcopy(bank)),
            bank_matches,
        )
    ]
    code.extend(guards)
    jumps = []
    for state_id, spec in specs.items():
        select = _guard(eq(local('StateId'), _int(state_id)))
        version = _guard(eq(local('SchemaVersion'), _int(spec['version'])))
        code.extend([select, version,
                     put('StateVersionKey', _int(spec['versionKey'])),
                     put('StateValueKey', _int(spec['valueKey'])),
                     find('StateVersionKey', 'StoredVersion', 'StateVersionFound'),
                     find('StateValueKey', 'StoredValue', 'StateValueFound')])
        has_version = _guard(local('StateVersionFound'))
        equal_version = _guard(eq(local('StoredVersion'), local('SchemaVersion')))
        has_value = _guard(local('StateValueFound'))
        code.extend([has_version, equal_version, has_value])
        guards.extend([version, equal_version, has_value])
        if setter:
            stored = _op('EX_Jump', CodeOffset=0)
            code.append(stored)
        else:
            code.extend([put('Value', local('StoredValue'), out=True),
                         put('Status', _int(1), out=True), _return()])
        jumps.append((has_version, len(code)))

        lacks_value = _guard(_math(player, 'Not_PreBool', local('StateValueFound')))
        guards.append(lacks_value)
        code.append(lacks_value)
        if setter:
            jumps.append((stored, len(code)))
            # Native wildcard Kismet key/value pins require real local properties.
            code.extend([put('StoredVersion', local('SchemaVersion')),
                         _map_call(player, 'Map_Add', [make_map(), local('StateVersionKey'), local('StoredVersion')]),
                         _map_call(player, 'Map_Add', [make_map(), local('StateValueKey'), local('Value')]),
                         put('Status', _int(1), out=True), _return()])
        else:
            code.extend([put('Value', _int(spec['default']), out=True),
                         put('Status', _int(2), out=True), _return()])
        jumps.append((select, len(code)))

    jumps.extend((guard, len(code)) for guard in guards)
    _finish(fn, [*code, _return(), _op('EX_EndOfScript')], jumps)
    # Keep native class, map library CDO and math/functions ready for EDL.
    dependencies = fn['CreateBeforeSerializationDependencies']
    for dependency in (bank_type, _import(player, 'Default__BlueprintMapLibrary'), *{
        node['StackNode'] for node in bytecode.C.walk(fn['ScriptBytecode'])
        if isinstance(node, dict) and node.get('StackNode', 0) < 0
    }):
        if dependency not in dependencies:
            dependencies.append(dependency)


def _normalize_components(components, component_assets, specs):
    if not isinstance(components, dict) or not isinstance(component_assets, dict):
        raise ValueError('world state components and component assets must be mappings')
    normalized, seen = {}, set()
    if any(not isinstance(path, str) or path.count('.') != 1 for path in components):
        raise ValueError('world state requires author-owned component class paths')
    for path, bindings in sorted(components.items()):
        if path not in component_assets or not isinstance(bindings, list) or not bindings:
            raise ValueError(f'world state component has no decoded class and state fields: {path}')
        asset = component_assets[path]
        verify_component_class(asset, path)
        cls = _export(asset, path.split('.')[-1])
        properties = {prop['Name']: prop for prop in cls['LoadedProperties']}
        names = set()
        for binding in bindings:
            if (not isinstance(binding, dict) or set(binding) != {'id', 'property'}
                    or type(binding['id']) is not int or binding['id'] not in specs
                    or binding['id'] in seen):
                raise ValueError(f'world state component has an invalid or duplicate state ID: {path}')
            field = binding['property']
            if (not isinstance(field, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field)
                    or field.casefold() in names):
                raise ValueError(f'world state component has an invalid or duplicate property: {path}')
            prop = properties.get(field, {})
            flags = prop.get('PropertyFlags', '').split(', ')
            if (prop.get('SerializedType') != 'IntProperty' or 'CPF_BlueprintVisible' not in flags
                    or 'CPF_BlueprintReadOnly' in flags):
                raise ValueError(f'world state requires a writable Blueprint int32 on {path}: {field}')
            seen.add(binding['id'])
            names.add(field.casefold())
        normalized[path] = sorted(bindings, key=lambda binding: binding['id'])
    if normalized and seen != specs.keys():
        raise ValueError('world state component binding does not cover every active state ID')
    return normalized


def _attached_component_refs(player, components):
    actor = _import(player, 'Actor')
    attach = _import(player, 'AddComponentByClass', actor)
    begin = _export(player, 'ReceiveBeginPlay')
    calls = [node['Parameters'][0].get('Value') for node in bytecode.C.walk(begin['ScriptBytecode'])
             if isinstance(node, dict) and node.get('StackNode') == attach]
    refs = {}
    for path in components:
        package, name = path.split('.')
        outer = _import(player, package, 0, 'Package')
        component_class = _import(player, name, outer, 'BlueprintGeneratedClass', '/Script/Engine')
        if calls.count(component_class) != 1:
            raise ValueError(f'world state class must be attached once to Player BeginPlay: {path}')
        refs[path] = component_class
    return refs


def _holder(state_id):
    return f'G2SDKWorldStateHolder{state_id}'


def _local_call(index, *arguments):
    return _op('EX_LocalFinalFunction', StackNode=index, Parameters=list(arguments))


def _bind_component_sync(player, cls, donors, slot, specs, components, loaded_callbacks):
    refs = _attached_component_refs(player, components)
    owner = player['Exports'].index(cls) + 1
    native_component = _import(player, 'ActorComponent', _import(player, '/Script/Engine', 0, 'Package'), 'Class')
    lookup = _import(player, 'GetComponentByClass', _import(player, 'Actor'))
    obj = dict(donors['object'], PropertyClass=native_component)
    cdo = player['Exports'][cls['ClassDefaultObject'] - 1]
    for state_id in specs:
        field = _holder(state_id)
        if any(prop['Name'] == field for prop in (*cls['LoadedProperties'], *cdo['Data'])):
            raise ValueError(f'world state holder already exists: {state_id}')
        cls['LoadedProperties'].append(_property(obj, field, 'CPF_Transient'))
        cdo['Data'].append(_default_property(field, 'Object', 0))
    add_names(player, (*map(_holder, specs), 'GetComponentByClass', 'ActorComponent'))
    reset = _export(player, RESET)
    reset_ops = [_assign(_var(_holder(state_id), owner), _op('EX_NoObject'), 'EX_LetObj')
                 for state_id in specs]
    _finish_code(reset, [*reset_ops, *reset['ScriptBytecode']])

    access = {}
    for committing in (False, True):
        private = _INPUT if committing else 'CPF_None'
        properties = [_property(donors['int'], 'ExpectedWorldSlot', private)] if committing else []
        properties.extend([_property(obj, 'StateComponent', 'CPF_None'),
                           _property(donors['int'], 'StateValue', 'CPF_None'),
                           _property(donors['int'], 'StateStatus', 'CPF_None')])
        if loaded_callbacks and not committing:
            properties.append(_property(donors['bool'], HYDRATED_FIELDS, 'CPF_None'))
        name = COMMIT if committing else HYDRATE
        fn, index = _register_function(player, cls, name, properties)
        access[name] = index
        accessor = player['Exports'].index(_export(player, SET if committing else GET)) + 1
        component = _var('StateComponent', index, local=True)
        state_value = _var('StateValue', index, local=True)
        status = _var('StateStatus', index, local=True)
        did_hydrate = _var(HYDRATED_FIELDS, index, local=True)
        expected = _var('ExpectedWorldSlot', index, local=True) if committing else deepcopy(slot)
        guards = [_guard(condition) for condition in _local_control_guards(player)]
        code, jumps = list(guards), []
        for path, bindings in components.items():
            notify = not committing and path in loaded_callbacks
            call = _op('EX_FinalFunction', StackNode=lookup,
                       Parameters=[_op('EX_ObjectConst', Value=refs[path])])
            code.append(_assign(deepcopy(component), call, 'EX_LetObj'))
            present = _guard(_math(player, 'IsValid', deepcopy(component)))
            code.append(present)
            if notify:
                code.append(_assign(deepcopy(did_hydrate), _op('EX_False'), 'EX_LetBool'))
            for binding in bindings:
                state_id, property_name = binding['id'], binding['property']
                holder = _var(_holder(state_id), owner)
                raw = _var(property_name, refs[path])
                field = _context(deepcopy(component), raw, raw['Variable'])
                same = _math(player, 'EqualEqual_ObjectObject', deepcopy(component), deepcopy(holder))
                guard = _guard(same if committing else _math(player, 'Not_PreBool', same))
                code.append(guard)
                if committing:
                    code.append(_assign(deepcopy(state_value), field))
                code.append(_local_call(accessor, deepcopy(expected), _int(state_id), _int(specs[state_id]['version']),
                                        deepcopy(state_value), deepcopy(status)))
                if not committing:
                    hydrated = _guard(_math(player, 'GreaterEqual_IntInt', deepcopy(status), _int(1)))
                    code.extend([hydrated, _op('EX_Let', Value=deepcopy(raw['Variable']), Variable=field,
                                               Expression=deepcopy(state_value)),
                                 _assign(holder, deepcopy(component), 'EX_LetObj')])
                    if notify:
                        code.append(_assign(deepcopy(did_hydrate), _op('EX_True'), 'EX_LetBool'))
                    jumps.append((hydrated, len(code)))
                jumps.append((guard, len(code)))
                add_names(player, (property_name,))
            skip_event = [present]
            if notify:
                skip_event.append(_guard(deepcopy(did_hydrate)))
                for binding in bindings:
                    same = _math(player, 'EqualEqual_ObjectObject', deepcopy(component),
                                 _var(_holder(binding['id']), owner))
                    skip_event.append(_guard(same))
                code.extend(skip_event[1:])
                callback_name = GAMEPLAY_EVENTS[WORLD_STATE_LOADED]
                handler = _import(player, callback_name, refs[path])
                code.append(_context(deepcopy(component), _op(
                    'EX_FinalFunction', StackNode=handler, Parameters=[deepcopy(slot)])))
                add_names(player, (callback_name,))
            jumps.extend((guard, len(code)) for guard in skip_event)
        jumps.extend((guard, len(code)) for guard in guards)
        _finish(fn, [*code, _return(), _op('EX_EndOfScript')], jumps)
        _require_refs(fn, (lookup, native_component, accessor, *refs.values()), bytecode.C.walk)

    for name in (BIND, 'ReceiveBeginPlay'):
        _insert_at_return(player, name, access[HYDRATE])
    _bind_ordinary_commit(player, access[COMMIT])


def _require_refs(fn, refs, walk):
    dependencies = fn['CreateBeforeSerializationDependencies']
    native_calls = {node['StackNode'] for node in walk(fn['ScriptBytecode'])
                    if isinstance(node, dict) and node.get('StackNode', 0) < 0}
    dependencies.extend(ref for ref in sorted(set(refs) | native_calls) if ref not in dependencies)


def _insert_at_return(player, name, function):
    def mutate(fn):
        code = fn['ScriptBytecode']
        if [bytecode.type_name(node) for node in code[-2:]] != ['EX_Return', 'EX_EndOfScript']:
            raise ValueError(f'world state unexpected hydrate exit in {name}')
        code.insert(len(code) - 2, _local_call(function))
        _require_refs(fn, (function,), bytecode.C.walk)

    rewrite_vm_function(player, name, mutate)


def _bind_ordinary_commit(player, function, name='save_D_slot_loco_end'):
    save = _export(player, name)
    owner = player['Exports'].index(save) + 1
    native = _import(player, 'SaveGameToSlot')

    def mutate(fn):
        code = fn['ScriptBytecode']
        matches = [(i, node) for i, node in enumerate(code)
                   if node.get('AssignmentExpression', {}).get('StackNode') == native]
        if len(matches) != 1:
            raise ValueError('world state ordinary dynamic save commit drift')
        index, call = matches[0]
        rendered = [bytecode.render(player, node) for node in code[:index]]
        if ('let slot_ID_loco := Slot_ID' not in rendered
                or not any('Concat_StrStr(save_slot_name_D,' in node for node in rendered)
                or not any('IsLocallyControlled()' in node for node in rendered)
                or 'SaveGameToSlot(GG_save_D,' not in bytecode.render(player, call)):
            raise ValueError('world state ordinary save is not the selected dynamic bank')
        code.insert(index, _local_call(function, _var('Slot_ID', owner, local=True)))
        _require_refs(fn, (function,), bytecode.C.walk)

    rewrite_vm_function(player, name, mutate)


def verify_world_state_graphs(player):
    """Audit the state ABI and native call sites after Cooked serialization."""
    names = (GET, SET, BIND, RESET, *WRAPPERS, HYDRATE, COMMIT, TRACK_READ, NATIVE_READ,
             'ReceiveBeginPlay', 'save_D_slot_loco_end')
    for name in names:
        proof = audit_graph(player, name)
        if not proof['exact']:
            raise ValueError(f'world state {name} failed exact VM audit: {proof["errors"][:3]}')


def extend_runtime_world_state(player, dynamic_save, bindings, *, components=None,
                               component_assets=None, loaded_callbacks=(), retain_schema=False):
    """Bind typed state to the selected native dynamic bank.

    IDs come from the caller's frozen registry. Internal Get/Set use Status 0
    (refused), 1 (stored read or staged write), or 2 (default read). State is
    hydrated after native load or component attachment. Author properties are
    committed via save_D_slot_loco_end only. BeginPlay precedes hydration.
    """
    if type(retain_schema) is not bool:
        raise ValueError('world state retain_schema must be boolean')
    specs = _normalize(bindings)
    components = _normalize_components({} if components is None else components,
                                       {} if component_assets is None else component_assets, specs)
    loaded_callbacks = set(loaded_callbacks)
    if loaded_callbacks - components.keys():
        raise ValueError('world-state.loaded requires a registered world state field on the same component')
    patched, bank = deepcopy((player, dynamic_save))
    evidence = {'bindings': specs, 'bankField': FIELD, 'game': 'PENDING', 'components': components,
                'retainedSchema': bool(specs) or retain_schema}
    if specs or retain_schema:
        _install_map(bank)
    if not specs:
        return patched, bank, evidence

    donors, bank_type = _donors(patched)
    cls = _export(patched, PLAYER_CLASS)
    _add_latch_fields(patched, cls, donors)
    add_names(patched, (FIELD,))
    slot, live = (_inherited(patched, field) for field in ('player_ID', 'GG_save_D'))
    reset, bind = _declare_latch(patched, cls, slot, live)
    _bind_native_loads(patched, reset, bind)
    _track_selected_bank_reload(patched, cls, donors, slot)
    for setter in (False, True):
        _state_accessor(patched, cls, donors, bank_type, slot, live, specs, setter=setter)
    hooks = ()
    if components:
        _bind_component_sync(patched, cls, donors, slot, specs, components, loaded_callbacks)
        hooks = (HYDRATE, COMMIT, 'ReceiveBeginPlay', 'save_D_slot_loco_end')
        evidence['commitRoute'] = 'save_D_slot_loco_end'
    if loaded_callbacks:
        evidence['loadedCallbacks'] = sorted(loaded_callbacks)
    for fn in (GET, SET, BIND, RESET, *WRAPPERS, TRACK_READ, NATIVE_READ, *hooks):
        proof = audit_graph(patched, fn)
        if not proof['exact']:
            raise ValueError(f'world state {fn} failed exact VM audit: {proof["errors"][:3]}')
    return patched, bank, evidence
