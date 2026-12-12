"""
Validate ``puerts_asset_import`` skeletal-mesh bounds against an expected height.

Pure and side-effect free: no file I/O, no network access, no global state.
"""

import math

__all__ = ["inspect_import_bounds"]

_MESH_CLASS = "SkeletalMesh"


def _require_mapping(value, field):
    if not isinstance(value, dict):
        raise ValueError(
            "{} must be a mapping/object, got {}".format(field, type(value).__name__)
        )
    return value


def _require_number(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            "{} must be a real number, got {}".format(field, type(value).__name__)
        )
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("{} is not representable as a float".format(field)) from None
    if not math.isfinite(number):
        raise ValueError("{} must be finite, got {!r}".format(field, number))
    return number


def inspect_import_bounds(data, expected_height_cm, tolerance=0.15):
    """Check imported skeletal-mesh bounds against an expected height.

    ``heightCm`` is the Z extent of ``data['mesh_bounds']['size']``.
    ``scaleRatio`` is ``expected_height_cm / heightCm`` -- the factor that
    scales the imported mesh to the expected height.

    Returns a dict with ``status`` (``"MATCH"`` or ``"MISMATCH"``),
    ``heightCm``, ``expectedHeightCm`` and ``scaleRatio``.

    Raises ``ValueError`` for missing or malformed input, bool or non-finite
    numbers, non-positive sizes, and a tolerance outside ``[0, 1)``.
    """
    payload = _require_mapping(data, "data")

    if "class" not in payload:
        raise ValueError("data is missing required key 'class'")
    if payload["class"] != _MESH_CLASS:
        raise ValueError(
            "data['class'] must be {!r}, got {!r}".format(_MESH_CLASS, payload["class"])
        )

    if "mesh_bounds" not in payload:
        raise ValueError("data is missing required key 'mesh_bounds'")
    bounds = _require_mapping(payload["mesh_bounds"], "data['mesh_bounds']")

    if "valid" not in bounds:
        raise ValueError("data['mesh_bounds'] is missing required key 'valid'")
    if bounds["valid"] is not True:
        raise ValueError("data['mesh_bounds']['valid'] must be true")

    if "size" not in bounds:
        raise ValueError("data['mesh_bounds'] is missing required key 'size'")
    raw_size = bounds["size"]
    if not isinstance(raw_size, (list, tuple)) or isinstance(raw_size, (str, bytes)):
        raise ValueError("data['mesh_bounds']['size'] must be a sequence of 3 numbers")
    if len(raw_size) != 3:
        raise ValueError("data['mesh_bounds']['size'] must contain exactly 3 items")

    size = tuple(
        _require_number(value, "data['mesh_bounds']['size'][{}]".format(index))
        for index, value in enumerate(raw_size)
    )
    for index, extent in enumerate(size):
        if extent <= 0.0:
            raise ValueError(
                "data['mesh_bounds']['size'][{}] must be > 0, got {!r}".format(index, extent)
            )

    expected = _require_number(expected_height_cm, "expected_height_cm")
    if expected <= 0.0:
        raise ValueError("expected_height_cm must be > 0, got {!r}".format(expected))

    slack = _require_number(tolerance, "tolerance")
    if slack < 0.0 or slack >= 1.0:
        raise ValueError(
            "tolerance must satisfy 0 <= tolerance < 1, got {!r}".format(slack)
        )

    height_cm = size[2]
    scale_ratio = expected / height_cm
    if not math.isfinite(scale_ratio) or scale_ratio <= 0:
        raise ValueError("scale ratio is outside the representable range")
    matched = abs(height_cm - expected) <= slack * expected

    return {
        "status": "MATCH" if matched else "MISMATCH",
        "heightCm": height_cm,
        "expectedHeightCm": expected,
        "scaleRatio": scale_ratio,
    }
