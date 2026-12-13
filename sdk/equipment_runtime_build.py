"""Compile equipment declaration packages into the accepted 1.0.52 SDK runtime."""

import argparse
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import shutil

from manager.g2mod_manager.content_packages import load_package_descriptors
from sdk.attachment_data_adapter import plan_attachment_data
from sdk.content_lock import allocate
from sdk.content_registry import compile_registry
from sdk.daily_quest_build import _fingerprint, _plain, _tools, cooked, PAK_SHA, REPAK_SHA, UASSET_SHA
from sdk.equipment_build import validate_attachment_dependencies
from sdk.talent_tree_build import LIMITS, _read_asset
from sdk.weapon_data_adapter import plan_weapon_data
from sdk.weapon_extension_sdk import ASSET_INDEX, OriginalAssets, merge_asset_operations
from scripts.sdk_compile_equipment_batch import ACTOR_NAMES, ATTACHMENT_ASSETS
from scripts.sdk_compile_weapon_batch import ALLOWED_ASSETS, LOADOUT_PATHS, PICKER_PATHS, ROUTE_FUNCTION, UI_ROOT
from scripts.sdk_cooked_equipment_actor_sync import extend_actor_attachment_sync
from scripts.sdk_cooked_equipment_attachment_routes import extend_equipment_attachment_routes
from scripts.sdk_cooked_equipment_research import (
    HATCH_DONOR, RESEARCH_DONOR, RESEARCH_ROW, extend_equipment_research, verify_research_graphs,
)
from scripts.sdk_cooked_equipment_weapon_runtime import (
    audit_weapon_runtime_routes, extend_weapon_runtime_routes, weapon_runtime_coverage,
)
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_index_routes import append_index_routes
from scripts.sdk_cooked_equipment_placement import MEMBER as PLACEMENT, extend_placement, verify_placement
from scripts.sdk_cooked_weapon_box_draft import BOX_GRAPH, PLAYER_GRAPH, PLAYER_PATH, extend_weapon_box_draft
from scripts.sdk_cooked_weapon_cards import extend_weapon_cards, verify_weapon_cards
from scripts.sdk_cooked_weapon_picker import extend_picker
from scripts.sdk_cooked_weapon_rig import extend_rig_routes
from scripts.sdk_emit_cooked_batch import emit_cooked_batch


HOST_SHA = '78e073ecb8d1844db12f4ee44a130b0ae647c63b32b8b7564c010db935451309'
HOST_ARCHIVES = {
    'example.daily-alpha': '28dd89eb21eee5e8943a68cdb2cc857526dbee41a2d09ddd54a3f54cd212f496',
    'example.daily-beta': '2838a05d3f71289930c929488a5e933cb03f955b4c4a5e598ff08f598da74958',
    'example.progression': 'd125d983334f7aad55380a166ad78333964b63ae9edea3d6b4cb06361bf7776a',
}
PARENT = 'G2_depart/Content/MP_System/Game/Blueprints/Player_char_main.uasset'
SAVE = 'G2_depart/Content/player_character_BP/00_char_bp/save/GG_save_D.uasset'
PREVIEW = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_child_Null.uasset'
RESEARCH = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/attach_box/UI_attach_box_main.uasset'
PICKER_SCROLL_DONOR = f'{UI_ROOT}/quest_box/UI_quest_day_main.uasset'
WEAPON_CARDS = (
    f'{UI_ROOT}/weapon_box/UI_weapon_box_child_gun_slot.uasset',
    f'{UI_ROOT}/weapon_select/UI_weapon_child_gun_slot.uasset',
)
# The v2 host was shipped with these example slots. Reserve them for old saves
# even when none of the former example owners is in the current profile.
LEGACY_EQUIPMENT_IDS = (
    'author.alpha.extra:attachment/second', 'author.alpha.extra:weapon/host',
    'author.alpha:attachment/first', 'author.alpha:weapon/heavy', 'author.alpha:weapon/host',
)


def _read_json(raw):
    path = Path(raw).absolute()
    _plain(path)
    return json.loads(path.read_bytes())


def _host_registry(packages, host, previous=None):
    if host['schema'] != 'g2.talent-tree-build.v1' or host['pak']['sha256'] != HOST_SHA:
        raise ValueError('equipment runtime requires the accepted v2 host')
    host_registry = host['registry']
    host_archives = {row['id']: row['artifactSha256'] for row in host_registry['resolution']['selected']}
    if host_archives != HOST_ARCHIVES:
        raise ValueError('host receipt omits or changes an inherited Mod package')
    host_lock = host_registry['contentLock']
    seed = allocate([*host_lock['slots'], *LEGACY_EQUIPMENT_IDS], LIMITS, host_lock)
    if previous is not None:
        checked = allocate(previous['slots'], LIMITS, previous)
        reservations = checked['slots'] | checked['tombstones']
        for cid, slot in (seed['slots'] | seed['tombstones']).items():
            if reservations.get(cid) != slot:
                raise ValueError(f'previous runtime lock omits or changes the reserved slot of {cid}')
        seed = checked
    descriptors, inspections = load_package_descriptors(packages)
    if any(item.payloads != ('payload/declarations.json',) for item in inspections):
        raise ValueError('equipment runtime requires SDK declaration packages')
    registry = compile_registry(descriptors, LIMITS, previous=seed)
    current = registry['contents']
    if any(current.get(cid) != record for cid, record in host_registry['contents'].items()):
        raise ValueError('inherited host registrations differ from the pinned packages')
    equipment = {cid: record for cid, record in current.items() if cid not in host_registry['contents']}
    if any(row['kind'] not in ('weapon', 'attachment') for row in equipment.values()):
        raise ValueError('new registrations must be weapons or attachments')
    if not any(row['kind'] == 'weapon' for row in equipment.values()):
        raise ValueError('equipment runtime requires at least one registered weapon')
    validate_attachment_dependencies(equipment, descriptors)
    if set(row.descriptor.artifact_sha256 for row in inspections) != {
            row['artifactSha256'] for row in registry['resolution']['selected']}:
        raise ValueError('unresolved equipment package selection')
    return registry


def _equipment_data(registry, stock, dest, *, verified_meshes=None, stock_reader=None,
                    verified_appearance=None, verified_equipped=None):
    stock_json = dest / 'stock-json'
    stock_json.mkdir()
    for key in (*ALLOWED_ASSETS, *sorted(ATTACHMENT_ASSETS)):
        spec = ASSET_INDEX[key]
        source = stock_reader(spec.path) if stock_reader else _read_asset(stock, spec.path, None, dest, 'stock')
        cooked.dump_json_compact(source, stock_json / spec.file)
    provider = OriginalAssets(stock_json)
    weapons = plan_weapon_data(registry, provider, verified_appearance=verified_appearance)
    bindings = weapons['bindings']
    attachment = plan_attachment_data(registry, bindings, provider, verified_meshes=verified_meshes,
                                      verified_equipped=verified_equipped)
    assets = {asset.path: asset.json for asset in merge_asset_operations(
        provider, [*weapons['operations'], *attachment['operations']],
        allowed_assets=set(ALLOWED_ASSETS) | ATTACHMENT_ASSETS,
    )}
    for key in ATTACHMENT_ASSETS:
        assets.setdefault(ASSET_INDEX[key].path, provider.raw_json(key))
    return assets, bindings, attachment['bindings'], weapons['donorOrdinals']


def equipment_runtime_source_paths(*, include_research):
    """Return the exact source paths for one equipment runtime compilation."""
    required = (*LOADOUT_PATHS, *WEAPON_CARDS, PARENT, SAVE, *ACTOR_NAMES, *PICKER_PATHS, PREVIEW,
                PICKER_SCROLL_DONOR, PLACEMENT)
    return (*required, RESEARCH, RESEARCH_DONOR) if include_research else required


def compile_equipment_runtime_assets(registry, data_assets, bindings, attachments, donors, sources):
    """Compile decoded equipment sources without writing assets or mutating the inputs."""
    required = set(equipment_runtime_source_paths(include_research=bool(attachments)))
    missing, extra = required - sources.keys(), sources.keys() - required
    if missing or extra:
        raise ValueError(f'equipment runtime sources differ: missing {sorted(missing)}, extra {sorted(extra)}')

    coverage = weapon_runtime_coverage(*(sources[path] for path in ACTOR_NAMES), donors)
    unsupported = {cid: coverage[binding['ordinal']] for cid, binding in bindings.items()
                   if not coverage[binding['ordinal']]['ready']}
    if unsupported:
        raise ValueError('stock donor lacks required runtime routes: ' + json.dumps(unsupported))

    assets = dict(data_assets)
    assets[PLACEMENT] = extend_placement(sources[PLACEMENT], donors)
    select_table = assets[ASSET_INDEX['gun_select'].path]
    for path in PICKER_PATHS:
        assets[path] = extend_picker(sources[path], bindings, select_table, scroll_donor=sources[PICKER_SCROLL_DONOR])
    for path in WEAPON_CARDS:
        assets[path] = extend_weapon_cards(sources[path], bindings, donors, select_table, attachments)
    row_by_ordinal = {binding['ordinal']: binding['gunDataRow'] for binding in bindings.values()}
    loadout = [
        append_index_routes(sources[path], ROUTE_FUNCTION, row_by_ordinal,
                            key_opcode='EX_ByteConst', value_opcode='EX_IntConst')
        for path in LOADOUT_PATHS
    ]
    routes = extend_equipment_attachment_routes(*loadout, sources[PARENT], sources[SAVE], bindings)
    player, ai = (extend_rig_routes(sources[path], donors) for path in ACTOR_NAMES)
    actors, actor_evidence = extend_actor_attachment_sync(
        player, ai, sources[PREVIEW], routes['fields'], bindings, dynamic_save=routes['dynamicSave'],
    )
    presentation = {key: extend_weapon_runtime_routes(actors[key], donors) for key in ('player', 'ai')}

    research_evidence = {}
    if attachments:
        research = extend_equipment_research(
            sources[RESEARCH], sources[RESEARCH_DONOR], select_table,
            assets[ASSET_INDEX['attach_select'].path], assets[ASSET_INDEX['attach_data'].path],
            hatch_donor=sources[HATCH_DONOR], attachment_bindings=attachments, weapon_bindings=bindings,
        )
        assets[RESEARCH] = research['attachBox']
        assets[RESEARCH_ROW] = research['rowWidget']
        research_evidence = research['routeEvidence']
    assets.update(zip((*LOADOUT_PATHS, PARENT, SAVE),
                      (routes[key] for key in ('weaponBox', 'weaponSelect', 'playerMain', 'dynamicSave'))))
    assets.update(zip((*ACTOR_NAMES, PREVIEW), (actors[key] for key in ('player', 'ai', 'preview'))))
    weapon_box = LOADOUT_PATHS[0]
    assets[weapon_box], assets[PLAYER_PATH] = extend_weapon_box_draft(assets[weapon_box], assets[PLAYER_PATH])
    return assets, {
        'attachmentFields': routes['fields'],
        'routeEvidence': {'menus': routes['routeEvidence'], 'save': actor_evidence, 'weapons': presentation,
                          'donorCoverage': coverage, 'research': research_evidence},
    }


def verify_equipment_runtime_asset(member, expected, actual, *, donors):
    """Verify a cooked member after serialization, including equipment graph routes."""
    cooked.verify_asset_readback(expected, actual)
    if member in PICKER_PATHS:
        from scripts.sdk_cooked_weapon_scroll import verify_picker_scroll
        verify_picker_scroll(actual, 6)
        slots = cooked.property_value(cooked.named_export(actual, 'VerticalBox_88'), 'Slots')
        if len(slots) > 6:
            for ref in slots:
                size = cooked.property_value(actual['Exports'][ref['Value']-1], 'Size')
                if not any(p['Name'] == 'SizeRule' and p.get('EnumValue') == 'ESlateSizeRule::Automatic'
                           for p in size):
                    raise ValueError('primary picker row could collapse in scroll viewport')
    if member in equipment_runtime_source_paths(include_research=True):
        cooked.verify_blueprint_structure(actual)
    draft_graph = {LOADOUT_PATHS[0]: BOX_GRAPH, PLAYER_PATH: PLAYER_GRAPH}.get(member)
    if draft_graph is not None and not audit_graph(actual, draft_graph)['exact']:
        raise ValueError(f'{member}: invalid native weapon box draft graph')
    if member == RESEARCH:
        verify_research_graphs(actual)
    if member in WEAPON_CARDS:
        verify_weapon_cards(actual)
    if member == PLACEMENT:
        verify_placement(actual, donors)
    if member in ACTOR_NAMES:
        audit_weapon_runtime_routes(actual, donors)
    key = {ACTOR_NAMES[0]: 'player', ACTOR_NAMES[1]: 'ai', PREVIEW: 'preview'}.get(member)
    if key:
        functions = ['ExecuteUbergraph_' + Path(member).stem]
        if key == 'preview':
            functions.append('Get Other Player Attach To AI Atatch')
        if key == 'ai':
            functions.append('check_character_gun_3')
        if not all(audit_graph(actual, fn)['exact'] for fn in functions):
            raise ValueError(f'{key}: attachment bank readback graph failed')


def _pair_members(manifest):
    return {entry['path']: entry['sha256'] for entry in manifest['members']}


def build_equipment_runtime_candidate(packages, *, stock_pak, host_receipt, repak_path,
                                      uassetgui_path, output, previous_lock=None):
    """Produce one verified isolated candidate from third-party equipment declarations."""
    dest = Path(output)
    _plain(dest)
    if not dest.is_absolute() or dest.exists() or '..' in dest.parts or not dest.parent.is_dir():
        raise ValueError('output needs a fresh absolute path under an existing directory')
    paths = [Path(path).absolute() for path in packages]
    for path in paths:
        _plain(path)
    host = _read_json(host_receipt)
    previous = _read_json(previous_lock) if previous_lock is not None else None
    registry = _host_registry(paths, host, previous=previous)
    foundation = _fingerprint(host['pak']['path'], HOST_SHA, 'accepted SDK host')
    stock = _fingerprint(stock_pak, PAK_SHA, 'stock Pak')
    repak = _fingerprint(repak_path, REPAK_SHA, 'repak')
    gui = _fingerprint(uassetgui_path, UASSET_SHA, 'UAssetGUI')
    dest.mkdir()
    with _tools(repak, gui):
        staging = dest / 'staging'
        cooked.repak('unpack', foundation, '--output', staging, '--quiet')
        baseline = {path.relative_to(staging).as_posix(): cooked.sha256_file(path)
                    for path in staging.rglob('*') if path.is_file()}
        if baseline != _pair_members(host) or len(baseline) != 108:
            raise ValueError('inherited host members differ from their accepted receipt')
        data_assets, bindings, attachments, donors = _equipment_data(registry, stock, dest)
        from scripts.sdk_cooked_equipment_host import LOADOUT_ROUTE, RIG_ROUTE, restore_host_equipment_routes

        host_paths = (*LOADOUT_PATHS, PARENT, SAVE, *ACTOR_NAMES)
        sources = {path: _read_asset(None, path, staging, dest, 'host') for path in host_paths}
        for path in LOADOUT_PATHS:
            sources[path] = restore_host_equipment_routes(sources[path], LOADOUT_ROUTE)
        for path in ACTOR_NAMES:
            sources[path] = restore_host_equipment_routes(sources[path], RIG_ROUTE)
        for path in equipment_runtime_source_paths(include_research=bool(attachments)):
            if path not in sources:
                sources[path] = _read_asset(stock, path, None, dest, 'stock')
        assets, evidence = compile_equipment_runtime_assets(
            registry, data_assets, bindings, attachments, donors, sources,
        )
        increment = emit_cooked_batch(
            assets, assets, dest / 'increment',
            verify_asset=partial(verify_equipment_runtime_asset, donors=donors),
        )
        replacements = _pair_members(increment)
        for name in replacements:
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dest / 'increment/staging' / name, target)
        expected = baseline | replacements
        pak = dest / 'G2SDK_EquipmentRuntime_P.pak'
        cooked.repak('pack', staging, pak, '--version', 'V11', '--compression', 'Zlib')
        names = cooked.repak('list', pak).splitlines()
        if sorted(names) != sorted(expected) or 'mount point: ../../../' not in cooked.repak('info', pak).splitlines():
            raise ValueError('fusion member list or mount point does not match')
        for name in names:
            if sha256(cooked.repak('get', pak, name, binary=True)).hexdigest() != expected[name]:
                raise ValueError(f'fusion hash differs: {name}')
    report = {
        'schema': 'g2.equipment-runtime-build.v1', 'deployable': True, 'scope': 'ISOLATED_EQUIPMENT_DECLARATIONS',
        'runtimeSha256': HOST_SHA, 'pak': {'path': str(pak), 'sha256': cooked.sha256_file(pak), 'mount': '../../../'},
        'members': [{'path': name, 'sha256': expected[name]} for name in names],
        'preservedMembers': len(baseline.keys() - replacements.keys()), 'overlaidMembers': sorted(replacements),
        'registry': registry, 'weaponBindings': bindings, 'attachmentBindings': attachments,
        'donors': donors, **evidence,
        'l2CookedReadback': 'PASS', 'nativeBlueprintCompile': 'NOT RUN', 'l3': 'PASS', 'game': 'PENDING',
    }
    cooked.dump_json_compact(report, dest / 'receipt.json')
    cooked.dump_json_compact(registry['contentLock'], dest / 'content-lock.json')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', nargs='+')
    parser.add_argument('--stock-pak', required=True)
    parser.add_argument('--host-receipt', required=True)
    parser.add_argument('--repak', required=True)
    parser.add_argument('--uassetgui', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--previous-lock')
    args = parser.parse_args()
    try:
        report = build_equipment_runtime_candidate(
            args.packages, stock_pak=args.stock_pak, host_receipt=args.host_receipt,
            repak_path=args.repak, uassetgui_path=args.uassetgui, output=args.output, previous_lock=args.previous_lock,
        )
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(2, f'equipment runtime build: {exc}\n')
    print(json.dumps({'pak': report['pak'], 'members': len(report['members']),
                      'receipt': str(Path(args.output) / 'receipt.json'), 'game': report['game']}))


if __name__ == '__main__':
    main()
