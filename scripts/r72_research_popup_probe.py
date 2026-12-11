"""Exercise the native Slate popup with Unreal's in-process virtual input."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import time

from r71_selector_fifth_eject import type_node
from r72_auto_verify import crash_reports
from r72_feedback_candidate import B, C, D, K, RELEASE
from r72_research_dropdown_widget import ATTACHMENT, SELECTION_EVENT, WEAPON, export_index, native_function, pointer, prop, remap_import, string
from r72_research_option_order import FunctionCode, REORDER
from r72_research_purchase_widget import BUY_EVENT, register_event
from r72_research_row_styles import GENERATE, context, imported
from r72_research_startup_probe import BASELINE, PLAYER, RESEARCH, SELECT, WEAPON_BOX
from r72_research_startup_probe import patch_box, patch_player, patch_research, timer, verify_run
from r72_research_widget_state import insert, instance
from r72_sdk_card import build_overlay
from r72_visual_fixture import launch


PAK = "G2_R72_ProbeResearchPopup_P.pak"
TRACE_PAK = "G2_R72_ProbeResearchPopupTrace_P.pak"
CONTROLLER_PAK = "G2_R72_ProbeResearchPopupController_P.pak"
STATUS_PAK = "G2_R72_ProbeResearchPopupStatus_P.pak"
REARM_PAK = "G2_R72_ProbeResearchPopupRearm_P.pak"
BUTTON_ROUTE_PAK = "G2_R72_ProbeResearchPopupButtonRoute_P.pak"
LEGACY_OPENING_PAK = "G2_R72_ProbeResearchPopupLegacyOpening_P.pak"
SWITCH_PAK = "G2_R72_ProbeResearchPopupSwitch_P.pak"
SWITCH_LEGACY_PAK = "G2_R72_ProbeResearchPopupSwitchLegacy_P.pak"
DRIVER = "G2ProbeWidgetInteraction"
OPEN = "G2ProbeOpenResearchPopup"
CLOSE = "G2ProbeCloseResearchPopup"
REOPEN = "G2ProbeReopenResearchPopup"
VERIFY = "G2ProbeVerifyResearchPopup"
PRIME = "G2ProbeOpenFirstWeaponList"
SWITCH = "G2ProbeOpenWeaponSwitchList"
MARKERS = ("R72 research popup: opened", "R72 research popup: closed", "R72 research popup: reopened")
STATUS_MARKERS = ("R72 popup state first=true", "R72 popup state closed=false", "R72 popup state reopened=true")
SWITCH_MARKERS = ("R72 popup state prior-attachment=true", "R72 popup state weapon-list=true",
                  "R72 popup state prior-closed=false")


def patch_popup(asset, binding, row):
    patch_research(asset, binding, row)
    cls = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, cls)
    combo = imported(asset, "ComboBoxString")
    umg = imported(asset, "/Script/UMG")
    donor = B.load(RELEASE / BASELINE / "Player_BP_Child-readback.json")
    actor = remap_import(asset, donor, imported(donor, "Actor"))
    actor_component = remap_import(asset, donor, imported(donor, "ActorComponent"))
    driver_class = dict(asset["Imports"][-combo - 1], ObjectName="WidgetInteractionComponent", OuterIndex=umg)
    if driver_class not in asset["Imports"]:
        asset["Imports"].append(driver_class)
    virtual_driver = imported(asset, "WidgetInteractionComponent")
    native_user = imported(asset, "UserWidget")
    controller_class = imported(asset, "PlayerController")
    math = imported(asset, "KismetMathLibrary")
    controller = native_function(asset, "GetOwningPlayer", native_user)
    attach = native_function(asset, "AddComponentByClass", actor)
    activate = native_function(asset, "Activate", actor_component)
    focus = native_function(asset, "SetFocus", virtual_driver)
    press = native_function(asset, "PressAndReleaseKey", virtual_driver)
    opened = native_function(asset, "IsOpen", combo)
    negate = native_function(asset, "Not_PreBool", math)
    transform = native_function(asset, "MakeTransform", math)
    make_color = native_function(asset, "MakeColor", math)
    print_string = imported(asset, "PrintString")
    object_field = next(field for field in cls["LoadedProperties"] if field["Name"] == ATTACHMENT)
    cls["LoadedProperties"].append(dict(object_field, Name=DRIVER, PropertyClass=virtual_driver,
                                        PropertyFlags="CPF_Transient"))
    driver = instance(owner, DRIVER)
    dropdown = instance(owner, ATTACHMENT)
    source = K.function_export(asset, "OnKeyDown")
    key_type = imported(asset, "Key")
    key = deepcopy(next(n for n in K.walk(source["ScriptBytecode"]) if n.get("Struct") == key_type))
    key["Value"][0]["Value"] = "Enter"
    boolean = next(p for p in source["LoadedProperties"] if C.type_name(p) == "FBoolProperty")

    def static(fn, *values):
        return type_node("EX_CallMath", StackNode=fn, Parameters=list(values))

    def float_const(value):
        return type_node("EX_FloatConst", Value=K.f32(value) if value else "+0")

    def vector(value):
        return type_node("EX_VectorConst", Value={"$type": "UAssetAPI.UnrealTypes.FVector, UAssetAPI",
                                                 **dict.fromkeys("XYZ", value)})

    def record(marker):
        return static(print_string, type_node("EX_Self"), type_node("EX_StringConst", Value=marker),
                      type_node("EX_False"), type_node("EX_True"), static(make_color, *[float_const(1.0)] * 4),
                      float_const(0))

    def register(name, body, properties):
        prototype = deepcopy(K.function_export(asset, "Construct"))
        prototype["LoadedProperties"] = properties
        prototype["SuperIndex"] = 0
        prototype["FunctionFlags"] = "FUNC_Public, FUNC_BlueprintCallable, FUNC_BlueprintEvent"
        register_event(asset, cls, prototype, name, body)
        refs = prototype["CreateBeforeSerializationDependencies"]
        for ref in (actor, actor_component, controller_class, virtual_driver, key_type):
            if ref not in refs:
                refs.append(ref)

    def guarded_status(code, local_owner, should_be_open, marker):
        current = context(asset, dropdown, opened, result=pointer(local_owner, "PopupResult"))
        branch = code.unless(current if should_be_open else static(negate, current))
        code.add(record(marker))
        code.land(branch)

    def finish(code):
        code.add(type_node("EX_Return", ReturnExpression=type_node("EX_Nothing")),
                 type_node("EX_EndOfScript"))

    def send_enter(code, local_owner):
        code.add(context(asset, driver, focus, dropdown),
                 context(asset, driver, press, deepcopy(key), result=pointer(local_owner, "PopupResult")))

    local_owner = len(asset["Exports"]) + 1
    player_pointer = pointer(local_owner, "ProbeController")
    player = type_node("EX_LocalVariable", Variable=player_pointer)
    rotation = type_node("EX_RotationConst", Value={"$type": "UAssetAPI.UnrealTypes.FRotator, UAssetAPI",
                                                   **dict.fromkeys(("Pitch", "Yaw", "Roll"), "+0")})
    identity = static(transform, vector("+0"), rotation, vector(1.0))
    make = context(asset, player, attach, type_node("EX_ObjectConst", Value=virtual_driver),
                   type_node("EX_True"), identity, type_node("EX_False"),
                   result=pointer(owner, DRIVER))
    start = FunctionCode(asset)
    start.add(type_node("EX_LetObj", VariableExpression=player,
                        AssignmentExpression=context(asset, type_node("EX_Self"), controller, result=player_pointer)),
              type_node("EX_LetObj", VariableExpression=driver,
                        AssignmentExpression=type_node("EX_DynamicCast", ClassPtr=virtual_driver, Target=make)),
              context(asset, driver, activate, type_node("EX_True")))
    send_enter(start, local_owner)
    start.add(timer(asset, CLOSE, 0.8))
    finish(start)
    scalar = dict(boolean, Name="PopupResult", PropertyFlags="CPF_None")
    register(OPEN, start.nodes, [
        dict(object_field, Name="ProbeController", PropertyClass=controller_class, PropertyFlags="CPF_None"), scalar,
    ])

    for name, expected_open, marker, next_phase in (
        (CLOSE, True, MARKERS[0], REOPEN),
        (REOPEN, False, MARKERS[1], VERIFY),
        (VERIFY, True, MARKERS[2], None),
    ):
        owner_index = len(asset["Exports"]) + 1
        phase = FunctionCode(asset)
        guarded_status(phase, owner_index, expected_open, marker)
        if next_phase:
            send_enter(phase, owner_index)
            phase.add(timer(asset, next_phase, 0.8))
        finish(phase)
        register(name, phase.nodes, [deepcopy(scalar)])

    selection = K.function_export(asset, SELECT)
    insert(asset, selection, len(selection["ScriptBytecode"]) - 2, [timer(asset, OPEN, 0.6)])


def patch_popup_trace(asset, _, __):
    opening = K.function_export(asset, OPEN)
    nodes = opening["ScriptBytecode"]
    trace = ("before controller", "before component", "before activation",
             "before virtual focus", "before virtual key", "after virtual key")
    print_string = imported(asset, "PrintString")
    marker = next(n for n in K.function_export(asset, SELECT)["ScriptBytecode"]
                  if n.get("StackNode") == print_string)
    B.check(len(nodes) == 8 and [C.type_name(n) for n in nodes[:5]]
            == ["EX_LetObj", "EX_LetObj", "EX_Context", "EX_Context", "EX_Context"],
            "popup probe startup action sequence changed")
    B.check(not any(D.offset_fields(n) for n in nodes), "cannot trace a callback with absolute jumps")
    trace_size = 0
    for index in reversed(range(len(trace))):
        line = deepcopy(marker)
        line["Parameters"][1]["Value"] = f"R72 popup trace: {trace[index]}"
        nodes.insert(index, line)
        trace_size += C.vm_size(line, asset)
    opening["ScriptBytecodeSize"] += trace_size


def probe_pak(candidate):
    matches = [name for name in (PAK, TRACE_PAK, CONTROLLER_PAK, STATUS_PAK, REARM_PAK, BUTTON_ROUTE_PAK,
                                 LEGACY_OPENING_PAK, SWITCH_PAK, SWITCH_LEGACY_PAK)
               if (candidate / name).is_file()]
    B.check(len(matches) == 1, "select the isolated popup probe candidate")
    return matches[0]


def patch_popup_controller(asset, _, __):
    opening = K.function_export(asset, OPEN)
    assignment, = (node for node in opening["ScriptBytecode"]
                   if C.type_name(node) == "EX_LetObj"
                   and C.variable_name(node.get("VariableExpression")) == "ProbeController")
    original = assignment["AssignmentExpression"]
    B.check(C.import_name(asset, original["ContextExpression"]["StackNode"]) == "GetOwningPlayer",
            "popup controller source changed")
    stock_controller = imported(asset, "GetPlayerController")
    assignment["AssignmentExpression"] = type_node("EX_CallMath", StackNode=stock_controller,
                                                   Parameters=[type_node("EX_Self"), type_node("EX_IntConst", Value=0)])
    opening["ScriptBytecodeSize"] += C.vm_size(assignment["AssignmentExpression"], asset) - C.vm_size(original, asset)
    dependencies = opening["CreateBeforeSerializationDependencies"]
    dependencies.remove(original["ContextExpression"]["StackNode"])
    if stock_controller not in dependencies:
        dependencies.append(stock_controller)


def patch_popup_status(asset, _, __):
    strings = imported(asset, "KismetStringLibrary")
    concat = native_function(asset, "Concat_StrStr", strings)
    bool_to_string = native_function(asset, "Conv_BoolToString", strings)
    cls = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, cls)
    focus = imported(asset, "SetFocus")
    for name, prefix in ((CLOSE, "first"), (REOPEN, "closed"), (VERIFY, "reopened")):
        function = K.function_export(asset, name)
        condition, marker, *tail = function["ScriptBytecode"]
        B.check(C.type_name(condition) == "EX_JumpIfNot" and C.type_name(marker) == "EX_CallMath"
                and all(C.type_name(item) != "EX_Jump" for item in tail), "popup status block changed")
        current = condition["BooleanExpression"]
        if name == REOPEN:
            current = current["Parameters"][0]
            tail.insert(0, context(asset, instance(owner, DRIVER), focus, instance(owner, WEAPON)))
        as_string = type_node("EX_CallMath", StackNode=bool_to_string, Parameters=[current])
        marker["Parameters"][1] = type_node("EX_CallMath", StackNode=concat, Parameters=[
            string(f"R72 popup state {prefix}="), as_string,
        ])
        nodes = [marker, *tail]
        function["ScriptBytecode"] = nodes
        function["ScriptBytecodeSize"] = sum(C.vm_size(node, asset) for node in nodes)
        dependencies = function["CreateBeforeSerializationDependencies"]
        for ref in (bool_to_string, concat):
            if ref not in dependencies:
                dependencies.append(ref)


def patch_popup_rearm(asset, _, __):
    function = K.function_export(asset, REOPEN)
    nodes = function["ScriptBytecode"]
    B.check(len(nodes) == 7, "unexpected focus handoff sequence")
    activate = imported(asset, "Activate")
    deactivate = native_function(asset, "Deactivate", imported(asset, "ActorComponent"))
    target = nodes[1]["ObjectExpression"]
    B.check(C.variable_name(target) == DRIVER and C.import_name(asset, nodes[1]["ContextExpression"]["StackNode"])
            == "SetFocus", "unexpected virtual input driver")
    nodes[1:2] = [context(asset, target, deactivate), context(asset, target, activate, type_node("EX_True"))]
    verify = K.function_export(asset, VERIFY)
    immediate = deepcopy(verify["ScriptBytecode"][0])
    old_index = export_index(asset, verify)
    current_index = export_index(asset, function)
    for node in K.walk(immediate):
        if C.type_name(node) == "FFieldPath" and node["ResolvedOwner"] == old_index:
            node["ResolvedOwner"] = current_index
    immediate["Parameters"][1]["Parameters"][0]["Value"] = "R72 popup trace: reopened-immediate="
    nodes.insert(5, immediate)
    function["ScriptBytecodeSize"] = sum(C.vm_size(node, asset) for node in nodes)
    dependencies = function["CreateBeforeSerializationDependencies"]
    for ref in (deactivate, activate):
        if ref not in dependencies:
            dependencies.append(ref)


def patch_popup_button_route(asset, _, __):
    dropdown = K.named_export(asset, ATTACHMENT)
    setting = "EnableGamepadNavigationMode"
    B.check(all(entry["Name"] != setting for entry in dropdown["Data"]),
            "the production combo box no longer uses the engine's gamepad default")
    # With gamepad capture disabled, Enter uses the same Slate OnButtonClicked method as the mouse.
    dropdown["Data"].append(prop("Bool", setting, False))


def patch_legacy_opening(asset, _, __):
    source = B.load(RELEASE / "goal-research-row-styles-v2/UI_attach_box_main-readback.json")
    name = "ComponentDelegateBinding_0"
    property_name = "ComponentDelegateBindings"
    prior = K.property_value(K.named_export(source, name), property_name)
    current = K.property_value(K.named_export(asset, name), property_name)
    entry, = (bind for bind in prior if [field["Value"] for field in bind["Value"]]
              == [ATTACHMENT, "OnOpening", REORDER])
    B.check([bind for bind in prior if bind != entry] == current,
            "legacy comparison must change only the native opening binding")
    current.insert(prior.index(entry), deepcopy(entry))


def patch_weapon_switch(asset, _, __):
    cls = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, cls)
    weapon = K.named_export(asset, WEAPON)
    weapon["Data"].append(prop("Bool", "EnableGamepadNavigationMode", False))
    opening = K.function_export(asset, OPEN)
    select = K.function_export(asset, SELECT)
    close = K.function_export(asset, CLOSE)
    first, = (node for node in close["ScriptBytecode"] if C.type_name(node) == "EX_CallMath"
              and node["StackNode"] == imported(asset, "PrintString"))
    original_index = export_index(asset, close)
    opening_index = export_index(asset, opening)
    bool_property, = (p for p in close["LoadedProperties"] if p["Name"] == "PopupResult")
    focus_ref = imported(asset, "SetFocus")
    press_ref = imported(asset, "PressAndReleaseKey")

    def relocate_locals(nodes, old, new):
        for n in K.walk(nodes):
            if C.type_name(n) == "FFieldPath" and n["ResolvedOwner"] == old:
                n["ResolvedOwner"] = new

    def method_node(code, method):
        node, = (n for n in code if n.get("ContextExpression", {}).get("StackNode") == method)
        return deepcopy(node)

    def state(widget, tag, function_index):
        node = deepcopy(first)
        concat = node["Parameters"][1]["Parameters"]
        concat[0]["Value"] = "R72 popup state " + tag + "="
        check = concat[1]["Parameters"][0]
        check["ObjectExpression"] = instance(owner, widget)
        relocate_locals(node, original_index, function_index)
        return node

    prime = deepcopy(opening)
    prime_nodes = prime["ScriptBytecode"]
    prime_nodes[-3] = timer(asset, SWITCH, 0.8)
    relocate_locals(prime_nodes, opening_index, len(asset["Exports"]) + 1)
    register_event(asset, cls, prime, PRIME, prime_nodes)
    index = len(asset["Exports"]) + 1
    clone = opening["ScriptBytecode"]
    move = method_node(clone, focus_ref)
    move["ContextExpression"]["Parameters"][0] = instance(owner, WEAPON)
    press = method_node(clone, press_ref)
    relocate_locals(press, opening_index, index)
    switch = deepcopy(close)
    switch["LoadedProperties"] = [deepcopy(bool_property)]
    register_event(asset, cls, switch, SWITCH, [
        state(ATTACHMENT, "prior-attachment", index), move, press, timer(asset, SELECT, 0.8),
        *deepcopy(clone[-2:]),
    ])
    # Keep the existing virtual user when changing weapons, as a physical player would.
    opening["LoadedProperties"] = [deepcopy(bool_property)]
    open_nodes = [method_node(clone, focus_ref), method_node(clone, press_ref), *clone[-3:]]
    opening["ScriptBytecode"] = open_nodes
    opening["ScriptBytecodeSize"] = sum(C.vm_size(n, asset) for n in open_nodes)
    select_index = export_index(asset, select)
    select["LoadedProperties"] = [deepcopy(bool_property)]
    B.check(not any(D.offset_fields(node) for node in select["ScriptBytecode"]),
            "the selection probe needs direct statements")
    checks = [state(WEAPON, "weapon-list", select_index), state(ATTACHMENT, "prior-closed", select_index)]
    select["ScriptBytecode"][0:0] = checks
    select["ScriptBytecodeSize"] += sum(C.vm_size(node, asset) for node in checks)
    dependencies = select["CreateBeforeSerializationDependencies"]
    for check in checks:
        for n in K.walk(check):
            ref = n.get("StackNode")
            if ref is not None and ref not in dependencies:
                dependencies.append(ref)
    construct = K.function_export(asset, "Construct")
    launch_timer, = (n for n in construct["ScriptBytecode"]
                     if n.get("StackNode") == imported(asset, "K2_SetTimer")
                     and n["Parameters"][1].get("Value") == SELECT)
    launch_timer["Parameters"][1]["Value"] = PRIME
    construct["ScriptBytecodeSize"] += len(PRIME) - len(SELECT)


def verify_popup(run):
    candidate = run.resolve(strict=True).parent.parent
    pak = probe_pak(candidate)
    filename = "UI_attach_box_main-readback.json"
    production = "goal-research-row-styles-v2" if pak in (LEGACY_OPENING_PAK, SWITCH_LEGACY_PAK) else BASELINE
    baseline = B.load(RELEASE / production / filename)
    probe = B.load(candidate / filename)
    shared = (REORDER, GENERATE, SELECTION_EVENT, BUY_EVENT, "Do_upgrade_attach")
    for name in shared:
        original = K.function_export(baseline, name)
        tested = K.function_export(probe, name)
        B.check(original["ScriptBytecode"] == tested["ScriptBytecode"], f"popup probe changed {name}")
    bindings = ("ComponentDelegateBinding_0", "ComponentDelegateBindings")
    B.check(K.property_value(K.named_export(baseline, bindings[0]), bindings[1])
            == K.property_value(K.named_export(probe, bindings[0]), bindings[1]),
            "popup probe changed the production delegate bindings")
    report_name = "research-popup-probe.json"
    switched = pak in (SWITCH_PAK, SWITCH_LEGACY_PAK)
    button_route = pak in (BUTTON_ROUTE_PAK, LEGACY_OPENING_PAK) or switched
    markers = STATUS_MARKERS if pak in (STATUS_PAK, REARM_PAK) or button_route else MARKERS
    if button_route:
        B.check(K.property_value(K.named_export(probe, ATTACHMENT), "EnableGamepadNavigationMode") is False,
                "button route fixture changed its input mode")
    status = verify_run(run, pak=pak, markers=markers, report_name=report_name)
    report = B.load(run / report_name)
    report["productionCandidate"] = production
    report["verifiedProductionFunctions"] = shared
    if button_route:
        report["inputRoute"] = "SComboBox::OnButtonClicked via Enter with gamepad capture disabled in the probe"
    report["trace"] = [line.split("R72 popup trace: ", 1)[1]
                       for line in (run / "battle-visual.log").read_text(encoding="utf-8", errors="replace").splitlines()
                       if "LogBlueprintUserMessages:" in line and "R72 popup trace: " in line]
    report["popupStates"] = [line.split("R72 popup state ", 1)[1]
                             for line in (run / "battle-visual.log").read_text(encoding="utf-8", errors="replace").splitlines()
                             if "LogBlueprintUserMessages:" in line and "R72 popup state " in line]
    if switched:
        report["expectedSwitchStates"] = [m.split("R72 popup state ", 1)[1] for m in SWITCH_MARKERS]
        status = int(bool(status) or report["popupStates"][:3] != report["expectedSwitchStates"])
        report["status"] = "FAIL" if status else "PASS"
        print(report["status"], "weapon switch sequence", flush=True)
    B.dump(report, run / report_name)
    return status


def run_popup(candidate):
    pak = probe_pak(candidate)
    last = ("R72 popup state reopened=" if pak in (STATUS_PAK, REARM_PAK, BUTTON_ROUTE_PAK, LEGACY_OPENING_PAK,
                                                    SWITCH_PAK, SWITCH_LEGACY_PAK)
            else MARKERS[-1])
    run, process = launch(candidate, "research-sdk-sample", return_process=True)
    profile = run / "User"
    log = run / "battle-visual.log"
    try:
        deadline = time.monotonic() + 115
        while process.poll() is None and time.monotonic() < deadline:
            if crash_reports(profile):
                break
            if log.is_file() and last in log.read_text(encoding="utf-8", errors="replace"):
                # Let Slate paint the reopened popup and expose deferred errors.
                time.sleep(2)
                break
            time.sleep(0.5)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
    return verify_popup(run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--verify-run", type=Path)
    action.add_argument("--run", type=Path)
    revision = parser.add_mutually_exclusive_group()
    revision.add_argument("--trace", action="store_true")
    revision.add_argument("--stock-controller", action="store_true")
    revision.add_argument("--safe-status", action="store_true")
    revision.add_argument("--rearm-input", action="store_true")
    revision.add_argument("--button-route", action="store_true")
    revision.add_argument("--legacy-opening", action="store_true")
    revision.add_argument("--switch-weapon", action="store_true")
    revision.add_argument("--switch-weapon-legacy", action="store_true")
    args = parser.parse_args()
    if args.verify_run:
        raise SystemExit(verify_popup(args.verify_run))
    if args.run:
        raise SystemExit(run_popup(args.run))
    if args.switch_weapon or args.switch_weapon_legacy:
        source = "goal-research-popup-legacy-opening" if args.switch_weapon_legacy else "goal-research-popup-button-route"
        pak = SWITCH_LEGACY_PAK if args.switch_weapon_legacy else SWITCH_PAK
        build_overlay(args.output.resolve(), source, pak, {RESEARCH: patch_weapon_switch}, build_mode="debug")
    elif args.legacy_opening:
        build_overlay(args.output.resolve(), "goal-research-popup-button-route", LEGACY_OPENING_PAK,
                      {RESEARCH: patch_legacy_opening}, build_mode="debug")
    elif args.button_route:
        build_overlay(args.output.resolve(), "goal-research-row-popup-rearm", BUTTON_ROUTE_PAK,
                      {RESEARCH: patch_popup_button_route}, build_mode="debug")
    elif args.rearm_input:
        build_overlay(args.output.resolve(), "goal-research-row-popup-status", REARM_PAK,
                      {RESEARCH: patch_popup_rearm}, build_mode="debug")
    elif args.safe_status:
        build_overlay(args.output.resolve(), "goal-research-row-popup-controller", STATUS_PAK,
                      {RESEARCH: patch_popup_status}, build_mode="debug")
    elif args.stock_controller:
        build_overlay(args.output.resolve(), "goal-research-row-popup-trace-v2", CONTROLLER_PAK,
                      {RESEARCH: patch_popup_controller}, build_mode="debug")
    elif args.trace:
        build_overlay(args.output.resolve(), "goal-research-row-popup-probe", TRACE_PAK,
                      {RESEARCH: patch_popup_trace}, build_mode="debug")
    else:
        build_overlay(args.output.resolve(), BASELINE, PAK,
                      {PLAYER: patch_player, WEAPON_BOX: patch_box, RESEARCH: patch_popup}, build_mode="debug")
