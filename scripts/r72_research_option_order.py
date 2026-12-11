"""Refill the selected weapon's dropdown in current research-state order."""
from __future__ import annotations

from copy import deepcopy

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K
from r72_research_dropdown_catalog import write_candidate_catalog
from r72_research_dropdown_widget import (
    ATTACHMENT, SELECTION_EVENT, WEAPON, export_index, native_function, pointer, string,
)
from r72_research_purchase_widget import (
    BUY_EVENT, DETAIL_EVENT, change_display, register_event,
)
from r72_research_widget_state import REFRESH, call


REORDER = "ResearchReorderOptions"


class FunctionCode:
    """Resolve byte addresses after writing a sequence of complete statements."""

    def __init__(self, asset):
        self.asset = asset
        self.nodes = []
        self.offset = 0

    def add(self, *nodes):
        self.nodes.extend(nodes)
        self.offset += sum(C.vm_size(node, self.asset) for node in nodes)

    def unless(self, condition):
        jump = type_node("EX_JumpIfNot", BooleanExpression=condition, CodeOffset=0)
        self.add(jump)
        return jump

    def skip(self):
        jump = type_node("EX_Jump", CodeOffset=0)
        self.add(jump)
        return jump

    def land(self, *jumps):
        for jump in jumps:
            jump["CodeOffset"] = self.offset


def patch_option_order(asset, catalog, *, reorder_on_open=True):
    widget_class = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, widget_class)
    index = len(asset["Exports"]) + 1
    purchase = K.function_export(asset, "Do_upgrade_attach")
    event = deepcopy(K.function_export(asset, BUY_EVENT))
    stock = purchase["ScriptBytecode"]
    source_index = export_index(asset, purchase)
    names = ("CallFunc_IsValid_ReturnValue", "CallFunc_Array_Contains_ReturnValue",
             "CallFunc_update_tech_point_tech_point_current")
    properties = [deepcopy(p) for p in purchase["LoadedProperties"] if p["Name"] in names]
    weapon_name = "ResearchWeaponName"
    index_name = "ResearchOptionIndex"
    int_template, = (p for p in purchase["LoadedProperties"] if p["Name"] == "attach_number")
    event["LoadedProperties"].extend([*properties,
        dict(event["LoadedProperties"][0], Name=weapon_name),
        dict(int_template, Name=index_name, PropertyFlags="CPF_None")])
    for name in (weapon_name, index_name):
        if name not in asset["NameMap"]:
            asset["NameMap"].append(name)

    def imported(name):
        ref, = (-i for i, item in enumerate(asset["Imports"], 1) if item["ObjectName"] == name)
        return ref

    combo = imported("ComboBoxString")
    clear = imported("ClearOptions")
    add = imported("AddOption")
    fetch = imported("GetSelectedOption")
    select_first = imported("SetSelectedIndex")
    select_by_name = native_function(asset, "SetSelectedOption", combo)
    selection_index = native_function(asset, "GetSelectedIndex", combo)
    equal_label = imported("EqualEqual_StrStr")
    missing_index = imported("NotEqual_IntInt")

    def integer(value):
        return type_node("EX_IntConst", Value=value)

    def local(name):
        return type_node("EX_LocalVariable", Variable=pointer(index, name))

    def read(target, widget, method):
        return type_node("EX_Let", Value=target["Variable"], Variable=target,
                         Expression=change_display(asset, owner, widget, method, result=target["Variable"]))

    def combo_call(method, *args):
        return change_display(asset, owner, ATTACHMENT, method, *args)

    valid, read_owned, set_owned, contains, read_points = deepcopy([stock[0], *stock[6:9], stock[11]])
    contains_context = contains["AssignmentExpression"]
    contains_call = contains_context["ContextExpression"]
    contains_call["Parameters"][1] = integer(0)
    contains_context["Offset"] = C.vm_size(contains_call, asset)
    for value in K.walk([valid, read_owned, set_owned, contains, read_points]):
        if C.type_name(value) == "FFieldPath" and value["ResolvedOwner"] == source_index:
            K.require(value["Path"][0] in names, "retail research locals changed")
            value["ResolvedOwner"] = index
    points = read_points["Parameters"][0]
    compare_price = stock[12]["AssignmentExpression"]["StackNode"]
    selected_weapon = local(weapon_name)
    selected_item = local("SelectedItem")
    selected_index = local(index_name)
    done = type_node("EX_Return", ReturnExpression=type_node("EX_Nothing"))

    code = FunctionCode(asset)
    code.add(valid)
    invalid = code.unless(valid["VariableExpression"])
    code.add(read_owned, set_owned, read_points, read(selected_weapon, WEAPON, fetch),
             read(selected_item, ATTACHMENT, fetch))
    for weapon in catalog.values():
        equal = type_node("EX_CallMath", StackNode=equal_label,
                          Parameters=[selected_weapon, string(weapon["label"])])
        wrong_weapon = code.unless(equal)
        code.add(combo_call(clear))
        for state in ("available", "insufficient", "owned", "prerequisite"):
            for row in weapon["attachments"]:
                requirement = row["prerequisite"]
                if state == "prerequisite" and not requirement:
                    continue
                check_owned = deepcopy(contains)
                check_owned["AssignmentExpression"]["ContextExpression"]["Parameters"][1] = integer(row["row"])
                code.add(check_owned)
                unowned = code.unless(contains["VariableExpression"])
                if state == "owned":
                    code.add(combo_call(add, string(row["label"])))
                    code.land(unowned)
                    continue
                already_owned = code.skip()
                code.land(unowned)
                missing_quest = None
                if requirement:
                    from r72_research_quest_gate import quest_contains

                    K.require("questIndex" in requirement, "runtime research prerequisite needs a quest index")
                    result = contains["VariableExpression"]
                    quest = quest_contains(asset, owner, contains["AssignmentExpression"],
                                           result["Variable"], requirement["questIndex"])
                    code.add(type_node("EX_LetBool", VariableExpression=result, AssignmentExpression=quest))
                    missing_quest = code.unless(result)
                    if state == "prerequisite":
                        completed_quest = code.skip()
                        code.land(missing_quest)
                        code.add(combo_call(add, string(row["label"])))
                        code.land(completed_quest, already_owned)
                        continue
                price = type_node("EX_FloatConst", Value=K.f32(row["cost"]) if row["cost"] else "+0")
                enough = type_node("EX_CallMath", StackNode=compare_price, Parameters=[points, price])
                under_budget = code.unless(enough)
                if state == "available":
                    code.add(combo_call(add, string(row["label"])))
                    code.land(under_budget)
                else:
                    affordable = code.skip()
                    code.land(under_budget)
                    code.add(combo_call(add, string(row["label"])))
                    code.land(affordable)
                code.land(already_owned)
                if missing_quest:
                    code.land(missing_quest)

        if weapon["attachments"]:
            code.add(combo_call(select_by_name, selected_item), read(selected_index, ATTACHMENT, selection_index))
            selection_exists = type_node("EX_CallMath", StackNode=missing_index,
                                         Parameters=[selected_index, integer(-1)])
            choose_first = code.unless(selection_exists)
            keep_selection = code.skip()
            code.land(choose_first)
            code.add(combo_call(select_first, integer(0)))
            code.land(keep_selection)
        code.add(read(selected_item, ATTACHMENT, fetch),
                 call(DETAIL_EVENT, selected_item, type_node("EX_ByteConst", Value=0)), deepcopy(done))
        code.land(wrong_weapon)
    code.land(invalid)
    code.add(done, type_node("EX_EndOfScript"))
    register_event(asset, widget_class, event, REORDER, code.nodes)
    if reorder_on_open:
        bindings = K.property_value(K.named_export(asset, "ComponentDelegateBinding_0"),
                                    "ComponentDelegateBindings")
        on_opening = deepcopy(next(row for row in bindings if row["Value"][1]["Value"] == "OnClicked"))
        for field, value in zip(on_opening["Value"], (ATTACHMENT, "OnOpening", REORDER), strict=True):
            field["Value"] = value
        bindings.append(on_opening)
        if "OnOpening" not in asset["NameMap"]:
            asset["NameMap"].append("OnOpening")

    # Keep the native balance, selection, and purchase refresh entry points.
    def replace(function, nodes):
        function["ScriptBytecode"] = nodes
        function["ScriptBytecodeSize"] = sum(C.vm_size(node, asset) for node in nodes)
        D.decode(asset, function)

    weapon_event = K.function_export(asset, SELECTION_EVENT)
    replace(weapon_event, [call(REORDER), deepcopy(done), type_node("EX_EndOfScript")])
    construct = K.function_export(asset, "Construct")
    original = construct["ScriptBytecode"]
    K.require(original[1].get("VirtualFunctionName") == DETAIL_EVENT, "research page startup changed")
    replace(construct, [original[0], call(REORDER), *original[2:]])
    ownership = K.function_export(asset, "update_attach_have")
    nodes = ownership["ScriptBytecode"]
    old, = (node for node in nodes if node.get("VirtualFunctionName") == REFRESH)
    K.require(C.vm_size(old, asset) == C.vm_size(call(REORDER), asset), "research call width changed")
    nodes[nodes.index(old)] = call(REORDER)
    D.decode(asset, ownership)


def candidate_patch(baseline, output, *, registrations=None):
    from r72_research_quest_gate import patch_quest_status, patch_quest_transactions

    catalog = write_candidate_catalog(baseline, output=output / "research-catalog", registrations=registrations)
    requirements = {row["row"]: row["prerequisite"] for weapon in catalog.values()
                    for row in weapon["attachments"] if row["prerequisite"]}

    def apply(asset):
        patch_option_order(asset, catalog)
        patch_quest_status(asset, requirements)
        patch_quest_transactions(asset, requirements)

    return apply
