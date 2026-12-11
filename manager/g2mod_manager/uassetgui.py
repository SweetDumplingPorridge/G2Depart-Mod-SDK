"""Argument-array-only wrapper around the pinned UAssetGUI.exe (no GUI)."""

from __future__ import annotations

import subprocess
from pathlib import Path


class UAssetGuiError(RuntimeError):
    pass


class UAssetGui:
    def __init__(self, exe: Path):
        self.exe = Path(exe)
        if not self.exe.is_file():
            raise UAssetGuiError(f"UAssetGUI not found: {self.exe}")

    def _run(self, *args: str) -> None:
        command = [str(self.exe), *args]
        completed = subprocess.run(command, check=False, capture_output=True, timeout=90)
        if completed.returncode != 0:
            raise UAssetGuiError(
                f"UAssetGUI failed ({completed.returncode}): {command}\n"
                f"stdout={completed.stdout.decode('utf-8', 'replace')}\n"
                f"stderr={completed.stderr.decode('utf-8', 'replace')}"
            )

    def to_json(self, uasset: Path, out_json: Path) -> None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        self._run("tojson", str(uasset), str(out_json), "VER_UE4_27")
        if not out_json.is_file():
            raise UAssetGuiError(f"UAssetGUI produced no JSON for {uasset}")

    def from_json(self, in_json: Path, uasset: Path) -> None:
        self._run("fromjson", str(in_json), str(uasset))
