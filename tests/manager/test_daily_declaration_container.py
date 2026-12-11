"""Strict declaration payloads cannot masquerade as cooked assets."""
import hashlib
import json
import zipfile
import pytest
from manager.g2mod_manager.container import ContainerLimits, inspect_container
from sdk.author_cli import DRAFT_TARGET

def pack(path, body=None, *, payload_type='sdk-declarations', member='payload/declarations.json', mixed=False, extension=None, corrupt=False):
    declaration = {'schema': 'g2.sdk-content.v1', 'registrations': [
        {'id': 'mod.alpha:daily-quest/first', 'kind': 'daily-quest', 'detail': {}}]}
    body = json.dumps(declaration).encode() if body is None else body
    files = [{'path': member, 'size': len(body), 'sha256': hashlib.sha256(body).hexdigest()}]
    payloads = [{'type': payload_type, 'path': member}]
    if mixed:
        files.append({'path': 'payload/a.pak', 'size': 1, 'sha256': hashlib.sha256(b'p').hexdigest()})
        payloads.append({'type': 'pak', 'path': 'payload/a.pak'})
    manifest = {'formatVersion': 1, 'id': 'mod.alpha', 'name': 'Daily', 'version': '1.0.0',
                'target': DRAFT_TARGET, 'files': files, 'payloads': payloads,
                'extensions': {'g2sdk': declaration if extension is None else extension}}
    with zipfile.ZipFile(path, 'x') as archive:
        archive.writestr('g2mod.json', json.dumps(manifest))
        archive.writestr(member, b'x' * len(body) if corrupt else body)
        if mixed:
            archive.writestr('payload/a.pak', b'p')

def test_exact_declaration_roundtrip(tmp_path):
    path = tmp_path / 'a.g2mod'
    pack(path)
    assert inspect_container(path).payloads == ('payload/declarations.json',)

@pytest.mark.parametrize('body', [b'{}', b'[]', b'{', b'\xef\xbb\xbf{}',
    b'{"schema":"g2.sdk-content.v1","schema":"g2.sdk-content.v1","registrations":[]}',
    b'{"schema":"g2.sdk-content.v1","registrations":[],"extra":1}',
    b'{"schema":"g2.sdk-content.v1","registrations":NaN}'])
def test_invalid_json_rejected(tmp_path, body):
    path = tmp_path / 'a.g2mod'
    pack(path, body)
    with pytest.raises(ValueError):
        inspect_container(path)

@pytest.mark.parametrize('kwargs', [{'member': 'payload/fake.pak'}, {'mixed': True},
    {'payload_type': 'unknown'}, {'extension': {}}, {'corrupt': True}])
def test_disguised_mixed_or_corrupt_rejected(tmp_path, kwargs):
    path = tmp_path / 'a.g2mod'
    pack(path, **kwargs)
    with pytest.raises(ValueError):
        inspect_container(path)

def test_declaration_read_bounded(tmp_path):
    path = tmp_path / 'a.g2mod'
    pack(path, b' ' * 1200)
    with pytest.raises(ValueError):
        inspect_container(path, limits=ContainerLimits(max_manifest_bytes=1000))

def test_legacy_pak_remains_supported(tmp_path):
    path = tmp_path / 'a.g2mod'
    pack(path, b'old cooked bytes', payload_type='pak', member='payload/a.pak')
    assert inspect_container(path).payloads == ('payload/a.pak',)
