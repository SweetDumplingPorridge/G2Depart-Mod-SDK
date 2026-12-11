import pytest

from sdk.stock_overlay import OfficialStockOverlay, parse_entries


def test_patch_inventory_keeps_replacements_and_deleted_members():
    listing = (
        'LogPakFile: Display: Mount point ../../../G2_depart/\n'
        f'LogPakFile: Display: "Content/编成.uasset" offset: 120, size: 42 bytes, sha1: {"a" * 40}, compression: Zlib.\n'
        f'LogPakFile: Display: "Content/deleted.uexp" offset: -1, size: 0 bytes, sha1: {"0" * 40}, compression: None.'
    )
    overlay = OfficialStockOverlay.__new__(OfficialStockOverlay)
    overlay.entries = parse_entries(listing)
    assert overlay.entries == {'G2_depart/Content/编成.uasset': False, 'G2_depart/Content/deleted.uexp': True}
    assert overlay.covers('G2_depart/Content/编成.uasset')
    assert overlay.covers('G2_depart/Content/deleted.uasset')
    assert not overlay.covers('G2_depart/Content/base-only.uasset')
    with pytest.raises(ValueError, match='deletes required member'):
        overlay.extract('G2_depart/Content/deleted.uexp', None)


@pytest.mark.parametrize('name', ['../escape.uasset', '/root.uasset', 'Content/bad?.uasset'])
def test_patch_inventory_rejects_unsafe_filter(name):
    with pytest.raises(ValueError, match='invalid official patch member'):
        parse_entries(f'Mount point ../../../G2_depart/\n"{name}" offset: 0, size: 42 bytes, sha1: {"a" * 40},')
