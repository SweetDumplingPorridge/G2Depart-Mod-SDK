"""Extend proven character identity routes in peripheral UI/preview assets.

Visual profiles select verified stock presentation donors; names remain author
labels. Persistent wardrobe identity is never redirected to a donor character.
Every changed function uses the exact native VM relocation helper.
"""
from copy import deepcopy
from pathlib import PurePosixPath

from scripts import r7_heavy_dualammo_common as C
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function


# (function, original root index, selector FField name, route semantics)
SITES = {
    'UI_character_select_child_down': (
        ('UI_buttom_hovered_event', 10, '___byte_Variable', 'profile'),),
    'UI_main_character_select': (
        ('set_character_cache', 17, '___byte_Variable', 'profile'),
        ('set_AI_cache', 15, '___byte_Variable', 'profile')),
    'UI_main_weapon_select': (
        ('update_other_up_slot_image_online', 11, '___byte_Variable', 'portrait'),
        ('update_up_slot_image', 14, '___byte_Variable', 'portrait'),
        ('update_up_slot_image', 30, '___byte_Variable_1', 'portrait')),
    'UI_main_menu_start_001': (
        ('UI_get_already started_game_info', 45, '___byte_Variable', 'label'),),
    'character_main_menu': (
        ('ST_get_character_actor', 21, '___byte_Variable_4', 'profile'),
        ('ST_get_character_actor', 29, '___byte_Variable_13', 'profile'),
        ('ST_anim_click_character_01', 32, '___byte_Variable', 'profile'),
        ('ST_anim_character_start', 10, '___byte_Variable', 'profile')),
    'NPC_main_show_000_player_main_menu': (
        ('ExecuteUbergraph_NPC_main_show_000_player_main_menu', 148, '___byte_Variable_1', 'profile'),),
    'shake_Rolling_AnimNotify': (
        ('Received_Notify', 15, '___byte_Variable', 'profile'),),
    'W_UI_main_right': (
        ('ExecuteUbergraph_W_UI_main_right', 235, 'K2Node_SwitchEnum_CmpSuccess', 'gate'),),
}
WARDROBE_PENDING = (
    'cloth_box_main: UI_Cloth_Type_<ordinal> and *_cache need independent fields; '
    'UI_load_cloth_type_all calls six-output load_player_cloth_type_number_all, '
    'UI_save_cloth_type_all/cache calls six-input save_player_cloth_type_number_all; '
    'new ordinal load/save/mesh row closure required before changing selectors.',
    'cloth_box_main: is_cloth_type_change?, UI_update_cloth_cache_all, '
    'UI_update_cloth_info/cache and 18 original character cloth button events need '
    'independent ordinal state/event routing; stock save aliases are forbidden.',
)


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _export(asset, name):
    found = [e for e in asset['Exports'] if e['ObjectName'] == name]
    _require(len(found) == 1, 'expected one UI function: ' + name)
    return found[0]


def _name(term):
    return term.get('Variable', {}).get('New', {}).get('Path')


def _selector(root, name):
    found = [n for n in C.walk(root) if isinstance(n, dict)
             and C.type_name(n) == 'EX_SwitchValue' and _name(n['IndexTerm']) == [name]]
    _require(len(found) == 1, 'missing or ambiguous UI selector: ' + name)
    node = found[0]
    _require([c['CaseIndexValueTerm'].get('Value') for c in node['Cases']] == list(range(6)),
             'UI selector source drift or already extended: ' + name)
    return node


def _op(kind, **fields):
    return {'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.' + kind + ', UAssetAPI', **fields}


def _text(label):
    return _op('EX_TextConst', Value={
        '$type': 'UAssetAPI.Kismet.Bytecode.FScriptText, UAssetAPI',
        'TextLiteralType': 'InvariantText',
        'InvariantLiteralString': _op('EX_UnicodeStringConst', Value=label),
        'LocalizedSource': None, 'LocalizedKey': None, 'LocalizedNamespace': None,
        'LiteralString': None, 'StringTableAsset': None,
        'StringTableId': None, 'StringTableKey': None})


def _text_locals(asset, fn, labels):
    # This is an ordinary UFunction. Its actual entry always executes these
    # initializers; inserting before an Ubergraph entry anchor would be unsafe.
    _require(not fn['ObjectName'].startswith('ExecuteUbergraph_'), 'label initialization requires ordinary UFunction')
    donor_name = '___text_Variable_1'
    donor = next(p for p in fn['LoadedProperties'] if p['Name'] == donor_name)
    _require(donor['SerializedType'] == 'TextProperty', 'title name local donor drift')
    assignment = fn['ScriptBytecode'][30]
    _require(C.type_name(assignment) == 'EX_Let' and _name(assignment['Variable']) == [donor_name],
             'title label assignment donor drift')
    prefixes, values = [], {}
    for ordinal, label in sorted(labels.items()):
        # A padded suffix stays a literal FName; an unpadded `_6` is parsed as
        # FName Number=7 and would require a separate base-name map entry.
        name = 'G2SDK_UI_Name_' + format(ordinal, '03d')
        _require(not any(p['Name'] == name for p in fn['LoadedProperties']), 'duplicate UI name local')
        prop = deepcopy(donor)
        prop['Name'] = name
        fn['LoadedProperties'].append(prop)
        store = deepcopy(assignment)
        for n in C.walk(store):
            if isinstance(n, dict) and n.get('Path') == [donor_name]:
                n['Path'] = [name]
        store['Expression'] = _text(label)
        prefixes.append(store)
        values[ordinal] = deepcopy(store['Variable'])
        if name not in asset['NameMap']:
            asset['NameMap'].append(name)
    return prefixes, values


def _extend_gate(fn, start, label, profiles):
    code = fn['ScriptBytecode']
    _require(C.type_name(code[start + 12]) == 'EX_PopExecutionFlow', 'UI character gate default drift')
    for role in range(6):
        comparison, jump = code[start + role * 2:start + role * 2 + 2]
        call = comparison.get('AssignmentExpression', {})
        _require(C.type_name(comparison) == 'EX_LetBool'
                 and _name(comparison['VariableExpression']) == [label]
                 and len(call.get('Parameters', [])) == 2
                 and call['Parameters'][1].get('Value') == role
                 and C.type_name(jump) == 'EX_JumpIfNot'
                 and _name(jump['BooleanExpression']) == [label], 'UI portrait character gate drift')
        left = call['Parameters'][0]
        _require(C.type_name(left) == 'EX_Context'
                 and _name(left['ContextExpression']) == ['character_type'], 'UI gate is not character identity')
    fresh = []
    for ordinal, donor in sorted(profiles.items()):
        comparison, jump = deepcopy(code[start + donor * 2:start + donor * 2 + 2])
        comparison['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        fresh.extend((comparison, jump))
    code[start + 12:start + 12] = fresh


def _profiles(profiles, label):
    _require(isinstance(profiles, dict) and all(type(k) is int and 6 <= k <= 254
             and type(v) is int and 0 <= v <= 5 for k, v in profiles.items()), 'invalid ' + label)


def extend_character_ui_routes(assets, profiles, labels, *, portrait_profiles=None):
    """Return changed asset copies, exact function evidence and explicit gaps.

    assets maps actual game member paths to decoded JSON. Only the pinned UI
    sites are edited. portrait_profiles can preserve a separately selected stock
    placeholder portrait (independent of the animation/voice donor profile).
    """
    _profiles(profiles, 'UI profiles')
    portraits = profiles if portrait_profiles is None else portrait_profiles
    _profiles(portraits, 'portrait profiles')
    _require(set(portraits) == set(profiles), 'portrait profile ordinals must match UI profiles')
    _require(isinstance(labels, dict) and set(labels) == set(profiles)
             and all(isinstance(v, str) and bool(v.strip()) for v in labels.values()), 'UI labels must match profiles')
    changed, modified, pending = {}, {}, []
    if not profiles:
        return dict(assets=changed, modifiedFunctions=modified, pendingRoutes=pending)
    for path, source in assets.items():
        name = PurePosixPath(str(path).replace('\\', '/')).stem
        if name == 'cloth_box_main':
            pending.extend(WARDROBE_PENDING)
        if name not in SITES:
            continue
        asset = deepcopy(source)
        groups = {}
        for site in SITES[name]:
            groups.setdefault(site[0], []).append(site)
        evidence = {}
        for fn_name, sites in groups.items():
            def mutate(fn):
                prefix = []
                for _, root_index, selector, mode in sites:
                    if mode == 'gate':
                        _extend_gate(fn, root_index, selector, portraits)
                        continue
                    node = _selector(fn['ScriptBytecode'][root_index], selector)
                    values = None
                    if mode == 'label':
                        prefix, values = _text_locals(asset, fn, labels)
                    donor_profiles = portraits if mode == 'portrait' else profiles
                    for ordinal, donor in sorted(donor_profiles.items()):
                        case = deepcopy(node['Cases'][donor])
                        case['CaseIndexValueTerm']['Value'] = ordinal
                        if values is not None:
                            case['CaseTerm'] = values[ordinal]
                        node['Cases'].append(case)
                if prefix:
                    fn['ScriptBytecode'][0:0] = prefix
            audit = rewrite_vm_function(asset, fn_name, mutate)
            evidence[fn_name] = dict(exact=audit['exact'], size=_export(asset, fn_name)['ScriptBytecodeSize'])
        changed[path], modified[path] = asset, evidence
    return dict(assets=changed, modifiedFunctions=modified, pendingRoutes=pending)
