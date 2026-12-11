"""Cooked character-ability table adapter: clone the stock 8-row block per role."""
from __future__ import annotations

import copy

from .weapon_extension_sdk import _sync_namemap
from .weapon_id_allocator import rows

ROLE = "ability_character_type_"
TEXT_PREFIXES = ("ability_name_", "ability_view_")
BYTE_TYPE = "UAssetAPI.PropertyTypes.Objects.BytePropertyData, UAssetAPI"
MEMBER_PREFIX = "01_character_type_Enum::NewEnumerator"
STOCK_ROWS, BLOCK_ROWS, FIRST_ORDINAL, FIRST_ROW = 48, 8, 6, 49

def _row_name(row):
    return str(row["Name"])

def _fields(row):
    return row["Value"]

def _field_name(field):
    return str(field["Name"])

def _set_text(field, value):
    field["Flags"] = "CultureInvariant"
    field["HistoryType"] = "None"
    field["Namespace"] = None
    field["Value"] = None
    field["CultureInvariantString"] = value

def _role_field(row):
    matches = [f for f in _fields(row) if _field_name(f).startswith(ROLE)]
    if len(matches) != 1:
        raise ValueError("row %s must carry one %s field" % (_row_name(row), ROLE))
    field = matches[0]
    if field.get("$type") != BYTE_TYPE:
        raise ValueError("row %s has an invalid role property" % _row_name(row))
    return field

def _clone(template, member, name, description):
    row = copy.deepcopy(template)
    _role_field(row)["EnumValue"] = member
    for field in _fields(row):
        field_name = _field_name(field)
        for prefix, value in zip(TEXT_PREFIXES, (name, description)):
            if field_name.startswith(prefix):
                _set_text(field, value)
    return row

def _valid_member(member):
    return (isinstance(member, str) and member.startswith(MEMBER_PREFIX)
            and member[len(MEMBER_PREFIX):].isdigit())

def compile_character_ability_table(table, bindings, traits):
    """Return a deep-copied cooked table with one cloned 8-row block per ID."""
    if set(bindings) != set(traits):
        raise ValueError("bindings and traits must cover identical ContentIDs")
    cooked = copy.deepcopy(table)
    target_rows = rows(cooked)
    stock = list(target_rows)
    if len(stock) != STOCK_ROWS or {_row_name(r) for r in stock} != {str(i) for i in range(1, STOCK_ROWS + 1)}:
        raise ValueError("expected the exact stock rows 1..48")
    by_number = {int(row["Name"]): row for row in stock}
    templates = [by_number[number] for number in range(1, BLOCK_ROWS + 1)]
    for template in templates:
        _role_field(template)
        layout = [_field_name(f) for f in _fields(template)]
        if not all(sum(n.startswith(p) for n in layout) == 1 for p in TEXT_PREFIXES):
            raise ValueError("template %s needs one name and one description" % _row_name(template))
    ordinals = set()
    members = {_role_field(row)["EnumValue"] for row in stock}
    added = []
    for content_id in sorted(bindings):
        binding, entries = bindings[content_id], traits[content_id]
        ordinal, member = binding["ordinal"], binding["member"]
        if not isinstance(ordinal, int) or not FIRST_ORDINAL <= ordinal <= 254:
            raise ValueError("invalid ordinal for %s" % content_id)
        if ordinal in ordinals:
            raise ValueError("duplicate ordinal %d" % ordinal)
        if not _valid_member(member) or member in members:
            raise ValueError("invalid or duplicate member for %s" % content_id)
        ordinals.add(ordinal)
        members.add(member)
        if len(entries) != BLOCK_ROWS:
            raise ValueError("%s needs exactly 8 trait texts" % content_id)
        first = FIRST_ROW + (ordinal - FIRST_ORDINAL) * BLOCK_ROWS
        for offset, entry in enumerate(entries):
            name, description = entry["name"], entry["description"]
            if not isinstance(name, str) or not isinstance(description, str):
                raise ValueError("trait text for %s must be strings" % content_id)
            if not name.strip() or not description.strip():
                raise ValueError("trait text for %s must not be blank" % content_id)
            row = _clone(templates[offset], member, name, description)
            row["Name"] = str(first + offset)
            added.append(row)
    target_rows.extend(sorted(added, key=lambda row: int(_row_name(row))))
    _sync_namemap(cooked)
    return cooked


def compile_standard_character_ability_table(table, bindings, profiles):
    """Reuse a verified profile's eight trait rows, including localization keys."""
    cooked = copy.deepcopy(table)
    target = rows(cooked)
    if len(target) != STOCK_ROWS:
        raise ValueError('standard traits require the original 48 rows')
    stock = {int(r['Name']): r for r in target}
    if set(stock) != set(range(1, STOCK_ROWS + 1)):
        raise ValueError('standard traits require the original row identities')
    seen = set()
    for cid, binding in sorted(bindings.items()):
        ordinal = binding['ordinal']
        if type(ordinal) is not int or not FIRST_ORDINAL <= ordinal <= 254 or ordinal in seen:
            raise ValueError('invalid or duplicate standard trait role')
        if not _valid_member(binding['member']) or binding['member'] in {MEMBER_PREFIX+str(i) for i in range(6)}:
            raise ValueError('invalid standard trait member')
        seen.add(ordinal)
        donor = profiles.get(ordinal)
        if type(donor) is not int or not 0 <= donor <= 5:
            raise ValueError('standard traits require an action profile for each role')
        first = FIRST_ROW + (ordinal - FIRST_ORDINAL) * BLOCK_ROWS
        for offset in range(BLOCK_ROWS):
            row = copy.deepcopy(stock[donor * BLOCK_ROWS + offset + 1])
            row['Name'] = str(first + offset)
            _role_field(row)['EnumValue'] = binding['member']
            target.append(row)
    _sync_namemap(cooked)
    return cooked
