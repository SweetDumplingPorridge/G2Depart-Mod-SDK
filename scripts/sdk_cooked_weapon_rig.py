"""Stock weapon-IK socket routes for cooked player scripts (in-memory only)."""
import copy
import r7_merged_cooked_common as K
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
from r71_selector_fifth_eject import type_node

NAME, SWITCH, BYTE_CONST, LOCAL = "WP_update_weapon_IK_name", "EX_SwitchValue", "EX_ByteConst", "EX_LocalVariable"
STOCK, COUNT, BYTE_MAX = tuple(range(13)), 5, 0xFF

def _width(key, term, asset):
    return C.vm_size(key, asset) + 4 + C.vm_size(term, asset)

def _read(switch):
    if C.type_name(switch) != SWITCH:
        raise ValueError("not an EX_SwitchValue node")
    cases = switch["Cases"]
    keys = [c["CaseIndexValueTerm"]["Value"] for c in cases]
    if keys[:len(STOCK)] != list(STOCK) or len(set(keys)) != len(keys) or any(k <= STOCK[-1] for k in keys[len(STOCK):]):
        raise ValueError("stock keys are not exactly 0..12")
    for c in cases:
        node = c["CaseIndexValueTerm"]
        if C.type_name(node) != BYTE_CONST or c.get("$type") != cases[0].get("$type") or isinstance(node["Value"], bool) or not isinstance(node["Value"], int):
            raise ValueError("invalid case key")
        if C.type_name(c["CaseTerm"]) != LOCAL or D.offset_fields(c["CaseTerm"]) or "EndGotoOffset" in c:
            raise ValueError("invalid case term or stray switch offset")
    if C.type_name(switch["DefaultTerm"]) != LOCAL:
        raise ValueError("default term is not a local name reference")
    return cases

def _check(fn, switch, cases, asset):
    for prev, cur in zip(cases, cases[1:]):
        if cur["NextOffset"] - prev["NextOffset"] != _width(cur["CaseIndexValueTerm"], cur["CaseTerm"], asset):
            raise ValueError("case offsets are not contiguous")
    start = cases[-1]["NextOffset"]
    if start + C.vm_size(switch["DefaultTerm"], asset) != switch["EndGotoOffset"] or start < 0 or switch["EndGotoOffset"] > fn["ScriptBytecodeSize"]:
        raise ValueError("default span does not end at EndGotoOffset")
    return start

def extend_rig_routes(asset, donor_by_ordinal):
    if not isinstance(donor_by_ordinal, dict) or not donor_by_ordinal:
        raise ValueError("donor_by_ordinal must be a non-empty mapping")
    routes = {}
    for new_key, donor in donor_by_ordinal.items():
        if isinstance(new_key, bool) or isinstance(donor, bool) or not isinstance(new_key, int) or not isinstance(donor, int):
            raise TypeError("ordinals must be plain ints")
        if not 0 <= new_key <= BYTE_MAX or donor not in STOCK or new_key in STOCK:
            raise ValueError("ordinal out of range or colliding")
        routes[new_key] = donor
    work = copy.deepcopy(asset)
    fn = K.function_export(work, NAME)
    D.decode(work, fn)
    switches = K.switches_in(fn["ScriptBytecode"])
    if len(switches) != COUNT:
        raise ValueError("expected five weapon-IK switches")
    occupied, before, terms = set(), [], []
    for switch in switches:
        cases, table = _read(switch), K.switch_cases(switch)
        occupied.update(table)
        for donor in routes.values():
            if donor not in table:
                raise ValueError("donor ordinal undeclared on a switch")
        before.append([(c["CaseIndexValueTerm"]["Value"], copy.deepcopy(c["CaseTerm"])) for c in cases])
        terms.append({k: copy.deepcopy(table[d]["CaseTerm"]) for k, d in routes.items()})
    for new_key in routes:
        if new_key in occupied:
            raise ValueError("new route ordinal collides with an existing key")
    for index in reversed(range(COUNT)):
        switch = K.switches_in(fn["ScriptBytecode"])[index]
        cases = _read(switch)
        start = _check(fn, switch, cases, work)
        table, plan, total = K.switch_cases(switch), [], 0
        for new_key in sorted(routes):
            key = type_node(BYTE_CONST, Value=new_key)
            value = copy.deepcopy(table[routes[new_key]]["CaseTerm"])
            plan.append((key, value, _width(key, value, work)))
            total += plan[-1][2]
        D.relocate(fn, start, total)
        switch = K.switches_in(fn["ScriptBytecode"])[index]
        switch["Cases"][-1]["NextOffset"] = start
        offset = start
        for key, value, width in plan:
            offset += width
            switch["Cases"].append({"$type": switch["Cases"][0]["$type"], "CaseIndexValueTerm": key, "CaseTerm": value, "NextOffset": offset})
    D.decode(work, fn)
    final = K.switches_in(fn["ScriptBytecode"])
    if len(final) != COUNT:
        raise ValueError("switch count changed during extension")
    for index, switch in enumerate(final):
        cases, old = switch["Cases"], len(before[index])
        if len(cases) != old + len(routes):
            raise ValueError("unexpected case count after extension")
        for case, (key, term) in zip(cases[:old], before[index]):
            if case["CaseIndexValueTerm"]["Value"] != key or case["CaseTerm"] != term:
                raise ValueError("existing branch key/term behaviour changed")
        for case in cases[old:]:
            if case["CaseTerm"] != terms[index][case["CaseIndexValueTerm"]["Value"]]:
                raise ValueError("new route does not reuse its stock donor term")
        _check(fn, switch, cases, work)
    return work
