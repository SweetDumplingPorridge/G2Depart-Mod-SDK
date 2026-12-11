#!/usr/bin/env python3
"""Static read-only evidence for SDK-M3 native multi-save slot bindings.

The report records observed nodes and reserves measured addresses for exact
decodes. This tool requires cooked blueprint JSON and writes a new report.
"""
import argparse
import json
import sys

from sdk_daily_quest_native_trace import decode, find, load, rows

CHILD, PARENT, MENU = "stock_player_child", "stock_player_parent", "stock_main_menu"
UNKNOWNS = {"savegame_runtime": "unknown", "menu_setter_slot_id": "unknown", "transaction_behavior": "unknown"}
PARENT_VALUES = {"save_slot_name_D": "GG_save_D_", "save_slot_name_S": "GG_save_S_"}

LOAD = [(23, "IsLocallyControlled"), (61, "let slot_ID_loco := Slot_ID"),
        (125, "Concat_StrStr(save_slot_name_{bank},"), (171, "DoesSaveGameExist"),
        (302, "LoadGameFromSlot"), (589, "SaveGameToSlot")]  # 589 is the create fallback
SAVE = [(61, "let slot_ID_loco := Slot_ID"), (125, "Concat_StrStr(save_slot_name_{bank},"),
        (171, "SaveGameToSlot")]
CLEAR_NODES = [
    (None, 'Concat_StrStr(save_slot_name_S, "0")'),
    (None, 'DeleteGameInSlot(CallFunc_Concat_StrStr_ReturnValue_1, 0)'),
    (None, 'Concat_StrStr(save_slot_name_D, "0")'),
    (None, 'DeleteGameInSlot(CallFunc_Concat_StrStr_ReturnValue, 0)'),
]

SPEC = {
    CHILD: {
        "load_D_slot_loco": (LOAD, "D", "exact; 589 is the create fallback"),
        "Load_S_Slot_Loco": (LOAD, "S", "exact; 589 is the create fallback"),
        "save_D_slot_loco_end": (SAVE, "D", "exact; 61 copies Slot_ID, 171 commits to D bank"),
        "save_s_slot_loco_end": (SAVE, "S", "exact; 61 copies Slot_ID, 171 commits to S bank"),
    },
    MENU: {
        "SL_get_save_slot": ([(0, "let slot_ID_cache := slot_ID_loco"), (64, "Concat_StrStr(save_slot_name_S,"),
                              (110, "DoesSaveGameExist")],
                             "S", "exact; 0 copies local slot_ID_loco, 110 static bank only"),
        "Load_S_Slot_Loco": ([(23, "slot_ID_loco := Slot_ID"), (87, "Concat_StrStr(save_slot_name_S,"),
                             (264, "LoadGameFromSlot")], "S", "exact; 87 static stem"),
        "SL_clear_save_slot": (CLEAR_NODES, "S", "approximate; symbolic fixed \"0\", deletion never run"),
    },
}
WRAPPERS = {"create_save_slot": "279485", "save_event": "278885", "load_event": "279055"}


def parent_data(asset):
    export = find(rows(asset), "Default__Player_char_main_C")
    data = export.get("Data") if isinstance(export, dict) else None
    props = {}
    for name in PARENT_VALUES:
        matches = [item.get("Value") for item in data or [] if isinstance(item, dict) and item.get("Name") == name]
        if len(matches) == 1:
            props[name] = matches[0]
    fields = [{"name": name, "expected_value": value, "actual_value": props.get(name), "matched": props.get(name) == value}
              for name, value in PARENT_VALUES.items()]
    ok = export is not None and all(field["matched"] for field in fields)
    return {"export": "Default__Player_char_main_C", "found": export is not None, "ubergraph_decoded": False,
            "fields": fields, "status": "verified" if ok else "mismatch"}


def inspect(asset, key, name, expected, bank, annotation):
    export = find(rows(asset), name)
    if export is None:
        return {"asset": key, "function": name, "found": False, "status": "missing", "annotation": annotation}
    precision, nodes, error = decode(asset, export)
    withheld = precision != "exact"
    checks = []
    for address, template in expected:
        fragment = template.format(bank=bank)
        matches = [node for node in nodes if fragment in node["text"]
                   and (address is None or (not withheld and node["address"] == address))]
        checks.append({"expected_address": address, "expect_contains": fragment,
                       "matched": len(matches) == 1})
    matched = all(check["matched"] for check in checks)
    status = precision if withheld else "verified"
    if not matched and precision != "unknown":
        status = "mismatch"
    return {"asset": key, "function": name, "found": True, "precision": precision, "status": status,
            "annotation": annotation, "checks": checks, "error": error, "addresses_withheld": withheld,
            "nodes": [{"address": None if withheld else node["address"], "kind": node["kind"], "text": node["text"]}
                      for node in nodes]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Static read-only native save slot evidence.")
    for flag in ("--stock-player-child", "--stock-player-parent", "--stock-main-menu"):
        parser.add_argument(flag, required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    paths = {CHILD: args.stock_player_child, PARENT: args.stock_player_parent, MENU: args.stock_main_menu}
    report = {"taskId": "SDK-M3-NATIVE-SAVE-SLOT-BINDINGS", "tool": "sdk_native_slot_bindings_trace.py",
              "output": args.output, "read_only": True, "unknowns": UNKNOWNS, "assets": {}, "parent_data": None,
              "functions": [], "wrappers": [], "errors": [],
              "effects": {"save_files_modified": False, "saves_deleted": False, "gvas_parsed": False}}
    loaded = {}
    for key, path in paths.items():
        try:
            asset, digest = load(path)
            loaded[key] = asset
            report["assets"][key] = {"path": path, "sha256_derived": digest}
        except (OSError, ValueError) as exc:
            report["errors"].append({"asset": key, "path": path, "error": "%s: %s" % (type(exc).__name__, exc)})
    for key in (CHILD, MENU):
        if key in loaded:
            report["functions"].extend(inspect(loaded[key], key, name, *spec) for name, spec in SPEC[key].items())
    if CHILD in loaded:
        for name, called in WRAPPERS.items():
            report["wrappers"].append(inspect(loaded[CHILD], CHILD, name, [(0, f"call({called})")], "",
                                               "Wrapper call only. The destination body was not decoded."))
    report["parent_data"] = parent_data(loaded[PARENT]) if PARENT in loaded else {"status": "not_provided", "ubergraph_decoded": False}
    try:
        with open(args.output, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(report, indent=2) + "\n")
    except OSError as exc:
        print("refusing output %s: %s" % (args.output, exc), file=sys.stderr)
        return 3
    print(json.dumps({"output": args.output, "functions": len(report["functions"]), "errors": report["errors"]}, sort_keys=True))
    return 2 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
