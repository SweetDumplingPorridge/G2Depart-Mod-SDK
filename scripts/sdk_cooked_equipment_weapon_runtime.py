"""Extend stock-derived weapon behavior without changing persisted weapon identity."""
from collections import Counter
from copy import deepcopy

from scripts.sdk_cooked_graph_layout import C, audit_graph, capture_graph, relocate_graph


PLAYER = "ExecuteUbergraph_Player_BP_Child"
AI = "ExecuteUbergraph_Player_BP_AI_friend"
UBERGRAPH = {
    PLAYER: {
        "roll-reload": (6, 0, 8, ()),
        "fire": (52, 1, 9, ()),
        "fire-animation": (50, 1, 9, (8,)),
        "fire-mode": (51, 1, 7, (3, 4)),
        "begin-reload": (66, 0, 8, ()),
        "chambered-round": (65, 1, 8, ()),
        "magazine-refill": (67, 1, 8, ()),
    },
    AI: {
        "roll-reload": (14, 0, 8, ()),
        "fire": (37, 1, 9, ()),
        "fire-animation": (35, 1, 9, (8,)),
        "fire-mode": (36, 1, 7, (3, 4)),
        "begin-reload": (58, 0, 8, ()),
        "chambered-round": (57, 1, 8, ()),
        "magazine-refill": (59, 1, 8, ()),
    },
}
ORDINARY = "K2Node_SwitchEnum_CmpSuccess"
ULTRA_AMMO = "check_ultra_ammo_by_weapon"
SHOOTING_RANGE = "set_shooting_range"
WEAPON_FUNCTIONS = {
    SHOOTING_RANGE: tuple(range(10)),
    "S88_length_weapon_attachment": tuple(range(13)),
    ULTRA_AMMO: tuple(range(9)),
}
# Positions of the socket or left-hand descriptor in each call's parameter list.
PRESENTATION = {
    "AOI_AA_weapon_main": (1, 2, 1),
    "GetSocketTransform": (0, 2, 2),
    "K2_AttachToComponent": (1, 1, 1),
    "set_IK_hand_L": (0, 2, 2),
    "set_Anim_hand_L": (0, 2, 2),
}
CLASS_LOOKUP_ROWS = {
    "AOI_AA_weapon_main[1]": "CallFunc_WP_change_weapon_class_index_index_2",
    "AOI_AA_weapon_main[2]": "CallFunc_WP_change_weapon_class_index_index",
}


def _validate_routes(routes):
    if not isinstance(routes, dict) or not routes:
        raise ValueError("weapon routes must be a nonempty mapping")
    if any(type(key) is not int or not 13 <= key <= 254
           or type(donor) is not int or not 0 <= donor <= 12
           for key, donor in routes.items()):
        raise ValueError("weapon route has an invalid custom ordinal or stock donor")


def _dispatch_specs(asset):
    names = {item["ObjectName"] for item in asset["Exports"]}
    graphs = names & UBERGRAPH.keys()
    if len(graphs) != 1:
        raise ValueError("expected the Player or AI weapon runtime")
    graph, = graphs
    routes = UBERGRAPH[graph]
    if graph == AI:
        # The official 1.0.54 teammate graph moves just this comparison local.
        # Require exactly one of the measured stock routes before checking its keys.
        code = C.function_export(asset, graph)["ScriptBytecode"]
        numbers = (14, 15)
        candidates = {C.variable_name(node.get("VariableExpression")) for node in code
                      if C.is_gun_dispatch_check(node, asset)}
        matches = [number for number in numbers if f"{ORDINARY}_{number}" in candidates]
        if len(matches) != 1:
            raise ValueError(f"{graph}: ambiguous or missing teammate roll-reload dispatch")
        _, first, last, excluded = routes["roll-reload"]
        routes = {**routes, "roll-reload": (matches[0], first, last, excluded)}
    specs = {
        f"{ORDINARY}_{number}": tuple(key for key in range(first, last + 1) if key not in excluded)
        for number, first, last, excluded in routes.values()
    }
    return {graph: specs, **{name: {ORDINARY: keys} for name, keys in WEAPON_FUNCTIONS.items()}}


def _dispatch_key(asset, function, node):
    if function != ULTRA_AMMO:
        if C.is_gun_dispatch_check(node, asset):
            return C.assignment_key(function, asset, node)
        return None
    call = node.get("AssignmentExpression", {})
    if C.import_name(asset, call.get("StackNode")) != "NotEqual_ByteByte":
        return None
    field, key = call["Parameters"]
    if (C.type_name(field) == "EX_StructMemberContext"
            and C.variable_name(field["StructMemberExpression"]) == "gun_type_5_C1172EF540924216F5A1F083D0CFFFF7"
            and C.variable_name(field["StructExpression"]) in {"weapon_table_data_cache", "weapon_table_data_cacahe"}
            and C.type_name(key) == "EX_ByteConst"):
        return key["Value"]
    return None


def _chains(asset, function, specs):
    code = C.function_export(asset, function)["ScriptBytecode"]
    checks = {}
    for index, node in enumerate(code):
        local = C.variable_name(node.get("VariableExpression"))
        if local not in specs:
            continue
        key = _dispatch_key(asset, function, node)
        if key is None:
            continue
        guard = code[index + 1]
        if (C.type_name(guard) != "EX_JumpIfNot"
                or guard.get("BooleanExpression") != node["VariableExpression"]):
            raise ValueError(f"{function}.{local}: guard no longer tests its comparison")
        checks.setdefault(local, []).append((index, key))

    result = {}
    for local, stock in specs.items():
        pairs = checks.get(local, [])
        if not pairs:
            raise ValueError(f"{function}.{local}: missing weapon dispatch")
        start = pairs[0][0]
        if [i for i, _ in pairs] != list(range(start, start + 2 * len(pairs), 2)):
            raise ValueError(f"{function}.{local}: weapon dispatch is noncontiguous")
        if tuple(key for _, key in pairs if key < 13) != stock:
            raise ValueError(f"{function}.{local}: stock keys differ from the verified source")
        indices = {key: index for index, key in pairs}
        if len(indices) != len(pairs):
            raise ValueError(f"{function}.{local}: duplicate weapon ordinal")
        end = start + 2 * len(pairs)
        expected_default = "EX_PopExecutionFlow" if function in UBERGRAPH else "EX_Jump"
        if C.type_name(code[end]) != expected_default:
            raise ValueError(f"{function}.{local}: unexpected weapon dispatch default")
        result[local] = (end, indices)
    return code, result


def _presentation_switches(asset, function, code):
    previous_assignments = {}
    occurrence = Counter()
    switches = {}
    for index, root in enumerate(code):
        for call in C.walk(root):
            if not isinstance(call, dict) or "Parameters" not in call:
                continue
            name = call.get("VirtualFunctionName") or C.import_name(asset, call.get("StackNode"))
            if name not in PRESENTATION:
                continue
            parameter = PRESENTATION[name][0]
            if parameter >= len(call["Parameters"]):
                raise ValueError(f"{function}.{name}: socket or hand parameter missing")
            for node in C.walk(call["Parameters"][parameter]):
                if C.type_name(node) != "EX_SwitchValue":
                    continue
                local = C.variable_name(node["IndexTerm"])
                assignment, source = previous_assignments.get(local, (-10, None))
                if source != "Gun_type_Emnu" or index - assignment > 6:
                    continue
                cases = node["Cases"]
                if not all(C.type_name(case["CaseIndexValueTerm"]) == "EX_ByteConst"
                           and C.type_name(case["CaseTerm"]) == "EX_LocalVariable" for case in cases):
                    raise ValueError(f"{function}.{name}: unexpected direct weapon switch case")
                keys = [case["CaseIndexValueTerm"]["Value"] for case in cases]
                if keys[:13] != list(range(13)) or len(set(keys)) != len(keys):
                    raise ValueError(f"{function}.{name}: unexpected stock socket or hand routes")
                occurrence[name] += 1
                switches[f"{name}[{occurrence[name]}]"] = call, node
        if C.type_name(root) == "EX_Let":
            target = C.variable_name(root["Variable"])
            if target is not None:
                previous_assignments[target] = (index, C.variable_name(root["Expression"]))
    role = 1 if function == PLAYER else 2
    expected = {name: spec[role] for name, spec in PRESENTATION.items()}
    if occurrence != expected:
        raise ValueError(f"{function}: socket and left-hand call counts changed: {dict(occurrence)}")
    return switches


def weapon_runtime_coverage(player, ai, donor_by_ordinal):
    """Classify core weapon dispatch from both actors before a build is activated."""
    _validate_routes(donor_by_ordinal)
    supported = {}
    for graph, asset in ((PLAYER, player), (AI, ai)):
        specs = _dispatch_specs(asset)
        if graph not in specs:
            raise ValueError(f"expected the {graph} weapon runtime asset")
        _, main = _chains(asset, graph, specs[graph])
        _, ranges = _chains(asset, SHOOTING_RANGE, specs[SHOOTING_RANGE])

        def keys(name):
            number = UBERGRAPH[graph][name][0]
            return main[f"{ORDINARY}_{number}"][1].keys()

        for route, donors in (
            ("fire", keys("fire")),
            ("reload", keys("begin-reload") & keys("magazine-refill")),
            ("shooting-range", ranges[ORDINARY][1].keys()),
        ):
            stock = {donor for donor in donors if donor < 13}
            supported[route] = supported.get(route, stock) & stock

    result = {}
    for ordinal, donor in sorted(donor_by_ordinal.items()):
        missing = [route for route, donors in supported.items() if donor not in donors]
        result[ordinal] = {"donorOrdinal": donor, "ready": not missing, "missingRoutes": missing}
    return result


def _selected_row(asset):
    code = C.function_export(asset, "set_weapon_data")["ScriptBytecode"]
    row = [
        node["Variable"] for node in code
        if C.type_name(node) == "EX_Let"
        and C.type_name(node["Variable"]) == "EX_InstanceVariable"
        and C.variable_name(node["Variable"]) == "Gun_type_number_current"
        and C.type_name(node["Expression"]) == "EX_StructMemberContext"
        and C.variable_name(node["Expression"]["StructMemberExpression"])
        == "gun_type_number_3_DAC6A7914A76C79663E5E2A684E97FC9"
    ]
    if len(row) != 1:
        raise ValueError("set_weapon_data no longer supplies one authoritative current weapon row")
    return row[0]


def _check_class_row_fallback(row, site):
    if C.type_name(row) != "EX_LocalVariable" or C.variable_name(row) != CLASS_LOOKUP_ROWS[site]:
        raise ValueError(f"{site}: original stock class lookup argument changed")


def audit_weapon_runtime_routes(asset, donor_by_ordinal):
    """Check a staged or read-back asset against its original donor targets."""
    _validate_routes(donor_by_ordinal)
    report = {}
    for function, specs in _dispatch_specs(asset).items():
        code, chains = _chains(asset, function, specs)
        summary = {}
        for local, (_, indices) in chains.items():
            routed = {}
            for key, donor in sorted(donor_by_ordinal.items()):
                if donor not in indices:
                    if key in indices:
                        raise ValueError(f"{function}.{local}: {key} should retain stock donor {donor}'s default")
                    continue
                if (key not in indices
                        or code[indices[key] + 1]["CodeOffset"] != code[indices[donor] + 1]["CodeOffset"]):
                    raise ValueError(f"{function}.{local}: {key} does not share stock donor {donor}'s target")
                routed[key] = donor
            summary[local] = routed
        layout = audit_graph(asset, function)
        if not layout["exact"]:
            raise ValueError(f"{function}: invalid VM boundaries: {layout['errors'][:3]}")
        report[function] = {"dispatches": summary, "layout": layout}
        if function in UBERGRAPH:
            presentation = {}
            identity = {}
            for site, (call, node) in _presentation_switches(asset, function, code).items():
                cases = {case["CaseIndexValueTerm"]["Value"]: case["CaseTerm"] for case in node["Cases"]}
                for key, donor in donor_by_ordinal.items():
                    if key not in cases or cases[key] != cases[donor]:
                        raise ValueError(f"{function}.{site}: {key} does not share stock donor {donor}'s term")
                presentation[site] = dict(sorted(donor_by_ordinal.items()))
                if function == PLAYER and site in CLASS_LOOKUP_ROWS:
                    selected = call["Parameters"][0]
                    if C.type_name(selected) != "EX_SwitchValue" or selected["IndexTerm"] != node["IndexTerm"]:
                        raise ValueError(f"{site}: equipped identity does not select the actor row")
                    _check_class_row_fallback(selected["DefaultTerm"], site)
                    expected_keys = sorted(donor_by_ordinal)
                    if [case["CaseIndexValueTerm"]["Value"] for case in selected["Cases"]] != expected_keys:
                        raise ValueError(f"{site}: actor row projection has the wrong custom ordinals")
                    row = _selected_row(asset)
                    if not all(case["CaseTerm"] == row for case in selected["Cases"]):
                        raise ValueError(f"{site}: actor row projection does not use the current weapon row")
                    identity[site] = expected_keys
            report[function]["presentation"] = presentation
            if identity:
                report[function]["actorIdentity"] = identity
    return report


def extend_weapon_runtime_routes(asset, donor_by_ordinal):
    """Extend staged JSON in place and return an exact VM/dispatch receipt."""
    _validate_routes(donor_by_ordinal)
    plans = []
    for function, specs in _dispatch_specs(asset).items():
        code, chains = _chains(asset, function, specs)
        insertions = []
        for local, (end, indices) in chains.items():
            if indices.keys() & donor_by_ordinal.keys():
                raise ValueError(f"{function}.{local}: route collides with existing weapon ordinal")
            checks = []
            for key, donor in sorted(donor_by_ordinal.items()):
                if donor in indices:
                    index = indices[donor]
                    compare, guard = deepcopy(code[index:index + 2])
                    compare["AssignmentExpression"]["Parameters"][1]["Value"] = key
                    checks.extend((compare, guard))
            if checks:
                insertions.append((end, checks))
        presentation = []
        actor_rows = []
        if function in UBERGRAPH:
            for site, (call, node) in _presentation_switches(asset, function, code).items():
                cases = {case["CaseIndexValueTerm"]["Value"]: case for case in node["Cases"]}
                if cases.keys() & donor_by_ordinal.keys():
                    raise ValueError(f"{function}.{site}: route collides with existing weapon ordinal")
                additions = []
                for key, donor in sorted(donor_by_ordinal.items()):
                    case = deepcopy(cases[donor])
                    case["CaseIndexValueTerm"]["Value"] = key
                    additions.append(case)
                presentation.append((node["Cases"], additions))
                if function != PLAYER or site not in CLASS_LOOKUP_ROWS:
                    continue
                params = call["Parameters"]
                _check_class_row_fallback(params[0], site)
                row = _selected_row(asset)
                row_switch = {
                    "$type": node["$type"], "IndexTerm": deepcopy(node["IndexTerm"]),
                    "EndGotoOffset": 0, "DefaultTerm": params[0], "Cases": [],
                }
                for socket_case in additions:
                    case = deepcopy(socket_case)
                    case["CaseTerm"] = deepcopy(row)
                    row_switch["Cases"].append(case)
                actor_rows.append((params, row_switch))
        if insertions or presentation:
            plans.append((function, code, capture_graph(asset, function), insertions, presentation, actor_rows))

    for function, code, before, insertions, presentation, actor_rows in plans:
        for end, checks in sorted(insertions, reverse=True):
            code[end:end] = checks
        for cases, additions in presentation:
            cases.extend(additions)
        for params, row_switch in actor_rows:
            params[0] = row_switch
        relocate_graph(asset, function, before)
    return audit_weapon_runtime_routes(asset, donor_by_ordinal)
