"""Check default enrollment independently of stock assets and UE tools."""

import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from sdk_cooked_character_enrollment import extend_default_enrollment

PREFIX = "01_character_type_Enum::NewEnumerator"


def stock(name):
    return {
        "NameMap": [name],
        "Exports": [{
            "ObjectName": name,
            "Data": [{
                "$type": "ArrayPropertyData",
                "Name": "character_select_array",
                "Value": [
                    {"$type": "BytePropertyData", "Name": str(i), "ByteType": "FName",
                     "EnumValue": PREFIX + str(n), "EnumType": None}
                    for i, n in enumerate((0, 1, 2, 5))
                ],
            }],
        }],
    }


def entries(asset):
    return asset["Exports"][0]["Data"][0]["Value"]


def test_sparse_ordinals_do_not_become_array_positions_or_enum_suffixes():
    inputs = (stock("Default__Player_char_main_C"), stock("Default__GG_save_S_C"))
    before = deepcopy(inputs)
    outputs = extend_default_enrollment(*inputs, {254: PREFIX + "310", 8: PREFIX + "42"})
    assert before == inputs
    for original, updated in zip(inputs, outputs):
        assert entries(updated)[:4] == entries(original)
        assert [(e["Name"], e["EnumValue"]) for e in entries(updated)[4:]] == [
            ("4", PREFIX + "42"), ("5", PREFIX + "310"),
        ]
        assert updated["NameMap"] == original["NameMap"] + ["4", PREFIX + "42", "5", PREFIX + "310"]


@pytest.mark.parametrize("bindings", [
    {6: "OtherEnum::NewEnumerator8"}, {255: PREFIX + "12"},
    {6: PREFIX + "5"}, {8: PREFIX + "42", 9: PREFIX + "42"},
])
def test_reject_non_new_or_ambiguous_binding(bindings):
    with pytest.raises(ValueError):
        extend_default_enrollment(
            stock("Default__Player_char_main_C"), stock("Default__GG_save_S_C"), bindings,
        )
