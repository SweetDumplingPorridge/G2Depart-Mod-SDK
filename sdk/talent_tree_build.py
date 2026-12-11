"""Public declaration build for independent passive trees on the v6 SDK host."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil

from manager.g2mod_manager.content_packages import compile_package_registry
from sdk.content_lock import WORLD_STATE_LIMIT, allocate
from sdk.daily_quest_build import _fingerprint, _plain, _tools, cooked, PAK_SHA, REPAK_SHA, UASSET_SHA
from sdk.talent_data_adapter import compile_talent_table
from sdk.weapon_extension_sdk import _sync_namemap
from sdk.weapon_id_allocator import key, rows
from scripts.sdk_character_action_audit import audit_player_asset
from scripts.sdk_cooked_independent_talent_learning import extend_independent_talent_learning
from scripts.sdk_cooked_talent_predicates import QUERY, QUEST_QUERY
from scripts.sdk_cooked_talent_achievement import QUERY_NAME
from scripts.sdk_emit_cooked_batch import emit_cooked_batch


HOST_SHA = '4c8eb2f394aca8554e32fdae00b32397baeedad0e6d2e4aa69b21e4d83621d3e'
LIMITS = {'character': 4, 'weapon': 32, 'attachment': 32, 'talent': 4096,
          'daily-quest': 3999, 'talent-tree': 249, 'world-state': WORLD_STATE_LIMIT}
DAILY_PACKAGES = {
    'example.daily-alpha': '28dd89eb21eee5e8943a68cdb2cc857526dbee41a2d09ddd54a3f54cd212f496',
    'example.daily-beta': '2838a05d3f71289930c929488a5e933cb03f955b4c4a5e598ff08f598da74958',
}
HOST_SLOTS = {
    'mod.alpha:talent/starter': 1,
    'mod.beta:talent/follow': 2,
    'example.daily-alpha:daily-quest/patrol': 1,
    'example.daily-alpha:daily-quest/supply': 2,
    'example.daily-beta:daily-quest/patrol': 3,
}

TABLE = 'G2_depart/Content/player_character_BP/00_char_bp/skill_table/table/table_spell_data.uasset'
CLASS_ENUM = 'G2_depart/Content/player_character_BP/00_char_bp/skill_table/spell_class_Enum.uasset'
GAIN_ENUM = 'G2_depart/Content/player_character_BP/00_char_bp/skill_table/spell_gain_type_Enum.uasset'
PLAYER = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child.uasset'
WIDGET = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_main_button/L4/UI_child_L4_main.uasset'
TOOLTIP = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_main_button/L4/UI_child_Hovered_S_perk_info.uasset'
DONOR = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/quest_box/UI_quest_day_main.uasset'


def _registry(packages, previous):
    seed = allocate(HOST_SLOTS, LIMITS, previous)
    if seed['slots'] != HOST_SLOTS:
        raise ValueError('previous lock conflicts with the frozen SDK host IDs')
    registry, inspections = compile_package_registry(packages, LIMITS, previous=seed)
    if not inspections or any(row.payloads != ('payload/declarations.json',) for row in inspections):
        raise ValueError('talent build requires SDK declaration packages')
    daily = {}
    for cid, info in registry['contents'].items():
        if info['kind'] == 'daily-quest':
            owner = info['provenance']['modId']
            if (cid not in HOST_SLOTS or
                    DAILY_PACKAGES.get(owner) != info['provenance']['artifactSha256']):
                raise ValueError(f'daily quest package is outside the pinned SDK host: {cid}')
            daily[cid] = 6000 + HOST_SLOTS[cid]
        elif cid in HOST_SLOTS or info['kind'] not in ('talent-tree', 'talent'):
            raise ValueError(f'unsupported or reserved registration in talent build: {cid}')
    nodes = [info for info in registry['contents'].values() if info['kind'] == 'talent']
    if not nodes:
        raise ValueError('talent build requires at least one registered talent')
    return registry, inspections, daily


def _read_asset(pak, member, foundation, output, label, *, overlay=None):
    root = output / 'source' / label
    path = root / member
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ('.uasset', '.uexp'):
        target = path.with_suffix(suffix)
        name = str(Path(member).with_suffix(suffix)).replace('\\', '/')
        if overlay is not None and overlay.extract(name, root):
            continue
        data = (foundation / name).read_bytes() if foundation else cooked.repak('get', pak, name, binary=True)
        target.write_bytes(data)
    return cooked.gui_to_json(path, output / 'source' / label / (path.name + '.json'))


def _merge_table(stock, foundation, generated):
    base = deepcopy(foundation)
    entries = rows(base)
    existing = {key(row['Name']): row for row in entries}
    original = {key(row['Name']): row for row in rows(stock)}
    if set(existing) - set(original) != {'124', '125'} or any(existing.get(k) != v for k, v in original.items()):
        raise ValueError('SDK host changed original talent table rows')
    added = rows(generated)[len(original):]
    if any(key(row['Name']) in existing for row in added):
        raise ValueError('new talent overlaps SDK host rows')
    entries.extend(deepcopy(added))
    _sync_namemap(base)
    return base


def _verify(member, expected, actual):
    cooked.verify_asset_readback(expected, actual)
    if member in (PLAYER, WIDGET, TOOLTIP):
        cooked.verify_blueprint_structure(actual)
        if member == PLAYER:
            for name in ('ExecuteUbergraph_Player_BP_Child', QUERY, QUEST_QUERY, QUERY_NAME):
                if any(e['ObjectName'] == name for e in actual['Exports']):
                    evidence = audit_player_asset(actual, name)
                    if not evidence['exact']:
                        raise ValueError(f"{name} readback audit failed: {evidence['unresolved'][:3]}")
        if member == TOOLTIP and not audit_player_asset(actual, 'update_info')['exact']:
            raise ValueError('talent tooltip readback audit failed')
        if member == WIDGET and any(e['ObjectName'] == 'G2SDKOpenTalentSection' for e in actual['Exports']):
            if not audit_player_asset(actual, 'G2SDKOpenTalentSection')['exact']:
                raise ValueError('talent section navigation readback audit failed')


def compile_talent_assets(registry, sources, daily_ids, *, inherited_table=None, entry_shortcut=False,
                          verified_icons=None):
    """Compile independent-tree edits against the effective Player and menu assets."""
    from scripts.sdk_cooked_independent_talent_ui import extend_independent_talent_ui
    from scripts.sdk_cooked_independent_talent_tooltip import extend_independent_talent_tooltip

    data = compile_talent_table(registry, sources[TABLE], sources[CLASS_ENUM], sources[GAIN_ENUM],
                                verified_icons=verified_icons)
    trees = {cid: dict(binding, name=registry['contents'][cid]['detail']['name'])
             for cid, binding in data['treeBindings'].items()}
    talents, stock = {}, {}
    for cid, row in data['bindings'].items():
        detail = registry['contents'][cid]['detail']
        category = detail['category']
        if category in trees:
            target, ordinal = talents, trees[category]['ordinal']
        elif category in data['stockCategories']:
            target, ordinal = stock, data['stockCategories'][category]
        else:
            raise ValueError(f'{cid}: category has no native passive talent lane')
        if detail['cost'] != 1:
            raise ValueError('retail learning requires one skill point per rank')
        required = detail['requires']
        target[row] = (detail['floor'], ordinal, detail['maxLevel'],
                       data['bindings'][required['id']] if required else 0,
                       required['level'] if required else 0)
    if not talents and not stock:
        raise ValueError('runtime build requires at least one registered talent')

    table = data['table'] if inherited_table is None else _merge_table(
        sources[TABLE], inherited_table, data['table']
    )
    assets = {
        TABLE: table,
        WIDGET: extend_independent_talent_ui(sources[WIDGET], sources[DONOR], trees, talents,
                                            stock_talents=stock, icons=data['icons']),
    }
    if trees:
        assets[CLASS_ENUM] = data['classEnum']
        assets[PLAYER] = extend_independent_talent_learning(
            sources[PLAYER], tuple(tree['ordinal'] for tree in trees.values()),
            unlock_rules=data['unlockRules'], daily_ids=daily_ids,
            condition_providers=data['conditionProviders'])
        assets[TOOLTIP] = extend_independent_talent_tooltip(sources[TOOLTIP], trees)
    if entry_shortcut and talents:
        from scripts.sdk_cooked_independent_talent_entry import add_talent_entry
        assets[WIDGET] = add_talent_entry(assets[WIDGET])
    return assets, {'trees': trees, 'talents': data['bindings'], 'icons': verified_icons or {},
                    'unlockRules': data['unlockRules'],
                    'conditionProviders': data['conditionProviders'],
                    'stockRows': {row: entry[1] for row, entry in stock.items()}}


def build_talent_tree_candidate(packages, *, stock_pak, runtime_pak, repak_path,
                               uassetgui_path, output, previous_lock=None, entry_shortcut=False):
    """Build one fused Pak from SDK .g2mod packages and a verified runtime host."""
    dest = Path(output)
    _plain(dest)
    if not dest.is_absolute() or dest.exists() or not dest.parent.is_dir() or '..' in dest.parts:
        raise ValueError('output needs a fresh absolute path under an existing directory')
    package_paths = [Path(p).absolute() for p in packages]
    for path in package_paths:
        _plain(path)
    previous = None
    if previous_lock:
        lock = Path(previous_lock).absolute()
        _plain(lock)
        if lock.stat().st_size > 1 << 20:
            raise ValueError('previous lock must be a bounded JSON file')
        previous = json.loads(lock.read_bytes())
    registry, inspections, daily_ids = _registry(package_paths, previous)
    runtime = _fingerprint(runtime_pak, HOST_SHA, 'SDK runtime Pak')
    stock = _fingerprint(stock_pak, PAK_SHA, 'stock Pak')
    repak = _fingerprint(repak_path, REPAK_SHA, 'repak')
    gui = _fingerprint(uassetgui_path, UASSET_SHA, 'UAssetGUI')
    dest.mkdir()
    with _tools(repak, gui):
        staging = dest / 'staging'
        cooked.repak('unpack', runtime, '--output', staging, '--quiet')
        baseline = {p.relative_to(staging).as_posix(): cooked.sha256_file(p)
                    for p in staging.rglob('*') if p.is_file()}
        if len(baseline) != 104 or set(baseline) != set(cooked.repak('list', runtime).splitlines()):
            raise ValueError('unexpected SDK host archive members')
        stock_table, class_enum, gain_enum, donor, tooltip = (
            _read_asset(stock, member, None, dest, 'stock')
            for member in (TABLE, CLASS_ENUM, GAIN_ENUM, DONOR, TOOLTIP)
        )
        base_table, player, widget = (
            _read_asset(None, member, staging, dest, 'sdk-host')
            for member in (TABLE, PLAYER, WIDGET)
        )
        assets, evidence = compile_talent_assets(
            registry, {TABLE: stock_table, CLASS_ENUM: class_enum, GAIN_ENUM: gain_enum,
                       DONOR: donor, TOOLTIP: tooltip, PLAYER: player, WIDGET: widget},
            daily_ids, inherited_table=base_table, entry_shortcut=entry_shortcut,
        )
        increment = emit_cooked_batch(assets, assets, dest / 'increment', verify_asset=_verify)
        replacements = {item['path']: item['sha256'] for item in increment['members']}
        for name in replacements:
            shutil.copyfile(dest / 'increment/staging' / name, staging / name)
        expected = baseline | replacements
        for name, digest in expected.items():
            if cooked.sha256_file(staging / name) != digest:
                raise ValueError(f'staged fusion member changed: {name}')
        pak = dest / 'G2SDK_TalentTrees_P.pak'
        cooked.repak('pack', staging, pak, '--version', 'V11', '--compression', 'Zlib')
        names = cooked.repak('list', pak).splitlines()
        if sorted(names) != sorted(expected):
            raise ValueError('fusion member listing does not match source overlays')
        from hashlib import sha256
        for name in names:
            if sha256(cooked.repak('get', pak, name, binary=True)).hexdigest() != expected[name]:
                raise ValueError(f'fusion readback mismatch: {name}')
    receipt = {
        'schema': 'g2.talent-tree-build.v1', 'runtimeSha256': HOST_SHA,
        'pak': {'path': str(pak), 'sha256': cooked.sha256_file(pak), 'mount': '../../../'},
        'members': [{'path': k, 'sha256': v} for k, v in sorted(expected.items())],
        'preservedMembers': len(set(baseline) - set(replacements)),
        'replacedMembers': sorted(replacements),
        'registry': registry, **evidence,
        'dailyBindings': daily_ids, 'packages': [row.descriptor.artifact_sha256 for row in inspections],
        'entryShortcut': entry_shortcut,
        'l2CookedReadback': 'PASS', 'nativeBlueprintCompile': 'NOT RUN',
        'l3': 'PASS', 'game': 'PENDING',
    }
    cooked.dump_json_compact(receipt, dest / 'receipt.json')
    cooked.dump_json_compact(registry['contentLock'], dest / 'content-lock.json')
    return {'status': 'COOKED', 'game': 'PENDING', 'pak': str(pak),
            'sha256': receipt['pak']['sha256'], 'receipt': str(dest / 'receipt.json'),
            'contentLock': str(dest / 'content-lock.json')}
