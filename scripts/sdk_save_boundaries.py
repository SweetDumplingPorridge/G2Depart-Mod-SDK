#!/usr/bin/env python3
import argparse
import hashlib
import json
import re


import r71_ammo_shoot_bytecode as D
PROFILES = ['load_D_slot_loco', 'save_D_slot_loco_start', 'save_D_slot_loco_end', 'Load_S_Slot_Loco', 'save_S_slot_loco_start', 'save_s_slot_loco_end', 'Load_S_Slot_Loco_backup', 'Load_S_Slot_Loco_ACHI', 'save_S_slot_loco_start_ACHI', 'save_s_slot_loco_end_ACHI', 'save_S_slot_loco_end_async', 'load_S_slot_loco_async', 'create_save_slot', 'save_event', 'load_event']
API_RE = re.compile('(?<![A-Za-z0-9_])(AsyncSaveGameToSlot|AsyncLoadGameFromSlot|SaveGameToSlot|LoadGameFromSlot|DoesSaveGameExist|CreateSaveGameObject|DeleteGameInSlot)(?![A-Za-z0-9_])')
def op_rows(nodes):
    out = []
    for node in nodes:
        text = node['text']
        match = API_RE.search(text)
        if match or 'Concat_StrStr' in text:
            out.append({'address': node['address'], 'kind': node['kind'], 'text': text, 'api': match.group(1) if match else 'Concat_StrStr'})
    return out
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if args.input.lower().endswith(('.sav', '.save', '.savgame')):
        raise SystemExit('refusing save-game input')
    data = open(args.input, 'rb').read()
    if data[:4] == b'GVAS':
        raise SystemExit('refusing GVAS input')
    asset = json.loads(data.decode('utf-8-sig'))
    sha = hashlib.sha256(data).hexdigest()
    exports = {}
    for entry in asset['Exports']:
        exports[entry['ObjectName']] = entry
    rows = []
    for function in PROFILES:
        record = {'function': function, 'source_sha256': sha, 'present': function in exports, 'exact': False, 'exactness': 'approximate', 'boundaries': ['UNKNOWN'], 'error': None}
        if function not in exports or not exports[function].get('ScriptBytecode'):
            record['error'] = 'not found in asset.Exports'
            rows.append(record)
            continue
        try:
            result = D.decode(asset, exports[function])
            record['exact'] = True
            record['exactness'] = 'exact'
        except Exception as exact_error:
            try:
                result = D.decode(asset, exports[function], measured=False)
                record['error'] = 'exact failed: ' + str(exact_error)
            except Exception as measured_error:
                record['error'] = 'exact failed: ' + str(exact_error) + '; measured failed: ' + str(measured_error)
                rows.append(record)
                continue
        operations = op_rows(result['nodes'])
        if operations:
            record['boundaries'] = operations
        rows.append(record)
    report = {'taskId': 'SDK-M3-SAVE-BOUNDARIES', 'source_sha256': sha, 'functions': rows}
    with open(args.output, 'x', encoding='utf-8') as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write(chr(10))
if __name__ == '__main__':
    main()
