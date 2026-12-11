#!/usr/bin/env python3
'''Read-only native trace for stock cloth_box_main wardrobe exports.'''
import argparse
import json
import re

import sdk_daily_quest_native_trace as native
from r7_merged_cooked_common import switches_in
EXPECTED = {'rows': 6, 'cloth_panels_per_row': 3, 'cloth_panels': 18, 'button_callbacks': 18,
            'save_style_fields': 6, 'role_switches': 6, 'texture_choices': 4,
            'ubergraph_modeled_bytes': 3452, 'ubergraph_declared_bytes': 3472,
            'row_anchors': [84, 236, 388, 542, 700, 868], 'main_slots': [313, 314, 315, 316, 317, 312]}
FUNCTIONS = ['UI_load_cloth_type_all', 'UI_save_cloth_type_all', 'UI_save_cloth_type_all_cache',
             'UI_update_cloth_info', 'UI_update_cloth_info_cache', 'UI_set_cloth_image',
             'UI_load_cloth_lock', 'UI_update_character_lock', 'ExecuteUbergraph_cloth_box_main']
PLAYER_FUNCTIONS = ['save_player_cloth_type_number_all', 'load_player_cloth_type_number_all', 'A0_update_character_mesh']
EXPECTED_RESOLUTION = {'UI_set_cloth_image': 'exact', 'UI_update_character_lock': 'exact',
                       'UI_load_cloth_lock': 'approximate', 'ExecuteUbergraph_cloth_box_main': 'approximate'}
CALLBACK_RE = re.compile(r'^BndEvt__cloth_box_main_Button_C_.*_K2Node_ComponentBoundEvent_.*OnButtonClickedEvent__DelegateSignature$')
ROW_RE = re.compile(r'^CanvasPanel_character_[0-9]{3}$')
CLOTH_RE = re.compile(r'_C00[123](?:_1)?$')
def _name(export): return export.get('ObjectName') if isinstance(export, dict) else None
def _data(export): return {p.get('Name'): p.get('Value') for p in ((export or {}).get('Data') or [])}
def _find(rows, name): return next((e for e in rows if _name(e) == name), None)
def _position(rows, export): return next((i for i, row in enumerate(rows, 1) if row is export), None)
def _prop_value(prop): return prop.get('Value') if isinstance(prop, dict) else prop
def _export_at(rows, index): return rows[int(index) - 1] if str(index).isdigit() and 0 < int(index) <= len(rows) else None
def _slot_indices(panel):
    return [_prop_value(item) for item in (_prop_value(_data(panel).get('Slots')) or [])]
def _slot_links(rows, panel):
    links = []
    for slot_index in _slot_indices(panel):
        slot = _export_at(rows, slot_index)
        if slot is not None: links.append((slot_index, _prop_value(_data(slot).get('Content'))))
    return links
def _anchor_y(slot):
    layout = _data(slot).get('LayoutData') or []
    offsets = next((prop['Value'] for prop in layout if prop['Name'] == 'Offsets'), [])
    values = {o.get('Name'): o.get('Value') for o in (offsets or []) if isinstance(o, dict)}
    return values.get('Top', values.get('Y'))
def _layout(rows):
    main = _find(rows, 'CanvasPanel_main_2')
    if main is None: return {'main_panel': None, 'rows': [], 'row_count': 0, 'cloth_panel_count': 0}
    observed = []
    for slot_index, child_index in _slot_links(rows, main):
        child = _export_at(rows, child_index); name = _name(child) if child is not None else None
        if name and ROW_RE.match(name):
            cloth = []
            for cslot_index, cchild_index in _slot_links(rows, child):
                cell = _export_at(rows, cchild_index); cname = _name(cell) if cell is not None else None
                if cname and CLOTH_RE.search(cname): cloth.append({'name': cname, 'export': cchild_index, 'slot_export': cslot_index})
            observed.append({'name': name, 'export': child_index, 'slot_export': slot_index,
                             'anchor_y': _anchor_y(_export_at(rows, slot_index)), 'cloth': cloth})
    observed.sort(key=lambda r: (r['anchor_y'] is None, r['anchor_y'], r['name']))
    return {'main_panel': {'name': _name(main), 'export': _position(rows, main)},
            'main_slots_observed': [i for i, _ in _slot_links(rows, main)],
            'rows': observed, 'row_count': len(observed), 'row_anchors_observed': [r['anchor_y'] for r in observed],
            'cloth_panel_count': sum(len(r['cloth']) for r in observed)}
def _case_value(term): return _prop_value(term)
def _switches(nodes):
    return [[_case_value(case['CaseIndexValueTerm']) for case in switch['Cases']]
            for node in nodes for switch in switches_in(node)]
def _functions(asset, rows):
    result = {}
    for name in FUNCTIONS:
        export = _find(rows, name)
        if export is None: result[name] = {'present': False, 'resolution': 'unknown', 'expected_resolution': EXPECTED_RESOLUTION.get(name)}; continue
        resolution, nodes, error = native.decode(asset, export)
        info = {'present': True, 'resolution': resolution, 'expected_resolution': EXPECTED_RESOLUTION.get(name),
                'export': _position(rows, export), 'decoded_node_count': len(nodes), 'error': error,
                'error_numbers': [int(x) for x in re.findall(r'[0-9]+', str(error or ''))]}
        info['save_calls'] = [str(n.get('text') or '') for n in nodes if 'save_player_cloth_type_number_all' in str(n.get('text') or '')]
        info['nodes'] = [{'address': n['address'] if resolution == 'exact' else None,
                          'kind': n['kind'], 'text': n['text']} for n in nodes]
        if name == 'UI_set_cloth_image':
            info['switches'] = _switches(export['ScriptBytecode'])
            info['switch_count'] = len(info['switches'])
            info['all_have_0123'] = len(info['switches']) == 6 and all(sorted(case) == [0, 1, 2, 3] for case in info['switches'])
        if name == 'ExecuteUbergraph_cloth_box_main':
            info['modeled_bytes_expected'] = EXPECTED['ubergraph_modeled_bytes']
            info['declared_bytes_expected'] = EXPECTED['ubergraph_declared_bytes']
            info['declared_bytes_observed'] = export['ScriptBytecodeSize']
        result[name] = info
    return result
def _player(path):
    asset, digest = native.load(path); rows = native.rows(asset); result = {'digest': digest, 'export_count': len(rows)}
    for name in PLAYER_FUNCTIONS:
        export = _find(rows, name)
        if export is None: result[name] = {'present': False, 'resolution': 'unknown'}; continue
        resolution, nodes, error = native.decode(asset, export)
        result[name] = {'present': True, 'resolution': resolution, 'decoded_node_count': len(nodes), 'error': error,
                        'export': _position(rows, export)}
    return result
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wardrobe', required=True); parser.add_argument('--player', required=True)
    parser.add_argument('--output', required=True, help='exclusive JSON report path')
    args = parser.parse_args(argv)
    wardrobe, wardrobe_digest = native.load(args.wardrobe)
    exports = native.rows(wardrobe); functions = _functions(wardrobe, exports); layout = _layout(exports)
    names = [_name(e) for e in exports if _name(e)]; callbacks = [n for n in names if CALLBACK_RE.match(n)]
    player = _player(args.player)
    report = {'taskId': 'SDK-M2-WARDROBE-NATIVE-CONTRACT', 'mode': 'read-only', 'inputs': {'wardrobe': args.wardrobe, 'player': args.player},
              'digests': {'wardrobe': wardrobe_digest}, 'expected': EXPECTED,
              'observed': {'export_count': len(exports), 'row_count': layout['row_count'], 'cloth_panel_count': layout['cloth_panel_count'], 'button_callback_count': len(callbacks), 'button_callbacks': callbacks},
              'layout': layout, 'functions': functions,
              'save_evidence': {'expected_style_fields': EXPECTED['save_style_fields'],
                                'ui_save_functions': {n: functions.get(n, {}).get('resolution') for n in ('UI_save_cloth_type_all', 'UI_save_cloth_type_all_cache')},
                                'player_style_functions': {n: player.get(n, {}).get('present') for n in ('save_player_cloth_type_number_all', 'load_player_cloth_type_number_all')}},
              'player': player,
              'future': {'vertical_viewport': {'around': 'row stack', 'status': 'not implemented'}, 'horizontal_viewport': {'in': 'each character row', 'threshold': 4, 'status': 'not implemented'}, 'save_changes': {'require': 'versioned persistence', 'guessed_support': False},
                         'limits': {'character_rows': EXPECTED['rows'], 'visible_clothes_per_character': EXPECTED['cloth_panels_per_row'], 'fourth_and_further_clothes': 'unsupported', 'new_character_rows': 'unsupported'}},
              'verification': {'mode': 'report-only', 'forced_exact_verifier': False}}
    with open(args.output, 'x', encoding='utf-8') as handle: json.dump(report, handle, indent=2, sort_keys=True); handle.write(chr(10))
    return 0

if __name__ == '__main__': raise SystemExit(main())
