"""Central 1.0.52 weapon batch compiler: pure source transforms, no game or output writes."""
from __future__ import annotations

from sdk.content_registry import compile_registry
from sdk.weapon_data_adapter import plan_weapon_data
from sdk.weapon_extension_sdk import merge_asset_operations
from sdk_cooked_weapon_picker import extend_picker
from sdk_cooked_index_routes import append_index_routes

UI_ROOT = "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys"
PICKER_PATHS = (f"{UI_ROOT}/weapon_box/UI_weapon_box_gun_child_1.uasset",
                f"{UI_ROOT}/weapon_select/UI_weapon_change_gun_child_1.uasset")
LOADOUT_PATHS = (f"{UI_ROOT}/weapon_box/UI_main_weapon_box.uasset",
                 f"{UI_ROOT}/weapon_select/UI_main_weapon_select.uasset")
ALLOWED_ASSETS = ("gun_enum", "gun_data", "gun_select", "actor_scale", "hand_location")
RUNTIME_PENDING = ("loadout", "equipment", "battle", "animations", "ai", "research", "save")
ROUTE_FUNCTION = "get_weapon_number_by_gun_type"


def _source_map(sources, required, label):
    if set(sources) != set(required):
        raise ValueError(f"{label} must map exactly {list(required)}: got {sorted(sources)}")
    for path, source in sources.items():
        if not path.endswith(".uasset") or not isinstance(source, dict):
            raise ValueError(f"invalid {label} source JSON envelope: {path}")
    return sources


def compile_weapon_batch(descriptors, limits, provider, pickers, loadouts, *, profile=None, previous=None,
                         scroll_donor=None):
    registry = compile_registry(descriptors, limits, profile=profile, previous=previous)
    contents = registry["contents"]
    kinds = sorted({record["kind"] for record in contents.values()})
    metadata = {"appliedKinds": [], "profileReady": False, "assetOrder": [],
                "unsupportedKinds": [kind for kind in kinds if kind != "weapon"],
                "sources": {"pickers": list(PICKER_PATHS), "loadouts": list(LOADOUT_PATHS)}}
    result = {"registry": registry, "bindings": {}, "assets": {},
              "pendingRuntimeRoutes": list(RUNTIME_PENDING), "metadata": metadata}
    if "weapon" not in kinds:
        return result
    plan = plan_weapon_data(registry, provider)
    bindings = plan["bindings"]
    result["bindings"] = bindings
    result["pendingRuntimeRoutes"] = list(dict.fromkeys([*RUNTIME_PENDING, *plan["missingRuntimeRoutes"]]))
    if not bindings:
        return result
    pickers = _source_map(pickers, PICKER_PATHS, "pickers")
    loadouts = _source_map(loadouts, LOADOUT_PATHS, "loadouts")
    merged = merge_asset_operations(provider, plan["operations"], allowed_assets=set(ALLOWED_ASSETS))
    by_key = {}
    for record in merged:
        if record.key not in ALLOWED_ASSETS:
            raise ValueError(f"unexpected weapon output: {record.key!r}")
        if not record.path.endswith(".uasset"):
            raise ValueError(f"weapon output is not a package member: {record.path!r}")
        if record.key in by_key:
            raise ValueError(f"duplicate weapon output: {record.key!r}")
        by_key[record.key] = record
    missing = [key for key in ALLOWED_ASSETS if key not in by_key]
    if missing:
        raise ValueError(f"missing allowed weapon outputs: {missing}")
    paths = [by_key[key].path for key in ALLOWED_ASSETS] + [*PICKER_PATHS, *LOADOUT_PATHS]
    seen = {}
    for path in paths:
        folded = path.casefold()
        if folded in seen:
            raise ValueError(f"case-fold path collision: {seen[folded]!r} vs {path!r}")
        seen[folded] = path
    assets = {by_key[key].path: by_key[key].json for key in ALLOWED_ASSETS}
    select_table = by_key["gun_select"].json
    for path in PICKER_PATHS:
        assets[path] = extend_picker(pickers[path], bindings, select_table, scroll_donor=scroll_donor)
    routes = {binding["ordinal"]: binding["gunDataRow"] for binding in bindings.values()}
    for path in LOADOUT_PATHS:
        assets[path] = append_index_routes(loadouts[path], ROUTE_FUNCTION, routes,
                                           key_opcode="EX_ByteConst", value_opcode="EX_IntConst")
    result["assets"] = assets
    metadata["appliedKinds"] = ["weapon"]
    result["metadata"]["assetOrder"] = list(assets)
    return result
