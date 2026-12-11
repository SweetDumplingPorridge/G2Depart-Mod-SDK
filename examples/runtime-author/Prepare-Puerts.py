"""Restore the pinned Win64 PuerTS bundle from public release inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile


NODE_ARCHIVE_SHA256 = "8a6ab72c7db8aa40b60c16b81c3e4ac32ed16bc78d1fd27f4f5310cfc6d01a61"
NODE_PREFIX = "ThirdParty/nodejs_16/"
BUILD_RULE = "Source/JsEnv/JsEnv.Build.cs"


def file_hash(path):
    checksum = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def pinned_paths(lock):
    files = lock["files"]
    if not isinstance(files, dict) or not files or len(files) != lock["file_count"]:
        raise ValueError("Invalid PuerTS file list")
    seen = set()
    for name, checksum in files.items():
        path = PurePosixPath(name)
        if (path.is_absolute() or path.as_posix() != name or ".." in path.parts
                or not path.parts or "\\" in name or ":" in name or name.casefold() in seen
                or not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise ValueError(f"Invalid pinned path or digest for {name}")
        seen.add(name.casefold())
    return files


def source_bytes(source, name, checksum):
    path = source / name
    if not path.resolve(strict=True).is_relative_to(source):
        raise ValueError(f"PuerTS source escapes its checkout: {name}")
    data = path.read_bytes()
    if name == BUILD_RULE:
        flag = b"private bool UseNodejs = false;"
        if data.count(flag) != 1:
            raise ValueError(f"PuerTS backend selector changed: {name}")
        data = data.replace(flag, b"private bool UseNodejs = true;")
    lf = data.replace(b"\r\n", b"\n")
    for candidate in (data, lf, lf.replace(b"\n", b"\r\n")):
        if sha256(candidate).hexdigest() == checksum:
            return candidate
    raise ValueError(f"PuerTS source does not match the lock: {name}")


def prepare_bundle(bridge, checkout, archive, archive_hash=NODE_ARCHIVE_SHA256):
    plugins = bridge.resolve(strict=True) / "Plugins"
    target = plugins / "Puerts"
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Bundle already exists: {target}")
    source = (checkout / "unreal/Puerts").resolve(strict=True)
    files = pinned_paths(json.loads((plugins / "Puerts.lock.json").read_bytes()))
    if file_hash(archive) != archive_hash:
        raise ValueError("PuerTS Node.js release archive SHA-256 does not match")

    work = Path(tempfile.mkdtemp(prefix=".Puerts-staging-", dir=plugins))
    remaining = {f"Puerts/{name}".casefold(): name for name in files if name.startswith(NODE_PREFIX)}
    selected = remaining.copy()
    for name, checksum in files.items():
        if not name.startswith(NODE_PREFIX):
            output = work / name
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(source_bytes(source, name, checksum))
    with tarfile.open(archive, "r|gz") as tar:
        for member in tar:
            archive_name = member.name.casefold()
            if archive_name not in selected:
                continue
            name = remaining.pop(archive_name, None)
            if name is None or not member.isfile():
                raise ValueError(f"Duplicate or non-regular PuerTS archive member: {member.name}")
            output = work / name
            output.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source_stream, output.open("xb") as dest:
                shutil.copyfileobj(source_stream, dest, length=1024 * 1024)
            if file_hash(output) != files[name]:
                raise ValueError(f"PuerTS Node.js asset does not match the lock: {name}")
    if remaining:
        raise ValueError("Missing pinned PuerTS files: " + ", ".join(sorted(remaining.values())))
    work.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge-root", type=Path, required=True)
    parser.add_argument("--puerts-source", type=Path, required=True)
    parser.add_argument("--node-archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        target = prepare_bundle(args.bridge_root, args.puerts_source, args.node_archive)
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Pinned PuerTS bundle ready: {target}")


if __name__ == "__main__":
    main()
