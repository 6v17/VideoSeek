"""Live code may only quote i18n keys that exist in both languages."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from src.app.i18n import TEXTS

_ROOT = Path(__file__).resolve().parents[1]
_SKIP_PARTS = {".git", ".zcode", ".kimi_ui_shots", "__pycache__", "node_modules"}
_SCAN_ROOTS = ("src", "ui", "tests", "scripts")


def _quoted_strings(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found


def _referenced_keys() -> dict[str, list[str]]:
    known = set(TEXTS["zh"]) | set(TEXTS["en"])
    referenced: dict[str, list[str]] = {}
    paths = [_ROOT / "main.py"]
    for name in _SCAN_ROOTS:
        folder = _ROOT / name
        if folder.exists():
            paths.extend(folder.rglob("*.py"))
    for path in paths:
        if any(part in _SKIP_PARTS for part in path.parts) or path.name == "i18n.py":
            continue
        for value in _quoted_strings(path):
            if value in known:
                referenced.setdefault(value, []).append(str(path.relative_to(_ROOT)))
    return referenced


class I18nReferencedKeyTests(unittest.TestCase):
    def test_zh_and_en_key_sets_match(self):
        self.assertEqual(set(TEXTS["zh"]), set(TEXTS["en"]))

    def test_live_quoted_keys_exist_in_both_languages(self):
        referenced = _referenced_keys()
        missing_zh = sorted(key for key in referenced if key not in TEXTS["zh"])
        missing_en = sorted(key for key in referenced if key not in TEXTS["en"])
        self.assertEqual(missing_zh, [], missing_zh)
        self.assertEqual(missing_en, [], missing_en)
