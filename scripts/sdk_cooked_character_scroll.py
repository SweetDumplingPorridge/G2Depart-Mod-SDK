"""Wrap the cooked squad selector in a native horizontal UMG viewport."""

from copy import deepcopy

from scripts.r7_merged_cooked_common import type_name, walk
from scripts.sdk_cooked_imports import add_names, remap_import


def _property(export, name):
    matches = [prop for prop in export["Data"] if prop["Name"] == name]
    if len(matches) != 1:
        raise ValueError(f"{export['ObjectName']} must contain one {name} property")
    return matches[0]


def _replace_dependency(export, previous, current):
    dependencies = export["CreateBeforeSerializationDependencies"]
    if dependencies.count(previous) != 1:
        raise ValueError(f"{export['ObjectName']} has an unexpected dependency on export {previous}")
    dependencies[dependencies.index(previous)] = current


def _orientation(document, donor, value):
    prototype = next((prop for source in (document, donor) for prop in walk(source["Exports"])
                      if isinstance(prop, dict) and type_name(prop) == "BytePropertyData"
                      and prop.get("ByteType") == "FName"
                      and prop.get("EnumType") in {"EHorizontalAlignment", "EVerticalAlignment"}), None)
    if prototype is None:
        raise ValueError("native widget alignment byte property is missing")
    return dict(prototype, Name="Orientation", EnumType="EOrientation", EnumValue=value)


def wrap_character_selector(asset, scroll_donor):
    """Reuse the original canvas viewport and keep its card and click routes."""
    result = deepcopy(asset)
    exports, depends = result["Exports"], result["DependsMap"]
    if len(exports) != len(depends) or len(exports) < 483:
        raise ValueError("unexpected squad selector export table")
    canvas, old_slot, cards, tree = (exports[i - 1] for i in (137, 188, 203, 483))
    if (tuple(e["ObjectName"] for e in (canvas, old_slot, cards, tree))
            != ("CanvasPanel_slot_down", "CanvasPanelSlot_1", "HorizontalBox_slot", "WidgetTree")
            or old_slot["OuterIndex"] != 137 or cards["OuterIndex"] != 483
            or _property(old_slot, "Parent")["Value"] != 137
            or _property(old_slot, "Content")["Value"] != 203
            or _property(cards, "Slot")["Value"] != 188):
        raise ValueError("stock squad selector canvas links changed")
    layout = _property(old_slot, "LayoutData")["Value"]
    offsets = next(prop["Value"] for prop in layout if prop["Name"] == "Offsets")
    if {prop["Name"]: prop["Value"] for prop in offsets} != {"Right": 1700.0, "Bottom": 640.0}:
        raise ValueError("stock squad selector viewport bounds changed")
    append_scroll_pair(
        result, scroll_donor, name="ScrollBox_character_selector",
        tree_id=483, outer_slot_id=188, content_id=203, orientation="Orient_Horizontal",
    )
    return result


def append_scroll_pair(document, donor, *, name, tree_id, outer_slot_id, content_id, orientation):
    """Wrap a linked canvas child without changing its existing viewport slot."""
    if len(donor.get("Exports", ())) < 131:
        raise ValueError("stock scroll donor is missing")
    if orientation not in {"Orient_Horizontal", "Orient_Vertical"}:
        raise ValueError("invalid native scroll orientation")
    exports, depends = document["Exports"], document["DependsMap"]
    old_slot, content = (exports[i - 1] for i in (outer_slot_id, content_id))
    if (_property(old_slot, "Content")["Value"] != content_id
            or _property(content, "Slot")["Value"] != outer_slot_id
            or content["OuterIndex"] != tree_id):
        raise ValueError("scroll content and viewport are not linked")
    slot_name = "ScrollBoxSlot_" + name.removeprefix("ScrollBox_")
    if name in document["NameMap"] or slot_name in document["NameMap"]:
        raise ValueError(f"duplicate scroll viewport name {name}")
    box, slot = (deepcopy(donor["Exports"][i - 1]) for i in (128, 131))
    if (box["ObjectName"], slot["ObjectName"], box["ClassIndex"], slot["ClassIndex"],
            box["TemplateIndex"], slot["TemplateIndex"]) != (
                "ScrollBox_quest_cunos", "ScrollBoxSlot_0", -55, -56, -246, -247):
        raise ValueError("native ScrollBox donor changed")
    box_id, slot_id = len(exports) + 1, len(exports) + 2
    for item, object_name, outer, children in (
        (box, name, tree_id, [slot_id, outer_slot_id]),
        (slot, slot_name, box_id, [content_id]),
    ):
        item.update(
            ObjectName=object_name, OuterIndex=outer,
            ClassIndex=remap_import(document, donor, item["ClassIndex"]),
            TemplateIndex=remap_import(document, donor, item["TemplateIndex"]),
            CreateBeforeCreateDependencies=[outer],
            CreateBeforeSerializationDependencies=children,
            SerializationBeforeSerializationDependencies=[],
        )
        item["SerializationBeforeCreateDependencies"] = [item["ClassIndex"], item["TemplateIndex"]]
    items = _property(box, "Slots")["Value"]
    if len(items) != 1 or items[0]["Value"] != 131:
        raise ValueError("native ScrollBox donor has unexpected children")
    items[0]["Value"] = slot_id
    _property(box, "Slot")["Value"] = outer_slot_id
    _property(slot, "Parent")["Value"] = box_id
    _property(slot, "Content")["Value"] = content_id
    box["Data"].append(_orientation(document, donor, orientation))
    _replace_dependency(old_slot, content_id, box_id)
    _replace_dependency(content, outer_slot_id, slot_id)
    _property(old_slot, "Content")["Value"] = box_id
    _property(content, "Slot")["Value"] = slot_id
    exports.extend((box, slot))
    depends.extend(([], []))
    add_names(document, (
        box["ObjectName"], slot["ObjectName"], "Orientation", "EOrientation", orientation,
        "Visibility", "ESlateVisibility", "ESlateVisibility::SelfHitTestInvisible",
    ))
    return box_id
