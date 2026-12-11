"""Complete independent-function profiles and isolate intrinsic template saves."""
from copy import deepcopy
from scripts import r7_heavy_dualammo_common as C
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function
from scripts.sdk_cooked_blink_module import _op, _inherited, _default_property

def _export(asset,name):return next(e for e in asset['Exports'] if e['ObjectName']==name)
def _switch(index,terms,default):
    return _op('EX_SwitchValue',IndexTerm=deepcopy(index),DefaultTerm=deepcopy(default),EndGotoOffset=0,
               Cases=[dict({'$type':'UAssetAPI.Kismet.Bytecode.Expressions.FKismetSwitchCase, UAssetAPI'},
                           CaseIndexValueTerm=_op('EX_ByteConst',Value=k),CaseTerm=deepcopy(v),NextOffset=0)
                      for k,v in sorted(terms.items())])

def _profile(index,profiles):
    return _switch(index,{**{i:_op('EX_ByteConst',Value=i) for i in range(6)},
                          **{i:_op('EX_ByteConst',Value=d) for i,d in profiles.items()}},index)

def _route_function(asset,name,profiles):
    fn=_export(asset,name)
    rolevars={'character_type'}
    for n in fn['ScriptBytecode']:
        if C.type_name(n)=='EX_Let' and n.get('Expression',{}).get('Variable',{}).get('New',{}).get('Path')==['character_type']:
            rolevars.add(n['Variable']['Variable']['New']['Path'][0])
    def mutate(fn):
        for node in list(C.walk(fn['ScriptBytecode'])):
            if not isinstance(node,dict):continue
            kind=C.type_name(node)
            if kind=='EX_SwitchValue' and node['IndexTerm'].get('Variable',{}).get('New',{}).get('Path',[None])[0] in rolevars:
                cases={c['CaseIndexValueTerm'].get('Value'):c for c in node['Cases']}
                if set(cases)==set(range(6)):
                    for role,donor in sorted(profiles.items()):
                        case=deepcopy(cases[donor]);case['CaseIndexValueTerm']['Value']=role
                        node['Cases'].append(case)
            if kind=='EX_CallMath' and node.get('StackNode',0)<0:
                imp=asset['Imports'][-node['StackNode']-1]['ObjectName']
                if imp not in ('EqualEqual_ByteByte','NotEqual_ByteByte'):continue
                args=node['Parameters']
                if args[0].get('Variable',{}).get('New',{}).get('Path')==['character_type']:
                    args[0]=_profile(args[0],profiles)
    rewrite_vm_function(asset,name,mutate)

def _isolate_templates(asset,field_routes,profiles):
    owner_names={-i-1 for i,p in enumerate(asset['Imports']) if p['ObjectName']=='GG_save_D_C'}
    for fn in asset['Exports']:
        code=fn.get('ScriptBytecode') or []
        if not code:continue
        selected=[]
        for n in C.walk(code):
            if not isinstance(n,dict) or C.type_name(n)!='EX_Context':continue
            term=n['ContextExpression']
            pointer=term.get('Variable',{}).get('New',{})
            if pointer.get('ResolvedOwner') in owner_names and pointer.get('Path',[None])[0] in field_routes:
                selected.append((n,pointer['Path'][0]))
        if not selected:continue
        role=_inherited(asset,'character_type')
        def mutate(fn):
            for node,field in selected:
                original=deepcopy(node)
                terms={i:deepcopy(original) for i in (*range(6),*profiles)}
                for ordinal,target in field_routes[field].items():
                    term=deepcopy(original)
                    for p in C.walk(term):
                        if isinstance(p,dict) and p.get('Path')==[field]:p['Path']=[target]
                    terms[ordinal]=term
                    if target not in asset['NameMap']:asset['NameMap'].append(target)
                node.clear();node.update(_switch(role,terms,original))
        rewrite_vm_function(asset,fn['ObjectName'],mutate)

def extend_player_support(player,companion,save,profiles):
    if not all(type(k) is int and 6<=k<=254 and type(v) is int and 0<=v<=5 for k,v in profiles.items()):
        raise ValueError('invalid support profiles')
    player,companion,save=deepcopy((player,companion,save))
    # Identity/save dispatchers and set_skill_damage's authored specialties are
    # intentionally excluded; those use their own independent registration.
    behavior=(
        'A0_update_character_mesh','update_UI_menu_survival_value','update_UI_menu_general_value',
        'Cloth_update_heavy_armor','check_character_gun_3','check_character_gun_3_AI',
        'set_spread_on_shooting','update_move_speed','set_recoil_rate%_on_shooting',
        'set_reloading_timer','check_dodge','set_attach_data','set_weapon_vable_main',
        'set_Melee_DMG/check_Crit_rate','update_UI_menu_combat_value','get_weapon_ammo',
        'update_body_material','find_sock_material_index','CC_AYA_rolling_shot_camera',
        'CC_MMJ_skill_check','set_MMJ_Melee_skill_DMG/check_Crit_rate','set_MMJ_U_skill_DMG',
        'set_YUK_skill_damage','get_sound_effect_AI_check','find_shoes_material_index',
        'Suit_update_EQ_info','WP_get_shoot_trace_end')
    for asset in (player,companion):
        names={e['ObjectName'] for e in asset['Exports'] if e.get('ScriptBytecode')}
        for name in behavior:
            if name in names:_route_function(asset,name,profiles)
    fn=_export(player,'get_bag_slot_count')
    def capacity(fn):
        sw=next(n for n in C.walk(fn['ScriptBytecode'][1]) if isinstance(n,dict) and C.type_name(n)=='EX_SwitchValue')
        if {c['CaseIndexValueTerm']['Value'] for c in sw['Cases']} != set(profiles):
            raise ValueError('unexpected registered capacity dispatch')
        for i in range(6):
            sw['Cases'].append(dict({'$type':'UAssetAPI.Kismet.Bytecode.Expressions.FKismetSwitchCase, UAssetAPI'},
                                    CaseIndexValueTerm=_op('EX_ByteConst',Value=i),
                                    CaseTerm=deepcopy(sw['DefaultTerm']),NextOffset=0))
    rewrite_vm_function(player,'get_bag_slot_count',capacity)
    props=_export(save,'GG_save_D_C')['LoadedProperties']
    defaults=_export(save,'Default__GG_save_D_C')['Data']
    by_name={p['Name']:p for p in props};values={p['Name']:p for p in defaults}
    field_owners={'CC_AYA_camera_kill_gain%_CRIT':0,'CC_AYA_camera_kill_gain%_Dodge':0,
                  'weapon_3_attach_AYA_camera':0,'weapon_AI_3_attach_AYA_camera':0,
                  'weapon_3_attach_TEN_revolver':4,'weapon_AI_3_attach_TEN_revolver':4}
    routes={}
    for field,donor in field_owners.items():
        roles=[role for role,profile in profiles.items() if profile==donor]
        if not roles:continue
        prop=by_name[field]
        default=values.get(field) or _default_property(field,'Float','+0')
        for role in roles:
            target=f'G2SDK_{field}_{role:03d}'
            if target in by_name:raise ValueError('duplicate intrinsic field')
            p,d=deepcopy((prop,default));p['Name']=d['Name']=target
            if p['SerializedType']=='MapProperty':
                p['KeyProp']['Name']=target
                p['ValueProp']['Name']=target+'_Value'
                if target+'_Value' not in save['NameMap']:save['NameMap'].append(target+'_Value')
            for item in C.walk(d):
                if isinstance(item,dict) and item.get('Name')==field:item['Name']=target
            props.append(p);defaults.append(d);save['NameMap'].append(target);by_name[target]=p
            routes.setdefault(field,{})[role]=target
    _isolate_templates(player,routes,profiles);_isolate_templates(companion,routes,profiles)
    return dict(player=player,companion=companion,dynamicSave=save)
