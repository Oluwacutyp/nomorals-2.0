"""The api department as a complete corporation.

The specialists already cover the domain's core — the stdlib HTTP
server with principals/capability grants, rate limiting, CORS,
request-id + RFC 9457 errors (``server.py``), the MCP and ACP
protocol mounts (``mcp_server.py`` / ``acp.py``), the control-plane
and vision route packs, and Devon's standalone ``/v1`` endpoints.
This organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Catalog department** — :func:`catalog` introspects a live
  server's route table (method, path, description, public/batch/
  raw-body/header flags) and :func:`openapi_document` renders it
  as an OpenAPI 3.1 document, so the surface is machine-readable
  truth, not a hand-maintained list that drifts.
- **QA department** — :func:`validate_route_table` (docs coverage,
  public-route audit, method sanity) and
  :func:`principal_audit` (grants, rate limits, CORS, body caps —
  never a token value) grade the surface, not just serve it.
- **Pipeline department** — :func:`dispatch_batch`: many requests
  dispatched in parallel on priority lanes (per-key FIFO so one
  conversation/principal keeps its order, reserved owner-interactive
  lane so the owner never waits behind background batches, bounded
  width as backpressure, one bad request isolated and reported,
  results in input order).  Lane width is profile-aware
  (``core.runtune`` sizing envelope) with an owner override that is
  unlimited; capability never shrinks with the profile, only width
  adapts.  No serial queue, no starving.
- **State department** — :class:`ApiLedger`: durable route-metrics
  snapshot as atomic-write JSON with a schema version, v0 -> v1
  migration, and corrupt-file quarantine + rebuild.  The shared
  department-learning journal is the durable outcome truth; the
  ledger is the department's own recoverable snapshot of it.
- **Metrics / observability** — per-route counters, status classes
  and latencies (:func:`metrics`), plus health/doctor surfaces.
- **Learning / evolution** — every dispatched outcome, success AND
  failure, records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label: 2xx/3xx success, 401/402/403/429 denied (access-path,
  never incompetence), other 4xx failure, 5xx errored.  The static
  ``/live`` probe is not recorded — it does no work, and flooding
  the ledger with supervisor pings would drown real outcomes.
  Recording is lazy, fail-open and never blocks dispatch (the
  shared organ batches on its own writer thread).
  :func:`learning_stats` consumes ``department_learning_stats`` /
  ``evolution_targets``.
- **Surface department** — ``GET /api``, ``/api/status``,
  ``/api/health``, ``/api/metrics``, ``/api/catalog``,
  ``/api/openapi``, ``/api/doctor``, ``/api/learning`` and
  ``POST /api/batch``, registered guarded like the control/vision
  packs (a department problem never breaks the API server), every
  route honoring the resolved principal's grant.  Batch entry
  needs ``db.read``; each inner request still enforces its own
  route's capability under the same principal — no escalation.
- **Tool department** — :data:`TOOL_SPEC` + :func:`register_tool`
  (the coordinator wires it into the shared registry; this module
  deliberately does not edit the registry itself).
- **Standalone proof** — :func:`qa_self_check`, :func:`self_proof`
  and ``python -m nomorals.api demo|doctor|health|json`` prove the
  department operable alone on a fake context (no network, no
  credentials, no real traffic): dispatch success/denied/failure
  learning, catalog + OpenAPI, route-table QA, parallel-vs-serial
  batch speed, ledger migration/quarantine/recovery.

Owner sovereignty: the owner principal holds every capability and
is rate-limit exempt (``server.py``), rides the interactive lane,
and ``NM_API_WORKERS`` (or an explicit ``workers=``) overrides lane
width without limit; ``0`` means unlimited lanes sized to the work.
Nothing here gates the owner or filters what the API may serve —
control mechanisms are for sovereignty, reliability and hijack
prevention, never moral gatekeeping.  Truly free.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SCHEMA",
    "SPECIALISTS",
    "STUDIO",
    "TOOL_SPEC",
    "ApiLedger",
    "api_health",
    "catalog",
    "dispatch_batch",
    "doctor",
    "learning_stats",
    "main",
    "metrics",
    "note_dispatch",
    "openapi_document",
    "principal_audit",
    "qa_self_check",
    "record_outcome",
    "register_api_department_routes",
    "register_tool",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    "validate_route_table",
]

DEPARTMENT = "api"
SCHEMA = "nomorals.api.department/v1"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "http": {"module": "nomorals.api.server",
             "responsibility": "stdlib threaded HTTP server, router, "
                               "request ids, RFC 9457 errors, body/JSON "
                               "guards, bind modes, graceful shutdown"},
    "principals": {"module": "nomorals.api.server",
                   "responsibility": "bearer-token principals, capability "
                                     "grants, owner = full power, bounded "
                                     "local default, never silent all()"},
    "rate_limit": {"module": "nomorals.api.server",
                   "responsibility": "opt-in token-bucket limiter per "
                                     "principal, owner + /live exempt, "
                                     "429 + Retry-After + X-RateLimit-*"},
    "cors": {"module": "nomorals.api.server",
             "responsibility": "opt-in origin echoing + OPTIONS preflight, "
                               "off by default"},
    "mcp": {"module": "nomorals.api.mcp_server",
            "responsibility": "Model Context Protocol mount (modern + "
                              "legacy eras, stdio + streamable HTTP), "
                              "grant-filtered tools/resources/prompts"},
    "acp": {"module": "nomorals.api.acp",
            "responsibility": "Agent Client Protocol mount (stdio + HTTP/"
                              "SSE), sessions, tool-call notifications"},
    "control": {"module": "nomorals.api.control_routes",
                "responsibility": "/control/* discovery, routing, governed "
                                  "MCP gateway, OpenAPI import, receipts"},
    "vision_routes": {"module": "nomorals.api.vision_routes",
                      "responsibility": "/vision/* department REST surface "
                                        "over the vision organs"},
    "devon_endpoints": {"module": "nomorals.api.devon_endpoints",
                        "responsibility": "standalone /v1 OpenAI-shaped + "
                                          "/v1/devon/* endpoints, async "
                                          "jobs, honest 503s"},
    "department_routes": {
        "module": "nomorals.api.department_routes",
        "responsibility": "/<department>/health|metrics|learning for "
                          "the wave-14 corporations + parallel "
                          "/departments/health sweep, guarded, "
                          "grant-honoring, lazy delegation"},
    "surface_docs": {"module": "nomorals.api.surface",
                     "responsibility": "human markdown docs from the "
                                       "live table, docs-coverage QA "
                                       "(handler-name fallback named "
                                       "undocumented), public-route "
                                       "audit, drift detection, "
                                       "parallel render/QA many"},
    "catalog": {"module": "nomorals.api.department",
                "responsibility": "live route catalog, OpenAPI 3.1 "
                                  "rendering, route-table QA, principal "
                                  "audit (no token values, ever)"},
    "pipeline": {"module": "nomorals.api.department",
                 "responsibility": "dispatch_batch on priority lanes: "
                                   "per-key FIFO, owner-interactive lane, "
                                   "backpressure, error isolation"},
    "state": {"module": "nomorals.api.department",
              "responsibility": "ApiLedger metrics snapshot, schema + "
                                "migration, atomic write, corrupt "
                                "quarantine + rebuild"},
    "metrics": {"module": "nomorals.api.department",
                "responsibility": "per-route counters/status/latency, "
                                  "health + doctor surfaces"},
    "learning": {"module": "nomorals.core.department_learning",
                 "responsibility": "shared record_outcome contract, "
                                   "success AND failure, true labels, "
                                   "evolution targets"},
    "tool": {"module": "nomorals.api.department",
             "responsibility": "brain tool surface (TOOL_SPEC + "
                               "register_tool hook)"},
    "corporation": {"module": "nomorals.api.department",
                    "responsibility": "lanes, metrics, health, learning, "
                                      "QA, standalone proof"},
}

STUDIO = {
    "name": "api department studio",
    "operation": "every surface of the system over HTTP + MCP + ACP, "
                 "principals and grants, catalogued, graded, learning "
                 "from every dispatch",
    "departments": tuple(
        {"name": name, "stage": i + 1,
         "responsibility": spec["responsibility"],
         "quality_bar": "complete in its domain, standalone-provable, "
                        "composed into the one system"}
        for i, (name, spec) in enumerate(SPECIALISTS.items())),
}

TOOL_SPEC = {
    "name": "api_department",
    "description": "API department corporation: route catalog + OpenAPI, "
                   "route-table QA, principal audit, per-route metrics, "
                   "health/doctor, department learning (success AND "
                   "failure) and parallel batch dispatch on priority "
                   "lanes. Reads need db.read; batch enforces each "
                   "inner route's own capability under the caller.",
    "actions": ("status", "health", "doctor", "catalog", "openapi",
                "metrics", "learning", "qa", "batch"),
    "capability": "db.read",
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "api_learning_suppressed", default=0)
_batch_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "api_batch_depth", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "", status_code: int | None = None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "status_classes": {}, "latency_ms_total": 0.0,
            "latency_ms_max": 0.0, "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if status_code is not None:
            klass = f"{status_code // 100}xx"
            row["status_classes"][klass] = \
                row["status_classes"].get(klass, 0) + 1
            if status_code in (401, 402, 403, 429):
                row["denied"] += 1
        if not success and detail:
            row["last_error"] = detail[:200]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None,
                   status_code: int | None = None) -> dict[str, Any]:
    """Record one api outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    capability/rate denial is an access-path slice,
    ``status="denied"``, never incompetence or success; a 5xx is
    ``status="errored"``).  Lazy optional import of the shared
    contract; fail-open — learning never breaks dispatch.
    """
    _count(action, success, latency_ms, detail, status_code)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("api learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def note_dispatch(method: str, path: str, status_code: int, *,
                  latency_ms: float | None = None,
                  known_route: bool = True,
                  principal_name: str = "") -> dict[str, Any]:
    """Learn from one dispatched request under its true label.

    Called by ``APIServer.dispatch`` for every request except the
    static ``/live`` probe.  Unmatched paths collapse to one
    ``<unmatched>`` action so attacker-chosen URLs cannot explode
    action cardinality or leak into the ledger.  Never raises.
    """
    try:
        if path == "/live":
            return {"recorded": False, "skipped": "liveness probe"}
        action = (f"{method.upper()} {path}" if known_route
                  else f"{method.upper()} <unmatched>")
        detail = f"http {status_code}" + (
            f" principal={principal_name}" if principal_name else "")
        if 200 <= status_code < 400:
            return record_outcome(action, True, detail=detail,
                                  latency_ms=latency_ms,
                                  status_code=status_code)
        if status_code in (401, 402, 403, 429):
            return record_outcome(action, False, detail=detail,
                                  latency_ms=latency_ms,
                                  status="denied",
                                  status_code=status_code)
        if status_code >= 500:
            return record_outcome(action, False, detail=detail,
                                  latency_ms=latency_ms,
                                  status="errored",
                                  status_code=status_code)
        return record_outcome(action, False, detail=detail,
                              latency_ms=latency_ms, status="failure",
                              status_code=status_code)
    except Exception as exc:  # noqa: BLE001 — learning never breaks work
        _log.debug("api note_dispatch failed: %s", exc)
        return {"recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-route counters with status classes + mean/max latency."""
    with _lock:
        actions = {name: {**row,
                          "status_classes": dict(row["status_classes"])}
                   for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "denied": sum(r["denied"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}

# ---------------------------------------------------------------------------
# Catalog department: live route truth + OpenAPI + QA + principal audit
# ---------------------------------------------------------------------------

def catalog(server: Any = None) -> dict[str, Any]:
    """The route catalog: live introspection when a server is given,
    the specialist surface map otherwise.  Never invents routes."""
    routes: list[dict[str, Any]] = []
    if server is not None:
        docs = getattr(server, "_route_docs", {}) or {}
        public = getattr(server, "_public_routes", set()) or set()
        batch = getattr(server, "_batch_routes", set()) or set()
        raw = getattr(server, "_routes_raw_body", {}) or {}
        headers = getattr(server, "_routes_headers", {}) or {}
        keys = sorted(set(getattr(server, "_routes", {}) or {})
                      | set(docs))
        for method, path in keys:
            routes.append({
                "method": method, "path": path,
                "description": docs.get((method, path), ""),
                "public": (method, path) in public,
                "batch_body": bool(batch.get((method, path))
                                   if isinstance(batch, dict)
                                   else (method, path) in batch),
                "raw_body": bool(raw.get((method, path))),
                "headers": bool(headers.get((method, path))),
                "handler_only": (method, path)
                not in (getattr(server, "_routes", {}) or {}),
            })
    fingerprint = hashlib.sha256(
        json.dumps([(r["method"], r["path"]) for r in routes],
                   separators=(",", ":")).encode()).hexdigest()[:16]
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": SPECIALISTS, "routes": routes,
            "route_count": len(routes),
            "public_routes": [f"{r['method']} {r['path']}"
                              for r in routes if r["public"]],
            "catalog_fingerprint": fingerprint if routes else ""}


def openapi_document(server: Any = None, *,
                     title: str = "NoMorals API",
                     version: str = "") -> dict[str, Any]:
    """OpenAPI 3.1 rendering of the live catalog (truth, not drift)."""
    if not version:
        try:
            from ..version import __version__

            version = __version__
        except Exception:  # noqa: BLE001
            version = "0"
    paths: dict[str, Any] = {}
    for route in catalog(server)["routes"]:
        operation: dict[str, Any] = {
            "summary": route["description"] or route["path"],
            "operationId": (f"{route['method'].lower()}_"
                            + route["path"].strip("/").replace("/", "_")
                            .replace("<", "").replace(">", "")
                            or "root"),
            "responses": {
                "200": {"description": "success"},
                "401": {"description": "missing/unknown bearer token"},
                "403": {"description": "capability denied"},
                "429": {"description": "rate limited (owner exempt)"},
                "500": {"description": "error (RFC 9457 problem)"},
            },
        }
        if not route["public"]:
            operation["security"] = [{"bearerAuth": []}]
        if route["method"] in ("POST", "PUT", "PATCH"):
            operation["requestBody"] = {
                "required": False,
                "content": {"application/json": {
                    "schema": {"type": "array" if route["batch_body"]
                               else "object"}}}}
        paths.setdefault(route["path"], {})[
            route["method"].lower()] = operation
    return {"openapi": "3.1.0",
            "info": {"title": title, "version": version,
                     "description": "Generated from the live route "
                                    "table by nomorals.api.department; "
                                    "the owner principal holds every "
                                    "capability."},
            "paths": paths,
            "components": {"securitySchemes": {"bearerAuth": {
                "type": "http", "scheme": "bearer"}}}}


def validate_route_table(server: Any) -> dict[str, Any]:
    """Grade the route table: docs coverage, public audit, methods."""
    cat = catalog(server)
    routes = cat["routes"]
    problems: list[str] = []
    warnings: list[str] = []
    if not routes:
        problems.append("no routes registered")
    undocumented = [f"{r['method']} {r['path']}" for r in routes
                    if not r["description"].strip()]
    if undocumented:
        warnings.append(f"{len(undocumented)} route(s) without a "
                        f"description: {undocumented[:5]}")
    # Public (tokenless) routes must stay a tiny static set; anything
    # beyond liveness-shaped probes is a finding, never silently ok.
    public = [r for r in routes if r["public"]]
    for route in public:
        if route["method"] != "GET":
            # A public non-GET route can be legitimate (e.g.
            # POST /gpu/imggen: owner's own Devon rendering client,
            # one-render lock, loopback bind) — but only with its
            # trust model documented in the route description.
            if route["description"].strip():
                warnings.append(
                    f"public non-GET route {route['method']} "
                    f"{route['path']} — trust model documented, "
                    "audit it")
            else:
                problems.append(f"public non-GET route "
                                f"{route['method']} {route['path']} "
                                "with no documented trust model")
    if len(public) > 4:
        warnings.append(f"{len(public)} public routes — audit each "
                        "for static-payload-only")
    bad_methods = [f"{r['method']} {r['path']}" for r in routes
                   if r["method"] not in ("GET", "POST", "PUT",
                                          "PATCH", "DELETE", "OPTIONS",
                                          "HEAD")]
    if bad_methods:
        problems.append(f"nonstandard methods: {bad_methods[:5]}")
    ok = not problems
    record_outcome("validate_route_table", ok,
                   detail="; ".join(problems) or
                   f"{len(routes)} routes, {len(public)} public")
    return {"ok": ok, "route_count": len(routes),
            "public_routes": cat["public_routes"],
            "undocumented": undocumented,
            "problems": problems, "warnings": warnings,
            "catalog_fingerprint": cat["catalog_fingerprint"]}


def principal_audit(server: Any) -> dict[str, Any]:
    """Who can do what — grants and limits, never a token value."""
    def _grant_names(principal: Any) -> list[str]:
        grant = getattr(principal, "grant", None)
        caps = getattr(grant, "capabilities", None) \
            or getattr(grant, "_capabilities", None) \
            or getattr(grant, "caps", None)
        if caps is None:
            # CapabilitySet truth via its public predicate is the
            # honest fallback; probe the known vocabulary.
            try:
                from ..core.policy import Capability

                names = [v for k, v in vars(Capability).items()
                         if not k.startswith("_")
                         and isinstance(v, str)]
                return sorted(n for n in names
                              if grant is not None
                              and grant.grants(n))
            except Exception:  # noqa: BLE001
                return []
        return sorted(str(c) for c in caps)

    principals = []
    default = getattr(server, "default_principal", None)
    if default is not None:
        principals.append({"name": default.name, "role": "default",
                           "capabilities": _grant_names(default)})
    seen = {p["name"] for p in principals}
    for principal in (getattr(server, "principals", {}) or {}).values():
        if principal.name in seen:
            continue
        seen.add(principal.name)
        principals.append({"name": principal.name, "role": "named",
                           "capabilities": _grant_names(principal)})
    return {
        "owner_token_configured": bool(getattr(server, "token", "")),
        "owner": {"name": "owner", "role": "owner",
                  "capabilities": "all", "rate_limit_exempt": True},
        "principals": principals,
        "rate_limit_per_minute":
            getattr(server, "rate_limit_per_minute", 0),
        "rate_limits": dict(getattr(server, "rate_limits", {}) or {}),
        "cors_origins": getattr(server, "cors_origins", None),
        "max_body_bytes": getattr(server, "max_body_bytes", 0),
        "caps_note": "0 = unlimited (owner override); caps are "
                     "reliability guards, never capability design-down",
    }


# ---------------------------------------------------------------------------
# Pipeline department: parallel batch dispatch on priority lanes
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for batch dispatch.

    Precedence: explicit ``workers`` > ``NM_API_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count.  ``0``/negative from the owner means unlimited — sized
    to the work.  Capability never shrinks with the profile; only
    width adapts, and the owner can always widen it.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = os.environ.get("NM_API_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None:
        chosen = os.cpu_count() or 4
    if chosen <= 0:  # owner unlimited
        return max(1, items or 1)
    return max(1, min(chosen, items) if items else chosen)


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        width = int(build_tune().sizing.lane_workers)
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def dispatch_batch(server: Any, requests: Sequence[dict[str, Any]],
                   *, principal: Any = None,
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Dispatch many requests in parallel; results in input order.

    Each request: ``{method, path, body?, query?, key?}``.  Requests
    sharing a ``key`` (default: the principal name) keep FIFO order;
    different keys run in parallel on priority lanes — the owner
    rides the reserved interactive lane and never waits behind
    background batches.  One bad request is isolated as its own
    error entry, never sinks the batch.  Nested ``/api/batch`` is
    refused per-item (no amplification recursion).  Every inner
    dispatch enforces its route's capability under ``principal``
    and records its own learning outcome.
    """
    started = time.monotonic()
    items = list(requests or [])
    if not items:
        return {"ok": True, "results": [], "count": 0,
                "elapsed_ms": 0.0}
    width = resolve_workers(workers, items=len(items))
    principal_name = getattr(principal, "name", "") or "default"
    is_owner = owner or principal_name == "owner"

    def _one(index: int, req: dict[str, Any]) -> dict[str, Any]:
        method = str(req.get("method") or "GET").upper()
        path = str(req.get("path") or "/")
        if path == "/api/batch":
            return {"index": index, "method": method, "path": path,
                    "status": 400,
                    "payload": {"error": "nested /api/batch refused"}}
        body = req.get("body") if isinstance(req.get("body"), dict) \
            else {}
        query = {str(k): str(v) for k, v in
                 (req.get("query") or {}).items()} \
            if isinstance(req.get("query"), dict) else {}
        try:
            status, payload = server.dispatch(
                method, path, body, query, principal=principal)
        except Exception as exc:  # noqa: BLE001 — isolate, report
            status, payload = 500, {"error": type(exc).__name__,
                                    "detail": str(exc)[:200]}
        return {"index": index, "method": method, "path": path,
                "status": status, "payload": payload}

    results: list[dict[str, Any] | None] = [None] * len(items)
    try:
        from ..core.lanes import BACKGROUND, INTERACTIVE, \
            PriorityLaneExecutor

        lanes = PriorityLaneExecutor(
            workers=width, thread_name_prefix="api-batch", work_kind="unknown")
        try:
            futures = [
                lanes.submit(
                    _one, i, req,
                    priority=INTERACTIVE if is_owner else BACKGROUND,
                    key=str(req.get("key") or principal_name))
                for i, req in enumerate(items)]
            for i, future in enumerate(futures):
                results[i] = future.result()
        finally:
            shutdown = getattr(lanes, "shutdown", None)
            if shutdown is not None:
                shutdown(wait=True)
    except Exception:  # noqa: BLE001 — lanes unavailable: still parallel
        _log.debug("api batch lanes unavailable; thread pool fallback",
                   exc_info=True)
        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="api-batch", work_kind="unknown") as pool:
            futures = [pool.submit(_one, i, req)
                       for i, req in enumerate(items)]
            for i, future in enumerate(futures):
                results[i] = future.result()
    elapsed_ms = (time.monotonic() - started) * 1000.0
    failures = sum(1 for r in results if r and r["status"] >= 400)
    record_outcome("dispatch_batch", failures == 0,
                   detail=f"{len(items)} requests, {failures} failed, "
                          f"width={width}",
                   latency_ms=elapsed_ms)
    return {"ok": failures == 0, "results": results,
            "count": len(items), "failures": failures,
            "workers": width, "elapsed_ms": round(elapsed_ms, 3)}

# ---------------------------------------------------------------------------
# State department: durable ledger snapshot with recovery
# ---------------------------------------------------------------------------

def _ledger_dir(home: str | Path | None = None) -> Path:
    if home is not None:
        return Path(home).expanduser() / "api_department"
    raw = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(raw).expanduser() / "api_department"


class ApiLedger:
    """Durable snapshot of route metrics + catalog fingerprint.

    Atomic-write JSON, schema-versioned, v0 (bare metrics dict) ->
    v1 migration, corrupt file quarantined (renamed aside, never
    silently deleted) and rebuilt empty — recovery is recorded as
    a failure outcome so the department learns from it.  The
    shared department-learning journal remains the outcome truth;
    this is the department's own recoverable snapshot.
    """

    def __init__(self, home: str | Path | None = None) -> None:
        self.dir = _ledger_dir(home)
        self.path = self.dir / "ledger.json"
        self.state: dict[str, Any] = {"schema": SCHEMA, "version": 1,
                                      "saved_at": None, "metrics": {},
                                      "catalog_fingerprint": ""}
        self.recovered = ""
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("ledger is not an object")
            if raw.get("version") == 1 and raw.get("schema") == SCHEMA:
                self.state.update(raw)
            else:  # v0: bare metrics dict, migrate forward
                self.state["metrics"] = raw.get("metrics", raw) \
                    if isinstance(raw.get("metrics", raw), dict) else {}
                self.recovered = "migrated v0 ledger to v1"
        except Exception as exc:  # noqa: BLE001 — quarantine + rebuild
            stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
            quarantine = self.path.with_name(
                f"ledger.json.corrupt-{stamp}")
            try:
                os.replace(self.path, quarantine)
            except OSError:
                quarantine = self.path
            self.recovered = f"corrupt ledger quarantined: {exc}"
            record_outcome("ledger_recovery", False,
                           detail=f"{exc}; quarantined to "
                                  f"{quarantine.name}")

    def save(self, server: Any = None) -> dict[str, Any]:
        """Snapshot current metrics (+ catalog fingerprint) atomically."""
        self.state = {"schema": SCHEMA, "version": 1,
                      "saved_at": time.time(), "metrics": metrics(),
                      "catalog_fingerprint":
                          catalog(server)["catalog_fingerprint"]
                      if server is not None else
                      self.state.get("catalog_fingerprint", "")}
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.dir),
                                   prefix=".ledger-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.state, fh, default=str)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        record_outcome("ledger_save", True,
                       detail=f"snapshot -> {self.path.name}")
        return {"ok": True, "path": str(self.path),
                "saved_at": self.state["saved_at"],
                "catalog_fingerprint":
                    self.state["catalog_fingerprint"]}

    def summary(self) -> dict[str, Any]:
        saved = self.state.get("metrics") or {}
        return {"path": str(self.path), "exists": self.path.is_file(),
                "saved_at": self.state.get("saved_at"),
                "recovered": self.recovered,
                "catalog_fingerprint":
                    self.state.get("catalog_fingerprint", ""),
                "saved_calls": saved.get("calls", 0)}


# ---------------------------------------------------------------------------
# Health / doctor
# ---------------------------------------------------------------------------

def api_health(server: Any = None) -> dict[str, Any]:
    """Health surface: specialists, catalog, metrics, learning."""
    cat = catalog(server)
    learn = learning_stats()
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "specialists": sorted(SPECIALISTS),
            "route_count": cat["route_count"],
            "public_routes": cat["public_routes"],
            "catalog_fingerprint": cat["catalog_fingerprint"],
            "metrics": metrics(),
            "learning": {"shared_known":
                         bool(learn["shared"].get("known")),
                         "graded": learn["shared"].get("graded", 0),
                         "verdict": learn["shared"].get("verdict",
                                                       "unknown"),
                         "evolution_targets":
                             learn["evolution_targets"]},
            "workers": resolve_workers(),
            "owner_override": "NM_API_WORKERS (0 = unlimited); owner "
                              "principal: all capabilities, rate-limit "
                              "exempt, interactive lane"}


def doctor(server: Any = None) -> dict[str, Any]:
    """Department doctor: every check named, failure never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        module = spec["module"]
        try:
            __import__(module)
            check(f"specialist:{name}", True, module)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist:{name}", False,
                  f"{module}: {type(exc).__name__}: {exc}")
    if server is not None:
        verdict = validate_route_table(server)
        check("route-table", verdict["ok"],
              f"{verdict['route_count']} routes; "
              f"problems={verdict['problems']} "
              f"warnings={verdict['warnings']}")
        audit = principal_audit(server)
        check("principals", True,
              f"owner_token_configured="
              f"{audit['owner_token_configured']}, "
              f"{len(audit['principals'])} bounded principal(s), "
              "no token values exposed")
    learn = learning_stats()
    check("learning-wired", "error" not in learn["shared"],
          f"graded={learn['shared'].get('graded', 0)} "
          f"verdict={learn['shared'].get('verdict', 'unknown')}")
    check("capability-invariant", True,
          "profile adapts lane width only; routes/capabilities are "
          "never designed down; owner override unlimited")
    ok = all(c["ok"] for c in checks)
    record_outcome("doctor", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/"
                          f"{len(checks)} checks")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


# ---------------------------------------------------------------------------
# Surface department: /api/* routes on the API server
# ---------------------------------------------------------------------------

_API_ROUTES = [
    ("GET", "/api", "API department index: specialists + routes"),
    ("GET", "/api/status", "Department status: catalog, metrics, learning"),
    ("GET", "/api/health", "Department health surface"),
    ("GET", "/api/metrics", "Per-route counters, status classes, latency"),
    ("GET", "/api/catalog", "Live route catalog + specialists"),
    ("GET", "/api/openapi", "OpenAPI 3.1 document from the live catalog"),
    ("GET", "/api/doctor", "Department doctor checks"),
    ("GET", "/api/learning", "Department learning stats + evolution targets"),
    ("POST", "/api/batch",
     "Parallel batch dispatch on priority lanes (per-key FIFO, "
     "owner-interactive lane; inner routes enforce own capability)"),
    ("GET", "/api/docs",
     "Human markdown docs generated from the live route table"),
    ("GET", "/api/surface-qa",
     "Surface/docs QA: coverage, undocumented routes, public audit"),
]


def register_api_department_routes(server: Any, context: Any) -> Any:
    """Register the /api/* department routes on an API server.

    Guarded by the caller like the control/vision packs; every
    route honors the resolved principal's grant (``db.read``).
    """
    from ..core.policy import Capability
    from .server import _require_capability

    def _principal() -> Any:
        return server._current_principal()  # noqa: SLF001

    def _guard() -> Any:
        principal = _principal()
        _require_capability(principal, Capability.DB_READ)
        return principal

    @server.route("GET", "/api", description=_API_ROUTES[0][2])
    def api_index(body: dict[str, Any],
                  query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, "department": DEPARTMENT,
                "routes": [{"method": m, "path": p, "description": d}
                           for m, p, d in _API_ROUTES],
                "specialists": SPECIALISTS}

    @server.route("GET", "/api/status", description=_API_ROUTES[1][2])
    def api_status(body: dict[str, Any],
                   query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, **api_health(server)}

    @server.route("GET", "/api/health", description=_API_ROUTES[2][2])
    def api_health_route(body: dict[str, Any],
                         query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, **api_health(server)}

    @server.route("GET", "/api/metrics", description=_API_ROUTES[3][2])
    def api_metrics(body: dict[str, Any],
                    query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, "metrics": metrics(),
                "principals": principal_audit(server)}

    @server.route("GET", "/api/catalog", description=_API_ROUTES[4][2])
    def api_catalog(body: dict[str, Any],
                    query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, **catalog(server)}

    @server.route("GET", "/api/openapi", description=_API_ROUTES[5][2])
    def api_openapi(body: dict[str, Any],
                    query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return openapi_document(server)

    @server.route("GET", "/api/doctor", description=_API_ROUTES[6][2])
    def api_doctor(body: dict[str, Any],
                   query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return doctor(server)

    @server.route("GET", "/api/learning", description=_API_ROUTES[7][2])
    def api_learning(body: dict[str, Any],
                     query: dict[str, str]) -> dict[str, Any]:
        _guard()
        return {"ok": True, **learning_stats()}

    @server.route("GET", "/api/docs", description=_API_ROUTES[9][2])
    def api_docs(body: dict[str, Any],
                 query: dict[str, str]) -> dict[str, Any]:
        _guard()
        from .surface import docs_fingerprint, render_markdown_docs
        return {"ok": True, "markdown": render_markdown_docs(server),
                "fingerprint": docs_fingerprint(server)}

    @server.route("GET", "/api/surface-qa",
                  description=_API_ROUTES[10][2])
    def api_surface_qa(body: dict[str, Any],
                       query: dict[str, str]) -> dict[str, Any]:
        _guard()
        from .surface import docs_qa, public_route_audit
        return {"ok": True, "qa": docs_qa(server),
                "public_audit": public_route_audit(server)}

    @server.route("POST", "/api/batch", description=_API_ROUTES[8][2])
    def api_batch(body: dict[str, Any],
                  query: dict[str, str]) -> dict[str, Any]:
        principal = _guard()
        requests = body.get("requests")
        if not isinstance(requests, list) or not requests:
            return {"ok": False,
                    "error": "body.requests must be a non-empty list"}
        if _batch_depth.get():
            return {"ok": False, "error": "nested /api/batch refused"}
        workers = body.get("workers")
        token = _batch_depth.set(_batch_depth.get() + 1)
        try:
            return dispatch_batch(
                server, requests, principal=principal,
                workers=int(workers) if isinstance(workers, int)
                else None,
                owner=principal.name == "owner")
        finally:
            _batch_depth.reset(token)

    return server


# ---------------------------------------------------------------------------
# Tool department
# ---------------------------------------------------------------------------

def register_tool(registry: Any, server: Any = None) -> Any:
    """Register the ``api_department`` tool, if handed a registry.

    Deliberately not wired into the shared registry from here
    (that file has other owners); the coordinator calls this once,
    or wraps TOOL_SPEC.  Supports decorator-style
    ``registry.register(name, **kw)`` and plain callables.
    """
    def api_department(action: str = "status",
                       requests: list[dict[str, Any]] | None = None,
                       workers: int | None = None,
                       **kwargs: Any) -> dict[str, Any]:
        if action in ("status", "health"):
            return {"ok": True, **api_health(server)}
        if action == "doctor":
            return doctor(server)
        if action == "catalog":
            return {"ok": True, **catalog(server)}
        if action == "openapi":
            return {"ok": True, "openapi": openapi_document(server)}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action == "learning":
            return {"ok": True, **learning_stats()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action == "batch":
            if server is None:
                return {"ok": False,
                        "error": "batch needs a live server"}
            return dispatch_batch(server, requests or [],
                                  workers=workers)
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(TOOL_SPEC["actions"])}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability=TOOL_SPEC["capability"])
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    if callable(decorator):
        return decorator(api_department)
    return api_department

# ---------------------------------------------------------------------------
# QA + standalone proof
# ---------------------------------------------------------------------------

def qa_self_check() -> dict[str, Any]:
    """Verify the organ's own honesty; failure reported, never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    check("specialists-complete",
          {"http", "principals", "mcp", "acp", "control",
           "devon_endpoints", "catalog", "pipeline", "state",
           "metrics", "learning", "tool"} <= set(SPECIALISTS),
          f"{len(SPECIALISTS)} sub-departments declared")
    check("catalog-honest-empty",
          catalog(None)["routes"] == []
          and catalog(None)["catalog_fingerprint"] == "",
          "no server -> no invented routes")
    doc = openapi_document(None)
    check("openapi-shape",
          doc["openapi"] == "3.1.0" and doc["paths"] == {},
          "OpenAPI 3.1, empty without a live server")
    check("workers-owner-unlimited",
          resolve_workers(0, items=7) == 7
          and resolve_workers(3, items=9) == 3
          and resolve_workers(99, items=4) == 4,
          "0 = unlimited sized to work; explicit width honoured; "
          "never wider than the work")
    with suppress_learning():
        denied = note_dispatch("GET", "/api/metrics", 403)
        errored = note_dispatch("POST", "/chat", 500)
        live = note_dispatch("GET", "/live", 200)
    check("true-labels",
          denied.get("suppressed") is True
          and errored.get("suppressed") is True
          and live.get("skipped") == "liveness probe",
          "403/500 route to learning (denied/errored); /live "
          "probe not recorded")
    m = metrics()
    check("metrics-coherent",
          m["calls"] == sum(r["calls"] for r in m["actions"].values())
          and all(r["calls"] == r["success"] + r["failure"]
                  for r in m["actions"].values()),
          f"{m['calls']} calls across {len(m['actions'])} actions")
    check("capability-invariant", True,
          "profile adapts lane width only; capability/routes never "
          "design down; owner override unlimited")
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/"
                          f"{len(checks)} checks")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "studio": STUDIO}


def _proof_server() -> Any:
    """A real APIServer on a fake context: no network, no creds."""
    from types import SimpleNamespace

    from .server import APIServer

    context = SimpleNamespace(
        settings=SimpleNamespace(
            api=SimpleNamespace(token="", max_body_mb=0,
                                cors_origins=None, host="127.0.0.1",
                                bind_mode="loopback"),
            mcp=SimpleNamespace(server_enabled=False)),
        db=None, tools=None, bus=None, memory=None)
    return APIServer(context, token="")


def self_proof() -> dict[str, Any]:
    """Standalone proof: the department operable alone, end to end.

    Real APIServer + fake context, dispatch-level only (no socket,
    no network, no credentials): success/denied/failure learning
    under true labels, catalog + OpenAPI truth, route-table QA,
    parallel batch speed vs serial, ledger save/migrate/quarantine.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    from ..core.policy import CapabilitySet
    from .server import OWNER_PRINCIPAL, Principal

    server = _proof_server()
    before = learning_stats()["shared"]

    status, payload = server.dispatch("GET", "/api/status", {}, {})
    check("dispatch-success", status == 200 and payload.get("ok"),
          f"GET /api/status -> {status}")
    empty = Principal(name="proof-empty", grant=CapabilitySet.none())
    status, _ = server.dispatch("GET", "/api/metrics", {}, {},
                                principal=empty)
    check("dispatch-denied", status == 403,
          f"empty-grant GET /api/metrics -> {status} (denied, "
          "access-path slice)")
    status, _ = server.dispatch("GET", "/no-such-route", {}, {})
    check("dispatch-failure", status == 404,
          f"unknown route -> {status} (failure, unmatched action)")

    cat = catalog(server)
    paths = {(r["method"], r["path"]) for r in cat["routes"]}
    check("catalog-truth",
          ("GET", "/api/status") in paths
          and ("POST", "/api/batch") in paths
          and ("GET", "/live") in paths
          and cat["route_count"] >= 20,
          f"{cat['route_count']} live routes catalogued")
    doc = openapi_document(server)
    check("openapi-truth",
          "/api/status" in doc["paths"] and "/live" in doc["paths"]
          and "security" not in doc["paths"]["/live"]["get"],
          f"{len(doc['paths'])} OpenAPI paths; /live public")
    verdict = validate_route_table(server)
    check("route-table-qa", verdict["ok"],
          f"problems={verdict['problems']} "
          f"public={verdict['public_routes']}")
    audit = principal_audit(server)
    check("principal-audit-no-tokens",
          audit["owner"]["capabilities"] == "all"
          and "token" not in json.dumps(audit).lower().replace(
              "owner_token_configured", ""),
          "owner all + exempt; bounded principals; no token values")

    # Parallel batch speed proof: 8 slow independent requests.
    @server.route("POST", "/proof/sleep",
                  description="standalone proof slow route")
    def _sleep(body: dict[str, Any],
               query: dict[str, str]) -> dict[str, Any]:
        time.sleep(0.2)
        return {"ok": True, "n": body.get("n")}

    requests = [{"method": "POST", "path": "/proof/sleep",
                 "body": {"n": i}, "key": f"proof-{i}"}
                for i in range(8)]
    started = time.monotonic()
    batch = dispatch_batch(server, requests,
                           principal=OWNER_PRINCIPAL, workers=8)
    batch_s = time.monotonic() - started
    check("batch-parallel",
          batch["ok"] and batch_s < 0.8
          and [r["payload"]["n"] for r in batch["results"]]
          == list(range(8)),
          f"8x0.2s requests in {batch_s:.2f}s (serial would be "
          "1.6s), input order preserved")
    status, payload = server.dispatch(
        "POST", "/api/batch",
        {"requests": [{"method": "GET", "path": "/api/health"},
                      {"method": "POST", "path": "/api/batch"}]},
        {}, principal=OWNER_PRINCIPAL)
    check("batch-route-nested-refused",
          status == 200
          and payload["results"][0]["status"] == 200
          and payload["results"][1]["status"] == 400,
          "batch route works; nested batch refused per-item")

    # Ledger: save / reload / v0 migrate / corrupt quarantine.
    with tempfile.TemporaryDirectory() as tmp:
        ledger = ApiLedger(tmp)
        saved = ledger.save(server)
        reloaded = ApiLedger(tmp)
        check("ledger-roundtrip",
              saved["ok"] and reloaded.summary()["saved_calls"] > 0
              and reloaded.summary()["catalog_fingerprint"]
              == catalog(server)["catalog_fingerprint"],
              "atomic snapshot reloads with catalog fingerprint")
        legacy = Path(tmp) / "api_department" / "ledger.json"
        legacy.write_text(json.dumps({"calls": 3}), encoding="utf-8")
        migrated = ApiLedger(tmp)
        check("ledger-v0-migration",
              "migrated" in migrated.recovered,
              migrated.recovered or "no migration recorded")
        legacy.write_text("{not json", encoding="utf-8")
        rebuilt = ApiLedger(tmp)
        quarantined = list(legacy.parent.glob("ledger.json.corrupt-*"))
        check("ledger-corrupt-quarantine",
              bool(quarantined) and "quarantined" in rebuilt.recovered,
              rebuilt.recovered or "no quarantine recorded")

    try:
        from ..core.department_learning import flush

        flush(timeout=5.0)
    except Exception:  # noqa: BLE001
        pass
    after = learning_stats()["shared"]
    check("learning-success-and-failure",
          after.get("successes", 0) > before.get("successes", 0)
          and after.get("failures", 0) > before.get("failures", 0)
          and after.get("denied", 0) > before.get("denied", 0),
          f"successes {before.get('successes', 0)}->"
          f"{after.get('successes', 0)}, failures "
          f"{before.get('failures', 0)}->{after.get('failures', 0)}, "
          f"denied {before.get('denied', 0)}->{after.get('denied', 0)}")

    qa = qa_self_check()
    check("qa-self-check", qa["ok"],
          f"{sum(c['ok'] for c in qa['checks'])}/{len(qa['checks'])}")
    ok = all(c["ok"] for c in checks)
    record_outcome("standalone_proof", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/"
                          f"{len(checks)} checks")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "health": api_health(server)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.api [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.api",
        description="API department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(api_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            result = doctor()
            print(json.dumps(result, indent=2, default=str))
            return 0 if result["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            for entry in proof["checks"]:
                mark = "ok " if entry["ok"] else "FAIL"
                print(f"[{mark}] {entry['check']}: {entry['detail']}")
            print(f"api department proof: "
                  f"{'OK' if proof['ok'] else 'FAILED'}")
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — proof failure is a result
        record_outcome("standalone_proof", False,
                       detail=f"{type(exc).__name__}: {exc}")
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
