'''Contract tests for manager.g2mod_manager.container.inspect_container.'''
from __future__ import annotations

import hashlib
import json
import zipfile

import pytest

from manager.g2mod_manager.container import ContainerLimits, inspect_container

PAYLOAD = b'G2PAK\x00' + b'\x00' * 64
FILES = {'payload/sample.pak': PAYLOAD}
TARGET = {'gameId': 'g2depart', 'gameVersion': '>=1.0.52 <1.0.53', 'engineVersion': '4.27', 'pakVersion': 'V11'}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _manifest(files, payloads=None, **extra):
    doc = {
        'formatVersion': 1,
        'id': 'author.sample',
        'name': 'Sample',
        'version': '1.0.0',
        'target': TARGET,
        'payloads': payloads if payloads is not None else [{'type': 'pak', 'path': 'payload/sample.pak'}],
        'files': [{'path': p, 'size': len(d), 'sha256': _sha(d)} for p, d in files.items()],
    }
    doc.update(extra)
    return doc


def _zip(path, files, manifest=None, compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, 'w', compression) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        body = manifest if isinstance(manifest, bytes) else json.dumps(manifest).encode()
        zf.writestr('g2mod.json', body)
    return path


def _build(tmp_path, *, files=None, payloads=None, manifest=None, compression=zipfile.ZIP_DEFLATED, name='sample.g2mod', **extra):
    files = dict(FILES if files is None else files)
    if manifest is None:
        manifest = _manifest(files, payloads, **extra)
    return _zip(tmp_path / name, files, manifest, compression)


def test_roundtrip_descriptor_payloads_digests_and_immutability(tmp_path):
    path = _build(tmp_path)
    before = path.read_bytes()
    descriptor, payloads, digests = inspect_container(path)
    assert descriptor.mod_id == 'author.sample'
    assert descriptor.artifact_sha256 == _sha(before)
    assert payloads == ('payload/sample.pak',)
    assert digests['payload/sample.pak'] == _sha(PAYLOAD)
    assert path.read_bytes() == before
    with pytest.raises(TypeError):
        digests['payload/sample.pak'] = '0' * 64
    with pytest.raises(AttributeError):
        descriptor.mod_id = 'author.other'


def test_rejects_modified_payload_bytes(tmp_path):
    path = _build(tmp_path, compression=zipfile.ZIP_STORED)
    data = bytearray(path.read_bytes())
    offset = data.find(PAYLOAD)
    assert offset > 0
    data[offset] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(ValueError):
        inspect_container(path)


def test_rejects_unlisted_member(tmp_path):
    members = dict(FILES)
    members['payload/extra.pak'] = b'extra'
    path = _zip(tmp_path / 'extra.g2mod', members, _manifest(FILES))
    with pytest.raises(ValueError):
        inspect_container(path)


@pytest.mark.parametrize('actual', ['./payload/sample.pak', 'payload//sample.pak'])
def test_rejects_path_prefixes(tmp_path, actual):
    files = {actual: PAYLOAD}
    payloads = [{'type': 'pak', 'path': actual}]
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, payloads=payloads, name='prefix.g2mod'))


def test_rejects_case_variant_duplicates(tmp_path):
    members = {'payload/sample.pak': PAYLOAD, 'payload/Sample.Pak': PAYLOAD}
    with pytest.raises(ValueError):
        inspect_container(_zip(tmp_path / 'case.g2mod', members, _manifest(FILES)))


def test_rejects_mixed_case_directory_prefixes(tmp_path):
    files = {'payload/sample.pak': PAYLOAD, 'docs/a.txt': b'a', 'Docs/b.txt': b'b'}
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, name='mixedcase.g2mod'))


def test_rejects_missing_payload(tmp_path):
    payloads = [{'type': 'pak', 'path': 'payload/missing.pak'}]
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, payloads=payloads, name='missing.g2mod'))


@pytest.mark.parametrize('path', ['../evil.pak', '/abs/evil.pak'])
def test_rejects_traversal(tmp_path, path):
    files = {path: b'x'}
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, name='traversal.g2mod'))


@pytest.mark.parametrize('path', ['payload/CON.pak', 'payload/PRN.pak', 'NUL'])
def test_rejects_windows_device_names(tmp_path, path):
    files = {path: b'x'}
    payloads = [{'type': 'pak', 'path': path}]
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, payloads=payloads, name='device.g2mod'))


@pytest.mark.parametrize('name', ['scripts/main.lua', 'scripts/tool.py'])
def test_rejects_script_suffixes(tmp_path, name):
    files = {'payload/sample.pak': PAYLOAD, name: b'fixture'}
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, name='script.g2mod'))


def test_rejects_unknown_metadata(tmp_path):
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, name='unknown.g2mod', unexpected=True))


def test_rejects_duplicate_json_keys(tmp_path):
    body = json.dumps(_manifest(FILES))
    raw = (body[:-1] + ',' + json.dumps({'id': 'author.other'})[1:-1] + '}').encode()
    with pytest.raises(ValueError):
        inspect_container(_zip(tmp_path / 'duplicate.g2mod', FILES, raw))


@pytest.mark.parametrize('size', [len(PAYLOAD) + 1, -1])
def test_rejects_bad_file_sizes(tmp_path, size):
    manifest = _manifest(FILES)
    manifest['files'][0]['size'] = size
    with pytest.raises(ValueError):
        inspect_container(_zip(tmp_path / 'size.g2mod', FILES, manifest))


def test_rejects_symlink_member(tmp_path):
    path = tmp_path / 'symlink.g2mod'
    info = zipfile.ZipInfo('payload/sample.pak')
    info.external_attr = 0o120777 << 16
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('g2mod.json', json.dumps(_manifest(FILES)))
        zf.writestr(info, b'fixture-target')
    with pytest.raises(ValueError):
        inspect_container(path)


def test_rejects_excessive_deflate_ratio(tmp_path):
    files = {'payload/sample.pak': b'\x00' * (1 << 20)}
    limits = ContainerLimits(max_ratio=2.0)
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, name='ratio.g2mod'), limits=limits)


def test_rejects_excessive_path_depth(tmp_path):
    deep = 'payload/' + 'd/' * 20 + 'file.pak'
    files = {deep: PAYLOAD}
    payloads = [{'type': 'pak', 'path': deep}]
    limits = ContainerLimits(max_path_depth=8)
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, files=files, payloads=payloads, name='deep.g2mod'), limits=limits)


@pytest.mark.parametrize('limits', [
    ContainerLimits(max_members=1),
    ContainerLimits(max_member_bytes=1),
    ContainerLimits(max_manifest_bytes=8),
    ContainerLimits(max_total_compressed=1),
    ContainerLimits(max_total_uncompressed=1),
])
def test_rejects_total_caps(tmp_path, limits):
    with pytest.raises(ValueError):
        inspect_container(_build(tmp_path, name='caps.g2mod'), limits=limits)


@pytest.mark.parametrize('kwargs', [
    {'max_members': True},
    {'max_ratio': float('nan')},
    {'max_path_depth': False},
    {'max_member_bytes': -1},
])
def test_rejects_invalid_limit_values(kwargs):
    with pytest.raises(ValueError):
        ContainerLimits(**kwargs)
