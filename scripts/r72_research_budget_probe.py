"""Verify the real SMG drum transaction and research-row state in isolation."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import time

from r71_selector_fifth_eject import type_node
from r72_auto_verify import MAPS, crash_reports, log_evidence, save_evidence
from r72_feedback_candidate import B, C, K, RELEASE, build_modes
from r72_research_dropdown_widget import ATTACHMENT, WEAPON, export_index, native_function, pointer, string
from r72_research_option_order import REORDER
from r72_research_purchase_widget import change_display, register_event
from r72_research_row_styles import GENERATE, STATE_ARRAYS, context, imported
from r72_research_startup_probe import RESEARCH, SELECT, event, timer
from r72_research_widget_state import CAN_BUY, ROW, call, instance
from r72_sdk_card import build_overlay
from r72_visual_fixture import launch


BASELINE = "goal-research-row-startup-probe"
PRODUCTION = "goal-research-row-stable-open"
PAK = "G2_R72_ProbeResearchBudget_P.pak"
STEPS = ("selected", "purchased", "repeated")
BUY = "G2ProbeConfirmDrum"
REPEAT = "G2ProbeRepeatDrum"
OBSERVE = "G2ProbeObserveDrumState"
DRUM, COST = 130, 5000
PREFIX = "R72 drum budget: "


def patch_budget(asset, _, __):
    cls = K.named_export(asset, "UI_attach_box_main_C")
    owner = export_index(asset, cls)
    catalog = B.load(RELEASE / BASELINE / "research-catalog.json")["weapons"]
    (weapon, drum), = ((w, r) for w in catalog.values() for r in w["attachments"] if r["row"] == DRUM)
    B.check(drum["cost"] == COST, "drum test price changed")
    select = K.function_export(asset, SELECT)
    original = select["ScriptBytecode"]
    B.check(len(original) == 5 and original[1].get("VirtualFunctionName") == "ResearchBuySelected",
            "unexpected startup probe selection callback")
    stock_set = imported(asset, "SetSelectedOption")
    target = string(drum["label"])
    marker = deepcopy(original[2])
    index = len(asset["Exports"]) + 1
    strings = imported(asset, "KismetStringLibrary")
    concat = native_function(asset, "Concat_StrStr", strings)
    as_bool = native_function(asset, "Conv_BoolToString", strings)
    as_int = imported(asset, "Conv_IntToString")
    array_class = imported(asset, "KismetArrayLibrary")
    array_object = type_node("EX_ObjectConst", Value=imported(asset, "Default__KismetArrayLibrary"))
    contains = native_function(asset, "Array_Contains", array_class)
    selected_row = instance(owner, ROW)
    read_flag = pointer(index, "Found")
    stage = type_node("EX_LocalVariable", Variable=pointer(index, "Stage"))

    def static(method, *values):
        return type_node("EX_CallMath", StackNode=method, Parameters=list(values))

    def contains_state(name):
        return context(asset, array_object, contains, instance(owner, name), target, result=read_flag)

    message = string(PREFIX)
    for value in (stage, string("="), static(as_int, selected_row), string("/"),
                  static(as_bool, instance(owner, CAN_BUY)), string("/"),
                  static(as_bool, contains_state(STATE_ARRAYS[1])), string("/"),
                  static(as_bool, contains_state(STATE_ARRAYS[0]))):
        message = static(concat, message, value)
    marker["Parameters"][1] = message
    template = deepcopy(K.function_export(asset, "Construct"))
    reorder = K.function_export(asset, REORDER)
    types = {p["Name"]: p for p in reorder["LoadedProperties"]}
    template["FunctionFlags"] = "FUNC_Public, FUNC_BlueprintCallable, FUNC_BlueprintEvent"
    template["SuperIndex"] = 0
    template["LoadedProperties"] = [
        dict(types["SelectedItem"], Name="Stage", PropertyFlags="CPF_Parm"),
        dict(types["CallFunc_Array_Contains_ReturnValue"], Name="Found", PropertyFlags="CPF_None"),
    ]
    register_event(asset, cls, template, OBSERVE, [marker, *deepcopy(original[-2:])])

    def confirm():
        # Deliberately pass the wrong dialog price to verify the live table remains authoritative.
        return call("Do_upgrade_attach", type_node("EX_IntConst", Value=DRUM),
                    type_node("EX_FloatConst", Value="+0"))

    event(asset, cls, "Construct", BUY, [confirm(), call(OBSERVE, string(STEPS[1])), timer(asset, REPEAT, 1.2)])
    event(asset, cls, "Construct", REPEAT, [confirm(), call(OBSERVE, string(STEPS[2]))])
    replacement = [
        change_display(asset, owner, WEAPON, stock_set, string(weapon["label"])),
        change_display(asset, owner, ATTACHMENT, stock_set, target),
        call(OBSERVE, string(STEPS[0])), timer(asset, BUY, 1.2), *original[-2:],
    ]
    select["ScriptBytecode"] = replacement
    select["ScriptBytecodeSize"] = sum(C.vm_size(n, asset) for n in replacement)
    if stock_set not in select["CreateBeforeSerializationDependencies"]:
        select["CreateBeforeSerializationDependencies"].append(stock_set)


def verify_run(run):
    run = run.resolve(strict=True)
    candidate = run.parent.parent
    B.check(candidate.parent == RELEASE.resolve() and run.parent.name == "verification" and (candidate / PAK).is_file(),
            "select a run from the isolated research budget probe")
    stable = B.load(RELEASE / PRODUCTION / "UI_attach_box_main-readback.json")
    tested = B.load(candidate / "UI_attach_box_main-readback.json")
    shared = (REORDER, GENERATE, "Do_upgrade_attach", "ResearchBuySelected")
    B.check(all(K.function_export(stable, name)["ScriptBytecode"] == K.function_export(tested, name)["ScriptBytecode"]
                for name in shared), "test fixture changed production functions")
    profile = run / "User"
    input_save = B.load(run / "scenario.json")["researchSave"]
    points = input_save["researchPoints"]
    output_save = save_evidence(profile / "Saved/SaveGames/GG_save_S_0.sav")
    content = (run / "battle-visual.log").read_text(encoding="utf-8", errors="replace")
    runtime = log_evidence(content, PAK, MAPS["battle"])
    crashes = crash_reports(profile)
    traces = [line.split(PREFIX, 1)[1] for line in content.splitlines()
              if "LogBlueprintUserMessages:" in line and PREFIX in line]
    if points < COST:
        expected = [f"{step}=130/false/false/true" for step in STEPS]
        owned = input_save["unlockedRows"]
        balance = points
    else:
        expected = ["selected=130/true/false/false", "purchased=130/false/true/false", "repeated=130/false/true/false"]
        owned = [*input_save["unlockedRows"], DRUM]
        balance = points - COST
    passed = (DRUM not in input_save["unlockedRows"] and points in (4999, 5000, 10000)
              and output_save["researchPoints"] == balance
              and sorted(output_save["unlockedRows"]) == sorted(owned) and traces == expected
              and runtime["mount"] and runtime["mapCompleted"] and not (runtime["fatal"] or runtime["blueprintErrors"] or crashes))
    report = {"status": "PASS" if passed else "FAIL", "input": input_save, "output": output_save,
              "expectedStates": expected, "observedStates": traces, "productionFunctions": shared,
              "crashReports": crashes, "runtime": runtime}
    B.dump(report, run / "research-budget-probe.json")
    print(report["status"], run / "research-budget-probe.json", flush=True)
    return not passed


def run_case(candidate, points):
    B.check((candidate / PAK).is_file(), "select the research budget probe candidate")
    run, process = launch(candidate, "research-purchase", research_points=points, return_process=True)
    log = run / "battle-visual.log"
    try:
        deadline = time.monotonic() + 115
        while process.poll() is None and time.monotonic() < deadline:
            if crash_reports(run / "User"):
                break
            if log.is_file() and PREFIX + "repeated=" in log.read_text(encoding="utf-8", errors="replace"):
                time.sleep(2)
                break
            time.sleep(0.5)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
    return verify_run(run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--run", type=Path)
    action.add_argument("--verify-run", type=Path)
    parser.add_argument("--points", type=int, choices=(4999, 5000, 10000))
    args = parser.parse_args()
    if args.run:
        cases = (args.points,) if args.points is not None else (4999, 5000, 10000)
        raise SystemExit(any([run_case(args.run, points) for points in cases]))
    if args.verify_run:
        raise SystemExit(verify_run(args.verify_run))
    build_overlay(args.output.resolve(), BASELINE, PAK, {RESEARCH: patch_budget}, build_mode=build_modes.DEBUG)
