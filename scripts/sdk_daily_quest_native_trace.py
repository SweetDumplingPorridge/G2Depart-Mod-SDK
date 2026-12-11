#!/usr/bin/env python3
'''Read-only trace of named daily-quest exports in cooked UE4.27.2 JSON.'''
import argparse
import hashlib
import json
import re
import sys

import r71_ammo_shoot_bytecode as D

PLAYER = ('QS_day_time_lock', 'QS_check_update_day_quest_random_list',
          'QS_day_update_day_quest_random_list', 'QS_day_kill_enemy_quest',
          'QS_load_day_STR_random_cache')
WIDGET = ('UI_update_QS_day_quest_list', 'get_quest_day_bouns_info', 'UI_QS_get_bouns_item_text')
ACTOR = ('QS_quest_current_check',)
MASTER = ('update_day_quest_TRUE_index', 'QS_get_random_day_quest',
          'QS_get_random_day_quest_type', 'QS_UI_accept_day_quest_by_array_index',
          'QS_accept_quest_day_main', 'QS_request_input_class',
          'QS_request_complete', 'get_quest_day_bouns_info')
MARKERS = ('QS_day', 'QS_quest', 'day_random', 'day_bouns')
FAMILIES = {'refresh': ('update', 'refresh', 'recalc', 'list'),
            'cache': ('cache', 'load', 'str'),
            'progress': ('progress', 'kill', 'count', 'check'),
            'reward': ('reward', 'bouns', 'bonus', 'item', 'grant'),
            'persistence': ('save', 'load', 'persist', 'store', 'cache')}
TOKEN = re.compile(r'[A-Za-z_][A-Za-z0-9_]{2,}')
HEX = re.compile(r'^[0-9A-Fa-f]+$')


def load(path):
    with open(path, 'rb') as fh:
        raw = fh.read()
    return json.loads(raw.decode('utf-8-sig')), hashlib.sha256(raw).hexdigest()


def export_name(exp):
    if not isinstance(exp, dict):
        return None
    for key in ('ObjectName', 'Name', 'object_name', 'name'):
        val = exp.get(key)
        if isinstance(val, str):
            return val
        if isinstance(val, dict) and isinstance(val.get('Name'), str):
            return val['Name']
    return None


def rows(asset):
    if isinstance(asset, dict) and isinstance(asset.get('Exports'), list):
        return asset['Exports']
    return []


def find(items, name):
    for row in items:
        if export_name(row) == name:
            return row
    low = name.lower()
    for row in items:
        got = export_name(row)
        if got and got.lower() == low:
            return row
    return None


def refs(text):
    out = []
    for tok in TOKEN.findall(text or ''):
        if HEX.match(tok) or tok in out:
            continue
        out.append(tok)
        if len(out) >= 12:
            break
    return out


def evidence(nodes):
    blob = ' '.join(str(n.get('text', '')) for n in nodes).lower()
    out = {}
    for fam, words in FAMILIES.items():
        hit = sorted(word for word in words if word in blob)
        out[fam] = {'matched_terms': hit,
                    'hit_count': sum(blob.count(word) for word in hit)}
    return out


def decode(asset, export):
    if not export.get('ScriptBytecode'):
        return 'unknown', [], 'export_has_no_bytecode'
    try:
        data = D.decode(asset, export)
        if isinstance(data, dict) and isinstance(data.get('nodes'), list):
            return 'exact', data['nodes'], None
        err = 'decode_returned_no_nodes'
    except Exception as exc:
        err = '%s: %s' % (type(exc).__name__, exc)
    try:
        data = D.decode(asset, export, measured=False)
        if isinstance(data, dict) and isinstance(data.get('nodes'), list):
            return 'approximate', data['nodes'], err
        return 'unknown', [], 'no_nodes; ' + str(err)
    except Exception as exc:
        return 'unknown', [], '%s; fallback %s: %s' % (err, type(exc).__name__, exc)


def trace_one(asset, row, name, role, requested, reason):
    resolution, nodes, error = decode(asset, row)
    view = [{'address': n.get('address'), 'kind': n.get('kind'),
             'text': n.get('text'), 'references': refs(str(n.get('text', ''))),
             'reference_kind': 'symbolic_static'} for n in nodes]
    return {'export': name, 'role': role, 'requested': requested,
            'candidate_reason': reason, 'resolution': resolution,
            'error': error, 'node_count': len(view), 'nodes': view,
            'symbol_family_evidence': evidence(nodes)}


def trace(asset, role, wanted):
    items = rows(asset)
    targets = []
    for name in wanted:
        row = find(items, name)
        if row is None:
            targets.append({'export': name, 'role': role, 'requested': True,
                            'candidate_reason': None, 'resolution': 'unknown',
                            'error': 'export_not_found', 'node_count': 0,
                            'nodes': [], 'symbol_family_evidence': evidence([])})
        else:
            targets.append(trace_one(asset, row, name, role, True, None))
    seen = {name.lower() for name in wanted}
    for row in items:
        name = export_name(row)
        if not name or name.lower() in seen:
            continue
        hits = [marker for marker in MARKERS if marker.casefold() in name.casefold()]
        if not hits:
            continue
        seen.add(name.lower())
        targets.append(trace_one(asset, row, name, role, False,
                                 'name_contains:' + ','.join(hits)))
    return {'export_count': len(items), 'targets': targets}


def main(argv=None):
    ap = argparse.ArgumentParser(description='Read-only daily-quest export trace')
    ap.add_argument('--player', required=True)
    ap.add_argument('--widget', required=True)
    ap.add_argument('--actor')
    ap.add_argument('--master')
    ap.add_argument('--output', required=True)
    args = ap.parse_args(argv)
    try:
        inputs, assets = {}, {}
        for role, targets in (('player', PLAYER), ('widget', WIDGET),
                              ('actor', ACTOR), ('master', MASTER)):
            path = getattr(args, role)
            if path is not None:
                asset, digest = load(path)
                inputs[role] = {'path': path, 'sha256': digest}
                assets[role] = trace(asset, role, targets)
    except (OSError, ValueError) as exc:
        print('input_error: %s' % exc, file=sys.stderr)
        return 2
    report = {'tool': 'sdk_daily_quest_native_trace', 'mode': 'read-only',
              'inputs': inputs,
              'runtime': {'blueprint_calls_invoked': 0,
                          'call_graph': 'not_evaluated',
                          'references': 'symbolic_static'},
              'assets': assets}
    try:
        with open(args.output, 'x', encoding='utf-8') as fh:
            json.dump(report, fh, indent=2, sort_keys=True)
            fh.write(chr(10))
    except OSError as exc:
        print('output_error: %s' % exc, file=sys.stderr)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
