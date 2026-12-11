"""Complete remaining proven six-role save accessors with independent fields."""
from copy import deepcopy
from scripts import r7_heavy_dualammo_common as C
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function
from scripts.sdk_character_action_audit import expression_size, audit_player_asset

def _export(asset,name):return next(e for e in asset['Exports'] if e['ObjectName']==name)

def _stock_accessor(asset,fn):
    code=fn.get('ScriptBytecode') or []
    if not fn['ObjectName'].startswith(('GSS_','SSS_')) or len(code)<16:return False
    for role in range(6):
        node=code[role*2]
        if C.type_name(node)!='EX_LetBool':return False
        args=node.get('AssignmentExpression',{}).get('Parameters',[])
        if len(args)!=2 or C.type_name(args[1])!='EX_ByteConst' or args[1]['Value']!=role:return False
        name=args[0].get('Variable',{}).get('New',{}).get('Path',[])
        if not name or not ('character' in name[0].lower() or 'friend' in name[0].lower()):return False
    return C.type_name(code[12])=='EX_Jump'

def _ensure_field(bank,field,role,profile=0):
    cls=next(e for e in bank['Exports'] if e.get('LoadedProperties') and e['ObjectName'].startswith('GG_save_'))
    props={p['Name']:p for p in cls['LoadedProperties']}
    donor=props[field]
    if '_AYA' not in field:raise ValueError('unrecognized native role field: '+field)
    short=f'G2SDK_{field.replace("_AYA", "")}_{role:03d}'
    long=f'G2SDK_{field}_{role:03d}'
    target=short if short in props else long if long in props else short if field.endswith('_AYA') else long
    if target in props:
        if props[target]['SerializedType']!=donor['SerializedType']:raise ValueError('save field type mismatch')
        return target
    prop=deepcopy(donor);prop['Name']=target
    for child,suffix in (('KeyProp',''),('ValueProp','_Value'),('Inner','_Inner')):
        if isinstance(prop.get(child),dict):
            prop[child]['Name']=target+suffix
            if target+suffix not in bank['NameMap']:bank['NameMap'].append(target+suffix)
    cls['LoadedProperties'].append(prop)
    cdo=_export(bank,'Default__'+cls['ObjectName'])
    donor_name=field.replace('_AYA','_'+('AYA','MMJ','NUE','YUK','TEN','RES')[profile])
    value=next((p for p in cdo['Data'] if p['Name']==donor_name),None)
    if value is not None:
        value=deepcopy(value)
        for n in C.walk(value):
            if isinstance(n,dict) and n.get('Name') in (field,donor_name):n['Name']=target
            if isinstance(n,dict) and n.get('EnumValue')==f'01_character_type_Enum::NewEnumerator{profile}':
                n['EnumValue']=f'01_character_type_Enum::NewEnumerator{role}'
                if n['EnumValue'] not in bank['NameMap']:bank['NameMap'].append(n['EnumValue'])
        cdo['Data'].append(value)
    if target not in bank['NameMap']:bank['NameMap'].append(target)
    return target

def extend_remaining_save_routes(player,companion,dynamic_save,static_save,roles):
    profiles=dict(roles) if isinstance(roles,dict) else {r:0 for r in roles}
    roles=sorted(profiles)
    if not all(type(r) is int and 6<=r<=254 for r in roles) or len(set(roles))!=len(roles):
        raise ValueError('invalid save registration roles')
    if not all(type(v) is int and 0<=v<=5 for v in profiles.values()):
        raise ValueError('invalid save template profile')
    player,companion,dynamic_save,static_save=deepcopy((player,companion,dynamic_save,static_save))
    result=dict(player=player,companion=companion,dynamicSave=dynamic_save,staticSave=static_save,registrations=[])
    banks={'GG_save_D_C':dynamic_save,'GG_save_S_C':static_save}
    # A route may already have been registered by another fragment. Complete
    # the schema too, rather than assuming its referenced fields were supplied.
    for bank in banks.values():
        cls=next(e for e in bank['Exports'] if e.get('LoadedProperties') and e['ObjectName'].startswith('GG_save_'))
        native=[p['Name'] for p in cls['LoadedProperties'] if p['Name'].endswith('_AYA')]
        for field in native:
            for role in roles:_ensure_field(bank,field,role,profiles[role])
    for asset,label in ((player,'player'),(companion,'companion')):
        owners={-i-1:p['ObjectName'] for i,p in enumerate(asset['Imports']) if p['ObjectName'] in banks}
        for fn in asset['Exports']:
            if not _stock_accessor(asset,fn):continue
            name=fn['ObjectName'];code=fn['ScriptBytecode']
            audit=audit_player_asset(asset,name)
            if not audit['exact']:raise ValueError(name+': unknown native layout')
            start=audit['offsets'].index(code[1]['CodeOffset'])
            if start!=13:raise ValueError(name+': unfamiliar native assignment start')
            end=start
            while end<len(code) and C.type_name(code[end]) not in ('EX_Jump','EX_Return'):
                if C.type_name(code[end]) not in ('EX_Let','EX_LetBool','EX_LetObj'):
                    raise ValueError(name+': unsupported native save body')
                end+=1
            donor=code[start:end]
            refs={}
            for op in donor:
                for n in C.walk(op):
                    if isinstance(n,dict) and n.get('ResolvedOwner') in owners and n.get('Path'):
                        refs[n['Path'][0]]=owners[n['ResolvedOwner']]
            if not refs:raise ValueError(name+': no proven bank fields')
            replacements={role:{field:_ensure_field(banks[bank],field,role,profiles[role]) for field,bank in refs.items()} for role in roles}
            additions=[];pairs=[];destinations=[]
            ret=code[12]['CodeOffset']
            for role in roles:
                pair=deepcopy(code[:2]);pair[0]['AssignmentExpression']['Parameters'][1]['Value']=role
                pair[1]['CodeOffset']=ret
                body=deepcopy(donor)
                for n in C.walk(body):
                    if isinstance(n,dict) and n.get('ResolvedOwner') in owners and n.get('Path'):
                        field=n['Path'][0]
                        if field in replacements[role]:n['Path']=[replacements[role][field]]
                jump=deepcopy(code[12]);jump['CodeOffset']=ret
                additions.extend(body+[jump]);pairs.extend(pair);destinations.append((pair[1],body[0]))
                for field in replacements[role].values():
                    if field not in asset['NameMap']:asset['NameMap'].append(field)
            def mutate(fn):
                fn['ScriptBytecode'][12:12]=pairs
                fn['ScriptBytecode'][-1:-1]=additions
            rewrite_vm_function(asset,name,mutate)
            positions={};offset=0
            for op in fn['ScriptBytecode']:
                positions[id(op)]=offset;offset+=expression_size(op)
            for guard,body in destinations:guard['CodeOffset']=positions[id(body)]
            if not audit_player_asset(asset,name)['exact']:raise ValueError(name+': invalid save registration')
            result['registrations'].append(dict(asset=label,function=name,fields={r:list(v.values()) for r,v in replacements.items()}))
    return result
