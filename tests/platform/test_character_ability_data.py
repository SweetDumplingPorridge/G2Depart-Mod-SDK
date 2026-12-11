from copy import deepcopy

import pytest

from sdk.character_ability_data_adapter import compile_character_ability_table
from sdk.character_ability_data_adapter import compile_standard_character_ability_table
from sdk.weapon_id_allocator import rows


PREFIX = "01_character_type_Enum::NewEnumerator"


def stock_table():
    return {
        "NameMap": [],
        "Exports": [{"Table": {"Data": [
            {"Name": str(i), "Value": [
                {"Name": "ability_character_type_01_GUID",
                 "$type": "UAssetAPI.PropertyTypes.Objects.BytePropertyData, UAssetAPI",
                 "EnumValue": PREFIX + str((i - 1) // 8)},
                {"Name": "ability_name_02_GUID", "CultureInvariantString": "Stock title"},
                {"Name": "ability_view_03_GUID", "CultureInvariantString": "Stock description"},
                {"Name": "U_skill_lv_floor_04_GUID", "Value": 0 if i % 8 < 6 else 1},
            ]}
            for i in range(1, 49)
        ]}}],
    }


def test_sparse_role_ids_get_distinct_ranges_and_author_text():
    source = stock_table()
    before = deepcopy(source)
    bindings = {
        "example.a:character/second": {"ordinal": 9, "member": PREFIX + "53"},
        "example.b:character/first": {"ordinal": 6, "member": PREFIX + "31"},
    }
    traits = {
        key: [{"name": f"特性 {i}", "description": f"{key} 说明 {i}"} for i in range(8)]
        for key in bindings
    }
    result = compile_character_ability_table(source, bindings, traits)
    assert source == before
    assert rows(result)[:48] == rows(before)
    added = rows(result)[48:]
    assert [int(row["Name"]) for row in added] == [*range(49, 57), *range(73, 81)]
    for block, key in ((added[:8], "example.b:character/first"),
                       (added[8:], "example.a:character/second")):
        for i, row in enumerate(block):
            role, name, description, unlock_level = row["Value"]
            assert role["EnumValue"] == bindings[key]["member"]
            assert name["CultureInvariantString"] == traits[key][i]["name"]
            assert description["CultureInvariantString"] == traits[key][i]["description"]
            assert unlock_level == rows(before)[i]["Value"][-1]


@pytest.mark.parametrize("ordinal, member, count", [(5, "7", 8), (6, "0", 8), (6, "7", 7)])
def test_rejects_legacy_roles_or_incomplete_trait_panels(ordinal, member, count):
    key = "example:character/new"
    with pytest.raises(ValueError):
        compile_character_ability_table(
            stock_table(), {key: {"ordinal": ordinal, "member": PREFIX + member}},
            {key: [{"name": "Title", "description": "Description"}] * count},
        )


def test_standard_profile_preserves_the_correct_native_localization_and_rows():
    source=stock_table()
    for i,row in enumerate(rows(source),1):
        row['Value'][1].update(Namespace='native',Value=f'key-{i}',CultureInvariantString=f'Native {i}')
    before=deepcopy(source)
    result=compile_standard_character_ability_table(source,
        {'author:character/demo':{'ordinal':7,'member':PREFIX+'7'}},{7:1})
    assert source==before
    assert rows(result)[:48]==rows(source)
    for i,row in enumerate(rows(result)[48:]):
        assert row['Name']==str(57+i)
        assert row['Value'][0]['EnumValue']==PREFIX+'7'
        assert row['Value'][1:]==rows(source)[8+i]['Value'][1:]


@pytest.mark.parametrize('role',[True,5,255])
def test_standard_traits_reject_invalid_roles(role):
    with pytest.raises(ValueError):
        compile_standard_character_ability_table(stock_table(),
            {'author:character/demo':{'ordinal':role,'member':PREFIX+'7'}},{role:1})
