"""Shared helpers for the R7 Agent F merged cooked overlay.

This module never writes outside build/ReleaseProbe/R7/agent_f/.  It wraps the
pinned UAssetGUI/repak binaries and provides the row/switch surgery primitives
used by the builder.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_F = ROOT / "build/ReleaseProbe/R7/agent_f"
R29_STAGING = ROOT / "build/ptrd-release/G2_PTRD41_r29_P"
R29_PAK = ROOT / "dist/PTRD41/G2_PTRD41_r29_P.pak"
R29_MANIFEST = ROOT / "dist/PTRD41/G2_PTRD41_r29_P.manifest.json"
AC_PAK = ROOT / "tests/PTRDGame/G2_depart/Content/Paks/G2Mods_P.pak"
BASE_PAK_LIST = ROOT / "build/scratch/base_pak_list.txt"
ORIGINAL_JSON = ROOT / "research/PTRD/json"
B_DELTA_PATH = ROOT / "mods/large_heavy_pistol/asset_delta.json"
C_DELTA_PATH = ROOT / "mods/huge_smg_drum/asset_delta.json"
PTRD_DELTA_PATH = ROOT / "mods/ptrd_sdk/asset_delta.json"
B_BUILD_REPORT = ROOT / "build/ReleaseProbe/R7/agent_b/build-report.json"
C_MANIFEST = ROOT / "build/ReleaseProbe/R7/agent_c/manifest.json"
D_MERGE_REPORT = ROOT / "build/ReleaseProbe/R7/agent_d/merge/r7-merge-report.json"
D_UI_REPORT = ROOT / "build/ReleaseProbe/R7/agent_d/ui/ui-apply-report.json"
GUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"

B_ENUM_MEMBER = "NewEnumerator10"
B_GUN_TYPE = "00_gun_type::NewEnumerator10"
B_GUN_TYPE_ORDINAL = 11
B_DATA_ROW = "11"
B_SELECT_ROW = "12"
B_SCALE_ROW = "11"
B_HAND_ROW = "11"
B_BULLET_ROW = "11"
B_PICKER_ROW = 8
B_ATTACH_SELECT_ROWS = tuple(str(n) for n in range(81, 89))
PTRD_GUN_TYPE_ORDINAL = 13
PTRD_DATA_ROW = "10"
PTRD_SELECT_ROW = "11"
C_ATTACH_ROW = "130"
C_PICKER_ROW = "29"
C_GRIP_ROW = "130"

B_TEXT_NAMESPACE = "G2Mods.LargeHeavyPistol"
B_GUN_NAME_CN = "更大的重型手枪"
B_GUN_NAME_EN = "Larger Heavy Pistol"

PROP_SUFFIX = re.compile(r"_\d+_[0-9A-F]{32}$")
UASSET_TIMEOUT = 900


class MergeError(RuntimeError):
    """Fail-closed merge/build failure."""


def require(condition, message):
    if not condition:
        raise MergeError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dump_json(value, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def dump_json_compact(value, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")


def run(command, *, timeout=UASSET_TIMEOUT, binary=False, env=None):
    environment = None
    if env:
        environment = {**os.environ, **env}
    completed = subprocess.run(
        [str(part) for part in command],
        check=False,
        capture_output=True,
        timeout=timeout,
        env=environment,
    )
    if completed.returncode != 0:
        raise MergeError(
            "command failed ({code}): {cmd}\nstdout={out}\nstderr={err}".format(
                code=completed.returncode,
                cmd=" ".join(str(part) for part in command),
                out=completed.stdout.decode("utf-8", "replace")[-4000:],
                err=completed.stderr.decode("utf-8", "replace")[-4000:],
            )
        )
    return completed.stdout if binary else completed.stdout.decode("utf-8", "replace")


def gui_to_json(uasset: Path, out_json: Path) -> dict:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    run([GUI, "tojson", uasset, out_json, "VER_UE4_27"])
    require(out_json.is_file(), f"UAssetGUI produced no JSON for {uasset}")
    return load_json(out_json)


def gui_from_json(source_json: Path, uasset: Path) -> None:
    uasset.parent.mkdir(parents=True, exist_ok=True)
    run([GUI, "fromjson", source_json, uasset])


def repak(*args, binary=False):
    # repak compresses entries in rayon worker completion order; one worker
    # makes the Pak index and member layout byte-deterministic.
    return run([REPAK, *args], timeout=1800, binary=binary,
               env={"RAYON_NUM_THREADS": "1"})


# ---------------------------------------------------------------------------
# DataTable rows
# ---------------------------------------------------------------------------


def property_key(name: str) -> str:
    return PROP_SUFFIX.sub("", str(name))


def table_rows(asset: dict) -> list[dict]:
    exports = asset.get("Exports") or []
    require(len(exports) == 1, f"expected one table export, found {len(exports)}")
    table = exports[0].get("Table")
    require(isinstance(table, dict) and isinstance(table.get("Data"), list),
            "asset is not a data table")
    return table["Data"]


def find_row(rows: list[dict], name: str) -> dict | None:
    matches = [row for row in rows if row.get("Name") == str(name)]
    require(len(matches) <= 1, f"duplicate table row {name}")
    return matches[0] if matches else None


def require_row(rows: list[dict], name: str) -> dict:
    row = find_row(rows, name)
    require(row is not None, f"missing table row {name}")
    return row


def find_property(row: dict, name: str) -> dict:
    matches = [prop for prop in row.get("Value") or []
               if property_key(prop.get("Name", "")) == name]
    require(len(matches) == 1,
            f"row {row.get('Name')!r}: expected one {name!r}, found {len(matches)}")
    return matches[0]


def scalar(prop: dict):
    if "BytePropertyData" in prop.get("$type", ""):
        return prop.get("EnumValue")
    return prop.get("Value")


def row_value(row: dict, name: str):
    return scalar(find_property(row, name))


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", float(value)))[0]


def set_number(row: dict, name: str, value) -> None:
    prop = find_property(row, name)
    kind = prop.get("$type", "")
    if "FloatPropertyData" in kind:
        prop["Value"] = f32(value)
    elif "IntPropertyData" in kind:
        prop["Value"] = int(round(value))
    elif "BoolPropertyData" in kind:
        prop["Value"] = bool(value)
    else:
        raise MergeError(f"row {row.get('Name')!r}: {name!r} is not numeric ({kind})")


def set_enum(row: dict, name: str, value: str) -> None:
    prop = find_property(row, name)
    require("BytePropertyData" in prop.get("$type", ""),
            f"row {row.get('Name')!r}: {name!r} is not an enum")
    prop["EnumValue"] = value


def set_text(row: dict, name: str, text: str, key: str, namespace: str) -> None:
    prop = find_property(row, name)
    require("TextPropertyData" in prop.get("$type", ""),
            f"row {row.get('Name')!r}: {name!r} is not text")
    prop["CultureInvariantString"] = text
    prop["Namespace"] = namespace
    prop["Value"] = key


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from all_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from all_strings(child)


def add_missing_names(baseline: dict, patched: dict) -> list[str]:
    known = set(all_strings(baseline))
    added = []
    for value in sorted(set(all_strings(patched)) - known):
        if value and len(value) < 1024 and value not in patched.setdefault("NameMap", []):
            patched["NameMap"].append(value)
            added.append(value)
    return added


def clone_row(donor: dict, name: str) -> dict:
    clone = copy.deepcopy(donor)
    clone["Name"] = str(name)
    return clone


def apply_typed_value(row: dict, name: str, value) -> None:
    if isinstance(value, dict):
        if "enum" in value:
            set_enum(row, name, value["enum"])
            return
        if "text" in value:
            set_text(row, name, value["text"], value["key"], B_TEXT_NAMESPACE)
            return
        raise MergeError(f"unsupported typed value for {name!r}")
    set_number(row, name, value)


def vector_of(row: dict, name: str) -> dict:
    prop = find_property(row, name)
    vectors = [node for node in walk(prop)
               if isinstance(node, dict) and {"X", "Y", "Z"} <= set(node)]
    require(vectors, f"row {row.get('Name')!r}: no vector for {name!r}")
    return vectors[-1]


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


# ---------------------------------------------------------------------------
# Kismet switch helpers
# ---------------------------------------------------------------------------


def type_name(value) -> str:
    return (value or {}).get("$type", "").split(",")[0].split(".")[-1]


def function_export(asset: dict, name: str) -> dict:
    for export in asset.get("Exports", []):
        if export.get("ObjectName") == name:
            require(type_name(export) == "FunctionExport", f"{name} is not a function")
            return export
    raise MergeError(f"missing function {name}")


def named_export(asset: dict, name: str) -> dict:
    for export in asset.get("Exports", []):
        if export.get("ObjectName") == name:
            return export
    raise MergeError(f"missing export {name}")


def property_value(export: dict, name: str):
    for prop in export.get("Data") or []:
        if prop.get("Name") == name:
            return prop.get("Value")
    raise MergeError(f"{export.get('ObjectName')}: missing property {name}")


def switches_in(value) -> list[dict]:
    return [node for node in walk(value) if type_name(node) == "EX_SwitchValue"]


def switch_cases(switch: dict) -> dict[int, dict]:
    result = {}
    for case in switch.get("Cases") or []:
        index = case["CaseIndexValueTerm"].get("Value")
        require(isinstance(index, int), "non-integer switch case")
        result[index] = case
    return result


def var_name(term) -> str | None:
    variable = (term or {}).get("Variable") or {}
    pointer = variable.get("New") or {}
    path = pointer.get("Path")
    return path[0] if path else None


def top_level_assignment(function: dict, variable: str) -> dict:
    matches = [node for node in function.get("ScriptBytecode") or []
               if type_name(node) == "EX_Let"
               and var_name(node.get("Variable")) == variable]
    require(len(matches) == 1,
            f"{function.get('ObjectName')}: expected one assignment for {variable}, "
            f"found {len(matches)}")
    return matches[0]


def case_constant(function: dict, switch: dict, index: int) -> dict:
    cases = switch_cases(switch)
    require(index in cases, f"switch has no case {index}")
    target = var_name(cases[index].get("CaseTerm"))
    require(target is not None, f"case {index} is not a variable")
    assignment = top_level_assignment(function, target)
    require(type_name(assignment.get("Expression")) in ("EX_IntConst", "EX_ByteConst"),
            f"case {index} is not a constant assignment")
    return assignment["Expression"]


def set_case_constant(function: dict, switch: dict, index: int, value: int,
                      expected: int = 0) -> None:
    constant = case_constant(function, switch, index)
    require(constant.get("Value") == expected,
            f"case {index} baseline is {constant.get('Value')!r}, expected {expected!r}")
    constant["Value"] = value


def reindex_case(function: dict, switch: dict, old_index: int, new_index: int,
                 value: int, expected: int = 0) -> None:
    cases = switch_cases(switch)
    require(old_index in cases, f"cannot reindex missing case {old_index}")
    require(new_index not in cases, f"case {new_index} already exists")
    constant = case_constant(function, switch, old_index)
    require(constant.get("Value") == expected,
            f"case {old_index} baseline is {constant.get('Value')!r}, expected {expected!r}")
    constant["Value"] = value
    cases[old_index]["CaseIndexValueTerm"]["Value"] = new_index


def alias_case_term(switch: dict, target_index: int, donor_index: int) -> None:
    cases = switch_cases(switch)
    require(target_index in cases and donor_index in cases,
            f"switch lacks case {target_index} or donor {donor_index}")
    cases[target_index]["CaseTerm"] = copy.deepcopy(cases[donor_index]["CaseTerm"])


def evaluate_mapping(function: dict, argument: int) -> int:
    assignments: dict[str, int] = {}

    def variable(expr) -> str:
        if "New" in expr and isinstance(expr["New"], dict):
            return expr["New"]["Path"][0]
        if expr.get("Variable") and "New" in expr["Variable"]:
            return expr["Variable"]["New"]["Path"][0]
        raise MergeError(f"unsupported variable pointer: {expr!r}")

    def evaluate(expr) -> int:
        kind = type_name(expr)
        if kind in ("EX_IntConst", "EX_ByteConst"):
            return int(expr["Value"])
        if kind == "EX_IntZero":
            return 0
        if kind == "EX_IntOne":
            return 1
        if kind in ("EX_LocalVariable", "EX_LocalOutVariable", "EX_InstanceVariable"):
            return assignments.get(variable(expr), 0)
        if kind in ("EX_SwitchValue", "EX_SwitchInteger"):
            index = evaluate(expr["IndexTerm"])
            for case in expr.get("Cases", []):
                if evaluate(case["CaseIndexValueTerm"]) == index:
                    return evaluate(case["CaseTerm"])
            return evaluate(expr["DefaultTerm"])
        raise MergeError(f"unsupported mapping opcode {kind}")

    bytecode = function.get("ScriptBytecode") or []
    parameters = function.get("LoadedProperties") or []
    inputs = [prop["Name"] for prop in parameters
              if "CPF_Parm" in prop.get("PropertyFlags", "")
              and "CPF_OutParm" not in prop.get("PropertyFlags", "")]
    outputs = [prop["Name"] for prop in parameters
               if "CPF_OutParm" in prop.get("PropertyFlags", "")]
    input_name = inputs[0] if inputs else "weapon_current"
    output_name = outputs[0] if outputs else None
    assignments[input_name] = argument
    for node in bytecode:
        if type_name(node) == "EX_Let":
            assignments[variable(node["Variable"])] = evaluate(node["Expression"])
    return assignments.get(output_name, 0) if output_name else 0


def find_switch_by_case_vars(function: dict, target_var: str, donor_var: str,
                             case_count: int | None = None) -> list[dict]:
    matches = []
    for switch in switches_in(function.get("ScriptBytecode")):
        if case_count is not None and len(switch.get("Cases") or []) != case_count:
            continue
        cases = switch_cases(switch)
        if 11 not in cases or 3 not in cases:
            continue
        if var_name(cases[11].get("CaseTerm")) == target_var \
                and var_name(cases[3].get("CaseTerm")) == donor_var:
            matches.append(switch)
    return matches


def find_switch_by_donor(function: dict, donor_var: str,
                         case_count: int | None = None) -> list[dict]:
    matches = []
    for switch in switches_in(function.get("ScriptBytecode")):
        if case_count is not None and len(switch.get("Cases") or []) != case_count:
            continue
        cases = switch_cases(switch)
        if 3 not in cases:
            continue
        if var_name(cases[3].get("CaseTerm")) == donor_var:
            matches.append(switch)
    return matches


def apply_forward_mapping(asset: dict, function_name: str, case_index: int,
                          data_row: int) -> dict:
    function = function_export(asset, function_name)
    switches = switches_in(function.get("ScriptBytecode"))
    require(len(switches) == 1, f"{function_name}: expected one switch, found {len(switches)}")
    set_case_constant(function, switches[0], case_index, data_row)
    return function


def apply_loco_mapping(asset: dict, function_name: str, case_index: int,
                       select_row: int) -> dict:
    function = function_export(asset, function_name)
    switches = switches_in(function.get("ScriptBytecode"))
    require(len(switches) == 1, f"{function_name}: expected one switch, found {len(switches)}")
    set_case_constant(function, switches[0], case_index, select_row)
    return function


def apply_reverse_mapping(asset: dict, function_name: str, old_index: int,
                          new_index: int, gun_type: int) -> dict:
    function = function_export(asset, function_name)
    switches = switches_in(function.get("ScriptBytecode"))
    require(len(switches) == 1, f"{function_name}: expected one switch, found {len(switches)}")
    reindex_case(function, switches[0], old_index, new_index, gun_type)
    return function


def apply_case_alias(asset: dict, function_name: str, target_index: int,
                     donor_index: int, target_var: str | None = None,
                     donor_var: str | None = None, switches_expected: int | None = None):
    function = function_export(asset, function_name)
    if target_var is not None and donor_var is not None:
        switches = find_switch_by_case_vars(function, target_var, donor_var)
    else:
        switches = switches_in(function.get("ScriptBytecode"))
    if switches_expected is not None:
        require(len(switches) == switches_expected,
                f"{function_name}: expected {switches_expected} matching switches, "
                f"found {len(switches)}")
    require(switches, f"{function_name}: no matching switch")
    for switch in switches:
        alias_case_term(switch, target_index, donor_index)
    return switches


# ---------------------------------------------------------------------------
# Picker widget row clone (B8 from the PTRD B7 row)
# ---------------------------------------------------------------------------


def _collect_subtree(exports: list[dict], root_index: int, subtree: set[int]) -> None:
    if root_index in subtree:
        return
    subtree.add(root_index)
    for prop in exports[root_index - 1].get("Data", []):
        if prop.get("Name") == "Slots":
            for child in prop.get("Value", []):
                _collect_subtree(exports, child["Value"], subtree)
        if prop.get("Name") == "Content" and isinstance(prop.get("Value"), int) \
                and prop["Value"] > 0:
            _collect_subtree(exports, prop["Value"], subtree)


def clone_picker_row(asset: dict, *, new_row: int, select_row: int, display_cn: str,
                     display_en: str, handler: str, namespace: str,
                     donor_row: int = 7, expand_canvas: bool = True) -> dict:
    exports = asset["Exports"]
    class_export = next((export for export in exports
                         if type_name(export) == "ClassExport"), None)
    require(class_export is not None, "no ClassExport")
    template_name = f"CanvasPanel_B{donor_row}"
    template_root = next((index for index, export in enumerate(exports, 1)
                          if export.get("ObjectName") == template_name), None)
    require(template_root is not None, f"picker donor B{donor_row} missing")
    require(not any(export.get("ObjectName") == f"Button_B{new_row}" for export in exports),
            f"Button_B{new_row} already exists")
    require(not any(export.get("ObjectName") == f"CanvasPanel_B{new_row}" for export in exports),
            f"CanvasPanel_B{new_row} already exists")
    require(not any(export.get("ObjectName") == f"Button_info_{new_row}" for export in exports),
            f"Button_info_{new_row} already exists")
    require(not any(str(export.get("ObjectName")).startswith(
                        f"TextBlock_weapon_name_{new_row}_") for export in exports),
            f"TextBlock_weapon_name_{new_row}_* already exists")
    require(not any(export.get("ObjectName") == handler for export in exports),
            f"{handler} already exists")
    template_slot = property_value(exports[template_root - 1], "Slot")
    subtree: set[int] = set()
    _collect_subtree(exports, template_root, subtree)
    subtree.add(template_slot)
    remapping = {old: len(exports) + offset
                 for offset, old in enumerate(sorted(subtree), 1)}

    slot_object_name = exports[template_slot - 1]["ObjectName"]

    def rename(name: str) -> str:
        if name == slot_object_name:
            return f"VerticalBoxSlot_{new_row - 1}"
        return (str(name)
                .replace(f"B{donor_row}", f"B{new_row}")
                .replace(f"b{donor_row}", f"b{new_row}")
                .replace(f"_{donor_row}_", f"_{new_row}_")
                .replace(f"Button_info_{donor_row}", f"Button_info_{new_row}"))

    renamed = {exports[old - 1]["ObjectName"]: rename(exports[old - 1]["ObjectName"])
               for old in subtree}

    template_property = next((prop for prop in class_export.get("LoadedProperties", [])
                              if prop.get("Name") == f"Button_B{donor_row}"), None)
    require(template_property is not None,
            f"LoadedProperty Button_B{donor_row} missing")

    template_handler = next((export for export in exports
                             if "Button_B6" in str(export.get("ObjectName"))
                             and "OnButtonClicked" in str(export.get("ObjectName"))), None)
    require(template_handler is not None,
            "stock Button_B6 OnButtonClicked handler missing")

    binding_export = named_export(asset, "ComponentDelegateBinding_0")
    bindings = property_value(binding_export, "ComponentDelegateBindings")
    template_binding = next((item for item in bindings
                             if any(prop.get("Value") == template_handler.get("ObjectName")
                                    for prop in item.get("Value", []))), None)
    require(template_binding is not None, "B6 handler delegate binding missing")

    def remap(value):
        if isinstance(value, list):
            return [remap(child) for child in value]
        if not isinstance(value, dict):
            return renamed.get(value, value) if isinstance(value, str) else value
        result = {key: remap(child) for key, child in value.items()}
        if type_name(value) == "ObjectPropertyData":
            result["Value"] = remapping.get(value.get("Value"), value.get("Value"))
        for key in ("OuterIndex", "TemplateIndex", "ClassIndex", "SuperIndex"):
            if key in value:
                result[key] = remapping.get(value[key], value[key])
        for key in ("SerializationBeforeSerializationDependencies",
                    "CreateBeforeSerializationDependencies",
                    "SerializationBeforeCreateDependencies",
                    "CreateBeforeCreateDependencies"):
            if key in value:
                result[key] = [remapping.get(index, index) for index in value[key]]
        return result

    for old in sorted(subtree):
        clone = remap(copy.deepcopy(exports[old - 1]))
        object_name = clone.get("ObjectName", "")
        if object_name.startswith(f"TextBlock_weapon_name_{new_row}_"):
            for prop in clone.get("Data", []):
                if prop.get("Name") == "Text":
                    text = display_cn if object_name.endswith("_CN") else display_en
                    prop["CultureInvariantString"] = text
                    prop["Namespace"] = namespace
                    prop["Value"] = object_name
        if object_name == f"Button_info_{new_row}":
            visibility = copy.deepcopy(next(
                prop for export in exports for prop in export.get("Data", [])
                if prop.get("Name") == "Visibility"))
            visibility["Value"] = "ESlateVisibility::Collapsed"
            clone.setdefault("Data", []).append(visibility)
        exports.append(clone)
        asset.setdefault("DependsMap", []).append([])

    vertical_box = named_export(asset, "VerticalBox_88")
    slots = property_value(vertical_box, "Slots")
    new_slot = copy.deepcopy(slots[-1])
    new_slot["Name"] = str(len(slots))
    new_slot["Value"] = remapping[template_slot]
    slots.append(new_slot)
    vertical_box.setdefault("CreateBeforeSerializationDependencies", []).append(
        remapping[template_slot])

    panel_slot = property_value(vertical_box, "Slot")
    panel_height = next(node for node in walk(exports[panel_slot - 1].get("Data", []))
                        if node.get("Name") == "Bottom")
    # A scroll viewport keeps the stock background and all ancestor bounds.
    row_height = panel_height["Value"] / (len(slots) - 1) if expand_canvas else 0
    container = vertical_box
    resized: set[int] = set()
    while any(prop.get("Name") == "Slot" for prop in container.get("Data", [])):
        slot_index = property_value(container, "Slot")
        slot_export = exports[slot_index - 1]
        bottom = next(node for node in walk(slot_export.get("Data", []))
                      if node.get("Name") == "Bottom")
        bottom["Value"] += row_height
        resized.add(slot_index)
        container = exports[property_value(slot_export, "Parent") - 1]
    background = named_export(asset, "CanvasPanel_main")
    for slot_ref in property_value(background, "Slots"):
        if slot_ref.get("Value") not in resized:
            bottom = next(node for node in walk(exports[slot_ref["Value"] - 1].get("Data", []))
                          if node.get("Name") == "Bottom")
            bottom["Value"] += row_height

    button_property = copy.deepcopy(template_property)
    button_property["Name"] = f"Button_B{new_row}"
    class_export.setdefault("LoadedProperties", []).append(button_property)

    class_index = exports.index(class_export) + 1
    handler_export = copy.deepcopy(template_handler)
    handler_export["ObjectName"] = handler
    pointer = {
        "$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
        "New": {"$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI",
                "Path": ["weapon_slot_number"], "ResolvedOwner": class_index},
    }
    handler_export["ScriptBytecode"] = [
        {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_LocalVirtualFunction, UAssetAPI",
         "VirtualFunctionName": "apply_weapon_change",
         "Parameters": [
             {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_InstanceVariable, UAssetAPI",
              "Variable": pointer},
             {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_IntConst, UAssetAPI",
              "Value": select_row},
         ]},
        {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_Return, UAssetAPI",
         "ReturnExpression": {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_Nothing, UAssetAPI"}},
        {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_EndOfScript, UAssetAPI"},
    ]
    exports.append(handler_export)
    asset.setdefault("DependsMap", []).append([])
    handler_index = len(exports)
    class_export.setdefault("Children", []).insert(0, handler_index)
    class_export.setdefault("FuncMap", []).append([handler, handler_index])
    class_export.setdefault("CreateBeforeSerializationDependencies", []).append(handler_index)

    binding = copy.deepcopy(template_binding)
    for prop in binding.get("Value", []):
        if prop.get("Name") == "ComponentPropertyName":
            prop["Value"] = f"Button_B{new_row}"
        if prop.get("Name") == "FunctionNameToBind":
            prop["Value"] = handler
    bindings.append(binding)

    for name in [*renamed.values(), handler, "ESlateVisibility::Collapsed"]:
        if name and name not in asset.setdefault("NameMap", []):
            asset["NameMap"].append(name)

    return {
        "template": template_name,
        "clonedExports": len(subtree),
        "newRow": new_row,
        "handler": handler,
        "selectRow": select_row,
        "remapping": {str(key): value for key, value in remapping.items()},
        "verticalBoxSlots": len(slots),
    }


# ---------------------------------------------------------------------------
# Read-back verification
# ---------------------------------------------------------------------------


def verify_asset_readback(expected: dict, actual: dict) -> None:
    require(actual["Imports"] == expected["Imports"], "imports changed after cook")
    require(len(actual["Exports"]) == len(expected["Exports"]),
            "export count changed after cook")
    fields = ("ObjectName", "OuterIndex", "ClassIndex", "SuperIndex", "TemplateIndex",
              "Data", "Table", "Enum", "ScriptBytecode", "LoadedProperties", "FuncMap",
              "Children")
    for wanted, got in zip(expected["Exports"], actual["Exports"]):
        for key in fields:
            require(got.get(key) == wanted.get(key),
                    f"{wanted.get('ObjectName')}: {key} differs after cook")


def verify_blueprint_structure(asset: dict) -> dict:
    exports = asset.get("Exports") or []
    imports = asset.get("Imports") or []
    depends = asset.get("DependsMap")
    require(exports and isinstance(imports, list), "blueprint structure missing")
    require(isinstance(depends, list) and len(depends) == len(exports),
            "DependsMap length mismatch")
    valid = set(range(1, len(exports) + 1)) | set(range(-len(imports), 0))
    for position, export in enumerate(exports, 1):
        for key in ("OuterIndex", "TemplateIndex", "ClassIndex", "SuperIndex"):
            value = export.get(key)
            if isinstance(value, int) and value != 0:
                require(value in valid, f"{export.get('ObjectName')}.{key} out of range")
        for key in ("SerializationBeforeSerializationDependencies",
                    "CreateBeforeSerializationDependencies",
                    "SerializationBeforeCreateDependencies",
                    "CreateBeforeCreateDependencies"):
            for value in export.get(key) or []:
                if isinstance(value, int):
                    require(value in valid,
                            f"{export.get('ObjectName')}.{key} out of range: {value}")
    return {"exports": len(exports), "imports": len(imports), "depends": len(depends)}


def root_game_imports(asset: dict) -> list[str]:
    packages = []
    for item in asset.get("Imports") or []:
        if item.get("OuterIndex") == 0:
            name = str(item.get("ObjectName") or "")
            if name.startswith("/Game/"):
                packages.append(name)
    return sorted(set(packages))


def package_content_path(package: str) -> str:
    require(package.startswith("/Game/"), f"not a game package: {package}")
    return "G2_depart/Content/" + package[len("/Game/"):]


def load_base_pak_set() -> set[str]:
    require(BASE_PAK_LIST.is_file(), f"missing {BASE_PAK_LIST}")
    return {line.strip() for line in BASE_PAK_LIST.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()}


def load_r29_manifest() -> dict:
    manifest = load_json(R29_MANIFEST)
    require(manifest.get("file_count") == 89, "r29 manifest is not the 89-member build")
    return manifest
