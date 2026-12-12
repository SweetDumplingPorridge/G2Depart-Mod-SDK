import pytest

from scripts.sdk_cooked_hud_name import make_text_switch

SELECTOR = {'selector': 1}
ORIGINAL = {'original': 1}


def test_switch_routes_names_sorted_and_preserves_donor():
    switch = make_text_switch(SELECTOR, 0, ORIGINAL, [(7, '名'), (6, 'ABC')])
    cases = switch['Cases']
    assert [c['CaseIndexValueTerm']['Value'] for c in cases] == [0, 6, 7]
    assert cases[0]['CaseTerm'] == ORIGINAL
    assert switch['DefaultTerm'] == ORIGINAL
    assert cases[1]['CaseTerm']['Value']['InvariantLiteralString']['Value'] == 'ABC'
    assert cases[-1]['CaseTerm']['Value']['InvariantLiteralString']['Value'] == '名'


def test_accepts_valid_ordinal_boundaries():
    cases = make_text_switch(SELECTOR, 0, ORIGINAL, [(6, 'low'), (254, 'high')])['Cases']
    assert [c['CaseIndexValueTerm']['Value'] for c in cases] == [0, 6, 254]


def test_rejects_non_plain_integer_donor():
    for donor in (True, False, 0.0, '0', None, -1, 6):
        with pytest.raises(ValueError):
            make_text_switch(SELECTOR, donor, ORIGINAL, [])


def test_rejects_duplicate_ordinal():
    with pytest.raises(ValueError):
        make_text_switch(SELECTOR, 0, ORIGINAL, [(6, 'A'), (6, 'B')])


def test_rejects_blank_nul_or_non_string_labels():
    for label in ('', ' ', '\t', 'A\x00B', '\x00', None, 3):
        with pytest.raises(ValueError):
            make_text_switch(SELECTOR, 0, ORIGINAL, [(6, label)])


def test_rejects_ordinals_outside_6_through_254():
    for key in (5, 255, -1, 6.0, '6', True):
        with pytest.raises(ValueError):
            make_text_switch(SELECTOR, 0, ORIGINAL, [(key, 'A')])

def test_hud_name_replaces_both_parts_and_preserves_localization(monkeypatch):
    from scripts import sdk_cooked_hud_name as hud
    code = [{} for _ in range(116)]
    asset = {'Exports': [{'ObjectName': hud.GRAPH, 'ScriptBytecode': code}]}
    for index, name, source in [(109, 'TextBlock_player_name', 'AYA'),
                                (115, 'TextBlock_player_name_2', 'Shameimaru')]:
        literal = {'$type': hud.PREFIX + 'EX_TextConst, UAssetAPI',
                   'Value': {'LocalizedSource': {'Value': source}, 'LocalizedKey': {'Value': 'stock'}}}
        code[index] = {'ObjectExpression': name, 'ContextExpression': {
            'VirtualFunctionName': 'SetText', 'Parameters': [literal]}}
    monkeypatch.setattr(hud.C, 'variable_name', lambda obj: obj)
    monkeypatch.setattr(hud, '_routes', lambda a, labels: [(0, None, SELECTOR, [(7, labels['7'])], None)])
    monkeypatch.setattr(hud, 'rewrite_vm_function', lambda a, graph, mutate: mutate(None))
    monkeypatch.setattr(hud, 'audit_player_asset', lambda a, graph: {'exact': True})
    labels = {'7': '自有角色'}
    hud.bind_hud_names(asset, labels)
    for i, expected in [(109, labels['7']), (115, '')]:
        sw = code[i]['ContextExpression']['Parameters'][0]
        assert sw['DefaultTerm']['Value']['LocalizedKey']['Value'] == 'stock'
        assert sw['Cases'][1]['CaseTerm']['Value']['InvariantLiteralString']['Value'] == expected
    sw['Cases'][1]['CaseTerm'] = sw['DefaultTerm']
    with pytest.raises(ValueError, match='binding changed'):
        hud.verify_hud_names(asset, labels)
