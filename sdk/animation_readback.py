def _require_mapping(value, path):
    if not isinstance(value, dict):
        raise ValueError(path + ' must be a mapping')
    return value


def _require_list(value, path):
    if not isinstance(value, list):
        raise ValueError(path + ' must be a list')
    return value


def _require_text(value, path):
    if not isinstance(value, str) or not value:
        raise ValueError(path + ' must be a non-empty string')
    return value


def _require_int(value, path):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(path + ' must be an integer')
    if value < 0:
        raise ValueError(path + ' must not be negative')
    return value


def _verify_counts(request, anim):
    state_machine = _require_mapping(
        request.get('state_machine'),
        'request.state_machine',
    )
    states = _require_list(
        state_machine.get('states'),
        'request.state_machine.states',
    )
    transitions = _require_list(
        state_machine.get('transitions'),
        'request.state_machine.transitions',
    )
    counts = _require_mapping(anim.get('counts'), 'anim.counts')
    state_count = _require_int(counts.get('state_count'), 'anim.counts.state_count')
    transition_count = _require_int(
        counts.get('transition_count'),
        'anim.counts.transition_count',
    )
    if state_count != len(states):
        raise ValueError(
            'anim.counts.state_count must equal len(request.state_machine.states)'
        )
    if transition_count != len(transitions):
        raise ValueError(
            'anim.counts.transition_count must equal '
            'len(request.state_machine.transitions)'
        )
    return {
        'state_count': state_count,
        'transition_count': transition_count,
    }


def _signature(nodes):
    from collections import Counter
    kinds = Counter()
    events = Counter()
    for node in nodes:
        node = _require_mapping(node, 'event node')
        kind = _require_text(node.get('type'), 'node.type')
        if kind != 'Comment':
            kinds[kind] += 1
        if kind == 'CustomEvent':
            params = _require_mapping(node.get('params'), 'CustomEvent.params')
            events[_require_text(params.get('event_name'), 'event_name')] += 1
    return kinds, events


def verify_animation_readback(request, anim, event):
    """Compare the request and native inspection data. Does not test execution."""
    for data, label in ((request, 'request'), (anim, 'anim'), (event, 'event')):
        _require_mapping(data, label)
    path = _require_text(request.get('asset_path'), 'request.asset_path')
    generated = path + '.' + path.rsplit('/', 1)[-1] + '_C'
    for data, key in ((anim, 'blueprint_status'), (event, 'compile_status')):
        if data.get('asset_path') != path or data.get('generated_class_path') != generated:
            raise ValueError('asset_path or generated_class_path mismatch')
        if data.get(key) != 'UpToDate':
            raise ValueError(key + ' must be UpToDate')
    if anim.get('target_skeleton') != _require_text(request.get('skeleton_path'), 'skeleton_path'):
        raise ValueError('target_skeleton mismatch')
    result = _verify_counts(request, anim)
    expected = _require_mapping(request.get('event_graph', {}), 'event_graph')
    graph = _require_mapping(event.get('graph'), 'event.graph')
    if graph.get('graph_name') != 'EventGraph':
        raise ValueError('expected EventGraph')
    for key in ('node', 'connection'):
        items = _require_list(graph.get(key + 's'), 'graph.' + key + 's')
        count = _require_int(graph.get(key + '_count'), key + '_count')
        if count != len(items) or any(not isinstance(item, dict) for item in items):
            raise ValueError('invalid graph.' + key + 's')
        result['event_' + key + '_count'] = count
    requested, names = _signature(_require_list(expected.get('nodes', []), 'event_graph.nodes'))
    actual, found = _signature(graph['nodes'])
    if requested - actual or names - found:
        raise ValueError('EventGraph missing node types or custom events')
    if len(graph['connections']) < len(_require_list(expected.get('connections', []), 'event_graph.connections')):
        raise ValueError('EventGraph missing connections')
    return result
