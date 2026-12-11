"""Independent registered-character styles using native D/S transactions.

Original six-argument wardrobe APIs are not changed. New generic child APIs
serve registered roles, while existing GSS/SSS loading feeds the normal player
and AI mesh dispatch. Styles are native integers 1..3, never raw mesh row IDs.
"""
from copy import deepcopy

from scripts.sdk_cooked_character_vitals import _export, _field, _extend_route
from scripts.sdk_cooked_character_mesh_dispatch import _check
from scripts.sdk_cooked_character_menu_identity import _append_switch
from scripts.sdk_cooked_blink_module import (
    _op, _var, _pointer, _context, _assign, _inherited, _import,
    _finish_code, _default_property,
)
from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts import r71_ammo_shoot_bytecode as D

FIELD = 'player_cloth_type_number'
LOAD = 'G2SDKLoadCharacterCloth'
SAVE = 'G2SDKSaveCharacterCloth'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _add_fields(save, class_name, roles):
    cls, cdo = _export(save, class_name), _export(save, 'Default__' + class_name)
    donor = next(p for p in cls['LoadedProperties'] if p['Name'] == FIELD + '_AYA')
    _require(donor['SerializedType'] == 'IntProperty', 'cloth donor is not native integer')
    for role in roles:
        name = _field(FIELD, role)
        _require(not any(p['Name'] == name for p in cls['LoadedProperties']), 'cloth field already registered: ' + name)
        prop = deepcopy(donor)
        prop['Name'] = name
        cls['LoadedProperties'].append(prop)
        cdo['Data'].append(_default_property(name, 'Int', 1))
        if name not in save['NameMap']:
            save['NameMap'].append(name)


def _static_route(player, name, roles):
    """The verified six-way template, with the real static-save owner check."""
    fn = _export(player, name)
    decoded = D.decode(player, fn)
    code = fn['ScriptBytecode']
    _require(fn['ScriptBytecodeSize'] == 597 and len(code) == 26
             and decoded['nodes'][12]['address'] == 270
             and code[12]['CodeOffset'] == decoded['nodes'][-2]['address'],
             'static cloth accessor already extended or drifted')
    for ordinal in range(6):
        _require(f'NotEqual_ByteByte(character_type, {ordinal})' in decoded['nodes'][ordinal * 2]['text'],
                 'static cloth selector drift')
    end, ret = decoded['nodes'][-1]['address'], decoded['nodes'][-2]['address']
    size = 45 * len(roles)
    pairs, bodies = [], []
    for pos, role in enumerate(roles):
        pair = deepcopy(code[:2])
        pair[0]['AssignmentExpression']['Parameters'][1]['Value'] = role
        pair[1]['CodeOffset'] = end + size + 54 * pos
        pairs.extend(pair)
        assignment = deepcopy(code[13])
        hits = 0
        for pointer in D.C.walk(assignment):
            if isinstance(pointer, dict) and pointer.get('Path') == [FIELD + '_AYA']:
                owner = pointer['ResolvedOwner']
                _require(owner < 0 and player['Imports'][-owner - 1]['ObjectName'] == 'GG_save_S_C',
                         'static cloth pointer owner drift')
                pointer['Path'] = [_field(FIELD, role)]
                hits += 1
        _require(hits in (2,3), 'static cloth assignment donor drift')
        jump = deepcopy(code[12])
        jump['CodeOffset'] = ret + size
        bodies.extend([assignment, jump])
        if _field(FIELD, role) not in player['NameMap']:
            player['NameMap'].append(_field(FIELD, role))
    D.relocate(fn, 270, size)
    D.relocate(fn, end + size, 54 * len(roles))
    code[12:12] = pairs
    code[-1:-1] = bodies
    D.decode(player, fn)


def _add_apis(player, roles):
    cls = _export(player, 'Player_BP_Child_C')
    _require(not any(e['ObjectName'] in (LOAD,SAVE) for e in player['Exports']), 'wardrobe API already registered')
    get_d = _export(player, 'GSS_player_cloth_type_number')
    get_s = _export(player, 'GSS_player_cloth_type_number_S_slot')
    role_donor = _export(player, 'AOI_character_type')['LoadedProperties'][0]
    value_donor = next(p for p in get_d['LoadedProperties'] if p['Name'] == FIELD)
    apply_donor = _export(player, 'AOI_skill_CD')['LoadedProperties'][0]
    def prop(donor, name, flags):
        value = deepcopy(donor)
        value.update(Name=name, PropertyFlags=flags, RepNotifyFunc='None')
        return value
    parameter = 'CPF_BlueprintVisible, CPF_BlueprintReadOnly, CPF_Parm'
    def new_fn(name, output=False):
        fn = deepcopy(_export(player, 'reset_steamina_current_to_max'))
        fn.update(ObjectName=name, LoadedProperties=[], Children=[], SuperStruct=0, SuperIndex=0,
                  FunctionFlags='FUNC_Public, FUNC_BlueprintCallable' + (', FUNC_HasOutParms' if output else ''))
        player['Exports'].append(fn)
        index = len(player['Exports'])
        player['DependsMap'].append([])
        cls['FuncMap'].append([name,index])
        cls['Children'].insert(0,index)
        cls['CreateBeforeSerializationDependencies'].append(index)
        fn['LoadedProperties'] = [prop(role_donor,'role',parameter),
            prop(value_donor,'cloth_number',parameter + (', CPF_OutParm' if output else ''))]
        for donor, name in ((get_d['LoadedProperties'][0], 'bank_D'), (get_s['LoadedProperties'][0], 'bank_S')):
            fn['LoadedProperties'].append(prop(donor,name,'CPF_None'))
        if not output:
            fn['LoadedProperties'].insert(2,prop(apply_donor,'apply',parameter))
        return fn,index
    load, load_id = new_fn(LOAD, True)
    save, save_id = new_fn(SAVE)
    return_node = _op('EX_Return',ReturnExpression=_op('EX_Nothing'))
    end_node = _op('EX_EndOfScript')
    def clock(code):
        return sum(expression_size(n) for n in code)
    def math(name,*args):
        return _op('EX_CallMath',StackNode=_import(player,name),Parameters=list(args))
    def local(name,owner,out=False):
        node = _var(name,owner,True)
        if out:
            node['$type'] = 'UAssetAPI.Kismet.Bytecode.Expressions.EX_LocalOutVariable, UAssetAPI'
        return node
    def virtual(name,*args):
        return _op('EX_LocalVirtualFunction',VirtualFunctionName=name,Parameters=list(args))
    def owner(bank):
        return next(-i-1 for i,p in enumerate(player['Imports']) if p['ObjectName']=='GG_save_'+bank+'_C')
    def field(bank,role):
        return _var(_field(FIELD,role),owner(bank))
    def read_field(bank,role,fn_id):
        value = field(bank,role)
        return _context(local('bank_'+bank,fn_id),value,value['Variable'])
    def write_field(bank,role,fn_id):
        value = field(bank,role)
        return _op('EX_Let',Value=deepcopy(value['Variable']),
                   Variable=_context(local('bank_'+bank,fn_id),value,value['Variable']),
                   Expression=local('cloth_number',fn_id))
    player_id = _inherited(player,'player_ID')
    for fn,fn_id,is_load in ((load,load_id,True),(save,save_id,False)):
        code,exits = [],[]
        if is_load:
            code.append(_assign(local('cloth_number',fn_id,True),_op('EX_IntConst',Value=1)))
        conditions = [_op('EX_VirtualFunction',VirtualFunctionName='IsLocallyControlled',Parameters=[])]
        if not is_load:
            conditions.extend([math('GreaterEqual_IntInt',local('cloth_number',fn_id),_op('EX_IntConst',Value=1)),
                               math('LessEqual_IntInt',local('cloth_number',fn_id),_op('EX_IntConst',Value=3))])
        for condition in conditions:
            guard = _op('EX_JumpIfNot',BooleanExpression=condition,CodeOffset=0)
            code.append(guard)
            exits.append(guard)
        for role in roles:
            guard = _op('EX_JumpIfNot',BooleanExpression=math('EqualEqual_ByteByte',local('role',fn_id),_op('EX_ByteConst',Value=role)),CodeOffset=0)
            code.append(guard)
            if is_load:
                code.extend([virtual('load_D_slot_loco',deepcopy(player_id),local('bank_D',fn_id)),
                             _assign(local('cloth_number',fn_id,True),read_field('D',role,fn_id)),deepcopy(return_node)])
            else:
                for bank in ('D','S'):
                    code.extend([virtual('save_'+bank+'_slot_loco_start',deepcopy(player_id),local('bank_'+bank,fn_id)),
                                 write_field(bank,role,fn_id),
                                 virtual('save_D_slot_loco_end' if bank=='D' else 'save_s_slot_loco_end',deepcopy(player_id))])
                apply_guard = _op('EX_JumpIfNot',BooleanExpression=local('apply',fn_id),CodeOffset=0)
                role_guard = _op('EX_JumpIfNot',BooleanExpression=math('EqualEqual_ByteByte',local('role',fn_id),_inherited(player,'character_type')),CodeOffset=0)
                code.extend([apply_guard,role_guard,_assign(_inherited(player,FIELD),local('cloth_number',fn_id))])
                for name,args in [('AOI_player_cloth_type',[local('cloth_number',fn_id)]),
                                  ('AOI_player_character_mesh',[local('role',fn_id),local('cloth_number',fn_id)])]:
                    code.append(_op('EX_LocalFinalFunction',StackNode=player['Exports'].index(_export(player,name))+1,Parameters=args))
                apply_guard['CodeOffset'] = role_guard['CodeOffset'] = clock(code)
                code.append(deepcopy(return_node))
            guard['CodeOffset'] = clock(code)
        for guard in exits:
            guard['CodeOffset'] = clock(code)
        code.extend([deepcopy(return_node),deepcopy(end_node)])
        _finish_code(fn,code)
    names = {LOAD,SAVE,'role','cloth_number','apply','bank_D','bank_S',
             'load_D_slot_loco','save_D_slot_loco_start','save_D_slot_loco_end','save_S_slot_loco_start','save_s_slot_loco_end'}
    names.update(_field(FIELD,role) for role in roles)
    player['NameMap'].extend(sorted(names-set(player['NameMap'])))


def _extend_legacy_save_all(player, roles):
    """Keep its six style parameters, but preserve new current-role state.

    Even apply=false rewrites player_cloth_type_number in this original API.
    New cases must read distinct saved fields instead of aliasing six inputs.
    """
    fn = _export(player, 'save_player_cloth_type_number_all')
    sites = [(index, node) for index, node in enumerate(fn['ScriptBytecode'])
             if any(isinstance(n, dict) and D.type_name(n) == 'EX_SwitchValue'
                    for n in D.C.walk(node))]
    _require(len(sites) == 1, 'unknown legacy wardrobe save-all selector')
    owner = _import(player, 'GG_save_D_C')
    values = []
    for role in roles:
        field = _var(_field(FIELD,role),owner)
        values.append((role,_context(_inherited(player,'GG_save_D'),field,field['Variable'])))
    _append_switch(player,fn,sites[0][0],values)
    D.decode(player,fn)


def extend_character_wardrobe_state(player, companion, dynamic_save, static_save, bindings):
    """Extend native current-style routes and add generic int-valued D/S APIs."""
    rows = _check(bindings)
    player, companion, dynamic_save, static_save = deepcopy((player,companion,dynamic_save,static_save))
    result = dict(player=player,companion=companion,dynamicSave=dynamic_save,staticSave=static_save)
    if not rows:
        return result
    roles = sorted(rows)
    _add_fields(dynamic_save,'GG_save_D_C',roles)
    _add_fields(static_save,'GG_save_S_C',roles)
    for asset in (player,companion):
        for prefix in ('GSS','SSS'):
            _extend_route(asset,prefix+'_'+FIELD,(FIELD,),roles)
    for prefix in ('GSS','SSS'):
        _static_route(player,prefix+'_'+FIELD+'_S_slot',roles)
    _extend_legacy_save_all(player,roles)
    _add_apis(player,roles)
    _require(audit_player_asset(player)['exact'],'wardrobe API changed original Player VM transfers')
    return result
