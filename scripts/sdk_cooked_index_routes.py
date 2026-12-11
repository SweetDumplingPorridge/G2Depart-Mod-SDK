'''Append numeric routes to one verified UE4.27 cooked index switch.

append_index_routes() deep-copies a cooked asset, inserts one case block per
new integer route immediately before the switch default term, and returns the
copy. It never touches the filesystem and never launches the game.

Supported shape, verified for the six PTRD index exports:

* function['ScriptBytecode'] holds exactly one flat switch, with no nesting;
* switch['Cases'] is a non-empty list of dicts carrying 'CaseIndexValueTerm',
  'CaseTerm' and 'NextOffset';
* switch['DefaultTerm'] is the default expression and 'EndGotoOffset' marks
  the end of the default block (cases never carry EndGotoOffset);
* each case NextOffset is the bytecode offset just past that case block, so
  the last case NextOffset is the original default start and EndGotoOffset
  equals default start + C.vm_size(DefaultTerm, asset);
* every old case key uses key_opcode, new keys and values stay inside int32
  or unsigned byte bounds, and old case blocks tile the case region exactly.

Bytecode outside that shape raises ValueError; nothing is repaired silently.
Old case terms, including EX_LocalVariable ones, and the default term are
preserved verbatim. Only the numeric route mapping is implemented here, so
this module makes no claim about picker rows or HUD behaviour on its own.
'''

import copy

import r7_merged_cooked_common as K
import r71_ammo_shoot_bytecode as D
import r7_heavy_dualammo_common as C
from r71_selector_fifth_eject import type_node

INT32_MIN = -(2 ** 31)
INT32_MAX = (2 ** 31) - 1
NEXT_OFFSET_SIZE = 4


def _short(opcode):
    return opcode[3:] if opcode.startswith('EX_') else opcode


def _opcode(node):
    name = C.type_name(node)
    if not isinstance(name, str) or not name:
        raise ValueError('node has no opcode: %r' % (node,))
    return _short(name)


def _bounds(opcode):
    short = _short(opcode)
    if short == 'IntConst':
        return INT32_MIN, INT32_MAX
    if short == 'ByteConst':
        return 0, 255
    raise ValueError('unsupported numeric opcode: %r' % (opcode,))


def _number(label, value, opcode):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('%s must be an integer: %r' % (label, value))
    low, high = _bounds(opcode)
    if value < low or value > high:
        raise ValueError('%s %r does not fit %s [%r, %r]' % (label, value, opcode, low, high))
    return value


def _case_width(case, asset):
    return (C.vm_size(case['CaseIndexValueTerm'], asset) + NEXT_OFFSET_SIZE +
            C.vm_size(case['CaseTerm'], asset))


def _case_chain(cases, asset, phase):
    ordered = sorted(cases, key=lambda case: case['NextOffset'])
    widths = [_case_width(case, asset) for case in ordered]
    for index in range(1, len(ordered)):
        step = ordered[index]['NextOffset'] - ordered[index - 1]['NextOffset']
        if step != widths[index]:
            raise ValueError('%s case chain is not contiguous at NextOffset %r' %
                             (phase, ordered[index]['NextOffset']))
    return ordered


def append_index_routes(asset, function_name, routes, *, key_opcode, value_opcode):
    '''Insert integer routes before the default term and return a deep copy.

    asset is a decoded UE4.27 cooked asset and is never mutated. function_name
    names the export holding one flat switch. routes maps new integer keys to
    integer values and is appended in ascending key order, so the resulting
    bytecode is deterministic. key_opcode and value_opcode are EX_IntConst or
    EX_ByteConst.
    '''
    if not isinstance(function_name, str) or not function_name:
        raise ValueError('function_name must be a non-empty string')
    _bounds(key_opcode)
    _bounds(value_opcode)

    wanted = {}
    for key, value in routes.items():
        checked_key = _number('route key', key, key_opcode)
        checked_value = _number('route value', value, value_opcode)
        if checked_key in wanted:
            raise ValueError('duplicate route key %r' % (checked_key,))
        wanted[checked_key] = checked_value

    clone = copy.deepcopy(asset)
    function = K.function_export(clone, function_name)
    if function is None:
        raise ValueError('function export not found: %r' % (function_name,))
    D.decode(clone, function)

    switches = list(K.switches_in(function['ScriptBytecode']))
    if len(switches) != 1:
        raise ValueError('expected one flat switch in %r, found %d' %
                         (function_name, len(switches)))
    switch = switches[0]
    cases = K.switch_cases(switch)
    if not cases:
        raise ValueError('switch in %r has no existing cases' % (function_name,))

    key_width = C.vm_size(type_node(key_opcode, Value=0), clone)
    for key in sorted(cases):
        case = cases[key]
        if _opcode(case['CaseIndexValueTerm']) != _short(key_opcode):
            raise ValueError('case %r key opcode is %r, expected %r' %
                             (key, _opcode(case['CaseIndexValueTerm']), key_opcode))
        if case['CaseIndexValueTerm']['Value'] != key:
            raise ValueError('case %r key expression holds %r' %
                             (key, case['CaseIndexValueTerm']['Value']))
        if C.vm_size(case['CaseIndexValueTerm'], clone) != key_width:
            raise ValueError('case %r key width differs from %r' % (key, key_opcode))

    old_cases = _case_chain(list(cases.values()), clone, 'original')
    last = old_cases[-1]
    default_start = last['NextOffset']
    end_offset = switch['EndGotoOffset']
    default_width = C.vm_size(switch['DefaultTerm'], clone)
    if end_offset - default_start != default_width:
        raise ValueError('default term width %r does not match EndGotoOffset %r' %
                         (default_width, end_offset))

    if not wanted:
        return clone

    clash = sorted(set(wanted) & set(cases))
    if clash:
        raise ValueError('route keys already exist: %r' % (clash,))
    if '$type' not in last:
        raise ValueError('last case has no $type')

    old_terms = {key: copy.deepcopy(case['CaseTerm']) for key, case in cases.items()}
    old_offsets = {key: case['NextOffset'] for key, case in cases.items()}

    blocks = []
    for key in sorted(wanted):
        key_node = type_node(key_opcode, Value=key)
        term_node = type_node(value_opcode, Value=wanted[key])
        if _opcode(key_node) != _short(key_opcode):
            raise ValueError('type_node built %r for %r' % (_opcode(key_node), key_opcode))
        if _opcode(term_node) != _short(value_opcode):
            raise ValueError('type_node built %r for %r' % (_opcode(term_node), value_opcode))
        node_width = C.vm_size(key_node, clone)
        if node_width != key_width:
            raise ValueError('new key %r has width %r, expected %r' %
                             (key, node_width, key_width))
        blocks.append((key, key_node, term_node,
                       node_width + NEXT_OFFSET_SIZE + C.vm_size(term_node, clone)))
    total = sum(block[3] for block in blocks)

    template_type = last['$type']
    D.relocate(function, default_start, total)
    if last['NextOffset'] != default_start + total:
        raise ValueError('relocation did not move the last case NextOffset')
    if switch['EndGotoOffset'] != end_offset + total:
        raise ValueError('relocation did not move the switch EndGotoOffset')
    last['NextOffset'] = default_start

    cursor = default_start
    added = []
    for key, key_node, term_node, width in blocks:
        cursor += width
        added.append({'$type': template_type,
                      'CaseIndexValueTerm': key_node,
                      'CaseTerm': term_node,
                      'NextOffset': cursor})
    switch['Cases'].extend(added)

    D.decode(clone, function)
    final_switches = list(K.switches_in(function['ScriptBytecode']))
    if len(final_switches) != 1:
        raise ValueError('switch count changed after insertion')
    final_switch = final_switches[0]
    final_cases = K.switch_cases(final_switch)
    if set(final_cases) != set(cases) | set(wanted):
        raise ValueError('case key set changed: %r' % (sorted(final_cases),))
    for key, snapshot in old_terms.items():
        if final_cases[key]['CaseTerm'] != snapshot:
            raise ValueError('existing case %r term changed' % (key,))
        if final_cases[key]['NextOffset'] != old_offsets[key]:
            raise ValueError('existing case %r NextOffset changed' % (key,))
    for key, value in wanted.items():
        term_node = final_cases[key]['CaseTerm']
        if _opcode(term_node) != _short(value_opcode) or term_node['Value'] != value:
            raise ValueError('new case %r term is %r' % (key, term_node))

    relocated = _case_chain(list(final_cases.values()), clone, 'relocated')
    new_default_start = end_offset + total - default_width
    if cursor != new_default_start:
        raise ValueError('new case widths do not match the relocation delta')
    if relocated[-1]['NextOffset'] != new_default_start:
        raise ValueError('last case does not end at the relocated default')
    if final_switch['EndGotoOffset'] != end_offset + total:
        raise ValueError('switch EndGotoOffset is %r' % (final_switch['EndGotoOffset'],))
    if final_switch['EndGotoOffset'] - relocated[-1]['NextOffset'] != C.vm_size(final_switch['DefaultTerm'], clone):
        raise ValueError('relocated default term does not match EndGotoOffset')

    return clone
