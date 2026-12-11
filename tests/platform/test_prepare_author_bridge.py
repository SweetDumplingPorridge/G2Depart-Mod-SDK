import hashlib
import io
import json
import runpy
import tarfile
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "examples/runtime-author/Prepare-Puerts.py"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inputs(tmp_path, backend_bytes):
    plugins = tmp_path / "bridge/Plugins"
    plugins.mkdir(parents=True)
    source = tmp_path / "source/unreal/Puerts"
    build_file = source / "Source/JsEnv/JsEnv.Build.cs"
    build_file.parent.mkdir(parents=True)
    build_file.write_bytes(b"private bool UseNodejs = false;\n")
    (source / "Puerts.uplugin").write_bytes(b"{}")

    archive = tmp_path / "node.tgz"
    backend_path = "ThirdParty/nodejs_16/lib/Win64/libnode.dll"
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo("Puerts/" + backend_path.replace("/lib/", "/Lib/"))
        member.size = len(backend_bytes)
        tar.addfile(member, io.BytesIO(backend_bytes))
    (plugins / "Puerts.lock.json").write_text(json.dumps({
        "file_count": 3,
        "files": {
            "Puerts.uplugin": digest(b"{}"),
            "Source/JsEnv/JsEnv.Build.cs": digest(b"private bool UseNodejs = true;\r\n"),
            backend_path: digest(b"expected backend"),
        },
    }), encoding="utf-8")
    return plugins.parent, source.parents[1], archive, backend_path


def test_prepares_exact_pin_without_mutating_public_source(tmp_path):
    prepare = runpy.run_path(str(SCRIPT))["prepare_bundle"]
    bridge, source, archive, backend = inputs(tmp_path, b"expected backend")
    target = prepare(bridge, source, archive, digest(archive.read_bytes()))
    rel = "Source/JsEnv/JsEnv.Build.cs"
    assert (target / backend).read_bytes() == b"expected backend"
    assert (target / rel).read_bytes() == b"private bool UseNodejs = true;\r\n"
    assert (source / "unreal/Puerts" / rel).read_bytes() == b"private bool UseNodejs = false;\n"
    with pytest.raises(FileExistsError):
        prepare(bridge, source, archive, digest(archive.read_bytes()))


def test_rejects_unpinned_archive_and_mismatched_backend(tmp_path):
    prepare = runpy.run_path(str(SCRIPT))["prepare_bundle"]
    bridge, source, archive, _ = inputs(tmp_path, b"unexpected backend")
    with pytest.raises(ValueError, match="archive SHA-256"):
        prepare(bridge, source, archive, "0" * 64)
    with pytest.raises(ValueError, match="libnode.dll"):
        prepare(bridge, source, archive, digest(archive.read_bytes()))
    assert not (bridge / "Plugins/Puerts").exists()
