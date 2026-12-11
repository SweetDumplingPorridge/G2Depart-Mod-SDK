"""Add independent attachment storage and native map routing to equipment menus."""
from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r7_merged_cooked_common import function_export, named_export, switches_in, verify_blueprint_structure
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph


_SLOT_ENUM = 'MP_weapon_attach_name_Enum'
_STOCK_DONORS = tuple(
    f'weapon_{side}{slot}_attach_pistol_light'
    for side in ('', 'AI_') for slot in range(1, 4)
)
_SWITCHES = {
    'get_weapon_attach_map_by_slot_number_and_weapon': (2, 6, 'ordinal'),
    'change_attach_and_update': (2, 12, 'ordinal'),
    'get_attach_number_by_weapon': (1, 3, 'gunDataRow'),
}


def weapon_attachment_fields(ordinal):
    """Return new field names and their native schema donors for one weapon."""
    if type(ordinal) is not int or not 13 <= ordinal <= 254:
        raise ValueError('invalid SDK weapon ordinal')
    return {f'{donor.removesuffix("pistol_light")}sdk_o{ordinal}': donor for donor in _STOCK_DONORS}


def _names(asset, *names):
    seen = set(asset['NameMap'])
    for name in names:
        if name not in seen:
            asset['NameMap'].append(name)
            seen.add(name)


def _slot_defaults(native):
    pairs = {}
    prefix = _SLOT_ENUM + '::NewEnumerator'
    for pair in native['Value']:
        if (len(pair) != 2 or pair[0].get('ByteType') != 'FName'
                or not pair[0].get('EnumValue', '').startswith(prefix)
                or vm.type_name(pair[1]) != 'IntPropertyData'):
            raise ValueError('stock attachment map default has changed')
        slot = int(pair[0]['EnumValue'][len(prefix):])
        if slot in pairs:
            raise ValueError('duplicate stock slot default')
        pairs[slot] = pair
    if not pairs:
        raise ValueError('stock attachment map lacks default slot keys')
    return pairs


def _append_maps(asset, class_name, native_templates, fields, requested_slots):
    cls = named_export(asset, class_name)
    cdo = named_export(asset, 'Default__' + class_name)
    properties = {row['Name']: row for row in cls['LoadedProperties']}
    defaults = {row['Name'] for row in cdo['Data']}
    for ordinal, local_fields in fields.items():
        for name, donor in local_fields.items():
            if name in properties or name in defaults:
                raise ValueError(f'{class_name}: duplicate SDK attachment field {name}')
            prop = deepcopy(properties[donor])
            key, value = prop['KeyProp'], prop['ValueProp']
            if (prop['SerializedType'], key['SerializedType'], value['SerializedType']) != (
                    'MapProperty', 'ByteProperty', 'IntProperty'):
                raise ValueError(f'{class_name}: unexpected stock map schema {donor}')
            enum = key['Enum']
            if enum >= 0 or asset['Imports'][-enum - 1]['ObjectName'] != _SLOT_ENUM:
                raise ValueError(f'{class_name}: unexpected slot-key enum')
            prop['Name'] = key['Name'] = name
            value['Name'] = name + '_Value'
            cls['LoadedProperties'].append(prop)
            native = native_templates[donor]
            by_slot = _slot_defaults(native)
            requested = requested_slots.get(ordinal, tuple(by_slot))
            if not set(requested) <= by_slot.keys():
                raise ValueError(f'{class_name}: unknown attachment slot for {ordinal}')
            data = dict(deepcopy(native), Name=name, Value=[])
            for slot in sorted(requested):
                key, value = deepcopy(by_slot[slot])
                key['Name'] = value['Name'] = name
                value['Value'] = -1
                data['Value'].append([key, value])
            cdo['Data'].append(data)
            _names(asset, name, prop['ValueProp']['Name'],
                   *(entry[0]['EnumValue'] for entry in data['Value']))


def _replace_field(node, donor, field):
    value = deepcopy(node)
    for part in vm.walk(value):
        if vm.type_name(part) == 'FFieldPath' and part.get('Path') == [donor]:
            part['Path'] = [field]
    return value


def _switch_routes(asset, function, donor_slot, expected, binding_key, bindings, fields):
    before = capture_graph(asset, function)
    code = function_export(asset, function)['ScriptBytecode']
    count = 0
    for selector in switches_in(code):
        cases = {case['CaseIndexValueTerm'].get('Value'): case for case in selector['Cases']}
        template = cases.get(donor_slot)
        if template is None or vm.type_name(template['CaseTerm']) != 'EX_InstanceVariable':
            continue
        donor = vm.variable_name(template['CaseTerm'])
        if donor not in _STOCK_DONORS:
            continue
        count += 1
        for ordinal, binding in bindings.items():
            index = binding[binding_key]
            if index in cases:
                raise ValueError(f'{function}: existing case {index}')
            field, = (name for name, original in fields[ordinal].items() if original == donor)
            case = _replace_field(template, donor, field)
            case['CaseIndexValueTerm']['Value'] = index
            selector['Cases'].append(case)
    if count != expected:
        raise ValueError(f'{function}: expected {expected} native map switches, found {count}')
    relocate_graph(asset, function, before)
    return count * len(fields)


def _widget_copies(asset, function, expected, fields):
    before = capture_graph(asset, function)
    fn = function_export(asset, function)
    updated, count = [], 0
    for op in fn['ScriptBytecode']:
        updated.append(op)
        if vm.type_name(op) != 'EX_Let':
            continue
        path = op['Value']['New']['Path']
        if len(path) != 1 or path[0] not in _STOCK_DONORS:
            continue
        donor = path[0]
        count += 1
        for local_fields in fields.values():
            field, = (name for name, original in local_fields.items() if original == donor)
            updated.append(_replace_field(op, donor, field))
    if count != expected:
        raise ValueError(f'{function}: expected {expected} native map copies, found {count}')
    fn['ScriptBytecode'] = updated
    relocate_graph(asset, function, before)
    return count * len(fields)


def _widget_routes(asset, is_box, bindings, fields):
    route_counts = {
        fn: _switch_routes(asset, fn, donor, count, key, bindings, fields)
        for fn, (donor, count, key) in _SWITCHES.items()
    }
    for fn, count in (
        ('update_player_weapon_attach', 3), ('update_AI_weapon_attach', 3),
        ('save_BP_attach_type' if is_box else 'save_BP_null_attach_type', 9 if is_box else 6),
    ):
        route_counts[fn] = _widget_copies(asset, fn, count, fields)
    return route_counts


def extend_equipment_attachment_routes(weapon_box, weapon_select, player_main, dynamic_save, bindings, *,
                                       slot_ordinals_by_weapon=None):
    """Extend menus and shared classes, leaving actor bank-transaction wiring to the host."""
    fields, by_ordinal, data_rows = {}, {}, set()
    for binding in bindings.values():
        ordinal, row = binding['ordinal'], binding['gunDataRow']
        if type(row) is not int or not 9 < row <= 2**31 - 1 or row in data_rows or ordinal in by_ordinal:
            raise ValueError('invalid or duplicate SDK weapon loadout binding')
        fields[ordinal] = weapon_attachment_fields(ordinal)
        by_ordinal[ordinal] = binding
        data_rows.add(row)
    if not fields:
        raise ValueError('equipment attachment routing requires registered weapons')
    by_ordinal = dict(sorted(by_ordinal.items()))
    fields = {ordinal: fields[ordinal] for ordinal in by_ordinal}
    slots = {}
    for ordinal, requested in (slot_ordinals_by_weapon or {}).items():
        requested = tuple(requested)
        if (ordinal not in by_ordinal or not requested or len(requested) != len(set(requested))
                or any(type(slot) is not int or not 0 <= slot <= 254 for slot in requested)):
            raise ValueError('invalid attachment slot declarations')
        slots[ordinal] = requested

    box, select, parent, bank = deepcopy((weapon_box, weapon_select, player_main, dynamic_save))
    native_templates = {item['Name']: item for item in
                        named_export(bank, 'Default__GG_save_D_C')['Data'] if item['Name'] in _STOCK_DONORS}
    for asset, name in (
        (box, 'UI_main_weapon_box_C'), (select, 'UI_main_weapon_select_C'),
        (parent, 'Player_char_main_C'), (bank, 'GG_save_D_C'),
    ):
        _append_maps(asset, name, native_templates, fields, slots)
    evidence = {
        'weaponBox': _widget_routes(box, True, by_ordinal, fields),
        'weaponSelect': _widget_routes(select, False, by_ordinal, fields),
    }
    for asset in (box, select, parent, bank):
        verify_blueprint_structure(asset)
    return {'weaponBox': box, 'weaponSelect': select, 'playerMain': parent, 'dynamicSave': bank,
            'fields': fields, 'routeEvidence': evidence}
