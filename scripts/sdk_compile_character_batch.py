"""Pure in-memory character batch compiler: no IO, archive parsing, paths, or writes."""
from sdk.character_data_adapter import compile_character_data
from sdk.character_runtime_profile import compile_character_runtime_profile
from sdk.character_ability_data_adapter import compile_character_ability_table
from sdk_cooked_character_widgets import extend_character_widgets
from sdk_cooked_character_enrollment import extend_default_enrollment
from sdk_cooked_character_mesh_dispatch import extend_character_mesh_dispatch
from sdk_cooked_character_portraits import (
    extend_backpack_silhouettes, extend_character_portraits, extend_squad_summary_portraits,
)
from sdk_cooked_character_scroll import wrap_character_selector
from sdk_cooked_character_progression import extend_character_progression_save
from sdk_cooked_character_trait_range import extend_character_trait_range
from sdk_cooked_character_menu_identity import (
    extend_character_menu_identity, extend_configuration_identity, extend_talent_menu_identity,
)
from sdk_cooked_character_attribute_state import extend_character_attributes
from sdk_cooked_character_runtime_registration import (
    extend_ability_specialty_highlight, extend_character_runtime_registration,
)

SOURCE_KEYS = ("enum", "meshTable", "picker", "childPicker", "playerParent", "staticSave", "player", "companion")

def _require(ok, message):
    if not ok:
        raise ValueError(message)

def compile_character_batch(registry, sources, owned_object_paths, portrait_imports, *,
                            scroll_donor=None, summary_portrait_imports=None, idle_portrait_imports=None,
                            trait_ui=None, progression_save=None, menu_ui=None,
                            attribute_points=None, backpack_portrait_imports=None, talent_ui=None,
                            configuration_ui=None, configuration_portrait_imports=None,
                            vitals_hud=None,
                            runtime_ui_sources=None, runtime_portrait_profiles=None,
                            enemy_damage_source=None,
                            behavior_sources=None,
                            blink_module_class='/Game/MCPGenerated/SDK/Skills/BP_G2SDK_BlinkProxy.BP_G2SDK_BlinkProxy_C'):
    """Derive cooked fragments from the central registry; inputs are never mutated."""
    _require(isinstance(sources, dict) and set(sources) == set(SOURCE_KEYS),
             "sources must have exactly %r" % (SOURCE_KEYS,))
    for key in SOURCE_KEYS:
        _require(isinstance(sources[key], dict), "source %r must be a dict" % key)
    _require(portrait_imports is None or isinstance(portrait_imports, dict),
             "portrait_imports must be a dict when supplied")
    data = compile_character_data(registry, sources["enum"], sources["meshTable"], owned_object_paths)
    bindings = data["bindings"]
    runtime_profile = compile_character_runtime_profile(registry, bindings)
    if runtime_profile['actions']:
        _require(isinstance(vitals_hud, dict) and progression_save is not None,
                 'actionProfile requires native vitals_hud and progression_save sources')
        _save_source, defaults = progression_save
        for cid, binding in bindings.items():
            role = runtime_profile['roles'].get(binding['ordinal'])
            if role is not None:
                expected = {field: role[field] for field in ('LV_current', 'EXP_current', 'HP_current')}
                _require(defaults.get(cid) == expected,
                         f'{cid}: progression defaults must match declared initialState')
        _require(isinstance(runtime_ui_sources, dict),
                 'standard actionProfile requires runtime_ui_sources for complete UI/wardrobe registration')
        from scripts.sdk_cooked_character_ui_routes import SITES
        ui_stems = {path.rsplit('/',1)[-1].removesuffix('.uasset') for path in runtime_ui_sources}
        _require(set(SITES) | {'cloth_box_main', 'UI_table_ability', 'UI_layer_3_ability', 'UI_character_skill_child'} <= ui_stems,
                 'runtime_ui_sources must include the complete standard character UI/wardrobe closure')
        _require(isinstance(enemy_damage_source, dict),
                 'standard actionProfile requires enemy_damage_source for incoming enemy damage registration')
        from scripts.sdk_cooked_character_behavior_closure import REQUIRED_EXTERNAL
        _require(isinstance(behavior_sources, dict)
                 and set(REQUIRED_EXTERNAL) <= {path.rsplit('/',1)[-1].removesuffix('.uasset') for path in behavior_sources},
                 'standard actionProfile requires complete behavior_sources for cross-blueprint registration')
        if attribute_points is None:
            attribute_points = {cid: 0 for cid in bindings}
    for value, dependency, label in (
        (attribute_points, progression_save, "attribute_points"),
        (backpack_portrait_imports, menu_ui, "backpack_portrait_imports"),
        (configuration_portrait_imports, configuration_ui, "configuration_portrait_imports"),
    ):
        if value is not None:
            _require(bool(bindings) and dependency is not None
                     and isinstance(value, dict) and set(value) == set(bindings),
                     f"{label} requires matching active ContentIDs and source assets")
    if summary_portrait_imports is not None:
        _require(isinstance(summary_portrait_imports, dict)
                 and set(summary_portrait_imports) == set(bindings),
                 "summary_portrait_imports must match active ContentIDs")
    if not bindings:
        _require(not portrait_imports and trait_ui is None and progression_save is None
                 and menu_ui is None and talent_ui is None and configuration_ui is None,
                 "character routes require active characters")
        return {"assets": {}, "bindings": {}, "pendingRoutes": []}
    _require(isinstance(portrait_imports, dict), "portrait_imports must be a dict")
    _require(set(portrait_imports) == set(bindings), "portrait_imports must match active ContentIDs")
    _require(isinstance(scroll_donor, dict), "active characters require the native scroll donor")
    members, rows_by_ordinal, portraits = {}, {}, {}
    for content_id, record in bindings.items():
        ordinal, member, rows = record["ordinal"], record["member"], record["meshRows"]
        _require(isinstance(ordinal, int) and not isinstance(ordinal, bool), "ordinal must be int")
        _require(isinstance(member, str) and isinstance(rows, list) and len(rows) == 3,
                 "each binding needs member and three mesh rows")
        members[ordinal], rows_by_ordinal[ordinal] = member, tuple(rows)
        portraits[ordinal] = portrait_imports[content_id]
    parent, static_save = extend_default_enrollment(sources["playerParent"], sources["staticSave"], members)
    widgets = wrap_character_selector(extend_character_widgets(sources["picker"], members), scroll_donor)
    if summary_portrait_imports is not None:
        widgets = extend_squad_summary_portraits(
            widgets, {row["ordinal"]: summary_portrait_imports[key] for key, row in bindings.items()},
        )
    idle_portraits = None if idle_portrait_imports is None else {
        row['ordinal']: idle_portrait_imports[key] for key, row in bindings.items()
    }
    child_picker = extend_character_portraits(sources["childPicker"], portraits, idle_bindings=idle_portraits)
    player = extend_character_mesh_dispatch(sources["player"], rows_by_ordinal, hair_transforms=data["primaryHair"])
    companion = extend_character_mesh_dispatch(sources["companion"], rows_by_ordinal, hair_transforms=data["primaryHair"])
    assets = {"enum": data["enum"], "meshTable": data["meshTable"], "picker": widgets,
              "childPicker": child_picker, "playerParent": parent, "staticSave": static_save,
              "player": player, "companion": companion}
    if trait_ui is not None:
        table, widget, traits = trait_ui
        assets["traitTable"] = compile_character_ability_table(table, bindings, traits)
        assets["traitPage"] = extend_character_trait_range(widget, members)
    elif runtime_profile['actions']:
        from sdk.character_ability_data_adapter import compile_standard_character_ability_table
        from scripts.sdk_cooked_character_hover import extend_character_hover_range
        trait_sources = {path.rsplit('/',1)[-1].removesuffix('.uasset'): asset for path,asset in runtime_ui_sources.items()}
        assets['traitTable'] = compile_standard_character_ability_table(trait_sources['UI_table_ability'], bindings, runtime_profile['actions'])
        assets['traitPage'] = extend_character_trait_range(trait_sources['UI_layer_3_ability'], members)
        assets['traitHover'] = extend_character_hover_range(trait_sources['UI_character_skill_child'], members)
    if runtime_profile['actions'] and 'traitHover' not in assets:
        from scripts.sdk_cooked_character_hover import extend_character_hover_range
        hover_source = next(asset for path,asset in runtime_ui_sources.items() if path.endswith('/UI_character_skill_child.uasset'))
        assets['traitHover'] = extend_character_hover_range(hover_source, members)
    if progression_save is not None:
        save, defaults = progression_save
        _require(set(defaults) == set(bindings), "progression defaults must match active ContentIDs")
        assets["player"], assets["dynamicSave"] = extend_character_progression_save(
            player, save, {row["ordinal"]: defaults[key] for key, row in bindings.items()},
        )
        if attribute_points is not None:
            assets["player"], assets["dynamicSave"] = extend_character_attributes(
                assets["player"], assets["dynamicSave"],
                {row["ordinal"]: attribute_points[key] for key, row in bindings.items()},
            )
    if any(source is not None for source in (menu_ui, talent_ui, configuration_ui)):
        labels = {
            row["ordinal"]: registry["contents"][key]["detail"]["displayName"]
            for key, row in bindings.items()
        }
    if menu_ui is not None:
        backpack, abilities, backpack_child = menu_ui
        assets["backpack"], assets["abilities"], assets["backpackChild"] = extend_character_menu_identity(
            backpack, abilities, backpack_child, labels,
        )
        if backpack_portrait_imports is not None:
            assets["backpackChild"] = extend_backpack_silhouettes(
                assets["backpackChild"],
                {row["ordinal"]: backpack_portrait_imports[key] for key, row in bindings.items()},
            )
    if talent_ui is not None:
        assets["talentPage"] = extend_talent_menu_identity(talent_ui, labels)
    if configuration_ui is not None:
        assets["configurationPage"] = extend_configuration_identity(
            configuration_ui, labels,
            {row["ordinal"]: configuration_portrait_imports[key] for key, row in bindings.items()}
            if configuration_portrait_imports is not None else None,
        )
    legacy_options = {ordinal: {key: value for key, value in options.items()
                               if key in ('backpackCapacity', 'skillSpecialties')}
                      for ordinal, options in data['runtimeOptions'].items()}
    legacy_options = {ordinal: options for ordinal, options in legacy_options.items() if options}
    if legacy_options:
        specialties = {ordinal: options["skillSpecialties"] for ordinal, options in legacy_options.items()
                       if "skillSpecialties" in options}
        if specialties:
            _require(menu_ui is not None, "skillSpecialties requires the abilities source widget")
            assets["abilities"] = extend_ability_specialty_highlight(assets["abilities"], specialties)
        assets["player"], save, backpack = extend_character_runtime_registration(
            assets["player"], assets.get("dynamicSave"), assets.get("backpack"), legacy_options,
        )
        if save is not None:
            assets["dynamicSave"] = save
        if backpack is not None:
            assets["backpack"] = backpack
    if runtime_profile['actions']:
        labels = {row['ordinal']: registry['contents'][cid]['detail']['displayName'] for cid,row in bindings.items()}
        from scripts.sdk_cooked_character_actions import extend_character_actions
        from scripts.sdk_cooked_character_ai_actions import extend_companion_actions
        from scripts.sdk_cooked_character_vitals import extend_character_vitals
        from scripts.sdk_cooked_talent_character_state import extend_talent_character_state
        assets['player'], assets['dynamicSave'] = extend_talent_character_state(
            assets['player'], assets['dynamicSave'], {role: 0 for role in runtime_profile['actions']})
        assets['player'] = extend_character_actions(assets['player'], runtime_profile['actions'], labels=labels)
        assets['companion'] = extend_companion_actions(assets['companion'], runtime_profile['actions'])
        from scripts.sdk_cooked_character_enemy_damage import extend_enemy_damage
        assets['enemyDamage'] = extend_enemy_damage(enemy_damage_source, runtime_profile['actions'])
        assets.update(extend_character_vitals(assets['player'], assets['companion'],
                                             assets['dynamicSave'], vitals_hud, runtime_profile['roles']))
        from scripts.sdk_cooked_skill_cooldown import extend_skill_cooldown
        assets['player'], assets['dynamicSave'] = extend_skill_cooldown(
            assets['player'], assets['dynamicSave'], runtime_profile['actions'],
            {role: cfg['cooldownSeconds'] for role, cfg in runtime_profile['skills'].items()})
        from scripts.sdk_cooked_character_skill_state import extend_character_skill_state
        from scripts.sdk_cooked_character_player_support import extend_player_support
        from scripts.sdk_cooked_character_wardrobe_state import extend_character_wardrobe_state
        from scripts.sdk_cooked_character_static_skill_state import extend_static_skill_state
        assets.update(extend_character_skill_state(assets['player'], assets['companion'], assets['dynamicSave'], runtime_profile['actions']))
        assets.update(extend_player_support(assets['player'], assets['companion'], assets['dynamicSave'], runtime_profile['actions']))
        assets.update(extend_character_wardrobe_state(assets['player'], assets['companion'], assets['dynamicSave'],
                                                     assets['staticSave'], rows_by_ordinal))
        static_skill = extend_static_skill_state(assets['player'], assets['staticSave'], list(runtime_profile['actions']))
        assets['player'], assets['staticSave'] = static_skill['player'], static_skill['staticSave']
        from scripts.sdk_cooked_character_complete_save import extend_remaining_save_routes
        complete_save = extend_remaining_save_routes(assets['player'],assets['companion'],assets['dynamicSave'],assets['staticSave'],runtime_profile['actions'])
        assets.update({key:complete_save[key] for key in ('player','companion','dynamicSave','staticSave')})
        from scripts.sdk_cooked_character_ui_routes import extend_character_ui_routes
        from scripts.sdk_cooked_character_wardrobe_ui import extend_character_wardrobe_ui
        ui_inputs = dict(runtime_ui_sources)
        ui_aliases = {'UI_main_character_select':'picker', 'UI_character_select_child_down':'childPicker'}
        for path in ui_inputs:
            stem = path.rsplit('/',1)[-1].removesuffix('.uasset')
            if stem in ui_aliases:
                ui_inputs[path] = assets[ui_aliases[stem]]
        ui_result = extend_character_ui_routes(ui_inputs, runtime_profile['actions'], labels,
                                               portrait_profiles=runtime_portrait_profiles)
        wardrobe_keys = [path for path in runtime_ui_sources if path.endswith('/cloth_box_main.uasset')]
        _require(len(wardrobe_keys) == 1, 'standard character requires exactly one cloth_box_main UI source')
        ui_result['assets'][wardrobe_keys[0]] = extend_character_wardrobe_ui(runtime_ui_sources[wardrobe_keys[0]], runtime_profile['actions'])
        for path, asset in ui_result['assets'].items():
            stem = path.rsplit('/',1)[-1].removesuffix('.uasset')
            key = ui_aliases.get(stem,stem)
            assets[key] = asset
        if runtime_profile['skills']:
            from scripts.sdk_cooked_blink_module import extend_blink_module
            assets['player'] = extend_blink_module(assets['player'], runtime_profile['skills'],
                                                   module_class=blink_module_class,
                                                   action_profiles=runtime_profile['actions'])
        from scripts.sdk_cooked_character_behavior_closure import extend_behavior_asset, REQUIRED_EXTERNAL
        for key, stem in (('player', 'Player_BP_Child'), ('companion', 'Player_BP_AI_friend')):
            assets[key] = extend_behavior_asset(assets[key], stem, runtime_profile['actions'], labels,
                skill_specialties={role: options['skillSpecialties'] for role,options in legacy_options.items()
                                   if 'skillSpecialties' in options} if key == 'companion' else None)
        from scripts.sdk_cooked_character_roster_progression import extend_roster_progression
        assets['player'] = extend_roster_progression(
            assets['player'], assets['dynamicSave'], runtime_profile['actions'],
        )
        behavior_paths = {}
        for path, source in behavior_sources.items():
            stem = path.rsplit('/',1)[-1].removesuffix('.uasset')
            if stem not in REQUIRED_EXTERNAL:
                continue
            assets[stem] = extend_behavior_asset(assets.get(stem, source), stem, runtime_profile['actions'], labels)
            behavior_paths[stem] = path
    required_packages = []
    if runtime_profile['skills']:
        required_packages.append(blink_module_class.rsplit('.', 1)[0])
    return {"assets": assets, "bindings": dict(bindings), "pendingRoutes": list(data["pendingRoutes"]),
            'runtimeAssetPaths': {'enemyDamage': 'G2_depart/Content/AA_actor_1/00_actor/MG_AI_enemy_slasher_main.uasset',
                                 **behavior_paths}
                if runtime_profile['actions'] else {},
            'runtimeUIAssetPaths': {ui_aliases.get(path.rsplit('/',1)[-1].removesuffix('.uasset'),path.rsplit('/',1)[-1].removesuffix('.uasset')): path
                                    for path in ui_result['assets']} | {
                'traitTable':'G2_depart/Content/player_character_BP/00_char_bp/skill_table/table/UI_table_ability.uasset',
                'traitPage':'G2_depart/Content/TD_Dynamic_Crosshair/UI_main_menu/UI_layer_3_ability.uasset',
                'traitHover':'G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/character_select/UI_character_skill_child.uasset'
            } if runtime_profile['actions'] else {},
            "requiredCookedPackages": required_packages}
