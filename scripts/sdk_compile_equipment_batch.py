'''Compose weapon compilation and attachment planning into one equipment batch.'''

from __future__ import annotations

from sdk_compile_weapon_batch import compile_weapon_batch
from sdk_cooked_weapon_rig import extend_rig_routes
from sdk.attachment_data_adapter import plan_attachment_data
from sdk.weapon_extension_sdk import merge_asset_operations
from sdk.weapon_id_allocator import rows, value

ATTACHMENT = 'attachment'
ATTACHMENT_ASSETS = {'attach_data', 'attach_select'}
ACTOR_DIR = 'G2_depart/Content/player_character_BP/01_aya/bp/'
ACTOR_NAMES = (ACTOR_DIR + 'Player_BP_Child.uasset', ACTOR_DIR + 'Player_BP_AI_friend.uasset')


def compile_equipment_batch(descriptors, limits, provider, pickers, loadouts, actor_sources, *, profile=None,
                            previous=None, scroll_donor=None):
    result = compile_weapon_batch(descriptors, limits, provider, pickers, loadouts, profile=profile,
                                  previous=previous, scroll_donor=scroll_donor)
    registry, bindings, metadata = result['registry'], result['bindings'], dict(result['metadata'])
    kinds = {item['kind'] for item in registry['contents'].values()}

    if ATTACHMENT in kinds and not bindings:
        raise ValueError('attachment descriptors require a parent weapon (missing parent)')
    if not bindings and ATTACHMENT not in kinds:
        result['attachmentBindings'] = {}
        return result
    if set(actor_sources) != set(ACTOR_NAMES):
        raise ValueError('actor_sources must name the two proven Aya actor assets')

    enum_by_full = {
        entry['Item1']: entry['Item2']
        for entry in provider.raw_json('gun_enum')['Exports'][0]['Enum']['Names']
    }
    stock_rows = {row['Name']: row for row in rows(provider.raw_json('gun_data'))}
    donors = {}
    for cid, binding in bindings.items():
        detail = registry['contents'][cid]['detail']
        row = stock_rows[str(detail['donorGunDataRow'])]
        donor_ordinal = enum_by_full[value(row, 'gun_type')]
        donors[binding['ordinal']] = donor_ordinal

    assets = dict(result['assets'])
    seen = {str(path).casefold() for path in assets}

    def add(path, payload):
        key = str(path).casefold()
        if key in seen:
            raise ValueError('asset path collision: ' + str(path))
        seen.add(key)
        assets[path] = payload

    plan = (plan_attachment_data(registry, bindings, provider)
            if ATTACHMENT in kinds else {'bindings': {}, 'operations': (), 'missingRuntimeRoutes': ()})
    for item in merge_asset_operations(provider, plan['operations'], allowed_assets=ATTACHMENT_ASSETS):
        add(item.path, item.json)
    for path in ACTOR_NAMES:
        add(path, extend_rig_routes(actor_sources[path], donors))

    metadata['assetOrder'] = list(assets)
    applied = list(metadata.get('appliedKinds', ()))
    unsupported = list(metadata.get('unsupportedKinds', ()))
    if plan['operations']:
        applied.append(ATTACHMENT)
        unsupported = [kind for kind in unsupported if kind != ATTACHMENT]
    metadata['appliedKinds'] = applied
    metadata['unsupportedKinds'] = unsupported

    result['assets'] = assets
    result['metadata'] = metadata
    result['attachmentBindings'] = plan['bindings']
    pending = list(result.get('pendingRuntimeRoutes', ()))
    pending.extend(plan.get('missingRuntimeRoutes', ()))
    result['pendingRuntimeRoutes'] = list(dict.fromkeys(pending))
    return result
