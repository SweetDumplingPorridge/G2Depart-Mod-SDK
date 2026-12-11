"""Decode current effective role consumers, keyed by both package file hashes."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from scripts import r7_merged_cooked_common as C
from scripts.r7_heavy_dualammo_common import PAK
from scripts.sdk_character_registration_inventory import inventory

BASE = ROOT / 'build/Verification/SDK-Engineering'
OUT = BASE / 'character-closure-v5'


def main():
    scan = json.loads((OUT / 'base-scan/header-scan.json').read_bytes())
    overlay = BASE / 'character-blink-v4/fusion'
    receipt = json.loads((overlay / 'receipt.json').read_bytes())
    members = {r['path']: r['sha256'] for r in receipt['members']}
    base_members = set(C.repak('list', PAK).splitlines())
    sidecars = [str(Path(r['path']).with_suffix('.uexp')).replace('\\', '/')
                for r in scan['candidates'] if r['path'] not in members]
    cmd = [str(C.REPAK), 'unpack', str(PAK), '--output', str(OUT / 'base-scan/headers'),
           '--quiet', '--force']
    for name in sidecars:
        if name in base_members:
            cmd += ['--include', '**/' + Path(name).name]
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    records = []
    for row in scan['candidates']:
        name = row['path']
        source = overlay / 'staging' / name if name in members else OUT / 'base-scan/headers' / name
        hashes = {}
        for ext in (source.suffix, '.uexp'):
            path = source.with_suffix(ext)
            if path.exists():
                digest = C.sha256_file(path)
                member = str(Path(name).with_suffix(ext)).replace('\\', '/')
                if name in members:
                    assert members[member] == digest
                hashes[ext] = digest
        key = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        target = OUT / 'json-cache' / (key + '.json')
        record = dict(path=name, source=str(source), hashes=hashes, json=str(target))
        try:
            asset = json.loads(target.read_bytes()) if target.exists() else C.gui_to_json(source, target)
            record['functions'] = [e['ObjectName'] for e in asset['Exports'] if e.get('ScriptBytecode')]
            record['switches'] = inventory(asset)
            record['status'] = 'PASS'
        except Exception as exc:
            record.update(status='UNKNOWN', error=str(exc))
        records.append(record)
        print(json.dumps(dict(path=name, status=record['status'], functions=len(record.get('functions', [])))), flush=True)
        (OUT / 'effective-closure.json').write_text(json.dumps(records, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
