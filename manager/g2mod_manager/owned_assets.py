"""Index of the assets owned by each SDK author package. Stdlib only, no IO.

Every package owns exactly one folder below the first party SDK root::

    ../../../G2_depart/Content/G2SDK/<owner_asset_folder(owner)>/<asset>

Keys are mount relative pak paths; values are caller supplied lowercase hex sha256 digests.

UE 4.27.2 rejects a period in a long package path (NameTypes.h:132 defines
INVALID_LONGPACKAGE_CHARACTERS, used by DoesPackageNameContainInvalidCharacters
in PackageName.cpp:648), so a dotted mod id can never be a pak folder, which
is why owner_asset_folder base32 encodes the lowercase SDK normalized id,
unpadded and prefixed m_, into a legal [a-z2-7_] segment. The encoding is
injective, so owner ids never alias or nest and each package owns its own
folder. Member rules live on validate_owned_pak_members, stock collision
rules on combine_owned_pak_members.

Nothing here proves that a payload matches its digest or that a container
mounts at ../../../; only a repak check makes success an integrity claim.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from sdk.asset_namespace import asset_namespace

__all__ = ['OWNED_ASSET_ROOT', 'PAK_MOUNT_POINT', 'OwnedAssetError',
           'combine_owned_pak_members', 'owner_asset_folder',
           'validate_owned_pak_members']

PAK_MOUNT_POINT = '../../../'
OWNED_ASSET_ROOT = 'G2_depart/Content/G2SDK'
_HEADER_SUFFIXES = ('.uasset', '.umap')
_SIDECAR_SUFFIXES = ('.uexp', '.ubulk', '.uptnl')
_ASSET_SUFFIXES = _SIDECAR_SUFFIXES + _HEADER_SUFFIXES
_SEGMENT = re.compile(r'[A-Za-z0-9_]+')
_DIGEST = re.compile(r'[0-9a-f]{64}')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.IGNORECASE)


class OwnedAssetError(ValueError):
    """Raised when an owned asset index violates an ownership invariant."""


def owner_asset_folder(owner: str) -> str:
    """Return m_ plus unpadded lowercase base32 of the validated owner."""
    if not isinstance(owner, str):
        raise OwnedAssetError(f'owner id must be a string, got {type(owner).__name__}')
    try:
        return asset_namespace(owner)['directory']
    except ValueError as exc:
        raise OwnedAssetError(f'owner id {owner!r} must match the SDK normalized id range') from exc


def _asset_path(prefix: str, label: str, raw: object) -> tuple[str, str, str]:
    """Return (path, stem, suffix) of one member of the owned folder."""
    if not isinstance(raw, str) or not raw.startswith(prefix):
        raise OwnedAssetError(f'{label}: member {raw!r} is outside {prefix!r}')
    *folders, name = raw[len(prefix):].split('/')
    stem, _, ext = name.rpartition('.')
    suffix = '.' + ext
    if suffix not in _ASSET_SUFFIXES:
        raise OwnedAssetError(f'{label}: {raw!r} must end in {_ASSET_SUFFIXES}')
    if not _SEGMENT.fullmatch(stem) or not all(map(_SEGMENT.fullmatch, folders)):
        raise OwnedAssetError(f'{label}: {raw!r} needs [A-Za-z0-9_]+ folders and stem')
    if any(_DEVICE.fullmatch(part) or len(part) > 250 for part in (*folders, stem)):
        raise OwnedAssetError(f'{label}: reserved device name or oversized segment in {raw!r}')
    return raw, raw[: -len(suffix)], suffix


def _member_index(owner: object, members: object) -> dict[str, str]:
    """Validate the declared payload index of one owner, sorted by path."""
    label = f'owner {owner!r}'
    if not isinstance(members, Mapping):
        raise OwnedAssetError(f'{label}: members must map pak paths to sha256 digests')
    if not members:
        raise OwnedAssetError(f'{label}: declared payload index is empty')
    prefix = f'{OWNED_ASSET_ROOT}/{owner_asset_folder(owner)}/'
    index: dict[str, str] = {}
    claims: dict[tuple[str, str], str] = {}
    headers: set[str] = set()
    sidecars: list[tuple[str, str]] = []
    for raw, digest in members.items():
        path, stem, suffix = _asset_path(prefix, label, raw)
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise OwnedAssetError(f'{label}: digest of {path!r} must be 64 lowercase hex')
        parts = path.split('/')
        dirs = (('directory', '/'.join(parts[:i])) for i in range(1, len(parts)))
        for kind, value in (('path', path), ('stem', stem), *dirs):
            twin = claims.setdefault((kind, value.casefold()), value)
            if twin != value:
                raise OwnedAssetError(f'{label}: {kind} {twin!r} and {value!r} differ by case')
        if suffix in _HEADER_SUFFIXES:
            if stem in headers:
                raise OwnedAssetError(f'{label}: package {stem!r} has two headers')
            headers.add(stem)
        else:
            sidecars.append((stem, path))
        index[path] = digest
    for stem, path in sidecars:
        if stem not in headers:
            raise OwnedAssetError(f'{label}: sidecar {path!r} has no header of the same stem')
    return dict(sorted(index.items()))


def validate_owned_pak_members(
    owner: str,
    mount_point: str,
    members: Mapping[str, str],
) -> dict[str, str]:
    """Validate one author package index; the result is sorted by path.

    A member sits under the case exact prefix and uses [A-Za-z0-9_]+ folders
    and stem with a canonical lowercase asset suffix; a sidecar needs a header
    with the identical stem, one header per stem, no casefold path or stem
    twins. mount_point must be exactly ../../../ and is a caller assertion
    never verified here: digests are shape checked only, so without a repak
    check of bytes and mount point, success is not an integrity claim.
    """
    if mount_point != PAK_MOUNT_POINT:
        raise OwnedAssetError(f'mount point {mount_point!r} is not {PAK_MOUNT_POINT!r}')
    return _member_index(owner, members)


def combine_owned_pak_members(
    owners: Mapping[str, Mapping[str, str]],
    *,
    stock_members: Iterable[str] = (),
) -> dict[str, str]:
    """Revalidate and merge owner indexes into one deterministic index.

    Each index is validated again, so a stale mapping cannot bypass the
    rules. stock_members is a collision filter: a member that casefold equals
    or sits below a stock path, and a stock member inside an owned folder, are
    both rejected whatever the payload, because stock override paths come from
    the central compiler only. Stock entries may be any file type with spaces
    or non ASCII names and are never checked with author syntax. Owner folders
    are injective, so no two owners share a path; an empty owner set is a data
    only pack and returns {}.
    """
    if not isinstance(owners, Mapping):
        raise OwnedAssetError('owners must map owner ids to member indexes')
    if isinstance(stock_members, (str, bytes)):
        raise OwnedAssetError('stock_members must be an iterable of pak paths')
    stock: dict[str, str] = {}
    for member in stock_members:
        if not isinstance(member, str) or not member:
            raise OwnedAssetError(f'stock member {member!r} must be a path string')
        stock[member.casefold()] = member
    combined: dict[str, str] = {}
    for owner, members in owners.items():
        owned = f'{OWNED_ASSET_ROOT}/{owner_asset_folder(owner)}/'.casefold()
        clash = next((stock[k] for k in stock if k.startswith(owned) or k == owned[:-1]), None)
        if clash is not None:
            raise OwnedAssetError(f'owner {owner!r}: stock occupies {clash!r}')
        for path, digest in _member_index(owner, members).items():
            segments = path.split('/')
            ancestors = ('/'.join(segments[:i]) for i in range(1, len(segments) + 1))
            hit = next((stock[a.casefold()] for a in ancestors if a.casefold() in stock), None)
            if hit is not None:
                raise OwnedAssetError(f'owner {owner!r}: {path!r} overrides stock {hit!r}')
            combined[path] = digest
    return dict(sorted(combined.items()))
