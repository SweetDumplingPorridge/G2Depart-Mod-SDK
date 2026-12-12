"""Contract tests for sdk.import_bounds.inspect_import_bounds."""

import math

import pytest

from sdk.import_bounds import inspect_import_bounds

HEIGHT = 3

def _raw(size=(1, 2, 3), **bounds_overrides):
    bounds = {"valid": True, "size": list(size), **bounds_overrides}
    return {"class": "SkeletalMesh", "mesh_bounds": bounds}

def test_reports_ratio_mismatch_for_expected_300():
    out = inspect_import_bounds(_raw(), 300)
    assert out["heightCm"] == pytest.approx(3)
    assert out["expectedHeightCm"] == pytest.approx(300)
    assert out["scaleRatio"] == pytest.approx(100)
    assert out["status"] == "MISMATCH"

def test_match_within_default_tolerance():
    out = inspect_import_bounds(_raw(), HEIGHT)
    assert out["scaleRatio"] == pytest.approx(1)
    assert out["status"] == "MATCH"

def test_match_inside_default_tolerance_band():
    assert inspect_import_bounds(_raw(), 3.3)["status"] == "MATCH"

def test_mismatch_outside_default_tolerance_band():
    assert inspect_import_bounds(_raw(), 3.6)["status"] == "MISMATCH"

def test_explicit_tolerance_widens_match_band():
    assert inspect_import_bounds(_raw(), 3.6, tolerance=0.25)["status"] == "MATCH"

@pytest.mark.parametrize("ratio", [0.5, 2.0, 100.0])
def test_scale_ratio_is_expected_over_height(ratio):
    out = inspect_import_bounds(_raw(), HEIGHT * ratio)
    assert out["scaleRatio"] == pytest.approx(ratio)

@pytest.mark.parametrize("expected", [0, -3, math.nan, math.inf, -math.inf, True])
def test_rejects_bad_expected_height(expected):
    with pytest.raises(ValueError):
        inspect_import_bounds(_raw(), expected)

@pytest.mark.parametrize("tolerance", [-0.01, 1.0, 1.5, math.nan, True])
def test_rejects_bad_tolerance(tolerance):
    with pytest.raises(ValueError):
        inspect_import_bounds(_raw(), HEIGHT, tolerance=tolerance)

@pytest.mark.parametrize("raw", [
    None, {}, {"class": "SkeletalMesh"},
    _raw(valid=False), _raw(size=(1, "x", 3)),
    _raw(size=(1, 2, math.nan)), _raw(size=(1, True, 3)),
])
def test_rejects_malformed_payload(raw):
    with pytest.raises(ValueError):
        inspect_import_bounds(raw, HEIGHT)

@pytest.mark.parametrize('height,code', [(3, 0), (300, 2)])
def test_check_import_inspector(tmp_path, capsys, height, code):
    import json
    from sdk.author_cli import main
    p = tmp_path / 'result.json'
    report = {'success': True, 'data': _raw()}
    p.write_text(json.dumps({'content': [{'type': 'text', 'text': json.dumps(report)}]}))
    assert main(['check-import', str(p), '--height-cm', str(height)]) == code
    assert json.loads(capsys.readouterr().out)['ok'] == (code == 0)
    report['success'] = False
    p.write_text(json.dumps(report))
    assert main(['check-import', str(p), '--height-cm', '3']) == 2
