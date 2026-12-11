"""Restore stock equipment switches on the inherited talent-profile host."""

from copy import deepcopy

from scripts.r7_heavy_dualammo_common import type_name
from scripts.r7_merged_cooked_common import function_export, switches_in
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph


LOADOUT_ROUTE = 'get_weapon_number_by_gun_type'
RIG_ROUTE = 'WP_update_weapon_IK_name'
_STOCK_COUNT = 13
_FIXTURE_ORDINALS = (13, 14, 15)
_FIXTURE_RIG_DONORS = (2, 3, 2)


def restore_host_equipment_routes(asset, function_name):
    """Remove only the known legacy fixture branches from a mixed host asset."""
    if function_name not in (LOADOUT_ROUTE, RIG_ROUTE):
        raise ValueError(f'unsupported inherited equipment route: {function_name}')
    result = deepcopy(asset)
    original = capture_graph(result, function_name)
    function = function_export(result, function_name)
    switches = switches_in(function['ScriptBytecode'])
    expected = 1 if function_name == LOADOUT_ROUTE else 5
    if len(switches) != expected:
        raise ValueError(f'{function_name}: expected {expected} fixture selectors')
    for switch in switches:
        cases = switch['Cases']
        keys = [case['CaseIndexValueTerm'] for case in cases]
        if (any(type_name(key) != 'EX_ByteConst' for key in keys)
                or tuple(key.get('Value') for key in keys) != (*range(_STOCK_COUNT), *_FIXTURE_ORDINALS)):
            raise ValueError(f'{function_name}: unexpected fixture route keys')
        for ordinal, donor in zip(_FIXTURE_ORDINALS, _FIXTURE_RIG_DONORS):
            term = cases[ordinal]['CaseTerm']
            if function_name == RIG_ROUTE:
                matches = type_name(term) == 'EX_LocalVariable' and cases[donor]['CaseTerm'] == term
            else:
                matches = type_name(term) == 'EX_IntConst' and term.get('Value') == ordinal
            if not matches:
                raise ValueError(f'{function_name}: fixture route term drift for {ordinal}')
        del cases[_STOCK_COUNT:]
    relocate_graph(result, function_name, original)
    return result
