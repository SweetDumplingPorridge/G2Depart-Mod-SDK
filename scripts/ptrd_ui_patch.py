"""Extend the original cooked primary-weapon picker without replacing its options."""

import copy
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
EXPRESSION = "UAssetAPI.Kismet.Bytecode.Expressions."


def type_name(value):
    return value.get("$type", "").split(",")[0].split(".")[-1]


def nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


def named_export(asset, name):
    return next(export for export in asset["Exports"] if export["ObjectName"] == name)


def function_export(asset, name):
    export = named_export(asset, name)
    assert type_name(export) == "FunctionExport", name
    return export


def property_value(export, name):
    return next(prop["Value"] for prop in export["Data"] if prop["Name"] == name)


def variable_name(expression):
    return expression["Variable"]["New"]["Path"][0]


def evaluate_mapping(function, argument):
    parameters = function["LoadedProperties"]
    input_name = next((prop["Name"] for prop in parameters if "CPF_Parm" in prop["PropertyFlags"] and "CPF_OutParm" not in prop["PropertyFlags"]), "weapon_current")
    output_name = next(prop["Name"] for prop in parameters if "CPF_OutParm" in prop["PropertyFlags"])
    values = {input_name: argument}

    def evaluate(expression):
        kind = type_name(expression)
        if kind in ("EX_IntConst", "EX_ByteConst"):
            return expression["Value"]
        if kind == "EX_IntZero":
            return 0
        if kind == "EX_IntOne":
            return 1
        if kind in ("EX_LocalVariable", "EX_LocalOutVariable", "EX_InstanceVariable"):
            return values.get(variable_name(expression), 0)
        if kind == "EX_SwitchValue":
            index = evaluate(expression["IndexTerm"])
            result = next((case["CaseTerm"] for case in expression["Cases"] if evaluate(case["CaseIndexValueTerm"]) == index), expression["DefaultTerm"])
            return evaluate(result)
        raise ValueError(f"Unsupported mapping opcode {kind}")

    for expression in function["ScriptBytecode"]:
        if type_name(expression) == "EX_Let":
            values[variable_name(expression["Variable"])] = evaluate(expression["Expression"])
    return values.get(output_name, 0)


def repurpose_unused_case(function, old_index, new_index, result, switch_index=0):
    """Reuse a zero-valued spare case so existing bytecode offsets stay valid."""
    switches = [node for node in nodes(function["ScriptBytecode"]) if type_name(node) == "EX_SwitchValue"]
    if len(switches) == 1:
        assert evaluate_mapping(function, old_index) == 0
    case = next(case for case in switches[switch_index]["Cases"] if case["CaseIndexValueTerm"].get("Value") == old_index)
    target = variable_name(case["CaseTerm"])
    assignment = next(node for node in function["ScriptBytecode"] if type_name(node) == "EX_Let" and variable_name(node["Variable"]) == target)
    assert type_name(assignment["Expression"]) in ("EX_IntConst", "EX_ByteConst")
    assert assignment["Expression"]["Value"] == 0
    assignment["Expression"]["Value"] = result
    case["CaseIndexValueTerm"]["Value"] = new_index


def patch_main_menu(asset):
    repurpose_unused_case(function_export(asset, "get_weapon_number_by_gun_type"), 10, 13, 10)
    return asset


def patch_live_weapon_slot(asset):
    function = function_export(asset, "update_weapon_image/name")
    code = function["ScriptBytecode"]
    sniper_key = code[13]["AssignmentExpression"]["Parameters"][1]
    spare_key = code[25]["AssignmentExpression"]["Parameters"][1]
    assert (type_name(sniper_key), sniper_key["Value"]) == ("EX_ByteConst", 6)
    assert (type_name(spare_key), spare_key["Value"]) == ("EX_ByteConst", 12)
    assert [type_name(code[index]) for index in (14, 26, 27)] == [
        "EX_JumpIfNot", "EX_JumpIfNot", "EX_Jump"]
    assert code[26]["CodeOffset"] == code[24]["CodeOffset"]
    # Route PTRD to the existing main-image path. The displaced placeholder
    # still reaches the original empty-image path through the default jump.
    spare_key["Value"] = 13
    code[27]["CodeOffset"] = code[26]["CodeOffset"]
    code[26]["CodeOffset"] = code[14]["CodeOffset"]
    repurpose_unused_case(function, 10, 13, 10)
    # The second switch supplies an English category label. Reuse the sniper
    # label's existing local variable, preserving all bytecode jump offsets.
    switches = [node for node in nodes(function["ScriptBytecode"]) if type_name(node) == "EX_SwitchValue"]
    assert len(switches) == 2
    category = switches[1]
    spare = next(case for case in category["Cases"] if case["CaseIndexValueTerm"].get("Value") == 10)
    donor = next(case for case in category["Cases"] if case["CaseIndexValueTerm"].get("Value") == 6)
    spare["CaseIndexValueTerm"]["Value"] = 13
    spare["CaseTerm"] = copy.deepcopy(donor["CaseTerm"])
    return asset


def add_picker_diagnostics(asset, class_index):
    """Temporary prototype logging while the popup still owns its widget tree."""
    imports = asset["Imports"]
    system_library = next(-i - 1 for i, item in enumerate(imports)
                          if item["ObjectName"] == "KismetSystemLibrary")
    function_template = next(item for item in imports
                             if item["ClassName"] == "Function" and item["OuterIndex"] == system_library)
    references = {}
    for name in ("PrintString", "GetPathName"):
        item = copy.deepcopy(function_template)
        item["ObjectName"] = name
        imports.append(item)
        references[name] = -len(imports)
        if name not in asset["NameMap"]:
            asset["NameMap"].append(name)
    color_struct = next(-i - 1 for i, item in enumerate(imports) if item["ObjectName"] == "LinearColor")
    def expression(kind, **fields):
        return {"$type": EXPRESSION + kind + ", UAssetAPI", **fields}
    def print_log(text):
        return expression("EX_CallMath", StackNode=references["PrintString"], Parameters=[
            expression("EX_Self"), text, expression("EX_False"), expression("EX_True"),
            expression("EX_StructConst", Struct=color_struct, StructSize=16,
                       Value=[expression("EX_FloatConst", Value=1.0) for _ in range(4)]),
            expression("EX_FloatConst", Value=2.0),
        ])
    class_name = asset["Exports"][class_index - 1]["ObjectName"]
    diagnostic = [print_log(expression("EX_StringConst", Value=f"[PTRD:r4] {class_name} Construct; B6 then B7 paths:"))]
    for name in ("Button_B6", "Button_B7"):
        pointer = {"$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
                   "New": {"$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI",
                           "Path": [name], "ResolvedOwner": class_index}}
        diagnostic.append(print_log(expression("EX_CallMath", StackNode=references["GetPathName"],
                          Parameters=[expression("EX_InstanceVariable", Variable=pointer)])))
    construct = function_export(asset, "Construct")
    construct["ScriptBytecode"][0:0] = diagnostic
    construct["SerializationBeforeSerializationDependencies"].extend([*references.values(), color_struct])


def patch_primary_picker(asset):
    repurpose_unused_case(function_export(asset, "get_weapon_LOCO_number_by_gun_type"), 10, 13, 11)
    repurpose_unused_case(function_export(asset, "get_gun_type_by_weapon_LOCO_number"), 0, 11, 13)
    exports = asset["Exports"]
    class_export = next(export for export in exports if type_name(export) == "ClassExport")
    class_index = exports.index(class_export) + 1
    template_root = next(i for i, export in enumerate(exports, 1) if export["ObjectName"] == "CanvasPanel_B6")
    template_slot = property_value(exports[template_root - 1], "Slot")
    subtree = set()

    def collect(index):
        if index in subtree:
            return
        subtree.add(index)
        for prop in exports[index - 1].get("Data", []):
            if prop["Name"] == "Slots":
                for child in prop["Value"]:
                    collect(child["Value"])
            if prop["Name"] == "Content" and prop["Value"] > 0:
                collect(prop["Value"])

    collect(template_root)
    subtree.add(template_slot)
    remapping = {old: len(exports) + offset for offset, old in enumerate(sorted(subtree), 1)}
    renamed = {}
    for old in subtree:
        name = exports[old - 1]["ObjectName"]
        renamed[name] = name.replace("B6", "B7").replace("b6", "b7").replace("_6_", "_7_").replace("Button_info_6", "Button_info_7")
    renamed[exports[template_slot - 1]["ObjectName"]] = "VerticalBoxSlot_6"

    def remap(value):
        if isinstance(value, list):
            return [remap(child) for child in value]
        if not isinstance(value, dict):
            return renamed.get(value, value) if isinstance(value, str) else value
        result = {key: remap(child) for key, child in value.items()}
        if type_name(value) == "ObjectPropertyData":
            result["Value"] = remapping.get(value["Value"], value["Value"])
        for key in ("OuterIndex", "TemplateIndex", "ClassIndex", "SuperIndex"):
            if key in value:
                result[key] = remapping.get(value[key], value[key])
        for key in ("SerializationBeforeSerializationDependencies", "CreateBeforeSerializationDependencies", "SerializationBeforeCreateDependencies", "CreateBeforeCreateDependencies"):
            if key in value:
                result[key] = [remapping.get(index, index) for index in value[key]]
        return result

    for old in sorted(subtree):
        clone = remap(copy.deepcopy(exports[old - 1]))
        if clone["ObjectName"].startswith("TextBlock_weapon_name_7_"):
            for prop in clone["Data"]:
                if prop["Name"] == "Text":
                    prop["CultureInvariantString"] = "PTRD-41" if clone["ObjectName"].endswith("_CN") else ""
                    prop["Namespace"] = "G2Mods.PTRD41"
                    prop["Value"] = clone["ObjectName"]
        if clone["ObjectName"] == "Button_info_7":
            # The prototype's extra row uses its label and has no info popup yet.
            visibility = copy.deepcopy(next(prop for export in exports for prop in export.get("Data", []) if prop["Name"] == "Visibility"))
            visibility["Value"] = "ESlateVisibility::Collapsed"
            clone["Data"].append(visibility)
        exports.append(clone)
        asset["DependsMap"].append([])

    vertical_box = named_export(asset, "VerticalBox_88")
    slots = property_value(vertical_box, "Slots")
    new_slot = copy.deepcopy(slots[-1])
    new_slot["Name"] = str(len(slots))
    new_slot["Value"] = remapping[template_slot]
    slots.append(new_slot)
    vertical_box["CreateBeforeSerializationDependencies"].append(remapping[template_slot])

    # This cooked picker has explicit canvas dimensions. Adding another Fill
    # slot alone leaves its ancestors and clickable background at six rows.
    # Preserve the original row height and grow the complete container chain.
    panel_slot = property_value(vertical_box, "Slot")
    panel_height = next(node for node in nodes(exports[panel_slot - 1]["Data"])
                        if node.get("Name") == "Bottom")
    row_height = panel_height["Value"] / (len(slots) - 1)
    container = vertical_box
    resized_slots = set()
    while any(prop["Name"] == "Slot" for prop in container.get("Data", [])):
        slot_index = property_value(container, "Slot")
        slot_export = exports[slot_index - 1]
        bottom = next(node for node in nodes(slot_export["Data"]) if node.get("Name") == "Bottom")
        bottom["Value"] += row_height
        resized_slots.add(slot_index)
        container = exports[property_value(slot_export, "Parent") - 1]
    background = named_export(asset, "CanvasPanel_main")
    for slot_ref in property_value(background, "Slots"):
        if slot_ref["Value"] not in resized_slots:
            bottom = next(node for node in nodes(exports[slot_ref["Value"] - 1]["Data"])
                          if node.get("Name") == "Bottom")
            bottom["Value"] += row_height

    button_property = copy.deepcopy(next(prop for prop in class_export["LoadedProperties"] if prop["Name"] == "Button_B6"))
    button_property["Name"] = "Button_B7"
    class_export["LoadedProperties"].append(button_property)

    template_handler = next(export for export in exports if "Button_B6" in export["ObjectName"] and "OnButtonClicked" in export["ObjectName"])
    handler = copy.deepcopy(template_handler)
    handler_name = "PTRD_OnPrimaryWeaponClicked"
    handler["ObjectName"] = handler_name
    pointer = {
        "$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
        "New": {"$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI", "Path": ["weapon_slot_number"], "ResolvedOwner": class_index},
    }
    handler["ScriptBytecode"] = [
        {"$type": EXPRESSION + "EX_LocalVirtualFunction, UAssetAPI", "VirtualFunctionName": "apply_weapon_change", "Parameters": [
            {"$type": EXPRESSION + "EX_InstanceVariable, UAssetAPI", "Variable": pointer},
            {"$type": EXPRESSION + "EX_IntConst, UAssetAPI", "Value": 11},
        ]},
        {"$type": EXPRESSION + "EX_Return, UAssetAPI", "ReturnExpression": {"$type": EXPRESSION + "EX_Nothing, UAssetAPI"}},
        {"$type": EXPRESSION + "EX_EndOfScript, UAssetAPI"},
    ]
    exports.append(handler)
    asset["DependsMap"].append([])
    handler_index = len(exports)
    class_export["Children"].insert(0, handler_index)
    class_export["FuncMap"].append([handler_name, handler_index])
    class_export["CreateBeforeSerializationDependencies"].append(handler_index)

    binding_export = named_export(asset, "ComponentDelegateBinding_0")
    bindings = property_value(binding_export, "ComponentDelegateBindings")
    binding = copy.deepcopy(next(binding for binding in bindings if any(prop.get("Value") == template_handler["ObjectName"] for prop in binding["Value"])))
    for prop in binding["Value"]:
        if prop["Name"] == "ComponentPropertyName":
            prop["Value"] = "Button_B7"
        if prop["Name"] == "FunctionNameToBind":
            prop["Value"] = handler_name
    bindings.append(binding)
    add_picker_diagnostics(asset, class_index)
    for name in [*renamed.values(), handler_name, "ESlateVisibility::Collapsed"]:
        if name not in asset["NameMap"]:
            asset["NameMap"].append(name)
    return asset


def build():
    directory = ROOT / "build/ptrd-ui"
    source_json = directory / "json"
    source_json.mkdir(parents=True, exist_ok=True)
    gui = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
    patches = [
        ("weapon_select", "UI_weapon_change_gun_child_1", patch_primary_picker),
        ("weapon_select", "UI_main_weapon_select", patch_main_menu),
        ("weapon_box", "UI_weapon_box_gun_child_1", patch_primary_picker),
        ("weapon_box", "UI_main_weapon_box", patch_main_menu),
        ("weapon_box", "UI_weapon_box_child_gun_slot", patch_live_weapon_slot),
    ]
    for directory_name, name, patch in patches:
        folder = "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/" + directory_name
        asset = json.loads((ROOT / "research/PTRD/json" / (name + ".json")).read_text(encoding="utf-8-sig"))
        patched = patch(asset)
        json_path = source_json / (name + ".json")
        json_path.write_text(json.dumps(patched, ensure_ascii=False, indent=2), encoding="utf-8")
        destination = directory / folder / (name + ".uasset")
        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(gui), "fromjson", str(json_path), str(destination)], check=True, timeout=60)
        if not destination.exists():
            raise RuntimeError(f"UAssetGUI did not produce {destination}. Its Windows clipboard contains the conversion error.")
        verify = source_json / (name + ".readback.json")
        subprocess.run([str(gui), "tojson", str(destination), str(verify), "VER_UE4_27"], check=True, timeout=60)
        readback = json.loads(verify.read_text(encoding="utf-8-sig"))
        assert readback["Imports"] == patched["Imports"], name
        assert len(readback["Exports"]) == len(patched["Exports"])
        for expected, actual in zip(patched["Exports"], readback["Exports"]):
            for field in ("ObjectName", "OuterIndex", "ClassIndex", "Data", "LoadedProperties", "FuncMap", "Children"):
                assert actual.get(field) == expected.get(field), (name, expected["ObjectName"], field)
        for function in [export for export in patched["Exports"] if type_name(export) == "FunctionExport"]:
            actual = function_export(readback, function["ObjectName"])
            assert actual["ScriptBytecode"] == function["ScriptBytecode"], function["ObjectName"]
        print(f"Built and verified {name} ({len(patched['Exports'])} exports)")


if __name__ == "__main__":
    build()
