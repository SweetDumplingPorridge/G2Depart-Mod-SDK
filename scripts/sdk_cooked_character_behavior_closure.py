"""Explicitly classified behavior consumers beyond the Player/AI main graphs.

Only these functions use action profiles. Save selectors, authored character
requirements and equipment ownership comparisons retain independent IDs.
"""
from copy import deepcopy

from scripts.r7_heavy_dualammo_common import walk, type_name
from scripts.sdk_cooked_character_player_support import _profile
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function

SITES = {
    'Footstep_AnimNotify': ('Received_Notify',),
    'NF_MMJ_roll_melee': ('Received_Notify',),
    'shake_melee_AnimNotify': ('Received_Notify',),
    'W_Crosshair': ('ExecuteUbergraph_W_Crosshair',),
    'UI_weapon_child_gun_slot': ('update_weapon_select_buttom_enable',),
    'UI_weapon_box_child_gun_slot': ('update_weapon_select_buttom_enable',),
    'BP_YUK_plant': ('ExecuteUbergraph_BP_YUK_plant',),
    'NPC_main': ('CC_update_DLG', 'CC_update_DLG_FIX'),
    'Player_BP_Child': ('CC_character_value_finder', 'set_skill_CD_max_state',
                        'A3_BG_3_update_all_dynamic_value', 'A0_get_character_grove_mesh',
                        'SH_get_lay_sit_anim_index'),
    'Player_BP_AI_friend': ('CC_character_value_finder', 'set_skill_CD_max_state',
                            'A3_BG_3_update_all_dynamic_value', 'A0_get_character_grove_mesh'),
}
LABELS = {'HUD_other_player_HP': ('update_character_info', 7),
          'UI_achi_show': ('UI_update_info', 61)}
CLOTH_SITES = {'character_main_menu': ('GSS_player_cloth_type_number', 'GSS_player_cloth_type_number_S_slot'),
               'UI_main_menu_start_001': ('GSS_player_cloth_type_number_S_slot',)}
REQUIRED_EXTERNAL = tuple(sorted((set(SITES) | set(LABELS) | set(CLOTH_SITES) | {'UI_layer_8_debug'})
                                 - {'Player_BP_Child', 'Player_BP_AI_friend'}))


def _name(node):
    return node.get('Variable', {}).get('New', {}).get('Path', [])


def role_sources(asset, fn):
    aliases = {'character_type', 'GG_AI_friend_type', 'character_current',
               'character_type_target', 'character_type_check', 'char_to_find',
               'player_charaeter_type_cache', 'player_charaeter_type'}
    for prop in fn.get('LoadedProperties', []):
        idx = prop.get('Enum', 0)
        if isinstance(idx, int) and idx < 0 and 'character_type' in asset['Imports'][-idx - 1]['ObjectName']:
            aliases.add(prop['Name'])

    def is_role(node):
        if not isinstance(node, dict):
            return False
        kind = type_name(node)
        if kind == 'EX_Context':
            return is_role(node['ContextExpression'])
        if kind == 'EX_PrimitiveCast':
            return is_role(node.get('Target', node.get('TargetExpression', {})))
        if kind == 'EX_StructMemberContext':
            pointer = node['StructMemberExpression'].get('New', {})
            owner = pointer.get('ResolvedOwner', 0)
            return (owner < 0 and asset['Imports'][-owner - 1]['ObjectName'] == 'STR_sit_lay_anim'
                    and any(name.startswith('character_type_') for name in pointer.get('Path', [])))
        return bool(_name(node) and _name(node)[0] in aliases)

    for _ in range(16):
        before = len(aliases)
        for root in fn['ScriptBytecode']:
            lhs = root.get('Variable', root.get('VariableExpression', {}))
            rhs = root.get('Expression', root.get('AssignmentExpression', {}))
            if _name(lhs) and is_role(rhs):
                aliases.add(_name(lhs)[0])
        if len(aliases) == before:
            return is_role
    raise ValueError('character role provenance did not converge')


def _behavior(asset, name, profiles):
    def mutate(fn):
        is_role = role_sources(asset, fn)
        for node in list(walk(fn['ScriptBytecode'])):
            if not isinstance(node, dict):
                continue
            kind = type_name(node)
            if kind == 'EX_SwitchValue' and is_role(node['IndexTerm']):
                cases = {c['CaseIndexValueTerm'].get('Value'): c for c in node['Cases']}
                if set(cases) == set(range(6)):
                    for ordinal, donor in sorted(profiles.items()):
                        case = deepcopy(cases[donor])
                        case['CaseIndexValueTerm']['Value'] = ordinal
                        node['Cases'].append(case)
            if kind != 'EX_CallMath' or node.get('StackNode', 0) >= 0:
                continue
            call = asset['Imports'][-node['StackNode'] - 1]['ObjectName']
            args = node.get('Parameters', [])
            if call not in ('EqualEqual_ByteByte', 'NotEqual_ByteByte') or len(args) != 2:
                continue
            literal_role = type_name(args[1]) == 'EX_ByteConst' and args[1].get('Value') in range(6)
            dynamic_finder = name in ('CC_character_value_finder', 'SH_get_lay_sit_anim_index') and is_role(args[1])
            if is_role(args[0]) and (literal_role or dynamic_finder):
                args[0] = _profile(args[0], profiles)
                if dynamic_finder:
                    args[1] = _profile(args[1], profiles)
    rewrite_vm_function(asset, name, mutate)


def _labels(asset, function, root_index, labels, profiles):
    from scripts.sdk_cooked_character_menu_identity import _role_label_locals

    def mutate(fn):
        donor = next(n for n in fn['ScriptBytecode'] if type_name(n.get('Expression')) == 'EX_TextConst'
                     and type_name(n.get('Variable')) == 'EX_LocalVariable')
        assignments, values = _role_label_locals(asset, fn, donor, labels)
        selectors = [n for n in walk(fn['ScriptBytecode'][root_index])
                     if isinstance(n, dict) and type_name(n) == 'EX_SwitchValue']
        if len(selectors) != 1:
            raise ValueError('character label selector drift')
        selector = selectors[0]
        cases = {c['CaseIndexValueTerm'].get('Value'): c for c in selector['Cases']}
        if set(cases) != set(range(6)):
            raise ValueError('character labels already extended or source drift')
        for ordinal, term in values:
            case = deepcopy(cases[profiles[ordinal]])
            case['CaseIndexValueTerm']['Value'] = ordinal
            case['CaseTerm'] = term
            selector['Cases'].append(case)
        fn['ScriptBytecode'][0:0] = assignments
    rewrite_vm_function(asset, function, mutate)


def _cloth_reader(asset, function, profiles):
    """Reuse the native execution arm, but read each new role's own bank field."""
    from scripts.sdk_cooked_character_player_support import _switch
    field = 'player_cloth_type_number'

    def mutate(fn):
        is_role = role_sources(asset, fn)
        comparisons = []
        for root in fn['ScriptBytecode']:
            call = root.get('AssignmentExpression', {})
            args = call.get('Parameters', [])
            if type_name(call) == 'EX_CallMath' and len(args) == 2 and is_role(args[0]) \
                    and type_name(args[1]) == 'EX_ByteConst' and args[1].get('Value') in range(6):
                comparisons.append(call)
        if [n['Parameters'][1]['Value'] for n in comparisons] != list(range(6)):
            raise ValueError('menu cloth accessor role dispatch drift')
        role_term = deepcopy(comparisons[0]['Parameters'][0])
        reads = 0
        for root in fn['ScriptBytecode']:
            rhs = root.get('Expression', {})
            if type_name(rhs) != 'EX_Context':
                continue
            pointer = rhs['ContextExpression'].get('Variable', {}).get('New', {})
            names = pointer.get('Path', [])
            if len(names) != 1 or not names[0].startswith(field + '_'):
                continue
            owner = pointer.get('ResolvedOwner', 0)
            if owner >= 0 or asset['Imports'][-owner - 1]['ObjectName'] not in ('GG_save_D_C', 'GG_save_S_C'):
                raise ValueError('menu cloth accessor bank owner drift')
            original = deepcopy(rhs)
            terms = dict.fromkeys(range(6), original)
            for role in profiles:
                value = deepcopy(original)
                target = f'G2SDK_{field}_{role:03d}'
                for item in walk(value):
                    if isinstance(item, dict) and item.get('Path') == names:
                        item['Path'] = [target]
                if target not in asset['NameMap']:
                    asset['NameMap'].append(target)
                terms[role] = value
            root['Expression'] = _switch(role_term, terms, original)
            reads += 1
        if reads != 6:
            raise ValueError('menu cloth accessor must have six native bank reads')
        for call in comparisons:
            call['Parameters'][0] = _profile(call['Parameters'][0], profiles)
    rewrite_vm_function(asset, function, mutate)


def extend_behavior_asset(source, stem, profiles, labels, *, skill_specialties=None):
    if not isinstance(profiles, dict) or any(type(k) is not int or not 6 <= k <= 254
        or type(v) is not int or not 0 <= v <= 5 for k, v in profiles.items()):
        raise ValueError('invalid behavior profiles')
    if set(labels) != set(profiles):
        raise ValueError('behavior labels must match profiles')
    asset = deepcopy(source)
    if not profiles:
        return asset
    for name in SITES.get(stem, ()):
        _behavior(asset, name, profiles)
    for name in CLOTH_SITES.get(stem, ()):
        _cloth_reader(asset, name, profiles)
    if stem in LABELS:
        name, index = LABELS[stem]
        _labels(asset, name, index, labels, profiles)
    if stem == 'Player_BP_AI_friend':
        if skill_specialties:
            from scripts.sdk_cooked_character_runtime_registration import _specialties
            _specialties(asset, skill_specialties)
        else:
            _behavior(asset, 'set_skill_damage', profiles)
    if stem == 'UI_layer_8_debug':
        from scripts.sdk_cooked_character_trait_range import extend_character_trait_range
        asset = extend_character_trait_range(asset, profiles)
    return asset
