'''Tests for the animation blueprint request checker.'''

from __future__ import annotations

import copy
from typing import Any

import pytest

from sdk.animcheck import check_animation


def _valid_request() -> dict[str, Any]:
    return {
        'state_machine': {
            'states': [
                {
                    'id': 'idle',
                    'name': 'Idle',
                    'animation': 'Idle',
                    'is_entry': True,
                    'looping': True,
                },
                {
                    'id': 'walk',
                    'name': 'Walk',
                    'animation': 'Walk',
                    'is_entry': False,
                    'looping': True,
                },
            ],
            'transitions': [
                {
                    'from': 'idle',
                    'to': 'walk',
                    'blend_time': 0.2,
                    'condition': {
                        'type': 'time_remaining',
                        'threshold': 0.1,
                    },
                },
            ],
        },
        'variables': [
            {'name': 'is_walking', 'type': 'bool', 'default': 'false'},
        ],
        'event_graph': {
            'nodes': [
                {'id': 'start', 'type': 'BeginPlay', 'params': {}},
                {'id': 'apply', 'type': 'PrintString', 'params': {}},
            ],
            'connections': [
                {'from': 'start.then', 'to': 'apply.exec'},
            ],
        },
    }


def _single_state_request(*, looping: bool = True) -> dict[str, Any]:
    return {
        'state_machine': {
            'states': [
                {
                    'id': 'idle',
                    'name': 'Idle',
                    'animation': 'Idle',
                    'is_entry': True,
                    'looping': looping,
                },
            ],
            'transitions': [],
        },
        'variables': [],
        'event_graph': {'nodes': [], 'connections': []},
    }


def _custom_event_request() -> dict[str, Any]:
    request = _valid_request()
    request['event_graph']['nodes'][0]['type'] = 'CustomEvent'
    request['event_graph']['nodes'][0]['params'] = {'event_name': 'custom'}
    return request


def _assert_warning(result: dict[str, Any]) -> None:
    warnings = result['warnings']
    assert isinstance(warnings, list)
    assert warnings
    assert all(isinstance(item, str) for item in warnings)


def test_valid_request_reports_counts_and_no_warnings() -> None:
    result = check_animation(_valid_request())

    assert set(result) == {
        'states',
        'transitions',
        'nodes',
        'connections',
        'warnings',
    }
    assert result['states'] == 2
    assert result['transitions'] == 1
    assert result['nodes'] == 2
    assert result['connections'] == 1
    assert result['warnings'] == []
    for key in ('states', 'transitions', 'nodes', 'connections'):
        assert isinstance(result[key], int)


def test_known_bool_variable_condition_is_valid() -> None:
    request = _valid_request()
    request['state_machine']['transitions'][0]['condition'] = {
        'type': 'bool_variable',
        'variable': 'is_walking',
        'value': 'false',
    }

    result = check_animation(request)

    assert result['transitions'] == 1
    assert result['warnings'] == []


@pytest.mark.parametrize('payload', [None, [], 'not a request', 7])
def test_non_mapping_request_raises_value_error(payload: object) -> None:
    with pytest.raises(ValueError):
        check_animation(payload)


def test_malformed_state_machine_raises_value_error() -> None:
    request = _valid_request()
    request['state_machine']['states'] = 'not a list'

    with pytest.raises(ValueError):
        check_animation(request)


def test_duplicate_state_raises_value_error() -> None:
    request = _valid_request()
    duplicate = copy.deepcopy(request['state_machine']['states'][0])
    duplicate['is_entry'] = False
    request['state_machine']['states'].append(duplicate)

    with pytest.raises(ValueError):
        check_animation(request)


def test_missing_entry_state_raises_value_error() -> None:
    request = _valid_request()
    for state in request['state_machine']['states']:
        state['is_entry'] = False

    with pytest.raises(ValueError):
        check_animation(request)


@pytest.mark.parametrize('field', ['from', 'to'])
def test_unknown_transition_endpoint_raises_value_error(field: str) -> None:
    request = _valid_request()
    request['state_machine']['transitions'][0][field] = 'missing_state'

    with pytest.raises(ValueError):
        check_animation(request)


def test_unknown_bool_variable_raises_value_error() -> None:
    request = _valid_request()
    request['state_machine']['transitions'][0]['condition'] = {
        'type': 'bool_variable',
        'variable': 'missing_flag',
        'value': 'true',
    }

    with pytest.raises(ValueError):
        check_animation(request)


def test_unreachable_state_raises_value_error() -> None:
    request = _valid_request()
    request['state_machine']['states'].append(
        {
            'id': 'float',
            'name': 'Float',
            'animation': 'Float',
            'is_entry': False,
            'looping': True,
        }
    )

    with pytest.raises(ValueError):
        check_animation(request)


@pytest.mark.parametrize(
    ('field', 'endpoint'),
    [
        ('from', 'ghost.out'),
        ('to', 'ghost.in'),
    ],
)
def test_invalid_event_graph_endpoint_raises_value_error(
    field: str, endpoint: str
) -> None:
    request = _valid_request()
    request['event_graph']['connections'][0][field] = endpoint

    with pytest.raises(ValueError):
        check_animation(request)


@pytest.mark.parametrize('role', ['exec', 'Execute'])
def test_duplicate_event_graph_input_raises_value_error(role) -> None:
    request = _valid_request()
    request['event_graph']['nodes'].append(
        {'id': 'alternate', 'type': 'BeginPlay', 'params': {}}
    )
    request['event_graph']['connections'].append(
        {'from': 'alternate.then', 'to': f'apply.{role}'}
    )

    with pytest.raises(ValueError):
        check_animation(request)


def test_unknown_self_variable_raises_value_error() -> None:
    request = _valid_request()
    node = request['event_graph']['nodes'][1]
    node['type'] = 'VariableGet'
    node['params'] = {'var_name': 'missing_self_variable'}

    with pytest.raises(ValueError):
        check_animation(request)


def test_nonlooping_state_without_exits_warns() -> None:
    result = check_animation(_single_state_request(looping=False))

    _assert_warning(result)


def test_held_bool_timed_reentry_warns() -> None:
    request = {
        'state_machine': {
            'states': [
                {
                    'id': 'idle',
                    'name': 'Idle',
                    'animation': 'Idle',
                    'is_entry': True,
                    'looping': False,
                },
                {
                    'id': 'walk',
                    'name': 'Walk',
                    'animation': 'Walk',
                    'is_entry': False,
                    'looping': True,
                },
            ],
            'transitions': [
                {
                    'from': 'idle',
                    'to': 'walk',
                    'blend_time': 0.1,
                    'condition': {
                        'type': 'time_remaining',
                        'threshold': 0.1,
                    },
                },
                {
                    'from': 'walk',
                    'to': 'idle',
                    'blend_time': 0.2,
                    'condition': {
                        'type': 'bool_variable',
                        'variable': 'hold',
                        'value': 'true',
                    },
                },
            ],
        },
        'variables': [
            {'name': 'hold', 'type': 'bool', 'default': 'true'},
        ],
        'event_graph': {'nodes': [], 'connections': []},
    }

    result = check_animation(request)

    _assert_warning(result)


def test_custom_event_warns() -> None:
    result = check_animation(_custom_event_request())

    _assert_warning(result)


def test_duplicate_event_name_ignores_case():
    request = _custom_event_request()
    request['event_graph']['nodes'].append(
        {'id': 'other', 'type': 'CustomEvent', 'params': {'event_name': 'CUSTOM'}}
    )
    with pytest.raises(ValueError, match='duplicate custom event'):
        check_animation(request)


def test_value_wire_does_not_execute_a_setter():
    request = _valid_request()
    request['event_graph'] = {
        'nodes': [
            {'id': 'get', 'type': 'VariableGet', 'params': {'var_name': 'is_walking'}},
            {'id': 'set', 'type': 'VariableSet', 'params': {'var_name': 'is_walking'}},
        ],
        'connections': [{'from': 'get.is_walking', 'to': 'set.is_walking'}],
    }
    assert any('execution' in warning for warning in check_animation(request)['warnings'])


@pytest.mark.parametrize('factory', [_valid_request, _custom_event_request])
def test_requests_are_not_mutated(factory) -> None:
    request = factory()
    original = copy.deepcopy(request)

    check_animation(request)

    assert request == original
