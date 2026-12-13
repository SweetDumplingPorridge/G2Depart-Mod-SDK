'''Pure planning of SDK attachment DataTable rows (attach_data / attach_select).'''

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Any

from frameworks.weapon_framework import AssetOperation

from .content_lock import ContentID
from .content_registry import REGISTRY_SCHEMA
from .weapon_id_allocator import member_num, rows, value

__all__ = ('plan_attachment_data',)

ATTACHMENT_KIND = 'attachment'
WEAPON_KIND = 'weapon'
ENUM_PREFIX = 'MP_weapon_attach_type_Enum::NewEnumerator'
FLOAT32_MAX = 3.4028234663852886e38
DETAIL_FIELDS = frozenset({'weaponId', 'displayName', 'description', 'researchPoints'})
ATTACHMENT_SLOTS = {
    name: ENUM_PREFIX + str(index)
    for index, name in enumerate(('laser', 'grip', 'knife', 'stock', 'magazine', 'scope', 'muzzle', 'tripod'))
}
TEXT_NAMESPACE = 'G2ModSDK'
PENDING_ROUTES = ('ui', 'actor', 'research', 'save')


def _fail(message: str) -> None:
    raise ValueError(message)


def _text(candidate: Any, label: str) -> str:
    if not isinstance(candidate, str) or not candidate.strip():
        _fail(f'{label} must be a non-empty string')
    return candidate


def _positive(candidate: Any, label: str) -> int:
    if not isinstance(candidate, int) or isinstance(candidate, bool) or candidate <= 0:
        _fail(f'{label} must be a positive integer')
    return candidate


def _table(provider: Any, asset: str) -> dict[str, Mapping[str, Any]]:
    table: dict[str, Mapping[str, Any]] = {}
    for row in rows(provider.raw_json(asset)):
        if not isinstance(row, Mapping):
            _fail(f'{asset}: row must be an object')
        name = row.get('Name')
        if not isinstance(name, str) or not name.isdigit():
            _fail(f'{asset}: row name must be numeric')
        if name in table:
            _fail(f'{asset}: duplicate row {name}')
        table[name] = row
    if not table:
        _fail(f'{asset}: no stock rows')
    return table


def _suffix(enum_name: Any, label: str) -> int:
    if not isinstance(enum_name, str) or not enum_name.startswith(ENUM_PREFIX):
        _fail(f'{label} must be a known attach type enum')
    suffix = member_num(enum_name)
    if not isinstance(suffix, int) or isinstance(suffix, bool) or not 0 <= suffix <= 7:
        _fail(f'{label} must be NewEnumerator0..NewEnumerator7')
    return suffix


def _detail(content_id: str, record: Mapping[str, Any], verified_meshes) -> dict[str, Any]:
    detail = record.get('detail')
    if (not isinstance(detail, Mapping)
            or set(detail) - {'displayMesh', 'equippedMesh', 'equippedMeshComponent', 'equippedTransform',
                                'slot', 'donorAttachRow'} != DETAIL_FIELDS
            or not {'slot', 'donorAttachRow'} & detail.keys()):
        _fail(f'{content_id}: attachment requires slot or donorAttachRow and {sorted(DETAIL_FIELDS)}')
    if 'equippedTransform' in detail:
        from .weapon_presentation import _vector
        transform = detail['equippedTransform']
        if ('equippedMesh' not in detail or not isinstance(transform, dict) or not transform
                or transform.keys() - {'meshLocation', 'meshRotation', 'meshScale'}):
            _fail(f'{content_id}: equippedTransform needs equippedMesh and supported fields')
        for name, values in transform.items():
            _vector(values, name, content_id)
            if name == 'meshScale' and min(values) <= 0:
                _fail(f'{content_id}: equippedTransform requires positive scale')
    if 'equippedMeshComponent' in detail:
        component = detail['equippedMeshComponent']
        if ('equippedMesh' not in detail or not isinstance(component, str) or not component.isidentifier()):
            _fail(f'{content_id}: equippedMeshComponent must name a component for equippedMesh')
    if 'displayMesh' in detail and (verified_meshes is None or
                                  content_id not in verified_meshes or
                                  detail['displayMesh'] != verified_meshes[content_id]):
        _fail(f'{content_id}: displayMesh requires a verified owned asset through build-mixed')
    points = detail['researchPoints']
    if not isinstance(points, (int, float)) or isinstance(points, bool):
        _fail(f'{content_id}: detail.researchPoints must be numeric')
    try:
        points = float(points)
    except (OverflowError, ValueError):
        _fail(f'{content_id}: detail.researchPoints must fit Float32')
    if not math.isfinite(points) or not 0.0 <= points <= FLOAT32_MAX:
        _fail(f'{content_id}: detail.researchPoints must be finite, non-negative and fit Float32')
    return {
        'weaponId': _text(detail['weaponId'], f'{content_id}: detail.weaponId'),
        'donorAttachRow': (_positive(detail['donorAttachRow'], f'{content_id}: donorAttachRow')
                           if 'donorAttachRow' in detail else None),
        'slot': _text(detail['slot'], f'{content_id}: slot') if 'slot' in detail else None,
        'displayName': _text(detail['displayName'], f'{content_id}: detail.displayName'),
        'description': _text(detail['description'], f'{content_id}: detail.description'),
        'researchPoints': points,
    }


def _donor(data_rows: Mapping[str, Mapping[str, Any]], row_number: int, content_id: str) -> tuple[str, str]:
    row = data_rows.get(str(row_number))
    if row is None:
        _fail(f'{content_id}: donor {row_number} is not a stock attach_data row')
    for flag in ('attach_only_script', 'attach_have_script'):
        if value(row, flag) is not False:
            _fail(f'{content_id}: donor {flag} must be exactly false')
    slot_enum = value(row, 'attach_type_class')
    _suffix(slot_enum, f'{content_id}: donor attach_type_class')
    gun_type = _text(value(row, 'gun_type_class'), f'{content_id}: donor gun_type_class')
    return slot_enum, gun_type


def choose_attachment_donor(data_rows, gun_type, detail, content_id):
    slot = detail.get('slot')
    if slot is not None and slot not in ATTACHMENT_SLOTS:
        _fail(f'{content_id}: unknown attachment slot {slot}; choose from {", ".join(ATTACHMENT_SLOTS)}')
    wanted = ATTACHMENT_SLOTS.get(slot)
    donor = detail.get('donorAttachRow')
    if donor is not None:
        native_slot, native_gun = _donor(data_rows, donor, content_id)
        if native_gun != gun_type:
            _fail(f'{content_id}: stock attachment donor does not match the weapon donor')
        if wanted is not None and wanted != native_slot:
            _fail(f'{content_id}: stock attachment donor {donor} is incompatible with slot {slot}')
        return donor, native_slot
    for number in sorted(data_rows, key=int):
        row = data_rows[number]
        if (value(row, 'gun_type_class') == gun_type and value(row, 'attach_type_class') == wanted
                and value(row, 'attach_only_script') is False and value(row, 'attach_have_script') is False):
            return int(number), wanted
    _fail(f'{content_id}: no stock donor for slot {slot} on {gun_type}')


def _binding(weapon_id: str, weapon_bindings: Mapping[str, Any]) -> tuple[str, int]:
    record = weapon_bindings.get(weapon_id)
    if not isinstance(record, Mapping):
        _fail(f'{weapon_id}: an active weapon binding is required')
    member = _text(record.get('member'), f'{weapon_id}: member')
    if '::' not in member:
        _fail(f'{weapon_id}: member must be a full enum')
    return member, _positive(record.get('ordinal'), f'{weapon_id}: ordinal')


def _text_override(content_id: str, field: str, text: str) -> dict[str, str]:
    return {'text': text, 'key': f'{content_id}.{field}', 'namespace': TEXT_NAMESPACE}


def plan_attachment_data(registry: Mapping[str, Any], weapon_bindings: Mapping[str, Any],
                         provider: Any, *, verified_meshes=None, verified_equipped=None) -> dict[str, Any]:
    if not isinstance(registry, Mapping) or not isinstance(weapon_bindings, Mapping):
        _fail('registry and weapon_bindings must be objects')
    if registry.get('schema') != REGISTRY_SCHEMA:
        _fail('unsupported content registry schema')
    contents = registry.get('contents')
    if not isinstance(contents, Mapping):
        _fail('registry.contents must be an object')

    data_rows = _table(provider, 'attach_data')
    select_rows = _table(provider, 'attach_select')
    gun_rows = _table(provider, 'gun_data')
    data_hash = _text(provider.sha256('attach_data'), 'attach_data sha256')
    select_hash = _text(provider.sha256('attach_select'), 'attach_select sha256')
    data_max = max(int(name) for name in data_rows)
    select_max = max(int(name) for name in select_rows)

    templates: dict[tuple[str, str], list[str]] = {}
    for name, row in select_rows.items():
        weapon_type = value(row, 'weapon_type')
        attach_type = value(row, 'attach_type')
        if isinstance(weapon_type, str) and isinstance(attach_type, str):
            templates.setdefault((weapon_type, attach_type), []).append(name)

    plans: list[dict[str, Any]] = []
    used_rows: set[int] = set()
    for content_id in sorted(contents):
        record = contents[content_id]
        if not isinstance(record, Mapping) or record.get('kind') != ATTACHMENT_KIND:
            continue
        content_id = _text(content_id, 'content id')
        provenance = record.get('provenance')
        if not isinstance(provenance, Mapping):
            _fail(f'{content_id}: provenance must be an object')
        owner = _text(provenance.get('modId'), f'{content_id}: provenance.modId')
        ContentID.parse(content_id, owner=owner)
        detail = _detail(content_id, record, verified_meshes)
        if ('equippedMesh' in record['detail']
                and record['detail']['equippedMesh'] not in (verified_equipped or {}).get(content_id, ())):
            _fail(f'{content_id}: equippedMesh requires a verified owned asset through build-mixed')
        slot = _positive(record.get('slot'), f'{content_id}: slot')

        weapon_id = detail['weaponId']
        weapon = contents.get(weapon_id)
        if not isinstance(weapon, Mapping) or weapon.get('kind') != WEAPON_KIND:
            _fail(f'{content_id}: parent weapon {weapon_id} is not a registry weapon')
        weapon_provenance = weapon.get('provenance')
        if not isinstance(weapon_provenance, Mapping):
            _fail(f'{weapon_id}: provenance must be an object')
        weapon_owner = _text(weapon_provenance.get('modId'), f'{weapon_id}: provenance.modId')
        ContentID.parse(weapon_id, owner=weapon_owner)
        weapon_slot = _positive(weapon.get('slot'), f'{weapon_id}: slot')
        member, ordinal = _binding(weapon_id, weapon_bindings)
        origin_row = gun_rows.get(str(weapon['detail']['donorGunDataRow']))
        if origin_row is None:
            _fail(f'{content_id}: parent weapon has no stock donor row')
        gun_type = value(origin_row, 'gun_type')
        donor, slot_enum = choose_attachment_donor(data_rows, gun_type, detail, content_id)

        attach_row = data_max + slot
        if attach_row > 2**31 - 1 or str(attach_row) in data_rows or attach_row in used_rows:
            _fail(f'{content_id}: attachment row {attach_row} is not fresh')
        used_rows.add(attach_row)
        plans.append({
            'contentId': content_id,
            'owner': owner,
            'weaponId': weapon_id,
            'weaponOwner': weapon_owner,
            'weaponSlot': weapon_slot,
            'member': member,
            'ordinal': ordinal,
            'slot': slot,
            'slotEnum': slot_enum,
            'gunType': gun_type,
            'donor': str(donor),
            'attachRow': attach_row,
            'displayName': detail['displayName'],
            'description': detail['description'],
            'researchPoints': detail['researchPoints'],
        })

    cohorts: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in plans:
        cohorts.setdefault((item['weaponId'], item['slotEnum']), []).append(item)

    group_rows: dict[tuple[str, str], tuple[int, str]] = {}
    claimed: dict[int, tuple[str, str]] = {}
    for cohort in sorted(cohorts):
        members = sorted(cohorts[cohort], key=lambda item: item['attachRow'])
        matches: set[str] = set()
        for item in members:
            found = templates.get((item['gunType'], item['slotEnum']), ())
            if len(found) != 1:
                _fail(f'{cohort}: attach_select template is missing or ambiguous')
            matches.add(found[0])
        if len(matches) != 1:
            _fail(f'{cohort}: donors do not share one attach_select template')
        if len({item['weaponSlot'] for item in members}) != 1:
            _fail(f'{cohort}: inconsistent parent weapon slots')
        group_row = select_max + (members[0]['weaponSlot'] - 1) * 8 + _suffix(members[0]['slotEnum'], f'{cohort}: slot enum') + 1
        if str(group_row) in select_rows or group_row in claimed:
            _fail(f'{cohort}: attach_select row {group_row} is not fresh')
        claimed[group_row] = cohort
        group_rows[cohort] = (group_row, matches.pop())

    operations: list[AssetOperation] = []
    for item in plans:
        overrides = {
            'attach_type': item['attachRow'],
            'gun_type_class': {'enum': item['member']},
            'attach_name': _text_override(item['contentId'], 'name', item['displayName']),
            'attach_text': _text_override(item['contentId'], 'text', item['description']),
            'attach_need_point': item['researchPoints'],
        }
        operations.append(AssetOperation(
            mod=item['owner'],
            asset='attach_data',
            op='clone-row',
            row=str(item['attachRow']),
            value={'from': item['donor'], 'overrides': overrides},
            source_sha256=data_hash,
            precondition={'rowAbsent': True},
        ))

    for cohort in sorted(cohorts):
        members = sorted(cohorts[cohort], key=lambda item: item['attachRow'])
        group_row, template_name = group_rows[cohort]
        number_array = value(select_rows[template_name], 'attach_number_array')
        if not isinstance(number_array, list) or not number_array or not isinstance(number_array[0], Mapping):
            _fail(f'{cohort}: template attach_number_array must be a non-empty property list')
        numbers = []
        for index, item in enumerate(members):
            entry = copy.deepcopy(number_array[0])
            entry['Name'] = str(index)
            entry['Value'] = item['attachRow']
            numbers.append(entry)
        operations.append(AssetOperation(
            mod=members[0]['weaponOwner'],
            asset='attach_select',
            op='clone-row',
            row=str(group_row),
            value={'from': template_name, 'overrides': {'weapon_type': {'enum': members[0]['member']}, 'attach_number_array': numbers}},
            source_sha256=select_hash,
            precondition={'rowAbsent': True},
        ))

    bindings = {
        item['contentId']: {
            'contentId': item['contentId'],
            'weaponId': item['weaponId'],
            'slot': item['slot'],
            'slotEnum': item['slotEnum'],
            'member': item['member'],
            'donorAttachRow': int(item['donor']),
            'attachRow': item['attachRow'],
            'groupRow': group_rows[(item['weaponId'], item['slotEnum'])][0],
        }
        for item in plans
    }

    return {'bindings': bindings, 'operations': tuple(operations), 'missingRuntimeRoutes': list(PENDING_ROUTES)}
