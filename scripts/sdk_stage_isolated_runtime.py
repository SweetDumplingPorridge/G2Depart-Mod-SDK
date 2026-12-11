#!/usr/bin/env python3
'''SDK-L4-RUNTIME-STAGING: stage an isolated runtime from a reviewed read-only manifest.
Uses a reviewed inventory of original runtime files and writes to a fresh destination.
Never launches, never touches Saved/User data, never mutates official files.'''
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import stat
import uuid
from pathlib import Path

TASK = 'SDK-L4-RUNTIME-STAGING'
ROOT = Path('D:/G2Depart_ModVersion/build/Verification/SDK-Engineering')
STOCK = ROOT.parents[2] / 'G2Depart_v1.0.52'
ARCH = Path(__file__).resolve().parents[1] / 'agent_orchestration'
PREFIXES = ('Engine/Binaries/', 'Engine/Content/SlateDebug/', 'G2_depart/Binaries/', 'G2_depart/Build/', 'G2_depart/Plugins/', 'G2_depart/Content/Movies/')
BASE = 'G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak'
EXE = 'G2_depart/Binaries/Win64/G2_depart.exe'
BASE_SHA = 'fb307bb742a560766141675392f29eb8a497395f233921f74dc43f7efec217fd'
REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


def materialize(src: Path, target: Path, expected_sha256: str) -> str:
    """Place an immutable stock file at target, sharing it where possible.

    Uses the shared asset store so staging never duplicates a multi-GiB stock pak.
    Falls back to a verified copy if the store is unavailable or refuses the link.
    """
    try:
        import sys
        if str(ARCH) not in sys.path:
            sys.path.insert(0, str(ARCH))
        import asset_store
        return asset_store.share_file(src, target, expected_sha256)['method']
    except Exception as exc:
        if target.exists():
            target.unlink()
        if sha(src) != expected_sha256:
            raise RuntimeError(f'stock file hash mismatch before copy: {src}') from exc
        shutil.copy2(src, target)
        return 'copy'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def link_free(path: Path) -> bool:
    return all(
        not (getattr(part.lstat(), 'st_file_attributes', 0) & REPARSE)
        and not part.is_symlink()
        for part in (path, *path.parents)
    )


def under(child: Path, parent: Path) -> bool:
    c, p = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
    return c == p or c.startswith(p.rstrip(os.sep + '/') + os.sep)


def stage_runtime(source_root: Path, destination: Path, candidate_pak: Path,
                  expected_sha256: str) -> dict:
    source = Path(os.path.abspath(source_root))
    manifest = source / 'runtime-inputs.json'
    if manifest.is_symlink() or not manifest.is_file() or not link_free(manifest):
        raise RuntimeError(f'unsafe or missing manifest: {manifest}')
    dest = Path(os.path.abspath(destination))
    if (dest.exists() or dest.is_symlink() or not under(dest, ROOT) or dest == ROOT
            or not dest.parent.is_dir() or not link_free(dest.parent)
            or under(dest, source) or under(source, dest)):
        raise RuntimeError(f'destination must be absent, preregistered and disjoint: {dest}')
    try:
        manifest_bytes = manifest.read_bytes()
        entries = json.loads(manifest_bytes.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'unreadable manifest: {exc}') from exc
    if not isinstance(entries, list) or not entries:
        raise RuntimeError('manifest must be a non-empty JSON list')

    plan, seen = [], set()
    for item in entries:
        if not isinstance(item, dict) or not {'runtime', 'source', 'bytes'} <= item.keys():
            raise RuntimeError(f'malformed manifest entry: {item!r}')
        raw = Path(str(item['runtime']))
        if (
            '..' in raw.parts
            or any(':' in part for part in raw.parts if part != raw.anchor)
            or (raw.anchor and not raw.is_absolute())
        ):
            raise RuntimeError(f'unsafe manifest runtime path: {raw}')
        if raw.is_absolute():
            absolute = Path(os.path.abspath(raw))
            if not under(absolute, source):
                raise RuntimeError(f'runtime path escapes source root: {raw}')
            rel = os.path.relpath(absolute, source).replace(os.sep, '/')
        else:
            rel = raw.as_posix()
        parts = {p.casefold() for p in rel.split('/')}
        reviewed = rel == BASE or (
            rel.startswith(PREFIXES)
            and not rel.casefold().endswith('.pdb')
            and not parts & {'saved', 'user'}
        )
        if not reviewed:
            continue
        src = Path(str(item['source']))
        if not (src == STOCK / rel and src.is_file() and link_free(src)
                and type(item['bytes']) is int and src.stat().st_size == item['bytes']
                and rel.casefold() not in seen):
            raise RuntimeError(f'unreviewed or unsafe runtime entry: {rel} <- {src}')
        seen.add(rel.casefold())
        plan.append((rel, src))
    if BASE.casefold() not in seen or EXE.casefold() not in seen:
        raise RuntimeError('manifest must include the stock base pak and G2_depart.exe')
    base_src = dict(plan)[BASE]
    base_sha = sha(base_src)
    if base_sha != BASE_SHA:
        raise RuntimeError(f'stock base pak SHA256 mismatch: {base_sha}')

    candidate = Path(os.path.abspath(candidate_pak))
    expected = str(expected_sha256).strip().lower()
    if (len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected)
            or not candidate.is_file() or candidate.is_symlink() or not link_free(candidate)):
        raise RuntimeError(f'invalid candidate pak or expected_sha256: {candidate}')
    if sha(candidate) != expected:
        raise RuntimeError('candidate SHA256 mismatch before staging')

    runtime_dir, user_dir = dest / 'runtime', dest / 'user'
    dest.mkdir()
    runtime_dir.mkdir()
    user_dir.mkdir()
    files = []
    for rel, src in plan:
        target = runtime_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        want = base_sha if rel == BASE else sha(src)
        # Share the immutable stock asset instead of duplicating it. A hardlink keeps
        # the isolated tree byte-identical while costing no extra disk; a copy is used
        # only when the volumes differ. Either way the staged hash is re-verified.
        method = materialize(src, target, want)
        got = sha(target)
        if got != want:
            raise RuntimeError(f'staged file hash mismatch: {rel}')
        files.append({'runtime': rel, 'source': str(src), 'bytes': target.stat().st_size,
                      'sha256': got, 'method': method})

    staged = runtime_dir / 'G2_depart/Content/Paks' / f'G2SDK_{uuid.uuid4().hex[:12]}_P.pak'
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(candidate, staged)
    after = sha(staged)
    if after != expected or sha(candidate) != expected:
        raise RuntimeError('candidate SHA256 mismatch after staging')

    log, receipt_path = dest / 'staging.log', dest / 'staging-receipt.json'
    log.write_text(os.linesep.join((TASK, f'manifest={manifest}', f'base={base_sha}', f'candidate={after}', f'files={len(files)}')) + os.linesep, encoding='utf-8')
    receipt = {
        'taskId': TASK, 'ok': True, 'sourceRoot': str(source), 'destination': str(dest),
        'runtime': str(runtime_dir), 'user': str(user_dir), 'executable': str(runtime_dir / EXE), 'log': str(log),
        'base': {'path': str(runtime_dir / BASE), 'sha256': base_sha, 'expectedSha256': BASE_SHA},
        'candidate': {'input': str(candidate), 'staged': str(staged), 'expectedSha256': expected, 'sha256Before': expected, 'sha256After': after},
        'sourceManifest': {'path': str(manifest), 'sha256': hashlib.sha256(manifest_bytes).hexdigest(), 'entries': len(plan)},
        'files': files, 'process': {'launch': False, 'owner': 'Work', 'seed': 'separate-isolated'},
        'control': {'install': {'G2_RUNTIME': str(runtime_dir), 'G2_USER': str(user_dir)},
                    'verify': str(receipt_path),
                    'rollback': {'target': str(dest), 'automatic': False}},
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + os.linesep, encoding='utf-8')
    return receipt

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    args = parser.parse_args()
    receipt = stage_runtime(args.source_root, args.destination, args.candidate, args.sha256)
    print(json.dumps(receipt, indent=2))
