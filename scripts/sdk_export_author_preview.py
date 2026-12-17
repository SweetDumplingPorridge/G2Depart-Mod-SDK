#!/usr/bin/env python3
"""Export a deterministic ZIP for local validation of the author CLI."""
import argparse
import hashlib
import io
import json
import os
import re
import stat
import sys
import uuid
import zipfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).absolute().parents[1]
ALLOWLIST = ('sdk/asset_namespace.py', 'sdk/author_cli.py', 'sdk/author_doctor.py',
             'sdk/author_package.py', 'sdk/content_lock.py', 'sdk/platform_sdk.py', 'sdk/talent_unlocks.py',
             'sdk/manifest.schema.json', 'manager/g2mod_manager/container.py',
             'manager/g2mod_manager/owned_assets.py', 'manager/g2mod_manager/pak.py',
             'sdk/daily_quest_build.py', 'sdk/daily_quest_data_adapter.py',
             'sdk/daily_quest_package.py', 'sdk/content_registry.py',
             'sdk/weapon_id_allocator.py', 'sdk/weapon_extension_sdk.py',
             'frameworks/weapon_framework.py', 'manager/g2mod_manager/content_packages.py',
             'scripts/sdk_emit_cooked_batch.py', 'scripts/sdk_cooked_daily_quest_runtime.py',
             'scripts/sdk_cooked_daily_quest_rewards.py', 'scripts/sdk_cooked_daily_author_stages.py',
             'scripts/sdk_cooked_daily_lifecycle.py',
             'scripts/r71_ammo_shoot_bytecode.py', 'scripts/r7_heavy_dualammo_common.py',
             'scripts/r7_merged_cooked_common.py', 'docs/SDK-Daily-Quests.md',
             'sdk/talent_tree_build.py', 'sdk/talent_data_adapter.py',
             'sdk/character_data_adapter.py', 'sdk/character_runtime_profile.py',
             'scripts/sdk_character_action_audit.py', 'scripts/sdk_cooked_blink_module.py',
             'scripts/sdk_cooked_graph_layout.py', 'scripts/sdk_cooked_imports.py',
             'scripts/sdk_cooked_character_animation_class.py', 'sdk/owned_presentation.py',
             'sdk/mesh_materials.py', 'scripts/sdk_mesh_slots.py',
             'scripts/sdk_cooked_view_bones.py', 'scripts/sdk_cooked_first_person.py', 'scripts/sdk_cooked_montages.py',
             'scripts/sdk_cooked_view_equipment.py', 'scripts/sdk_cooked_equipment_placement.py',
             'scripts/sdk_owned_body_material.py', 'scripts/sdk_cooked_weapon_scroll.py',
             'scripts/sdk_cooked_hud_name.py', 'scripts/sdk_cooked_hud_portrait.py',
             'sdk/rigcheck.py', 'sdk/visual_audit.py', 'sdk/material_check.py',
             'sdk/animation_readback.py', 'sdk/animcheck.py', 'sdk/import_bounds.py', 'sdk/loop_check.py',
             'sdk/weapon_presentation.py', 'sdk/attachment_presentation.py',
             'scripts/sdk_cooked_character_scroll.py', 'scripts/sdk_cooked_character_widgets.py',
             'scripts/sdk_cooked_talent_achievement.py', 'scripts/sdk_cooked_talent_predicates.py',
             'scripts/sdk_cooked_independent_talent_ui.py', 'scripts/sdk_cooked_independent_talent_learning.py',
             'scripts/sdk_cooked_independent_talent_tooltip.py',
             'scripts/sdk_cooked_independent_talent_entry.py',
             'docs/SDK-Talent-Trees.md',
             'examples/mixed-1.0.54/README.md',
             'examples/mixed-1.0.54/alpha/g2mod.source.json',
             'examples/mixed-1.0.54/beta/g2mod.source.json',
             'examples/talent-trees/progression/g2mod.source.json',
             'examples/talent-trees/progression/registrations.json',
             'examples/daily-quests/alpha/g2mod.source.json',
             'examples/daily-quests/beta/g2mod.source.json',
             'sdk/equipment_build.py', 'sdk/equipment_runtime_build.py',
              'sdk/weapon_data_adapter.py', 'sdk/attachment_data_adapter.py', 'sdk/attachment_display.py',
             'scripts/sdk_build_stock_equipment_candidate.py', 'scripts/sdk_compile_equipment_packages.py',
             'scripts/sdk_compile_equipment_batch.py', 'scripts/sdk_compile_weapon_batch.py',
             'scripts/sdk_cooked_weapon_picker.py', 'scripts/sdk_cooked_weapon_rig.py',
             'scripts/sdk_cooked_index_routes.py', 'scripts/sdk_cooked_picker_primitives.py',
             'scripts/r71_selector_fifth_eject.py', 'scripts/r72_ui_picker_live_parity.py',
             'scripts/sdk_cooked_equipment_actor_sync.py', 'scripts/sdk_cooked_equipment_attachment_routes.py',
             'scripts/sdk_cooked_weapon_box_draft.py',
             'scripts/sdk_cooked_equipment_research.py', 'scripts/sdk_cooked_equipment_weapon_runtime.py',
             'scripts/sdk_cooked_weapon_cards.py',
             'scripts/r72_research_dropdown_catalog.py', 'scripts/r72_research_dropdown_widget.py',
             'scripts/r72_research_option_order.py', 'scripts/r72_research_purchase_widget.py',
             'scripts/r72_research_row_styles.py', 'sdk/resources/WBP_R72ResearchRow.uasset.json',
             'scripts/r72_research_transaction.py', 'scripts/r72_research_ui_schema.py',
             'scripts/r72_research_widget_state.py',
             'scripts/r72_research_ui_attachbox.py',
             'docs/SDK-Equipment.md', 'examples/equipment/alpha/g2mod.source.json',
             'examples/equipment/beta/g2mod.source.json',
             'sdk/mixed_build.py', 'sdk/mixed_owned_assets.py', 'sdk/stock_overlay.py', 'sdk/runtime.py', 'docs/SDK-Runtime-v1.md',
             'scripts/sdk_cooked_runtime_components.py', 'scripts/sdk_cooked_runtime_events.py',
             'scripts/sdk_cooked_runtime_damage_events.py',
             'scripts/sdk_cooked_runtime_damage_projection.py',
             'scripts/sdk_cooked_runtime_consumable_events.py',
             'scripts/sdk_cooked_runtime_recovery.py', 'scripts/sdk_cooked_stamina_recovery_delay.py',
             'scripts/sdk_cooked_stamina_cost.py',
             'scripts/sdk_cooked_sprint_health.py',
             'scripts/sdk_cooked_talent_level_events.py',
             'scripts/sdk_cooked_research_requests.py',
             'scripts/sdk_cooked_runtime_state.py',
             'scripts/sdk_cooked_runtime_weapon_trace.py',
             'scripts/sdk_cooked_runtime_weapon_release.py',
             'sdk/save_infrastructure_build.py', 'manager/g2mod_manager/world_profile.py',
             'scripts/sdk_cooked_world_profile.py', 'scripts/save_infra_slot_transport.py',
             'scripts/save_infra_title_logic.py', 'scripts/save_infra_title_widget.py',
             'examples/runtime-author/G2RuntimeAuthor.uproject',
             'examples/runtime-author/Config/DefaultGame.ini',
             'examples/runtime-author/g2mod.source.json',
             'examples/runtime-author/Build-Sample.ps1',
             'examples/runtime-author/Prepare-Puerts.py',
             'examples/runtime-author/README.md',
             'examples/runtime-author/Content/G2SDK/m_mnwgkylofzrgk5db/BP_G2SDK_FireProbe.uasset',
             'examples/runtime-author/Content/G2SDK/m_mnwgkylofzrgk5db/BP_G2SDK_WorldStateProbe.uasset',
             'sdk/character_ability_data_adapter.py',
             'sdk/character_stock_build.py', 'scripts/sdk_compile_character_batch.py',
             'scripts/sdk_cooked_blink_presentation.py', 'scripts/sdk_cooked_character_actions.py',
             'scripts/sdk_cooked_character_ai_actions.py', 'scripts/sdk_cooked_character_attribute_state.py',
             'scripts/sdk_cooked_character_behavior_closure.py', 'scripts/sdk_cooked_character_complete_save.py',
             'scripts/sdk_cooked_character_enemy_damage.py', 'scripts/sdk_cooked_character_enrollment.py',
             'scripts/sdk_cooked_character_hover.py', 'scripts/sdk_cooked_character_menu_identity.py',
             'scripts/sdk_cooked_character_mesh_dispatch.py', 'scripts/sdk_cooked_character_player_support.py',
             'scripts/sdk_cooked_character_portraits.py', 'scripts/sdk_cooked_character_progression.py',
             'scripts/sdk_cooked_character_runtime_registration.py', 'scripts/sdk_cooked_character_selector.py',
             'scripts/sdk_cooked_character_roster_order.py',
             'scripts/sdk_cooked_character_roster_progression.py',
             'scripts/sdk_cooked_character_skill_state.py', 'scripts/sdk_cooked_character_static_skill_state.py',
             'scripts/sdk_cooked_character_roll.py', 'scripts/sdk_cooked_character_skill_runtime.py',
             'scripts/sdk_cooked_character_speed.py',
             'scripts/sdk_cooked_character_action_state.py',
             'scripts/sdk_cooked_character_cleanse.py',
             'scripts/sdk_cooked_character_trait_range.py', 'scripts/sdk_cooked_character_ui_routes.py',
             'scripts/sdk_cooked_character_vitals.py', 'scripts/sdk_cooked_character_wardrobe_state.py',
             'scripts/sdk_cooked_character_wardrobe_ui.py', 'scripts/sdk_cooked_daily_console.py',
             'scripts/sdk_cooked_equipment_host.py', 'scripts/sdk_cooked_skill_cooldown.py',
             'scripts/sdk_cooked_talent_character_state.py', 'scripts/sdk_exact_vm_rewrite.py',
             'docs/SDK-Standard-Character.md')
README, MANIFEST = 'README.md', 'MANIFEST.json'
TASK_ID = 'SDK-M4-PORTABLE-AUTHOR-PREVIEW'
TARGET = {'game': 'G2Depart', 'gameVersion': 'v1.0.54', 'buildCompatibility': 'verified-mixed',
          'verifiedBuildGameVersion': 'v1.0.54', 'legacyBuildGameVersion': 'v1.0.52',
          'engine': 'UE 4.27.2', 'repak': '0.2.3', 'uassetgui': '1.1.0'}
STAMP, NL = (1980, 1, 1, 0, 0, 0), chr(10)
RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {k + str(i) for k in ('COM', 'LPT') for i in range(1, 10)}
NAME_RE = re.compile(r'[A-Za-z0-9._-]+[.]zip')
VERSION_RE = re.compile(r'[0-9]+[.][0-9]+[.][0-9]+')

def die(message):
    sys.stderr.write(json.dumps({'ok': False, 'error': message}) + NL)
    raise SystemExit(1)

def linked(path):
    info = os.lstat(path)
    reparse = getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)
    if stat.S_ISLNK(info.st_mode) or reparse:
        return True
    return bool(getattr(os.path, 'isjunction', None) and os.path.isjunction(path))

def plain(path, label):
    parts = Path(os.path.abspath(path)).parts
    for end in range(1, len(parts) + 1):
        current = Path(*parts[:end])
        if not os.path.lexists(current):
            die(label + ' component is missing: ' + str(current))
        if linked(current):
            die(label + ' has a link/reparse component: ' + str(current))

def output_path(raw):
    path = Path(raw)
    if '..' in path.parts:
        die('output path must not traverse a parent directory')
    path = path.absolute()
    stem = path.name[:-4]
    if not NAME_RE.fullmatch(path.name) or not stem or stem.endswith('.'):
        die('--output needs a new ASCII basename ending in .zip')
    if stem.split('.')[0].upper() in RESERVED:
        die('--output basename is a reserved DOS device name')
    if not os.path.isdir(path.parent):
        die('output parent is not an existing directory')
    plain(path.parent, 'output parent')
    if os.path.lexists(path):
        die('refusing to overwrite existing output: ' + str(path))
    return path

def sources():
    plain(SOURCE_ROOT, 'source root')
    root, found = Path(os.path.realpath(SOURCE_ROOT)), []
    for rel in ALLOWLIST:
        parts = rel.split('/')
        if chr(92) in rel or '' in parts or '..' in parts or parts[-1] == '__init__.py':
            die('invalid allowlist entry: ' + rel)
        file = SOURCE_ROOT.joinpath(*parts)
        plain(file.parent, 'source directory for ' + rel)
        if not os.path.isfile(file) or linked(file):
            die('source entry is a link or not a regular file: ' + rel)
        if root not in Path(os.path.realpath(file)).parents:
            die('source entry escapes the source root: ' + rel)
        found.append((rel, file.read_bytes()))
    return found

def readme(version, names):
    listing = NL.join('- `' + name + '`' for name in names)
    return (f'''# SDK-M4 portable author preview {version}

This local preview includes declaration packaging, the mixed compiler and a
Blueprint-only runtime author project. Start with examples/runtime-author/README.md
to compile, cook, package and fuse the two sample components. Formal independent
L5 acceptance remains pending. The code uses Python namespace packages; run
commands from this extracted directory.

{listing}

The project targets G2Depart v1.0.54 on UE 4.27.2. Doctor checks the main
Pak and the official patch Pak. For build-mixed, also supply UE4.27.2 UnrealPak.
Use examples/mixed-1.0.54 for a two-package example. The historical single-kind
builders retain their unpatched v1.0.52 baseline.
Supply repak 0.2.3 and
UAssetGUI 1.1.0 separately. The Python commands use the standard library.
The sample includes SDK-authored Blueprint source assets. No stock game assets,
external executables, credentials or saved games are included.
Daily, talent and equipment declarations package without tools. Building a daily or equipment candidate requires
your matching stock game Pak and the separately supplied pinned tools.
Talent fusion also requires the separately supplied v6 SDK runtime Pak. Build
does not install the candidate or launch the game; gameplay acceptance is pending.
Equipment runtime fusion requires a supported SDK host build receipt and the
inherited declaration archives identified by that receipt.
The mixed compiler takes data-only or author asset packages, the pinned stock
game Pak and the pinned tools. It resolves one shared content lock and emits one verified
Pak. A stock-derived character needs only displayName and actionProfile
(aya or momiji). This path uses original game resources and yields a Cooked
candidate. See the documentation for character, daily-quest, talent and
equipment input schemas.

From the unpacked root:

    python -B -m sdk.author_cli doctor --game-root <game-dir> --ue-root <engine-dir> --repak <repak.exe> --uassetgui <UAssetGUI.exe>
    python -B -m sdk.author_cli init <new-dir> --id author.example --name Example
    python -B -m sdk.author_cli validate <dir>
    python -B -m sdk.author_cli package <dir> --pak <owned.pak> --output <new.g2mod> --repak <repak.exe>
    python -B -m sdk.author_cli package examples/daily-quests/alpha --declarations-only --output <alpha.g2mod>
    python -B -m sdk.author_cli package examples/daily-quests/beta --declarations-only --output <beta.g2mod>
    python -B -m sdk.author_cli package examples/talent-trees/progression --declarations-only --output <progression.g2mod>
    python -B -m sdk.author_cli build <alpha.g2mod> <beta.g2mod> --stock-pak <stock.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-candidate-directory>
    python -B -m sdk.author_cli build-talents <progression.g2mod> <alpha.g2mod> <beta.g2mod> --stock-pak <stock.pak> --runtime-pak <v6-sdk-host.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-fusion-directory>
    python -B -m sdk.author_cli build-equipment <equipment-alpha.g2mod> <equipment-beta.g2mod> --stock-pak <stock.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-output-directory>
    python -B -m sdk.author_cli build-mixed <first.g2mod> <second.g2mod> --stock-pak <stock.pak> --official-patch-pak <official-patch.pak> --unrealpak <UnrealPak.exe> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-fusion-directory>
    python -B -m sdk.author_cli build-equipment-runtime <equipment-alpha.g2mod> <equipment-beta.g2mod> <inherited-host-packages...> --stock-pak <stock.pak> --host-receipt <sdk-host-receipt.json> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-fusion-directory>

MANIFEST.json records size and SHA-256 of every other member; identical
inputs reproduce identical bytes. Existing outputs, non-.zip names and
linked or reparse-point parents are refused.
''').encode('utf-8')

def manifest(version, members):
    rows = [{'path': n, 'size': len(d), 'sha256': hashlib.sha256(d).hexdigest()} for n, d in members]
    doc = {'taskId': TASK_ID, 'preview': True, 'version': version, 'target': TARGET,
           'scope': 'local author CLI engineering validation',
           'publicRedistributionLicense': None, 'pythonDependencies': [],
           'externalExecutables': {'repak': '0.2.3', 'uassetgui': '1.1.0',
                                   'bundled': False, 'delivery': 'supplied separately'},
           'namespacePackages': True, 'entryCount': len(rows) + 1, 'entries': rows}
    return (json.dumps(doc, indent=2, sort_keys=True) + NL).encode('utf-8')

def archive(files):
    names, buffer = tuple(sorted(files)), io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in names:
            info = zipfile.ZipInfo(name, STAMP)
            info.compress_type, info.create_version, info.extract_version = zipfile.ZIP_DEFLATED, 20, 20
            info.create_system, info.external_attr = 3, (stat.S_IFREG | 0o644) << 16
            info.internal_attr, info.extra, info.comment = 0, b'', b''
            zf.writestr(info, files[name], compresslevel=9)
    data = buffer.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as check:
        if check.testzip() is not None or tuple(check.namelist()) != names:
            die('built archive failed CRC or ordering check')
    return data, names

def publish(path, data):
    plain(path.parent, 'output parent')
    temp = path.parent / ('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    try:
        with os.fdopen(os.open(temp, flags, 0o600), 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == 'nt':
            os.rename(temp, path)
        else:
            os.link(temp, path)
    except FileExistsError:
        die('refusing to overwrite; staging path: ' + str(temp))
    except OSError as error:
        die(f'publication failed: {error}. Staging path: {temp}')
    if os.name != 'nt':
        temp.unlink()

def main(argv=None):
    parser = argparse.ArgumentParser(prog='sdk_export_author_preview.py', allow_abbrev=False)
    parser.add_argument('--output', required=True)
    parser.add_argument('--version', required=True)
    args = parser.parse_args(argv)
    if not VERSION_RE.fullmatch(args.version):
        die('--version must be numeric major.minor.patch')
    out = output_path(args.output)
    files = dict(sources())
    files[README] = readme(args.version, sorted(list(files) + [MANIFEST]))
    files[MANIFEST] = manifest(args.version, sorted(files.items()))
    data, names = archive(files)
    digest = hashlib.sha256(data).hexdigest()
    publish(out, data)
    if out.read_bytes() != data:
        die('published bytes differ from the deterministic build')
    hashes = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
    with zipfile.ZipFile(out) as check:
        if tuple(check.namelist()) != names or check.testzip() is not None:
            die('published archive order or CRC mismatch')
        if any(hashlib.sha256(check.read(n)).hexdigest() != hashes[n] for n in names):
            die('published member hash mismatch')
    sys.stdout.write(json.dumps({
        'taskId': TASK_ID, 'ok': True, 'output': str(out), 'version': args.version,
        'zipSha256': digest, 'zipSize': len(data), 'memberCount': len(names),
        'memberNames': list(names), 'manifestSha256': hashes[MANIFEST],
        'readmeSha256': hashes[README], 'target': TARGET,
        'sourceSha256': {n: hashes[n] for n in ALLOWLIST}}, sort_keys=True) + NL)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
