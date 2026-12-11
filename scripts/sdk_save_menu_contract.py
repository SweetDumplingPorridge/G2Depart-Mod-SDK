"""Trace stock save menu entry points from cooked assets without opening saves."""

import argparse
import json
import re
import sys
from pathlib import Path

from sdk_daily_quest_native_trace import decode, load

MENU = (
    'ExecuteUbergraph_UI_main_menu_start_001', 'SL_get_save_slot', 'SL_clear_save_slot',
    'Load_S_Slot_Loco', 'UI_check_load_game_enable', 'UI_get_already started_game_info',
    'save_S_slot_loco_end', 'QS_save_new_game', 'UI_newgame_reset_instance',
    'UI_load_set_language', 'UI_select_set_language',
)
MENU_BUTTONS = ('Button_load_game', 'Button_new_game')
APIS = re.compile(r'\b(DoesSaveGameExist|LoadGameFromSlot|DeleteGameInSlot|SaveGameToSlot)\(', re.I)
FLOW = re.compile(r'save|slot|load|language|layer|yes|confirm|main_menu|remove|reset', re.I)
SLOT_FIELD = re.compile(r'slot|save', re.I)


def functions(asset, role):
    exports = {entry['ObjectName']: entry for entry in asset['Exports'] if entry.get('ScriptBytecode')}
    if role == 'menu':
        targets = list(MENU)
        for button in MENU_BUTTONS:
            targets.extend(name for name in exports if button in name and 'OnButtonClickedEvent' in name)
    else:
        targets = [name for name in exports if name.startswith('ExecuteUbergraph_') or 'OnButtonClickedEvent' in name]
    rows = []
    for name in targets:
        if name in exports:
            export = exports[name]
            resolution, nodes, error = decode(asset, export)
            evidence = [node for node in nodes if FLOW.search(node['text'])]
            size = export.get('ScriptBytecodeSize')
        else:
            resolution, evidence, error, size = 'unknown', [], 'export_not_found', None
        rows.append({'function': name, 'resolution': resolution, 'error': error,
                     'declaredBytes': size, 'observations': evidence})
    return rows


def menu_prefixes(asset):
    cdo = next((item for item in asset['Exports'] if item['ObjectName'] == 'Default__UI_main_menu_start_001_C'), {})
    props = {item['Name']: item.get('Value') for item in cdo.get('Data', [])}
    return {field: props.get(field) for field in ('save_slot_name_D', 'save_slot_name_S')}


def inspect(paths):
    inputs, roles = {}, {}
    for role, path in paths.items():
        asset, digest = load(path)
        inputs[role] = {'path': str(path), 'sha256': digest}
        if role == 'instance':
            roles[role] = {'slotSaveFields': [
                {'export': item['ObjectName'], 'name': prop['Name']}
                for item in asset['Exports'] for prop in item.get('LoadedProperties', [])
                if SLOT_FIELD.search(prop['Name'])
            ]}
        else:
            roles[role] = {'functions': functions(asset, role)}
            if role == 'menu':
                roles[role]['prefixes'] = menu_prefixes(asset)
    calls = [{**node, 'role': role, 'function': row['function'], 'resolution': row['resolution']}
             for role, entry in roles.items() for row in entry.get('functions', [])
             for node in row['observations'] if APIS.search(node['text'])]
    return {'taskId': 'SDK-M3-SAVE-MENU-CONTRACT', 'inputs': inputs, 'assets': roles,
            'nativeSlotCallSites': calls, 'scope': 'static call operands and declared fields',
            'runtime': 'NOT_RUN', 'pending': ['slot routing', 'in-game save and restore']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('menu', 'new-check', 'skip-check', 'instance', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args(argv)
    paths = {role: getattr(args, role) for role in ('menu', 'new_check', 'skip_check', 'instance')}
    try:
        report = inspect(paths)
        with args.output.open('x', encoding='utf-8') as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'Save menu contract failed: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
