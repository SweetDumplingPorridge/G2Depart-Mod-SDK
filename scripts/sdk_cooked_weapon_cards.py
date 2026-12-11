"""Connect registered weapons to the native configuration cards and attachment lists."""
from collections import defaultdict
from copy import deepcopy

from scripts.r7_merged_cooked_common import find_property, switches_in
from scripts.sdk_cooked_character_menu_identity import _text
from scripts.sdk_cooked_graph_layout import C, audit_graph, capture_graph, relocate_graph
from sdk.weapon_id_allocator import rows


IMAGE = 'update_weapon_image/name'
LAYOUT = 'update_attach_slot_8/4'
AVAILABLE = 'get_attach_enable_info_all_slot'
DROPDOWN = 'creat_attach_select_child_UI'
GRAPHS = (IMAGE, LAYOUT, AVAILABLE, DROPDOWN)


def _code(asset, name):
    return C.function_export(asset, name)['ScriptBytecode']


def _weapon_dispatch(asset, code, variable):
    checks = []
    for i, op in enumerate(code):
        call = op.get('AssignmentExpression', {})
        if C.import_name(asset, call.get('StackNode')) != 'NotEqual_ByteByte':
            continue
        left, right = call['Parameters']
        if C.variable_name(left) != variable:
            continue
        if (C.type_name(right) != 'EX_ByteConst' or C.type_name(code[i + 1]) != 'EX_JumpIfNot'
                or code[i + 1]['BooleanExpression'] != op['VariableExpression']):
            raise ValueError(f'{variable}: configuration dispatch comparison changed')
        checks.append((right['Value'], i))
    if [key for key, _ in checks] != list(range(13)):
        raise ValueError(f'{variable}: expected the original configuration weapon ordinals')
    indices = dict(checks)
    if list(indices.values()) != list(range(indices[0], indices[0] + 26, 2)):
        raise ValueError(f'{variable}: configuration dispatch is no longer contiguous')
    return indices


def _clone_switch_term(switch, ordinal, term):
    template = switch['Cases'][0]
    case = deepcopy(template)
    case['CaseIndexValueTerm']['Value'] = ordinal
    case['CaseTerm'] = term
    switch['Cases'].append(case)


def _target_at(code, old, target):
    return next(i for i, node in enumerate(code) if old.get(id(node), (None,))[0] == target)


def _insert_weapon_checks(code, indices, destinations):
    additions = []
    for ordinal, target in sorted(destinations.items()):
        start = indices[0]
        check, guard = deepcopy(code[start:start + 2])
        check['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        guard['CodeOffset'] = target
        additions.extend((check, guard))
    end = indices[12] + 2
    code[end:end] = additions


def _add_branch(code, old, at, instructions):
    # Give newly created branch blocks a relocation anchor before assigning VM offsets.
    anchor = min(0, *(start for start, _ in old.values())) - 1
    old[id(instructions[0])] = (anchor, 0)
    code[at:at] = instructions
    return anchor


def _image(asset, old, code, indices, donors, bindings, labels):
    data, english = switches_in(code)
    for switch in (data, english):
        if [case['CaseIndexValueTerm']['Value'] for case in switch['Cases']] != list(range(13)):
            raise ValueError('configuration card switch no longer uses native weapon ordinals')
    destinations = {}
    for ordinal, donor in sorted(donors.items()):
        destinations[ordinal] = code[indices[donor] + 1]['CodeOffset']
        _clone_switch_term(data, ordinal, dict(deepcopy(code[31]['Expression']), Value=bindings[ordinal]['gunDataRow']))
        _clone_switch_term(english, ordinal, _text(labels[ordinal]))
    _insert_weapon_checks(code, indices, destinations)


def _available(code, old, indices, groups):
    target = code[indices[1] + 1]['CodeOffset']
    at = _target_at(code, old, target)
    start, end, scan = code[at:at + 3]
    if (C.variable_name(start.get('Variable')) != 'find_loop_index_start'
            or C.variable_name(end.get('Variable')) != 'find_loop_index_end'):
        raise ValueError('native attachment selection range changed')
    scan_start = old[id(scan)][0]
    jump = code[108:110]
    jump = next((node for node in jump if C.type_name(node) == 'EX_Jump'), None)
    if jump is None:
        jump = next(node for node in reversed(code[:at]) if C.type_name(node) == 'EX_Jump')
    destinations = {}
    for ordinal, slots in groups.items():
        if slots:
            first, last, resume = deepcopy((start, end, jump))
            first['Expression']['Value'], last['Expression']['Value'] = min(slots.values()), max(slots.values())
            resume['CodeOffset'] = scan_start
            destinations[ordinal] = _add_branch(code, old, at, [first, last, resume])
        else:
            destinations[ordinal] = code[indices[0] + 1]['CodeOffset']
    _insert_weapon_checks(code, indices, destinations)


def _dropdown(asset, code, old, indices, groups):
    native_start = _target_at(code, old, code[indices[1] + 1]['CodeOffset'])
    template, condition = code[native_start:native_start + 2]
    call = template['AssignmentExpression']
    if (C.variable_name(call['Parameters'][0]) != 'attach_type_LOCO'
            or C.type_name(condition) != 'EX_JumpIfNot'
            or C.variable_name(code[native_start - 2].get('VariableExpression')) == 'attach_type_LOCO'):
        raise ValueError('native attachment category test changed')
    laser = _target_at(code, old, condition['CodeOffset'])
    magazine_check = code[native_start + 8:native_start + 10]
    if magazine_check[0]['AssignmentExpression']['Parameters'][1]['Value'] != 4:
        raise ValueError('native attachment row lookup has changed')
    row_jump = _target_at(code, old, magazine_check[1]['CodeOffset'])
    assign, resume = code[row_jump:row_jump + 2]
    fallback = code[native_start - 2]
    if (C.variable_name(assign.get('Variable')) != 'attach_row_number_LOCO'
            or C.type_name(resume) != 'EX_Jump' or C.type_name(fallback) != 'EX_Jump'
            or laser <= native_start):
        raise ValueError('native attachment dropdown has changed')

    destinations = {}
    for ordinal, slots in groups.items():
        if not slots:
            continue
        checks, lookups = [], []
        for slot, row in sorted(slots.items()):
            check, guard, set_row, lookup = deepcopy((template, condition, assign, resume))
            check['AssignmentExpression']['Parameters'][1]['Value'] = slot
            set_row['Expression']['Value'] = row
            guard['CodeOffset'] = min(0, *(start for start, _ in old.values())) - 1
            old[id(set_row)] = (guard['CodeOffset'], 0)
            checks.extend((check, guard))
            lookups.extend((set_row, lookup))
        destinations[ordinal] = _add_branch(code, old, native_start - 1, [
            *checks, deepcopy(fallback), *lookups,
        ])
    _insert_weapon_checks(code, indices, destinations)


def extend_weapon_cards(asset, bindings, donor_by_ordinal, selection_table, attachments):
    """Keep the registered row and attachment groups through both native menu widgets."""
    asset = deepcopy(asset)
    by_ordinal = {binding['ordinal']: binding for binding in bindings.values()}
    selection = {row['Name']: row for row in rows(selection_table)}
    labels = {ordinal: find_property(selection[str(row['selectRow'])], 'gun_name_EN')['CultureInvariantString']
              for ordinal, row in by_ordinal.items()}
    by_weapon = defaultdict(dict)
    for attachment in attachments.values():
        # Native configuration buttons reserve 0 for no slot. The first
        # attachment category in the table is named NewEnumerator0.
        slot = 1 + int(attachment['slotEnum'].rsplit('NewEnumerator', 1)[1])
        by_weapon[attachment['weaponId']][slot] = attachment['groupRow']
    groups = {row['ordinal']: by_weapon[cid] for cid, row in bindings.items()}
    for function in GRAPHS:
        old = capture_graph(asset, function)
        code = _code(asset, function)
        indices = _weapon_dispatch(asset, code, 'gun_type_LOCO' if function == DROPDOWN else 'weapon_type')
        if function == IMAGE:
            _image(asset, old, code, indices, donor_by_ordinal, by_ordinal, labels)
        elif function == LAYOUT:
            _insert_weapon_checks(code, indices, {
                ordinal: code[indices[donor] + 1]['CodeOffset'] for ordinal, donor in donor_by_ordinal.items()
            })
        elif function == AVAILABLE:
            _available(code, old, indices, groups)
        else:
            _dropdown(asset, code, old, indices, groups)
        relocate_graph(asset, function, old)
    return asset


def verify_weapon_cards(asset):
    for function in GRAPHS:
        if not audit_graph(asset, function)['exact']:
            raise ValueError(f'{function}: invalid native weapon card graph')
