"""Central UI adapter for the R7 weapon-extension registry.

The adapter applies the UI plan produced by ``sdk.weapon_extension_sdk`` to the
*original* cooked UI JSON.  It never produces one UI asset per Mod and it never
writes to the game or to ``mods/``.  Blueprint changes are limited to:

* repurposing spare switch cases that already map to zero (PTRD's proven
  offset-preserving technique);
* cloning the existing B6 selector row subtree for each allocated row;
* the single spare live-HUD case, only for the PTRD pattern that was already
  validated by earlier rounds.

``--cook`` runs UAssetGUI ``fromjson``/``tojson`` and verifies imports, export
counts, function bytecode and widget references.  That is the strongest static
evidence available without deploying a Pak or launching the game.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sdk.weapon_extension_sdk import (  # noqa: E402
    ASSET_INDEX,
    STATUS_BLOCKED,
    STATUS_COOKED_STATIC_PASS,
    STATUS_OFFLINE_PLAN,
    AssetMergeError,
    OriginalAssets,
    evaluate_mapping,
    _nodes,
    _type_name,
    _sha256_json,
)

EXPRESSION = "UAssetAPI.Kismet.Bytecode.Expressions."


class UIPatchError(AssetMergeError):
    def __init__(self, message: str, *, code: str = "UI_PATCH_FAILED", details=None):
        super().__init__(message, code=code, details=details)


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def named_export(asset, name):
    for export in asset["Exports"]:
        if export.get("ObjectName") == name:
            return export
    raise UIPatchError(f"Missing export {name}", code="UI_EXPORT_MISSING", details={"export": name})


def export_index(asset, name):
    for index, export in enumerate(asset["Exports"], 1):
        if export.get("ObjectName") == name:
            return index
    raise UIPatchError(f"Missing export {name}", code="UI_EXPORT_MISSING", details={"export": name})


def function_export(asset, name):
    export = named_export(asset, name)
    if _type_name(export) != "FunctionExport":
        raise UIPatchError(f"{name} is not a FunctionExport", code="UI_FUNCTION_MISSING")
    return export


def property_value(export, name):
    for prop in export.get("Data", []):
        if prop.get("Name") == name:
            return prop.get("Value")
    raise UIPatchError(f"Missing property {name} on {export.get('ObjectName')}", code="UI_PROPERTY_MISSING")


def variable_name(expression):
    try:
        return expression["Variable"]["New"]["Path"][0]
    except (KeyError, TypeError, IndexError) as error:
        raise UIPatchError("Kismet expression has no variable path", code="UI_BYTECODE_MISMATCH") from error


def switch_cases(function, switch_index=0):
    switches = [node for node in _nodes(function.get("ScriptBytecode") or [])
                if _type_name(node) == "EX_SwitchValue"]
    if switch_index >= len(switches):
        raise UIPatchError("Switch index out of range", code="UI_BYTECODE_MISMATCH",
                           details={"function": function.get("ObjectName"), "switchIndex": switch_index,
                                    "switches": len(switches)})
    return switches[switch_index]


def repurpose_unused_case(function, old_index: int, new_index: int, result: int, switch_index: int = 0):
    """Reuse a zero-valued spare case so existing bytecode offsets stay valid."""
    switch = switch_cases(function, switch_index)
    try:
        current = evaluate_mapping(function, old_index)
    except AssetMergeError:
        current = None  # this function contains calls; the zero assignment is checked below
    if current is not None and current != 0:
        raise UIPatchError(
            "Refusing to repurpose a non-zero case",
            code="UI_SPARE_CASE_NOT_ZERO",
            details={"function": function.get("ObjectName"), "oldCase": old_index, "result": current},
        )
    if any(case.get("CaseIndexValueTerm", {}).get("Value") == new_index for case in switch["Cases"]):
        raise UIPatchError("New case index already exists", code="UI_CASE_COLLISION",
                           details={"function": function.get("ObjectName"), "newCase": new_index})
    case = next((item for item in switch["Cases"]
                 if item.get("CaseIndexValueTerm", {}).get("Value") == old_index), None)
    if case is None:
        raise UIPatchError("Spare case not found", code="UI_SPARE_CASE_MISSING",
                           details={"function": function.get("ObjectName"), "oldCase": old_index})
    target = variable_name(case["CaseTerm"])
    assignment = next((node for node in function["ScriptBytecode"]
                       if _type_name(node) == "EX_Let" and variable_name(node["Variable"]) == target), None)
    if assignment is None:
        raise UIPatchError("Case assignment not found", code="UI_BYTECODE_MISMATCH")
    if _type_name(assignment["Expression"]) not in ("EX_IntConst", "EX_ByteConst"):
        raise UIPatchError("Case assignment is not an integer constant", code="UI_BYTECODE_MISMATCH")
    if assignment["Expression"].get("Value") != 0:
        raise UIPatchError("Case assignment is not zero", code="UI_BYTECODE_MISMATCH")
    assignment["Expression"]["Value"] = result
    case["CaseIndexValueTerm"]["Value"] = new_index


# ---------------------------------------------------------------------------
# Patch operations
# ---------------------------------------------------------------------------


def patch_switch_case(asset: dict, patch: dict) -> dict:
    function = function_export(asset, patch["function"])
    repurpose_unused_case(function, int(patch["oldCase"]), int(patch["newCase"]), int(patch["result"]))
    return asset


def patch_live_slot(asset: dict, patch: dict) -> dict:
    """Apply the proven PTRD live-HUD pattern to one spare case."""
    function = function_export(asset, patch["function"])
    code = function.get("ScriptBytecode") or []
    if len(code) <= 27:
        raise UIPatchError("Live-HUD function is shorter than expected", code="UI_BYTECODE_MISMATCH")
    try:
        sniper_key = code[13]["AssignmentExpression"]["Parameters"][1]
        spare_key = code[25]["AssignmentExpression"]["Parameters"][1]
    except (KeyError, IndexError, TypeError) as error:
        raise UIPatchError("Live-HUD key layout changed", code="UI_BYTECODE_MISMATCH") from error
    if (_type_name(sniper_key), sniper_key.get("Value")) != ("EX_ByteConst", 6):
        raise UIPatchError("Sniper case moved", code="UI_BYTECODE_MISMATCH",
                           details={"sniperCase": sniper_key.get("Value")})
    if (_type_name(spare_key), spare_key.get("Value")) != ("EX_ByteConst", int(patch["oldCase"])):
        raise UIPatchError("Live-HUD spare case moved", code="UI_BYTECODE_MISMATCH",
                           details={"spareCase": spare_key.get("Value"), "expected": patch["oldCase"]})
    if [_type_name(code[index]) for index in (14, 26, 27)] != ["EX_JumpIfNot", "EX_JumpIfNot", "EX_Jump"]:
        raise UIPatchError("Live-HUD jump layout changed", code="UI_BYTECODE_MISMATCH")
    if code[26].get("CodeOffset") != code[24].get("CodeOffset"):
        raise UIPatchError("Live-HUD jump offset pattern changed", code="UI_BYTECODE_MISMATCH")
    spare_key["Value"] = int(patch["newCase"])
    code[27]["CodeOffset"] = code[26]["CodeOffset"]
    code[26]["CodeOffset"] = code[14]["CodeOffset"]
    # First switch: zero-valued case 10 -> new gun type, weapon number result.
    repurpose_unused_case(function, 10, int(patch["newCase"]), int(patch["result"]), switch_index=0)
    # Second switch supplies the English category label.  Reuse the sniper
    # label's existing local variable so all jump offsets stay valid.
    category = switch_cases(function, 1)
    spare = next((case for case in category["Cases"]
                  if case.get("CaseIndexValueTerm", {}).get("Value") == 10), None)
    donor = next((case for case in category["Cases"]
                  if case.get("CaseIndexValueTerm", {}).get("Value") == int(patch["categoryDonor"])), None)
    if spare is None or donor is None:
        raise UIPatchError("Live-HUD category cases changed", code="UI_BYTECODE_MISMATCH")
    spare["CaseIndexValueTerm"]["Value"] = int(patch["newCase"])
    spare["CaseTerm"] = copy.deepcopy(donor["CaseTerm"])
    return asset


def _collect_subtree(exports, root_index: int, subtree: set[int]) -> None:
    if root_index in subtree:
        return
    subtree.add(root_index)
    for prop in exports[root_index - 1].get("Data", []):
        if prop.get("Name") == "Slots":
            for child in prop.get("Value", []):
                _collect_subtree(exports, child["Value"], subtree)
        if prop.get("Name") == "Content" and isinstance(prop.get("Value"), int) and prop["Value"] > 0:
            _collect_subtree(exports, prop["Value"], subtree)


def clone_widget_row(asset: dict, patch: dict) -> dict:
    row = int(patch["row"])
    select_row = int(patch["selectRow"])
    template = patch.get("template", "CanvasPanel_B6")
    display_cn = str(patch.get("displayCn") or "")
    display_en = str(patch.get("displayEn") or "")
    handler_name = str(patch.get("handler"))
    exports = asset["Exports"]
    class_index = next(index for index, export in enumerate(exports, 1) if _type_name(export) == "ClassExport")
    class_export = exports[class_index - 1]
    template_root = export_index(asset, template)
    template_slot = property_value(exports[template_root - 1], "Slot")
    subtree: set[int] = set()
    _collect_subtree(exports, template_root, subtree)
    subtree.add(template_slot)
    if not any(prop.get("Name") == f"Button_B{row}" for prop in class_export.get("LoadedProperties", [])):
        pass
    else:
        raise UIPatchError(f"Button_B{row} already exists", code="UI_WIDGET_ROW_COLLISION")
    if any(export.get("ObjectName") == f"Button_B{row}" for export in exports):
        raise UIPatchError(f"Widget row B{row} already exists", code="UI_WIDGET_ROW_COLLISION")

    remapping = {old: len(exports) + offset for offset, old in enumerate(sorted(subtree), 1)}

    def rename(name: str) -> str:
        result = (str(name)
                  .replace("B6", f"B{row}")
                  .replace("b6", f"b{row}")
                  .replace("_6_", f"_{row}_")
                  .replace("Button_info_6", f"Button_info_{row}"))
        return result

    renamed = {old_name: rename(old_name) for old_name in
               (exports[old - 1].get("ObjectName") for old in subtree)}
    renamed[exports[template_slot - 1]["ObjectName"]] = f"VerticalBoxSlot_{row - 1}"

    def remap(value):
        if isinstance(value, list):
            return [remap(child) for child in value]
        if not isinstance(value, dict):
            return renamed.get(value, value) if isinstance(value, str) else value
        result = {key: remap(child) for key, child in value.items()}
        if _type_name(value) == "ObjectPropertyData":
            result["Value"] = remapping.get(value.get("Value"), value.get("Value"))
        for key in ("OuterIndex", "TemplateIndex", "ClassIndex", "SuperIndex"):
            if key in value:
                result[key] = remapping.get(value[key], value[key])
        for key in ("SerializationBeforeSerializationDependencies", "CreateBeforeSerializationDependencies",
                    "SerializationBeforeCreateDependencies", "CreateBeforeCreateDependencies"):
            if key in value:
                result[key] = [remapping.get(index, index) for index in value[key]]
        return result

    for old in sorted(subtree):
        clone = remap(copy.deepcopy(exports[old - 1]))
        object_name = clone.get("ObjectName", "")
        if object_name.startswith(f"TextBlock_weapon_name_{row}_"):
            for prop in clone.get("Data", []):
                if prop.get("Name") == "Text":
                    text = display_cn if object_name.endswith("_CN") else display_en
                    prop["CultureInvariantString"] = text
                    prop["Namespace"] = "G2Mods.R7"
                    prop["Value"] = object_name
        if object_name == f"Button_info_{row}":
            visibility = copy.deepcopy(next(
                prop for export in exports for prop in export.get("Data", []) if prop.get("Name") == "Visibility"
            ))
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
    vertical_box.setdefault("CreateBeforeSerializationDependencies", []).append(remapping[template_slot])

    panel_slot = property_value(vertical_box, "Slot")
    panel_height = next(node for node in _nodes(exports[panel_slot - 1].get("Data", []))
                        if node.get("Name") == "Bottom")
    row_height = panel_height["Value"] / (len(slots) - 1)
    container = vertical_box
    resized_slots: set[int] = set()
    while any(prop.get("Name") == "Slot" for prop in container.get("Data", [])):
        slot_index = property_value(container, "Slot")
        slot_export = exports[slot_index - 1]
        bottom = next(node for node in _nodes(slot_export.get("Data", [])) if node.get("Name") == "Bottom")
        bottom["Value"] += row_height
        resized_slots.add(slot_index)
        parent = property_value(slot_export, "Parent")
        container = exports[parent - 1]
    background = named_export(asset, "CanvasPanel_main")
    for slot_ref in property_value(background, "Slots"):
        if slot_ref.get("Value") not in resized_slots:
            bottom = next(node for node in _nodes(exports[slot_ref["Value"] - 1].get("Data", []))
                          if node.get("Name") == "Bottom")
            bottom["Value"] += row_height

    template_property = next(prop for prop in class_export.get("LoadedProperties", [])
                             if prop.get("Name") == "Button_B6")
    button_property = copy.deepcopy(template_property)
    button_property["Name"] = f"Button_B{row}"
    class_export.setdefault("LoadedProperties", []).append(button_property)

    template_handler = next(export for export in exports
                            if "Button_B6" in str(export.get("ObjectName"))
                            and "OnButtonClicked" in str(export.get("ObjectName")))
    handler = copy.deepcopy(template_handler)
    handler["ObjectName"] = handler_name
    pointer = {
        "$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
        "New": {"$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI",
                "Path": ["weapon_slot_number"], "ResolvedOwner": class_index},
    }
    handler["ScriptBytecode"] = [
        {"$type": EXPRESSION + "EX_LocalVirtualFunction, UAssetAPI",
         "VirtualFunctionName": "apply_weapon_change", "Parameters": [
             {"$type": EXPRESSION + "EX_InstanceVariable, UAssetAPI", "Variable": pointer},
             {"$type": EXPRESSION + "EX_IntConst, UAssetAPI", "Value": select_row},
         ]},
        {"$type": EXPRESSION + "EX_Return, UAssetAPI",
         "ReturnExpression": {"$type": EXPRESSION + "EX_Nothing, UAssetAPI"}},
        {"$type": EXPRESSION + "EX_EndOfScript, UAssetAPI"},
    ]
    exports.append(handler)
    asset.setdefault("DependsMap", []).append([])
    handler_index = len(exports)
    class_export.setdefault("Children", []).insert(0, handler_index)
    class_export.setdefault("FuncMap", []).append([handler_name, handler_index])
    class_export.setdefault("CreateBeforeSerializationDependencies", []).append(handler_index)

    binding_export = named_export(asset, "ComponentDelegateBinding_0")
    bindings = property_value(binding_export, "ComponentDelegateBindings")
    binding = copy.deepcopy(next(
        item for item in bindings
        if any(prop.get("Value") == template_handler.get("ObjectName") for prop in item.get("Value", []))
    ))
    for prop in binding.get("Value", []):
        if prop.get("Name") == "ComponentPropertyName":
            prop["Value"] = f"Button_B{row}"
        if prop.get("Name") == "FunctionNameToBind":
            prop["Value"] = handler_name
    bindings.append(binding)

    for name in [*renamed.values(), handler_name, "ESlateVisibility::Collapsed"]:
        if name and name not in asset.setdefault("NameMap", []):
            asset["NameMap"].append(name)
    return asset


# ---------------------------------------------------------------------------
# Verification and application
# ---------------------------------------------------------------------------


def verify_blueprint(asset: dict) -> dict:
    exports = asset.get("Exports")
    imports = asset.get("Imports")
    if not isinstance(exports, list) or not exports or not isinstance(imports, list):
        raise UIPatchError("Blueprint structure is missing", code="UI_STRUCTURE_INVALID")
    depend = asset.get("DependsMap")
    if not isinstance(depend, list) or len(depend) != len(exports):
        raise UIPatchError("DependsMap length does not match exports", code="UI_DEPENDSMAP_MISMATCH",
                           details={"exports": len(exports), "depends": len(depend or [])})
    indexes = range(1, len(exports) + 1)
    negative = range(-len(imports), 0)
    for position, export in enumerate(exports, 1):
        for key in ("OuterIndex", "TemplateIndex", "ClassIndex", "SuperIndex"):
            value = export.get(key)
            if isinstance(value, int) and value != 0 and value not in indexes and value not in negative:
                raise UIPatchError(f"{export.get('ObjectName')}.{key} is out of range", code="UI_REFERENCE_OUT_OF_RANGE",
                                   details={"export": position, "key": key, "value": value})
        for key in ("SerializationBeforeSerializationDependencies", "CreateBeforeSerializationDependencies",
                    "SerializationBeforeCreateDependencies", "CreateBeforeCreateDependencies"):
            for value in export.get(key) or []:
                if isinstance(value, int) and value not in indexes and value not in negative:
                    raise UIPatchError(f"{export.get('ObjectName')}.{key} is out of range",
                                       code="UI_REFERENCE_OUT_OF_RANGE",
                                       details={"export": position, "key": key, "value": value})
    class_export = next(export for export in exports if _type_name(export) == "ClassExport")
    for name, index in class_export.get("FuncMap", []):
        if index not in indexes:
            raise UIPatchError("FuncMap index out of range", code="UI_REFERENCE_OUT_OF_RANGE",
                               details={"function": name, "index": index})
    for index in class_export.get("Children", []):
        if index not in indexes:
            raise UIPatchError("Class child out of range", code="UI_REFERENCE_OUT_OF_RANGE",
                               details={"index": index})
    return {"exports": len(exports), "imports": len(imports), "depends": len(depend)}


def _asset_spec(asset_key: str):
    if asset_key not in ASSET_INDEX:
        raise UIPatchError("Unknown UI asset key " + asset_key, code="UI_ASSET_UNKNOWN")
    return ASSET_INDEX[asset_key]


def apply_ui_plan(
    plan: dict,
    original_dir: str | Path,
    out_dir: str | Path,
    *,
    cook: bool = False,
    uasset_gui: str | Path | None = None,
    allow_blocked: bool = False,
) -> dict:
    if plan.get("status") == STATUS_BLOCKED and not allow_blocked:
        raise UIPatchError("UI plan is blocked; refusing to patch", code="UI_PLAN_BLOCKED",
                           details={"blockers": plan.get("blockers")})
    provider = OriginalAssets(original_dir)
    out = Path(out_dir)
    json_dir = out / "json"
    cooked_dir = out / "cooked"
    readback_dir = out / "readback"
    json_dir.mkdir(parents=True, exist_ok=True)
    patches = [patch for patch in plan.get("patches", [])
               if patch.get("patch") in ("switch-case", "clone-widget", "live-slot-case")]
    if not patches:
        raise UIPatchError("UI plan has no applicable blueprint patches", code="UI_PLAN_EMPTY")
    by_asset: dict[str, list[dict]] = {}
    for patch in patches:
        by_asset.setdefault(patch["asset"], []).append(patch)

    results = []
    tool = Path(uasset_gui) if uasset_gui else ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
    for asset_key in sorted(by_asset):
        spec = _asset_spec(asset_key)
        if spec.kind != "blueprint":
            raise UIPatchError("UI plan targets a non-blueprint asset", code="UI_ASSET_KIND",
                               details={"asset": asset_key})
        original = provider.read_json(asset_key)
        original_exports = len(original.get("Exports", []))
        original_names = {export.get("ObjectName") for export in original.get("Exports", [])}
        asset = copy.deepcopy(original)
        applied = []
        for patch in sorted(by_asset[asset_key], key=lambda item: (
                {"switch-case": 0, "live-slot-case": 1, "clone-widget": 2}.get(item["patch"], 9),
                item.get("newCase", -1), item.get("row", -1), item.get("function", ""))):
            if patch["patch"] == "switch-case":
                patch_switch_case(asset, patch)
            elif patch["patch"] == "live-slot-case":
                patch_live_slot(asset, patch)
            elif patch["patch"] == "clone-widget":
                clone_widget_row(asset, patch)
            applied.append({key: value for key, value in patch.items() if key != "asset"})
        structural = verify_blueprint(asset)
        if not original_names.issubset({export.get("ObjectName") for export in asset["Exports"]}):
            raise UIPatchError("Original widget exports were removed", code="UI_VANILLA_EXPORT_LOST",
                               details={"asset": asset_key})
        json_path = json_dir / spec.file
        json_path.write_text(json.dumps(asset, ensure_ascii=False, indent=2), encoding="utf-8")
        record = {
            "asset": asset_key,
            "path": spec.path,
            "sourceSha256": provider.sha256(asset_key),
            "jsonSha256": _sha256_json(asset),
            "originalExports": original_exports,
            "outputExports": len(asset["Exports"]),
            "appliedPatches": applied,
            "structural": structural,
            "status": STATUS_OFFLINE_PLAN,
            "json": str(json_path),
        }
        if cook:
            if not tool.is_file():
                raise UIPatchError("UAssetGUI not found", code="UI_COOK_TOOL_MISSING",
                                   details={"path": str(tool)})
            destination = cooked_dir / spec.path
            destination.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([str(tool), "fromjson", str(json_path), str(destination)], check=True, timeout=180)
            if not destination.is_file():
                raise UIPatchError("UAssetGUI produced no asset", code="UI_COOK_FAILED",
                                   details={"asset": asset_key})
            readback_path = readback_dir / spec.file
            readback_path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([str(tool), "tojson", str(destination), str(readback_path), "VER_UE4_27"],
                           check=True, timeout=180)
            readback = json.loads(readback_path.read_text(encoding="utf-8-sig"))
            if readback.get("Imports") != asset.get("Imports"):
                raise UIPatchError("Imports differ after conversion", code="UI_COOK_READBACK_MISMATCH",
                                   details={"asset": asset_key, "field": "Imports"})
            if len(readback.get("Exports", [])) != len(asset.get("Exports", [])):
                raise UIPatchError("Export count differs after conversion", code="UI_COOK_READBACK_MISMATCH",
                                   details={"asset": asset_key})
            for expected, actual in zip(asset["Exports"], readback["Exports"]):
                for field in ("ObjectName", "OuterIndex", "ClassIndex", "Data", "LoadedProperties",
                              "FuncMap", "Children"):
                    if actual.get(field) != expected.get(field):
                        raise UIPatchError("Export differs after conversion", code="UI_COOK_READBACK_MISMATCH",
                                           details={"asset": asset_key, "export": expected.get("ObjectName"),
                                                    "field": field})
            for function in [export for export in asset["Exports"] if _type_name(export) == "FunctionExport"]:
                actual = function_export(readback, function["ObjectName"])
                if actual.get("ScriptBytecode") != function.get("ScriptBytecode"):
                    raise UIPatchError("Bytecode differs after conversion", code="UI_COOK_READBACK_MISMATCH",
                                       details={"asset": asset_key, "function": function.get("ObjectName")})
            record["cooked"] = str(destination)
            record["cookedSize"] = destination.stat().st_size
            record["status"] = STATUS_COOKED_STATIC_PASS
            record["readbackSha256"] = _sha256_json(readback)
        results.append(record)
    report = {
        "uiApplyVersion": 1,
        "planFingerprint": plan.get("fingerprint"),
        "touchedAssets": [record["asset"] for record in results],
        "results": results,
        "status": (STATUS_COOKED_STATIC_PASS if cook else STATUS_OFFLINE_PLAN),
        "statuses": {
            STATUS_OFFLINE_PLAN: True,
            STATUS_COOKED_STATIC_PASS: bool(cook),
            "PUBLISHED_GAME_PASS": False,
        },
        "blockedPatches": [patch for patch in plan.get("patches", [])
                           if patch.get("patch") == "live-slot-unavailable"],
        "deployment": "none",
    }
    report["fingerprint"] = _sha256_json(report)
    (out / "ui-apply-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
    return report


# Stable alias requested by the R7 brief.
weapon_extension_ui = apply_ui_plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, help="ui-plan.json produced by r7_sdk_merge.py")
    parser.add_argument("--original", default=str(ROOT / "research/PTRD/json"))
    parser.add_argument("--out", default=str(ROOT / "build/ReleaseProbe/R7/agent_d/ui"))
    parser.add_argument("--cook", action="store_true", help="run UAssetGUI fromjson/tojson and verify")
    parser.add_argument("--uasset-gui", default=None)
    parser.add_argument("--allow-blocked", action="store_true")
    args = parser.parse_args(argv)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    report = apply_ui_plan(plan, args.original, args.out, cook=args.cook,
                           uasset_gui=args.uasset_gui, allow_blocked=args.allow_blocked)
    print(json.dumps({"status": report["status"], "assets": report["touchedAssets"],
                      "fingerprint": report["fingerprint"], "out": args.out},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
