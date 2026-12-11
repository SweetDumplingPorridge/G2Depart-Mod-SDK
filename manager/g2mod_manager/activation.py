"""Verify and transactionally mount a reviewed build in a staged isolated runtime."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from uuid import uuid4

from sdk.author_doctor import OFFICIAL_PATCH_REL, OFFICIAL_PATCH_SHA, PAK_SHA, TARGET_GAME_VERSION
from sdk.platform_sdk import SdkError

from .managed_receipt import verify_profile_content_lock
from .world_profile import PACKAGE_SCHEMA, build_world_profile, world_profile_snapshot
from .profile_cli import DEFAULT_GAME_VERSION, check_package_profile


ISOLATED_ROOT = Path(__file__).resolve().parents[2] / 'build/Verification/SDK-Engineering'
BASE_MEMBER = 'G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak'
BASE_SHA256 = PAK_SHA
ACTIVE_PAK = 'G2SDK_Managed_P.pak'
PATCHED_ACTIVE_PAK = 'G2SDK_Managed_1_P.pak'
SCHEMA = 'g2.managed-activation.v1'
JOURNAL_SCHEMA = 'g2.managed-activation-transaction.v1'
MAX_RECEIPT = 8 << 20
_SHA = re.compile(r'[0-9a-f]{64}')
_UUID = re.compile(r'[0-9a-f]{32}')


@dataclass(frozen=True)
class _IsolatedBaseline:
    base: Path
    game_version: str
    official_patch: Path | None = None

    @property
    def active(self):
        return self.base.with_name(PATCHED_ACTIVE_PAK if self.official_patch else ACTIVE_PAK)


def _reject(message, *, code='ACTIVATION_REFUSED', **details):
    raise SdkError(message, code=code, details=details)


def _path(value):
    path = Path(value)
    if '..' in path.parts or any(':' in part for part in path.parts[(1 if path.anchor else 0):]):
        _reject('path traversal or alternate streams are not allowed', path=str(path))
    return path.absolute()


def _plain(path):
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            _reject('linked or reparse path is not allowed', path=str(item))


def _file(path):
    _plain(path)
    if not path.is_file():
        _reject('expected an existing file', path=str(path))
    return path


def _sha(path):
    with _file(path).open('rb') as source:
        return sha256_file(source)


def sha256_file(source):
    digest = sha256()
    for part in iter(lambda: source.read(1 << 20), b''):
        digest.update(part)
    return digest.hexdigest()


def _read(path):
    with _file(path).open('rb') as source:
        data = source.read(MAX_RECEIPT + 1)
    if len(data) > MAX_RECEIPT:
        _reject('JSON receipt exceeds its size limit', path=str(path))
    result = json.loads(data, object_pairs_hook=_unique_keys)
    if not isinstance(result, dict):
        _reject('expected a JSON receipt object', path=str(path))
    return result


def _unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            _reject('duplicate JSON receipt key', key=key)
        result[key] = value
    return result


def _write_state(path, record):
    staging = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    with staging.open('x', encoding='utf-8') as sink:
        json.dump(record, sink, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        sink.flush()
        os.fsync(sink.fileno())
    staging.replace(path)


def _require_game_closed():
    if os.name != 'nt':
        _reject('managed game activation requires a Windows process check')
    process = subprocess.run([
        'powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        "if (Get-Process -Name G2_depart -ErrorAction SilentlyContinue) { exit 1 }",
    ], capture_output=True, timeout=15)
    if process.returncode:
        _reject('close the game before changing managed activation', code='GAME_ACTIVE_OR_UNCHECKED')


@contextmanager
def _locked(directory, *, create):
    _plain(directory)
    if create:
        directory.mkdir(exist_ok=True)
    lock = directory / 'activation.lock'
    _plain(lock)
    if not create and not lock.is_file():
        _reject('no managed activation is present')
    with lock.open('a+b' if create else 'r+b') as handle:
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SdkError('another profile transaction holds this isolation', code='ACTIVATION_BUSY') from exc
        yield


def _layout(isolated_root):
    root = _path(isolated_root)
    _plain(root)
    if not root.is_dir() or root == ISOLATED_ROOT or not root.is_relative_to(ISOLATED_ROOT):
        _reject('managed activation target must be a verification isolation', path=str(root))
    receipt = _read(root / 'staging-receipt.json')
    runtime, user = root / 'runtime', root / 'user'
    base = runtime / BASE_MEMBER
    _plain(user)
    if (receipt.get('runtime') != str(runtime) or receipt.get('user') != str(user)
            or not user.is_dir()
            or receipt.get('base') != {'path': str(base), 'sha256': BASE_SHA256}):
        _reject('isolation receipt does not identify this runtime, user directory, and stock Pak')
    official_patch = runtime / OFFICIAL_PATCH_REL
    game_version = receipt.get('gameVersion', DEFAULT_GAME_VERSION)
    if game_version == TARGET_GAME_VERSION:
        expected_patch = {'path': str(official_patch), 'sha256': OFFICIAL_PATCH_SHA}
        if receipt.get('officialPatch') != expected_patch or _sha(official_patch) != OFFICIAL_PATCH_SHA:
            _reject('isolated official 1.0.54 patch identity does not match the staging receipt')
        baseline = _IsolatedBaseline(base, game_version, official_patch)
    elif game_version != DEFAULT_GAME_VERSION:
        _reject('unsupported isolated baseline version')
    elif official_patch.exists() or official_patch.is_symlink():
        _reject('official 1.0.54 overlay detected; this managed build supports the unpatched 1.0.52 baseline')
    else:
        baseline = _IsolatedBaseline(base, game_version)
    if _sha(base) != BASE_SHA256:
        _reject('isolated stock Pak SHA-256 mismatch')
    return baseline, root / 'managed-activation'


def _profile(packages, receipt_path, baseline):
    receipt = _read(receipt_path)
    scope = str(receipt.get('scope', '')).casefold().replace('_', ' ').replace('-', ' ')
    if (receipt.get('schema') != SCHEMA or receipt.get('deployable') is not True
            or 'data only' in scope or receipt.get('l3', 'PASS') != 'PASS'):
        _reject('build receipt is not an eligible managed runtime build', code='BUILD_NOT_DEPLOYABLE')
    profile = receipt.get('profile')
    if not isinstance(profile, dict) or profile.get('gameVersion') != baseline.game_version:
        _reject('build profile does not target this isolated runtime version')
    if baseline.official_patch and receipt.get('officialPatchSha256') != OFFICIAL_PATCH_SHA:
        _reject('build receipt does not identify the official 1.0.54 patch')
    packages = [_file(_path(p)) for p in packages]
    if not packages:
        _reject('at least one verified Mod package is required')
    plan = check_package_profile(packages, game_version=profile['gameVersion'])
    expected = {'gameVersion': plan.game_version, 'fingerprint': plan.fingerprint,
                'selected': [entry.as_dict() for entry in plan.selected], 'resolvedOrder': list(plan.order)}
    if profile != expected:
        _reject('supplied packages do not match the built profile', code='BUILD_PROFILE_MISMATCH',
                expected=profile, actual=expected)
    pak = receipt.get('pak')
    if not isinstance(pak, dict) or not isinstance(pak.get('path'), str):
        _reject('build receipt has no Pak path')
    raw = Path(pak['path'])
    path = _path(raw if raw.is_absolute() else receipt_path.parent / raw)
    digest = pak.get('sha256')
    if (not path.is_relative_to(receipt_path.parent) or path.suffix.casefold() != '.pak'
            or not isinstance(digest, str) or not _SHA.fullmatch(digest)
            or digest in (BASE_SHA256, OFFICIAL_PATCH_SHA)):
        _reject('build Pak must be inside the receipt directory and have a valid digest')
    if _sha(path) != digest:
        _reject('build Pak SHA-256 mismatch', code='PAK_HASH_MISMATCH')
    record = {'sha256': digest, 'profile': expected}
    if 'contentLock' in receipt:
        try:
            record['contentLock'] = verify_profile_content_lock(receipt['contentLock'], plan, packages)
        except ValueError as exc:
            _reject(str(exc), code='BUILD_CONTENT_LOCK_MISMATCH')
    if 'saveProfile' in receipt:
        bound = receipt['saveProfile']
        order = plan.order if isinstance(bound, dict) and bound.get('schema') == PACKAGE_SCHEMA else None
        try:
            profile = build_world_profile(plan.game_version, expected['selected'], record.get('contentLock'), order=order)
        except ValueError as exc:
            _reject(str(exc), code='BUILD_PROFILE_MISMATCH')
        if bound != profile:
            _reject('save profile does not match the verified Mod selection', code='BUILD_PROFILE_MISMATCH')
        record['saveProfile'] = profile
    return path, record


def _state(directory):
    path = directory / 'active.json'
    _plain(path)
    if not path.exists():
        return None
    state = _read(path)
    if state.get('schema') != SCHEMA or 'active' not in state:
        _reject('invalid managed activation state')
    return _validate_record(state['active'])


def _validate_record(record):
    if record is None:
        return None
    if (not isinstance(record, dict) or not isinstance(record.get('sha256'), str)
            or not _SHA.fullmatch(record['sha256']) or not isinstance(record.get('profile'), dict)):
        _reject('invalid managed Pak transaction record')
    return record


def _verify_isolated_members(baseline):
    allowed = {baseline.base, baseline.active, baseline.official_patch}
    for root, directories, files in os.walk(baseline.base.parent):
        for name in (*directories, *files):
            path = Path(root) / name
            _plain(path)
            if path.suffix.casefold() == '.pak' and path not in allowed:
                _reject('unrelated Pak present in isolated runtime', code='UNRELATED_PAK', path=str(path))


def _verify_inventory(baseline, expected):
    _verify_isolated_members(baseline)
    active = baseline.active
    _plain(active)
    current = _sha(active) if active.exists() else None
    if current != (expected['sha256'] if expected else None):
        _reject('installed managed Pak disagrees with its activation record', code='ACTIVE_PAK_MISMATCH')


def _copy_checked(source, target, digest):
    with _file(source).open('rb') as src, target.open('xb') as out:
        shutil.copyfileobj(src, out, 1 << 20)
        out.flush()
        os.fsync(out.fileno())
    if _sha(target) != digest:
        _reject('Pak changed during verified copy', code='PAK_HASH_MISMATCH', path=str(source))


def _recover(directory, active, pending_path):
    intent = _read(pending_path)
    txn_id = intent.get('transaction')
    if intent.get('schema') != JOURNAL_SCHEMA or not isinstance(txn_id, str) or not _UUID.fullmatch(txn_id):
        _reject('invalid managed transaction journal')
    old, new = (_validate_record(intent[key]) for key in ('old', 'new'))
    old_sha, new_sha = (record['sha256'] if record else None for record in (old, new))
    txn = directory / 'transactions' / txn_id
    _plain(txn)
    current = _sha(active) if active.exists() else None
    if _state(directory) not in (old, new) or current not in (old_sha, new_sha):
        _reject('cannot recover an externally changed activation', code='ACTIVATION_RECOVERY_CONFLICT')
    if current != old_sha:
        if old is not None:
            restored = txn / f'restore-{uuid4().hex}.pak'
            _copy_checked(txn / 'previous.pak', restored, old_sha)
            restored.replace(active)
        elif current is not None:
            active.rename(txn / f'recovered-{uuid4().hex}.pak')
    _write_state(directory / 'active.json', {'schema': SCHEMA, 'active': old})
    pending_path.rename(txn / 'recovered.json')


def _transaction(baseline, directory, source, desired, *, confirm=None):
    active = baseline.active
    pending = directory / 'pending.json'
    _plain(pending)
    _require_game_closed()
    if pending.exists():
        _verify_isolated_members(baseline)
        _recover(directory, active, pending)
    previous = _state(directory)
    _verify_inventory(baseline, previous)
    if previous == desired:
        if confirm:
            confirm()
        return
    txn_id = uuid4().hex
    txn = directory / 'transactions' / txn_id
    _plain(txn)
    txn.mkdir(parents=True)
    if previous:
        _copy_checked(active, txn / 'previous.pak', previous['sha256'])
    if desired:
        _copy_checked(source, txn / 'next.pak', desired['sha256'])
    _require_game_closed()
    _verify_inventory(baseline, previous)
    if confirm:
        confirm()
    _write_state(pending, {'schema': JOURNAL_SCHEMA, 'transaction': txn_id, 'old': previous, 'new': desired})
    try:
        if desired:
            (txn / 'next.pak').replace(active)
        else:
            active.rename(txn / 'retired.pak')
        _verify_inventory(baseline, desired)
        _write_state(directory / 'active.json', {'schema': SCHEMA, 'active': desired})
        pending.rename(txn / 'committed.json')
    except (OSError, ValueError) as exc:
        try:
            _recover(directory, active, pending)
        except (OSError, ValueError) as recovery:
            raise SdkError(
                'activation failed and the recovery journal remains unresolved',
                code='ACTIVATION_RECOVERY_REQUIRED', details={'cause': str(exc), 'recovery': str(recovery)},
            ) from recovery
        raise


def activate_isolated(packages, receipt, isolated_root):
    """Recheck dependencies, then mount a single eligible Pak atomically."""
    packages = tuple(packages)
    receipt = _path(receipt)
    _require_game_closed()
    baseline, directory = _layout(isolated_root)
    source, desired = _profile(packages, receipt, baseline)

    def confirm():
        if _profile(packages, receipt, baseline) != (source, desired):
            _reject('build receipt or package selection changed during activation', code='BUILD_PROFILE_MISMATCH')

    with _locked(directory, create=True):
        _transaction(baseline, directory, source, desired, confirm=confirm)
    return {'status': 'ACTIVATED', 'pak': str(baseline.active), **desired}


def verify_isolated_activation(packages, receipt, isolated_root):
    """Read-only prelaunch check of package selection and mounted Pak."""
    with verified_isolated_launch(packages, receipt, isolated_root) as verification:
        return verification


@contextmanager
def verified_isolated_launch(packages, receipt, isolated_root):
    """Hold the activation lock until the caller has started the verified game."""
    packages, receipt = tuple(packages), _path(receipt)
    baseline, directory = _layout(isolated_root)
    source, desired = _profile(packages, receipt, baseline)
    with _locked(directory, create=False):
        pending = directory / 'pending.json'
        _plain(pending)
        if pending.exists():
            _reject('activation has an unresolved transaction journal', code='ACTIVATION_RECOVERY_REQUIRED')
        if _state(directory) != desired:
            _reject('managed activation does not match the supplied profile', code='ACTIVE_PROFILE_MISMATCH')
        _verify_inventory(baseline, desired)
        if _profile(packages, receipt, baseline) != (source, desired):
            _reject('build receipt or package selection changed during verification',
                    code='BUILD_PROFILE_MISMATCH')
        verification = {'status': 'VERIFIED', 'pak': str(baseline.active), **desired}
        if 'contentLock' in desired:
            verification['worldProfile'] = world_profile_snapshot(verification)
        yield verification


def rollback_isolated(isolated_root):
    """Unmount the managed profile while archiving its Pak."""
    _require_game_closed()
    baseline, directory = _layout(isolated_root)
    with _locked(directory, create=True):
        _transaction(baseline, directory, None, None)
    return {'status': 'ROLLED_BACK', 'runtime': str(baseline.base.parent.parent.parent.parent)}
