"""Public declaration-package to cooked daily-quest compiler for G2Depart 1.0.52.

Never imports author code, changes a save, installs a Pak or launches the game.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys

from manager.g2mod_manager.content_packages import compile_package_registry
from manager.g2mod_manager.container import ContainerLimits
from .author_doctor import PAK_SHA, REPAK_SHA, UASSET_SHA
from .daily_quest_data_adapter import AUTHOR_STAGES, compile_daily_quest_data, equipment_pool, validate_daily_quest_detail

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_ROOT = ROOT / 'scripts'
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

import r7_merged_cooked_common as cooked
from sdk_cooked_daily_quest_runtime import extend_daily_quest_runtime
from sdk_emit_cooked_batch import emit_cooked_batch

MEMBERS = {
    'questTable': 'G2_depart/Content/player_character_BP/02_Quest_System/003_table/table/Table_quest_main.uasset',
    'poolTable': 'G2_depart/Content/player_character_BP/02_Quest_System/003_table/Table_quest_day_random_info.uasset',
    'rewardTable': 'G2_depart/Content/RoboBars/Textures/new/Misc/UI/quest/day/icon_STR/Table_day_quest_bunos.uasset',
    'player': 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child.uasset',
}
QUEST_MASTER = 'G2_depart/Content/player_character_BP/02_Quest_System/001_actor/QS_Quest_Master.uasset'
ITEM_CATALOG = (
    'G2_depart/Content/player_character_BP/00_char_bp/item_sys/01_equipment/table_EQ_info/table_EQ_info.uasset'
)
ITEM_POOL_PREFIX = 'G2_depart/Content/RoboBars/Textures/new/Misc/UI/quest/day/icon_STR/Table_day_quest_item_random_'
LIMITS = {kind: 3999 if kind == 'daily-quest' else 1
          for kind in ('character', 'weapon', 'attachment', 'talent', 'daily-quest')}


def _equipment_rewards(records):
    for key, record in records.items():
        if record['kind'] == 'daily-quest':
            item = validate_daily_quest_detail(record['detail']).get('itemReward', {})
            if item.get('kind') == 'equipment':
                yield key, (item['pool'], item.get('grade', 0))


def daily_asset_members(registry):
    pools = sorted({pool for _, (pool, _) in _equipment_rewards(registry['contents'])})
    if not pools:
        return MEMBERS
    return {**MEMBERS, 'questMaster': QUEST_MASTER, 'itemCatalog': ITEM_CATALOG,
            **{f'itemPool{pool}': f'{ITEM_POOL_PREFIX}{pool}.uasset' for pool in pools}}


def compile_daily_assets(registry, sources):
    tables = compile_daily_quest_data(registry, sources['questTable'], sources['poolTable'], sources['rewardTable'])
    bindings = tables['bindings']
    assets = {MEMBERS[key]: tables[key] for key in ('questTable', 'poolTable', 'rewardTable')}
    assets[MEMBERS['player']] = extend_daily_quest_runtime(
        sources['player'], (binding['runtimeId'] for binding in bindings.values()
                            if binding['objective'] == 'kill-hostiles'))
    groups = {}
    for key, selection in _equipment_rewards(registry['contents']):
        groups.setdefault(selection, []).append(bindings[key]['runtimeId'])
    if groups:
        from scripts.sdk_cooked_daily_quest_rewards import extend_daily_equipment_rewards

        items = {(pool, grade): equipment_pool(sources[f'itemPool{pool}'], sources['itemCatalog'], grade=grade or None)
                 for pool, grade in groups}
        assets[QUEST_MASTER] = extend_daily_equipment_rewards(sources['questMaster'], groups, items)
    return assets, bindings, tables['pendingRoutes']


def compile_daily_quest_packages(package_paths, sources, *, previous=None):
    """Compile all physical declaration packages together using a frozen lock."""
    registry, inspections = compile_package_registry(package_paths, LIMITS, previous=previous)
    if not inspections or not registry['contents']:
        raise ValueError('at least one non-empty daily declaration package is required')
    if any(row.payloads != ('payload/declarations.json',) for row in inspections):
        raise ValueError('daily build accepts only sdk-declarations packages, not authored Pak payloads')
    if any(item['kind'] != 'daily-quest' for item in registry['contents'].values()):
        raise ValueError('this compiler supports only daily-quest registrations')
    if any(validate_daily_quest_detail(item['detail'])['objective']['type'] == AUTHOR_STAGES
           for item in registry['contents'].values()):
        raise ValueError('author-stages requires build-mixed with its owned runtime component')
    if not isinstance(sources, dict) or set(sources) != set(daily_asset_members(registry)):
        raise ValueError('daily sources must contain the stock tables and hosts required by the declarations')
    assets, bindings, pending = compile_daily_assets(registry, sources)
    return {'registry': registry, 'assets': assets, 'bindings': bindings,
            'packages': [{'modId': row.descriptor.mod_id, 'sha256': row.descriptor.artifact_sha256}
                         for row in inspections],
            'game': 'PENDING', 'pendingRoutes': [r for r in pending if r != 'PlayerKillDispatcher']}


def _plain(path):
    for component in (path, *path.parents):
        if not os.path.lexists(component):
            continue
        info = os.lstat(component)
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('linked or reparse path is not allowed: ' + str(component))


def _fingerprint(raw, expected, label):
    path = Path(os.path.abspath(raw))
    _plain(path)
    if not path.is_file():
        raise ValueError(label + ' file is missing: ' + str(path))
    actual = cooked.sha256_file(path)
    if actual != expected:
        raise ValueError(label + ' SHA-256 fingerprint does not match G2Depart 1.0.52 toolchain')
    return path


@contextmanager
def _tools(repak, gui):
    previous = cooked.REPAK, cooked.GUI
    cooked.REPAK, cooked.GUI = repak, gui
    try:
        yield
    finally:
        cooked.REPAK, cooked.GUI = previous


def _verify(member, wanted, actual):
    cooked.verify_asset_readback(wanted, actual)
    if member == MEMBERS['player']:
        cooked.verify_blueprint_structure(actual)
        from scripts import r71_ammo_shoot_bytecode as decoder
        decoder.decode(actual, cooked.function_export(actual, 'QS_day_kill_enemy_quest'))
    if member == QUEST_MASTER:
        from scripts.sdk_cooked_daily_quest_rewards import COMPLETE
        from scripts.sdk_cooked_graph_layout import audit_graph

        if not audit_graph(actual, COMPLETE)['exact']:
            raise ValueError('filtered daily reward Cooked graph failed readback')


def build_daily_quest_candidate(package_paths, *, stock_pak, output, repak_path,
                                uassetgui_path, previous_lock=None):
    """Read the pinned stock Pak and write a fresh, independently verified build.

    A failed build leaves its evidence directory in place and never modifies an
    existing deployment. Reuse receipt.registry.contentLock on subsequent builds.
    """
    dest = Path(output)
    if not dest.is_absolute() or '..' in dest.parts or os.path.lexists(dest):
        raise ValueError('output must be a fresh absolute directory')
    if not dest.parent.is_dir():
        raise ValueError('output parent must exist')
    _plain(dest.parent)
    stock = _fingerprint(stock_pak, PAK_SHA, 'stock Pak')
    repak = _fingerprint(repak_path, REPAK_SHA, 'repak')
    gui = _fingerprint(uassetgui_path, UASSET_SHA, 'UAssetGUI')
    packages = [Path(os.path.abspath(p)) for p in package_paths]
    if not packages:
        raise ValueError('at least one declaration package is required')
    for path in packages:
        _plain(path)
        if not path.is_file() or path.stat().st_size > ContainerLimits().max_total_compressed:
            raise ValueError('missing or oversized declaration package: ' + str(path))
    previous = None
    if previous_lock is not None:
        lock_path = Path(os.path.abspath(previous_lock))
        _plain(lock_path)
        if not lock_path.is_file() or lock_path.stat().st_size > 1 << 20:
            raise ValueError('previous lock must be a bounded JSON file')
        previous = json.loads(lock_path.read_bytes())
    # Validate package types and every declaration before creating output or
    # calling the asset converters. The full compiler checks the stock donors.
    registry, inspections = compile_package_registry(packages, LIMITS, previous=previous)
    if (not inspections or not registry['contents']
            or any(row.payloads != ('payload/declarations.json',) for row in inspections)
            or any(item['kind'] != 'daily-quest' for item in registry['contents'].values())):
        raise ValueError('daily build requires non-empty sdk-declarations daily-quest packages')
    for item in registry['contents'].values():
        validate_daily_quest_detail(item['detail'])
    dest.mkdir()
    snapshots = dest / 'packages'
    snapshots.mkdir()
    snapshot_paths = []
    for i, path in enumerate(packages):
        target = snapshots / f'package-{i:03d}.g2mod'
        with path.open('rb') as source, target.open('xb') as sink:
            shutil.copyfileobj(source, sink, 1 << 20)
        snapshot_paths.append(target)
    source_receipts, sources = {}, {}
    with _tools(repak, gui):
        for key, member in daily_asset_members(registry).items():
            original = dest / 'original' / member
            original.parent.mkdir(parents=True, exist_ok=True)
            hashes = {}
            for suffix in ('.uasset', '.uexp'):
                asset_path = original.with_suffix(suffix)
                pak_member = str(Path(member).with_suffix(suffix)).replace('\\', '/')
                with asset_path.open('xb') as stream:
                    stream.write(cooked.repak('get', stock, pak_member, binary=True))
                hashes[suffix] = cooked.sha256_file(asset_path)
            json_path = dest / 'json' / (key + '.json')
            sources[key] = cooked.gui_to_json(original, json_path)
            source_receipts[key] = {'member': member, 'sha256': hashes,
                                    'jsonSha256': cooked.sha256_file(json_path)}
        compiled = compile_daily_quest_packages(snapshot_paths, sources, previous=previous)
        if compiled['registry'] != registry:
            raise ValueError('package changed between validation and immutable snapshot')
        emitted = emit_cooked_batch(compiled['assets'], list(compiled['assets']), dest / 'candidate',
                                    verify_asset=_verify)
    receipt = {'schema': 'g2.daily-quest-build.v1', 'target': 'G2Depart 1.0.52 / UE4.27.2',
               'scope': 'declarative kill-hostiles with native automatic reward and native static save',
               'l1': 'PASS', 'l2CookedReadback': 'PASS', 'nativeBlueprintCompile': 'NOT RUN',
               'l3': 'PASS', 'game': 'PENDING', 'launched': False,
               'stockPakSha256': PAK_SHA, 'tools': {'repak': REPAK_SHA, 'uassetgui': UASSET_SHA},
               'sources': source_receipts, 'registry': compiled['registry'],
               'bindings': compiled['bindings'], 'packages': compiled['packages'],
               'pendingRoutes': compiled['pendingRoutes'], 'build': emitted,
               'saveCompatibility': {'requiresSameContentLock': True,
                                     'profileRemovalMigration': 'PENDING'}}
    cooked.dump_json_compact(receipt, dest / 'receipt.json')
    cooked.dump_json_compact(compiled['registry']['contentLock'], dest / 'content-lock.json')
    return {'status': 'COOKED', 'game': 'PENDING', 'launched': False,
            'receipt': str(dest / 'receipt.json'), 'contentLock': str(dest / 'content-lock.json'),
            'pak': str(dest / 'candidate/cooked_batch.pak'), 'sha256': emitted['pak']['sha256']}
