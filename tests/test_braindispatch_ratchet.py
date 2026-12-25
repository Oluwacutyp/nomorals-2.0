"""Braindispatch ratchet: declared vs derived needs-brain provenance.

Measured 2026-12-25 on 8ae333f: 83 needs-brain tools, 0 declared
True, 5 declared False, 1175 undeclared — and derivation overwrote
spec.needs_brain, so after first read a derived flag was
indistinguishable from an author declaration. These tests pin the
provenance seam that makes the split measurable and ratchetable:
declared stays declared, derived is labelled with its evidence,
cached counts as derived, undeclared is honest unknown, and the
disk cache never re-labels a declaration as a derivation.
"""

from __future__ import annotations

import ast
import json
import tempfile
import unittest
from pathlib import Path

from nomorals.tools import registry as registry_module
from nomorals.tools.registry import (
    ToolRegistry,
    _derivation_fingerprint,
    _derivation_manifest,
    _save_needs_brain_cache,
)


def _registry() -> ToolRegistry:
    return ToolRegistry(needs_brain_cache=False)


class NeedsBrainProvenanceTests(unittest.TestCase):
    def test_declared_true_stays_declared(self) -> None:
        reg = _registry()

        @reg.register("probe_declared_true", needs_brain=True,
                      capability="none", kind="query",
                      annotations={"read_only": True})
        def probe() -> dict:
            return {}

        self.assertTrue(reg.derived_needs_brain("probe_declared_true"))
        source, _evidence = reg.needs_brain_provenance(
            "probe_declared_true")
        self.assertEqual(source, "declared")
        self.assertEqual(reg.needs_brain_split()["declared_true"], 1)

    def test_declared_false_stays_declared(self) -> None:
        reg = _registry()

        @reg.register("probe_declared_false", needs_brain=False,
                      capability="none", kind="query",
                      annotations={"read_only": True})
        def probe() -> dict:
            return {}

        self.assertFalse(reg.derived_needs_brain("probe_declared_false"))
        self.assertEqual(
            reg.needs_brain_provenance("probe_declared_false")[0],
            "declared")
        self.assertEqual(reg.needs_brain_split()["declared_false"], 1)

    def test_derived_flag_is_labelled_derived_with_evidence(self) -> None:
        reg = _registry()

        @reg.register("probe_derived", capability="none", kind="query",
                      annotations={"read_only": True})
        def probe(ctx=None) -> dict:
            return {"reply": ctx.brain.chat("hi")} if ctx else {}

        # Undeclared before first read: honest unknown, not False.
        self.assertEqual(reg.needs_brain_provenance("probe_derived")[0],
                         "undeclared")
        self.assertEqual(reg.needs_brain_split()["undeclared"], 1)
        self.assertTrue(reg.derived_needs_brain("probe_derived"))
        source, evidence = reg.needs_brain_provenance("probe_derived")
        self.assertEqual(source, "derived")
        self.assertIn("brain.chat", evidence)
        split = reg.needs_brain_split()
        self.assertEqual(split["derived_true"], 1)
        self.assertEqual(split["declared_true"], 0)
        self.assertEqual(split["undeclared"], 0)

    def test_standalone_derives_false_and_counts_derived(self) -> None:
        reg = _registry()

        @reg.register("probe_plain", capability="none", kind="query",
                      annotations={"read_only": True})
        def probe() -> dict:
            return {"ok": True}

        self.assertFalse(reg.derived_needs_brain("probe_plain"))
        self.assertEqual(reg.needs_brain_provenance("probe_plain")[0],
                         "derived")
        self.assertEqual(reg.needs_brain_split()["derived_false"], 1)

    def test_cached_flag_labelled_cached_declared_absent(self) -> None:
        # Temp cache holding only the derived verdict for the
        # undeclared probe: the declared tool is absent from the
        # cache file and must still read as declared, never cached.
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "needs_brain_v1.json"
            reg = ToolRegistry(needs_brain_cache=cache_path)

            @reg.register("probe_cached", capability="none",
                          kind="query",
                          annotations={"read_only": True})
            def probe_cached(ctx=None) -> dict:
                return {"reply": ctx.brain.chat("hi")} if ctx else {}

            @reg.register("probe_declared_cached_absent",
                          needs_brain=True, capability="none",
                          kind="query",
                          annotations={"read_only": True})
            def probe_declared() -> dict:
                return {}

            root = Path(registry_module.__file__).resolve(
            ).parent.parent
            manifest = _derivation_manifest(root, None)
            flags = {"probe_cached": {
                "flag": True,
                "module": probe_cached.__module__,
                "qualname": probe_cached.__qualname__,
            }}
            _save_needs_brain_cache(
                cache_path, _derivation_fingerprint(manifest),
                flags, manifest)

            result = reg.derive_all_needs_brain()
            self.assertTrue(result["probe_cached"])
            self.assertTrue(result["probe_declared_cached_absent"])
            source, evidence = reg.needs_brain_provenance(
                "probe_cached")
            self.assertEqual(source, "cached")
            self.assertIn("cache", evidence)
            self.assertEqual(
                reg.needs_brain_provenance(
                    "probe_declared_cached_absent")[0],
                "declared")
            split = reg.needs_brain_split()
            self.assertEqual(split["derived_true"], 1)
            self.assertEqual(split["declared_true"], 1)
            self.assertEqual(split["undeclared"], 0)
            stored = json.loads(
                cache_path.read_text(encoding="utf-8"))
            self.assertEqual(sorted(stored["flags"]), ["probe_cached"])

    def test_unknown_tool_is_undeclared(self) -> None:
        reg = _registry()
        self.assertEqual(reg.needs_brain_provenance("nope")[0],
                         "undeclared")


class BooksDeclarationTrancheTests(unittest.TestCase):
    """Tranche 2: 9 derived-True books tools declare needs_brain.

    AST-level (no books import): each named registration in
    nomorals/books/tools.py must carry needs_brain=True exactly
    once, and the census pins must account for the move.
    """

    BOOKS_DECLARED_TRUE = {
        "bible_build", "bible_build_text", "novel_demo",
        "novel_rewrite_proof", "story_continue", "story_follow",
        "write_describe", "write_expand", "write_rewrite",
    }

    def test_books_tools_declare_needs_brain_true(self) -> None:
        path = (Path(registry_module.__file__).resolve().parent.parent
                / "books" / "tools.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        declared = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not ast.unparse(node.func).endswith(".register"):
                continue
            if not (node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                continue
            flags = [kw.value for kw in node.keywords
                     if kw.arg == "needs_brain"]
            if flags:
                declared[node.args[0].value] = flags
        self.assertEqual(set(declared), self.BOOKS_DECLARED_TRUE)
        for name, flags in declared.items():
            self.assertEqual(len(flags), 1, name)
            self.assertIsInstance(flags[0], ast.Constant, name)
            self.assertIs(flags[0].value, True, name)

    def test_census_pins_account_for_tranche(self) -> None:
        from tests.registry_census import (
            NEEDS_BRAIN_CENSUS,
            NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_DECLARED_TRUE,
            NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            NEEDS_BRAIN_UNDECLARED_CEILING,
            TOOL_CENSUS,
        )

        self.assertEqual(NEEDS_BRAIN_DECLARED_TRUE, 25)
        self.assertEqual(NEEDS_BRAIN_DERIVED_TRUE_CEILING, 58)
        self.assertEqual(
            NEEDS_BRAIN_DECLARED_TRUE
            + NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            NEEDS_BRAIN_CENSUS)
        self.assertEqual(
            TOOL_CENSUS - NEEDS_BRAIN_DECLARED_TRUE
            - NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_UNDECLARED_CEILING)

class EvolutionMediaDirectorTrancheTests(unittest.TestCase):
    """Tranche 3: 8 derived-True tools declare needs_brain.

    AST-level: each named registration must carry needs_brain=True
    exactly once, no sibling registration in either file declares
    it (movie_show and the other evolve_* tools stay derived/
    undeclared as measured), and census pins account for the move.
    """

    FILES = {
        "agents/evolution.py": {
            "evolve_plan", "evolve_research", "evolve_auto",
            "evolve_apply",
        },
        "tools/media_director.py": {
            "script_coverage", "movie_plan", "movie_shoot",
            "movie_regen",
        },
    }

    def test_tools_declare_needs_brain_true(self) -> None:
        base = Path(registry_module.__file__).resolve().parent.parent
        for rel, want in self.FILES.items():
            tree = ast.parse((base / rel).read_text(encoding="utf-8"))
            declared = {}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if not ast.unparse(node.func).endswith(".register"):
                    continue
                if not (node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)):
                    continue
                flags = [kw.value for kw in node.keywords
                         if kw.arg == "needs_brain"]
                if flags:
                    declared[node.args[0].value] = flags
            self.assertEqual(set(declared), want, rel)
            for name, flags in declared.items():
                self.assertEqual(len(flags), 1, name)
                self.assertIsInstance(flags[0], ast.Constant, name)
                self.assertIs(flags[0].value, True, name)

    def test_census_pins_account_for_tranche(self) -> None:
        from tests.registry_census import (
            NEEDS_BRAIN_CENSUS,
            NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_DECLARED_TRUE,
            NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            NEEDS_BRAIN_UNDECLARED_CEILING,
            TOOL_CENSUS,
        )

        self.assertEqual(NEEDS_BRAIN_DECLARED_TRUE, 25)
        self.assertEqual(NEEDS_BRAIN_DERIVED_TRUE_CEILING, 58)
        self.assertEqual(
            NEEDS_BRAIN_DECLARED_TRUE
            + NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            NEEDS_BRAIN_CENSUS)
        self.assertEqual(
            TOOL_CENSUS - NEEDS_BRAIN_DECLARED_TRUE
            - NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_UNDECLARED_CEILING)


if __name__ == "__main__":
    unittest.main()
