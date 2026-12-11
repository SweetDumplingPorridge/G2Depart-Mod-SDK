"""Read-only package header prefilter across the original game and overlays.

Header markers only nominate packages. They do not establish a VM branch or
the absence of dynamic dispatch. Actual role consumers require JSON analysis.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REPAK = ROOT / 'tools/repak-v0.2.3/repak.exe'
MARKERS = (b'01_character_type_Enum', b'character_type', b'GG_AI_friend_type',
           b'character_current', b'character_type_target', b'character_type_check')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pak', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    listed = subprocess.check_output([str(REPAK), 'list', str(args.pak)]).decode('utf-8').splitlines()
    members = [name for name in listed if name.endswith(('.uasset', '.umap'))]
    headers = out / 'headers'
    if any(not (headers / name).is_file() for name in members):
        # Glob support is implemented by repak's include filter. Extract only
        # headers in one indexed read rather than reopening the Pak per batch.
        cmd = [str(REPAK), 'unpack', str(args.pak), '--output', str(headers),
               '--quiet', '--force', '--include', '**/*.uasset', '--include', '**/*.umap']
        subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    hits, scanned, total_bytes = [], [], 0
    for start in range(0, len(members), 120):
        batch = members[start:start + 120]
        for name in batch:
            path = headers / name
            data = path.read_bytes()
            total_bytes += len(data)
            row = dict(path=name, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
            markers = [m.decode() for m in MARKERS if m in data or m.decode().encode('utf-16le') in data]
            if markers:
                hits.append(dict(row, markers=markers))
            scanned.append(row)
        if start % 1200 == 0:
            print(json.dumps(dict(scanned=len(scanned), total=len(members), candidates=len(hits))), flush=True)
    result = dict(scope='HEADER_PREFILTER_NOT_PROOF_OF_VM_CLOSURE', pak=str(args.pak.resolve()),
                  scanned=len(scanned), bytes=total_bytes, candidates=hits, headers=scanned,
                  unknown=['dynamic dispatch', 'role identity encoded without these names'])
    (out / 'header-scan.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(scanned=len(scanned), candidates=len(hits), bytes=total_bytes)), flush=True)


if __name__ == '__main__':
    main()
