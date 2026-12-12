"""Audit-fix tests for docs / claims / layering (H-11, H-17, M-6, M-7, M-20).

Covers the doc and claim fixes this worker made: the duplicate-test-def
gate, the schema pin from a fresh migration, the injectable-clock
inventory, the ARCHITECTURE §1/§2 regeneration check, the scaffold
validator, and the expose-backend advertisement. Run targeted only::

    /tmp/nm-venv/bin/python -m pytest tests/test_audit_fix_docs.py -q
"""

from __future__ import annotations

import ast
import collections
import importlib.util
import pathlib
import re
import tempfile
import unittest

from tests.registry_census import (
    MIGRATION_CENSUS,
    REAL_TABLE_CENSUS,
    SCHEMA_VERSION,
    TOTAL_TABLE_CENSUS,
)

REPO = pathlib.Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"


def _load_layering():
    spec = importlib.util.spec_from_file_location(
        "test_layering", TESTS / "test_layering.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestDuplicateTestDefs(unittest.TestCase):
    """H-17: collection-time AST gate on duplicate test_* names.

    Only TRUE per-scope shadowing fails the gate: the same ``test_*``
    name defined twice in the same class or the same module scope.
    The audit's 367 count is name-only per file and counts the same
    name in *different* classes — those are distinct nodeids and do
    run, so they are not duplicates here. Measured at HEAD: 0 true
    per-scope duplicates.
    """

    def test_no_duplicate_test_defs_per_scope(self):
        duplicates: list[str] = []
        for path in sorted(TESTS.glob("test_*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"),
                             filename=str(path))
            scopes = self._scoped_counts(tree)
            for scope, counts in scopes.items():
                for name, n in counts.items():
                    if n > 1:
                        duplicates.append(
                            f"{path.name}:{scope}:{name} x{n}")
        self.assertEqual(duplicates, [],
                         "duplicate test_* definitions (same scope): "
                         + "; ".join(duplicates))

    @staticmethod
    def _scoped_counts(tree: ast.AST) -> dict[str, collections.Counter]:
        scopes: dict[str, collections.Counter] = collections.defaultdict(
            collections.Counter)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                            and item.name.startswith("test_"):
                        scopes[f"class {node.name}"][item.name] += 1
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and node.name.startswith("test_"):
                scopes["module"][node.name] += 1
        return scopes


class TestSchemaPin(unittest.TestCase):
    """M-20: pin schema version + migration count + table count from a
    fresh migration — derived from the code, never hand-edited."""

    def test_fresh_migration_pins(self):
        from nomorals.storage.db import Database
        from nomorals.storage.migrations import MIGRATIONS, latest_version

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(pathlib.Path(tmp) / "fresh.db")
            try:
                summary = db.migrate()
                self.assertEqual(summary.version, SCHEMA_VERSION)
                self.assertEqual(latest_version(), SCHEMA_VERSION)
                self.assertEqual(len(MIGRATIONS), MIGRATION_CENSUS)
                self.assertEqual(len(summary.applied), MIGRATION_CENSUS)
                rows = db.query(
                    "SELECT name FROM sqlite_master WHERE type='table'")
                names = [r["name"] for r in rows]

                def is_shadow(n: str) -> bool:
                    return (n.startswith("sqlite_")
                            or n.startswith("schema_migrations")
                            or any(n.endswith(s) for s in (
                                "_fts", "_fts_config", "_fts_content",
                                "_fts_data", "_fts_docsize", "_fts_idx")))
                real = [n for n in names if not is_shadow(n)]
                self.assertEqual(len(real), REAL_TABLE_CENSUS)
                self.assertEqual(len(names), TOTAL_TABLE_CENSUS)
            finally:
                db.close()


class TestInjectableClockInventory(unittest.TestCase):
    """M-7: core/policy.py and core/process_isolation.py must use the
    injected clock — no direct time.time() / time.monotonic() calls."""

    def test_no_direct_time_calls_in_wired_files(self):
        for rel in ("nomorals/core/policy.py",
                    "nomorals/core/process_isolation.py"):
            src = (REPO / rel).read_text(encoding="utf-8")
            self.assertNotIn("time.time(", src, rel)
            self.assertNotIn("time.monotonic(", src, rel)
            self.assertIn("clock", src, rel)

    def test_clock_module_exists_and_is_used(self):
        clock = REPO / "nomorals/core/clock.py"
        self.assertTrue(clock.exists())
        src = clock.read_text(encoding="utf-8")
        self.assertIn("class FakeClock", src)
        self.assertIn("class SystemClock", src)


class TestArchitectureDerivedFromLayering(unittest.TestCase):
    """M-6: ARCHITECTURE §1/§2 is a rendering of tests/test_layering.py
    (LAYERS + MODULE_PINS), not a second source of truth."""

    def test_section1_diagram_matches_layers(self):
        layering = _load_layering()
        layers = layering.LAYERS
        arch = (REPO / "ARCHITECTURE.md").read_text(encoding="utf-8")
        start = arch.index("## 1. Layer model")
        end = arch.index("**Rule enforced by `tests/test_layering.py`:**")
        block = arch[start:end]
        # Only the fenced diagram itself (not the prose around it):
        # lines starting "│ L<n>" begin a layer; continuation lines
        # append tokens to the current layer.
        fence = block.index("```")
        block = block[fence: block.index("```", fence + 3)]
        pkgs = set(layers)
        found: dict[int, set[str]] = collections.defaultdict(set)
        current: int | None = None
        for line in block.splitlines():
            m = re.match(r"\s*│\s*L(\d)\b", line)
            if m:
                current = int(m.group(1))
            if current is None:
                continue
            for tok in re.findall(r"[a-z][a-z0-9_]*", line):
                if tok in pkgs:
                    found[current].add(tok)
        expected: dict[int, set[str]] = collections.defaultdict(set)
        for name, layer in layers.items():
            expected[layer].add(name)
        self.assertEqual(dict(found), dict(expected),
                         "ARCHITECTURE §1 diagram disagrees with LAYERS")

    def test_section1_counts_and_no_unmapped_paragraph(self):
        layering = _load_layering()
        arch = (REPO / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn(f"{len(layering.LAYERS)} packages", arch)
        self.assertIn(f"{len(layering.MODULE_PINS)} `MODULE_PINS`", arch)
        self.assertIn(f"{len(layering.KNOWN_VIOLATIONS)} grandfathered",
                      arch)
        self.assertNotIn("fall to `SHARED_LAYER`", arch)
        self.assertNotIn("Unmapped top-level packages", arch)

    def test_section3_is_corrected(self):
        arch = (REPO / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn("## 3. Kernel invariants (corrected", arch)
        self.assertIn("core/clock.py", arch)
        self.assertIn("SystemClock", arch)


class TestReadmeClaims(unittest.TestCase):
    """M-20: no blanket 'everything is implemented', no 'tested'
    claims in edited files; §12 legend verbatim."""

    # ARCHITECTURE.md §12 legend, verbatim (M-20).
    LEGEND = ("✅ implemented & tested · 🟡 implemented, partially "
              "verified · ⬜ designed, not yet written")

    def test_no_blanket_implemented_claim(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Everything in ARCHITECTURE.md is implemented",
                         readme)
        self.assertIn(self.LEGEND, readme)

    def test_no_tested_claims_in_edited_docs(self):
        for rel in ("README.md", "ARCHITECTURE.md", "ROADMAP.md",
                    "docs/SUITE_RUNTIME.md", "docs/DEPENDENCIES.md"):
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"✅ tested",
                                f"{rel} still claims '✅ tested'")

    def test_architecture_has_legend_verbatim(self):
        arch = (REPO / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn(self.LEGEND, arch)


class TestScaffoldValidation(unittest.TestCase):
    """M-20: a scaffold fails validation until every TODO field is filled."""

    def test_draft_scaffold_fails_validation(self):
        from nomorals.media.contentops.niches.scaffold import (
            scaffold,
            validate_scaffold,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = scaffold("auditfixdraft", dest_dir=tmp)
            problems = validate_scaffold(path)
            self.assertTrue(problems, "draft scaffold must fail validation")

    def test_todo_thesis_is_refused(self):
        from nomorals.media.contentops.niches.scaffold import scaffold
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                scaffold("auditfixtodo", dest_dir=tmp,
                         thesis="TODO: one-line content thesis")
            with self.assertRaises(ValueError):
                scaffold("auditfixempty", dest_dir=tmp, thesis="   ")

    def test_filled_scaffold_passes_validation(self):
        from nomorals.media.contentops.niches.scaffold import (
            scaffold,
            validate_scaffold,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = scaffold("auditfixfilled", dest_dir=tmp,
                            thesis="Cozy lo-fi beats for late-night coding")
            src = pathlib.Path(path).read_text(encoding="utf-8")
            src = re.sub(r"TODO[^\n]*", "filled", src)
            pathlib.Path(path).write_text(src, encoding="utf-8")
            self.assertEqual(validate_scaffold(path), [])


class TestExposeBackends(unittest.TestCase):
    """M-20: unimplemented backends are not advertised by default;
    they are visible only via the explicit opt-in, marked unavailable."""

    def test_email_backends_default_excludes_browser(self):
        from nomorals.integrations.expose import describe_email_backends
        names = [b["name"] for b in describe_email_backends()]
        self.assertEqual(names, ["gmail_api", "imap"])
        opt_in = describe_email_backends(include_unimplemented=True)
        by_name = {b["name"]: b for b in opt_in}
        self.assertIn("browser", by_name)
        self.assertFalse(by_name["browser"]["available"])

    def test_calendar_backends_default_excludes_unimplemented(self):
        from nomorals.integrations.expose import describe_calendar_backends
        names = [b["name"] for b in describe_calendar_backends()]
        self.assertEqual(names, ["google_api"])
        opt_in = describe_calendar_backends(include_unimplemented=True)
        by_name = {b["name"]: b for b in opt_in}
        self.assertIn("caldav", by_name)
        self.assertFalse(by_name["caldav"]["available"])
        self.assertIn("browser", by_name)
        self.assertFalse(by_name["browser"]["available"])


if __name__ == "__main__":
    unittest.main()
