"""Keep R72 developer instrumentation out of release overlays."""

RELEASE = "release"
DEBUG = "debug"
PROBE_PAK_PREFIX = "g2_r72_probe"
PROBE_NAME_PREFIX = "g2probe"


def _validate_mode(mode):
    if mode not in (RELEASE, DEBUG):
        raise ValueError(f"Unknown SDK build mode: {mode!r}")


def validate_pak_name(mode, name):
    _validate_mode(mode)
    if mode == RELEASE and name.lower().startswith(PROBE_PAK_PREFIX):
        raise ValueError(f"Probe Pak requires debug mode: {name}")


def validate_baseline(mode, manifest, pak_names):
    _validate_mode(mode)
    baseline_mode = manifest.get("buildMode", RELEASE)
    _validate_mode(baseline_mode)
    if mode == RELEASE and baseline_mode == DEBUG:
        raise ValueError("A debug build cannot supply the baseline for a release build")
    for name in pak_names:
        validate_pak_name(mode, name)


def validate_stage(mode, stage, files):
    _validate_mode(mode)
    if mode == DEBUG:
        return
    markers = tuple(PROBE_NAME_PREFIX.encode(encoding) for encoding in ("ascii", "utf-16-le"))
    for asset in files:
        if asset.suffix.lower() == ".uasset":
            names = asset.read_bytes().lower()
            if any(marker in names for marker in markers):
                raise ValueError(f"Release asset contains a reserved probe name: {asset.relative_to(stage)}")
