import hashlib
import json

import pytest

from sdk import author_doctor as doctor
from sdk.author_cli import main
from sdk.mixed_build import build_mixed_candidate


def test_1054_requires_the_official_overlay(tmp_path, monkeypatch):
    game = tmp_path / 'game'
    engine = tmp_path / 'engine'

    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    monkeypatch.setattr(doctor, 'PAK_SHA', write(game / doctor.PAK_REL, b'base'))
    write(game / doctor.EXE_REL, b'executable')
    write(engine / doctor.BUILD_REL, b'{"MajorVersion":4,"MinorVersion":27,"PatchVersion":2}')
    write(engine / doctor.EDITOR_REL, b'editor')
    repak, gui = tmp_path / 'repak.exe', tmp_path / 'UAssetGUI.exe'
    monkeypatch.setattr(doctor, 'REPAK_SHA', write(repak, b'repak'))
    monkeypatch.setattr(doctor, 'UASSET_SHA', write(gui, b'gui'))

    def report(**kwargs):
        return doctor.run_doctor(game, engine, repak, gui, env={}, which=lambda _: None, **kwargs)

    assert report()['targetGameVersion'] == '1.0.54'
    assert report()['failed_checks'] == ['game.official_patch_pak']
    assert report(game_version='1.0.52')['ready']

    patch = game / doctor.OFFICIAL_PATCH_REL
    monkeypatch.setattr(doctor, 'OFFICIAL_PATCH_SHA', write(patch, b'official patch'))
    assert report()['ready']
    assert report()['buildCompatibility'] == 'NOT_VERIFIED'
    write(patch, b'wrong patch')
    assert not report()['ready']


def test_legacy_mixed_build_rejects_overlaid_stock_without_output(tmp_path):
    stock = tmp_path / doctor.PAK_REL.name
    stock.with_name(doctor.OFFICIAL_PATCH_REL.name).touch()
    output = tmp_path / 'candidate'
    with pytest.raises(ValueError, match=r'official 1\.0\.54 overlay detected'):
        build_mixed_candidate([], stock_pak=stock, output=output,
                              repak_path=tmp_path / 'repak.exe', uassetgui_path=tmp_path / 'UAssetGUI.exe')
    assert not output.exists()


@pytest.mark.parametrize(('arguments', 'target'), [
    ([], '==1.0.54'),
    (['--game-version', '1.0.52'], '>=1.0.52 <1.0.53'),
])
def test_init_writes_the_requested_baseline(tmp_path, arguments, target):
    project = tmp_path / 'project'
    assert main(['init', str(project), '--id', 'example.target', '--name', 'Example', *arguments]) == 0
    manifest = json.loads((project / 'g2mod.source.json').read_bytes())
    assert manifest['target']['gameVersion'] == target
