import json

import pytest

from sdk.author_cli import main
from sdk.material_check import check_materials


def record(*refs):
    return {"target": {"path": "/Game/Body.Body"}, "property": "Materials",
            "value": [{"materialSlotName": name, "materialInterface": ref}
                      for name, ref in refs]}


def test_slots_report_empty_and_default():
    result = check_materials(record(
        ("Skin", None), ("skin", "None"), ("Lining", ""),
        ("Trim", "Material'/Engine/EngineMaterials/DefaultMaterial.DefaultMaterial'"),
        ("Cloth", "/Game/M_Cloth.M_Cloth")))
    assert result == {"status": "MISMATCH", "slots": 5, "unbound": [0, 1, 2, 3],
                      "duplicateNames": ["Skin"]}


@pytest.mark.parametrize("bad", [None, {}, record(), record(("A", False)),
                                  record(("A", "SkeletalMesh'/Game/S.S'"))])
def test_invalid_slots(bad):
    with pytest.raises(ValueError):
        check_materials(bad)


@pytest.mark.parametrize("success", [True, False])
def test_material_command(tmp_path, capsys, success):
    data = record(("Skin", "MaterialInstanceConstant'/Game/M.M'"))
    text = json.dumps({"success": success, "data": data})
    path = tmp_path / "read.json"
    path.write_text(json.dumps({"content": [{"type": "text", "text": text}]}))
    code = main(["check-materials", str(path)])
    report = json.loads(capsys.readouterr().out)
    assert code == (0 if success else 2)
    assert report["ok"] is success
    assert report["runtime"] == "NOT_RUN"
