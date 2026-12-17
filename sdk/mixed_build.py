"""Compose SDK adapters that update the same effective runtime assets."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
from uuid import uuid4
import zlib

from .daily_quest_build import MEMBERS, QUEST_MASTER, compile_daily_assets, daily_asset_members
from .daily_quest_data_adapter import AUTHOR_STAGES, validate_daily_quest_detail
from .talent_tree_build import (
    CLASS_ENUM, DONOR, GAIN_ENUM, PLAYER, TABLE, TOOLTIP, WIDGET, compile_talent_assets,
)

QUEST_TALENT_SOURCES = frozenset((*MEMBERS.values(), TABLE, CLASS_ENUM, GAIN_ENUM, DONOR, TOOLTIP, WIDGET))
DYNAMIC_SAVE = 'G2_depart/Content/player_character_BP/00_char_bp/save/GG_save_D.uasset'


def read_cached_stock_asset(root, toolchain, member, decode):
    """Reuse a locally generated stock decode for this exact toolchain and member."""
    from .daily_quest_build import _plain

    identity = ['g2.stock-decode.v1', *toolchain, member]
    key = hashlib.sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()
    entry = root / f'{key}.json.gz'

    def load():
        _plain(entry)
        try:
            with gzip.open(entry, 'rt', encoding='utf-8') as stream:
                data = json.load(stream)
        except (OSError, EOFError, ValueError, zlib.error):
            return None
        if isinstance(data, dict) and data.get('identity') == identity:
            asset = data.get('asset')
            if isinstance(asset, dict) and isinstance(asset.get('Exports'), list):
                return asset
        return None

    asset = load()
    if asset is not None:
        return asset

    asset = decode()
    pending = root / f'{key}-{uuid4().hex}.tmp'
    try:
        with gzip.open(pending, 'xt', encoding='utf-8', compresslevel=1) as stream:
            json.dump({'identity': identity, 'asset': asset}, stream,
                      ensure_ascii=False, separators=(',', ':'))
        try:
            pending.replace(entry)
        except PermissionError:
            # Another builder can publish and open this entry before our rename.
            if load() is None:
                raise
    finally:
        pending.unlink(missing_ok=True)
    return asset


def compile_quest_talent_assets(registry, sources, *, verified_icons=None):
    """Apply active quest and talent declarations with one canonical registry."""
    kinds = {record['kind'] for record in registry['contents'].values()}
    assets, evidence, daily_ids = {}, {}, {}
    if 'daily-quest' in kinds:
        daily_sources = {key: sources[member] for key, member in daily_asset_members(registry).items()}
        daily_assets, evidence['daily'], _ = compile_daily_assets(registry, daily_sources)
        assets.update(daily_assets)
        daily_ids = {cid: binding['runtimeId'] for cid, binding in evidence['daily'].items()}
    if kinds & {'talent-tree', 'talent'}:
        talents, evidence['talent'] = compile_talent_assets(registry, {**sources, **assets}, daily_ids,
                                                            verified_icons=verified_icons)
        assets.update(talents)
    return assets, evidence


def build_mixed_candidate(packages, *, stock_pak, output, repak_path, uassetgui_path,
                          previous_lock=None, save_infrastructure=False, stock_cache=None,
                          official_patch_pak=None, unrealpak_path=None):
    """Build declarations and namespaced author assets into one runtime Pak."""
    from manager.g2mod_manager.content_packages import load_package_descriptors
    from manager.g2mod_manager.pak import Repak
    from scripts.sdk_emit_cooked_batch import emit_cooked_batch
    from .author_doctor import OFFICIAL_PATCH_REL, TARGET_GAME_VERSION, VERIFIED_BUILD_GAME_VERSION
    from .content_registry import compile_registry
    from .daily_quest_build import (
        PAK_SHA, REPAK_SHA, UASSET_SHA, _fingerprint, _plain, _tools, cooked,
        _verify as verify_daily,
    )
    from .equipment_build import validate_attachment_dependencies
    from .mixed_owned_assets import DECLARATION_PAYLOAD, OWNED_PAYLOAD, prepare_owned_assets
    from .platform_sdk import Profile
    from .stock_overlay import OfficialStockOverlay
    from .runtime import (
        WORLD_STATE_LOADED, bind_world_state, component_declarations, runtime_component_bindings, runtime_event_bindings,
        CHARACTER_ACTION_STATE, CHARACTER_DOT_CLEANSE, CHARACTER_LOCOMOTION_INPUT, CHARACTER_MOVEMENT_SPEED,
        CHARACTER_RECOVERY, CHARACTER_ROLL_REQUEST,
        DAILY_STAGE, RESEARCH_REQUEST, SPRINT_HEALTH_RATIO,
        STAMINA_COST, STAMINA_RECOVERY_DELAY,
        WEAPON_CAN_FIRE, WEAPON_FIRE_ON_RELEASE, WEAPON_RELOAD_COMMITTED, WEAPON_RELOAD_STARTED,
        runtime_character_event_bindings, runtime_character_skill_bindings,
        runtime_daily_lifecycle_bindings, runtime_talent_level_bindings, runtime_weapon_event_bindings,
        runtime_weapon_trace_bindings,
    )
    from .talent_tree_build import LIMITS, _read_asset, _verify as verify_talent

    dest = Path(output)
    _plain(dest)
    if not dest.is_absolute() or dest.exists() or not dest.parent.is_dir() or '..' in dest.parts:
        raise ValueError('output needs a fresh absolute path under an existing directory')
    official_patch = Path(stock_pak).with_name(OFFICIAL_PATCH_REL.name)
    if official_patch_pak is None and (official_patch.exists() or official_patch.is_symlink()):
        official_patch_pak = official_patch
    if official_patch_pak is not None and unrealpak_path is None:
        raise ValueError('official 1.0.54 overlay detected; supply its UE4.27.2 UnrealPak with --unrealpak')
    if unrealpak_path is not None and official_patch_pak is None:
        raise ValueError('--unrealpak requires the official 1.0.54 patch Pak')
    game_version = TARGET_GAME_VERSION if official_patch_pak is not None else VERIFIED_BUILD_GAME_VERSION
    paths = [Path(package).absolute() for package in packages]
    for path in paths:
        _plain(path)
    previous = None
    if previous_lock is not None:
        lock_path = Path(previous_lock).absolute()
        _plain(lock_path)
        if lock_path.stat().st_size > 1 << 20:
            raise ValueError('previous lock must be a bounded JSON file')
        previous = json.loads(lock_path.read_bytes())
    descriptors, inspections = load_package_descriptors(paths)
    if not inspections or any(item.payloads not in ((DECLARATION_PAYLOAD,), (OWNED_PAYLOAD,))
                              for item in inspections):
        raise ValueError('mixed build requires SDK declarations or packaged owned assets')
    has_owned = any(item.payloads == (OWNED_PAYLOAD,) for item in inspections)
    registry = compile_registry(descriptors, LIMITS, profile=Profile(game_version=game_version), previous=previous)
    contents = registry['contents']
    if (not contents and not has_owned) or set(registry['resolution']['resolvedOrder']) != {
        item.descriptor.mod_id for item in inspections
    }:
        raise ValueError('mixed build requires a complete, non-empty package selection')
    from .mesh_materials import collect_materials, prepare_materials, verify_materials
    declarations = collect_materials(contents)
    kinds = {item['kind'] for item in contents.values()}
    validate_attachment_dependencies(contents, descriptors)
    if 'character' in kinds:
        from .character_stock_build import CHARACTER_SOURCES, compile_stock_character_assets, _profiles
        _profiles(registry)
    for item in contents.values():
        if item['kind'] == 'daily-quest':
            validate_daily_quest_detail(item['detail'])
    stock = _fingerprint(stock_pak, PAK_SHA, 'stock Pak')
    repak = _fingerprint(repak_path, REPAK_SHA, 'repak')
    gui = _fingerprint(uassetgui_path, UASSET_SHA, 'UAssetGUI')
    overlay = OfficialStockOverlay(official_patch_pak, unrealpak_path) if official_patch_pak is not None else None
    toolchain = {'stockPak': PAK_SHA, 'repak': REPAK_SHA, 'uassetgui': UASSET_SHA}
    if overlay is not None:
        toolchain.update(officialPatchPak=overlay.sha256, unrealpak=overlay.tool_sha256)
    cache_root = None
    if stock_cache is not None:
        cache_root = Path(stock_cache).absolute()
        _plain(cache_root)
        cache_root = cache_root.resolve()
        resolved_dest = dest.resolve()
        if cache_root.is_relative_to(resolved_dest) or resolved_dest.is_relative_to(cache_root):
            raise ValueError('stock cache and output must be separate paths')
        cache_root.mkdir(parents=True, exist_ok=True)

    dest.mkdir()
    with _tools(repak, gui):
        paths_by_owner = {descriptor.mod_id: path for descriptor, path in zip(descriptors, paths)}
        owned = prepare_owned_assets(Repak(repak), (
            (paths_by_owner[item.descriptor.mod_id], item) for item in inspections
        ), stock, dest / 'owned-inputs', **({'official_members': overlay.entries} if overlay else {}))
        from .visual_audit import audit_visuals
        visual_warnings = audit_visuals(registry)
        stock_assets, effective, bindings = {}, {}, {}

        def read_stock(member):
            source = overlay if overlay is not None and overlay.covers(member) else None

            def decode():
                if source is None:
                    return _read_asset(stock, member, None, dest, 'stock')
                return _read_asset(stock, member, None, dest, 'stock', overlay=source)

            if cache_root is None:
                return decode()
            identity = (PAK_SHA, REPAK_SHA, UASSET_SHA)
            if source is not None:
                identity += (source.sha256, source.tool_sha256)
            return read_cached_stock_asset(cache_root, identity, member, decode)

        def read_sources(members):
            missing = sorted(set(members) - stock_assets.keys() - effective.keys())
            with ThreadPoolExecutor(max_workers=4) as workers:
                extracted = workers.map(read_stock, missing)
                stock_assets.update(zip(missing, extracted))
            return {member: effective[member] if member in effective else stock_assets[member]
                    for member in members}

        character_members = set()
        if 'character' in kinds:
            from .character_stock_build import character_presentation_requests
            from .owned_presentation import verify_owned_objects
            rigs = {}
            verified = verify_owned_objects(
                character_presentation_requests(registry), owned,
                lambda pak, member, owner: _read_asset(pak, member, None, dest, 'role-presentation-' + owner),
                rig_report=rigs, visual_warnings=visual_warnings,
                arm_sockets={cid: item['detail']['firstPersonArms']['equipmentSocket']
                             for cid, item in registry['contents'].items()
                             if item['kind'] == 'character'
                             and 'equipmentSocket' in item['detail'].get('firstPersonArms', {})},
                anchors={cid: item['detail']['firstPersonAnchor'] for cid, item in registry['contents'].items()
                         if item['kind'] == 'character' and 'firstPersonAnchor' in item['detail']},
            )
            assets, bindings['character'] = compile_stock_character_assets(
                registry, read_sources(CHARACTER_SOURCES), verified_assets=verified,
            )
            if rigs:
                bindings['character']['rigs'] = rigs
            character_members.update(assets)
            effective.update(assets)

        save_members = set()
        if save_infrastructure:
            from .save_infrastructure_build import MAP_TABLE, SOURCES, compile_preview_locations, compile_save_menu, transport

            save_sources = read_sources(SOURCES)
            menu_assets = compile_save_menu(save_sources)
            effective.update(menu_assets)
            save_members.update(menu_assets)
            effective[PLAYER] = transport.patch_player_startup(read_sources([PLAYER])[PLAYER])
            bindings['savePreviewLocations'] = compile_preview_locations(save_sources[MAP_TABLE])

        if kinds & {'daily-quest', 'talent', 'talent-tree'}:
            from .talent_data_adapter import talent_icon_assets, verify_talent_icon

            verified_icons, decoded_icons = {}, set()
            for cid, (path, header, owner) in talent_icon_assets(registry).items():
                side = header.removesuffix('.uasset') + '.uexp'
                if any(member not in owned or owned[member][2] != owner for member in (header, side)):
                    raise ValueError(f'{cid}: talent icon requires a cooked Texture2D in its owning Mod')
                if path not in decoded_icons:
                    icon_asset = _read_asset(owned[header][0], header, None, dest, 'talent-icon-' + owner)
                    verify_talent_icon(icon_asset, path)
                    decoded_icons.add(path)
                verified_icons[cid] = path
            sources = set()
            if 'daily-quest' in kinds:
                sources.update(daily_asset_members(registry).values())
            if kinds & {'talent', 'talent-tree'}:
                sources.update((CLASS_ENUM, DONOR, GAIN_ENUM, PLAYER, TABLE, TOOLTIP, WIDGET))
            assets, evidence = compile_quest_talent_assets(registry, read_sources(sources),
                                                          verified_icons=verified_icons)
            bindings.update(evidence)
            effective.update(assets)

        donors, weapon_presentation = {}, {}
        if 'weapon' in kinds:
            from .attachment_presentation import compile_equipped_attachments, equipped_mesh_requests
            from .attachment_display import (
                DISPLAY_TABLE, compile_display_table, display_mesh_assets, verify_display_mesh,
            )
            from .equipment_runtime_build import (
                _equipment_data, compile_equipment_runtime_assets, equipment_runtime_source_paths,
                verify_equipment_runtime_asset,
            )
            from .owned_presentation import verify_owned_objects
            from .weapon_extension_sdk import ASSET_INDEX
            from .weapon_presentation import (
                compile_weapon_presentations, verify_weapon_presentation, weapon_presentation_requests,
            )
            display_meshes, decoded_meshes = {}, set()
            for cid, (path, header, owner) in display_mesh_assets(registry).items():
                side = header.removesuffix('.uasset') + '.uexp'
                if any(member not in owned or owned[member][2] != owner for member in (header, side)):
                    raise ValueError(f'{cid}: displayMesh requires a cooked StaticMesh in its owning Mod')
                if path not in decoded_meshes:
                    mesh = _read_asset(owned[header][0], header, None, dest, 'attachment-display-' + owner)
                    verify_display_mesh(mesh, path)
                    decoded_meshes.add(path)
                display_meshes[cid] = path
            verified_appearance = verify_owned_objects(
                weapon_presentation_requests(registry), owned,
                lambda pak, member, owner: _read_asset(pak, member, None, dest, 'weapon-presentation-' + owner),
                visual_warnings=visual_warnings,
            )
            verified_equipped = verify_owned_objects(
                equipped_mesh_requests(registry), owned,
                lambda pak, member, owner: _read_asset(pak, member, None, dest, 'equipped-attachment-' + owner),
                visual_warnings=visual_warnings,
            )
            data, weapons, attachments, donors = _equipment_data(
                registry, stock, dest, verified_meshes=display_meshes, stock_reader=read_stock,
                verified_appearance=verified_appearance,
                verified_equipped=verified_equipped,
            )
            generated, presentation = compile_weapon_presentations(
                registry, weapons, data[ASSET_INDEX['gun_data'].path], verified_appearance, read_stock,
            )
            equipped, equipped_evidence = compile_equipped_attachments(
                registry, attachments, data[ASSET_INDEX['attach_data'].path], verified_equipped, read_stock,
            )
            weapon_presentation = {item['member']: item for item in (*presentation.values(), *equipped_evidence.values())}
            sources = read_sources(equipment_runtime_source_paths(include_research=bool(attachments)))
            assets, evidence = compile_equipment_runtime_assets(registry, data, weapons, attachments, donors, sources)
            if presentation:
                evidence['presentation'] = presentation
                assets.update(generated)
            if equipped_evidence:
                evidence['equippedAttachments'] = equipped_evidence
                assets.update(equipped)
            if display_meshes:
                assets[DISPLAY_TABLE] = compile_display_table(read_sources([DISPLAY_TABLE])[DISPLAY_TABLE],
                                                             registry, attachments, display_meshes)
                evidence['displayMeshes'] = display_meshes
            effective.update(assets)
            bindings['equipment'] = {'weapons': weapons, 'attachments': attachments, **evidence}

        from scripts.sdk_cooked_runtime_components import (
            TARGETS, extend_runtime_components, verify_component_class, verify_runtime_components,
        )
        from scripts.sdk_cooked_runtime_events import (
            FIRE_BINDINGS, extend_fire_input_events, verify_component_events,
        )
        from scripts.sdk_cooked_runtime_damage_events import (
            DAMAGE, DOT_AUTHORIZATION, ENEMY, PAWNS, extend_damage_before_events, extend_dot_authorization,
            extend_kill_confirmed_events,
        )
        from scripts.sdk_cooked_runtime_damage_projection import EVENT as DAMAGE_SETTLEMENT, extend_damage_projection
        from scripts.sdk_cooked_runtime_consumable_events import (
            EVENT as CONSUMABLE_EFFECT, extend_consumable_effect_events,
        )
        from scripts.sdk_cooked_runtime_recovery import TICK as RECOVERY_TICK, extend_recovery_requests
        from scripts.sdk_cooked_research_requests import TICK as RESEARCH_TICK, extend_research_requests
        from scripts.sdk_cooked_sprint_health import extend_sprint_health
        from scripts.sdk_cooked_stamina_cost import extend_stamina_cost
        from scripts.sdk_cooked_stamina_recovery_delay import extend_stamina_recovery_delay
        from scripts.sdk_cooked_talent_level_events import PUBLISH as TALENT_LEVEL_PUBLISH, extend_talent_level_events
        from scripts.sdk_cooked_runtime_state import (
            FIELD as WORLD_STATE_FIELD, extend_runtime_world_state, verify_world_state_graphs,
        )
        from scripts.sdk_cooked_runtime_weapon_trace import (
            extend_weapon_fire_authorization, extend_weapon_reload_committed, extend_weapon_reload_started,
            extend_weapon_trace,
        )
        from scripts.sdk_cooked_runtime_weapon_release import extend_weapon_fire_on_release
        from scripts.sdk_cooked_daily_author_stages import TIMER as DAILY_STAGE_TIMER, extend_daily_author_stages
        from scripts.sdk_cooked_daily_lifecycle import LIFECYCLE_FUNCTIONS, extend_daily_lifecycle
        from scripts.sdk_cooked_character_skill_runtime import GRAPH as CHARACTER_SKILL_GRAPH, extend_character_skill_runtime
        from scripts.sdk_cooked_character_roll import extend_character_locomotion_inputs, extend_character_roll_requests
        from scripts.sdk_cooked_character_speed import MOVEMENT_SPEED_GRAPH, extend_character_movement_speed
        from scripts.sdk_cooked_character_action_state import extend_character_action_state
        from scripts.sdk_cooked_character_cleanse import extend_character_dot_cleanse
        from scripts.sdk_cooked_graph_layout import audit_graph

        ordered = {descriptor.mod_id: descriptor for descriptor in descriptors}
        resolved = [ordered[owner] for owner in registry['resolution']['resolvedOrder']]
        runtime = runtime_component_bindings(resolved, owned)
        events = runtime_event_bindings(resolved)
        daily = bindings.get('daily', {})
        daily_stages = {key: row for key, row in daily.items() if row['objective'] == AUTHOR_STAGES}
        daily_lifecycle = runtime_daily_lifecycle_bindings(resolved, daily)
        characters = bindings.get('character', {}).get('bindings', {})
        character_skills = runtime_character_skill_bindings(resolved, characters)
        stamina_delays = runtime_character_event_bindings(resolved, characters, STAMINA_RECOVERY_DELAY)
        roll_requests = runtime_character_event_bindings(resolved, characters, CHARACTER_ROLL_REQUEST)
        locomotion_inputs = runtime_character_event_bindings(resolved, characters, CHARACTER_LOCOMOTION_INPUT)
        movement_speeds = runtime_character_event_bindings(resolved, characters, CHARACTER_MOVEMENT_SPEED)
        action_states = runtime_character_event_bindings(resolved, characters, CHARACTER_ACTION_STATE)
        dot_cleanses = runtime_character_event_bindings(resolved, characters, CHARACTER_DOT_CLEANSE)
        talent_levels = runtime_talent_level_bindings(resolved, bindings.get('talent', {}).get('talents', {}))
        for key, row in daily_stages.items():
            if DAILY_STAGE not in events['player'].get(row['component'], ()):
                raise ValueError(f'{key}: author-stages requires its owned player component to subscribe to daily.stage')
        weapons = bindings.get('equipment', {}).get('weapons', {})
        trace_handlers = runtime_weapon_trace_bindings(resolved, weapons)
        fire_authorizers = runtime_weapon_event_bindings(resolved, weapons, WEAPON_CAN_FIRE)
        reload_listeners = runtime_weapon_event_bindings(resolved, weapons, WEAPON_RELOAD_STARTED)
        reload_commits = runtime_weapon_event_bindings(resolved, weapons, WEAPON_RELOAD_COMMITTED)
        release_handlers = runtime_weapon_event_bindings(resolved, weapons, WEAPON_FIRE_ON_RELEASE)
        world_states, state_components = bind_world_state(contents, runtime)
        state_callbacks = {path for path, capabilities in events['player'].items() if WORLD_STATE_LOADED in capabilities}
        if state_callbacks - state_components.keys():
            raise ValueError('world-state.loaded requires a registered world state field on the same component')
        state_assets = {}
        runtime_members = set()
        event_graphs = {}
        for target, components in runtime.items():
            if not components:
                continue
            for class_path, header in components:
                side = str(Path(header).with_suffix('.uexp')).replace('\\', '/')
                if side not in owned:
                    raise ValueError(f'{class_path}: cooked component needs its .uexp')
                class_asset = _read_asset(owned[header][0], header, None, dest,
                                          'component-' + owned[header][2])
                verify_component_class(class_asset, class_path)
                verify_component_events(class_asset, class_path, events[target].get(class_path, ()))
                if target == 'player' and class_path in state_components:
                    state_assets[class_path] = class_asset
            member = TARGETS[target]
            effective[member] = extend_runtime_components(
                read_sources([member])[member], [class_path for class_path, _ in components])
            if events[target]:
                effective[member] = extend_fire_input_events(effective[member], events[target])
                effective[member] = extend_damage_before_events(effective[member], events[target], target=target)
                effective[member] = extend_dot_authorization(effective[member], events[target], target=target)
                effective[member] = extend_damage_projection(effective[member], events[target], target=target)
                effective[member] = extend_consumable_effect_events(effective[member], events[target], target=target)
                effective[member] = extend_recovery_requests(effective[member], events[target], target=target)
                if target == 'player':
                    effective[member] = extend_research_requests(effective[member], events[target])
                active_events = {event for values in events[target].values() for event in values}
                event_graphs[member] = [FIRE_BINDINGS[event][0] for event in FIRE_BINDINGS
                                       if event in active_events]
                if active_events & {'damage.before', 'damage.authorize'}:
                    event_graphs[member].append(DAMAGE)
                if active_events & {CONSUMABLE_EFFECT, DOT_AUTHORIZATION, DAMAGE_SETTLEMENT}:
                    event_graphs[member].append('ExecuteUbergraph_' + PAWNS[target])
                if CHARACTER_RECOVERY in active_events:
                    event_graphs[member].append(RECOVERY_TICK)
                if RESEARCH_REQUEST in active_events and RESEARCH_TICK not in event_graphs[member]:
                    event_graphs[member].append(RESEARCH_TICK)
                if target == 'player' and STAMINA_COST in active_events:
                    effective[member] = extend_stamina_cost(effective[member], events[target])
                    if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                        event_graphs[member].append(CHARACTER_SKILL_GRAPH)
                if target == 'player' and SPRINT_HEALTH_RATIO in active_events:
                    effective[member] = extend_sprint_health(effective[member], events[target])
                    if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                        event_graphs[member].append(CHARACTER_SKILL_GRAPH)
                if target == 'player' and stamina_delays:
                    effective[member] = extend_stamina_recovery_delay(effective[member], stamina_delays)
                    if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                        event_graphs[member].append(CHARACTER_SKILL_GRAPH)
            if fire_authorizers[target]:
                effective[member] = extend_weapon_fire_authorization(effective[member], fire_authorizers[target])
            if trace_handlers[target]:
                effective[member] = extend_weapon_trace(effective[member], trace_handlers[target], target=target)
            if reload_listeners[target]:
                effective[member] = extend_weapon_reload_started(effective[member], reload_listeners[target])
            if reload_commits[target]:
                effective[member] = extend_weapon_reload_committed(effective[member], reload_commits[target])
            if release_handlers[target]:
                effective[member] = extend_weapon_fire_on_release(effective[member], release_handlers[target])
                for wrapper, _ in FIRE_BINDINGS.values():
                    if wrapper not in event_graphs[member]:
                        event_graphs[member].append(wrapper)
            if any(bindings_for_event[target] for bindings_for_event in (
                    fire_authorizers, trace_handlers, reload_listeners, reload_commits, release_handlers)):
                graph = 'ExecuteUbergraph_' + PAWNS[target]
                if graph not in event_graphs[member]:
                    event_graphs[member].append(graph)
            if target == 'player' and daily_stages:
                effective[member] = extend_daily_author_stages(effective[member], daily_stages)
                event_graphs[member].append(DAILY_STAGE_TIMER)
            if target == 'player' and character_skills:
                effective[member] = extend_character_skill_runtime(effective[member], character_skills)
                if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                    event_graphs[member].append(CHARACTER_SKILL_GRAPH)
            if target == 'player' and movement_speeds:
                effective[member] = extend_character_movement_speed(effective[member], movement_speeds)
                event_graphs[member].append(MOVEMENT_SPEED_GRAPH)
            if target == 'player' and roll_requests:
                effective[member] = extend_character_roll_requests(effective[member], roll_requests,
                                                                   speed_roles=movement_speeds)
                if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                    event_graphs[member].append(CHARACTER_SKILL_GRAPH)
            if target == 'player' and locomotion_inputs:
                effective[member] = extend_character_locomotion_inputs(effective[member], locomotion_inputs,
                                                                      speed_roles=movement_speeds)
                if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                    event_graphs[member].append(CHARACTER_SKILL_GRAPH)
            if target == 'player' and dot_cleanses:
                effective[member] = extend_character_dot_cleanse(effective[member], dot_cleanses)
                if RECOVERY_TICK not in event_graphs[member]:
                    event_graphs[member].append(RECOVERY_TICK)
            if target == 'player' and action_states:
                effective[member] = extend_character_action_state(effective[member], action_states,
                                                                  speed_roles=movement_speeds)
                if RECOVERY_TICK not in event_graphs[member]:
                    event_graphs[member].append(RECOVERY_TICK)
            if target == 'player' and talent_levels:
                effective[member] = extend_talent_level_events(effective[member], talent_levels)
                event_graphs[member].append(TALENT_LEVEL_PUBLISH)
                if CHARACTER_SKILL_GRAPH not in event_graphs[member]:
                    event_graphs[member].append(CHARACTER_SKILL_GRAPH)
            runtime_members.add(member)
        if daily_lifecycle:
            master = effective.get(QUEST_MASTER)
            if master is None:
                master = read_sources([QUEST_MASTER])[QUEST_MASTER]
            effective[QUEST_MASTER] = extend_daily_lifecycle(master, daily_lifecycle)
            event_graphs[QUEST_MASTER] = LIFECYCLE_FUNCTIONS
            bindings['dailyLifecycle'] = {key: path for key, path in daily_lifecycle.values()}
        if character_skills:
            bindings['characterSkills'] = {key: path for key, path in character_skills.values()}
        if stamina_delays:
            bindings['staminaRecoveryDelays'] = {key: path for key, path in stamina_delays.values()}
        if roll_requests:
            bindings['characterRollRequests'] = {key: path for key, path in roll_requests.values()}
        if locomotion_inputs:
            bindings['characterLocomotionInputs'] = {key: path for key, path in locomotion_inputs.values()}
        if movement_speeds:
            bindings['characterMovementSpeeds'] = {key: path for key, path in movement_speeds.values()}
        if action_states:
            bindings['characterActionStates'] = {key: path for key, path in action_states.values()}
        if dot_cleanses:
            bindings['characterDotCleanses'] = {key: path for key, path in dot_cleanses.values()}
        if talent_levels:
            bindings['talentLevels'] = talent_levels
        kill_listeners = {class_path: ('kill.confirmed',) for descriptor in resolved
                          for _, class_path, _, capabilities in component_declarations(descriptor)
                          if 'kill.confirmed' in capabilities}
        if kill_listeners:
            enemy_member = f'G2_depart/Content/AA_actor_1/00_actor/{ENEMY}.uasset'
            effective[enemy_member] = extend_kill_confirmed_events(
                read_sources([enemy_member])[enemy_member], kill_listeners)
            event_graphs[enemy_member] = [f'ExecuteUbergraph_{ENEMY}']
        retain_state = any(':world-state/' in key for key in registry['contentLock']['tombstones'])
        if world_states or retain_state:
            sources = read_sources([PLAYER, DYNAMIC_SAVE] if world_states else [DYNAMIC_SAVE])
            player, bank, proof = extend_runtime_world_state(
                sources.get(PLAYER), sources[DYNAMIC_SAVE], world_states,
                components=state_components, component_assets=state_assets,
                loaded_callbacks=state_callbacks, retain_schema=retain_state)
            if world_states:
                effective[PLAYER] = player
            effective[DYNAMIC_SAVE] = bank
            bindings['worldState'] = proof
        if runtime_members:
            bindings['runtimeComponents'] = runtime
        if any(events.values()):
            bindings['runtimeEvents'] = events
        if any(trace_handlers.values()):
            bindings['weaponTrace'] = trace_handlers
        if fire_authorizers['player']:
            bindings['weaponFireAuthorization'] = fire_authorizers['player']
        if reload_listeners['player']:
            bindings['weaponReloadStarted'] = reload_listeners['player']
        if reload_commits['player']:
            bindings['weaponReloadCommitted'] = reload_commits['player']
        if release_handlers['player']:
            bindings['weaponFireOnRelease'] = release_handlers['player']

        if save_infrastructure:
            from .save_infrastructure_build import bind_save_profile
            from scripts.sdk_cooked_world_profile import GRAPH, PROFILE_FIELD, PROFILE_WRITE, SAVE_ROUTES

            sources = read_sources([PLAYER, DYNAMIC_SAVE])
            effective[PLAYER], effective[DYNAMIC_SAVE], bindings['saveProfile'] = bind_save_profile(
                sources[PLAYER], sources[DYNAMIC_SAVE], registry)

        meshes, plans = prepare_materials(
            contents, declarations, owned,
            lambda pak, member, owner: _read_asset(pak, member, None, dest, 'mesh-materials-' + owner))
        if meshes.keys() & effective.keys():
            raise ValueError('mesh material override collides with generated asset')
        effective.update(meshes)
        replaced = {m[:-7] + suffix for m in meshes for suffix in ('.uasset', '.uexp')}
        if plans:
            bindings['meshMaterials'] = plans
        for cid, rule in declarations.items():
            contents[cid]['detail']['meshMaterials'] = rule

        def verify(member, expected, actual):
            if member in plans:
                verify_materials(actual, plans[member])
                return
            actions = bindings.get('character', {}).get('actionMontages', {}).get(member)
            if actions:
                from scripts.sdk_cooked_montages import verify_montages
                verify_montages(actual, actions)
            view = bindings.get('character', {}).get('firstPersonViews', {}).get(member)
            if view:
                from scripts.sdk_cooked_view_bones import verify_view
                verify_view(actual, **view)
            bodies = bindings.get('character', {}).get('ownedBodyMaterials', {}).get(member)
            if bodies:
                from scripts.sdk_owned_body_material import verify_body_material
                verify_body_material(actual, bodies)
            labels = bindings.get('character', {}).get('hudNames', {}).get(member)
            if labels:
                from scripts.sdk_cooked_hud_name import verify_hud_names
                verify_hud_names(actual, labels)
            routes = bindings.get('character', {}).get('hudPortraits', {}).get(member)
            if routes:
                from scripts.sdk_cooked_hud_portrait import verify_hud_portraits
                verify_hud_portraits(actual, routes)
            verify_talent(member, expected, actual)
            if member in weapon_presentation:
                verify_weapon_presentation(actual, weapon_presentation[member])
            if member in character_members and any('ScriptBytecode' in export for export in actual['Exports']):
                cooked.verify_blueprint_structure(actual)
            if member in save_members:
                cooked.verify_blueprint_structure(actual)
            if save_infrastructure and member == PLAYER:
                for graph in (*SAVE_ROUTES, GRAPH, PROFILE_WRITE):
                    if not audit_graph(actual, graph)['exact']:
                        raise ValueError(f'{member}: invalid world profile graph {graph}')
            if save_infrastructure and member == DYNAMIC_SAVE:
                bank = cooked.named_export(actual, 'GG_save_D_C')
                field, = (field for field in bank['LoadedProperties'] if field['Name'] == PROFILE_FIELD)
                if field['SerializedType'] != 'StrProperty':
                    raise ValueError(f'{member}: invalid saved world profile property')
            if member in (PLAYER, QUEST_MASTER) and 'daily-quest' in kinds:
                verify_daily(member, expected, actual)
            if 'weapon' in kinds:
                verify_equipment_runtime_asset(member, expected, actual, donors=donors)
            if member in runtime_members:
                verify_runtime_components(actual)
            for graph in event_graphs.get(member, ()):
                if not audit_graph(actual, graph)['exact']:
                    raise ValueError(f'{member}: invalid cooked callback graph {graph}')
            if member == PLAYER and world_states:
                verify_world_state_graphs(actual)
            if member == DYNAMIC_SAVE and (world_states or retain_state):
                bank = cooked.named_export(actual, 'GG_save_D_C')
                field, = (field for field in bank['LoadedProperties'] if field['Name'] == WORLD_STATE_FIELD)
                if (field['SerializedType'], field['KeyProp']['SerializedType'],
                        field['ValueProp']['SerializedType']) != ('MapProperty', 'IntProperty', 'IntProperty'):
                    raise ValueError(f'{member}: invalid cooked world state map')

        emitted = emit_cooked_batch(effective, effective, dest / 'candidate', verify_asset=verify,
                                    owned_assets={k: v for k, v in owned.items() if k not in replaced})
    pak = {**emitted['pak'], 'path': str(dest / 'candidate' / emitted['pak']['name'])}
    receipt_path, lock_path = dest / 'receipt.json', dest / 'content-lock.json'
    digests = {m['path']: m['sha256'] for m in emitted['members']} if replaced else {}
    report = {
        'schema': 'g2.mixed-runtime-build.v1', 'deployable': True, 'scope': 'ISOLATED_MIXED_DECLARATIONS',
        'visualWarnings': visual_warnings,
        'pak': pak, 'members': emitted['members'], 'registry': registry, 'bindings': bindings,
        'ownedAssets': {member: {'owner': owner, 'sha256': digests.get(member, checksum),
                                 **({'inputSha256': checksum} if member in replaced else {})}
                        for member, (_, checksum, owner) in owned.items()},
        'toolchain': toolchain,
        'l2CookedReadback': 'PASS', 'nativeBlueprintCompile': 'NOT RUN', 'l3': 'PASS', 'game': 'PENDING',
    }
    cooked.dump_json_compact(registry['contentLock'], lock_path)
    cooked.dump_json_compact(report, receipt_path)
    return {'status': 'COOKED', 'pak': pak['path'], 'sha256': pak['sha256'], 'game': 'PENDING',
            'receipt': str(receipt_path), 'contentLock': str(lock_path)}
