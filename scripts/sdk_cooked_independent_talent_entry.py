"""Add a shortcut in the native skill-page header to the independent trees."""
from copy import deepcopy

from scripts.r7_merged_cooked_common import named_export, verify_blueprint_structure
from scripts.sdk_character_action_audit import audit_player_asset, expression_size
from scripts.sdk_cooked_blink_module import _context, _import, _op, _var
from scripts.sdk_cooked_character_widgets import _ensure_names, _remap, _remap_edl, _remap_index_fields
from scripts.sdk_cooked_independent_talent_ui import _clone_pair, _index, _offsets, _prop


BUTTON = 'G2SDKTalentEntry'
HANDLER = 'G2SDKOpenTalentSection'
SCROLL = 'ScrollBox_H760'


def add_talent_entry(widget):
    asset = deepcopy(widget)
    exports = asset['Exports']
    root = _index(asset, 'CanvasPanel_0')
    donor_id = _index(asset, 'Button_apply_sort')
    donor = exports[donor_id - 1]
    title_slots = [e for e in exports if e['ObjectName'].startswith('G2SDK_TalentTreeTitleSlot_')]
    if not title_slots:
        raise ValueError('skill page has no independent talent tree headings')
    top = min(next(p['Value'] for p in _offsets(slot) if p['Name'] == 'Top') for slot in title_slots)
    button_id, canvas_slot = _clone_pair(asset, donor_id, _prop(donor, 'Slot')['Value'],
                                        root, BUTTON, BUTTON + 'CanvasSlot')
    button = exports[button_id - 1]
    # Use the reference geometry of the header character selector, then place
    # the new control immediately beside that selector.
    slot = exports[canvas_slot - 1]
    layout = next(p for p in exports[_prop(named_export(asset, 'CanvasPanel_character_list_bar'), 'Slot')['Value'] - 1]['Data']
                  if p['Name'] == 'LayoutData')
    _prop(slot, 'LayoutData')['Value'] = deepcopy(layout['Value'])
    offsets = dict(Left=588.0, Top=20.0, Right=192.0, Bottom=34.0)
    for prop in _offsets(slot):
        prop['Value'] = offsets[prop['Name']]

    donor_child, = _prop(donor, 'Slots')['Value']
    donor_slot = donor_child['Value']
    donor_text = _prop(exports[donor_slot - 1], 'Content')['Value']
    child_id, text_id = len(exports) + 1, len(exports) + 2
    mapping = {donor_id: button_id, donor_slot: child_id, donor_text: text_id}
    child, label = deepcopy((exports[donor_slot - 1], exports[donor_text - 1]))
    for export, name in ((child, BUTTON + 'LabelSlot'), (label, BUTTON + 'Label')):
        export['ObjectName'] = name
        _remap_index_fields(export, mapping)
        _remap(export, mapping)
        _remap_edl(export, mapping, name)
    text = _prop(label, 'Text')
    text.update(HistoryType='Base', CultureInvariantString='扩展技能',
                Namespace='G2ModSDK', Value='TalentExtensionShortcut')
    _remap(button, mapping)
    _remap_edl(button, mapping, BUTTON)
    exports.extend((child, label))
    asset['DependsMap'].extend(([], []))

    generated = named_export(asset, 'UI_child_L4_main_C')
    generated_id = exports.index(generated) + 1
    fields = {p['Name']: p for p in generated['LoadedProperties']}
    scroll = named_export(asset, SCROLL)
    generated['LoadedProperties'].append(dict(deepcopy(fields['Button_apply_sort']), Name=BUTTON))
    if SCROLL in fields:
        if fields[SCROLL]['PropertyClass'] != scroll['ClassIndex']:
            raise ValueError('skill scroll field has the wrong widget class')
    else:
        generated['LoadedProperties'].append(dict(
            deepcopy(fields['Button_apply_sort']), Name=SCROLL, PropertyClass=scroll['ClassIndex'],
        ))
    if not any(p['Name'] == 'bIsVariable' for p in scroll['Data']):
        scroll['Data'].append(deepcopy(_prop(named_export(asset, 'CanvasPanel_catch_layer'), 'bIsVariable')))

    delegate = named_export(asset, 'ComponentDelegateBinding_0')
    bindings = _prop(delegate, 'ComponentDelegateBindings')['Value']
    old, = (entry for entry in bindings if entry['Value'][0]['Value'] == 'Button_apply_sort')
    original_handler = old['Value'][2]['Value']
    new = deepcopy(old)
    new['Value'][0]['Value'], new['Value'][2]['Value'] = BUTTON, HANDLER
    bindings.append(new)
    method = _import(asset, 'SetScrollOffset', scroll['ClassIndex'])
    flag = _op('EX_FloatConst', Value=float(top))
    call = _op('EX_FinalFunction', StackNode=method, Parameters=[flag])
    code = [_context(_var(SCROLL, generated_id), call), _op('EX_Return', ReturnExpression=_op('EX_Nothing')),
            _op('EX_EndOfScript')]
    fn = deepcopy(named_export(asset, original_handler))
    fn.update(ObjectName=HANDLER, ScriptBytecode=code, ScriptBytecodeRaw=None,
              ScriptBytecodeSize=sum(expression_size(op) for op in code),
              CreateBeforeSerializationDependencies=[method, generated_id, scroll['ClassIndex']])
    exports.append(fn)
    asset['DependsMap'].append([])
    index = len(exports)
    generated['FuncMap'].append([HANDLER, index])
    generated['Children'].insert(0, index)
    generated['CreateBeforeSerializationDependencies'].append(index)
    _ensure_names(asset, (BUTTON, BUTTON + 'CanvasSlot', BUTTON + 'Label', BUTTON + 'LabelSlot',
                         SCROLL, HANDLER, 'SetScrollOffset', new['Name']))
    verify_blueprint_structure(asset)
    if not audit_player_asset(asset, HANDLER)['exact']:
        raise ValueError('independent tree navigation handler failed VM checks')
    return asset
