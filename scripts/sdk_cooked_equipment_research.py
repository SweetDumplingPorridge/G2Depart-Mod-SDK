"""Compile the stock research confirmation and dropdown UI for merged equipment."""

from collections import Counter
from copy import deepcopy
import json
from pathlib import Path

from scripts import r7_heavy_dualammo_common as vm
from scripts.r72_research_ui_attachbox import _make_array, find_export, property_node
from scripts.r7_merged_cooked_common import function_export, named_export, verify_blueprint_structure
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_picker_primitives import verify_widget_creation_dependencies

from r72_research_dropdown_catalog import build_catalog
from r71_selector_fifth_eject import type_node
from r72_research_dropdown_widget import (
    NATIVE_DONOR, SELECTION_EVENT, WEAPON, add_names, export_index, native_function,
    patch_dropdown_widget, pointer, string,
)
from r72_research_option_order import FunctionCode, REORDER, patch_option_order
from r72_research_purchase_widget import (
    BUY_BUTTON, BUY_EVENT, DETAIL, DETAIL_EVENT, add_canvas_widget, change_display, label,
    patch_purchase_widget, register_event,
)
from r72_research_transaction import patch_research_transaction
from r72_research_row_styles import GENERATE, ROW_WIDGET, ROW_WIDGET_RELATIVE, imported, install_row_renderer
from r72_research_widget_state import REFRESH, STATUS, call, insert, instance, patch_research_state


RESEARCH_DONOR = NATIVE_DONOR + '.uasset'
HATCH_DONOR = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_weapon_box_child_gun_slot.uasset'
RESEARCH_ROW = f'G2_depart/Content/{ROW_WIDGET_RELATIVE}.uasset'
ROW_TEMPLATE = Path(__file__).resolve().parents[1] / 'sdk/resources' / f'{ROW_WIDGET}.uasset.json'
SYNC_WEAPONS = 'ResearchSyncWeaponVisibility'
RESEARCH_GRAPHS = (
    'Construct', 'update_attach_have', 'creat_check_UI', 'Do_upgrade_attach',
    SELECTION_EVENT, BUY_EVENT, DETAIL_EVENT, REFRESH, REORDER, GENERATE,
)


def _stock_rows(asset):
    # The stock grid omits starter attachments and reserved placeholder cells.
    result = set()
    for ordinal, reference in enumerate(_make_array(asset)):
        if vm.type_name(reference) != 'EX_InstanceVariable':
            continue
        control = find_export(asset, vm.variable_name(reference))
        row = property_node(control, 'attach_number')
        placeholder = property_node(control, 'null_slot')
        if row is not None and row['Value'] == ordinal and not (placeholder and placeholder['Value']):
            result.add(ordinal)
    return result


def _disambiguate(labels):
    """Keep author labels unless two different choices would select the same string."""
    counts = Counter(labels.values())
    assigned = set(counts)
    result = dict(labels)
    for key, label in labels.items():
        if counts[label] < 2:
            continue
        candidate = f'{label} [{key}]'
        while candidate in assigned:
            candidate += '•'
        result[key] = candidate
        assigned.add(candidate)
    return result


def verify_research_graphs(asset):
    graphs = RESEARCH_GRAPHS
    if any(export['ObjectName'] == SYNC_WEAPONS for export in asset['Exports']):
        graphs += (SYNC_WEAPONS,)
    for fn in graphs:
        audit = audit_graph(asset, fn)
        if not audit['exact']:
            raise ValueError(f"research graph {fn} has invalid transfers: {audit['errors'][:3]}")


def _sync_revolver_visibility(asset, weapon_name):
    widget_class = named_export(asset, 'UI_attach_box_main_C')
    owner = export_index(asset, widget_class)
    index = len(asset['Exports']) + 1
    reordered = function_export(asset, REORDER)
    integer = next(p for p in reordered['LoadedProperties'] if p['Name'] == 'ResearchOptionIndex')
    boolean = next(p for p in reordered['LoadedProperties'] if p['Name'] == 'CallFunc_IsValid_ReturnValue')
    event = deepcopy(reordered)
    outcome = 'ResearchRemovedWeapon'
    event['LoadedProperties'] = [deepcopy(integer), dict(boolean, Name=outcome)]
    add_names(asset, (outcome,))
    combo = imported(asset, 'ComboBoxString')
    find = native_function(asset, 'FindOptionIndex', combo)
    add = native_function(asset, 'AddOption', combo)
    remove = native_function(asset, 'RemoveOption', combo)
    selected = native_function(asset, 'GetSelectedIndex', combo)
    select = native_function(asset, 'SetSelectedIndex', combo)
    unequal = imported(asset, 'NotEqual_IntInt')
    integer_value = type_node('EX_LocalVariable', Variable=pointer(index, integer['Name']))
    index_pointer = integer_value['Variable']
    label_value = string(weapon_name)
    minus_one = type_node('EX_IntConst', Value=-1)
    present = type_node('EX_CallMath', StackNode=unequal, Parameters=[integer_value, minus_one])
    stop = type_node('EX_Return', ReturnExpression=type_node('EX_Nothing'))
    code = FunctionCode(asset)
    code.add(type_node('EX_Let', Value=index_pointer, Variable=integer_value,
                       Expression=change_display(asset, owner, WEAPON, find, label_value, result=index_pointer)))
    locked = code.unless(instance(owner, 'tenshi_select_enable'))
    absent = code.unless(present)
    code.add(deepcopy(stop))
    code.land(absent)
    code.add(change_display(asset, owner, WEAPON, add, label_value), deepcopy(stop))
    code.land(locked)
    nothing_to_remove = code.unless(present)
    removed = type_node('EX_LocalVariable', Variable=pointer(index, outcome))
    code.add(type_node('EX_LetBool', VariableExpression=removed,
                       AssignmentExpression=change_display(asset, owner, WEAPON, remove, label_value,
                                                           result=removed['Variable'])))
    code.add(type_node('EX_Let', Value=index_pointer, Variable=integer_value,
                       Expression=change_display(asset, owner, WEAPON, selected, result=index_pointer)))
    needs_fallback = code.unless(present)
    code.add(deepcopy(stop))
    code.land(needs_fallback)
    code.add(change_display(asset, owner, WEAPON, select, type_node('EX_IntConst', Value=0)))
    code.land(nothing_to_remove)
    code.add(stop, type_node('EX_EndOfScript'))
    register_event(asset, widget_class, event, SYNC_WEAPONS, code.nodes)
    ownership = function_export(asset, 'update_attach_have')
    apply, = (i for i, node in enumerate(ownership['ScriptBytecode'])
              if node.get('VirtualFunctionName') == 'apply_tenshi_slot')
    insert(asset, ownership, apply + 1, [call(SYNC_WEAPONS)])


def _style_research_page(asset):
    # The original tooltip uses a raster backing, a gray rule and a research-points glyph.
    def widget(name, template, bounds, layer):
        return add_canvas_widget(asset, name, template, bounds, layer)

    def place(name, bounds):
        control = find_export(asset, name)
        slot = asset['Exports'][property_node(control, 'Slot')['Value'] - 1]
        offsets, = property_node(slot, 'LayoutData')['Value']
        for field, value in zip(offsets['Value'], bounds, strict=True):
            field['Value'] = value
        return control

    for name, caption, x in (('ResearchWeaponCaption', '武器型号', 180.),
                             ('ResearchAttachmentCaption', '研发部件', 800.)):
        label(widget(name, 'TextBlock_315', (x, 118., 560., 32.), 21), caption, 20)
        widget(name + 'Rule', 'Border_239', (x, 210., 560., 2.), 18)

    widget('ResearchCardFrame', 'Border_239', (180., 275., 4., 285.), 18)
    widget('ResearchCard', 'Border_main_BG_1', (184., 275., 1176., 283.), 18)
    widget('ResearchCardBottom', 'Border_239', (180., 558., 1180., 2.), 19)
    widget('ResearchCardRule', 'Border_239', (212., 362., 1116., 1.), 19)
    widget('ResearchActionBackground', 'Border_239', (1118., 480., 210., 52.), 19)
    icon = widget('ResearchCostIcon', 'Image_tech_icon', (1146., 491., 30., 30.), 21)
    icon['Data'] = [field for field in icon['Data'] if field['Name'] != 'bIsVariable']

    place(BUY_BUTTON, (1118., 480., 210., 52.))
    button_label = place('ResearchButtonLabel', (1190., 487., 110., 38.))
    label_size = next(field for field in property_node(button_label, 'Font')['Value'] if field['Name'] == 'Size')
    label_size['Value'] = 23
    detail = place(DETAIL, (212., 319., 1116., 149.))
    detail_size = next(field for field in property_node(detail, 'Font')['Value'] if field['Name'] == 'Size')
    detail_size['Value'] = 23
    for status in STATUS:
        place(status, (212., 487., 880., 42.))


def extend_equipment_research(attach_box, native_donor, gun_select, attach_select, attach_data, *,
                              hatch_donor, attachment_bindings, weapon_bindings=None):
    """Route stable attachment IDs through the native confirmation and ownership APIs."""
    custom_rows = {binding['attachRow'] for binding in attachment_bindings.values()}
    allowed_rows = _stock_rows(attach_box) | custom_rows
    catalog = build_catalog(gun_select, attach_select, attach_data, {'bindings': weapon_bindings or {}})
    for weapon in catalog.values():
        weapon['attachments'] = [row for row in weapon['attachments'] if row['row'] in allowed_rows]
    attachment_names = {row['row']: row['label'] for weapon in catalog.values() for row in weapon['attachments']}
    if missing := custom_rows - attachment_names.keys():
        raise ValueError(f'research rows missing from the merged catalog: {sorted(missing)}')

    weapon_names = _disambiguate({key: weapon['label'] for key, weapon in catalog.items()})
    attachment_names = _disambiguate(attachment_names)
    for key, weapon in catalog.items():
        weapon['label'] = weapon_names[key]
        for row in weapon['attachments']:
            row['label'] = attachment_names[row['row']]

    asset = deepcopy(attach_box)
    patch_research_transaction(asset)
    revolver = next((weapon['label'] for weapon in catalog.values()
                     if weapon['member'] == '00_gun_type::NewEnumerator8'), None)
    patch_dropdown_widget(asset, native_donor, catalog, initially_hidden=(revolver,))
    patch_purchase_widget(asset, catalog)
    patch_research_state(asset, catalog)
    # Rebuilding the options while Slate constructs the popup can invalidate its entries.
    patch_option_order(asset, catalog, reorder_on_open=False)
    install_row_renderer(asset, catalog, hatch_donor)
    if revolver is not None:
        _sync_revolver_visibility(asset, revolver)
    _style_research_page(asset)
    verify_widget_creation_dependencies(attach_box, asset)
    verify_blueprint_structure(asset)
    verify_research_graphs(asset)
    return {'attachBox': asset, 'rowWidget': json.loads(ROW_TEMPLATE.read_bytes()), 'routeEvidence': {
        'researchRows': sorted(custom_rows),
        'weaponLabels': list(weapon_names.values()),
        'catalogRows': sorted(attachment_names),
        'nativeDropdownDonor': RESEARCH_DONOR,
        'managedResearchRow': RESEARCH_ROW,
    }}
