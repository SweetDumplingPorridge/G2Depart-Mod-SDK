"""Add native wardrobe viewports around the existing rows and outfit panels."""

from __future__ import annotations

import copy

from sdk_cooked_character_scroll import _property, append_scroll_pair
from r72_research_dropdown_widget import add_names

ROOT_CANVAS, ROOT_SLOT, TREE = 171, 175, 388
ROW_PREFIX = "CanvasPanel_character_"
VIEWPORT = (50.0, 660.0, 80.0)  # reference-row Top, Right, Bottom; Left stays 0


def _ref(value):
    return value["Value"]


def _put(export, name, value):
    _property(export, name)["Value"] = value


def _place(export, **offsets):
    layout = _property(export, "LayoutData")["Value"]
    margins = {prop["Name"]: prop for prop in layout}
    values = {prop["Name"]: prop for prop in margins["Offsets"]["Value"]}
    if not offsets.keys() <= values.keys():
        raise ValueError(f"{export['ObjectName']} lacks fixed wardrobe offsets")
    for key, value in offsets.items():
        values[key]["Value"] = value


def _rename(document, export, name):
    if name in document["NameMap"]:
        raise ValueError(f"duplicate wardrobe viewport name {name}")
    document["NameMap"].append(name)
    export["ObjectName"] = name


def _reindex_slots(document, entries):
    for index, entry in enumerate(entries):
        entry["Name"] = str(index)
    add_names(document, (entry["Name"] for entry in entries))


def _row_number(name):
    tail = name[len(ROW_PREFIX):] if name.startswith(ROW_PREFIX) else ""
    return tail if tail.isdigit() else None


def _is_outfit(name, number):
    head = ROW_PREFIX + number + "_C"
    return name.startswith(head) and name[len(head):].split("_")[0].isdigit()


def wrap_wardrobe_scroll(asset, scroll_donor):
    document = copy.deepcopy(asset)
    exports = document["Exports"]
    if len(exports) != len(document["DependsMap"]) or len(exports) < TREE:
        raise ValueError("invalid wardrobe export table")
    root = exports[ROOT_CANVAS - 1]
    if root["ObjectName"] != "CanvasPanel_main_2" or exports[TREE - 1]["ObjectName"] != "WidgetTree":
        raise ValueError("stock wardrobe row canvas changed")
    append_scroll_pair(document, scroll_donor, name="ScrollBox_wardrobe_vertical", tree_id=TREE,
                       outer_slot_id=ROOT_SLOT, content_id=ROOT_CANVAS,
                       orientation="Orient_Vertical")
    for entry in list(_property(root, "Slots")["Value"]):
        outer_id = _ref(entry)
        row_id = _ref(_property(exports[outer_id - 1], "Content"))
        row = exports[row_id - 1]
        row_name = row["ObjectName"]
        number = _row_number(row_name)
        if number is None:
            continue
        slots = _property(row, "Slots")["Value"]
        outfit = []
        for cell in slots:
            slot_id = _ref(cell)
            widget = _ref(_property(exports[slot_id - 1], "Content"))
            if _is_outfit(exports[widget - 1]["ObjectName"], number):
                outfit.append(slot_id)
        if not outfit:
            raise ValueError(f"{row_name} has no wardrobe cards")
        inner_id, viewport_id = len(exports) + 1, len(exports) + 2
        viewport = copy.deepcopy(exports[outfit[0] - 1])
        viewport["OuterIndex"] = row_id
        _put(viewport, "Parent", row_id)
        _put(viewport, "Content", inner_id)
        _place(viewport, Top=VIEWPORT[0], Right=VIEWPORT[1], Bottom=VIEWPORT[2])
        viewport["CreateBeforeSerializationDependencies"] = [inner_id]
        viewport["CreateBeforeCreateDependencies"] = [row_id]
        inner = copy.deepcopy(row)
        inner["Data"] = [copy.deepcopy(p) for p in row.get("Data", []) if p.get("Name") in ("Slots", "Slot")]
        inner["OuterIndex"] = TREE
        moved_entries = [copy.deepcopy(cell) for cell in slots if _ref(cell) in outfit]
        _reindex_slots(document, moved_entries)
        _put(inner, "Slots", moved_entries)
        _put(inner, "Slot", viewport_id)
        inner["CreateBeforeSerializationDependencies"] = list(outfit) + [viewport_id]
        inner["CreateBeforeCreateDependencies"] = [TREE]
        _rename(document, inner, row_name + "_outfits")
        _rename(document, viewport, row_name + "_viewport")
        for slot_id in outfit:
            cell = exports[slot_id - 1]
            cell["OuterIndex"] = inner_id
            _put(cell, "Parent", inner_id)
            cell["CreateBeforeCreateDependencies"] = [inner_id]
            _place(cell, Top="+0")
        viewport_entry = copy.deepcopy(next(c for c in slots if _ref(c) in outfit))
        viewport_entry["Value"] = viewport_id
        slots[:] = [c for c in slots if _ref(c) not in outfit] + [viewport_entry]
        _reindex_slots(document, slots)
        row["CreateBeforeSerializationDependencies"] = [
            ref for ref in row.get("CreateBeforeSerializationDependencies") or [] if ref not in outfit
        ] + [viewport_id]
        exports.extend([inner, viewport])
        document["DependsMap"].extend(([], []))
        append_scroll_pair(document, scroll_donor, name="ScrollBox_" + row_name + "_outfits",
                           tree_id=TREE, outer_slot_id=viewport_id, content_id=inner_id,
                           orientation="Orient_Horizontal")
    return document
