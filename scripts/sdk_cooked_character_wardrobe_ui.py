"""Independent added-role wardrobe widget state over native preview columns.

The six existing stock save parameters retain their original fields. Added
roles use separate widget current/cache integers and the generic D/S backend
APIs. A selected role reuses its presentation profile's existing visual column;
this adapter does not claim arbitrary multi-column UMG layout expansion.
"""
from copy import deepcopy

from scripts import r7_heavy_dualammo_common as C
from scripts.sdk_character_action_audit import audit_player_asset, expression_size
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function
from scripts.sdk_cooked_daily_console import _op, _import

SUFFIXES = ('AYA', 'MMJ', 'NUE', 'YUK', 'TEN', 'RES')
LOAD = 'G2SDKLoadCharacterCloth'
SAVE = 'G2SDKSaveCharacterCloth'


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _export(asset, name):
    found = [e for e in asset['Exports'] if e['ObjectName'] == name]
    _require(len(found) == 1, 'expected one wardrobe export: ' + name)
    return found[0]


def _name(term):
    return term.get('Variable', {}).get('New', {}).get('Path')


def _field(role, cache=False):
    return f'G2SDK_UI_Cloth_{role:03d}' + ('_Cache' if cache else '')


def _switch(index, cases, default):
    return _op('EX_SwitchValue', IndexTerm=deepcopy(index), EndGotoOffset=0,
               Cases=[{'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.FKismetSwitchCase, UAssetAPI',
                       'CaseIndexValueTerm': _op('EX_ByteConst', Value=role),
                       'NextOffset': 0, 'CaseTerm': term} for role, term in cases],
               DefaultTerm=deepcopy(default))


def _gate(fn, start, selector, profiles):
    code = fn['ScriptBytecode']
    _require(C.type_name(code[start + 12]) in ('EX_Jump', 'EX_PopExecutionFlow'), 'wardrobe gate default drift')
    for role in range(6):
        comparison, jump = code[start + role * 2:start + role * 2 + 2]
        params = comparison.get('AssignmentExpression', {}).get('Parameters', [])
        _require(C.type_name(comparison) == 'EX_LetBool' and len(params) == 2
                 and _name(params[0]) == [selector] and params[1].get('Value') == role
                 and C.type_name(jump) == 'EX_JumpIfNot', 'wardrobe six-way gate drift')
    extra = []
    for role, donor in sorted(profiles.items()):
        comparison, jump = deepcopy(code[start + donor * 2:start + donor * 2 + 2])
        comparison['AssignmentExpression']['Parameters'][1]['Value'] = role
        extra.extend((comparison, jump))
    code[start + 12:start + 12] = extra


def extend_character_wardrobe_ui(source, profiles):
    """Return an owned cloth_box_main with independent added-character state.

    Caller must fuse the new G2SDKLoad/SaveCharacterCloth Player APIs and both
    native save schemas. Multiple added roles can reuse a stock visual column:
    the currently selected independent role determines the cache and save.
    """
    _require(isinstance(profiles, dict) and all(type(k) is int and 6 <= k <= 254
             and type(v) is int and 0 <= v <= 5 for k, v in profiles.items()), 'invalid wardrobe profiles')
    asset = deepcopy(source)
    if not profiles:
        return asset
    cls = _export(asset, 'cloth_box_main_C')
    owner = asset['Exports'].index(cls) + 1
    cdo = _export(asset, 'Default__cloth_box_main_C')
    property_template = next(p for p in cls['LoadedProperties'] if p['Name'] == 'UI_Cloth_Type_AYA')
    _require(property_template['SerializedType'] == 'IntProperty', 'wardrobe native style is not an integer')
    def var(name):
        return _op('EX_InstanceVariable', Variable={
            '$type': 'UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI',
            'New': {'$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI', 'Path': [name], 'ResolvedOwner': owner}})
    def let(name, value):
        target = var(name)
        return _op('EX_Let', Value=deepcopy(target['Variable']), Variable=target, Expression=value)
    def math(name, *params):
        return _op('EX_CallMath', StackNode=_import(asset, name), Parameters=list(params))
    def backend(name, *params):
        call = _op('EX_VirtualFunction', VirtualFunctionName=name, Parameters=list(params))
        return _op('EX_Context', ObjectExpression=var('player_REF_child'), Offset=expression_size(call),
                   PropertyType=0, RValuePointer={
                       '$type': 'UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI',
                       'New': {'$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI', 'Path': [], 'ResolvedOwner': 0}},
                   ContextExpression=call)
    def local(name, *params):
        return _op('EX_LocalFinalFunction', StackNode=asset['Exports'].index(_export(asset, name)) + 1, Parameters=list(params))
    for role in sorted(profiles):
        for cache in (False, True):
            name = _field(role, cache)
            _require(not any(p['Name'] == name for p in cls['LoadedProperties']), 'wardrobe UI already extended')
            prop = deepcopy(property_template)
            prop.update(Name=name, PropertyFlags='CPF_Transient')
            cls['LoadedProperties'].append(prop)
            cdo['Data'].append({'$type': 'UAssetAPI.PropertyTypes.Objects.IntPropertyData, UAssetAPI',
                               'Name': name, 'ArrayIndex': 0, 'PropertyGuid': None, 'IsZero': False,
                               'PropertyTagFlags': 'None', 'PropertyTypeName': None,
                               'PropertyTagExtensions': 'NoExtension', 'Value': 1})
            asset['NameMap'].append(name)
    for name in (LOAD, SAVE):
        if name not in asset['NameMap']:
            asset['NameMap'].append(name)

    def load(fn):
        _require(C.type_name(fn['ScriptBytecode'][9]) in ('EX_LocalFinalFunction', 'EX_LocalVirtualFunction'), 'wardrobe load cache boundary drift')
        calls = [backend(LOAD, _op('EX_ByteConst', Value=role), var(_field(role))) for role in sorted(profiles)]
        fn['ScriptBytecode'][9:9] = calls
    rewrite_vm_function(asset, 'UI_load_cloth_type_all', load)
    for fn_name, cache in (('UI_save_cloth_type_all', False), ('UI_save_cloth_type_all_cache', True)):
        def save(fn):
            original = fn['ScriptBytecode'][2]
            _require(C.type_name(original) == 'EX_Context', 'wardrobe original save donor drift')
            apply = original['ContextExpression']['Parameters'][-1]
            calls = [backend(SAVE, _op('EX_ByteConst', Value=role), var(_field(role, cache)), deepcopy(apply))
                     for role in sorted(profiles)]
            fn['ScriptBytecode'][3:3] = calls
        rewrite_vm_function(asset, fn_name, save)

    def copy_cache(fn):
        fn['ScriptBytecode'][6:6] = [let(_field(role, True), var(_field(role))) for role in sorted(profiles)]
    rewrite_vm_function(asset, 'UI_update_cloth_cache_all', copy_cache)

    def current_style(fn):
        node = next(n for n in C.walk(fn['ScriptBytecode'][2]) if isinstance(n, dict) and C.type_name(n) == 'EX_SwitchValue')
        _require([c['CaseIndexValueTerm']['Value'] for c in node['Cases']] == list(range(6)), 'wardrobe current style switch drift')
        for role, donor in sorted(profiles.items()):
            case = deepcopy(node['Cases'][donor])
            case['CaseIndexValueTerm']['Value'] = role
            case['CaseTerm'] = var(_field(role))
            node['Cases'].append(case)
        _gate(fn, 3, 'UI_Character_Type', profiles)
    rewrite_vm_function(asset, 'UI_update_character_info', current_style)
    rewrite_vm_function(asset, 'UI_set_cloth_image', lambda fn: _gate(fn, 0, 'UI_Character_Type_in', profiles))

    def same(role):
        return math('EqualEqual_IntInt', var(_field(role)), var(_field(role, True)))
    def change(fn):
        target = fn['ScriptBytecode'][11]
        _require(C.type_name(target) == 'EX_LetBool' and _name(target['VariableExpression']) == ['no_change'], 'wardrobe change check drift')
        value = target['AssignmentExpression']
        for role in sorted(profiles):
            value = math('BooleanAND', value, same(role))
        target['AssignmentExpression'] = value
    rewrite_vm_function(asset, 'is_cloth_type_change?', change)
    def apply_needed(fn):
        node = fn['ScriptBytecode'][13]['AssignmentExpression']
        _require(C.type_name(node) == 'EX_SwitchValue', 'wardrobe apply selector drift')
        for role, donor in sorted(profiles.items()):
            case = deepcopy(node['Cases'][donor])
            case['CaseIndexValueTerm']['Value'] = role
            case['CaseTerm'] = math('Not_PreBool', same(role))
            node['Cases'].append(case)
    rewrite_vm_function(asset, 'is_character_cloth_need_apply?', apply_needed)

    original_fields = {'UI_Cloth_Type_' + suffix: ordinal for ordinal, suffix in enumerate(SUFFIXES)}
    original_fields.update({k + '_cache': v for k, v in list(original_fields.items())})
    def presentation(node):
        if isinstance(node, dict):
            # Only presentation functions use this transform; no save/setter
            # destination is replaced or redirected to a stock field.
            if C.type_name(node) == 'EX_InstanceVariable' and _name(node) and _name(node)[0] in original_fields:
                field = _name(node)[0]
                donor = original_fields[field]
                cases = [(role, var(_field(role, field.endswith('_cache'))))
                         for role, profile in sorted(profiles.items()) if profile == donor]
                if cases:
                    values = {role:deepcopy(node) for role in (*range(6),*profiles)}
                    values.update(cases)
                    return _switch(var('UI_Character_Type'), sorted(values.items()), node)
            if C.type_name(node) == 'EX_CallMath' and node.get('StackNode') == _import(asset, 'EqualEqual_ByteByte'):
                args = node.get('Parameters', [])
                if len(args) == 2 and _name(args[0]) == ['UI_Character_Type'] and C.type_name(args[1]) == 'EX_ByteConst':
                    value = deepcopy(node)
                    for role, profile in sorted(profiles.items()):
                        if profile == args[1]['Value']:
                            value = math('BooleanOR', value, math('EqualEqual_ByteByte', var('UI_Character_Type'), _op('EX_ByteConst', Value=role)))
                    if value != node:
                        return value
            for key, value in list(node.items()):
                node[key] = presentation(value)
        elif isinstance(node, list):
            return [presentation(value) for value in node]
        return node
    for fn_name in ('UI_update_cloth_info', 'UI_update_cloth_info_cache'):
        def present(fn):
            if fn_name.endswith('_cache'):
                _gate(fn, 1, 'UI_Character_Type_in', profiles)
            for root in fn['ScriptBytecode']:
                # Preserve root identity for exact VM anchors.
                for key, value in list(root.items()):
                    root[key] = presentation(value)
        rewrite_vm_function(asset, fn_name, present)

    def unlock_selected_column(fn):
        # The stock YUK/TEN panels can be hidden by stock enrollment even when
        # an independently enrolled added role currently uses that preview.
        for index, donor in ((3, 4), (9, 3)):
            assignment = fn['ScriptBytecode'][index]
            condition = assignment['AssignmentExpression']
            _require(C.type_name(condition) == 'EX_CallMath'
                     and condition['Parameters'][1].get('Value') == donor,
                     'wardrobe visual-column lock donor drift')
            for role, profile in sorted(profiles.items()):
                if profile == donor:
                    condition = math('BooleanOR', condition, math('EqualEqual_ByteByte',
                                     var('UI_Character_Type'), _op('EX_ByteConst', Value=role)))
            assignment['AssignmentExpression'] = condition
    rewrite_vm_function(asset, 'UI_update_character_lock', unlock_selected_column)

    # The delegate signatures and existing generated input graph remain intact.
    # Intercept only buttons of the currently selected new role's visual column.
    graph_name = 'ExecuteUbergraph_cloth_box_main'
    graph = _export(asset, graph_name)
    graph_index = asset['Exports'].index(graph) + 1
    offsets = audit_player_asset(asset, graph_name)['offsets']
    reverse = {offset: index for index, offset in enumerate(offsets)}
    by_profile = {profile:sorted(role for role,value in profiles.items() if value==profile)
                  for profile in profiles.values()}
    for fn in list(asset['Exports']):
        if 'Button_C_' not in fn['ObjectName'] or 'OnButtonClickedEvent' not in fn['ObjectName']:
            continue
        calls = [n for n in fn.get('ScriptBytecode', [])
                 if C.type_name(n) == 'EX_LocalFinalFunction' and n.get('StackNode') == graph_index]
        if not calls:
            continue
        _require(len(calls) == 1, 'ambiguous wardrobe button event entry')
        entry = calls[0]['Parameters'][0]['Value']
        index = reverse[entry]
        body = []
        for root in graph['ScriptBytecode'][index:]:
            if C.type_name(root) == 'EX_PopExecutionFlow':
                break
            body.append(root)
        assignments = [n for n in body if C.type_name(n) == 'EX_Let'
                       and _name(n['Variable']) and _name(n['Variable'])[0].endswith('_cache')
                       and _name(n['Variable'])[0] in original_fields]
        _require(len(assignments) == 1, 'wardrobe button does not have one verified stock cache assignment')
        assignment = assignments[0]
        donor = original_fields[_name(assignment['Variable'])[0]]
        if donor not in by_profile:
            continue
        column_roles = by_profile[donor]
        style = assignment['Expression'].get('Value')
        _require(type(style) is int and 1 <= style <= 3, 'wardrobe button style is not 1..3')
        unlock = None
        if style > 1:
            unlock_name = 'UI_unlock_01_specal_cloth' if style == 2 else 'UI_unlock_02_swim_cloth'
            _require(any(unlock_name in str(n) for n in body), 'wardrobe style unlock donor drift')
            unlock = var(unlock_name)
        guards = []
        def button(event):
            code = event['ScriptBytecode']
            _require(C.type_name(code[0]) == 'EX_LocalFinalFunction', 'wardrobe button wrapper drift')
            return_address = expression_size(code[0])
            prefix = []
            for role in column_roles:
                guard = _op('EX_JumpIfNot', CodeOffset=0, BooleanExpression=math('EqualEqual_ByteByte',
                          var('UI_Character_Type'), _op('EX_ByteConst', Value=role)))
                guards.append(guard);prefix.append(guard)
                if unlock is not None:
                    prefix.append(_op('EX_JumpIfNot', CodeOffset=return_address, BooleanExpression=deepcopy(unlock)))
                prefix.extend([let(_field(role, True), _op('EX_IntConst', Value=style)),
                           local('UI_update_cloth_info_cache', _op('EX_ByteConst', Value=role)),
                           _op('EX_Jump', CodeOffset=return_address)])
            code[0:0] = prefix
        rewrite_vm_function(asset, fn['ObjectName'], button)
        positions={};offset=0
        for root in fn['ScriptBytecode']:
            positions[id(root)]=offset;offset+=expression_size(root)
        for guard,next_guard in zip(guards,guards[1:]):
            guard['CodeOffset']=positions[id(next_guard)]
        _require(audit_player_asset(asset,fn['ObjectName'])['exact'],'wardrobe multi-role button transfer failed')
    return asset
