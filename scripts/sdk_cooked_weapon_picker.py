'''SDK-M1-WEAPON-PICKER: append trusted weapon bindings to the stock picker.'''

import copy

import r7_heavy_dualammo_common as C
import r7_merged_cooked_common as K
import r71_ammo_shoot_bytecode as D
import sdk_cooked_picker_primitives as picker
import r72_ui_picker_live_parity as LP
import sdk_cooked_index_routes as ROUTES
from sdk.weapon_id_allocator import rows

NAMESPACE, DONOR_ROW = 'G2ModSDK', 6


def _fit_rows_to_content(asset):
    # The stock canvas children provide their own height. Fill would distribute
    # the viewport height across all rows instead of reserving their natural size.
    slots = K.property_value(K.named_export(asset, 'VerticalBox_88'), 'Slots')
    for entry in slots:
        slot = asset['Exports'][entry['Value'] - 1]
        size = K.property_value(slot, 'Size')
        rule, = (p for p in size if p['Name'] == 'SizeRule')
        if rule.get('EnumType') != 'ESlateSizeRule' or rule.get('EnumValue') != 'ESlateSizeRule::Fill':
            raise ValueError('primary picker row size rule changed')
        rule['EnumValue'] = 'ESlateSizeRule::Automatic'
    from scripts.sdk_cooked_imports import add_names
    add_names(asset, ('ESlateSizeRule::Automatic',))


def _text(row, prop):
    return K.find_property(row, prop)['CultureInvariantString']


def _name(entry, slot):
    donor, prefix = entry
    return prefix + donor[len(prefix):].replace(str(DONOR_ROW), str(slot), 1)


def extend_picker(asset, bindings, select_table, *, scroll_donor=None):
    new_asset = copy.deepcopy(asset)
    if not bindings:
        return new_asset
    items = sorted(bindings.values(), key=lambda entry: entry['ordinal'])
    if len({entry['ordinal'] for entry in items}) != len(items):
        raise ValueError('duplicate picker weapon ordinals')
    if len({entry['selectRow'] for entry in items}) != len(items):
        raise ValueError('duplicate picker select rows')
    select_rows = {row['Name']: row for row in rows(select_table)}
    slots = K.property_value(K.named_export(new_asset, 'VerticalBox_88'), 'Slots')
    widget_class, = (item for item in new_asset['Exports'] if C.type_name(item) == 'ClassExport')
    fields = widget_class['LoadedProperties']
    original_count, created = len(slots), []
    for index, binding in enumerate(items):
        ordinal, select_row = binding['ordinal'], binding['selectRow']
        slot = original_count + index + 1
        if len(slots) != slot - 1:
            raise ValueError('picker slot count drift at row %d' % slot)
        row = select_rows[str(select_row)]
        handler = 'G2SDK_WeaponSlot%d_OnClicked' % slot
        K.clone_picker_row(new_asset, new_row=slot, select_row=select_row,
                           display_cn=_text(row, 'gun_name_CN'),
                           display_en=_text(row, 'gun_name_EN'),
                           handler=handler, namespace=NAMESPACE, donor_row=DONOR_ROW,
                           expand_canvas=scroll_donor is None)
        label = K.named_export(new_asset, 'TextBlock_weapon_name_%d_block' % slot)
        text_prop, = (prop for prop in label['Data'] if prop['Name'] == 'Text')
        text_prop['CultureInvariantString'] = ' - '
        click = K.function_export(new_asset, handler)
        click['ScriptBytecodeSize'] = sum(C.vm_size(node, new_asset) for node in click['ScriptBytecode'])
        D.decode(new_asset, click)
        for getter, entry in LP.TEXT_ARRAYS.items():
            function = K.function_export(new_asset, getter)
            elements = function['ScriptBytecode'][0]['Elements']
            donor_name = entry[0]
            if len(elements) != slot or C.variable_name(elements[DONOR_ROW]) != donor_name:
                raise ValueError('getter %s shape drift' % getter)
            added_name = _name(entry, slot)
            reference = copy.deepcopy(elements[DONOR_ROW])
            reference['Variable']['New']['Path'] = [added_name]
            elements.append(reference)
            function['ScriptBytecodeSize'] += C.vm_size(reference, new_asset)
            if getter != 'get_all_buttom':
                donor_field, = (field for field in fields if field['Name'] == donor_name)
                fields.append({**copy.deepcopy(donor_field), 'Name': added_name})
        picker.add_hover_bindings(new_asset, slot)
        created.append((ordinal, select_row, slot))
    picker.loop_limit(new_asset, 'update_current_weapon_effect', original_count, len(slots))
    forward = {ordinal: slot for ordinal, select_row, slot in created}
    reverse = {select_row: ordinal for ordinal, select_row, slot in created}
    result = ROUTES.append_index_routes(new_asset, 'get_weapon_LOCO_number_by_gun_type',
                                        forward, key_opcode='EX_ByteConst', value_opcode='EX_IntConst')
    result = ROUTES.append_index_routes(result, 'get_gun_type_by_weapon_LOCO_number',
                                        reverse, key_opcode='EX_IntConst', value_opcode='EX_ByteConst')
    if scroll_donor is not None:
        from scripts.sdk_cooked_weapon_scroll import wrap_picker
        _fit_rows_to_content(result)
        wrap_picker(result, scroll_donor, original_count)
    picker.verify_widget_creation_dependencies(asset, result)
    return result
