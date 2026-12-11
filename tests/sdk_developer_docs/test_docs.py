"""Structural checks for the mod-developer documentation set."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "sdk-developers"

REQUIRED = (
    "README.md",
    "01-quickstart.md",
    "02-mod-manifest-and-loading.md",
    "03-weapons-and-attachments.md",
    "04-gui-and-stats.md",
    "05-build-test-and-publish.md",
    "06-api-reference.md",
    "07-troubleshooting.md",
    "08-migration-and-versioning.md",
    "09-sample-mod-walkthrough.md",
    "STATUS.md",
)

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
PYTHON_FENCE_RE = re.compile(r"```python\n(.*?)```", re.DOTALL)


class DocumentationStructureTests(unittest.TestCase):
    def test_required_files_exist(self) -> None:
        missing = [name for name in REQUIRED if not (DOCS / name).is_file()]
        self.assertEqual(missing, [], f"missing documentation files: {missing}")

    def test_relative_links_resolve(self) -> None:
        broken: list[str] = []
        for document in sorted(DOCS.glob("*.md")):
            text = document.read_text(encoding="utf-8")
            for match in LINK_RE.finditer(text):
                target = match.group(1).strip()
                if target.startswith("<") and target.endswith(">"):
                    target = target[1:-1]
                if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target = target.split("#", 1)[0]
                if not target:
                    continue
                resolved = (document.parent / unquote(target)).resolve()
                if not resolved.exists():
                    broken.append(f"{document.name}: {target}")
        self.assertEqual(broken, [], "broken relative links:\n" + "\n".join(broken))

    def test_python_fences_compile(self) -> None:
        compiled = 0
        for document in sorted(DOCS.glob("*.md")):
            text = document.read_text(encoding="utf-8")
            for index, match in enumerate(PYTHON_FENCE_RE.finditer(text)):
                source = match.group(1)
                try:
                    compile(source, f"{document.name}#python-{index}", "exec")
                except SyntaxError as error:
                    self.fail(f"{document.name} python block {index}: {error}")
                compiled += 1
        self.assertGreaterEqual(compiled, 10, "expected at least ten compilable python snippets")

    def test_no_runtime_loading_claim(self) -> None:
        forbidden = ("热加载已支持", "运行时注入已支持", "会动态加载 Mod 到游戏")
        offenders: list[str] = []
        for document in sorted(DOCS.glob("*.md")):
            text = document.read_text(encoding="utf-8")
            for phrase in forbidden:
                if phrase in text:
                    offenders.append(f"{document.name}: {phrase}")
        self.assertEqual(offenders, [], "documents must not claim unsupported runtime loading")


if __name__ == "__main__":
    unittest.main()