"""Render the live eligibility state of each native research dropdown option."""
from __future__ import annotations

import argparse
from bisect import bisect_left
from copy import deepcopy
from itertools import accumulate
from pathlib import Path

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K
from r72_research_dropdown_widget import (
    ATTACHMENT, add_names, export_index, native_function, pointer, remap_import, string,
)
from r72_research_option_order import FunctionCode, REORDER
from r72_research_purchase_widget import register_event
from r72_research_widget_state import insert, instance


BASELINE = "goal-smg-save-load-boundary"
PAK = "G2_R72_GoalResearchRowStyles_P.pak"
STABLE_OPEN_PAK = "G2_R72_GoalResearchRowStableOpen_P.pak"
MANAGED_ROWS_PAK = "G2_R72_GoalResearchManagedRows_P.pak"
NO_ROW_TOOLTIP_PAK = "G2_R72_ProbeResearchPopupSwitch_P.pak"
DEFAULT_ROW_RENDERER_PAK = "G2_R72_ProbeResearchDefaultRow_P.pak"
ASSET = "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/attach_box/UI_attach_box_main"
GENERATE = "ResearchGenerateAttachmentRow"
STATE_ARRAYS = ("ResearchInsufficientOptions", "ResearchOwnedOptions", "ResearchLockedOptions")
STYLES = (
    ((0.74, 0.74, 0.74), (0.025, 0.025, 0.025), ""),
    ((0.11, 0.11, 0.11), (0.93, 0.93, 0.93), "目前研究点数不足"),
    ((1.0, 0.65, 0.13), (0.025, 0.025, 0.025), ""),
    ((0.22, 0.22, 0.22), (0.93, 0.93, 0.93), ""),
)
HATCH = "G_image_attach_4-2_D"
ROW_WIDGET = "WBP_R72ResearchRow"
ROW_WIDGET_RELATIVE = f"MCPGenerated/R72/ResearchRow/{ROW_WIDGET}"


def imported(asset, name):
    index, = (-i for i, item in enumerate(asset["Imports"], 1) if item["ObjectName"] == name)
    return index


def context(asset, target, fn, *parameters, result=None):
    method = type_node("EX_FinalFunction", StackNode=fn, Parameters=list(parameters))
    return type_node("EX_Context", Offset=C.vm_size(method, asset), PropertyType=0,
                     ObjectExpression=target, RValuePointer=result or pointer(), ContextExpression=method)


def update_option_states(asset, reorder, catalog, owner):
    array_class = imported(asset, "KismetArrayLibrary")
    array_default = type_node("EX_ObjectConst", Value=imported(asset, "Default__KismetArrayLibrary"))
    add = native_function(asset, "Array_Add", array_class)
    clear = native_function(asset, "Array_Clear", array_class)
    selection = []
    for weapon in catalog.values():
        selection.append((None, None))
        for state in range(4):
            selection.extend((row["label"], state) for row in weapon["attachments"]
                             if state != 3 or row["prerequisite"])
    original = reorder["ScriptBytecode"]
    addresses = D.decode(asset, reorder)["nodes"]
    insertions = {}
    actual = []
    for index, node in enumerate(original):
        target = node.get("ContextExpression", {})
        if "StackNode" not in target or C.variable_name(node.get("ObjectExpression")) != ATTACHMENT:
            continue
        method = C.import_name(asset, target["StackNode"])
        if method not in ("ClearOptions", "AddOption"):
            continue
        label, state = selection[len(actual)]
        actual.append((target["Parameters"][0]["Value"], state) if method == "AddOption" else (None, None))
        if method == "ClearOptions":
            insertions[index] = [context(asset, array_default, clear, instance(owner, name))
                                 for name in STATE_ARRAYS]
        elif state:
            name = STATE_ARRAYS[state - 1]
            count_result = pointer(export_index(asset, reorder), "ResearchOptionIndex")
            insertions[index] = [context(asset, array_default, add, instance(owner, name), string(label),
                                         result=count_result)]
    K.require(actual == selection, "research reorder option sequence differs from its catalog")
    positions = [addresses[index]["address"] for index in insertions]
    widths = list(accumulate((sum(C.vm_size(item, asset) for item in items)
                              for items in insertions.values()), initial=0))
    # A branch into an AddOption now enters its state write first.
    for node in K.walk(original):
        for field, offset in node.items():
            if field in D.OFFSET_FIELDS and isinstance(offset, int):
                node[field] = offset + widths[bisect_left(positions, offset)]
    reorder["ScriptBytecode"] = [item for i, node in enumerate(original)
                                for item in (*insertions.get(i, ()), node)]
    reorder["ScriptBytecodeSize"] += widths[-1]
    D.decode(asset, reorder)
    return len(actual)


def install_row_renderer(asset, catalog, donor, *, managed=True):
    """Style the current catalog using the verified research row implementation."""
    hatch = remap_import(asset, donor, imported(donor, HATCH))
    cls = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, cls)
    reorder = K.function_export(asset, REORDER)
    properties = reorder["LoadedProperties"]
    string_property, = (p for p in properties if p["Name"] == "SelectedItem")
    bool_property, = (p for p in properties if p["Name"] == "CallFunc_Array_Contains_ReturnValue")
    array_property = next(p for p in K.walk(asset["Exports"]) if C.type_name(p) == "FArrayProperty")
    for name in STATE_ARRAYS:
        cls["LoadedProperties"].append(dict(array_property, Name=name,
            PropertyFlags="CPF_Transient", Inner=dict(string_property, Name=name, PropertyFlags="CPF_None")))
    update_option_states(asset, reorder, catalog, owner)

    combo = imported(asset, "ComboBoxString")
    dropdown = instance(owner, ATTACHMENT)
    native_border = imported(asset, "Border")
    native_text = imported(asset, "TextBlock")
    native_widget = imported(asset, "Widget")
    umg = imported(asset, "/Script/UMG")
    native_content = dict(asset["Imports"][-native_border - 1], ObjectName="ContentWidget", OuterIndex=umg)
    if native_content not in asset["Imports"]:
        asset["Imports"].append(native_content)
    content = imported(asset, "ContentWidget")
    spawn = native_function(asset, "SpawnObject", imported(asset, "GameplayStatics"))
    make_color = native_function(asset, "MakeColor", imported(asset, "KismetMathLibrary"))
    text_from_string = imported(asset, "Conv_StringToText")
    set_text = imported(asset, "SetText")
    set_font = native_function(asset, "SetFont", native_text)
    set_content = native_function(asset, "SetContent", content)
    set_brush = native_function(asset, "SetBrushColor", native_border)
    tint_content = native_function(asset, "SetContentColorAndOpacity", native_border)
    use_texture = native_function(asset, "SetBrushFromTexture", native_border)
    tooltip = native_function(asset, "SetToolTipText", native_widget)
    contains = native_function(asset, "Array_Contains", imported(asset, "KismetArrayLibrary"))
    array_default = type_node("EX_ObjectConst", Value=imported(asset, "Default__KismetArrayLibrary"))
    equal = imported(asset, "EqualEqual_StrStr")
    function_index = len(asset["Exports"]) + 1
    object_property = next(p for p in cls["LoadedProperties"] if p["Name"] == "TextBlock_tech_point")
    returning = "CPF_Parm, CPF_OutParm, CPF_ReturnParm"
    event = deepcopy(reorder)
    event["FunctionFlags"] = "FUNC_Public, FUNC_HasOutParms, FUNC_BlueprintCallable, FUNC_BlueprintEvent"
    event["LoadedProperties"] = [
        dict(string_property, Name="SelectedItem", PropertyFlags="CPF_Parm"),
        dict(object_property, Name="ReturnValue", PropertyClass=native_widget, PropertyFlags=returning),
        dict(object_property, Name="RowBorder", PropertyClass=native_border, PropertyFlags="CPF_None"),
        dict(object_property, Name="RowText", PropertyClass=native_text, PropertyFlags="CPF_None"),
        dict(bool_property, Name="MatchesState", PropertyFlags="CPF_None"),
    ]

    def local(name, *, out=False):
        return type_node("EX_LocalOutVariable" if out else "EX_LocalVariable",
                         Variable=pointer(function_index, name))

    def static(fn, *parameters):
        return type_node("EX_CallMath", StackNode=fn, Parameters=list(parameters))

    def object_assignment(target, source):
        return type_node("EX_LetObj", VariableExpression=target, AssignmentExpression=source)

    def make_widget(target, widget_class, outer):
        new = static(spawn, type_node("EX_ObjectConst", Value=widget_class), outer)
        return object_assignment(target, type_node("EX_DynamicCast", ClassPtr=widget_class, Target=new))

    def color(rgb):
        return static(make_color, *(type_node("EX_FloatConst", Value=K.f32(channel)) for channel in (*rgb, 1.0)))

    def object_field(target, object_class, name):
        field = instance(object_class, name)
        return type_node("EX_Context", Offset=C.vm_size(field, asset), PropertyType=0,
                         ObjectExpression=target, RValuePointer=pointer(object_class, name), ContextExpression=field)

    border, text, label = local("RowBorder"), local("RowText"), local("SelectedItem")
    output = local("ReturnValue", out=True)
    code = FunctionCode(asset)
    outer = type_node("EX_Self")
    returned_widget = border
    dependencies = [native_widget, native_text, native_border, content, combo]
    if managed:
        user_widget, tree_class = imported(asset, "UserWidget"), imported(asset, "WidgetTree")
        imports = asset["Imports"]
        package = dict(imports[-umg - 1], ObjectName=f"/Game/{ROW_WIDGET_RELATIVE}")
        imports.append(package)
        wrapper_class = dict(next(i for i in imports if i["ClassName"] == "WidgetBlueprintGeneratedClass"),
                             ObjectName=ROW_WIDGET + "_C", OuterIndex=-len(imports))
        imports.append(wrapper_class)
        wrapper_ref = -len(imports)
        wrapper = local("ManagedRow")
        outer = local("ManagedRowTree")
        returned_widget = wrapper
        event["LoadedProperties"].extend((
            dict(object_property, Name="ManagedRow", PropertyClass=user_widget, PropertyFlags="CPF_None"),
            dict(object_property, Name="ManagedRowTree", PropertyClass=tree_class, PropertyFlags="CPF_None"),
        ))
        create = native_function(asset, "Create", imported(asset, "WidgetBlueprintLibrary"))
        # Slate keeps UUserWidget alive for as long as its generated row is in use.
        code.add(object_assignment(wrapper, static(create, type_node("EX_Self"),
                                                     type_node("EX_ObjectConst", Value=wrapper_ref),
                                                     type_node("EX_NoObject"))))
        code.add(object_assignment(outer, object_field(wrapper, user_widget, "WidgetTree")))
        dependencies.extend((user_widget, tree_class, wrapper_ref))

    code.add(make_widget(border, native_border, outer), make_widget(text, native_text, outer),
             context(asset, text, set_text, static(text_from_string, label)),
             context(asset, text, set_font, object_field(dropdown, combo, "Font")),
             context(asset, border, set_content, text))
    if managed:
        code.add(object_assignment(object_field(outer, tree_class, "RootWidget"), border))
    code.add(object_assignment(output, returned_widget))
    finish = type_node("EX_Return", ReturnExpression=output)
    for state in (3, 2, 1, 0):
        if state:
            test = context(asset, array_default, contains, instance(owner, STATE_ARRAYS[state - 1]), label,
                           result=pointer(function_index, "MatchesState"))
            not_this_style = code.unless(test)
        background, foreground, hint = STYLES[state]
        code.add(context(asset, border, set_brush, color(background)),
                 context(asset, border, tint_content, color(foreground)))
        if hint:
            code.add(context(asset, border, tooltip, static(text_from_string, string(hint))))
        if state == 3:
            code.add(context(asset, border, use_texture, type_node("EX_ObjectConst", Value=hatch)))
            prerequisites = {row["label"]: row["prerequisite"]["text"]
                             for weapon in catalog.values() for row in weapon["attachments"] if row["prerequisite"]}
            for name, message in prerequisites.items():
                wrong = code.unless(static(equal, label, string(name)))
                code.add(context(asset, border, tooltip, static(text_from_string, string(message))))
                code.land(wrong)
        code.add(deepcopy(finish))
        if state:
            code.land(not_this_style)
    code.add(type_node("EX_EndOfScript"))
    register_event(asset, cls, event, GENERATE, code.nodes)
    add_names(asset, (*STATE_ARRAYS, "ContentWidget", "OnGenerateWidgetEvent",
                      *(prop["Name"] for prop in event["LoadedProperties"])))
    if managed:
        add_names(asset, (package["ObjectName"], wrapper_class["ObjectName"], "RootWidget"))
    for ref in dependencies:
        if ref not in event["CreateBeforeSerializationDependencies"]:
            event["CreateBeforeSerializationDependencies"].append(ref)

    delegate = type_node("EX_BindDelegate", FunctionName=GENERATE, ObjectTerm=type_node("EX_Self"),
                         Delegate=object_field(dropdown, combo, "OnGenerateWidgetEvent"))
    construct = K.function_export(asset, "Construct")
    insert(asset, construct, 1, [delegate])


def patch_rows(asset, _binding, _row, *, managed=False):
    from r72_feedback_candidate import B, RELEASE

    baseline = RELEASE / BASELINE
    catalog = B.load(baseline / "research-catalog.json")["weapons"]
    donor = B.load(baseline / "UI_weapon_box_child_gun_slot-readback.json")
    install_row_renderer(asset, catalog, donor, managed=managed)


def patch_rows_stable_open(asset, binding, row, *, managed=False):
    patch_rows(asset, binding, row, managed=managed)
    binding_table = K.named_export(asset, "ComponentDelegateBinding_0")
    bindings = K.property_value(binding_table, "ComponentDelegateBindings")
    opening, = (entry for entry in bindings if [item["Value"] for item in entry["Value"]]
                == [ATTACHMENT, "OnOpening", REORDER])
    # The Slate popup must keep its existing option objects during its opening event.
    # Construct, weapon selection and the native update_attach_have event still rebuild it.
    bindings.remove(opening)


def suppress_row_tooltips(asset, _binding, _row):
    render = K.function_export(asset, GENERATE)
    tooltip = imported(asset, "SetToolTipText")
    nodes = render["ScriptBytecode"]
    calls = [index for index, node in enumerate(nodes)
             if node.get("ContextExpression", {}).get("StackNode") == tooltip]
    K.require(len(calls) >= 2, "missing generated row tooltip calls")
    for index in reversed(calls):
        width = C.vm_size(nodes[index], asset)
        nodes[index:index + 1] = [type_node("EX_Nothing") for _ in range(width)]
    D.decode(asset, render)


def use_default_row_renderer(asset, _binding, _row):
    construct = K.function_export(asset, "Construct")
    nodes = construct["ScriptBytecode"]
    index, = (i for i, node in enumerate(nodes)
              if C.type_name(node) == "EX_BindDelegate" and node["FunctionName"] == GENERATE)
    width = C.vm_size(nodes[index], asset)
    nodes[index:index + 1] = [type_node("EX_Nothing") for _ in range(width)]
    D.decode(asset, construct)


if __name__ == "__main__":
    from r72_feedback_candidate import B, build_modes, verify_widget_creation_dependencies
    from r72_sdk_card import build_overlay

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stable-open", action="store_true")
    mode.add_argument("--debug-no-row-tooltip", action="store_true")
    mode.add_argument("--debug-default-row-renderer", action="store_true")
    mode.add_argument("--managed-rows", type=Path, metavar="COOKED_CONTENT")
    args = parser.parse_args()
    output = args.output.resolve()
    if args.debug_no_row_tooltip:
        build_overlay(output, "goal-research-row-stable-open", NO_ROW_TOOLTIP_PAK,
                      {ASSET: suppress_row_tooltips}, build_mode=build_modes.DEBUG)
    elif args.debug_default_row_renderer:
        build_overlay(output, "goal-research-row-stable-open", DEFAULT_ROW_RENDERER_PAK,
                      {ASSET: use_default_row_renderer}, build_mode=build_modes.DEBUG)
    elif args.managed_rows:
        members = {f"{B.CROOT}/{ROW_WIDGET_RELATIVE}{extension}":
                   args.managed_rows / f"{ROW_WIDGET_RELATIVE}{extension}"
                   for extension in (".uasset", ".uexp")}
        B.check(all(path.is_file() for path in members.values()), "missing Cooked research row widget")

        def patch(asset, binding, row):
            patch_rows_stable_open(asset, binding, row, managed=True)

        build_overlay(output, BASELINE, MANAGED_ROWS_PAK, {ASSET: patch}, additional_members=members)
    else:
        patch = patch_rows_stable_open if args.stable_open else patch_rows
        build_overlay(output, BASELINE, STABLE_OPEN_PAK if args.stable_open else PAK, {ASSET: patch})
    verify_widget_creation_dependencies(B.load(output / "UI_attach_box_main-input.json"),
                                        B.load(output / "UI_attach_box_main-readback.json"))

