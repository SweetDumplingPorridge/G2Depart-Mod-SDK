'''Extend cooked character-selector getters with pre-declared Widget fields.'''
import copy
import sdk_cooked_index_routes as ROUTES
import r7_merged_cooked_common as COOKED
import r71_ammo_shoot_bytecode as D
import r7_heavy_dualammo_common as HEAVY

GETTERS = ('get_all_character_select_slot', 'get_all_character_select_slot_by_type')
STOCK, FIRST, MAX_ORDINAL = 6, 6, 255

def _nodes(asset, fn):
    decoded = D.decode(asset, fn)
    rows = decoded['nodes'] if isinstance(decoded, dict) else decoded
    if not isinstance(rows, list): raise ValueError('decode produced no node report')
    return rows

def _pointer(elem):
    new = elem['Variable']['New']
    path = new['Path']
    owner = new['ResolvedOwner']
    if not isinstance(path, list) or len(path) != 1 or not isinstance(path[0], str) or not path[0]:
        raise ValueError('malformed Variable.New.Path')
    if isinstance(owner, bool) or not isinstance(owner, int) or owner <= 0:
        raise ValueError('malformed ResolvedOwner')
    return path[0], owner

def _getter(asset, name):
    fn = COOKED.function_export(asset, name)
    if not isinstance(fn, dict): raise ValueError('missing function ' + name)
    rows = _nodes(asset, fn)
    matches = [row for row in rows if row.get('kind') == 'EX_SetArray']
    if len(matches) != 1: raise ValueError(name + ': expected one EX_SetArray')
    row = matches[0]; code = fn.get('ScriptBytecode')
    if not isinstance(code, list): raise ValueError('ScriptBytecode missing')
    raw = code[row['index']]
    if not isinstance(raw, dict) or HEAVY.type_name(raw) != 'EX_SetArray': raise ValueError(name + ': raw row mismatch')
    elems = raw.get('Elements')
    if not isinstance(elems, list) or len(elems) != STOCK: raise ValueError(name + ': expected six elements')
    if any(HEAVY.type_name(elem) != 'EX_InstanceVariable' for elem in elems): raise ValueError(name + ': element kind mismatch')
    stock = [_pointer(elem) for elem in elems]; owner = stock[0][1]
    if any(item_owner != owner for _, item_owner in stock): raise ValueError(name + ': stock owners differ')
    return fn, row, raw, elems, elems[0], stock[0][0], owner, [item[0] for item in stock]

def _properties(asset, owner):
    exports = asset.get('Exports')
    if not isinstance(exports, list) or not 1 <= owner <= len(exports): raise ValueError('bad ResolvedOwner')
    props = exports[owner - 1].get('LoadedProperties')
    if not isinstance(props, list): raise ValueError('LoadedProperties missing')
    return props

def _record(props, name):
    for prop in props:
        if prop.get('Name') == name: return prop
    raise ValueError('field is not declared exactly: ' + name)

def _validate(asset, owner, donor_name, names):
    props = _properties(asset, owner); donor = _record(props, donor_name)
    donor_type, donor_class = donor.get('$type'), donor.get('PropertyClass')
    if 'FObjectProperty' not in str(donor_type): raise ValueError('donor is not an object property')
    name_map = asset.get('NameMap')
    if not isinstance(name_map, list): raise ValueError('NameMap missing')
    for name in names:
        if name not in name_map: raise ValueError(name + ' is not in NameMap')
        prop = _record(props, name)
        if prop.get('$type') != donor_type or prop.get('PropertyClass') != donor_class: raise ValueError(name + ' type mismatch')

def _size(node, asset):
    func = getattr(D, 'vm_size', None) or getattr(HEAVY, 'vm_size', None)
    if func is None: raise AttributeError('vm_size unavailable')
    value = func(node, asset)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0: raise ValueError('vm_size failed')
    return value

def _append(asset, fn, row, elems, donor, owner, names):
    clones, delta = [], 0
    for name in names:
        clone = copy.deepcopy(donor); clone['Variable']['New']['Path'] = [name]
        if _pointer(clone)[1] != owner: raise ValueError('clone owner changed')
        clones.append(clone); delta += _size(clone, asset)
    D.relocate(fn, row['address'] + row['size'], delta)
    elems.extend(clones)

def _fields(fields_by_ordinal):
    if not isinstance(fields_by_ordinal, dict) or not fields_by_ordinal: raise ValueError('fields must be a non-empty dict')
    ordinals = []
    for ordinal in fields_by_ordinal:
        if type(ordinal) is not int or ordinal < FIRST or ordinal >= MAX_ORDINAL: raise ValueError('ordinal must be a plain int in [6, 255)')
        name = fields_by_ordinal[ordinal]
        if not isinstance(name, str) or not name: raise ValueError('field name must be non-empty')
        ordinals.append(ordinal)
    ordinals.sort()
    names = [fields_by_ordinal[ordinal] for ordinal in ordinals]
    if len({name.casefold() for name in names}) != len(names): raise ValueError('field names must be unique')
    return ordinals, names

def extend_character_selector(asset, fields_by_ordinal):
    '''Return a deep-copied changed asset; never creates widgets or properties.'''
    ordinals, names = _fields(fields_by_ordinal)
    out = copy.deepcopy(asset)
    first = _getter(out, GETTERS[0]); second = _getter(out, GETTERS[1])
    if first[6] != second[6] or first[7] != second[7]: raise ValueError('stock getter shapes disagree')
    stock_names = {name.casefold() for name in first[7]}
    if any(name.casefold() in stock_names for name in names): raise ValueError('field already routed')
    _validate(out, first[6], first[5], names)
    _append(out, first[0], first[1], first[3], first[4], first[6], names)
    _append(out, second[0], second[1], second[3], second[4], second[6], names)
    D.decode(out, first[0]); D.decode(out, second[0])
    result = ROUTES.append_index_routes(
        out, GETTERS[1], {ordinal: FIRST + rank for rank, ordinal in enumerate(ordinals)},
        key_opcode='EX_ByteConst', value_opcode='EX_IntConst')
    return result
