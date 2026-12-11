"""Read the pinned official Pak overlay using the engine's Pak implementation."""
from pathlib import Path, PurePosixPath
import re
import subprocess

from .author_doctor import OFFICIAL_PATCH_SHA, digest
from .daily_quest_build import _plain


MOUNT = '../../../G2_depart/'
ENTRY = re.compile(r'"([^"]+)" offset: (-?\d+), size: (\d+) bytes, sha1: ([0-9a-fA-F]{40}),')


def parse_entries(listing):
    if [line.split('Mount point ', 1)[1].strip() for line in listing.splitlines()
        if 'Mount point ' in line] != [MOUNT]:
        raise ValueError('unexpected official patch mount point')
    entries = {}
    for name, offset, size, fingerprint in ENTRY.findall(listing):
        path = PurePosixPath(name)
        if (path.is_absolute() or path.as_posix() != name or '..' in path.parts
                or any(c in name for c in '\\:*?') or name in entries):
            raise ValueError(f'invalid official patch member: {name}')
        deleted = int(offset) < 0
        if deleted and (int(size) != 0 or fingerprint != '0' * 40):
            raise ValueError(f'invalid official patch delete record: {name}')
        entries[name] = deleted
    if not entries:
        raise ValueError('official patch inventory is empty')
    return {f'G2_depart/{name}': deleted for name, deleted in entries.items()}


class OfficialStockOverlay:
    def __init__(self, patch, unrealpak):
        self.patch = Path(patch).absolute()
        self.unrealpak = Path(unrealpak).absolute()
        for path in (self.patch, self.unrealpak):
            _plain(path)
            if not path.is_file():
                raise ValueError(f'official patch input is missing: {path}')
        self.sha256 = digest(self.patch)
        if self.sha256 != OFFICIAL_PATCH_SHA:
            raise ValueError('official 1.0.54 patch SHA-256 fingerprint does not match')
        self.tool_sha256 = digest(self.unrealpak)
        self.entries = parse_entries(self._run('-List'))
        if len(self.entries) != 860 or sum(self.entries.values()) != 2:
            raise ValueError('official 1.0.54 patch inventory is incomplete')

    def _run(self, *args):
        result = subprocess.run([str(self.unrealpak), str(self.patch), *map(str, args), '-UTF8Output'],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
        return result.stdout.decode('utf-8-sig')

    def covers(self, member):
        sidecar = PurePosixPath(member).with_suffix('.uexp').as_posix()
        return member in self.entries or sidecar in self.entries

    def extract(self, member, root):
        if member not in self.entries:
            return False
        if self.entries[member]:
            raise ValueError(f'official patch deletes required member: {member}')
        relative = member.removeprefix('G2_depart/')
        source_root = root / 'G2_depart'
        destination = source_root / relative
        _plain(destination)
        if destination.exists():
            raise ValueError(f'official patch extraction output already exists: {destination}')
        self._run('-Extract', source_root, f'-Filter={relative}')
        _plain(destination)
        if not destination.is_file():
            raise ValueError(f'UnrealPak did not extract official member: {member}')
        return True
