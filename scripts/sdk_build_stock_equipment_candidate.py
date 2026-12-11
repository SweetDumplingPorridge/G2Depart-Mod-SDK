'''Internal engineering CLI: build a stock-equipment candidate from the pinned 1.0.52 stock Pak.
Only the stock Pak supplies raw originals; package arguments are real .g2mod archives.
'''
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path, PurePosixPath

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sdk_compile_equipment_packages import compile_equipment_packages
from sdk_compile_equipment_batch import ACTOR_NAMES, compile_equipment_batch
from sdk_compile_weapon_batch import PICKER_PATHS, LOADOUT_PATHS
from sdk_emit_cooked_batch import emit_cooked_batch
from sdk.weapon_extension_sdk import ASSET_INDEX, OriginalAssets
from sdk.author_doctor import PAK_SHA
import r7_merged_cooked_common as C

ASSET_KEYS = ('gun_enum', 'gun_data', 'gun_select', 'actor_scale',
              'hand_location', 'attach_data', 'attach_select')
DERIVED = ('SerialSize', 'SerialOffset')

def _fail(message): raise SystemExit('sdk_build_stock_equipment_candidate: ' + message)
def _member(member):
    path = PurePosixPath(str(member))
    if path.is_absolute() or '..' in path.parts: _fail('unsafe cooked member: ' + str(member))
    return str(path)
def _asset_member(key): return _member(ASSET_INDEX[key].path)
def _uexp(member): return str(PurePosixPath(member).with_suffix('.uexp'))
def _no_links(path):
    for item in (path, *path.parents):
        try: info = os.lstat(item)
        except FileNotFoundError: continue
        flags = getattr(info, 'st_file_attributes', 0)
        if stat.S_ISLNK(info.st_mode) or flags & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            _fail('linked or reparse path: ' + str(item))
def _fresh_output(raw):
    output = Path(raw).expanduser()
    if not output.is_absolute() or '..' in output.parts:
        _fail('--output must be absolute and free of traversal')
    if not output.parent.is_dir(): _fail('--output parent must exist')
    _no_links(output.parent)
    if output.exists() or output.is_symlink(): _fail('--output must be fresh')
    output.mkdir(mode=0o700)
    return output.resolve()
def _load(path, label):
    target = Path(path)
    if target.is_symlink() or not target.is_file(): _fail(label + ' is missing or unsafe')
    value = json.loads(target.read_text('utf-8'))
    if not isinstance(value, dict): _fail(label + ' must be a JSON object')
    return value
def _members():
    members = [_asset_member(key) for key in ASSET_KEYS]
    members += [_member(member) for member in list(PICKER_PATHS) + list(LOADOUT_PATHS) + list(ACTOR_NAMES)]
    members = list(dict.fromkeys(members))
    if len(members) != 13: _fail('expected exactly 13 pinned stock members')
    if any(not member.endswith('.uasset') for member in members): _fail('members must be .uasset')
    return tuple(members)
def _write(root, member, data):
    path = root / member
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as handle:
        handle.write(data)
    return path
def verify_asset(member, expected, actual):
    def exports(document):
        return [{k: v for k, v in e.items() if k not in DERIVED} for e in document.get('Exports', ())]
    if (expected.get('Imports') != actual.get('Imports')
            or expected.get('NameMap') != actual.get('NameMap')
            or exports(expected) != exports(actual)):
        raise ValueError('semantic verification failed: ' + member)
def _inspection(item):
    descriptor = item.descriptor
    record = {'mod_id': descriptor.mod_id, 'artifact_sha256': descriptor.artifact_sha256}
    if not record['mod_id'] or not record['artifact_sha256']: _fail('inspection descriptor is incomplete')
    return record

def build_candidate(stock, output, limits, *, packages=(), previous=None, verified_inputs=None):
    """Compile verified descriptors or legacy package paths against a pinned stock Pak."""
    members = _members()
    source, jsons, tables = output / 'stock-input', output / 'json', output / 'original-tables'
    tables.mkdir()
    jsons.mkdir()
    parsed, sources = {}, []
    for member in members:
        header = _write(source, member, C.repak('get', stock, member, binary=True))
        side = _write(source, _uexp(member), C.repak('get', stock, _uexp(member), binary=True))
        key = next((name for name in ASSET_KEYS if _asset_member(name) == member), None)
        json_path = tables / ASSET_INDEX[key].file if key else jsons / (member.replace('/', '__') + '.json')
        parsed[member] = C.gui_to_json(header, json_path)
        sources.append({'member': member,
                        'uasset': {'path': str(header), 'bytes': header.stat().st_size, 'sha256': C.sha256_file(header)},
                        'uexp': {'path': str(side), 'bytes': side.stat().st_size, 'sha256': C.sha256_file(side)},
                        'json': {'path': str(json_path), 'sha256': C.sha256_file(json_path)}})
    pickers = {_member(m): parsed[_member(m)] for m in PICKER_PATHS}
    loadouts = {_member(m): parsed[_member(m)] for m in LOADOUT_PATHS}
    actors = {_member(m): parsed[_member(m)] for m in ACTOR_NAMES}
    provider = OriginalAssets(tables)
    if verified_inputs is None:
        result, inspections = compile_equipment_packages(
            list(packages), limits, provider, pickers, loadouts, actors, previous=previous)
    else:
        descriptors, inspections, expected_registry = verified_inputs
        result = compile_equipment_batch(
            descriptors, limits, provider, pickers, loadouts, actors, previous=previous)
        if result['registry'] != expected_registry:
            raise ValueError('equipment registry differs from package preflight')
    required = ('registry', 'assets', 'bindings', 'attachmentBindings', 'pendingRuntimeRoutes', 'metadata')
    if any(key not in result for key in required): _fail('compiler result is missing required keys')
    allowed = set(members)
    if not result['attachmentBindings']:
        allowed.discard(_asset_member('attach_data'))
        allowed.discard(_asset_member('attach_select'))
    allowlist = tuple(member for member in members if member in allowed)
    if not allowlist: _fail('allowlist must not be empty')
    unexpected = set(result['assets']) - set(allowlist)
    if unexpected: _fail('compiler produced unexpected assets: ' + ', '.join(sorted(unexpected)))
    candidate = output / 'candidate'
    emitted = emit_cooked_batch(result['assets'], allowlist, candidate, verify_asset=verify_asset)
    build_files = sorted(str(path.relative_to(candidate)).replace(chr(92), '/')
                         for path in candidate.rglob('*') if path.is_file() and not path.is_symlink())
    if not build_files: _fail('candidate build is empty')
    receipt_path = output / 'receipt.json'
    receipt = {
        'task': 'SDK-M1-STOCK-EQUIPMENT-CANDIDATE', 'scope': 'DATA ONLY',
        'deployable': False, 'game': 'PENDING', 'activation': False, 'payload_merge': 'EXCLUDED',
        'stock_pak': {'path': str(stock), 'sha256': PAK_SHA, 'pinned_sha256': PAK_SHA, 'verified': True},
        'layout': {'stock_input': str(source), 'candidate_build': str(candidate), 'receipt': str(receipt_path)},
        'allowlist': list(allowlist), 'sources': sources,
        'compiler': {'registry': result['registry'], 'bindings': result['bindings'],
                     'attachmentBindings': result['attachmentBindings'],
                     'pendingRuntimeRoutes': result['pendingRuntimeRoutes'], 'metadata': result['metadata'],
                     'inspections': [_inspection(item) for item in inspections]},
        'candidate_build': {'destination': str(candidate), 'files': build_files, 'pak': emitted['pak']},
        'counts': {'source_members': len(members), 'allowlist': len(allowlist), 'build_files': len(build_files)},
    }
    C.dump_json_compact(receipt, receipt_path)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock-pak', required=True)
    parser.add_argument('--limits', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--previous-lock')
    parser.add_argument('packages', nargs='+', help='real .g2mod archive paths')
    args = parser.parse_args(argv)
    stock = Path(args.stock_pak).expanduser()
    if stock.is_symlink() or not stock.is_file(): _fail('--stock-pak is missing or unsafe')
    _no_links(stock)
    stock = stock.resolve()
    if C.sha256_file(stock) != PAK_SHA:
        _fail('stock Pak SHA does not match PAK_SHA')
    limits = _load(args.limits, '--limits')
    previous = _load(args.previous_lock, '--previous-lock') if args.previous_lock else None
    output = _fresh_output(args.output)
    result = build_candidate(stock, output, limits, packages=args.packages, previous=previous)
    receipt_path = result['layout']['receipt']
    print(json.dumps({'receipt': str(receipt_path), 'status': 'COOKED', 'deployable': False}))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
