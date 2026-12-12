import pytest

from sdk import character_stock_build as stock
from sdk.character_stock_build import CHARACTER_SOURCES, compile_stock_character_assets


def _registry(detail):
    return {'schema': 'g2.content-registry.v1', 'contents': {
        'test.stock-role:character/scout': {
            'kind': 'character', 'slot': 1, 'detail': detail,
            'provenance': {'modId': 'test.stock-role'},
        },
    }}


def test_stock_character_compilation_without_character_needs_no_sources():
    assert compile_stock_character_assets({'contents': {}}, {}) == ({}, {'bindings': {}})


@pytest.mark.parametrize('detail', [
    {'displayName': 'Scout', 'actionProfile': 'unverified'},
    {'displayName': 'Scout', 'actionProfile': 'aya', 'meshVariants': []},
    {'displayName': ' ', 'actionProfile': 'aya'},
])
def test_stock_character_rejects_unsupported_declarations_before_source_reads(detail):
    with pytest.raises(ValueError, match='test.stock-role:character/scout'):
        compile_stock_character_assets(_registry(detail), {})


def test_stock_character_does_not_fall_back_to_repository_fixtures():
    path = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child.uasset'
    assert path in CHARACTER_SOURCES
    sources = {member: {} for member in CHARACTER_SOURCES if member != path}
    with pytest.raises(ValueError, match='Player_BP_Child.uasset'):
        compile_stock_character_assets(_registry({'displayName': 'Scout', 'actionProfile': 'aya'}), sources)


def test_character_collects_owned_presentation_requests():
    from sdk.asset_namespace import asset_namespace

    ns = asset_namespace('test.stock-role')['unrealRoot']
    body, portrait = f'{ns}/Rig/Body.Body', f'{ns}/UI/Portrait.Portrait'
    registry = _registry({'displayName': 'Scout', 'actionProfile': 'aya',
                          'meshVariants': [{'body': body}] * 3, 'portrait': portrait})
    requests = stock.character_presentation_requests(registry)
    assert set(requests.values()) == {(body, 'SkeletalMesh'), (portrait, 'Texture2D')}
    registry['contents']['test.stock-role:character/scout']['detail']['portrait'] = '/Game/Other/Portrait.Portrait'
    from sdk.owned_presentation import owned_object_requests
    with pytest.raises(ValueError, match='owner namespace'):
        list(owned_object_requests(stock.character_presentation_requests(registry)))


def test_stock_character_preserves_default_capacity_and_original_registry(monkeypatch):
    content_id = 'test.stock-role:character/scout'
    detail = {'displayName': 'Scout', 'actionProfile': 'aya'}
    registry = _registry(detail)
    sources = {path: {} for path in CHARACTER_SOURCES}
    sources[stock._member(stock.ROLE_SOURCES['playerParent'])] = {'Exports': [{
        'ObjectName': 'Default__Player_char_main_C',
        'Data': [{'Name': 'backpack_slot_state', 'Value': 5}],
    }]}
    body = '/Game/Stock/Body.Body'
    monkeypatch.setattr(stock, '_variants', lambda *args: [{'body': body} for _ in range(3)])
    monkeypatch.setattr(stock, '_texture_import', lambda *args: -1)

    hud = stock._member(stock.UI + 'UI_main_screen/W_UI_main_right')
    from scripts import sdk_cooked_hud_name
    monkeypatch.setattr(sdk_cooked_hud_name, 'bind_hud_names', lambda asset, names: asset.update(names))

    def compile_character(normalized, base, owned, portraits, **options):
        assert normalized['contents'][content_id]['detail'] == {
            **detail, 'backpackCapacity': 5, 'meshVariants': [{'body': body}] * 3,
        }
        assert dict(owned) == {'test.stock-role': {body}}
        return {'assets': {'player': base['player'], 'picker': base['picker'], 'hud': {}},
                'bindings': {content_id: {'ordinal': 6}},
                'runtimeAssetPaths': {}, 'runtimeUIAssetPaths': {'hud': hud}, 'requiredCookedPackages': []}

    from scripts import sdk_cooked_character_roster_order

    sorted_picker = {'sorted': True}

    def order_roster(picker, donor):
        assert picker is sources[stock._member(stock.ROLE_SOURCES['picker'])]
        assert donor is sources[stock._member(stock.OTHER_SOURCES['backpack'])]
        return sorted_picker

    monkeypatch.setattr(stock, '_load_compiler', lambda: compile_character)
    monkeypatch.setattr(sdk_cooked_character_roster_order, 'extend_roster_order', order_roster)
    assets, evidence = compile_stock_character_assets(registry, sources)
    picker = stock._member(stock.ROLE_SOURCES['picker'])
    assert set(assets) == {stock._member(stock.ROLE_SOURCES['player']), picker, hud}
    assert evidence['hudNames'][hud] == assets[hud] == {'6': 'Scout'}
    assert assets[picker] is sorted_picker
    assert evidence['bindings'] == {content_id: {'ordinal': 6}}
    assert registry['contents'][content_id]['detail'] == detail
