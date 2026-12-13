import json

import pytest

from sdk.author_cli import main
from sdk.loop_check import check_loop


@pytest.mark.parametrize("samples,limit,expected", [
    ([[1, 0, 0], [0, 1, 0]], "90", "MATCH"),
    ([[1, 0, 0], [0, 1, 0]], "89", "MISMATCH"),
    ([[1, 0, 0], [0, 0, 0]], "10", "invalid_loop"),
    (None, "10", "invalid_loop"),
])
def test_loop_command(samples, limit, expected, tmp_path, capsys):
    path = tmp_path / "directions.json"
    path.write_text(json.dumps({"samples": samples}), encoding="utf-8")
    code = main(["check-loop", str(path), "--max-gap-degrees", limit])
    report = json.loads(capsys.readouterr().out)
    assert code == (0 if expected == "MATCH" else 2)
    assert report["ok"] is (code == 0)
    assert report["runtime"] == "NOT_RUN"
    assert report["command"] == "check-loop"
    if expected == "invalid_loop":
        assert report["error"]["code"] == expected
    else:
        assert report["status"] == expected
        assert report["gapDegrees"] == pytest.approx(90)


def test_extreme_magnitude_preserves_direction():
    result = check_loop([[1.7e308, 1.7e308, 0], [-5e-324, 5e-324, 0]])
    assert result["gapDegrees"] == pytest.approx(90)

def test_closed_square_loop_matches_with_zero_gap():
    samples = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0],
               [0.0, -1.0, 0.0], [1.0, 0.0, 0.0]]
    result = check_loop(samples, max_gap_degrees=10.0)
    assert result['status'] == 'MATCH'
    assert result['gapDegrees'] == pytest.approx(0.0)
    assert result['maxStepDegrees'] == pytest.approx(90.0)
    assert result['maxExcursionDegrees'] == pytest.approx(180.0)



def test_exact_antipodal_pair_mismatches_below_180():
    result = check_loop([[2.0, 0.0, 0.0], [-7.0, 0.0, 0.0]],
                        max_gap_degrees=179.999)
    assert result['gapDegrees'] == pytest.approx(180.0)
    assert result['status'] == 'MISMATCH'



@pytest.mark.parametrize('samples', [[], [[1.0, 0.0, 0.0]]],
                         ids=['empty', 'single'])
def test_fewer_than_two_samples_rejected(samples):
    with pytest.raises(ValueError):
        check_loop(samples)


@pytest.mark.parametrize(
    'bad_sample',
    [[True, 0.0, 0.0], [0.0, False, 0.0], [0.0, 0.0, True],
     [True, False, True]],
    ids=['x_true', 'y_false', 'z_true', 'all_bool'],
)
def test_boolean_coordinates_rejected(bad_sample):
    with pytest.raises(ValueError):
        check_loop([[1.0, 0.0, 0.0], bad_sample])
    with pytest.raises(ValueError):
        check_loop([bad_sample, [0.0, 1.0, 0.0]])
