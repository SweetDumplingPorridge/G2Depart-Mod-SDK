from copy import deepcopy

import pytest

from scripts import sdk_cooked_equipment_placement as placement


def _input():
    return {fn: [{'CaseIndexValueTerm': {'Value': i}, 'CaseTerm': {'slot': i}}
                 for i in range(13)] for fn in placement.FUNCTIONS}


def test_sparse_placement_preserves_both_stock_switches(monkeypatch):
    monkeypatch.setattr(placement, '_cases', lambda asset, fn: asset[fn])
    monkeypatch.setattr(placement, 'capture_graph', lambda *args: {})
    monkeypatch.setattr(placement, 'relocate_graph', lambda *args: None)
    monkeypatch.setattr(placement, 'audit_graph', lambda *args: {'exact': True})
    source = _input()
    routes = {254: 2, 14: 7, 17: 2}
    output = placement.extend_placement(source, routes)
    assert source == _input()
    for fn in placement.FUNCTIONS:
        assert output[fn][:13] == source[fn]
        assert [c['CaseTerm']['slot'] for c in output[fn][13:]] == [7, 2, 2]
        damaged = deepcopy(output)
        damaged[fn][13]['CaseTerm']['slot'] = 1
        with pytest.raises(ValueError, match='donor'):
            placement.verify_placement(damaged, routes)
    with pytest.raises(ValueError, match='stock'):
        placement.extend_placement(output, routes)


@pytest.mark.parametrize('routes', [{}, {12: 1}, {255: 1}, {13: 13}, {15: False}])
def test_invalid_placement_ordinals_are_rejected(routes):
    with pytest.raises(ValueError):
        placement.extend_placement({}, routes)
