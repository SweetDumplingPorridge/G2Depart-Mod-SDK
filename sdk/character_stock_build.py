"""Build stock-derived character registrations for the verified 1.0.52 Pak."""
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
import sys

from .character_data_adapter import MESH_FIELDS, primary_hair_transform
from .character_runtime_profile import DEFAULT_STATE
from .weapon_id_allocator import rows


CONTENT = 'G2_depart/Content/'
UI = 'TD_Dynamic_Crosshair/'
PLAYER = 'player_character_BP/'
ROLE_SOURCES = {
    'enum': PLAYER + '00_char_bp/player_Enum/01_character_type_Enum',
    'meshTable': 'AA_actor_2/STR_mesh_soft_path/Table_player_mesh_asset',
    'picker': UI + 'UI_ECO_sys/character_select/UI_main_character_select',
    'childPicker': UI + 'UI_ECO_sys/character_select/UI_character_select_child_down',
    'playerParent': 'MP_System/Game/Blueprints/Player_char_main',
    'staticSave': PLAYER + '00_char_bp/save/GG_save_S',
    'player': PLAYER + '01_aya/bp/Player_BP_Child',
    'companion': PLAYER + '01_aya/bp/Player_BP_AI_friend',
}
OTHER_SOURCES = {
    'dynamicSave': PLAYER + '00_char_bp/save/GG_save_D',
    'backpack': UI + 'UI_main_menu/UI_layer_1_backpack',
    'abilities': UI + 'UI_main_menu/UI_layer_2_state',
    'backpackChild': UI + 'UI_main_button/L1/UI_child_L1_layer_char_slot',
    'talentPage': UI + 'UI_main_button/L4/UI_child_L4_main',
    'configurationPage': UI + 'UI_main_menu/UI_layer_5_team',
    'aiHud': UI + 'HUD_AI/HUD_AI_HP',
    'enemyDamage': 'AA_actor_1/00_actor/MG_AI_enemy_slasher_main',
    'scrollDonor': UI + 'UI_ECO_sys/quest_box/UI_quest_day_main',
}
RUNTIME_UI = (
    ROLE_SOURCES['picker'], ROLE_SOURCES['childPicker'],
    UI + 'UI_ECO_sys/weapon_select/UI_main_weapon_select',
    UI + 'UI_main_menu_start/UI_main_menu_start_001',
    'MP_System/Game/Blueprints/menu_menu_start/character_main_menu',
    'AA_actor_show/00_show_character/002_show_NPC/NPC_main_show_000_player_main_menu',
    'AdvancedLocomotionV4/Blueprints/AnimNotifys/shake_Rolling_AnimNotify',
    UI + 'UI_main_screen/W_UI_main_right',
    UI + 'UI_ECO_sys/cloth_box/cloth_box_main',
    PLAYER + '00_char_bp/skill_table/table/UI_table_ability',
    UI + 'UI_main_menu/UI_layer_3_ability',
    UI + 'UI_ECO_sys/character_select/UI_character_skill_child',
)
BEHAVIOR_SOURCES = (
    'AdvancedLocomotionV4/Blueprints/AnimNotifys/Footstep_AnimNotify',
    'AdvancedLocomotionV4/Blueprints/AnimNotifys/melee/NF_MMJ_roll_melee',
    'AdvancedLocomotionV4/Blueprints/AnimNotifys/shake_melee_AnimNotify',
    UI + 'UI_main_screen/W_Crosshair',
    UI + 'UI_ECO_sys/weapon_select/UI_weapon_child_gun_slot',
    UI + 'UI_ECO_sys/weapon_box/UI_weapon_box_child_gun_slot',
    PLAYER + '00_char_bp/6_skill_yuk/BP_YUK_plant',
    'AA_actor_show/00_show_character/NPC_main',
    UI + 'HUD_AI/HUD_other_player_HP',
    UI + 'UI_main_button/L7/UI_achi_show',
    UI + 'UI_main_menu/UI_layer_8_debug',
    *RUNTIME_UI[3:5],
)
# The three rows and the matching primary-hair transform instruction positions
# are measured on the pinned 1.0.52 predecessor assets.
DONORS = {
    'aya': (1, (881, 922, 963), '01_aya', 'AYA', 'aya'),
    'momiji': (4, (66, 1004, 1045), '02_mmj', 'MMJ', 'mmj'),
}


def _member(relative):
    return CONTENT + relative + '.uasset'


CHARACTER_SOURCES = frozenset(map(_member, (
    *ROLE_SOURCES.values(), *OTHER_SOURCES.values(), *RUNTIME_UI, *BEHAVIOR_SOURCES,
)))


def _texture_import(asset, package):
    name = package.rsplit('/', 1)[-1]
    imports = asset['Imports']
    matches = [
        -index for index, entry in enumerate(imports, 1)
        if entry['ClassName'] == 'Texture2D' and entry['ObjectName'] == name
        and -len(imports) <= entry['OuterIndex'] < 0
        and imports[-entry['OuterIndex'] - 1]['ObjectName'] == package
    ]
    if len(matches) != 1:
        raise ValueError('stock character portrait import is absent or ambiguous: ' + package)
    return matches[0]


def _variants(mesh_table, player, donor):
    first, nodes, _, _, _ = DONORS[donor]
    mesh_rows = {row['Name']: row['Value'] for row in rows(mesh_table)}
    graph, = [entry for entry in player['Exports'] if entry['ObjectName'] == 'A0_update_character_mesh']
    code = graph['ScriptBytecode']
    result = []
    for row, position in zip(range(first, first + 3), nodes, strict=True):
        variant = {}
        for field, key in MESH_FIELDS:
            prop, = [prop for prop in mesh_rows[str(row)] if prop['Name'].startswith(field + '_')]
            path = prop['Value'][0]['Value']['AssetPath']['AssetName']
            if path != 'None':
                variant[key] = path
        expr = code[position]['Expression']
        absolute = expr['StackNode']
        if absolute >= 0 or player['Imports'][-absolute - 1]['ObjectName'] != 'MakeTransform':
            raise ValueError('stock character hair transform donor has changed')
        fields = (('translation', ('X', 'Y', 'Z')), ('rotation', ('Pitch', 'Yaw', 'Roll')),
                  ('scale', ('X', 'Y', 'Z')))
        transform = {
            field: [float(param['Value'][axis]) for axis in axes]
            for (field, axes), param in zip(fields, expr['Parameters'], strict=True)
        }
        variant['hair1Transform'] = primary_hair_transform(transform)
        result.append(variant)
    return result


def _profiles(registry):
    profiles = {}
    for content_id, record in registry['contents'].items():
        if record['kind'] != 'character':
            continue
        detail = record.get('detail')
        if (not isinstance(detail, Mapping)
                or set(detail) - {'meshVariants', 'portrait', 'animationClass', 'idleAnimation', 'hudName', 'firstPersonAnchor', 'firstPersonArms', 'actionMontages'} != {'actionProfile', 'displayName'}
                or not isinstance(detail['displayName'], str) or not detail['displayName'].strip()
                or not isinstance(detail['actionProfile'], str) or detail['actionProfile'] not in DONORS):
            raise ValueError(
                f'{content_id}: stock character requires displayName and actionProfile aya or momiji'
            )
        if 'firstPersonAnchor' in detail:
            from scripts.sdk_cooked_view_bones import validate_bone_name
            validate_bone_name(detail['firstPersonAnchor'])
            if not detail.get('meshVariants'):
                raise ValueError('firstPersonAnchor requires owned meshVariants')
        if 'firstPersonArms' in detail:
            arms = detail['firstPersonArms']
            if 'firstPersonAnchor' not in detail:
                raise ValueError(f'{content_id}: firstPersonArms requires firstPersonAnchor')
            if not isinstance(arms, Mapping) or set(arms) - {'equipmentSocket'} not in ({'mesh', 'idleAnimation'}, {'mesh', 'animationClass'}):
                raise ValueError(f'{content_id}: firstPersonArms requires mesh and idleAnimation or animationClass')
            if 'equipmentSocket' in arms:
                validate_bone_name(arms['equipmentSocket'])
        if 'actionMontages' in detail:
            from scripts.sdk_cooked_montages import STOCK
            actions = detail['actionMontages']
            if (not isinstance(actions, Mapping) or not actions or set(actions) - STOCK.keys()
                    or not detail.get('animationClass') or not detail.get('meshVariants')):
                raise ValueError(f'{content_id}: actionMontages requires supported events, meshVariants and animationClass')
        if 'hudName' in detail:
            label = detail['hudName']
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 12 or not label.isprintable():
                raise ValueError('hudName must be 1..12 printable characters')
        profiles[content_id] = detail['actionProfile']
    return profiles


def character_presentation_requests(registry):
    requests = {}
    for cid in _profiles(registry):
        record = registry['contents'][cid]
        owner = record['provenance']['modId']
        detail = record['detail']
        if 'firstPersonArms' in detail:
            for key, kind in (('mesh', 'SkeletalMesh'), ('idleAnimation', 'AnimSequence'),
                              ('animationClass', 'AnimBlueprintGeneratedClass')):
                if key not in detail['firstPersonArms']:
                    continue
                requests[owner, cid, 'firstPersonArms.' + key] = detail['firstPersonArms'][key], kind
        for key, path in detail.get('actionMontages', {}).items():
            requests[owner, cid, 'actionMontages.' + key] = path, 'AnimMontage'
        if {'animationClass', 'idleAnimation'} <= detail.keys():
            raise ValueError(f'{cid}: choose animationClass or idleAnimation')
        if 'meshVariants' in detail:
            variants = detail['meshVariants']
            if not isinstance(variants, list) or len(variants) != 3:
                raise ValueError(f'{cid}: meshVariants must be exactly three')
            for index, variant in enumerate(variants):
                if (not isinstance(variant, Mapping) or not variant.get('body')
                        or variant.keys() - {*(key for _, key in MESH_FIELDS), 'hair1Transform'}):
                    raise ValueError(f'{cid}: invalid mesh variant {index}')
                for _, key in MESH_FIELDS:
                    if variant.get(key) is not None:
                        kind = 'GroomAsset' if key.startswith('groom') else 'SkeletalMesh'
                        requests[owner, cid, f'meshVariants[{index}].{key}'] = (variant[key], kind)
        for key, kind in (('portrait', 'Texture2D'), ('animationClass', 'AnimBlueprintGeneratedClass'),
                          ('idleAnimation', 'AnimSequence')):
            if key in detail:
                requests[owner, cid, key] = detail[key], kind
    return requests


def _backpack_capacity(parent):
    default, = [entry for entry in parent['Exports']
                if entry['ObjectName'] == 'Default__Player_char_main_C']
    capacity, = [prop['Value'] for prop in default['Data'] if prop['Name'] == 'backpack_slot_state']
    if type(capacity) is not int or not 1 <= capacity <= 999:
        raise ValueError('stock character backpack default has changed')
    return capacity


def _load_compiler():
    # The legacy Cooked adapters import their sibling scripts by bare name.
    parent = str(Path(__file__).resolve().parents[1] / 'scripts')
    if parent not in sys.path:
        sys.path.insert(0, parent)
    from scripts.sdk_compile_character_batch import compile_character_batch
    return compile_character_batch


def compile_stock_character_assets(registry, sources, *, verified_assets=None):
    """Compile stock-role declarations against decoded, caller-verified members."""
    profiles = _profiles(registry)
    if not profiles:
        return {}, {'bindings': {}}
    requested = character_presentation_requests(registry)
    verified_assets = verified_assets or {}
    for (_, cid, field), (path, _) in requested.items():
        if path not in verified_assets.get(cid, ()):
            raise ValueError(f'{cid}: {field} requires a verified author asset')
    missing = sorted(CHARACTER_SOURCES - sources.keys())
    if missing:
        raise ValueError('stock character source members missing: ' + ', '.join(missing))

    def get(relative):
        return sources[_member(relative)]

    base = {key: get(relative) for key, relative in ROLE_SOURCES.items()}
    others = {key: get(relative) for key, relative in OTHER_SOURCES.items()}
    normalized = deepcopy(registry)
    capacity = _backpack_capacity(base['playerParent'])
    owned = defaultdict(set)
    child, child_idle, summary, backpack, team = {}, {}, {}, {}, {}
    custom_portraits, animations = {}, {}
    if any('portrait' in registry['contents'][cid]['detail'] for cid in profiles):
        for group, keys in ((base, ('childPicker', 'picker')), (others, ('backpackChild', 'configurationPage'))):
            for key in keys:
                group[key] = deepcopy(group[key])
    for content_id, profile in profiles.items():
        record = normalized['contents'][content_id]
        record['detail'].pop('hudName', None)
        record['detail'].pop('firstPersonAnchor', None)
        record['detail'].pop('firstPersonArms', None)
        record['detail'].pop('actionMontages', None)
        portrait = record['detail'].pop('portrait', None)
        animation = record['detail'].pop('animationClass', None)
        if animation is not None:
            animations[content_id] = animation, 'AnimBlueprintGeneratedClass'
        idle = record['detail'].pop('idleAnimation', None)
        if idle is not None:
            animations[content_id] = idle, 'AnimSequence'
        variants = record['detail'].get('meshVariants')
        if variants is None:
            variants = _variants(base['meshTable'], base['player'], profile)
        record['detail']['meshVariants'] = variants
        record['detail']['backpackCapacity'] = capacity
        paths = owned[record['provenance']['modId']]
        paths.update(value for variant in variants for key, value in variant.items()
                     if key != 'hair1Transform' and value is not None)
        if portrait:
            from scripts.sdk_cooked_imports import texture_import
            custom_portraits[content_id] = portrait
            child[content_id] = child_idle[content_id] = texture_import(base['childPicker'], portrait)
            summary[content_id] = texture_import(base['picker'], portrait)
            backpack[content_id] = texture_import(others['backpackChild'], portrait)
            team[content_id] = texture_import(others['configurationPage'], portrait)
            continue
        _, _, tile, code, short = DONORS[profile]
        textures = '/Game/RoboBars/Textures/new/'
        child[content_id] = _texture_import(base['childPicker'], textures + 'character_select/C_i_' + tile)
        child_idle[content_id] = _texture_import(base['childPicker'], textures + 'character_select/C_i_' + tile + '_d')
        summary[content_id] = _texture_import(base['picker'], textures + 'character_select/UI_S_' + tile)
        backpack[content_id] = _texture_import(others['backpackChild'], textures + '01_aya/player_image_' + code)
        team[content_id] = _texture_import(
            others['configurationPage'], textures + 'Misc/UI/player_image/Player_profile_' + short,
        )
    defaults = {
        cid: {'LV_current': DEFAULT_STATE['level'], 'EXP_current': DEFAULT_STATE['experience'],
              'HP_current': DEFAULT_STATE['health']}
        for cid in profiles
    }
    result = _load_compiler()(
        normalized, base, owned, child,
        scroll_donor=others['scrollDonor'], summary_portrait_imports=summary, idle_portrait_imports=child_idle,
        progression_save=(others['dynamicSave'], defaults),
        menu_ui=(others['backpack'], others['abilities'], others['backpackChild']),
        backpack_portrait_imports=backpack, talent_ui=others['talentPage'],
        configuration_ui=others['configurationPage'], configuration_portrait_imports=team,
        vitals_hud=others['aiHud'],
        runtime_ui_sources={_member(relative): get(relative) for relative in RUNTIME_UI},
        enemy_damage_source=others['enemyDamage'],
        behavior_sources={_member(relative): get(relative) for relative in BEHAVIOR_SOURCES},
    )
    from scripts.sdk_cooked_character_roster_order import extend_roster_order

    result['assets']['picker'] = extend_roster_order(result['assets']['picker'], others['backpack'])
    paths = {key: _member(relative) for key, relative in (ROLE_SOURCES | OTHER_SOURCES).items()}
    paths.update(result['runtimeUIAssetPaths'])
    paths.update(result['runtimeAssetPaths'])
    assets = {paths[key]: asset for key, asset in result['assets'].items()}
    if len(assets) != len(result['assets']) or not assets.keys() <= CHARACTER_SOURCES:
        raise ValueError('character compiler emitted overlapping or unexpected members')
    if result['requiredCookedPackages']:
        raise ValueError('stock character unexpectedly requires generated assets')
    evidence = {'bindings': result['bindings'], 'donors': profiles}
    from scripts.sdk_cooked_hud_name import bind_hud_names
    hud = _member(UI + 'UI_main_screen/W_UI_main_right')
    labels = {}
    for cid in profiles:
        detail = registry['contents'][cid]['detail']
        labels[str(result['bindings'][cid]['ordinal'])] = detail.get('hudName', detail['displayName']).strip()
    bind_hud_names(assets[hud], labels)
    evidence['hudNames'] = {hud: labels}
    if custom_portraits:
        from scripts.sdk_cooked_hud_portrait import bind_hud_portraits
        routes = {str(result['bindings'][cid]['ordinal']): path for cid, path in custom_portraits.items()}
        bind_hud_portraits(assets[hud], routes)
        evidence['hudPortraits'] = {hud: routes}
    if animations:
        from scripts.sdk_cooked_character_animation_class import bind_animation_classes
        by_row = {row: animations[cid] for cid, binding in result['bindings'].items()
                  if cid in animations for row in binding['meshRows']}
        for key in ('player', 'companion'):
            bind_animation_classes(assets[_member(ROLE_SOURCES[key])], by_row)
    bodies = {binding['ordinal']: binding['meshRows'] for cid, binding in result['bindings'].items()
              if 'meshVariants' in registry['contents'][cid]['detail']}
    if bodies:
        from scripts.sdk_owned_body_material import protect_body_material
        player = _member(ROLE_SOURCES['player'])
        protect_body_material(assets[player], bodies)
        evidence['ownedBodyMaterials'] = {player: bodies}
    anchors = {cid: registry['contents'][cid]['detail'].get('firstPersonAnchor') for cid in profiles}
    if any(anchors.values()):
        from scripts.sdk_cooked_view_bones import bind_view
        player = _member(ROLE_SOURCES['player'])
        rows = {row: anchors[cid] for cid, binding in result['bindings'].items() if anchors[cid]
                for row in binding['meshRows']}
        enabled = {str(binding['ordinal']): bool(anchors[cid]) for cid, binding in result['bindings'].items()}
        view = {'routes': rows, 'profiles': enabled}
        arms = {row: registry['contents'][cid]['detail']['firstPersonArms']
                for cid, binding in result['bindings'].items()
                if 'firstPersonArms' in registry['contents'][cid]['detail']
                for row in binding['meshRows']}
        if arms:
            view['arms'] = arms
            sockets = {str(binding['ordinal']): arms[row]['equipmentSocket']
                       for binding in result['bindings'].values() for row in binding['meshRows']
                       if row in arms and 'equipmentSocket' in arms[row]}
            if sockets:
                view['sockets'] = sockets
        bind_view(assets[player], **view)
        evidence['firstPersonViews'] = {player: view}
    actions = {str(binding['ordinal']): registry['contents'][cid]['detail']['actionMontages']
               for cid, binding in result['bindings'].items() if 'actionMontages' in registry['contents'][cid]['detail']}
    if actions:
        from scripts.sdk_cooked_montages import bind_montages
        player = _member(ROLE_SOURCES['player'])
        evidence['actionMontages'] = {player: bind_montages(assets[player], actions)}
    if requested:
        evidence['presentation'] = {cid: {
            'meshVariants': normalized['contents'][cid]['detail']['meshVariants'],
            'portrait': custom_portraits.get(cid), 'animation': animations.get(cid),
        } for cid in profiles if cid in verified_assets}
    return assets, evidence
