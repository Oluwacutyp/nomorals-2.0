"""The trigger engine: evaluates sources, fires actions, records history.

Design notes:

* **Schedule sources are not polled.**  They are wired into the
  canonical agent scheduler (:mod:`nomorals.agents.scheduler`,
  ``schedule_jobs`` — the ONE job store) as real cron/one-time
  ``tool`` jobs whose tool is ``__trigger_fire__``.  Reuse, not a
  parallel scheduler.  A context-less engine (tests, standalone
  scripts) builds its own minimal context (this DB, a registry
  carrying ``__trigger_fire__``, itself stashed as the live engine)
  and owns that canonical scheduler's loop — no production path
  constructs the retired legacy user scheduler any more; it
  remains only as the migration source for its old tables and for
  its dedicated legacy tests.
* **File/price/url sources are polled** by the engine's own thread (or by
  calling :meth:`tick` directly — tests and simple deployments do this).
  A trigger may set ``poll_s`` to override the engine's poll interval.
* **Message sources are event-driven**: :meth:`on_message` is called by
  the partner runtime's dispatch path (one hook call, no fork) and by
  anything else that wants to feed messages in.
* **Webhook sources are event-driven** via :meth:`fire_webhook`, served
  by ``triggers.webhook.register_trigger_routes`` on the API server.
  Schemes: plain shared secret, GitHub-style HMAC-SHA256, or
  Stripe-style ``t=…,v1=…`` with timestamp tolerance + idempotency-key
  replay dedup.
* **Matched events emit canonical wake-up jobs** (wave-15 fold):
  trigger matching stays specialist here (sources, gates, cooldown,
  modes, per-trigger parallel lanes), but firing truth is the
  canonical scheduler. A matched non-schedule event is emitted as a
  one-shot canonical ``tool`` job (``__trigger_fire__``, name
  ``trigger-wakeup:<dedupe-key>``, ``missed_fire_policy=fire_now``)
  and driven through canonical ``run_now(consume=True)`` so the
  synchronous result contract is preserved; if the process dies
  between emission and drive, the runtime tick fires the due job
  instead. Exactly-once is layered: canonical ensure-by-name dedupe
  + atomic firing claim, and this engine's ``trigger_wakeups``
  ledger (dedupe key primary key, atomic emitted->claimed
  transition — a duplicate delivery records ``duplicate_wakeup``
  and never re-runs the action). Deterministic dedupe keys derive
  from ``event_id``/``dedupe_key``/``idempotency_key`` evidence when
  present; otherwise each matched event is its own wake-up. Owner
  override: ``emit_canonical=False`` (constructor, per-trigger
  ``emit_canonical`` condition/param, ``NM_TRIGGERS_EMIT_CANONICAL=0``,
  or ``owner_override`` evidence) fires directly, as before. No
  content/moral filtering is added anywhere in this path.
* **Bus sources are event-driven** via :meth:`attach_bus`: any event on
  the shared event bus (scheduler job finished, mission terminal,
  another trigger fired, …) is matched against ``bus``-source triggers.
  This is the cross-system wiring — systems wake each other through the
  bus instead of hoping.
* **Conditions** (HA-style gates: ``time_window`` / ``rate`` / ``evidence``)
  are evaluated after a source match and before the action; a failing
  gate records ``skipped`` with the reason — never a silent drop.
* **Modes**: ``parallel`` (default), ``single`` (skip while a run is in
  flight), ``queued`` (serialize runs).
* Resilience: one trigger's failing action is logged with the trigger
  id and recorded — it never kills the engine or other triggers.
  Disabled triggers never fire; the check happens at fire time, so a
  disable wins even against an already-queued scheduler job.
* No silent drops: every evaluation outcome (fired / no_match /
  skipped / error) is recorded in ``trigger_history``.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import os
import hmac
import threading
import time
import uuid
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.events import Event, global_bus
from ..storage.db import Database
from . import actions as _actions
from . import config as _cfg
from .failures import record_failure as _record_failure
from .models import (
    ACTION_MESSAGE,
    CONDITION_EVIDENCE,
    CONDITION_RATE,
    CONDITION_TIME_WINDOW,
    MODE_QUEUED,
    MODE_SINGLE,
    OUTCOME_ERROR,
    OUTCOME_FIRED,
    OUTCOME_NO_MATCH,
    OUTCOME_SKIPPED,
    SKIP_ALREADY_RUNNING,
    SKIP_CONDITION,
    SKIP_COOLDOWN,
    SKIP_DISABLED,
    SKIP_DUPLICATE_WAKEUP,
    SOURCE_BUS,
    SOURCE_ENTITY_STATE,
    SOURCE_FILE,
    SOURCE_MESSAGE,
    SOURCE_PRICE,
    SOURCE_SCHEDULE,
    SOURCE_URL,
    SOURCE_WEBHOOK,
    WEBHOOK_SCHEME_GITHUB,
    WEBHOOK_SCHEME_STRIPE,
    Trigger,
    TriggerError,
    WebhookAuthError,
    WebhookReplayError,
    new_trigger_id,
    validate_trigger_spec,
)
from .sources import (
    SCHEDULER_ACTION,
    evaluate_file,
    evaluate_price,
    evaluate_url,
    match_bus,
    match_entity_state,
    match_message,
    schedule_plan,
)
from .store import TriggerStore

_log = get_logger(__name__)


def verify_webhook_signature(secret: str, scheme: str, *,
                             signature: str = "",
                             timestamp: str | int | float | None = None,
                             body: bytes = b"",
                             tolerance_s: float = 300,
                             now: float | None = None) -> None:
    """Verify an HMAC webhook signature (GitHub / Stripe parity).

    * ``github`` — ``signature`` is ``sha256=<hex(hmac_sha256(body))>``
      (``X-Hub-Signature-256`` style).
    * ``stripe`` — ``signature`` is ``t=<ts>,v1=<hex>`` where the hex is
      ``hmac_sha256(f"{ts}.{body}")``; the timestamp must be within
      ``tolerance_s`` of now (replay protection).

    Raises :class:`WebhookAuthError` (a :class:`TriggerError`) on any
    failure — missing signature, bad HMAC, or stale timestamp.  Uses
    :func:`hmac.compare_digest` (constant-time).

    Note: the API server route passes the raw request bytes it received
    (``raw_body``), so the HMAC runs over the exact bytes the sender
    signed.  Direct engine calls without ``raw_body`` fall back to the
    canonical re-encoding of the payload — that is the in-process
    contract pass #51 pins, and it is unchanged.
    """
    import time as _time

    now = now if now is not None else _time.time()
    signature = str(signature or "")
    if scheme == WEBHOOK_SCHEME_GITHUB:
        if not signature:
            raise WebhookAuthError("missing webhook signature")
        expected = "sha256=" + hmac.new(
            secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise WebhookAuthError("bad webhook signature")
        return
    if scheme == WEBHOOK_SCHEME_STRIPE:
        parts: dict[str, str] = {}
        for piece in signature.split(","):
            if "=" in piece:
                k, v = piece.split("=", 1)
                parts[k.strip()] = v.strip()
        ts_raw = parts.get("t") or (str(timestamp)
                                    if timestamp is not None else "")
        v1 = parts.get("v1") or signature
        try:
            ts = float(ts_raw)
        except (TypeError, ValueError):
            raise WebhookAuthError("bad webhook timestamp")
        if abs(now - ts) > tolerance_s:
            raise WebhookAuthError(
                f"webhook timestamp outside tolerance ({tolerance_s:g}s)")
        signed = f"{ts_raw}.".encode() + body
        expected = hmac.new(secret.encode(), signed,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, v1):
            raise WebhookAuthError("bad webhook signature")
        return
    raise WebhookAuthError(f"unknown webhook scheme {scheme!r}")


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break the trigger engine (fail-open telemetry, fail-closed
    function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)

#: context.extras key under which a live engine is published for the
#: partner runtime's message hook.
ENGINE_KEY = "trigger_engine"

_POLL_SOURCES = (SOURCE_FILE, SOURCE_PRICE, SOURCE_URL)


def _await(coro: Any) -> Any:
    """Run a scheduler coroutine from sync code.

    The scheduler's mutating API is async; the engine (like the
    scheduler's own worker) drives it with ``asyncio.run``.  Fail fast
    if a loop is already running — silently nesting loops is how
    deadlocks are born.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    raise TriggerError(
        "trigger schedule wiring cannot run inside a running event loop")


class TriggerEngine:
    """Evaluates triggers and fires their actions."""

    def __init__(
        self,
        db: Database,
        context: Any = None,
        *,
        scheduler: Any = None,
        resources: Any = None,
        send_message: Callable[[str, str], Any] | None = None,
        notify_fn: Callable[..., Any] | None = None,
        run_command: Callable[[list[str], float], dict[str, Any]] | None = None,
        start_mission: Callable[[str, int, Any], dict[str, Any]] | None = None,
        poll_interval: float = 30.0,
        clock: Callable[[], float] = time.time,
        workers: int | None = None,
        emit_canonical: bool | None = None,
        drive_wakeups: bool = True,
    ) -> None:
        #: Canonical wake-up emission (wave-15): None = env
        #: NM_TRIGGERS_EMIT_CANONICAL (default on); False = owner
        #: override, fire directly as before. ``drive_wakeups``
        #: False emits and leaves firing to the runtime tick.
        self._emit_canonical = emit_canonical
        self._drive_wakeups = bool(drive_wakeups)
        self._wakeup_table_ready = False
        self._wakeup_lock = threading.Lock()
        #: exact in-process evidence by dedupe key (the ledger stores
        #: a JSON projection for cross-process firing)
        self._wakeup_evidence: dict[str, dict[str, Any]] = {}
        self._wakeup_results: dict[str, dict[str, Any]] = {}
        self.db = db
        self.context = context
        self.store = TriggerStore(db)
        self._scheduler = scheduler
        #: Optional resource advisor (duck-typed: consult(mission) -> dict).
        #: Injected by L7 entry points; keeps L5 -> L6 imports out of this module.
        self._resources = resources
        self.send_message = send_message
        self.notify_fn = notify_fn
        self.run_command = run_command
        self.start_mission = start_mission
        _floor = _cfg.poll_min_s()
        self.poll_interval = (max(_floor, float(poll_interval))
                              if _floor > 0 else float(poll_interval))
        self._clock = clock
        #: per-trigger source memory (file baselines, last prices, url digests)
        self._source_state: dict[str, dict[str, Any]] = {}
        #: per-trigger run locks for mode=single/queued
        self._run_locks: dict[str, threading.Lock] = {}
        #: evidence of the fire currently executing (read by actions for
        #: {{evidence}} template rendering). Context-local: parallel
        #: fires must never render each other's evidence (the old
        #: shared attribute raced the moment evaluation parallelised,
        #: and nested fires clobbered the outer fire's evidence).
        self._evidence_var: contextvars.ContextVar[dict[str, Any]] = (
            contextvars.ContextVar("nm_trigger_evidence", default={}))
        self._current_evidence: dict[str, Any] = {}
        #: evaluation lane width: explicit > NM_TRIGGERS_WORKERS env
        #: (0 = unlimited, sized to the batch) > CPU-scaled default.
        #: Capability is invariant; only width adapts.
        self._workers = workers
        self._run_locks_guard = threading.Lock()
        #: per-trigger last poll time (backs per-trigger poll_s overrides)
        self._last_poll: dict[str, float] = {}
        #: bus attachment (attach_bus): the bus object + subscription id
        self._bus: Any = None
        self._bus_sub_id: str | None = None
        #: re-entrancy guard: a trigger firing publishes trigger.fired on
        #: the bus, which can legitimately chain into another bus trigger —
        #: cap the nesting so a cyclic chain degrades instead of recursing
        #: forever.
        self._bus_depth = 0  # legacy mirror; authoritative is context-local
        self._bus_depth_var: contextvars.ContextVar[int] = (
            contextvars.ContextVar("nm_trigger_bus_depth", default=0))
        #: active wake-up batch collector (parallel evaluation):
        #: matched events in one batch emit ONE canonical job
        self._batch_var: contextvars.ContextVar[Any] = (
            contextvars.ContextVar("nm_trigger_wakeup_batch",
                                   default=None))
        self._batch_collectors: dict[str, Any] = {}
        self._running = False
        self._poll_thread: threading.Thread | None = None
        _log.info("TriggerEngine initialized")

    # ── parallel evaluation lanes ──────────────────────────────────────

    def resolve_workers(self, items: int) -> int:
        """Lane width for a batch of ``items`` trigger evaluations.

        Explicit constructor width > ``NM_TRIGGERS_WORKERS`` owner env
        (``0`` = unlimited, sized to the batch) > CPU-scaled default.
        Never 1-by-design: one slow price/url fetch or action must
        not head-of-line block every other trigger (starvation)."""
        chosen = self._workers
        if chosen is None:
            raw = (os.environ.get("NM_TRIGGERS_WORKERS") or "").strip()
            if raw:
                try:
                    chosen = int(raw)
                except ValueError:
                    chosen = None
        if chosen is None:
            chosen = max(8, (os.cpu_count() or 4) * 4)
        if chosen <= 0:
            chosen = max(1, items)
        return max(1, min(int(chosen), max(1, items)))

    def _parallel(self, items: list, fn: Callable[[Any], Any]) -> list:
        """Run ``fn`` over distinct triggers in parallel lanes,
        results in input order. Per-trigger ordering/mode locks are
        enforced inside ``_fire``; distinct triggers never wait
        behind each other.

        Wake-up batching: matched events in one evaluation batch
        register their exactly-once ledger rows in parallel, then
        emit ONE canonical wake-up job for the batch and drive it —
        canonical overhead is paid once per batch, actions still
        execute in per-trigger lanes inside the batch firing.
        Placeholder result dicts are filled in place before this
        returns, so callers see final fired/skipped outcomes.
        """
        if len(items) <= 1:
            return [fn(item) for item in items]
        from concurrent.futures import ThreadPoolExecutor

        collector: dict[str, Any] = {
            "batch_key": uuid.uuid4().hex, "items": [],
            "lock": threading.Lock()}
        token = self._batch_var.set(collector)
        try:
            contexts = [contextvars.copy_context() for _ in items]
            with ThreadPoolExecutor(
                    max_workers=self.resolve_workers(len(items)),
                    thread_name_prefix="nm-trigger-eval") as pool:
                results = list(pool.map(
                    lambda pair: pair[0].run(fn, pair[1]),
                    zip(contexts, items)))
        finally:
            self._batch_var.reset(token)
        if collector["items"]:
            self._drive_wakeup_batch(collector)
        return results

    def current_evidence(self) -> dict[str, Any]:
        """Evidence of the fire executing in THIS context."""
        return dict(self._evidence_var.get() or {})

    def _learn(self, action: str, success: bool, *,
               detail: str = "", status: str | None = None,
               latency_ms: float | None = None) -> None:
        """Department learning, true labels, fail-open: fired =
        success, action error = errored/failure, gate/cooldown/
        disabled skip = denied (access path, never incompetence,
        never success)."""
        try:
            from .department import record_triggers_outcome
            record_triggers_outcome(action, success, detail=detail,
                                   status=status, latency_ms=latency_ms)
        except Exception:  # noqa: BLE001 - learning never breaks firing
            _log.debug("trigger learning record failed", exc_info=True)

    # ── event-bus source (cross-system triggering) ───────────────────────

    def attach_bus(self, bus: Any = None) -> str:
        """Subscribe to the shared event bus so ``bus``-source triggers
        fire on matching events.

        This is what makes the bus real instead of telemetry-only: a
        ``scheduler.job.finished`` event can start a mission, a
        ``mission.terminal`` event can notify, a ``trigger.fired`` event
        can chain another trigger.  The subscription is synchronous — the
        match-and-fire runs on the publisher's thread — so handlers stay
        on the engine's own fast, isolated ``_fire`` path.  Returns the
        subscription id.  Idempotent: attaching twice reuses the first.
        """
        if self._bus_sub_id is not None:
            return self._bus_sub_id
        if bus is None:
            from ..core.events import global_bus

            bus = global_bus
        self._bus = bus
        self._bus_sub_id = bus.subscribe("*", self.on_bus_event, sync=True)
        _log.info("TriggerEngine attached to event bus (sub %s)",
                  self._bus_sub_id)
        return self._bus_sub_id

    def detach_bus(self) -> None:
        """Remove the bus subscription.  Never raises."""
        try:
            if self._bus is not None and self._bus_sub_id is not None:
                self._bus.unsubscribe(self._bus_sub_id)
        except Exception:  # noqa: BLE001
            _log.debug("trigger bus detach failed", exc_info=True)
        finally:
            self._bus = None
            self._bus_sub_id = None

    def on_bus_event(self, event: Any) -> list[str]:
        """Feed one bus event to every enabled bus-source trigger.

        Mirrors :meth:`on_message`: per-trigger isolation, history for
        every outcome, never raises.  Chain depth is capped
        (context-local, so parallel chains don't falsely cap each
        other) so cyclic trigger chains degrade loudly instead of
        recursing. Distinct triggers evaluate in parallel lanes."""
        _max_depth = _cfg.bus_max_depth()  # 0 = unlimited
        depth = self._bus_depth_var.get()
        if _max_depth > 0 and depth >= _max_depth:
            _log.warning("trigger bus chain depth exceeded — dropping event %s",
                         getattr(event, "topic", "?"))
            self._learn("bus_chain", False,
                        detail="denied: bus chain depth cap",
                        status="denied")
            return []
        token = self._bus_depth_var.set(depth + 1)
        self._bus_depth = depth + 1
        try:
            triggers = self.store.list(enabled_only=True,
                                       source=SOURCE_BUS)

            def _one(trigger: Trigger) -> tuple[str, dict[str, Any]] | None:
                try:
                    hit, evidence = match_bus(trigger, event)
                except Exception as exc:  # noqa: BLE001 - isolation
                    _record_failure(f"engine.bus.{trigger.id}", exc)
                    _log.exception("trigger %s bus match failed",
                                   trigger.id)
                    self.store.record(
                        trigger.id, OUTCOME_ERROR, {"source": "bus"},
                        error=f"{type(exc).__name__}: {exc}")
                    self._learn("evaluate_bus", False,
                                detail=f"errored: {exc}",
                                status="errored")
                    return None
                if hit:
                    result = self._fire(
                        trigger, {"source": "bus", **evidence})
                    return (trigger.id, result)  # interpreted post-batch
                self.store.record(
                    trigger.id, OUTCOME_NO_MATCH,
                    {"source": "bus",
                     "topic": getattr(event, "topic", ""), **evidence})
                return None

            return [pair[0] for pair in self._parallel(triggers, _one)
                    if pair and pair[1].get("fired")]
        finally:
            self._bus_depth_var.reset(token)
            self._bus_depth = depth

    # ── scheduler ────────────────────────────────────────────────────────

    #: True when :meth:`_ensure_scheduler` resolved the canonical agent
    #: scheduler (``schedule_jobs``) — now every path does.
    _scheduler_canonical: bool = False
    #: True when this engine built (and therefore owns the loop of)
    #: its canonical scheduler: context-less engines only.  A shared
    #: runtime scheduler is never started/stopped here.
    _scheduler_owned: bool = False

    def _owned_context(self) -> Any:
        """Minimal context for a context-less engine's canonical
        scheduler: this DB, a registry carrying ``__trigger_fire__``
        (the tool the canonical engine fires), and this engine
        stashed live so the tool fires through it (its
        ``send_message`` seam included)."""
        from types import SimpleNamespace

        from ..core.policy import Capability
        from ..tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            db=self.db, settings=SimpleNamespace(),
            extras={"trigger_engine": self,
                    "trigger_send_message": self.send_message},
            tools=None)
        registry = ToolRegistry()
        registry.context = ctx
        # Only the one tool canonical trigger jobs fire — registering
        # the whole scheduling surface here made first-fire pay for
        # dozens of unrelated tools. Same name/capability/protocol
        # as tools.scheduling's registration.
        registry.register(
            SCHEDULER_ACTION,
            lambda trigger_id: {"fire": self._fire_by_id(
                str(trigger_id),
                {"source": "schedule", "via": "scheduler"})},
            description="Fire one trigger by id. Scheduler-internal.",
            capability=Capability.EXEC_CODE, result_protocol="dict_ok",
            parameters={"trigger_id": "str — trigger id to fire"})
        ctx.tools = registry
        return ctx

    def _owned_scheduler(self) -> Any:
        """Canonical scheduler over an owned minimal context.

        Lane width matches this engine's per-trigger evaluation
        lanes (bounded): wake-up driving must not re-serialize
        triggers that matching already parallelised — no starving
        behind a profile-narrow default when this engine owns the
        scheduler instance. Shared runtime schedulers keep their
        own profile width untouched.
        """
        from ..agents.scheduler import Scheduler as AgentScheduler

        width = max(4, min(32, self.resolve_workers(32)))
        return AgentScheduler(self._owned_context(),
                              resources=self._resources,
                              max_concurrent=width)

    def _ensure_trigger_tool(self, scheduler: Any) -> bool:
        """True when ``scheduler`` can actually execute a
        ``__trigger_fire__`` tool job.

        A canonical scheduler built over a context whose registry
        never registered the scheduling tools (tests, partial
        embeddings) would emit wake-ups that can never fire — the
        exact silent-drop this fold must not introduce. Register
        the scheduling tools into a real registry when the tool is
        missing (and stash this engine live if none is stashed);
        report False for a context with no callable tool surface so
        the caller can fall back to an owned context over the same
        canonical DB. Duck-typed schedulers with no context are
        trusted: their ``run_now`` is their firing truth.
        """
        ctx = getattr(scheduler, "context", None)
        if ctx is None:
            return True
        tools = getattr(ctx, "tools", None)
        if tools is None or not callable(getattr(tools, "call", None)):
            return False
        registry = getattr(tools, "_tools", None)
        if isinstance(registry, dict) and SCHEDULER_ACTION not in registry:
            try:
                from ..tools import scheduling as scheduling_tools

                scheduling_tools.register(tools)
            except Exception:  # noqa: BLE001 - caller falls back
                _log.debug("trigger tool registration failed",
                           exc_info=True)
                return False
            if SCHEDULER_ACTION not in registry:
                return False
        extras = getattr(ctx, "extras", None)
        if isinstance(extras, dict):
            extras.setdefault(ENGINE_KEY, self)
            if self.send_message is not None:
                extras.setdefault("trigger_send_message",
                                  self.send_message)
        return True

    def _canonical_scheduler(self) -> Any:
        """The canonical agent scheduler for this engine.

        Prefers the context's facade (the runtime's live scheduler,
        shared — never a second tick loop); builds one from the
        context when the facade is not wired; a context-less engine
        builds an owned minimal context (see :meth:`_owned_context`)
        and owns that scheduler's loop.  There is no legacy
        fallback: schedule triggers live in the ONE job store. A
        resolved scheduler that cannot execute ``__trigger_fire__``
        (partial context) is replaced by an owned-context scheduler
        over the SAME canonical DB — same store, same claim fencing,
        loop not owned (the runtime's tick remains the driver).
        """
        from ..agents.scheduler import Scheduler as AgentScheduler

        ctx = getattr(self, "context", None)
        if ctx is None:
            self._scheduler_owned = True
            return self._owned_scheduler()
        facade = getattr(ctx, "scheduler_facade", None)
        agent = None
        if facade is not None:
            try:
                agent = facade.agent_scheduler
            except Exception:  # noqa: BLE001 - un-injected facade
                agent = None
        candidate = agent if agent is not None else AgentScheduler(
            ctx, resources=self._resources)
        if self._ensure_trigger_tool(candidate):
            return candidate
        _log.info("canonical scheduler context cannot execute %s; "
                  "using owned-context scheduler over the same DB",
                  SCHEDULER_ACTION)
        self._scheduler_owned = False
        return self._owned_scheduler()

    def _ensure_scheduler(self) -> Any:
        if self._scheduler is not None:
            from ..scheduler.ensure import is_canonical_scheduler

            self._scheduler_canonical = bool(
                is_canonical_scheduler(self._scheduler))
            if self._scheduler_canonical and \
                    not self._ensure_trigger_tool(self._scheduler):
                self._scheduler = self._owned_scheduler()
                self._scheduler_owned = False
            return self._scheduler
        self._scheduler = self._canonical_scheduler()
        self._scheduler_canonical = True
        return self._scheduler

    @staticmethod
    def _job_id(trigger_id: str) -> str:
        return f"trigger:{trigger_id}"

    def _clear_scheduler_job(self, job_id: str) -> None:
        """Delete any scheduler rows for this job id (idempotent re-wire)."""
        if getattr(self, "_scheduler_canonical", False):
            sch = self._scheduler
            if sch is not None:
                try:
                    sch.remove(job_id)
                except Exception:  # noqa: BLE001 - missing is fine
                    pass
        self._clear_legacy_rows(job_id)

    def _clear_legacy_rows(self, job_id: str) -> None:
        """Delete pre-unification legacy-table rows for ``job_id``.
        Missing tables (a DB the legacy engine never touched) are
        not an error."""
        try:
            with self.db.transaction():
                self.db.execute(
                    "DELETE FROM cron_jobs WHERE task_id = ?", (job_id,))
                self.db.execute(
                    "DELETE FROM reminders WHERE task_id = ?", (job_id,))
                self.db.execute(
                    "DELETE FROM event_hooks WHERE task_id = ?", (job_id,))
                self.db.execute(
                    "DELETE FROM scheduled_tasks WHERE task_id = ?",
                    (job_id,))
        except Exception as exc:  # noqa: BLE001 - nothing to clean
            _log.debug("trigger scheduler cleanup skipped: %s", exc)

    def _wire_schedule(self, trigger: Trigger) -> None:
        """Wire a schedule trigger into the existing scheduler.

        The trigger's schedule options (``misfire`` / ``stale_after_s`` /
        ``overlap`` / ``timezone``) map straight onto the scheduler's own
        missed-fire and overlap policies — reuse, not a parallel
        scheduler.
        """
        sch = self._ensure_scheduler()
        job_id = self._job_id(trigger.id)
        if getattr(self, "_scheduler_canonical", False):
            # Canonical re-wire is an ensure-by-name upsert (dedupe):
            # spec/policy reconcile in place, owner disable state,
            # next_run phase and run history survive. Only stale
            # legacy-table rows are cleared.
            self._clear_legacy_rows(job_id)
        else:
            self._clear_scheduler_job(job_id)
        kind, plan = schedule_plan(trigger.condition)
        cond = trigger.condition
        missed_fire_policy = str(cond.get("misfire", "fire_now")
                                 or "fire_now").lower()
        if missed_fire_policy not in ("fire_now", "skip", "next_only"):
            missed_fire_policy = "fire_now"
        overlap_policy = str(cond.get("overlap", "skip")
                             or "skip").lower()
        if overlap_policy not in ("concurrent", "skip", "queue"):
            overlap_policy = "skip"
        tz = cond.get("timezone") or None
        if getattr(self, "_scheduler_canonical", False):
            # Canonical engine: a tool job calling __trigger_fire__.
            # The engine's own scheduler loop is owned by the runtime
            # (or the daemon sharing this DB) — this only registers.
            from datetime import datetime as _dt, timezone as _tz

            from ..scheduler.ensure import ensure_job

            if kind == "cron":
                spec = f"cron {plan['cron_expr']}"
            else:
                spec = "at " + _dt.fromtimestamp(
                    float(plan["run_at"]), tz=_tz.utc).isoformat()
            ensure_job(
                sch, job_id, spec, "tool",
                {"tool": SCHEDULER_ACTION,
                 "args": {"trigger_id": trigger.id}},
                missed_fire_policy=missed_fire_policy,
                overlap_policy=overlap_policy,
                timezone=str(tz or ""), routine=True)
            _log.info("wired schedule trigger %s (%s %s) on the "
                      "canonical scheduler", trigger.id, kind, plan)
            return
        params = {"trigger_id": trigger.id}
        missed_fire_policy = cond.get("misfire", "fire_now")
        stale_after_s = float(cond.get("stale_after_s") or 86400)
        overlap_policy = cond.get("overlap", "skip")
        tz = cond.get("timezone") or None
        sch.register_action(SCHEDULER_ACTION, self._on_scheduler_fire)
        if kind == "cron":
            _await(sch.schedule_cron(
                job_id, plan["cron_expr"], SCHEDULER_ACTION, params,
                missed_fire_policy=missed_fire_policy,
                stale_after_s=stale_after_s,
                overlap_policy=overlap_policy,
                tz=tz))
        else:
            _await(sch.schedule_once(
                job_id, plan["run_at"], SCHEDULER_ACTION, params,
                missed_fire_policy=missed_fire_policy,
                stale_after_s=stale_after_s,
                overlap_policy=overlap_policy,
                tz=tz))
        _log.info("wired schedule trigger %s (%s %s)",
                  trigger.id, kind, plan)

    def wire_schedule(self, trigger: Trigger) -> None:
        """Wire an already-persisted schedule trigger into the
        scheduler.  Public entry for surfaces that build definitions
        themselves (the API create route) so their triggers are not
        persisted-but-dead (pass #51)."""
        self._wire_schedule(trigger)

    def _unwire_schedule(self, trigger_id: str) -> None:
        sch = self._ensure_scheduler()
        self._clear_scheduler_job(self._job_id(trigger_id))
        _log.info("unwired schedule trigger %s", trigger_id)

    async def _on_scheduler_fire(self, trigger_id: str) -> None:
        """The ``__trigger_fire__`` scheduler action handler."""
        self._fire_by_id(trigger_id, {"source": "schedule",
                                      "via": "scheduler"})

    # ── canonical wake-up emission (event = wake-up, canonical = truth) ──

    def _emit_enabled(self, trigger: Trigger,
                      evidence: dict[str, Any]) -> bool:
        """Owner-override resolution for canonical emission."""
        if evidence.get("owner_override") or evidence.get("direct"):
            return False
        for holder in (trigger.condition or {},
                       trigger.action_params or {}):
            if holder.get("emit_canonical") is False:
                return False
        if self._emit_canonical is not None:
            return bool(self._emit_canonical)
        raw = (os.environ.get("NM_TRIGGERS_EMIT_CANONICAL")
               or "").strip().lower()
        return raw not in ("0", "false", "off", "no")

    def _ensure_wakeup_table(self) -> None:
        if self._wakeup_table_ready:
            return
        with self._wakeup_lock:
            if self._wakeup_table_ready:
                return
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS trigger_wakeups ("
                "dedupe_key TEXT PRIMARY KEY, trigger_id TEXT NOT NULL, "
                "job_name TEXT NOT NULL DEFAULT '', "
                "job_id TEXT NOT NULL DEFAULT '', "
                "state TEXT NOT NULL DEFAULT 'emitted', "
                "evidence_json TEXT NOT NULL DEFAULT '{}', "
                "result_json TEXT NOT NULL DEFAULT '', "
                "created_at REAL NOT NULL DEFAULT 0, "
                "claimed_at REAL NOT NULL DEFAULT 0, "
                "finished_at REAL NOT NULL DEFAULT 0)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_trigger_wakeups_trigger "
                "ON trigger_wakeups(trigger_id, state)")
            self._wakeup_table_ready = True

    @staticmethod
    def dedupe_key_for(trigger_id: str,
                       evidence: dict[str, Any]) -> tuple[str, bool]:
        """(key, deterministic): caller event identity when present,
        else a fresh key per matched event."""
        for field in ("dedupe_key", "idempotency_key", "event_id"):
            value = evidence.get(field)
            if value:
                digest = hashlib.sha256(
                    f"{trigger_id}\0{evidence.get('source', '')}\0"
                    f"{field}\0{value}".encode()).hexdigest()
                return digest[:40], True
        return uuid.uuid4().hex, False

    def _wakeup_row(self, dedupe_key: str) -> dict[str, Any] | None:
        self._ensure_wakeup_table()
        return self.db.query_one(
            "SELECT * FROM trigger_wakeups WHERE dedupe_key = ?",
            (dedupe_key,))

    def pending_wakeups(self, trigger_id: str | None = None
                        ) -> list[dict[str, Any]]:
        """Emitted-but-unclaimed canonical wake-ups (firing truth
        still owed by the canonical scheduler)."""
        self._ensure_wakeup_table()
        if trigger_id:
            return self.db.query(
                "SELECT * FROM trigger_wakeups WHERE trigger_id = ? "
                "AND state = 'emitted' ORDER BY created_at",
                (trigger_id,)) or []
        return self.db.query(
            "SELECT * FROM trigger_wakeups WHERE state = 'emitted' "
            "ORDER BY created_at") or []

    def _register_wakeup(self, trigger: Trigger,
                         evidence: dict[str, Any], dedupe_key: str,
                         job_name: str) -> bool:
        """Insert the exactly-once ledger row; False = duplicate."""
        self._ensure_wakeup_table()
        cursor = self.db.execute(
            "INSERT OR IGNORE INTO trigger_wakeups "
            "(dedupe_key, trigger_id, job_name, state, evidence_json, "
            "created_at) VALUES (?, ?, ?, 'emitted', ?, ?)",
            (dedupe_key, trigger.id, job_name,
             json.dumps(_jsonable(dict(evidence)), sort_keys=True,
                        default=str), self._clock()))
        if not getattr(cursor, "rowcount", 1):
            return False
        with self._wakeup_lock:
            self._wakeup_evidence[dedupe_key] = dict(evidence)
        return True

    def _drive_wakeup_batch(self, collector: dict[str, Any]) -> None:
        """Emit ONE canonical job for a parallel batch and drive it.

        Placeholder result dicts are filled in place. On emission/
        drive failure placeholders become error+pending and the
        batch job (if emitted) remains due for the runtime tick —
        ledger rows stay 'emitted', exactly-once still holds.
        """
        from datetime import datetime, timezone

        from ..scheduler.ensure import ensure_job

        items = collector["items"]
        batch_key = collector["batch_key"]
        job_name = f"trigger-wakeup-batch:{batch_key}"
        self._batch_collectors[batch_key] = collector
        try:
            sch = self._ensure_scheduler()
            if not getattr(self, "_scheduler_canonical", False):
                for item in items:
                    result = self._execute_wakeup(
                        item["trigger"], item["evidence"],
                        item["dedupe_key"])
                    item["placeholder"].clear()
                    item["placeholder"].update(
                        {**result, "emission": "legacy_direct"})
                return
            spec = "at " + datetime.fromtimestamp(
                max(self._clock(), time.time()) + 5.0,
                tz=timezone.utc).isoformat()
            result = ensure_job(
                sch, job_name, spec, "tool",
                {"tool": SCHEDULER_ACTION,
                 "args": {"trigger_id":
                          f"__batch__#wakeup:{batch_key}"}},
                missed_fire_policy="fire_now", overlap_policy="skip",
                max_retries=0, routine=True)
            if not self._drive_wakeups:
                for item in items:
                    item["placeholder"].update(
                        pending_wakeup=True,
                        canonical_job_id=result.get("id"),
                        canonical_job_name=job_name)
                return
            sch.run_now(result.get("id") or job_name, consume=True)
            with __import__("contextlib").suppress(Exception):
                sch.remove(result.get("id") or job_name)
        except Exception as exc:  # noqa: BLE001 - placeholders report it
            _record_failure("engine.drive_wakeup_batch", exc)
            _log.exception("wake-up batch drive failed; batch job "
                           "remains due for tick")
            for item in items:
                if item["placeholder"].get("outcome") == "emitted":
                    item["placeholder"].update(
                        fired=False, outcome=OUTCOME_ERROR,
                        error=f"{type(exc).__name__}: {exc}",
                        pending_wakeup=True,
                        canonical_job_name=job_name)
        finally:
            self._batch_collectors.pop(batch_key, None)

    def _execute_wakeup_batch(self, batch_key: str) -> dict[str, Any]:
        """Canonical batch firing: claim each ledger row exactly
        once, execute actions in per-trigger parallel lanes."""
        self._ensure_wakeup_table()
        job_name = f"trigger-wakeup-batch:{batch_key}"
        rows = self.db.query(
            "SELECT * FROM trigger_wakeups WHERE job_name = ? "
            "AND state = 'emitted' ORDER BY created_at",
            (job_name,)) or []
        collector = self._batch_collectors.get(batch_key)
        placeholders = {}
        if collector is not None:
            placeholders = {i["dedupe_key"]: i["placeholder"]
                            for i in collector["items"]}

        def _one(row: dict[str, Any]) -> dict[str, Any]:
            trigger = self.store.get(row["trigger_id"])
            if trigger is None:
                return {"fired": False, "outcome": "unknown_trigger"}
            result = self._execute_wakeup(
                trigger, {"source": "canonical_wakeup_batch"},
                row["dedupe_key"])
            placeholder = placeholders.get(row["dedupe_key"])
            if placeholder is not None:
                placeholder.clear()
                placeholder.update(
                    {**result, "canonical_job_name": job_name})
            return result

        if len(rows) <= 1:
            results = [_one(r) for r in rows]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=self.resolve_workers(len(rows)),
                    thread_name_prefix="nm-trigger-batch") as pool:
                results = list(pool.map(_one, rows))
        return {"fired": any(r.get("fired") for r in results),
                "outcome": OUTCOME_FIRED if results else OUTCOME_SKIPPED,
                "batch": len(results),
                "results": results}

    def emit_wakeup(self, trigger: Trigger,
                    evidence: dict[str, Any]) -> dict[str, Any]:
        """Emit one matched event as a canonical one-shot wake-up job.

        Returns ``{dedupe_key, job_name, job_id, duplicate, ...}``.
        A deterministic dedupe key that already exists returns
        ``duplicate=True`` and emits nothing. Raises on canonical
        emission failure (ledger marked ``emission_failed``) — the
        caller must not direct-fire as a fallback, or a partially
        emitted job could later tick and double-fire.
        """
        from datetime import datetime, timezone

        from ..scheduler.ensure import ensure_job

        dedupe_key, deterministic = self.dedupe_key_for(
            trigger.id, evidence)
        job_name = f"trigger-wakeup:{dedupe_key}"
        now = self._clock()
        if not self._register_wakeup(trigger, evidence, dedupe_key,
                                     job_name):
            return {"dedupe_key": dedupe_key, "job_name": job_name,
                    "duplicate": True, "deterministic": deterministic}
        sch = self._ensure_scheduler()
        if not getattr(self, "_scheduler_canonical", False):
            # Legacy injected scheduler: no canonical store to emit
            # onto. Roll the ledger row back so the caller can use
            # the legacy direct path exactly once.
            self.db.execute(
                "DELETE FROM trigger_wakeups WHERE dedupe_key = ?",
                (dedupe_key,))
            with self._wakeup_lock:
                self._wakeup_evidence.pop(dedupe_key, None)
            return {"dedupe_key": dedupe_key, "job_name": job_name,
                    "duplicate": False, "legacy_scheduler": True}
        # Due shortly: run_now drives it now; if we die first, the
        # runtime tick fires it (missed_fire_policy=fire_now — a
        # wake-up is never skipped for lateness). The encoded
        # trigger_id carries the dedupe key through the existing
        # __trigger_fire__ tool surface unchanged.
        # Canonical validates against wall time; an injected engine
        # clock (tests, replay) must not mint a past one-shot.
        spec = "at " + datetime.fromtimestamp(
            max(now, time.time()) + 5.0, tz=timezone.utc).isoformat()
        try:
            result = ensure_job(
                sch, job_name, spec, "tool",
                {"tool": SCHEDULER_ACTION,
                 "args": {"trigger_id":
                          f"{trigger.id}#wakeup:{dedupe_key}"}},
                missed_fire_policy="fire_now", overlap_policy="skip",
                max_retries=0, routine=True)
        except Exception:
            self.db.execute(
                "UPDATE trigger_wakeups SET state = 'emission_failed', "
                "finished_at = ? WHERE dedupe_key = ?",
                (self._clock(), dedupe_key))
            with self._wakeup_lock:
                self._wakeup_evidence.pop(dedupe_key, None)
            raise
        job_id = str(result.get("id") or "")
        _log.info("emitted canonical wake-up %s for trigger %s",
                  job_name, trigger.id)
        return {"dedupe_key": dedupe_key, "job_name": job_name,
                "job_id": job_id, "duplicate": False,
                "deterministic": deterministic,
                "canonical_status": result.get("status")}

    def _claim_wakeup(self, dedupe_key: str) -> dict[str, Any] | None:
        """Atomic exactly-once claim; winner gets the ledger row."""
        self._ensure_wakeup_table()
        cursor = self.db.execute(
            "UPDATE trigger_wakeups SET state = 'claimed', "
            "claimed_at = ? WHERE dedupe_key = ? AND state = 'emitted'",
            (self._clock(), dedupe_key))
        if not getattr(cursor, "rowcount", 0):
            return None
        with self._wakeup_lock:
            if dedupe_key in self._wakeup_evidence:
                return {"dedupe_key": dedupe_key}
        return self._wakeup_row(dedupe_key)

    def _finish_wakeup(self, dedupe_key: str,
                       result: dict[str, Any]) -> None:
        with self._wakeup_lock:
            self._wakeup_results[dedupe_key] = dict(result)
        state = ("fired" if result.get("fired")
                 else "error" if result.get("outcome") == OUTCOME_ERROR
                 else "skipped")
        try:
            self.db.execute(
                "UPDATE trigger_wakeups SET state = ?, "
                "result_json = ?, finished_at = ? "
                "WHERE dedupe_key = ?",
                (state, json.dumps(_jsonable(result), sort_keys=True,
                                   default=str),
                 self._clock(), dedupe_key))
        except Exception:  # noqa: BLE001 - ledger finish is bookkeeping
            _log.debug("wakeup finish failed", exc_info=True)

    def _cancel_wakeups(self, trigger_id: str) -> int:
        """Owner disable/remove wins over pending wake-ups."""
        try:
            pending = self.pending_wakeups(trigger_id)
        except Exception:  # noqa: BLE001
            return 0
        if not pending:
            return 0
        self.db.execute(
            "UPDATE trigger_wakeups SET state = 'cancelled', "
            "finished_at = ? WHERE trigger_id = ? "
            "AND state = 'emitted'", (self._clock(), trigger_id))
        try:
            sch = self._ensure_scheduler()
            for row in pending:
                with __import__("contextlib").suppress(Exception):
                    sch.remove(row.get("job_id") or row.get("job_name"))
        except Exception:  # noqa: BLE001 - ledger cancel already wins
            _log.debug("wakeup job removal failed", exc_info=True)
        return len(pending)

    # ── lifecycle ────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the scheduler worker and the poll thread."""
        if self._running:
            return
        if getattr(self.db, "path", None) is None:
            raise TriggerError(
                "TriggerEngine.start() needs a file-backed Database — "
                "worker threads cannot share a :memory: database. Use "
                "tick() directly with :memory: instead.")
        if self._poll_thread is not None and self._poll_thread.is_alive():
            _log.warning("trigger poll thread still alive; "
                         "not starting a second one")
            return
        sch = self._ensure_scheduler()
        if getattr(self, "_scheduler_owned", False):
            # Context-less engine: we built this canonical scheduler,
            # so its loop is ours to start/stop.  A shared runtime
            # scheduler is never touched here — starting it would
            # double-own the tick loop, stopping it would kill the
            # runtime's scheduler.
            sch.start()
        self._running = True
        try:
            self._poll_thread = threading.Thread(
                target=self._poll_loop, daemon=True, name="trigger-poll")
            self._poll_thread.start()
        except Exception:
            # Roll back: scheduler running + _running True with no poll
            # thread strands the engine half-alive and unrestartable.
            self._running = False
            if getattr(self, "_scheduler_owned", False):
                try:
                    sch.stop()
                except Exception:  # noqa: BLE001
                    _log.exception(
                        "trigger start rollback: scheduler stop failed")
            raise
        _log.info("TriggerEngine started")

    def stop(self) -> None:
        """Stop the poll thread and the scheduler worker."""
        self._running = False
        self.detach_bus()
        if self._scheduler is not None \
                and getattr(self, "_scheduler_owned", False):
            # Owned loop only (see start()): a shared canonical loop
            # belongs to the runtime, never to this engine.
            try:
                self._scheduler.stop()
            except Exception:  # noqa: BLE001 - stop must not raise
                _log.exception("scheduler stop failed")
        if self._poll_thread is not None:
            if self._poll_thread is not threading.current_thread():
                self._poll_thread.join(timeout=5)
            if not self._poll_thread.is_alive():
                self._poll_thread = None
            else:
                _log.warning("trigger poll thread did not stop within 5s")
        _log.info("TriggerEngine stopped")

    def _poll_loop(self) -> None:
        while self._running:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - one bad tick never kills the loop
                _log.exception("trigger poll tick failed")
            deadline = self._clock() + self.poll_interval
            while self._running and self._clock() < deadline:
                time.sleep(max(0.0, min(1.0, deadline - self._clock())))

    # ── CRUD ─────────────────────────────────────────────────────────────

    def add(
        self,
        name: str,
        source: str,
        condition: dict[str, Any] | None,
        action: str,
        action_params: dict[str, Any] | None = None,
        *,
        cooldown_s: float = 0.0,
        enabled: bool = True,
        conditions: list[dict[str, Any]] | None = None,
        mode: str = "parallel",
        poll_s: float = 0.0,
    ) -> Trigger:
        """Validate (fail fast), persist, and wire a new trigger.

        ``conditions`` are HA-style gates evaluated after a source match
        (``time_window`` / ``rate`` / ``evidence``); ``mode`` is
        ``parallel`` | ``single`` | ``queued``; ``poll_s`` overrides the
        engine poll interval for this trigger's source.
        """
        if not str(name or "").strip():
            raise TriggerError("trigger needs a name")
        spec = validate_trigger_spec(
            source, condition, action, action_params, cooldown_s=cooldown_s,
            conditions=conditions, mode=mode, poll_s=poll_s)
        trigger = Trigger(
            id=new_trigger_id(), name=str(name).strip(), enabled=enabled,
            source=source, condition=spec.condition, action=action,
            action_params=spec.params, cooldown_s=spec.cooldown,
            conditions=spec.conditions, mode=spec.mode, poll_s=spec.poll_s)
        self.store.save(trigger)
        if enabled and source == SOURCE_SCHEDULE:
            try:
                self._wire_schedule(trigger)
            except Exception:
                # never leave a half-wired trigger behind
                self.store.delete(trigger.id)
                raise
        _log.info("added trigger %s (%s -> %s)", trigger.id, source, action)
        _emit("trigger.added", {
            "trigger_id": trigger.id,
            "name": trigger.name,
            "source": trigger.source,
            "action": trigger.action,
            "enabled": trigger.enabled,
            "mode": trigger.mode,
            "conditions": [c.get("type") for c in trigger.conditions],
        })
        return trigger

    def add_from_template(self, template_name: str,
                          params: dict[str, Any] | None = None,
                          **overrides: Any) -> Trigger:
        """Create a trigger from a built-in template (blueprint).

        ``params`` fills the template's ``{inputs}``; ``overrides`` set
        any trigger field (``enabled``, ``mode``, ``conditions`` …).
        """
        from .templates import render_template

        spec = render_template(template_name, params)
        name = str(overrides.pop("name", None) or spec.get("name")
                   or template_name)
        return self.add(
            name,
            str(spec.get("source") or "schedule"),
            dict(spec.get("condition") or {}),
            str(spec.get("action") or "notify"),
            dict(spec.get("action_params") or {}),
            cooldown_s=float(spec.get("cooldown_s") or 0.0),
            enabled=bool(overrides.pop("enabled", True)),
            conditions=overrides.pop("conditions", None),
            mode=str(overrides.pop("mode", "parallel")),
            poll_s=float(overrides.pop("poll_s",
                                       spec.get("poll_s") or 0.0)),
        )

    def remove(self, trigger_id: str) -> bool:
        trigger = self.store.get(trigger_id)
        if trigger is None:
            return False
        if trigger.source == SOURCE_SCHEDULE:
            try:
                self._unwire_schedule(trigger_id)
            except Exception:  # noqa: BLE001 - keep removing anyway
                _log.exception("unwire failed for %s", trigger_id)
        self._cancel_wakeups(trigger_id)
        self._source_state.pop(trigger_id, None)
        removed = self.store.delete(trigger_id)
        if removed:
            _emit("trigger.removed", {
                "trigger_id": trigger_id,
                "name": trigger.name,
            })
        return removed

    def set_enabled(self, trigger_id: str, enabled: bool) -> Trigger:
        trigger = self.store.get(trigger_id)
        if trigger is None:
            raise TriggerError(f"unknown trigger {trigger_id!r}")
        self.store.set_enabled(trigger_id, enabled)
        trigger.enabled = enabled
        if trigger.source == SOURCE_SCHEDULE:
            if enabled:
                self._wire_schedule(trigger)
            else:
                self._unwire_schedule(trigger_id)
        if not enabled:
            # Owner disable wins over already-emitted wake-ups too.
            self._cancel_wakeups(trigger_id)
        _emit("trigger.enabled" if enabled else "trigger.disabled", {
            "trigger_id": trigger_id,
            "name": trigger.name,
        })
        return trigger

    def get(self, trigger_id: str) -> Trigger | None:
        return self.store.get(trigger_id)

    def list(self, *, enabled_only: bool = False,
             source: str | None = None) -> list[Trigger]:
        return self.store.list(enabled_only=enabled_only, source=source)

    def history(self, trigger_id: str | None = None,
                *, limit: int = 100) -> list[dict[str, Any]]:
        return self.store.history(trigger_id, limit=limit)

    # ── evaluation: poll sources ──────────────────────────────────────────

    def _poll_due(self, trigger: Trigger, now: float) -> bool:
        """Per-trigger poll cadence override.  Only applies when the
        trigger sets ``poll_s`` explicitly — otherwise every tick
        evaluates (legacy behavior).  Not-due triggers are skipped
        silently (not an evaluation — nothing to record)."""
        if not trigger.poll_s:
            return True
        last = self._last_poll.get(trigger.id)
        if last is not None and now - last < trigger.poll_s:
            return False
        self._last_poll[trigger.id] = now
        return True

    def tick(self) -> dict[str, int]:
        """Evaluate every enabled file/price/url trigger once, in
        parallel lanes: one slow fetch/action never starves the rest.
        Per-trigger source state is pre-created serially; outcomes
        are counted in input order."""
        summary = {"evaluated": 0, "fired": 0, "errors": 0, "not_due": 0}
        now = self._clock()
        due: list[tuple[Trigger, Callable]] = []
        for trigger in self.store.list(enabled_only=True):
            if trigger.source == SOURCE_FILE:
                fn = evaluate_file
            elif trigger.source == SOURCE_PRICE:
                fn = evaluate_price
            elif trigger.source == SOURCE_URL:
                fn = evaluate_url
            else:
                continue
            if not self._poll_due(trigger, now):
                summary["not_due"] += 1
                continue
            self._source_state.setdefault(trigger.id, {})
            due.append((trigger, fn))
        summary["evaluated"] = len(due)

        def _one(pair: tuple[Trigger, Callable]) -> Any:
            trigger, fn = pair
            state = self._source_state[trigger.id]
            try:
                fired, evidence = fn(trigger, state)
            except Exception as exc:  # noqa: BLE001 - isolation
                _record_failure(
                    f"engine.evaluate.{trigger.source}.{trigger.id}", exc)
                _log.exception("trigger %s evaluation failed", trigger.id)
                self.store.record(
                    trigger.id, OUTCOME_ERROR, {"source": trigger.source},
                    error=f"{type(exc).__name__}: {exc}")
                self._learn(f"evaluate_{trigger.source}", False,
                            detail=f"errored: {exc}", status="errored")
                return "error"
            if fired:
                # Result dict (batch placeholder filled by
                # _parallel before it returns) interpreted below.
                return self._fire(
                    trigger, {"source": trigger.source, **evidence})
            self.store.record(
                trigger.id, OUTCOME_NO_MATCH,
                {"source": trigger.source, **evidence})
            return "no_match"

        for outcome in self._parallel(due, _one):
            if isinstance(outcome, dict):
                if outcome.get("fired"):
                    summary["fired"] += 1
                elif outcome.get("outcome") == OUTCOME_ERROR:
                    summary["errors"] += 1
            elif outcome == "error":
                summary["errors"] += 1
        try:
            self.store.purge_old()
            self.store.digest_purge()
        except Exception:  # noqa: BLE001 - purge is housekeeping
            _log.exception("trigger history purge failed")
        try:
            flushed = self.flush_digests()
            summary["digests_flushed"] = flushed["sent"]
        except Exception:  # noqa: BLE001 - flush is housekeeping
            _log.exception("trigger digest flush failed")
        return summary

    # ── evaluation: message source ─────────────────────────────────────────

    def on_message(self, text: str, chat_key: str, *,
                   platform: str = "", sender: str = "") -> list[str]:
        """Feed one inbound message to every enabled message trigger,
        in parallel lanes (one slow action never blocks the rest)."""
        triggers = self.store.list(enabled_only=True,
                                   source=SOURCE_MESSAGE)

        def _one(trigger: Trigger) -> tuple[str, dict[str, Any]] | None:
            try:
                hit, evidence = match_message(trigger, text, chat_key,
                                              sender)
            except Exception as exc:  # noqa: BLE001 - isolation
                _record_failure(f"engine.message.{trigger.id}", exc)
                _log.exception("trigger %s message match failed",
                               trigger.id)
                self.store.record(
                    trigger.id, OUTCOME_ERROR, {"source": "message"},
                    error=f"{type(exc).__name__}: {exc}")
                self._learn("evaluate_message", False,
                            detail=f"errored: {exc}", status="errored")
                return None
            if hit:
                result = self._fire(
                    trigger, {"source": "message", "chat": chat_key,
                              "platform": platform, "sender": sender,
                              **evidence})
                return (trigger.id, result)  # interpreted post-batch
            self.store.record(
                trigger.id, OUTCOME_NO_MATCH,
                {"source": "message", "chat": chat_key, **evidence})
            return None

        return [pair[0] for pair in self._parallel(triggers, _one)
                if pair and pair[1].get("fired")]

    # ── evaluation: entity_state source ────────────────────────────────

    def on_entity_state(self, entity_id: str, old_state: Any,
                        new_state: Any,
                        attributes: dict[str, Any] | None = None
                        ) -> list[str]:
        """Feed one HA ``state_changed`` event to every enabled
        entity_state trigger, in parallel lanes. Mirrors
        :meth:`on_message`: per-trigger isolation, history for every
        outcome, never raises."""
        entity_id = str(entity_id or "").lower()
        attributes = dict(attributes or {})
        triggers = self.store.list(enabled_only=True,
                                   source=SOURCE_ENTITY_STATE)

        def _one(trigger: Trigger) -> tuple[str, dict[str, Any]] | None:
            try:
                hit, evidence = match_entity_state(
                    trigger, entity_id, old_state, new_state, attributes)
            except Exception as exc:  # noqa: BLE001 - isolation
                _record_failure(f"engine.entity_state.{trigger.id}", exc)
                _log.exception("trigger %s entity_state match failed",
                               trigger.id)
                self.store.record(
                    trigger.id, OUTCOME_ERROR,
                    {"source": "entity_state"},
                    error=f"{type(exc).__name__}: {exc}")
                self._learn("evaluate_entity_state", False,
                            detail=f"errored: {exc}", status="errored")
                return None
            if hit:
                result = self._fire(
                    trigger, {"source": "entity_state",
                              "entity_id": entity_id,
                              "attributes": attributes, **evidence})
                return (trigger.id, result)  # interpreted post-batch
            self.store.record(
                trigger.id, OUTCOME_NO_MATCH,
                {"source": "entity_state", "entity_id": entity_id,
                 **evidence})
            return None

        return [pair[0] for pair in self._parallel(triggers, _one)
                if pair and pair[1].get("fired")]

    # ── evaluation: webhook source ─────────────────────────────────────────

    def fire_webhook(self, trigger_id: str, *,
                     payload: dict[str, Any] | None = None,
                     secret: str | None = None,
                     signature: str = "",
                     timestamp: str | int | float | None = None,
                     event_id: str = "",
                     raw_body: bytes = b"") -> dict[str, Any]:
        """Fire a webhook trigger.  Fail fast on unknown id, wrong source,
        bad auth, replayed event id, or a disabled trigger — never
        silently drop.

        Auth schemes (set on the trigger condition): ``plain`` compares
        ``secret``; ``github`` / ``stripe`` verify an HMAC signature over
        the body (Stripe additionally enforces a timestamp tolerance).
        ``event_id`` is an idempotency key — a repeat inside the TTL is
        rejected as a replay (Stripe webhook_events parity).
        """
        import json as _json

        trigger = self.store.get(trigger_id)
        if trigger is None:
            raise TriggerError(f"unknown trigger {trigger_id!r}")
        if trigger.source != SOURCE_WEBHOOK:
            raise TriggerError(
                f"trigger {trigger_id!r} is not a webhook trigger "
                f"(source={trigger.source!r})")
        cond = trigger.condition
        scheme = cond.get("scheme") or "plain"
        if scheme == "plain":
            expected = cond.get("secret")
            if expected and not hmac.compare_digest(secret or "", expected):
                raise WebhookAuthError("bad webhook secret")
        else:
            body = raw_body or _json.dumps(
                payload or {}, sort_keys=True,
                separators=(",", ":")).encode()
            verify_webhook_signature(
                str(cond.get("secret") or ""), scheme,
                signature=signature or str(secret or ""),
                timestamp=timestamp, body=body,
                tolerance_s=float(cond.get("tolerance_s") or 300))
        if not trigger.enabled:
            # Checked BEFORE the dedup claim: a delivery that arrives
            # while the trigger is disabled must not burn its event_id —
            # after a re-enable, the sender's retry of that same
            # delivery is legitimate and must fire (pass #51).
            raise TriggerError(f"trigger {trigger_id!r} is disabled")
        event_id = str(event_id or "")
        if event_id and not self.store.claim_webhook_event(
                trigger_id, event_id):
            # claim AFTER auth passes, so bad signatures can't pollute
            # the dedup table and lock out a later legitimate retry.
            # The claim is atomic: concurrent duplicate deliveries
            # cannot both pass.
            raise WebhookReplayError(
                f"duplicate webhook event {event_id!r} (replay dedup)")
        return self._fire(trigger, {"source": "webhook",
                                    "payload": dict(payload or {}),
                                    "event_id": event_id})

    def manual_fire(self, trigger_id: str) -> dict[str, Any]:
        """Fire a trigger on demand (``nm trigger run``)."""
        trigger = self.store.get(trigger_id)
        if trigger is None:
            raise TriggerError(f"unknown trigger {trigger_id!r}")
        if not trigger.enabled:
            raise TriggerError(f"trigger {trigger_id!r} is disabled")
        return self._fire(trigger, {"source": "manual"})

    def _canonical_peek(self) -> Any | None:
        """Already-resolved canonical scheduler, without building
        one just to answer a status read."""
        if self._scheduler is not None:
            return self._scheduler
        facade = getattr(getattr(self, "context", None),
                         "scheduler_facade", None)
        if facade is not None:
            try:
                return facade.agent_scheduler
            except Exception:  # noqa: BLE001 - un-injected facade
                return None
        return None

    def _canonical_job_row(self, trigger_id: str) -> dict[str, Any] | None:
        sch = self._canonical_peek()
        if sch is None:
            return None
        try:
            for row in sch.list_jobs() or []:
                if isinstance(row, dict) and \
                        row.get("name") == self._job_id(trigger_id):
                    return row
        except Exception:  # noqa: BLE001 - status never breaks
            _log.debug("canonical job peek failed", exc_info=True)
        return None

    def next_run(self, trigger_id: str) -> float | None:
        """Next scheduled fire (epoch) for a schedule trigger; None when
        not a schedule trigger or nothing upcoming. Derived from the
        canonical job row when one is resolvable (firing truth);
        computed from the condition only as a fallback."""
        trigger = self.store.get(trigger_id)
        if trigger is None or trigger.source != SOURCE_SCHEDULE:
            return None
        row = self._canonical_job_row(trigger_id)
        if row is not None:
            return row.get("next_run")
        cond = trigger.condition
        if "once" in cond:
            ts = float(cond["once"])
            return ts if ts > self._clock() else None
        from datetime import datetime as _dt

        from ..scheduler.recurrence import next_cron

        try:
            return next_cron(str(cond["cron"]),
                             _dt.fromtimestamp(self._clock()),
                             str(cond.get("timezone") or ""))
        except Exception:  # noqa: BLE001 - never break status views
            _log.debug("next_run failed for %s", trigger_id, exc_info=True)
            return None

    def status(self, trigger_id: str) -> dict[str, Any]:
        """Full status snapshot: definition + next run + digest backlog +
        outcome stats.  Powers the rich status view."""
        trigger = self.store.get(trigger_id)
        if trigger is None:
            raise TriggerError(f"unknown trigger {trigger_id!r}")
        out = trigger.to_dict()
        out["next_run"] = self.next_run(trigger_id)
        out["digest_pending"] = len(self.store.digest_pending(trigger_id))
        lock = self._run_locks.get(trigger_id)
        out["running"] = bool(lock is not None and lock.locked())
        out["stats"] = self.store.stats(trigger_id)
        row = self._canonical_job_row(trigger_id)
        out["canonical_job"] = (
            {k: row.get(k) for k in (
                "id", "name", "kind", "spec", "enabled", "next_run",
                "last_run", "missed_fire_policy", "overlap_policy")}
            if row is not None else None)
        try:
            out["pending_wakeups"] = len(
                self.pending_wakeups(trigger_id))
        except Exception:  # noqa: BLE001 - status never breaks
            out["pending_wakeups"] = 0
        return out

    def failures(self, limit: int = 20) -> list[dict[str, Any]]:
        """Recent subsystem failures (the failures.py ledger), newest
        first — the reader the chat/tool/CLI surfaces render."""
        from .failures import recent_failures

        return [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
                 "message": f.message}
                for f in recent_failures(limit)]

    def flush_digests(self, *, force: bool = False) -> dict[str, int]:
        """Send one combined message per trigger with a due digest buffer.

        A buffer flushes when its oldest line is older than
        ``digest_every_s`` or it reached ``digest_max`` lines (Huginn
        digest-agent parity).  Never raises for a broken send path — the
        lines stay buffered and the error is recorded.
        """
        summary = {"triggers": 0, "sent": 0, "errors": 0}
        now = self._clock()
        for trigger in self.store.list(enabled_only=True):
            pending = self.store.digest_pending(trigger.id)
            if not pending:
                continue
            params = trigger.action_params
            every = float(params.get("digest_every_s")
                          or _cfg.digest_default_every_s())
            max_n = int(params.get("digest_max")
                        or _cfg.digest_default_max())
            oldest = self.store.digest_oldest(trigger.id) or now
            if not force and len(pending) < max_n and now - oldest < every:
                continue
            summary["triggers"] += 1
            title, body = _actions.format_digest(trigger, pending)
            try:
                if trigger.action == ACTION_MESSAGE:
                    sender = self.send_message
                    if sender is None:
                        raise TriggerError(
                            "digest flush needs send_message bound")
                    sender(str(trigger.action_params.get("chat") or ""),
                           f"{title}\n{body}")
                else:  # notify (owner channel) for everything else
                    fn = self.notify_fn or _actions.default_notify
                    fn(trigger, title, body, self)
                taken = self.store.digest_take(trigger.id)
                self.store.record(
                    trigger.id, OUTCOME_FIRED,
                    {"source": "digest", "lines": len(taken)}, fired=True)
                summary["sent"] += 1
                _log.info("trigger %s flushed digest (%d lines)",
                          trigger.id, len(taken))
            except Exception as exc:  # noqa: BLE001 - lines stay buffered
                _record_failure(f"engine.digest_flush.{trigger.id}", exc)
                _log.exception("trigger %s digest flush failed", trigger.id)
                self.store.record(
                    trigger.id, OUTCOME_ERROR, {"source": "digest"},
                    error=f"{type(exc).__name__}: {exc}")
                summary["errors"] += 1
        return summary

    # ── firing ─────────────────────────────────────────────────────────────

    def _fire_by_id(self, trigger_id: str,
                    evidence: dict[str, Any]) -> dict[str, Any]:
        # Canonical wake-up jobs encode the dedupe key in the
        # trigger_id arg ("<id>#wakeup:<key>") so the existing
        # __trigger_fire__ tool surface carries it unchanged.
        if str(trigger_id).startswith("__batch__#wakeup:"):
            return self._execute_wakeup_batch(
                str(trigger_id).partition("#wakeup:")[2])
        if "#wakeup:" in str(trigger_id):
            real_id, _, dedupe_key = str(trigger_id).partition(
                "#wakeup:")
            trigger = self.store.get(real_id)
            if trigger is None:
                _log.warning("wakeup fired unknown trigger %s", real_id)
                return {"fired": False, "outcome": "unknown_trigger"}
            return self._fire(trigger, {**evidence,
                                        "_wakeup_key": dedupe_key})
        trigger = self.store.get(trigger_id)
        if trigger is None:
            _log.warning("scheduler fired unknown trigger %s", trigger_id)
            return {"fired": False, "outcome": "unknown_trigger"}
        return self._fire(trigger, evidence)

    def check_conditions(self, trigger: Trigger,
                         evidence: dict[str, Any],
                         now: float | None = None) -> tuple[bool, str]:
        """Evaluate HA-style gates after a source match, before the action.

        Returns ``(True, "")`` when every gate passes, else ``(False,
        reason)``.  Never raises — a broken gate fails closed (skip).
        """
        now = now if now is not None else self._clock()
        try:
            for cond in trigger.conditions or []:
                ctype = cond.get("type")
                if ctype == CONDITION_TIME_WINDOW:
                    tz_name = cond.get("timezone")
                    if tz_name:
                        # Wall-clock in the condition's IANA zone, not
                        # the server's local time (pass #51).
                        from datetime import datetime as _dt
                        from zoneinfo import ZoneInfo

                        hhmm = _dt.fromtimestamp(
                            now, tz=ZoneInfo(str(tz_name))).strftime("%H:%M")
                    else:
                        hhmm = time.strftime("%H:%M", time.localtime(now))
                    after, before = cond["after"], cond["before"]
                    if after <= before:
                        inside = after <= hhmm < before
                    else:  # spans midnight
                        inside = hhmm >= after or hhmm < before
                    if not inside:
                        return False, (
                            f"time_window {after}–{before} "
                            f"(now {hhmm})")
                elif ctype == CONDITION_RATE:
                    window_start = now - float(cond["window_s"])
                    n = self.store.count_outcome(
                        trigger.id, OUTCOME_FIRED, window_start)
                    if n >= int(cond["max"]):
                        return False, (
                            f"rate {n}/{cond['max']} per "
                            f"{float(cond['window_s']):g}s")
                elif ctype == CONDITION_EVIDENCE:
                    want = cond.get("match") or {}
                    for key, expected in want.items():
                        if evidence.get(key) != expected:
                            return False, (
                                f"evidence mismatch on {key!r}")
        except Exception as exc:  # noqa: BLE001 - gates fail closed
            _log.warning("trigger %s condition check failed: %s",
                         trigger.id, exc)
            return False, f"condition error: {exc}"
        return True, ""

    def _would_skip(self, trigger: Trigger,
                    evidence: dict[str, Any]) -> bool:
        """True when execution would record a skip (disabled /
        cooldown / gate / single-mode busy / unknown action).
        Emission is skipped for those — the direct execute path
        records the skip exactly as before, no canonical job is
        minted for an event that will not fire."""
        now = self._clock()
        if not trigger.enabled:
            return True
        if (trigger.cooldown_s > 0 and trigger.last_fired
                and now - trigger.last_fired < trigger.cooldown_s):
            return True
        if _actions.ACTION_HANDLERS.get(trigger.action) is None:
            return True
        gate_ok, _ = self.check_conditions(trigger, evidence, now)
        if not gate_ok:
            return True
        if trigger.mode == MODE_SINGLE:
            lock = self._run_locks.get(trigger.id)
            if lock is not None and lock.locked():
                return True
        return False

    def _fire(self, trigger: Trigger,
              evidence: dict[str, Any]) -> dict[str, Any]:
        """Fire one matched trigger.

        Specialist decision here; firing truth canonical: a matched
        event emits a one-shot canonical wake-up job and is driven
        through canonical ``run_now(consume=True)`` (see module
        docstring). Schedule firings already arrive via a canonical
        job, owner override / disabled emission / would-skip events
        execute directly, and a claimed wake-up executes exactly
        once. Never raises for action failures.
        """
        evidence = dict(evidence or {})
        wakeup_key = evidence.pop("_wakeup_key", None)
        if wakeup_key:
            return self._execute_wakeup(trigger, evidence,
                                        str(wakeup_key))
        already_canonical = (
            evidence.get("via") == "scheduler"
            and trigger.source == SOURCE_SCHEDULE)
        if already_canonical or not self._emit_enabled(trigger,
                                                       evidence) \
                or self._would_skip(trigger, evidence):
            return self._fire_execute(trigger, evidence)
        # Bus-chain depth must survive the canonical lane thread:
        # contextvars do not cross run_now's dispatch, and without
        # this a trigger.fired cascade resets its depth guard at
        # every emission and loops past the cap.
        evidence.setdefault("_bus_depth", self._bus_depth_var.get())
        collector = self._batch_var.get()
        if collector is not None:
            dedupe_key, _det = self.dedupe_key_for(trigger.id, evidence)
            job_name = f"trigger-wakeup-batch:{collector['batch_key']}"
            if not self._register_wakeup(trigger, evidence,
                                         dedupe_key, job_name):
                self.store.record(
                    trigger.id, OUTCOME_SKIPPED,
                    {"reason": SKIP_DUPLICATE_WAKEUP, **evidence})
                return {"fired": False, "outcome": OUTCOME_SKIPPED,
                        "reason": SKIP_DUPLICATE_WAKEUP,
                        "dedupe_key": dedupe_key,
                        "emission": "canonical_wakeup"}
            placeholder: dict[str, Any] = {
                "fired": False, "outcome": "emitted",
                "dedupe_key": dedupe_key,
                "emission": "canonical_wakeup_batch"}
            with collector["lock"]:
                collector["items"].append({
                    "trigger": trigger, "evidence": dict(evidence),
                    "dedupe_key": dedupe_key,
                    "placeholder": placeholder})
            return placeholder
        try:
            emitted = self.emit_wakeup(trigger, evidence)
        except Exception as exc:  # noqa: BLE001 - recorded, not raised
            _record_failure(f"engine.emit_wakeup.{trigger.id}", exc)
            _log.exception("trigger %s wake-up emission failed",
                           trigger.id)
            self.store.record(
                trigger.id, OUTCOME_ERROR, dict(evidence),
                error=f"wakeup emission: {type(exc).__name__}: {exc}")
            self._learn(f"fire_{trigger.action}", False,
                        detail=f"errored: wakeup emission {exc}",
                        status="errored")
            return {"fired": False, "outcome": OUTCOME_ERROR,
                    "error": f"{type(exc).__name__}: {exc}",
                    "emission": "canonical_wakeup_failed"}
        if emitted.get("legacy_scheduler"):
            result = self._fire_execute(trigger, evidence)
            result["emission"] = "legacy_direct"
            return result
        if emitted.get("duplicate"):
            self.store.record(
                trigger.id, OUTCOME_SKIPPED,
                {"reason": SKIP_DUPLICATE_WAKEUP, **evidence})
            self._learn(f"fire_{trigger.action}", False,
                        detail="denied: duplicate wakeup dedupe key",
                        status="denied")
            return {"fired": False, "outcome": OUTCOME_SKIPPED,
                    "reason": SKIP_DUPLICATE_WAKEUP,
                    "dedupe_key": emitted["dedupe_key"],
                    "emission": "canonical_wakeup"}
        if not self._drive_wakeups:
            return {"fired": False, "outcome": "emitted",
                    "pending_wakeup": True,
                    "dedupe_key": emitted["dedupe_key"],
                    "canonical_job_id": emitted.get("job_id"),
                    "canonical_job_name": emitted["job_name"],
                    "emission": "canonical_wakeup"}
        sch = self._ensure_scheduler()
        try:
            sch.run_now(emitted.get("job_id") or emitted["job_name"],
                        consume=True)
        except Exception as exc:  # noqa: BLE001 - job stays due
            _record_failure(f"engine.drive_wakeup.{trigger.id}", exc)
            _log.exception("trigger %s wake-up drive failed; "
                           "canonical job remains due for tick",
                           trigger.id)
            return {"fired": False, "outcome": OUTCOME_ERROR,
                    "error": f"{type(exc).__name__}: {exc}",
                    "pending_wakeup": True,
                    "dedupe_key": emitted["dedupe_key"],
                    "canonical_job_id": emitted.get("job_id"),
                    "canonical_job_name": emitted["job_name"],
                    "emission": "canonical_wakeup"}
        result = self._wakeup_result(emitted["dedupe_key"])
        # Bound schedule_jobs growth: terminal wake-up rows are
        # removed; trigger_wakeups + trigger_history + schedule_runs
        # keep the record.
        if result is not None:
            with __import__("contextlib").suppress(Exception):
                sch.remove(emitted.get("job_id")
                           or emitted["job_name"])
            result.update(
                dedupe_key=emitted["dedupe_key"],
                canonical_job_id=emitted.get("job_id"),
                canonical_job_name=emitted["job_name"],
                emission="canonical_wakeup")
            return result
        return {"fired": False, "outcome": OUTCOME_ERROR,
                "error": "canonical wake-up did not execute",
                "pending_wakeup": True,
                "dedupe_key": emitted["dedupe_key"],
                "canonical_job_id": emitted.get("job_id"),
                "canonical_job_name": emitted["job_name"],
                "emission": "canonical_wakeup"}

    def _wakeup_result(self, dedupe_key: str) -> dict[str, Any] | None:
        """Terminal result from the ledger (brief wait for a
        concurrent canonical driver that claimed first)."""
        with self._wakeup_lock:
            cached = self._wakeup_results.pop(dedupe_key, None)
        if cached is not None:
            return cached
        for _ in range(50):
            row = self._wakeup_row(dedupe_key)
            if row is None:
                return None
            if row.get("state") in ("fired", "skipped", "error",
                                    "cancelled"):
                try:
                    return json.loads(row.get("result_json") or "{}")
                except (ValueError, TypeError):
                    return {"fired": row["state"] == "fired",
                            "outcome": row["state"]}
            if row.get("state") == "emitted":
                return None
            time.sleep(0.04)
        return None

    def _execute_wakeup(self, trigger: Trigger,
                        evidence: dict[str, Any],
                        dedupe_key: str) -> dict[str, Any]:
        """Claim a canonical wake-up exactly once, then execute."""
        row = self._claim_wakeup(dedupe_key)
        if row is None:
            self.store.record(
                trigger.id, OUTCOME_SKIPPED,
                {"reason": SKIP_DUPLICATE_WAKEUP, **evidence})
            self._learn(f"fire_{trigger.action}", False,
                        detail="denied: duplicate wakeup delivery",
                        status="denied")
            return {"fired": False, "outcome": OUTCOME_SKIPPED,
                    "reason": SKIP_DUPLICATE_WAKEUP,
                    "dedupe_key": dedupe_key,
                    "emission": "canonical_wakeup"}
        with self._wakeup_lock:
            exact = self._wakeup_evidence.pop(dedupe_key, None)
        if exact is not None:
            merged = {**exact, **{k: v for k, v in evidence.items()
                                  if k not in exact}}
        else:
            try:
                stored = json.loads(row.get("evidence_json") or "{}")
            except (ValueError, TypeError):
                stored = {}
            merged = {**stored, **evidence,
                      "via": "canonical_wakeup"}
        depth = merged.pop("_bus_depth", None)
        token = None
        if isinstance(depth, int) and depth > self._bus_depth_var.get():
            token = self._bus_depth_var.set(depth)
            self._bus_depth = depth
        try:
            result = self._fire_execute(trigger, merged)
        finally:
            if token is not None:
                self._bus_depth_var.reset(token)
                self._bus_depth = self._bus_depth_var.get()
        self._finish_wakeup(dedupe_key, result)
        return {**result, "dedupe_key": dedupe_key,
                "emission": "canonical_wakeup"}

    def _fire_execute(self, trigger: Trigger,
                      evidence: dict[str, Any]) -> dict[str, Any]:
        """Execute one firing: checks, gates, action, history.
        Never raises for action failures — they are logged (with
        the trigger id) and recorded; other triggers unaffected."""
        now = self._clock()
        if not trigger.enabled:
            self.store.record(trigger.id, OUTCOME_SKIPPED,
                              {"reason": SKIP_DISABLED, **evidence})
            _log.info("trigger %s skipped (disabled)", trigger.id)
            self._learn(f"fire_{trigger.action}", False,
                        detail="denied: trigger disabled",
                        status="denied")
            return {"fired": False, "outcome": OUTCOME_SKIPPED,
                    "reason": SKIP_DISABLED}
        if (trigger.cooldown_s > 0 and trigger.last_fired
                and now - trigger.last_fired < trigger.cooldown_s):
            self.store.record(trigger.id, OUTCOME_SKIPPED,
                              {"reason": SKIP_COOLDOWN,
                               "cooldown_s": trigger.cooldown_s, **evidence})
            self._learn(f"fire_{trigger.action}", False,
                        detail="denied: cooldown", status="denied")
            return {"fired": False, "outcome": OUTCOME_SKIPPED,
                    "reason": SKIP_COOLDOWN}
        gate_ok, gate_reason = self.check_conditions(trigger, evidence, now)
        if not gate_ok:
            self.store.record(trigger.id, OUTCOME_SKIPPED,
                              {"reason": SKIP_CONDITION,
                               "condition": gate_reason, **evidence})
            _log.info("trigger %s skipped (condition: %s)",
                      trigger.id, gate_reason)
            self._learn(f"fire_{trigger.action}", False,
                        detail=f"denied: condition {gate_reason}",
                        status="denied")
            return {"fired": False, "outcome": OUTCOME_SKIPPED,
                    "reason": SKIP_CONDITION, "detail": gate_reason}
        handler = _actions.ACTION_HANDLERS.get(trigger.action)
        if handler is None:  # pragma: no cover - validated at add time
            raise TriggerError(f"unknown action {trigger.action!r}")
        # concurrency mode: single skips while in flight, queued serializes
        with self._run_locks_guard:
            lock = self._run_locks.setdefault(trigger.id,
                                              threading.Lock())
        holding = False
        if trigger.mode == MODE_SINGLE:
            if not lock.acquire(blocking=False):
                self.store.record(
                    trigger.id, OUTCOME_SKIPPED,
                    {"reason": SKIP_ALREADY_RUNNING, **evidence})
                self._learn(f"fire_{trigger.action}", False,
                            detail="denied: already running (single)",
                            status="denied")
                return {"fired": False, "outcome": OUTCOME_SKIPPED,
                        "reason": SKIP_ALREADY_RUNNING}
            holding = True
        elif trigger.mode == MODE_QUEUED:
            lock.acquire()
            holding = True
        _started = time.perf_counter()
        _evidence_token = self._evidence_var.set(dict(evidence))
        self._current_evidence = dict(evidence)
        try:
            try:
                result = handler(trigger, self)
            except Exception as exc:  # noqa: BLE001 - engine resilience
                _record_failure(
                    f"engine.action.{trigger.action}.{trigger.id}", exc)
                _log.exception("trigger %s (%s) action %s failed",
                               trigger.id, trigger.name, trigger.action)
                self.store.record(trigger.id, OUTCOME_ERROR, dict(evidence),
                                  error=f"{type(exc).__name__}: {exc}")
                self._ledger("error", trigger,
                             f"{trigger.name} action {trigger.action} failed",
                             ok=False,
                             learned=f"{type(exc).__name__}: {exc}"[:200])
                self._learn(
                    f"fire_{trigger.action}", False,
                    detail=f"errored: {type(exc).__name__}: {exc}",
                    status="errored",
                    latency_ms=(time.perf_counter() - _started) * 1000)
                return {"fired": False, "outcome": OUTCOME_ERROR,
                        "error": f"{type(exc).__name__}: {exc}"}
        finally:
            self._evidence_var.reset(_evidence_token)
            if holding:
                lock.release()
        self.store.record(trigger.id, OUTCOME_FIRED,
                          {"evidence": dict(evidence),
                           "result": _jsonable(result)},
                          fired=True)
        _log.info("trigger %s (%s) fired action %s",
                  trigger.id, trigger.name, trigger.action)
        self._ledger("fired", trigger,
                     f"{trigger.name} fired action {trigger.action}",
                     metadata={"evidence": {k: v for k, v in evidence.items()
                                            if isinstance(v, (str, int, float,
                                                              bool))}})
        self._learn(f"fire_{trigger.action}", True,
                    detail=f"fired {trigger.source}->{trigger.action}",
                    latency_ms=(time.perf_counter() - _started) * 1000)
        _emit("trigger.fired", {
            "trigger_id": trigger.id,
            "name": trigger.name,
            "action": trigger.action,
            "evidence": dict(evidence),
        })
        return {"fired": True, "outcome": OUTCOME_FIRED, "result": result}

    # ── autonomy ledger ──────────────────────────────────────────────────
    def _ledger(self, kind: str, trigger: Trigger, summary: str, *,
                ok: bool = True, learned: str = "",
                metadata: dict[str, Any] | None = None) -> None:
        """Journal a trigger event into the unified autonomy ledger
        (best-effort).  The ledger answers "what has the automation been
        doing" across scheduler, missions, triggers, and the pulse."""
        try:
            from ..agents.autonomy_ledger import record_ledger

            record_ledger(self.db, "trigger", kind, trigger.id, summary,
                          ok=ok, learned=learned,
                          metadata={"trigger": trigger.name,
                                    "source": trigger.source,
                                    **(metadata or {})})
        except Exception:  # noqa: BLE001 - ledger never breaks firing
            _log.debug("trigger ledger write failed", exc_info=True)


def _jsonable(value: Any) -> Any:
    """Best-effort JSON-safe projection for history detail blobs."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return _cfg.truncate(str(value), _cfg.history_detail_max_chars())


# ── runtime integration ──────────────────────────────────────────────────

def attach(engine: TriggerEngine, context: Any) -> TriggerEngine:
    """Publish a live engine on the context for the message hook."""
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        extras[ENGINE_KEY] = engine
    else:  # exotic contexts without an extras dict
        setattr(context, ENGINE_KEY, engine)
    return engine


def resolve_engine(context: Any = None,
                   engine: "TriggerEngine | None" = None
                   ) -> "TriggerEngine | None":
    """The LIVE engine for a surface (chat/tool/CLI/API).

    Order: explicit ``engine`` → ``context.extras[ENGINE_KEY]`` (the
    boot-attached live engine, send_message bound) → ``context`` attr →
    a fresh engine over ``context.db``.  A fresh engine tries to bind a
    sender from ``context.extras["trigger_send_message"]`` /
    ``context.say`` so message-actions do not silently lose their send
    path on surfaces that build their own engine (the old CLI/API bug).
    Returns None when there is no context/db to build from.
    """
    if engine is not None:
        return engine
    if context is None:
        return None
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and extras.get(ENGINE_KEY) is not None:
        return extras[ENGINE_KEY]
    live = getattr(context, ENGINE_KEY, None)
    if live is not None:
        return live
    db = getattr(context, "db", None)
    if db is None:
        return None
    sender = None
    if isinstance(extras, dict):
        sender = extras.get("trigger_send_message") or extras.get("say")
    if sender is None:
        sender = getattr(context, "say", None)
    fresh = TriggerEngine(
        db, context,
        send_message=sender if callable(sender) else None)
    # Publish it so later surfaces in this process share one engine
    # (and its scheduler wiring) instead of each building a twin.
    attach(fresh, context)
    return fresh


def message_hook(context: Any, text: str, chat_key: str, *,
                 platform: str = "", sender: str = "") -> list[str]:
    """Entry point for the partner runtime's dispatch path.

    Returns the ids of triggers that fired (empty when no engine is
    attached — a no-op, never an error).  The runtime calls this with a
    lazy import so ``triggers`` stays out of its import graph.
    """
    engine = None
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        engine = extras.get(ENGINE_KEY)
    if engine is None:
        engine = getattr(context, ENGINE_KEY, None)
    if engine is None:
        return []
    return engine.on_message(text, chat_key, platform=platform, sender=sender)
