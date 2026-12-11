"""Reverify author Cooked payloads before adding them to a mixed build."""
from __future__ import annotations

import hashlib
import zipfile

from manager.g2mod_manager.container import ContainerLimits
from manager.g2mod_manager.owned_assets import (
    PAK_MOUNT_POINT, combine_owned_pak_members, validate_owned_pak_members,
)

DECLARATION_PAYLOAD = 'payload/declarations.json'
OWNED_PAYLOAD = 'payload/owned.pak'


def prepare_owned_assets(repak, packages, stock, destination, *, official_members=()):
    """Return path to (verified Pak, digest, owner) mappings for the central emitter."""
    limits = ContainerLimits()
    inputs, owners = {}, {}
    for path, inspection in packages:
        if inspection.payloads == (DECLARATION_PAYLOAD,):
            continue
        owner = inspection.descriptor.mod_id
        if inspection.payloads != (OWNED_PAYLOAD,) or set(inspection.digests) != {OWNED_PAYLOAD}:
            raise ValueError(f'{owner}: mixed build requires SDK declarations or a packaged owned Pak')
        if owner in owners:
            raise ValueError(f'{owner}: duplicate owned Pak')
        destination.mkdir(exist_ok=True)
        pak = destination / f'{owner}.pak'
        checksum = hashlib.sha256()
        written = 0
        with zipfile.ZipFile(path) as archive, archive.open(OWNED_PAYLOAD) as source, pak.open('xb') as output:
            if not 0 < archive.getinfo(OWNED_PAYLOAD).file_size <= limits.max_member_bytes:
                raise ValueError(f'{owner}: owned Pak is outside the package size limit')
            while block := source.read(1 << 20):
                written += len(block)
                if written > limits.max_member_bytes:
                    raise ValueError(f'{owner}: owned Pak exceeded the package size limit')
                checksum.update(block)
                output.write(block)
        if checksum.hexdigest() != inspection.digests[OWNED_PAYLOAD]:
            raise ValueError(f'{owner}: owned Pak digest changed since container verification')
        info = repak.info(pak)
        if (info.version, info.mount_point, info.encrypted) != ('V11', PAK_MOUNT_POINT, False):
            raise ValueError(f'{owner}: owned Pak needs the V11 unencrypted SDK mount')
        names = repak.list(pak)
        if not (0 < info.entries == len(names) == len(set(names)) <= limits.max_members):
            raise ValueError(f'{owner}: owned Pak has an invalid or excessive member inventory')
        validate_owned_pak_members(owner, info.mount_point, dict.fromkeys(names, '0' * 64))
        hashes = repak.hash_list(pak)
        if set(hashes) != set(names):
            raise ValueError(f'{owner}: owned Pak hash list differs from its inventory')
        inputs[owner] = pak
        owners[owner] = hashes

    if owners:
        combine_owned_pak_members(owners, stock_members=set(repak.list(stock)).union(official_members))
    return {member: (inputs[owner], digest, owner)
            for owner, hashes in sorted(owners.items()) for member, digest in sorted(hashes.items())}
