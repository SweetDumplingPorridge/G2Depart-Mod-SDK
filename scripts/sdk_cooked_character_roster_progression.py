"""Fill native roster maps for newly registered roles."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.sdk_cooked_blink_module import _export
from scripts.sdk_cooked_character_progression import OWNER, _field_name, _paths
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function


PLAYER_GRAPH = 'ExecuteUbergraph_Player_BP_Child'
FIELDS = {'LV': 'LV_current', 'state_point': 'Point_state_current', 'skill_point': 'Point_skill_current'}


def _fill_role_maps(player, ordinals):
    def mutate(graph):
        code = graph['ScriptBytecode']
        sites = {key: [] for key in FIELDS}
        for index, stmt in enumerate(code):
            context = stmt.get('ContextExpression', {})
            if context.get('StackNode', 0) >= 0 or not context.get('Parameters'):
                continue
            if player['Imports'][-context['StackNode'] - 1]['ObjectName'] != 'Map_Add':
                continue
            variable = context['Parameters'][0].get('Variable', {}).get('New', {}).get('Path', [])
            if len(variable) == 1:
                for key, indices in sites.items():
                    if variable[0] == f'CC_character_{key}_map':
                        indices.append(index)
        additions = []
        for key, indices in sites.items():
            if (len(indices) != 6 or indices != list(range(indices[0], indices[0] + 12, 2))
                    or vm.type_name(code[indices[-1] + 1]) != 'EX_PopExecutionFlow'):
                raise ValueError(f'roster progression: native {key} map loader changed')
            first = indices[0]
            key_writer, writer = code[first - 1:first + 1]
            initial = key_writer.get('Expression', {})
            if (vm.type_name(initial) != 'EX_ByteConst' or initial['Value'] != 0
                    or key_writer['Variable'] != writer['ContextExpression']['Parameters'][1]):
                raise ValueError(f'roster progression: native {key} map key changed')
            nodes = []
            for ordinal in ordinals:
                assign, add = deepcopy((key_writer, writer))
                assign['Expression']['Value'] = ordinal
                field = FIELDS[key]
                donor_field = field + '_AYA'
                # Every card shows the same level. Only point balances are per role.
                source_field = donor_field if key == 'LV' else _field_name(field, ordinal)
                if _paths(add, [donor_field], source_field) != 2:
                    raise ValueError(f'roster progression: native {key} saved-field access changed')
                nodes.extend((assign, add))
            additions.append((indices[-1] + 1, nodes))
        for index, nodes in sorted(additions, reverse=True):
            code[index:index] = nodes
        graph['ScriptBytecodeRaw'] = None

    rewrite_vm_function(player, PLAYER_GRAPH, mutate)


def extend_roster_progression(player, save, ordinals):
    """Expose shared level and per-role points to the native card refresh."""
    ordinals = tuple(sorted(set(ordinals)))
    if not ordinals:
        return player
    fields = {prop['Name']: prop['SerializedType'] for prop in _export(save, 'GG_save_D_C')['LoadedProperties']}
    point_fields = (FIELDS['state_point'], FIELDS['skill_point'])
    if (player['Imports'][-OWNER - 1]['ObjectName'] != 'GG_save_D_C'
            or fields.get('LV_current_AYA') != 'IntProperty'
            or any(not 6 <= ordinal < 255 or any(fields.get(_field_name(field, ordinal)) != 'IntProperty'
                   for field in point_fields) for ordinal in ordinals)):
        raise ValueError('roster progression: registered role is missing its independent save fields')
    player = deepcopy(player)
    _fill_role_maps(player, ordinals)
    return player
