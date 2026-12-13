"""The preview runs solely from extracted first-party source, in isolated Python."""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

from scripts import sdk_export_author_preview as exporter

REQUIRED = {'sdk/daily_quest_build.py', 'sdk/daily_quest_data_adapter.py',
    'sdk/daily_quest_package.py', 'sdk/content_registry.py', 'sdk/weapon_id_allocator.py',
    'sdk/talent_unlocks.py',
    'sdk/weapon_extension_sdk.py', 'frameworks/weapon_framework.py',
    'manager/g2mod_manager/content_packages.py', 'scripts/sdk_emit_cooked_batch.py',
    'scripts/sdk_cooked_daily_quest_runtime.py', 'scripts/r71_ammo_shoot_bytecode.py',
    'scripts/r7_heavy_dualammo_common.py', 'scripts/r7_merged_cooked_common.py',
    'docs/SDK-Daily-Quests.md', 'examples/daily-quests/alpha/g2mod.source.json',
    'examples/daily-quests/beta/g2mod.source.json',
    'examples/talent-trees/progression/g2mod.source.json',
    'sdk/equipment_runtime_build.py', 'scripts/sdk_cooked_runtime_recovery.py',
    'scripts/sdk_cooked_stamina_recovery_delay.py'}


def test_preview_contains_daily_dependency_closure():
    assert REQUIRED <= set(exporter.ALLOWLIST)
    binary_assets = {name for name in exporter.ALLOWLIST if name.endswith(('.uasset', '.uexp', '.exe', '.dll'))}
    root = 'examples/runtime-author/Content/G2SDK/m_mnwgkylofzrgk5db/'
    assert binary_assets == {
        root + 'BP_G2SDK_FireProbe.uasset',
        root + 'BP_G2SDK_WorldStateProbe.uasset',
    }
    readme = exporter.readme('0.2.0', exporter.ALLOWLIST).decode()
    assert '--declarations-only' in readme and 'author_cli build' in readme
    assert 'L5' in readme and 'pending' in readme.lower()


def test_extracted_sdk_has_no_development_path_dependency(tmp_path, monkeypatch):
    source_root = tmp_path / 'source'
    source_root.mkdir()
    # Mirror only explicitly permitted first-party sources into an independent tree.
    for rel in exporter.ALLOWLIST:
        target = source_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        actual = exporter.SOURCE_ROOT / rel
        target.write_bytes(actual.read_bytes())
    monkeypatch.setattr(exporter, 'SOURCE_ROOT', source_root)
    archive = tmp_path / 'preview.zip'
    assert exporter.main(['--output', str(archive), '--version', '0.2.0']) == 0
    extracted = tmp_path / 'independent'
    with zipfile.ZipFile(archive) as zf:
        assert REQUIRED <= set(zf.namelist())
        zf.extractall(extracted)
    unrelated = tmp_path / 'unrelated'
    unrelated.mkdir()
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    def invoke(code, *args):
        result = subprocess.run([sys.executable, '-I', '-B', '-c',
            'import sys; preview_root = sys.argv.pop(1); sys.path.insert(0, preview_root); ' + code,
            str(extracted), *map(str, args)], cwd=unrelated, env=env,
            capture_output=True, text=True, encoding='utf-8')
        assert result.returncode == 0, result.stderr + result.stdout
        return result.stdout
    invoke('import sdk.daily_quest_build, sdk.daily_quest_package; '
           'from pathlib import Path; '
           'assert Path(sdk.daily_quest_build.__file__).is_relative_to(Path(preview_root))')
    invoke('import sdk.equipment_runtime_build; from pathlib import Path; '
           'assert Path(sdk.equipment_runtime_build.__file__).is_relative_to(Path(preview_root))')
    invoke('import sdk.mesh_materials, sdk.visual_audit, sdk.rigcheck; '
           'from scripts import sdk_cooked_first_person, sdk_cooked_view_bones, sdk_mesh_slots, sdk_cooked_equipment_placement, sdk_cooked_view_equipment')
    invoke('import sdk.mixed_build; from scripts import sdk_cooked_runtime_consumable_events; '
           'from sdk.runtime import gameplay_callback; '
           'assert gameplay_callback(sdk_cooked_runtime_consumable_events.EVENT)["inputs"] == (("Kind", "byte"),)')
    invoke('from scripts import sdk_cooked_runtime_recovery, sdk_cooked_stamina_recovery_delay; '
           'from sdk.runtime import CHARACTER_RECOVERY, STAMINA_RECOVERY_DELAY, gameplay_callback; '
           'assert gameplay_callback(CHARACTER_RECOVERY)["name"] == sdk_cooked_runtime_recovery.CALLBACK; '
           'assert gameplay_callback(STAMINA_RECOVERY_DELAY)["returns"] == ("ReturnValue", "float")')
    invoke('from scripts import sdk_cooked_stamina_cost; '
           'from sdk.runtime import STAMINA_COST, gameplay_callback; '
           'assert gameplay_callback(STAMINA_COST)["name"] == "G2SDKModifyStaminaCost"')
    invoke('from scripts import sdk_cooked_sprint_health; '
           'from sdk.runtime import SPRINT_HEALTH_RATIO, gameplay_callback; '
           'assert gameplay_callback(SPRINT_HEALTH_RATIO)["name"] == "G2SDKGetSprintHealthRatio"')
    invoke('from scripts import sdk_cooked_talent_level_events; '
           'from sdk.runtime import TALENT_LEVEL, gameplay_callback; '
           'assert gameplay_callback(TALENT_LEVEL)["name"] == "G2SDKOnTalentLevel"')
    invoke('from scripts import sdk_cooked_research_requests; '
           'from sdk.runtime import RESEARCH_REQUEST, gameplay_callback; '
           'assert gameplay_callback(RESEARCH_REQUEST)["name"] == "G2SDKRequestResearchPoints"')
    run = 'import runpy; runpy.run_module("sdk.author_cli", run_name="__main__")'
    author = tmp_path / 'author'
    assert json.loads(invoke(run, 'init', author, '--id', 'mod.alpha', '--name', 'Example'))['ok']
    path = author / 'g2mod.source.json'
    doc = json.loads(path.read_text(encoding='utf-8'))
    doc['registrations'] = [{'id': 'mod.alpha:daily-quest/first', 'kind': 'daily-quest',
        'detail': {'schemaVersion': 1, 'displayName': 'Daily', 'description': 'Defeat enemies',
                   'objective': {'type': 'kill-hostiles', 'count': 7},
                   'rewards': {'experience': 1, 'credits': 2, 'research': 3, 'ammo': 4}}}]
    path.write_text(json.dumps(doc), encoding='utf-8')
    assert json.loads(invoke(run, 'validate', author))['ok']
    output = tmp_path / 'daily.g2mod'
    assert json.loads(invoke(run, 'package', author, '--declarations-only', '--output', output))['ok']
    assert output.is_file()
    progression = tmp_path / 'progression.g2mod'
    alpha = tmp_path / 'alpha.g2mod'
    assert json.loads(invoke(run, 'package', extracted / 'examples/talent-trees/progression',
                             '--declarations-only', '--output', progression))['ok']
    assert json.loads(invoke(run, 'package', extracted / 'examples/daily-quests/alpha',
                             '--declarations-only', '--output', alpha))['ok']
    invoke('from manager.g2mod_manager.content_packages import compile_package_registry; '
           'from sdk.content_lock import KINDS; '
           'result, _ = compile_package_registry(sys.argv[1:], dict.fromkeys(KINDS, 8)); '
           'tree = result["contents"]["example.progression:talent-tree/field-training"]["detail"]; '
           'assert tree["conditions"]["example.progression:condition/training-ready"]["type"] == "map-is"',
           progression, alpha)
