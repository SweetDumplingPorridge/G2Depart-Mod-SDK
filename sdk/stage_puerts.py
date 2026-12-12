"""Assemble the bridge's exact PuerTS tree from separately obtained dependencies."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

LOCK = 'a02980320a00fd6593c8d349584357a767ad48cf316682293a632cc43398b98e'


def pinned_bytes(source, relative, digest, data=None):
    if data is None:
        data = source.read_bytes()
    if relative == 'Source/JsEnv/JsEnv.Build.cs':
        data = data.replace(b'private bool UseNodejs = false;', b'private bool UseNodejs = true;')
    lf = data.replace(b'\r\n', b'\n')
    for candidate in (data, lf, lf.replace(b'\n', b'\r\n')):
        if sha256(candidate).hexdigest() == digest:
            return candidate
    raise ValueError(f'PuerTS pin mismatch for {source}')


def stage(bridge, puerts, node16, apply=False):
    plugins = bridge / 'Plugins'
    lock = (plugins / 'Puerts.lock.json').read_bytes().replace(b'\r\n', b'\n')
    if sha256(lock).hexdigest() != LOCK:
        raise ValueError('unexpected bridge dependency manifest')
    dest = plugins / 'Puerts'
    if plugins.is_symlink() or plugins.is_junction() or dest.exists() or dest.is_symlink() or dest.is_junction():
        raise ValueError(f'require an unused plugin destination at {dest}')
    files = json.loads(lock)['files']
    prefix = 'ThirdParty/nodejs_16/'
    bundle = {}
    if node16.is_file():
        from .puerts_archive import read_bundle
        bundle = read_bundle(node16, {k: v for k, v in files.items() if k.startswith(prefix)})
    for write in ([False, True] if apply else [False]):
        if write:
            dest.mkdir()
        for relative, digest in files.items():
            source = node16 / relative[len(prefix):] if relative.startswith(prefix) else puerts / relative
            data = pinned_bytes(source, relative, digest, bundle.get(relative))
            if write:
                target = dest / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as handle:
                    handle.write(data)
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('bridge-root', 'puerts', 'node16'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        count = stage(args.bridge_root, args.puerts, args.node16, args.apply)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print('Staged' if args.apply else 'Verified only', count, 'pinned files')


if __name__ == '__main__':
    main()
