"""Extend default equipment hand-placement selection for both local and AI visuals."""
from copy import deepcopy

from scripts.sdk_cooked_equipment_weapon_runtime import _validate_routes
from scripts.sdk_cooked_graph_layout import C, audit_graph, capture_graph, relocate_graph

MEMBER = 'G2_depart/Content/WeaponFactory/00_Blueprints_main/MP_bp_Weapon_main.uasset'
FUNCTIONS = ('set_attach_child_actor', 'set_attach_child_actor_NPC')


def _cases(asset, fn):
    code = C.function_export(asset, fn)['ScriptBytecode']
    hits = [(i, n) for i, root in enumerate(code) for n in C.walk(root)
            if isinstance(n, dict) and C.type_name(n) == 'EX_SwitchValue'
            and C.variable_name(n['IndexTerm']) == '___byte_Variable']
    if len(hits) != 1:
        raise ValueError(f'{fn}: ambiguous default placement selector')
    i, switch = hits[0]
    if not any(isinstance(n, dict) and C.type_name(n) == 'EX_ObjectConst'
               and C.import_name(asset, n['Value']) == 'Table_attach_grip_location_DEF'
               for n in C.walk(code[i+2])):
        raise ValueError(f'{fn}: unexpected placement table')
    cases = switch['Cases']
    if not all(C.type_name(c['CaseIndexValueTerm']) == 'EX_ByteConst'
               and C.type_name(c['CaseTerm']) == 'EX_LocalVariable' for c in cases):
        raise ValueError(f'{fn}: unexpected placement type')
    return cases


def verify_placement(asset, routes):
    _validate_routes(routes)
    for fn in FUNCTIONS:
        cases = _cases(asset, fn)
        if [c['CaseIndexValueTerm']['Value'] for c in cases] != [*range(13), *sorted(routes)]:
            raise ValueError(f'{fn}: incorrect placement ordinals')
        for case, key in zip(cases[13:], sorted(routes), strict=True):
            if case['CaseTerm'] != cases[routes[key]]['CaseTerm']:
                raise ValueError(f'{fn}: incorrect placement donor')
        if not audit_graph(asset, fn)['exact']:
            raise ValueError(f'{fn}: invalid placement graph')


def extend_placement(source, routes):
    _validate_routes(routes)
    asset = deepcopy(source)
    for fn in FUNCTIONS:
        cases = _cases(asset, fn)
        if [c['CaseIndexValueTerm']['Value'] for c in cases] != list(range(13)):
            raise ValueError(f'{fn}: unexpected stock placement routes')
        old = capture_graph(asset, fn)
        for key, donor in sorted(routes.items()):
            case = deepcopy(cases[donor])
            case['CaseIndexValueTerm']['Value'] = key
            cases.append(case)
        relocate_graph(asset, fn, old)
    verify_placement(asset, routes)
    return asset
