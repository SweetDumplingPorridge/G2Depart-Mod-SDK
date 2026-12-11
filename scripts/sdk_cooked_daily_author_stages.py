"""Poll opted-in stage authors and commit one step through the native quest input."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _finish_code, _import, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _prop


TIMER = 'player_timer_looper_1'
CALLBACK = 'G2SDKShouldAdvanceDailyStage'
BUSY = 'G2SDKPollingDailyStages'


def _int(value):
    return _op('EX_IntConst', Value=value)


def _member(template, row):
    expression = deepcopy(template)
    member = expression
    while vm.type_name(member.get('StructExpression')) == 'EX_StructMemberContext':
        member = member['StructExpression']
    if vm.type_name(member.get('StructExpression')) != 'EX_LocalVariable':
        raise ValueError('daily.stage: native quest struct reference changed')
    member['StructExpression'] = deepcopy(row)
    return expression


def _native_sources(asset):
    timer = _export(asset, TIMER)
    if [vm.type_name(op) for op in timer['ScriptBytecode']] != ['EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']:
        raise ValueError('daily.stage: native one-second timer changed or already extended')
    graph = _export(asset, 'ExecuteUbergraph_' + PAWNS['player'])
    timer_calls = [line for line in map(lambda op: render(asset, op), graph['ScriptBytecode'])
                   if 'K2_SetTimer(self, "player_timer_looper_1",' in line]
    if len(timer_calls) != 1 or not timer_calls[0].endswith('K2_SetTimer(self, "player_timer_looper_1", 1.0, true, +0, +0)'):
        raise ValueError('daily.stage: native one-second timer registration changed')
    reader = _export(asset, 'QS_day_get_quest_hard_LV')
    source = reader['ScriptBytecode']
    if (not render(asset, source[6]).endswith('Array_Length(QS_quest_current)')
            or 'Array_Get(QS_quest_current,' not in render(asset, source[13])
            or 'QS_quest_index_' not in render(asset, source[14])
            or 'QS_requist_input_requist_current_' not in render(asset, source[18])
            or 'QS_requist_input_requist_target_' not in render(asset, source[18])):
        raise ValueError('daily.stage: native active-quest struct layout changed')
    killer = _export(asset, 'QS_day_kill_enemy_quest')
    stock = killer['ScriptBytecode']
    index, = [i for i, op in enumerate(stock)
              if render(asset, op).startswith('QS_Quest_Master.QS_request_input_class(4501, 1,')]
    active = stock[index - 8]
    if 'Array_Contains(QS_quest_index_02_current, ___int_Variable_2)' not in render(asset, active):
        raise ValueError('daily.stage: native accepted-ID guard changed')
    return timer, reader, stock[index], active['AssignmentExpression']


def extend_daily_author_stages(asset, stages):
    """Bind stable quest IDs to authority-side polling and a native one-step commit."""
    if not stages:
        return asset
    result = deepcopy(asset)
    timer, reader, donor, active_donor = _native_sources(result)
    pawn = _export(result, PAWNS['player'] + '_C')
    pawn_ref = result['Exports'].index(pawn) + 1
    amount = _prop(reader, '___int_Array_Index_Variable', 'IntProperty')
    flag = _prop(reader, 'CallFunc_EqualEqual_IntInt_ReturnValue', 'BoolProperty')
    if any(p['Name'] == BUSY for p in pawn['LoadedProperties']):
        raise ValueError('daily.stage was already installed')
    pawn['LoadedProperties'].append(dict(deepcopy(flag), Name=BUSY, PropertyFlags='CPF_Transient'))
    busy = _var(BUSY, pawn_ref)
    master = donor['ObjectExpression']
    saved = _inherited(result, 'GG_save_S')
    template = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, timer, template, component_name='G2SDKDailyStageComponent')
    dispatch.names.add(BUSY)
    index = dispatch.declare(amount, 'G2SDKDailyStageRowIndex')
    length = dispatch.declare(amount, 'G2SDKDailyStageRowCount')
    stage = dispatch.declare(amount, 'G2SDKDailyCurrentStage')
    row_type = _prop(reader, 'CallFunc_Array_Get_Item', 'StructProperty')
    row = dispatch.declare(row_type, 'G2SDKDailyStageRow')
    advance = dispatch.declare(flag, 'G2SDKDailyStageAdvance')
    matched = dispatch.declare(flag, 'G2SDKDailyInputMatched')
    completed = dispatch.declare(flag, 'G2SDKDailyInputCompleted')
    quest_number = dispatch.declare(amount, 'G2SDKDailyInputQuestNumber')
    is_active = dispatch.declare(flag, 'G2SDKDailyStageActive')
    math = _import(result, 'KismetMathLibrary')
    equal = dispatch._ref('EqualEqual_IntInt', math)
    less = dispatch._ref('Less_IntInt', math)
    at_least = dispatch._ref('GreaterEqual_IntInt', math)
    plus = dispatch._ref('Add_IntInt', math)
    negate = dispatch._ref('Not_PreBool', math)

    def call(ref, *args):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(args)))

    length_donor = reader['ScriptBytecode'][6]['Expression']
    length_expr = _context(deepcopy(length_donor['ObjectExpression']),
                           deepcopy(length_donor['ContextExpression']), length['Variable'])
    get_donor = reader['ScriptBytecode'][13]
    row_call = deepcopy(get_donor['ContextExpression'])
    row_call['Parameters'][1:] = deepcopy([index, row])
    row_get = _context(deepcopy(get_donor['ObjectExpression']), row_call)
    quest_id = _member(reader['ScriptBytecode'][14]['AssignmentExpression']['Parameters'][0], row)
    current, total = (_member(value, row) for value in reader['ScriptBytecode'][18]['AssignmentExpression']['Parameters'])

    # Borrowing VM expressions does not transfer their package loading dependencies.
    dispatch.required.add(row_type['Struct'])
    for expression in vm.walk([length_expr, row_get, active_donor, donor, quest_id, current, total]):
        for field in ('StackNode', 'ResolvedOwner'):
            ref = expression.get(field)
            if type(ref) is int and ref < 0:
                dispatch.required.add(ref)
        if vm.type_name(expression) == 'EX_ObjectConst' and expression['Value'] < 0:
            dispatch.required.add(expression['Value'])
    for ref in tuple(dispatch.required):
        if ref < 0:
            owner = result['Imports'][-ref - 1]['OuterIndex']
            if owner < 0:
                dispatch.required.add(owner)

    bypass = dispatch.scope()
    bypass.extend([dispatch.guard(dispatch.valid(master)), dispatch.guard(dispatch.valid(saved)),
                   dispatch.guard(call(negate, busy))])
    dispatch.body.append(_assign(deepcopy(busy), _op('EX_True'), 'EX_LetBool'))
    for content_id, info in sorted(stages.items()):
        count = _int(info['count'])
        runtime_id = _int(info['runtimeId'])
        active_call = deepcopy(active_donor['ContextExpression'])
        active_call['Parameters'][1] = deepcopy(runtime_id)
        active_expr = _context(deepcopy(active_donor['ObjectExpression']), active_call, is_active['Variable'])
        dispatch.body.extend([_assign(deepcopy(stage), _int(-1)), _assign(deepcopy(index), _int(0)),
                              _assign(deepcopy(length), deepcopy(length_expr))])
        dispatch.body.append(_assign(deepcopy(is_active), deepcopy(active_expr), 'EX_LetBool'))
        initially_inactive = dispatch.guard(deepcopy(is_active))
        loop = len(dispatch.body)
        finished_search = dispatch.guard(call(less, index, length))
        dispatch.body.append(deepcopy(row_get))
        other_quest = dispatch.guard(call(equal, quest_id, runtime_id))
        wrong_count = dispatch.guard(call(equal, total, count))
        invalid_low = dispatch.guard(call(at_least, current, _int(0)))
        invalid_high = dispatch.guard(call(less, current, count))
        dispatch.body.append(_assign(deepcopy(stage), deepcopy(current)))
        found = _op('EX_Jump', CodeOffset=0)
        dispatch.body.append(found)
        dispatch.skip_to([other_quest])
        dispatch.body.append(_assign(deepcopy(index), call(plus, index, _int(1))))
        restart = _op('EX_Jump', CodeOffset=0)
        dispatch.body.append(restart)
        dispatch.skip_to([restart], loop)
        dispatch.skip_to([initially_inactive, finished_search, found, wrong_count, invalid_low, invalid_high])
        absent, callback = dispatch.callback(info['component'], CALLBACK, None,
                                             [_op('EX_StringConst', Value=content_id), stage, count])
        dispatch.body.append(_assign(deepcopy(advance), _context(deepcopy(dispatch.local), callback,
                                                               advance['Variable']), 'EX_LetBool'))
        idle = dispatch.guard(deepcopy(advance))
        inactive = dispatch.guard(call(at_least, stage, _int(0)))
        dispatch.body.append(_assign(deepcopy(is_active), active_expr, 'EX_LetBool'))
        became_inactive = dispatch.guard(deepcopy(is_active))
        native_call = deepcopy(donor['ContextExpression'])
        native_call['Parameters'] = deepcopy([runtime_id, _int(1), matched, completed, quest_number])
        dispatch.body.append(_context(deepcopy(master), native_call))
        dispatch.skip_to([absent, idle, inactive, became_inactive])
    dispatch.body.append(_assign(busy, _op('EX_False'), 'EX_LetBool'))
    dispatch.skip_to(bypass)
    dispatch.offsets(0)
    _finish_code(timer, [*dispatch.body, *timer['ScriptBytecode']])
    if not audit_graph(result, TIMER)['exact']:
        raise ValueError('daily.stage: generated poll does not match exact native VM offsets')
    return result
