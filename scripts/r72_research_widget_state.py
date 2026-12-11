"""Display selected-item eligibility from live research balance and ownership."""
from __future__ import annotations

from copy import deepcopy

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K
from r72_research_dropdown_catalog import write_candidate_catalog
from r72_research_dropdown_widget import add_names, export_index, native_function, pointer, string
from r72_research_purchase_widget import (
    BUY_BUTTON, BUY_EVENT, DETAIL_EVENT, add_canvas_widget, change_display, label,
    register_event, register_field,
)


REFRESH = "ResearchRefreshStatus"
ROW = "ResearchSelectedRow"
COST = "ResearchSelectedCost"
CAN_BUY = "ResearchCanBuy"
STATUS = {
    "ResearchAvailable": ("可研发", (0.82, 0.82, 0.82)),
    "ResearchInsufficient": ("目前研究点数不足", (0.38, 0.38, 0.38)),
    "ResearchOwned": ("已研发", (1.0, 0.65, 0.13)),
}


def call(name, *args):
    return type_node("EX_LocalVirtualFunction", VirtualFunctionName=name, Parameters=list(args))


def instance(owner, name):
    return type_node("EX_InstanceVariable", Variable=pointer(owner, name))


def assignment(owner, name, value):
    return type_node("EX_Let", Value=pointer(owner, name), Variable=instance(owner, name), Expression=value)


def insert(asset, function, index, code):
    position = D.decode(asset, function)["nodes"][index]["address"]
    D.relocate(function, position, sum(C.vm_size(node, asset) for node in code))
    function["ScriptBytecode"][index:index] = code
    D.decode(asset, function)


def refresh_code(asset, widget_class):
    owner = export_index(asset, widget_class)
    index = len(asset["Exports"]) + 1
    purchase = K.function_export(asset, "Do_upgrade_attach")
    stock = purchase["ScriptBytecode"]
    code = deepcopy([stock[0], *stock[6:9], *stock[11:13]])
    valid, read_owned, set_owned, contains, read_points, affordable = code
    source_index = export_index(asset, purchase)
    locals_by_name = {p["Name"]: p for p in purchase["LoadedProperties"]}
    borrowed = [deepcopy(locals_by_name[n]) for n in (
        "CallFunc_IsValid_ReturnValue", "CallFunc_Array_Contains_ReturnValue",
        "CallFunc_update_tech_point_tech_point_current", "CallFunc_GreaterEqual_FloatFloat_ReturnValue")]

    contains["AssignmentExpression"]["ContextExpression"]["Parameters"][1] = instance(owner, ROW)
    affordable["AssignmentExpression"]["Parameters"][1] = instance(owner, COST)
    for node in K.walk(code):
        if C.type_name(node) == "FFieldPath" and node["ResolvedOwner"] == source_index:
            K.require(node["Path"][0] in {p["Name"] for p in borrowed}, "unexpected research local")
            node["ResolvedOwner"] = index

    native_widget, = (-i for i, item in enumerate(asset["Imports"], 1) if item["ObjectName"] == "Widget")
    visibility = native_function(asset, "SetVisibility", native_widget)
    enabled = native_function(asset, "SetIsEnabled", native_widget)
    row_exists = native_function(asset, "NotEqual_IntInt",
        next(-i for i, item in enumerate(asset["Imports"], 1) if item["ObjectName"] == "KismetMathLibrary"))

    def test(flag):
        return type_node("EX_JumpIfNot", CodeOffset=0, BooleanExpression=flag)

    def use_state(name, allowed):
        flag = type_node("EX_True" if allowed else "EX_False")
        return [
            type_node("EX_LetBool", VariableExpression=instance(owner, CAN_BUY),
                      AssignmentExpression=flag),
            change_display(asset, owner, BUY_BUTTON, enabled, flag),
            *(change_display(asset, owner, status, visibility,
                             type_node("EX_ByteConst", Value=0 if status == name else 1))
              for status in STATUS),
            type_node("EX_Return", ReturnExpression=type_node("EX_Nothing")),
        ]

    ready = test(valid["VariableExpression"])
    row_selected = test(type_node("EX_CallMath", StackNode=row_exists,
                                  Parameters=[instance(owner, ROW), type_node("EX_IntConst", Value=0)]))
    owned = test(contains["VariableExpression"])
    funded = test(affordable["VariableExpression"])
    result = [valid, ready, row_selected, read_owned, set_owned, contains, owned, *use_state("ResearchOwned", False)]
    address = lambda: sum(C.vm_size(node, asset) for node in result)
    owned["CodeOffset"] = address()
    result.extend([read_points, affordable, funded, *use_state("ResearchAvailable", True)])
    funded["CodeOffset"] = address()
    result.extend(use_state("ResearchInsufficient", False))
    ready["CodeOffset"] = row_selected["CodeOffset"] = address()
    result.extend([*use_state(None, False), type_node("EX_EndOfScript")])
    return borrowed, result


def patch_research_state(asset, catalog):
    widget_class = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, widget_class)
    integer, = (p for p in K.function_export(asset, "Do_upgrade_attach")["LoadedProperties"]
                if p["Name"] == "attach_number")
    widget_class["LoadedProperties"].append(dict(integer, Name=ROW,
        PropertyFlags="CPF_BlueprintVisible, CPF_Transient"))
    register_field(widget_class, "tech_point_current", COST)
    register_field(widget_class, "can_click?", CAN_BUY)
    add_names(asset, (ROW, COST, CAN_BUY, "ToolTipText"))

    for name, (caption, color) in STATUS.items():
        widget = add_canvas_widget(asset, name, "TextBlock_315", (180., 240., 900., 44.), 20)
        label(widget, caption, 25)
        next(p for p in widget["Data"] if p["Name"] == "Visibility")["Value"] = "ESlateVisibility::Collapsed"
        rgba = K.property_value(widget, "ColorAndOpacity")[0]["Value"][0]["Value"]
        rgba.update(zip("RGB", map(K.f32, color)))
        if name == "ResearchInsufficient":
            tooltip = deepcopy(next(p for p in widget["Data"] if p["Name"] == "Text"))
            tooltip.update(Name="ToolTipText", Value="ResearchInsufficientTooltip")
            widget["Data"].append(tooltip)
        register_field(widget_class, "TextBlock_tech_point", name)

    borrowed, code = refresh_code(asset, widget_class)
    event = deepcopy(K.function_export(asset, BUY_EVENT))
    event["LoadedProperties"] = borrowed
    register_event(asset, widget_class, event, REFRESH, code)

    rows = {row["label"]: row for weapon in catalog.values() for row in weapon["attachments"]}
    detail = K.function_export(asset, DETAIL_EVENT)
    code = detail["ScriptBytecode"]
    for index in reversed(range(len(code) - 1)):
        if C.type_name(code[index + 1]) != "EX_Return":
            continue
        K.require("ResearchDetails.SetText" in D.render(asset, code[index]), "research details dispatch changed")
        cond = code[index - 1].get("BooleanExpression")
        row = rows[cond["Parameters"][1]["Value"]] if cond else None
        insert(asset, detail, index + 1, [
            assignment(owner, ROW, type_node("EX_IntConst", Value=row["row"] if row else 0)),
            assignment(owner, COST, type_node("EX_FloatConst",
                                              Value=K.f32(row["cost"]) if row and row["cost"] else "+0")),
            call(REFRESH),
        ])

    construct = K.function_export(asset, "Construct")
    first = next(iter(next(iter(catalog.values()))["attachments"]), None)
    insert(asset, construct, 1, [call(DETAIL_EVENT, string(first["label"] if first else ""),
                                      type_node("EX_ByteConst", Value=0))])
    ownership_refresh = K.function_export(asset, "update_attach_have")
    K.require(D.render(asset, ownership_refresh["ScriptBytecode"][10]) == "apply_tenshi_slot()",
            "retail ownership refresh changed")
    insert(asset, ownership_refresh, 11, [call(REFRESH)])

    buy = K.function_export(asset, BUY_EVENT)
    # Harden dispatch as well as the widget's visual enabled state.
    guard = type_node("EX_JumpIfNot", CodeOffset=0, BooleanExpression=instance(owner, CAN_BUY))
    guard["CodeOffset"] = buy["ScriptBytecode"][0]["CodeOffset"] + C.vm_size(guard, asset)
    insert(asset, buy, 1, [guard])


def candidate_patch(baseline, output):
    catalog = write_candidate_catalog(baseline, output=output / "research-catalog")
    return lambda asset: patch_research_state(asset, catalog)
