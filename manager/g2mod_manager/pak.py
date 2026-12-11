"""Thin, argument-array-only wrapper around the pinned repak.exe."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class PakError(RuntimeError):
    pass


@dataclass(frozen=True)
class PakInfo:
    mount_point: str
    version: str
    compression: str
    encrypted: bool
    entries: int


class Repak:
    def __init__(self, exe: Path):
        self.exe = Path(exe)
        if not self.exe.is_file():
            raise PakError(f"repak not found: {self.exe}")

    def _run(self, *args: str, capture: bool = True) -> bytes:
        command = [str(self.exe), *args]
        completed = subprocess.run(
            command,
            check=False,
            capture_output=capture,
        )
        if completed.returncode != 0:
            stderr = completed.stderr.decode("utf-8", "replace") if capture else ""
            raise PakError(f"repak failed ({completed.returncode}): {command} {stderr}".strip())
        return completed.stdout if capture else b""

    def info(self, pak: Path) -> PakInfo:
        text = self._run("info", str(pak)).decode("utf-8", "replace")
        mount = re.search(r"^mount point:\s*(.+)$", text, re.M)
        version = re.search(r"^version:\s*(.+)$", text, re.M)
        compression = re.search(r"^compression:\s*(.+)$", text, re.M)
        encrypted = re.search(r"^encrypted index:\s*(.+)$", text, re.M)
        entries = re.search(r"^(\d+) file entries$", text, re.M)
        if not (mount and version and compression and encrypted and entries):
            raise PakError(f"Unrecognised repak info output for {pak}:\n{text}")
        return PakInfo(
            mount_point=mount.group(1).strip(),
            version=version.group(1).strip(),
            compression=compression.group(1).strip(),
            encrypted=encrypted.group(1).strip().lower() == "true",
            entries=int(entries.group(1)),
        )

    def list(self, pak: Path) -> list[str]:
        text = self._run("list", str(pak)).decode("utf-8", "replace")
        return [line.strip() for line in text.splitlines() if line.strip()]

    def hash_list(self, pak: Path) -> dict[str, str]:
        text = self._run("hash-list", str(pak)).decode("utf-8", "replace")
        result: dict[str, str] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            digest, _, path = line.partition(" ")
            if len(digest) != 64 or not path:
                raise PakError(f"Unrecognised hash-list line: {line!r}")
            result[path.lstrip()] = digest.lower()
        return result

    def get(self, pak: Path, entry: str) -> bytes:
        return self._run("get", str(pak), entry)

    def pack(
        self,
        source_dir: Path,
        output: Path,
        *,
        version: str = "V11",
        compression: str = "Zlib",
        mount_point: str = "../../../",
    ) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            output.unlink()
        self._run(
            "pack",
            str(source_dir),
            str(output),
            "--version",
            version,
            "--compression",
            compression,
            "--mount-point",
            mount_point,
            capture=True,
        )
