"""Autonomy queue client — budget/priority gate over the canonical queue.

Wave 15 (scheduler stack consolidation): this module is NOT a second
scheduler. The canonical scheduler is
:class:`nomorals.agents.scheduler.Scheduler` (the ``schedule_jobs``
table, its tick loop, its atomic firing claim). :class:`AutonomyQueueClient`
is a *client* of it:

* **Firing truth** — the canonical driver job
  (``unified scheduler tick``, every 5m, see
  :func:`ensure_unified_scheduler_job`) fires ``run_due()``; the client
  never runs its own timer loop.
* **Claim truth** — when a canonical scheduler is injected/wired
  (``canonical_scheduler=`` / :meth:`AutonomyQueueClient.attach_canonical_scheduler`
  / ``autonomy.wiring.build_stack`` discovery), every mission and organ
  tick is submitted as a canonical job row (``autonomy mission <id>`` /
  ``autonomy tick <name>``, routine, overlap=skip, disabled so the
  canonical tick never fires the row itself — the canonical engine
  holds its claim while a payload runs, so a self-firing row could
  never be claimed by the client inside ``run_due()``). Before any
  firing executes, the client takes the canonical atomic claim on that
  row; a held claim defers the firing. Two stacks/processes sharing
  the canonical DB therefore cannot double-fire, and a crashed
  holder's claim goes stale and is stolen (at-least-once replay).
  Terminal missions remove their canonical row; retries keep it.
* **What stays local** — exactly what canonical jobs cannot carry:
  the mission payload/plan + handler registry (callables cannot
  survive a restart), organ-tick callables, and the autonomy
  semantics that are this department's job: rhythm/budget governor
  gates (0 = unlimited, owner-direct/force never gated), priority
  ladder + fairness aging, why/preemption explanation, honest
  ``not_verified`` completion. The local JSON queue is the budget
  gate's durable record, no longer an independent firing authority
  when canonical is attached.
* **Standalone** — with no canonical scheduler injected the client
  keeps its local claim lease (file lock + claim token + TTL) so the
  department still stands alone and proves itself in isolation; that
  is a fallback, not a second truth when canonical is wired.

The old name ``UnifiedScheduler`` collided with
``nomorals.scheduler.unified_scheduler.UnifiedScheduler`` and implied
a rival scheduler; it remains as a deprecated-but-working alias.

Ambient + deliberate work, one ``run_due()``:

* **Ambient work** — organ ticks registered with
  :meth:`AutonomyQueueClient.register_organ_tick`. A tick is an organ's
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
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .failures import record_failure
from .preemption import PriorityLadder

_log = get_logger(__name__)

__all__ = ["AutonomyQueueClient", "UnifiedScheduler",
           "atomic_write_json", "normalize_mission",
           "UNIFIED_SCHEDULER_JOB", "UNIFIED_SCHEDULER_TOOL",
           "UNIFIED_SCHEDULER_SPEC", "ensure_unified_scheduler_job",
           "run_unified_scheduler_tick_once",
           "CANONICAL_MISSION_JOB_PREFIX", "CANONICAL_TICK_JOB_PREFIX",
           "canonical_job_name"]

#: Canonical job-row names for autonomy firings. The prefix is the
#: ownership marker: rows under it belong to this client (submitted,
#: claimed and removed by it), never hand-registered by registrars.
CANONICAL_MISSION_JOB_PREFIX = "autonomy mission "
CANONICAL_TICK_JOB_PREFIX = "autonomy tick "


def canonical_job_name(kind: str, ident: str) -> str:
    """Canonical ``schedule_jobs`` name for one autonomy firing."""
    prefix = (CANONICAL_MISSION_JOB_PREFIX if kind == "mission"
              else CANONICAL_TICK_JOB_PREFIX)
    return f"{prefix}{ident}"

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
        # Canonical-queue bookkeeping: the schedule_jobs row this
        # mission was submitted as (claim truth lives there when a
        # canonical scheduler is attached), and the last submission
        # error when it could not be (honest, retried at claim time).
        "canonical_job_id": str(data.get("canonical_job_id") or ""),
        "canonical_error": str(data.get("canonical_error") or ""),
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


class AutonomyQueueClient:
    """Queue client of the canonical scheduler: ambient organ ticks +
    deliberate missions behind the rhythm/budget governor gates.

    ``canonical_scheduler`` is the canonical
    :class:`nomorals.agents.scheduler.Scheduler` (duck-typed at this
    seam: ``ensure_job``/``add``, ``_claim_job``/``claim_job``,
    ``_release_claim``/``release_claim``, ``remove``). When attached,
    firing/claim truth is canonical (see module docstring); when
    ``None`` the local lease is the standalone fallback.
    """

    def __init__(self, queue_path: str | Path, *,
                 why_store: Any = None,
                 rhythm: Any = None,
                 budget: Any = None,
                 preemption: Any = None,
                 clock: Callable[[], float] | None = None,
                 workers: int | None = None,
                 owner_reserve: int | None = None,
                 claim_ttl_s: float = 300.0,
                 aging_s: float = 300.0,
                 canonical_scheduler: Any = None) -> None:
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
        #: The canonical scheduler this client submits to / claims
        #: through, or None for standalone local-lease mode.
        self.canonical_scheduler: Any = None
        #: "mission:<id>"/"tick:<name>" -> canonical job id (cache;
        #: the durable copy for missions is canonical_job_id).
        self._canonical_jobs: dict[str, str] = {}
        #: Last canonical submission/claim error per firing key —
        #: surfaced by canonical_status(), never silently swallowed.
        self._canonical_errors: dict[str, str] = {}
        self._load()
        if canonical_scheduler is not None:
            self.attach_canonical_scheduler(canonical_scheduler)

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
                    thread_name_prefix="nm-autonomy", work_kind="unknown")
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

    # ── canonical queue seam ─────────────────────────────────────
    # The canonical scheduler owns firing + claim truth when
    # attached. This client submits one canonical job row per
    # firing (disabled: the canonical tick must not fire the row
    # itself, because the engine holds the row's claim while its
    # payload runs and the client could then never claim it inside
    # run_due) and takes the canonical atomic claim before
    # executing. Local state remains the budget/rhythm gate record
    # plus the payload (plan/handlers) canonical rows cannot carry.

    def attach_canonical_scheduler(self, scheduler: Any) -> dict[str, Any]:
        """Attach (or replace) the canonical scheduler and reconcile:
        submit canonical rows for every pending/running mission and
        registered tick that lacks one (crash-replay / late wiring —
        a mission scheduled standalone becomes canonical-claimed from
        the next firing). Idempotent: ensure_job upserts by name.
        Returns a summary; submission failures are reported per
        firing, never raised into boot."""
        self.canonical_scheduler = scheduler
        submitted: list[str] = []
        errors: dict[str, str] = {}
        if scheduler is None:
            return {"attached": False, "submitted": submitted,
                    "errors": errors}
        with self._lock, self._file_lock():
            self._load()
            missions = [dict(m) for m in self._missions
                        if m["status"] in ("pending", "running")]
            ticks = [(n, dict(t)) for n, t in self._ticks.items()]
        for mission in missions:
            job_id = self._submit_canonical("mission", mission["id"])
            if job_id:
                submitted.append(f"mission:{mission['id']}")
                self._stamp_canonical_job(mission["id"], job_id)
            else:
                errors[f"mission:{mission['id']}"] = \
                    self._canonical_errors.get(
                        f"mission:{mission['id']}", "submission failed")
        for name, tick in ticks:
            job_id = self._submit_canonical(
                "tick", name, interval_s=tick.get("interval"),
                slot={"next_due": tick.get("next_due")})
            if job_id:
                submitted.append(f"tick:{name}")
            else:
                errors[f"tick:{name}"] = self._canonical_errors.get(
                    f"tick:{name}", "submission failed")
        return {"attached": True, "submitted": submitted,
                "errors": errors}

    def canonical_status(self) -> dict[str, Any]:
        """Honest delegation state: attached or standalone, which
        firings have canonical rows, and the last error per firing
        that does not. ``claim_truth`` names the authority a firing
        will actually be fenced by."""
        return {
            "attached": self.canonical_scheduler is not None,
            "claim_truth": ("canonical" if self.canonical_scheduler
                            is not None else "local-lease"),
            "canonical_jobs": dict(self._canonical_jobs),
            "errors": dict(self._canonical_errors),
        }

    def _canonical_row(self, kind: str, ident: str) -> dict[str, Any] | None:
        """Raw canonical row for one firing (payload included), or
        None. Uses the canonical ``_find`` seam; formatted get_job
        drops the payload slot fields this client reads."""
        if self.canonical_scheduler is None:
            return None
        find = getattr(self.canonical_scheduler, "_find", None)
        if not callable(find):
            return None
        try:
            row = find(canonical_job_name(kind, ident))
        except Exception:  # noqa: BLE001 - treated as absent; ensure heals
            return None
        return row if isinstance(row, dict) else None

    @staticmethod
    def _canonical_slot(row: dict[str, Any] | None) -> dict[str, Any]:
        """Tick slot fields (last_fired_at/next_due) from a row's
        payload args — the canonical record of which tick slot has
        already fired, so a second stack whose local next_due is
        stale cannot refire it after the claim is released."""
        if not row:
            return {}
        try:
            payload = json.loads(row.get("payload") or "{}")
        except (ValueError, TypeError):
            return {}
        args = payload.get("args") if isinstance(payload, dict) else None
        if not isinstance(args, dict):
            return {}
        return {k: args[k] for k in ("last_fired_at", "next_due")
                if args.get(k) is not None}

    def _submit_canonical(self, kind: str, ident: str, *,
                          interval_s: float | None = None,
                          reconcile: bool = True,
                          slot: dict[str, Any] | None = None,
                          ) -> str | None:
        """Ensure the canonical job row for one firing; return its
        job id or None (error recorded). Spec mirrors the firing's
        cadence (mission: the 5m driver cadence; tick: its interval)
        so the row reads truthfully in schedule surfaces, but the
        row is disabled — firing is driven by the canonical driver
        job, claiming is done here.

        ``reconcile=False`` (claim path) is find-or-create only: it
        must never overwrite the tick slot fields another stack
        recorded. Reconciling submissions preserve recorded slot
        fields (a fired slot stays fired across re-registration)."""
        if self.canonical_scheduler is None:
            return None
        key = f"{kind}:{ident}"
        existing = self._canonical_row(kind, ident)
        if existing is not None and not reconcile:
            job_id = str(existing.get("id") or "")
            if job_id:
                self._canonical_jobs[key] = job_id
                return job_id
        if interval_s and float(interval_s) > 0:
            # The row is disabled (spec is descriptive, slot truth
            # is in the payload), so clamp to the canonical engine's
            # minimum interval instead of letting a sub-minimum tick
            # fail submission and lose claim fencing.
            floor = float(getattr(self.canonical_scheduler,
                                  "min_interval_s", 0) or 0)
            spec = f"every {max(float(interval_s), floor):g}s"
        else:
            spec = UNIFIED_SCHEDULER_SPEC
        args: dict[str, Any] = {
            f"{kind}_id" if kind == "mission" else "tick": ident,
            "autonomy_client": True}
        recorded = self._canonical_slot(existing)
        if slot:
            merged = dict(recorded)
            for field, value in slot.items():
                if field == "next_due" and recorded.get("last_fired_at"):
                    merged[field] = max(float(recorded.get(field) or 0),
                                        float(value))
                else:
                    merged[field] = value
            args.update(merged)
        elif recorded:
            args.update(recorded)
        payload = {"tool": UNIFIED_SCHEDULER_TOOL, "args": args}
        try:
            out = ensure_job(
                self.canonical_scheduler,
                canonical_job_name(kind, ident), spec, "tool", payload,
                routine=True, overlap_policy="skip", enabled=False)
            job_id = str((out or {}).get("id") or "")
            if not job_id:
                raise RuntimeError(f"canonical ensure_job returned {out!r}")
        except Exception as exc:  # noqa: BLE001 - recorded, retried at claim
            self._canonical_errors[key] = f"{type(exc).__name__}: {exc}"[:300]
            record_failure("unified.canonical_submit", exc)
            _log.warning("autonomy canonical submission failed for %s: %s",
                         key, exc)
            return None
        self._canonical_jobs[key] = job_id
        self._canonical_errors.pop(key, None)
        return job_id

    def _stamp_canonical_job(self, mission_id: str, job_id: str) -> None:
        """Persist the canonical row id on the mission record (the
        durable half of the cache; a fresh stack re-derives the row
        by name at claim time regardless)."""
        with self._lock, self._file_lock():
            self._load()
            for mission in self._missions:
                if mission["id"] == mission_id and (
                        mission.get("canonical_job_id") != job_id
                        or mission.get("canonical_error")):
                    mission["canonical_job_id"] = job_id
                    mission["canonical_error"] = ""
                    self._persist()
                    return

    def _claim_canonical(self, kind: str, ident: str, *,
                         interval_s: float | None = None,
                         now: float,
                         ) -> tuple[str | None, str | None, str, float]:
        """Take the canonical atomic claim for one firing.

        Returns ``(token, job_id, error, canonical_next_due)``:
        standalone mode is ``(None, None, "", 0.0)`` (proceed on the
        local lease); attached mode yields a token, or ``error``
        when another holder owns the claim / the row could not be
        submitted / this tick slot already fired on another stack —
        the caller defers, never executes unfenced and never drops
        the firing. Submission is retried here so a row lost to a
        crash between schedule and submit (or removed externally)
        self-heals."""
        if self.canonical_scheduler is None:
            return None, None, "", 0.0
        key = f"{kind}:{ident}"
        job_id = self._submit_canonical(kind, ident,
                                        interval_s=interval_s,
                                        reconcile=False)
        if not job_id:
            return None, None, (
                "canonical scheduler claim unavailable: "
                + self._canonical_errors.get(key, "submission failed")), 0.0
        claim = (getattr(self.canonical_scheduler, "claim_job", None)
                 or getattr(self.canonical_scheduler, "_claim_job", None))
        if not callable(claim):
            return None, job_id, ("canonical scheduler exposes no "
                                  "claim seam (claim_job/_claim_job)"), 0.0
        try:
            try:
                token = claim(job_id, now=now)
            except TypeError:
                token = claim(job_id)
        except Exception as exc:  # noqa: BLE001 - fail closed, defer
            record_failure("unified.canonical_claim", exc)
            return None, job_id, f"canonical claim error: {exc}"[:300], 0.0
        if not token:
            return None, job_id, ("claimed by another stack "
                                  "(canonical scheduler claim)"), 0.0
        if kind == "tick":
            # Slot truth: another stack may have fired this slot and
            # released the claim before this stack's stale local
            # next_due noticed. The recorded canonical next_due is
            # the authority; defer and let the caller resync local.
            slot = self._canonical_slot(
                self._canonical_row(kind, ident))
            canonical_next = float(slot.get("next_due") or 0.0)
            if slot.get("last_fired_at") and canonical_next > now:
                self._release_canonical(job_id, str(token))
                return None, job_id, (
                    "tick slot already fired by another stack "
                    "(canonical next_due)"), canonical_next
        return str(token), job_id, "", 0.0

    def _record_canonical_tick_firing(self, name: str,
                                      tick: dict[str, Any],
                                      *, now: float) -> None:
        """Record a fired tick slot on its canonical row BEFORE the
        claim is released, so no other stack can refire the slot in
        the release window. ``next_due`` is the tick's post-firing
        local next_due (interval or failure backoff)."""
        if self.canonical_scheduler is None:
            return
        self._submit_canonical(
            "tick", name, interval_s=tick.get("interval"),
            slot={"last_fired_at": now,
                  "next_due": float(tick.get("next_due") or now)})

    def _release_canonical(self, job_id: str | None,
                           token: str | None) -> None:
        """Release our canonical claim (fenced by token on the
        canonical side; a stolen/expired claim is not ours to free)."""
        if not job_id or not token or self.canonical_scheduler is None:
            return
        release = (getattr(self.canonical_scheduler, "release_claim", None)
                   or getattr(self.canonical_scheduler,
                              "_release_claim", None))
        if callable(release):
            try:
                release(job_id, token)
            except Exception:  # noqa: BLE001 - stale claims expire
                _log.debug("canonical claim release failed",
                           exc_info=True)

    def _remove_canonical(self, kind: str, ident: str) -> None:
        """Retire a firing's canonical row (terminal mission /
        unregistered tick / cancelled mission). Best-effort: a row
        that survives is disabled, routine, and name-marked as
        autonomy-owned; it can never fire work on its own."""
        key = f"{kind}:{ident}"
        job_id = self._canonical_jobs.pop(key, None)
        if self.canonical_scheduler is None:
            return
        ref = job_id or canonical_job_name(kind, ident)
        remove = getattr(self.canonical_scheduler, "remove", None)
        if callable(remove):
            try:
                remove(ref)
            except Exception:  # noqa: BLE001
                _log.debug("canonical job removal failed for %s",
                           key, exc_info=True)

    @contextlib.contextmanager
    def _lease_renewal(self, *, kind: str, ident: str,
                       local_token: str = "",
                       canonical_job_id: str | None = None,
                       canonical_token: str | None = None):
        """Keep claim leases alive while a firing executes.

        A firing longer than the claim TTL would otherwise look
        crashed: another stack could steal the canonical claim (and
        reclaim the local lease) and double-fire live work. Renew
        both leases at a third of the shortest finite TTL; a TTL of
        0 means never-stale/unlimited and needs no renewal."""
        ttls = []
        if self.claim_ttl_s > 0:
            ttls.append(self.claim_ttl_s)
        stale = float(getattr(self.canonical_scheduler,
                              "claim_stale_after_s", 0) or 0)
        if canonical_token and stale > 0:
            ttls.append(stale)
        if not ttls or (not local_token and not canonical_token):
            yield
            return
        interval = max(0.02, min(ttls) / 3.0)
        stop = threading.Event()

        def _renew() -> None:
            while not stop.wait(interval):
                if canonical_token and canonical_job_id:
                    renew = (getattr(self.canonical_scheduler,
                                     "renew_claim", None)
                             or getattr(self.canonical_scheduler,
                                        "_renew_claim", None))
                    if callable(renew):
                        try:
                            renew(canonical_job_id, canonical_token)
                        except Exception:  # noqa: BLE001
                            _log.debug("canonical claim renewal failed",
                                       exc_info=True)
                if local_token and kind == "mission":
                    try:
                        with self._lock, self._file_lock():
                            self._load()
                            for mission in self._missions:
                                if (mission["id"] == ident
                                        and mission.get("claim_token")
                                        == local_token):
                                    mission["claimed_at"] = self._clock()
                                    self._persist()
                                    break
                    except Exception:  # noqa: BLE001
                        _log.debug("local lease renewal failed",
                                   exc_info=True)

        thread = threading.Thread(
            target=_renew, name=f"nm-autonomy-lease-{kind}-{ident}",
            daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=interval + 1.0)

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
        # Submit the canonical claim row (no-op standalone; a
        # sub-minimum interval the canonical engine refuses is
        # recorded in canonical_status and retried at claim time,
        # the tick itself still registers — capability preserved).
        with self._lock:
            next_due = self._ticks[str(name)]["next_due"]
        self._submit_canonical("tick", str(name),
                               interval_s=float(interval),
                               slot={"next_due": next_due})
        return str(name)

    def register_handler(self, name: str, fn: Callable[..., Any]) -> str:
        """Register a handler for mission plan steps named ``name``."""
        if not callable(fn):
            raise ValueError(f"handler {name!r} needs a callable")
        self._handlers[str(name)] = fn
        return str(name)

    def unregister_tick(self, name: str) -> bool:
        existed = self._ticks.pop(str(name), None) is not None
        if existed:
            self._remove_canonical("tick", str(name))
        return existed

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
        # Durable locally first (kill-9 loses nothing), then submit
        # the canonical claim row. A submission failure is stamped
        # on the record and retried at claim time — the mission is
        # never silently canonical-less, and never lost.
        job_id = self._submit_canonical("mission", record["id"])
        if job_id:
            self._stamp_canonical_job(record["id"], job_id)
        elif self.canonical_scheduler is not None:
            error = self._canonical_errors.get(
                f"mission:{record['id']}", "submission failed")
            with self._lock, self._file_lock():
                self._load()
                for mission in self._missions:
                    if mission["id"] == record["id"]:
                        mission["canonical_error"] = error
                        self._persist()
                        break
        _log.info("autonomy queue client: mission %s scheduled (%s)",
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
                    self._remove_canonical("mission", mission_id)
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
                _delay = meta.get("retry_delay_s")
                base_delay = max(0.0, float(
                    60.0 if _delay is None else _delay))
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
        if self.aging_s > 0 and rank > 1.5:
            waited = max(0.0, now - float(due_at or now))
            # Floor at 1.5: below owner-direct (1), above scheduled
            # (2). Flooring at 1.0 tied aged background with the
            # owner and the due-time tiebreak put it first.
            rank = max(1.5, rank - waited / self.aging_s)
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
        owner's override: gates do not defer forced work (claim
        fencing still applies — force never double-fires work another
        stack is already executing). When a canonical scheduler is
        attached, each firing first takes the canonical atomic claim
        on its submitted job row; that claim, not the local lease, is
        the cross-stack exactly-once authority.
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
            # Canonical claim first (claim truth when attached): a
            # held canonical claim defers before local state moves.
            c_token, c_job, c_error, _c_next = self._claim_canonical(
                "mission", mission["id"], now=now_ts)
            if c_error:
                plan.append(("mission", mission, {
                    "kind": "mission", "id": mission["id"],
                    "status": "deferred", "reason": c_error}))
                continue
            claimed = self._claim_mission(mission["id"], now_ts)
            if claimed is None:
                self._release_canonical(c_job, c_token)
                plan.append(("mission", mission, {
                    "kind": "mission", "id": mission["id"],
                    "status": "deferred",
                    "reason": "claimed by another stack (live lease)"}))
                continue
            claimed["_canonical_job_id"] = c_job
            claimed["_canonical_claim_token"] = c_token
            plan.append(("mission", claimed, None))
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
            c_token, c_job, c_error, c_next = self._claim_canonical(
                "tick", name, interval_s=tick.get("interval"),
                now=now_ts)
            if c_error:
                if c_next > now_ts:
                    # Resync the stale local slot from canonical
                    # truth instead of deferring every pass.
                    with self._lock:
                        tick["next_due"] = c_next
                plan.append(("tick", (name, tick), {
                    "kind": "tick", "name": name,
                    "status": "deferred", "reason": c_error}))
                continue
            plan.append(("tick", (name, tick, c_job, c_token), None))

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
                c_job = item.get("_canonical_job_id")
                c_token = item.get("_canonical_claim_token")
                local_token = str(item.get("claim_token") or "")
            else:
                key = f"tick:{item[0]}"
                organ = item[1].get("organ") or item[0]
                c_job = item[2] if len(item) > 2 else None
                c_token = item[3] if len(item) > 3 else None
                local_token = ""
            with self._lock:
                self._in_flight.add(key)
            started = time.monotonic()
            result: dict[str, Any] = {}
            try:
                with self._lease_renewal(
                        kind=kind,
                        ident=item["id"] if kind == "mission" else item[0],
                        local_token=local_token,
                        canonical_job_id=c_job,
                        canonical_token=c_token):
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
                # Canonical claim lifecycle: record a fired tick
                # slot while still holding the claim, always release
                # our claim; a terminal mission retires its canonical
                # row, a retry/deferred mission keeps it.
                if kind == "tick" and c_token and result.get(
                        "status") in ("ok", "failed"):
                    self._record_canonical_tick_firing(
                        item[0], item[1], now=now_ts)
                self._release_canonical(c_job, c_token)
                if kind == "mission" and result.get("status") in (
                        "done", "failed", "cancelled", "not_verified"):
                    self._remove_canonical("mission", item["id"])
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


class UnifiedScheduler(AutonomyQueueClient):
    """Deprecated alias for :class:`AutonomyQueueClient`.

    The name collided with
    ``nomorals.scheduler.unified_scheduler.UnifiedScheduler`` and
    implied a second scheduler beside the canonical
    ``nomorals.agents.scheduler.Scheduler``. Kept working for
    existing callers; new code uses ``AutonomyQueueClient``.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        warnings.warn(
            "nomorals.autonomy.unified.UnifiedScheduler is deprecated: "
            "use AutonomyQueueClient (a queue client of the canonical "
            "nomorals.agents.scheduler.Scheduler)",
            DeprecationWarning, stacklevel=2)
        super().__init__(*args, **kwargs)


def run_unified_scheduler_tick_once(
        scheduler: AutonomyQueueClient) -> dict[str, Any]:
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
