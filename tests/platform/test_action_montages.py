import pytest

from sdk.character_stock_build import character_presentation_requests

CID = 'example:character/test'
MOD = 'example'
EVENTS = ('fire', 'fireHip', 'fireSMG', 'firePistol', 'firePistolN', 'firePistolHip', 'equipPrimary', 'equipSecondary')


def _registry(**detail):
    return {'contents': {CID: {
        'kind': 'character',
        'provenance': {'modId': MOD},
        'detail': {'displayName': 'Test', 'actionProfile': 'aya', **detail},
    }}}


@pytest.mark.parametrize('event', EVENTS)
def test_montage_request(event):
    path = '/Game/Actions/Clip.Clip'
    requests = character_presentation_requests(_registry(
        meshVariants=[{'body': 'body'}]*3, animationClass='abp', actionMontages={event: path}))
    assert requests[MOD, CID, 'actionMontages.'+event] == (path, 'AnimMontage')


@pytest.mark.parametrize('actions', [{}, [], {'unknown': 'any'}, None])
def test_invalid_events(actions):
    with pytest.raises(ValueError, match='actionMontages'):
        character_presentation_requests(_registry(
            meshVariants=[{'body': 'body'}]*3, animationClass='abp', actionMontages=actions))


def test_single_node_cannot_play_montages():
    with pytest.raises(ValueError, match='actionMontages'):
        character_presentation_requests(_registry(
            meshVariants=[{'body': 'body'}]*3, idleAnimation='idle', actionMontages={'fire': 'clip'}))


def test_dynamic_operand_preserves_other_characters_and_unlisted_montages():
    from scripts.sdk_cooked_montages import _argument, _op
    original = _op('LocalVariable', Variable={})
    selector = _op('InstanceVariable', Variable={})
    slot = _argument(selector, original, {'9': {-100: -101}, '14': {-100: -103}})
    assert slot['DefaultTerm'] == original
    assert slot['Cases'][-1]['CaseIndexValueTerm'] == selector
    for case, ordinal, ref in zip(slot['Cases'][:2], (14, 9), (-103, -101)):
        assert case['CaseIndexValueTerm']['Value'] == ordinal
        inner = case['CaseTerm']
        assert inner['IndexTerm'] == inner['DefaultTerm'] == original
        assert inner['Cases'][0]['CaseTerm']['Value'] == ref
        assert inner['Cases'][-1]['CaseTerm'] == original
