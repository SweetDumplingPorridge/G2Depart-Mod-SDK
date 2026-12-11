'''Offline weapon data planning for the G2 mod SDK.

Registry contents in, pure AssetOperation data out. Weapon vertical only:
the enum member plus the four weapon tables, no runtime route work.
'''

from collections.abc import Mapping
import math
import struct

from frameworks.weapon_framework import AssetOperation

from .content_lock import ContentID
from .content_registry import REGISTRY_SCHEMA
from .weapon_id_allocator import member_num, rows, value

PLAN_SCHEMA = 'g2.weapon-data-plan.1052.v1'
ASSET_GUN_ENUM = 'gun_enum'
ASSET_GUN_DATA = 'gun_data'
ASSET_GUN_SELECT = 'gun_select'
ASSET_ACTOR_SCALE = 'actor_scale'
ASSET_HAND_LOCATION = 'hand_location'
TABLE_ASSETS = (ASSET_GUN_DATA, ASSET_GUN_SELECT, ASSET_ACTOR_SCALE, ASSET_HAND_LOCATION)

MISSING_RUNTIME_ROUTES = ('hud', 'model_animation', 'loadout', 'save', 'research')
MAX_ENUM_BYTE = 255
DEFAULT_NAMESPACE = 'G2ModSDK'

# asset, donor detail field, stock enum column, binding field
_TABLE_SPECS = (
    (ASSET_GUN_DATA, 'donorGunDataRow', 'gun_type', 'gunDataRow'),
    (ASSET_GUN_SELECT, 'donorGunSelectRow', 'gun_type', 'selectRow'),
    (ASSET_ACTOR_SCALE, 'donorScaleRow', 'weapon_type', 'scaleRow'),
    (ASSET_HAND_LOCATION, 'donorHandRow', 'weapon_type', 'handRow'),
)
_DETAIL_FIELDS = frozenset(('displayCN', 'displayEN') + tuple(spec[1] for spec in _TABLE_SPECS))
_BASE_STATS = {
    'damage': ('gun_damage', 'nonnegative'),
    'shotIntervalSeconds': ('shooting_delay', 'positive'),
    'spread': ('shooting_spread', 'nonnegative'),
    'recoilUp': ('shooting_recoil_up', 'signed'),
    'recoilLeft': ('shooting_recoil_left', 'signed'),
    'recoilRight': ('shooting_recoil_right', 'signed'),
    'range': ('shooting_range', 'positive'),
    'reloadSeconds': ('reload_time', 'positive'),
    'emptyReloadSeconds': ('reload_time_on_hook', 'positive'),
    'magazineCapacity': ('ammo_max', 'integer'),
}


class WeaponDataPlanError(ValueError):
    '''Raised when the registry or stock provider data is inconsistent.'''


def weapon_stat_overrides(stats):
    """Validate author-facing fields and return exact serialized GunData values."""
    if not isinstance(stats, Mapping) or not stats:
        raise WeaponDataPlanError('baseStats must be a non-empty object')
    result = {}
    for name, amount in stats.items():
        if name not in _BASE_STATS:
            raise WeaponDataPlanError(f'baseStats.{name} is unsupported')
        column, domain = _BASE_STATS[name]
        label = f'baseStats.{name}'
        if domain == 'integer':
            if type(amount) is not int or not 1 <= amount <= 2**31 - 1:
                raise WeaponDataPlanError(f'{label} must be a positive int32')
            result[column] = amount
            continue
        if type(amount) not in (int, float):
            raise WeaponDataPlanError(f'{label} must be numeric')
        try:
            exact, = struct.unpack('<f', struct.pack('<f', amount))
        except (OverflowError, struct.error) as exc:
            raise WeaponDataPlanError(f'{label} must fit a finite Float32') from exc
        if not math.isfinite(exact):
            raise WeaponDataPlanError(f'{label} must fit a finite Float32')
        if domain == 'positive' and exact <= 0:
            raise WeaponDataPlanError(f'{label} must remain positive as Float32')
        if domain == 'nonnegative' and amount < 0:
            raise WeaponDataPlanError(f'{label} must be non-negative')
        result[column] = exact
    return result


def _enum_ref(raw, asset, field):
    if isinstance(raw, str) and '::' in raw:
        return raw
    if isinstance(raw, dict) and set(raw) == {'enum'} and isinstance(raw['enum'], str):
        return raw['enum']
    raise WeaponDataPlanError(f'{asset} donor {field} is not an enum member reference')


def _stock_table(provider, asset):
    table = {}
    for row in rows(provider.raw_json(asset)):
        row_id = int(row['Name'])
        if row_id in table:
            raise WeaponDataPlanError(f'{asset} repeats row {row_id}')
        table[row_id] = row
    if not table:
        raise WeaponDataPlanError(f'{asset} has no stock rows')
    return table


def _sha(provider, asset):
    digest = provider.sha256(asset)
    if not isinstance(digest, str) or not digest:
        raise WeaponDataPlanError(f'{asset} has no sha256 digest')
    return digest


def _localized(text, content_id, suffix):
    return {'text': text, 'namespace': DEFAULT_NAMESPACE, 'key': f'{content_id}.{suffix}'}


def _read_enum(provider):
    exports = provider.raw_json(ASSET_GUN_ENUM)['Exports']
    if len(exports) != 1:
        raise WeaponDataPlanError('gun_enum must have exactly one export')
    items = exports[0]['Enum']['Names']
    names = []
    members = {}
    for item in items:
        full = item['Item1']
        number = item['Item2']
        if not isinstance(full, str) or '::' not in full:
            raise WeaponDataPlanError('gun_enum member is not namespace qualified')
        if isinstance(number, bool) or not isinstance(number, int):
            raise WeaponDataPlanError(f'gun_enum member {full} value is not an integer')
        names.append(full)
        members[full] = number
    namespaces = {full.rsplit('::', 1)[0] for full in names}
    if namespaces != {'00_gun_type'}:
        raise WeaponDataPlanError('gun_enum has an unexpected namespace')
    namespace = '00_gun_type'
    sentinels = [full for full in names if full.endswith('_MAX')]
    if len(sentinels) != 1:
        raise WeaponDataPlanError('gun_enum must have exactly one _MAX sentinel')
    numbered = {}
    for full in names:
        if full == sentinels[0]:
            continue
        number = member_num(full)
        if number is not None:
            numbered[full] = number
    if not numbered:
        raise WeaponDataPlanError('gun_enum has no numbered members')
    maximum = max(numbered.values())
    if sorted(numbered.values()) != list(range(min(numbered.values()), maximum + 1)):
        raise WeaponDataPlanError('gun_enum numbered suffixes are not contiguous')
    sentinel = members[sentinels[0]]
    if sentinel > MAX_ENUM_BYTE or sorted(members.values()) != list(range(sentinel + 1)) or len(members) != len(names):
        raise WeaponDataPlanError('gun_enum has invalid stock ordinals or sentinel')
    top = [full for full, number in numbered.items() if number == maximum]
    prefix = top[0].rsplit('::', 1)[1].rstrip('0123456789')
    if not prefix:
        raise WeaponDataPlanError('gun_enum numbered members have no name prefix')
    return namespace, prefix, maximum, sentinel, members


def _weapon_slot_ceiling(lock):
    ceiling = 0
    for table in ('slots', 'tombstones'):
        for key, slot in lock[table].items():
            if ContentID.parse(key).kind == 'weapon':
                ceiling = max(ceiling, slot)
    return ceiling


def _overrides(asset, item):
    reference = {'enum': item['qualified']}
    content_id = item['content_id']
    display_cn = item['detail']['displayCN']
    display_en = item['detail']['displayEN']
    if asset == ASSET_GUN_DATA:
        return {
            'gun_type': reference,
            'gun_type_number': item['rows'][ASSET_GUN_DATA],
            'gun_name': _localized(display_cn, content_id, 'cn'),
            **item['stats'],
        }
    if asset == ASSET_GUN_SELECT:
        return {
            'gun_type': reference,
            'gun_name_CN': _localized(display_cn, content_id, 'cn'),
            'gun_name_EN': _localized(display_en, content_id, 'en'),
        }
    return {'weapon_type': reference}


def plan_weapon_data(registry, provider, *, verified_appearance=None):
    '''Plan offline weapon data operations from a trusted compiler registry.'''
    if registry.get('schema') != REGISTRY_SCHEMA:
        raise WeaponDataPlanError('unsupported content registry schema')
    contents = registry['contents']
    lock = registry['contentLock']
    namespace, prefix, maximum, sentinel, stock_members = _read_enum(provider)
    ceiling = _weapon_slot_ceiling(lock)
    if sentinel + ceiling > MAX_ENUM_BYTE:
        raise WeaponDataPlanError('gun_enum byte capacity exceeded')
    tables = {asset: _stock_table(provider, asset) for asset in TABLE_ASSETS}
    shared_row_base = max(max(tables[asset]) for asset in (ASSET_GUN_DATA, ASSET_ACTOR_SCALE, ASSET_HAND_LOCATION))
    select_row_base = max(tables[ASSET_GUN_SELECT])
    shas = {}
    for asset in (ASSET_GUN_ENUM,) + TABLE_ASSETS:
        shas[asset] = _sha(provider, asset)
    entries = []
    for key, entry in contents.items():
        kind = entry['kind']
        if kind != 'weapon':
            continue
        slot = entry['slot']
        mod_id = entry['provenance']['modId']
        parsed = ContentID.parse(key, owner=mod_id)
        if parsed.kind != kind:
            raise WeaponDataPlanError(f'{key} canonical kind disagrees with entry kind')
        if key in lock['tombstones']:
            raise WeaponDataPlanError(f'{key} is tombstoned')
        if lock['slots'].get(key) != slot:
            raise WeaponDataPlanError(f'{key} slot disagrees with contentLock')
        entries.append((slot, key, entry, mod_id))
    entries.sort(key=lambda item: item[0])
    used = {asset: set() for asset in TABLE_ASSETS}
    ordinals = set()
    planned = []
    for slot, key, entry, mod_id in entries:
        detail = entry['detail']
        if set(detail) - {'baseStats', 'appearance'} != _DETAIL_FIELDS:
            raise WeaponDataPlanError(f'{key} detail fields are not strict')
        if 'appearance' in detail and key not in (verified_appearance or {}):
            raise WeaponDataPlanError(f'{key}: appearance requires a verified owned asset through build-mixed')
        try:
            stats = weapon_stat_overrides(detail['baseStats']) if 'baseStats' in detail else {}
        except WeaponDataPlanError as exc:
            raise WeaponDataPlanError(f'{key}: {exc}') from exc
        display_cn = detail['displayCN']
        display_en = detail['displayEN']
        if not isinstance(display_cn, str) or not display_cn:
            raise WeaponDataPlanError(f'{key} displayCN must be a non-empty string')
        if not isinstance(display_en, str) or not display_en:
            raise WeaponDataPlanError(f'{key} displayEN must be a non-empty string')
        rows_for = {}
        donors = {}
        donor_member = None
        for asset, donor_field, enum_field, _ in _TABLE_SPECS:
            donor = detail[donor_field]
            if isinstance(donor, bool) or not isinstance(donor, int) or donor <= 0:
                raise WeaponDataPlanError(f'{key} {donor_field} must be a positive integer')
            table = tables[asset]
            if donor not in table:
                raise WeaponDataPlanError(f'{key} {donor_field} {donor} is not a stock {asset} row')
            member = _enum_ref(value(table[donor], enum_field), asset, enum_field)
            if member not in stock_members:
                raise WeaponDataPlanError(f'{asset} donor {donor} names an unknown enum member')
            if stock_members[member] == sentinel:
                raise WeaponDataPlanError(f'{asset} donor {donor} names the enum sentinel')
            if donor_member is None:
                donor_member = member
            elif donor_member != member:
                raise WeaponDataPlanError(f'{key} donors disagree on enum member')
            row_base = select_row_base if asset == ASSET_GUN_SELECT else shared_row_base
            new_row = row_base + slot
            if new_row in table or new_row in used[asset]:
                raise WeaponDataPlanError(f'{asset} row {new_row} is already allocated')
            used[asset].add(new_row)
            rows_for[asset] = new_row
            donors[asset] = donor
        ordinal = sentinel + slot - 1
        if ordinal > MAX_ENUM_BYTE or ordinal in ordinals:
            raise WeaponDataPlanError(f'{key} enum value {ordinal} is unavailable')
        ordinals.add(ordinal)
        short_member = prefix + str(maximum + slot)
        qualified = namespace + '::' + short_member
        if qualified in stock_members:
            raise WeaponDataPlanError(f'{qualified} already exists in gun_enum')
        planned.append({
            'content_id': key,
            'mod_id': mod_id,
            'detail': detail,
            'stats': stats,
            'ordinal': ordinal,
            'donor_ordinal': stock_members[donor_member],
            'short_member': short_member,
            'qualified': qualified,
            'rows': rows_for,
            'donors': donors,
        })
    operations = []
    bindings = {}
    for item in planned:
        key = item['content_id']
        operations.append(AssetOperation(
            mod=item['mod_id'],
            asset=ASSET_GUN_ENUM,
            op='enum-insert',
            row=None,
            value={
                'member': item['short_member'],
                'value': item['ordinal'],
                'display_cn': item['detail']['displayCN'],
            },
            source_sha256=shas[ASSET_GUN_ENUM],
        ))
        binding = {'ordinal': item['ordinal'], 'member': item['qualified']}
        for asset, _, _, binding_field in _TABLE_SPECS:
            operations.append(AssetOperation(
                mod=item['mod_id'],
                asset=asset,
                op='clone-row',
                row=str(item['rows'][asset]),
                value={
                    'from': str(item['donors'][asset]),
                    'overrides': _overrides(asset, item),
                },
                source_sha256=shas[asset],
                precondition={'rowAbsent': True},
            ))
            binding[binding_field] = item['rows'][asset]
        bindings[key] = binding
    return {
        'schema': PLAN_SCHEMA,
        'bindings': bindings,
        'donorOrdinals': {item['ordinal']: item['donor_ordinal'] for item in planned},
        'missingRuntimeRoutes': tuple(MISSING_RUNTIME_ROUTES),
        'operations': tuple(operations),
    }
