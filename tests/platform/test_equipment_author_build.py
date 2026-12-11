import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sdk.author_cli import build_parser, main
from sdk.platform_sdk import DependencyResolutionError


def test_public_equipment_parser_has_pinned_input_options():
    args = build_parser().parse_args([
        'build-equipment', 'alpha.g2mod', 'beta.g2mod', '--stock-pak', 'stock.pak',
        '--repak', 'repak.exe', '--uassetgui', 'UAssetGUI.exe', '--output', 'out',
        '--previous-lock', 'content-lock.json',
    ])
    assert args.packages == ['alpha.g2mod', 'beta.g2mod']
    assert args.previous_lock == 'content-lock.json'


@pytest.mark.parametrize('payload,kind,match', [
    ('payload/custom.pak', 'weapon', 'declaration packages'),
    ('payload/declarations.json', 'talent', 'weapon and attachment'),
    ('payload/declarations.json', 'attachment', 'at least one weapon'),
])
def test_equipment_preflight_refuses_other_kinds_and_owned_payloads(monkeypatch, payload, kind, match):
    from sdk import equipment_build

    def inspect(_):
        return [], [SimpleNamespace(payloads=(payload,), descriptor=SimpleNamespace(mod_id='example.alpha'))]

    monkeypatch.setattr(equipment_build, 'load_package_descriptors', inspect)
    monkeypatch.setattr(equipment_build, 'compile_registry', lambda *_args, **_kw: {
        'contents': {'example.alpha:item/sample': {'kind': kind, 'detail': {}}},
        'resolution': {'resolvedOrder': ['example.alpha']},
    })
    with pytest.raises(ValueError, match=match):
        equipment_build._preflight(['one.g2mod'], None)


def test_equipment_cli_preserves_dependency_diagnostics(monkeypatch, capfd):
    from sdk import equipment_build

    details = {'problems': [{
        'code': 'VERSION_UNSATISFIED', 'modId': 'example.beta', 'dependencyId': 'example.alpha',
        'constraint': '>=0.1.0', 'actualVersion': '0.0.9',
    }]}

    def deny(*_args, **_kwargs):
        raise DependencyResolutionError('dependency resolution failed', details=details)

    monkeypatch.setattr(equipment_build, 'build_equipment_candidate', deny)
    assert main(['build-equipment', 'beta.g2mod', '--stock-pak', 'stock.pak', '--repak', 'repak',
                 '--uassetgui', 'gui', '--output', 'out']) == 2
    assert json.loads(capfd.readouterr().out)['error']['details'] == details


def test_runtime_cli_calls_fusion_and_reports_delivery(monkeypatch, capfd):
    from sdk import equipment_runtime_build

    def fuse(packages, **options):
        assert packages == ['third-party.g2mod', 'host-pack.g2mod']
        assert options == {'stock_pak': 'stock.pak', 'host_receipt': 'host.json',
                           'repak_path': 'repak', 'uassetgui_path': 'gui',
                           'output': 'out', 'previous_lock': 'existing.lock.json'}
        return {'pak': {'path': 'out/fusion.pak', 'sha256': 'a' * 64},
                'members': [{'path': 'one.uasset'}], 'deployable': True, 'game': 'PENDING'}

    monkeypatch.setattr(equipment_runtime_build, 'build_equipment_runtime_candidate', fuse)
    assert main(['build-equipment-runtime', 'third-party.g2mod', 'host-pack.g2mod',
                 '--stock-pak', 'stock.pak', '--host-receipt', 'host.json', '--repak', 'repak',
                 '--uassetgui', 'gui', '--output', 'out', '--previous-lock', 'existing.lock.json']) == 0
    result = json.loads(capfd.readouterr().out)
    assert result['pak'] == 'out/fusion.pak'
    assert result['sha256'] == 'a' * 64
    assert result['deployable'] is True
    assert result['memberCount'] == 1
    assert Path(result['receipt']) == Path('out/receipt.json').absolute()
    assert Path(result['contentLock']) == Path('out/content-lock.json').absolute()
    assert result['game'] == 'PENDING'
