"""Unified scheduler — ONE scheduler for ambient + deliberate work.

Replaces the split-brain pattern where idle ticks, presence heartbeats,
and missions each ran on their own timing. Here there is one queue and
one ``run_due()``:

* **Ambient work** — organ ticks registered with
  :meth:`UnifiedScheduler.register_organ_tick`. A tick is an organ's
  periodic job (e.g. presence heartbeat every 30 min). Ticks are
  in-memory registrations: callables cannot survive a restart, so after
  a restart the owner re-registers them (the same way the old
  ``ensure_heartbeat_job`` re-registered on boot).
* **Deliberate work** — missions. ``Mission = organ tick with a plan``:
  a mission is a dict (or a :class:`nomorals.missions.mission.Mission`,
  duck-typed) carrying a ``plan`` — a list of steps. Each step names a
  handler (``{"name": ..., "handler": ...}``); handlers are callables
  registered with :meth:`register_handler` and re-registered after a
  restart. The *mission itself* — goal, plan, due time, status — is
  persisted, so it survives ``kill -9``.

Kill-9 durability: the mission queue lives in a JSON file written
**write-ahead** — the new queue is written to a temp file in the same
directory, fsynced, then atomically renamed over the old queue, then
the directory is fsynced. A crash mid-write leaves either the old or
the new queue intact, never a torn half-file. A mission is marked
``running`` (and persisted) *before* its steps execute, so a kill
mid-run leaves it ``running``; on reload, ``running`` missions are
treated as due again (at-least-once, the same contract as
``nomorals.missions.runner`` — a step may run twice, never zero times
without a record).

Optional collaborators (all duck-typed at this seam, all optional —
the composition root :mod:`nomorals.autonomy.wiring` constructs the
REAL satellites and passes them in; see ``nm why``):

* ``rhythm`` — an :class:`OwnerRhythm` with
  ``should_fire(now, priority=..., kind=...)``. Quiet-hour / busy /
  low-intensity deferrals happen here, before any work runs.
* ``budget`` — a :class:`BudgetGovernor` with
  ``check(organ)`` returning a mapping with ``allowed``. Over-ceiling
  work is deferred, not executed.
* ``why_store`` — a :class:`WhyStore` with ``record(...)``.
  Every firing (mission or tick) is explained there for ``nm why``.
* ``preemption`` — a :class:`PreemptionLog` with
  ``log_preempted(...)``. Every gate deferral (rhythm/budget) is
  logged there: the gate displaced the firing, and the log is the
  durable answer to "why didn't that run".

``run_due()`` never raises for one bad firing: a failing tick or
mission step is recorded (failed tick / failed mission) and the rest
of the due list still runs.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .failures import record_failure
from .preemption import PriorityLadder

_log = get_logger(__name__)

__all__ = ["UnifiedScheduler", "atomic_write_json", "normalize_mission",
           "UNIFIED_SCHEDULER_JOB", "UNIFIED_SCHEDULER_TOOL",
           "UNIFIED_SCHEDULER_SPEC", "ensure_unified_scheduler_job",
           "run_unified_scheduler_tick_once"]

#: Durable unified-scheduler driver job: name, tool payload, default
#: cadence. The live scheduler fires ``run_due()`` on the boot-built
#: stack every 5m (the live scheduler's own wall cadence) — before
#: this driver existed only ``nm why run`` ever called ``run_due()``.
UNIFIED_SCHEDULER_JOB = "unified scheduler tick"
UNIFIED_SCHEDULER_TOOL = "__unified_scheduler_tick__"
UNIFIED_SCHEDULER_SPEC = "every 5m"


def _priority_rank(priority: str) -> int:
    """Rank on the canonical coordinator ladder
    (:class:`nomorals.autonomy.preemption.PriorityLadder`) — the
    scheduler no longer keeps a private copy of the ladder (AA-35);
    aliases (``owner_direct``, ``urgent``, ``low``…) normalize through
    the same table the preemption log uses."""
    return PriorityLadder.rank(priority)


def _new_id(prefix: str = "sched") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _to_ts(now: Any) -> float:
    """Accept None / epoch float / datetime for ``now``."""
    if now is None:
        return time.time()
    if isinstance(now, (int, float)):
        return float(now)
    to_ts = getattr(now, "timestamp", None)
    if callable(to_ts):
        return float(to_ts())
    return float(now)


def atomic_write_json(path: str | Path, payload: dict[str, Any]) -> None:
    """Write ``payload`` as JSON atomically (write-ahead + rename).

    Delegates to the shared storage helper (unique tmp + fsync +
    replace + directory fsync); this name stays for existing callers.
    Sorted keys + ``default=str`` preserve this module's queue format.
    """
    from ..storage.atomic_write import atomic_write_json as _shared

    try:
        _shared(path, payload, sort_keys=True, default=str)
    except Exception as exc:
        record_failure("unified.atomic_write_json", exc)
        raise

def normalize_mission(mission: Any, *, now: float | None = None) -> dict[str, Any]:
    """Normalize a mission (dict / Mission / duck-typed object) to a
    JSON-able queue record. Never mutates the caller's object."""
    ts = now if now is not None else time.time()
    if isinstance(mission, dict):
        data = dict(mission)
    elif hasattr(mission, "to_dict"):
        try:
            data = dict(mission.to_dict())
        except Exception:  # noqa: BLE001 - fall back to attributes
            data = {}
    else:
        data = {}
    if not data:
        for attr in ("id", "goal", "name", "status", "state", "metadata",
                     "priority", "tags"):
            value = getattr(mission, attr, None)
            if value is not None:
                data[attr] = value
        state = data.get("state") or {}
        if isinstance(state, dict) and state.get("plan"):
            data["plan"] = state["plan"]
    plan_raw = data.get("plan") or data.get("steps") or []
    plan: list[dict[str, Any]] = []
    for step in plan_raw if isinstance(plan_raw, list) else []:
        if isinstance(step, str):
            plan.append({"name": step, "handler": step})
        elif isinstance(step, dict):
            entry = dict(step)
            entry.setdefault("name", entry.get("handler", "step"))
            entry.setdefault("handler", entry.get("name", "step"))
            plan.append(entry)
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    record = {
        "id": str(data.get("id") or _new_id("mission")),
        "goal": str(data.get("goal") or data.get("name") or "unspecified mission"),
        "name": str(data.get("name") or data.get("goal") or "mission"),
        "plan": plan,
        "status": str(data.get("status") or "pending"),
        "priority": str(data.get("priority") or metadata.get("priority")
                        or "scheduled").lower(),
        "organ": str(data.get("organ") or metadata.get("organ") or ""),
        "due_at": float(data.get("due_at") or data.get("run_at") or ts),
        "created_at": float(data.get("created_at") or ts),
        "attempts": int(data.get("attempts") or 0),
        "error": str(data.get("error") or ""),
        "metadata": metadata,
        # Lease fencing + honest completion bookkeeping. These survive
        # a restart: a fresh claim token fences a stale executor, and
        # completed_at is when work finished (not when it was created).
        "claim_token": str(data.get("claim_token") or ""),
        "claimed_at": float(data.get("claimed_at") or 0.0),
        "completed_at": float(data.get("completed_at") or 0.0),
        "cancel_requested": bool(data.get("cancel_requested")),
        "verification": str(data.get("verification") or ""),
    }
    if record["status"] not in {"pending", "running", "done", "failed",
                                "cancelled", "not_verified"}:
        record["status"] = "pending"
    # Never silently drop caller fields (verification criteria, retry
    # policy, owner force flags ride here): unknown keys are preserved.
    for key, value in data.items():
        record.setdefault(str(key), value)
    return record


def _outcome_failed(outcome: Any) -> str:
    """Failure reason when a handler outcome *declares* failure.

    A handler returning ``False`` or ``{"ok": False, ...}`` /
    ``{"status": "failed"}`` has failed — recording it as success
    would teach the loop a lie. ``None`` is no verdict (legacy
    handlers return None on success) and stays success.
    """
    if outcome is False:
        return "handler returned False"
    if isinstance(outcome, dict):
        if outcome.get("ok") is False:
            return str(outcome.get("error") or outcome.get("reason")
                       or "handler reported ok=False")[:300]
        status = str(outcome.get("status") or "").strip().lower()
        if status in ("failed", "error", "denied", "not_verified"):
            return str(outcome.get("error") or outcome.get("reason")
                       or f"handler reported status={status}")[:300]
    return ""


_OWNER_PRIORITIES = frozenset(
    {"safety", "owner-direct", "owner_direct", "owner", "urgent",
     "critical"})


def _owner_forced(priority: str, metadata: dict[str, Any] | None,
                  force: bool = False) -> bool:
    """Owner sovereignty: owner-direct/safety work and explicit owner
    force are never deferred by rhythm/budget gates."""
    if force:
        return True
    if str(priority or "").strip().lower() in _OWNER_PRIORITIES:
        return True
    meta = metadata or {}
    return bool(meta.get("force") or meta.get("owner_override")
                or meta.get("owner_direct"))


class UnifiedScheduler:
    """ONE scheduler: ambient organ ticks + deliberate missions."""

    def __init__(self, queue_path: str | Path, *,
                 why_store: Any = None,
                 rhythm: Any = None,
                 budget: Any = None,
                 preemption: Any = None,
                 clock: Callable[[], float] | None = None,
                 workers: int | None = None,
                 owner_reserve: int | None = None,
                 claim_ttl_s: float = 300.0,
                 aging_s: float = 300.0) -> None:
        self.queue_path = Path(queue_path)
        self.why_store = why_store
        self.rhythm = rhythm
        self.budget = budget
        self.preemption = preemption
        self._clock = clock or time.time
        #: Parallel dispatch width (None = profile-aware lane default;
        #: owner may pin any width, no cap). A hung mission/tick wedges
        #: only its own lane — never the whole due list.
        self.workers = workers
        self.owner_reserve = owner_reserve
        #: A running mission's claim lease: another stack may reclaim
        #: only after this long without completion (at-least-once).
        self.claim_ttl_s = max(0.0, float(claim_ttl_s))
        #: Fairness aging: each aging_s of waiting promotes a firing
        #: one priority rank (never above owner-direct).
        self.aging_s = max(0.0, float(aging_s))
        self._instance_id = _new_id("stack")
        self._lock = threading.RLock()
        self._lanes: Any = None
        self._lanes_lock = threading.Lock()
        #: mission ids / tick names executing on THIS stack right now
        #: (overlap guard: a concurrent run_due never double-fires).
        self._in_flight: set[str] = set()
        self.load_error: str | None = None
        self.quarantined_path: Path | None = None
        #: name -> {fn, interval, priority, organ, next_due}
        self._ticks: dict[str, dict[str, Any]] = {}
        #: handler name -> callable (mission plan steps)
        self._handlers: dict[str, Callable[..., Any]] = {}
        self._missions: list[dict[str, Any]] = []
        self._load()

    # ── locking / lanes ──────────────────────────────────────────

    @contextlib.contextmanager
    def _file_lock(self):
        """Cross-process lock on the queue file (claim fencing).

        Two stacks sharing one queue file must not both claim the
        same mission. flock on a sidecar lock file; where flock is
        unavailable the in-process lock still applies and claim
        tokens fence completion writes.
        """
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.queue_path.with_suffix(
            self.queue_path.suffix + ".lock")
        fh = None
        try:
            fh = open(lock_path, "a+")
            try:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            except Exception:  # noqa: BLE001 - token fencing remains
                pass
            yield
        finally:
            if fh is not None:
                try:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except Exception:  # noqa: BLE001
                    pass
                fh.close()

    def _get_lanes(self) -> Any:
        with self._lanes_lock:
            if self._lanes is None:
                from ..core.lanes import PriorityLaneExecutor
                self._lanes = PriorityLaneExecutor(
                    workers=self.workers,
                    interactive_reserve=self.owner_reserve,
                    thread_name_prefix="nm-autonomy")
            return self._lanes

    def dispatch_stats(self) -> dict[str, Any]:
        """Lane stats (width, reserve, waits) or not-yet-started."""
        if self._lanes is None:
            return {"started": False, "workers": self.workers,
                    "owner_reserve": self.owner_reserve}
        return {"started": True, **self._lanes.stats()}

    def close(self) -> None:
        """Shut the dispatch lanes down (idempotent)."""
        with self._lanes_lock:
            lanes, self._lanes = self._lanes, None
        if lanes is not None:
            lanes.shutdown(wait=False)

    def _record_learning(self, action: str, success: bool, *,
                         detail: str = "",
                         status: str | None = None) -> None:
        """Feed the shared department-learning contract (fail-open)."""
        try:
            from .department import record_autonomy_outcome
            record_autonomy_outcome(action, success, detail=detail,
                                    status=status)
        except Exception:  # noqa: BLE001 - learning never breaks firing
            _log.debug("autonomy learning record failed", exc_info=True)

    # ── persistence ──────────────────────────────────────────────

    def _load(self) -> None:
        if not self.queue_path.exists():
            self._missions = []
            return
        try:
            raw = json.loads(self.queue_path.read_text(encoding="utf-8"))
            missions = raw.get("missions", []) if isinstance(raw, dict) else raw
            self._missions = [normalize_mission(m) for m in missions or []]
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            # Quarantine, never overwrite: the corrupt queue is the
            # only record of owed work; starting empty and persisting
            # over it would silently delete every mission.
            self.load_error = f"{type(exc).__name__}: {exc}"
            record_failure("unified.load", exc)
            stamp = time.strftime("%Y%m%d%H%M%S")
            target = self.queue_path.with_name(
                f"{self.queue_path.name}.corrupt-{stamp}-"
                f"{uuid.uuid4().hex[:6]}")
            try:
                os.replace(self.queue_path, target)
                self.quarantined_path = target
            except OSError as exc2:  # noqa: BLE001
                record_failure("unified.quarantine", exc2)
            _log.warning("unified scheduler queue unreadable (%s) — "
                         "quarantined to %s, starting empty rather "
                         "than inventing state", exc, target)
            self._missions = []

    def _persist(self) -> None:
        atomic_write_json(self.queue_path,
                          {"version": 1, "missions": self._missions})

    def refresh(self) -> None:
        """Re-read the durable mission queue from disk.

        The in-memory list is a snapshot from construction: a second
        runtime sharing the queue file may have scheduled missions
        since. Producers call this before deduping, so they see the
        durable truth instead of scheduling a duplicate of a mission
        another stack already persisted. (``run_due`` deliberately
        does NOT refresh: a mission marked ``running`` mid-crash is
        retried by design — at-least-once — and refreshing there
        would only re-read the same running rows.)
        """
        self._load()

    # ── registration ─────────────────────────────────────────────

    def register_organ_tick(self, name: str, fn: Callable[..., Any],
                            interval: float, *,
                            priority: str = "ambient",
                            organ: str = "",
                            start_now: float | None = None) -> str:
        """Register a periodic organ tick. ``interval`` in seconds."""
        if not callable(fn):
            raise ValueError(f"organ tick {name!r} needs a callable")
        if interval <= 0:
            raise ValueError(f"organ tick {name!r} needs interval > 0")
        now = self._clock()
        with self._lock:
            self._ticks[str(name)] = {
                "fn": fn,
                "interval": float(interval),
                "priority": str(priority or "ambient").lower(),
                "organ": str(organ or name),
                "next_due": float((start_now if start_now is not None
                                  else now) + interval),
                "failures": 0,
            }
        return str(name)

    def register_handler(self, name: str, fn: Callable[..., Any]) -> str:
        """Register a handler for mission plan steps named ``name``."""
        if not callable(fn):
            raise ValueError(f"handler {name!r} needs a callable")
        self._handlers[str(name)] = fn
        return str(name)

    def unregister_tick(self, name: str) -> bool:
        return self._ticks.pop(str(name), None) is not None

    def handler_names(self) -> list[str]:
        return sorted(self._handlers)

    def tick_names(self) -> list[str]:
        return sorted(self._ticks)

    def missing_handlers(self, *, due_only: bool = True,
                         now: Any = None) -> dict[str, list[str]]:
        """Mission id -> plan handler names with no registered
        handler. A handler-less mission must never be marked done
        with its steps 'skipped' — callers (``nm why run``) refuse
        up front, and ``run_due`` leaves it pending."""
        now_ts = _to_ts(now) if now is not None else self._clock()
        out: dict[str, list[str]] = {}
        for mission in self._missions:
            if mission["status"] not in ("pending", "running"):
                continue
            if due_only and float(mission.get("due_at") or 0) > now_ts:
                continue
            missing = [str(step.get("handler") or step.get("name") or "")
                       for step in mission.get("plan") or []
                       if str(step.get("handler")
                              or step.get("name") or "")
                       not in self._handlers]
            if missing:
                out[mission["id"]] = missing
        return out

    # ── missions ─────────────────────────────────────────────────

    def schedule_mission(self, mission: Any) -> str:
        """Persist a mission (write-ahead) and return its id.

        The mission is durable *before* this returns — a kill-9
        immediately after scheduling loses nothing. Scheduling
        refreshes from disk under the queue lock first, so a second
        stack's missions are never clobbered by this stack's stale
        snapshot; a duplicate id is refused by name instead of
        creating two missions one cancel cannot tell apart. A
        persist failure rolls the in-memory append back — the
        caller never hears success for a mission that is not durable.
        """
        record = normalize_mission(mission, now=self._clock())
        record["status"] = "pending"
        record["claim_token"] = ""
        record["claimed_at"] = 0.0
        record["cancel_requested"] = False
        with self._lock, self._file_lock():
            self._load()
            if any(m["id"] == record["id"] for m in self._missions):
                raise ValueError(
                    f"mission id {record['id']!r} already scheduled")
            self._missions.append(record)
            try:
                self._persist()
            except Exception:
                self._missions = [m for m in self._missions
                                  if m["id"] != record["id"]]
                raise
        _log.info("unified scheduler: mission %s scheduled (%s)",
                  record["id"], record["goal"][:60])
        return record["id"]

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        for mission in self._missions:
            if mission["id"] == mission_id:
                return dict(mission)
        return None

    def pending_missions(self) -> list[dict[str, Any]]:
        return [dict(m) for m in self._missions
                if m["status"] in ("pending", "running")]

    def all_missions(self) -> list[dict[str, Any]]:
        return [dict(m) for m in self._missions]

    def cancel_mission(self, mission_id: str) -> bool:
        """Cancel a mission. Pending cancels outright; running sets
        ``cancel_requested`` — the executor's completion write is
        fenced by its claim token and lands as ``cancelled``, never
        overwriting the owner's cancel with ``done``."""
        with self._lock, self._file_lock():
            self._load()
            for mission in self._missions:
                if mission["id"] != mission_id:
                    continue
                if mission["status"] == "pending":
                    mission["status"] = "cancelled"
                    mission["completed_at"] = self._clock()
                    self._persist()
                    return True
                if mission["status"] == "running":
                    mission["cancel_requested"] = True
                    self._persist()
                    return True
                return False
        return False

    # ── execution ────────────────────────────────────────────────

    def _gated(self, *, priority: str, organ: str, kind: str,
               now: float, metadata: dict[str, Any] | None = None,
               force: bool = False) -> tuple[bool, str]:
        """Rhythm + budget gates. Returns (allowed, reason).

        Owner-direct / safety work and explicit owner force are
        never gated — gates pace ambient autonomy, they do not
        outrank the owner.
        """
        if _owner_forced(priority, metadata, force):
            return True, ""
        if self.rhythm is not None:
            try:
                if not self.rhythm.should_fire(
                        now, priority=priority, kind=kind):
                    return False, "rhythm: quiet hours / busy / low intensity"
            except Exception as exc:  # noqa: BLE001 - a broken gate defers, never crashes
                _log.warning("rhythm gate failed: %s", exc)
                return False, f"rhythm gate error: {exc}"
        if self.budget is not None:
            try:
                try:
                    verdict = self.budget.check(
                        organ or "scheduler", priority=priority)
                except TypeError:
                    verdict = self.budget.check(organ or "scheduler")
                if isinstance(verdict, dict) and not verdict.get("allowed", True):
                    return False, str(verdict.get("reason") or "budget deferred")
                if verdict is False:
                    return False, "budget deferred"
            except Exception as exc:  # noqa: BLE001
                _log.warning("budget gate failed: %s", exc)
                return False, f"budget gate error: {exc}"
        return True, ""

    def _explain(self, *, what_fired: str, evidence: dict[str, Any],
                 did: str, happened: str, model: str = "") -> None:
        if self.why_store is None:
            return
        try:
            self.why_store.record(
                what_fired=what_fired, evidence=evidence, model=model,
                did=did, happened=happened)
        except Exception:  # noqa: BLE001 - explanation never breaks execution
            _log.debug("why record failed", exc_info=True)

    def _claim_mission(self, mission_id: str,
                       now: float) -> dict[str, Any] | None:
        """Claim one due mission under the queue lock (lease fencing).

        Refreshes from disk, then CASes pending -> running with a
        fresh claim token (persisted before any step runs). A running
        mission with a live claim (younger than ``claim_ttl_s``) is
        owned by another stack and returns None; a stale claim is
        reclaimed (at-least-once after a crash). Returns the claimed
        snapshot, or None when another stack owns it / it resolved.
        """
        token = f"{self._instance_id}:{uuid.uuid4().hex[:12]}"
        with self._lock, self._file_lock():
            self._load()
            for mission in self._missions:
                if mission["id"] != mission_id:
                    continue
                if mission["status"] == "running":
                    claimed_at = float(mission.get("claimed_at") or 0.0)
                    if (mission.get("claim_token")
                            and self.claim_ttl_s > 0
                            and now - claimed_at < self.claim_ttl_s):
                        return None  # live lease elsewhere
                elif mission["status"] != "pending":
                    return None
                mission["status"] = "running"
                mission["claim_token"] = token
                mission["claimed_at"] = now
                mission["attempts"] = int(mission.get("attempts") or 0) + 1
                self._persist()
                return dict(mission)
        return None

    def _claim_missions(self, mission_ids: list[str],
                        now: float) -> dict[str, dict[str, Any]]:
        """Batch form of :meth:`_claim_mission`: one load, one persist.

        Same lease fencing per mission (live claim elsewhere or a
        resolved status simply omits that id); claiming N due
        missions costs one fsync'd queue write, not N.
        """
        claimed: dict[str, dict[str, Any]] = {}
        if not mission_ids:
            return claimed
        wanted = set(mission_ids)
        with self._lock, self._file_lock():
            self._load()
            for mission in self._missions:
                if mission["id"] not in wanted:
                    continue
                if mission["status"] == "running":
                    claimed_at = float(mission.get("claimed_at") or 0.0)
                    if (mission.get("claim_token")
                            and self.claim_ttl_s > 0
                            and now - claimed_at < self.claim_ttl_s):
                        continue  # live lease elsewhere
                elif mission["status"] != "pending":
                    continue
                mission["status"] = "running"
                mission["claim_token"] = _new_id("claim")
                mission["claimed_at"] = now
                mission["attempts"] = int(mission.get("attempts") or 0) + 1
                claimed[mission["id"]] = dict(mission)
            if claimed:
                self._persist()
        return claimed

    def _finish_mission(self, claimed: dict[str, Any], *,
                        status: str, error: str = "",
                        verification: str = "",
                        due_at: float | None = None,
                        now: float) -> str:
        """Persist a mission outcome, fenced by the claim token.

        Re-reads the queue under lock: if the token no longer
        matches, a newer executor owns the mission and this stale
        completion writes nothing (``fencing_lost``). An owner cancel
        requested mid-run lands as ``cancelled``. Returns the status
        actually persisted.
        """
        token = str(claimed.get("claim_token") or "")
        with self._lock, self._file_lock():
            self._load()
            for mission in self._missions:
                if mission["id"] != claimed["id"]:
                    continue
                if token and mission.get("claim_token") != token:
                    return "fencing_lost"
                if mission.get("cancel_requested") and status != "pending":
                    status = "cancelled"
                    error = error or "cancelled by owner during run"
                mission["status"] = status
                mission["error"] = error[:500]
                mission["verification"] = verification
                mission["claim_token"] = ""
                mission["claimed_at"] = 0.0
                if due_at is not None:
                    mission["due_at"] = float(due_at)
                if status in ("done", "failed", "cancelled",
                              "not_verified"):
                    mission["completed_at"] = now
                self._persist()
                return status
        return "fencing_lost"

    def _run_mission(self, mission: dict[str, Any],
                     now: float) -> dict[str, Any]:
        """Execute one claimed mission's plan steps in order.

        Honesty rules: a step whose handler declares failure
        (``False`` / ``ok=False`` / ``status=failed``) fails the
        mission; an empty plan, or a mission carrying verification
        criteria no step verified, lands as ``not_verified`` —
        never ``done``. Failures retry with backoff when the
        mission declares ``max_attempts`` > 1 (owner-set; default
        one attempt, terminal ``failed``). Every outcome records
        into department learning under its true label.
        """
        meta = mission.get("metadata") or {}
        missing = [str(step.get("handler") or step.get("name") or "")
                   for step in mission.get("plan") or []
                   if str(step.get("handler")
                          or step.get("name") or "")
                   not in self._handlers]
        if missing:
            # Never mark a handler-less mission done/skipped: it
            # stays pending for a runtime that registers the handler.
            # The claim attempt is refunded — it never ran.
            claimed = dict(mission)
            with self._lock, self._file_lock():
                self._load()
                for row in self._missions:
                    if row["id"] == mission["id"] and (
                            not claimed.get("claim_token")
                            or row.get("claim_token")
                            == claimed.get("claim_token")):
                        row["status"] = "pending"
                        row["attempts"] = max(
                            0, int(row.get("attempts") or 1) - 1)
                        row["claim_token"] = ""
                        row["claimed_at"] = 0.0
                        row["error"] = (
                            "no handler registered for "
                            + ", ".join(repr(m) for m in missing)
                            + " — left pending, not done")
                        self._persist()
                        break
            self._explain(
                what_fired=f"mission:{mission['id']}",
                evidence={"goal": mission["goal"],
                          "missing_handlers": missing},
                did=f"refused mission {mission['name']!r}: handlers "
                    "not registered on this stack",
                happened="left pending (not marked done)")
            self._record_learning(
                "mission", False, status="denied",
                detail=f"missing handlers {missing}")
            return {"kind": "mission", "id": mission["id"],
                    "status": "deferred",
                    "reason": ("no handler registered for "
                               + ", ".join(repr(m) for m in missing)
                               + " — left pending, not done"),
                    "missing_handlers": missing}
        step_results: list[dict[str, Any]] = []
        failure = ""
        verified = bool(meta.get("verified_evidence"))
        for step in mission.get("plan") or []:
            handler_name = str(step.get("handler") or step.get("name") or "")
            fn = self._handlers.get(handler_name)
            if fn is None:  # raced unregister: honest skip, not done
                failure = f"handler {handler_name!r} unregistered mid-run"
                step_results.append({
                    "step": step.get("name", handler_name),
                    "status": "failed", "error": failure})
                break
            try:
                outcome = fn(mission, step)
            except Exception as exc:  # noqa: BLE001 - one bad step fails the mission, not run_due
                failure = f"step {step.get('name')!r} raised {type(exc).__name__}: {exc}"
                step_results.append({"step": step.get("name", handler_name),
                                     "status": "failed", "error": failure[:300]})
                break
            declared = _outcome_failed(outcome)
            if declared:
                failure = f"step {step.get('name')!r} failed: {declared}"
                step_results.append({"step": step.get("name", handler_name),
                                     "status": "failed",
                                     "error": failure[:300]})
                break
            if isinstance(outcome, dict) and outcome.get("verified"):
                verified = True
            step_results.append({"step": step.get("name", handler_name),
                                 "status": "ok",
                                 "outcome": outcome if isinstance(outcome, (str, int, float, bool)) else str(outcome)[:300]})
        attempts = int(mission.get("attempts") or 1)
        try:
            max_attempts = max(1, int(meta.get("max_attempts") or 1))
        except (TypeError, ValueError):
            max_attempts = 1
        criteria = (meta.get("verification_criteria")
                    or meta.get("requires_verification")
                    or mission.get("verification_criteria")
                    or mission.get("requires_verification"))
        if failure and attempts < max_attempts:
            try:
                base_delay = max(0.0, float(
                    meta.get("retry_delay_s") or 60.0))
            except (TypeError, ValueError):
                base_delay = 60.0
            delay = base_delay * (2.0 ** (attempts - 1))
            status = self._finish_mission(
                mission, status="pending", error=failure,
                due_at=now + delay, now=now)
            happened = (f"failed attempt {attempts}/{max_attempts}: "
                        f"{failure[:160]} — retry in {delay:.0f}s")
            result_status = ("retry_scheduled" if status == "pending"
                             else status)
            self._record_learning("mission", False, status="errored",
                                  detail=happened)
        elif failure:
            status = self._finish_mission(
                mission, status="failed", error=failure, now=now)
            happened = f"failed: {failure[:200]}"
            result_status = status
            self._record_learning("mission", False, status="errored",
                                  detail=happened)
        elif not step_results and not (
                meta.get("allow_empty") or meta.get("force")
                or meta.get("owner_override") or verified):
            # No work ran: completion is unverified, never "done".
            status = self._finish_mission(
                mission, status="not_verified",
                error="plan was empty — no work executed, "
                      "completion unverified",
                verification="unverified: empty plan", now=now)
            happened = "not verified: plan was empty, nothing ran"
            result_status = status
            self._record_learning("mission", False, status="stale",
                                  detail=happened)
        elif criteria and not verified:
            status = self._finish_mission(
                mission, status="not_verified",
                error="steps ran but verification criteria were "
                      "not verified by any step outcome",
                verification=f"unverified: criteria {criteria!r}"[:300],
                now=now)
            happened = ("not verified: steps ran, criteria "
                        "unverified — not recorded done")
            result_status = status
            self._record_learning("mission", False, status="stale",
                                  detail=happened)
        else:
            status = self._finish_mission(
                mission, status="done", error="",
                verification=("verified" if verified
                              else "executed; no criteria declared"),
                now=now)
            happened = (f"completed {len(step_results)} plan step(s)"
                        if step_results else "completed (empty plan, "
                        "owner-allowed)")
            result_status = status
            self._record_learning(
                "mission", status == "done",
                detail=happened,
                status=None if status == "done" else "errored")
        self._explain(
            what_fired=f"mission:{mission['id']}",
            evidence={"goal": mission["goal"], "name": mission["name"],
                      "priority": mission["priority"],
                      "plan": [s.get("name") for s in mission.get("plan") or []]},
            did=f"ran mission {mission['name']!r} "
                f"({len(step_results)} step(s): "
                f"{', '.join(s['step'] + ':' + s['status'] for s in step_results)})",
            happened=happened)
        return {"kind": "mission", "id": mission["id"],
                "status": result_status, "steps": step_results,
                "error": failure[:500] if failure else
                ("" if result_status == "done" else happened),
                "attempts": attempts}

    def _run_tick(self, name: str, tick: dict[str, Any],
                  now: float) -> dict[str, Any]:
        """Run one organ tick. Declared-failure outcomes count as
        failures; consecutive failures back the tick off
        exponentially (interval x 2^failures, capped x32) instead
        of hammering every interval; success resets the streak."""
        try:
            outcome = tick["fn"]()
            declared = _outcome_failed(outcome)
            if declared:
                raise RuntimeError(declared)
            with self._lock:
                tick["failures"] = 0
                tick["next_due"] = now + tick["interval"]
            self._explain(
                what_fired=f"organ-tick:{name}",
                evidence={"organ": tick["organ"], "priority": tick["priority"],
                          "interval_s": tick["interval"]},
                did=f"ran organ tick {name!r}",
                happened=f"ok: {str(outcome)[:200]}" if outcome is not None else "ok")
            result = {"kind": "tick", "name": name, "status": "ok",
                      "outcome": str(outcome)[:300]
                      if outcome is not None else ""}
            if isinstance(outcome, dict):
                for key in ("tokens", "calls", "model_tokens",
                            "model_calls"):
                    if outcome.get(key) is not None:
                        result[key] = outcome[key]
            self._record_learning("organ_tick", True,
                                  detail=f"tick {name} ok")
            return result
        except Exception as exc:  # noqa: BLE001 - a failing tick never kills run_due
            with self._lock:
                tick["failures"] = int(tick.get("failures") or 0) + 1
                backoff = tick["interval"] * min(
                    2.0 ** tick["failures"], 32.0)
                tick["next_due"] = now + backoff
                failures = tick["failures"]
            self._explain(
                what_fired=f"organ-tick:{name}",
                evidence={"organ": tick["organ"], "priority": tick["priority"]},
                did=f"ran organ tick {name!r}",
                happened=f"failed: {type(exc).__name__}: {exc}")
            self._record_learning(
                "organ_tick", False, status="errored",
                detail=f"tick {name} failed x{failures}: {exc}")
            return {"kind": "tick", "name": name, "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                    "failures": failures, "backoff_s": backoff}

    def _log_deferral(self, *, victim: str, priority: str,
                      reason: str) -> None:
        """A gate deferral IS a preemption (rhythm/budget displaced
        the firing) — log it in the PreemptionLog, not just the
        result list."""
        if self.preemption is None:
            return
        try:
            gate = ("rhythm-gate" if reason.startswith("rhythm")
                    else "budget-gate" if "budget" in reason
                    or "ceiling" in reason else "gate")
            self.preemption.log_preempted(
                victim, gate, reason=reason,
                victim_priority=priority,
                incoming_priority="scheduled")
        except Exception:  # noqa: BLE001 - logging never breaks run_due
            _log.debug("preemption log failed", exc_info=True)

    def _track_spend(self, organ: str, *, started: float,
                     outcome: Any = None) -> None:
        """Feed the budget governor real spend for a firing: wall
        seconds always, tokens/calls when the outcome reports them."""
        if self.budget is None:
            return
        tokens = calls = 0.0
        if isinstance(outcome, dict):
            tokens = float(outcome.get("tokens")
                           or outcome.get("model_tokens") or 0)
            calls = float(outcome.get("calls")
                          or outcome.get("model_calls") or 0)
        try:
            self.budget.track_spend(
                organ or "scheduler", tokens=tokens, calls=calls,
                seconds=max(0.0, time.monotonic() - started))
        except TypeError:
            try:
                self.budget.track_spend(
                    organ or "scheduler", tokens=tokens,
                    seconds=max(0.0, time.monotonic() - started))
            except Exception:  # noqa: BLE001
                _log.debug("budget track_spend failed", exc_info=True)
        except Exception:  # noqa: BLE001
            _log.debug("budget track_spend failed", exc_info=True)

    def _effective_rank(self, priority: str, due_at: float,
                        now: float) -> float:
        """Priority rank with fairness aging: waiting promotes a
        firing one rank per ``aging_s``, floored just below
        owner-direct so aged background work runs but never jumps
        the owner. No starvation, no owner displacement."""
        rank = float(_priority_rank(priority))
        if self.aging_s > 0 and rank > 1:
            waited = max(0.0, now - float(due_at or now))
            rank = max(1.0, rank - waited / self.aging_s)
        return rank

    def run_due(self, now: Any = None, *,
                force: bool = False) -> list[dict[str, Any]]:
        """Run every due mission and tick, in parallel on lanes.

        Independent firings dispatch concurrently (per-mission /
        per-tick FIFO keys, owner-direct on the reserved
        interactive lane, aging so background never starves); a
        hung firing wedges only its own lane. Results come back
        in deterministic order (missions by aged priority then due
        time, then ticks likewise) regardless of completion order.
        One result per firing, including deferred / already-running
        ones — deferral is a result, not silence. ``force`` is the
        owner's override: gates do not defer forced work.
        """
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

        now_ts = _to_ts(now) if now is not None else self._clock()
        with self._lock, self._file_lock():
            self._load()
            snapshot = [dict(m) for m in self._missions]
            ticks_snapshot = [(n, t) for n, t in self._ticks.items()]
        due_missions = [m for m in snapshot
                        if m["status"] in ("pending", "running")
                        and float(m.get("due_at") or 0) <= now_ts]
        due_missions.sort(key=lambda m: (
            self._effective_rank(m.get("priority", "scheduled"),
                                 float(m.get("due_at") or 0), now_ts),
            float(m.get("due_at") or 0)))
        due_ticks = [(n, t) for n, t in ticks_snapshot
                     if float(t.get("next_due") or 0) <= now_ts]
        due_ticks.sort(key=lambda kv: (
            self._effective_rank(kv[1].get("priority", "ambient"),
                                 float(kv[1].get("next_due") or 0),
                                 now_ts),
            float(kv[1].get("next_due") or 0)))

        # Gate + claim phase (serial, cheap): deferrals and claims
        # are decided before dispatch so parallel executors never
        # race the queue file or double-fire.
        plan: list[tuple[str, Any, dict[str, Any] | None]] = []
        pending_claims: list[tuple[int, dict[str, Any]]] = []
        for mission in due_missions:
            key = f"mission:{mission['id']}"
            with self._lock:
                already = key in self._in_flight
            if already:
                plan.append(("mission", mission, {
                    "kind": "mission", "id": mission["id"],
                    "status": "deferred",
                    "reason": "already running on this stack "
                              "(overlap guard)"}))
                continue
            allowed, reason = self._gated(
                priority=mission.get("priority", "scheduled"),
                organ=mission.get("organ") or mission.get("name", ""),
                kind="mission", now=now_ts,
                metadata=mission.get("metadata") or {}, force=force)
            if not allowed:
                self._log_deferral(
                    victim=f"mission:{mission['id']}",
                    priority=mission.get("priority", "scheduled"),
                    reason=reason)
                self._record_learning("mission", False, status="denied",
                                      detail=f"deferred: {reason}")
                plan.append(("mission", mission, {
                    "kind": "mission", "id": mission["id"],
                    "status": "deferred", "reason": reason}))
                continue
            pending_claims.append((len(plan), mission))
            plan.append(("mission", mission, None))
        if pending_claims:
            claimed_by_id = self._claim_missions(
                [m["id"] for _i, m in pending_claims], now_ts)
            for index, mission in pending_claims:
                claimed = claimed_by_id.get(mission["id"])
                if claimed is None:
                    plan[index] = ("mission", mission, {
                        "kind": "mission", "id": mission["id"],
                        "status": "deferred",
                        "reason": "claimed by another stack (live lease)"})
                else:
                    plan[index] = ("mission", claimed, None)
        for name, tick in due_ticks:
            key = f"tick:{name}"
            with self._lock:
                already = key in self._in_flight
            if already:
                plan.append(("tick", (name, tick), {
                    "kind": "tick", "name": name, "status": "deferred",
                    "reason": "already running on this stack "
                              "(overlap guard)"}))
                continue
            allowed, reason = self._gated(
                priority=tick.get("priority", "ambient"),
                organ=tick.get("organ") or name,
                kind="tick", now=now_ts, force=force)
            if not allowed:
                self._log_deferral(victim=f"organ-tick:{name}",
                                   priority=tick.get("priority",
                                                     "ambient"),
                                   reason=reason)
                self._record_learning("organ_tick", False,
                                      status="denied",
                                      detail=f"deferred: {reason}")
                plan.append(("tick", (name, tick), {
                    "kind": "tick", "name": name,
                    "status": "deferred", "reason": reason}))
                continue
            plan.append(("tick", (name, tick), None))

        runnable = [(kind, item) for kind, item, pre in plan
                    if pre is None]
        results: dict[int, dict[str, Any]] = {
            i: pre for i, (_k, _item, pre) in enumerate(plan)
            if pre is not None}
        if not runnable:
            return [results[i] for i in range(len(plan))]

        def _lane_priority(priority: str) -> int:
            rank = _priority_rank(priority)
            if rank <= 1:
                return INTERACTIVE
            if rank >= 4:
                return BACKGROUND
            return STANDARD

        def _execute(kind: str, item: Any) -> dict[str, Any]:
            if kind == "mission":
                key = f"mission:{item['id']}"
                organ = item.get("organ") or item.get("name", "")
            else:
                key = f"tick:{item[0]}"
                organ = item[1].get("organ") or item[0]
            with self._lock:
                self._in_flight.add(key)
            started = time.monotonic()
            try:
                if kind == "mission":
                    result = self._run_mission(item, now_ts)
                else:
                    result = self._run_tick(item[0], item[1], now_ts)
            except Exception as exc:  # noqa: BLE001 - isolation
                record_failure(f"unified.run_due.{kind}", exc)
                result = ({"kind": "mission", "id": item["id"],
                           "status": "failed",
                           "error": f"{type(exc).__name__}: {exc}"[:300]}
                          if kind == "mission" else
                          {"kind": "tick", "name": item[0],
                           "status": "failed",
                           "error": f"{type(exc).__name__}: {exc}"[:300]})
            finally:
                with self._lock:
                    self._in_flight.discard(key)
            if result.get("status") in ("done", "failed", "ok",
                                        "not_verified",
                                        "retry_scheduled"):
                self._track_spend(organ, started=started,
                                  outcome=result)
            return result

        if len(runnable) == 1:
            # Single firing: run inline, no lane spin-up cost.
            kind, item = runnable[0]
            idx = next(i for i, (_k, _it, pre) in enumerate(plan)
                       if pre is None)
            results[idx] = _execute(kind, item)
            return [results[i] for i in range(len(plan))]

        lanes = self._get_lanes()
        futures: dict[int, Any] = {}
        for i, (kind, item, pre) in enumerate(plan):
            if pre is not None:
                continue
            if kind == "mission":
                prio = _lane_priority(item.get("priority", "scheduled"))
                key = f"mission:{item['id']}"
            else:
                prio = _lane_priority(item[1].get("priority", "ambient"))
                key = f"tick:{item[0]}"
            futures[i] = lanes.submit(_execute, kind, item,
                                      priority=prio, key=key)
        for i, future in futures.items():
            results[i] = future.result()
        return [results[i] for i in range(len(plan))]


def run_unified_scheduler_tick_once(
        scheduler: UnifiedScheduler) -> dict[str, Any]:
    """Run one unified-scheduler pass: every due mission and organ
    tick, under the rhythm + budget gates. Returns a summary dict
    (``ok`` / ``fired`` / ``deferred`` / ``failed`` / ``results``).
    Never raises — a broken pass is a failed result, not a dead
    scheduler job."""
    try:
        results = scheduler.run_due()
    except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
        _log.warning("unified scheduler tick failed: %s", exc)
        return {"ok": False, "fired": 0, "deferred": 0, "failed": 0,
                "results": [], "error": f"run_due failed: {exc}"}
    fired = sum(1 for r in results
                if r.get("status") in ("ok", "done"))
    deferred = sum(1 for r in results
                   if r.get("status") in ("deferred",
                                          "retry_scheduled"))
    failed = sum(1 for r in results
                 if r.get("status") in ("failed", "not_verified",
                                        "fencing_lost"))
    return {"ok": True, "fired": fired, "deferred": deferred,
            "failed": failed, "results": results}


def ensure_unified_scheduler_job(
        scheduler: Any, *,
        spec: str = UNIFIED_SCHEDULER_SPEC) -> Any:
    """Register the durable unified-scheduler driver job. Idempotent
    — mirrors ``ensure_group_rhythm_job``: an existing job at the
    requested cadence is returned as-is, a stale one is replaced.
    Best-effort: never raises."""
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler, UNIFIED_SCHEDULER_JOB, spec, "tool",
                             {"tool": UNIFIED_SCHEDULER_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
