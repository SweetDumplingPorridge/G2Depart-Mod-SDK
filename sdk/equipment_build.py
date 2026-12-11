"""Public v1.0.52 equipment declaration compiler for verified Cooked data."""
import json
from pathlib import Path

from manager.g2mod_manager.content_packages import load_package_descriptors
from sdk.content_registry import compile_registry
from sdk.platform_sdk import DependencyResolutionError
from sdk.daily_quest_build import _fingerprint, _plain, _tools, cooked, PAK_SHA, REPAK_SHA, UASSET_SHA


LIMITS = {'character': 16, 'weapon': 16, 'attachment': 16, 'talent': 16, 'daily-quest': 16}
KINDS = {'weapon', 'attachment'}


def _preflight(paths, previous):
    descriptors, inspections = load_package_descriptors(paths)
    if not inspections or any(item.payloads != ('payload/declarations.json',) for item in inspections):
        raise ValueError('equipment build requires SDK declaration packages')
    registry = compile_registry(descriptors, LIMITS, previous=previous)
    owners = {row.descriptor.mod_id for row in inspections}
    if set(registry['resolution']['resolvedOrder']) != owners:
        raise ValueError('equipment package selection is incomplete; check required dependencies')
    contents = registry['contents']
    kinds = {item['kind'] for item in contents.values()}
    if kinds - KINDS:
        raise ValueError('equipment build accepts only weapon and attachment declarations')
    if 'weapon' not in kinds:
        raise ValueError('equipment build requires at least one weapon')
    validate_attachment_dependencies(contents, descriptors)
    return descriptors, inspections, registry


def validate_attachment_dependencies(contents, descriptors):
    """Require each cross-Mod attachment to declare its weapon owner as required."""
    weapons = {cid for cid, item in contents.items() if item['kind'] == 'weapon'}
    declarations = {item.mod_id: item for item in descriptors}
    for cid, item in contents.items():
        if item['kind'] == 'attachment':
            parent = item['detail'].get('weaponId')
            if not isinstance(parent, str) or parent not in weapons:
                raise ValueError(f'{cid} requires a registered parent weapon')
            owner = item['provenance']['modId']
            dependency = contents[parent]['provenance']['modId']
            if owner != dependency and not any(
                edge.mod_id == dependency and edge.kind == 'required'
                for edge in declarations[owner].dependencies
            ):
                raise DependencyResolutionError(
                    'cross-Mod attachments require an explicit required dependency',
                    details={'problems': [{'code': 'REQUIRED_EQUIPMENT_DEPENDENCY',
                                           'modId': owner, 'dependencyId': dependency,
                                           'attachment': cid, 'weapon': parent}],
                             'affected': [owner]},
                )


def build_equipment_candidate(packages, *, stock_pak, repak_path, uassetgui_path,
                              output, previous_lock=None):
    """Build checked stock-derived equipment assets without activation."""
    # Import the legacy adapter lazily; daily builds do not use equipment tooling.
    from scripts.sdk_build_stock_equipment_candidate import build_candidate

    dest = Path(output)
    _plain(dest)
    if not dest.is_absolute() or '..' in dest.parts or dest.exists() or not dest.parent.is_dir():
        raise ValueError('output needs a fresh absolute path under an existing directory')
    paths = [Path(path).absolute() for path in packages]
    for path in paths:
        _plain(path)
    previous = None
    if previous_lock is not None:
        lock = Path(previous_lock).absolute()
        _plain(lock)
        if not lock.is_file() or lock.stat().st_size > 1 << 20:
            raise ValueError('previous lock must be a bounded JSON file')
        previous = json.loads(lock.read_bytes())
    inputs = _preflight(paths, previous)
    stock = _fingerprint(stock_pak, PAK_SHA, 'stock Pak')
    repak = _fingerprint(repak_path, REPAK_SHA, 'repak')
    gui = _fingerprint(uassetgui_path, UASSET_SHA, 'UAssetGUI')
    dest.mkdir()
    with _tools(repak, gui):
        try:
            report = build_candidate(stock, dest, LIMITS, verified_inputs=inputs, previous=previous)
        except SystemExit as exc:
            raise ValueError(str(exc)) from exc
    lock = dest / 'content-lock.json'
    cooked.dump_json_compact(report['compiler']['registry']['contentLock'], lock)
    return {
        'status': 'COOKED', 'deployable': False, 'game': 'PENDING', 'scope': report['scope'],
        'pak': str(dest / 'candidate/cooked_batch.pak'), 'sha256': report['candidate_build']['pak']['sha256'],
        'receipt': report['layout']['receipt'], 'contentLock': str(lock),
        'pendingRuntimeRoutes': report['compiler']['pendingRuntimeRoutes'],
    }
