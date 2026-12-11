#!/usr/bin/env python3
'''python -m scripts.sdk_daily_quest_contract --input DIR --output report.json'''
import argparse
import hashlib
import json
from pathlib import Path

from sdk.weapon_id_allocator import key

STEMS = (
    'Table_quest_day_random_info',
    'Table_quest_day_type2_enemy_list',
    'STR_Quest_day_time_lock',
    'STR_quest_day_random_cache',
    'STR_quest_day_get_check',
    'Enum_QS_quest_day_type',
    'QS_day_quest_actor_main',
    'QS_day_quest_actor_main_T1_1',
    'UI_quest_day_main',
)
MAIN = ('QS_day_quest_actor_main', 'UI_quest_day_main')

def calls(sb):
    out, stack = [], [sb]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            v = n.get('VirtualFunctionName')
            if isinstance(v, str):
                out.append(v)
            stack.extend(x for x in n.values() if isinstance(x, (dict, list)))
        elif isinstance(n, list):
            stack.extend(n)
    return sorted(set(out))

def view(e, main):
    v = {'ObjectName': e.get('ObjectName')}
    sb = e.get('ScriptBytecode')
    if isinstance(sb, list) and sb:
        v['ScriptBytecodeNodes'] = len(sb)
        if main:
            v['VirtualFunctionNames'] = calls(sb)
    return v

def table(e):
    data = (e.get('Table') or {}).get('Data')
    if not isinstance(data, list):
        return None
    return [
        {
            'Name': row['Name'],
            'Value': [
                {'Name': key(prop['Name']), 'Value': prop.get('EnumValue', prop.get('Value'))}
                for prop in row['Value']
            ],
        }
        for row in data
    ]

def enum(e):
    ns = (e.get('Enum') or {}).get('Names')
    return [{'Item1': n.get('Item1'), 'Item2': n.get('Item2')} for n in ns if isinstance(n, dict)] if isinstance(ns, list) else None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    a = ap.parse_args()
    out = {'TaskId': 'SDK-M2-DAILY-QUEST-CONTRACT', 'Assets': {}, 'Unknown': ['refresh/reward/save dynamic linkage: UNKNOWN (static contract extraction only)']}
    for stem in STEMS:
        p = a.input / (stem + '.json')
        raw = p.read_bytes()
        asset = json.loads(raw.decode('utf-8-sig'))
        ex = [e for e in asset.get('Exports') or [] if isinstance(e, dict)]
        rec = {'File': p.name, 'Sha256': hashlib.sha256(raw).hexdigest(), 'Exports': [view(e, stem in MAIN) for e in ex]}
        ts = [t for t in (table(e) for e in ex) if t is not None]
        es = [x for x in (enum(e) for e in ex) if x is not None]
        if ts:
            rec['TableData'] = ts[0]
        if es:
            rec['EnumNames'] = es[0]
        out['Assets'][stem] = rec
    with a.output.open('x', encoding='utf-8') as f:
        json.dump(out, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write('\n')

if __name__ == '__main__':
    main()
