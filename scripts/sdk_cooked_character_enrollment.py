"""Extend the two measured v1.0.52 default character enrollment arrays."""
import re
from copy import deepcopy
from r7_merged_cooked_common import type_name

_ENUM = '01_character_type_Enum::NewEnumerator'
_STOCK = tuple(_ENUM + str(n) for n in (0, 1, 2, 5))
_STOCK_MEMBERS = {_ENUM + str(n) for n in range(6)}
_MEMBER = re.compile(re.escape(_ENUM) + r'(?:0|[1-9][0-9]*)')


def _tag(obj, expected):
    return isinstance(obj, dict) and type_name(obj) == expected


def _export(asset, name):
    if not isinstance(asset, dict):
        raise ValueError('asset must be an object')
    exports = asset.get('Exports')
    if not isinstance(exports, list):
        raise ValueError('asset.Exports must be a list')
    found = [e for e in exports if isinstance(e, dict) and e.get('ObjectName') == name]
    if len(found) != 1:
        raise ValueError('expected exactly one %s export' % name)
    return found[0]


def _array(export):
    data = export.get('Data')
    if not isinstance(data, list):
        raise ValueError('export.Data must be a list')
    props = [p for p in data if isinstance(p, dict) and p.get('Name') == 'character_select_array']
    if len(props) != 1 or not _tag(props[0], 'ArrayPropertyData'):
        raise ValueError('expected one character_select_array ArrayPropertyData')
    value = props[0].get('Value')
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError('character_select_array.Value must contain four bytes')
    for i, member in enumerate(_STOCK):
        item = value[i]
        if not _tag(item, 'BytePropertyData'):
            raise ValueError('selector entry must be BytePropertyData')
        fields = (item.get('Name'), item.get('ByteType'), item.get('EnumValue'), item.get('EnumType'))
        if fields != (str(i), 'FName', member, None):
            raise ValueError('unexpected stock selector entry')
    return props[0]


def _bindings(bindings):
    if not isinstance(bindings, dict):
        raise ValueError('bindings must be a mapping')
    for index, member in bindings.items():
        if isinstance(index, bool) or not isinstance(index, int) or not 6 <= index <= 254:
            raise ValueError('binding indices must be 6..254')
        if not isinstance(member, str) or not _MEMBER.fullmatch(member) or member in _STOCK_MEMBERS:
            raise ValueError('binding names must be qualified non-stock enum members')
    ordered = sorted(bindings.items())
    if len({member for _, member in ordered}) != len(ordered):
        raise ValueError('binding names must be distinct')
    return ordered


def _remember(asset, names):
    name_map = asset.get('NameMap')
    if not isinstance(name_map, list) or any(not isinstance(name, str) for name in name_map):
        raise ValueError('asset.NameMap must be a list of strings')
    for name in names:
        if name not in name_map:
            name_map.append(name)


def extend_default_enrollment(player_asset, static_save_asset, bindings: dict[int, str]):
    player, save = deepcopy(player_asset), deepcopy(static_save_asset)
    ordered = _bindings(bindings)
    arrays = (_array(_export(player, 'Default__Player_char_main_C')),
              _array(_export(save, 'Default__GG_save_S_C')))
    names = []
    for position, (_, member) in enumerate(ordered, start=4):
        name = str(position)
        names.extend((name, member))
        for array in arrays:
            item = deepcopy(array['Value'][-1])
            item.update(Name=name, EnumValue=member)
            array['Value'].append(item)
    for asset in (player, save):
        _remember(asset, names)
    return player, save
