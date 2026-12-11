"""Bind a verified isolated runtime build to its exact Mod profile."""
from pathlib import Path

from sdk.author_doctor import OFFICIAL_PATCH_SHA, PAK_SHA, TARGET_GAME_VERSION
from sdk.content_lock import allocate

from .content_packages import load_package_descriptors
from .merge import sha256_file
from .profile_cli import check_package_profile
from .world_profile import SLOT_LIMITS, PACKAGE_SCHEMA, build_world_profile


def verify_profile_content_lock(value, plan, packages):
    """Check that the frozen mappings belong to the resolved package set."""
    if not isinstance(value, dict):
        raise ValueError('profile content lock must be an object')
    try:
        descriptors, _ = load_package_descriptors(packages)
        digests = {item.mod_id: item.artifact_sha256 for item in descriptors}
        if digests != {item.mod_id: item.artifact_sha256 for item in plan.selected}:
            raise ValueError('package artifacts changed during content lock verification')
        ids = [record.registration_id for item in descriptors for record in item.registrations]
        expected = allocate(ids, SLOT_LIMITS, previous=value)
    except ValueError as exc:
        raise ValueError(f'invalid profile content lock: {exc}') from exc
    if value != expected:
        raise ValueError('profile content lock does not match registrations in the resolved packages')
    return expected


def managed_build_receipt(build, packages):
    """Return a managed receipt for a known runtime-capable SDK build."""
    schema = build.get('schema')
    scope = str(build.get('scope', '')).casefold().replace('_', ' ').replace('-', ' ')
    runtime_schemas = ('g2.equipment-runtime-build.v1', 'g2.mixed-runtime-build.v1')
    if (schema not in ('g2.talent-tree-build.v1', *runtime_schemas)
            or build.get('l2CookedReadback') != 'PASS' or build.get('l3') != 'PASS'
            or build.get('deployable') is False or 'data only' in scope
            or (schema in runtime_schemas and build.get('deployable') is not True)):
        raise ValueError('managed activation requires a verified runtime build')
    location = Path(build['pak']['path'])
    if not location.is_absolute() or not location.is_file() or location.is_symlink():
        raise ValueError('verified build Pak is missing or unsafe')
    digest = sha256_file(location)
    if digest != build['pak']['sha256']:
        raise ValueError('verified build Pak SHA-256 does not match')
    resolution = build['registry']['resolution']
    packages = tuple(packages)
    plan = check_package_profile(packages, game_version=resolution['gameVersion'])
    selected = [item.as_dict() for item in plan.selected]
    keys = ('id', 'version', 'artifactSha256')

    def identity(rows):
        return sorted(tuple(item[key] for key in keys) for item in rows)

    if identity(selected) != identity(resolution['selected']) or list(plan.order) != resolution['resolvedOrder']:
        raise ValueError('selected Mod IDs, versions, hashes or order differ from the build profile')
    receipt = {
        'schema': 'g2.managed-activation.v1', 'deployable': True, 'l3': build['l3'],
        'scope': build.get('scope', 'ISOLATED_SDK_BUILD'),
        'pak': {'path': location.name, 'sha256': digest},
        'profile': {'gameVersion': plan.game_version, 'fingerprint': plan.fingerprint,
                    'selected': selected, 'resolvedOrder': list(plan.order)},
    }
    if plan.game_version == TARGET_GAME_VERSION:
        toolchain = build.get('toolchain') or {}
        if (schema != 'g2.mixed-runtime-build.v1' or toolchain.get('stockPak') != PAK_SHA
                or toolchain.get('officialPatchPak') != OFFICIAL_PATCH_SHA):
            raise ValueError('managed 1.0.54 build must identify both original Pak inputs')
        receipt['officialPatchSha256'] = OFFICIAL_PATCH_SHA
    if schema == 'g2.mixed-runtime-build.v1' and 'contentLock' in build['registry']:
        receipt['contentLock'] = verify_profile_content_lock(build['registry']['contentLock'], plan, packages)
    if 'saveProfile' in build.get('bindings', {}):
        bound = build['bindings']['saveProfile']
        order = plan.order if isinstance(bound, dict) and bound.get('schema') == PACKAGE_SCHEMA else None
        profile = build_world_profile(plan.game_version, selected, receipt.get('contentLock'), order=order)
        if schema != 'g2.mixed-runtime-build.v1' or bound != profile:
            raise ValueError('world profile does not match the resolved mixed build')
        receipt['saveProfile'] = profile
    return receipt
