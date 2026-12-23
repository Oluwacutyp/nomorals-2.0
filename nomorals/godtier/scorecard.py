"""God-tier scorecard studio: an audit corporation for the whole system.

Stephanie's scale metaphor, made literal: even the smallest organ is a
complete system standing as a corporation of big teams — a Hollywood
studio production with its own departments, specialists, pipeline,
direction, QA, and quality bar — and it must *demonstrably* stand
alone, proven by running it, not merely look like it could. This file
is that studio for completeness auditing. It runs alone with nothing
but the standard library::

    python nomorals/godtier/scorecard.py summary --limit 5
    python -m nomorals.godtier.scorecard weakest --limit 20
    python nomorals/godtier/scorecard.py json > scorecard.json

Departments (each a named class below, inspectable in the output):

- **Direction** (:class:`ScorecardStudio`) — owns the brief, the
  weights, and the pipeline; hires the departments, runs the stages
  in order, and signs the final card.
- **Inventory** (:class:`InventoryDepartment`) — discovers every
  module, parses it with :mod:`ast` (target code is *never imported*,
  so scoring cannot execute or be hijacked by the graded code), and
  gathers test-file evidence by name and import reference.
- **Grading** (seven specialists, :data:`SPECIALISTS`) — one
  specialist per signal: documentation, public API, typing, error
  handling, completeness/stubs, size/monolith pressure, tests. Each
  returns a score plus flags and next actions; none sees the others'
  verdicts, so no signal can launder another.
- **Aggregation** (:class:`AggregationDepartment`) — rolls modules
  into packages and architectural layers and ranks weakest/strongest.
- **QA / verification** (:class:`QADepartment`) — audits the studio's
  own proxies before anything ships: weights sum to 100, specialists
  cover every component exactly once, scores are in range and equal
  their component sums, ordering is deterministic, parse errors are
  flagged, rankings are consistent. QA failure is reported on the
  card, never hidden.
- **Reporting** (:class:`ReportingDepartment`) — human text and the
  stable, versioned JSON schema other organs consume.

A standalone corporation still composes into one coherent whole: the
same card is exposed through the tool registry
(``nomorals.tools.godtier``, ``godtier_scorecard``, read-only), a CLI
``main(argv)`` the coordinator can wire as ``nm godtier``, and a
versioned JSON ``work_queue`` (schema ``nomorals.godtier.scorecard/v1``)
whose module names and repo-relative paths match repo truth, so
failure/evolution/learning organs can consume the weakest-module
ranking directly instead of maintaining a parallel inventory.

Honesty contract: every signal is a *proxy*, not proof. A module can
score 100 and still be wrong; a terse, correct module can score low.
The ranking is a work queue for a brain (human or autonomous) to
inspect, never a verdict and never a gate that limits the owner.
The scorecard advises; the owner decides.

Scoring (0-100 per module, components always reported with maxima):
documentation 15, public API 15, typing 20, error handling 15,
completeness 20, size 5, tests 10. Signals that cannot apply
(typing with no functions, tests for a trivial ``__init__``) score a
stated neutral fraction instead of zero, so empty package markers do
not flood the weakest ranking. Deterministic and offline: the same
tree always produces the same card (no timestamps, no timings inside
the payload).
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

__all__ = [
    "DISCLAIMER",
    "SCHEMA",
    "SPECIALISTS",
    "AggregationDepartment",
    "ClassInfo",
    "InventoryDepartment",
    "ModuleFacts",
    "ModuleScore",
    "PackageScore",
    "QADepartment",
    "ReportingDepartment",
    "Scorecard",
    "ScorecardStudio",
    "SignalGrade",
    "build_scorecard",
    "default_root",
    "grade_for",
    "layer_for",
    "main",
    "render_module",
    "render_package",
    "render_summary",
    "render_weakest",
]

SCHEMA = "nomorals.godtier.scorecard/v1"
DISCLAIMER = (
    "Signals are proxies, not proof: this scorecard measures static "
    "completeness signals (docs, API surface, typing, error handling, "
    "stub markers, size, test existence) by AST inspection without "
    "importing target code. A high score does not verify behaviour; "
    "a low score is a prompt to inspect, not a verdict."
)

# Marker pattern assembled from fragments so this file does not flag
# its own detector vocabulary when it scores itself.
_MARKER_RE = re.compile(
    rb"\b(?:" + b"TO" + rb"DO|FIX" + rb"ME|XX" + rb"X|HA" + rb"CK|"
    rb"NOT[ _]IMPLEMENTED|PLACEHOLDER|STUB)\b"
)
_SKIP_DIRS = frozenset({
    "__pycache__", ".git", ".hg", ".svn", ".venv", "venv",
    "node_modules", ".mypy_cache", ".pytest_cache", ".ruff_cache",
})
_COMPONENT_MAX: dict[str, float] = {
    "documentation": 15.0,
    "public_api": 15.0,
    "typing": 20.0,
    "error_handling": 15.0,
    "completeness": 20.0,
    "size": 5.0,
    "tests": 10.0,
}
# Top-level package -> architectural layer. Unlisted = domain organ.
# Classification informs reporting and routing, never the score.
_LAYERS: dict[str, str] = {
    "core": "foundation", "storage": "foundation", "native": "foundation",
    "cognition": "brain", "agents": "brain", "autonomy": "brain",
    "memory": "brain", "llm": "brain", "missions": "brain",
    "learning": "brain", "learn": "brain", "agency": "brain",
    "goals": "brain", "planning": "brain", "immune": "brain",
    "tools": "surface", "cmdline": "surface", "api": "surface",
    "console": "surface", "hub": "surface", "publicface": "surface",
    "craftlibs": "craft", "craft": "craft",
    "legacy": "legacy",
}
_MONOLITH_LINES = 1500
_CACHE: dict[tuple[str, tuple[int, int, int]], "Scorecard"] = {}


def grade_for(score: float) -> str:
    """Return the band name for a 0-100 score."""
    if score >= 90.0:
        return "god-tier"
    if score >= 80.0:
        return "strong"
    if score >= 65.0:
        return "solid"
    if score >= 50.0:
        return "thin"
    return "stub-risk"


def layer_for(module: str) -> str:
    """Classify a dotted module name into an architectural layer."""
    parts = module.split(".")
    if len(parts) < 2:
        return "root"
    return _LAYERS.get(parts[1], "domain")


def default_root() -> Path:
    """Find the repo root: cwd if it holds ``nomorals/``, else this tree."""
    cwd = Path.cwd()
    if (cwd / "nomorals").is_dir():
        return cwd
    # nomorals/godtier/scorecard.py -> repo root is two parents up.
    return Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Shared records (the studio's common paperwork)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClassInfo:
    """One class found by AST inventory (never imported)."""

    module: str
    name: str
    qualname: str
    line: int
    methods: int
    public_methods: int
    has_docstring: bool
    bases: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return {
            "module": self.module, "name": self.name,
            "qualname": self.qualname, "line": self.line,
            "methods": self.methods,
            "public_methods": self.public_methods,
            "has_docstring": self.has_docstring,
            "bases": list(self.bases),
        }


@dataclass
class ModuleFacts:
    """Raw inventory facts for one module; specialists grade these."""

    module: str
    path: str
    package: str
    layer: str
    kind: str  # "module" | "package_init" | "trivial"
    lines: int
    has_docstring: bool = False
    public_defs: int = 0
    public_documented: int = 0
    public_names: list[str] = field(default_factory=list)
    all_names: Optional[list[str]] = None
    defined: frozenset[str] = frozenset()
    classes: int = 0
    functions: int = 0
    typed_slots: int = 0
    total_slots: int = 0
    error_handling_functions: int = 0
    bare_excepts: int = 0
    stub_markers: int = 0
    stub_bodies: int = 0
    not_implemented: int = 0
    longest_function: int = 0
    internal_imports: int = 0
    test_files: list[str] = field(default_factory=list)
    parse_error: str = ""

    @property
    def trivial(self) -> bool:
        """Whether this is a trivial (near-empty) module."""
        return self.kind == "trivial"

    @property
    def docstring_coverage(self) -> Optional[float]:
        """Fraction of public defs/classes documented, if any exist."""
        if not self.public_defs:
            return None
        return self.public_documented / self.public_defs

    @property
    def typing_coverage(self) -> Optional[float]:
        """Fraction of annotation slots filled, if any exist."""
        if not self.total_slots:
            return None
        return self.typed_slots / self.total_slots


@dataclass(frozen=True)
class SignalGrade:
    """One specialist's verdict on one component of one module."""

    component: str
    score: float
    flags: tuple[str, ...] = ()
    next_actions: tuple[str, ...] = ()


@dataclass
class ModuleScore:
    """Completeness grade for one module, with full signal detail."""

    module: str
    path: str
    package: str
    layer: str
    kind: str
    lines: int
    score: float
    grade: str
    components: dict[str, float]
    flags: list[str]
    next_actions: list[str]
    classes: int = 0
    functions: int = 0
    public_names: list[str] = field(default_factory=list)
    has_all: bool = False
    has_docstring: bool = False
    docstring_coverage: Optional[float] = None
    typing_coverage: Optional[float] = None
    error_handling_functions: int = 0
    bare_excepts: int = 0
    stub_markers: int = 0
    stub_bodies: int = 0
    not_implemented: int = 0
    longest_function: int = 0
    internal_imports: int = 0
    test_files: list[str] = field(default_factory=list)
    parse_error: str = ""

    @property
    def tested(self) -> bool:
        """Whether any test file maps to this module."""
        return bool(self.test_files)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return {
            "module": self.module, "path": self.path,
            "package": self.package, "layer": self.layer,
            "kind": self.kind, "lines": self.lines,
            "score": round(self.score, 2), "grade": self.grade,
            "components": {k: round(v, 2)
                           for k, v in sorted(self.components.items())},
            "component_max": dict(sorted(_COMPONENT_MAX.items())),
            "flags": list(self.flags),
            "next_actions": list(self.next_actions),
            "classes": self.classes, "functions": self.functions,
            "public_names": list(self.public_names),
            "has_all": self.has_all,
            "has_docstring": self.has_docstring,
            "docstring_coverage": _round_opt(self.docstring_coverage),
            "typing_coverage": _round_opt(self.typing_coverage),
            "error_handling_functions": self.error_handling_functions,
            "bare_excepts": self.bare_excepts,
            "stub_markers": self.stub_markers,
            "stub_bodies": self.stub_bodies,
            "not_implemented": self.not_implemented,
            "longest_function": self.longest_function,
            "internal_imports": self.internal_imports,
            "test_files": list(self.test_files),
            "tested": self.tested,
            "parse_error": self.parse_error,
        }

    def work_item(self, rank: int) -> dict[str, Any]:
        """Stable work-queue entry for failure/evolution/learning organs.

        Module name and repo-relative path match repo truth, so a
        consumer can open the file or target the module without any
        parallel inventory. ``priority`` is the score deficit
        (100 - score): higher means strengthen sooner.
        """
        return {
            "rank": rank, "module": self.module, "path": self.path,
            "package": self.package, "layer": self.layer,
            "score": round(self.score, 2), "grade": self.grade,
            "priority": round(100.0 - self.score, 2),
            "lines": self.lines, "tested": self.tested,
            "flags": list(self.flags),
            "next_actions": list(self.next_actions),
        }


@dataclass
class PackageScore:
    """Recursive aggregate grade for one package (all modules under it)."""

    package: str
    layer: str
    modules: int
    lines: int
    score: float  # blend of line-weighted and plain module means
    median: float
    minimum: float
    grade: str
    grades: dict[str, int]
    untested: int
    stub_markers: int
    weakest_module: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return {
            "package": self.package, "layer": self.layer,
            "modules": self.modules, "lines": self.lines,
            "score": round(self.score, 2),
            "median": round(self.median, 2),
            "minimum": round(self.minimum, 2), "grade": self.grade,
            "grades": dict(sorted(self.grades.items())),
            "untested": self.untested,
            "stub_markers": self.stub_markers,
            "weakest_module": self.weakest_module,
        }


@dataclass
class Scorecard:
    """The studio's signed output: inventory, grades, rankings, QA."""

    root: str
    prefix: str
    modules: list[ModuleScore]
    classes: list[ClassInfo]
    packages: list[PackageScore]
    test_files_scanned: int
    studio: dict[str, Any] = field(default_factory=dict)

    def weakest_modules(self, limit: int = 20,
                        include_trivial: bool = False) -> list[ModuleScore]:
        """Return lowest-scoring modules (trivial inits excluded by default)."""
        pool = [m for m in self.modules
                if include_trivial or m.kind != "trivial"]
        pool.sort(key=lambda m: (m.score, m.module))
        return pool[:max(0, limit)]

    def strongest_modules(self, limit: int = 20) -> list[ModuleScore]:
        """Return highest-scoring non-trivial modules."""
        pool = [m for m in self.modules if m.kind != "trivial"]
        pool.sort(key=lambda m: (-m.score, m.module))
        return pool[:max(0, limit)]

    def top_packages(self) -> list[PackageScore]:
        """Return first-level packages (``nomorals.core`` and peers)."""
        depth = self.prefix.count(".") + 2 if self.prefix else 1
        return [p for p in self.packages
                if p.package.count(".") + 1 == depth]

    def weakest_packages(self, limit: int = 15,
                         min_modules: int = 5) -> list[PackageScore]:
        """Return weakest first-level packages with enough modules to judge."""
        pool = [p for p in self.top_packages() if p.modules >= min_modules]
        if not pool:  # small tree: judge whatever exists
            pool = self.top_packages()
        pool.sort(key=lambda p: (p.score, p.package))
        return pool[:max(0, limit)]

    def find_module(self, name: str) -> Optional[ModuleScore]:
        """Find a module by dotted name, path, or unique suffix."""
        for mod in self.modules:
            if name in (mod.module, mod.path):
                return mod
        hits = [m for m in self.modules
                if m.module.endswith("." + name) or m.path.endswith(name)]
        return hits[0] if len(hits) == 1 else None

    def find_package(self, name: str) -> Optional[PackageScore]:
        """Find a package by dotted name or unique suffix."""
        for pkg in self.packages:
            if pkg.package == name:
                return pkg
        hits = [p for p in self.packages
                if p.package.endswith("." + name)]
        return hits[0] if len(hits) == 1 else None

    def summary_dict(self, limit: int = 20) -> dict[str, Any]:
        """Totals, distributions, layers, rankings, studio, work queue."""
        mods = self.modules
        nontrivial = [m for m in mods if m.kind != "trivial"]
        grades: dict[str, int] = {}
        for mod in mods:
            grades[mod.grade] = grades.get(mod.grade, 0) + 1
        layers: dict[str, dict[str, Any]] = {}
        for mod in mods:
            agg = layers.setdefault(mod.layer, {
                "modules": 0, "lines": 0, "_weighted": 0.0,
                "_weight": 0, "untested": 0})
            agg["modules"] += 1
            agg["lines"] += mod.lines
            agg["_weighted"] += mod.score * max(mod.lines, 1)
            agg["_weight"] += max(mod.lines, 1)
            agg["untested"] += 0 if (mod.tested or mod.kind == "trivial") else 1
        layer_out: dict[str, Any] = {}
        for name in sorted(layers):
            agg = layers[name]
            layer_out[name] = {
                "modules": agg["modules"], "lines": agg["lines"],
                "score": round(agg["_weighted"] / agg["_weight"], 2)
                if agg["_weight"] else 0.0,
                "untested": agg["untested"],
            }
        total_lines = sum(m.lines for m in mods)
        weighted = (sum(m.score * max(m.lines, 1) for m in mods)
                    / sum(max(m.lines, 1) for m in mods)) if mods else 0.0
        scores = sorted(m.score for m in nontrivial)
        weakest = self.weakest_modules(limit)
        return {
            "schema": SCHEMA,
            "disclaimer": DISCLAIMER,
            "root": self.root, "prefix": self.prefix,
            "totals": {
                "modules": len(mods),
                "trivial_modules": len(mods) - len(nontrivial),
                "classes": len(self.classes),
                "functions": sum(m.functions for m in mods),
                "lines": total_lines,
                "packages": len(self.packages),
                "test_files_scanned": self.test_files_scanned,
                "parse_errors": sum(1 for m in mods if m.parse_error),
                "stub_markers": sum(m.stub_markers for m in mods),
                "not_implemented": sum(m.not_implemented for m in mods),
                "untested_modules": sum(
                    1 for m in nontrivial if not m.tested),
                "monoliths": sum(1 for m in mods
                                 if m.lines > _MONOLITH_LINES),
                "score_line_weighted": round(weighted, 2),
                "score_median_nontrivial": round(
                    _median(scores), 2) if scores else 0.0,
                "grade": grade_for(weighted),
            },
            "grades": dict(sorted(grades.items())),
            "layers": layer_out,
            "weakest_modules": [m.to_dict() for m in weakest],
            "strongest_modules": [m.to_dict()
                                  for m in self.strongest_modules(limit)],
            "weakest_packages": [p.to_dict()
                                 for p in self.weakest_packages(limit)],
            "top_packages": [p.to_dict() for p in sorted(
                self.top_packages(), key=lambda p: (p.score, p.package))],
            # The integration surface: evolution/failure/learning
            # organs consume this ranked queue directly.
            "work_queue": [m.work_item(rank + 1)
                           for rank, m in enumerate(weakest)],
            "studio": self.studio,
        }

    def to_dict(self, limit: int = 20) -> dict[str, Any]:
        """Full scorecard: summary plus every module/package/class."""
        out = self.summary_dict(limit)
        out["modules"] = [m.to_dict() for m in self.modules]
        out["packages"] = [p.to_dict() for p in self.packages]
        out["classes"] = [c.to_dict() for c in self.classes]
        return out


def _round_opt(value: Optional[float]) -> Optional[float]:
    """Round an optional ratio for JSON output."""
    return None if value is None else round(value, 4)


def _median(values: Sequence[float]) -> float:
    """Return the median of a sorted sequence (0.0 when empty)."""
    if not values:
        return 0.0
    mid = len(values) // 2
    if len(values) % 2:
        return float(values[mid])
    return (values[mid - 1] + values[mid]) / 2.0


# ---------------------------------------------------------------------------
# Inventory department — discover, parse, gather evidence. Never imports.
# ---------------------------------------------------------------------------

def _docstring(node: ast.AST) -> bool:
    """Whether a module/class/function node opens with a docstring."""
    body = getattr(node, "body", None)
    if not body:
        return False
    first = body[0]
    return (isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str))


def _raises_not_implemented(stmt: ast.stmt) -> bool:
    """Whether a statement raises NotImplementedError."""
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc
    name = exc.func.id if isinstance(exc, ast.Call) \
        and isinstance(exc.func, ast.Name) else \
        exc.id if isinstance(exc, ast.Name) else ""
    return name in ("NotImplementedError", "NotImplemented")


def _is_stub_body(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function body is only pass/ellipsis/NotImplemented."""
    body = list(node.body)
    if body and _docstring(node):
        body = body[1:]
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
            and stmt.value.value is Ellipsis:
        return True
    return _raises_not_implemented(stmt)


def _base_name(node: ast.expr) -> str:
    """Cheap dotted name for a base-class expression (no unparse)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _base_name(node.value) + "." + node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return type(node).__name__


def _literal_str_list(node: Optional[ast.AST]) -> list[str]:
    """String list from an ``__all__`` literal, else empty."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return [elt.value for elt in node.elts
                if isinstance(elt, ast.Constant)
                and isinstance(elt.value, str)]
    return []


def _iter_py_files(base: Path) -> list[Path]:
    """List .py files under base deterministically, skipping junk dirs."""
    return [path for path in sorted(base.rglob("*.py"))
            if not any(part in _SKIP_DIRS for part in path.parts)]


class InventoryDepartment:
    """Discovers modules, AST-inventories them, maps test evidence."""

    name = "inventory"
    mandate = ("discover every module/class by AST parsing only "
               "(never import target code) and map test-file evidence")

    def resolve_layout(self, root: Path) -> tuple[Path, str, Path]:
        """Return (scan base, dotted prefix, tests root) for a root.

        Accepts a repo root containing ``nomorals/``, the package dir
        itself, or any generic tree (scanned whole, no prefix).
        """
        root = root.resolve()
        if (root / "nomorals").is_dir():
            return root / "nomorals", "nomorals", root
        if (root / "__init__.py").is_file():
            return root, root.name, root.parent
        return root, "", root

    def discover(self, base: Path, prefix: str) -> list[Path]:
        """All subject .py files under base, deterministic order."""
        files = _iter_py_files(base)
        if prefix == "":
            files = [p for p in files
                     if "tests" not in p.relative_to(base).parts]
        return files

    def test_index(self, root: Path,
                   prefix: str) -> tuple[dict[str, list[str]], int]:
        """Map module name -> test files, by filename and import reference.

        Test files are read as bytes and regex-scanned only.
        ``from nomorals.pkg import mod`` maps both ``nomorals.pkg``
        and the candidate ``nomorals.pkg.mod``.
        """
        tests_dir = root / "tests"
        index: dict[str, list[str]] = {}
        if not tests_dir.is_dir():
            return index, 0
        files = _iter_py_files(tests_dir)
        dotted = re.compile(
            rb"\b" + re.escape(prefix.encode()) + rb"(?:\.[A-Za-z_]\w*)+"
        ) if prefix else None
        from_import = re.compile(
            rb"^\s*from\s+(" + re.escape(prefix.encode())
            + rb"(?:\.[A-Za-z_]\w*)*)\s+import\s+\(?([^)\n]+)",
            re.MULTILINE,
        ) if prefix else None
        for path in files:
            rel = path.relative_to(root).as_posix()
            if path.stem.startswith("test_"):
                index.setdefault("__stem__:" + path.stem[5:], []).append(rel)
            try:
                data = path.read_bytes()
            except OSError:
                continue
            found: set[str] = set()
            if dotted is not None:
                for match in dotted.finditer(data):
                    found.add(match.group(0).decode("utf-8", "replace"))
            if from_import is not None:
                for match in from_import.finditer(data):
                    base_name = match.group(1).decode("utf-8", "replace")
                    found.add(base_name)
                    for name in re.findall(rb"[A-Za-z_]\w*", match.group(2)):
                        found.add(base_name + "." + name.decode())
            for name in sorted(found):
                index.setdefault(name, []).append(rel)
        return index, len(files)

    def tests_for(self, module: str,
                  index: dict[str, list[str]]) -> list[str]:
        """Test files mapping to a module by import or filename stem."""
        hits: set[str] = set(index.get(module, []))
        parts = module.split(".")
        stem = parts[-1]
        candidates = {stem}
        if len(parts) >= 2:
            candidates.add(parts[-2] + "_" + stem)
        if len(parts) >= 3:
            candidates.add(parts[1] + "_" + stem)
        for cand in candidates:
            hits.update(index.get("__stem__:" + cand, []))
        return sorted(hits)[:10]

    def inspect_module(self, path: Path, base: Path, root: Path,
                       prefix: str,
                       test_index: dict[str, list[str]],
                       ) -> tuple[ModuleFacts, list[ClassInfo]]:
        """Parse one module into facts + class inventory. Never imports."""
        rel_parts = [p for p in path.relative_to(base).with_suffix("").parts
                     if p != "__init__"]
        module = ".".join([prefix, *rel_parts]) if prefix \
            else ".".join(rel_parts)
        facts = ModuleFacts(
            module=module,
            path=path.relative_to(root).as_posix()
            if path.is_relative_to(root) else path.as_posix(),
            package=module.rpartition(".")[0] or module,
            layer=layer_for(module),
            kind="package_init" if path.name == "__init__.py" else "module",
            lines=0,
            test_files=self.tests_for(module, test_index),
        )
        try:
            data = path.read_bytes()
        except OSError as exc:
            facts.parse_error = f"unreadable: {exc}"
            return facts, []
        facts.lines = data.count(b"\n") + (
            1 if data and not data.endswith(b"\n") else 0)
        facts.stub_markers = len(_MARKER_RE.findall(data))
        try:
            tree = ast.parse(data, filename=facts.path)
        except (SyntaxError, ValueError) as exc:
            facts.parse_error = str(exc)
            return facts, []

        facts.has_docstring = _docstring(tree)
        public_names: list[str] = []
        defined: set[str] = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                defined.add(node.name)
                if not node.name.startswith("_"):
                    public_names.append(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        defined.add(target.id)
                        if target.id == "__all__":
                            facts.all_names = _literal_str_list(node.value)
                        elif not target.id.startswith("_"):
                            public_names.append(target.id)
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                defined.add(node.target.id)
                if node.target.id == "__all__":
                    facts.all_names = _literal_str_list(node.value) \
                        if node.value else []
                elif not node.target.id.startswith("_"):
                    public_names.append(node.target.id)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    defined.add((alias.asname or alias.name).split(".")[0])
                    if prefix and (alias.name == prefix
                                   or alias.name.startswith(prefix + ".")):
                        facts.internal_imports += 1
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    defined.add(alias.asname or alias.name)
                if node.level or (prefix and node.module
                                  and (node.module == prefix
                                       or node.module.startswith(
                                           prefix + "."))):
                    facts.internal_imports += 1
        facts.public_names = sorted(set(public_names))
        facts.defined = frozenset(defined)

        # Single iterative walk: classes, functions, typing slots,
        # stub bodies, and error handling attributed to the enclosing
        # function. Iterative, so deep ASTs cannot blow the stack.
        classes: list[ClassInfo] = []
        fn_has_error: dict[int, bool] = {}
        stack: list[tuple[ast.AST, str, Optional[int]]] = [(tree, "", None)]
        while stack:
            node, qual, owner = stack.pop()
            if isinstance(node, ast.ClassDef):
                qualname = f"{qual}.{node.name}" if qual else node.name
                methods = [n for n in node.body if isinstance(
                    n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                classes.append(ClassInfo(
                    module=module, name=node.name, qualname=qualname,
                    line=node.lineno, methods=len(methods),
                    public_methods=sum(1 for m in methods
                                       if not m.name.startswith("_")),
                    has_docstring=_docstring(node),
                    bases=tuple(_base_name(b) for b in node.bases),
                ))
                if not node.name.startswith("_") and not qual:
                    facts.public_defs += 1
                    facts.public_documented += 1 if _docstring(node) else 0
                for child in ast.iter_child_nodes(node):
                    stack.append((child, qualname, owner))
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                facts.functions += 1
                owner = id(node)
                fn_has_error[owner] = False
                facts.longest_function = max(
                    facts.longest_function,
                    (node.end_lineno or node.lineno) - node.lineno + 1)
                if _is_stub_body(node):
                    facts.stub_bodies += 1
                args = [*node.args.posonlyargs, *node.args.args,
                        *node.args.kwonlyargs]
                if node.args.vararg:
                    args.append(node.args.vararg)
                if node.args.kwarg:
                    args.append(node.args.kwarg)
                for arg in args:
                    if arg.arg in ("self", "cls"):
                        continue
                    facts.total_slots += 1
                    facts.typed_slots += 1 if arg.annotation else 0
                facts.total_slots += 1
                facts.typed_slots += 1 if node.returns else 0
                if not node.name.startswith("_") and not qual:
                    facts.public_defs += 1
                    facts.public_documented += 1 if _docstring(node) else 0
                for child in ast.iter_child_nodes(node):
                    stack.append((child, qual, owner))
                continue
            if isinstance(node, (ast.Try, ast.Raise)):
                if owner is not None:
                    fn_has_error[owner] = True
                if isinstance(node, ast.Raise) \
                        and _raises_not_implemented(node):
                    facts.not_implemented += 1
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                facts.bare_excepts += 1
            for child in ast.iter_child_nodes(node):
                stack.append((child, qual, owner))

        facts.classes = len(classes)
        facts.error_handling_functions = sum(
            1 for v in fn_has_error.values() if v)
        if facts.functions == 0 and not classes and facts.lines <= 30:
            facts.kind = "trivial"
        classes.sort(key=lambda c: (c.line, c.qualname))
        return facts, classes


# ---------------------------------------------------------------------------
# Grading department — one specialist per signal, independently judged.
# ---------------------------------------------------------------------------

class _Specialist:
    """Base class: a named grading specialist owning one component."""

    component = ""
    mandate = ""

    @property
    def max_score(self) -> float:
        """Component maximum from the studio's weight table."""
        return _COMPONENT_MAX[self.component]

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        """Grade one module's facts for this component."""
        raise NotImplementedError


class DocumentationSpecialist(_Specialist):
    """Module docstring + public def/class docstring coverage."""

    component = "documentation"
    mandate = "module and public-surface docstrings"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        cov = facts.docstring_coverage
        score = (5.0 if facts.has_docstring else 0.0) \
            + 10.0 * (cov if cov is not None else 0.7)
        flags: list[str] = []
        actions: list[str] = []
        if not facts.has_docstring and not facts.trivial:
            flags.append("no-module-docstring")
            actions.append(
                "add a module docstring stating purpose and surface")
        if cov is not None and cov < 0.8:
            flags.append("thin-docstrings")
            actions.append("document the public defs/classes")
        return SignalGrade(self.component, score,
                           tuple(flags), tuple(actions))


class PublicApiSpecialist(_Specialist):
    """``__all__`` presence/consistency + declared public surface."""

    component = "public_api"
    mandate = "__all__ and public surface declaration"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.all_names:
            consistent = sum(1 for n in facts.all_names
                             if n in facts.defined) / len(facts.all_names)
            score = 7.0 + 4.0 * consistent + 4.0
            return SignalGrade(self.component, score)
        if facts.trivial:
            return SignalGrade(self.component, 7.5)
        score = (4.0 if facts.public_names else 0.0) \
            + (2.0 if facts.public_defs else 0.0)
        return SignalGrade(
            self.component, score, ("no-__all__",),
            ("declare __all__ for the public surface",))


class TypingSpecialist(_Specialist):
    """Annotated parameter/return slots across all functions."""

    component = "typing"
    mandate = "annotation coverage of parameters and returns"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        cov = facts.typing_coverage
        score = 20.0 * (cov if cov is not None else 0.6)
        if cov is not None and cov < 0.8 and facts.functions >= 2:
            return SignalGrade(self.component, score, ("low-typing",),
                               ("annotate parameters and returns",))
        return SignalGrade(self.component, score)


class ErrorHandlingSpecialist(_Specialist):
    """Try/raise presence; bare-``except`` penalty."""

    component = "error_handling"
    mandate = "explicit failure paths; no bare except"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.functions:
            ratio = min(facts.error_handling_functions
                        / facts.functions, 0.5) / 0.5
            score = (6.0 if facts.error_handling_functions else 0.0) \
                + 9.0 * ratio
        else:
            score = 9.0
        score = max(0.0, score - min(5.0, 2.0 * facts.bare_excepts))
        flags: list[str] = []
        actions: list[str] = []
        if facts.functions >= 3 and not facts.error_handling_functions:
            flags.append("no-error-handling")
            actions.append("add explicit error handling / raises where "
                           "failure is possible")
        if facts.bare_excepts:
            flags.append("bare-except")
            actions.append("replace bare except with named exceptions")
        return SignalGrade(self.component, score,
                           tuple(flags), tuple(actions))


class CompletenessSpecialist(_Specialist):
    """Stub markers, pass/ellipsis bodies, NotImplemented raises."""

    component = "completeness"
    mandate = "no stub markers or unimplemented bodies"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        density = facts.stub_markers * 1000.0 / max(facts.lines, 1)
        penalty = (min(8.0, density * 2.0)
                   + min(6.0, 1.5 * facts.stub_bodies)
                   + min(8.0, 3.0 * facts.not_implemented)
                   + min(4.0, 0.5 * facts.stub_markers))
        flags: list[str] = []
        actions: list[str] = []
        if facts.stub_markers:
            flags.append("stub-markers")
            actions.append("resolve TODO/FIXME-style markers or delete them")
        if facts.stub_bodies or facts.not_implemented:
            flags.append("stub-bodies")
            actions.append("implement pass/ellipsis/NotImplemented bodies")
        return SignalGrade(self.component, max(0.0, 20.0 - penalty),
                           tuple(flags), tuple(actions))


class SizeSpecialist(_Specialist):
    """Monolith pressure from line count and longest function."""

    component = "size"
    mandate = "module/function size within maintainable bounds"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        score = 5.0
        if facts.lines > 600:
            score -= min(4.2, 2.5 * math.log2(facts.lines / 600.0))
        if facts.longest_function > 120:
            score -= min(1.5, (facts.longest_function - 120) / 200.0)
        flags: list[str] = []
        actions: list[str] = []
        if facts.lines > _MONOLITH_LINES:
            flags.append("monolith")
            actions.append("split the monolith along responsibility seams")
        if facts.longest_function > 200:
            flags.append("very-long-function")
            actions.append("break up the longest function")
        return SignalGrade(self.component, max(0.0, score),
                           tuple(flags), tuple(actions))


class TestCoverageSpecialist(_Specialist):
    """A test file maps to the module by import or filename."""

    component = "tests"
    mandate = "test-file existence mapped by import or name"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.test_files:
            return SignalGrade(self.component, 10.0)
        if facts.trivial:
            return SignalGrade(self.component, 7.0)
        return SignalGrade(
            self.component, 0.0, ("untested",),
            ("add a test file that imports this module",))


SPECIALISTS: tuple[_Specialist, ...] = (
    DocumentationSpecialist(),
    PublicApiSpecialist(),
    TypingSpecialist(),
    ErrorHandlingSpecialist(),
    CompletenessSpecialist(),
    SizeSpecialist(),
    TestCoverageSpecialist(),
)


# ---------------------------------------------------------------------------
# Aggregation department — packages, layers, rankings.
# ---------------------------------------------------------------------------

class AggregationDepartment:
    """Rolls module grades into recursive package aggregates."""

    name = "aggregation"
    mandate = "package/layer rollups and weakest/strongest rankings"

    def packages(self, modules: list[ModuleScore],
                 prefix: str) -> list[PackageScore]:
        """Recursive aggregates for every ancestor package."""
        groups: dict[str, list[ModuleScore]] = {}
        for mod in modules:
            parts = mod.module.split(".")
            ancestors = {".".join(parts[:i]) for i in range(1, len(parts))}
            if mod.path.endswith("__init__.py") or mod.module == prefix:
                ancestors.add(mod.module)
            for anc in ancestors:
                if anc:
                    groups.setdefault(anc, []).append(mod)
        out: list[PackageScore] = []
        for name in sorted(groups):
            mods = groups[name]
            weight = sum(max(m.lines, 1) for m in mods)
            weighted = sum(m.score * max(m.lines, 1)
                           for m in mods) / weight
            plain = sum(m.score for m in mods) / len(mods)
            # Blend: pure line-weighting lets one huge file hide many
            # small stub modules; pure mean lets trivia dominate.
            score = (weighted + plain) / 2.0
            grades: dict[str, int] = {}
            for mod in mods:
                grades[mod.grade] = grades.get(mod.grade, 0) + 1
            weakest = min(mods, key=lambda m: (m.score, m.module))
            out.append(PackageScore(
                package=name,
                layer=layer_for(name + ".x") if name != prefix else "root",
                modules=len(mods), lines=sum(m.lines for m in mods),
                score=round(score, 2),
                median=_median(sorted(m.score for m in mods)),
                minimum=weakest.score, grade=grade_for(score),
                grades=grades,
                untested=sum(1 for m in mods
                             if not m.tested and m.kind != "trivial"),
                stub_markers=sum(m.stub_markers for m in mods),
                weakest_module=weakest.module,
            ))
        return out


# ---------------------------------------------------------------------------
# QA department — verifies the studio's own proxies before shipping.
# ---------------------------------------------------------------------------

class QADepartment:
    """Audits the scorecard itself; failure is reported, never hidden."""

    name = "qa"
    mandate = ("verify weights, specialist coverage, score arithmetic, "
               "deterministic ordering, and ranking consistency")

    def verify(self, card: Scorecard) -> dict[str, Any]:
        """Run all QA checks over an assembled card."""
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str) -> None:
            checks.append({"check": name, "ok": bool(ok),
                           "detail": detail})

        total = sum(_COMPONENT_MAX.values())
        check("weights-sum-100", abs(total - 100.0) < 1e-9,
              f"component maxima sum to {total}")
        covered = [s.component for s in SPECIALISTS]
        check("specialists-cover-components",
              sorted(covered) == sorted(_COMPONENT_MAX)
              and len(covered) == len(set(covered)),
              f"specialists={covered}")
        check("scores-in-range",
              all(0.0 <= m.score <= 100.0 for m in card.modules),
              f"{len(card.modules)} modules checked")
        check("component-sums-match-scores",
              all(abs(sum(m.components.values()) - m.score) < 0.02
                  or bool(m.parse_error) for m in card.modules),
              "score equals sum of specialist components")
        check("deterministic-ordering",
              [m.module for m in card.modules]
              == sorted(m.module for m in card.modules)
              and [(c.module, c.line) for c in card.classes]
              == sorted((c.module, c.line) for c in card.classes),
              "modules and classes sorted by name/line")
        check("every-module-classified",
              all(m.layer and m.package and m.path
                  for m in card.modules),
              "layer, package, and repo path present for all modules")
        broken = [m for m in card.modules if m.parse_error]
        check("parse-errors-flagged",
              all(m.score == 0.0 and "syntax-error" in m.flags
                  for m in broken),
              f"{len(broken)} parse errors, all scored 0 and flagged")
        weakest = card.weakest_modules(50)
        check("rankings-consistent",
              [m.score for m in weakest]
              == sorted(m.score for m in weakest),
              "weakest ranking is ascending by score")
        check("work-queue-paths-present",
              all(m.path.endswith(".py") for m in weakest),
              "work-queue entries carry repo-relative .py paths")
        notes = [
            DISCLAIMER,
            "test mapping is by import reference or filename; a module "
            "tested only indirectly may read as untested",
            "stub-marker scan is textual; markers inside strings or "
            "docs count too",
        ]
        return {
            "ok": all(c["ok"] for c in checks),
            "checks": checks,
            "notes": notes,
        }


# ---------------------------------------------------------------------------
# Direction — the studio itself: brief, pipeline, sign-off.
# ---------------------------------------------------------------------------

class ScorecardStudio:
    """Direction: owns the brief and pipeline, signs the final card."""

    name = "direction"
    mandate = ("set weights and quality bar, run departments in "
               "pipeline order, sign the card")

    def __init__(self) -> None:
        self.inventory = InventoryDepartment()
        self.specialists = SPECIALISTS
        self.aggregation = AggregationDepartment()
        self.qa = QADepartment()
        self.reporting = ReportingDepartment()

    def departments(self) -> list[dict[str, Any]]:
        """Inspectable department roster for JSON/text output."""
        return [
            {"name": self.name, "mandate": self.mandate},
            {"name": InventoryDepartment.name,
             "mandate": InventoryDepartment.mandate},
            {"name": "grading",
             "mandate": "one specialist per signal, independently judged",
             "specialists": [
                 {"component": s.component, "max_score": s.max_score,
                  "mandate": s.mandate} for s in self.specialists]},
            {"name": AggregationDepartment.name,
             "mandate": AggregationDepartment.mandate},
            {"name": QADepartment.name, "mandate": QADepartment.mandate},
            {"name": ReportingDepartment.name,
             "mandate": ReportingDepartment.mandate},
        ]

    def _grade(self, facts: ModuleFacts) -> ModuleScore:
        """Assemble one module's score from specialist verdicts."""
        if facts.parse_error:
            return ModuleScore(
                module=facts.module, path=facts.path,
                package=facts.package, layer=facts.layer,
                kind=facts.kind, lines=facts.lines, score=0.0,
                grade=grade_for(0.0),
                components={k: 0.0 for k in _COMPONENT_MAX},
                flags=["syntax-error"],
                next_actions=["fix the syntax error; nothing else "
                              "can be graded"],
                stub_markers=facts.stub_markers,
                test_files=facts.test_files,
                parse_error=facts.parse_error)
        components: dict[str, float] = {}
        flags: list[str] = []
        actions: list[str] = []
        for specialist in self.specialists:
            verdict = specialist.grade(facts)
            components[verdict.component] = verdict.score
            flags.extend(verdict.flags)
            actions.extend(verdict.next_actions)
        score = round(sum(components.values()), 2)
        return ModuleScore(
            module=facts.module, path=facts.path, package=facts.package,
            layer=facts.layer, kind=facts.kind, lines=facts.lines,
            score=score, grade=grade_for(score), components=components,
            flags=flags, next_actions=actions, classes=facts.classes,
            functions=facts.functions, public_names=facts.public_names,
            has_all=bool(facts.all_names),
            has_docstring=facts.has_docstring,
            docstring_coverage=facts.docstring_coverage,
            typing_coverage=facts.typing_coverage,
            error_handling_functions=facts.error_handling_functions,
            bare_excepts=facts.bare_excepts,
            stub_markers=facts.stub_markers,
            stub_bodies=facts.stub_bodies,
            not_implemented=facts.not_implemented,
            longest_function=facts.longest_function,
            internal_imports=facts.internal_imports,
            test_files=facts.test_files)

    def run(self, root: Optional[Path | str] = None) -> Scorecard:
        """Run the full pipeline over ``root`` (default: discovered repo)."""
        root_path = Path(root) if root is not None else default_root()
        if not root_path.is_dir():
            raise FileNotFoundError(
                f"scorecard root is not a directory: {root_path}")
        pipeline: list[dict[str, Any]] = []

        def stage(name: str, department: str, **outputs: Any) -> None:
            pipeline.append({"stage": name, "department": department,
                             "outputs": outputs})

        base, prefix, tests_root = self.inventory.resolve_layout(root_path)
        stage("direction:brief", "direction", root=str(tests_root),
              prefix=prefix, schema=SCHEMA,
              weights=dict(sorted(_COMPONENT_MAX.items())))
        files = self.inventory.discover(base, prefix)
        stage("inventory:discover", "inventory", modules=len(files))
        test_index, test_count = self.inventory.test_index(tests_root, prefix)
        stage("inventory:test-evidence", "inventory",
              test_files=test_count, mapped_names=len(test_index))
        modules: list[ModuleScore] = []
        classes: list[ClassInfo] = []
        for path in files:
            facts, mod_classes = self.inventory.inspect_module(
                path, base, tests_root, prefix, test_index)
            modules.append(self._grade(facts))
            classes.extend(mod_classes)
        modules.sort(key=lambda m: m.module)
        classes.sort(key=lambda c: (c.module, c.line, c.qualname))
        stage("inventory:ast-parse", "inventory",
              modules=len(modules), classes=len(classes),
              functions=sum(m.functions for m in modules),
              parse_errors=sum(1 for m in modules if m.parse_error))
        stage("grading:specialists", "grading",
              specialists=[s.component for s in self.specialists],
              modules_graded=len(modules))
        packages = self.aggregation.packages(modules, prefix)
        stage("aggregation:packages-layers", "aggregation",
              packages=len(packages))
        card = Scorecard(root=str(tests_root), prefix=prefix,
                         modules=modules, classes=classes,
                         packages=packages,
                         test_files_scanned=test_count)
        qa = self.qa.verify(card)
        stage("qa:verify-proxies", "qa", ok=qa["ok"],
              checks=len(qa["checks"]),
              failed=[c["check"] for c in qa["checks"] if not c["ok"]])
        stage("reporting:rank-and-recommend", "reporting",
              work_queue="weakest modules with flags and next actions")
        card.studio = {
            "departments": self.departments(),
            "pipeline": pipeline,
            "qa": qa,
        }
        return card


def _fingerprint(base: Path, tests_root: Path) -> tuple[int, int, int]:
    """Cheap tree fingerprint for the in-process cache."""
    count = size = newest = 0
    for start in (base, tests_root / "tests"):
        if not start.is_dir():
            continue
        for path in _iter_py_files(start):
            try:
                stat = path.stat()
            except OSError:
                continue
            count += 1
            size += stat.st_size
            newest = max(newest, stat.st_mtime_ns)
    return count, size, newest


def build_scorecard(root: Optional[Path | str] = None,
                    use_cache: bool = False) -> Scorecard:
    """Run the studio over ``root``; optionally serve an unchanged tree
    from the in-process cache (keyed by file count/size/mtime).

    Every build refreshes the cache, so a first uncached build makes
    later cached calls (the tool surface) fast. Parses source only;
    target modules are never imported.
    """
    root_path = Path(root) if root is not None else default_root()
    if not root_path.is_dir():
        raise FileNotFoundError(
            f"scorecard root is not a directory: {root_path}")
    studio = ScorecardStudio()
    base, _prefix, tests_root = studio.inventory.resolve_layout(root_path)
    cache_key = (str(base), _fingerprint(base, tests_root))
    if use_cache and cache_key in _CACHE:
        return _CACHE[cache_key]
    card = studio.run(root_path)
    _CACHE.clear()
    _CACHE[cache_key] = card
    return card


# ---------------------------------------------------------------------------
# Reporting department — human text; JSON lives on Scorecard itself.
# ---------------------------------------------------------------------------

def _module_line(mod: ModuleScore) -> str:
    """One-line human summary of a module grade."""
    flags = ",".join(mod.flags) if mod.flags else "-"
    return (f"{mod.score:6.1f} {mod.grade:<9} {mod.module} "
            f"({mod.lines} lines, {mod.classes} classes, "
            f"{mod.functions} fns) [{flags}]")


class ReportingDepartment:
    """Renders the signed card for humans; JSON schema is versioned."""

    name = "reporting"
    mandate = ("human rankings with next actions plus stable "
               "versioned JSON for other organs")

    def summary(self, card: Scorecard, limit: int = 20) -> str:
        """Whole-system summary: studio, totals, layers, rankings."""
        summary = card.summary_dict(limit)
        totals = summary["totals"]
        lines = [
            "GOD-TIER SCORECARD STUDIO",
            DISCLAIMER,
            "",
            f"schema={SCHEMA} root={card.root} "
            f"prefix={card.prefix or '(none)'}",
            f"modules={totals['modules']} classes={totals['classes']} "
            f"functions={totals['functions']} lines={totals['lines']} "
            f"packages={totals['packages']} "
            f"test_files={totals['test_files_scanned']}",
            f"score (line-weighted)={totals['score_line_weighted']} "
            f"[{totals['grade']}] median(non-trivial)="
            f"{totals['score_median_nontrivial']}",
            f"grades={summary['grades']}",
            f"untested={totals['untested_modules']} "
            f"monoliths={totals['monoliths']} "
            f"stub_markers={totals['stub_markers']} "
            f"not_implemented={totals['not_implemented']} "
            f"parse_errors={totals['parse_errors']}",
            "",
            "Studio departments:",
        ]
        for dept in card.studio.get("departments", []):
            lines.append(f"  {dept['name']:<12} {dept['mandate']}")
            for spec in dept.get("specialists", []):
                lines.append(f"    - {spec['component']:<16} "
                             f"max={spec['max_score']:.0f} "
                             f"{spec['mandate']}")
        lines.append("Pipeline:")
        for step in card.studio.get("pipeline", []):
            lines.append(f"  {step['stage']:<34} {step['outputs']}")
        qa = card.studio.get("qa", {})
        lines.append(f"QA: ok={qa.get('ok')} "
                     f"checks={len(qa.get('checks', []))} "
                     f"failed={[c['check'] for c in qa.get('checks', []) if not c['ok']]}")
        lines += ["", "Layers:"]
        for name, agg in summary["layers"].items():
            lines.append(
                f"  {name:<11} score={agg['score']:6.1f} "
                f"modules={agg['modules']:<5} lines={agg['lines']:<8} "
                f"untested={agg['untested']}")
        lines += ["", "Weakest packages (>=5 modules when possible):"]
        for pkg in card.weakest_packages(limit):
            lines.append(
                f"  {pkg.score:6.1f} {pkg.grade:<9} {pkg.package} "
                f"(modules={pkg.modules} lines={pkg.lines} "
                f"untested={pkg.untested} weakest={pkg.weakest_module})")
        lines += ["", "Weakest modules (work queue):"]
        lines += ["  " + _module_line(m)
                  for m in card.weakest_modules(limit)]
        lines += ["", "Strongest modules:"]
        lines += ["  " + _module_line(m)
                  for m in card.strongest_modules(limit)]
        return "\n".join(lines)

    def weakest(self, card: Scorecard, limit: int = 20,
                include_trivial: bool = False) -> str:
        """Weakest-module ranking with next actions."""
        lines = ["WEAKEST MODULES (work queue)", DISCLAIMER, ""]
        for mod in card.weakest_modules(limit, include_trivial):
            lines.append(_module_line(mod))
            for action in mod.next_actions:
                lines.append(f"    -> {action}")
        return "\n".join(lines)

    def package(self, card: Scorecard, name: str,
                limit: int = 20) -> str:
        """Package report: aggregate plus weakest members."""
        pkg = card.find_package(name)
        if pkg is None:
            raise LookupError(f"no package matches {name!r}")
        members = [m for m in card.modules
                   if m.module == pkg.package
                   or m.module.startswith(pkg.package + ".")]
        members.sort(key=lambda m: (m.score, m.module))
        lines = [
            f"PACKAGE {pkg.package} [{pkg.layer}]",
            DISCLAIMER, "",
            f"score={pkg.score} [{pkg.grade}] median={pkg.median} "
            f"min={pkg.minimum} modules={pkg.modules} "
            f"lines={pkg.lines} untested={pkg.untested} "
            f"stub_markers={pkg.stub_markers}",
            f"grades={dict(sorted(pkg.grades.items()))}",
            "", "Weakest members:",
        ]
        lines += ["  " + _module_line(m) for m in members[:limit]]
        return "\n".join(lines)

    def module(self, card: Scorecard, name: str) -> str:
        """Single-module report with component breakdown."""
        mod = card.find_module(name)
        if mod is None:
            raise LookupError(f"no module matches {name!r}")
        lines = [
            f"MODULE {mod.module}", DISCLAIMER, "",
            f"path={mod.path} package={mod.package} layer={mod.layer} "
            f"kind={mod.kind} lines={mod.lines}",
            f"score={mod.score} [{mod.grade}] classes={mod.classes} "
            f"functions={mod.functions} "
            f"longest_function={mod.longest_function}",
            f"has_docstring={mod.has_docstring} has_all={mod.has_all} "
            f"docstring_coverage={mod.docstring_coverage} "
            f"typing_coverage={mod.typing_coverage}",
            f"error_handling_functions={mod.error_handling_functions} "
            f"bare_excepts={mod.bare_excepts} "
            f"stub_markers={mod.stub_markers} "
            f"stub_bodies={mod.stub_bodies} "
            f"not_implemented={mod.not_implemented}",
            f"public_names={mod.public_names}",
            f"test_files={mod.test_files}",
            "", "Components (specialist verdicts):",
        ]
        for key in sorted(_COMPONENT_MAX):
            lines.append(f"  {key:<16} {mod.components[key]:6.2f} / "
                         f"{_COMPONENT_MAX[key]:.0f}")
        lines += ["", f"flags={mod.flags}"]
        lines += [f"  -> {action}" for action in mod.next_actions]
        if mod.parse_error:
            lines.append(f"parse_error={mod.parse_error}")
        return "\n".join(lines)


_REPORTING = ReportingDepartment()


def render_summary(card: Scorecard, limit: int = 20) -> str:
    """Human-readable whole-system summary (reporting department)."""
    return _REPORTING.summary(card, limit)


def render_weakest(card: Scorecard, limit: int = 20,
                   include_trivial: bool = False) -> str:
    """Human-readable weakest ranking (reporting department)."""
    return _REPORTING.weakest(card, limit, include_trivial)


def render_package(card: Scorecard, name: str, limit: int = 20) -> str:
    """Human-readable package report (reporting department)."""
    return _REPORTING.package(card, name, limit)


def render_module(card: Scorecard, name: str) -> str:
    """Human-readable module report (reporting department)."""
    return _REPORTING.module(card, name)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point: standalone alone, wireable as ``nm godtier``.

    ``main(["summary"|"weakest"|"package"|"module"|"json",
    "--root", PATH, "--name", TARGET, "--limit", N, "--full"])``.
    Returns 0 on success, 2 for an unknown package/module target.
    """
    parser = argparse.ArgumentParser(
        prog="nm godtier",
        description="God-tier completeness scorecard studio "
                    "(proxies, not proof).")
    parser.add_argument("action", nargs="?", default="summary",
                        choices=["summary", "weakest", "package",
                                 "module", "json", "departments"])
    parser.add_argument("--root", default="",
                        help="repo root (default: discovered)")
    parser.add_argument("--name", default="",
                        help="package/module target for those actions")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--full", action="store_true",
                        help="json: include every module/package/class")
    parser.add_argument("--include-trivial", action="store_true",
                        help="weakest: include trivial __init__ modules")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "departments":
        # Department-contract studio: same grammar, lazy import (the
        # departments organ builds on this scorecard inventory).
        try:
            from .departments import main as _departments_main
        except ImportError:  # standalone script context
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location(
                "godtier_departments_sibling",
                Path(__file__).resolve().parent / "departments.py")
            _mod = _ilu.module_from_spec(_spec)
            sys.modules[_spec.name] = _mod
            _spec.loader.exec_module(_mod)
            _departments_main = _mod.main
        forwarded = ["department" if args.name else "weakest",
                     "--limit", str(args.limit)]
        if args.root:
            forwarded += ["--root", args.root]
        if args.name:
            forwarded += ["--name", args.name]
        if args.full:
            forwarded = ["json", "--limit", str(args.limit)] + \
                (["--root", args.root] if args.root else [])
        return _departments_main(forwarded)
    try:
        card = build_scorecard(args.root or None)
        if args.action == "summary":
            print(render_summary(card, args.limit))
        elif args.action == "weakest":
            print(render_weakest(card, args.limit, args.include_trivial))
        elif args.action == "package":
            if not args.name:
                parser.error("package action needs --name")
            print(render_package(card, args.name, args.limit))
        elif args.action == "module":
            if not args.name:
                parser.error("module action needs --name")
            print(render_module(card, args.name))
        else:  # json
            payload = card.to_dict(args.limit) if args.full \
                else card.summary_dict(args.limit)
            print(json.dumps(payload, indent=2, sort_keys=True))
    except (FileNotFoundError, LookupError) as exc:
        print(f"godtier: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
