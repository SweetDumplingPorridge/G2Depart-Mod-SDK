"""Prepare a fresh isolated runtime gated by the managed Mod profile."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manager.g2mod_manager.managed_receipt import managed_build_receipt
from scripts.stage_talent_progression_candidate import (
    PROFILE_NAMES, SOURCE_PAK, _copy_checked, _ctrl_template, _plain_file, stage,
)
from scripts.sdk_stage_isolated_runtime import sha

GATE = """
function Invoke-Managed([string]$Command) {
    $managed = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'managed-inputs.json') -Raw | ConvertFrom-Json
    $managerArgs = @('-B', '-m', 'manager.g2mod_manager.cli', $Command, '--isolated-root', $PSScriptRoot)
    if ($Command -ne 'rollback-isolated') {
        $managerArgs += @('--receipt', (Join-Path $PSScriptRoot 'activation-receipt.json'))
        $managerArgs += @($managed.packages | ForEach-Object { Join-Path $PSScriptRoot $_ })
    }
    Push-Location -LiteralPath $managed.project
    try {
        & $managed.python @managerArgs
        if ($LASTEXITCODE -ne 0) { throw "Managed $Command failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
}
if ($Action -eq 'Install') {
    Assert-Closed
    Invoke-Managed 'activate-isolated'
    exit 0
}
if ($Action -eq 'Rollback') {
    Assert-Closed
    Invoke-Managed 'rollback-isolated'
    exit 0
}
if ($Action -eq 'Launch') {
    $managed = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'managed-inputs.json') -Raw | ConvertFrom-Json
    if ($managed.saveInfrastructure) {
        Assert-Closed
        $launchArgs = @('-B', '-m', 'scripts.launch_managed_save_infrastructure', '--isolated-root', $PSScriptRoot,
                        '--receipt', (Join-Path $PSScriptRoot 'activation-receipt.json'))
        $launchArgs += @($managed.packages | ForEach-Object { Join-Path $PSScriptRoot $_ })
        Push-Location -LiteralPath $managed.project
        try {
            & $managed.python @launchArgs
            exit $LASTEXITCODE
        } finally { Pop-Location }
    }
}
"""


def _write_json(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def prepare(build_receipt, package_paths, output, *, profile='v6', from_previous=False):
    build_path = _plain_file(Path(build_receipt).absolute())
    packages = [_plain_file(Path(p).absolute()) for p in package_paths]
    build = json.loads(build_path.read_bytes())
    recipe = managed_build_receipt(build, packages)
    target = Path(output).absolute()
    staged = stage(build['pak']['path'], target, profile, expected_sha=recipe['pak']['sha256'],
                   from_previous=from_previous, prepare_only=True)
    if Path(staged['candidate']['staged']).exists():
        raise ValueError('unexpected preinstalled candidate')
    package_folder = target / 'packages'
    package_folder.mkdir()
    expected = {row['artifactSha256'] for row in recipe['profile']['selected']}
    seen = set()
    names = []
    for index, source in enumerate(packages, 1):
        digest = sha(source)
        if digest not in expected or digest in seen:
            raise ValueError('source package changed during managed staging')
        seen.add(digest)
        copy = package_folder / f'package-{index:03}.g2mod'
        _copy_checked(source, copy, digest)
        names.append(copy.relative_to(target).as_posix())
    if seen != expected:
        raise ValueError('managed staging did not preserve the full package set')
    recipe['pak']['path'] = SOURCE_PAK
    _write_json(target / 'activation-receipt.json', recipe)
    save_infrastructure = 'saveProfile' in recipe
    if save_infrastructure:
        from mods.save_infrastructure.broker import extract_header
        from scripts.stage_save_infrastructure import HEADER_DONOR

        (target / 'static-save-header.bin').write_bytes(extract_header(_plain_file(HEADER_DONOR).read_bytes()))
        (target / 'backups').mkdir()
        locations = build['bindings'].get('savePreviewLocations', {})
        if not isinstance(locations, dict) or any(not isinstance(value, str) for value in locations.values()):
            raise ValueError('save preview locations must map internal IDs to text')
        _write_json(target / 'save-preview-locations.json', locations)
    _write_json(target / 'managed-inputs.json',
                {'project': str(ROOT), 'python': str(Path(sys.executable).resolve()), 'packages': names,
                 'saveInfrastructure': save_infrastructure})
    control = _ctrl_template(recipe['pak']['sha256'])
    legacy = "if ($filename -cnotmatch '^G2SDK_[a-f0-9]{12}_P\\.pak$')"
    marker = 'switch ($Action) {'
    verify = "        Verify\n"
    startup = "        Write-Host 'Checks passed. Opening the isolated game window...'\n"
    launch = '        $process = Start-Process'
    if (control.count(legacy) != 1 or control.count(marker) != 1
            or control.count(verify) != 2 or control.count(startup) != 1 or control.count(launch) != 1):
        raise ValueError('legacy isolated control changed')
    control = control.replace(legacy, "if ($filename -cne 'G2SDK_Managed_P.pak')")
    control = control.replace(verify, '        Verify $false\n')
    control = control.replace("    'Verify' {\n        Verify $false\n",
                              "    'Verify' {\n        Verify $false\n        Invoke-Managed 'verify-isolated-activation'\n")
    control = control.replace(startup, "        Write-Host 'Checking the installed Mod profile...'\n")
    control = control.replace(launch, "        Invoke-Managed 'verify-isolated-activation'\n"
                              '        Assert-Closed\n' + startup + launch)
    (target / 'Isolated-Control.ps1').write_text(control.replace(marker, GATE + '\n' + marker),
                                                 encoding='utf-8-sig')
    for action in ('Launch', 'Verify', 'Rollback', 'Install'):
        (target / f'{action}-Isolated.cmd').write_text(
            f'@echo off\nsetlocal\npowershell.exe -NoProfile -File "%~dp0Isolated-Control.ps1" -Action {action}\n'
            'set "result=%ERRORLEVEL%"\n'
            'if not "%result%"=="0" if /i not "%~1"=="--no-pause" pause\n'
            'exit /b %result%\n', encoding='ascii',
        )
    return {'isolatedRoot': str(target), 'pak': recipe['pak'], 'profile': recipe['profile'], 'mounted': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', nargs='+')
    parser.add_argument('--build-receipt', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--source-profile', choices=PROFILE_NAMES, default='v6')
    parser.add_argument('--from-previous', action='store_true')
    args = parser.parse_args()
    print(json.dumps(prepare(args.build_receipt, args.packages, args.output,
                             profile=args.source_profile, from_previous=args.from_previous)))


if __name__ == '__main__':
    main()
