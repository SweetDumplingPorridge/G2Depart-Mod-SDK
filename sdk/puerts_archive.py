"""Read pinned Puerts nodejs bundle entries straight from the release tarball."""

import hashlib
import tarfile

ARCHIVE_SHA256 = (
    "8a6ab72c7db8aa40b60c16b81c3e4ac32ed16bc78d1fd27f4f5310cfc6d01a61"
)
PREFIXES = ("Puerts/", "./Puerts/")


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_bundle(path, files):
    """Return raw bytes for each required bundle file, keyed by relative name.

    The files mapping holds the relative names recorded in Puerts.lock.json
    mapped to their SHA-256 digests; the caller normalises bytes and verifies
    each pin. Only regular entries named exactly Puerts/<name> or
    ./Puerts/<name> are accepted, unrelated platform payloads are ignored,
    and duplicate or missing required entries raise ValueError.
    """
    if _sha256_file(path) != ARCHIVE_SHA256:
        raise ValueError("puerts_nodejs.tgz archive SHA-256 mismatch")
    wanted = set(files)
    found = {}
    with tarfile.open(path, mode="r|gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            name = member.name
            for prefix in PREFIXES:
                if not name.startswith(prefix):
                    continue
                relative = name[len(prefix):]
                # The published tar uses Lib/Win64, the Windows lock uses lib/Win64.
                if relative.startswith("ThirdParty/nodejs_16/Lib/Win64/"):
                    relative = relative.replace("/Lib/", "/lib/", 1)
                if relative not in wanted:
                    break
                if relative in found:
                    raise ValueError("duplicate bundle entry: " + relative)
                extracted = archive.extractfile(member)
                if extracted is None:
                    break
                found[relative] = extracted.read()
                break
    missing = sorted(wanted - set(found))
    if missing:
        raise ValueError("missing required bundle files: " + ", ".join(missing))
    return found
