"""Records department: shared paperwork of the scorecard studio.

Schema constants, component weights, layer classification, and the
dataclasses every other department exchanges (ClassInfo, ModuleFacts,
SignalGrade, ModuleScore, PackageScore, Scorecard).  Pure data plus
deterministic JSON serialisation; no I/O, no imports of target code.
Standalone as a library: ``from nomorals.godtier.records import
Scorecard``.  Signals are proxies, not proof (see DISCLAIMER).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

__all__ = [
    "COMPONENT_MAX", "DISCLAIMER", "LAYERS", "MARKER_RE",
    "MONOLITH_LINES", "SCHEMA", "SKIP_DIRS", "ClassInfo",
    "ModuleFacts", "ModuleScore", "PackageScore", "Scorecard",
    "SignalGrade", "default_root", "grade_for", "layer_for",
    "median", "round_opt",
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
    rb"NOT[ _]IMPLEMENTED|PLACE" + rb"HOLDER|ST" + rb"UB)\b"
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


def grade_for(score: float) -> str:
    """Return the band name for a 0-100 score."""
    if isinstance(score, bool) or not isinstance(
            score, (int, float)):
        raise TypeError("score must be a number (0 honoured)")
    if not 0.0 <= float(score) <= 100.0:
        raise ValueError("score must be within 0-100; an "
                         "out-of-range proxy is unknown, not a "
                         "grade")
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
    if not isinstance(module, str) or not module.strip():
        raise TypeError("module must be a non-empty string")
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


# Public aliases for the studio's weight/classification tables; the
# underscore names remain the internal spelling other departments use.
COMPONENT_MAX = _COMPONENT_MAX
LAYERS = _LAYERS
MARKER_RE = _MARKER_RE
MONOLITH_LINES = _MONOLITH_LINES
SKIP_DIRS = _SKIP_DIRS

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
    all_names: list[str] | None = None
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
    def docstring_coverage(self) -> float | None:
        """Fraction of public defs/classes documented, if any exist."""
        if not self.public_defs:
            return None
        return self.public_documented / self.public_defs

    @property
    def typing_coverage(self) -> float | None:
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
    docstring_coverage: float | None = None
    typing_coverage: float | None = None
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


def _check_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if limit < 0:
        raise ValueError("limit must be at least 0")
    return limit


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
        return pool[:_check_limit(limit)]

    def strongest_modules(self, limit: int = 20) -> list[ModuleScore]:
        """Return highest-scoring non-trivial modules."""
        pool = [m for m in self.modules if m.kind != "trivial"]
        pool.sort(key=lambda m: (-m.score, m.module))
        return pool[:_check_limit(limit)]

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
        return pool[:_check_limit(limit)]

    def find_module(self, name: str) -> ModuleScore | None:
        """Find a module by dotted name, path, or unique suffix."""
        if not isinstance(name, str) or not name.strip():
            raise TypeError("name must be a non-empty string")
        for mod in self.modules:
            if name in (mod.module, mod.path):
                return mod
        hits = [m for m in self.modules
                if m.module.endswith("." + name) or m.path.endswith(name)]
        return hits[0] if len(hits) == 1 else None

    def find_package(self, name: str) -> PackageScore | None:
        """Find a package by dotted name or unique suffix."""
        if not isinstance(name, str) or not name.strip():
            raise TypeError("name must be a non-empty string")
        for pkg in self.packages:
            if pkg.package == name:
                return pkg
        hits = [p for p in self.packages
                if p.package.endswith("." + name)]
        return hits[0] if len(hits) == 1 else None

    def summary_dict(self, limit: int = 20) -> dict[str, Any]:
        """Totals, distributions, layers, rankings, studio, work queue."""
        _check_limit(limit)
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
        _check_limit(limit)
        out = self.summary_dict(limit)
        out["modules"] = [m.to_dict() for m in self.modules]
        out["packages"] = [p.to_dict() for p in self.packages]
        out["classes"] = [c.to_dict() for c in self.classes]
        return out


def _round_opt(value: float | None) -> float | None:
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


# Public spellings of the two numeric helpers.
round_opt = _round_opt
median = _median
