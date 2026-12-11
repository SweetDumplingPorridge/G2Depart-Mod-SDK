"""Register AI action profiles while preserving independent save identities."""
from copy import deepcopy

from scripts.sdk_cooked_character_actions import _name, _pairs, _role_compare, _profile_operand, _sites
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_character_action_audit import C

GRAPH = 'ExecuteUbergraph_Player_BP_AI_friend'
VIP = 'AI_VIP_event_selecter'
IDENTITY_FALLBACK = '___byte_Variable_191'
PENDING_ROUTES = ('AIIndependentEquipmentMaps', 'AIClothFitting', 'IntrinsicDonorSkillSaveStateIsolation',
                  'L4:AI-full-action-lifecycle')


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def extend_companion_actions(companion, profiles):
    """Extend 41 main-graph selectors, 3 VIP selectors and all role gates.

    The selector assigning an alternative AI identity is executed only after
    its own ID conflicts with Player's. Its added cases intentionally retain
    the donor's legal stock replacement, rather than aliasing all AI IDs.
    Ordinary AI save reads/writes and non-conflicting identity stay independent.
    """
    _require(isinstance(profiles, dict) and all(type(k) is int and 6 <= k <= 254
             and type(v) is int and 0 <= v <= 5 for k, v in profiles.items()), 'invalid AI action profiles')
    result = deepcopy(companion)
    if not profiles:
        return result
    for function, expected_count in ((GRAPH, 41), (VIP, 3)):
        graph = next(e for e in result['Exports'] if e['ObjectName'] == function)
        old = capture_graph(result, function)
        roots = list(graph['ScriptBytecode'])
        gates, selectors = _sites(result, graph)
        _require(len(selectors) == expected_count, 'AI role selector layout changed: ' + function)
        insertions = {}
        for label in gates:
            pairs = _pairs(graph, label)
            values = [x[1] for x in pairs]
            _require(values == sorted(set(values)) and all(0 <= v <= 5 for v in values),
                     'AI role gate already extended or drifted: ' + label)
            _require([x[0] for x in pairs] == list(range(pairs[0][0], pairs[-1][0] + 1, 2)),
                     'non-contiguous AI role gate: ' + label)
            position = pairs[-1][0] + 2
            _require(C.type_name(roots[position]) == 'EX_PopExecutionFlow', 'AI gate default drifted')
            extra = []
            for ordinal, donor in sorted(profiles.items()):
                matched = [p for p in pairs if p[1] == donor]
                if not matched:
                    continue
                _, _, comparison, jump = matched[0]
                comparison, jump = deepcopy(comparison), deepcopy(jump)
                comparison['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
                extra.extend((comparison, jump))
            insertions[position] = extra
        for variable, selector in selectors:
            cases = {c['CaseIndexValueTerm']['Value']: c for c in selector['Cases']}
            _require(list(cases) == list(range(6)), 'AI selector already extended or drifted: ' + variable)
            for ordinal, donor in sorted(profiles.items()):
                case = deepcopy(cases[donor])
                case['CaseIndexValueTerm']['Value'] = ordinal
                selector['Cases'].append(case)
        for root in roots:
            label = _name(root.get('VariableExpression', {})) if C.type_name(root) == 'EX_LetBool' else None
            if label and label[0] in gates:
                continue
            for node in C.walk(root):
                if isinstance(node, dict) and _role_compare(result, node):
                    node['Parameters'][0] = _profile_operand(node['Parameters'][0], profiles)
        graph['ScriptBytecode'] = []
        for index, root in enumerate(roots):
            graph['ScriptBytecode'].extend(insertions.get(index, []))
            graph['ScriptBytecode'].append(root)
        relocate_graph(result, function, old)
    return result
