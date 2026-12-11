"""Route SDK attachment maps through native actor and save transactions."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r7_merged_cooked_common import function_export, named_export, switches_in, verify_blueprint_structure
from scripts.sdk_cooked_equipment_attachment_routes import _STOCK_DONORS, _append_maps, _names, _replace_field
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph


def _field_names(fields, donor):
    for ordinal, mappings in fields.items():
        field, = (name for name, original in mappings.items() if original == donor)
        yield ordinal, field


def _extend_selectors(asset, fn, fields, bindings, mode, expected):
    count = 0
    for selector in switches_in(fn['ScriptBytecode']):
        cases = selector['Cases']
        keys = [case['CaseIndexValueTerm'].get('Value') for case in cases]
        if mode == 'bank' and keys == list(range(10)):
            template, source = cases[0], cases[0]['CaseTerm']
        elif mode == 'preview' and keys == list(range(13)):
            template, source = cases[2], cases[2]['CaseTerm']
        else:
            continue
        rendered = vm.render(asset, source)
        donor = rendered.removeprefix('GG_save_D.')
        if donor not in _STOCK_DONORS:
            continue
        if rendered != (donor if mode == 'preview' else 'GG_save_D.' + donor):
            continue
        count += 1
        for ordinal, field in _field_names(fields, donor):
            index = bindings[ordinal]['gunDataRow'] if mode == 'bank' else ordinal
            if index in keys:
                raise ValueError(f'attachment selector collision on {index}')
            new_case = deepcopy(template)
            new_case['CaseIndexValueTerm']['Value'] = index
            new_case['CaseTerm'] = _replace_field(source, donor, field)
            cases.append(new_case)
    if count != expected:
        raise ValueError(f'{fn["ObjectName"]}: expected {expected} {mode} selectors, found {count}')
    return count * len(fields)


def _audit_ai_third_selectors(asset, fn):
    # The VM assigns character_type to this local before each map read.
    # Preserve its role cases. A weapon ordinal here would address a character.
    count = 0
    for selector in switches_in(fn['ScriptBytecode']):
        index = selector['IndexTerm']
        if vm.type_name(index) != 'EX_LocalVariable' or vm.variable_name(index) != '___byte_Variable':
            continue
        keys = [case['CaseIndexValueTerm'] for case in selector['Cases']]
        values = [key.get('Value') for key in keys]
        if (values[:6] != list(range(6)) or
                any(vm.type_name(key) != 'EX_ByteConst' or type(value) is not int or not 0 <= value <= 254
                    for key, value in zip(keys, values))):
            raise ValueError(f'{fn["ObjectName"]}: unexpected native AI third-slot role keys')
        if len(set(values)) != len(values):
            raise ValueError(f'{fn["ObjectName"]}: duplicate native AI third-slot role keys')
        donor_selector = selector['Cases'][2]['CaseTerm']
        if vm.type_name(donor_selector) != 'EX_SwitchValue':
            continue
        maps = [case['CaseTerm'] for case in donor_selector['Cases']
                if vm.type_name(case['CaseIndexValueTerm']) == 'EX_True']
        if len(maps) == 1 and vm.render(asset, maps[0]) == 'GG_save_D.weapon_AI_3_attach_pistol_light':
            count += 1
    if count != 2:
        raise ValueError(f'{fn["ObjectName"]}: expected 2 native AI third-slot role selectors, found {count}')
    return count


def _sync_bank(asset, fn, fields, has_confirm):
    loads, saves, event_fields = set(), set(), set()
    saved_templates = {}
    native_calls = []
    updated = []
    for op in fn['ScriptBytecode']:
        updated.append(op)
        if vm.type_name(op) == 'EX_Let':
            target = vm.render(asset, op['Variable'])
            donor = target.removeprefix('GG_save_D.')
            if donor not in _STOCK_DONORS:
                continue
            value = vm.render(asset, op['Expression'])
            bank_field = 'GG_save_D.' + donor
            if target == donor and value == bank_field:
                found = loads
            elif target == bank_field and value == donor:
                found = saves
                saved_templates[donor] = op
            elif target == bank_field and value == 'K2Node_Event_' + donor:
                event_fields.add(donor)
                continue
            else:
                raise ValueError(f'unrecognized native attachment assignment: {target} := {value}')
            if donor in found:
                raise ValueError(f'duplicate native attachment assignment: {target}')
            found.add(donor)
            updated.extend(_replace_field(op, donor, field) for _, field in _field_names(fields, donor))
        elif has_confirm and event_fields and not native_calls:
            if vm.render(asset, op) == 'save_D_slot_loco_end(player_ID)':
                native_calls.append(op)
    if loads != set(_STOCK_DONORS) or saves != loads:
        raise ValueError(f'{fn["ObjectName"]}: incomplete bank load/save donors')
    if has_confirm:
        if len(native_calls) != 1 or event_fields != set(_STOCK_DONORS[:3]):
            raise ValueError(f'{fn["ObjectName"]}: unrecognized loadout confirmation transaction')
        call, = native_calls
        commits = [_replace_field(saved_templates[donor], donor, field)
                   for donor in _STOCK_DONORS[:3] for _, field in _field_names(fields, donor)]
        position = next(i for i, op in enumerate(updated) if op is call)
        # Preserve the native target for any transfer that lands at the save call.
        original_call = deepcopy(call)
        call.clear()
        call.update(commits[0])
        updated[position + 1:position + 1] = [*commits[1:], original_call]
    fn['ScriptBytecode'] = updated
    return {'loads': len(loads) * len(fields), 'saves': len(saves) * len(fields),
            'confirmWrites': len(event_fields) * len(fields)}


def _append_preview_attachment_maps(preview, dynamic_save, fields):
    # This preview actor is a Character, with no Player_char_main inheritance.
    defaults = named_export(dynamic_save, 'Default__GG_save_D_C')['Data']
    native_templates = {item['Name']: item for item in defaults if item['Name'] in _STOCK_DONORS}
    _append_maps(preview, 'Player_BP_child_Null_C', native_templates, fields, {})


def extend_actor_attachment_sync(player, ai, preview, fields, bindings, *, dynamic_save):
    """Return private actor copies with exact native bank and cache routes."""
    if not fields:
        raise ValueError('attachment storage registration required')
    by_ordinal = {binding['ordinal']: binding for binding in bindings.values()}
    if set(by_ordinal) != set(fields):
        raise ValueError('attachment fields do not match registered bindings')
    result, evidence = {}, {}
    for key, source, name, selectors in (
        ('player', player, 'Player_BP_Child', (('bank', 7),)),
        ('ai', ai, 'Player_BP_AI_friend', (('bank', 7),)),
        ('preview', preview, 'Player_BP_child_Null', (('preview', 3),)),
    ):
        asset = deepcopy(source)
        if key == 'preview':
            _append_preview_attachment_maps(asset, dynamic_save, fields)
        _names(asset, *(field for mapping in fields.values() for field in mapping))
        ubergraph = 'ExecuteUbergraph_' + name
        graph = function_export(asset, ubergraph)
        old = capture_graph(asset, ubergraph)
        actor_evidence = _sync_bank(asset, graph, fields, key != 'preview')
        for mode, count in selectors:
            function = {'bank': ubergraph, 'preview': 'Get Other Player Attach To AI Atatch'}[mode]
            previous = old if function == ubergraph else capture_graph(asset, function)
            actor_evidence[mode] = _extend_selectors(
                asset, function_export(asset, function), fields, by_ordinal, mode, count)
            if function != ubergraph:
                relocate_graph(asset, function, previous)
        if key == 'ai':
            actor_evidence['aiThirdNativeSelectors'] = _audit_ai_third_selectors(
                asset, function_export(asset, 'check_character_gun_3'),
            )
            actor_evidence['ai-third'] = 0
            actor_evidence['aiThirdCustomWeapon'] = 'PENDING'
        relocate_graph(asset, ubergraph, old)
        verify_blueprint_structure(asset)
        result[key], evidence[key] = asset, actor_evidence
    return result, evidence
