"""Add portrait routes for registered ordinals to the stock child selector."""

import copy
from r7_merged_cooked_common import function_export, switches_in
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D

OBJ = "UAssetAPI.Kismet.Bytecode.Expressions.EX_ObjectConst, UAssetAPI"
SW = {"$type", "Cases", "IndexTerm", "DefaultTerm", "EndGotoOffset"}
CASE = {"$type", "CaseIndexValueTerm", "CaseTerm", "NextOffset"}
PINS = {
    "update_character_enable_type": [(13, 399, 559, 568)],
    "update_color_all": [(21, 520, 645, 654), (38, 1309, 1434, 1443), (55, 2098, 2223, 2232)],
}
SQUAD_SUMMARY_PINS = {
    "update_up_slot_image": [(18, 496, 621, 630), (34, 1219, 1344, 1353), (49, 1937, 2062, 2071)],
    "update_other_up_slot_image_online": [(11, 356, 481, 490)],
}

def _case(sw, start, goto, asset):
    cases = sw["Cases"]
    if len(cases) != 6 or any(set(c) != CASE for c in cases):
        raise ValueError("not a stock six-case portrait switch")
    for i, c in enumerate(cases):
        k, t = c["CaseIndexValueTerm"], c["CaseTerm"]
        if C.type_name(k) != "EX_ByteConst" or int(k.get("Value", -1)) != i:
            raise ValueError("bad stock portrait key %d" % i)
        if C.type_name(t) != "EX_LocalVariable":
            raise ValueError("bad stock portrait term %d" % i)
    if C.type_name(sw["IndexTerm"]) != "EX_LocalVariable":
        raise ValueError("stock IndexTerm is not a local variable")
    if int(cases[-1]["NextOffset"]) != start:
        raise ValueError("stock last case does not land on defaultStart")
    if start + C.vm_size(sw["DefaultTerm"], asset) != goto:
        raise ValueError("stock default width disagrees with EndGotoOffset")

def _find(fn, idx):
    hits = [s for s in switches_in(fn["ScriptBytecode"][idx])
            if isinstance(s, dict) and set(s) == SW and isinstance(s.get("Cases"), list)
            and len(s["Cases"]) == 6]
    if len(hits) != 1:
        raise ValueError("six-case portrait switch is not unique at raw index %d" % idx)
    return hits[0]

def _extend_character_portraits(asset, bindings: dict[int, int], pins: dict[str, list[tuple[int, int, int, int]]],
                                *, by_route=None):
    if not isinstance(bindings, dict):
        raise TypeError("bindings must be a dict")
    keys = list(bindings)
    if any(type(k) is not int or k < 6 or k > 254 for k in keys):
        raise ValueError("new keys must be ordinals 6..254")
    keys.sort()
    imps = asset.get("Imports") if isinstance(asset, dict) else None
    if not isinstance(imps, list):
        raise ValueError("asset has no Imports")
    by_route = by_route or {}
    if any(set(routes) != set(bindings) for routes in by_route.values()):
        raise ValueError("portrait variants must cover the same registered roles")
    for v in (*bindings.values(), *(v for rows in by_route.values() for v in rows.values())):
        if type(v) is not int or v >= 0:
            raise ValueError("binding values must be negative package indices")
        i = -v - 1
        imp = imps[i] if 0 <= i < len(imps) else None
        if not isinstance(imp, dict) or imp.get("ClassName") != "Texture2D":
            raise ValueError("binding %r is not an imported Texture2D" % (v,))
    out = copy.deepcopy(asset)
    for fname, fpins in pins.items():
        fn = function_export(out, fname)
        nodes = D.decode(out, fn)["nodes"]
        for idx, addr, start, goto in sorted(fpins, key=lambda p: -p[2]):
            if nodes[idx]["address"] != addr:
                raise ValueError("decoded top-level address mismatch at raw index %d" % idx)
            sw = _find(fn, idx)
            _case(sw, start, goto, out)
            tmpl = copy.deepcopy(sw["Cases"][0])
            kt = tmpl["CaseIndexValueTerm"]["$type"]
            new, cur = [], start
            textures = by_route.get((fname, idx), bindings)
            for k in keys:
                key = {"$type": kt, "Value": k}
                term = {"$type": OBJ, "Value": textures[k]}
                w = 4 + C.vm_size(key, out) + C.vm_size(term, out)
                c = copy.deepcopy(tmpl)
                c["CaseIndexValueTerm"], c["CaseTerm"], c["NextOffset"] = key, term, cur + w
                new.append(c)
                cur += w
            total = cur - start
            if total:
                D.relocate(fn, start, total)
                sw["Cases"][-1]["NextOffset"] = start
                if int(sw["EndGotoOffset"]) != goto + total:
                    raise ValueError("relocated EndGotoOffset mismatch")
                sw["Cases"].extend(new)
        D.decode(out, fn)
    return out

def extend_character_portraits(asset, bindings: dict[int, int], *, idle_bindings=None):
    """Bind the normal (unhovered) texture independently of the hover texture."""
    variants = {} if idle_bindings is None else {('update_color_all', 21): idle_bindings}
    return _extend_character_portraits(asset, bindings, PINS, by_route=variants)

def extend_squad_summary_portraits(asset, bindings: dict[int, int]):
    """Route roster summary portrait ordinals in UI_main_character_select."""
    return _extend_character_portraits(asset, bindings, SQUAD_SUMMARY_PINS)


def extend_backpack_silhouettes(asset, bindings: dict[int, int]):
    """Bind textures for the current and inspected role in the backpack."""
    return _extend_character_portraits(asset, bindings, {
        "set_player_image": [(10, 364, 489, 498)],
        "set_player_image_target": [(10, 342, 467, 476)],
    })
