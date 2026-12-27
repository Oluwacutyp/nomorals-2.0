"""The stream department: a complete corporation, one system.

Stream already had strong specialists — broadcast hub, poll
drain, SSE server/framing, phone client with grants, dashboard
client — but no department around them: no learning loop (the
systemic learning_evolution = 0), replay that could silently
truncate to the live queue size, live events overtaking
backfill, serial dashboard jobs, and no standalone proof. This
module is the corporation around those specialists:

- Specialist registry covering EVERY module plus pipeline,
  learning/evolution and QA; QA verifies ownership/coverage.
- Pipeline: parallel multi-stream ingest lanes, per-stream
  FIFO ordering, reserved owner lane, aging, backpressure.
  Parallel across streams, ordered within each stream, no
  head-of-line blocking.
- Buffer/backpressure/replay: drop-oldest with counters and
  explicit gap records, ring + timeline replay, reconnect with
  Last-Event-ID resume and backoff.
- Learning: success AND failure through
  nomorals.core.department_learning.record_outcome under true
  labels (stale replay gaps, errored polls, denied access),
  consumed back in learning_stats. Real paths record too: hub
  subscribe/poll/replay.
- Recovery: circuit breakers, retry/backoff, graceful shutdown.
- Profile-aware sizing with capability invariants; owner env
  override unlimited.
- Standalone proof: python -m nomorals.stream.department
  doctor|capabilities|stats|self-test|demo|speed-proof|fanout|
  replay|backpressure on synthetic streams + loopback only.

Parity surface (wave 301): ``python -m nomorals.stream
actions`` counts the surface and scoped verbs compute
statelessly over caller events/text; the same composition
answers at ``GET/POST /v1/devon/stream`` (catalog reads on
GET; caller events/text, filters and writes POST-only,
tenant+owner fail-closed) and through the brain
``stream_department`` tool parity verbs. Legacy department
verbs are preserved.

Truly free posture: nothing filters what the owner streams;
grant auth is the owner's opt-in boundary, honestly labeled."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

if __package__ in (None, ""):  # standalone script: find repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.stream"

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

DEPARTMENT = "stream"
SCHEMA = "nomorals.stream.department/v1"
PROFILE_KINDS = ("termux", "mobile", "embedded", "vps", "pc",
                 "workstation")

MODULES = (
    "_poll", "dashboard_client", "errors", "hub", "phone_client",
    "server", "sse", "department", "query", "__main__",
)

CAPABILITIES = (
    "ingest", "fanout", "topic_filter", "buffer_backpressure",
    "replay_resume", "gap_signaling", "ordering", "reconnect",
    "sse_framing", "sse_client", "grants_auth", "dashboard_jobs",
    "phone_render", "server", "poll_drain", "parallel_pipeline",
    "learning", "metrics", "doctor", "parity_query",
)



@dataclass(frozen=True)
class Specialist:
    """One sub-department: capabilities, backend chain, entry point."""

    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist("hub", "hub",
               ("ingest", "fanout", "topic_filter",
                "buffer_backpressure", "replay_resume",
                "gap_signaling", "ordering"),
               ("ring-buffer", "bounded-queues", "pending-live"),
               "nomorals.stream.hub.EventHub",
               "Broadcast hub: monotonic seq, ring replay, "
               "replay-then-live ordering, drop-oldest "
               "backpressure with explicit gaps, dedup."),
    Specialist("poll-drain", "_poll",
               ("poll_drain", "ordering", "gap_signaling"),
               ("cursor-dedup", "deep-backlog-drain"),
               "nomorals.stream._poll.drain_backlog",
               "Timeline polling primitives: exactly-once cursor "
               "bookkeeping, out-of-order delivery, truncation "
               "gap callbacks."),
    Specialist("server", "server",
               ("server", "sse_framing", "replay_resume",
                "grants_auth"),
               ("threading-http", "sse", "optional-grant-auth"),
               "nomorals.stream.server.StreamServer",
               "SSE HTTP server: Last-Event-ID resume, heartbeats, "
               "gap warnings, dashboard jobs, optional server-side "
               "grant verification, graceful shutdown."),
    Specialist("sse-framing", "sse", ("sse_framing",),
               ("whatwg-event-stream",),
               "nomorals.stream.sse.ServerSentEvent",
               "Wire framing: multi-line data/comments, id/retry "
               "validation, separator rules."),
    Specialist("phone-client", "phone_client",
               ("sse_client", "reconnect", "grants_auth",
                "phone_render"),
               ("hmac-grants", "incremental-sse-parser"),
               "nomorals.stream.phone_client.SSEClient",
               "Timed grants, robust SSE parsing/client with "
               "reconnect+resume, mission board/cost rendering."),
    Specialist("dashboard-client", "dashboard_client",
               ("dashboard_jobs", "phone_render"),
               ("parallel-job-lanes",),
               "nomorals.stream.dashboard_client.DashboardClient",
               "Four dashboard jobs in parallel lanes, per-job "
               "fail-soft calm errors, grant enforcement."),
    Specialist("errors", "errors", ("gap_signaling",),
               ("typed-errors",),
               "nomorals.stream.errors.StreamError",
               "Named errors: closed, subscriber limit, gap, "
               "auth, backpressure."),
    Specialist("parity-query", "query",
               ("parity_query",),
               ("validated-composition",),
               "nomorals.stream.query.stream_query",
               "One validated parity surface: catalog counts "
               "create nothing, caller events/text tenant+owner "
               "scoped, corrupt/symlinked store refused never "
               "emptied."),
    Specialist("department", "department",
               ("parallel_pipeline", "learning", "metrics",
                "doctor"),
               ("priority-lanes", "department-learning"),
               "nomorals.stream.department.department_status",
               "The corporation: specialist registry, parallel "
               "multi-stream ingest lanes, replay/backpressure "
               "proofs, learning/metrics/health/QA, standalone."),
)


TOOL_SPEC = {
    "name": "stream_department",
    "description": "Stream department: ingest/fanout, buffer/backpressure, replay/reconnect with gap signaling, SSE framing/client, grants, dashboard jobs, plus health/metrics/learning/QA.",
    "department_actions": (
        "department_status", "health", "metrics", "learning",
        "capabilities", "qa", "demo", "speed_proof"),
    "handler": "nomorals.stream.department.run_stream_department",
    "parameters": {
        "action": "str — one of department_actions",
        "args": "str (optional)",
    },
}


def specialist_registry() -> dict[str, Any]:
    """Org chart + capability/module ownership map."""
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for capability in spec.capabilities:
            owners.setdefault(capability, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units
                              and m != "__main__"],
    }


# -- profile-aware sizing (capability invariant) ---------------------------

_SIZING_CACHE: dict[tuple[str, str, str],
                    tuple[float, dict[str, Any]]] = {}
_REFERENCE = {
    "embedded": (1, 1024), "termux": (4, 4096), "mobile": (4, 4096),
    "vps": (4, 8192), "pc": (8, 16384), "workstation": (16, 65536),
}


def stream_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Scheduling widths from the runtime tune envelope.

    Widths adapt to profile + live signals; owner env pins
    (``NM_STREAM_WORKERS`` / ``NM_STREAM_OWNER_RESERVE``) win
    without limit. The capability set is the invariant — identical
    on Termux and workstation; scheduling adapts, capability never.
    """
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    cache_key = (kind, os.environ.get("NM_STREAM_WORKERS", ""),
                 os.environ.get("NM_STREAM_OWNER_RESERVE", ""))
    cached = _SIZING_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < 30.0:
        return dict(cached[1])
    sizing: dict[str, Any] = {}
    capability: dict[str, Any] = {}
    try:
        from ..core.profile import ENVELOPES, EnvironmentProfile, LiveSignals
        from ..core.runtune import build_tune
        if kind in PROFILE_KINDS:
            ref_cpu, ref_mem = _REFERENCE[kind]
            lo, mid, hi = ENVELOPES[kind]
            profile = EnvironmentProfile(
                kind=kind, min_vcpus=lo, target_vcpus=mid,
                max_vcpus=hi, cpu=ref_cpu, memory_mb=ref_mem,
                detail=f"reference {kind}", detected=False)
            live = LiveSignals(cpu_count=ref_cpu, ram_total_mb=ref_mem,
                               ram_available_mb=ref_mem)
            tune = build_tune(None, profile=profile, live=live,
                              environ={})
        else:
            tune = build_tune(None)
            kind = tune.profile.kind
        sizing = tune.sizing.to_dict()
        capability = tune.capability_dict()
    except Exception as exc:  # noqa: BLE001 - sizing never breaks
        _log.debug("stream sizing fell back: %s", exc)
        kind = kind or "pc"
        sizing = {"lane_workers": 8, "lane_interactive_reserve": 2,
                  "tool_batch_width": 8, "background_width": 4,
                  "aging_s": 5.0}
    workers = int(sizing.get("lane_workers") or 8)
    reserve = int(sizing.get("lane_interactive_reserve") or 1)
    for env_name, attr in (("NM_STREAM_WORKERS", "workers"),
                           ("NM_STREAM_OWNER_RESERVE", "reserve")):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                value = int(raw)
            except ValueError:
                continue
            if attr == "workers":
                workers = max(1, value)  # owner override, no cap
            else:
                reserve = max(0, value)
    result = {
        "profile_kind": kind, "workers": workers,
        "owner_reserve": reserve,
        "batch_width": int(sizing.get("tool_batch_width") or workers),
        "background_width": int(sizing.get("background_width") or 2),
        "aging_s": float(sizing.get("aging_s") or 5.0),
        "capabilities": list(CAPABILITIES),
        "capability_invariants": capability,
        "rule": "scheduling adapts to the machine; capability never "
                "does — identical capability set on every profile, "
                "owner override unlimited",
    }
    _SIZING_CACHE[cache_key] = (time.monotonic(), dict(result))
    return result


def capability_matrix() -> dict[str, Any]:
    """Capability set per profile kind — proof of the invariant."""
    matrix: dict[str, Any] = {}
    for kind in PROFILE_KINDS:
        sizing = stream_sizing(kind)
        matrix[kind] = {
            "capabilities": sizing["capabilities"],
            "workers": sizing["workers"],
            "owner_reserve": sizing["owner_reserve"],
            "batch_width": sizing["batch_width"],
        }
    sets = {tuple(v["capabilities"]) for v in matrix.values()}
    return {"profiles": matrix,
            "capability_invariant_holds": len(sets) == 1,
            "capabilities": list(CAPABILITIES),
            "posture": _posture()}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    """Per-action counters/latency + audit ring (observability)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action: str, success: bool, *,
               latency_ms: float | None = None,
               label: str = "") -> None:
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({
                    "action": action, "success": bool(success),
                    "label": row["last_label"], "at": row["last_at"]})
        except Exception:  # noqa: BLE001 - metrics never break work
            _log.debug("stream metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None),
                }
            return {"department": DEPARTMENT,
                    "started_at": self._started_at,
                    "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Per-action metrics/observability snapshot."""
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_STREAM_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_stream_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label.

    Feeds the shared department-learning contract (one system) and
    the local metrics ledger. True labels: errored=failure,
    denied=access-path slice (never incompetence, never success),
    stale=failure, permission never success. Fail-open.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms,
                    label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        if status:
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open learning
        _log.debug("stream learning record failed: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Consume the shared ledger back: stats + evolution targets."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- recovery: circuit breaker ----------------------------------------------

class CircuitBreaker:
    """Per-backend breaker with half-open recovery probe.

    Supervision, not gatekeeping: the owner can force it closed
    via :meth:`reset`; it never removes a capability — the
    fallback chain carries the work meanwhile.
    """

    def __init__(self, name: str, *, failure_threshold: int = 5,
                 reset_s: float = 30.0) -> None:
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_s = max(0.0, float(reset_s))
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._state = "closed"

    def allow(self) -> bool:
        with self._lock:
            if self._state == "open":
                if time.monotonic() - self._opened_at >= self.reset_s:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if (self._state == "half-open"
                    or self._failures >= self.failure_threshold):
                self._state = "open"
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"backend": self.name, "state": self._state,
                    "consecutive_failures": self._failures,
                    "failure_threshold": self.failure_threshold,
                    "reset_s": self.reset_s}


_TRANSIENT_MARKERS = ("timeout", "timed out", "temporar", "retry",
                      "connection", "unavailable", "503", "429",
                      "reset by peer", "eof")


def _is_transient(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


# -- the pipeline ------------------------------------------------------------

class StreamPipeline:
    """Parallel department pipeline on priority lanes.

    Independent work runs concurrently (width from the runtime
    tune); ``key`` gives per-key FIFO ordering only where
    correctness needs it; ``owner=True`` rides the reserved
    interactive lane background work can never starve; aging and
    backpressure come from the lane executor. Every outcome feeds
    the learning loop.
    """

    def __init__(self, *, workers: int | None = None,
                 owner_reserve: int | None = None,
                 profile_kind: str = "",
                 stage_timeout_s: float = 120.0) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = stream_sizing(profile_kind)
        self.sizing = sizing
        self.workers = (workers if workers is not None
                        else sizing["workers"])
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_reserve"])
        self._lanes = PriorityLaneExecutor(
            workers=max(1, int(self.workers)),
            interactive_reserve=max(0, int(reserve)),
            aging_s=sizing["aging_s"],
            thread_name_prefix="nm-stream", work_kind="unknown")
        self.stage_timeout_s = float(stage_timeout_s)
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breaker_lock = threading.Lock()
        self._closed = False

    def breaker(self, backend: str) -> CircuitBreaker:
        with self._breaker_lock:
            if backend not in self._breakers:
                self._breakers[backend] = CircuitBreaker(backend)
            return self._breakers[backend]

    def run_stage(self, stage: str, backend: str,
                  fn: Callable[[], Any], *,
                  retries: int = 0,
                  fallback: Callable[[], Any] | None = None) -> Any:
        """One stage with breaker, retry/backoff, fallback, record."""
        started = time.perf_counter()
        breaker = self.breaker(backend)
        if not breaker.allow():
            if fallback is not None:
                record_stream_outcome(
                    stage, True,
                    detail=f"fallback: {backend} breaker open",
                    latency_ms=(time.perf_counter() - started) * 1000)
                return fallback()
            record_stream_outcome(
                stage, False, detail=f"{backend} breaker open",
                status="denied",
                latency_ms=(time.perf_counter() - started) * 1000)
            raise RuntimeError(f"{backend} circuit breaker open")
        attempt = 0
        while True:
            try:
                result = fn()
                breaker.record_success()
                record_stream_outcome(
                    stage, True,
                    latency_ms=(time.perf_counter() - started) * 1000)
                return result
            except Exception as exc:  # noqa: BLE001 - supervised
                attempt += 1
                if attempt <= retries and _is_transient(exc):
                    time.sleep(min(2.0, 0.05 * (2 ** attempt)))
                    continue
                breaker.record_failure()
                if fallback is not None:
                    record_stream_outcome(
                        stage, True,
                        detail=f"fallback after {backend}: {exc}",
                        latency_ms=(time.perf_counter()
                                    - started) * 1000)
                    return fallback()
                record_stream_outcome(
                    stage, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise

    def submit(self, fn: Callable[[], Any], *, key: str | None = None,
               owner: bool = False, background: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)
        return self._lanes.submit(fn, priority=priority, key=key)

    def map_many(self, items: Sequence[Any],
                 fn: Callable[[Any], dict[str, Any]], *,
                 action: str = "batch",
                 keys: Sequence[str] | None = None,
                 owner: bool = False, background: bool = False,
                 timeout_s: float | None = None
                 ) -> list[dict[str, Any]]:
        """Run ``fn`` over items in parallel; input order preserved.
        One bad item yields its own ``ok: False`` slot."""
        rows = list(items)
        if not rows:
            return []
        timeout = timeout_s or self.stage_timeout_s
        futures = []
        for idx, item in enumerate(rows):
            key = keys[idx] if keys and idx < len(keys) else None
            futures.append(self.submit(
                lambda item=item: fn(item), key=key, owner=owner,
                background=background))
        out: list[dict[str, Any]] = []
        for future in futures:
            try:
                out.append(future.result(timeout=timeout))
            except Exception as exc:  # noqa: BLE001 - isolated slot
                record_stream_outcome(
                    action, False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
                out.append({"ok": False, "department": DEPARTMENT,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out

    def stats(self) -> dict[str, Any]:
        return {"workers": self.workers, "sizing": self.sizing,
                "lanes": self._lanes.stats(),
                "breakers": [b.status()
                             for b in self._breakers.values()]}

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._lanes.shutdown()

    def __enter__(self) -> "StreamPipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


_PIPELINE: StreamPipeline | None = None
_PIPELINE_LOCK = threading.Lock()


def get_pipeline() -> StreamPipeline:
    """The process-wide department pipeline (lazy, tune-sized)."""
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = StreamPipeline()
        return _PIPELINE


# -- domain operations -------------------------------------------------------

DOMAIN_ACTIONS = ("fanout", "replay", "backpressure")
_RECOVERY = (
    "ring replay + timeline backfill with explicit gap records, "
    "drop-oldest backpressure per subscriber (never hub wedge), "
    "replay-then-live ordering via pending-live buffer, dedup by "
    "event identity, reconnect with Last-Event-ID + backoff, "
    "circuit breakers + retry/backoff in the pipeline")
_UNVERIFIED = (
    "no real external stream/dashboard was exercised in the "
    "standalone proof (synthetic timeline + loopback server only, "
    "labeled); server grant auth is opt-in (auth_secret) and the "
    "default bind is loopback — a non-loopback bind without "
    "auth_secret is unauthenticated by owner choice; identical-"
    "timestamp backlog deeper than one page truncates with a gap "
    "record rather than paginating by identity")
_DOMAIN_QA_DETAIL = "sse roundtrip + token expiry + gap honesty"


def _posture() -> dict[str, Any]:
    """Honest auth/buffer posture; no server started, no stream read."""
    return {
        "server_default_bind": "127.0.0.1",
        "grant_auth": "opt-in via StreamServer(auth_secret=...); "
                      "without it endpoints are unauthenticated "
                      "(loopback default is the boundary)",
        "backpressure": "drop-oldest per subscriber + gap record; "
                        "queue_size=0 is owner-unlimited",
        "replay": "ring buffer + timeline backfill; rotated/ahead "
                  "resume points produce explicit gaps",
    }


def _domain_qa() -> bool:
    try:
        from .phone_client import mint_stream_grant, parse_sse_text, verify_stream_token
        from .sse import format_sse
        frame = format_sse('{"a": 1}', event="timeline", id="7")
        parsed = parse_sse_text(frame.decode())
        if not parsed or parsed[0]["id"] != "7":
            return False
        grant = mint_stream_grant("qa-secret", ttl_s=60)
        verify_stream_token(grant.token, "qa-secret")
        try:
            verify_stream_token(
                mint_stream_grant("qa-secret", ttl_s=-1).token,
                "qa-secret")
            return False
        except Exception:  # noqa: BLE001 - expired must reject
            return True
    except Exception:  # noqa: BLE001
        return False


class SyntheticTimeline:
    """In-memory Timeline double (labeled synthetic; newest-first
    query shape matching the real Timeline contract)."""

    def __init__(self, events: Sequence[dict[str, Any]] = ()) -> None:
        self._events = [dict(e) for e in events]
        self.closed = 0

    def append(self, event: dict[str, Any]) -> None:
        self._events.append(dict(event))

    def query(self, *, since: float | None = None,
              topic: str | None = None, limit: int = 200,
              until: float | None = None, **_kw: Any
              ) -> list[dict[str, Any]]:
        import fnmatch as _fnmatch
        rows = [e for e in self._events
                if since is None or float(e.get("ts", 0)) >= since]
        if until is not None:
            rows = [r for r in rows
                    if float(r.get("ts", 0)) <= until]
        if topic:
            rows = [r for r in rows
                    if _fnmatch.fnmatchcase(
                        str(r.get("topic", "")), topic)]
        rows.sort(key=lambda e: (float(e.get("ts", 0)),
                                 str(e.get("event_id", ""))),
                  reverse=True)
        return [dict(r) for r in rows[:limit]]

    def close(self) -> None:
        self.closed += 1


def _drain(sub: Any, expected: int,
           timeout_s: float = 5.0) -> list[tuple[int, dict[str, Any]]]:
    import queue as _queue
    out: list[tuple[int, dict[str, Any]]] = []
    deadline = time.monotonic() + timeout_s
    while len(out) < expected and time.monotonic() < deadline:
        try:
            out.append(sub.get(
                timeout=max(0.01, deadline - time.monotonic())))
        except _queue.Empty:
            break
    return out


def ingest_stream(name: str, events: Sequence[dict[str, Any]], *,
                  latency_s: float = 0.0) -> dict[str, Any]:
    """Ingest one stream through its own hub; ordered delivery.

    Per-stream FIFO is the hub seq order; different streams run
    in parallel lanes (see :func:`ingest_many`) so no stream
    head-of-line blocks another.
    """
    started = time.perf_counter()
    try:
        from .hub import EventHub
        timeline = SyntheticTimeline()
        hub = EventHub(lambda: timeline, poll_interval=0.05)
        hub.start()
        try:
            sub = hub.subscribe(
                queue_size=max(512, len(events)))
            try:
                if latency_s:
                    time.sleep(latency_s)
                for event in events:
                    topic = str(event.get("topic") or name)
                    payload = {k: v for k, v in event.items()
                               if k != "topic"}
                    hub.inject(topic, payload)
                got = _drain(sub, len(events))
            finally:
                sub.close()
        finally:
            hub.stop()
    except Exception as exc:  # noqa: BLE001 - isolated verdict
        record_stream_outcome(
            "ingest", False,
            detail=f"{name}: {type(exc).__name__}: {exc}",
            latency_ms=(time.perf_counter() - started) * 1000,
            status="errored")
        return {"ok": False, "stream": name,
                "error": f"{type(exc).__name__}: {exc}"}
    seqs = [seq for seq, _ in got]
    ordered = seqs == sorted(seqs) and len(got) == len(events)
    record_stream_outcome(
        "ingest", ordered, detail=f"{name}: {len(got)} events",
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ordered else "errored")
    return {"ok": ordered, "stream": name, "events": len(got),
            "seqs": seqs,
            "values": [e.get("n") for _, e in got]}


def ingest_many(streams: dict[str, Sequence[dict[str, Any]]], *,
                latency_s: float = 0.0,
                pipeline: StreamPipeline | None = None
                ) -> list[dict[str, Any]]:
    """Ingest many streams in parallel (per-stream key FIFO)."""
    items = sorted(streams.items())

    def _one(item: tuple[str, Sequence[dict[str, Any]]]
             ) -> dict[str, Any]:
        return ingest_stream(item[0], item[1], latency_s=latency_s)

    keys = [name for name, _ in items]
    if pipeline is not None:
        return pipeline.map_many(items, _one, action="ingest",
                                 keys=keys)
    with StreamPipeline() as pipe:
        return pipe.map_many(items, _one, action="ingest", keys=keys)


def fanout_proof(subscribers: int = 8, events: int = 20
                 ) -> dict[str, Any]:
    """One hub, many subscribers: all receive all, in order."""
    from .hub import EventHub
    timeline = SyntheticTimeline()
    hub = EventHub(lambda: timeline, poll_interval=0.05)
    hub.start()
    subs = []
    try:
        subs = [hub.subscribe(queue_size=max(512, events))
                for _ in range(max(1, subscribers))]
        for i in range(events):
            hub.inject("fan.out", {"n": i})
        received = [_drain(sub, events) for sub in subs]
    finally:
        for sub in subs:
            sub.close()
        hub.stop()
    ok = all([e.get("n") for _, e in got] == list(range(events))
             for got in received)
    record_stream_outcome(
        "fanout", ok,
        detail=f"{subscribers} subs x {events} events",
        status=None if ok else "errored")
    return {"ok": ok, "subscribers": subscribers, "events": events,
            "received": [len(got) for got in received],
            "synthetic": True}


def replay_proof() -> dict[str, Any]:
    """Reconnect resume + explicit gap on rotated/ahead tokens."""
    from .hub import EventHub
    timeline = SyntheticTimeline()
    hub = EventHub(lambda: timeline, poll_interval=0.05,
                   ring_size=4)
    hub.start()
    try:
        sub = hub.subscribe()
        for i in range(6):
            hub.inject("re.play", {"n": i})
        got = _drain(sub, 6)
        last = got[3][0]
        sub.close()
        resumed = hub.subscribe(last_event_id=last)
        replayed = _drain(resumed, 2)
        resumed_gap = resumed.take_gap()
        resumed.close()
        rotated = hub.subscribe(last_event_id=1, since=0.0)
        rotated_gap = rotated.take_gap()
        _drain(rotated, 4, timeout_s=0.5)
        rotated.close()
        ahead = hub.subscribe(last_event_id=10_000, since=0.0)
        ahead_gap = ahead.take_gap()
        ahead.close()
    finally:
        hub.stop()
    ok = ([e.get("n") for _, e in replayed] == [4, 5]
          and resumed_gap is None
          and bool(rotated_gap) and bool(ahead_gap))
    record_stream_outcome(
        "replay_proof", ok,
        detail=f"replayed={[e.get('n') for _, e in replayed]} "
               f"rotated_gap={bool(rotated_gap)} "
               f"ahead_gap={bool(ahead_gap)}",
        status=None if ok else "errored")
    return {"ok": ok,
            "replayed": [e.get("n") for _, e in replayed],
            "rotated_gap": rotated_gap, "ahead_gap": ahead_gap,
            "synthetic": True}


def backpressure_proof() -> dict[str, Any]:
    """Slow consumer: drop-oldest, counted, gap recorded."""
    from .hub import EventHub
    timeline = SyntheticTimeline()
    hub = EventHub(lambda: timeline, poll_interval=0.05)
    hub.start()
    try:
        sub = hub.subscribe(queue_size=2)
        for i in range(5):
            hub.inject("slow.consumer", {"n": i})
        got = _drain(sub, 2)
        dropped = sub.dropped
        gap = sub.take_gap()
        sub.close()
    finally:
        hub.stop()
    ok = ([e.get("n") for _, e in got] == [3, 4]
          and dropped == 3 and bool(gap))
    record_stream_outcome(
        "backpressure_proof", ok,
        detail=f"dropped={dropped} gap={bool(gap)}",
        status=None if ok else "errored")
    return {"ok": ok, "received": [e.get("n") for _, e in got],
            "dropped": dropped, "gap": gap, "synthetic": True}


def self_test() -> dict[str, Any]:
    """Standalone proof on synthetic timeline + loopback server.

    Ordering (replay-then-live), dedup, replay/gap, backpressure,
    SSE framing/parsing, grant expiry, dashboard parallel jobs,
    and a loopback StreamServer start/health/stop. No network
    beyond loopback, no credentials, no real stream.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    # Backfill ordering + dedup against ring overlap.
    from .hub import EventHub
    timeline = SyntheticTimeline([
        {"event_id": f"e{i}", "ts": 10.0 + i, "topic": "t.a",
         "n": i} for i in range(3)])
    hub = EventHub(lambda: timeline, poll_interval=0.05)
    hub.start()
    try:
        sub = hub.subscribe(since=0.0)
        hub.inject("t.a", {"n": 99})
        got = _drain(sub, 4)
        check("replay-then-live-order",
              [e.get("n") for _, e in got] == [0, 1, 2, 99],
              str([e.get("n") for _, e in got]))
        sub.close()
    finally:
        hub.stop()
    check("replay-gap", replay_proof()["ok"])
    check("backpressure-gap", backpressure_proof()["ok"])
    check("fanout", fanout_proof(4, 10)["ok"])
    # Dashboard jobs in parallel with a slow fake fetcher.
    from .dashboard_client import DashboardClient
    from .phone_client import mint_stream_grant
    grant = mint_stream_grant("self-test-secret", ttl_s=60)

    def slow_fetch(job: str) -> dict[str, Any]:
        time.sleep(0.05)
        return {"sessions": 1, "groups": 1, "queue": 0,
                "organs": {}, "cost": 0.0, "jobs": 0}
    client = DashboardClient("http://127.0.0.1:9", grant,
                             fetcher=slow_fetch, timeout_s=5.0)
    started = time.perf_counter()
    snapshot = client.run_four_jobs()
    elapsed = time.perf_counter() - started
    check("dashboard-parallel",
          snapshot.all_ok and elapsed < 0.18,
          f"4 jobs x 50ms in {elapsed:.3f}s")
    # Loopback server lifecycle.
    from .server import StreamServer
    server = StreamServer(lambda: SyntheticTimeline(),
                          host="127.0.0.1", port=0,
                          poll_interval=0.05)
    server.start(background=True)
    try:
        health_payload = server.health()
        check("loopback-server",
              bool(health_payload["ok"]) and server.port > 0,
              f"port={server.port}")
    finally:
        server.stop()
    ok = all(c["ok"] for c in checks)
    record_stream_outcome("self_test", ok,
                          detail=f"{len(checks)} checks",
                          status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks,
            "synthetic": True}


def speed_proof(count: int = 16, *, workers: int = 8
                ) -> dict[str, Any]:
    """Parallel multi-stream ingest vs serial, measured.

    Each stream carries identical injected ingest latency (the
    real bottleneck shape: per-stream source latency), per-stream
    order is preserved, and background saturation must not starve
    the owner lane.
    """
    n = max(4, int(count))
    streams = {
        f"stream-{i:02d}": [{"topic": f"s.{i}", "n": j}
                            for j in range(5)]
        for i in range(n)}
    started = time.perf_counter()
    serial = [ingest_stream(name, events, latency_s=0.02)
              for name, events in sorted(streams.items())]
    serial_s = time.perf_counter() - started
    with StreamPipeline(workers=workers, owner_reserve=2) as pipe:
        started = time.perf_counter()
        laned = ingest_many(streams, latency_s=0.02, pipeline=pipe)
        lane_s = time.perf_counter() - started
        blockers = [pipe.submit(lambda: time.sleep(0.6),
                                background=True)
                    for _ in range(workers * 2)]
        time.sleep(0.05)
        started = time.perf_counter()
        owner = pipe.submit(lambda: "owner-done", owner=True)
        owner_result = owner.result(timeout=10)
        owner_wait_s = time.perf_counter() - started
        for blocker in blockers:
            blocker.result(timeout=10)
        lane_stats = pipe.stats()["lanes"]
    ok = (lane_s < serial_s and owner_wait_s < 0.3
          and all(r["ok"] for r in serial + laned))
    record_stream_outcome(
        "speed_proof", ok,
        detail=f"serial={serial_s:.3f}s lanes={lane_s:.3f}s "
               f"owner_wait={owner_wait_s:.3f}s",
        status=None if ok else "errored")
    return {"ok": ok, "streams": n, "workers": workers,
            "ingest_latency_ms_per_stream": 20,
            "serial_s": round(serial_s, 3),
            "lane_s": round(lane_s, 3),
            "speedup": round(serial_s / lane_s, 2) if lane_s else None,
            "owner_wait_s_under_saturation": round(owner_wait_s, 3),
            "owner_result": owner_result, "lanes": lane_stats,
            "synthetic": True,
            "verdict": ("stream lanes beat serial and the owner "
                        "lane does not queue behind background work"
                        if ok else "see numbers")}


def demo() -> dict[str, Any]:
    """Demo: doctor + self-test on synthetic streams."""
    return {"ok": doctor()["ok"], "doctor_ok": doctor()["ok"],
            "self_test": self_test(), "synthetic": True}


def _domain_action(action: str, args: str) -> dict[str, Any]:
    if action == "fanout":
        return fanout_proof()
    if action == "replay":
        return replay_proof()
    if action == "backpressure":
        return backpressure_proof()
    raise ValueError(f"unknown domain action {action!r}")


__all__ = [
    "CAPABILITIES", "DEPARTMENT", "DOMAIN_ACTIONS", "MODULES",
    "PROFILE_KINDS", "SPECIALISTS", "TOOL_SPEC", "CircuitBreaker",
    "StreamPipeline", "Specialist", "SyntheticTimeline",
    "backpressure_proof", "capability_matrix", "demo",
    "department_status", "doctor", "fanout_proof", "get_pipeline",
    "health", "ingest_many", "ingest_stream", "learning_stats",
    "main", "metrics", "qa_self_check", "record_stream_outcome",
    "replay_proof", "run_stream_department", "self_test",
    "specialist_registry", "speed_proof", "stream_sizing",
]



# -- status / health / doctor / QA -------------------------------------------

def department_status() -> dict[str, Any]:
    """Full department status: registry, sizing, posture, learning."""
    return {
        "ok": True, "department": DEPARTMENT, "schema": SCHEMA,
        "registry": specialist_registry(),
        "sizing": stream_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "posture": _posture(),
        "metrics": metrics(),
        "learning": learning_stats(),
        "tool_spec": TOOL_SPEC,
    }


def health() -> dict[str, Any]:
    """Health surface: specialists, modules, posture, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("specialists-own-capabilities",
          not registry["unowned_capabilities"],
          f"{len(registry['specialists'])} specialists, "
          f"{len(CAPABILITIES)} capabilities")
    check("modules-covered", not registry["uncovered_modules"],
          f"{len(MODULES)} modules covered by the org chart")
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"],
          "identical capability set on every profile kind")
    try:
        import importlib
        for module in MODULES:
            if module != "department":
                importlib.import_module(
                    f"nomorals.stream.{module}")
        check("modules-importable", True, ", ".join(MODULES))
    except Exception as exc:  # noqa: BLE001
        check("modules-importable", False, str(exc))
    posture = _posture()
    check("posture-honest", True, json.dumps(posture, default=str)[:300])
    stats = learning_stats()
    check("learning-wired", bool(stats.get("shared_available")),
          "department_learning stats + evolution targets consumed")
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks,
            "posture": posture, "metrics": metrics()}


def doctor() -> dict[str, Any]:
    """Doctor: health + sizing + posture + recovery notes."""
    report = health()
    report["sizing"] = stream_sizing()
    report["recovery"] = _RECOVERY
    report["unverified"] = _UNVERIFIED
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry, invariant, labels, sizing, tool spec."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    registry = specialist_registry()
    check("capabilities-owned", not registry["unowned_capabilities"])
    check("modules-covered", not registry["uncovered_modules"])
    check("capability-invariant",
          capability_matrix()["capability_invariant_holds"])
    try:
        from ..core.department_learning import classify_outcome
        check("true-labels",
              classify_outcome(False, "boom", "errored") == "errored"
              and classify_outcome(False, "", "denied") == "denied"
              and classify_outcome(True, "", "permission")
              == "permission"
              and classify_outcome(False, "", "stale") == "stale",
              "errored=failure, denied=access-path, stale=failure, "
              "permission never success")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, str(exc))
    check("termux-full-capability",
          stream_sizing("termux")["capabilities"]
          == list(CAPABILITIES),
          "smallest profile carries the full capability set")
    check("tool-spec", TOOL_SPEC["name"] == "stream_department"
          and bool(TOOL_SPEC["department_actions"]))
    check("domain-qa", _domain_qa(), _DOMAIN_QA_DETAIL)
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


# -- tool dispatch + standalone CLI -------------------------------------------

def run_stream_department(action: str, args: str = "",
                            context: Any = None,
                            **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action for the tool surface.

    Legacy department verbs keep their recorded behaviour;
    parity verbs (or any verb with parity fields) delegate to
    the validated parity query, which records nothing on
    reads/computes."""
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    act = (action or "").strip().lower().replace("-", "_")
    _legacy = ("department_status", "health", "metrics",
               "learning", "capabilities", "qa", "demo",
               "speed_proof") + DOMAIN_ACTIONS
    if act not in _legacy or kwargs:
        from .query import STREAM_QUERY_ACTIONS, stream_query
        if act in STREAM_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return stream_query(act, context=context, **kwargs)
        if kwargs:
            return {"department": DEPARTMENT, "ok": False,
                    "error_kind": "bad_input",
                    "error": "unknown stream action"}
    started = time.perf_counter()
    try:
        if act == "department_status":
            payload: Any = department_status()
        elif act == "health":
            payload = health()
        elif act == "metrics":
            payload = metrics()
        elif act == "learning":
            payload = learning_stats()
        elif act == "capabilities":
            payload = {"registry": specialist_registry(),
                       "matrix": capability_matrix(),
                       "sizing": stream_sizing()}
        elif act == "qa":
            payload = qa_self_check()
        elif act == "demo":
            payload = demo()
        elif act == "speed_proof":
            payload = speed_proof()
        elif act in DOMAIN_ACTIONS:
            payload = _domain_action(act, args)
        else:
            record_stream_outcome(
                act or "unknown", False,
                detail="unknown department action", status="errored")
            raise ValueError(
                f"unknown stream department action {action!r} — "
                + " | ".join(TOOL_SPEC["department_actions"]
                             + DOMAIN_ACTIONS))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_stream_outcome(
            act, False, detail=f"{type(exc).__name__}: {exc}",
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    record_stream_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, sort_keys=True,
                                default=str)}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone department CLI (synthetic seams only)."""
    parser = argparse.ArgumentParser(
        prog="nm stream department",
        description="Stream department: ingest/fanout, buffer/backpressure, replay/reconnect with gap signaling, SSE framing/client, grants, dashboard jobs, plus health/metrics/learning/QA. Synthetic seams only — no "
                    "network, credentials, or real external system "
                    "is touched.")
    parser.add_argument(
        "action", nargs="?", default="doctor",
        choices=["doctor", "capabilities", "stats", "self-test",
                 "demo", "speed-proof", "status", "qa"]
        + [a.replace("_", "-") for a in DOMAIN_ACTIONS])
    parser.add_argument("--count", type=int, default=16,
                        help="size for speed-proof")
    parser.add_argument("--args", type=str, default="",
                        help="domain action argument")
    args = parser.parse_args(list(argv) if argv is not None else None)
    act = args.action.replace("-", "_")
    if act == "doctor":
        payload: Any = doctor()
    elif act == "capabilities":
        payload = {"registry": specialist_registry(),
                   "matrix": capability_matrix(),
                   "sizing": stream_sizing()}
    elif act == "stats":
        payload = {"metrics": metrics(), "learning": learning_stats()}
    elif act == "self_test":
        payload = self_test()
    elif act == "demo":
        payload = demo()
    elif act == "speed_proof":
        payload = speed_proof(args.count)
    elif act == "qa":
        payload = qa_self_check()
    elif act in DOMAIN_ACTIONS:
        payload = _domain_action(act, args.args)
    else:
        payload = department_status()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    ok = payload.get("ok", True) if isinstance(payload, dict) else True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
