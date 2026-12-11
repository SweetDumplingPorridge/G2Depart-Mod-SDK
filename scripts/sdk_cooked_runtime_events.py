"""Connect opted-in author callbacks to verified native input wrappers."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, GAMEPLAY_OBJECTS, gameplay_callback
from scripts import r7_heavy_dualammo_common as vm
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import (
    _assign, _context, _export, _finish_code, _import, _op, _var,
)
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_imports import add_names


FIRE_BINDINGS = {
    'fire.pressed': ('InpActEvt_Shoot_K2Node_InputActionEvent_32', 'IE_Pressed'),
    'fire.released': ('InpActEvt_Shoot_K2Node_InputActionEvent_33', 'IE_Released'),
}


def verify_component_events(asset, class_path, events):
    owner = _export(asset, class_path.rsplit('.', 1)[1])
    owner_ref = asset['Exports'].index(owner) + 1
    for event in events:
        callback = gameplay_callback(event)
        name, returns = callback['name'], callback['returns']
        handler = _export(asset, name)
        flags = str(handler.get('FunctionFlags', '')).split(', ')
        kind = 'function' if returns else 'event'
        expected_flag = 'FUNC_BlueprintCallable' if returns else 'FUNC_BlueprintEvent'
        if (handler['OuterIndex'] != owner_ref or 'FunctionExport' not in vm.type_name(handler)
                or expected_flag not in flags or 'RF_Public' not in handler['ObjectFlags']
                or any(flag.startswith('FUNC_Net') for flag in flags)
                or not handler.get('ScriptBytecode')):
            raise ValueError(f'{class_path}: {name} must be a public local {kind}')
        expected = callback['inputs'] + ((returns,) if returns else ())
        params = [(prop, str(prop.get('PropertyFlags', '')).split(', '))
                  for prop in handler['LoadedProperties'] if 'CPF_Parm' in str(prop.get('PropertyFlags', ''))]
        if len(params) != len(expected):
            raise ValueError(f'{class_path}: {name} parameter count does not match its public signature')
        for index, ((field, value_type), (prop, flags)) in enumerate(zip(expected, params)):
            is_return = returns is not None and index == len(expected) - 1
            if (prop['Name'] != field or ('CPF_ReturnParm' in flags) != is_return
                    or ('CPF_OutParm' in flags) != is_return or 'CPF_ReferenceParm' in flags
                    or not _matches_callback_type(asset, prop, value_type)):
                raise ValueError(f'{class_path}: {name}.{field} must have native type {value_type}'
                                 + (' and be the return value' if is_return else ''))


def _matches_callback_type(asset, prop, value_type):
    kind = vm.type_name(prop)
    if value_type not in GAMEPLAY_OBJECTS:
        serialized = {'bool': 'BoolProperty', 'float': 'FloatProperty', 'string': 'StrProperty',
                      'int': 'IntProperty', 'byte': 'ByteProperty'}[value_type]
        return (kind in ('F' + serialized, 'FGenericProperty')
                and prop.get('SerializedType', kind[1:]) == serialized
                and (value_type != 'byte' or prop.get('Enum', 0) == 0))
    imports = asset['Imports']
    ref = prop.get('PropertyClass', 0)
    if kind != 'FObjectProperty' or not -len(imports) <= ref < 0:
        return False
    native = imports[-ref - 1]
    outer = native['OuterIndex']
    package, name = GAMEPLAY_OBJECTS[value_type].rsplit('.', 1)
    return (native['ObjectName'] == name and native['ClassName'] == 'Class'
            and -len(imports) <= outer < 0 and imports[-outer - 1]['ObjectName'] == package)


def _bound_wrapper(asset, event):
    wrapper_name, edge = FIRE_BINDINGS[event]
    registered = []
    for binding in asset['Exports']:
        if not binding['ObjectName'].startswith('InputActionDelegateBinding'):
            continue
        for node in vm.walk(binding.get('Data', [])):
            fields = node.get('Value')
            if not isinstance(fields, list):
                continue
            row = {field.get('Name'): field.get('Value', field.get('EnumValue'))
                   for field in fields if isinstance(field, dict)}
            if row.get('FunctionNameToBind') == wrapper_name:
                registered.append((row.get('InputActionName'), row.get('InputKeyEvent')))
    if registered != [('Shoot', edge)]:
        raise ValueError(f'native Shoot binding drifted: {event}')
    wrapper = _export(asset, wrapper_name)
    shape = tuple(vm.type_name(op) for op in wrapper['ScriptBytecode'])
    if shape not in (
            ('EX_LetValueOnPersistentFrame', 'EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript'),
            ('EX_LetValueOnPersistentFrame', 'EX_LocalVirtualFunction', 'EX_Return', 'EX_EndOfScript')):
        raise ValueError(f'native Shoot wrapper drifted or was already extended: {event}')
    return wrapper


def extend_fire_input_events(asset, subscriptions):
    if not any(event in FIRE_BINDINGS for events in subscriptions.values() for event in events):
        return asset
    result = deepcopy(asset)
    engine = _import(result, '/Script/Engine', 0, 'Package')
    actor = _import(result, 'Actor', engine, 'Class')
    component = _import(result, 'ActorComponent', engine, 'Class')
    system = _import(result, 'KismetSystemLibrary', engine, 'Class')
    lookup = _import(result, 'GetComponentByClass', actor)
    has_authority = _import(result, 'HasAuthority', actor)
    is_valid = _import(result, 'IsValid', system)
    local_name = 'G2SDKEventComponent'
    template = next(p for p in _export(result, 'ReceiveBeginPlay')['LoadedProperties']
                    if p['Name'] == 'G2SDKComponentResult')
    imports = {actor, component, system, lookup, has_authority, is_valid}

    for event in FIRE_BINDINGS:
        listeners = [path for path, events in subscriptions.items() if event in events]
        if not listeners:
            continue
        wrapper = _bound_wrapper(result, event)
        ref = result['Exports'].index(wrapper) + 1
        local = _var(local_name, ref, local=True)
        wrapper['LoadedProperties'].append(dict(template, Name=local_name))
        code = wrapper['ScriptBytecode']
        authority = _op('EX_JumpIfNot', BooleanExpression=_op(
            'EX_FinalFunction', StackNode=has_authority, Parameters=[]), CodeOffset=0)
        body = [*code[:2], authority]
        required = {actor, component, lookup, has_authority, is_valid}
        for path in listeners:
            package, kind = path.rsplit('.', 1)
            package_ref = _import(result, package, 0, 'Package')
            class_ref = _import(result, kind, package_ref, 'BlueprintGeneratedClass', '/Script/Engine')
            callback = _import(result, GAMEPLAY_EVENTS[event], class_ref)
            find = _op('EX_FinalFunction', StackNode=lookup,
                       Parameters=[_op('EX_ObjectConst', Value=class_ref)])
            body.append(_assign(deepcopy(local), find, 'EX_LetObj'))
            present = _op('EX_JumpIfNot', BooleanExpression=_op(
                'EX_CallMath', StackNode=is_valid, Parameters=[deepcopy(local)]), CodeOffset=0)
            body.extend((present, _context(deepcopy(local), _op(
                'EX_FinalFunction', StackNode=callback, Parameters=[]))))
            present['CodeOffset'] = sum(map(expression_size, body))
            required.update((class_ref, callback))
            imports.update((package_ref, class_ref, callback))
        authority['CodeOffset'] = sum(map(expression_size, body))
        deps = wrapper['CreateBeforeSerializationDependencies']
        deps.extend(ref for ref in sorted(required) if ref not in deps)
        _finish_code(wrapper, [*body, *code[2:]])
        if not audit_graph(result, wrapper['ObjectName'])['exact']:
            raise ValueError(f'native Shoot callback graph is not exact: {event}')
    add_names(result, (local_name, *(result['Imports'][-ref - 1][key]
                                    for ref in sorted(imports)
                                    for key in ('ObjectName', 'ClassName', 'ClassPackage'))))
    return result
