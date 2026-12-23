"""The partner department: a complete corporation, one system.

partner core (nomorals/partner — who she is and how she feels; the talking runtime is agents/partner).

Real gaps closed in wave 10 (not keyword paint):
- No department-learning wiring at all: mood/affect/style outcomes
  taught the shared ledger nothing, success or failure.
- No standalone entry point, health/metrics/QA/doctor surface, or
  specialist registry proving every module is owned.
- MoodEngine mutated shared state with no lock while many groups
  run in parallel, and non-finite deltas clamped to the maximum
  (``max(-100, min(100, nan)) == 100``) — a NaN event maxed a
  dimension. Both fixed in ``mood.py``; ``current()`` now snapshots.
- Affect scoring rescanned the lexicon and re-split the whole text
  per hit (quadratic on long group messages); indexed in
  ``affect.py`` and batch scoring runs on lanes here.

This module is that corporation, composed into the one system:

- **Specialist registry** — named sub-departments partitioning EVERY
  module in the package. QA verifies the roster against disk and
  that every capability is owned; a new module without a specialist
  fails QA loudly instead of drifting unowned.
- **Pipeline** — :class:`PartnerCorePipeline` on priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): per-chat
  FIFO (one key never overlaps or reorders itself), parallel across
  keys, a reserved owner-interactive lane background work can never
  starve, aging so nothing waits forever, backpressure that rejects
  honestly. Speed comes from architecture, never from cutting
  capability or designing down to a weaker profile.
- **State** — :class:`DepartmentStateStore`: schema-versioned,
  atomic-write, migration from the unversioned shape, and corrupt
  state is quarantined (never silently dropped) and recovered.
- **Learning/evolution** — every success AND failure on department
  paths recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label: errored = failure, denied = access-path slice,
  stale = failure, permission alone is never success.
  ``learning_stats`` consumes stats + evolution targets back.
  Fail-open: learning never breaks the work.
- **Recovery/supervision** — retry with backoff
  (:func:`run_with_recovery`; a recovered call records success, not
  failure), a circuit breaker with half-open probe, failure
  isolation in batches, and one health/doctor verdict.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile. Owner env pins (``NM_PARTNER_CORE_WORKERS``,
  ``NM_PARTNER_CORE_OWNER_WORKERS``) win without limit.
- **Standalone proof** — ``python -m nomorals.partner.department
  health|metrics|learning|qa|doctor|self-test|demo|speed-proof|
  fairness|specialists|capabilities|status`` (or the file by path)
  exercises the whole department with injected fakes labelled
  machinery-only: no network, no credentials, no real traffic.

Truly free posture: nothing here filters, moralises, or gates what
the owner directs. Controls judge how work was produced, whether it
succeeded, and owner sovereignty — never content.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "PROFILE_KINDS", "TOOL_SPEC", "specialist_registry",
    "partner_sizing", "owner_workers", "capability_matrix", "metrics",
    "record_partner_outcome", "learning_stats", "PartnerCorePipeline",
    "run_parallel", "run_with_recovery", "CircuitBreaker",
    "DepartmentStateStore", "department_status", "health", "doctor",
    "qa_self_check", "self_test", "speed_proof", "fairness_proof",
    "demo", "run_partner_department", "main", 'score_affect_batch',
]

_log = logging.getLogger(__name__)

DEPARTMENT = "partner"
SCHEMA = "partner-department/1"
STATE_SCHEMA = "partner-department-state/1"

#: Every module in the package (QA checks this against disk).
MODULES = ('__init__', 'affect', 'background', 'chat_modes', 'chat_profile', 'chat_targets', 'context', 'department', 'gating', 'group_context', 'group_roles', 'lexicon_acquire', 'lexicon_feed', 'mood', 'persona', 'presence', 'relationship', 'responder', 'social_gate', 'style', 'style_overrides')

#: Named sub-departments partitioning the package (QA-enforced).
SPECIALISTS: dict[str, dict[str, Any]] = {'persona_identity': {'modules': ['persona', 'background'], 'capabilities': ['persona', 'background_gating'], 'mandate': 'who she is: persona data, baselines, gated background facts'}, 'mood_affect': {'modules': ['mood', 'affect'], 'capabilities': ['mood_engine', 'affect_scoring'], 'mandate': 'persistent mood state machine + lexicon affect reading'}, 'relationship_arc': {'modules': ['relationship', 'group_context', 'group_roles'], 'capabilities': ['relationship_record', 'group_context', 'group_roles'], 'mandate': 'long-arc relationship, room reading, role resolution'}, 'context_assembly': {'modules': ['context', 'chat_profile', 'chat_targets', 'chat_modes'], 'capabilities': ['context_builder', 'chat_profiles', 'chat_targets', 'chat_modes'], 'mandate': 'prompt context, per-chat profile/targets/modes'}, 'gating_sovereignty': {'modules': ['gating', 'social_gate'], 'capabilities': ['chat_gating', 'social_gate_audit'], 'mandate': 'owner/group/private classification and capability audit — owner sovereignty, never moral filtering'}, 'voice_style': {'modules': ['style', 'style_overrides', 'lexicon_feed', 'lexicon_acquire'], 'capabilities': ['style_engine', 'style_overrides', 'lexicon'], 'mandate': 'texting voice, overrides, lexicon feed/acquisition loop'}, 'presence_responder': {'modules': ['presence', 'responder'], 'capabilities': ['presence_timing', 'responder_signals'], 'mandate': 'typing/read timing and signal detection + fallback replies'}, 'department_ops': {'modules': ['__init__', 'department'], 'capabilities': ['department_pipeline', 'learning', 'qa_health'], 'mandate': 'this corporation: lanes, learning, QA, metrics, recovery, standalone proof'}}

CAPABILITIES = tuple(sorted({
    cap for spec in SPECIALISTS.values() for cap in spec["capabilities"]}))

PROFILE_KINDS = ("embedded", "mobile", "termux", "vps", "pc", "workstation")
_PROFILE_WORKERS = {"embedded": 4, "mobile": 6, "termux": 6,
                    "vps": 12, "pc": 16, "workstation": 24}

TOOL_SPEC = {
    "name": "partner_core_department",
    "description": "partner department: health, metrics, learning, QA, "
                   "fairness/speed proofs. Complete corporation, "
                   "standalone-proven, learns success and failure.",
    "capability": "fs.read",
    "parameters": {"action": "str — health|metrics|learning|qa|status|"
                              "capabilities|demo|speed-proof|fairness|"
                              "specialists|doctor"},
}


def _bootstrap_path() -> None:
    """Make ``python nomorals/partner/department.py`` work standalone."""
    if __package__:
        return
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


# ---------------------------------------------------------------------------
# Sizing: profile-aware widths, capability invariants, owner pins win.
# ---------------------------------------------------------------------------

def _env_int(env: Mapping[str, str] | None, name: str) -> int | None:
    raw = (env if env is not None else os.environ).get(name, "")
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def owner_workers(requested: int | None = None, *,
                  env: Mapping[str, str] | None = None) -> int:
    """Reserved owner-interactive lane width.

    The owner env pin wins without limit; an explicit request is
    honoured; the floor keeps owner work from ever queueing behind
    background saturation on one worker.
    """
    pin = _env_int(env, "NM_PARTNER_CORE_OWNER_WORKERS")
    if pin is not None:
        return pin
    if requested is not None:
        return max(1, int(requested))
    return 2


def partner_sizing(profile: str = "pc", *,
                  env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Lane sizing for a profile. Capabilities never vary by profile."""
    kind = profile if profile in _PROFILE_WORKERS else "pc"
    pin = _env_int(env, "NM_PARTNER_CORE_WORKERS")
    workers = pin if pin is not None else _PROFILE_WORKERS[kind]
    reserve = min(owner_workers(env=env), max(1, workers - 1))
    return {"profile": kind, "workers": workers,
            "owner_workers": reserve,
            "capabilities": list(CAPABILITIES),
            "sizing_source": "env pin" if pin else "profile"}


def capability_matrix(profile: str = "pc") -> dict[str, Any]:
    """The capability set for a profile — identical on every profile."""
    return {"profile": profile, "capabilities": list(CAPABILITIES),
            "specialists": sorted(SPECIALISTS)}


def specialist_registry() -> dict[str, Any]:
    """Named sub-departments with modules, capabilities, mandates."""
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": {name: {"modules": list(spec["modules"]),
                                   "capabilities": list(spec["capabilities"]),
                                   "mandate": spec["mandate"]}
                            for name, spec in sorted(SPECIALISTS.items())},
            "modules": list(MODULES), "capabilities": list(CAPABILITIES)}


# ---------------------------------------------------------------------------
# Metrics: thread-safe counters + latency, observable, never load-bearing.
# ---------------------------------------------------------------------------

class _Metrics:
    """Department counters. Recording never raises into the work."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: dict[str, int] = {}
        self.latency_ms_total = 0.0
        self.latency_samples = 0
        self.started_at = time.time()

    def bump(self, name: str, by: int = 1) -> None:
        with self._lock:
            self.counters[name] = self.counters.get(name, 0) + by

    def observe(self, latency_ms: float) -> None:
        with self._lock:
            self.latency_ms_total += max(0.0, float(latency_ms))
            self.latency_samples += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = dict(self.counters)
            total, samples = self.latency_ms_total, self.latency_samples
        return {"department": DEPARTMENT, "counters": counters,
                "latency_ms_avg": round(total / samples, 3) if samples else 0.0,
                "latency_samples": samples,
                "uptime_s": round(time.time() - self.started_at, 3)}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    """Current department metrics snapshot (counters, latency, uptime)."""
    return _METRICS.snapshot()


# ---------------------------------------------------------------------------
# Learning: true labels into the shared department-learning contract.
# ---------------------------------------------------------------------------

def record_partner_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one partner outcome into department learning.

    True labels: ``errored``/``stale`` are failures, ``denied`` is
    the access-path slice, ``permission``/``pending`` are never
    success. Fail-open: never raises into the work.
    """
    _METRICS.bump("outcomes_recorded")
    try:
        from nomorals.core.department_learning import record_outcome
        if status in ("errored", "denied", "stale", "permission",
                      "pending"):
            return record_outcome("partner", str(action or "partner"), False,
                                  detail=detail, latency_ms=latency_ms,
                                  status=status)
        if success:
            return record_outcome("partner", str(action or "partner"), True,
                                  detail=detail, latency_ms=latency_ms)
        return record_outcome("partner", str(action or "partner"), False,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning never breaks the work
        _log.debug("partner learning record failed", exc_info=True)
        return {"department": DEPARTMENT, "recorded": False}


def learning_stats() -> dict[str, Any]:
    """Department-learning stats + evolution targets, consumed back."""
    try:
        from nomorals.core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(
                    limit=10, department=DEPARTMENT)}
    except Exception as exc:  # noqa: BLE001 - honest unwired receipt
        return {"stats": {"known": False}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# State: schema-versioned, atomic, migrates, quarantines corruption.
# ---------------------------------------------------------------------------

class DepartmentStateStore:
    """Durable department state (metrics snapshot, operator notes).

    Schema ``partner-department-state/1``; the unversioned shape
    migrates on load. Writes are atomic (unique tmp + replace) so
    concurrent writers never tear the file. Corrupt state is
    quarantined beside the original and recovered to defaults —
    evidence preserved, department never wedged.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            home = Path(os.environ.get("NM_HOME")
                        or Path.home() / ".nomorals")
            path = home / "partner-department-state.json"
        self.path = Path(path)
        self._lock = threading.RLock()
        self.recovered_from_corruption = False
        self.quarantine_path: str | None = None

    def load(self) -> dict[str, Any]:
        """Load state, migrating/quarantining as needed. Never raises."""
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return self._default()
            except Exception:  # noqa: BLE001 - corrupt: quarantine
                self._quarantine()
                return self._default()
            if not isinstance(raw, dict):
                self._quarantine()
                return self._default()
            if raw.get("schema") != STATE_SCHEMA:
                # Migration: unversioned/older shape -> v1, data kept.
                migrated = self._default()
                migrated["data"] = raw.get("data", raw)
                migrated["migrated_from"] = str(raw.get("schema") or "v0")
                return migrated
            raw.setdefault("data", {})
            return raw

    def save(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Atomically persist ``data`` under the current schema."""
        state = {"schema": STATE_SCHEMA, "department": DEPARTMENT,
                 "saved_at": time.time(), "data": dict(data)}
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(
                f".{self.path.name}.{os.getpid()}."
                f"{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(state, indent=1, sort_keys=True),
                           encoding="utf-8")
            tmp.replace(self.path)
        _METRICS.bump("state_saves")
        return state

    def _default(self) -> dict[str, Any]:
        return {"schema": STATE_SCHEMA, "department": DEPARTMENT,
                "saved_at": 0.0, "data": {}}

    def _quarantine(self) -> None:
        self.recovered_from_corruption = True
        try:
            target = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            self.path.replace(target)
            self.quarantine_path = str(target)
        except OSError:
            self.quarantine_path = None
        _METRICS.bump("state_corruption_recoveries")


# ---------------------------------------------------------------------------
# Recovery: retry/backoff + circuit breaker with half-open probe.
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Fail-fast guard for a flaky dependency, with recovery probe.

    Closed -> open after ``threshold`` consecutive failures; open
    rejects immediately (recorded ``denied``, the access-path slice)
    until ``cooldown_s`` passes, then one half-open probe decides:
    success closes, failure re-opens. Thread-safe.
    """

    def __init__(self, name: str = "partner", *, threshold: int = 5,
                 cooldown_s: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self.threshold = max(1, int(threshold))
        self.cooldown_s = max(0.0, float(cooldown_s))
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state_locked()

    def _state_locked(self) -> str:
        if self._opened_at is None:
            return "closed"
        if self._clock() - self._opened_at >= self.cooldown_s:
            return "half_open"
        return "open"

    def call(self, fn: Callable[[], Any], *,
             action: str = "circuit_call") -> Any:
        """Run ``fn`` under the breaker, recording the true label."""
        with self._lock:
            state = self._state_locked()
            if state == "open" or (state == "half_open"
                                   and self._probe_in_flight):
                record_partner_outcome(action, False, status="denied",
                                      detail=f"circuit {self.name} open")
                raise RuntimeError(f"circuit breaker {self.name} is open")
            if state == "half_open":
                self._probe_in_flight = True
        try:
            result = fn()
        except Exception as exc:
            with self._lock:
                self._probe_in_flight = False
                self._failures += 1
                if self._failures >= self.threshold:
                    self._opened_at = self._clock()
            record_partner_outcome(action, False, status="errored",
                                  detail=f"{type(exc).__name__}: {exc}")
            raise
        with self._lock:
            self._probe_in_flight = False
            self._failures = 0
            self._opened_at = None
        record_partner_outcome(action, True)
        return result


def run_with_recovery(fn: Callable[[], Any], *, action: str = "recover",
                      attempts: int = 3, backoff_s: float = 0.05,
                      sleep: Callable[[float], None] = time.sleep) -> Any:
    """Retry ``fn`` with exponential backoff; record the final label.

    A call that recovers records success (recovery is competence,
    not failure); only exhausted retries record ``errored``.
    """
    total = max(1, int(attempts))
    started = time.monotonic()
    last: BaseException | None = None
    for attempt in range(total):
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - retry path
            last = exc
            _METRICS.bump("recovery_retries")
            if attempt + 1 < total:
                sleep(backoff_s * (2 ** attempt))
            continue
        record_partner_outcome(
            action, True,
            detail=f"recovered after {attempt} retries" if attempt else "",
            latency_ms=(time.monotonic() - started) * 1000.0)
        return result
    record_partner_outcome(
        action, False, status="errored",
        detail=f"{type(last).__name__}: {last}",
        latency_ms=(time.monotonic() - started) * 1000.0)
    assert last is not None
    raise last


# ---------------------------------------------------------------------------
# Pipeline: per-chat FIFO lanes + reserved owner lane.
# ---------------------------------------------------------------------------

class PartnerCorePipeline:
    """Department pipeline on priority lanes.

    per-chat FIFO via lane keys, parallel across keys, owner work
    on the reserved interactive lane, background work below standard
    so it can never starve the owner. Aging bounds every wait;
    backpressure rejects honestly instead of queueing without limit.
    Every job records its outcome under its true label.
    """

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None,
                 profile: str = "pc",
                 max_pending: int | None = None) -> None:
        _bootstrap_path()
        from nomorals.core.lanes import PriorityLaneExecutor

        sizing = partner_sizing(profile)
        self.workers = workers if workers is not None else sizing["workers"]
        reserve = (owner_reserve if owner_reserve is not None
                   else sizing["owner_workers"])
        self.owner_reserve = max(0, min(int(reserve), self.workers - 1)) \
            if self.workers > 1 else 0
        bounds = None
        if max_pending:
            from nomorals.core.lanes import BACKGROUND, STANDARD
            bounds = {BACKGROUND: int(max_pending),
                      STANDARD: int(max_pending)}
        self._executor = PriorityLaneExecutor(
            workers=self.workers,
            interactive_reserve=self.owner_reserve,
            max_pending=bounds,
            aging_s=5.0,
            thread_name_prefix="nm-partner-dept", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               chat_key: str | None = None, owner: bool = False,
               background: bool = False, action: str = "partner_job",
               record: bool = True, **kwargs: Any) -> Future:
        """Queue ``fn``; same ``chat_key`` = FIFO serial, else parallel."""
        _bootstrap_path()
        from nomorals.core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        priority = (INTERACTIVE if owner
                    else BACKGROUND if background else STANDARD)

        def _run() -> Any:
            started = time.monotonic()
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                _METRICS.bump("jobs_failed")
                if record:
                    try:
                        from nomorals.core.department_learning import (
                            record_outcome)
                        record_outcome(
                            "partner", action, False, status="errored",
                            detail=f"{type(exc).__name__}: {exc}",
                            latency_ms=(time.monotonic() - started) * 1000.0)
                    except Exception:  # noqa: BLE001 - fail-open
                        pass
                raise
            _METRICS.bump("jobs_succeeded")
            _METRICS.observe((time.monotonic() - started) * 1000.0)
            if record:
                record_partner_outcome(
                    action, True,
                    latency_ms=(time.monotonic() - started) * 1000.0)
            return result

        _METRICS.bump("jobs_submitted")
        return self._executor.submit(_run, priority=priority,
                                     key=chat_key)

    def stats(self) -> dict[str, Any]:
        """Lane statistics (submitted/completed/failed per lane)."""
        return {"workers": self.workers,
                "owner_reserve": self.owner_reserve,
                "lanes": self._executor.stats()}

    def shutdown(self, wait: bool = True) -> None:
        """Stop the pipeline workers."""
        self._executor.shutdown(wait=wait)

    def __enter__(self) -> "PartnerCorePipeline":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


def run_parallel(jobs: Sequence[Mapping[str, Any]], *,
                 workers: int | None = None,
                 owner_reserve: int | None = None) -> list[dict[str, Any]]:
    """Run job dicts in parallel; results in input order.

    Each job: ``fn``, optional ``chat_key``/``owner``/``background``/
    ``action``. One job's failure is its own slot (``ok: False``),
    never the batch's.
    """
    items = list(jobs or [])
    if not items:
        return []
    width = workers or min(max(4, len(items)), 32)
    with PartnerCorePipeline(workers=width,
                       owner_reserve=owner_reserve) as pipe:
        futures = [pipe.submit(
            job["fn"], chat_key=job.get("chat_key"),
            owner=bool(job.get("owner")), background=bool(job.get("background")),
            action=str(job.get("action") or "partner_job"))
            for job in items]
        out: list[dict[str, Any]] = []
        for fut in futures:
            try:
                out.append({"ok": True, "value": fut.result()})
            except Exception as exc:  # noqa: BLE001 - failure isolation
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


def score_affect_batch(texts: Sequence[str], *, workers: int | None = None,
                       owner_first: bool = False) -> list[dict[str, Any]]:
    """Score many messages in parallel on lanes, input order kept.

    Group backlogs / history replays score across workers instead of
    one queue; per-chat FIFO is available by passing the same
    chat through :class:`PartnerCorePipeline` directly.
    """
    from nomorals.partner.affect import score_affect

    items = list(texts or [])
    if not items:
        return []
    jobs = [{"fn": (lambda t=t: score_affect(t).to_dict()),
             "key": f"affect:{i}", "action": "affect_score",
             "owner": bool(owner_first and i == 0)}
            for i, t in enumerate(items)]
    results = run_parallel(jobs, workers=workers)
    out: list[dict[str, Any]] = []
    for row in results:
        out.append(row["value"] if row["ok"] else
                   {"dominant": "neutral", "error": row["error"]})
    return out


# ---------------------------------------------------------------------------
# Health / QA / doctor / proofs / demo.
# ---------------------------------------------------------------------------

def _disk_modules() -> list[str]:
    here = Path(__file__).resolve().parent
    return sorted(p.stem for p in here.glob("*.py"))


def qa_self_check() -> dict[str, Any]:
    """Verify the corporation: roster, ownership, invariants, state.

    Checks disk roster vs MODULES, specialist partition (every
    module owned exactly once), capability ownership, ``__all__``
    declared in every module, profile capability invariance, owner
    reserve floor, state round-trip + corruption recovery in a temp
    dir, circuit-breaker transitions, and learning true-label
    classification. Problems are reported, never hidden.
    """
    import tempfile

    problems: list[str] = []
    disk = _disk_modules()
    if sorted(MODULES) != disk:
        problems.append(
            f"roster drift: MODULES={sorted(MODULES)} disk={disk}")
    owned = [m for spec in SPECIALISTS.values() for m in spec["modules"]]
    if sorted(owned) != sorted(MODULES):
        problems.append("specialists do not partition MODULES exactly")
    caps = [c for spec in SPECIALISTS.values()
            for c in spec["capabilities"]]
    if sorted(caps) != sorted(CAPABILITIES):
        problems.append("capability ownership drift")
    here = Path(__file__).resolve().parent
    missing_all = [m for m in MODULES
                   if "__all__" not in (here / f"{m}.py").read_text(
                       encoding="utf-8", errors="replace")]
    if missing_all:
        problems.append(f"modules without __all__: {missing_all}")
    for profile in PROFILE_KINDS:
        if capability_matrix(profile)["capabilities"] != list(CAPABILITIES):
            problems.append(f"capability drift on profile {profile}")
        if partner_sizing(profile, env={})["owner_workers"] < 1:
            problems.append(f"owner reserve collapsed on {profile}")
    with tempfile.TemporaryDirectory() as tmp:
        store = DepartmentStateStore(Path(tmp) / "state.json")
        store.save({"probe": 1})
        if store.load()["data"].get("probe") != 1:
            problems.append("state round-trip failed")
        store.path.write_text("{corrupt", encoding="utf-8")
        recovered = store.load()
        if not store.recovered_from_corruption or recovered["data"]:
            problems.append("corrupt state not quarantined/recovered")
        legacy = DepartmentStateStore(Path(tmp) / "legacy.json")
        legacy.path.write_text(json.dumps({"probe": 2}), encoding="utf-8")
        if legacy.load()["data"].get("probe") != 2:
            problems.append("legacy state migration failed")
    breaker = CircuitBreaker("qa", threshold=2, cooldown_s=0.0)
    for _ in range(2):
        try:
            breaker.call(lambda: (_ for _ in ()).throw(ValueError("x")),
                         action="qa_circuit")
        except ValueError:
            pass
    if breaker.state not in ("open", "half_open"):
        problems.append("circuit breaker did not open")
    if breaker.call(lambda: "ok", action="qa_circuit") != "ok" \
            or breaker.state != "closed":
        problems.append("circuit breaker did not recover via probe")
    try:
        from nomorals.core.department_learning import classify_outcome
        labels = {
            "success": classify_outcome(True),
            "errored": classify_outcome(False, status="errored"),
            "denied": classify_outcome(True, status="denied"),
            "stale": classify_outcome(False, status="stale"),
            "permission": classify_outcome(True, status="permission"),
        }
        if labels != {"success": "success", "errored": "errored",
                      "denied": "denied", "stale": "stale",
                      "permission": "permission"}:
            problems.append(f"learning labels wrong: {labels}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"learning contract unreachable: {exc}")
    return {"ok": not problems, "problems": problems,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "capabilities": list(CAPABILITIES)}


def health() -> dict[str, Any]:
    """One-glance department health: roster, sizing, metrics, QA."""
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT, "schema": SCHEMA,
            "modules": len(MODULES), "specialists": len(SPECIALISTS),
            "sizing": partner_sizing(), "metrics": metrics(),
            "qa_problems": qa["problems"]}


def department_status() -> dict[str, Any]:
    """Full status: health + registry + learning consumption."""
    return {"health": health(), "registry": specialist_registry(),
            "learning": learning_stats(), "tool": TOOL_SPEC}


def doctor() -> dict[str, Any]:
    """Deep check: health + QA + learning + demo machinery."""
    result = {"health": health(), "qa": qa_self_check(),
              "learning": learning_stats()}
    try:
        result["demo"] = demo()
        result["ok"] = bool(result["health"]["ok"] and result["qa"]["ok"])
    except Exception as exc:  # noqa: BLE001 - doctor reports, not hides
        result["ok"] = False
        result["demo_error"] = f"{type(exc).__name__}: {exc}"
    return result


def speed_proof(groups: int = 12, per_group: int = 3,
                slow_s: float = 0.03) -> dict[str, Any]:
    """Prove parallel lanes + per-chat FIFO + owner reserve.

    ``groups`` keys each run ``per_group`` slow jobs (FIFO inside a
    key, parallel across keys) while background work saturates the
    standard lanes; an owner job must still land fast. Machinery
    only: sleeps are simulated work, labelled as such.
    """
    order: dict[str, list[int]] = {}
    lock = threading.Lock()

    def work(group: str, n: int) -> int:
        time.sleep(slow_s)
        with lock:
            order.setdefault(group, []).append(n)
        return n

    started = time.monotonic()
    with PartnerCorePipeline(workers=8, owner_reserve=2) as pipe:
        futures = [pipe.submit(work, f"g{g}", n, chat_key=f"g{g}",
                               action="speed_proof", record=False)
                   for g in range(groups) for n in range(per_group)]
        background = [pipe.submit(lambda: time.sleep(slow_s * 4),
                                  chat_key=f"bg{i}", background=True,
                                  action="speed_proof_bg", record=False)
                      for i in range(16)]
        owner_started = time.monotonic()
        owner_value = pipe.submit(lambda: "owner", chat_key="owner",
                                  owner=True, action="speed_proof_owner",
                                  record=False).result(timeout=10)
        owner_wait = time.monotonic() - owner_started
        values = [f.result(timeout=30) for f in futures]
        # Elapsed is group+owner completion under background
        # saturation; draining the background tail afterwards is
        # not part of the speedup claim.
        elapsed = time.monotonic() - started
        for fut in background:
            fut.result(timeout=30)
    serial = groups * per_group * slow_s
    fifo = all(order.get(f"g{g}") == list(range(per_group))
               for g in range(groups))
    ok = (fifo and owner_value == "owner" and owner_wait < 0.5
          and elapsed < serial and len(values) == groups * per_group)
    return {"ok": ok, "groups": groups, "per_group": per_group,
            "elapsed_s": round(elapsed, 3),
            "serial_estimate_s": round(serial, 3),
            "speedup": round(serial / elapsed, 2) if elapsed else 0.0,
            "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": fifo, "machinery_only": True}


def fairness_proof(groups: int = 10) -> dict[str, Any]:
    """Prove one slow key cannot starve the others (aging + lanes)."""
    finished: dict[str, float] = {}
    started = time.monotonic()

    def work(name: str, delay: float) -> str:
        time.sleep(delay)
        finished[name] = time.monotonic() - started
        return name

    with PartnerCorePipeline(workers=6, owner_reserve=2) as pipe:
        futures = [pipe.submit(work, "slow", 0.25, chat_key="slow",
                               action="fairness", record=False)]
        futures += [pipe.submit(work, f"g{i}", 0.02, chat_key=f"g{i}",
                                action="fairness", record=False)
                    for i in range(groups)]
        for fut in futures:
            fut.result(timeout=30)
    others = [v for k, v in finished.items() if k != "slow"]
    ok = bool(others) and max(others) < finished.get("slow", 0.0)
    return {"ok": ok, "groups": groups,
            "slowest_other_s": round(max(others), 3) if others else None,
            "slow_key_s": round(finished.get("slow", 0.0), 3),
            "machinery_only": True}


def demo() -> dict[str, Any]:
    """Machinery-only domain demo: real code paths, injected fakes.

    No network, no credentials, no model calls, no real traffic.
    """
    _bootstrap_path()
    from nomorals.partner.affect import score_affect
    from nomorals.partner.mood import MoodEngine
    from nomorals.partner.persona import default_persona
    from nomorals.partner.presence import decide_presence

    persona = default_persona()
    engine = MoodEngine(persona.baselines, now=1_700_000_000.0)
    before = engine.snapshot()
    engine.note_event("warm_response", intensity=0.7)
    # Non-finite input must be ignored, never max a dimension.
    engine.apply({"happiness": float("nan"), "energy": float("inf")})
    after = engine.snapshot()
    reading = score_affect("I love this, thank you!!")
    import random
    presence = decide_presence(after, "hello there, good to see you",
                               is_owner=True, rng=random.Random(7))
    return {
        "persona": getattr(persona, "name", "default"),
        "mood_before": before.label, "mood_after": after.label,
        "happiness": round(after.values.get("happiness", 0.0), 2),
        "finite_guard_ok": all(
            v == v and abs(v) != float("inf")
            for v in after.values.values()),
        "affect": reading.to_dict(),
        "presence": presence.to_dict()
        if hasattr(presence, "to_dict") else str(presence),
    }


def self_test() -> dict[str, Any]:
    """Standalone self-proof: QA + demo + speed + fairness + recovery."""
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof(groups=8, per_group=2, slow_s=0.02)
    fairness = fairness_proof(groups=6)
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ValueError("transient")
        return "recovered"

    recovered = run_with_recovery(flaky, action="self_test_recovery",
                                  backoff_s=0.001)
    ok = (qa["ok"] and speed["ok"] and fairness["ok"]
          and recovered == "recovered")
    record_partner_outcome("self_test", ok,
                          status=None if ok else "errored",
                          detail="standalone self-test")
    return {"ok": ok, "qa": qa, "demo": demo_result, "speed": speed,
            "fairness": fairness, "recovery": recovered}


_ACTIONS = ("health", "metrics", "learning", "qa", "status",
            "capabilities", "demo", "speed-proof", "fairness",
            "specialists", "doctor", "self-test")


def run_partner_department(action: str = "health") -> dict[str, Any]:
    """Dispatch one department action (tool + CLI share this seam)."""
    act = (action or "health").strip().lower()
    if act == "health":
        return health()
    if act == "metrics":
        return {"ok": True, **metrics()}
    if act == "learning":
        return {"ok": True, **learning_stats()}
    if act == "qa":
        return qa_self_check()
    if act == "status":
        return {"ok": health()["ok"], **department_status()}
    if act == "capabilities":
        return {"ok": True, **capability_matrix(),
                "sizing": {p: partner_sizing(p, env={})
                           for p in PROFILE_KINDS}}
    if act == "demo":
        return {"ok": True, "demo": demo()}
    if act == "speed-proof":
        return speed_proof()
    if act == "fairness":
        return fairness_proof()
    if act == "specialists":
        return {"ok": True, **specialist_registry()}
    if act == "doctor":
        return doctor()
    if act == "self-test":
        return self_test()
    return {"ok": False,
            "error": f"unknown partner department action {action!r}; "
                     f"use one of {', '.join(_ACTIONS)}"}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.partner.department <action>``."""
    parser = argparse.ArgumentParser(
        prog="nm partner-department",
        description="partner department corporation (standalone).")
    parser.add_argument("action", nargs="?", default="health",
                        choices=list(_ACTIONS))
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = run_partner_department(args.action)
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    _bootstrap_path()
    raise SystemExit(main())
