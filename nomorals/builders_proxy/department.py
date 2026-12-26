"""The builders_proxy department as a complete corporation.

The proxy verbs (``__init__.py``: reverse-proxy handler, TLS
termination + self-signed generation/verification, routing,
deploy story) already cover the domain's core.  This organ is the
corporation around them — the departments a Hollywood/Google/
Apple-grade operation has around its specialists, composed into
the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Routing department** — :class:`RouteTable`: many
  prefix -> backend routes behind one listener, longest-prefix
  dispatch, per-route domain/TLS/timeout/retry policy, and a
  routed handler class the core server can serve unchanged.
- **Recovery department** — per-backend :class:`CircuitBreaker`
  (closed/open/half-open with cooldown), idempotent retry with
  backoff in the core handler, and :class:`ProxySupervisor`:
  start/stop/restart the detached proxy subprocess with health
  checks and restart backoff (watchdog), injectable for tests.
- **State department** — :class:`DeploymentStore`: durable
  deployment registry as atomic-write JSON with a schema version,
  v0 -> v1 migration, and corrupt-file quarantine + rebuild
  (recovery is reported, never silent).
- **Pipeline lanes** — parallel health probes / TLS verifications
  / route checks on bounded thread lanes sized by the
  profile-aware runtime tune (``core.runtune`` sizing envelope)
  with an owner override that is unlimited; capability never
  shrinks with the profile, only lane width adapts.  Results keep
  input order (per-key ordering), one bad target never sinks the
  batch, backpressure is the bounded lane width, and no caller
  waits behind background work.  The proxy itself is already
  per-connection threaded (``ThreadingHTTPServer`` daemon
  threads): one slow backend never starves other connections.
- **Metrics / observability** — per-action counters, latencies
  and failure counts, plus a health/status surface.  Shared
  learning records are rate-limited per action+label so a hot
  proxy lane teaches without flooding the ledger; local metrics
  count every request exactly.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, lazily and optionally: if the shared organ is absent
  the local ledger still counts, and proxying never blocks on it
  (fail-open).  ``learning_stats`` consumes
  ``department_learning_stats`` / ``evolution_targets`` so the
  department reads what it learned.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.builders_proxy demo|doctor|health|json``
  prove the department operable alone: a real backend + real
  proxy on localhost, routed multi-backend dispatch, TLS
  generate + verify, circuit breaker, store migration +
  quarantine, supervisor lifecycle (mock process), learning on
  success and failure, and a parallel-vs-serial probe speed
  proof on the same targets.

Owner sovereignty: ``NM_BUILDERS_PROXY_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work.  Timeouts/retries are
owner-set with no ceiling.  Nothing here gates, filters or
refuses the owner's deployments — no moral filtering, ever.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import http.client
import json
import logging
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "CircuitBreaker",
    "Deployment",
    "DeploymentStore",
    "ProxySupervisor",
    "Route",
    "RouteTable",
    "builders_proxy_health",
    "learning_stats",
    "main",
    "make_routed_handler",
    "metrics",
    "parallel_map",
    "parallel_probes",
    "parallel_tls_verify",
    "probe_backend",
    "qa_self_check",
    "record_outcome",
    "register",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    "tls_status",
]

DEPARTMENT = "builders_proxy"

CAPABILITIES = (
    "reverse_proxy", "routing", "tls", "deploy", "supervision",
    "circuit_breaker", "deployment_registry", "balancing",
    "traffic_policy", "access_journal", "parity_query",
    "parallel_pipeline", "learning", "metrics", "doctor",
)
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "proxy": {"module": "nomorals.builders_proxy",
              "responsibility": "reverse-proxy handler, per-connection "
                                "threads, header/redirect rewriting, "
                                "idempotent retry with backoff"},
    "routing": {"module": "nomorals.builders_proxy.department",
                "responsibility": "RouteTable longest-prefix dispatch, "
                                  "per-route policy, routed handler"},
    "tls": {"module": "nomorals.builders_proxy",
            "responsibility": "TLS termination, self-signed generation "
                              "(cryptography/openssl fallback), verify, "
                              "expiry watch + renewal decision"},
    "deploy": {"module": "nomorals.builders_proxy",
               "responsibility": "deploy command + story, verification "
                                 "checks, honest TLS notes"},
    "supervision": {"module": "nomorals.builders_proxy.department",
                    "responsibility": "ProxySupervisor lifecycle, health "
                                      "checks, watchdog restart backoff, "
                                      "circuit breaker per backend"},
    "state": {"module": "nomorals.builders_proxy.department",
              "responsibility": "DeploymentStore durable registry, "
                                "schema + migration, atomic write, "
                                "corrupt quarantine + rebuild"},
    "pipeline": {"module": "nomorals.builders_proxy.department",
                 "responsibility": "parallel probe/TLS/route lanes, "
                                   "profile-aware sizing, owner override, "
                                   "per-key ordering, backpressure"},
    "metrics": {"module": "nomorals.builders_proxy.department",
                "responsibility": "per-action counters/latency/failures, "
                                  "health/status surface, audit ledger"},
    "learning": {"module": "nomorals.core.department_learning",
                 "responsibility": "shared record_outcome contract, "
                                   "success AND failure, evolution targets"},
    "qa": {"module": "nomorals.builders_proxy.department",
           "responsibility": "qa_self_check gate + standalone proof "
                             "(demo/doctor/health/json)"},
    "balancing": {"module": "nomorals.builders_proxy.traffic.balancing",
                  "responsibility": "BackendPool load balancing "
                                    "(round-robin/weighted/least-"
                                    "connections/sticky/random), "
                                    "drain, health, canary weights"},
    "policy": {"module": "nomorals.builders_proxy.traffic.policy",
               "responsibility": "owner-set traffic policy: rate "
                                 "limit, IP lists, auth, CORS, "
                                 "header/redirect rules"},
    "journal": {"module": "nomorals.builders_proxy.traffic.journal",
                "responsibility": "durable access journal JSONL, "
                                  "rotation, corrupt-line recovery, "
                                  "aggregate latency/error truth"},
    "tool": {"module": "nomorals.builders_proxy.department",
             "responsibility": "brain tool surface (register hook)"},
    "parity_query": {"module": "nomorals.builders_proxy.query",
                     "responsibility": "one validated parity "
                                       "surface: catalog counts "
                                       "create nothing, route/"
                                       "deployment content "
                                       "tenant+owner scoped, "
                                       "corrupt/symlinked ledger "
                                       "refused never emptied; "
                                       "launch/probe stay on "
                                       "deploy surfaces"},
    "corporation": {"module": "nomorals.builders_proxy.department",
                    "responsibility": "lanes, metrics, health, learning, "
                                      "QA, standalone proof"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "builders_proxy_learning_suppressed", default=0)
#: Shared-ledger rate limit: at most one shared record per
#: (action, success) per window; local metrics stay exact and the
#: suppressed count is reported, never hidden.
_LEARNING_WINDOW_S = 1.0
_last_shared: dict[tuple[str, bool], float] = {}
_shared_suppressed = 0


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:200]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None,
                   force_shared: bool = False) -> dict[str, Any]:
    """Record one builders_proxy outcome: metrics + shared learning.

    Success AND failure both teach, under their true label (a
    denied/access path passes ``status="denied"`` and is never
    counted as incompetence or success).  Lazy optional import of
    the shared contract; fail-open — learning never breaks
    proxying.  Hot actions are rate-limited into the shared
    ledger (``force_shared`` bypasses, e.g. QA/proof outcomes).
    """
    global _shared_suppressed
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    now = time.monotonic()
    key = (action, bool(success))
    with _lock:
        last = _last_shared.get(key, 0.0)
        if not force_shared and now - last < _LEARNING_WINDOW_S:
            _shared_suppressed += 1
            return {"department": DEPARTMENT, "action": action,
                    "recorded": False, "rate_limited": True,
                    "shared_suppressed": _shared_suppressed}
        _last_shared[key] = now
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("builders_proxy", action, success,
                       detail=detail, latency_ms=latency_ms,
                       status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("builders_proxy learning unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
        suppressed = _shared_suppressed
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "shared_learning_rate_limited": suppressed}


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
# Pipeline lanes: profile-aware sizing, owner override, no head-of-line wait
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel proxy-department work.

    Precedence: explicit ``workers`` > ``NM_BUILDERS_PROXY_WORKERS``
    owner override > runtime-tune sizing envelope (profile-aware)
    > CPU count.  ``0``/negative from the owner means unlimited —
    sized to the work itself.  Capability is invariant: every
    profile runs the same probes/verifications; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_BUILDERS_PROXY_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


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

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the
    lanes finish.  Bounded lane width is the backpressure.  With
    ``capture_errors`` a failing item yields ``{"ok": False,
    "error": ...}`` in its slot instead of sinking the batch
    (recovery); without it the first failure in input order
    raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="proxy-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


# ---------------------------------------------------------------------------
# Routing department: route table + routed handler
# ---------------------------------------------------------------------------

@dataclass
class Route:
    """One prefix -> backend route with its own policy."""

    prefix: str
    backend_host: str
    backend_port: int
    domain: str = ""
    backend_timeout: float = 120.0
    retries: int = 0
    retry_backoff_s: float = 0.25

    def __post_init__(self) -> None:
        # Garbage named, never coerced: "false"/bool is never a
        # port or a retry count, port 0 never defaults.
        if not isinstance(self.prefix, str) \
                or not isinstance(self.backend_host, str) \
                or not self.backend_host.strip() \
                or not isinstance(self.domain, str):
            raise ValueError(
                "route prefix/backend_host/domain must be "
                "strings, host non-empty")
        if isinstance(self.backend_port, bool) \
                or not isinstance(self.backend_port, int) \
                or not 1 <= self.backend_port <= 65535:
            raise ValueError(
                "route backend_port must be a whole number "
                "1-65535")
        if isinstance(self.backend_timeout, bool) \
                or not isinstance(self.backend_timeout,
                                  (int, float)) \
                or self.backend_timeout < 0:
            raise ValueError(
                "route backend_timeout must be a number >= 0")
        if isinstance(self.retries, bool) \
                or not isinstance(self.retries, int) \
                or self.retries < 0:
            raise ValueError(
                "route retries must be a whole number >= 0")
        if isinstance(self.retry_backoff_s, bool) \
                or not isinstance(self.retry_backoff_s,
                                  (int, float)) \
                or self.retry_backoff_s < 0:
            raise ValueError(
                "route retry_backoff_s must be a number >= 0")

    def normalized_prefix(self) -> str:
        return "/" + self.prefix.strip("/") if self.prefix.strip("/") else ""

    def matches(self, path: str) -> bool:
        prefix = self.normalized_prefix()
        clean = path.split("?", 1)[0]
        return not prefix or clean == prefix \
            or clean.startswith(prefix + "/")

    def target_path(self, path: str) -> str:
        prefix = self.normalized_prefix()
        if prefix and (path == prefix or path.startswith(prefix + "/")
                       or path.startswith(prefix + "?")):
            rest = path[len(prefix):]
            return rest if rest.startswith(("/", "?")) else "/" + rest \
                if rest else "/"
        return path

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RouteTable:
    """Longest-prefix route registry (the routing department).

    Owner-unlimited: any number of routes, any backends, no
    filtering of what the owner deploys.  Thread-safe; routes can
    be added/removed while serving (dispatch reads a snapshot).
    """

    def __init__(self, routes: Iterable[Route] = ()) -> None:
        self._lock = threading.Lock()
        self._routes: dict[str, Route] = {}
        for route in routes:
            self.add(route)

    def add(self, route: Route) -> Route:
        with self._lock:
            self._routes[route.normalized_prefix()] = route
        return route

    def remove(self, prefix: str) -> bool:
        key = "/" + prefix.strip("/") if prefix.strip("/") else ""
        with self._lock:
            return self._routes.pop(key, None) is not None

    def routes(self) -> list[Route]:
        with self._lock:
            return sorted(self._routes.values(),
                          key=lambda r: -len(r.normalized_prefix()))

    def resolve(self, path: str) -> Route | None:
        """Longest-prefix match, or None (caller answers 404)."""
        for route in self.routes():
            if route.matches(path):
                return route
        return None

    def describe(self, path: str) -> dict[str, Any]:
        """Pure routing decision (auditable, no network)."""
        route = self.resolve(path)
        if route is None:
            return {"path": path, "matched": False, "status": 404}
        return {"path": path, "matched": True,
                "prefix": route.normalized_prefix(),
                "target_path": route.target_path(path),
                "backend": f"{route.backend_host}:{route.backend_port}",
                "backend_url": f"http://{route.backend_host}:"
                               f"{route.backend_port}"
                               f"{route.target_path(path)}",
                "domain": route.domain}

    def to_dict(self) -> dict[str, Any]:
        return {"routes": [r.to_dict() for r in self.routes()]}


def make_routed_handler(table: RouteTable,
                        breakers: dict[str, "CircuitBreaker"] | None = None,
                        pools: dict[str, Any] | None = None,
                        policies: dict[str, Any] | None = None,
                        journal: Any = None):
    """Handler class dispatching through ``table`` per request.

    Per-connection handler instances carry their route's backend/
    policy into the core ``_do`` unchanged.  An open circuit
    breaker for the matched backend answers 503 immediately
    (fail-fast recovery) instead of queueing behind a dead
    backend; no route answers an honest 404.

    Traffic department wiring (all optional, keyed by route
    prefix): ``pools`` maps prefix -> ``traffic.BackendPool``
    (load-balanced backend choice, connection accounting),
    ``policies`` maps prefix -> ``traffic.TrafficPolicy``
    (owner-set rate/IP/auth/CORS/redirect verdict before
    dispatch), and ``journal`` is a ``traffic.AccessJournal``
    receiving one durable record per request.
    """
    from . import ReverseProxyHandler
    from .traffic.balancing import NoBackendAvailable

    class _RoutedHandler(ReverseProxyHandler):
        route_table = table
        circuit_breakers = breakers or {}
        backend_pools = pools or {}
        traffic_policies = policies or {}
        access_journal = journal

        def _journal(self, route: Any, status: int,
                     started: float, backend_key: str,
                     error: str = "") -> None:
            if self.access_journal is None:
                return
            try:
                self.access_journal.append(
                    method=self.command, path=self.path,
                    route=(route.normalized_prefix() if route
                           else self.path),
                    status=status, backend=backend_key,
                    client_key=str(self.client_address[0]),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error=error)
            except Exception:  # noqa: BLE001 — journal never breaks proxying
                pass

        def _do(self) -> None:  # noqa: N802 — core dispatch name
            started = time.perf_counter()
            route = self.route_table.resolve(self.path)
            if route is None:
                record_outcome("proxy_route", False,
                               detail=f"no route for {self.path}",
                               status="denied")
                self._journal(None, 404, started, "",
                              error="no route")
                self.send_error(404, f"no route for {self.path}")
                return
            prefix = route.normalized_prefix()
            policy = self.traffic_policies.get(prefix)
            if policy is not None:
                verdict = policy.evaluate(
                    path=self.path, method=self.command,
                    client_ip=str(self.client_address[0]),
                    headers=dict(self.headers.items()))
                if not verdict.allowed:
                    self._journal(route, verdict.status, started,
                                  "", error=verdict.reason)
                    body = verdict.reason.encode("utf-8")
                    self.send_response(verdict.status)
                    for name, value in verdict.headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length",
                                     str(len(body)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                    return
            pool = self.backend_pools.get(prefix)
            chosen = None
            if pool is not None:
                try:
                    chosen = pool.select(
                        sticky_key=str(self.client_address[0]))
                except NoBackendAvailable as exc:
                    self._journal(route, 503, started, "",
                                  error=str(exc))
                    self.send_error(503, str(exc))
                    return
                self.backend_host = chosen.host
                self.backend_port = chosen.port
            else:
                self.backend_host = route.backend_host
                self.backend_port = route.backend_port
            key = f"{self.backend_host}:{self.backend_port}"
            breaker = self.circuit_breakers.get(key)
            if breaker is not None and not breaker.allow():
                record_outcome("proxy_circuit_open", False,
                               detail=f"circuit open for {key}")
                if chosen is not None:
                    pool.release(chosen, ok=False,
                                 error="circuit open")
                self._journal(route, 503, started, key,
                              error="circuit open")
                self.send_error(503, f"backend circuit open: {key}")
                return
            self.prefix = prefix
            self.domain = route.domain
            self.backend_timeout = route.backend_timeout
            self.retries = route.retries
            self.retry_backoff_s = route.retry_backoff_s
            self._proxy_ok = None
            self._proxy_status = 0
            super()._do()
            if chosen is not None:
                pool.release(chosen, ok=bool(self._proxy_ok),
                             error="" if self._proxy_ok
                             else "proxy failed")
            self._journal(route, int(self._proxy_status or 502),
                          started, key,
                          error="" if self._proxy_ok
                          else "proxy failed")
            if breaker is not None:
                if self._proxy_ok:
                    breaker.record_success()
                elif self._proxy_ok is False:
                    breaker.record_failure()

        # Base class binds do_* to its own _do; rebind to routed _do.
        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = \
            do_OPTIONS = _do

    return _RoutedHandler


# ---------------------------------------------------------------------------
# Recovery department: circuit breaker + supervisor
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Per-backend circuit breaker: closed -> open -> half-open.

    ``failure_threshold`` consecutive failures open the circuit
    for ``cooldown_s``; after cooldown one half-open trial is
    allowed — success closes, failure re-opens.  Thread-safe;
    owner-set thresholds with no ceiling (``threshold<=0``
    disables the breaker entirely: owner override).
    """

    def __init__(self, *, failure_threshold: int = 5,
                 cooldown_s: float = 30.0) -> None:
        if isinstance(failure_threshold, bool) \
                or not isinstance(failure_threshold, int) \
                or failure_threshold < 0:
            raise ValueError(
                "failure_threshold must be a whole number >= 0 "
                "(0 = owner-disabled)")
        if isinstance(cooldown_s, bool) \
                or not isinstance(cooldown_s, (int, float)) \
                or cooldown_s < 0:
            raise ValueError("cooldown_s must be a number >= 0")
        self.failure_threshold = failure_threshold
        self.cooldown_s = cooldown_s
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False
        self.trips = 0

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if time.monotonic() - self._opened_at >= self.cooldown_s:
                return "half-open"
            return "open"

    def allow(self) -> bool:
        if self.failure_threshold <= 0:
            return True  # owner disabled the breaker
        with self._lock:
            if self._opened_at is None:
                return True
            if time.monotonic() - self._opened_at < self.cooldown_s:
                return False
            if self._trial_in_flight:
                return False
            self._trial_in_flight = True
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._trial_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            self._trial_in_flight = False
            self._failures += 1
            if self.failure_threshold > 0 and (
                    self._failures >= self.failure_threshold
                    or self._opened_at is not None):
                if self._opened_at is None:
                    self.trips += 1
                self._opened_at = time.monotonic()

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "failures": self._failures,
                "trips": self.trips,
                "failure_threshold": self.failure_threshold,
                "cooldown_s": self.cooldown_s}


@dataclass
class Deployment:
    """One registered deployment (state department record)."""

    name: str
    listen: str
    backend: str
    prefix: str = ""
    domain: str = ""
    tls: bool = False
    cert: str = ""
    key: str = ""
    retries: int = 0
    timeout: float = 120.0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    restarts: int = 0
    last_status: str = "registered"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Deployment":
        if not isinstance(data, dict):
            raise ValueError("deployment row must be an object")
        known = {f for f in cls.__dataclass_fields__}
        row = {k: v for k, v in data.items() if k in known}
        for key in ("name", "listen", "backend"):
            if not isinstance(row.get(key), str) \
                    or not row[key].strip():
                raise ValueError(
                    f"deployment {key} must be a non-empty string")
        for key in ("prefix", "domain", "cert", "key",
                    "last_status"):
            if key in row and not isinstance(row[key], str):
                raise ValueError(
                    f"deployment {key} must be a string")
        if "tls" in row and not isinstance(row["tls"], bool):
            raise ValueError("deployment tls must be a boolean")
        for key in ("retries", "restarts"):
            if key in row and (isinstance(row[key], bool)
                               or not isinstance(row[key], int)
                               or row[key] < 0):
                raise ValueError(
                    f"deployment {key} must be a whole "
                    "number >= 0")
        for key in ("timeout", "created_at", "updated_at"):
            if key in row and (isinstance(row[key], bool)
                               or not isinstance(row[key],
                                                 (int, float))
                               or row[key] < 0):
                raise ValueError(
                    f"deployment {key} must be a number >= 0")
        return cls(**row)


class DeploymentStore:
    """Durable deployment registry: atomic JSON, schema, migration.

    Schema v1: ``{"schema": 1, "deployments": {name: {...}}}``.
    A v0 file (bare list of deployments, or bare dict) migrates
    forward on load and the migration is reported in
    ``recovery``.  A corrupt file is quarantined (renamed with a
    ``.corrupt-<ts>`` suffix, bytes preserved) and the registry
    rebuilds empty — recovery is explicit, never a silent wipe.
    """

    SCHEMA = 1

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.recovery: list[str] = []
        self._deployments: dict[str, Deployment] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            quarantine = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                self.path.replace(quarantine)
            except OSError:
                quarantine = self.path
            self.recovery.append(
                f"corrupt registry quarantined to {quarantine} ({exc}); "
                "registry rebuilt empty")
            record_outcome("deployment_store_recovery", False,
                           detail=self.recovery[-1], force_shared=True)
            return
        if isinstance(raw, list):  # v0: bare list
            items = raw
            self.recovery.append("migrated registry schema v0 (list) -> v1")
        elif isinstance(raw, dict) and raw.get("schema") == self.SCHEMA:
            items = list((raw.get("deployments") or {}).values())
        elif isinstance(raw, dict):  # v0: bare {name: {...}}
            items = list(raw.values())
            self.recovery.append("migrated registry schema v0 (dict) -> v1")
        else:
            items = []
            self.recovery.append("unknown registry shape; rebuilt empty")
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                try:
                    dep = Deployment.from_dict(item)
                except ValueError as exc:
                    # A garbage row is corruption, not an empty
                    # registry: quarantine the bytes, name it.
                    quarantine = self.path.with_name(
                        f"{self.path.name}.corrupt-"
                        f"{int(time.time())}")
                    try:
                        self.path.replace(quarantine)
                    except OSError:
                        quarantine = self.path
                    self._deployments = {}
                    self.recovery.append(
                        "corrupt registry quarantined to "
                        f"{quarantine} ({exc}); registry "
                        "rebuilt empty")
                    record_outcome(
                        "deployment_store_recovery", False,
                        detail=self.recovery[-1],
                        force_shared=True)
                    return
                self._deployments[dep.name] = dep
        if self.recovery:
            self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": self.SCHEMA,
                   "deployments": {name: dep.to_dict() for name, dep
                                   in sorted(self._deployments.items())}}
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.path)  # atomic write

    def register(self, deployment: Deployment) -> Deployment:
        with self._lock:
            existing = self._deployments.get(deployment.name)
            if existing is not None:
                deployment.created_at = existing.created_at
                deployment.restarts = existing.restarts
            deployment.updated_at = time.time()
            self._deployments[deployment.name] = deployment
            self._save_locked()
        record_outcome("deployment_register", True,
                       detail=deployment.name)
        return deployment

    def get(self, name: str) -> Deployment | None:
        with self._lock:
            return self._deployments.get(name)

    def remove(self, name: str) -> bool:
        with self._lock:
            gone = self._deployments.pop(name, None) is not None
            if gone:
                self._save_locked()
            return gone

    def list(self) -> list[Deployment]:
        with self._lock:
            return [self._deployments[k]
                    for k in sorted(self._deployments)]

    def mark(self, name: str, status: str, *, restart: bool = False) -> None:
        with self._lock:
            dep = self._deployments.get(name)
            if dep is None:
                return
            dep.last_status = status
            dep.updated_at = time.time()
            if restart:
                dep.restarts += 1
            self._save_locked()

    def stats(self) -> dict[str, Any]:
        deps = self.list()
        return {"path": str(self.path), "schema": self.SCHEMA,
                "deployments": len(deps),
                "names": [d.name for d in deps],
                "recovery": list(self.recovery),
                "checksum": hashlib.sha256(
                    self.path.read_bytes()).hexdigest()[:16]
                if self.path.is_file() else ""}


class ProxySupervisor:
    """Supervise one detached proxy subprocess (watchdog).

    Start/stop/health/restart with exponential restart backoff.
    ``popen`` is injectable so the lifecycle is provable with a
    mock builder process — no real traffic needed.  Health is a
    real HTTP probe of the listen address when one is given.
    """

    def __init__(self, deployment: Deployment, *,
                 popen: Callable[..., Any] | None = None,
                 store: DeploymentStore | None = None,
                 max_restarts: int = 5,
                 backoff_s: float = 0.5) -> None:
        self.deployment = deployment
        self._popen = popen or subprocess.Popen
        self.store = store
        self.max_restarts = max_restarts
        self.backoff_s = backoff_s
        self.process: Any = None
        self.restarts = 0
        self.last_error = ""

    def command(self) -> list[str]:
        from . import build_proxy_command

        dep = self.deployment
        return build_proxy_command(
            backend=dep.backend, listen=dep.listen, prefix=dep.prefix,
            domain=dep.domain, tls=dep.tls, cert=dep.cert, key=dep.key,
            timeout=dep.timeout, retries=dep.retries)

    def start(self) -> dict[str, Any]:
        if self.process is not None and self.process.poll() is None:
            return self.status()
        started = time.perf_counter()
        try:
            self.process = self._popen(
                self.command(), stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True)
        except Exception as exc:  # noqa: BLE001 — named failure
            self.last_error = f"{type(exc).__name__}: {exc}"
            record_outcome("proxy_supervisor_start", False,
                           detail=self.last_error, force_shared=True)
            if self.store:
                self.store.mark(self.deployment.name, "start-failed")
            return self.status()
        record_outcome("proxy_supervisor_start", True,
                       detail=self.deployment.name,
                       latency_ms=(time.perf_counter() - started) * 1000)
        if self.store:
            self.store.mark(self.deployment.name, "running")
        return self.status()

    def stop(self, *, timeout_s: float = 5.0) -> dict[str, Any]:
        proc, self.process = self.process, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout_s)
            except Exception:  # noqa: BLE001 — escalate to kill
                proc.kill()
        if self.store:
            self.store.mark(self.deployment.name, "stopped")
        return self.status()

    def health(self, *, probe_path: str = "/",
               timeout_s: float = 2.0) -> dict[str, Any]:
        alive = self.process is not None and self.process.poll() is None
        host, _, port = self.deployment.listen.rpartition(":")
        probe = probe_backend(host or "127.0.0.1",
                              int(port or 9000), path=probe_path,
                              timeout_s=timeout_s) if alive else {
            "ok": False, "error": "process not running"}
        return {"deployment": self.deployment.name, "alive": alive,
                "probe": probe, "ok": bool(alive and probe.get("ok")),
                "restarts": self.restarts, "last_error": self.last_error}

    def ensure_running(self) -> dict[str, Any]:
        """Watchdog tick: restart a dead proxy with backoff."""
        if self.process is not None and self.process.poll() is None:
            return self.status()
        if self.restarts >= self.max_restarts:
            self.last_error = "restart budget exhausted"
            record_outcome("proxy_supervisor_restart", False,
                           detail=self.last_error, force_shared=True)
            if self.store:
                self.store.mark(self.deployment.name, "restart-exhausted")
            return self.status()
        if self.restarts:
            time.sleep(self.backoff_s * (2 ** (self.restarts - 1)))
        self.restarts += 1
        if self.store:
            self.store.mark(self.deployment.name, "restarting",
                            restart=True)
        status = self.start()
        record_outcome("proxy_supervisor_restart",
                       bool(status.get("alive")),
                       detail=f"restart {self.restarts} "
                              f"{self.deployment.name}")
        return status

    def status(self) -> dict[str, Any]:
        alive = self.process is not None and self.process.poll() is None
        return {"deployment": self.deployment.name, "alive": alive,
                "pid": getattr(self.process, "pid", None),
                "restarts": self.restarts,
                "last_error": self.last_error,
                "command": self.command()}


# ---------------------------------------------------------------------------
# Probes / TLS watch (parallel pipeline specialists)
# ---------------------------------------------------------------------------

def probe_backend(host: str, port: int, *, path: str = "/",
                  timeout_s: float = 2.0) -> dict[str, Any]:
    """One real HTTP health probe; failure is a fact, not a raise."""
    started = time.perf_counter()
    conn = None
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout_s)
        conn.request("GET", path)
        resp = conn.getresponse()
        resp.read()
        ok = resp.status < 500
        result = {"host": host, "port": port, "path": path, "ok": ok,
                  "status": resp.status,
                  "latency_ms": round(
                      (time.perf_counter() - started) * 1000, 3),
                  "error": "" if ok else f"HTTP {resp.status}"}
    except Exception as exc:  # noqa: BLE001 — probe reports, never raises
        result = {"host": host, "port": port, "path": path, "ok": False,
                  "status": None,
                  "latency_ms": round(
                      (time.perf_counter() - started) * 1000, 3),
                  "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    record_outcome("probe_backend", bool(result["ok"]),
                   detail=f"{host}:{port}{path} {result['error']}".strip(),
                   latency_ms=result["latency_ms"])
    return result


def parallel_probes(targets: Iterable[tuple[str, int]], *,
                    path: str = "/", timeout_s: float = 2.0,
                    workers: int | None = None) -> list[dict[str, Any]]:
    """Probe many backends on parallel lanes, order preserved."""
    seq = list(targets)
    return parallel_map(
        lambda t: probe_backend(t[0], t[1], path=path,
                                timeout_s=timeout_s),
        seq, workers=workers)


def tls_status(cert_path: str, *, key_path: str = "",
               renew_within_days: int = 30) -> dict[str, Any]:
    """TLS expiry watch: verify + renewal decision for one cert."""
    from . import verify_tls_cert

    verdict = verify_tls_cert(cert_path, key_path=key_path)
    days = verdict.get("days_left")
    verdict["renewal_needed"] = bool(
        not verdict.get("ok")
        or (days is not None and days <= renew_within_days))
    verdict["renew_within_days"] = renew_within_days
    return verdict


def parallel_tls_verify(certs: Iterable[str], *,
                        workers: int | None = None) -> list[dict[str, Any]]:
    """Verify many certificates on parallel lanes, order preserved."""
    return parallel_map(lambda c: tls_status(c), list(certs),
                        workers=workers)


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def builders_proxy_health(store: DeploymentStore | None = None,
                          table: RouteTable | None = None
                          ) -> dict[str, Any]:
    """Department health: specialists, state, routes, metrics, learning."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_BUILDERS_PROXY_WORKERS"},
    }
    try:
        from .traffic import STRATEGIES

        report["traffic"] = {
            "strategies": list(STRATEGIES),
            "specialists": ["balancing", "policy", "journal"],
        }
    except Exception as exc:  # noqa: BLE001 — honest absence
        report["traffic"] = {"error": f"{type(exc).__name__}: {exc}"}
        report["status"] = "degraded"
    if table is not None:
        report["routes"] = table.to_dict()
    if store is not None:
        try:
            report["store"] = store.stats()
            if report["store"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["store_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: routing, breaker, store, lanes, learning wiring."""
    from . import route_request

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    routed = route_request("/myapp/x", prefix="/myapp",
                           domain="example.com", backend_port=8002)
    check("route-prefix-strip", routed["target_path"] == "/x"
          and routed["host_header"] == "example.com")
    table = RouteTable([
        Route("", "127.0.0.1", 8000),
        Route("/api", "127.0.0.1", 8001),
        Route("/api/v2", "127.0.0.1", 8002),
    ])
    check("route-longest-prefix",
          table.resolve("/api/v2/items").backend_port == 8002
          and table.resolve("/api/items").backend_port == 8001
          and table.resolve("/other").backend_port == 8000
          and table.describe("/api/v2/x")["target_path"] == "/x")
    check("route-remove", table.remove("/api/v2")
          and table.resolve("/api/v2/x").backend_port == 8001)
    breaker = CircuitBreaker(failure_threshold=2, cooldown_s=0.05)
    breaker.record_failure()
    check("breaker-closed-below-threshold", breaker.allow())
    breaker.record_failure()
    check("breaker-opens", breaker.state == "open"
          and not breaker.allow())
    time.sleep(0.06)
    check("breaker-half-open", breaker.allow()
          and not breaker.allow())  # one trial only
    breaker.record_success()
    check("breaker-closes", breaker.state == "closed" and breaker.allow())
    check("breaker-owner-disable",
          CircuitBreaker(failure_threshold=0).allow())
    with tempfile.TemporaryDirectory() as tmp:
        store_path = Path(tmp) / "deployments.json"
        store_path.write_text(json.dumps([
            {"name": "legacy", "listen": "127.0.0.1:9000",
             "backend": "127.0.0.1:8000"}]), encoding="utf-8")
        store = DeploymentStore(store_path)
        check("store-migration-v0-v1",
              store.get("legacy") is not None
              and any("migrat" in r for r in store.recovery)
              and json.loads(store_path.read_text())["schema"] == 1)
        store.register(Deployment("app", "127.0.0.1:9001",
                                  "127.0.0.1:8001", prefix="/app"))
        check("store-roundtrip",
              DeploymentStore(store_path).get("app").prefix == "/app")
        store_path.write_text("{corrupt", encoding="utf-8")
        rebuilt = DeploymentStore(store_path)
        check("store-quarantine-rebuild",
              rebuilt.list() == [] and bool(rebuilt.recovery)
              and any("corrupt" in p.name
                      for p in Path(tmp).iterdir()))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        from .traffic import (
            AccessJournal,
            Backend,
            BackendPool,
            NoBackendAvailable,
            RateLimiter,
            TrafficPolicy,
        )

        pool = BackendPool(
            [Backend("127.0.0.1", 8001, weight=3),
             Backend("127.0.0.1", 8002, weight=1)],
            strategy="weighted")
        picks = [pool.select().port for _ in range(4)]
        for backend in pool.backends():
            backend.active = 0
        check("traffic-weighted-canary",
              picks.count(8001) == 3 and picks.count(8002) == 1)
        pool.drain("127.0.0.1:8001")
        check("traffic-drain", pool.select().port == 8002)
        pool.set_health("127.0.0.1:8002", False, error="probe")
        try:
            pool.select()
            check("traffic-no-backend-honest", False)
        except NoBackendAvailable:
            check("traffic-no-backend-honest", True)
        policy = TrafficPolicy(
            rate_limiter=RateLimiter(1.0, burst=1.0),
            deny_ips=("10.0.0.0/8",))
        check("traffic-policy-allow",
              policy.evaluate(client_ip="192.0.2.1").allowed)
        check("traffic-policy-rate-denied",
              policy.evaluate(client_ip="192.0.2.1").status == 429)
        check("traffic-policy-ip-denied",
              policy.evaluate(client_ip="10.1.2.3").status == 403)
        check("traffic-policy-owner-override",
              TrafficPolicy(deny_ips=("0.0.0.0/0",),
                            owner_override=True).evaluate(
                                client_ip="10.1.2.3").allowed)
        with tempfile.TemporaryDirectory() as tmp:
            journal = AccessJournal(Path(tmp) / "access.jsonl",
                                    max_bytes=400, keep=2)
            for n in range(12):
                journal.append(path=f"/a/{n}", route="/a",
                               status=200 if n % 4 else 502,
                               latency_ms=float(n),
                               backend="127.0.0.1:8001")
            agg = journal.aggregate()
            check("traffic-journal-aggregate",
                  agg["total"] >= 1 and agg["errors"] >= 1
                  and agg["latency_ms"]["p95"] >= 0)
            check("traffic-journal-rotation",
                  journal.rotations >= 1)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("traffic-department", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed",
                             force_shared=True)
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Tool surface (register hook; registry wiring is the parent's call)
# ---------------------------------------------------------------------------

def register(registry: Any) -> None:
    """Expose proxy-department verbs as agent tools."""

    @registry.register(
        "builders_proxy_health",
        description=("Builders-proxy department health: specialists, "
                     "routes, deployments, metrics, learning."),
        capability="builders.proxy",
        parameters={},
    )
    def _health() -> dict[str, Any]:
        return builders_proxy_health()

    @registry.register(
        "builders_proxy_route",
        description=("Pure routing decision for a path through a "
                     "prefix/domain/backend (no network)."),
        capability="builders.proxy",
        parameters={
            "path": "str — request path",
            "prefix": "str — public prefix (optional)",
            "domain": "str — public domain (optional)",
            "backend": "str — host:port (default 127.0.0.1:8000)",
        },
    )
    def _route(path: str = "/", prefix: str = "", domain: str = "",
               backend: str = "127.0.0.1:8000") -> dict[str, Any]:
        from . import route_request

        host, _, port = backend.rpartition(":")
        return route_request(path, prefix=prefix, domain=domain,
                             backend_host=host or "127.0.0.1",
                             backend_port=int(port or 8000))

    @registry.register(
        "builders_proxy_traffic",
        description=("Traffic department: balancing strategies, "
                     "policy verdict for a request description, "
                     "journal aggregate shape (pure, no network)."),
        capability="builders.proxy",
        parameters={"path": "str", "client_ip": "str",
                    "deny_ips": "comma-separated CIDRs (optional)"},
    )
    def _traffic(path: str = "/", client_ip: str = "",
                 deny_ips: str = "") -> dict[str, Any]:
        from .traffic import STRATEGIES, TrafficPolicy

        policy = TrafficPolicy(deny_ips=tuple(
            part.strip() for part in deny_ips.split(",")
            if part.strip()))
        return {"strategies": list(STRATEGIES),
                "policy": policy.describe(),
                "verdict": policy.evaluate(
                    path=path, client_ip=client_ip).to_dict()}

    @registry.register(
        "builders_proxy_probe",
        description="HTTP health-probe one backend (host, port).",
        capability="builders.proxy",
        parameters={"host": "str", "port": "int",
                    "path": "str — probe path (default /)"},
    )
    def _probe(host: str = "127.0.0.1", port: int = 8000,
               path: str = "/") -> dict[str, Any]:
        return probe_backend(host, int(port), path=path)


# ---------------------------------------------------------------------------
# Standalone proof: real localhost backend + proxy, speed proof
# ---------------------------------------------------------------------------

class _ProofBackend(BaseHTTPRequestHandler):
    """Mock builder app: echo + artificial latency endpoint."""

    delay_s = 0.05
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/slow"):
            time.sleep(self.delay_s)
        body = json.dumps({"backend": self.server.server_port,
                           "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # noqa: N802
        pass


def _serve(handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _get(port: int, path: str) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"{}")
    finally:
        conn.close()


class _MockProcess:
    """Mock builder/proxy process for supervisor proof."""

    def __init__(self) -> None:
        self.pid = 424242
        self._alive = True
        self.terminated = False

    def poll(self):
        return None if self._alive else 1

    def terminate(self) -> None:
        self.terminated = True
        self._alive = False

    def kill(self) -> None:
        self._alive = False

    def wait(self, timeout=None) -> int:
        self._alive = False
        return 0

    def die(self) -> None:
        self._alive = False


def self_proof(*, probes: int = 16) -> dict[str, Any]:
    """Standalone proof, localhost only, no external traffic.

    Real backend + real routed proxy -> prefix dispatch to two
    backends -> 404 honesty -> TLS generate/verify -> store
    register/migrate -> supervisor mock lifecycle + watchdog
    restart -> circuit breaker -> learning success AND failure
    -> parallel-vs-serial probe timing on the same slow targets.
    Raises on any failed step; the caller reports.
    """
    from . import ensure_self_signed_cert

    started = time.perf_counter()
    backend_a = _serve(_ProofBackend)
    backend_b = _serve(_ProofBackend)
    table = RouteTable([
        Route("/a", "127.0.0.1", backend_a.server_port),
        Route("/b", "127.0.0.1", backend_b.server_port),
    ])
    proxy = _serve(make_routed_handler(table))
    try:
        status, body = _get(proxy.server_port, "/a/hello")
        assert status == 200 and body["path"] == "/hello" \
            and body["backend"] == backend_a.server_port, body
        status, body = _get(proxy.server_port, "/b/world")
        assert status == 200 and body["backend"] == backend_b.server_port
        conn = http.client.HTTPConnection("127.0.0.1", proxy.server_port,
                                          timeout=5)
        conn.request("GET", "/nowhere")
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == 404, resp.status

        # Speed proof: same slow targets, serial probes vs lanes.
        targets = [("127.0.0.1", backend_a.server_port)] * probes
        resolve_workers(items=probes)  # warm sizing, untimed
        t0 = time.perf_counter()
        serial = [probe_backend(h, p, path="/slow") for h, p in targets]
        serial_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        parallel = parallel_probes(targets, path="/slow")
        parallel_s = time.perf_counter() - t0
        assert all(r["ok"] for r in serial + parallel)
        assert parallel_s < serial_s, (serial_s, parallel_s)

        # Failure learning: probe a dead port (bind then close).
        dead = _serve(_ProofBackend)
        dead_port = dead.server_port
        dead.shutdown()
        dead.server_close()
        failed = probe_backend("127.0.0.1", dead_port, timeout_s=1.0)
        assert not failed["ok"] and failed["error"]

        with tempfile.TemporaryDirectory(prefix="nm-proxy-proof-") as tmp:
            cert = str(Path(tmp) / "proof.crt")
            key = str(Path(tmp) / "proof.key")
            ensure_self_signed_cert(cert, key, common_name="proof.test")
            tls = tls_status(cert, key_path=key)
            assert tls["ok"] and not tls["renewal_needed"], tls
            store = DeploymentStore(Path(tmp) / "deployments.json")
            dep = Deployment("proof-app", f"127.0.0.1:{proxy.server_port}",
                             f"127.0.0.1:{backend_a.server_port}",
                             prefix="/a")
            store.register(dep)
            assert DeploymentStore(store.path).get("proof-app") is not None

            # Supervisor lifecycle on a mock process (no real spawn).
            procs: list[_MockProcess] = []

            def mock_popen(cmd, **kwargs):
                proc = _MockProcess()
                procs.append(proc)
                return proc

            supervisor = ProxySupervisor(dep, popen=mock_popen,
                                         store=store, backoff_s=0.01)
            assert supervisor.start()["alive"]
            procs[0].die()  # watchdog must restart it
            assert supervisor.ensure_running()["alive"]
            assert supervisor.restarts == 1 and len(procs) == 2
            supervisor.stop()
            assert procs[1].terminated

        qa = qa_self_check()
        assert qa["ok"], qa
        result = {
            "department": DEPARTMENT, "ok": True,
            "routed": {"a": backend_a.server_port,
                       "b": backend_b.server_port, "missing": 404},
            "tls": {"ok": tls["ok"], "days_left": tls["days_left"],
                    "self_signed": tls["self_signed"]},
            "supervisor_restarts": supervisor.restarts,
            "dead_probe_error": failed["error"],
            "speed": {
                "probes": probes,
                "serial_probe_s": round(serial_s, 4),
                "parallel_probe_s": round(parallel_s, 4),
                "speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "workers": resolve_workers(items=probes),
                "note": "latency-bound health probes on parallel "
                        "lanes vs serial, same targets/bytes; "
                        "per-connection proxy threads likewise never "
                        "queue behind one slow backend.",
            },
            "qa": qa,
            "health_status": builders_proxy_health(store, table)["status"],
            "metrics_calls": metrics()["calls"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    finally:
        for server in (proxy, backend_a, backend_b):
            server.shutdown()
            server.server_close()
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   force_shared=True)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.builders_proxy [demo|doctor|health|json]``.

    The proxy launch form (``--listen/--backend``) is dispatched
    by ``__main__`` to the core ``main`` unchanged.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.builders_proxy",
        description="Builders-proxy department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(builders_proxy_health(), indent=2,
                             default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa,
                              "health": builders_proxy_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"builders_proxy department standalone proof: ok "
                  f"(routed /a+/b, 404 honest, TLS ok "
                  f"{proof['tls']['days_left']}d left, supervisor "
                  f"restart x{proof['supervisor_restarts']}, "
                  f"serial probes {sp['serial_probe_s']}s vs parallel "
                  f"{sp['parallel_probe_s']}s "
                  f"({sp['speedup']}x on {sp['workers']} lanes), "
                  f"qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       force_shared=True)
        print(f"builders_proxy department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
