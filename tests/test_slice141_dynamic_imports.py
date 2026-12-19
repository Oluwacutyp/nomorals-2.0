"""Slice 141: the 6 dynamic imports behind ``test_dynamic_imports_are_frozen``.

Four were removed for real (static imports now) and two were
allow-listed with per-item proof in docs/CAPS_SWEEP_SLICE141.md.
Both tests FAIL on pristine base (the 4 removed pairs are still in
the scan; the 2 allow-listed pairs are not yet in the frozen set)
and PASS after the fix — they pin this slice's outcome so the
ratchet cannot silently re-admit a removed import.

The scan takes ~25 s (one full-tree AST pass); it runs once in
``setUpClass`` and is shared by both tests.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = str(REPO_ROOT / "tests")
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import test_layering  # noqa: E402

#: The 4 dynamic imports slice 141 removed (static imports now).
REMOVED_DYNAMIC_IMPORTS: frozenset[tuple[str, str]] = frozenset({
    ("nomorals/characters/store.py", "nomorals.core.paths"),
    ("nomorals/finance/standalone.py", "..connectors.{...}"),
    ("nomorals/media/synth_backend.py", "nomorals.core.paths"),
    ("nomorals/tools/ta.py", "nomorals.connectors.registry"),
})

#: The 2 dynamic imports slice 141 allow-listed, with per-item proof
#: in docs/CAPS_SWEEP_SLICE141.md (identity: L1 cannot statically
#: import the L4 scheduler, and no job factory exists; visuals: the
#: dynamic import IS the per-module importability probe).
ALLOWLISTED_DYNAMIC_IMPORTS: frozenset[tuple[str, str]] = frozenset({
    ("nomorals/identity/service.py",
     "nomorals.scheduler.unified_scheduler"),
    ("nomorals/visuals/standalone.py", ".{...}"),
})


class TestSlice141DynamicImports(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seen = test_layering.scan_dynamic_imports()

    def test_removed_dynamic_imports_are_gone(self) -> None:
        """The 4 removed imports no longer occur anywhere."""
        remaining = REMOVED_DYNAMIC_IMPORTS & self.seen
        self.assertEqual(remaining, set(),
                         "dynamic imports slice 141 removed are back:\n  "
                         + "\n  ".join(f"{f}: import_module({t!r})"
                                       for f, t in sorted(remaining)))

    def test_allowlisted_dynamic_imports_occur_and_are_frozen(self) -> None:
        """The 2 allow-listed imports still occur — and are frozen."""
        missing = ALLOWLISTED_DYNAMIC_IMPORTS - self.seen
        self.assertEqual(missing, set(),
                         "allow-listed dynamic imports no longer occur — "
                         "remove them from KNOWN_DYNAMIC_IMPORTS:\n  "
                         + "\n  ".join(f"{f}: import_module({t!r})"
                                       for f, t in sorted(missing)))
        unfrozen = ALLOWLISTED_DYNAMIC_IMPORTS \
            - test_layering.KNOWN_DYNAMIC_IMPORTS
        self.assertEqual(unfrozen, set(),
                         "allow-listed dynamic imports not frozen in "
                         "KNOWN_DYNAMIC_IMPORTS:\n  "
                         + "\n  ".join(f"{f}: import_module({t!r})"
                                       for f, t in sorted(unfrozen)))


if __name__ == "__main__":
    unittest.main()
