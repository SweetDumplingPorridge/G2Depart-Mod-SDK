"""R7.1 Agent H — generalized, unlimited research slots in the vanilla attach box.

The proven R7.1 approach (Agent B / Qoder CN) inserts *one* reachable research
button for the huge SMG drum (row 130) by cloning a magazine donor button and
growing the 104-entry button array + the 20..103 loop.  This module keeps that
exact behaviour for the drum (so the A/B donor tests still hold) but generalizes
it to an arbitrary number of lock-driven registrations:

1. every registration gets its own cloned donor button + panel slot + class
   property, appended at the end of the package (no existing index renumbers),
2. the ``get_buttom_array_by_index`` array is grown to ``max(row)+1`` with
   explicit ``None`` holes for every unregistered index,
3. the ``update_buttom`` loop bound is raised to ``max(row)``.

Rows that fall inside the vanilla research window (20..103) are refused: those
cells are already owned by vanilla attachments.  Everything is fail-closed and
idempotent; a second application reports ``ALREADY_APPLIED`` and moves nothing.

The loop bound is an ``IntConst`` and the array constructor is straight-line, so
no vanilla bytecode offset moves.  The new buttons reuse the vanilla button
class, so the vanilla purchase transaction (``creat_check_UI`` ->
``Do_upgrade_attach`` -> ``use_ECO_tech`` + ``save_attach_player_have``) drives
research exactly as it does for vanilla rows.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

ROOT = Path(__file__).resolve().parents[1]
UASSET_GUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"

VANILLA_ATTACH_ARRAY_LEN = 104
VANILLA_ATTACH_LOOP_END = 103
VANILLA_RESEARCH_ROWS_START = 20
NO_OBJECT = {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_NoObject, UAssetAPI"}
EXPORT_FIELDS = ("ObjectName", "OuterIndex", "ClassIndex", "SuperIndex", "TemplateIndex",
                 "Data", "Table", "Enum", "LoadedProperties", "FuncMap", "Children",
                 "ScriptBytecode", "ScriptBytecodeSize")
CLASS_NAME = "UI_attach_box_main_C"


class AttachBoxError(RuntimeError):
    def __init__(self, message: str, *, code: str = "R72_ATTACH_BOX_ERROR",
                 details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self) -> dict:
        return {"code": self.code, "message": str(self), "details": self.details}


# ---------------------------------------------------------------------------
# UAssetGUI primitives
# ---------------------------------------------------------------------------


def short_type(value: Any) -> str:
    return str((value or {}).get("$type", "")).split(",")[0].split(".")[-1]


def walk(value: Any) -> Iterable[dict]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def find_export(asset: Mapping[str, Any], name: str) -> dict | None:
    for item in asset.get("Exports") or []:
        if item.get("ObjectName") == name:
            return item
    return None


def find_export_index(asset: Mapping[str, Any], name: str) -> int:
    for index, item in enumerate(asset.get("Exports") or [], 1):
        if item.get("ObjectName") == name:
            return index
    raise AttachBoxError(f"missing export {name}", code="R72_EXPORT_MISSING",
                         details={"export": name})


def function_export(asset: Mapping[str, Any], name: str) -> dict:
    export = find_export(asset, name)
    if export is None or "FunctionExport" not in str(export.get("$type")):
        raise AttachBoxError(f"missing function {name}", code="R72_FUNCTION_MISSING",
                             details={"function": name})
    return export


def property_node(export: Mapping[str, Any], name: str) -> dict | None:
    for node in export.get("Data") or []:
        if node.get("Name") == name:
            return node
    return None


def var_name(expression: Any) -> str | None:
    pointer = (expression or {}).get("Variable") or {}
    for key in ("New", "Old"):
        path = (pointer.get(key) or {}).get("Path")
        if path:
            return str(path[0])
    return None


def sha256_value(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _import_name(asset: Mapping[str, Any], stack: Any) -> str | None:
    if not isinstance(stack, int) or stack >= 0:
        return None
    imports = asset.get("Imports") or []
    index = -stack - 1
    if 0 <= index < len(imports):
        return str(imports[index].get("ObjectName"))
    return None


def _make_array(asset: Mapping[str, Any]) -> list:
    function = function_export(asset, "get_buttom_array_by_index")
    arrays = [node for node in function.get("ScriptBytecode") or []
              if short_type(node) == "EX_SetArray"]
    if len(arrays) != 1:
        raise AttachBoxError("button array constructor changed",
                             code="R72_BUTTON_ARRAY_PATTERN", details={"count": len(arrays)})
    return arrays[0]["Elements"]


def _loop_bound_node(asset: Mapping[str, Any]) -> dict:
    function = function_export(asset, "update_buttom")
    for node in function.get("ScriptBytecode") or []:
        if short_type(node) != "EX_LetBool":
            continue
        expression = node.get("AssignmentExpression") or {}
        if short_type(expression) != "EX_CallMath":
            continue
        if _import_name(asset, expression.get("StackNode")) != "LessEqual_IntInt":
            continue
        params = expression.get("Parameters") or []
        if len(params) == 2 and var_name(params[0]) == "___int_Variable" \
                and short_type(params[1]) == "EX_IntConst":
            return params[1]
    raise AttachBoxError("update_buttom loop bound not found", code="R72_LOOP_PATTERN_MISSING")


def _jump_offsets(value: Any) -> list:
    result = []
    for node in walk(value):
        kind = short_type(node)
        if kind == "EX_PushExecutionFlow":
            result.append(("push", node.get("PushingAddress")))
        elif kind == "EX_Jump":
            result.append(("jump", node.get("CodeOffset")))
        elif kind == "EX_JumpIfNot":
            result.append(("jumpIfNot", node.get("CodeOffset")))
    return result


def _widget_for_row(asset: Mapping[str, Any], number: int) -> dict | None:
    for export in asset.get("Exports") or []:
        node = property_node(export, "attach_number")
        if node is not None and int(node.get("Value", -999)) == int(number):
            return export
    return None


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotRegistration:
    """One attachment research button to place in the attach box."""

    attach_row: int
    template_row: int
    mod: str = ""
    note: str = ""

    def widget_name(self) -> str:
        return f"UI_attach_buttom_child_A{self.attach_row}"

    def slot_name(self) -> str:
        return f"HorizontalBoxSlot_R{self.attach_row}"


def _validate_registration(reg: SlotRegistration) -> None:
    if reg.attach_row < VANILLA_ATTACH_ARRAY_LEN:
        raise AttachBoxError(
            "registration row falls inside the vanilla research window; those "
            "cells are already owned by vanilla attachments",
            code="R72_ROW_IN_VANILLA_WINDOW",
            details={"row": reg.attach_row,
                     "vanillaWindow": [VANILLA_RESEARCH_ROWS_START,
                                       VANILLA_ATTACH_ARRAY_LEN - 1]})
    if reg.attach_row <= 0:
        raise AttachBoxError("registration row must be positive",
                             code="R72_ROW_INVALID", details={"row": reg.attach_row})


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


def apply_research_slots(asset: dict, registrations: Sequence[SlotRegistration], *,
                         baseline_array_len: int = VANILLA_ATTACH_ARRAY_LEN,
                         baseline_loop_end: int = VANILLA_ATTACH_LOOP_END) -> dict:
    """Insert research buttons for every registration.  Idempotent, fail-closed."""
    regs = sorted(registrations, key=lambda r: r.attach_row)
    if not regs:
        raise AttachBoxError("no registrations supplied", code="R72_NO_REGISTRATIONS")
    for reg in regs:
        _validate_registration(reg)
    names = [reg.widget_name() for reg in regs]
    if len(set(names)) != len(names):
        raise AttachBoxError("duplicate registration rows", code="R72_DUPLICATE_REGISTRATION",
                             details={"rows": [r.attach_row for r in regs]})

    elements = _make_array(asset)
    bound = _loop_bound_node(asset)

    already: dict[int, SlotRegistration] = {}
    for reg in regs:
        row = reg.attach_row
        element = elements[row] if row < len(elements) else None
        if element is not None and var_name({"Variable": element.get("Variable")}) == reg.widget_name() \
                and find_export(asset, reg.widget_name()) is not None:
            already[row] = reg
    new_regs = [reg for reg in regs if reg.attach_row not in already]
    touched_panels: list[str] = []

    if new_regs:
        if len(elements) < baseline_array_len:
            raise AttachBoxError("unexpected short button array",
                                 code="R72_BUTTON_ARRAY_BASELINE",
                                 details={"length": len(elements)})
        if len(elements) == baseline_array_len and int(bound["Value"]) != baseline_loop_end:
            raise AttachBoxError("unexpected baseline loop end",
                                 code="R72_LOOP_BASELINE",
                                 details={"loopEnd": int(bound["Value"]),
                                          "expected": baseline_loop_end})
        for reg in new_regs:
            row = reg.attach_row
            element = elements[row] if row < len(elements) else None
            if element is not None:
                raise AttachBoxError(
                    "button array index is already occupied; refusing to steal a slot",
                    code="R72_SLOT_INDEX_OCCUPIED",
                    details={"row": row,
                             "existing": var_name({"Variable": element.get("Variable")})})
            if find_export(asset, reg.widget_name()) is not None:
                raise AttachBoxError("button name already exists but is not wired",
                                     code="R72_SLOT_NAME_COLLISION",
                                     details={"name": reg.widget_name()})
            if _widget_for_row(asset, reg.template_row) is None:
                raise AttachBoxError("donor template row is missing",
                                     code="R72_SLOT_TEMPLATE_MISSING",
                                     details={"templateRow": reg.template_row})

            touched_panels.append(_clone_slot_and_widget(asset, reg, elements))
        bound["Value"] = max(r.attach_row for r in regs)

    for reg in regs:
        if reg.widget_name() not in [str(n) for n in asset.setdefault("NameMap", [])]:
            asset["NameMap"].append(reg.widget_name())
        if reg.slot_name() not in [str(n) for n in asset.get("NameMap", [])]:
            asset["NameMap"].append(reg.slot_name())

    applied = [reg for reg in regs if reg.attach_row not in already]
    return {
        "status": "APPLIED" if applied else "ALREADY_APPLIED",
        "rows": [r.attach_row for r in regs],
        "appliedRows": [r.attach_row for r in applied],
        "alreadyRows": sorted(already),
        "widgets": {r.attach_row: r.widget_name() for r in regs},
        "arrayLength": len(elements),
        "loopEnd": int(bound["Value"]),
        "newExports": 2 * len(applied),
        "panels": sorted(set(touched_panels)),
    }


def _clone_slot_and_widget(asset: dict, reg: SlotRegistration, elements: list) -> str:
    template = _widget_for_row(asset, reg.template_row)
    if template is None:
        raise AttachBoxError("donor template row is missing", code="R72_SLOT_TEMPLATE_MISSING")
    template_slot_index = int(property_node(template, "Slot")["Value"])
    template_slot = asset["Exports"][template_slot_index - 1]
    panel_index = int(property_node(template_slot, "Parent")["Value"])
    panel = asset["Exports"][panel_index - 1]
    panel_slots = property_node(panel, "Slots")["Value"]
    if template_slot_index not in [int(item["Value"]) for item in panel_slots]:
        raise AttachBoxError("donor slot is not owned by its panel",
                             code="R72_SLOT_TEMPLATE_INCONSISTENT")

    slot_name = reg.slot_name()
    if find_export(asset, slot_name) is not None:
        slot_name = f"{slot_name}_b"
    if find_export(asset, slot_name) is not None:
        raise AttachBoxError("slot name already used", code="R72_SLOT_NAME_COLLISION",
                             details={"name": slot_name})

    new_widget_index = len(asset["Exports"]) + 1
    new_slot_index = new_widget_index + 1

    widget = copy.deepcopy(template)
    widget["ObjectName"] = reg.widget_name()
    property_node(widget, "attach_number")["Value"] = reg.attach_row
    property_node(widget, "Slot")["Value"] = new_slot_index
    if property_node(widget, "null_slot") is not None:
        property_node(widget, "null_slot")["Value"] = False

    slot = copy.deepcopy(template_slot)
    slot["ObjectName"] = slot_name
    property_node(slot, "Parent")["Value"] = panel_index
    property_node(slot, "Content")["Value"] = new_widget_index

    asset["Exports"].append(widget)
    asset["Exports"].append(slot)

    entry = copy.deepcopy(panel_slots[-1])
    entry["Name"] = str(len(panel_slots))
    entry["Value"] = new_slot_index
    panel_slots.append(entry)

    klass = find_export(asset, CLASS_NAME)
    if klass is None:
        raise AttachBoxError("attach box class is missing", code="R72_CLASS_MISSING")
    template_property = next((item for item in klass.get("LoadedProperties") or []
                              if item.get("Name") == template.get("ObjectName")), None)
    if template_property is None:
        raise AttachBoxError("donor widget property is missing",
                             code="R72_CLASS_PROPERTY_MISSING",
                             details={"template": template.get("ObjectName")})
    new_property = copy.deepcopy(template_property)
    new_property["Name"] = reg.widget_name()
    klass.setdefault("LoadedProperties", []).append(new_property)

    while len(elements) <= reg.attach_row:
        elements.append(copy.deepcopy(NO_OBJECT))
    template_element = elements[reg.template_row]
    if short_type(template_element) != "EX_InstanceVariable":
        raise AttachBoxError("donor array element is not a widget reference",
                             code="R72_ARRAY_TEMPLATE_PATTERN",
                             details={"templateRow": reg.template_row})
    element = copy.deepcopy(template_element)
    element["Variable"]["New"]["Path"] = [reg.widget_name()]
    elements[reg.attach_row] = element
    return str(panel.get("ObjectName"))


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


def verify_research_slots(baseline: Mapping[str, Any], after: Mapping[str, Any],
                          registrations: Sequence[SlotRegistration],
                          applied: Mapping[str, Any]) -> dict:
    regs = sorted(registrations, key=lambda r: r.attach_row)
    max_row = max(r.attach_row for r in regs)
    problems: list[dict] = []

    if applied.get("status") == "APPLIED":
        expected_exports = len(baseline.get("Exports") or []) + int(applied.get("newExports", 0))
        if len(after.get("Exports") or []) != expected_exports:
            problems.append({"code": "EXPORT_COUNT",
                             "before": len(baseline.get("Exports") or []),
                             "after": len(after.get("Exports") or []),
                             "expected": expected_exports})
    elif baseline != after:
        problems.append({"code": "IDEMPOTENT_MUTATION",
                         "detail": "a re-application of an already-applied asset changed it"})

    elements = _make_array(after)
    if len(elements) != max_row + 1:
        problems.append({"code": "ARRAY_LENGTH", "length": len(elements), "expected": max_row + 1})
    else:
        holes = [i for i in range(VANILLA_ATTACH_ARRAY_LEN, max_row)
                 if i not in already_applied_or_registered(regs)]
        for index in holes:
            node = elements[index]
            if node is None or short_type(node) != "EX_NoObject":
                problems.append({"code": "ARRAY_HOLE", "index": index})

    klass = find_export(after, CLASS_NAME)
    for reg in regs:
        widget = find_export(after, reg.widget_name())
        if widget is None:
            problems.append({"code": "WIDGET_MISSING", "row": reg.attach_row})
            continue
        if int(property_node(widget, "attach_number")["Value"]) != reg.attach_row:
            problems.append({"code": "WIDGET_ATTACH_NUMBER", "row": reg.attach_row})
        element = elements[reg.attach_row] if reg.attach_row < len(elements) else None
        if element is None or var_name({"Variable": element.get("Variable")}) != reg.widget_name():
            problems.append({"code": "ARRAY_ELEMENT", "row": reg.attach_row})
        if klass is None or not any(item.get("Name") == reg.widget_name()
                                    for item in klass.get("LoadedProperties") or []):
            problems.append({"code": "CLASS_PROPERTY", "row": reg.attach_row})

    bound = _loop_bound_node(after)
    if int(bound["Value"]) != max_row:
        problems.append({"code": "LOOP_END", "value": int(bound["Value"]), "expected": max_row})

    base_update = function_export(baseline, "update_buttom")
    after_update = function_export(after, "update_buttom")
    if base_update.get("ScriptBytecodeSize") != after_update.get("ScriptBytecodeSize"):
        problems.append({"code": "LOOP_BYTECODE_SIZE"})
    if _jump_offsets(base_update) != _jump_offsets(after_update):
        problems.append({"code": "LOOP_OFFSETS"})
    base_array = function_export(baseline, "get_buttom_array_by_index")
    after_array = function_export(after, "get_buttom_array_by_index")
    if _jump_offsets(base_array) != _jump_offsets(after_array):
        problems.append({"code": "ARRAY_OFFSETS"})

    if applied.get("status") != "ALREADY_APPLIED":
        _check_vanilla_untouched(baseline, after, regs, applied.get("panels") or [], problems)
        if after.get("Imports") != baseline.get("Imports"):
            problems.append({"code": "IMPORTS_CHANGED"})

    if problems:
        raise AttachBoxError("attach-box structural verification failed",
                             code="R72_ATTACH_BOX_VERIFY_FAILED",
                             details={"problems": problems})
    return {
        "status": "PASS",
        "rows": [r.attach_row for r in regs],
        "exports": len(after.get("Exports") or []),
        "arrayLength": len(elements),
        "loopEnd": int(bound["Value"]),
        "loopBytecodeSize": after_update.get("ScriptBytecodeSize"),
        "arrayBytecodeSize": after_array.get("ScriptBytecodeSize"),
        "jumpOffsetsUnchanged": True,
        "vanillaExportsUnchanged": True,
        "importsUnchanged": True,
        "fingerprint": sha256_value({k: v for k, v in after.items()
                                     if k not in ("PackageGuid",)}),
    }


def already_applied_or_registered(regs: Sequence[SlotRegistration]) -> set[int]:
    return {reg.attach_row for reg in regs}


def _check_vanilla_untouched(baseline: Mapping[str, Any], after: Mapping[str, Any],
                             regs: Sequence[SlotRegistration], panels: Sequence[str],
                             problems: list) -> None:
    allowed = {"get_buttom_array_by_index", "update_buttom", CLASS_NAME}
    allowed.update(reg.widget_name() for reg in regs)
    allowed.update(reg.slot_name() for reg in regs)
    allowed.update(str(panel) for panel in panels)
    base_exports = baseline.get("Exports") or []
    after_exports = after.get("Exports") or []
    if [e.get("ObjectName") for e in after_exports[:len(base_exports)]] != \
            [e.get("ObjectName") for e in base_exports]:
        problems.append({"code": "EXPORT_ORDER_CHANGED"})
        return
    for before, current in zip(base_exports, after_exports):
        if current.get("ObjectName") in allowed:
            continue
        for field in EXPORT_FIELDS:
            if current.get(field) != before.get(field):
                problems.append({"code": "VANILLA_EXPORT_CHANGED",
                                 "export": current.get("ObjectName"), "field": field})
                break


# ---------------------------------------------------------------------------
# Cook / readback (UAssetGUI), optional
# ---------------------------------------------------------------------------


def cook_readback(source_json: Path, destination: Path, readback: Path) -> dict:
    if not UASSET_GUI.is_file():
        raise AttachBoxError("UAssetGUI is missing", code="R72_COOK_TOOL_MISSING")
    destination.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run([str(UASSET_GUI), "fromjson", str(source_json),
                                str(destination)], capture_output=True, text=True, timeout=900)
    if completed.returncode != 0 or not destination.is_file():
        raise AttachBoxError("UAssetGUI fromjson failed", code="R72_COOK_FAILED",
                             details={"stderr": completed.stderr[-1200:]})
    readback.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run([str(UASSET_GUI), "tojson", str(destination),
                                str(readback), "VER_UE4_27"],
                               capture_output=True, text=True, timeout=900)
    if completed.returncode != 0 or not readback.is_file():
        raise AttachBoxError("UAssetGUI tojson failed", code="R72_READBACK_FAILED",
                             details={"stderr": completed.stderr[-1200:]})
    return {"cooked": str(destination), "readback": str(readback),
            "size": destination.stat().st_size,
            "uexp": str(destination.with_suffix(".uexp")),
            "uexpSize": destination.with_suffix(".uexp").stat().st_size
            if destination.with_suffix(".uexp").is_file() else 0}


def verify_readback(expected: Mapping[str, Any], readback: Mapping[str, Any],
                    registrations: Sequence[SlotRegistration]) -> dict:
    regs = sorted(registrations, key=lambda r: r.attach_row)
    max_row = max(r.attach_row for r in regs)
    if len(expected.get("Exports") or []) != len(readback.get("Exports") or []):
        raise AttachBoxError("export count changed after cook", code="R72_READBACK_MISMATCH")
    elements = _make_array(readback)
    if len(elements) != max_row + 1:
        raise AttachBoxError("button array changed after cook", code="R72_READBACK_MISMATCH")
    for reg in regs:
        widget = find_export(readback, reg.widget_name())
        if widget is None:
            raise AttachBoxError("research widget missing after cook",
                                 code="R72_READBACK_MISMATCH",
                                 details={"row": reg.attach_row})
        if int(property_node(widget, "attach_number")["Value"]) != reg.attach_row:
            raise AttachBoxError("attach_number changed after cook",
                                 code="R72_READBACK_MISMATCH")
        if var_name({"Variable": elements[reg.attach_row].get("Variable")}) != reg.widget_name():
            raise AttachBoxError("array element changed after cook",
                                 code="R72_READBACK_MISMATCH",
                                 details={"row": reg.attach_row})
    if int(_loop_bound_node(readback)["Value"]) != max_row:
        raise AttachBoxError("loop end changed after cook", code="R72_READBACK_MISMATCH")
    if readback.get("NameMap") != expected.get("NameMap"):
        raise AttachBoxError("NameMap changed after cook", code="R72_READBACK_MISMATCH")
    return {"status": "PASS", "exports": len(readback.get("Exports") or []),
            "arrayLength": len(elements), "loopEnd": max_row,
            "readbackSha256": sha256_value(readback)}
