#!/usr/bin/env python3
'''Fuse owned G2Mod packages into a verified evidence artifact.

Snapshots each limited local .g2mod package into an exclusive fresh output
tree using generated basenames, inspects only those snapshots, extracts the
single declared authored Pak per owner into a generated private filename
while streaming and verifying its SHA256, runs the stock-equipment candidate
builder on the same snapshots, checks its archive digest map and central Pak,
then fuses the verified Paks. No deployment, runtime launch, network access,
cleanup, or public CLI changes.
'''
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
for _entry in (_HERE, os.path.dirname(_HERE)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import r7_merged_cooked_common as C
import sdk_build_stock_equipment_candidate as candidate_builder
from manager.g2mod_manager.container import ContainerLimits, inspect_container
from manager.g2mod_manager.pak import Repak
from manager.g2mod_manager.sdk_fusion import fuse_verified_paks
from sdk.author_doctor import REPAK_SHA

CHUNK = 1 << 20
TASK = 'SDK-M1-G2MOD-FUSION-ENTRY'


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(CHUNK), b''):
            digest.update(block)
    return digest.hexdigest()


def _snapshot(packages, directory, budget):
    rows = []
    for index, raw in enumerate(packages):
        source = Path(raw)
        if source.suffix.lower() != '.g2mod' or not source.is_file():
            raise ValueError(f'not a local .g2mod package: {raw}')
        candidate_builder._no_links(source.absolute())
        target = directory / f'package-{index:03d}.g2mod'
        digest = hashlib.sha256()
        total = 0
        with source.open('rb') as src, target.open('xb') as dst:
            for block in iter(lambda: src.read(CHUNK), b''):
                total += len(block)
                if total > budget:
                    raise ValueError(f'package exceeds compressed limit: {raw}')
                digest.update(block)
                dst.write(block)
        rows.append({'source': str(source.resolve()), 'snapshot': target, 'sha256': digest.hexdigest()})
    return rows


def _owners(rows, limits, directory):
    owners = {}
    for index, row in enumerate(rows):
        inspection = inspect_container(row['snapshot'], limits=limits)
        mod_id = str(inspection.descriptor.mod_id)
        artifact = str(inspection.descriptor.artifact_sha256)
        if artifact != row['sha256']:
            raise ValueError(f'snapshot inspection drift: {mod_id}')
        if mod_id in owners:
            raise ValueError(f'duplicate owner id: {mod_id}')
        declared = tuple(inspection.payloads)
        if len(declared) != 1:
            raise ValueError(f'owner {mod_id} must declare exactly one authored Pak')
        member = str(declared[0])
        expected = str(inspection.digests[member])
        target = directory / f'payload-{index:03d}.pak'
        digest = hashlib.sha256()
        total = 0
        with zipfile.ZipFile(row['snapshot']) as bundle:
            info = bundle.getinfo(member)
            with bundle.open(info) as src, target.open('xb') as dst:
                for block in iter(lambda: src.read(CHUNK), b''):
                    total += len(block)
                    if total > limits.max_member_bytes:
                        raise ValueError(f'declared member too large: {member}')
                    digest.update(block)
                    dst.write(block)
        payload = digest.hexdigest()
        if payload != expected:
            raise ValueError(f'payload digest mismatch: {member}')
        row['mod_id'] = mod_id
        owners[mod_id] = {'mod_id': mod_id, 'member': member, 'pak': target, 'sha256': payload}
    return owners


def _read_json(root, relative):
    root = Path(root).resolve()
    target = (root / relative).resolve()
    if os.path.commonpath([str(root), str(target)]) != str(root) or not target.is_file():
        raise ValueError(f'receipt escapes build root: {relative}')
    return json.loads(target.read_text(encoding='utf-8'))


def _run_candidate(args, rows, build_root):
    argv = ['--stock-pak', args.stock_pak, '--limits', args.limits, '--output', str(build_root)]
    if args.previous_lock:
        argv.extend(['--previous-lock', args.previous_lock])
    argv.extend(str(row['snapshot']) for row in rows)
    if candidate_builder.main(argv) != 0:
        raise SystemExit('candidate builder failed')


def _verify_candidate(build_root, rows):
    receipt = _read_json(build_root, 'receipt.json')
    expected = sorted((row['mod_id'], row['sha256']) for row in rows)
    recorded = sorted((str(item['mod_id']), str(item['artifact_sha256'])) for item in receipt['compiler']['inspections'])
    if recorded != expected:
        raise ValueError('candidate archive digest map differs from snapshots')
    central = build_root / 'candidate' / 'cooked_batch.pak'
    if _sha256(central) != str(receipt['candidate_build']['pak']['sha256']):
        raise ValueError('candidate central Pak digest mismatch')
    members = _read_json(build_root, 'candidate/receipt.json')
    expected_central = {str(item['path']): str(item['sha256']) for item in members['members']}
    registry = receipt['compiler']['registry']
    return central, expected_central, registry['contentLock'], registry['fingerprint']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', nargs='+', help='physical .g2mod packages')
    parser.add_argument('--output', required=True)
    parser.add_argument('--stock-pak', required=True)
    parser.add_argument('--limits', required=True)
    parser.add_argument('--previous-lock')
    args = parser.parse_args(argv)

    if C.sha256_file(C.REPAK) != REPAK_SHA:
        parser.error('repak binary does not match the pinned digest')
    output = candidate_builder._fresh_output(args.output)
    limits = ContainerLimits()
    snapshots = output / 'snapshots'
    snapshots.mkdir()
    private = output / 'private'
    private.mkdir()
    rows = _snapshot(args.packages, snapshots, limits.max_total_compressed)
    owners = _owners(rows, limits, private)

    build_root = output / 'candidate_build'
    _run_candidate(args, rows, build_root)
    central, expected_central, content_lock, fingerprint = _verify_candidate(build_root, rows)

    repak = Repak(C.REPAK)
    stock_members = repak.list(Path(args.stock_pak))
    fused = fuse_verified_paks(
        repak,
        central,
        expected_central,
        {mod_id: entry['pak'] for mod_id, entry in owners.items()},
        stock_members,
        output / 'fused',
    )

    receipt = {
        'task': TASK,
        'deployable': False,
        'runtime': 'PENDING',
        'contentLock': content_lock,
        'registryFingerprint': fingerprint,
        'archives': [{'mod_id': r['mod_id'], 'source': r['source'], 'snapshot': str(r['snapshot']),
                      'sha256': r['sha256']} for r in rows],
        'payloads': [{'mod_id': e['mod_id'], 'member': e['member'], 'pak': str(e['pak']), 'sha256': e['sha256']} for e in owners.values()],
        'fused': fused,
    }
    with (output / 'receipt.json').open('x', encoding='utf-8') as handle:
        json.dump(receipt, handle, indent=2, sort_keys=True)
    print(f'Fusion receipt: {output / "receipt.json"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
