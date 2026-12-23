"""Department health routes: every wave-14 corporation on the API.

The tier0-rollback, museum-failures, tui, archives, verification,
console, careers, assets, retrieval and compat departments were
reachable from CLI and brain tools but had no API surface.  This
specialist registers ``GET /<department>/health|metrics|learning``
for each, following the vision/control route pattern exactly:
guarded registration (a department problem never breaks the API
server), every route honors the resolved principal's capability
grant (``db.read``), and handlers delegate to the same corporation
functions the tools and CLI ride — no parallel implementation, one
system.  Department modules import lazily per request, so mounting
these routes costs nothing at server boot.

``health_many`` renders many departments' health in parallel lanes
(per-department ordering, owner override ``NM_API_DEPT_WORKERS``,
``0`` = sized to the work) so a fleet health sweep never queues
behind the slowest department; one failing department is isolated
as an error row, never a 500 for the sweep.  Outcomes record into
department learning under true labels (a degraded department is a
failure slice), fail-open.

Standalone: ``python -m nomorals.api.department_routes
[demo|doctor|health]`` (fake server, no socket/network/credentials).
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from typing import Any, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "DEPARTMENT_ROUTES", "department_health",
    "health_many", "register_department_routes", "health", "metrics",
    "learning_stats", "qa_self_check", "self_proof", "main",
]

DEPARTMENT = "api"
SCHEMA = "nomorals.api.department_routes/v1"

#: department -> (module, health fn, metrics fn, learning fn).
#: Lazy dotted names: mounting routes imports no department.
DEPARTMENT_ROUTES: dict[str, tuple[str, str, str, str]] = {
    "tier0_rollback": ("nomorals.tier0_rollback.corporation",
                       "health", "metrics", "learning_stats"),
    "museum_failures": ("nomorals.museum_failures.corporation",
                        "health", "metrics", "learning_stats"),
    "tui": ("nomorals.tui.department",
            "health", "metrics", "learning_stats"),
    "archives": ("nomorals.archives.department",
                 "archives_health", "metrics", "learning_stats"),
    "verification": ("nomorals.verification.department",
                     "health", "metrics", "learning_stats"),
    "console": ("nomorals.console.department",
                "health", "metrics", "learning_stats"),
    "careers": ("nomorals.careers.department",
                "health", "metrics", "learning_stats"),
    "assets": ("nomorals.assets.department",
               "health", "metrics", "learning_stats"),
    "retrieval": ("nomorals.retrieval.department",
                  "health", "metrics", "learning_stats"),
    "compat": ("nomorals.compat.department",
               "compat_health", "metrics", "learning_stats"),
}

_METRICS: dict[str, Any] = {
    "health_calls": 0, "route_calls": 0, "failures": 0,
    "last_health_at": None,
}


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Record one api outcome, true labels, fail-open."""
    try:
        from ..core.department_learning import record_outcome

        record_outcome(DEPARTMENT, action, success, detail=detail,
                       status=status)
    except Exception:  # noqa: BLE001 — learning never breaks routes
        pass


def metrics() -> dict[str, Any]:
    """Department-route counters: calls, failures, departments."""
    return {**_METRICS, "department": DEPARTMENT, "schema": SCHEMA,
            "departments": sorted(DEPARTMENT_ROUTES)}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats for api (fail-open)."""
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        return {"department": DEPARTMENT,
                "shared": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(5)}
    except Exception as exc:  # noqa: BLE001 — honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


def _call(department: str, verb: str) -> dict[str, Any]:
    """One department verb via its corporation function, lazily."""
    spec = DEPARTMENT_ROUTES.get(department)
    if spec is None:
        return {"ok": False, "department": department,
                "error": f"unknown department {department!r}",
                "departments": sorted(DEPARTMENT_ROUTES)}
    module_name, health_fn, metrics_fn, learning_fn = spec
    fn_name = {"health": health_fn, "metrics": metrics_fn,
               "learning": learning_fn}.get(verb)
    if fn_name is None:
        return {"ok": False, "department": department,
                "error": f"unknown verb {verb!r}",
                "verbs": ["health", "metrics", "learning"]}
    started = time.perf_counter()
    try:
        module = importlib.import_module(module_name)
        result = getattr(module, fn_name)()
    except Exception as exc:  # noqa: BLE001 — honest error envelope
        _METRICS["failures"] += 1
        _record(f"department_{verb}", False,
                detail=f"{department} errored: "
                       f"{type(exc).__name__}: {exc}",
                status="errored")
        return {"ok": False, "department": department, "verb": verb,
                "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(result, dict):
        result = {"value": result}
    ok = bool(result.get("ok", result.get("status", "ok") == "ok"))
    _METRICS["health_calls"] += 1
    _METRICS["last_health_at"] = time.time()
    _record(f"department_{verb}", ok,
            detail=f"{department} {verb} ok={ok}",
            status=None if ok else "failure")
    return {"ok": ok, "department": department, "verb": verb,
            verb: result,
            "elapsed_ms": round(
                (time.perf_counter() - started) * 1000.0, 3)}


def department_health(department: str) -> dict[str, Any]:
    """One department's health, via its own corporation function."""
    return _call(department, "health")


def health_many(departments: Optional[Sequence[str]] = None, *,
                workers: Optional[int] = None,
                ) -> dict[str, Any]:
    """Many departments' health on parallel lanes, order preserved.

    Width: explicit ``workers`` > ``NM_API_DEPT_WORKERS`` (owner
    override, ``0`` = sized to the work) > machine width capped by
    the batch.  One failing department never sinks the sweep.
    """
    names = list(departments) if departments is not None \
        else sorted(DEPARTMENT_ROUTES)
    if not names:
        return {"ok": True, "departments": {}, "count": 0}
    if workers is None:
        raw = os.environ.get("NM_API_DEPT_WORKERS", "").strip()
        try:
            workers = int(raw) if raw else None
        except ValueError:
            workers = None
    width = len(names) if workers == 0 else max(
        1, min(workers or (os.cpu_count() or 1), len(names)))
    if width == 1:
        rows = [department_health(name) for name in names]
    else:
        with ThreadPoolExecutor(max_workers=width, work_kind="unknown") as pool:
            rows = list(pool.map(department_health, names))
    by_name = {name: row for name, row in zip(names, rows)}
    return {"ok": all(row.get("ok") for row in rows),
            "departments": by_name, "count": len(rows),
            "workers": width}


def register_department_routes(server: Any, context: Any) -> Any:
    """Register ``GET /<department>/health|metrics|learning`` routes.

    Guarded by the caller like the control/vision packs; every
    route honors the resolved principal's grant (``db.read``).
    """
    from ..core.policy import Capability
    from .server import _require_capability

    def _guard() -> None:
        _require_capability(server._current_principal(),  # noqa: SLF001
                            Capability.DB_READ)

    for department in sorted(DEPARTMENT_ROUTES):
        for verb in ("health", "metrics", "learning"):
            def _handler(body: dict[str, Any],
                         query: dict[str, str],
                         _dept: str = department,
                         _verb: str = verb) -> dict[str, Any]:
                _guard()
                _METRICS["route_calls"] += 1
                return _call(_dept, _verb)

            server.route(
                "GET", f"/{department}/{verb}",
                description=f"{department} department {verb} surface",
            )(_handler)

    @server.route("GET", "/departments/health",
                  description="All department health, parallel sweep")
    def departments_health(body: dict[str, Any],
                           query: dict[str, str]) -> dict[str, Any]:
        _guard()
        _METRICS["route_calls"] += 1
        return health_many()

    return server


def health() -> dict[str, Any]:
    """Department-routes health: route census, metrics, learning."""
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "departments": sorted(DEPARTMENT_ROUTES),
            "routes": len(DEPARTMENT_ROUTES) * 3 + 1,
            "metrics": metrics(),
            "learning": learning_stats().get("shared", {})}


class _FakeServer:
    """Route-table stand-in for QA/proof: no socket, no network."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}
        self.docs: dict[tuple[str, str], str] = {}

    def route(self, method: str, path: str, *,
              description: str = "") -> Any:
        """Decorator registering one fake route."""
        def _wrap(fn: Any) -> Any:
            self.routes[(method, path)] = fn
            self.docs[(method, path)] = description
            return fn

        return _wrap

    def _current_principal(self) -> Any:
        """Owner principal stand-in (holds every capability)."""
        from ..core.policy import Capability

        class _Principal:
            name = "owner"
            grant = frozenset(Capability)

        return _Principal()


def qa_self_check() -> dict[str, Any]:
    """QA gate: route census, delegation, parallel sweep, honesty."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    fake = _FakeServer()
    register_department_routes(fake, None)
    check("route-census",
          len(fake.routes) == len(DEPARTMENT_ROUTES) * 3 + 1,
          f"{len(fake.routes)} routes")
    check("routes-documented", all(fake.docs.values()))
    row = department_health("compat")
    check("delegates-to-corporation",
          row["ok"] and row["health"].get("department") == "compat")
    check("unknown-department-honest",
          department_health("nope")["ok"] is False)
    sweep = health_many(["compat", "archives"], workers=0)
    check("health-many-parallel",
          sweep["count"] == 2 and sweep["workers"] == 2)
    ok = all(c["ok"] for c in checks)
    _record("department_routes_qa", ok,
            detail=f"{sum(c['ok'] for c in checks)}/{len(checks)} checks",
            status=None if ok else "failure")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: QA green on a fake server, no network."""
    qa = qa_self_check()
    proof = {"ok": qa["ok"], "qa": qa, "health": health()}
    _record("department_routes_self_proof", proof["ok"],
            status=None if proof["ok"] else "failure")
    return proof


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.api.department_routes [action]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.api.department_routes",
        description="API department-routes standalone proof.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        _record("department_routes_main", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                status="errored")
        print(f"api department routes failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
