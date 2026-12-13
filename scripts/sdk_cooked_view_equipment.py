"""Opt-in primary equipment attachment for separate camera arms."""
from copy import deepcopy

from scripts.sdk_cooked_view_bones import ATTACH, C, _call, _enabled, _field, _op


def spawn_site(asset, code):
    sites = []
    for i, node in enumerate(code):
        call = node.get('ContextExpression', {})
        if (C.variable_name(node.get('ObjectExpression')) == 'AA_weapon_main'
                and C.import_name(asset, call.get('StackNode')) == 'SetActorScale3D'
                and 'K2_AttachToComponent' in str(code[i-2])):
            sites.append(i)
    if len(sites) != 1:
        raise ValueError(f'expected one primary equipment spawn, found {sites}')
    return sites[0]


def equipment_ops(asset, template, code, selector, profiles, sockets, field, first, target):
    from scripts.sdk_cooked_first_person import valid
    actor = _field(code, 'AA_weapon_main')
    def skip(test):
        return _op('JumpIfNot', CodeOffset=target, BooleanExpression=test)
    def attach(parent, name):
        return _call(template, actor, ATTACH, deepcopy(parent), _op('NameConst', Value=name),
                     _op('ByteConst', Value=2), _op('ByteConst', Value=2),
                     _op('ByteConst', Value=1), _op('False'))
    enabled = _enabled(selector, {k: k in sockets for k in profiles})
    ops = [skip(enabled), skip(valid(asset, actor))]
    if first is False:
        return ops + [attach(_field(code, 'Mesh'), 'S_gun_01')]
    if first is not True:
        ops.extend([skip(deepcopy(first)), skip(valid(asset, field))])
    names = sorted(set(sockets.values()))
    node = attach(field, names[0])
    if len(names) > 1:
        selected = deepcopy(enabled)
        for case in selected['Cases']:
            key = str(case['CaseIndexValueTerm']['Value'])
            case['CaseTerm'] = _op('NameConst', Value=sockets.get(key, names[0]))
        selected['DefaultTerm'] = _op('NameConst', Value=names[0])
        node['ContextExpression']['Parameters'][1] = selected
    return ops + [node]


def verify_equipment(asset, code, start, first, sockets, profiles):
    field = _field(code, 'G2SDKFirstPersonArms')
    expected = equipment_ops(asset, code[start-1], code, _field(code, 'character_type'),
                             profiles, sockets, field, _field(code, 'is_1st_camera') if first is None else first,
                             code[start]['CodeOffset'])
    def semantic(node):
        clean = deepcopy(node)
        for item in C.walk(clean):
            if isinstance(item, dict):
                for key in ('Offset', 'NextOffset', 'EndGotoOffset'):
                    item.pop(key, None)
        return clean
    end = start + len(expected)
    if semantic(code[start:end]) != semantic(expected):
        raise ValueError('equipment attachment changed')
    return code[end]
