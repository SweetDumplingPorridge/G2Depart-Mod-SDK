"""Prepare or restore a project-local UE4.27 bridge for a concurrent cook."""
import argparse
import os
from pathlib import Path
import stat
import tempfile

from .native_setup import SetupError, load_project
from .cook_descriptor import cook_descriptor


def _regular(path):
    for part in (path, *path.parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'link or reparse point refused: {part}')
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f'expected a regular, unshared file: {path}')
    return path


def configure(project, bridge_root, mode, apply=False):
    if mode not in ('prepare', 'restore'):
        raise ValueError('expected prepare or restore')
    project = _regular(Path(project).absolute())
    load_project(project)
    relative = Path('Plugins/MCPBridge/MCPBridge.uplugin')
    source = _regular(Path(bridge_root).absolute() / relative)
    target = _regular(project.parent / relative)
    if target.samefile(source):
        raise ValueError('the bridge source must be separate from the installed plugin')
    original = source.read_bytes()
    guarded = cook_descriptor(original)
    before, after = (original, guarded) if mode == 'prepare' else (guarded, original)
    actual = target.read_bytes()
    if actual == after:
        return 'already ' + ('prepared' if mode == 'prepare' else 'restored')
    if actual != before:
        raise ValueError(f'unexpected local edits or different bridge checkout: {target}')
    if not apply:
        return f'preview {mode}: {target}'
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, prefix='cook-', suffix='.tmp') as stream:
        stream.write(after)
        stream.flush()
        os.fsync(stream.fileno())
    if _regular(target).read_bytes() != before or _regular(source).read_bytes() != original:
        raise ValueError(f'concurrent edit, stopped before replacing {target}, retained {stream.name}')
    os.replace(stream.name, target)
    if target.read_bytes() != after:
        raise ValueError(f'verification failed: {target}')
    return f'{mode} complete: {target}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'restore'])
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--bridge-root', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        print(configure(args.project, args.bridge_root, args.mode, args.apply))
    except (OSError, ValueError, SetupError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
