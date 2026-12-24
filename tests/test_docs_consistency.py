"""Docs-consistency guard for README.md's headline numbers.

Owner ruling (2026-12-12): stale numbers — even just text — are not
to be trusted. The previous version of this guard parsed claims
("~N tests", "N+ modules") the README no longer made, so it failed
on every run and guarded nothing, with a 15% tolerance that would
have blessed drift anyway. It now parses the exact claims the README
actually makes and re-derives each from the tree by the method the
README cites; ``tests/test_stale_numbers.py`` carries the full gate
(every doc, the pinned census, the pin sweep).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
PKG = ROOT / "nomorals"
TESTS_DIR = ROOT / "tests"

_SKIP_DIRS = {".git", "__pycache__", "build", "dist", ".venv", "data",
              "backups", "models", "artifacts"}


def _read_readme() -> str:
    assert README.is_file(), f"README.md missing at {README}"
    return README.read_text(encoding="utf-8")


def _measure_tests() -> int:
    """``grep -rhE '^\\s*(async )?def test_' tests | wc -l``."""
    total = 0
    for p in TESTS_DIR.rglob("*.py"):
        total += len(re.findall(
            r"^\s*(?:async )?def test_",
            p.read_text(encoding="utf-8", errors="replace"),
            flags=re.M))
    return total


def _measure_modules() -> list[Path]:
    """Module files under nomorals/ (docs-render verifier API)."""
    return [p for p in PKG.rglob("*.py") if p.is_file()
            and "__pycache__" not in p.parts]


def _measure_lines(modules) -> int:
    """Non-blank, non-comment lines — the census definition the
    README claim uses."""
    total = 0
    for p in modules:
        for line in p.read_text(encoding="utf-8",
                                errors="ignore").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                total += 1
    return total


def _measure_lines_and_files() -> tuple[int, int, int]:
    """(total lines, total files, nomorals files) — count_lines.py."""
    total_lines = total_files = nom_files = 0
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        total_files += 1
        if rel.parts[0] == "nomorals":
            nom_files += 1
        total_lines += sum(
            1 for line in p.read_text(
                encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.strip().startswith("#"))
    return total_lines, total_files, nom_files


def _parse_int(text: str, pattern: str, label: str) -> int:
    m = re.search(pattern, text)
    assert m is not None, f"README.md does not contain a parseable {label} claim"
    return int(m.group(1).replace(",", ""))


class TestDocsConsistency(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = _read_readme()
        cls.tests = _measure_tests()
        cls.lines, cls.files, cls.nom_files = _measure_lines_and_files()

    def test_claimed_test_count_matches_tree(self) -> None:
        claimed = _parse_int(
            self.readme, r"([\d,]+) test functions", "test count")
        self.assertEqual(claimed, self.tests)

    def test_claimed_line_count_matches_tree(self) -> None:
        claimed = _parse_int(
            self.readme, r"([\d,]+) non-blank", "line count")
        self.assertEqual(claimed, self.lines)
        claimed_files = _parse_int(
            self.readme, r"lines of Python across ([\d,]+) files",
            "file count")
        self.assertEqual(claimed_files, self.files)

    def test_claimed_module_count_matches_tree(self) -> None:
        claimed = _parse_int(
            self.readme, r"lines in `nomorals/` across ([\d,]+) files",
            "module count")
        self.assertEqual(claimed, self.nom_files)

    def test_no_stale_absolute_paths(self) -> None:
        for stale in ("/home/hatch",):
            self.assertNotIn(
                stale,
                self.readme,
                f"README.md contains stale absolute path {stale!r}",
            )


if __name__ == "__main__":
    unittest.main()
