'''Validate a native animation blueprint build request.'''

from collections import deque


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) != float('inf') and value == value


def _require(ok, location, message):
    if not ok:
        raise ValueError(f'{location}: {message}')


def _sequence(container, key, location, required=False):
    value = container.get(key, None if required else [])
    _require(isinstance(value, list), f'{location}.{key}', 'must be an array')
    return value


def _states(machine):
    result, order = {}, []
    for index, raw in enumerate(_sequence(machine, 'states', 'state_machine', True)):
        location = f'state_machine.states[{index}]'
        _require(isinstance(raw, dict), location, 'must be an object')
        state_id = raw.get('id')
        _require(isinstance(state_id, str) and state_id, f'{location}.id', 'must be a non-empty string')
        _require(state_id not in result, f'{location}.id', f'duplicate state {state_id!r}')
        name, animation = raw.get('name'), raw.get('animation')
        is_entry, looping = raw.get('is_entry', False), raw.get('looping', True)
        _require(isinstance(name, str) and name.strip(), f'{location}.name', 'must be a string')
        _require(isinstance(animation, str) and animation.strip(), f'{location}.animation', 'must be a string')
        _require(isinstance(is_entry, bool), f'{location}.is_entry', 'must be a boolean')
        _require(isinstance(looping, bool), f'{location}.looping', 'must be a boolean')
        result[state_id] = {'name': name, 'animation': animation, 'is_entry': is_entry, 'looping': looping}
        order.append(state_id)
    return result, order


def _variables(request):
    result = {}
    for index, raw in enumerate(_sequence(request, 'variables', 'request')):
        location = f'request.variables[{index}]'
        _require(isinstance(raw, dict), location, 'must be an object')
        name = raw.get('name')
        _require(isinstance(name, str) and name, f'{location}.name', 'must be a non-empty string')
        _require(name not in result, f'{location}.name', f'duplicate variable {name!r}')
        _require(raw.get('type') == 'bool', f'{location}.type', 'only bool variables are supported')
        default = raw.get('default', 'false')
        _require(default in ('true', 'false'), f'{location}.default', 'must be the string true or false')
        result[name] = {'type': 'bool', 'default': default}
    return result


def _condition(transition, location, variables):
    condition = transition.get('condition')
    _require(isinstance(condition, dict), f'{location}.condition', 'must be an object')
    kind = condition.get('type')
    if kind == 'bool_variable':
        variable, value = condition.get('variable'), condition.get('value')
        _require(isinstance(variable, str) and variable, f'{location}.condition.variable', 'must be a non-empty string')
        _require(variable in variables, f'{location}.condition.variable', f'unknown bool variable {variable!r}')
        _require(value in ('true', 'false'), f'{location}.condition.value', 'must be the string true or false')
        return {'type': kind, 'variable': variable, 'value': value}
    if kind == 'time_remaining':
        threshold = condition.get('threshold')
        _require(_number(threshold) and threshold >= 0, f'{location}.condition.threshold', 'must be a non-negative number')
        return {'type': kind, 'threshold': threshold}
    raise ValueError(f'{location}.condition.type: unsupported condition type {kind!r}')


def _transitions(machine, states, order, variables):
    result = []
    outgoing = {state_id: [] for state_id in order}
    for index, raw in enumerate(_sequence(machine, 'transitions', 'state_machine', True)):
        location = f'state_machine.transitions[{index}]'
        _require(isinstance(raw, dict), location, 'must be an object')
        source, target = raw.get('from'), raw.get('to')
        _require(isinstance(source, str) and source, f'{location}.from', 'must be a non-empty string')
        _require(isinstance(target, str) and target, f'{location}.to', 'must be a non-empty string')
        _require(source in states, f'{location}.from', f'unknown state {source!r}')
        _require(target in states, f'{location}.to', f'unknown state {target!r}')
        blend = raw.get('blend_time', 0.0)
        _require(_number(blend) and blend >= 0, f'{location}.blend_time', 'must be a non-negative number')
        transition = {'from': source, 'to': target, 'blend_time': blend, 'condition': _condition(raw, location, variables)}
        result.append(transition)
        outgoing[source].append(transition)
    return result, outgoing


def _graph(graph, variables):
    nodes, node_ids, connections, incoming = [], set(), [], {}
    _require(isinstance(graph, dict), 'request.event_graph', 'must be an object')
    events = set()
    for index, raw in enumerate(_sequence(graph, 'nodes', 'event_graph')):
        location = f'event_graph.nodes[{index}]'
        _require(isinstance(raw, dict), location, 'must be an object')
        node_id, node_type = raw.get('id'), raw.get('type')
        _require(isinstance(node_id, str) and node_id.strip() and '.' not in node_id,
                 f'{location}.id', 'must be a non-empty id without a dot')
        _require(node_id not in node_ids, f'{location}.id', f'duplicate node id {node_id!r}')
        _require(isinstance(node_type, str) and node_type, f'{location}.type', 'must be a non-empty string')
        params = raw.get('params', {})
        _require(isinstance(params, dict), f'{location}.params', 'must be an object')
        node_ids.add(node_id)
        if node_type == 'CustomEvent':
            event = params.get('event_name')
            _require(isinstance(event, str) and event.strip(), location, 'missing event_name')
            _require(event.casefold() not in events, location, f'duplicate custom event {event!r}')
            events.add(event.casefold())
        if node_type in ('VariableSet', 'VariableGet'):
            name = params.get('var_name')
            _require(isinstance(name, str) and name.strip(), f'{location}.params.var_name', 'missing variable name')
            scope = params.get('scope', 'self')
            _require(scope in ('self', 'target'), location, 'invalid variable scope')
            if scope == 'self':
                _require(name in variables, f'{location}.params.var_name', f'unknown self variable {name!r}')
            else:
                _require(params.get('target_class'), location, 'target scope requires target_class')
        nodes.append(raw)
        incoming[node_id] = 0
    seen_inputs = set()
    for index, raw in enumerate(_sequence(graph, 'connections', 'event_graph')):
        location = f'event_graph.connections[{index}]'
        _require(isinstance(raw, dict), location, 'must be an object')
        for key in ('from', 'to'):
            endpoint = raw.get(key)
            _require(isinstance(endpoint, str) and '.' in endpoint, f'{location}.{key}', 'must be an endpoint id.pin')
            node_id, _, pin = endpoint.partition('.')
            _require(node_id in node_ids, f'{location}.{key}', f'unknown node id {node_id!r}')
            _require(bool(pin.strip()), f'{location}.{key}', 'pin name must be non-empty')
        to_endpoint = raw['to']
        target, _, role = to_endpoint.partition('.')
        execution = role.lower() in ('exec', 'execute')
        input_key = (target, 'execute' if execution else role)
        _require(input_key not in seen_inputs, f'{location}.to', f'duplicate input connection {to_endpoint!r}')
        seen_inputs.add(input_key)
        connections.append({'from': raw['from'], 'to': to_endpoint})
        if execution:
            incoming[target] += 1
    return nodes, connections, incoming


def _warnings(order, states, outgoing, nodes, incoming):
    warnings = []
    bool_edges = {(edge['from'], edge['to']) for edges in outgoing.values()
                  for edge in edges if edge['condition']['type'] == 'bool_variable'}
    for state_id in order:
        state, exits = states[state_id], outgoing[state_id]
        if not state['looping'] and not exits:
            warnings.append(f'state {state_id}: nonlooping state without exits')
        if not state['looping'] and exits and all(item['condition']['type'] == 'bool_variable' for item in exits):
            warnings.append(f'state {state_id}: nonlooping state has bool-only exits')
        for transition in exits:
            target = transition['to']
            if transition['condition']['type'] == 'time_remaining' and (target, state_id) in bool_edges:
                warnings.append(f'state {state_id}: a held bool may retrigger after timed exit to {target}')
            if target != state_id:
                continue
            if transition['condition']['type'] == 'bool_variable':
                warnings.append(f'state {state_id}: held bool reentry')
            else:
                warnings.append(f'state {state_id}: timed reentry')
    for node in nodes:
        node_id = node['id']
        if node['type'] == 'CustomEvent':
            event = node['params']['event_name']
            warnings.append(f'node {node_id}: verify the external caller for {event}')
        if node['type'] == 'VariableSet' and not incoming[node_id]:
            warnings.append(f'node {node_id}: unconnected execution input on VariableSet')
    return warnings


def check_animation(request):
    _require(isinstance(request, dict), 'request', 'must be an object')
    machine = request.get('state_machine')
    _require(isinstance(machine, dict), 'request.state_machine', 'must be an object')
    states, order = _states(machine)
    entries = [state_id for state_id in order if states[state_id]['is_entry']]
    _require(len(entries) == 1, 'state_machine.states', 'exactly one entry state is required')
    variables = _variables(request)
    transitions, outgoing = _transitions(machine, states, order, variables)
    nodes, connections, incoming = _graph(request.get('event_graph', {}), variables)
    reached, queue = set(entries), deque(entries)
    while queue:
        state_id = queue.popleft()
        for transition in outgoing[state_id]:
            if transition['to'] not in reached:
                reached.add(transition['to'])
                queue.append(transition['to'])
    unreachable = [state_id for state_id in order if state_id not in reached]
    if unreachable:
        raise ValueError('state_machine.states: unreachable states: ' + ', '.join(unreachable))
    return {
        'states': len(order),
        'transitions': len(transitions),
        'nodes': len(nodes),
        'connections': len(connections),
        'warnings': _warnings(order, states, outgoing, nodes, incoming),
    }
