'''Hermetic pytest coverage for sdk.native_setup.

Every external program is mocked: shutil.which returns deterministic fake paths
and command execution goes through a recording runner. No test can launch
Node.js, npm, PowerShell or UnrealBuildTool.
'''

from __future__ import annotations

import codecs
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sdk import native_setup


ENGINE_VERSION = {'MajorVersion': 4, 'MinorVersion': 27, 'PatchVersion': 2}
PROJECT_DOCUMENT = {
    'FileVersion': 3,
    'EngineAssociation': '4.27',
    'Category': '',
    'Description': 'fixture project',
}

NODE = 'C:/tools/node/node.exe'
NPM_CMD = 'C:/tools/node/npm.cmd'
NPM = 'C:/tools/node/npm'
POWERSHELL = 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe'


# --------------------------------------------------------------------------- helpers


def write_text(path: Path, text: str = 'stub content') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def write_json(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding='utf-8')
    return path


def tree(root: Path):
    return {entry.relative_to(root).as_posix() for entry in root.rglob('*')}


class FakeRunner:
    '''Record planned steps instead of spawning processes.'''

    def __init__(self, side_effect=None):
        self.calls = []
        self._side_effect = side_effect

    def __call__(self, argv, cwd):
        recorded = (tuple(str(part) for part in argv), Path(cwd))
        self.calls.append(recorded)
        if self._side_effect is not None:
            self._side_effect(*recorded)


def expected_config(env):
    return {
        'mcpServers': {
            native_setup.SERVER_NAME: {
                'command': 'node',
                'args': [str(env.server_entry)],
                'env': {
                    'MCP_UNREAL_PROJECT_ROOT': str(env.project.parent),
                    'UE_ENGINE_ROOT': str(env.ue_root),
                },
            },
        },
    }


def plan_for(env):
    return native_setup.build_plan(
        env.ue_root,
        env.bridge_root,
        env.project,
        require_windows=False,
    )


def successful_side_effect(plan):
    def side_effect(argv, cwd):
        parts = [str(part) for part in argv]
        if 'run' in parts and 'build' in parts:
            write_text(plan.bridge.server_entry, '// compiled entry point')
        if any(part.endswith('install-mcp-bridge.ps1') for part in parts):
            write_text(plan.plugin_dir / 'Puerts' / 'Puerts.uplugin', '{}')
            write_text(plan.plugin_dir / 'MCPBridge' / 'MCPBridge.uplugin', '{}')

    return side_effect


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(autouse=True)
def fake_which(monkeypatch):
    mapping = {
        'node': NODE,
        'npm.cmd': NPM_CMD,
        'npm': NPM,
        'powershell.exe': POWERSHELL,
    }

    def which(name):
        return mapping.get(name)

    monkeypatch.setattr(native_setup.shutil, 'which', which)
    return mapping


@pytest.fixture
def env(tmp_path):
    ue_root = tmp_path / 'UE_4.27'
    write_json(ue_root / 'Engine' / 'Build' / 'Build.version', ENGINE_VERSION)
    write_text(ue_root / 'Engine' / 'Binaries' / 'Win64' / 'UE4Editor.exe')

    bridge_root = tmp_path / 'bridge'
    write_text(bridge_root / 'Scripts' / 'install-mcp-bridge.ps1')
    write_text(bridge_root / 'Scripts' / 'check-puerts-pin.mjs')
    write_text(bridge_root / 'package.json', '{}')
    write_text(bridge_root / 'package-lock.json', '{}')
    write_text(bridge_root / 'Plugins' / 'Puerts.lock.json', '{}')
    write_text(bridge_root / 'Plugins' / 'Puerts' / 'Puerts.uplugin', '{}')
    write_text(bridge_root / 'Plugins' / 'MCPBridge' / 'MCPBridge.uplugin', '{}')
    (bridge_root / 'mcp-server').mkdir(parents=True)

    project = tmp_path / 'game' / 'SampleGame.uproject'
    write_json(project, PROJECT_DOCUMENT)

    return SimpleNamespace(
        root=tmp_path,
        ue_root=native_setup.absolute_path(ue_root),
        bridge_root=native_setup.absolute_path(bridge_root),
        project=native_setup.absolute_path(project),
        server_entry=native_setup.absolute_path(bridge_root / native_setup.MCP_SERVER_ENTRY),
        config_path=native_setup.absolute_path(project.parent / native_setup.CONFIG_FILENAME),
        plugin_dir=native_setup.absolute_path(project.parent / 'Plugins'),
    )


# --------------------------------------------------------------------------- planning


def test_clean_plan_describes_steps_without_side_effects(env):
    before = tree(env.root)
    plan = plan_for(env)
    after = tree(env.root)

    assert before == after
    assert plan.config_exists is False
    assert plan.warnings == ()
    assert [step.label for step in plan.steps] == [
        'verify pinned Puerts bundle',
        'install bridge dependencies',
        'build the bridge MCP server',
        'install the Unreal plugin',
    ]

    verify, install, build, plugin = plan.steps
    assert verify.argv == (NODE, 'Scripts/check-puerts-pin.mjs', '--strict')
    assert verify.cwd == env.bridge_root
    assert install.argv == (NPM_CMD, 'ci', '--no-audit', '--no-fund')
    assert build.argv == (NPM_CMD, 'run', 'build')
    assert plugin.argv == (
        POWERSHELL,
        '-NoProfile',
        '-File',
        str(plan.bridge.installer),
        '-Project',
        str(env.project),
        '-SkipBuild',
        '-SkipMcpConfig',
        '-SkipPython',
    )
    assert plan.config == expected_config(env)
    assert plan.plugin_dir == env.project.parent / 'Plugins'
    assert plan.config_path == env.project.parent / native_setup.CONFIG_FILENAME
    assert not env.config_path.exists()
    assert not env.plugin_dir.exists()


def test_plan_reuses_existing_node_modules(env):
    (env.bridge_root / 'node_modules').mkdir()

    plan = plan_for(env)

    assert [step.label for step in plan.steps] == [
        'verify pinned Puerts bundle',
        'build the bridge MCP server',
        'install the Unreal plugin',
    ]
    assert plan.warnings == (
        'Reusing existing node_modules. Use a dedicated checkout for clean installs.',
    )


def test_plan_marks_matching_config_current(env):
    write_json(env.config_path, expected_config(env))

    plan = plan_for(env)

    assert plan.config_exists is True
    assert 'already up to date' in native_setup.render_plan(plan)


def test_plan_rejects_conflicting_config(env):
    write_json(env.config_path, {'mcpServers': {'legacy': {'command': 'node'}}})
    original = env.config_path.read_text(encoding='utf-8')

    with pytest.raises(native_setup.SetupError, match='refusing to replace different MCP config'):
        plan_for(env)

    assert env.config_path.read_text(encoding='utf-8') == original


def test_plan_rejects_corrupt_config(env):
    write_text(env.config_path, '{not json')

    with pytest.raises(native_setup.SetupError, match='refusing to replace unreadable MCP config'):
        plan_for(env)


def test_plan_rejects_config_directory(env):
    env.config_path.mkdir()

    with pytest.raises(native_setup.SetupError, match='existing MCP config path is not a file'):
        plan_for(env)


# --------------------------------------------------------------------------- engine validation


@pytest.mark.parametrize(
    ('version', 'shown'),
    [
        ({'MajorVersion': 4, 'MinorVersion': 26, 'PatchVersion': 2}, '4.26.2'),
        ({'MajorVersion': 4, 'MinorVersion': 27}, '4.27.?'),
        ({'MajorVersion': '4', 'MinorVersion': '27', 'PatchVersion': '1'}, '4.27.1'),
        ({'MajorVersion': True, 'MinorVersion': 27, 'PatchVersion': 2}, '?.27.2'),
        ({'MajorVersion': 5, 'MinorVersion': 0, 'PatchVersion': 0}, '5.0.0'),
    ],
)
def test_engine_version_mismatch(env, version, shown):
    write_json(env.ue_root / 'Engine' / 'Build' / 'Build.version', version)

    with pytest.raises(native_setup.SetupError, match='Unreal Engine 4.27.2 is required') as raised:
        plan_for(env)

    assert shown in str(raised.value)


def test_engine_root_must_exist(env):
    with pytest.raises(native_setup.SetupError, match='UE root directory not found'):
        native_setup.build_plan(
            env.root / 'missing-engine',
            env.bridge_root,
            env.project,
            require_windows=False,
        )


def test_engine_build_version_must_exist(env):
    (env.ue_root / 'Engine' / 'Build' / 'Build.version').unlink()

    with pytest.raises(native_setup.SetupError, match='Unreal Engine Build.version not found'):
        plan_for(env)


def test_engine_build_version_must_be_object(env):
    write_text(env.ue_root / 'Engine' / 'Build' / 'Build.version', '[]')

    with pytest.raises(native_setup.SetupError, match='must contain a JSON object'):
        plan_for(env)


def test_engine_editor_binary_must_exist(env):
    (env.ue_root / 'Engine' / 'Binaries' / 'Win64' / 'UE4Editor.exe').unlink()

    with pytest.raises(native_setup.SetupError, match='UE4Editor.exe not found'):
        plan_for(env)


# --------------------------------------------------------------------------- project validation


def test_project_must_use_uproject_suffix(env):
    with pytest.raises(native_setup.SetupError, match='must point to a .uproject file'):
        native_setup.build_plan(
            env.ue_root,
            env.bridge_root,
            env.root / 'game' / 'SampleGame.txt',
            require_windows=False,
        )


def test_project_must_exist(env):
    with pytest.raises(native_setup.SetupError, match='project file not found'):
        native_setup.build_plan(
            env.ue_root,
            env.bridge_root,
            env.root / 'game' / 'Absent.uproject',
            require_windows=False,
        )


@pytest.mark.parametrize(
    ('document', 'found'),
    [
        ({'FileVersion': 3}, 'missing'),
        ({'EngineAssociation': ''}, "''"),
        ({'EngineAssociation': '4.26'}, "'4.26'"),
        ({'EngineAssociation': 4.27}, '4.27'),
    ],
)
def test_project_engine_association_must_match(env, document, found):
    write_json(env.project, document)

    with pytest.raises(native_setup.SetupError, match='must declare EngineAssociation') as raised:
        plan_for(env)

    assert 'found ' + found in str(raised.value)


# --------------------------------------------------------------------------- bridge validation


def test_bridge_root_must_exist(env):
    with pytest.raises(native_setup.SetupError, match='bridge root directory not found'):
        native_setup.build_plan(
            env.ue_root,
            env.root / 'missing-bridge',
            env.project,
            require_windows=False,
        )


def test_bridge_installer_must_exist(env):
    (env.bridge_root / native_setup.INSTALLER_RELATIVE).unlink()

    with pytest.raises(native_setup.SetupError, match='bridge installer not found'):
        plan_for(env)


def test_bridge_package_lock_must_exist(env):
    (env.bridge_root / native_setup.PACKAGE_LOCK_NAME).unlink()

    with pytest.raises(native_setup.SetupError, match='bridge package lock not found'):
        plan_for(env)


def test_bridge_server_sources_must_exist(env):
    (env.bridge_root / 'mcp-server').rmdir()

    with pytest.raises(native_setup.SetupError, match='bridge MCP server sources not found'):
        plan_for(env)


@pytest.mark.parametrize(
    'relative',
    [
        'Plugins/Puerts.lock.json',
        'Scripts/check-puerts-pin.mjs',
        'package.json',
        'Plugins/Puerts/Puerts.uplugin',
        'Plugins/MCPBridge/MCPBridge.uplugin',
    ],
)
def test_bridge_requires_pinned_bundle_files(env, relative):
    (env.bridge_root / relative).unlink()

    with pytest.raises(native_setup.SetupError, match='missing ' + relative):
        plan_for(env)


# --------------------------------------------------------------------------- tool discovery


def test_plan_requires_node_and_npm(env, monkeypatch):
    monkeypatch.setattr(native_setup.shutil, 'which', lambda name: None)

    with pytest.raises(native_setup.SetupError, match='Node.js and npm are required'):
        plan_for(env)


def test_plan_requires_npm_when_node_exists(env, monkeypatch):
    monkeypatch.setattr(
        native_setup.shutil,
        'which',
        lambda name: NODE if name == 'node' else None,
    )

    with pytest.raises(native_setup.SetupError, match='Node.js and npm are required'):
        plan_for(env)


def test_find_npm_prefers_cmd_shim(monkeypatch):
    seen = []

    def which(name):
        seen.append(name)
        return {'npm.cmd': NPM_CMD, 'npm': NPM}.get(name)

    monkeypatch.setattr(native_setup.shutil, 'which', which)

    assert native_setup.find_npm() == NPM_CMD
    assert seen == ['npm.cmd']


def test_find_npm_falls_back_to_bare_name(monkeypatch):
    seen = []

    def which(name):
        seen.append(name)
        return NPM if name == 'npm' else None

    monkeypatch.setattr(native_setup.shutil, 'which', which)

    assert native_setup.find_npm() == NPM
    assert seen == ['npm.cmd', 'npm']


def test_find_powershell_falls_back_to_default_name(monkeypatch):
    monkeypatch.setattr(native_setup.shutil, 'which', lambda name: None)

    assert native_setup.find_powershell() == 'powershell.exe'


# --------------------------------------------------------------------------- utilities


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (3, 3),
        (0, 0),
        (' 27 ', 27),
        ('4.27', None),
        ('', None),
        (True, None),
        (False, None),
        (3.5, None),
        (None, None),
        (-4, -4),
    ],
)
def test_to_int_normalises_version_components(value, expected):
    assert native_setup.to_int(value) == expected


def test_format_version_marks_unknown_parts():
    assert native_setup.format_version((4, 27, 2)) == '4.27.2'
    assert native_setup.format_version((4, None, 2)) == '4.?.2'
    assert native_setup.format_version((None, None, None)) == '?.?.?'


def test_absolute_path_rejects_blank_values():
    with pytest.raises(native_setup.SetupError, match='empty path value'):
        native_setup.absolute_path('   ')


def test_absolute_path_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))

    assert native_setup.absolute_path('~/bridge') == (tmp_path / 'bridge').resolve()


def test_read_json_object_reports_invalid_json(tmp_path):
    path = write_text(tmp_path / 'broken.json', '{nope')

    with pytest.raises(native_setup.SetupError, match='is not valid JSON'):
        native_setup.read_json_object(path, 'fixture')


def test_read_json_object_rejects_non_objects(tmp_path):
    path = write_text(tmp_path / 'list.json', '[]')

    with pytest.raises(native_setup.SetupError, match='must contain a JSON object'):
        native_setup.read_json_object(path, 'fixture')


def test_read_json_object_tolerates_utf8_bom(tmp_path):
    path = tmp_path / 'bom.json'
    path.write_bytes(codecs.BOM_UTF8 + b'{"a": 1}')

    assert native_setup.read_json_object(path, 'fixture') == {'a': 1}


def test_ensure_plugin_absent_accepts_clean_target(env):
    native_setup.ensure_plugin_absent(env.plugin_dir)


@pytest.mark.parametrize('plugin', native_setup.PLUGINS)
def test_ensure_plugin_absent_rejects_existing_plugins(env, plugin):
    write_text(env.plugin_dir / plugin / (plugin + '.uplugin'), '{}')

    with pytest.raises(native_setup.SetupError, match='refusing to replace existing plugin'):
        native_setup.ensure_plugin_absent(env.plugin_dir)


def test_write_config_creates_new_file(tmp_path):
    path = tmp_path / native_setup.CONFIG_FILENAME
    payload = {'mcpServers': {}}

    native_setup.write_config(path, payload)

    assert json.loads(path.read_text(encoding='utf-8')) == payload
    assert path.read_text(encoding='utf-8').endswith(chr(10))


def test_write_config_never_overwrites(tmp_path):
    path = write_json(tmp_path / native_setup.CONFIG_FILENAME, {'keep': True})

    with pytest.raises(FileExistsError):
        native_setup.write_config(path, {'replace': True})

    assert json.loads(path.read_text(encoding='utf-8')) == {'keep': True}


# --------------------------------------------------------------------------- execution


def test_execute_runs_all_steps_and_writes_config(env, capsys):
    plan = plan_for(env)
    runner = FakeRunner(successful_side_effect(plan))

    native_setup.execute(plan, runner)

    assert [call[0] for call in runner.calls] == [step.argv for step in plan.steps]
    assert [call[1] for call in runner.calls] == [step.cwd for step in plan.steps]
    assert (env.plugin_dir / 'Puerts' / 'Puerts.uplugin').is_file()
    assert (env.plugin_dir / 'MCPBridge' / 'MCPBridge.uplugin').is_file()
    assert env.config_path.is_file()
    assert json.loads(env.config_path.read_text(encoding='utf-8')) == expected_config(env)
    assert env.config_path.read_text(encoding='utf-8').endswith(chr(10))
    assert 'Wrote MCP config' in capsys.readouterr().out


def test_execute_keeps_current_config_untouched(env, monkeypatch, capsys):
    write_json(env.config_path, expected_config(env))
    plan = plan_for(env)
    assert plan.config_exists is True
    writes = []
    monkeypatch.setattr(
        native_setup,
        'write_config',
        lambda path, payload: writes.append((path, payload)),
    )
    runner = FakeRunner(successful_side_effect(plan))

    native_setup.execute(plan, runner)

    assert writes == []
    assert json.loads(env.config_path.read_text(encoding='utf-8')) == expected_config(env)
    assert 'already up to date' in capsys.readouterr().out


def test_execute_recreates_config_deleted_after_planning(env):
    write_json(env.config_path, expected_config(env))
    plan = plan_for(env)
    assert plan.config_exists is True
    env.config_path.unlink()
    runner = FakeRunner(successful_side_effect(plan))

    native_setup.execute(plan, runner)

    assert json.loads(env.config_path.read_text(encoding='utf-8')) == expected_config(env)


def test_execute_refuses_plugin_created_after_planning(env):
    plan = plan_for(env)
    write_text(env.plugin_dir / 'Puerts' / 'Puerts.uplugin', '{}')
    runner = FakeRunner()

    with pytest.raises(native_setup.SetupError, match='refusing to replace existing plugin'):
        native_setup.execute(plan, runner)

    assert runner.calls == []
    assert not env.config_path.exists()


def test_execute_refuses_conflicting_config_created_after_planning(env):
    plan = plan_for(env)
    write_json(env.config_path, {'mcpServers': {'other': {'command': 'node'}}})
    runner = FakeRunner()

    with pytest.raises(native_setup.SetupError, match='refusing to replace different MCP config'):
        native_setup.execute(plan, runner)

    assert runner.calls == []


def test_execute_reports_failing_step(env):
    plan = plan_for(env)

    def fail(argv, cwd):
        raise subprocess.CalledProcessError(7, list(argv))

    runner = FakeRunner(fail)

    with pytest.raises(native_setup.SetupError, match='failed with exit code 7'):
        native_setup.execute(plan, runner)

    assert len(runner.calls) == 1
    assert not env.config_path.exists()


def test_execute_reports_unstartable_step(env):
    plan = plan_for(env)

    def fail(argv, cwd):
        raise OSError('no such executable')

    runner = FakeRunner(fail)

    with pytest.raises(native_setup.SetupError, match='could not start'):
        native_setup.execute(plan, runner)

    assert len(runner.calls) == 1
    assert not env.config_path.exists()


def test_execute_requires_built_server_entry(env):
    plan = plan_for(env)
    runner = FakeRunner()

    with pytest.raises(native_setup.SetupError, match='did not produce the MCP server entry point'):
        native_setup.execute(plan, runner)

    assert not env.config_path.exists()


def test_execute_requires_installer_plugins(env):
    plan = plan_for(env)

    def build_only(argv, cwd):
        parts = [str(part) for part in argv]
        if 'run' in parts and 'build' in parts:
            write_text(plan.bridge.server_entry, '// built')

    runner = FakeRunner(build_only)

    with pytest.raises(native_setup.SetupError, match='installer did not create Puerts'):
        native_setup.execute(plan, runner)

    assert not env.config_path.exists()


def test_render_plan_lists_paths_steps_and_payload(env):
    plan = plan_for(env)
    rendered = native_setup.render_plan(plan)

    assert 'Native setup plan' in rendered
    assert '4.27.2' in rendered
    assert str(plan.engine.root) in rendered
    assert str(plan.bridge.server_entry) in rendered
    assert str(plan.project) in rendered
    assert str(plan.config_path) in rendered
    assert 'will be created' in rendered
    for step in plan.steps:
        assert step.label in rendered
    assert native_setup.SERVER_NAME in rendered
    assert 'no HTTP requests' in rendered


def test_run_command_delegates_to_subprocess(monkeypatch, tmp_path):
    recorded = {}

    def fake_run(argv, cwd=None, check=False):
        recorded['argv'] = list(argv)
        recorded['cwd'] = cwd
        recorded['check'] = check
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(native_setup, 'subprocess', SimpleNamespace(run=fake_run))

    native_setup.run_command(['node', '--version'], tmp_path)

    assert recorded == {
        'argv': ['node', '--version'],
        'cwd': str(tmp_path),
        'check': True,
    }


# --------------------------------------------------------------------------- native build


def test_build_modules_requires_ubt(env, monkeypatch):
    monkeypatch.setattr(
        native_setup,
        'run_command',
        lambda *args, **kwargs: pytest.fail('UBT must not run'),
    )
    engine = native_setup.load_engine_layout(env.ue_root)

    with pytest.raises(
        native_setup.SetupError,
        match='missing UnrealBuildTool or project Editor target',
    ):
        native_setup.build_modules(engine, env.project)


def test_build_modules_requires_editor_target(env, monkeypatch):
    write_text(env.ue_root / 'Engine' / 'Binaries' / 'DotNET' / 'UnrealBuildTool.exe')
    monkeypatch.setattr(
        native_setup,
        'run_command',
        lambda *args, **kwargs: pytest.fail('UBT must not run'),
    )
    engine = native_setup.load_engine_layout(env.ue_root)

    with pytest.raises(
        native_setup.SetupError,
        match='missing UnrealBuildTool or project Editor target',
    ):
        native_setup.build_modules(engine, env.project)


def test_build_modules_invokes_unreal_build_tool(env, monkeypatch):
    ubt = write_text(env.ue_root / 'Engine' / 'Binaries' / 'DotNET' / 'UnrealBuildTool.exe')
    write_text(env.project.parent / 'Source' / (env.project.stem + 'Editor.Target.cs'))
    recorded = []
    monkeypatch.setattr(
        native_setup,
        'run_command',
        lambda argv, cwd: recorded.append((tuple(argv), Path(cwd))),
    )
    engine = native_setup.load_engine_layout(env.ue_root)

    native_setup.build_modules(engine, env.project)

    assert len(recorded) == 1
    argv, cwd = recorded[0]
    assert Path(argv[0]) == ubt
    assert argv[1:4] == (env.project.stem + 'Editor', 'Win64', 'Development')
    assert ('-Project=' + str(env.project)) in argv
    assert argv[-3:] == ('-WaitMutex', '-NoHotReloadFromIDE', '-MaxParallelActions=4')
    assert cwd == env.project.parent


# --------------------------------------------------------------------------- CLI


@pytest.fixture
def windows_less_plan(monkeypatch):
    real = native_setup.build_plan

    def wrapper(*args, **kwargs):
        kwargs['require_windows'] = False
        return real(*args, **kwargs)

    monkeypatch.setattr(native_setup, 'build_plan', wrapper)
    return wrapper


def _cli(env, *extra, bridge_root=None, project=None):
    bridge = env.bridge_root if bridge_root is None else bridge_root
    uproject = env.project if project is None else project
    return [
        '--ue-root', str(env.ue_root),
        '--bridge-root', str(bridge),
        '--project', str(uproject),
        *extra,
    ]


def test_main_plan_only_does_not_execute(env, windows_less_plan, monkeypatch, capsys):
    applied = []
    monkeypatch.setattr(
        native_setup,
        'execute',
        lambda plan, *args, **kwargs: applied.append(plan),
    )

    code = native_setup.main(_cli(env))

    assert code == 0
    assert applied == []
    output = capsys.readouterr().out
    assert 'Native setup plan' in output
    assert 'Plan only' in output
    assert not env.config_path.exists()


def test_main_apply_runs_plan(env, windows_less_plan, monkeypatch, capsys):
    applied = []
    monkeypatch.setattr(
        native_setup,
        'execute',
        lambda plan, *args, **kwargs: applied.append(plan),
    )

    code = native_setup.main(_cli(env, '--apply'))

    assert code == 0
    assert len(applied) == 1
    assert applied[0].project == env.project
    assert 'Native setup complete.' in capsys.readouterr().out


def test_main_apply_can_build_native_modules(env, windows_less_plan, monkeypatch):
    monkeypatch.setattr(native_setup, 'execute', lambda plan, *args, **kwargs: None)
    built = []
    monkeypatch.setattr(
        native_setup,
        'build_modules',
        lambda engine, project: built.append((engine.root, project)),
    )

    code = native_setup.main(_cli(env, '--apply', '--build-modules'))

    assert code == 0
    assert built == [(env.ue_root, env.project)]


def test_main_reports_setup_errors(env, windows_less_plan, capsys):
    code = native_setup.main(_cli(env, bridge_root=env.root / 'missing-bridge'))

    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'error:' in captured.err
    assert 'bridge root directory not found' in captured.err


def test_main_reports_execution_errors(env, windows_less_plan, monkeypatch, capsys):
    def explode(plan, *args, **kwargs):
        raise native_setup.SetupError('npm step exploded')

    monkeypatch.setattr(native_setup, 'execute', explode)

    code = native_setup.main(_cli(env, '--apply'))

    assert code == 1
    assert 'npm step exploded' in capsys.readouterr().err


def test_main_maps_keyboard_interrupt(env, windows_less_plan, monkeypatch, capsys):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(native_setup, 'build_plan', interrupted)

    code = native_setup.main(_cli(env))

    assert code == 130
    assert 'interrupted' in capsys.readouterr().err


def test_main_modules_only_plan_skips_bridge_validation(env, capsys):
    code = native_setup.main(
        _cli(env, '--modules-only', bridge_root=env.root / 'unused-bridge')
    )

    assert code == 0
    output = capsys.readouterr().out
    assert 'Plan only. Build native Editor target' in output
    assert str(env.project) in output


def test_main_modules_only_apply_invokes_ubt(env, monkeypatch, capsys):
    write_text(env.ue_root / 'Engine' / 'Binaries' / 'DotNET' / 'UnrealBuildTool.exe')
    write_text(env.project.parent / 'Source' / (env.project.stem + 'Editor.Target.cs'))
    recorded = []
    monkeypatch.setattr(
        native_setup,
        'run_command',
        lambda argv, cwd: recorded.append((tuple(argv), Path(cwd))),
    )

    code = native_setup.main(
        _cli(env, '--modules-only', '--apply', bridge_root=env.root / 'unused-bridge')
    )

    assert code == 0
    assert len(recorded) == 1
    assert recorded[0][0][1] == env.project.stem + 'Editor'
    assert recorded[0][1] == env.project.parent
    assert not env.config_path.exists()


def test_build_plan_never_spawns_processes(env, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('build_plan must not spawn processes')

    monkeypatch.setattr(native_setup, 'subprocess', SimpleNamespace(run=forbidden))

    plan = plan_for(env)

    assert plan.steps
