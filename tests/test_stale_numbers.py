"""Stale-numbers gate (owner, 2026-12-12): doc numbers are derived.

"A system with stale numbers which are all results of your laziness
and stale approaches even if is just text is not something to be
trusted." This gate derives every count the user-facing docs quote —
from the live catalogs, the dispatch chain's own source, the layering
map and the tree itself — and asserts the docs say exactly that. A
lane that moves a count updates ``tests/registry_census.py`` (the one
pinned census) and the doc lines this test names, in the same ship;
it cannot leave a stale number behind without this test going red.

The expensive live measurements (tool registry, fresh migration) are
pinned in ``tests/registry_census.py`` and proven against the live
system by ``tests/test_audit_fix_policy.py`` (tool census) and
``tests/test_audit_fix_docs.py`` (schema/tables); this gate is the
cheap half: catalogs, source-derived counts, doc text, and a sweep
that no test pin hardcodes a census literal again.
"""

from __future__ import annotations

import ast
import pathlib
import re
import unittest

from tests.registry_census import (
    CLI_ALIAS_CENSUS,
    CLI_COMMAND_CENSUS,
    CONTROL_COMMAND_CENSUS,
    MIGRATION_CENSUS,
    NEEDS_BRAIN_CENSUS,
    PUBLIC_COMMAND_CENSUS,
    REAL_TABLE_CENSUS,
    SCHEMA_VERSION,
    TOOL_CENSUS,
    TOTAL_TABLE_CENSUS,
)

REPO = pathlib.Path(__file__).resolve().parent.parent

#: Census literals a pin may never hardcode again (the 730 floor in
#: test_gapfix_craftanything is a threshold, not a census, and stays).
_LITERAL_PIN = re.compile(
    r"len\(.*_tools\)\s*(?:==|,)\s*\d{3}\b"
    r"|len\(PUBLIC_COMMANDS\)\s*(?:==|,)\s*\d{3}\b"
    r"|len\(CONTROL_COMMANDS\)\s*(?:==|,)\s*\d{3}\b")


def _read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def _dispatch_branches() -> int:
    """Kind branches in the dispatch chain, parsed from its source."""
    tree = ast.parse(_read("nomorals/agents/partner/runtime.py"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) \
                and node.name == "_handle_control_inner":
            return sum(
                1 for stmt in ast.walk(node)
                if isinstance(stmt, ast.If)
                and isinstance(stmt.test, ast.Compare)
                and isinstance(stmt.test.left, ast.Name)
                and stmt.test.left.id == "kind")
    raise AssertionError("_handle_control_inner not found in runtime.py")


def _cli_census() -> tuple[dict, tuple]:
    """CLI alias map + command index, parsed from the parser source.

    AST literals only — importing the parser would drag the CLI boot
    path into a census gate. Garbage shapes raise, never count as 0.
    """
    tree = ast.parse(_read("nomorals/cmdline/parser.py"))
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = (node.targets[0] if isinstance(node, ast.Assign)
                      else node.target)
            if isinstance(target, ast.Name) and target.id in (
                    "CLI_ALIASES", "_COMMAND_INDEX"):
                found[target.id] = ast.literal_eval(node.value)
    if set(found) != {"CLI_ALIASES", "_COMMAND_INDEX"}:
        raise AssertionError("CLI census literals missing from parser")
    return found["CLI_ALIASES"], found["_COMMAND_INDEX"]


def _tree_counts() -> dict[str, int]:
    """Test/line/file counts by the methods the docs cite.

    Test functions: ``grep -rhE '^\\s*(async )?def test_' tests``.
    Lines: ``scripts/count_lines.py`` (non-blank, non-comment).
    """
    test_defs = 0
    test_files = 0
    for path in (REPO / "tests").rglob("*.py"):
        if path.name.startswith("test_"):
            test_files += 1
        test_defs += len(re.findall(
            r"^\s*(?:async )?def test_",
            path.read_text(encoding="utf-8", errors="replace"),
            flags=re.M))
    skip = {".git", "__pycache__", "build", "dist", ".venv", "data",
            "backups", "models", "artifacts"}
    total_files = total_lines = nom_files = nom_lines = 0
    for path in REPO.rglob("*.py"):
        rel = path.relative_to(REPO)
        if any(part in skip for part in rel.parts):
            continue
        lines = sum(
            1 for line in path.read_text(
                encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.strip().startswith("#"))
        total_files += 1
        total_lines += lines
        if rel.parts[0] == "nomorals":
            nom_files += 1
            nom_lines += lines
    return {
        "test_defs": test_defs, "test_files": test_files,
        "total_files": total_files, "total_lines": total_lines,
        "nom_files": nom_files, "nom_lines": nom_lines,
    }


class TestCatalogCensus(unittest.TestCase):
    def test_command_catalogs_match_pinned_census(self):
        from nomorals.social.chat.control import (
            CONTROL_COMMANDS,
            LIST_GROUPS,
            PUBLIC_COMMANDS,
        )

        self.assertEqual(len(CONTROL_COMMANDS), CONTROL_COMMAND_CENSUS)
        self.assertEqual(len(PUBLIC_COMMANDS), PUBLIC_COMMAND_CENSUS)
        listed = [kind for _title, kinds in LIST_GROUPS for kind in kinds]
        self.assertEqual(len(listed), len(set(listed)),
                         "LIST_GROUPS lists a command twice")
        self.assertLessEqual(set(listed), set(CONTROL_COMMANDS))

    def test_cli_census_matches_pinned_and_docs(self):
        aliases, index = _cli_census()
        names = [name for name, _a, _h in index]
        flat = [alias for _n, group, _h in index for alias in group]
        self.assertEqual(len(names), CLI_COMMAND_CENSUS)
        self.assertEqual(len(flat), CLI_ALIAS_CENSUS)
        self.assertEqual(len(set(names)), len(names),
                         "CLI command listed twice")
        self.assertEqual(len(set(flat)), len(flat),
                         "CLI alias listed twice")
        self.assertEqual(set(flat) & set(names), set(),
                         "CLI alias collides with a command name")
        self.assertEqual(
            {name: list(group) for name, group, _h in index}, aliases,
            "command index and CLI_ALIASES disagree")
        suite = _read("docs/SUITE_RUNTIME.md")
        self.assertRegex(
            suite,
            rf"{CLI_COMMAND_CENSUS} `nm` CLI\s+commands / "
            rf"{CLI_ALIAS_CENSUS} aliases")
        arch = _read("ARCHITECTURE.md")
        self.assertRegex(
            arch,
            rf"{CLI_COMMAND_CENSUS} `nm` CLI commands with\s+"
            rf"{CLI_ALIAS_CENSUS} aliases")
        self.assertIn(
            f"{CONTROL_COMMAND_CENSUS} chat\n"
            f"commands ({PUBLIC_COMMAND_CENSUS} public", arch)

    def test_suite_shard_shape_matches_ci_and_docs(self):
        ci = _read(".github/workflows/ci.yml")
        shards = [int(x) for x in re.search(
            r'shards: "\[([0-9, ]+)\]"', ci).group(1).split(",")]
        count = int(re.search(r"shard-count: (\d+)", ci).group(1))
        timeout = int(re.search(
            r"suite-timeout-minutes: (\d+)", ci).group(1))
        versions = re.findall(r'"(3\.\d+)"', re.search(
            r"python-versions: '([^']+)'", ci).group(1))
        self.assertEqual(shards, list(range(count)),
                         "CI shard list does not cover shard-count")
        suite = _read("docs/SUITE_RUNTIME.md")
        self.assertIn(f"{count} shards per Python version", suite)
        self.assertIn(f"**{timeout} minutes per shard step.**", suite)
        for version in versions:
            self.assertIn(f"Python {version}", suite)

    def test_no_pin_hardcodes_a_census_literal(self):
        offenders = []
        for path in sorted((REPO / "tests").glob("test_*.py")):
            for lineno, line in enumerate(
                    path.read_text(encoding="utf-8").splitlines(), 1):
                if _LITERAL_PIN.search(line) and "730" not in line:
                    offenders.append(f"{path.name}:{lineno}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "census pins must import tests.registry_census, "
            "never hardcode the number:\n" + "\n".join(offenders))


class TestDocNumbersDerived(unittest.TestCase):
    """Every number in README/ARCHITECTURE/docs equals the derived one."""

    @classmethod
    def setUpClass(cls):
        cls.readme = _read("README.md")
        cls.arch = _read("ARCHITECTURE.md")
        cls.suite = _read("docs/SUITE_RUNTIME.md")
        cls.roadmap = _read("ROADMAP.md")
        cls.counts = _tree_counts()
        cls.branches = _dispatch_branches()

    def test_tool_and_brain_census_in_docs(self):
        for name, text in (("README.md", self.readme),
                           ("ARCHITECTURE.md", self.arch),
                           ("docs/SUITE_RUNTIME.md", self.suite)):
            self.assertIn(f"{TOOL_CENSUS} tools", text, name)
        for name, text in (("README.md", self.readme),
                           ("ARCHITECTURE.md", self.arch)):
            self.assertIn(
                f"{NEEDS_BRAIN_CENSUS} of {TOOL_CENSUS} tools", text, name)
            self.assertIn(f"{self.branches}-branch", text, name)

    def test_schema_census_in_docs(self):
        self.assertIn(f"{REAL_TABLE_CENSUS} tables "
                      f"(schema v{SCHEMA_VERSION})", self.readme)
        self.assertIn(f"{MIGRATION_CENSUS} migrations", self.readme)
        self.assertIn(f"schema version: {SCHEMA_VERSION}", self.roadmap)
        self.assertIn(f"migrations: {MIGRATION_CENSUS}", self.roadmap)
        self.assertIn(
            f"tables: {REAL_TABLE_CENSUS} real "
            f"({TOTAL_TABLE_CENSUS} total", self.roadmap)

    def test_package_and_handler_counts_in_architecture(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "test_layering", REPO / "tests" / "test_layering.py")
        layering = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(layering)
        self.assertIn(f"{len(layering.LAYERS)} packages", self.arch)
        self.assertIn(f"{len(layering.MODULE_PINS)} `MODULE_PINS`",
                      self.arch)
        self.assertIn(f"{len(layering.KNOWN_VIOLATIONS)} grandfathered",
                      self.arch)
        handlers = len(re.findall(
            r"^\s+def _control_",
            _read("nomorals/agents/partner/runtime_group.py"),
            flags=re.M))
        self.assertIn(f"{handlers} _control_* handlers", self.arch)
        packages = sum(
            1 for p in (REPO / "nomorals").iterdir()
            if p.is_dir() and not p.name.startswith("__"))
        self.assertIn(f"packages: {packages}", self.roadmap)

    def test_test_and_line_counts_in_docs(self):
        c = self.counts
        for name, text in (("README.md", self.readme),
                           ("docs/SUITE_RUNTIME.md", self.suite)):
            self.assertIn(f"{c['test_defs']:,} test functions", text, name)
            self.assertIn(f"{c['total_lines']:,} non-blank", text, name)
            self.assertIn(f"{c['total_files']:,} files", text, name)
            self.assertIn(
                f"{c['nom_lines']:,} lines in `nomorals/` "
                f"across {c['nom_files']:,} files", text, name)
        self.assertIn(f"{c['test_files']:,} test files", self.readme)
        self.assertIn(f"Test files:** {c['test_files']:,}", self.suite)

        # Every quoted occurrence must match, not just one: assertIn
        # alone lets a duplicate census line drift stale (the same
        # count is quoted three times in README; one wrong copy
        # still passed the gate).
        for name, text in (("README.md", self.readme),
                           ("docs/SUITE_RUNTIME.md", self.suite)):
            for pattern, expected in (
                    (r"([\d,]+) test functions", c["test_defs"]),
                    (r"([\d,]+) test files", c["test_files"]),
                    (r"([\d,]+) non-blank", c["total_lines"])):
                for found in re.findall(pattern, text):
                    self.assertEqual(
                        found, f"{expected:,}",
                        f"{name}: stale census {found} != {expected:,}")

    def test_system_message_census_matches_catalog(self):
        from nomorals.social.chat.control import (
            CONTROL_COMMANDS,
            LIST_GROUPS,
            PUBLIC_COMMANDS,
        )

        doc = _read("docs/SYSTEM_MESSAGE_CENSUS.md")
        listed = [kind for _t, kinds in LIST_GROUPS for kind in kinds]
        unlisted = sorted(set(CONTROL_COMMANDS) - set(listed))
        self.assertIn(
            f"{len(CONTROL_COMMANDS)} registered commands "
            f"({len(PUBLIC_COMMANDS)} public)", doc)
        self.assertIn(f"counts sum to {len(listed)}", doc)
        for kind in unlisted:
            self.assertIn(f"/{kind}", doc,
                          f"unlisted command /{kind} unnamed in census")
        for title, kinds in LIST_GROUPS:
            self.assertIn(f"| {title} | {len(kinds)} |", doc, title)


_CENSUS_HEAD = re.compile(
    r"exact[- ]tree (?:recount )?main `?([0-9a-f]{8,40})`?")
_CENSUS_TREE = re.compile(r"full recursive tree ([\d,]+) entries")


def _census_provenance(name: str, text: str):
    """(heads, trees) a doc claims for its census, or bad_input.

    Counts alone cannot see provenance drift: README/SUITE quoted
    exact counts for main b56e7535 while still labelling the
    measurement head 68f51274 / tree 10,729. Missing or garbage
    provenance raises bad_input naming the doc, never echoes text
    and never counts as empty/agreeing.
    """
    if not isinstance(text, str) or not text.strip():
        raise AssertionError(f"bad_input:census_provenance:{name}")
    heads = set(_CENSUS_HEAD.findall(text))
    trees = {int(x.replace(",", ""))
             for x in _CENSUS_TREE.findall(text)}
    if len(heads) != 1 or len(trees) != 1:
        raise AssertionError(f"bad_input:census_provenance:{name}")
    return heads, trees


class TestCensusProvenance(unittest.TestCase):
    def test_readme_and_suite_provenance_agree(self):
        readme = _census_provenance("README.md", _read("README.md"))
        suite = _census_provenance(
            "docs/SUITE_RUNTIME.md", _read("docs/SUITE_RUNTIME.md"))
        self.assertEqual(readme, suite)

    def test_garbage_provenance_bad_input_no_echo(self):
        for bad in ("", "exact tree main NOTHEX full recursive "
                    "tree many entries", "no census here"):
            with self.assertRaises(AssertionError) as cm:
                _census_provenance("README.md", bad)
            self.assertEqual(
                str(cm.exception),
                "bad_input:census_provenance:README.md")

    def test_split_provenance_bad_input(self):
        split = ("exact tree main aaaaaaaa full recursive tree "
                 "10,000 entries exact-tree recount main bbbbbbbb")
        with self.assertRaises(AssertionError):
            _census_provenance("README.md", split)


if __name__ == "__main__":
    unittest.main()
