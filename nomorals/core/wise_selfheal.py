"""Wise self-heal across *all* of Devon — every module, every class,
every department, connected in one causal graph, healed with proof.

Wave 44 gave error intelligence wisdom per error (causal graph,
alternatives, improvisation, anticipation) but nothing fed it the
system itself, and ``selfheal`` (runtime ladder) / ``self_heal``
(source repair) / ``PredictiveHealer`` still healed in isolation.
This module is the connective tissue:

1. **The whole system in the graph.** :func:`scan_system` walks the
   package with AST only (no imports, no side effects): every
   department, module and class becomes a causal-graph node; imports
   become ``depends_on``, shared external packages become shared
   ``dependency:`` nodes, inheritance links subclass → base, classes
   share state with their module, modules with their department.
   A fingerprint cache (mtime+size) makes rescans incremental — only
   changed files reparse, and the diff (added/removed/changed) is
   reported, because Devon evolves and the map must evolve with her.
   Runtime components nobody coded a kind for register through
   :meth:`WiseSelfHealer.register_component` (open vocabulary).

2. **Identify, in context.** An error is located to its owning
   class/module/department (traceback frames, ``self`` type, context,
   exception type), placed in the graph, and answered with ranked
   root candidates, blast radius grouped by department, sibling
   errors *and* sibling modules sharing the suspected root — hunt
   the class, not the instance. Reasoning is **bounded and indexed**
   (own impact adjacency, heap walk, node caps): wave-44
   ``root_candidates`` is O(V·E) and would not survive a
   3,990-module / 7,314-class graph; this layer does.

3. **Fix / alternatives / improvise beyond what was coded.**
   Registered :class:`HealAction`\\ s (root fixes, reconfigures,
   recreations, reroutes — any kind, registered at runtime) are
   ranked by relevance to the suspected root × learned confidence ×
   predicted gain / risk. Then wave-44 alternatives, composed
   chains, synthesized tools and executable primitives. Then
   *action makers*: factories that invent a heal for a fault nobody
   coded one for, from the connected report; a synthesized action
   that verifies is kept for next time. Containment / quarantine /
   suppress / restart-loop is refused as a terminal heal unless
   paired with a root-fix plan — hiding is not healing.

4. **Verified heal, honest rollback.** Every attempt must prove its
   effect (verifier on the result and/or capability probe improving)
   — an acknowledgement is not a heal, and unverified is not
   success. A failed or regressing attempt is rolled back (rollback
   itself probed when possible) before the next route is tried.
   External / irreversible / source-editing actions need owner
   approval; safe actions proceed autonomously — protect Devon,
   never cage her. Degraded results are labelled degraded and the
   root fix still owed is named.

5. **Learn.** Action outcomes move Beta confidence, causal-edge
   weights (confirmed roots strengthen, disproven weaken), the
   error KB, and alternative/primitive stats; all persist and
   reload (system map rescans/merges on boot). Signals and error
   acceleration feed anticipation across departments, with
   pre-emptive verified action when a registered heal targets the
   node heading for failure.

Adapters bridge the older healers instead of replacing them:
:meth:`WiseSelfHealer.executor_strategy` plugs into
``SelfHealingExecutor``; :meth:`WiseSelfHealer.as_intervention`
feeds ``PredictiveHealer``; source repair enters as an
approval-gated action via :func:`source_repair_action`.
"""

from __future__ import annotations

import ast
import heapq
import inspect
import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .error_intelligence import (
    Alternative,
    AnticipatedFailure,
    Primitive,
    WiseErrorIntelligence,
    WiseReport,
    build_investigation,
)
from .logging_setup import get_logger
from .selfheal import BANNED_AS_HEAL, Intervention, RecoveryStrategy

__all__ = [
    "ClassRecord", "ModuleRecord", "SystemMap", "scan_system",
    "HealAction", "HealAttempt", "HealOutcome", "Identification",
    "WiseSelfHealer", "source_repair_action", "ROOT_FIX_KINDS",
]

_log = get_logger(__name__)

#: Action kinds that count as fixing the root (clear root_fix_owed).
ROOT_FIX_KINDS = frozenset({
    "root_fix", "fix", "repair", "recreate_state", "reconfigure",
    "source_repair", "correct_data", "fix_dependency",
})

# Failure propagation per edge kind — mirrors wave-44 _IMPACT_RULES,
# kept local so bounded reasoning never depends on a private table.
_IMPACT: dict[str, tuple[str, float]] = {
    "depends_on": ("reverse", 0.9),
    "uses": ("reverse", 0.8),
    "routes_through": ("reverse", 0.85),
    "causes": ("forward", 0.95),
    "suspected_cause": ("forward", 0.5),
    "feeds": ("forward", 0.8),
    "hosts": ("forward", 0.7),
    "shares_state_with": ("both", 0.6),
    "shares_dependency_with": ("both", 0.55),
    "co_occurs_with": ("both", 0.35),
    "mitigates": ("forward", 0.3),
    "alternative_to": ("both", 0.2),
}

_NOTABLE_METHODS = ("heal", "recover", "verify", "rollback", "probe",
                    "restart", "repair", "diagnose", "anticipate")


# ── system map: every department / module / class ────────────────────

@dataclass
class ClassRecord:
    name: str
    qualname: str
    bases: list[str] = field(default_factory=list)
    methods: int = 0
    notable_methods: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "qualname": self.qualname,
                "bases": self.bases, "methods": self.methods,
                "notable_methods": self.notable_methods}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ClassRecord":
        return cls(d["name"], d["qualname"], list(d.get("bases") or []),
                   int(d.get("methods") or 0),
                   list(d.get("notable_methods") or []))


@dataclass
class ModuleRecord:
    name: str                 # dotted, e.g. nomorals.core.selfheal
    department: str           # top-level subpackage, or package itself
    path: str                 # relative to scan root's parent
    classes: list[ClassRecord] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)    # internal dotted
    external: list[str] = field(default_factory=list)   # top-level pkgs
    functions: int = 0
    parse_error: str = ""

    @property
    def node_id(self) -> str:
        return f"module:{self.name}"

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "department": self.department,
                "path": self.path,
                "classes": [c.to_dict() for c in self.classes],
                "imports": self.imports, "external": self.external,
                "functions": self.functions,
                "parse_error": self.parse_error}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ModuleRecord":
        return cls(d["name"], d["department"], d["path"],
                   [ClassRecord.from_dict(c)
                    for c in d.get("classes") or []],
                   list(d.get("imports") or []),
                   list(d.get("external") or []),
                   int(d.get("functions") or 0),
                   d.get("parse_error") or "")


@dataclass
class SystemMap:
    root: str
    package: str
    modules: dict[str, ModuleRecord] = field(default_factory=dict)
    reparsed: int = 0
    from_cache: int = 0
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    scanned_at: float = 0.0

    @property
    def departments(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for m in self.modules.values():
            out.setdefault(m.department, []).append(m.name)
        return out

    @property
    def class_count(self) -> int:
        return sum(len(m.classes) for m in self.modules.values())

    @property
    def parse_errors(self) -> list[str]:
        return [m.name for m in self.modules.values() if m.parse_error]

    def coverage(self) -> dict[str, Any]:
        depts = self.departments
        connected = sum(1 for m in self.modules.values()
                        if m.imports or m.external or m.classes)
        return {
            "package": self.package, "root": self.root,
            "departments": len(depts),
            "department_names": sorted(depts),
            "modules": len(self.modules),
            "classes": self.class_count,
            "functions": sum(m.functions
                             for m in self.modules.values()),
            "modules_connected": connected,
            "parse_errors": self.parse_errors,
            "reparsed": self.reparsed, "from_cache": self.from_cache,
            "added": self.added, "removed": self.removed,
            "changed": self.changed,
        }


def _dotted_name(root: Path, path: Path, package: str) -> str:
    rel = path.relative_to(root)
    parts = list(rel.parts)
    parts[-1] = parts[-1][:-3]  # strip .py
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join([package, *parts]) if parts else package


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return ""


def _parse_module(path: Path, name: str, department: str,
                  rel_path: str, package: str) -> ModuleRecord:
    rec = ModuleRecord(name=name, department=department, path=rel_path)
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except Exception as exc:  # noqa: BLE001 - a broken module is data
        rec.parse_error = f"{type(exc).__name__}: {exc}"
        return rec
    is_pkg_init = path.name == "__init__.py"
    pkg_parts = name.split(".") if is_pkg_init else name.split(".")[:-1]

    def resolve_from(node: ast.ImportFrom) -> str:
        if node.level:
            base = pkg_parts[:len(pkg_parts) - (node.level - 1)] \
                if node.level > 1 else list(pkg_parts)
            parts = base + ([node.module] if node.module else [])
            return ".".join(parts)
        return node.module or ""

    # Iterative walk: classes (incl. nested / function-local), imports
    # anywhere, function count. No import execution, ever.
    stack: list[tuple[ast.AST, str]] = [(tree, "")]
    while stack:
        node, qual = stack.pop()
        if isinstance(node, ast.ClassDef):
            q = f"{qual}.{node.name}" if qual else node.name
            methods = [n.name for n in node.body
                       if isinstance(n, (ast.FunctionDef,
                                         ast.AsyncFunctionDef))]
            rec.classes.append(ClassRecord(
                name=node.name, qualname=q,
                bases=[b for b in (_base_name(x) for x in node.bases)
                       if b],
                methods=len(methods),
                notable_methods=[m for m in methods
                                 if any(k in m for k in
                                        _NOTABLE_METHODS)]))
            for child in node.body:
                stack.append((child, q))
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            rec.functions += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                _classify_import(rec, alias.name, package)
        elif isinstance(node, ast.ImportFrom):
            target = resolve_from(node)
            if target:
                if target == package or target.startswith(package + "."):
                    rec.imports.append(target)
                    # `from pkg import submodule` also links submodule.
                    for alias in node.names:
                        rec.imports.append(f"{target}.{alias.name}")
                else:
                    rec.external.append(target.split(".")[0])
        for child in ast.iter_child_nodes(node):
            stack.append((child, qual))
    rec.imports = sorted(set(rec.imports))
    rec.external = sorted(set(rec.external))
    return rec


def _classify_import(rec: ModuleRecord, dotted: str,
                     package: str) -> None:
    if dotted == package or dotted.startswith(package + "."):
        rec.imports.append(dotted)
    else:
        rec.external.append(dotted.split(".")[0])


def scan_system(root: str | Path, *, package: str | None = None,
                cache_path: str | Path | None = None,
                departments: set[str] | None = None) -> SystemMap:
    """Map every module/class under ``root`` (the package directory).

    AST-only. With ``cache_path``, unchanged files (mtime+size) are
    not reparsed and added/removed/changed modules are reported —
    a full first scan of Devon is ~4k files, rescans are incremental.
    ``departments`` restricts to named top-level subpackages (plus
    root modules) for fast partial maps; default is everything.
    """
    root = Path(root)
    package = package or root.name
    cache: dict[str, Any] = {}
    if cache_path and Path(cache_path).exists():
        try:
            cache = json.loads(Path(cache_path).read_text())
        except Exception:  # noqa: BLE001 - corrupt cache = cold scan
            cache = {}
    old_records = {k: v.get("record") for k, v in cache.items()}
    smap = SystemMap(root=str(root), package=package,
                     scanned_at=time.time())
    new_cache: dict[str, Any] = {}
    files = sorted(root.rglob("*.py"))
    for path in files:
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root)
        dept = rel.parts[0] if len(rel.parts) > 1 else package
        if departments is not None and dept not in departments \
                and len(rel.parts) > 1:
            continue
        name = _dotted_name(root, path, package)
        rel_path = f"{package}/{rel.as_posix()}"
        stat = path.stat()
        fingerprint = [stat.st_mtime_ns, stat.st_size]
        hit = cache.get(rel_path)
        if hit and hit.get("fp") == fingerprint and hit.get("record"):
            rec = ModuleRecord.from_dict(hit["record"])
            smap.from_cache += 1
        else:
            rec = _parse_module(path, name, dept, rel_path, package)
            smap.reparsed += 1
            if cache:
                if rel_path not in old_records:
                    smap.added.append(name)
                else:
                    smap.changed.append(name)
        smap.modules[name] = rec
        new_cache[rel_path] = {"fp": fingerprint,
                               "record": rec.to_dict()}
    if cache:
        for rel_path in old_records:
            if rel_path not in new_cache:
                smap.removed.append(rel_path)
    if cache_path:
        tmp = f"{cache_path}.tmp"
        Path(tmp).write_text(json.dumps(new_cache))
        os.replace(tmp, cache_path)
    return smap


# ── heal actions ─────────────────────────────────────────────────────

@dataclass
class HealAction:
    """One executable heal: apply, prove the effect, undo if wrong.

    ``kind`` is open vocabulary; containment kinds are refused as
    terminal heals without ``root_fix``. ``target`` is a graph node
    (``module:…`` / ``dependency:…`` / any runtime kind)."""
    name: str
    kind: str = "root_fix"
    apply: Callable[..., Any] | None = None
    rollback: Callable[..., Any] | None = None
    target: str = ""
    root_cause: str = ""
    root_fix: str = ""           # paired plan if containment
    predicted_delta: float = 0.5
    risk: float = 0.2
    cost: float = 1.0
    autonomy: int = 0            # 0 auto, 1 notify, 2 approval
    external: bool = False
    irreversible: bool = False
    source_edit: bool = False
    degraded: bool = False
    successes: int = 0
    failures: int = 0

    @property
    def learned_confidence(self) -> float:
        return (self.successes + 1) / (self.successes + self.failures + 2)

    @property
    def is_containment(self) -> bool:
        return self.kind in BANNED_AS_HEAL or self.kind in (
            "mute", "disable_feature", "blocklist", "skip_forever")

    @property
    def is_root_fix(self) -> bool:
        return self.kind in ROOT_FIX_KINDS

    @property
    def needs_approval(self) -> bool:
        return (self.external or self.irreversible or self.source_edit
                or self.autonomy >= 2)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "target": self.target, "root_cause": self.root_cause,
                "predicted_delta": self.predicted_delta,
                "risk": self.risk, "cost": self.cost,
                "autonomy": self.autonomy, "external": self.external,
                "irreversible": self.irreversible,
                "source_edit": self.source_edit,
                "degraded": self.degraded,
                "successes": self.successes,
                "failures": self.failures,
                "learned_confidence": round(self.learned_confidence, 4),
                "executable": self.apply is not None}


@dataclass
class HealAttempt:
    name: str
    phase: str          # primary|action|alternative|maker|preempt
    outcome: str        # verified|unverified|failed|rejected|skipped_*
    detail: str = ""
    verified: bool | None = None
    rolled_back: bool = False
    rollback_failed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "phase": self.phase,
                "outcome": self.outcome, "detail": self.detail,
                "verified": self.verified,
                "rolled_back": self.rolled_back,
                "rollback_failed": self.rollback_failed}


@dataclass
class Identification:
    """Where an error lives in the connected system, and what it
    threatens — the picture before any heal is attempted."""
    report: WiseReport
    owner_class: str = ""
    owner_module: str = ""
    owner_department: str = ""
    frame: str = ""
    blast_by_department: dict[str, list[str]] = field(
        default_factory=dict)
    sibling_modules: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"owner_class": self.owner_class,
                "owner_module": self.owner_module,
                "owner_department": self.owner_department,
                "frame": self.frame,
                "blast_by_department": self.blast_by_department,
                "sibling_modules": self.sibling_modules,
                "report": self.report.to_dict()}


@dataclass
class HealOutcome:
    success: bool
    status: str   # ok|healed|recovered|degraded|escalated|dry_run
    result: Any = None
    route_used: str = ""
    verified: bool | None = None
    degraded: bool = False
    attempts: list[HealAttempt] = field(default_factory=list)
    identification: Identification | None = None
    root_fix_owed: str | None = None  # None = inherit ident's
    learned: list[str] = field(default_factory=list)
    escalation: dict[str, Any] | None = None
    deduplicated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"success": self.success, "status": self.status,
                "route_used": self.route_used,
                "verified": self.verified, "degraded": self.degraded,
                "attempts": [a.to_dict() for a in self.attempts],
                "root_fix_owed": self.root_fix_owed or "",
                "learned": self.learned,
                "identification": self.identification.to_dict()
                if self.identification else None,
                "escalation": self.escalation,
                "deduplicated": self.deduplicated}


def source_repair_action(name: str, heal_fn: Callable[..., Any], *,
                         target: str = "",
                         rollback: Callable[..., Any] | None = None,
                         ) -> HealAction:
    """Wrap ``self_heal.heal_one``-style source repair as an action.
    Source edits always need owner approval — sovereignty, not a cage:
    safe runtime heals still proceed without asking."""
    return HealAction(name=name, kind="source_repair", apply=heal_fn,
                      rollback=rollback, target=target, autonomy=2,
                      source_edit=True, risk=0.4,
                      root_cause="broken source at owning module")


def _call(fn: Callable[..., Any], ctx: dict[str, Any]) -> Any:
    """Call with ctx if the callable accepts an argument."""
    try:
        params = [p for p in inspect.signature(fn).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY,
                                p.POSITIONAL_OR_KEYWORD,
                                p.VAR_POSITIONAL)]
    except (TypeError, ValueError):
        params = []
    return fn(ctx) if params else fn()


# ── the wise self-healer ─────────────────────────────────────────────

class WiseSelfHealer:
    """Error intelligence + self-heal over the whole connected system."""

    def __init__(self, wise: WiseErrorIntelligence | None = None, *,
                 clock: Callable[[], float] = time.time,
                 max_autonomy: int = 1) -> None:
        self.wise = wise or WiseErrorIntelligence(clock=clock)
        self.graph = self.wise.graph
        self._clock = clock
        self.max_autonomy = max_autonomy
        self._lock = threading.RLock()
        self.system_map: SystemMap | None = None
        self.actions: dict[str, HealAction] = {}
        self.action_makers: dict[str, Callable[..., Any]] = {}
        self.history: list[HealOutcome] = []
        self._adj_cache: tuple[Any, dict, dict] | None = None
        self._inflight: dict[str, dict[str, Any]] = {}

    # -- registries (open: never limited to what was coded) -------------
    def register_action(self, action: HealAction) -> HealAction:
        with self._lock:
            self.actions[action.name] = action
            if action.target:
                self.graph.link(f"action:{action.name}", "mitigates",
                                action.target, strength=0.6,
                                src_kind="action",
                                evidence=action.kind)
            return action

    def register_action_maker(self, name: str,
                              maker: Callable[..., Any]) -> None:
        """A maker invents a HealAction from the connected report for
        a fault nobody coded a heal for. Verified inventions are kept."""
        with self._lock:
            self.action_makers[name] = maker

    def register_alternative(self, alt: Alternative) -> Alternative:
        return self.wise.register_alternative(alt)

    def register_primitive(self, prim: Primitive) -> Primitive:
        return self.wise.register_primitive(prim)

    def register_tool_maker(self, name: str,
                            maker: Callable[..., Any]) -> None:
        self.wise.register_tool_maker(name, maker)

    def register_component(self, node_id: str, kind: str = "thing", *,
                           depends_on: list[str] | None = None,
                           provides: list[str] | None = None,
                           department: str = "",
                           **attrs: Any) -> str:
        """A runtime component/department nobody coded: joins the
        graph immediately, blast/siblings/anticipation included."""
        self.graph.add_node(node_id, kind, **attrs)
        for dep in depends_on or []:
            self.graph.link(node_id, "depends_on", dep, strength=0.8,
                            evidence="runtime-registered component")
        for cap in provides or []:
            self.graph.link(node_id, "provides", f"capability:{cap}",
                            strength=0.8)
        if department:
            dept_node = f"department:{department}"
            self.graph.add_node(dept_node, "department",
                                label=department)
            self.graph.link(node_id, "shares_state_with", dept_node,
                            strength=0.6)
        self._adj_cache = None
        return node_id

    # -- build the connected system --------------------------------------
    def scan(self, root: str | Path, **kw: Any) -> dict[str, Any]:
        """Scan + wire every department/module/class into the graph."""
        smap = scan_system(root, **kw)
        self.system_map = smap
        self._wire_map(smap)
        return self.coverage()

    def _wire_map(self, smap: SystemMap) -> None:
        g = self.graph
        class_by_name: dict[str, list[str]] = {}
        for mod in smap.modules.values():
            for cls in mod.classes:
                class_by_name.setdefault(cls.name, []).append(
                    f"class:{mod.name}.{cls.qualname}")
        for mod in smap.modules.values():
            dept_node = f"department:{mod.department}"
            g.add_node(dept_node, "department", label=mod.department)
            g.add_node(mod.node_id, "module", label=mod.name,
                       department=mod.department, path=mod.path,
                       parse_error=mod.parse_error)
            g.link(mod.node_id, "shares_state_with", dept_node,
                   strength=0.6, evidence="module in department")
            for imp in mod.imports:
                # Longest known-module prefix (from pkg import sub).
                target = imp
                while target and target not in smap.modules:
                    target = target.rpartition(".")[0]
                if target and target != mod.name:
                    g.link(mod.node_id, "depends_on",
                           f"module:{target}", strength=0.8,
                           evidence="import")
            for ext in mod.external:
                stdlib = ext in sys.stdlib_module_names
                g.link(mod.node_id, "depends_on",
                       f"dependency:{ext}",
                       strength=0.35 if stdlib else 0.7,
                       evidence="stdlib import" if stdlib
                       else "external import")
            for cls in mod.classes:
                node = f"class:{mod.name}.{cls.qualname}"
                g.add_node(node, "class", label=cls.qualname,
                           department=mod.department, module=mod.name,
                           methods=cls.methods,
                           notable_methods=cls.notable_methods)
                g.link(node, "shares_state_with", mod.node_id,
                       strength=0.7, evidence="class in module")
                for base in cls.bases:
                    candidates = class_by_name.get(base) or []
                    # Prefer same-module / same-department base.
                    pick = next(
                        (c for c in candidates
                         if c.startswith(f"class:{mod.name}.")),
                        candidates[0] if len(candidates) == 1 else "")
                    if pick and pick != node:
                        g.link(node, "depends_on", pick, strength=0.85,
                               evidence=f"inherits {base}")
        self._adj_cache = None

    def coverage(self) -> dict[str, Any]:
        cov = self.system_map.coverage() if self.system_map else {}
        cov.update({
            "graph_nodes": len(self.graph.nodes),
            "graph_edges": len(self.graph.edges),
            "actions": len(self.actions),
            "alternatives": len(self.wise.alternatives),
            "primitives": len(self.wise.primitives),
            "action_makers": len(self.action_makers),
            "heals_attempted": len(self.history),
            "heals_verified": sum(1 for h in self.history
                                  if h.success and h.verified),
        })
        return cov

    # -- bounded indexed reasoning over the big graph --------------------
    def _adjacency(self) -> tuple[dict, dict]:
        edges = self.graph.edges
        key = (len(edges),
               sum(e.successes + e.failures for e in edges.values()))
        if self._adj_cache and self._adj_cache[0] == key:
            return self._adj_cache[1], self._adj_cache[2]
        fwd: dict[str, list[tuple[str, float, str]]] = {}
        rev: dict[str, list[tuple[str, float, str]]] = {}
        for e in edges.values():
            rule = _IMPACT.get(e.kind)
            if rule is None:
                continue
            direction, factor = rule
            w = e.effective_weight * factor
            if direction in ("forward", "both"):
                fwd.setdefault(e.src, []).append((e.dst, w, e.kind))
                rev.setdefault(e.dst, []).append((e.src, w, e.kind))
            if direction in ("reverse", "both"):
                fwd.setdefault(e.dst, []).append((e.src, w, e.kind))
                rev.setdefault(e.src, []).append((e.dst, w, e.kind))
        self._adj_cache = (key, fwd, rev)
        return fwd, rev

    def blast(self, node_id: str, *, max_nodes: int = 200,
              min_risk: float = 0.05) -> list[dict[str, Any]]:
        """Risk-decayed downstream impact, bounded, path-explained."""
        fwd, _ = self._adjacency()
        best: dict[str, tuple[float, list[str]]] = {node_id: (1.0,
                                                             [node_id])}
        heap = [(-1.0, node_id)]
        while heap and len(best) <= max_nodes:
            neg, cur = heapq.heappop(heap)
            risk, path = best[cur]
            if -neg > risk + 1e-9:
                continue
            for dst, w, _kind in fwd.get(cur, []):
                r = risk * w
                if r < min_risk:
                    continue
                if dst not in best or r > best[dst][0]:
                    if dst not in best and len(best) >= max_nodes:
                        continue
                    best[dst] = (r, path + [dst])
                    heapq.heappush(heap, (-r, dst))
        out = [{"node_id": nid,
                "kind": (self.graph.nodes[nid].kind
                         if nid in self.graph.nodes else "thing"),
                "department": (self.graph.nodes[nid].attrs.get(
                    "department", "")
                    if nid in self.graph.nodes else ""),
                "risk": round(risk, 4), "path": path}
               for nid, (risk, path) in best.items() if nid != node_id]
        return sorted(out, key=lambda d: -d["risk"])

    def roots(self, error_node_id: str, *, limit: int = 8,
              max_nodes: int = 500) -> list[dict[str, Any]]:
        """Ranked suspected roots via reverse impact walk (bounded)."""
        _, rev = self._adjacency()
        targets = {error_node_id} | {
            dst for (src, kind, dst) in self.graph.edges
            if src == error_node_id and kind in ("occurred_in",)}
        best: dict[str, tuple[float, list[str]]] = {
            t: (1.0, [t]) for t in targets}
        heap = [(-1.0, t) for t in targets]
        while heap and len(best) <= max_nodes:
            neg, cur = heapq.heappop(heap)
            risk, path = best[cur]
            if -neg > risk + 1e-9:
                continue
            for src, w, _kind in rev.get(cur, []):
                r = risk * w
                if r < 0.03:
                    continue
                if src not in best or r > best[src][0]:
                    if src not in best and len(best) >= max_nodes:
                        continue
                    best[src] = (r, [src] + path)
                    heapq.heappush(heap, (-r, src))
        now = self._clock()
        scored = []
        for nid, (weight, path) in best.items():
            node = self.graph.nodes.get(nid)
            if node is None or node.kind == "error" \
                    or nid in targets:
                continue
            history = 1.0 + 0.3 * min(node.error_count, 10)
            recency = 1.0
            if node.error_times:
                age_h = max(0.0, (now - node.error_times[-1]) / 3600)
                recency = 1.0 + 0.5 / (1.0 + age_h)
            scored.append({
                "node_id": nid, "kind": node.kind,
                "department": node.attrs.get("department", ""),
                "score": round(weight * history * recency, 4),
                "path": path, "error_count": node.error_count,
                "why": (f"impacts the error via "
                        f"{' -> '.join(path)}; "
                        f"{node.error_count} prior errors here")})
        return sorted(scored, key=lambda d: -d["score"])[:limit]

    def siblings(self, error_node_id: str) -> list[dict[str, Any]]:
        mine = self.graph._neighbours(error_node_id)
        out = []
        for node in self.graph.nodes.values():
            if node.kind != "error" or node.id == error_node_id:
                continue
            shared = {s for s in mine & self.graph._neighbours(node.id)
                      if not s.startswith("error:")}
            if shared:
                out.append({"node_id": node.id, "label": node.label,
                            "shared_ancestors": sorted(shared),
                            "error_count": node.error_count})
        return sorted(out, key=lambda d: -len(d["shared_ancestors"]))

    def sibling_modules(self, module_name: str, *,
                        limit: int = 12) -> list[dict[str, Any]]:
        """Modules sharing a dependency/import with this one — the
        family a root fix must also close, across departments."""
        if not self.system_map or module_name not in \
                self.system_map.modules:
            return []
        mine = self.system_map.modules[module_name]
        my_deps = set(mine.imports) | {f"ext:{e}" for e in mine.external}
        out = []
        for mod in self.system_map.modules.values():
            if mod.name == module_name:
                continue
            theirs = set(mod.imports) | {f"ext:{e}"
                                         for e in mod.external}
            shared = my_deps & theirs
            if shared:
                out.append({"module": mod.name,
                            "department": mod.department,
                            "shared": sorted(shared)[:6]})
        return sorted(out, key=lambda d: -len(d["shared"]))[:limit]

    # -- identify ---------------------------------------------------------
    def _locate(self, exc: BaseException,
                context: dict[str, Any]) -> tuple[str, str, str, str]:
        """(class_node, module_name, department, frame) for an error."""
        smap = self.system_map
        module_name = str(context.get("module") or "")
        class_node = ""
        frame_desc = ""
        # Traceback: innermost frame that maps to a scanned module.
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            frames.append(tb)
            tb = tb.tb_next
        path_index = {}
        if smap:
            path_index = {m.path: m.name for m in smap.modules.values()}
        for frame_tb in reversed(frames):
            code = frame_tb.tb_frame.f_code
            filename = code.co_filename.replace(os.sep, "/")
            matched = ""
            for suffix, mod_name in path_index.items():
                if filename.endswith("/" + suffix) or \
                        filename == suffix:
                    matched = mod_name
                    break
            self_obj = frame_tb.tb_frame.f_locals.get("self")
            if matched or self_obj is not None:
                frame_desc = (f"{filename}:{frame_tb.tb_lineno} "
                              f"in {code.co_name}")
                if matched and not module_name:
                    module_name = matched
                if self_obj is not None:
                    cls = type(self_obj)
                    candidate = (f"class:{cls.__module__}."
                                 f"{cls.__qualname__}")
                    if candidate in self.graph.nodes:
                        class_node = candidate
                        module_name = module_name or cls.__module__
                if module_name:
                    break
        ctx_class = str(context.get("class") or
                        context.get("qualname") or "")
        if ctx_class and not class_node:
            candidate = ctx_class if ctx_class.startswith("class:") \
                else f"class:{module_name}.{ctx_class}" \
                if module_name else ""
            if candidate in self.graph.nodes:
                class_node = candidate
        if not class_node:
            exc_node = (f"class:{type(exc).__module__}."
                        f"{type(exc).__qualname__}")
            if exc_node in self.graph.nodes:
                class_node = exc_node
                module_name = module_name or type(exc).__module__
        department = str(context.get("department") or
                         context.get("subsystem") or "")
        if smap and module_name in smap.modules:
            department = smap.modules[module_name].department
        elif class_node in self.graph.nodes:
            department = self.graph.nodes[class_node].attrs.get(
                "department", department)
        return class_node, module_name, department, frame_desc

    def identify(self, exc: Exception, *,
                 context: dict[str, Any] | None = None,
                 capability: str = "") -> Identification:
        """Place the error in the whole system: owner, roots, blast
        by department, siblings, alternatives, improvised plans."""
        context = dict(context or {})
        if capability:
            context.setdefault("capability", capability)
        class_node, module_name, department, frame = self._locate(
            exc, context)
        if department:
            context.setdefault("subsystem", department)
        analysis = self.wise.ei.analyze(exc, context=context)
        err_node = self.graph.ingest_error(
            analysis.fingerprint, analysis.exception_type,
            analysis.exception_message, context=context)
        now = self._clock()
        for node_id, strength in ((class_node, 0.55),
                                  (f"module:{module_name}"
                                   if module_name else "", 0.5),
                                  (f"department:{department}"
                                   if department else "", 0.3)):
            if node_id and node_id in self.graph.nodes:
                self.graph.link(node_id, "suspected_cause", err_node,
                                strength=strength,
                                evidence=f"{analysis.exception_type} "
                                         "located here")
                self.graph.link(err_node, "occurred_in", node_id,
                                strength=0.9)
                self.graph.nodes[node_id].error_times.append(now)
        self._adj_cache = None
        plan = build_investigation(
            exc, context=context, chained=analysis.chained,
            group_count=analysis.group_count)
        roots = self.roots(err_node)
        anchor = roots[0]["node_id"] if roots else err_node
        blast = self.blast(anchor)
        # Merge the owner module's own downstream: a dependency root
        # alone only reaches the operation, but the owner failing is
        # what takes sibling departments down with it.
        if module_name:
            seen = {b["node_id"]: b for b in blast}
            for b in self.blast(f"module:{module_name}"):
                if b["node_id"] not in seen or \
                        b["risk"] > seen[b["node_id"]]["risk"]:
                    seen[b["node_id"]] = b
            blast = sorted(seen.values(), key=lambda d: -d["risk"])
        ranked, rejected = ([], [])
        if capability:
            ranked, rejected = self.wise.plan_alternatives(
                capability, context=context)
        report = WiseReport(
            analysis=analysis, error_node_id=err_node,
            root_candidates=roots, siblings=self.siblings(err_node),
            blast_radius=blast, anticipated=self.anticipate(),
            alternatives=ranked, rejected_alternatives=rejected,
            improvised=self.wise.improvise(plan, roots),
            investigation=plan)
        by_dept: dict[str, list[str]] = {}
        for b in blast:
            dept = b.get("department") or (
                b["node_id"].split(":", 1)[1]
                if b["kind"] == "department" else "")
            if not dept and self.system_map and \
                    b["node_id"].startswith(("module:", "class:")):
                mod_name = b["node_id"].split(":", 1)[1]
                while mod_name and \
                        mod_name not in self.system_map.modules:
                    mod_name = mod_name.rpartition(".")[0]
                if mod_name:
                    dept = self.system_map.modules[mod_name].department
            if dept:
                by_dept.setdefault(dept, []).append(b["node_id"])
        return Identification(
            report=report, owner_class=class_node,
            owner_module=module_name, owner_department=department,
            frame=frame, blast_by_department=by_dept,
            sibling_modules=self.sibling_modules(module_name)
            if module_name else [])

    # -- anticipation across departments ----------------------------------
    def record_signal(self, node: str, name: str, value: float, *,
                      threshold: float | None = None,
                      direction: str = "above") -> str:
        """Feed a health signal by module/department/node id."""
        node_id = self._resolve_node(node)
        self.graph.record_signal(node_id, name, value,
                                 threshold=threshold,
                                 direction=direction)
        return node_id

    def _resolve_node(self, node: str) -> str:
        if node in self.graph.nodes or ":" in node:
            return node
        for prefix in ("module", "department", "dependency", "class"):
            candidate = f"{prefix}:{node}"
            if candidate in self.graph.nodes:
                return candidate
        return node

    def anticipate(self, *, horizon_seconds: float = 86400.0,
                   ) -> list[AnticipatedFailure]:
        """Predict before it fires — only nodes carrying signals or
        error history are examined, blast is bounded, so this stays
        fast on the all-modules graph."""
        from .selfheal import predict_drift
        now = self._clock()
        out: list[AnticipatedFailure] = []
        for node in list(self.graph.nodes.values()):
            if node.kind == "error":
                continue
            if not node.signals and len(node.error_times) < 4:
                continue
            evidence: list[str] = []
            risk, eta = 0.0, None
            thresholds = node.attrs.get("signal_thresholds") or {}
            for name, samples in node.signals.items():
                if len(samples) < 3 or name not in thresholds:
                    continue
                spec = thresholds[name]
                # predict_drift is rising-to-threshold; invert for
                # falling signals (headroom draining).
                if spec["direction"] == "above":
                    fc = predict_drift(name, samples, spec["threshold"],
                                       horizon_s=horizon_seconds)
                else:
                    fc = predict_drift(
                        name, [(t, -v) for t, v in samples],
                        -spec["threshold"], horizon_s=horizon_seconds)
                if fc.eta_s is not None and fc.eta_s <= horizon_seconds \
                        and fc.confidence >= 0.55:
                    eta = fc.eta_s if eta is None else min(eta, fc.eta_s)
                    risk = max(risk, 0.9 * (1 - fc.eta_s
                                            / (horizon_seconds * 1.5)))
                    evidence.append(
                        f"signal {name}={samples[-1][1]:g} heading for "
                        f"{spec['threshold']:g} (eta {fc.eta_s:.0f}s, "
                        f"confidence {fc.confidence:.2f})")
            times = sorted(node.error_times)
            if len(times) >= 4:
                gaps = [b - a for a, b in zip(times, times[1:])]
                half = max(1, len(gaps) // 2)
                early = sorted(gaps[:half])[half // 2]
                late = sorted(gaps[half:])[len(gaps[half:]) // 2]
                if late < early / 2 and \
                        now - times[0] <= horizon_seconds * 2:
                    risk = max(risk, min(0.85, 0.35 + 0.08 * len(times)))
                    evidence.append(
                        f"errors accelerating: gap {early:.0f}s -> "
                        f"{late:.0f}s over {len(times)} errors")
            if risk < 0.2:
                continue
            affected = [b["node_id"] for b in self.blast(node.id)[:8]]
            preemptive = [a.name for a in self.actions.values()
                          if a.target == node.id and not a.is_containment]
            out.append(AnticipatedFailure(
                node_id=node.id,
                prediction=(f"{node.id} is heading for failure; "
                            f"{len(affected)} connected nodes would "
                            "feel it"),
                risk=min(0.99, risk + 0.02 * len(affected)),
                eta_seconds=eta, evidence=evidence, affected=affected,
                preemptive_fix=(
                    f"root-fix {node.id} before it fires "
                    f"({'; '.join(evidence)}); pre-warm alternatives "
                    f"for: {', '.join(affected[:4]) or 'dependents'}"
                    + (f"; registered pre-emptive heal: "
                       f"{', '.join(preemptive)}" if preemptive
                       else ""))))
        return sorted(out, key=lambda a: -a.risk)

    def preempt(self, *, verifier: Callable[[Any], bool] | None = None,
                capability_probe: Callable[[], float] | None = None,
                approve: Callable[[str, Any], bool] | None = None,
                min_risk: float = 0.5) -> list[HealOutcome]:
        """Act on anticipation: verified pre-emptive heal for nodes
        heading for failure, before they fire. Same approval /
        verification / rollback discipline as :meth:`heal`."""
        outcomes = []
        for pred in self.anticipate():
            if pred.risk < min_risk:
                continue
            actions = [a for a in self.actions.values()
                       if a.target == pred.node_id]
            if not actions:
                continue
            outcomes.append(self.heal(
                RuntimeError(f"anticipated failure: {pred.prediction}"),
                actions=actions, verifier=verifier,
                capability_probe=capability_probe, approve=approve,
                context={"operation": "preempt",
                         "dependency": pred.node_id.split(":", 1)[-1]}))
        return outcomes

    # -- plan -------------------------------------------------------------
    def plan_actions(self, ident: Identification | None = None, *,
                     actions: list[HealAction] | None = None,
                     approve: Callable[[str, Any], bool] | None = None,
                     ) -> tuple[list[HealAction], list[dict[str, str]]]:
        """Rank heals: root relevance × learned confidence × gain /
        risk. Containment without a root-fix plan is refused, with
        the reason kept; approval-gated actions are refused here
        (not silently attempted) when no approval is given."""
        pool = actions if actions is not None else \
            list(self.actions.values())
        root_scores: dict[str, float] = {}
        owner_nodes: set[str] = set()
        if ident is not None:
            root_scores = {r["node_id"]: r["score"]
                           for r in ident.report.root_candidates}
            owner_nodes = {n for n in (ident.owner_class,
                                       f"module:{ident.owner_module}"
                                       if ident.owner_module else "",
                                       f"department:"
                                       f"{ident.owner_department}"
                                       if ident.owner_department else "")
                           if n}
        ranked, refused = [], []
        for act in pool:
            if act.is_containment and not act.root_fix:
                refused.append({
                    "name": act.name,
                    "reason": f"{act.kind} is containment, not "
                              "healing; fix the root cause instead"})
                continue
            if act.apply is None:
                refused.append({"name": act.name,
                                "reason": "plan-only, no apply callable"})
                continue
            if act.needs_approval or act.autonomy > self.max_autonomy:
                if not (approve and approve(act.name, act)):
                    refused.append({
                        "name": act.name,
                        "reason": "skipped_needs_owner_approval: "
                                  "external/irreversible/source-edit "
                                  "or beyond autonomy seam"})
                    continue
            relevance = 1.0
            if act.target:
                relevance += 2.0 * root_scores.get(act.target, 0.0)
                if act.target in owner_nodes:
                    relevance += 1.0
            # Learned confidence bites hard: a repeatedly-failing
            # shiny action must fall behind a proven one.
            score = (relevance * act.predicted_delta
                     * (0.15 + 0.85 * act.learned_confidence ** 2)
                     / max(0.05, act.cost) - 0.5 * act.risk)
            if act.is_root_fix:
                score *= 1.15  # root fixes beat reroutes, all else equal
            if act.degraded:
                score *= 0.6
            act._score = score  # type: ignore[attr-defined]
            ranked.append(act)
        ranked.sort(key=lambda a: -getattr(a, "_score", 0.0))
        return ranked, refused

    # -- heal ---------------------------------------------------------------
    def heal(self, exc: Exception | None = None, *,
             primary: Callable[[], Any] | None = None,
             capability: str = "",
             actions: list[HealAction] | None = None,
             verifier: Callable[[Any], bool] | None = None,
             capability_probe: Callable[[], float] | None = None,
             capability_target: float | None = None,
             approve: Callable[[str, Any], bool] | None = None,
             context: dict[str, Any] | None = None,
             dry_run: bool = False,
             allow_unverified: bool = False,
             max_attempts: int = 12,
             deadline_s: float | None = None) -> HealOutcome:
        """Fight for the verified effect, in order: primary →
        ranked heal actions (apply → verify → rollback if wrong) →
        alternative routes / composed chains / synthesized tools /
        improvised primitives → invented actions from makers.
        Total failure escalates with the full connected picture."""
        context = dict(context or {})
        key = capability or str(context.get("operation") or "") or \
            (type(exc).__name__ if exc else "heal")
        fingerprint = ""
        if exc is not None:
            fingerprint = self.wise.ei.analyze(
                exc, context=context).fingerprint
        # Single-flight: concurrent heals of the same fault share one
        # execution — no heal storms, no duplicate effects.
        with self._lock:
            slot = self._inflight.get(key)
            if slot is not None and slot["fingerprint"] == fingerprint \
                    and fingerprint:
                wait_event = slot["done"]
                owner = False
            else:
                slot = {"fingerprint": fingerprint,
                        "done": threading.Event(), "outcome": None}
                self._inflight[key] = slot
                wait_event = slot["done"]
                owner = True
        if not owner:
            wait_event.wait(timeout=deadline_s)
            shared = slot.get("outcome")
            if shared is not None:
                import copy
                dup = copy.copy(shared)
                dup.deduplicated = True
                return dup
        try:
            outcome = self._heal_inner(
                exc, primary=primary, capability=capability,
                actions=actions, verifier=verifier,
                capability_probe=capability_probe,
                capability_target=capability_target, approve=approve,
                context=context, dry_run=dry_run,
                allow_unverified=allow_unverified,
                max_attempts=max_attempts, deadline_s=deadline_s)
            slot["outcome"] = outcome
            return outcome
        finally:
            with self._lock:
                if self._inflight.get(key) is slot:
                    del self._inflight[key]
            wait_event.set()

    def _verify_effect(self, result: Any,
                       verifier: Callable[[Any], bool] | None,
                       probe: Callable[[], float] | None,
                       before: float | None,
                       target: float | None) -> tuple[bool | None, str]:
        """(verified, note). None = no way to verify was supplied."""
        notes = []
        verified: bool | None = None
        if verifier is not None:
            try:
                verified = bool(verifier(result))
                notes.append("verifier confirmed effect" if verified
                             else "effect not observed — ack not "
                                  "trusted")
            except Exception as exc:  # noqa: BLE001
                return False, f"verifier raised {type(exc).__name__}: {exc}"
        if probe is not None:
            try:
                after = float(probe())
            except Exception as exc:  # noqa: BLE001
                return False, f"capability probe raised: {exc}"
            if target is not None:
                probe_ok = after >= target
                notes.append(f"capability {after:.2f} vs target "
                             f"{target:.2f}")
            elif before is not None:
                probe_ok = after > before
                notes.append(f"capability {before:.2f} -> {after:.2f}")
            else:
                probe_ok = after > 0
                notes.append(f"capability {after:.2f}")
            verified = probe_ok if verified is None \
                else (verified and probe_ok)
        return verified, "; ".join(notes)

    def _probe_value(self, probe: Callable[[], float] | None,
                     ) -> float | None:
        if probe is None:
            return None
        try:
            return float(probe())
        except Exception:  # noqa: BLE001 - broken probe is data
            return None

    def _heal_inner(self, exc, *, primary, capability, actions,
                    verifier, capability_probe, capability_target,
                    approve, context, dry_run, allow_unverified,
                    max_attempts, deadline_s) -> HealOutcome:
        started = time.monotonic()
        attempts: list[HealAttempt] = []
        learned: list[str] = []
        ident: Identification | None = None
        root_fix_owed = ""
        budget = {"left": max_attempts}

        def over_budget() -> bool:
            if budget["left"] <= 0:
                return True
            return deadline_s is not None and \
                time.monotonic() - started > deadline_s

        def finish(outcome: HealOutcome) -> HealOutcome:
            outcome.attempts = attempts
            outcome.identification = ident
            outcome.learned = learned
            if outcome.root_fix_owed is None:
                outcome.root_fix_owed = root_fix_owed
            with self._lock:
                self.history.append(outcome)
            return outcome

        # Phase 0: primary.
        primary_exc = exc
        if primary is not None and not dry_run:
            budget["left"] -= 1
            before = self._probe_value(capability_probe)
            try:
                result = primary()
            except Exception as pexc:  # noqa: BLE001 - the point
                primary_exc = pexc
                attempts.append(HealAttempt(
                    "primary", "primary", "failed",
                    f"{type(pexc).__name__}: {pexc}"))
            else:
                verified, note = self._verify_effect(
                    result, verifier, capability_probe, before,
                    capability_target)
                if verified or (verified is None and allow_unverified):
                    attempts.append(HealAttempt(
                        "primary", "primary",
                        "verified" if verified else "unverified", note,
                        verified=verified))
                    return finish(HealOutcome(
                        True, "ok", result=result, route_used="primary",
                        verified=verified))
                attempts.append(HealAttempt(
                    "primary", "primary", "unverified",
                    note or "no verifier/probe supplied; unverified "
                            "is not success", verified=False))

        # Identify in the connected system.
        if primary_exc is not None:
            ident = self.identify(primary_exc, context=context,
                                  capability=capability)
            if ident.report.root_candidates:
                top = ident.report.root_candidates[0]
                root_fix_owed = (f"root-fix {top['node_id']}: "
                                 f"{top['why']}")
            else:
                root_fix_owed = (
                    "root-fix the cause of "
                    f"{type(primary_exc).__name__} at "
                    f"{ident.owner_module or capability or 'owner'} "
                    "(no ranked root candidate yet)")
        elif capability:
            root_fix_owed = f"no primary route for {capability}"

        ranked, refused = self.plan_actions(ident, actions=actions,
                                            approve=approve)
        for rej in refused:
            outcome_kind = "skipped_needs_owner_approval" \
                if "approval" in rej["reason"] else "rejected"
            attempts.append(HealAttempt(rej["name"], "action",
                                        outcome_kind, rej["reason"]))
        if dry_run:
            return finish(HealOutcome(
                False, "dry_run",
                escalation={
                    "plan": [a.name for a in ranked],
                    "refused": refused,
                    "alternatives": [a.name for a in
                                     (ident.report.alternatives
                                      if ident else [])],
                    "improvised": [s.to_dict() for s in
                                   (ident.report.improvised
                                    if ident else [])],
                    "note": "dry run: nothing applied"}))

        # Phase 1: ranked heal actions, verified, rolled back if wrong.
        def try_action(act: HealAction, phase: str) -> HealOutcome | None:
            if over_budget():
                attempts.append(HealAttempt(
                    act.name, phase, "skipped_budget",
                    "attempt/deadline budget exhausted"))
                return None
            budget["left"] -= 1
            before = self._probe_value(capability_probe)
            attempt = HealAttempt(act.name, phase, "failed")
            result: Any = None
            apply_error = ""
            try:
                assert act.apply is not None
                result = _call(act.apply, context)
            except Exception as aexc:  # noqa: BLE001
                apply_error = f"{type(aexc).__name__}: {aexc}"
            if apply_error:
                attempt.detail = f"apply raised {apply_error}"
                verified = False
            else:
                verified, note = self._verify_effect(
                    result, verifier, capability_probe, before,
                    capability_target)
                attempt.detail = note
                if verified is None and allow_unverified:
                    verified = True
                    attempt.detail = "unverified accepted by caller"
                elif verified is None:
                    verified = False
                    attempt.detail = ("no verifier/probe supplied; "
                                      "unverified heal rolled back")
            attempt.verified = bool(verified)
            self._learn_action(act, bool(verified), ident, learned)
            if verified:
                attempt.outcome = "verified"
                attempts.append(attempt)
                status = "degraded" if act.degraded else "healed"
                owed = act.root_fix if act.is_containment else \
                    ("" if act.is_root_fix else root_fix_owed)
                return finish(HealOutcome(
                    True, status, result=result, route_used=act.name,
                    verified=True, degraded=act.degraded,
                    root_fix_owed=owed))
            # Wrong or unproven: roll back before trying anything else.
            attempt.outcome = "unverified" if not apply_error \
                and "unverified" in attempt.detail else "failed"
            if act.rollback is not None:
                try:
                    _call(act.rollback, context)
                    attempt.rolled_back = True
                    after_rb = self._probe_value(capability_probe)
                    if before is not None and after_rb is not None:
                        attempt.detail += (
                            f"; rolled back, capability "
                            f"{after_rb:.2f} (was {before:.2f})")
                    else:
                        attempt.detail += "; rolled back"
                except Exception as rexc:  # noqa: BLE001
                    attempt.rollback_failed = True
                    attempt.detail += (f"; ROLLBACK FAILED "
                                       f"{type(rexc).__name__}: {rexc}")
                    _log.error("wise_selfheal: rollback of %s failed: %s",
                               act.name, rexc)
            attempts.append(attempt)
            return None

        for act in ranked:
            got = try_action(act, "action")
            if got is not None:
                return got

        # Phase 2: wave-44 alternatives / chains / synthesized tools /
        # improvised primitives, verified by the same effect probe.
        if capability and not over_budget():
            def wise_verifier(result: Any) -> bool:
                if verifier is None and capability_probe is None:
                    return allow_unverified
                v, _ = self._verify_effect(
                    result, verifier, capability_probe,
                    self._probe_value(capability_probe)
                    if capability_target is not None else None,
                    capability_target)
                return bool(v)

            replay = None
            if primary_exc is not None:
                captured = exc if exc is not None else primary_exc

                def replay(captured=captured):  # noqa: ANN202
                    raise captured
            rec = self.wise.recover(
                capability, replay, verifier=wise_verifier,
                context=context, approve=approve)
            for a in rec.attempts:
                if a.route == "primary":
                    continue  # already recorded in phase 0 / identify
                attempts.append(HealAttempt(a.route, "alternative",
                                            a.outcome, a.detail,
                                            verified=rec.verified
                                            if a.outcome == "verified"
                                            else None))
            if rec.success:
                learned.append(
                    f"alternative {rec.route_used} verified; "
                    "route confidence updated")
                return finish(HealOutcome(
                    True, "degraded" if rec.degraded else "recovered",
                    result=rec.result, route_used=rec.route_used,
                    verified=rec.verified, degraded=rec.degraded,
                    root_fix_owed=rec.root_fix_owed or root_fix_owed))

        # Phase 3: invent a heal nobody coded (action makers).
        if ident is not None:
            for maker_name, maker in list(self.action_makers.items()):
                if over_budget():
                    break
                try:
                    invented = maker(ident.to_dict(), context)
                except Exception as mexc:  # noqa: BLE001
                    attempts.append(HealAttempt(
                        f"maker:{maker_name}", "maker", "failed",
                        f"maker raised {type(mexc).__name__}: {mexc}"))
                    continue
                if not isinstance(invented, HealAction) \
                        or invented.apply is None:
                    attempts.append(HealAttempt(
                        f"maker:{maker_name}", "maker", "failed",
                        "maker returned no executable HealAction"))
                    continue
                # Invented actions obey the same discipline.
                sub_ranked, sub_refused = self.plan_actions(
                    ident, actions=[invented], approve=approve)
                for rej in sub_refused:
                    attempts.append(HealAttempt(
                        rej["name"], "maker",
                        "skipped_needs_owner_approval"
                        if "approval" in rej["reason"] else "rejected",
                        rej["reason"]))
                if not sub_ranked:
                    continue
                self.register_action(invented)  # kept for next time
                learned.append(f"invented heal {invented.name} via "
                               f"{maker_name}; registered")
                got = try_action(invented, "maker")
                if got is not None:
                    return got

        # Escalate with the full connected picture + improvised plans.
        escalation = {
            "capability": capability,
            "attempts": [a.to_dict() for a in attempts],
            "root_fix_owed": root_fix_owed,
            "identification": ident.to_dict() if ident else None,
            "anticipated": [a.to_dict() for a in self.anticipate()],
            "coverage": self.coverage(),
            "rollback_failures": [a.name for a in attempts
                                  if a.rollback_failed],
            "next": ("owner/operator decision with full picture; "
                     "register a new action/alternative/primitive/"
                     "maker and healing widens immediately — "
                     "quarantine is not on this list"),
        }
        return finish(HealOutcome(False, "escalated",
                                  escalation=escalation))

    def _learn_action(self, act: HealAction, verified: bool,
                      ident: Identification | None,
                      learned: list[str]) -> None:
        with self._lock:
            if verified:
                act.successes += 1
            else:
                act.failures += 1
        target = act.target or (
            ident.report.root_candidates[0]["node_id"]
            if ident and ident.report.root_candidates else "")
        if target:
            self.graph.record_outcome(
                f"action:{act.name}", "mitigates", target,
                success=verified,
                evidence="verified heal" if verified
                else "heal failed/unverified, rolled back")
        if ident is not None:
            err_node = ident.report.error_node_id
            if act.is_root_fix and target:
                # A verified root fix confirms the suspected cause;
                # a failed one weakens it. The graph learns causality.
                self.graph.record_outcome(
                    target, "suspected_cause", err_node,
                    success=verified,
                    evidence=f"root-fix action {act.name} "
                             f"{'verified' if verified else 'failed'}")
            try:
                self.wise.ei.record_outcome(
                    ident.report.analysis, fixed=verified,
                    fix=act.name)
            except Exception:  # noqa: BLE001 - learning never breaks heal
                pass
        self._adj_cache = None
        learned.append(
            f"{act.name} {'verified' if verified else 'failed'}; "
            f"confidence now {act.learned_confidence:.2f}")

    # -- adapters to the older healers -------------------------------------
    def executor_strategy(self, capability: str = "", *,
                          verifier: Callable[[Any], bool] | None = None,
                          approve: Callable[[str, Any], bool] | None = None,
                          ) -> RecoveryStrategy:
        """Plug wise healing into ``SelfHealingExecutor.strategies``."""
        healer = self

        class _WiseStrategy(RecoveryStrategy):
            name = "wise_selfheal"

            def attempt(self, fn, analysis, ctx):
                cap = capability or str(ctx.get("capability")
                                        or ctx.get("operation") or "")
                exc = RuntimeError(
                    f"{analysis.exception_type}: "
                    f"{analysis.exception_message}")
                outcome = healer.heal(
                    exc, capability=cap, verifier=verifier,
                    approve=approve, context=dict(ctx))
                if outcome.success:
                    return True, outcome.result, (
                        f"wise heal via {outcome.route_used} "
                        f"(verified={outcome.verified})")
                return False, None, (
                    "wise heal escalated; root fix owed: "
                    + (outcome.root_fix_owed or "see escalation"))

        return _WiseStrategy()

    def as_intervention(self, act: HealAction) -> Intervention:
        """Feed a HealAction to ``PredictiveHealer``."""
        return Intervention(
            name=act.name, kind=act.kind, apply=act.apply,
            rollback=act.rollback,
            predicted_delta=act.predicted_delta, risk=act.risk,
            autonomy=act.autonomy, root_cause=act.root_cause)

    # -- persistence ---------------------------------------------------------
    def save_state(self, path: str) -> None:
        """Persist learned state: wise graph/alternatives/primitives +
        action confidence. The system map rescans (incrementally) on
        boot and merges back over the learned graph."""
        wise_tmp = f"{path}.wise"
        self.wise.save_state(wise_tmp)
        with open(wise_tmp, encoding="utf-8") as fh:
            wise_state = json.load(fh)
        os.unlink(wise_tmp)
        state = {"wise": wise_state,
                 "actions": {a.name: {"successes": a.successes,
                                      "failures": a.failures}
                             for a in self.actions.values()}}
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, path)

    def load_state(self, path: str) -> None:
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        wise_tmp = f"{path}.wise"
        with open(wise_tmp, "w", encoding="utf-8") as fh:
            json.dump(state.get("wise") or {}, fh)
        try:
            self.wise.load_state(wise_tmp)
        finally:
            os.unlink(wise_tmp)
        self.graph = self.wise.graph
        for name, stats in (state.get("actions") or {}).items():
            act = self.actions.get(name)
            if act is not None:
                act.successes = stats.get("successes", 0)
                act.failures = stats.get("failures", 0)
        # Re-wire the system map over the learned graph (edges merge;
        # learned outcomes on shared edges survive via record_outcome
        # history already in the loaded graph).
        if self.system_map is not None:
            self._wire_map(self.system_map)
        for act in self.actions.values():
            if act.target:
                self.graph.link(f"action:{act.name}", "mitigates",
                                act.target, strength=0.6,
                                src_kind="action", evidence=act.kind)
        self._adj_cache = None

    def status(self) -> dict[str, Any]:
        return {"coverage": self.coverage(),
                "anticipated": [a.to_dict() for a in self.anticipate()],
                "actions": [a.to_dict() for a in self.actions.values()],
                "recent_heals": [h.to_dict()
                                 for h in self.history[-5:]]}
