"""Tier0 planning department: dependency graph + dry-run plan.

Before anything rolls back, the owner can see the whole shape:
the dependency graph, the exact dependency waves a batch would
run (dependents before dependencies, LIFO inside a wave), cycles
that would make ordering impossible, dependencies on promotions
that were never recorded, and promotions already failed or stuck.
Planning is read-only — it never rolls anything back, never
mutates the registry, and runs in milliseconds over the live
store (no queue, no lock held across caller code).
"""

from __future__ import annotations

import time
from typing import Any, Iterable

from . import state as _s
from .lanes import _waves

__all__ = ["dependency_graph", "promotion_audit", "rollback_plan"]


def _snapshot() -> dict[str, dict[str, Any]]:
    """Registry snapshot (public fields) under the store lock."""
    with _s._lock:
        return {name: {k: v for k, v in record.items()
                       if not k.startswith("_")}
                for name, record in _s._registry.items()}


def _cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    """Dependency cycles in ``graph`` (each a list of names)."""
    found: list[list[str]] = []
    seen_cycles: set[frozenset[str]] = set()
    state: dict[str, int] = {}  # 0 unvisited, 1 in stack, 2 done
    stack: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for dep in graph.get(node, []):
            if dep not in graph:
                continue
            if state.get(dep, 0) == 1:
                cycle = stack[stack.index(dep):]
                key = frozenset(cycle)
                if key not in seen_cycles:
                    seen_cycles.add(key)
                    found.append(list(cycle))
            elif state.get(dep, 0) == 0:
                visit(dep)
        stack.pop()
        state[node] = 2

    for node in graph:
        if state.get(node, 0) == 0:
            visit(node)
    return found


def dependency_graph() -> dict[str, Any]:
    """The promotion dependency graph as data.

    Nodes carry status/generation; edges point from a promotion to
    each promotion it depends on (which must roll back after it).
    Missing dependencies and cycles are named, never hidden.
    """
    records = _snapshot()
    graph = {name: list(record.get("depends_on") or [])
             for name, record in records.items()}
    missing = sorted({dep for deps in graph.values() for dep in deps
                      if dep not in records})
    dependents: dict[str, list[str]] = {name: [] for name in records}
    for name, deps in graph.items():
        for dep in deps:
            if dep in dependents:
                dependents[dep].append(name)
    return {
        "department": _s.DEPARTMENT,
        "nodes": [{"name": name,
                   "status": record.get("status"),
                   "generation": record.get("generation"),
                   "depends_on": graph[name],
                   "dependents": sorted(dependents[name])}
                  for name, record in records.items()],
        "edges": [{"from": name, "to": dep}
                  for name, deps in graph.items() for dep in deps],
        "missing_dependencies": missing,
        "cycles": _cycles(graph),
    }


def rollback_plan(names: Iterable[str] | None = None) -> dict[str, Any]:
    """Dry-run rollback plan: waves, order, cycles, blockers.

    ``names=None`` plans every active or previously-failed
    promotion. The plan is exactly what :func:`rollback_many`
    would attempt — dependency waves with dependents first — plus
    the honest blockers: unknown names, cycles inside the
    selection, and dependencies outside the selection that are
    still active (they would survive the batch).
    """
    if isinstance(names, (str, bytes)):
        raise TypeError("names must be an iterable of promotion "
                        "names, not one string")
    if names is not None:
        names = list(names)
        if any(not isinstance(n, str) or not n.strip()
               for n in names):
            raise TypeError("names must be non-empty strings")
    records = _snapshot()
    if names is None:
        selected = [name for name, record in records.items()
                    if record.get("status") in ("active",
                                                "rollback_failed")]
    else:
        selected = list(dict.fromkeys(names))
    unknown = [name for name in selected if name not in records]
    known = [name for name in selected if name in records]
    waves = _waves(known) if known else []
    graph = {name: [dep for dep in
                    (records[name].get("depends_on") or [])
                    if dep in known]
             for name in known}
    outside_active = sorted({
        dep for name in known
        for dep in (records[name].get("depends_on") or [])
        if dep not in known and dep in records
        and records[dep].get("status") in ("active",
                                           "rollback_failed")})
    return {
        "department": _s.DEPARTMENT,
        "selected": selected,
        "unknown": unknown,
        "waves": waves,
        "order": [name for wave in waves for name in wave],
        "cycles": _cycles(graph),
        "outside_active_dependencies": outside_active,
        "already_rolled_back": [
            name for name in known
            if records[name].get("status") == "rolled_back"],
        "previously_failed": [
            name for name in known
            if records[name].get("status") == "rollback_failed"],
        "ok": not unknown and not _cycles(graph),
    }


def promotion_audit(*, stuck_after_s: float = 300.0) -> dict[str, Any]:
    """Audit the registry: cycles, missing deps, failed, stuck.

    A promotion stuck in ``rolling_back`` past ``stuck_after_s``
    is named with its age — the watchdog signal that a rollback
    function hung, not a silent forever-busy registry.
    """
    if isinstance(stuck_after_s, bool) or not isinstance(
            stuck_after_s, (int, float)) or stuck_after_s < 0:
        raise TypeError("stuck_after_s must be a number >= 0")
    records = _snapshot()
    graph = dependency_graph()
    now = time.time()
    stuck = []
    for name, record in records.items():
        if record.get("status") != "rolling_back":
            continue
        started = record.get("rollback_started_at") or now
        age = max(0.0, now - float(started))
        if age >= max(0.0, float(stuck_after_s)):
            stuck.append({"name": name, "age_s": round(age, 3),
                          "attempts": record.get("rollback_attempts")})
    by_status: dict[str, int] = {}
    for record in records.values():
        status = str(record.get("status"))
        by_status[status] = by_status.get(status, 0) + 1
    problems = []
    if graph["cycles"]:
        problems.append(f"{len(graph['cycles'])} dependency cycle(s)")
    if graph["missing_dependencies"]:
        problems.append(
            f"{len(graph['missing_dependencies'])} missing "
            "dependenc(ies)")
    if stuck:
        problems.append(f"{len(stuck)} stuck rollback(s)")
    failed = [name for name, record in records.items()
              if record.get("status") == "rollback_failed"]
    if failed:
        problems.append(f"{len(failed)} failed rollback(s) retryable")
    return {
        "department": _s.DEPARTMENT,
        "promotions": len(records),
        "by_status": by_status,
        "cycles": graph["cycles"],
        "missing_dependencies": graph["missing_dependencies"],
        "failed": failed,
        "stuck": stuck,
        "problems": problems,
        "ok": not problems,
    }
