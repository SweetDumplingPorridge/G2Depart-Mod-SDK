"""Use the selected attachment with the original confirmation and save flow."""
from __future__ import annotations

from copy import deepcopy

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K
from r72_research_dropdown_catalog import write_candidate_catalog
from r72_research_dropdown_widget import (
    ATTACHMENT, SELECTION_EVENT, add_names, append_export, export_index,
    native_function, pointer, prop, string,
)


BUY_EVENT = "ResearchBuySelected"
DETAIL_EVENT = "ResearchShowSelection"
BUY_BUTTON = "ResearchButton"
DETAIL = "ResearchDetails"
EMPTY_DETAILS = "当前武器没有可研发配件"
CHECKED_EVENTS = (SELECTION_EVENT, BUY_EVENT, DETAIL_EVENT)


def add_canvas_widget(asset, name, template, bounds, layer):
    canvas = K.named_export(asset, "CanvasPanel_main")
    parent = export_index(asset, canvas)
    old = K.named_export(asset, template)
    widget = deepcopy(old)
    # Use a fixed top-left slot in the original 1920x1080 canvas.
    slot = deepcopy(asset["Exports"][K.property_value(K.named_export(asset, "TextBlock_315"), "Slot") - 1])
    old_slot = K.property_value(widget, "Slot")
    widget.update(ObjectName=name)
    widget["CreateBeforeSerializationDependencies"].remove(old_slot)
    idx = append_export(asset, widget)
    slot.update(ObjectName=name + "Slot", OuterIndex=parent)
    slot["CreateBeforeSerializationDependencies"] = [idx]
    slot["CreateBeforeCreateDependencies"] = [parent]
    offsets, = K.property_value(slot, "LayoutData")
    for ordinal, part in enumerate(offsets["Value"]):
        part["Value"] = bounds[ordinal]
    for field in slot["Data"]:
        if field["Name"] in ("Parent", "Content"):
            field["Value"] = parent if field["Name"] == "Parent" else idx
    slot["Data"].append(prop("Int", "ZOrder", layer))
    slot_index = append_export(asset, slot)
    next(p for p in widget["Data"] if p["Name"] == "Slot")["Value"] = slot_index
    widget["CreateBeforeSerializationDependencies"].append(slot_index)
    slots = K.property_value(canvas, "Slots")
    slots.append(prop("Object", str(len(slots)), slot_index))
    canvas["CreateBeforeSerializationDependencies"].append(slot_index)
    return widget


def label(widget, value, font_size, *, wrap=False):
    text = next(p for p in widget["Data"] if p["Name"] == "Text")
    text.update(CultureInvariantString=value, Value=widget["ObjectName"])
    for entry in K.property_value(widget, "Font"):
        if entry["Name"] == "Size":
            entry["Value"] = font_size
    widget["Data"].append(prop("Enum", "Visibility", "ESlateVisibility::HitTestInvisible",
                               EnumType="ESlateVisibility", InnerType=None))
    if wrap:
        widget["Data"].append(prop("Bool", "AutoWrapText", True))


def register_field(widget_class, source, name):
    field, = (p for p in widget_class["LoadedProperties"] if p["Name"] == source)
    widget_class["LoadedProperties"].append(dict(field, Name=name))


def register_event(asset, widget_class, event, name, code, widget=None, delegate=None):
    owner = export_index(asset, widget_class)
    index = len(asset["Exports"]) + 1
    event.update(ObjectName=name, ScriptBytecode=code,
                 ScriptBytecodeSize=sum(C.vm_size(node, asset) for node in code),
                 ScriptBytecodeRaw=None)
    references = [index, owner]
    for node in K.walk(code):
        ref = node.get("StackNode")
        if ref is not None and ref not in references:
            references.append(ref)
        if C.type_name(node) == "EX_ObjectConst" and node["Value"] not in references:
            references.append(node["Value"])
    event["CreateBeforeSerializationDependencies"] = references
    append_export(asset, event)
    widget_class["FuncMap"].append([name, index])
    widget_class["Children"].insert(0, index)
    widget_class["CreateBeforeSerializationDependencies"].append(index)
    if widget:
        rows = K.property_value(K.named_export(asset, "ComponentDelegateBinding_0"), "ComponentDelegateBindings")
        row = deepcopy(next(r for r in rows if r["Value"][1]["Value"] == delegate))
        row["Value"][0]["Value"] = widget
        row["Value"][2]["Value"] = name
        rows.append(row)
    D.decode(asset, event)


def change_display(asset, owner, widget, stack, *params, result=None):
    call = type_node("EX_FinalFunction", StackNode=stack, Parameters=list(params))
    return type_node("EX_Context",
                     ObjectExpression=type_node("EX_InstanceVariable", Variable=pointer(owner, widget)),
                     Offset=C.vm_size(call, asset), PropertyType=0, RValuePointer=result or pointer(),
                     ContextExpression=call)


def dispatch(asset, value, equal, cases, *, prelude=(), fallback=()):
    code = list(prelude)
    offset = sum(C.vm_size(node, asset) for node in code)
    done = type_node("EX_Return", ReturnExpression=type_node("EX_Nothing"))
    for name, action in cases:
        test = type_node("EX_CallMath", StackNode=equal, Parameters=[value, string(name)])
        skip = type_node("EX_JumpIfNot", CodeOffset=0, BooleanExpression=test)
        block = [skip, action, deepcopy(done)]
        offset += sum(C.vm_size(node, asset) for node in block)
        skip["CodeOffset"] = offset
        code.extend(block)
    return [*code, *fallback, done, type_node("EX_EndOfScript")]


def describe(row):
    return f'{row["label"]}    研发费用 {row["cost"]:,.0f}\n\n{row["effect"]}'


def patch_purchase_widget(asset, catalog):
    rows = {}
    for weapon in catalog.values():
        for row in weapon["attachments"]:
            previous = rows.setdefault(row["label"], row)
            K.require(previous["row"] == row["row"], "two attachment rows share a research label")
    first = next(iter(next(iter(catalog.values()))["attachments"]), None)
    widget_class = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, widget_class)
    add_names(asset, ("ESlateVisibility::HitTestInvisible", "AutoWrapText"))
    add_canvas_widget(asset, BUY_BUTTON, "Button_top_L", (1430., 155., 250., 54.), 20)
    label(add_canvas_widget(asset, "ResearchButtonLabel", "TextBlock_315", (1510., 155., 130., 54.), 21),
          "研发", 32)
    label(add_canvas_widget(asset, DETAIL, "TextBlock_315", (180., 275., 1500., 400.), 20),
          describe(first) if first else EMPTY_DETAILS, 30, wrap=True)
    register_field(widget_class, "Button_top_L", BUY_BUTTON)
    register_field(widget_class, "TextBlock_tech_point", DETAIL)
    grid = K.named_export(asset, "CanvasPanel_attach")
    grid["Data"].append(prop("Enum", "Visibility", "ESlateVisibility::Collapsed",
                             EnumType="ESlateVisibility", InnerType=None))

    def imported(name):
        ref, = (-i for i, x in enumerate(asset["Imports"], 1) if x["ObjectName"] == name)
        return ref

    equal = imported("EqualEqual_StrStr")
    fetch = native_function(asset, "GetSelectedOption", imported("ComboBoxString"))
    to_text = native_function(asset, "Conv_StringToText", imported("KismetTextLibrary"))
    display = native_function(asset, "SetText", imported("TextBlock"))
    selection = deepcopy(K.function_export(asset, SELECTION_EVENT))
    datum = type_node("EX_LocalVariable", Variable=pointer(len(asset["Exports"]) + 1, "SelectedItem"))

    def set_details(value):
        text = type_node("EX_CallMath", StackNode=to_text, Parameters=[string(value)])
        return change_display(asset, owner, DETAIL, display, text)

    code = dispatch(asset, datum, equal, ((key, set_details(describe(row))) for key, row in rows.items()),
                    fallback=(set_details(EMPTY_DETAILS),))
    register_event(asset, widget_class, selection, DETAIL_EVENT, code, ATTACHMENT, "OnSelectionChanged")

    # The empty dropdown can be cleared without emitting OnSelectionChanged.
    # Explicitly clear the displayed details when the weapon has no options.
    weapon_event = K.function_export(asset, SELECTION_EVENT)
    code = weapon_event["ScriptBytecode"]
    refresh = type_node("EX_LocalVirtualFunction", VirtualFunctionName=DETAIL_EVENT,
                        Parameters=[string(""), type_node("EX_ByteConst", Value=0)])
    measured = D.decode(asset, weapon_event)["nodes"]
    empty_returns = [measured[i + 1] for i, item in enumerate(code[:-1])
                     if D.render(asset, item).endswith(".ClearOptions()")
                     and C.type_name(code[i + 1]) == "EX_Return"]
    for node in reversed(empty_returns):
        D.relocate(weapon_event, node["address"], C.vm_size(refresh, asset))
        code.insert(node["index"], deepcopy(refresh))
    D.decode(asset, weapon_event)

    source = K.function_export(asset,
        "BndEvt__Button_top_L_K2Node_ComponentBoundEvent_6_OnButtonClickedEvent__DelegateSignature")
    purchase = deepcopy(source)
    item_ptr = pointer(len(asset["Exports"]) + 1, "SelectedItem")
    selected = type_node("EX_LocalVariable", Variable=item_ptr)
    purchase["LoadedProperties"] = [dict(selection["LoadedProperties"][0], PropertyFlags="CPF_None")]
    read_selected = type_node("EX_Let", Value=item_ptr, Variable=selected,
                              Expression=change_display(asset, owner, ATTACHMENT, fetch, result=item_ptr))
    allowed = type_node("EX_InstanceVariable", Variable=pointer(owner, "can_click?"))
    allow_guard = type_node("EX_JumpIfNot", CodeOffset=0, BooleanExpression=allowed)
    actions = ((key, type_node("EX_LocalVirtualFunction", VirtualFunctionName="creat_check_UI",
                               Parameters=[type_node("EX_IntConst", Value=row["row"])]))
               for key, row in rows.items())
    code = dispatch(asset, selected, equal, actions, prelude=(allow_guard, read_selected))
    allow_guard["CodeOffset"] = sum(C.vm_size(st, asset) for st in code[:-2])
    register_event(asset, widget_class, purchase, BUY_EVENT, code, BUY_BUTTON, "OnClicked")


def candidate_patch(baseline, output):
    catalog = write_candidate_catalog(baseline, output=output / "research-catalog")
    return lambda asset: patch_purchase_widget(asset, catalog)
