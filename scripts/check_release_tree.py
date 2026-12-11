"""Check the tracked repository tree for local artifacts and credential patterns."""
from pathlib import Path, PurePosixPath
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
AUTHOR_ASSETS = {
    'examples/runtime-author/Content/G2SDK/m_mnwgkylofzrgk5db/BP_G2SDK_FireProbe.uasset',
    'examples/runtime-author/Content/G2SDK/m_mnwgkylofzrgk5db/BP_G2SDK_WorldStateProbe.uasset',
}
BLOCKED_DIRS = {'binaries', 'saved', 'intermediate', 'deriveddatacache', 'downloads', 'trash',
                '.codebuddy', '.commandcode', '.workbuddy', 'logs', 'research', 'tools'}
BLOCKED_SUFFIXES = {'.exe', '.dll', '.pak', '.ucas', '.utoc', '.sav', '.zip', '.tgz', '.7z', '.log',
                    '.uexp', '.ubulk', '.umap', '.g2mod', '.pdb'}
CREDENTIAL = re.compile(
    rb'gh[pousr]_[a-zA-Z0-9]{25,}|github_pat_[a-zA-Z0-9_]{30,}|AKIA[A-Z0-9]{16}|'
    rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----|'
    rb'(?:https?://)[^/\s:@]{2,}:[^/\s@]{8,}@'
)


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def main():
    entries = git('ls-tree', '-rz', 'HEAD').rstrip(b'\0').split(b'\0')
    failures = []
    for entry in entries:
        spec, raw_name = entry.split(b'\t', 1)
        mode, kind, object_id = spec.decode('ascii').split()
        name = raw_name.decode('utf-8')
        path = PurePosixPath(name)
        parts = {part.casefold() for part in path.parts}
        if (mode not in {'100644', '100755'} or kind != 'blob' or parts & BLOCKED_DIRS
                or path.parts[0].lower() in {'build', 'dist'} or path.parts[0].lower().startswith('g2depart_v')
                or path.suffix.lower() in BLOCKED_SUFFIXES or path.name == '.mcp.json'
                or path.name.startswith('.env') and path.name != '.env.example'):
            failures.append((name, 'local artifact or unsupported Git entry'))
            continue
        data = git('cat-file', 'blob', object_id)
        if CREDENTIAL.search(data):
            failures.append((name, 'credential pattern'))
        elif len(data) > 2_000_000:
            failures.append((name, 'file exceeds source size limit'))
        elif name not in AUTHOR_ASSETS:
            try:
                if b'\0' in data:
                    raise ValueError('binary')
                data.decode('utf-8-sig')
            except (ValueError, UnicodeError):
                failures.append((name, 'unexpected binary'))
    if failures:
        for name, reason in failures:
            print(f'{name}: {reason}')
        return 1
    print(f'Checked {len(entries)} tracked source entries.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
