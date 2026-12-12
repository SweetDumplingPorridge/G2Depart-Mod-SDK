'''Plan or apply the project-local native bridge setup for the Unreal SDK.

Usage:
    python -m sdk.native_setup --ue-root C:/UE_4.27 --bridge-root C:/src/UE4-MCP-Bridge
    python -m sdk.native_setup --ue-root C:/UE_4.27 --bridge-root C:/src/UE4-MCP-Bridge --apply

The tool validates a Unreal Engine 4.27.2 installation, a trusted UE4-MCP-Bridge
source checkout and the target .uproject before touching anything. It never
launches the editor and never performs HTTP requests of its own. The only files
it writes are the project-local g2sdk.mcp.json (created only when absent) and
the outputs of the bridge npm and PowerShell steps. It never deletes user data.
'''

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

REQUIRED_ENGINE_VERSION = (4, 27, 2)
REQUIRED_ENGINE_ASSOCIATION = '4.27'
DEFAULT_PROJECT_RELATIVE = Path('ModSDK/G2ModSDK/G2ModSDK.uproject')
CONFIG_FILENAME = 'g2sdk.mcp.json'
SERVER_NAME = 'unreal-bridge'
MCP_SERVER_ENTRY = Path('mcp-server') / 'dist' / 'index.js'
INSTALLER_RELATIVE = Path('Scripts') / 'install-mcp-bridge.ps1'
PACKAGE_LOCK_NAME = 'package-lock.json'
PLUGINS = ('Puerts', 'MCPBridge')

__all__ = [
    'SetupError',
    'SetupPlan',
    'Step',
    'build_config',
    'build_plan',
    'execute',
    'main',
    'render_plan',
    'write_config',
]


class SetupError(RuntimeError):
    '''Raised when the environment cannot be validated or prepared safely.'''


class EngineLayout(NamedTuple):
    root: Path
    build_version: Path
    editor: Path
    version: tuple[int | None, ...]


class BridgeLayout(NamedTuple):
    root: Path
    installer: Path
    package_lock: Path
    server_dir: Path
    server_entry: Path


class Step(NamedTuple):
    label: str
    argv: tuple[str, ...]
    cwd: Path


def absolute_path(value: str | os.PathLike[str]) -> Path:
    '''Expand and resolve a user supplied path without requiring it to exist.'''
    text = os.fspath(value).strip()
    if not text:
        raise SetupError('empty path value')
    return Path(text).expanduser().resolve()


def to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def format_version(version: Sequence[int | None]) -> str:
    return '.'.join('?' if part is None else str(part) for part in version)


def read_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        with path.open('r', encoding='utf-8-sig') as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise SetupError(f'{label} not found: {path}') from None
    except OSError as exc:
        raise SetupError(f'cannot read {label} at {path}: {exc}') from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SetupError(f'{label} at {path} is not valid JSON: {exc}') from exc
    if not isinstance(data, dict):
        raise SetupError(f'{label} at {path} must contain a JSON object')
    return data


def load_engine_layout(ue_root: Path) -> EngineLayout:
    if not ue_root.is_dir():
        raise SetupError(f'UE root directory not found: {ue_root}')
    build_version = ue_root / 'Engine' / 'Build' / 'Build.version'
    data = read_json_object(build_version, 'Unreal Engine Build.version')
    version = (
        to_int(data.get('MajorVersion')),
        to_int(data.get('MinorVersion')),
        to_int(data.get('PatchVersion')),
    )
    if None in version or version != REQUIRED_ENGINE_VERSION:
        raise SetupError(
            'Unreal Engine 4.27.2 is required: '
            f'{build_version} reports {format_version(version)}'
        )
    editor = ue_root / 'Engine' / 'Binaries' / 'Win64' / 'UE4Editor.exe'
    if not editor.is_file():
        raise SetupError(f'UE4Editor.exe not found: {editor}')
    return EngineLayout(ue_root, build_version, editor, version)


def load_project(project: Path) -> dict[str, Any]:
    if project.suffix.lower() != '.uproject':
        raise SetupError(f'project path must point to a .uproject file: {project}')
    if not project.is_file():
        raise SetupError(f'project file not found: {project}')
    data = read_json_object(project, 'project file')
    association = data.get('EngineAssociation')
    if not isinstance(association, str) or association.strip() != REQUIRED_ENGINE_ASSOCIATION:
        found = 'missing' if association is None else repr(association)
        raise SetupError(
            f'{project} must declare EngineAssociation {REQUIRED_ENGINE_ASSOCIATION!r} '
            f'(found {found})'
        )
    return data


def load_bridge_layout(bridge_root: Path) -> BridgeLayout:
    if not bridge_root.is_dir():
        raise SetupError(f'bridge root directory not found: {bridge_root}')
    installer = bridge_root / INSTALLER_RELATIVE
    if not installer.is_file():
        raise SetupError(f'bridge installer not found: {installer}')
    package_lock = bridge_root / PACKAGE_LOCK_NAME
    if not package_lock.is_file():
        raise SetupError(f'bridge package lock not found: {package_lock}')
    server_dir = bridge_root / MCP_SERVER_ENTRY.parent.parent
    if not server_dir.is_dir():
        raise SetupError(f'bridge MCP server sources not found: {server_dir}')
    server_entry = bridge_root / MCP_SERVER_ENTRY
    return BridgeLayout(bridge_root, installer, package_lock, server_dir, server_entry)


def ensure_plugin_absent(plugin_dir):
    project = plugin_dir.parent
    for path in (plugin_dir, project / 'Config', project / 'Config/DefaultEngine.ini', project / CONFIG_FILENAME):
        if path.is_symlink() or path.is_junction():
            raise SetupError(f'refusing linked installation path: {path}')
    for name in PLUGINS:
        target = plugin_dir / name
        if os.path.lexists(target):
            raise SetupError(f'refusing to replace existing plugin: {target}')


def build_config(project: Path, engine: EngineLayout, bridge: BridgeLayout) -> dict[str, Any]:
    '''Build the standalone project-local MCP configuration payload.'''
    return {
        'mcpServers': {
            SERVER_NAME: {
                'command': 'node',
                'args': [str(bridge.server_entry)],
                'env': {
                    'MCP_UNREAL_PROJECT_ROOT': str(project.parent),
                    'UE_ENGINE_ROOT': str(engine.root),
                },
            },
        },
    }


def config_is_current(config_path: Path, payload: Mapping[str, Any]) -> bool:
    '''Return True when the config already matches payload, False when absent.'''
    if not config_path.exists():
        return False
    if not config_path.is_file():
        raise SetupError(f'existing MCP config path is not a file: {config_path}')
    try:
        with config_path.open('r', encoding='utf-8-sig') as handle:
            existing = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise SetupError(
            f'refusing to replace unreadable MCP config {config_path}: {exc}'
        ) from exc
    if existing != payload:
        raise SetupError(f'refusing to replace different MCP config: {config_path}')
    return True


def find_npm() -> str | None:
    for name in ('npm.cmd', 'npm'):
        found = shutil.which(name)
        if found:
            return found
    return None


def find_powershell() -> str:
    return shutil.which('powershell.exe') or 'powershell.exe'


@dataclass(frozen=True)
class SetupPlan:
    engine: EngineLayout
    bridge: BridgeLayout
    project: Path
    plugin_dir: Path
    config_path: Path
    config: dict[str, Any]
    config_exists: bool
    steps: tuple[Step, ...]
    warnings: tuple[str, ...] = ()


def build_plan(
    ue_root: Path,
    bridge_root: Path,
    project: Path,
    *,
    require_windows: bool = True,
) -> SetupPlan:
    '''Validate the inputs and describe every action without changing anything.'''
    if require_windows and os.name != 'nt':
        raise SetupError('native setup only supports Windows')
    engine = load_engine_layout(ue_root)
    load_project(project)
    bridge = load_bridge_layout(bridge_root)
    plugin_dir = project.parent / 'Plugins'
    ensure_plugin_absent(plugin_dir)
    config_path = project.parent / CONFIG_FILENAME
    config = build_config(project, engine, bridge)
    config_exists = config_is_current(config_path, config)
    for rel in ('Plugins/Puerts.lock.json', 'Scripts/check-puerts-pin.mjs', 'package.json',
                'Plugins/Puerts/Puerts.uplugin', 'Plugins/MCPBridge/MCPBridge.uplugin'):
        if not (bridge.root / rel).is_file():
            raise SetupError(f'missing {rel} in {bridge.root}, see docs/Native-Setup.md')
    node = shutil.which('node')
    npm = find_npm()
    if not node or not npm:
        raise SetupError('Node.js and npm are required on PATH')
    powershell = find_powershell()
    warnings = []
    steps = [Step('verify pinned Puerts bundle',
                  (node, 'Scripts/check-puerts-pin.mjs', '--strict'), bridge.root)]
    if not (bridge.root / 'node_modules').exists():
        steps.append(Step('install bridge dependencies', (npm, 'ci', '--no-audit', '--no-fund'), bridge.root))
    else:
        warnings.append('Reusing existing node_modules. Use a dedicated checkout for clean installs.')
    steps.extend((
        Step('build the bridge MCP server', (npm, 'run', 'build'), bridge.root),
        Step(
            'install the Unreal plugin',
            (
                powershell,
                '-NoProfile',
                '-File',
                str(bridge.installer),
                '-Project',
                str(project),
                '-SkipBuild',
                '-SkipMcpConfig',
                '-SkipPython',
            ),
            bridge.root,
        ),
    ))
    return SetupPlan(
        engine=engine,
        bridge=bridge,
        project=project,
        plugin_dir=plugin_dir,
        config_path=config_path,
        config=config,
        config_exists=config_exists,
        steps=tuple(steps),
        warnings=tuple(warnings),
    )


def render_plan(plan: SetupPlan) -> str:
    config_state = 'already up to date' if plan.config_exists else 'will be created'
    lines = [
        'Native setup plan',
        '=================',
        f'Unreal Engine : {plan.engine.root}',
        f'  version     : {format_version(plan.engine.version)}',
        f'  editor      : {plan.engine.editor}',
        f'Bridge        : {plan.bridge.root}',
        f'MCP server    : {plan.bridge.server_entry}',
        f'Project       : {plan.project}',
        f'Plugin target : {plan.plugin_dir}',
        f'MCP config    : {plan.config_path} ({config_state})',
    ]
    if plan.warnings:
        lines.append('')
        lines.append('Warnings:')
        lines.extend(f'  - {warning}' for warning in plan.warnings)
    lines.append('')
    lines.append('Steps:')
    for index, step in enumerate(plan.steps, start=1):
        command = subprocess.list2cmdline([str(part) for part in step.argv])
        lines.append(f'  {index}. {step.label}')
        lines.append(f'     {command}')
        lines.append(f'     (cwd: {step.cwd})')
    lines.append('')
    lines.append(f'Payload for {plan.config_path.name}:')
    lines.append(json.dumps(plan.config, indent=2, ensure_ascii=False))
    lines.append('')
    lines.append(
        'The editor is never launched and this tool performs no HTTP requests of its own.'
    )
    return '\n'.join(lines)


def run_command(argv: Sequence[str], cwd: Path) -> None:
    subprocess.run(list(argv), cwd=str(cwd), check=True)


def write_config(path, payload):
    with path.open('x', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write('\n')


def build_modules(engine, project):
    # UnrealBuildTool runs the native compiler only. It does not start the editor.
    ubt = engine.root / 'Engine/Binaries/DotNET/UnrealBuildTool.exe'
    target = project.stem + 'Editor'
    if not ubt.is_file() or not (project.parent / 'Source' / (target + '.Target.cs')).is_file():
        raise SetupError('missing UnrealBuildTool or project Editor target')
    run_command([str(ubt), target, 'Win64', 'Development', '-Project=' + str(project),
                 '-WaitMutex', '-NoHotReloadFromIDE', '-MaxParallelActions=4'], project.parent)


def execute(
    plan: SetupPlan,
    runner: Callable[[Sequence[str], Path], None] = run_command,
) -> None:
    '''Run the planned steps and write the MCP config once everything succeeded.'''
    ensure_plugin_absent(plan.plugin_dir)
    config_current = config_is_current(plan.config_path, plan.config)
    for step in plan.steps:
        print(f'==> {step.label}')
        print('    ' + subprocess.list2cmdline([str(part) for part in step.argv]))
        try:
            runner(step.argv, step.cwd)
        except subprocess.CalledProcessError as exc:
            raise SetupError(f'{step.label} failed with exit code {exc.returncode}') from exc
        except OSError as exc:
            raise SetupError(f'could not start {step.argv[0]!r}: {exc}') from exc
    if not plan.bridge.server_entry.is_file():
        raise SetupError(
            f'bridge build did not produce the MCP server entry point: {plan.bridge.server_entry}'
        )
    for name in PLUGINS:
        if not (plan.plugin_dir / name / (name + '.uplugin')).is_file():
            raise SetupError(f'installer did not create {name}')
    if config_current:
        print(f'MCP config already up to date: {plan.config_path}')
    else:
        write_config(plan.config_path, plan.config)
        print(f'Wrote MCP config: {plan.config_path}')


def default_project_path() -> Path:
    module_root = Path(__file__).resolve().parents[1]
    return absolute_path(module_root / DEFAULT_PROJECT_RELATIVE)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='python -m sdk.native_setup',
        description='Validate a UE 4.27.2 install and plan or apply the native SDK bridge setup.',
    )
    parser.add_argument(
        '--ue-root',
        required=True,
        type=Path,
        help='Unreal Engine 4.27.2 installation root',
    )
    parser.add_argument(
        '--bridge-root',
        required=True,
        type=Path,
        help='trusted UE4-MCP-Bridge source checkout',
    )
    parser.add_argument(
        '--project',
        type=Path,
        default=None,
        help=(
            'path to the target .uproject '
            f'(default: {DEFAULT_PROJECT_RELATIVE.as_posix()} under the SDK module root)'
        ),
    )
    parser.add_argument(
        '--apply',
        action='store_true',
        help='run the planned npm and PowerShell steps and write the MCP config',
    )
    parser.add_argument('--build-modules', action='store_true', help='also build the native Editor target with UBT')
    parser.add_argument('--modules-only', action='store_true', help='retry only the native build after installation')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ue_root = absolute_path(args.ue_root)
        bridge_root = absolute_path(args.bridge_root)
        project = (
            absolute_path(args.project)
            if args.project is not None
            else default_project_path()
        )
        if args.modules_only:
            load_project(project)
            engine = load_engine_layout(ue_root)
            if args.apply:
                build_modules(engine, project)
            else:
                print('Plan only. Build native Editor target for', project)
            return 0
        plan = build_plan(ue_root, bridge_root, project)
        print(render_plan(plan))
        if args.build_modules:
            print('Also build the native Win64 Development Editor target.')
        if not args.apply:
            print('')
            print('Plan only. Re-run with --apply to execute the steps above.')
            return 0
        print('')
        execute(plan)
        if args.build_modules:
            build_modules(plan.engine, project)
        print('Native setup complete.')
    except (SetupError, OSError, subprocess.CalledProcessError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('interrupted', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
