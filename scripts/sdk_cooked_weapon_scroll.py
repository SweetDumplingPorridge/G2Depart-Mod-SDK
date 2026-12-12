"""Wrap the cooked weapon picker in a native vertical UMG viewport."""

from scripts.sdk_cooked_character_scroll import append_scroll_pair

_PICKER = "VerticalBox_88"
_CANVAS = "CanvasPanel_196"
_TREE = "WidgetTree"


def _property(export, name):
    matches = [prop for prop in export.get("Data") or () if prop["Name"] == name]
    if len(matches) != 1:
        raise ValueError(f"{export['ObjectName']} must contain one {name} property")
    return matches[0]


def _one(exports, object_name):
    matches = [index for index, export in enumerate(exports, 1)
               if export["ObjectName"] == object_name]
    if len(matches) != 1:
        raise ValueError(f"{object_name} must appear exactly once")
    return matches[0]


def _owner(exports, content_id):
    slots = [index for index, export in enumerate(exports, 1)
             if any(prop["Name"] == "Content" and prop.get("Value") == content_id
                    for prop in export.get("Data") or ())]
    if len(slots) != 1:
        raise ValueError("picker content must have exactly one parent slot")
    return slots[0]


def wrap_picker(asset, donor, original_count):
    """Wrap VerticalBox_88 in a native vertical scroll only when rows were added."""
    exports = asset["Exports"]
    tree_id, canvas_id, content_id = (_one(exports, _TREE), _one(exports, _CANVAS),
                                     _one(exports, _PICKER))
    slot_id = _owner(exports, content_id)
    if (exports[content_id - 1]["OuterIndex"] != tree_id
            or exports[slot_id - 1]["OuterIndex"] != canvas_id
            or _property(exports[slot_id - 1], "Parent")["Value"] != canvas_id
            or _property(exports[content_id - 1], "Slot")["Value"] != slot_id):
        raise ValueError("picker canvas slot links changed")
    if len(_property(exports[content_id - 1], "Slots")["Value"]) <= original_count:
        return asset
    append_scroll_pair(asset, donor, name="ScrollBox_primary_weapons", tree_id=tree_id,
                       outer_slot_id=slot_id, content_id=content_id,
                       orientation="Orient_Vertical")
    return asset


def verify_picker_scroll(asset, original_count):
    """Check the readback picker keeps its rows inside one vertical viewport."""
    exports, depends, name_map = asset["Exports"], asset["DependsMap"], asset["NameMap"]
    if len(exports) != len(depends):
        raise ValueError("readback export and dependency tables diverged")
    tree_id, canvas_id, content_id = (_one(exports, _TREE), _one(exports, _CANVAS),
                                     _one(exports, _PICKER))
    rows = [entry["Value"] for entry in _property(exports[content_id - 1], "Slots")["Value"]]
    if len(rows) <= original_count:
        return
    if len(set(rows)) != len(rows):
        raise ValueError("picker rows are duplicated")
    box_id, slot_id = (_one(exports, "ScrollBox_primary_weapons"),
                       _one(exports, "ScrollBoxSlot_primary_weapons"))
    canvas_slot_id = _owner(exports, box_id)
    box, slot, content = (exports[index - 1] for index in (box_id, slot_id, content_id))
    if ([entry["Value"] for entry in _property(box, "Slots")["Value"]] != [slot_id]
            or _property(box, "Orientation")["EnumValue"] != "Orient_Vertical"
            or _property(box, "Slot")["Value"] != canvas_slot_id
            or _property(slot, "Parent")["Value"] != box_id
            or _property(slot, "Content")["Value"] != content_id
            or _property(content, "Slot")["Value"] != slot_id
            or _property(exports[canvas_slot_id - 1], "Content")["Value"] != box_id
            or _property(exports[canvas_slot_id - 1], "Parent")["Value"] != canvas_id
            or exports[canvas_slot_id - 1]["OuterIndex"] != canvas_id
            or slot["OuterIndex"] != box_id
            or box["OuterIndex"] != tree_id or content["OuterIndex"] != tree_id):
        raise ValueError("picker viewport links are not reciprocal")
    linked = [index for index, export in enumerate(exports, 1)
              if export["OuterIndex"] == content_id
              and _property(export, "Parent")["Value"] == content_id]
    if sorted(linked) != sorted(rows):
        raise ValueError("picker row count changed during wrapping")
    for row_id in rows:
        widget = exports[_property(exports[row_id - 1], "Content")["Value"] - 1]
        if widget["OuterIndex"] != tree_id or _property(widget, "Slot")["Value"] != row_id:
            raise ValueError("picker row links are not reciprocal")
    if (box["CreateBeforeSerializationDependencies"] != [slot_id, canvas_slot_id]
            or box["CreateBeforeCreateDependencies"] != [tree_id]
            or slot["CreateBeforeSerializationDependencies"] != [content_id]
            or slot["CreateBeforeCreateDependencies"] != [box_id]
            or content["CreateBeforeSerializationDependencies"].count(slot_id) != 1
            or exports[canvas_slot_id - 1]["CreateBeforeSerializationDependencies"].count(box_id) != 1):
        raise ValueError("picker viewport dependency list changed")
    for required in ("ScrollBox_primary_weapons", "ScrollBoxSlot_primary_weapons",
                     "Orientation", "EOrientation", "Orient_Vertical"):
        if name_map.count(required) != 1:
            raise ValueError(f"readback name {required} is missing or duplicated")
