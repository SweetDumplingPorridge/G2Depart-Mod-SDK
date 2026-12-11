#!/usr/bin/env python3
"""Read-only talent runtime bindings report over supplied cooked JSON exports."""
import argparse
import json
import re
from pathlib import Path

import sdk_daily_quest_native_trace as native

TASK = "SDK-M2-TALENT-RUNTIME-BINDINGS"
ASSETS = (("main", "UI_child_L4_main.json"), ("skill_icon", "UI_child_L4_skill_icon.json"),
          ("add_skill_check", "UI_child_add_skill_check.json"))
MAIN_FUNCS = ("load_all_skill", "load_all_skill_target", "load_one_skill_after_add_point",
              "check_all_skill_icon_state", "get_all_skill_icon_array",
              "get_skill_icon_array_by_floor", "update_skill_point", "update_S_perk",
              "update_after_add_point", "update_U_skill_layer", "load_skill_map")
ICON_FUNCS = ("add_point", "update_L4_after_add_point", "UI_check_add_skill",
              "creat_check_UI", "ExecuteUbergraph_UI_child_L4_skill_icon")
CHECK_FUNCS = ("ExecuteUbergraph_UI_child_add_skill_check",
               "BndEvt__Button_yes_K2Node_ComponentBoundEvent_0_OnButtonClickedEvent__DelegateSignature")
FUNCS = {"main": MAIN_FUNCS, "skill_icon": ICON_FUNCS, "add_skill_check": CHECK_FUNCS}
PATTERNS = (
    ("data_table_lookup", r"GetDataTableRow|FindRow|GetDataRow"),
    ("icon_binding", r"skill_icon|skillicon|icon_array|iconarray"),
    ("skill_point_ref", r"skill_point|skillpoint|addpoint|point_skill"),
    ("skill_mutation_ref", r"update_skill_point|update_after_add_point|update_S_perk|main_save_skill_point|add_skill_and_save"),
    ("event_dispatch", r"\bcall\(\d+\)"),
)
BOUND_TOKENS = ("Array_Length", "Map_Keys", "Array_Get", "ForEach", "Loop", "Branch",
                "<=", ">=", "==", "!=")
SMOKE = ((119, "add_skill_point"), (187, "add_skill_point_target"))


def fmt(address):
    return f"0x{address:X}"


def report(asset, index, name):
    entry = index.get(name)
    body = {"export": name, "resolution": "missing",
            "decoder_error": "export absent or lacks ScriptBytecode",
            "node_count": 0, "matched_nodes": {}, "bound_observations": [],
            "bounds": {"kind": "RUNTIME_UNKNOWN"}}
    if entry is None:
        return body
    resolution, nodes, error = native.decode(asset, entry)
    lines = [{"index": n.get("index"), "address": n.get("address"),
              "nice_address": fmt(n.get("address")), "text": str(n.get("text", ""))}
             for n in nodes]
    body.update(resolution=None if resolution is None else str(resolution),
                decoder_error=None if error is None else str(error),
                node_count=len(lines),
                matched_nodes={label: [r for r in lines if re.search(p, r["text"], re.IGNORECASE)]
                               for label, p in PATTERNS},
                bound_observations=[r for r in lines
                                    if any(t in r["text"] for t in BOUND_TOKENS)],
                bounds={"kind": "RUNTIME_UNKNOWN",
                        "detail": "runtime loop and comparison bounds"})
    return body

def slot_exports(asset):
    rows = []
    for export in asset["Exports"]:
        name = export["ObjectName"]
        fields = [field["Name"] for field in export.get("LoadedProperties", [])
                  if re.search(r"slot|skill|perk|icon", field["Name"], re.IGNORECASE)]
        if name.endswith("_C") and fields:
            rows.append({"object_name": name, "field_names": sorted(fields),
                         "comparable_count": len(fields)})
        if "WidgetTree" in name:
            rows.append({"object_name": name, "serialized_property_count": len(export.get("Data", []))})
    return rows


def confirmation(asset, functions):
    names = [str(e.get("ObjectName", "")) for e in asset.get("Exports", ())]
    event = CHECK_FUNCS[1]
    return {"event": event, "present": event in names,
            "decoded": functions[event]["resolution"] in ("exact", "approximate"),
            "claim": "only the yes OnButtonClickedEvent binding is confirmed"}

def smoke(add_point):
    refs = add_point["matched_nodes"].get("skill_point_ref", [])
    rows = []
    for address, target in SMOKE:
        pattern = re.compile(r"\b%s\b" % re.escape(target))
        hits = [r for r in refs if r["nice_address"] == fmt(address)
                and pattern.search(r["text"])]
        rows.append({"address": address, "nice_address": fmt(address),
                     "expected_invoke": target, "confirmed": bool(hits),
                     "text": hits[0]["text"] if hits else None})
    return {"anchor": "UI_child_L4_skill_icon.add_point", "rows": rows}

def build(root, player=None):
    base = Path(root)
    assets, raw = {}, {}
    for key, filename in ASSETS:
        path = base / filename
        asset, sha256 = native.load(str(path))
        index = {e["ObjectName"]: e for e in asset.get("Exports", ())
                 if e.get("ScriptBytecode")}
        raw[key] = asset
        assets[key] = {"asset": str(path), "sha256": sha256,
                       "functions": {n: report(asset, index, n) for n in FUNCS[key]},
                       "slot_exports": slot_exports(asset)}
    if player is not None:
        asset, sha256 = native.load(player)
        index = {e["ObjectName"]: e for e in asset["Exports"] if e.get("ScriptBytecode")}
        selectors = ("add_skill_point", "main_save_skill_point", "main_load_skill_point",
                     "add_skill_and_save_and_update", "ExecuteUbergraph_Player_char_main")
        assets["native_player"] = {"asset": str(player), "sha256": sha256,
                                   "functions": {name: report(asset, index, name) for name in selectors}}
    check = assets["add_skill_check"]
    return {"taskId": TASK, "readOnly": True, "root": str(base.resolve()),
            "assets": assets,
            "confirmation": confirmation(raw["add_skill_check"], check["functions"]),
            "smoke": smoke(assets["skill_icon"]["functions"]["add_point"]),
            "boundsNote": "RUNTIME_UNKNOWN: no literal constant bounds claimed"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--player", type=Path)
    args = parser.parse_args()
    payload = json.dumps(build(args.root, args.player), indent=2, sort_keys=True) + "\n"
    with Path(args.output).open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)

if __name__ == "__main__":
    main()
