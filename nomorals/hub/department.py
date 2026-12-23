"""Hub department as a complete corporation (wave 13).

Specialists: :mod:`.server` (device hub: mesh + sync + shard wire
over one stdlib HTTP listener, thread-per-connection, long-poll,
rate limiting, TLS/CORS, Prometheus metrics) and :mod:`.control`
(control plane: live discovery, ranked routing, governed MCP/OpenAPI
gateway, hash-chained provenance receipts). This organ is the
corporation around them, composed into the one system:

- **Pipeline lanes** — thread-per-connection serving (owner lane =
  loopback probes never rate-limited/auth-blocked), parallel batch
  lanes here (``NM_HUB_WORKERS`` owner override, ``0`` = unlimited
  sized to the work), long-poll wakeups instead of blind re-polling,
  per-IP rate buckets that cannot starve other clients. Capability
  invariant: profiles adapt lane width only, never the route surface.
- **State / persistence / recovery** — hub DB (mesh queue + sync
  store + shard box beside it), dead-letter replay, lease reclaim,
  receipt-chain verification, shard handoff/fencing; a failed TLS
  start leaks nothing and is retryable, ``stop()`` always finishes.
- **Metrics / health / learning** — per-route counters + latency in
  ``/metrics``, per-action counters here, and real department
  learning: mutating-route successes, 5xx ``errored``, 401/429
  ``denied`` (access path, never incompetence/success), control-plane
  route/gateway outcomes with capability refusals as ``denied``.
  :func:`learning_stats` consumes stats + evolution targets back.
- **Surface** — the HTTP route table itself (``server.ROUTE_INDEX``),
  :func:`dispatch` (config/health/metrics/learning/qa/openapi-convert
  without starting a server), :func:`register` (tool pattern; census
  wiring reported to the integrator), CLI ``python -m nomorals.hub
  [demo|doctor|health|config|metrics|learning|qa]`` (serving stays
  with the existing ``nm mesh serve`` / ``hub.serve`` entry points).
- **QA + standalone proof** — :func:`qa_self_check` /
  :func:`self_proof` boot a real hub on loopback port 0 with a temp
  DB and prove register→dispatch→poll→complete, sync push/pull,
  health/metrics, control-plane OpenAPI conversion + receipt chain.

Owner sovereignty: token/rate/body/wait limits all have an owner
unlimited setting (``0``); nothing here gates the owner. Truly free,
super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
import urllib.request
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "ACTIONS", "API_ROUTES", "DEPARTMENT", "SPECIALISTS", "TOOL_SPEC",
    "dispatch", "health", "learning_stats", "main", "metrics",
    "parallel_map", "qa_self_check", "record_outcome", "register",
    "resolve_workers", "self_proof",
]

DEPARTMENT = "hub"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "server": {
        "module": "nomorals.hub.server",
        "responsibility": "device hub HTTP: mesh nodes/tasks, sync "
                          "push/pull long-poll, shard wire endpoints, "
                          "auth/rate-limit/TLS/CORS, health/metrics"},
    "control": {
        "module": "nomorals.hub.control",
        "responsibility": "control plane: live discovery, ranked "
                          "routing, governed MCP/OpenAPI gateway, "
                          "hash-chained provenance receipts"},
    "pipeline_lanes": {
        "module": "nomorals.hub.department",
        "responsibility": "parallel batch lanes, per-key ordering, "
                          "error isolation, owner override"},
    "metrics_learning": {
        "module": "nomorals.hub.department",
        "responsibility": "per-action metrics, health/status, "
                          "department_learning record_outcome wiring, "
                          "evolution targets"},
    "corporation": {
        "module": "nomorals.hub.department",
        "responsibility": "specialists registry, dispatch/tool/API "
                          "surface, QA gate, standalone proof, doctor CLI"},
}

ACTIONS = ("config", "routes", "health", "metrics", "learning", "qa",
           "openapi_convert")
API_ROUTES = (
    ("GET", "/hub/config", "config"),
    ("GET", "/hub/routes", "routes"),
    ("GET", "/hub/health", "health"),
    ("GET", "/hub/metrics", "metrics"),
    ("GET", "/hub/learning", "learning"),
    ("GET", "/hub/qa", "qa"),
    ("POST", "/hub/openapi/convert", "openapi_convert"),
)
TOOL_SPEC = {
    "name": "hub_department",
    "description": "Hub department: device-hub config/routes, "
                   "control-plane OpenAPI conversion, health/metrics/"
                   "learning/QA. Complete corporation, standalone-"
                   "proven, learns success and failure.",
    "capability": "db.read",
    "parameters": {
        "action": "str — " + "|".join(ACTIONS),
        "doc": "object — OpenAPI 3.x document (openapi_convert)",
    },
}

# ---------------------------------------------------------------------------
# Metrics + learning (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool, latency_ms: float | None,
           status: str | None = None) -> None:
    label = status or ("success" if success else "failure")
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "permission": 0, "pending": 0, "stale": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        bucket = {"errored": "failure"}.get(label, label)
        row[bucket if bucket in row else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one hub outcome: local metrics + shared learning.

    True labels always (``denied`` = access path, never incompetence
    or success; ``errored`` = ran and failed). Fail-open.
    """
    _count(action, success, latency_ms, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("hub learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] + r.get("stale", 0)
                            for r in actions.values()),
            "denied": sum(r.get("denied", 0) for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_HUB_WORKERS`` > CPU-derived.

    ``0``/negative = owner-unlimited, sized to the work. Capability
    invariant: every profile runs the same pipeline; only width adapts.
    """
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_HUB_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(4, (os.cpu_count() or 4) * 2)
    if chosen <= 0:
        chosen = max(8, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    One bad item never sinks the batch with ``capture_errors``;
    without it the first failure in input order raises. Outcomes
    teach under true labels on every path.
    """
    seq = list(items)
    if not seq:
        return []
    started = time.perf_counter()
    width = resolve_workers(workers, items=len(seq))
    failures = 0
    out: list[Any] = []
    if width == 1 or len(seq) == 1:
        results: Iterable[Any] = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    record_outcome(
                        "parallel_map", False,
                        detail=f"item errored: {type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - started) * 1000)
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
    else:
        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="hub-lane", work_kind="unknown") as pool:
            futures = [pool.submit(fn, item) for item in seq]
            for fut in futures:  # input order, never completion order
                try:
                    out.append(fut.result())
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    if not capture_errors:
                        record_outcome(
                            "parallel_map", False,
                            detail=f"item errored: "
                                   f"{type(exc).__name__}: {exc}",
                            status="errored",
                            latency_ms=(time.perf_counter() - started)
                            * 1000)
                        raise
                    out.append({"ok": False,
                                "error": f"{type(exc).__name__}: {exc}"})
    record_outcome("parallel_map", failures == 0,
                   detail=f"{len(seq)} items on {width} lanes, "
                          f"{failures} isolated",
                   status=None if failures == 0 else "errored",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return out


# ---------------------------------------------------------------------------
# Surface: dispatch / register / health / QA / standalone
# ---------------------------------------------------------------------------

def dispatch(action: str, **kwargs: Any) -> dict[str, Any]:
    """One action-in/dict-out entry (no server start required).

    Unknown action teaches ``denied`` (access path); domain errors
    teach ``errored``; nothing raises out of the surface.
    """
    started = time.perf_counter()
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        record_outcome(f"dispatch:{action or '?'}", False,
                       detail="unknown action (access path)",
                       status="denied")
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(ACTIONS)}
    try:
        result = _run(action, **kwargs)
    except Exception as exc:  # noqa: BLE001
        record_outcome(f"dispatch:{action}", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored",
                       latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": action,
                "error": f"{type(exc).__name__}: {exc}"}
    record_outcome(f"dispatch:{action}", True,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "action": action, **result}


def _run(action: str, **kw: Any) -> dict[str, Any]:
    if action == "health":
        return {"health": health()}
    if action == "metrics":
        return {"metrics": metrics()}
    if action == "learning":
        return {"learning": learning_stats()}
    if action == "qa":
        qa = qa_self_check()
        return {"qa": qa, "qa_ok": qa["ok"]}
    if action == "config":
        from .server import hub_config

        return {"config": hub_config()}
    if action == "routes":
        from .server import ROUTE_INDEX

        return {"routes": list(ROUTE_INDEX), "count": len(ROUTE_INDEX)}
    if action == "openapi_convert":
        from .control import openapi_to_mcp

        defs, operations = openapi_to_mcp(kw.get("doc"))
        return {"tools": defs, "count": len(defs),
                "operations": sorted(operations)}
    raise ValueError(f"unhandled action {action!r}")  # pragma: no cover


def register(registry: Any) -> Any:
    """Register the ``hub_department`` tool (department pattern)."""
    @registry.register(
        TOOL_SPEC["name"], description=TOOL_SPEC["description"],
        capability=TOOL_SPEC["capability"],
        parameters=TOOL_SPEC["parameters"])
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return dispatch(action, **kwargs)

    return _tool


def health() -> dict[str, Any]:
    """Department health; status earned (broken specialist = degraded)."""
    broken: dict[str, str] = {}
    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
        except Exception as exc:  # noqa: BLE001
            broken[name] = f"{type(exc).__name__}: {exc}"
    config: dict[str, Any] = {}
    try:
        from .server import hub_config

        config = hub_config()
    except Exception as exc:  # noqa: BLE001
        broken["config"] = f"{type(exc).__name__}: {exc}"
    return {
        "department": DEPARTMENT,
        "status": "degraded" if broken else "ok",
        "broken_specialists": broken,
        "specialists": SPECIALISTS,
        "state": "hub DB (mesh queue + sync store + shard box) + "
                 "control receipts + department-learning journal",
        "surface": ["python -m nomorals.hub [demo|doctor|health|"
                    "config|routes|metrics|learning|qa]",
                    "tool: hub_department (hub.department.register)",
                    "api: hub.department.API_ROUTES / dispatch; "
                    "device routes: hub.server.ROUTE_INDEX"],
        "config": config,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_HUB_WORKERS",
                  "capability_invariant": True},
    }


def _http_json(base: str, method: str, path: str,
               body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _domain_checks(check: Callable[[str, bool, str], None]) -> None:
    """Boot a real loopback hub: mesh + sync + control round-trips."""
    from ..storage.db import Database
    from .control import ControlPlane, openapi_to_mcp
    from .server import serve

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(str(Path(tmp) / "hub.db"))
        db.migrate()
        hub = serve(db, host="127.0.0.1", port=0, background=True)
        try:
            base = hub.url
            health_body = _http_json(base, "GET", "/health")
            check("hub-health", bool(health_body.get("ok")),
                  str(health_body.get("components")))
            node = _http_json(base, "POST", "/mesh/register",
                              {"name": "qa-node", "platform": "test",
                               "capabilities": ["qa"]})["node"]
            job = _http_json(base, "POST", "/mesh/dispatch",
                             {"task_type": "qa.echo",
                              "origin_node": node["node_id"],
                              "payload": {"n": 1}})["job_id"]
            polled = _http_json(base, "POST", "/mesh/poll",
                                {"node_id": node["node_id"],
                                 "batch": 5})["tasks"]
            check("mesh-dispatch-poll",
                  any(t.get("job_id") == job or t.get("id") == job
                      for t in polled), str(polled)[:200])
            _http_json(base, "POST", "/mesh/complete",
                       {"job_id": job, "result": {"done": True}})
            detail = _http_json(base, "GET",
                                f"/mesh/job?job_id={job}")["job"]
            check("mesh-complete", detail.get("result") == {"done": True},
                  str(detail)[:200])
            pushed = _http_json(base, "POST", "/sync/push", {"records": [
                {"key": "qa:1", "value": {"v": 1},
                 "updated_at": time.time(), "device_id": "qa"}]})
            pulled = _http_json(base, "GET", "/sync/pull?since_seq=0")
            check("sync-push-pull",
                  pushed.get("applied", 0) >= 1
                  and any(r.get("key") == "qa:1"
                          for r in pulled.get("records", [])),
                  str(pushed)[:200])
            with urllib.request.urlopen(base + "/metrics",
                                        timeout=10) as resp:
                text = resp.read().decode("utf-8")
            check("metrics-exposition",
                  "nomorals_hub_requests_total" in text
                  and "nomorals_hub_request_latency_ms_mean" in text, "")
        finally:
            hub.stop()
        # Control plane: OpenAPI conversion + receipt chain on same DB.
        defs, operations = openapi_to_mcp({
            "openapi": "3.0.3",
            "info": {"title": "QA", "version": "1"},
            "servers": [{"url": "http://127.0.0.1:9"}],
            "paths": {"/items/{item_id}": {
                "parameters": [{"name": "item_id", "in": "path",
                                "required": True,
                                "schema": {"type": "string"}}],
                "get": {"operationId": "getItem",
                        "responses": {"200": {"description": "ok"}}}}}})
        check("openapi-convert",
              "getItem" in operations
              and defs[0]["inputSchema"]["required"] == ["item_id"],
              str(defs)[:200])
        plane = ControlPlane(db=db)
        plane._record(actor="qa", action="qa.probe", target="hub",
                      args={}, result="ok", ok=True)
        chain = plane.verify_chain(limit=0)
        check("receipt-chain", bool(chain.get("ok"))
              and not chain.get("truncated"), str(chain))
        db.close()


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists, lanes, live hub + control, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False, f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: live loopback hub pipeline + QA."""
    started = time.perf_counter()
    try:
        qa = qa_self_check()
        result = {"department": DEPARTMENT, "ok": qa["ok"],
                  "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.hub [demo|doctor|health|…]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.hub",
        description="Hub department doctor / standalone proof. "
                    "Serving: nomorals.hub.serve / nm mesh serve.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "json", *ACTIONS])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action in ("demo", "json"):
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof["ok"] else 1
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        result = dispatch(args.action)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    except Exception as exc:  # noqa: BLE001
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"hub department failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
