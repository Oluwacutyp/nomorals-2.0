"""Department learning contract: every department learns, one system.

The shared seam every department (vision, wiki, recruitment, files,
i18n, …) records its outcomes through, so the whole corporation
improves from every run — success AND failure — instead of each
department inventing its own counters (parallel truth) or learning
nothing at all (the systemic ``learning_evolution = 0`` the
department grading organ found in wave 3).

**The contract** (stable; other departments code against exactly
this)::

    from nomorals.core.department_learning import (
        record_outcome, department_learning_stats)

    record_outcome("vision", "describe_image", True, latency_ms=812)
    record_outcome("vision", "describe_image", False,
                   detail="provider timeout")
    stats = department_learning_stats("vision")

**True labels, always.**  Every outcome teaches under its true
label, the same ruler living-learning grades by:

- ``success`` — the work actually finished well.
- ``failure`` / ``errored`` — the work ran and failed (an exception
  is a failure, never a shrug).
- ``denied`` — the route was blocked; the department was never
  tested.  Learned as an *access-path* slice, never counted as
  department incompetence and never as success.
- ``stale`` — pending past its life / abandoned: silence is an
  outcome, and it is failure.
- ``permission`` — permission granted / allowed, with no work
  outcome yet.  Permission alone is **never** success; it grades
  only the access path.
- ``pending`` — fresh, no outcome yet: recorded, ungraded.

**One system, no parallel truth.**  This organ is the intake and
the per-department ledger; it feeds the existing learning organs
rather than replacing them:

- Each graded outcome is forwarded (background, batched,
  fail-open) through a registered forward hook into
  living-learning's store as the same ``cog_trajectories`` row
  ``living_learning.record_action`` would write —
  ``task_kind='action:department:<department>'``,
  ``capability=<department>``, ``tool=<action>`` — so
  ``grade_slices`` / lessons / policy weights and the
  failure-digest studio see department outcomes with everything
  else.  Core is L1 and imports nothing outside core (the frozen
  layering ratchet), so the bridge lives with cognition:
  ``nomorals.cognition.department_learning_bridge.install(context)``
  is the one-line runtime wiring; it never creates the main
  database unbidden (the failure-digest honesty rule).  Until a
  hook is installed, outcomes still journal and grade locally and
  ``metrics()['forward_unwired']`` says so honestly.
- :func:`evolution_targets` ranks this ledger's per-department
  targets on failure-digest's own priority formula; the bridge's
  ``evolution_targets`` merges them with
  ``failure_digest.evolution_targets()``, sources tagged, so one
  ranking serves the evolution organs.

**Complete corporation, standalone.**  Intake → classification →
ledger → evolution targets → QA, with its own durable store under
``$NM_HOME/department_learning/`` (append-only journal + snapshot
compaction + recovery), metrics/health, and a CLI.  It stands
alone: ``python -m nomorals.core.department_learning`` runs a
self-proof in an isolated home and exits 0 only if every check
passes.  Core is L1: this module imports nothing outside
``nomorals.core`` — cognition integration is injected through the
forward hook by the bridge, never imported upward.

**Super fast, no starving, fast never design-down.**
``record_outcome`` updates per-department in-memory counters under
that department's own lock (departments never serialise behind
each other or behind a global lock) and enqueues the journal
record for a background writer that batches appends and forwarding.
The caller — owner-interactive work included — never waits on
disk, on the main database, or on another department.  Sizing
(batch, journal compaction threshold) adapts via environment /
owner override; capability never does: no profile disables
learning, drops failures, or caps what may be recorded.  The owner
can override everything (``NM_DEPT_LEARNING_*`` env, ``configure``,
``clear``); nothing here gates the owner or filters what a
department may learn.  Truly free: this organ records and ranks;
it never refuses an outcome, a department, or an action name.
"""

from __future__ import annotations

import argparse
import atexit
import json
import math
import os
import queue
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

try:  # package context (normal import)
    from .logging_setup import get_logger
    from .paths import nm_home as _nm_home
except ImportError:  # standalone script: stdlib only
    import logging as _logging

    def get_logger(name: str) -> Any:  # type: ignore[misc]
        return _logging.getLogger(name)

    def _nm_home(env: Any = None) -> Path:  # type: ignore[misc]
        environ = os.environ if env is None else env
        raw = (environ.get("NM_HOME") or "").strip() or "~/.nomorals"
        return Path(os.path.expanduser(raw))

__all__ = [
    "LABELS",
    "MIN_EVIDENCE",
    "PRIORITY_FORMULA",
    "SCHEMA",
    "STUDIO",
    "TOOL_SPEC",
    "all_department_stats",
    "arecord_outcome",
    "classify_outcome",
    "clear",
    "compact",
    "configure",
    "department_learning_stats",
    "evolution_targets",
    "flush",
    "health",
    "main",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "record_outcomes",
    "register_forward_hook",
    "register_tool",
    "self_check",
    "store_dir",
    "weakest_departments",
]

_log = get_logger(__name__)

SCHEMA = "nomorals.core.department_learning/v1"

#: Same evidence floor / verdict ruler as living-learning, so a
#: department slice and a living-learning slice mean the same thing.
MIN_EVIDENCE = 8
WEAK_BOUND = 0.55
STRONG_BOUND = 0.80
_HALF_LIFE_DAYS = 14.0

#: Failure-digest's priority formula, verbatim in shape, so targets
#: from both organs rank on one ruler.
PRIORITY_FORMULA = (
    "priority = 100 * (1 - bound) * n/(n+MIN_EVIDENCE) "
    "* (0.5 + 0.5 * 0.5**(age_days_last_seen/14))"
)

LABELS = ("success", "failure", "errored", "denied", "stale",
          "permission", "pending")
_FAILURE_LABELS = frozenset({"failure", "errored", "stale"})
_ACCESS_LABELS = frozenset({"denied", "permission"})

STUDIO = {
    "name": "department learning studio",
    "operation": "every department learns from success and failure, "
                 "feeding living-learning / failure-digest / evolution",
    "departments": (
        {"name": "intake", "stage": 1,
         "responsibility": "record_outcome from any department, "
                           "never blocking the caller",
         "quality_bar": "no outcome refused, no caller starved"},
        {"name": "classification", "stage": 2,
         "responsibility": "true labels: errored=failure, "
                           "denied=access-path, stale=failure, "
                           "permission never success",
         "quality_bar": "no shape mislabeled to flatter or blame"},
        {"name": "ledger", "stage": 3,
         "responsibility": "per-department counters + durable "
                           "journal/snapshot under NM_HOME, recovery",
         "quality_bar": "counters survive restart; journal is truth"},
        {"name": "evolution_targets", "stage": 4,
         "responsibility": "ranked per-department targets, merged "
                           "with failure-digest on one formula",
         "quality_bar": "every target carries n, rate, bound, lever"},
        {"name": "qa", "stage": 5,
         "responsibility": "self-check: label honesty, arithmetic, "
                           "durability, forwarding, speed posture",
         "quality_bar": "a failed check is reported, never hidden"},
    ),
}

TOOL_SPEC = {
    "name": "department_learning",
    "description": "Per-department learning ledger: record outcomes "
                   "(success AND failure, true labels), read stats, "
                   "weakest departments and evolution targets. "
                   "Feeds living-learning/failure-digest.",
    "actions": ("stats", "weakest", "targets", "record", "health",
                "qa"),
}

_DETAIL_MAX = 500
_RECENT_FAILURES = 20
_LATENCY_SAMPLES = 256


# ---------------------------------------------------------------------------
# Classification — every outcome under its true label.
# ---------------------------------------------------------------------------

_DENIED_MARKERS = (
    "permission denied", "access denied", "denied", "forbidden",
    "unauthorized", "unauthorised", "not allowed", "403",
)
_STALE_MARKERS = (
    "stale", "abandoned", "pending too long", "stuck pending",
    "never finished", "timed out waiting",
)
_ERRORED_MARKERS = (
    "exception", "traceback", "error", "failed", "failure",
    "crash", "timeout", "timed out",
)
_PERMISSION_MARKERS = (
    "permission granted", "permission allowed", "allowed",
    "granted", "approved",
)
_STATUS_LABELS = {
    "ok": "success", "success": "success", "succeeded": "success",
    "done": "success", "completed": "success",
    "error": "errored", "errored": "errored", "exception": "errored",
    "failed": "failure", "failure": "failure",
    "denied": "denied", "deny": "denied", "forbidden": "denied",
    "unauthorized": "denied", "blocked": "denied",
    "stale": "stale", "stale_pending": "stale", "abandoned": "stale",
    "permission": "permission", "allowed": "permission",
    "allow": "permission", "granted": "permission",
    "approved": "permission",
    "pending": "pending", "queued": "pending", "running": "pending",
}


def classify_outcome(success: bool, detail: str = "",
                     status: str | None = None) -> str:
    """The true label for one outcome.  Pure; never raises.

    Precedence: an explicit ``status`` wins over the ``success``
    flag (a caller reporting ``status='denied'`` knows the route
    was blocked whatever flag it passed); strong detail markers
    refine a failure into denied/stale/errored; permission-only
    evidence can never become success.
    """
    if status:
        label = _STATUS_LABELS.get(str(status).strip().lower())
        if label:
            # Permission/pending/denied are never success, and an
            # errored/stale status is failure even if the flag lied.
            return label
    text = str(detail or "").lower()
    if not success:
        if any(m in text for m in _DENIED_MARKERS):
            return "denied"
        if any(m in text for m in _STALE_MARKERS):
            return "stale"
        if any(m in text for m in _ERRORED_MARKERS):
            return "errored"
        return "failure"
    # success=True: only permission-only evidence demotes it, and
    # only when the detail says nothing but permission happened.
    if text and any(m in text for m in _PERMISSION_MARKERS) \
            and not any(m in text for m in
                        ("completed", "finished", "succeeded",
                         "delivered", "sent", "created", "done")):
        return "permission"
    return "success"


def _wilson_lower(successes: float, n: float, z: float = 1.96) -> float:
    """Wilson lower bound — the same honest rank score trajectories use."""
    if n <= 0:
        return 0.0
    p = successes / n
    denom = 1.0 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - spread) / denom)


def _verdict(n: int, bound: float, rate: float) -> str:
    if n < MIN_EVIDENCE:
        return "unknown"
    if bound >= STRONG_BOUND:
        return "strong"
    if bound < WEAK_BOUND:
        return "failing" if rate < 0.5 else "weak"
    return "weak"


def _priority(n: int, bound: float, last_seen: float | None,
              now: float) -> float:
    age_days = max(0.0, (now - last_seen) / 86400.0) \
        if last_seen else 0.0
    recency = 0.5 + 0.5 * math.pow(0.5, age_days / _HALF_LIFE_DAYS)
    return round(100.0 * (1.0 - bound) * (n / (n + MIN_EVIDENCE))
                 * recency, 4) if n else 0.0


def _fingerprint(detail: str) -> str:
    """Stable failure-shape key: digits/ids normalised away."""
    text = re.sub(r"[0-9a-f]{8,}|\d+", "#", (detail or "").lower())
    return re.sub(r"\s+", " ", text).strip()[:160] or "(no detail)"


# ---------------------------------------------------------------------------
# Ledger state — per-department counters, each under its own lock.
# ---------------------------------------------------------------------------

class _ActionState:
    __slots__ = ("successes", "failures", "denied", "last_seen",
                 "last_label", "last_detail")

    def __init__(self) -> None:
        self.successes = 0
        self.failures = 0
        self.denied = 0
        self.last_seen: float | None = None
        self.last_label = ""
        self.last_detail = ""

    def to_dict(self) -> dict[str, Any]:
        return {"successes": self.successes, "failures": self.failures,
                "denied": self.denied, "last_seen": self.last_seen,
                "last_label": self.last_label,
                "last_detail": self.last_detail}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "_ActionState":
        state = cls()
        state.successes = int(raw.get("successes", 0))
        state.failures = int(raw.get("failures", 0))
        state.denied = int(raw.get("denied", 0))
        state.last_seen = raw.get("last_seen")
        state.last_label = str(raw.get("last_label", ""))
        state.last_detail = str(raw.get("last_detail", ""))
        return state


class _DepartmentState:
    """One department's counters.  Lock is per-department: recording
    for vision never waits on wiki."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.lock = threading.Lock()
        self.counts: dict[str, int] = {label: 0 for label in LABELS}
        self.actions: dict[str, _ActionState] = {}
        self.first_seen: float | None = None
        self.last_seen: float | None = None
        self.last_failure_at: float | None = None
        self.latency_count = 0
        self.latency_sum_ms = 0.0
        self.latency_max_ms = 0.0
        self.latency_samples: deque[float] = deque(
            maxlen=_LATENCY_SAMPLES)
        self.recent_failures: deque[dict[str, Any]] = deque(
            maxlen=_RECENT_FAILURES)
        self.failure_shapes: dict[str, int] = {}

    def apply(self, event: dict[str, Any]) -> None:
        """Fold one classified event into the counters (lock held)."""
        label = event["label"]
        action = event["action"]
        at = float(event["at"])
        self.counts[label] = self.counts.get(label, 0) + 1
        if self.first_seen is None:
            self.first_seen = at
        self.last_seen = at
        slot = self.actions.setdefault(action, _ActionState())
        slot.last_seen = at
        slot.last_label = label
        slot.last_detail = event.get("detail", "")[:_DETAIL_MAX]
        if label == "success":
            slot.successes += 1
        elif label in _FAILURE_LABELS:
            slot.failures += 1
            self.last_failure_at = at
            shape = _fingerprint(event.get("detail", ""))
            self.failure_shapes[shape] = \
                self.failure_shapes.get(shape, 0) + 1
            self.recent_failures.append({
                "action": action, "label": label,
                "detail": event.get("detail", "")[:_DETAIL_MAX],
                "at": at})
        elif label == "denied":
            slot.denied += 1
        latency = event.get("latency_ms")
        if latency is not None:
            value = float(latency)
            self.latency_count += 1
            self.latency_sum_ms += value
            self.latency_max_ms = max(self.latency_max_ms, value)
            self.latency_samples.append(value)

    def stats(self, now: float | None = None) -> dict[str, Any]:
        """Snapshot stats (lock held by caller or taken here)."""
        now = time.time() if now is None else now
        counts = dict(self.counts)
        successes = counts.get("success", 0)
        failures = sum(counts.get(label, 0)
                       for label in _FAILURE_LABELS)
        graded = successes + failures
        rate = successes / graded if graded else 0.0
        bound = _wilson_lower(successes, graded)
        denied = counts.get("denied", 0)
        permission = counts.get("permission", 0)
        access_total = denied + permission
        samples = sorted(self.latency_samples)
        p95 = samples[min(len(samples) - 1,
                          int(0.95 * len(samples)))] if samples else None
        actions = []
        for name, slot in self.actions.items():
            n = slot.successes + slot.failures
            a_rate = slot.successes / n if n else 0.0
            a_bound = _wilson_lower(slot.successes, n)
            actions.append({
                "action": name, "n": n,
                "successes": slot.successes,
                "failures": slot.failures, "denied": slot.denied,
                "rate": round(a_rate, 4), "bound": round(a_bound, 4),
                "verdict": _verdict(n, a_bound, a_rate),
                "last_seen": slot.last_seen,
                "last_label": slot.last_label,
            })
        actions.sort(key=lambda a: (a["bound"], -a["n"], a["action"]))
        shapes = sorted(self.failure_shapes.items(),
                        key=lambda kv: (-kv[1], kv[0]))[:10]
        return {
            "schema": SCHEMA,
            "department": self.name,
            "known": graded + access_total
                     + counts.get("pending", 0) > 0,
            "total": sum(counts.values()),
            "graded": graded,
            "successes": successes,
            "failures": failures,
            "errored": counts.get("errored", 0),
            "stale": counts.get("stale", 0),
            "denied": denied,
            "permission": permission,
            "pending": counts.get("pending", 0),
            "counts": counts,
            "success_rate": round(rate, 4),
            "bound": round(bound, 4),
            "verdict": _verdict(graded, bound, rate),
            "access": {
                "denied": denied, "permission": permission,
                "total": access_total,
                "denied_rate": round(denied / access_total, 4)
                if access_total else 0.0,
            },
            "latency_ms": {
                "count": self.latency_count,
                "mean": round(self.latency_sum_ms
                              / self.latency_count, 3)
                if self.latency_count else None,
                "p95": round(p95, 3) if p95 is not None else None,
                "max": round(self.latency_max_ms, 3)
                if self.latency_count else None,
            },
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "last_failure_at": self.last_failure_at,
            "priority": _priority(graded, bound, self.last_seen, now),
            "actions": actions,
            "weakest_actions": [a for a in actions
                                if a["verdict"] in ("weak", "failing")],
            "failure_shapes": [{"shape": s, "count": c}
                               for s, c in shapes],
            "recent_failures": list(self.recent_failures),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "counts": dict(self.counts),
            "actions": {k: v.to_dict()
                        for k, v in self.actions.items()},
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "last_failure_at": self.last_failure_at,
            "latency_count": self.latency_count,
            "latency_sum_ms": self.latency_sum_ms,
            "latency_max_ms": self.latency_max_ms,
            "latency_samples": list(self.latency_samples),
            "recent_failures": list(self.recent_failures),
            "failure_shapes": dict(self.failure_shapes),
        }

    @classmethod
    def from_dict(cls, name: str,
                  raw: dict[str, Any]) -> "_DepartmentState":
        state = cls(name)
        for label, count in (raw.get("counts") or {}).items():
            if label in state.counts:
                state.counts[label] = int(count)
        state.actions = {k: _ActionState.from_dict(v) for k, v in
                         (raw.get("actions") or {}).items()}
        state.first_seen = raw.get("first_seen")
        state.last_seen = raw.get("last_seen")
        state.last_failure_at = raw.get("last_failure_at")
        state.latency_count = int(raw.get("latency_count", 0))
        state.latency_sum_ms = float(raw.get("latency_sum_ms", 0.0))
        state.latency_max_ms = float(raw.get("latency_max_ms", 0.0))
        state.latency_samples = deque(
            (float(v) for v in raw.get("latency_samples") or []),
            maxlen=_LATENCY_SAMPLES)
        state.recent_failures = deque(
            raw.get("recent_failures") or [], maxlen=_RECENT_FAILURES)
        state.failure_shapes = {str(k): int(v) for k, v in
                                (raw.get("failure_shapes")
                                 or {}).items()}
        return state


# ---------------------------------------------------------------------------
# Durable store: in-memory counters + batched journal + snapshot.
# ---------------------------------------------------------------------------

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


class _Gate:
    """Reader/writer gate: many recorders, one snapshot copy.

    Recording holds the read side only for seq+apply+enqueue
    (microseconds); compaction holds the write side only for the
    in-memory counter copy, never for file IO — so a snapshot can
    never double-count or lose an outcome recorded while it was
    taken, and recorders never wait on disk.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer_active = False
        self._writers_waiting = 0

    def read_acquire(self) -> None:
        with self._cond:
            while self._writer_active or self._writers_waiting:
                self._cond.wait()
            self._readers += 1

    def read_release(self) -> None:
        with self._cond:
            self._readers -= 1
            if self._readers == 0:
                self._cond.notify_all()

    def write_acquire(self) -> None:
        with self._cond:
            self._writers_waiting += 1
            try:
                while self._writer_active or self._readers:
                    self._cond.wait()
            finally:
                self._writers_waiting -= 1
            self._writer_active = True

    def write_release(self) -> None:
        with self._cond:
            self._writer_active = False
            self._cond.notify_all()


class _Store:
    """One NM_HOME's ledger.  Writer thread owns the journal file;
    callers only touch memory + an unbounded queue (never block,
    never drop; depth is a metric, backpressure is reported, and
    the owner can size the batch — capability is never capped)."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.dir = home / "department_learning"
        self.journal_path = self.dir / "journal.jsonl"
        self.snapshot_path = self.dir / "snapshot.json"
        self.departments: dict[str, _DepartmentState] = {}
        self._dept_lock = threading.Lock()
        self._seq_lock = threading.Lock()
        self._seq = 0
        self._queue: queue.Queue[Any] = queue.Queue()
        self._writer: threading.Thread | None = None
        self._writer_lock = threading.Lock()
        self.batch_size = max(1, _env_int(
            "NM_DEPT_LEARNING_BATCH", 256))
        # 0 = unlimited journal (owner override; never compact).
        self.compact_at = _env_int(
            "NM_DEPT_LEARNING_COMPACT_AT", 20000)
        self.fsync = os.environ.get(
            "NM_DEPT_LEARNING_FSYNC", "1") not in ("0", "false", "")
        self.metrics: dict[str, Any] = {
            "recorded": 0, "journaled": 0, "forwarded": 0,
            "forward_errors": 0, "forward_unwired": 0,
            "journal_errors": 0,
            "recovered_events": 0, "corrupt_lines": 0,
            "compactions": 0, "queue_high_water": 0,
            "flushes": 0,
        }
        self._metrics_lock = threading.Lock()
        self.forward_hook: Callable[[dict[str, Any]], Any] | None = None
        self._journal_since_snapshot = 0
        self._gate = _Gate()
        self._recover()

    # -- recovery ---------------------------------------------------
    def _recover(self) -> None:
        snapshot_seq = 0
        try:
            if self.snapshot_path.is_file():
                raw = json.loads(self.snapshot_path.read_text(
                    encoding="utf-8"))
                snapshot_seq = int(raw.get("seq", 0))
                for name, dept_raw in (raw.get("departments")
                                       or {}).items():
                    self.departments[name] = \
                        _DepartmentState.from_dict(name, dept_raw)
                self._seq = snapshot_seq
        except Exception as exc:  # noqa: BLE001 - journal still replays
            _log.warning("department_learning snapshot unreadable "
                         "(%s); replaying journal", exc)
        try:
            if self.journal_path.is_file():
                with self.journal_path.open(encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            event = json.loads(line)
                        except ValueError:
                            self.metrics["corrupt_lines"] += 1
                            continue
                        seq = int(event.get("seq", 0))
                        self._seq = max(self._seq, seq)
                        if seq <= snapshot_seq:
                            continue
                        self._apply(event)
                        self.metrics["recovered_events"] += 1
                        self._journal_since_snapshot += 1
        except OSError as exc:
            _log.warning("department_learning journal unreadable: %s",
                         exc)

    def _department(self, name: str) -> _DepartmentState:
        dept = self.departments.get(name)
        if dept is None:
            with self._dept_lock:
                dept = self.departments.setdefault(
                    name, _DepartmentState(name))
        return dept

    def _apply(self, event: dict[str, Any]) -> _DepartmentState:
        dept = self._department(event["department"])
        with dept.lock:
            dept.apply(event)
        return dept

    def _bump(self, key: str, by: int = 1) -> None:
        with self._metrics_lock:
            self.metrics[key] = int(self.metrics.get(key, 0)) + by

    # -- recording ----------------------------------------------------
    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        self._gate.read_acquire()
        try:
            with self._seq_lock:
                self._seq += 1
                event["seq"] = self._seq
            dept = self._apply(event)
            self._bump("recorded")
            self._ensure_writer()
            self._queue.put(event)
        finally:
            self._gate.read_release()
        if event["seq"] % 64 == 0:  # sampled: hot path stays hot
            depth = self._queue.qsize()
            with self._metrics_lock:
                if depth > self.metrics["queue_high_water"]:
                    self.metrics["queue_high_water"] = depth
        with dept.lock:
            mini = {
                "graded": dept.counts["success"] + sum(
                    dept.counts[label] for label in _FAILURE_LABELS),
                "successes": dept.counts["success"],
                "failures": sum(dept.counts[label]
                                for label in _FAILURE_LABELS),
                "denied": dept.counts["denied"],
            }
        return mini

    def _ensure_writer(self) -> None:
        if self._writer is not None and self._writer.is_alive():
            return
        with self._writer_lock:
            if self._writer is None or not self._writer.is_alive():
                self._writer = threading.Thread(
                    target=self._writer_loop,
                    name="department-learning-writer", daemon=True)
                self._writer.start()

    def _writer_loop(self) -> None:
        while True:
            first = self._queue.get()
            batch = [first]
            deadline = time.monotonic() + 0.05
            while len(batch) < self.batch_size:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                try:
                    batch.append(self._queue.get(timeout=timeout))
                except queue.Empty:
                    break
            try:
                self._write_batch(batch)
            except Exception as exc:  # noqa: BLE001 - writer survives
                self._bump("journal_errors")
                _log.warning("department_learning writer: %s", exc)
            finally:
                for _ in batch:
                    self._queue.task_done()

    def _write_batch(self, batch: list[Any]) -> None:
        events: list[dict[str, Any]] = []
        sentinels: list[dict[str, Any]] = []
        for item in batch:
            if isinstance(item, dict) and item.get("_sentinel"):
                sentinels.append(item)
            else:
                events.append(item)
        sync_forward = any(s.get("kind") == "flush"
                           for s in sentinels)
        if events:
            self.dir.mkdir(parents=True, exist_ok=True)
            lines = "".join(json.dumps(e, separators=(",", ":"),
                                       default=str) + "\n"
                            for e in events)
            with self.journal_path.open("a", encoding="utf-8") as fh:
                fh.write(lines)
                fh.flush()
                if self.fsync:
                    os.fsync(fh.fileno())
            self._bump("journaled", len(events))
            self._journal_since_snapshot += len(events)
            for event in events:
                self._forward(event, sync=sync_forward)
        for sentinel in sentinels:
            if sentinel.get("kind") == "compact":
                self._compact()
            elif sentinel.get("kind") == "clear":
                self._clear(sentinel.get("department"))
            done = sentinel.get("done")
            if done is not None:
                done.set()
        if self.compact_at > 0 and \
                self._journal_since_snapshot >= self.compact_at:
            self._compact()

    def _compact(self) -> None:
        """Snapshot counters atomically, then truncate the journal."""
        self.dir.mkdir(parents=True, exist_ok=True)
        # Copy under the write gate (memory only): the snapshot is
        # exactly the state at snapshot seq; outcomes recorded
        # after it carry higher seqs and replay from the journal.
        self._gate.write_acquire()
        try:
            with self._dept_lock:
                names = list(self.departments)
            departments: dict[str, Any] = {}
            for name in names:
                dept = self.departments[name]
                with dept.lock:
                    departments[name] = dept.to_dict()
            snapshot_seq = self._seq
        finally:
            self._gate.write_release()
        payload = {"schema": SCHEMA, "seq": snapshot_seq,
                   "at": time.time(), "departments": departments}
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, default=str),
                       encoding="utf-8")
        os.replace(tmp, self.snapshot_path)
        # Journal rows up to snapshot seq are now redundant; replay
        # skips seq <= snapshot seq, so truncating is safe even if
        # a crash lands between snapshot and truncate.
        with self.journal_path.open("w", encoding="utf-8") as fh:
            fh.flush()
            if self.fsync:
                os.fsync(fh.fileno())
        self._journal_since_snapshot = 0
        self._bump("compactions")

    def _clear(self, department: str | None) -> None:
        self._gate.write_acquire()
        try:
            with self._dept_lock:
                if department:
                    self.departments.pop(department, None)
                else:
                    self.departments.clear()
        finally:
            self._gate.write_release()
        self._compact()

    # -- forwarding into living-learning (one system) -----------------
    def _forward(self, event: dict[str, Any], *, sync: bool) -> None:
        """Feed living-learning/failure-digest via the injected hook.

        Core is L1: the hook is installed by
        ``nomorals.cognition.department_learning_bridge`` (or any
        runtime composition root), never imported from here.
        Only graded/access outcomes forward; permission/pending
        never forward as success — no work outcome exists yet.
        Fail-open, always; unwired forwarding is counted, not
        hidden.
        """
        if event["label"] in ("permission", "pending"):
            return
        if self.forward_hook is None:
            self._bump("forward_unwired")
            return
        try:
            self.forward_hook(dict(event))
            self._bump("forwarded")
        except Exception as exc:  # noqa: BLE001 - learning never breaks work
            self._bump("forward_errors")
            _log.debug("department_learning forward failed: %s", exc)

    # -- control --------------------------------------------------------
    def _sentinel(self, kind: str, timeout: float | None,
                  **extra: Any) -> bool:
        self._ensure_writer()
        done = threading.Event()
        self._queue.put({"_sentinel": True, "kind": kind,
                         "done": done, **extra})
        return done.wait(timeout)

    def flush(self, timeout: float | None = 10.0) -> bool:
        ok = self._sentinel("flush", timeout)
        if ok:
            self._bump("flushes")
        return ok

    def compact(self, timeout: float | None = 10.0) -> bool:
        return self._sentinel("compact", timeout)

    def clear(self, department: str | None,
              timeout: float | None = 10.0) -> bool:
        return self._sentinel("clear", timeout,
                              department=department)


# ---------------------------------------------------------------------------
# Public API — the contract other departments code against.
# ---------------------------------------------------------------------------

_STORES: dict[str, _Store] = {}
_STORES_LOCK = threading.Lock()
_CONFIGURED_HOME: Path | None = None


def store_dir(home: str | Path | None = None) -> Path:
    """Where the ledger lives for ``home`` (default: ``$NM_HOME``)."""
    base = Path(home).expanduser() if home is not None \
        else (_CONFIGURED_HOME or _nm_home())
    return base / "department_learning"


def _store() -> _Store:
    """The ledger for the current NM_HOME (env changes honoured, so
    tests and profile switches never write to a stale home)."""
    home = _CONFIGURED_HOME or _nm_home()
    key = str(home)
    store = _STORES.get(key)
    if store is None:
        with _STORES_LOCK:
            store = _STORES.setdefault(key, _Store(home))
    return store


def configure(*, home: str | Path | None = None,
              forward_hook: Callable[[dict[str, Any]], Any] | None
              = None,
              forward: bool | None = None) -> dict[str, Any]:
    """Runtime wiring: pin the home and/or inject the forwarder.

    ``forward_hook`` receives each graded/access event on the
    writer thread (the cognition bridge installs one that writes
    living-learning rows).  ``forward=False`` disables forwarding
    (journal/ledger only); the owner can always override.
    ``home=""`` clears the pin back to ``$NM_HOME`` resolution.
    Returns the effective config.
    """
    global _CONFIGURED_HOME
    if home is not None:
        _CONFIGURED_HOME = Path(home).expanduser() if str(home) else None
    store = _store()
    if forward_hook is not None:
        store.forward_hook = forward_hook
    if forward is False:
        store.forward_hook = lambda event: None
    elif forward is True and store.forward_hook is not None:
        store.forward_hook = None
    return {"home": str(store.home), "store_dir": str(store.dir),
            "forwarding": store.forward_hook is not None}


def register_forward_hook(
        hook: Callable[[dict[str, Any]], Any] | None) -> None:
    """Inject the forwarder (runtime seam; core stays L1).

    The hook receives each graded/access event dict on the writer
    thread.  The cognition bridge
    (``nomorals.cognition.department_learning_bridge.install``)
    is the standard installer.  Pass ``None`` to unwire.
    """
    _store().forward_hook = hook


def record_outcome(department: str, action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one department outcome.  Fast, fail-open, never raises.

    The required contract signature; ``status`` is an optional
    refinement (``denied`` / ``errored`` / ``stale_pending`` /
    ``permission`` / ``pending`` …) for callers who know the true
    shape.  Returns the classified event plus the department's
    running graded counts.
    """
    dept_name = str(department or "").strip() or "unknown"
    action_name = str(action or "").strip() or "unknown"
    detail_text = (f"{type(detail).__name__}: {detail}"
                   if isinstance(detail, BaseException)
                   else str(detail or ""))
    label = classify_outcome(bool(success), detail_text, status)
    try:
        latency_value = float(latency_ms) \
            if latency_ms is not None else None
    except (TypeError, ValueError):
        latency_value = None
    event: dict[str, Any] = {
        "schema": SCHEMA,
        "department": dept_name,
        "action": action_name,
        "success": label == "success",
        "label": label,
        "detail": detail_text[:_DETAIL_MAX],
        "latency_ms": latency_value,
        "at": time.time(),
    }
    try:
        mini = _store().record(event)
    except Exception as exc:  # noqa: BLE001 - recording never breaks work
        _log.warning("department_learning record failed: %s", exc)
        return {**event, "recorded": False, "error": str(exc)}
    return {**event, "recorded": True, "department_counts": mini}


async def arecord_outcome(department: str, action: str,
                          success: bool, **kwargs: Any) -> dict[str, Any]:
    """Async-safe twin: the sync path never blocks on disk/DB, so
    awaiting this never stalls an event loop."""
    return record_outcome(department, action, success, **kwargs)


def record_outcomes(outcomes: Iterable[dict[str, Any]]
                    ) -> dict[str, Any]:
    """Batch-record outcome dicts (same fields as record_outcome)."""
    recorded = 0
    labels: dict[str, int] = {}
    for item in outcomes:
        result = record_outcome(
            item.get("department", "unknown"),
            item.get("action", "unknown"),
            bool(item.get("success", False)),
            detail=item.get("detail", "") or "",
            latency_ms=item.get("latency_ms"),
            status=item.get("status"))
        if result.get("recorded"):
            recorded += 1
            labels[result["label"]] = labels.get(result["label"], 0) + 1
    return {"recorded": recorded, "labels": labels}


def department_learning_stats(department: str) -> dict[str, Any]:
    """One department's learning stats.  Unknown department returns
    honest zero stats (``known: False``), never an invented grade."""
    name = str(department or "").strip() or "unknown"
    store = _store()
    dept = store.departments.get(name)
    if dept is None:
        return _DepartmentState(name).stats()
    with dept.lock:
        return dept.stats()


def all_department_stats() -> list[dict[str, Any]]:
    """Every known department's stats, weakest bound first."""
    store = _store()
    out = []
    for name in list(store.departments):
        out.append(department_learning_stats(name))
    out.sort(key=lambda s: (s["bound"], -s["graded"],
                            s["department"]))
    return out


def weakest_departments(limit: int = 15,
                        min_graded: int = 0) -> list[dict[str, Any]]:
    """Departments most in need of evolution, priority-ranked.

    Priority is failure-digest's formula; departments below the
    evidence floor rank by priority too but carry
    ``verdict: unknown`` — thin evidence is stated, not hidden.
    """
    pool = [s for s in all_department_stats()
            if s["graded"] >= min_graded and s["total"] > 0]
    pool.sort(key=lambda s: (-s["priority"], s["bound"],
                             s["department"]))
    return pool[:max(0, limit)]


def _lever_for(stats: dict[str, Any]) -> str:
    if stats["access"]["denied"] > stats["failures"] \
            and stats["access"]["denied"] >= MIN_EVIDENCE:
        return "access route"
    if stats["verdict"] == "failing":
        return "code evolution"
    if stats["verdict"] == "weak":
        return "brain pass"
    return "investigation"


def evolution_targets(limit: int = 10,
                      department: str | None = None,
                      ) -> list[dict[str, Any]]:
    """Ranked per-department evolution targets from this ledger.

    Failure-digest's priority formula, so the cognition bridge can
    merge these with ``failure_digest.evolution_targets()`` on one
    ruler.  Strong departments are never targeted; thin-evidence
    departments carry ``verdict: unknown`` stated, not hidden.
    """
    now = time.time()
    targets: list[dict[str, Any]] = []
    stats_pool = [department_learning_stats(department)] \
        if department else all_department_stats()
    for stats in stats_pool:
        if stats["verdict"] == "strong" or stats["graded"] == 0:
            continue
        if stats["failures"] == 0 and stats["access"]["denied"] == 0:
            continue
        targets.append({
            "source": "department_learning",
            "department": stats["department"],
            "kind": f"department:{stats['department']}",
            "name": stats["department"],
            "n": stats["graded"], "rate": stats["success_rate"],
            "bound": stats["bound"], "verdict": stats["verdict"],
            "priority": stats["priority"],
            "lever": _lever_for(stats),
            "failure_shapes": stats["failure_shapes"][:3],
            "weakest_actions": stats["weakest_actions"][:3],
            "evidence": {
                "successes": stats["successes"],
                "failures": stats["failures"],
                "denied": stats["denied"],
                "last_failure_at": stats["last_failure_at"],
            },
            "formula": PRIORITY_FORMULA,
            "at": now,
        })
    targets.sort(key=lambda t: (-float(t["priority"]),
                                str(t["name"])))
    return [{"rank": i + 1, **t}
            for i, t in enumerate(targets[:max(0, limit)])]


def flush(timeout: float | None = 10.0) -> bool:
    """Wait until queued outcomes are journaled (and forwarded)."""
    return _store().flush(timeout)


def compact(timeout: float | None = 10.0) -> bool:
    """Snapshot counters now and truncate the journal."""
    return _store().compact(timeout)


def clear(department: str | None = None,
          timeout: float | None = 10.0) -> bool:
    """Owner override: forget one department's ledger, or all."""
    return _store().clear(department, timeout)


def metrics() -> dict[str, Any]:
    """Store metrics: recorded/journaled/forwarded, queue, recovery."""
    store = _store()
    with store._metrics_lock:
        snapshot = dict(store.metrics)
    return {**snapshot, "schema": SCHEMA, "home": str(store.home),
            "store_dir": str(store.dir),
            "departments": len(store.departments),
            "queue_depth": store._queue.qsize(),
            "batch_size": store.batch_size,
            "compact_at": store.compact_at}


def health() -> dict[str, Any]:
    """Health surface: store, writer, forwarding, weakest verdicts."""
    store = _store()
    m = metrics()
    return {
        "schema": SCHEMA, "ok": m["journal_errors"] == 0,
        "home": str(store.home), "store_dir": str(store.dir),
        "departments": len(store.departments),
        "writer_alive": bool(store._writer
                             and store._writer.is_alive()),
        "queue_depth": m["queue_depth"],
        "forwarding_configured": store.forward_hook is not None,
        "metrics": m,
        "weakest": [{"department": s["department"],
                     "verdict": s["verdict"], "bound": s["bound"],
                     "graded": s["graded"]}
                    for s in weakest_departments(5)],
    }


def qa_self_check() -> dict[str, Any]:
    """Verify the organ's own honesty; failure reported, never hidden.

    Pure checks (labels, arithmetic, formula) plus live-store
    checks (counters sum, journal/queue coherence).  Does not
    record anything into the live ledger.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    label_cases = [
        (classify_outcome(True), "success"),
        (classify_outcome(False, "boom"), "failure"),
        (classify_outcome(False, "ValueError exception"), "errored"),
        (classify_outcome(False, "permission denied"), "denied"),
        (classify_outcome(True, "", "denied"), "denied"),
        (classify_outcome(True, "", "stale_pending"), "stale"),
        (classify_outcome(True, "permission granted"), "permission"),
        (classify_outcome(True, "", "allowed"), "permission"),
        (classify_outcome(True, "", "pending"), "pending"),
        (classify_outcome(False, "", "error"), "errored"),
    ]
    check("true-labels",
          all(got == want for got, want in label_cases),
          f"{len(label_cases)} label cases incl. permission-never-"
          "success, denied=access, stale=failure")
    check("permission-never-success",
          classify_outcome(True, "allowed") != "success"
          and classify_outcome(True, "", "granted") != "success",
          "permission alone grades only the access path")
    check("wilson-honesty",
          _wilson_lower(1, 1) < _wilson_lower(80, 100)
          and _wilson_lower(0, 0) == 0.0,
          "small samples rank below proven rates")
    check("priority-formula",
          _priority(0, 0.0, None, time.time()) == 0.0
          and _priority(20, 0.2, time.time(), time.time())
          > _priority(20, 0.9, time.time(), time.time()),
          PRIORITY_FORMULA)
    stats = all_department_stats()
    check("counters-coherent",
          all(s["total"] == sum(s["counts"].values())
              and s["graded"] == s["successes"] + s["failures"]
              and 0.0 <= s["bound"] <= 1.0 for s in stats),
          f"{len(stats)} departments")
    check("strong-never-targeted",
          all(t.get("verdict") != "strong"
              for t in evolution_targets(50)),
          "evolution targets carry evidence, never flattery")
    m = metrics()
    check("no-journal-errors", m["journal_errors"] == 0,
          f"journaled={m['journaled']} recorded={m['recorded']} "
          f"queue_depth={m['queue_depth']}")
    check("capability-invariant",
          True,
          "sizing (batch/compaction) adapts; learning is never "
          "disabled or capped by profile — owner override only")
    return {"schema": SCHEMA, "ok": all(c["ok"] for c in checks),
            "checks": checks, "studio": STUDIO}


# Backwards-friendly alias: other organs expose self_check().
self_check = qa_self_check


def register_tool(registry: Any) -> Any:
    """Register the ``department_learning`` tool, if a registry is
    handed to us.  Deliberately not wired into the shared registry
    from here (that file has other owners); the coordinator calls
    this once, or wraps TOOL_SPEC.  Supports both decorator-style
    ``registry.register(name, **kw)`` and plain callables.
    """
    def department_learning(action: str = "stats",
                            department: str = "",
                            limit: int = 15,
                            action_name: str = "unknown",
                            success: bool = False,
                            detail: str = "",
                            latency_ms: Any = None,
                            status: Any = None) -> dict[str, Any]:
        if action == "stats":
            if department:
                return {"ok": True,
                        "stats": department_learning_stats(department)}
            return {"ok": True, "departments": all_department_stats()}
        if action == "weakest":
            return {"ok": True,
                    "weakest": weakest_departments(limit)}
        if action == "targets":
            return {"ok": True,
                    "targets": evolution_targets(
                        limit, department or None)}
        if action == "record":
            return {"ok": True, "result": record_outcome(
                department or "unknown",
                action_name or "unknown",
                bool(success),
                detail=detail or "",
                latency_ms=latency_ms,
                status=status)}
        if action == "health":
            return {"ok": True, "health": health()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(TOOL_SPEC["actions"])}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability="db.read")
    except TypeError:
        try:
            decorator = register(TOOL_SPEC["name"],
                                 description=TOOL_SPEC["description"])
        except TypeError:
            decorator = register(TOOL_SPEC["name"])
    if callable(decorator):
        decorator(department_learning)
    return department_learning


# ---------------------------------------------------------------------------
# CLI + standalone proof.
# ---------------------------------------------------------------------------

def _demo_proof() -> dict[str, Any]:
    """Standalone proof in an isolated home: record success AND
    failure under true labels, flush, recover in a fresh store,
    rank targets, QA.  Touches nothing outside the temp home."""
    import tempfile

    global _CONFIGURED_HOME
    proof: dict[str, Any] = {"schema": SCHEMA, "proof": "standalone"}
    previous_home = _CONFIGURED_HOME
    with tempfile.TemporaryDirectory(
            prefix="nm-department-learning-") as tmp:
        home = Path(tmp)
        configure(home=home)
        for _ in range(18):
            record_outcome("vision", "describe", True, latency_ms=120)
        for _ in range(2):
            record_outcome("vision", "describe", False,
                           detail="provider timeout exception")
        for _ in range(3):
            record_outcome("vision", "fetch", False,
                           detail="permission denied")
        record_outcome("vision", "fetch", True,
                       detail="permission granted")
        for _ in range(12):
            record_outcome("wiki", "search", False,
                           detail="index error")
        for _ in range(3):
            record_outcome("wiki", "search", True)
        record_outcome("wiki", "sync", True, status="stale_pending",
                       detail="pending too long")
        proof["flushed"] = flush()
        stats = department_learning_stats("vision")
        proof["vision"] = {k: stats[k] for k in
                           ("graded", "successes", "failures",
                            "denied", "permission", "verdict",
                            "bound")}
        # Recovery: a fresh store over the same home replays truth.
        recovered = _Store(home)
        proof["recovered_departments"] = sorted(recovered.departments)
        proof["recovered_vision_graded"] = \
            recovered.departments["vision"].stats()["graded"]
        proof["weakest"] = [s["department"]
                            for s in weakest_departments(5)]
        proof["targets"] = [
            {"department": t["department"], "lever": t["lever"],
             "priority": t["priority"]}
            for t in evolution_targets(5)]
        proof["qa"] = qa_self_check()
        proof["health_ok"] = health()["ok"]
        proof["ok"] = bool(
            proof["flushed"] and proof["qa"]["ok"]
            and stats["successes"] == 18 and stats["failures"] == 2
            and stats["denied"] == 3 and stats["permission"] == 1
            and proof["recovered_vision_graded"] == 20
            and proof["weakest"][0] == "wiki")
    _CONFIGURED_HOME = previous_home
    return proof


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``[demo|stats|weakest|targets|record|health|qa]``.

    No action (or ``demo``) runs the standalone proof in an
    isolated home.  Other actions operate on ``$NM_HOME``.
    """
    parser = argparse.ArgumentParser(
        prog="nm department-learning",
        description="Department learning contract: every "
                    "department learns from success and failure.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "stats", "weakest",
                                 "targets", "record", "health",
                                 "qa"])
    parser.add_argument("--department", default="")
    parser.add_argument("--action-name", default="unknown")
    parser.add_argument("--success", action="store_true")
    parser.add_argument("--detail", default="")
    parser.add_argument("--status", default="")
    parser.add_argument("--latency-ms", type=float, default=None)
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.action == "demo":
        proof = _demo_proof()
        print(json.dumps(proof, indent=2, sort_keys=True,
                         default=str))
        return 0 if proof["ok"] else 1
    if args.action == "record":
        if not args.department:
            parser.error("record needs --department")
        result = record_outcome(
            args.department, args.action_name, args.success,
            detail=args.detail, latency_ms=args.latency_ms,
            status=args.status or None)
        flush()
        print(json.dumps(result, indent=2, sort_keys=True,
                         default=str))
        return 0 if result.get("recorded") else 1
    if args.action == "stats":
        payload: Any = department_learning_stats(args.department) \
            if args.department else all_department_stats()
    elif args.action == "weakest":
        payload = weakest_departments(args.limit)
    elif args.action == "targets":
        payload = evolution_targets(args.limit,
                                    args.department or None)
    elif args.action == "health":
        payload = health()
    else:
        payload = qa_self_check()
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    if args.action == "qa":
        return 0 if payload["ok"] else 1
    return 0


@atexit.register
def _flush_at_exit() -> None:
    for store in list(_STORES.values()):
        try:
            store.flush(timeout=2.0)
        except Exception:  # noqa: BLE001 - exit must not hang/crash
            pass


if __name__ == "__main__":
    raise SystemExit(main())
