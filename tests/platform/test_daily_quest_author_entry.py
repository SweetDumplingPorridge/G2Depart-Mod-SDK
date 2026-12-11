"""Public entry points must dispatch declaration packages without author code."""
import json
import subprocess

from sdk import author_cli


def test_declaration_package_is_a_public_command(monkeypatch, capfd):
    import sdk.daily_quest_package as packager
    calls = []
    monkeypatch.setattr(packager, 'package_declaration_mod',
                        lambda path, output, **kw: calls.append((path, output)) or {'package': output})
    assert author_cli.main(['package', 'author', '--declarations-only', '--output', 'mod.g2mod']) == 0
    assert calls == [('author', 'mod.g2mod')]
    assert json.loads(capfd.readouterr().out)['ok'] is True


def test_daily_build_is_a_public_command(monkeypatch, capfd):
    from sdk import daily_quest_build
    calls = []
    monkeypatch.setattr(daily_quest_build, 'build_daily_quest_candidate',
                        lambda packages, **kw: calls.append((packages, kw)) or {'status': 'COOKED', 'game': 'PENDING'})
    result = author_cli.main(['build', '--stock-pak', 'base.pak', '--repak', 'repak.exe',
                             '--uassetgui', 'gui.exe', '--output', 'out', 'alpha.g2mod', 'beta.g2mod'])
    assert result == 0
    assert calls[0][0] == ['alpha.g2mod', 'beta.g2mod']
    message = json.loads(capfd.readouterr().out)
    assert message['status'] == 'COOKED' and message['game'] == 'PENDING'


def test_build_failure_has_machine_error_and_nonzero(monkeypatch, capfd):
    from sdk import daily_quest_build
    def refused(*args, **kwargs):
        raise ValueError('unsupported objective')
    monkeypatch.setattr(daily_quest_build, 'build_daily_quest_candidate', refused)
    assert author_cli.main(['build', '--stock-pak', 'base.pak', '--repak', 'repak.exe',
                            '--uassetgui', 'gui.exe', '--output', 'out', 'a.g2mod']) == 2
    message = json.loads(capfd.readouterr().out)
    assert message['error']['code'] == 'build_error'
    assert message['ok'] is False


def test_external_tool_timeout_is_a_structured_failure(monkeypatch, capfd):
    from sdk import daily_quest_build
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(['UAssetGUI', 'tojson'], 900)
    monkeypatch.setattr(daily_quest_build, 'build_daily_quest_candidate', timeout)
    assert author_cli.main(['build', '--stock-pak', 'base.pak', '--repak', 'repak.exe',
                            '--uassetgui', 'gui.exe', '--output', 'out', 'a.g2mod']) == 2
    assert json.loads(capfd.readouterr().out)['error']['code'] == 'build_error'
