"""Mount the game's native dropdowns and wire weapon-to-attachment selection."""
from __future__ import annotations

from copy import deepcopy

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K
from r72_research_dropdown_catalog import write_candidate_catalog
from scripts.sdk_cooked_imports import add_names, remap_import


NATIVE_DONOR = ("G2_depart/Content/TD_Dynamic_Crosshair/UI_main_button/L9/"
                "UI_child_option_setting_bar_1")
WEAPON = "ResearchWeaponDropdown"
ATTACHMENT = "ResearchAttachmentDropdown"
SELECTION_EVENT = "ResearchWeaponChanged"


def prop(kind, name, value, **options):
    return {
        "$type": f"UAssetAPI.PropertyTypes.Objects.{kind}PropertyData, UAssetAPI",
        "Name": name, "ArrayIndex": 0, "PropertyGuid": None, "IsZero": False,
        "PropertyTagFlags": "None", "PropertyTypeName": None,
        "PropertyTagExtensions": "NoExtension", "Value": value, **options,
    }


def export_index(asset, export):
    return asset["Exports"].index(export) + 1


def append_export(asset, export):
    asset["Exports"].append(export)
    asset["DependsMap"].append([])
    if export["ObjectName"] not in asset["NameMap"]:
        asset["NameMap"].append(export["ObjectName"])
    return len(asset["Exports"])


def native_function(asset, name, owner):
    imports = asset["Imports"]
    prototype, = (item for item in imports if item["ObjectName"] == "AddOption"
                  and item["ClassName"] == "Function")
    item = dict(prototype, ObjectName=name, OuterIndex=owner)
    if item not in imports:
        imports.append(item)
    if name not in asset["NameMap"]:
        asset["NameMap"].append(name)
    return -imports.index(item) - 1


def add_dropdown(asset, donor, prototype, canvas, widget_class, name, labels, x):
    widget = deepcopy(prototype)
    native = lambda index: remap_import(asset, donor, index)
    for field in ("ClassIndex", "TemplateIndex"):
        widget[field] = native(widget[field])
    for field, values in widget.items():
        if field.endswith("Dependencies"):
            widget[field] = [native(ref) for ref in values if ref < 0]
    widget.update(ObjectName=name, OuterIndex=K.property_value(widget_class, "WidgetTree"))
    widget["CreateBeforeCreateDependencies"] = [widget["OuterIndex"]]
    for node in K.walk(widget["Data"]):
        if K.type_name(node) == "ObjectPropertyData" and node["Value"] < 0:
            node["Value"] = native(node["Value"])
    widget["Data"].append(prop("Array", "DefaultOptions", [
        prop("Str", str(index), label) for index, label in enumerate(labels)
    ], ArrayType="StrProperty"))
    if labels:
        widget["Data"].append(prop("Str", "SelectedOption", labels[0]))
    widget["Data"].append(prop("Float", "MaxListHeight", 620.0))

    slot_template = K.property_value(K.named_export(asset, "TextBlock_315"), "Slot")
    slot = deepcopy(asset["Exports"][slot_template - 1])
    canvas_index = export_index(asset, canvas)
    widget_index = append_export(asset, widget)
    slot.update(ObjectName=name + "Slot", OuterIndex=canvas_index)
    slot["CreateBeforeCreateDependencies"] = [canvas_index]
    slot["CreateBeforeSerializationDependencies"] = [widget_index]
    for node in slot["Data"]:
        if node["Name"] == "Parent":
            node["Value"] = canvas_index
        elif node["Name"] == "Content":
            node["Value"] = widget_index
        elif node["Name"] == "LayoutData":
            offsets, = node["Value"]
            positions = {"Left": x, "Top": 155.0, "Right": 560.0, "Bottom": 54.0}
            for pos in offsets["Value"]:
                pos["Value"] = positions[pos["Name"]]
    slot["Data"].append(prop("Int", "ZOrder", 20))
    slot_index = append_export(asset, slot)
    next(p for p in widget["Data"] if p["Name"] == "Slot")["Value"] = slot_index
    widget["CreateBeforeSerializationDependencies"].append(slot_index)
    slots = K.property_value(canvas, "Slots")
    slots.append(prop("Object", str(len(slots)), slot_index))
    canvas["CreateBeforeSerializationDependencies"].append(slot_index)

    source_class = K.named_export(donor, "UI_child_option_setting_bar_1_C")
    field = deepcopy(next(p for p in source_class["LoadedProperties"] if p["Name"] == prototype["ObjectName"]))
    field.update(Name=name, PropertyClass=widget["ClassIndex"])
    widget_class["LoadedProperties"].append(field)
    if widget["ClassIndex"] not in widget_class["CreateBeforeSerializationDependencies"]:
        widget_class["CreateBeforeSerializationDependencies"].append(widget["ClassIndex"])
    return widget["ClassIndex"]


def pointer(owner=0, *path):
    return {"$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
            "New": {"$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI",
                    "Path": list(path), "ResolvedOwner": owner}}


def string(value):
    return type_node("EX_UnicodeStringConst", Value=value)


def install_selection_event(asset, donor, widget_class, combo_class, options):
    index = len(asset["Exports"]) + 1
    class_index = export_index(asset, widget_class)
    donor_event, = (e for e in donor["Exports"] if "OnSelectionChangedEvent" in e["ObjectName"])
    event = deepcopy(donor_event)
    event.update(ObjectName=SELECTION_EVENT, OuterIndex=class_index)
    for name in ("ClassIndex", "TemplateIndex"):
        event[name] = remap_import(asset, donor, event[name])
    enum = event["LoadedProperties"][1]
    enum["Enum"] = remap_import(asset, donor, enum["Enum"])
    source_add, = (-i for i, item in enumerate(donor["Imports"], 1) if item["ObjectName"] == "AddOption")
    remap_import(asset, donor, source_add)
    strings, = (-i for i, item in enumerate(asset["Imports"], 1)
                if item["ObjectName"] == "KismetStringLibrary")
    add, clear, select = (native_function(asset, name, combo_class)
                          for name in ("AddOption", "ClearOptions", "SetSelectedIndex"))
    equal = native_function(asset, "EqualEqual_StrStr", strings)

    def attachment_call(ref, *params):
        command = type_node("EX_FinalFunction", StackNode=ref, Parameters=list(params))
        return type_node("EX_Context",
                         ObjectExpression=type_node("EX_InstanceVariable", Variable=pointer(class_index, ATTACHMENT)),
                         Offset=C.vm_size(command, asset), PropertyType=0, RValuePointer=pointer(),
                         ContextExpression=command)

    selected = type_node("EX_LocalVariable", Variable=pointer(index, "SelectedItem"))
    code = []
    offset = 0
    for label, items in options:
        condition = type_node("EX_CallMath", StackNode=equal, Parameters=[selected, string(label)])
        branch = type_node("EX_JumpIfNot", CodeOffset=0, BooleanExpression=condition)
        block = [branch, attachment_call(clear), *(attachment_call(add, string(item)) for item in items)]
        if items:
            block.append(attachment_call(select, type_node("EX_IntConst", Value=0)))
        block.append(type_node("EX_Return", ReturnExpression=type_node("EX_Nothing")))
        code.extend(block)
        offset += sum(C.vm_size(node, asset) for node in block)
        branch["CodeOffset"] = offset
    code.extend(deepcopy(donor_event["ScriptBytecode"][-2:]))
    event["ScriptBytecode"] = code
    event["ScriptBytecodeSize"] = sum(C.vm_size(node, asset) for node in code)
    event["ScriptBytecodeRaw"] = None
    event["SerializationBeforeSerializationDependencies"] = [enum["Enum"]]
    event["CreateBeforeSerializationDependencies"] = [add, clear, select, equal, index, class_index]
    event["CreateBeforeCreateDependencies"] = [class_index]
    append_export(asset, event)
    widget_class["FuncMap"].append([SELECTION_EVENT, index])
    widget_class["Children"].insert(0, index)
    widget_class["CreateBeforeSerializationDependencies"].append(index)

    source = K.property_value(K.named_export(donor, "ComponentDelegateBinding_0"), "ComponentDelegateBindings")
    row = deepcopy(next(r for r in source if r["Value"][1]["Value"] == "OnSelectionChanged"))
    mapping = {"ComponentPropertyName": WEAPON, "FunctionNameToBind": SELECTION_EVENT}
    for field in row["Value"]:
        if field["Name"] in mapping:
            field["Value"] = mapping[field["Name"]]
    dest = K.property_value(K.named_export(asset, "ComponentDelegateBinding_0"), "ComponentDelegateBindings")
    dest.append(row)
    D.decode(asset, event)


def patch_dropdown_widget(asset, donor, catalog, *, initially_hidden=()):
    options = [(weapon["label"], [row["label"] for row in weapon["attachments"]])
               for weapon in catalog.values()]
    K.require(bool(options) and len({label for label, _ in options}) == len(options),
            "weapon dropdown needs distinct labels")
    K.require(all(len(set(labels)) == len(labels) for _, labels in options),
            "attachment dropdown needs distinct labels within each weapon")
    K.require(all("\0" not in label for weapon, items in options for label in (weapon, *items)),
            "dropdown labels must not contain NUL")
    prototype = K.named_export(donor, "ComboBoxString_setting")
    # Copy serialized FNames used by the native Slate style and delegate.
    # A missing FName aborts UAssetGUI's write even when the JSON is valid.
    existing_names = set(donor["NameMap"])
    style_names = (value for node in K.walk(prototype["Data"]) for value in node.values()
                   if isinstance(value, str) and value in existing_names)
    add_names(asset, (*style_names, "OnSelectionChanged", "SelectionType", "SelectedItem",
                      "DefaultOptions", "SelectedOption", "MaxListHeight", "StrProperty"))
    canvas = K.named_export(asset, "CanvasPanel_main")
    widget_class = K.named_export(asset, "UI_attach_box_main_C")
    visible = [label for label, _ in options if label not in initially_hidden]
    combo_class = add_dropdown(asset, donor, prototype, canvas, widget_class,
                               WEAPON, visible, 180.0)
    add_dropdown(asset, donor, prototype, canvas, widget_class, ATTACHMENT, options[0][1], 800.0)
    install_selection_event(asset, donor, widget_class, combo_class, options)


def candidate_patch(baseline, output):
    from r72_feedback_candidate import extract_base

    catalog = write_candidate_catalog(baseline, output=output / "research-catalog")
    donor = K.gui_to_json(extract_base(NATIVE_DONOR, output), output / "native-dropdown-readback.json")
    return lambda asset: patch_dropdown_widget(asset, donor, catalog)
