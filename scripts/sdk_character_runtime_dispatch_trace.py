#!/usr/bin/env python3
"""SDK-M2-CHARACTER-RUNTIME-DISPATCH-TRACE: read-only cooked-asset dispatch trace."""
import argparse
import json
import re

from sdk_daily_quest_native_trace import decode, find, load, rows
TASK_ID = "SDK-M2-CHARACTER-RUNTIME-DISPATCH-TRACE"
DELIVERABLE = "sdk_character_runtime_dispatch_trace.py"
MAX_MATCHES, MAX_TEXT = 12, 160
PICKER = ("update_all_select_slot", "set_character_cache", "save_BP_null_character", "get_character_select_array")
PLAYER = ("load_character_select_array", "save_character_select_array", "CC_DO_character_change",
          "Launch_Character_AOI", "AOI_CC_select_player_character", "AOI_CC_set_character_type",
          "GG_change_character_spawn_BP_null", "A0_update_character_mesh", "A0_get_asset_table")
PICKER_REFS = ("Array_Contains", "selectable", "set_character_cache", "save_BP_null_character", "get_character_select_array")
PLAYER_REFS = ("AOI_CC_set_character_type", "save_character_select_array", "GG_change_character_spawn_BP_null", "Launch_Character_AOI")
EXPECT = {
    ("picker", "update_all_select_slot"): {"Array_Contains(": 656, "update_character_enable_type(": 738},
    ("picker", "set_character_cache"): {"AOI_CC_set_character_type(": 142, "AOI_CC_select_player_character(": 187},
    ("picker", "save_BP_null_character"): {"CC_DO_character_change(": 43},
    ("picker", "get_character_select_array"): {"load_character_select_array(": 43},
    ("child_widget", "ExecuteUbergraph_UI_character_select_child_down"): {"set_AI_cache(": 338, "set_character_cache(": 514},
    ("player", "load_character_select_array"): {"call(167827)": 0},
    ("player", "save_character_select_array"): {"call(136885)": 18},
    ("player", "CC_DO_character_change"): {"call(346445)": 36},
    ("player", "Launch_Character_AOI"): {"call(712931)": 54},
    ("player", "AOI_CC_select_player_character"): {"call(339656)": 36},
    ("player", "AOI_CC_set_character_type"): {"call(343170)": 18},
    ("player", "GG_change_character_spawn_BP_null"): {"call(875079)": 0},
    ("player", "A0_update_character_mesh"): {"NotEqual_ByteByte(": 744, "goto 51717": 789},
    ("player", "A0_get_asset_table"): {"GetDataTableRowFromName(": 0},
}
def operation(node):
    kind = str(node.get("kind") or "").upper()
    if any(x in kind for x in ("CALL", "FUNC", "EXEC")): return "CALL"
    if any(x in kind for x in ("JUMP", "BRANCH")): return "JUMP"
    if any(x in kind for x in ("PROP", "VAR", "DATA")): return "ACCESS"
    return "RETURN" if "RETURN" in kind else (kind or "UNKNOWN")
def scan(nodes, token, limit=MAX_MATCHES):
    token, hits = token.casefold(), []
    for node in nodes:
        text = str(node.get("text") or "")
        if token in text.casefold():
            hits.append({"address": node.get("address"), "kind": node.get("kind"), "operation": operation(node), "text": text[:MAX_TEXT]})
            if len(hits) >= limit: break
    return hits
def precision(exports, errors):
    resolutions = {record["resolution"] for record in exports.values()}
    if resolutions - {"exact", "approximate"}:
        return "unknown"
    if "approximate" in resolutions:
        return "approximate"
    return "unknown" if errors else "exact"
def ordinal_summary(nodes):
    choices = []
    for node in nodes:
        if match := re.search(r"NotEqual_ByteByte\(player_charaeter_type, (\d+)\)", node["text"]):
            choices.append({"address": node["address"], "ordinal": int(match[1])})
    return {"ordinal_tests": choices, "default_jump": next(
        (node for node in nodes if node["address"] == 789 and node["kind"] == "EX_Jump"), None)}


def static_defaults(path):
    asset, digest = load(path)
    export = find(rows(asset), "Default__GG_save_S_C")
    props = [p for p in (export or {}).get("Data", []) if p.get("Name") == "character_select_array"]
    members = [p.get("EnumValue") for p in props[0]["Value"]] if len(props) == 1 else []
    return {"path": path, "sha256": digest, "members": members,
            "exactness": "exact" if members and all(isinstance(v, str) for v in members) else "unknown"}
def source(path, kind, names, refs):
    asset, digest = load(path); items = list(rows(asset))
    exports, errors, all_nodes = {}, [], []
    for name in names:
        export = find(items, name)
        if export is None:
            exports[name] = {"export": name, "decode_count": 0, "resolution": "missing", "error": "export not found", "node_count": 0, "matches": {}}
            errors.append({"symbol": name, "severity": "unknown", "reason": "export not found"}); continue
        resolution, nodes, error = decode(asset, export)
        record = {"export": name, "decode_count": 1, "resolution": str(resolution), "error": None if error is None else str(error), "node_count": len(nodes), "matches": {}}
        all_nodes.extend(nodes)
        for token, address in EXPECT.get((kind, name), {}).items():
            hits = scan(nodes, token)
            match = {"expected_address": address, "hits": hits,
                     "node_address_match": resolution == "exact" and any(h["address"] == address for h in hits)}
            if not match["node_address_match"]:
                errors.append({"symbol": token, "export": name, "expected_address": address})
            record["matches"][token] = match
        if name == "A0_update_character_mesh": record["ordinal_summary"] = ordinal_summary(nodes)
        exports[name] = record
    references = {token: scan(all_nodes, token) for token in refs}
    return {"path": path, "sha256": digest, "exports": exports, "references": references, "errors": errors,
            "exactness": precision(exports, errors), "decode_count": sum(r["decode_count"] for r in exports.values())}
def build_report(args):
    sources = {
        "picker": source(args.picker, "picker", PICKER, PICKER_REFS),
        "child_widget": source(args.child_widget, "child_widget", ("ExecuteUbergraph_UI_character_select_child_down",), ()),
        "player": source(args.player, "player", PLAYER, PLAYER_REFS),
        "static_save": static_defaults(args.static_save)}
    scope = {
        "unresolved": [
            "actual click, visibility and character change in the game",
            "player ubergraph dispatch body, spawn results, and existing save behavior"],
        "runtime_claims": False, "raw_save_data_accessed": False, "asset_mutation": False}
    values = [s["exactness"] for s in sources.values()]
    exactness = "unknown" if "unknown" in values else ("approximate" if "approximate" in values else "exact")
    return {"taskId": TASK_ID, "deliverable": DELIVERABLE, "sources": sources, "scope": scope,
            "script_exactness": exactness, "report_cap": {"max_matches": MAX_MATCHES, "max_text": MAX_TEXT}}
def main(argv=None):
    parser = argparse.ArgumentParser(description="read-only character runtime dispatch trace")
    for flag in ("picker", "child-widget", "player", "static-save"): parser.add_argument("--" + flag, required=True)
    parser.add_argument("--output", required=True); args = parser.parse_args(argv)
    report = build_report(args)
    with open(args.output, "x", encoding="utf-8") as handle: json.dump(report, handle, indent=2, sort_keys=True)
    return 0
if __name__ == "__main__": raise SystemExit(main())
