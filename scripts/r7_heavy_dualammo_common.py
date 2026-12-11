"""Shared, read-only helpers for the R7 Agent G heavy-pistol dual-ammo audit.

The source of truth is the preserved UAssetAPI JSON snapshot in
``research/PTRD/json`` plus, for provenance, the original read-only Pak.
Nothing in this module writes game assets.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_DIR = ROOT / "research/PTRD/json"
EVIDENCE_DIR = ROOT / "build/ReleaseProbe/R7/agent_g"
PAK = ROOT / "G2Depart_v1.0.52/G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak"
REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"
UASSETGUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"

PLAYER_PACKAGE = "G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child"
HEAVY_CHILD_PACKAGE = (
    "G2_depart/Content/WeaponFactory/00_Blueprints_main/Z_GUN_child/MP_bp_pistal_heavy_child"
)

#: Enum ordinals from the pristine ``00_gun_type`` asset.
HEAVY_GUN_TYPE = "00_gun_type::NewEnumerator12"
HEAVY_ORDINAL = 3
PTRD_GUN_TYPE = "00_gun_type::NewEnumerator13"
PTRD_ORDINAL = 13
#: Agent B's current allocation for the larger heavy pistol.
CURRENT_NEW_ORDINAL = 14
#: The ordinal named in the Agent G brief (older draft allocation).
BRIEF_NEW_ORDINAL = 11  # NewEnumerator10

HEAVY_GUN_ROW = "2"
HEAVY_AMMO_PACK = 364
HEAVY_AMMO_MAX = 7
SPECIAL_BULLET_TYPES = (2, 3, 5)

#: Reload-path gun-type dispatch sites (index of the closing PopExecutionFlow).
#: Verified against the pristine snapshot; layout: ascending checks 0..8 or 1..8
#: followed by a flow pop.
RELOAD_DISPATCH_POPS = (29681, 29997, 30068)
SHOOT_TRACE_DISPATCH_POP = 23133

#: ``check_ultra_ammo_by_weapon`` (standalone, size-exact 1119 bytes).
ULTRA_FUNCTION = "check_ultra_ammo_by_weapon"
ULTRA_HEAVY_TARGET = 800  # bullet-type branch: ultra = !(bullet in {2,3,5})
ULTRA_FUNCTION_BYTES = 1119
UBERGRAPH_BYTES = 911805

PROPERTY_SUFFIX = re.compile(r"_\d+_[0-9A-F]{32}$")

#: Baseline SHA-256 pins for fail-closed alias generation.
PINNED_SHA256 = {
    "Player_BP_Child.json": "7e49c0caabfab5d23d01041110fbcdc21538ef1580370df3c4859d050efb7b6a",
    "UI_main_ammo_box.json": "3d372c7ac488be53f1997f4ca40bc904c30740d8a3519740769a64fb961b2226",
    "Table_gun_data.json": "bb0a21a888407120b60b5c78b6bfd32b6dc3f8ac853f85aa42c7f4ead504ab4e",
    "00_gun_type.json": "57c8c148600da7214fe6ecc0d8dfca37682d6732400e841e7e2050966d9b300d",
    "tabel_bullet_make.json": "4fd883522f1105ed0224700c222a4993737c03483b5966b49d57e9ead9ce5c97",
    "table_bullet_type.json": "05f240d29e2f0e09aa42e50dbe720fc0470fd7ddb07b4edb6564a4c999e1b58d",
    "Table_attach_data.json": "eaa030efdcb034b743ee2b0d3e16c9c9697c3837e825ab7a14bc5710009052b9",
    "Table_attach_select_data.json": "f09616d0c3e983de1e37cab5a815f1ba40b038af3f20da9eaeaeaf40f55ce50d",
}


class DualAmmoError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise DualAmmoError(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(name: str) -> dict:
    path = JSON_DIR / name
    return json.loads(path.read_text(encoding="utf-8-sig"))


def asset_sha(name: str) -> str:
    return sha256_file(JSON_DIR / name)


def type_name(node) -> str:
    if not isinstance(node, dict):
        return ""
    return node.get("$type", "").split(",")[0].split(".")[-1]


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def property_key(name: str) -> str:
    return PROPERTY_SUFFIX.sub("", str(name))


def parse_number(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip().lstrip("+")
        try:
            return int(text)
        except ValueError:
            return float(text)
    raise DualAmmoError(f"not a number: {value!r}")


def scalar(prop: dict):
    if "BytePropertyData" in prop.get("$type", ""):
        return prop.get("EnumValue")
    return prop.get("Value", prop.get("CultureInvariantString"))


def table_rows(asset: dict) -> list[dict]:
    exports = asset.get("Exports") or []
    require(len(exports) == 1, "expected exactly one data-table export")
    data = exports[0].get("Table", {}).get("Data")
    require(isinstance(data, list), "asset is not a data table")
    return data


def find_property(row: dict, key: str) -> dict:
    matches = [p for p in row.get("Value", []) if property_key(p.get("Name")) == key]
    require(len(matches) == 1, f"row {row.get('Name')!r}: expected one {key!r}")
    return matches[0]


def row_value(row: dict, key: str):
    return scalar(find_property(row, key))


def row_by_name(rows: list[dict], name: str) -> dict:
    for row in rows:
        if str(row.get("Name")) == str(name):
            return row
    raise DualAmmoError(f"missing table row {name!r}")


def enum_ordinals(asset: dict) -> dict[str, int]:
    names = asset["Exports"][0]["Enum"]["Names"]
    result = {}
    for item in names:
        member = item["Item1"].split("::")[-1]
        result[member] = int(item["Item2"])
    return result


def function_export(asset: dict, name: str) -> dict:
    for export in asset.get("Exports", []):
        if export.get("ObjectName") == name:
            require(type_name(export) == "FunctionExport", f"{name} is not a function")
            return export
    raise DualAmmoError(f"missing function {name}")


def import_name(asset: dict, stack_node: int) -> str | None:
    if not isinstance(stack_node, int) or stack_node >= 0:
        return None
    try:
        return asset["Imports"][-stack_node - 1]["ObjectName"]
    except (IndexError, KeyError):
        return None


def variable_name(node) -> str | None:
    try:
        return node["Variable"]["New"]["Path"][0]
    except (KeyError, TypeError, IndexError):
        pass
    try:
        return node["New"]["Path"][0]
    except (KeyError, TypeError, IndexError):
        return None


def assignment_key(function: dict, asset: dict, check: dict):
    """Return ``(ordinal, target)`` for an ``if gun_type != N goto target`` check."""
    expr = check.get("AssignmentExpression") or {}
    name = import_name(asset, expr.get("StackNode"))
    params = expr.get("Parameters") or []
    require(name == "NotEqual_ByteByte", f"unexpected guard call {name}")
    require(variable_name(params[0]) == "Gun_type_Emnu", "guard does not read Gun_type_Emnu")
    require(type_name(params[1]) == "EX_ByteConst", "guard constant is not a byte")
    return int(params[1]["Value"])


def is_gun_dispatch_check(node, asset: dict) -> bool:
    if type_name(node) != "EX_LetBool":
        return False
    expr = node.get("AssignmentExpression") or {}
    if import_name(asset, expr.get("StackNode")) != "NotEqual_ByteByte":
        return False
    params = expr.get("Parameters") or []
    return bool(params) and variable_name(params[0]) == "Gun_type_Emnu"


def is_ordinal_check(node, asset: dict) -> bool:
    """Any ``if <gun-type expression> != <byte>`` guard.

    The reload chains index the cached ``Gun_type_Emnu`` instance variable while
    ``check_ultra_ammo_by_weapon`` indexes the cached row's ``gun_type`` field.
    """
    if type_name(node) != "EX_LetBool":
        return False
    expr = node.get("AssignmentExpression") or {}
    if import_name(asset, expr.get("StackNode")) != "NotEqual_ByteByte":
        return False
    params = expr.get("Parameters") or []
    if len(params) < 2 or type_name(params[1]) != "EX_ByteConst":
        return False
    index_text = render(asset, params[0])
    return "gun_type" in index_text.casefold()


def ordinal_checks(asset: dict, code: list[dict]) -> list[dict]:
    checks = []
    index = 0
    while index + 1 < len(code):
        if is_ordinal_check(code[index], asset) and type_name(code[index + 1]) == "EX_JumpIfNot":
            checks.append({
                "index": index,
                "ordinal": int(code[index]["AssignmentExpression"]["Parameters"][1]["Value"]),
                "target": int(code[index + 1]["CodeOffset"]),
            })
            index += 2
        else:
            index += 1
    return checks


def dispatch_chain(asset: dict, pop_index: int) -> dict:
    """Validate and describe the ascending gun-type if-chain ending at *pop_index*."""
    code = asset["Exports"][0]["ScriptBytecode"]
    require(type_name(code[pop_index]) == "EX_PopExecutionFlow", "not a flow pop")
    checks = []
    index = pop_index - 2
    while index >= 0 and is_gun_dispatch_check(code[index], asset):
        jump = code[index + 1]
        require(type_name(jump) == "EX_JumpIfNot", "check is not followed by a jump")
        checks.append(
            {
                "index": index,
                "ordinal": assignment_key(asset, asset, code[index]),
                "target": int(jump["CodeOffset"]),
            }
        )
        index -= 2
    checks.reverse()
    require(checks, "no gun-type checks found")
    for left, right in zip(checks, checks[1:]):
        require(right["ordinal"] == left["ordinal"] + 1, "chain ordinals are not contiguous")
    return {"pop": pop_index, "checks": checks}


# ---------------------------------------------------------------------------
# Pseudo-code rendering (analysis only; no claims about exact VM offsets)
# ---------------------------------------------------------------------------


def _text_parts(script_text: dict) -> list[str]:
    out = []
    for key in (
        "LocalizedSource",
        "LocalizedKey",
        "LocalizedNamespace",
        "InvariantLiteralString",
        "LiteralString",
    ):
        value = script_text.get(key)
        if isinstance(value, dict) and isinstance(value.get("Value"), str):
            out.append(value["Value"])
        elif isinstance(value, str):
            out.append(value)
    return out


def render(asset: dict, node, depth: int = 0) -> str:
    kind = type_name(node)
    if kind in ("EX_LocalVariable", "EX_LocalOutVariable", "EX_InstanceVariable"):
        return variable_name(node) or "?"
    if kind in ("EX_IntConst", "EX_ByteConst", "EX_FloatConst"):
        return str(node.get("Value"))
    if kind in ("EX_NameConst", "EX_StringConst"):
        return json.dumps(node.get("Value"), ensure_ascii=False)
    if kind == "EX_True":
        return "true"
    if kind == "EX_False":
        return "false"
    if kind in ("EX_NoObject", "EX_Nothing"):
        return "none"
    if kind == "EX_Self":
        return "self"
    if kind in (
        "EX_CallMath",
        "EX_FinalFunction",
        "EX_LocalFinalFunction",
        "EX_LocalVirtualFunction",
        "EX_VirtualFunction",
    ):
        name = import_name(asset, node.get("StackNode")) or node.get("VirtualFunctionName") or "call"
        args = ", ".join(render(asset, arg, depth + 1) for arg in node.get("Parameters", []))
        return f"{name}({args})"
    if kind in ("EX_LetBool", "EX_LetObj"):
        return (
            f"{render(asset, node['VariableExpression'], depth + 1)} := "
            f"{render(asset, node['AssignmentExpression'], depth + 1)}"
        )
    if kind == "EX_Let":
        return f"let {render(asset, node['Variable'], depth + 1)} := {render(asset, node['Expression'], depth + 1)}"
    if kind == "EX_JumpIfNot":
        return f"if !({render(asset, node['BooleanExpression'], depth + 1)}) goto {node['CodeOffset']}"
    if kind == "EX_Jump":
        return f"goto {node['CodeOffset']}"
    if kind == "EX_PopExecutionFlow":
        return "pop"
    if kind == "EX_PopExecutionFlowIfNot":
        return f"if !({render(asset, node['BooleanExpression'], depth + 1)}) pop"
    if kind == "EX_PushExecutionFlow":
        return f"push {node['PushingAddress']}"
    if kind == "EX_Context":
        return f"{render(asset, node['ObjectExpression'], depth + 1)}.{render(asset, node['ContextExpression'], depth + 1)}"
    if kind == "EX_SwitchValue":
        cases = ", ".join(
            f"{render(asset, c['CaseIndexValueTerm'], depth + 1)} => {render(asset, c['CaseTerm'], depth + 1)}"
            for c in node.get("Cases", [])
        )
        return (
            f"switch({render(asset, node['IndexTerm'], depth + 1)}) [{cases}] "
            f"default {render(asset, node['DefaultTerm'], depth + 1)}"
        )
    if kind == "EX_DynamicCast":
        return f"cast({render(asset, node['Target'], depth + 1)})"
    if kind == "EX_StructMemberContext":
        return f"{render(asset, node['StructExpression'], depth + 1)}.{variable_name(node['StructMemberExpression']) or '?'}"
    if kind == "EX_SetArray":
        return f"setarray {render(asset, node['AssigningProperty'], depth + 1)}"
    if kind == "EX_Return":
        return f"return {render(asset, node['ReturnExpression'], depth + 1)}"
    if kind == "EX_TextConst":
        return "text(" + "|".join(_text_parts(node.get("Value", {}))) + ")"
    return kind


def render_function(asset: dict, name: str, start: int = 0, stop: int | None = None) -> list[str]:
    code = function_export(asset, name)["ScriptBytecode"]
    stop = len(code) if stop is None else stop
    return [f"{i:5d} {render(asset, code[i])}" for i in range(start, stop)]


# ---------------------------------------------------------------------------
# VM byte sizes
# ---------------------------------------------------------------------------
# Calibrated against the preserved function exports: this model reproduces the
# declared ``ScriptBytecodeSize`` for 1658 / 1710 functions in Player_BP_Child
# and exactly for the relocation sites used by the alias transform
# (LetBool + JumpIfNot + Pop = 46 bytes, matching the PTRD r-work's arithmetic).
# It is deliberately NOT used to claim exact addresses inside the ubergraph,
# where residual FScriptText sizing leaves the total short of declaration.

SIZES = {
    "EX_CallMath": 10,
    "EX_FinalFunction": 10,
    "EX_LocalFinalFunction": 10,
    "EX_LocalVirtualFunction": 14,
    "EX_VirtualFunction": 14,
    "EX_LetBool": 1,
    "EX_LetObj": 1,
    "EX_Let": 9,
    "EX_LetValueOnPersistentFrame": 9,
    "EX_Context": 13,
    "EX_DynamicCast": 9,
    "EX_StructMemberContext": 9,
    "EX_SetArray": 6,
    "EX_SetMap": 6,
    "EX_JumpIfNot": 5,
    "EX_PopExecutionFlowIfNot": 1,
    "EX_StructConst": 10,
    "EX_SwitchValue": 7,
    "EX_StringConst": 2,
    # The opcode is followed by a null-terminated UTF-16 sequence.
    "EX_UnicodeStringConst": 1,
    "EX_TextConst": 0,
    "EX_Return": 1,
    "EX_BindDelegate": 13,
    "EX_AddMulticastDelegate": 1,
    "EX_ComputedJump": 1,
    "EX_PrimitiveCast": 3,
    "EX_ObjToInterfaceCast": 9,
    "EX_MetaCast": 9,
    "EX_InterfaceContext": 1,
    "EX_LocalVariable": 9,
    "EX_LocalOutVariable": 9,
    "EX_InstanceVariable": 9,
    "EX_ByteConst": 2,
    "EX_FloatConst": 5,
    "EX_IntConst": 5,
    "EX_ObjectConst": 9,
    "EX_NameConst": 13,
    "EX_Jump": 5,
    "EX_True": 1,
    "EX_False": 1,
    "EX_Self": 1,
    "EX_PopExecutionFlow": 1,
    "EX_Nothing": 1,
    "EX_PushExecutionFlow": 5,
    "EX_EndOfScript": 1,
    "EX_SkipOffsetConst": 5,
    "EX_NoObject": 1,
    "EX_VectorConst": 13,
    "EX_RotationConst": 13,
}


def _fstring_size(text) -> int:
    if not isinstance(text, str):
        return 5
    if any(ord(ch) > 0xFF for ch in text):
        return 4 + 2 * (len(text) + 1)
    return 4 + len(text) + 1


def vm_size(node, asset: dict | None = None, *, native_text: bool = False) -> int:
    kind = type_name(node)
    require(kind in SIZES, f"unknown expression kind {kind}")
    if native_text and kind == "EX_StringConst":
        value = node.get("Value")
        require(isinstance(value, str) and "\0" not in value, "invalid ANSI VM string")
        try:
            return 2 + len(value.encode("latin-1"))
        except UnicodeEncodeError as exc:
            raise DualAmmoError("non-ANSI EX_StringConst") from exc
    if native_text and kind == "EX_TextConst":
        text = node.get("Value") or {}
        fields = {
            "Empty": (),
            "LocalizedText": ("LocalizedSource", "LocalizedKey", "LocalizedNamespace"),
            "InvariantText": ("InvariantLiteralString",),
            "LiteralString": ("LiteralString",),
        }
        literal = text.get("TextLiteralType")
        require(literal in fields, f"unsupported native text literal {literal!r}")
        children = [text.get(key) for key in fields[literal]]
        require(all(type_name(child) in ("EX_StringConst", "EX_UnicodeStringConst")
                    for child in children), "invalid native text operand")
        return 2 + sum(vm_size(child, asset, native_text=True) for child in children)
    total = SIZES[kind]
    if kind in ("EX_CallMath", "EX_FinalFunction", "EX_LocalFinalFunction",
                "EX_LocalVirtualFunction", "EX_VirtualFunction"):
        total += sum(vm_size(arg, asset, native_text=native_text) for arg in node.get("Parameters", []))
    elif kind in ("EX_LetBool", "EX_LetObj"):
        total += vm_size(node["VariableExpression"], asset, native_text=native_text) + vm_size(node["AssignmentExpression"], asset, native_text=native_text)
    elif kind == "EX_Let":
        total += vm_size(node["Variable"], asset, native_text=native_text) + vm_size(node["Expression"], asset, native_text=native_text)
    elif kind == "EX_LetValueOnPersistentFrame":
        total += vm_size(node["AssignmentExpression"], asset, native_text=native_text)
    elif kind == "EX_Context":
        total += vm_size(node["ObjectExpression"], asset, native_text=native_text) + vm_size(node["ContextExpression"], asset, native_text=native_text)
    elif kind == "EX_DynamicCast":
        total += vm_size(node["Target"], asset, native_text=native_text)
    elif kind == "EX_StructMemberContext":
        total += vm_size(node["StructExpression"], asset, native_text=native_text)
    elif kind == "EX_SetArray":
        total += vm_size(node["AssigningProperty"], asset, native_text=native_text) + sum(
            vm_size(item, asset, native_text=native_text) for item in node.get("Elements", [])
        )
    elif kind == "EX_SetMap":
        total += vm_size(node["MapProperty"], asset, native_text=native_text) + sum(
            vm_size(item, asset, native_text=native_text) for item in node.get("Elements", [])
        )
    elif kind in ("EX_JumpIfNot", "EX_PopExecutionFlowIfNot"):
        total += vm_size(node["BooleanExpression"], asset, native_text=native_text)
    elif kind == "EX_StructConst":
        total += sum(vm_size(item, asset, native_text=native_text) for item in node.get("Value", []))
    elif kind == "EX_SwitchValue":
        total += vm_size(node["IndexTerm"], asset, native_text=native_text) + vm_size(node["DefaultTerm"], asset, native_text=native_text)
        total += sum(
            4 + vm_size(case["CaseIndexValueTerm"], asset, native_text=native_text) + vm_size(case["CaseTerm"], asset, native_text=native_text)
            for case in node.get("Cases", [])
        )
    elif kind == "EX_StringConst":
        total += _fstring_size(node.get("Value"))
    elif kind == "EX_UnicodeStringConst":
        total += len(node.get("Value", "").encode("utf-16-le")) + 2
    elif kind == "EX_TextConst":
        total += sum(_fstring_size(part) for part in _text_parts(node.get("Value", {})))
    elif kind == "EX_Return":
        total += vm_size(node["ReturnExpression"], asset, native_text=native_text)
    elif kind == "EX_BindDelegate":
        total += vm_size(node["Delegate"], asset, native_text=native_text) + vm_size(node["ObjectTerm"], asset, native_text=native_text)
    elif kind == "EX_AddMulticastDelegate":
        total += vm_size(node["Delegate"], asset, native_text=native_text) + vm_size(node["DelegateToAdd"], asset, native_text=native_text)
    elif kind == "EX_ComputedJump":
        total += vm_size(node["CodeOffsetExpression"], asset, native_text=native_text)
    elif kind == "EX_PrimitiveCast":
        total += vm_size(node["Target"], asset, native_text=native_text)
    elif kind in ("EX_ObjToInterfaceCast", "EX_MetaCast"):
        total += vm_size(node["Target"], asset, native_text=native_text)
    elif kind == "EX_InterfaceContext":
        total += vm_size(node["InterfaceValue"], asset, native_text=native_text)
    return total


# ---------------------------------------------------------------------------
# Function-local offset calibration
# ---------------------------------------------------------------------------
# A handful of expression kinds still carry uncertain operand widths (notably
# FScriptText).  For a single function we can pin them down by requiring both
# (a) the total matches ``ScriptBytecodeSize`` and (b) every jump target lands
# on a statement boundary.  The alias transform only needs offsets for
# ``check_ultra_ammo_by_weapon``, which this resolves exactly.

UNCERTAIN_DELTAS = {
    "EX_SetArray": (-4, 0, 4),
    "EX_StructConst": (-4, 0, 4, 8),
    "EX_StringConst": (-2, 0, 2),
    "EX_UnicodeStringConst": (-4, 0, 4),
    "EX_TextConst": (-8, -4, 0, 4),
    "EX_PrimitiveCast": (-4, -1, 0, 4),
    "EX_BindDelegate": (-4, 0),
    "EX_AddMulticastDelegate": (0, 4),
    "EX_Context": (-4, 0, 1, 4),
    "EX_NameConst": (-4, 0, 4),
    "EX_VectorConst": (-4, 0, 4),
    "EX_RotationConst": (-4, 0, 4),
    "EX_ObjectConst": (-4, 0, 4),
    "EX_DynamicCast": (-4, 0, 4),
    "EX_ObjToInterfaceCast": (-4, 0, 4),
    "EX_MetaCast": (-4, 0, 4),
    "EX_InterfaceContext": (-4, 0, 4),
    "EX_PopExecutionFlowIfNot": (0, 4),
    "EX_NoObject": (0, 4),
    "EX_StructMemberContext": (0, 4),
}


def _count_kinds(value, counts: dict) -> None:
    if isinstance(value, dict):
        if "$type" in value:
            counts[type_name(value)] = counts.get(type_name(value), 0) + 1
        for child in value.values():
            _count_kinds(child, counts)
    elif isinstance(value, list):
        for child in value:
            _count_kinds(child, counts)


def native_text_offsets(asset: dict, function: dict) -> dict:
    """Measure UE4 VM text operands without fitting per-opcode residuals.

    Unknown text literal forms are rejected. Targets count top-level jumps and
    execution-flow pushes; a target at the byte past EndOfScript is invalid.
    """
    prefix = [0]
    code = function["ScriptBytecode"]
    for node in code:
        prefix.append(prefix[-1] + vm_size(node, asset, native_text=True))
    targets = [node[field] for node in code
               for field in ("CodeOffset", "PushingAddress") if field in node]
    addresses = set(prefix[:-1])
    return {"prefix": prefix, "deltas": {},
            "resolvedTargets": sum(target in addresses for target in targets),
            "targetCount": len(targets),
            "exact": prefix[-1] == function["ScriptBytecodeSize"]}


def calibrated_offsets(asset: dict, function: dict) -> dict:
    code = function["ScriptBytecode"]
    declared = function["ScriptBytecodeSize"]
    counts: dict[str, int] = {}
    for node in code:
        _count_kinds(node, counts)
    knobs = [kind for kind in UNCERTAIN_DELTAS if counts.get(kind)]
    base_total = sum(vm_size(node, asset) for node in code)
    delta = declared - base_total
    targets = [int(node["CodeOffset"]) for node in code if "CodeOffset" in node]

    if len(knobs) > 6:
        # Too many coupled unknowns for a brute-force fit; report the base model.
        prefix = [0]
        for node in code:
            prefix.append(prefix[-1] + vm_size(node, asset))
        addresses = set(prefix)
        return {"prefix": prefix, "deltas": {}, "resolvedTargets": sum(target in addresses for target in targets),
                "targetCount": len(targets), "exact": base_total == declared}

    best = None
    for combo in _delta_combos(knobs, delta, counts):
        sizes = [_delta_size(node, combo) for node in code]
        prefix = [0]
        for size in sizes:
            prefix.append(prefix[-1] + size)
        if prefix[-1] != declared:
            continue
        addresses = set(prefix)
        resolved = sum(target in addresses for target in targets)
        cost = sum(1 for value in combo.values() if value)
        score = (resolved, -cost)
        if best is None or score > best[0]:
            best = (score, {"prefix": prefix, "deltas": combo,
                            "resolvedTargets": resolved, "targetCount": len(targets),
                            "exact": True})
    if best is None:
        prefix = [0]
        for node in code:
            prefix.append(prefix[-1] + vm_size(node, asset))
        return {"prefix": prefix, "deltas": {}, "resolvedTargets": 0,
                "targetCount": len(targets), "exact": base_total == declared}
    return best[1]


def _delta_combos(kinds, total_delta, counts, prefix_sum=0, chosen=None):
    chosen = {} if chosen is None else chosen
    if not kinds:
        if prefix_sum == total_delta:
            yield dict(chosen)
        return
    kind, rest = kinds[0], kinds[1:]
    for value in UNCERTAIN_DELTAS[kind]:
        contribution = value * counts[kind]
        chosen[kind] = value
        yield from _delta_combos(rest, total_delta, counts,
                                 prefix_sum + contribution, chosen)
        del chosen[kind]


def _delta_size(node, combo) -> int:
    kind = type_name(node)
    total = SIZES[kind] + combo.get(kind, 0)
    child_nodes = []
    if kind in ("EX_CallMath", "EX_FinalFunction", "EX_LocalFinalFunction",
                "EX_LocalVirtualFunction", "EX_VirtualFunction"):
        child_nodes = node.get("Parameters", [])
    elif kind in ("EX_LetBool", "EX_LetObj"):
        child_nodes = [node["VariableExpression"], node["AssignmentExpression"]]
    elif kind == "EX_Let":
        child_nodes = [node["Variable"], node["Expression"]]
    elif kind == "EX_LetValueOnPersistentFrame":
        child_nodes = [node["AssignmentExpression"]]
    elif kind == "EX_Context":
        child_nodes = [node["ObjectExpression"], node["ContextExpression"]]
    elif kind in ("EX_DynamicCast", "EX_ObjToInterfaceCast", "EX_MetaCast"):
        child_nodes = [node["Target"]]
    elif kind == "EX_StructMemberContext":
        child_nodes = [node["StructExpression"]]
    elif kind == "EX_SetArray":
        child_nodes = [node["AssigningProperty"], *node.get("Elements", [])]
    elif kind in ("EX_JumpIfNot", "EX_PopExecutionFlowIfNot"):
        child_nodes = [node["BooleanExpression"]]
    elif kind == "EX_StructConst":
        child_nodes = node.get("Value", [])
    elif kind == "EX_SwitchValue":
        child_nodes = [node["IndexTerm"], node["DefaultTerm"]]
        for case in node.get("Cases", []):
            total += 4
            child_nodes.extend([case["CaseIndexValueTerm"], case["CaseTerm"]])
    elif kind == "EX_Return":
        child_nodes = [node["ReturnExpression"]]
    elif kind == "EX_BindDelegate":
        child_nodes = [node["Delegate"], node["ObjectTerm"]]
    elif kind == "EX_AddMulticastDelegate":
        child_nodes = [node["Delegate"], node["DelegateToAdd"]]
    elif kind == "EX_ComputedJump":
        child_nodes = [node["CodeOffsetExpression"]]
    elif kind == "EX_PrimitiveCast":
        child_nodes = [node["Target"]]
    elif kind == "EX_InterfaceContext":
        child_nodes = [node["InterfaceValue"]]
    total += sum(_delta_size(child, combo) for child in child_nodes)
    if kind == "EX_StringConst":
        total += _fstring_size(node.get("Value"))
    elif kind == "EX_UnicodeStringConst":
        total += len(node.get("Value", "").encode("utf-16-le")) + 2
    elif kind == "EX_TextConst":
        total += sum(_fstring_size(part) for part in _text_parts(node.get("Value", {})))
    return total


# ---------------------------------------------------------------------------
# Original Pak access (read-only)
# ---------------------------------------------------------------------------

def _manager_import():
    manager = str(ROOT / "manager")
    if manager not in sys.path:
        sys.path.insert(0, manager)
    from g2mod_manager.pak import Repak  # noqa: WPS433
    from g2mod_manager.uassetgui import UAssetGui  # noqa: WPS433

    return Repak, UAssetGui


def extract_entry(package: str, extension: str, destination: Path) -> Path:
    Repak, _ = _manager_import()
    if not PAK.is_file():
        raise DualAmmoError(f"base Pak missing: {PAK}")
    payload = Repak(REPAK).get(PAK, f"{package}.{extension}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return destination


def uasset_to_json(uasset: Path, destination: Path) -> Path:
    _, UAssetGui = _manager_import()
    UAssetGui(UASSETGUI).to_json(uasset, destination)
    return destination


def uasset_from_json(json_path: Path, uasset: Path) -> Path:
    _, UAssetGui = _manager_import()
    UAssetGui(UASSETGUI).from_json(json_path, uasset)
    return uasset


def run_command(command: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(command, check=False, capture_output=True, timeout=timeout)


def clone(value):
    return copy.deepcopy(value)
