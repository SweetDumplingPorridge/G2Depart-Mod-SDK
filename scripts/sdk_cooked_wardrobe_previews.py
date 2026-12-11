"""Extra stock wardrobe preview routes (preview only)."""
from copy import deepcopy
import r71_ammo_shoot_bytecode as D
import r7_heavy_dualammo_common as C
from r7_merged_cooked_common import function_export, switches_in, type_name
FUNCTION = "UI_set_cloth_image"
RAW_INDEX = (18, 34, 41, 48, 55, 62)
ADDRESS = (378, 1087, 1302, 1517, 1732, 1947)
DEFAULT_START = (476, 1185, 1400, 1615, 1830, 2045)
END_TAIL = 9
OBJECT_CONST = "UAssetAPI.Kismet.Bytecode.Expressions.EX_ObjectConst, UAssetAPI"
STYLE_MIN, STYLE_MAX = 4, 2147483647
def _is(node, name):
    return isinstance(node, dict) and type_name(node) == name


def _routes(binding, imports):
    if not isinstance(binding, dict) or not isinstance(imports, list):
        raise ValueError("preview bindings require a dictionary and the asset's Imports list")
    picked = {}
    for ordinal, table in binding.items():
        if type(ordinal) is not int or not 0 <= ordinal < 6 or not isinstance(table, dict):
            raise ValueError("bad role binding: %r" % (ordinal,))
        rows = []
        for style, index in table.items():
            if type(style) is not int or not STYLE_MIN <= style <= STYLE_MAX:
                raise ValueError("bad style id: %r" % (style,))
            if type(index) is not int or index >= 0 or -index > len(imports):
                raise ValueError("bad texture import: %r" % (index,))
            texture = imports[-index - 1]
            if not isinstance(texture, dict) or texture.get("ClassName") != "Texture2D":
                raise ValueError("style %d needs an imported Texture2D" % style)
            rows.append((style, index))
        if rows:
            picked[ordinal] = sorted(rows)
    return picked
def _cases(switch, ordinal):
    cases = switch.get("Cases")
    if not isinstance(cases, list) or len(cases) != 4:
        raise ValueError("role %d needs four stock cases" % ordinal)
    for key, case in enumerate(cases):
        term = case.get("CaseIndexValueTerm") if isinstance(case, dict) else None
        if not _is(term, "EX_IntConst") or type(term.get("Value")) is not int:
            raise ValueError("role %d case %d key malformed" % (ordinal, key))
        if term["Value"] != key or not _is(case.get("CaseTerm"), "EX_LocalVariable"):
            raise ValueError("role %d case %d key mismatch" % (ordinal, key))
    start = DEFAULT_START[ordinal]
    if cases[-1].get("NextOffset") != start or switch.get("EndGotoOffset") != start + END_TAIL:
        raise ValueError("stock preview switch offsets changed for role %d" % ordinal)
    return cases
def _extend(fn, raw, asset, ordinal, rows):
    switch, = switches_in(raw[RAW_INDEX[ordinal]])
    cases = _cases(switch, ordinal)
    start, tail, offset = DEFAULT_START[ordinal], cases[-1], DEFAULT_START[ordinal]
    fresh = []
    for style, index in rows:
        case = deepcopy(tail)
        key = deepcopy(tail["CaseIndexValueTerm"])
        key["Value"] = style
        term = {"$type": OBJECT_CONST, "Value": index}
        offset += 4 + C.vm_size(key, asset) + C.vm_size(term, asset)
        case["CaseIndexValueTerm"], case["CaseTerm"], case["NextOffset"] = key, term, offset
        fresh.append(case)
    D.relocate(fn, start, offset - start)
    tail["NextOffset"] = start
    cases.extend(fresh)
def extend_wardrobe_previews(asset, binding):
    """Deep-copy asset and add extra preview routes for the selected stock roles."""
    if not isinstance(asset, dict):
        raise TypeError("asset must be a dict")
    routes = _routes(binding, asset.get("Imports"))
    result = deepcopy(asset)
    fn = function_export(result, FUNCTION)
    raw = fn["ScriptBytecode"]
    if routes:
        seen = {node.get("index"): node.get("address")
                for node in D.decode(result, fn)["nodes"] if isinstance(node, dict)}
        for ordinal in routes:
            if seen.get(RAW_INDEX[ordinal]) != ADDRESS[ordinal]:
                raise ValueError("role %d switch pin mismatch" % ordinal)
    for ordinal in sorted(routes, key=DEFAULT_START.__getitem__, reverse=True):
        _extend(fn, raw, result, ordinal, routes[ordinal])
    D.decode(result, fn)
    return result
