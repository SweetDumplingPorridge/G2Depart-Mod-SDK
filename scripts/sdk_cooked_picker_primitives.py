"""Reusable Cooked weapon picker widget transforms."""
import copy

import r7_heavy_dualammo_common as C
import r7_merged_cooked_common as K
from r71_selector_fifth_eject import type_node


def add_hover_bindings(asset, slot):
    bindings = K.property_value(K.named_export(asset, "ComponentDelegateBinding_0"),
                                "ComponentDelegateBindings")
    exports = asset["Exports"]
    widget_class, = (e for e in exports if C.type_name(e) == "ClassExport")
    for event, flag in (("OnHovered", "EX_True"), ("OnUnhovered", "EX_False")):
        def is_donor(binding):
            fields = {p["Name"]: p["Value"] for p in binding["Value"]}
            return (fields["ComponentPropertyName"] == "Button_B6"
                    and fields["DelegatePropertyName"] == event)

        original, = filter(is_donor, bindings)
        binding = copy.deepcopy(original)
        fields = {p["Name"]: p for p in binding["Value"]}
        handler = copy.deepcopy(K.named_export(asset, fields["FunctionNameToBind"]["Value"]))
        name = f"R72_Weapon{slot}_{event}"
        handler["ObjectName"] = name
        handler["ScriptBytecode"][0] = type_node(
            "EX_LocalVirtualFunction", VirtualFunctionName="hovered_buttom_effect",
            Parameters=[type_node("EX_IntConst", Value=slot), type_node(flag)],
        )
        handler["ScriptBytecodeSize"] = sum(C.vm_size(node, asset) for node in handler["ScriptBytecode"])
        exports.append(handler)
        asset["DependsMap"].append([])
        index = len(exports)
        widget_class["Children"].insert(0, index)
        widget_class["FuncMap"].append([name, index])
        widget_class["CreateBeforeSerializationDependencies"].append(index)
        fields["FunctionNameToBind"]["Value"] = name
        fields["ComponentPropertyName"]["Value"] = f"Button_B{slot}"
        bindings.append(binding)
        asset["NameMap"].append(name)


def loop_limit(asset, function, old, new):
    fn = K.function_export(asset, function)
    value, = (n["Parameters"][1] for n in C.walk(fn["ScriptBytecode"])
              if C.type_name(n) == "EX_CallMath"
              and C.import_name(asset, n["StackNode"]) == "LessEqual_IntInt"
              and n["Parameters"][1].get("Value") == old)
    value["Value"] = new


def verify_widget_creation_dependencies(original, cooked):
    """Check the EDL creation order for newly added or reparented exports."""
    before = original["Exports"]
    exports = cooked["Exports"]
    for index, export in enumerate(exports):
        outer = export["OuterIndex"]
        if index < len(before) and all(
            before[index][field] == export[field] for field in ("ObjectName", "OuterIndex")
        ):
            continue
        if outer <= 0:
            continue
        name = export["ObjectName"]
        if outer > len(exports) or outer == index + 1:
            raise ValueError(f"{name} has invalid OuterIndex {outer}")
        owner = exports[outer - 1]["ObjectName"]
        if outer not in export["CreateBeforeCreateDependencies"]:
            raise ValueError(f"{name} must create its outer {owner} before the slot or widget")
