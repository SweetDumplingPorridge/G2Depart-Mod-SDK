'''Pure cooked Player_BP_Child progression save-route extender for LV/EXP/HP.'''
import copy
import math
import r71_ammo_shoot_bytecode as D
from r7_merged_cooked_common import function_export, named_export, walk

FIELDS = {'LV': ('LV_current', 'IntProperty'), 'EXP': ('EXP_current', 'FloatProperty'), 'HP': ('HP_current', 'FloatProperty')}
SETTERS = {'SSS_LV_current', 'SSS_EXP_current'}
OWNER = -575
CLASS = 'GG_save_D_C'

def _kind(node):
    return D.type_name(node).rsplit('.', 1)[-1]

def _validate(defaults):
    if not isinstance(defaults, dict):
        raise TypeError('defaults must be a mapping')
    out = {}
    for ordinal, role in defaults.items():
        if (isinstance(ordinal, bool) or not isinstance(ordinal, int) or not 6 <= ordinal <= 254
                or not isinstance(role, dict) or set(role) != {'LV_current', 'EXP_current', 'HP_current'}):
            raise ValueError('ordinals must be ints in 6..254 with exact role fields')
        lv, exp, hp = role['LV_current'], role['EXP_current'], role['HP_current']
        if isinstance(lv, bool) or not isinstance(lv, int) or lv <= 0:
            raise ValueError('LV_current must be a positive int')
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp) or exp < 0:
            raise ValueError('EXP_current must be finite and >= 0')
        if isinstance(hp, bool) or not isinstance(hp, (int, float)) or not math.isfinite(hp) or hp <= 0:
            raise ValueError('HP_current must be finite and > 0')
        out[ordinal] = {'LV_current': lv, 'EXP_current': exp, 'HP_current': hp}
    return out

def _measure(asset, fn, name):
    size = 327 if name in SETTERS else 597
    ret, end = (324, 326) if size == 327 else (594, 596)
    code = fn['ScriptBytecode']
    nodes = D.decode(asset, fn)['nodes']
    if int(fn['ScriptBytecodeSize']) != size or len(code) < 14 or sum(int(n['size']) for n in nodes) != size:
        raise RuntimeError(name + ': bad stock size')
    if (int(nodes[12]['address']), int(nodes[13]['address']), int(nodes[13]['size'])) != (270, 275, 49):
        raise RuntimeError(name + ': bad stock jump/donor')
    if (_kind(code[12]), _kind(code[13]), _kind(code[-1])) != ('EX_Jump', 'EX_Let', 'EX_EndOfScript'):
        raise RuntimeError(name + ': bad stock kinds')
    if int(code[12].get('CodeOffset', -1)) != ret or int(nodes[-1]['address']) != end:
        raise RuntimeError(name + ': bad return/end')
    expr = code[0].get('AssignmentExpression')
    params = expr.get('Parameters') if isinstance(expr, dict) else None
    if not isinstance(params, (list, tuple)) or len(params) < 2 or not isinstance(params[1], dict) or 'Value' not in params[1]:
        raise RuntimeError(name + ': bad selector enum')
    return ret, end

def _find(items, name):
    return next((item for item in items if item.get('Name') == name), None)

def _paths(node, old, new):
    hit = 0
    for fp in walk(node):
        if isinstance(fp, dict) and fp.get('Path') == old and fp.get('ResolvedOwner') == OWNER:
            fp['Path'] = [new]
            hit += 1
    return hit

def _pair(code, ordinal, target):
    pair = copy.deepcopy(code[:2])
    pair[0]['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
    pair[1]['CodeOffset'] = target
    return pair

def _body(code, field, name, target):
    let = copy.deepcopy(code[13])
    if not _paths(let, [field + '_AYA'], name):
        raise RuntimeError('donor body has no matching FFieldPath')
    jump = copy.deepcopy(code[12])
    jump['CodeOffset'] = target
    return [let, jump]

def _field_name(field, ordinal):
    return f'G2SDK_{field}_{ordinal:03d}'


def _route(fn, field, ordinals, old_return, old_end, *, shared=False):
    code, count = fn['ScriptBytecode'], len(ordinals)
    D.relocate(fn, 270, 45 * count)
    D.relocate(fn, old_end + 45 * count, 54 * count)
    ret, base = old_return + 45 * count, old_end + 45 * count
    pairs, bodies = [], []
    for index, ordinal in enumerate(ordinals):
        name = field + '_AYA' if shared else _field_name(field, ordinal)
        pairs.extend(_pair(code, ordinal, base + 54 * index))
        bodies.extend(_body(code, field, name, ret))
    code[12:12] = pairs
    code[-1:-1] = bodies

def _final(asset, fn, end):
    nodes = D.decode(asset, fn)['nodes']
    if sum(int(n['size']) for n in nodes) != int(fn['ScriptBytecodeSize']):
        raise RuntimeError(fn['ObjectName'] + ': final VM size')
    if int(nodes[-1]['address']) != end:
        raise RuntimeError(fn['ObjectName'] + ': final End')

def extend_character_progression_save(player, save, defaults):
    roles = _validate(defaults)
    out_player, out_save = copy.deepcopy(player), copy.deepcopy(save)
    if not roles:
        return out_player, out_save
    ordinals = sorted(roles)
    cls = named_export(out_save, CLASS)
    cdo = named_export(out_save, 'Default__' + CLASS)
    props, data = cls['LoadedProperties'], cdo['Data']
    if out_player['Imports'][-OWNER - 1]['ObjectName'] != CLASS:
        raise RuntimeError('donor owner import is not GG_save_D_C')
    for prefix, (field, serialized) in FIELDS.items():
        for function_name in ('GSS_' + field, 'SSS_' + field):
            fn = function_export(out_player, function_name)
            old_return, old_end = _measure(out_player, fn, function_name)
            # The native playable-character routes share level and experience.
            # Keep registered fields for the separate companion routes and old saves.
            _route(fn, field, ordinals, old_return, old_end, shared=prefix in ('LV', 'EXP'))
            _final(out_player, fn, old_end + 99 * len(ordinals))
        donor_prop = _find(props, field + '_AYA')
        donor_data = _find(data, field + '_AYA')
        if prefix == 'EXP':
            donor_data = donor_data or _find(data, 'HP_current_AYA')
        if donor_prop is None or donor_data is None or serialized != donor_prop.get('SerializedType'):
            raise RuntimeError(prefix + ': bad donor property/CDO')
        for ordinal in ordinals:
            name = _field_name(field, ordinal)
            if _find(props, name) is not None or _find(data, name) is not None:
                raise ValueError(f'duplicate save field {name}')
            prop, item = copy.deepcopy(donor_prop), copy.deepcopy(donor_data)
            prop['Name'] = item['Name'] = name
            value = roles[ordinal][field]
            item['Value'] = value if prefix == 'LV' else ('+0' if float(value) == 0 else float(value))
            props.append(prop)
            data.append(item)
            for asset in (out_player, out_save):
                names = asset.setdefault('NameMap', [])
                if name not in names:
                    names.append(name)
    return out_player, out_save
