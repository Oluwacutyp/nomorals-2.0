"""One scheduler facade over the scheduler implementations.

THE job store is the canonical agent scheduler
(:mod:`nomorals.agents.scheduler` — ``schedule_jobs`` /
``schedule_runs``, claim fencing, persisted attempts, registrars).
Every production caller schedules there; this facade is the single
access point over it (``backend="agent"``).

Scheduling engines the facade still fronts for compatibility:

* :mod:`nomorals.agents.scheduler` (``Scheduler`` — the canonical
  executor: tick loop, atomic firing claim, minimal grants,
  dependencies, blackouts, missed-fire / overlap / retry policies),
* :mod:`nomorals.scheduler.unified_scheduler` (``SchedulerView`` —
  cron / interval / mission / organ-tick read/timing projection over
  canonical job state; wave-15 fold: when an agent scheduler is
  injected the view derives from it and ``add_job`` emits canonical
  jobs that actually fire. Standalone, it is only the timing-math
  library),
* :mod:`nomorals.scheduler.scheduler` (user-facing ``Scheduler`` —
  RETIRED: wave 16 removed every production/test import and injected
  seam; kept only as migration source until per-owner-machine live
  rows are proven gone — see :mod:`nomorals.scheduler.migration`),
* :mod:`nomorals.missions.runner` (``MissionRunner`` — mission
  execution with retries / heartbeats),
* :mod:`nomorals.autonomy.idle` (``IdleMonitor`` — idle stages /
  inhibitors).

Not to be confused with :mod:`nomorals.autonomy.unified`
(``UnifiedScheduler`` there) — that is the autonomy loop's own
scheduler (missions / organs / why-log), a different class with the
same name, not a job store.

This facade gives callers ONE API:

* ``add_job`` / ``remove_job`` / ``list_jobs`` / ``due_jobs`` /
  ``mark_fired`` / ``cron_view`` / ``mission_view`` — the one public
  seam. With an agent scheduler injected these go through the
  SchedulerView projection over canonical state: firing, claim
  fencing and missed-fire truth are canonical's (``due_jobs``
  peek derives, ``due_jobs(mode="claim")`` delegates to canonical
  ``tick()``, ``mark_fired`` to ``run_now``). Without one, they use
  the standalone timing-math view and nothing fires.
* ``parse_spec`` — delegates to the agent scheduler's full parser
  when the composition root injects it (``spec_parser=``; layering
  forbids importing it here).  Uninjected, it falls back to the
  local minimal :func:`parse_schedule_spec`, whose results are a
  *subset* shape — the parity suite pins exactly where the two
  agree and where the full parser is required.
* ``add_agent_job`` / ``list_agent_jobs`` / ``remove_agent_job`` /
  ``set_agent_enabled`` — delegate to the injected agent
  ``Scheduler`` (``agent_scheduler=``); the missed-fire / overlap
  policy surface lives there and is delegated, never re-implemented.
* ``validate_cron`` / ``next_cron`` — delegate to the shared
  recurrence engine, so schedule-time refusal (garbage / impossible
  / unknown zone, by name) is reachable through the same one API.
* ``mission_runner`` / ``idle_state`` — lazy accessors for the other
  two systems, never re-implemented here.

Facade rule: PRESERVE APIs — the facade delegates, it does not
re-implement scheduling semantics. A call through the facade returns
the same result as the direct call on the underlying scheduler
(proven by ``tests/test_scheduler_facade_parity.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

__all__ = ["SchedulerFacade", "parse_schedule_spec"]


def parse_schedule_spec(spec: str) -> Any:
    """Minimal schedule-spec parser, local to this facade.

    Layering: this facade (L4) must not import L5 scheduler
    implementations. Common specs are parsed here; callers needing the
    full agent-scheduler parser inject it via ``SchedulerFacade``.
    Returns ``(kind, details)`` with a truthy kind.
    """
    import re

    s = (spec or "").strip().lower()
    if s in ("@daily", "@hourly", "@weekly", "@monthly", "@yearly",
             "@annually", "@midnight"):
        return ("cron", {"spec": s})
    m = re.fullmatch(r"every\s+(\d+(?:\.\d+)?)\s*(h|hour|hours|m|min|mins|minutes|s|sec|seconds|d|day|days)", s)
    if m:
        n, unit = float(m.group(1)), m.group(2)
        if n <= 0:
            return ("unknown", {"spec": spec,
                                "error": "interval must be > 0"})
        secs = n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1 if unit.startswith("s") else 86400)
        return ("interval", {"seconds": secs, "spec": spec})
    if s.startswith("cron") or len(s.split()) in (5, 6):
        # Validate through the shared recurrence engine: garbage /
        # impossible cron is refused by name here too, not stored
        # as a dead schedule. (6-field = seconds-prefixed form the
        # canonical parser accepts; validate the 5-field tail.)
        expr = s[4:].strip() if s.startswith("cron") else s
        fields = expr.split()
        try:
            from .recurrence import validate_cron
            validate_cron(" ".join(fields[-5:]) if len(fields) == 6
                          else expr)
        except Exception as exc:  # noqa: BLE001 - named refusal
            return ("unknown", {"spec": spec, "error": str(exc)})
        return ("cron", {"spec": spec})
    if s in ("daily", "weekly", "monthly", "hourly"):
        return ("recurrence", {"spec": spec})
    return ("unknown", {"spec": spec})


class SchedulerFacade:
    """One API over the canonical agent scheduler + views + missions + idle.

    Canonical scheduler (H-9; wave-15 fold): the agent ``Scheduler``
    (``nomorals/agents/scheduler.py``) is the canonical *executor* —
    it owns the tick loop, the atomic firing claim and the minimal
    grants, and ``schedule_jobs`` is the ONE job store. This facade
    is the one public seam over it:

    * Whenever an agent scheduler is injected, the SchedulerView
      behind ``add_job``/``list_jobs``/``due_jobs``/``mark_fired``/
      ``*_view`` is a projection over canonical state (attached in
      :attr:`view`), regardless of the legacy ``backend`` label —
      ``"unified"`` and ``"agent"`` are the same canonical truth,
      differing only in that ``add_agent_job`` & friends speak the
      canonical spec/policy vocabulary directly. Firing, claim
      fencing and missed-fire decisions delegate to canonical
      ``tick()``/``run_now()``; the view keeps no second regime.
    * With no agent scheduler injected, ``backend="unified"`` is
      the standalone timing-math view (nothing fires), and
      ``backend="agent"`` refuses by name instead of split-brain.
    * ``backend="user"`` is the RETIRED user-facing DB scheduler,
      injected as ``user_scheduler``, legacy reads only.
    """

    SCHEDULER_BACKENDS = ("unified", "agent", "user")

    def __init__(self, *,
                 unified: Any | None = None,
                 store_path: str | Path | None = None,
                 workspace_dir: str | Path | None = None,
                 mission_runner: Any | None = None,
                 idle_fn: Any | None = None,
                 agent_scheduler: Any | None = None,
                 user_scheduler: Any | None = None,
                 spec_parser: Any | None = None,
                 backend: str = "unified") -> None:
        self._unified = unified
        self._store_path = store_path
        self._workspace_dir = workspace_dir
        self._mission_runner: Any | None = mission_runner
        self._idle_fn = idle_fn
        self._agent_scheduler: Any | None = agent_scheduler
        self._user_scheduler: Any | None = user_scheduler
        self._spec_parser = spec_parser
        self.backend = backend if backend in self.SCHEDULER_BACKENDS else "unified"

    def set_backend(self, backend: str) -> str:
        """Switch the timing backend; returns the effective backend."""
        if backend not in self.SCHEDULER_BACKENDS:
            raise ValueError(f"unknown scheduler backend {backend!r} — "
                             f"want one of {sorted(self.SCHEDULER_BACKENDS)}")
        self.backend = backend
        return self.backend

    def tick_agent(self) -> Any:
        """Drive the canonical agent scheduler's tick (H-9)."""
        return self.agent_scheduler.tick()

    @property
    def view(self) -> Any:
        """The SchedulerView behind the one public seam.

        When an agent scheduler is injected the view is attached to
        it as a read/timing projection (canonical = firing truth),
        even if the caller supplied their own view instance. Only a
        facade with no canonical scheduler gets the standalone
        timing-math view.
        """
        if self._unified is None:
            from .unified_scheduler import SchedulerView
            self._unified = SchedulerView(
                store_path=str(self._store_path)
                if self._store_path else None,
                canonical=self._agent_scheduler)
        elif self._agent_scheduler is not None:
            attach = getattr(self._unified, "attach_canonical", None)
            if callable(attach) and \
                    getattr(self._unified, "canonical", None) is None:
                attach(self._agent_scheduler)
        return self._unified

    @property
    def unified(self) -> Any:
        """Back-compat alias of :attr:`view`."""
        return self.view

    # ── SchedulerView seam (the one scheduling API) ────────────────────────
    def _require_backend(self, backend: str) -> Any:
        """The injected scheduler for ``backend``, or a named
        refusal. Silently falling back to the unified view store
        when the canonical backend was selected but never injected
        is split-brain: jobs land in a store nothing ticks."""
        if backend == "agent":
            if self._agent_scheduler is None:
                raise RuntimeError(
                    "SchedulerFacade backend='agent' selected but no "
                    "agent_scheduler injected — refusing to fall "
                    "back to the unified view store (jobs there "
                    "never fire)")
            return self._agent_scheduler
        if backend == "user":
            if self._user_scheduler is None:
                raise RuntimeError(
                    "SchedulerFacade backend='user' selected but no "
                    "user_scheduler injected — refusing silent "
                    "fallback to the unified view store")
            return self._user_scheduler
        return self.unified

    def add_job(self, job: Any, **kwargs: Any) -> Any:
        """Install a view job through the one seam.

        With a canonical scheduler injected this emits a real
        canonical job (it fires; missed policy mapped to canonical
        vocabulary). Without one it installs on the standalone
        timing-math view. ``backend="agent"`` selected but never
        injected refuses by name; ``backend="user"`` (retired)
        refuses — use ``add_agent_job`` there.
        """
        if self.backend == "agent":
            self._require_backend("agent")
        elif self.backend == "user":
            self._require_backend("user")
            raise RuntimeError(
                "add_job does not install on the retired user "
                "scheduler; use add_agent_job for the canonical "
                "store so the job actually fires")
        return self.view.add_job(job, **kwargs)

    def remove_job(self, job_id: str) -> bool:
        return self.view.remove_job(job_id)

    def get_job(self, job_id: str) -> Any:
        return self.view.get_job(job_id)

    def list_jobs(self) -> list[Any]:
        return self.view.list_jobs()

    def due_jobs(self, **kwargs: Any) -> list[dict[str, Any]]:
        """Due verdicts, oldest first.

        Peek (default) derives from canonical row state when a
        canonical scheduler is injected — each verdict carries
        ``id``/``job``/``action``/``missed_fire_policy`` and mints
        no claim. ``mode="claim"`` delegates firing to canonical
        ``tick()``. Standalone, the timing-math view answers.
        """
        if self.backend == "agent":
            self._require_backend("agent")
            return self.view.due_jobs(**kwargs)
        if self.backend == "user":
            user = self._require_backend("user")
            getter = getattr(user, "list_jobs", None)
            if not callable(getter):
                raise RuntimeError(
                    "user_scheduler has no list_jobs — cannot answer "
                    "due_jobs honestly")
            import time as _time
            at = kwargs.get("now")
            at = at if at is not None else _time.time()
            rows = getter()
            due = [r for r in (rows or [])
                   if (r.get("next_run") or 0) <= at]
            due.sort(key=lambda r: float(r.get("next_run") or 0))
            return due
        return self.view.due_jobs(**kwargs)

    def mark_fired(self, job_id: str, **kwargs: Any) -> Any:
        """Fire/record through the seam: canonical ``run_now`` when
        injected, standalone timing-math record otherwise."""
        if self.backend == "agent":
            self._require_backend("agent")
        return self.view.mark_fired(job_id, **kwargs)

    def next_run(self, job_id: str, **kwargs: Any) -> Any:
        """Next firing for ``job_id`` (canonical row when injected)."""
        if self.backend == "agent":
            self._require_backend("agent")
        return self.view.next_run(job_id, **kwargs)

    def cron_view(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.view.cron_view(**kwargs)

    def interval_view(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.view.interval_view(**kwargs)

    def mission_view(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.view.mission_view(**kwargs)

    def organ_tick_view(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self.view.organ_tick_view(**kwargs)

    # ── agent scheduler: spec parsing passthrough ──────────────────────────
    def parse_spec(self, spec: str) -> Any:
        """Parse a schedule spec.

        With the composition root's injected full parser (the agent
        scheduler's ``parse_schedule_spec``) the result is exactly the
        direct call's.  Uninjected, the local minimal parser answers —
        same ``(kind, details)`` shape for the specs it knows, a
        subset of the full grammar.
        """
        if self._spec_parser is not None:
            return self._spec_parser(spec)
        return parse_schedule_spec(spec)

    # ── agent scheduler: policy-bearing surface (delegated) ────────────────
    @property
    def agent_scheduler(self) -> Any:
        if self._agent_scheduler is None:
            raise RuntimeError(
                "SchedulerFacade.agent_scheduler requires an injected "
                "scheduler: pass agent_scheduler=... to __init__ "
                "(layering: facade must not import L5 implementations)")
        return self._agent_scheduler

    def add_agent_job(self, name: str, spec: str, payload_kind: str,
                      payload: dict[str, Any], **kwargs: Any) -> Any:
        """Delegate to the agent Scheduler's ``add`` — same arguments,
        same result, same missed-fire / overlap policy validation."""
        return self.agent_scheduler.add(
            name, spec, payload_kind, payload, **kwargs)

    def list_agent_jobs(self, **kwargs: Any) -> Any:
        return self.agent_scheduler.list_jobs(**kwargs)

    def remove_agent_job(self, ref: str) -> Any:
        return self.agent_scheduler.remove(ref)

    def set_agent_enabled(self, ref: str, enabled: bool,
                          **kwargs: Any) -> Any:
        return self.agent_scheduler.set_enabled(ref, enabled, **kwargs)

    def agent_health(self) -> Any:
        return self.agent_scheduler.health()

    def agent_runs(self, ref: str, **kwargs: Any) -> Any:
        return self.agent_scheduler.recent_runs(ref, **kwargs)

    def run_agent_job(self, ref: str, *, consume: bool = False) -> Any:
        return self.agent_scheduler.run_now(ref, consume=consume)

    def set_agent_routine(self, ref: str, value: Any) -> Any:
        return self.agent_scheduler.set_routine(ref, value)

    # Surfaces round delegates — same results as direct calls.
    def list_agent_page(self, **kwargs: Any) -> Any:
        return self.agent_scheduler.list_page(**kwargs)

    def explain_agent_job(self, ref: str) -> Any:
        return self.agent_scheduler.explain(ref)

    def preview_agent_job(self, ref: str, n: int = 5) -> Any:
        return self.agent_scheduler.preview(ref, n)

    def update_agent_job(self, ref: str, **fields: Any) -> Any:
        return self.agent_scheduler.update_job(ref, **fields)

    def pause_agent_job(self, ref: str) -> Any:
        return self.agent_scheduler.pause(ref)

    def resume_agent_job(self, ref: str, **kwargs: Any) -> Any:
        return self.agent_scheduler.resume(ref, **kwargs)

    def revive_agent_job(self, ref: str, **kwargs: Any) -> Any:
        return self.agent_scheduler.revive(ref, **kwargs)

    def health(self) -> Any:
        """Health of the selected backend (agent canonical).

        A selected-but-uninjected backend reports unhealthy by
        name instead of borrowing the view store's clean bill.
        """
        if self.backend in ("agent", "user"):
            try:
                backend = self._require_backend(self.backend)
            except RuntimeError as exc:
                return {"ok": False, "backend": self.backend,
                        "reasons": [str(exc)]}
            if self.backend == "agent":
                return self.agent_health()
            return backend.health()
        return self.view.health()

    # ── recurrence engine passthrough (schedule-time refusal) ──────────────
    def validate_cron(self, expr: str, timezone: str = "") -> Any:
        """Parse + prove a cron expression schedulable (by-name refusal)."""
        from .recurrence import validate_cron

        return validate_cron(expr, timezone)

    def next_cron(self, expr: str, after: Any, timezone: str = "") -> float:
        """Next firing strictly after ``after`` (unix timestamp)."""
        from .recurrence import next_cron

        return next_cron(expr, after, timezone)

    # ── missions runner: accessor, not a re-implementation ────────────────
    @property
    def mission_runner(self) -> Any:
        if self._mission_runner is None:
            raise RuntimeError(
                "SchedulerFacade.mission_runner requires an injected "
                "runner: pass mission_runner=... to __init__ (layering: "
                "facade must not import L5 implementations)")
        return self._mission_runner

    # ── autonomy idle: state passthrough ───────────────────────────────────
    def idle_state(self, workspace_dir: str | Path | None = None) -> dict[str, Any]:
        fn = getattr(self, "_idle_fn", None)
        if fn is None:
            return {"stage": "unknown", "idle": False,
                    "reason": "no idle_fn injected (layering: facade must not import L5)"}
        return fn(workspace_dir or self._workspace_dir)
