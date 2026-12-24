"""Autonomy tools — weakness management, presence, patterns.

Spine tools so the brain can inspect and manage the autonomous
nervous system through plain language:

* ``weakness_list`` — open weaknesses and proposals
* ``weakness_approve`` — owner approves a fix proposal
* ``weakness_dismiss`` — owner dismisses a weakness
* ``presence_sense`` — what the system knows right now
* ``interests`` — current interest model
* ``__presence_heartbeat__`` — scheduler-internal heartbeat (notice,
  prepare, surface). Registered via closure in ``register()``, NOT via
  the ``TOOLS`` dict: the registry calls fns with no ``context`` arg,
  and a ``context``-taking fn would fail with TypeError (the pre-existing
  ``presence_sense`` failure mode). See ``pulse``/``briefing``.
* ``__agency_shift__`` — scheduler-internal agency shift (observe →
  see what needs doing → do it → verify → follow through, no prompt).
  Same closure pattern. The shift's systems are built by the ONE
  agency composition root (``agency/wiring.compose_agency`` — the
  same root the interactive runtime boot uses), so a scheduled shift
  runs with the real gateway (resolved from ``context.extras``,
  where the runtime binds it), the live ``web_search``-backed
  opportunity hunter, and the research/wisdom/impossible organs
  joined to their initiative lifecycles. Per-system wiring state is
  reported in the shift result's ``composition`` readiness map.
  Scheduled shifts run under the durable policy: the persistent
  ``MandateStore`` and the persisted ``Policy`` allow-rules BOTH
  apply to scheduled shifts (loaded by the composition root); with
  no persisted rules, default-deny stands.
* ``__agent_modes_tick__`` — scheduler-internal agent-modes tick: one
  autonomous cycle for every chat running the autonomous mode.
  Same closure pattern. Reads the runtime's persistent ``AgentModes``
  from ``context.extras["agent_modes"]``; falls back to a default
  engine wired the same way (proactive bridge + a proposal sink
  filing into the workspace DB) when the runtime never booted one.
  Initiatives that need approval land in ``/proposals`` via the
  runtime's proposal sink — the tool itself never sends anything.
* ``__immune_sampler__`` — scheduler-internal immune sampler: one
  live process sample into the persisted adaptive baseline
  (immune/wiring.py), consulting the adaptive cancer gate. Same
  closure pattern. The monitor is shared per store path, so the
  sampler, ``/immune`` chat and ``nm immune`` all see one baseline.
  Reporting: the job is a routine tick (silent at the scheduler);
  the tool itself publishes real immune events (enforcement,
  incident close, baseline ready, tick error) via the Notifier —
  non-event ticks publish nothing.
* ``__failure_loop__`` — scheduler-internal cognition failure loop:
  cluster the recorded failures (TrajectoryStore over the workspace
  DB), build a sandbox-checked fix proposal per cluster, file the
  proposals as FailureKB notes. Same closure pattern. Routine job
  (silent at the scheduler); proposals never auto-apply.
* ``__orchestration__`` — scheduler-internal community orchestration
  tick (AA-18): heartbeat this device into the fleet session
  registry, route via the device Router, dispatch due scheduled
  group posts through the social gateway. Same closure pattern.
  Routine job (silent at the scheduler).
* ``__season_tick__`` — scheduler-internal games season tick
  (AA-16): roll every group with a season board into the current
  quarter and pay closed seasons' prizes through the group economy.
  Same closure pattern. Routine job (silent at the scheduler);
  the summary lands in the scheduler journal only.
* ``__daily_quiz_tick__`` — scheduler-internal daily group quiz
  tick: post today's question to every opted-in group whose quiz
  hour has come, closing yesterday's round first. Same closure
  pattern; the tool resolves the live gateway and hands the organ
  the adapters. Routine job (silent at the scheduler).
* ``__browser_fetch__`` — scheduler-internal rendered-browser fetch:
  one page through the Chromium engine with the minimal NET_BROWSER
  grant (the research fallback for pages web_fetch cannot render —
  the pipeline's grant-less call is refused by the deny-closed
  registry, this one carries the grant). Same closure pattern.
* ``__group_backup_tick__`` — scheduler-internal group backup tick
  (§9.8): back up every group whose backup cadence is due.
  Same closure pattern. Routine job (silent at the scheduler);
  each run journals to its group's audit log.
* ``__arena_tick__`` — scheduler-internal living-world arena
  tick (wave 28): known-tenant enumeration, fair batching with
  persisted rotation, exactly-once slot ledger, ledger-delivered
  notify (``arena.binding.run_arena_tick_tool``). Same closure
  pattern. Routine and silent when nothing happened.
* ``__group_roster_diff_tick__`` — scheduler-internal roster-diff
  tick (§9.1): diff every claimed group whose roster cadence is
  due against its live member list. Same closure pattern; the
  tool resolves the live gateway and hands the organ the
  adapters.
"""

from __future__ import annotations
from ..core.policy import Capability

from typing import Any


def _db(context: Any) -> Any:
    from ..storage.db import Database
    ws = getattr(getattr(context, "settings", None), "workspace_dir", ".")
    return Database(ws or ".")


def weakness_list(context: Any) -> dict[str, Any]:
    """List open weaknesses and fix proposals."""
    from ..autonomy.weakness import open_weaknesses
    db = _db(context)
    items = open_weaknesses(db)
    if not items:
        return {"ok": True, "weaknesses": [],
                "note": "no open weaknesses — the system is healthy"}
    return {"ok": True, "weaknesses": items}


def weakness_approve(context: Any, weakness_id: str) -> dict[str, Any]:
    """Approve a weakness fix proposal (owner only).

    Delegates to the weakness approve seam: approval records a
    proposal from evidence when none exists and enqueues an
    upgrade-queue ticket, so approval actually starts the sandbox
    build/test it promises instead of flipping a status nobody
    consumes."""
    from ..autonomy.weakness import weakness_approve as _approve_seam
    db = _db(context)
    return _approve_seam(db, weakness_id, context=context)


def weakness_dismiss(context: Any, weakness_id: str) -> dict[str, Any]:
    """Dismiss a weakness (owner only)."""
    from ..autonomy.weakness import ensure_schema
    db = _db(context)
    ensure_schema(db)
    cur = db.execute(
        "UPDATE weaknesses SET status = 'dismissed' WHERE id = ?",
        (weakness_id,))
    try:
        db.commit()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": bool(cur.rowcount)}


def presence_sense(context: Any) -> dict[str, Any]:
    """What the system knows right now: time, windows, interests, health."""
    from ..autonomy.presence import sense
    db = _db(context)
    return {"ok": True, "presence": sense(db)}


def interests(context: Any, limit: int = 10) -> dict[str, Any]:
    """Current interest model — what the owner cares about, with decay."""
    from ..autonomy.patterns import current_interests, rising_interests
    db = _db(context)
    return {
        "ok": True,
        "interests": current_interests(db, limit=limit),
        "rising": rising_interests(db),
    }


def _show_pulse_sections(context: Any) -> list[dict[str, Any]]:
    """The morning pulse as show segments: the latest STORED briefing's
    sections (read-only — the tick never re-renders or re-sends a
    briefing). The explore-trends section is skipped here because the
    research reader covers the same claims fresher. Empty when no
    briefing has ever been stored. Never raises.
    """
    try:
        from ..agents.morning_briefing import latest_briefing
    except Exception:  # noqa: BLE001 - no briefing module, no pulse
        return []
    try:
        briefing = latest_briefing(context)
    except Exception:  # noqa: BLE001 - unreadable briefing, no pulse
        return []
    if not briefing:
        return []
    out: list[dict[str, Any]] = []
    for section in (briefing.get("sections") or []):
        if not isinstance(section, dict):
            continue
        if str(section.get("name") or "") == "explore_trends":
            continue
        lines = [str(line) for line in (section.get("lines") or [])
                 if str(line).strip()]
        if not lines:
            continue
        title = str(section.get("title") or section.get("name")
                    or "Briefing")
        out.append({"title": title,
                    "text": f"{title}: " + " ".join(lines)})
        if len(out) >= 8:
            break
    return out


def _show_research_sections(context: Any) -> list[dict[str, Any]]:
    """Fresh exploration claims as show segments — the same read the
    briefing's ExploreTrendsProvider performs (shared explore store,
    CLAIM_TREND, standing fresh, observed in the last 24h). Empty
    when the field is quiet. Never raises.
    """
    try:
        from ..agents.morning_briefing import _explore_claim_line
        from ..media.explore import default_explore_store
        from ..media.explore.trends import CLAIM_TREND, current_claims
    except Exception:  # noqa: BLE001 - no explore store, no research
        return []
    try:
        import time as _time

        store = default_explore_store()
        db = getattr(context, "db", None)
        if db is not None:
            from ..storage.kv import KVStore

            store.bind_store(KVStore(db))
        now = _time.time()
        fresh = [c for c in current_claims(store, now=now)
                 if c.get("kind") == CLAIM_TREND
                 and c.get("standing") == "fresh"
                 and float(c.get("observed_at") or 0) >= now - 86400.0]
        return [{"title": "Research",
                 "text": _explore_claim_line(claim)}
                for claim in fresh[:3]]
    except Exception:  # noqa: BLE001 - unreadable claims, no research
        return []


TOOLS = {
    "weakness_list": {
        "fn": weakness_list,
        "description": "List open system weaknesses and fix proposals.",
        "capabilities": {"db.read"},
    },
    "weakness_approve": {
        "fn": weakness_approve,
        "description": "Approve a weakness fix proposal by id. Owner only.",
        "capabilities": {"sys.config"},
        "args": {"weakness_id": "the weakness id"},
    },
    "weakness_dismiss": {
        "fn": weakness_dismiss,
        "description": "Dismiss a weakness by id. Owner only.",
        "capabilities": {"sys.config"},
        "args": {"weakness_id": "the weakness id"},
    },
    "presence_sense": {
        "fn": presence_sense,
        "description": "What the system knows right now: time, predicted "
                       "active windows, interests, open weaknesses.",
        "capabilities": {"sys.config"},
    },
    "interests": {
        "fn": interests,
        "description": "The owner's interest model — topics with "
                       "time-decayed scores, plus rising interests.",
        "capabilities": {"sys.config"},
    },
}


def _gradient_for_shift(db: Any) -> Any:
    """Permission gradient for a SCHEDULED shift.

    Loads the DURABLE policy allow-rules from ``db`` (see
    ``Policy.save_rules`` / ``Policy.load_rules``), so a scheduled
    shift runs under the SAME authority as interactive use — not a
    weaker default-deny shadow. Missing/empty table = no persisted
    rules = default-deny stands (never a widened grant).

    The implementation lives in the ONE composition root
    (``agency/wiring.durable_permission_gradient``); this name is
    kept as the shift tool's historical entry point.
    """
    from ..agency.wiring import durable_permission_gradient

    return durable_permission_gradient(db)


def register(registry: Any) -> None:
    _AUTONOMY_CAPS: dict[str, tuple[str, bool]] = {
        # name -> (capability, confirm). Owner-only tools get a real
        # capability; destructive approvals get confirm=True.
        "weakness_list": (Capability.DB_READ, False),
        "weakness_approve": (Capability.SYS_CONFIG, True),
        "weakness_dismiss": (Capability.SYS_CONFIG, True),
        "presence_sense": (Capability.MEM_READ, False),
        "interests": (Capability.MEM_READ, False),
    }
    for name, spec in TOOLS.items():
        _cap, _confirm = _AUTONOMY_CAPS.get(name, (Capability.SYS_CONFIG, False))
        registry.register(
            name,
            spec["fn"],
            description=spec["description"],
            capability=_cap,
            confirm=_confirm,
            result_protocol="dict_ok",
        )
    # Scheduler-internal heartbeat tool. The ``presence-heartbeat`` job is
    # stored with payload_kind="tool" and payload
    # {"tool": "__presence_heartbeat__"}, so the tool MUST exist in the
    # tool registry — without it the job failed with "unknown tool"
    # every 30 min (the register_action seam that once masked this
    # was retired wave 16). Closure over ``registry.context``: ``registry.call``
    # passes no ``context`` arg, so a ``context``-taking fn (the ``TOOLS``
    # dict pattern) would fail with TypeError. Same pattern as
    # ``pulse``/``briefing``. Uses the canonical ``workspace_db`` (not
    # ``Database(workspace_dir)``) so the heartbeat shares one state
    # store with the rest of autonomy.
    _context = registry.context

    @registry.register(
        "__presence_heartbeat__",
        description="Run the slow presence heartbeat: notice rising "
        "interests, prepare surfaces, surface one due item. "
        "Scheduler-internal; runs every ~30 min.",
        capability=Capability.MEM_READ,
        result_protocol="dict_ok",
    )
    def _presence_heartbeat_tool() -> dict[str, Any]:
        from ..autonomy.idle import workspace_db
        from ..autonomy.presence import (
            deliver_pending_surfaces, heartbeat)

        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", None) or "."
        db = workspace_db(ws)
        beat = heartbeat(db, context=_context)
        delivery = deliver_pending_surfaces(db, context=_context)
        return {"ok": True, "heartbeat": beat, "delivery": delivery}

    @registry.register(
        "__impossible_digest_tick__",
        description="Run one Impossible-class reader digest tick: read real "
                    "sources across physics/chemistry/biology, digest them "
                    "into the Library, shelve for the brain. "
                    "Scheduler-internal; runs every ~6h.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _impossible_digest_tick_tool() -> dict[str, Any]:
        from pathlib import Path

        from ..agents.kg import KnowledgeGraph
        from ..autonomy.idle import workspace_db
        from ..impossible import prior_art as _prior_art
        from ..impossible.attempt import AttemptQueue
        from ..impossible.digest import digest_tick
        from ..impossible.ledger import HonestyLedger
        from ..impossible.library import shelve_digestion
        from ..impossible.sources import digest_sources

        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", None) or "."
        base = Path(ws) / "data"
        # Canonical workspace DB, migrated so the KG tables exist; the
        # Library lives in the graph, retrievable by the brain.
        db = workspace_db(ws)
        db.migrate()
        graph = KnowledgeGraph(db)
        imp_ledger = HonestyLedger(base / "impossible_ledger.json")
        imp_queue = AttemptQueue(base / "impossible_queue.json")

        def _shelve_fn(*, claim_id, problem, digest_result, domain=None):
            return shelve_digestion(graph, claim_id=claim_id,
                                    problem=problem,
                                    digest_result=digest_result,
                                    domain=domain)

        tick = digest_tick(queue=imp_queue, ledger=imp_ledger,
                           prior_art_fn=_prior_art.prior_art,
                           digestion_fn=digest_sources,
                           shelve_fn=_shelve_fn)
        return {"ok": True, "tick": tick}

    @registry.register(
        "__learn_due_tick__",
        description="Run one learn due-reminder tick: count FSRS "
        "flashcards due in the mistake notebook and, when any are "
        "due, nudge the owner via the Notifier. Scheduler-internal; "
        "runs daily 08:00 local. Routine and silent — nothing due "
        "publishes nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _learn_due_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..learn.jobs import run_learn_due_tick_once

        try:
            return run_learn_due_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"learn due tick failed: {exc}"}

    @registry.register(
        "__legacy_watch_tick__",
        description="Run one legacy dead-man's-watch tick: when the "
        "owner has been silent past the watch window, nudge the owner "
        "once per overdue episode via the Notifier. Scheduler-"
        "internal; runs daily 09:00 local. Routine and silent — "
        "within window publishes nothing. Never contacts the "
        "executor and never releases the sealed body (that needs the "
        "owner's vault key; no key escrow exists).",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _legacy_watch_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..legacy.jobs import run_legacy_watch_tick_once

        try:
            return run_legacy_watch_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"legacy watch tick failed: {exc}"}

    @registry.register(
        "__agency_shift__",
        description="Run one agency worker shift: observe every system, "
        "fire proactive triggers, work them through the rotation, "
        "verify. Scheduler-internal; runs every ~30 min.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _agency_shift_tool() -> dict[str, Any]:
        # The shift's systems come from the ONE composition root
        # (agency/wiring.compose_agency — the same root the
        # interactive runtime boot uses): real organs constructed
        # there and INJECTED into the L0 agency layer (the agency
        # layer itself never imports organs — ARCHITECTURE.md §1
        # layering). Composition is best-effort per organ: a missing
        # organ yields an organ-less adapter (empty observations,
        # refused actions) plus a concrete readiness entry, never a
        # crash and never a silent degraded twin.
        from ..agency.systems import ActiveSystems
        from ..agency.wiring import compose_agency, run_scheduled_expansion
        from ..autonomy.idle import workspace_db

        def _try(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001 - expansion is best-effort
                return None

        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", None) or "."
        db = workspace_db(ws)
        comp = compose_agency(_context, db=db)
        settings = getattr(_context, "settings", None)
        systems = ActiveSystems(
            db=db, adapters=comp["adapters"], authority=comp["authority"],
            research_organ=comp["research_organ"],
            wisdom_organ=comp["wisdom_organ"],
            impossible=comp["impossible"], settings=settings)
        seed = getattr(systems, "seed_initiatives", None)
        if callable(seed):
            seed()
        # SEPARATE allowances: the old shared 22 was consumed by the
        # core standing initiatives and expansion always got 0.
        import inspect as _inspect
        if "max_turns" in _inspect.signature(
                systems.work_shift).parameters:
            shift = systems.work_shift(
                max_turns=ActiveSystems.core_shift_allowance(settings))
        else:
            shift = systems.work_shift()
        expansion = _try(
            lambda: run_scheduled_expansion(
                db, authority=comp["authority"],
                organs=comp.get("expansion_organs"),
                settings=settings,
                max_turns=ActiveSystems.expansion_shift_allowance(
                    settings)))
        try:
            from ..autonomy.why import emit_why
            emit_why(_context, "agency-shift",
                     evidence={
                         "core_turns": (shift.get("cycle")
                                        or {}).get("turns"),
                         "expansion_turns": (expansion or {}).get(
                             "turns")},
                     did="ran one agency shift (core + expansion)",
                     happened=f"triggers={shift.get('triggers_fired')}"
                              f" expansion_ran="
                              f"{(expansion or {}).get('ran')}")
        except Exception:  # noqa: BLE001 - why never breaks a shift
            pass
        return {"ok": True, "shift": shift, "expansion": expansion,
                "composition": comp["readiness"]}

    @registry.register(
        "__agent_modes_tick__",
        description="Run one autonomous-modes tick: every chat with the "
        "autonomous mode gets one self-initiation cycle (sources propose "
        "initiatives; ones needing approval land in /proposals). "
        "Scheduler-internal; runs every ~30 min.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _agent_modes_tick_tool() -> dict[str, Any]:
        # The runtime's persistent engine (context.extras["agent_modes"])
        # — it owns the registered sources, the proposal sink, and the
        # pending initiatives.  Fallback: a default engine wired the
        # same way the runtime boot wires its own (proactive bridge +
        # a proposal sink filing into the workspace DB), so it still
        # ticks chats whose mode set (in the settings-resolved store)
        # includes autonomous — a bare engine would tick nothing.
        from ..agents.modes import (
            AgentModes,
            _home_from_settings,
            file_initiative_proposal,
            with_production_sources,
        )
        from ..autonomy.idle import workspace_db

        modes = None
        try:
            modes = (_context.extras or {}).get("agent_modes")
        except Exception:  # noqa: BLE001 - extras are best-effort
            modes = None
        if modes is None:
            try:
                ws = getattr(getattr(_context, "settings", None),
                             "workspace_dir", None) or "."
                db = workspace_db(ws)
                # The home is the settings home, NOT the workspace
                # dir (``<home>/workspace``): the engine must learn
                # into the same <home>/data store the boot uses.
                modes = with_production_sources(
                    AgentModes(),
                    proposal_sink=lambda init, spec, ctx: (
                        file_initiative_proposal(db, init, spec, ctx)),
                    home=_home_from_settings(
                        getattr(_context, "settings", None)))
            except Exception as exc:  # noqa: BLE001 - never crash the tick
                return {"ok": False, "error": f"no agent modes: {exc}"}
        try:
            out = modes.tick_all({})
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False, "error": f"agent modes tick failed: {exc}"}
        total = sum(len(v) for v in out.values())
        proposed = sum(1 for v in out.values() for i in v
                       if i.status == "proposed")
        done = sum(1 for v in out.values() for i in v
                   if i.status == "done")
        return {"ok": True, "chats": sorted(out),
                "initiatives": total, "done": done, "proposed": proposed}

    @registry.register(
        "__immune_sampler__",
        description="Collect one live process sample into the immune "
        "adaptive baseline: persisted, recency-windowed, and "
        "quarantined (never learned) while an incident is active. "
        "Consults the adaptive cancer gate on each sample. "
        "Scheduler-internal; runs every ~1 min.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _immune_sampler_tool() -> dict[str, Any]:
        # The shared monitor resolves its store from the same
        # settings the runtime uses, so the sampler, /immune status
        # and `nm immune` all read ONE baseline. The tick itself
        # never raises (a failed collect is an honest no-sample).
        from ..immune import wiring

        monitor = wiring.shared_monitor(wiring.default_store_path(_context))
        try:
            result = monitor.tick()
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            result = {"ok": False,
                      "error": f"immune sampler tick failed: {exc}"}
        # Reporting contract (Pass 3): the sampler job is a routine
        # tick, so the scheduler's generic per-run alert stays silent
        # for it — real immune events are published HERE, by the
        # immune system itself, exactly once per event (an
        # enforcement, a fever/incident/baseline-ready announcement,
        # a tick error). Non-events — no live sample on this
        # platform, a routine learned sample, a quarantine under an
        # already-announced incident — publish NOTHING. The tick
        # result still returns to the scheduler, which records it as
        # the job's last_result and in the run ledger: silence is a
        # chat-surface rule, not deleted evidence.
        try:
            event = wiring.summarize_tick_event(
                result, monitor.drain_announcements())
            if event is not None:
                from ..agents.alert_templates import immune_event_doc
                from ..agents.notifier import Notifier
                from ..social.chat.present import body_text

                # Pass 7 alert discipline: the event carries its
                # alert-policy classification (subject + hints); the
                # ONE policy in agents/alert_policy decides whether
                # this pages, digests, or logs silently.  Enforcement
                # itself already happened in the tick — only the
                # paging is tiered, never the response.
                # Formatting F5: the same event also publishes as a
                # presentation Doc (its structured facts as labeled
                # rows) under the exact historical kind + title, so
                # the policy sees identical inputs.
                doc = immune_event_doc(event)
                Notifier(_context).publish(
                    "immune", event["title"], body_text(doc),
                    critical=bool(event.get("critical")),
                    alert_subject=str(event.get("subject") or ""),
                    alert_hints=event.get("hints"),
                    doc=doc)
        except Exception:  # noqa: BLE001 - reporting never breaks the tick
            pass
        # Organ-bus emission (AA-42): an enforcement is a contained
        # threat — persist it as an immune event on the cross-organ
        # bus (dst "brain", like research/wisdom's decision-relevant
        # events) so other organs can react to it, not only the
        # owner's notification feed. Best-effort, like all reporting
        # here: a bus failure never breaks the tick.
        try:
            if result.get("enforced"):
                from .. import organs as _organs
                from ..immune.events import emit_immune_event

                def _bus_sink(kind: str, payload: dict) -> None:
                    bus_db = getattr(_context, "db", None) or _db(_context)
                    _organs.emit(bus_db, "immune", "brain", kind, payload)

                emit_immune_event(_bus_sink, "threat_detected", {
                    "source": "immune-sampler",
                    "sample": result.get("sample") or {},
                    "reason": result.get("reason") or "",
                })
                emit_immune_event(_bus_sink, "threat_contained", {
                    "source": "immune-sampler",
                    "action": "adaptive gate enforced — incident opened, "
                              "sample quarantined",
                    "reason": result.get("reason") or "",
                })
        except Exception:  # noqa: BLE001 - reporting never breaks the tick
            pass
        return result

    @registry.register(
        "__failure_loop__",
        description="Run one cognition failure-loop pass: cluster the "
        "recorded failures, build a gated fix proposal per cluster, "
        "sandbox-check each, and file the proposals as FailureKB "
        "notes. Proposals never auto-apply — approval stays the "
        "owner's. Scheduler-internal; runs every ~1h.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _failure_loop_tool() -> dict[str, Any]:
        # The loop reads the SAME DB the router's learning attachment
        # records trajectories into: agents/context wires
        # attach_learning(router, db=context.db) with the very object
        # the tool registry's context carries as .db — so the clusters
        # are the system's real recorded failures, not a side store.
        from ..cognition.failure_loop import run_failure_loop_once

        try:
            db = getattr(_context, "db", None) or _db(_context)
            return run_failure_loop_once(db)
        except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
            return {"ok": False,
                    "error": f"failure loop pass failed: {exc}"}

    @registry.register(
        "__wal_checkpoint__",
        description="Run one WAL maintenance pass on the workspace DB: "
        "PASSIVE checkpoint first (never blocks — a reader holding a "
        "snapshot reports busy at once), TRUNCATE only when nothing "
        "pins the log, rewinding the -wal file to zero bytes. The WAL "
        "otherwise grows to its 64MB cap while long reads hold "
        "snapshots, and every new connection pays the walk. "
        "Scheduler-internal; runs every ~1h. Routine and silent.",
        capability=Capability.DB_ADMIN,
        result_protocol="dict_ok",
    )
    def _wal_checkpoint_tool() -> dict[str, Any]:
        try:
            db = getattr(_context, "db", None) or _db(_context)
            report = db.checkpoint_maintenance()
            return {"ok": True, **report}
        except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
            return {"ok": False,
                    "error": f"wal checkpoint pass failed: {exc}"}

    @registry.register(
        "__browser_fetch__",
        description="Fetch one page through the rendered browser "
        "engine and return its text. Scheduler-internal; the research "
        "fallback for pages web_fetch cannot render (JS-heavy or "
        "bot-gated): the research pipeline's _browser_fetch_fallback "
        "calls the browser tool with NO grant, which the deny-closed "
        "registry refuses — this tool is the same open/wait/text/close "
        "sequence WITH the minimal NET_BROWSER grant, so the agent can "
        "actually drive a browser when a task needs one. Args: url, "
        "max_chars (default 6000).",
        capability=Capability.NET_BROWSER,
        result_protocol="dict_ok",
    )
    def _browser_fetch_tool(url: str = "",
                            max_chars: int = 6000) -> dict[str, Any]:
        from ..core.policy import CapabilitySet

        if not (url or "").strip():
            return {"ok": False, "error": "url required"}
        # The minimal grant, passed explicitly: a bare registry.call
        # (capabilities=None) gets CapabilitySet.none() under the
        # deny-closed default and is refused — that is exactly why
        # the research loop's grant-less fallback could never fire.
        grant = CapabilitySet.of(Capability.NET_BROWSER)
        try:
            outcome = registry.call(
                "browser", actor="system", capabilities=grant,
                action="open", url=url, engine="rendered",
                session="research")
            if not outcome.ok:
                return {"ok": False, "url": url,
                        "error": str(getattr(
                            getattr(outcome, "error", None), "message",
                            outcome.error) or "")[:300]}
            # wait failing is fine — the page may already be settled
            registry.call(
                "browser", actor="system", capabilities=grant,
                action="wait", engine="rendered", session="research",
                timeout=10000)
            outcome = registry.call(
                "browser", actor="system", capabilities=grant,
                action="text", engine="rendered", session="research",
                max_chars=max_chars)
            if not outcome.ok:
                return {"ok": False, "url": url,
                        "error": str(getattr(
                            getattr(outcome, "error", None), "message",
                            outcome.error) or "")[:300]}
            value = outcome.value
            text = str(value.get("text", ""))[:max_chars] \
                if isinstance(value, dict) else ""
            return {"ok": True, "url": url, "text": text}
        except Exception as exc:  # noqa: BLE001 - one bad fetch never kills the job
            return {"ok": False, "url": url,
                    "error": f"browser fetch failed: {exc}"[:300]}
        finally:
            try:
                registry.call(
                    "browser", actor="system", capabilities=grant,
                    action="close", engine="rendered",
                    session="research")
            except Exception:  # noqa: BLE001 - close is best-effort
                pass

    @registry.register(
        "__living_learning__",
        description="Run one living-learning pass: grade Devon's own "
        "action outcomes (commands, missions, tools) from the "
        "journal, extract persisted lessons, report weak/failing/"
        "strong slices. Scheduler-internal; runs every ~1h. Routine "
        "and silent — lessons feed brain dispatch policy and the "
        "brain's context digest.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _living_learning_tool() -> dict[str, Any]:
        from ..cognition.living_learning import run_learning_pass

        try:
            db = getattr(_context, "db", None) or _db(_context)
            return {"ok": True, **run_learning_pass(db)}
        except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
            return {"ok": False,
                    "error": f"living learning pass failed: {exc}"}

    @registry.register(
        "__learn_tick__",
        description="Run one open-ended universal-learning pass: pick "
        "the next capability area (module interests, then the "
        "research frontier), research it on the web, extract "
        "techniques, verify each one by running it, and record only "
        "the skills that run. Scheduler-internal; runs every ~1h. "
        "Routine and silent — learned skills feed the "
        "living-learning spine (journal + strategies) and the "
        "brain's digest.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _learn_tick_tool() -> dict[str, Any]:
        from ..learning.tick import run_learning_tick

        try:
            db = getattr(_context, "db", None) or _db(_context)
            return {**run_learning_tick(db)}
        except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
            return {"ok": False,
                    "error": f"universal learning tick failed: {exc}"}

    @registry.register(
        "living_learning",
        description="Devon's living-learning organ: graded outcomes "
        "of her own actions and the lessons extracted from them. "
        "action=lessons (latest lesson per slice), action=grades "
        "(every slice graded), action=digest (the compact digest "
        "the brain reads), action=pass (run one extraction pass now).",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _living_learning(action: str = "lessons") -> dict[str, Any]:
        from ..cognition.living_learning import (
            digest_for_brain,
            grade_slices,
            lessons,
            run_learning_pass,
        )

        db = getattr(_context, "db", None) or _db(_context)
        if action == "grades":
            return {"ok": True, "grades": grade_slices(db)}
        if action == "digest":
            return {"ok": True, "digest": digest_for_brain(db)}
        if action == "pass":
            return {"ok": True, **run_learning_pass(db)}
        return {"ok": True, "lessons": lessons(db)}

    @registry.register(
        "__calibration_loop__",
        description="Run one calibration -> abstention -> learning-"
        "targets pass: replay trajectory rows into a fresh "
        "calibration store, rank learning targets and file the worst "
        "as model weaknesses, and persist per-slice abstention "
        "thresholds that move with measured overconfidence. "
        "Scheduler-internal; runs every ~1h. Routine and silent — "
        "thresholds are advisory values the abstention gate reads, "
        "targets surface in the weakness ledger; nothing auto-applies.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _calibration_loop_tool() -> dict[str, Any]:
        # The loop reads the SAME DB the router's learning attachment
        # records trajectories into: agents/context wires
        # attach_learning(router, db=context.db) with the very object
        # the tool registry's context carries as .db — so the replay
        # is the system's real recorded outcomes, not a side store.
        # The ranking call lives here (L5), not in the L3 loop
        # module: cognition must not import the autonomy organ.
        from ..autonomy.model_weakness import (
            learning_targets,
            record_model_weakness,
        )
        from ..cognition.calibration_loop import run_calibration_loop_once

        try:
            db = getattr(_context, "db", None) or _db(_context)
            result = run_calibration_loop_once(db)
            targets = learning_targets(result["store"])
            filed: list[str] = []
            errors = 0
            for target in targets:
                try:
                    filed.append(str(record_model_weakness(
                        db, task=target["task"], model=target["model"],
                        evidence=dict(target))))
                except Exception:  # noqa: BLE001 - one bad filing never kills the tick
                    errors += 1
            result["targets"] = targets
            result["weaknesses_filed"] = filed
            result["weakness_errors"] = errors
            # The rebuilt store is the tool's working object, not a
            # reportable value — the scheduler renders the result for
            # the owner, so it leaves the dict here.
            result.pop("store", None)
            return result
        except Exception as exc:  # noqa: BLE001 - one bad pass never kills the job
            return {"ok": False,
                    "error": f"calibration loop pass failed: {exc}"}

    @registry.register(
        "__season_tick__",
        description="Run one games season tick (AA-16): roll every "
        "group with a season board into the current quarter and pay "
        "closed seasons' prizes (ranks 1-3) through the group "
        "economy. Scheduler-internal; runs every ~1h.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _season_tick_tool() -> dict[str, Any]:
        from ..games.tournaments_seasons import run_season_tick_once

        try:
            return run_season_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"season tick failed: {exc}"}

    @registry.register(
        "__daily_quiz_tick__",
        description="Run one daily-quiz tick (group games): post "
        "today's question to every opted-in group whose quiz hour "
        "has come, closing yesterday's open round first and folding "
        "its points into the group's season board. Scheduler-"
        "internal; runs every ~1h. Routine and silent — a group "
        "with no due question posts nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _daily_quiz_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import resolve_gateway
        from ..games.daily_quiz import run_daily_quiz_tick_once

        try:
            gateway = resolve_gateway(_context)
            adapters = list(
                (getattr(gateway, "adapters", None) or {}).items()
            ) if gateway is not None else []
            return run_daily_quiz_tick_once(
                context=_context, adapters=adapters)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"daily quiz tick failed: {exc}"}

    @registry.register(
        "__invented_game_challenge__",
        description="Run one invented-game challenge tick: open a "
        "table for an invented game (rotating by day, inventing one "
        "when the shelf is empty) in every game-active group and "
        "post it. Scheduler-internal; runs daily.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _invented_game_challenge_tool() -> dict[str, Any]:
        from ..games.jobs import run_invented_game_challenge_once

        try:
            return run_invented_game_challenge_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"invented game challenge failed: {exc}"}

    @registry.register(
        "__themed_group_digest_tick__",
        description="Run one themed-group digest tick: every themed "
        "community group with at least 5 posts in the last 6h and no "
        "digest published in that window gets its digest rendered and "
        "posted into the group feed as Devon, then watermarked. "
        "Scheduler-internal; runs every 6h. Routine and silent — a "
        "run with nothing busy posts nothing, and quiet hours hold "
        "the digest for the next tick.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _themed_group_digest_tick_tool() -> dict[str, Any]:
        from ..community.groups import run_themed_group_digest_tick_once

        try:
            return run_themed_group_digest_tick_once()
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"themed group digest tick failed: {exc}"}

    @registry.register(
        "__party_tick__",
        description="Run one party tick: start every party whose "
        "starts_at is due, and post last-night recap cards for "
        "parties ended in the last 36h that have not had a recap "
        "posted yet. Scheduler-internal; runs every 5m. Routine and "
        "silent — a run with nothing due starts and posts nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _party_tick_tool() -> dict[str, Any]:
        from ..community.party_jobs import run_party_tick_once

        try:
            return run_party_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False, "error": f"party tick failed: {exc}"}

    @registry.register(
        "party",
        description="Party actions over the real PartyManager for a "
        "group (group_id is a platform:chat_id key): start the "
        "due/live party and play its first track, request a track "
        "(member, title, optional priority), advance to the next "
        "track, or return the last-night recap card. Group-scoped; "
        "queues never cross groups.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _party_tool(group_id: str = "", action: str = "",
                    **kwargs: Any) -> dict[str, Any]:
        from ..community.party_jobs import party_tool_call

        try:
            return party_tool_call(_context, group_id, action, **kwargs)
        except Exception as exc:  # noqa: BLE001 - a tool never raises
            return {"ok": False, "error": f"party tool failed: {exc}"}

    @registry.register(
        "__devon_fm_tick__",
        description="Run one Devon FM tick: if a configured slot is "
        "due and has not played yet, capture a Radio.Garden live "
        "sample for the configured seed and deliver it to the "
        "configured group/chat. Scheduler-internal; runs every 5m. "
        "Routine and silent — no config, no due slot, or an "
        "already-played slot plays nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _devon_fm_tick_tool() -> dict[str, Any]:
        from ..community.devon_fm import run_devon_fm_tick_once

        try:
            return run_devon_fm_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"devon fm tick failed: {exc}"}

    @registry.register(
        "__group_backup_tick__",
        description="Run one group backup tick (§9.8): back up "
        "every group whose backup cadence is due (daily/weekly at "
        "its configured hour). Scheduler-internal; runs every ~1h. "
        "Routine and silent — each run journals to its group's "
        "audit log and never posts anywhere.",
        capability=Capability.SYS_BACKUP,
        result_protocol="dict_ok",
    )
    def _group_backup_tick_tool() -> dict[str, Any]:
        from ..social.chat.group_backup import (
            run_group_backup_tick_once,
        )

        try:
            return run_group_backup_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"group backup tick failed: {exc}"}

    @registry.register(
        "__group_roster_diff_tick__",
        description="Run one group roster-diff tick (§9.1): diff "
        "every claimed group whose roster cadence is due against "
        "its live member list (userbot; Bot API probe fallback). "
        "Scheduler-internal; runs every ~1h. Routine and silent — "
        "each run journals to its group's audit log and never "
        "posts anywhere.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _group_roster_diff_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import resolve_gateway
        from ..social.chat.group_roster_diff import (
            run_roster_diff_tick_once,
        )

        try:
            gateway = resolve_gateway(_context)
            adapters = list(
                (getattr(gateway, "adapters", None) or {}).items()
            ) if gateway is not None else []
            return run_roster_diff_tick_once(
                context=_context, adapters=adapters)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"group roster diff tick failed: {exc}"}

    @registry.register(
        "__group_rhythm_tick__",
        description="Run one group rhythm tick (owner reports "
        "2026-11-16): run the rhythm + estate cycle for every "
        "claimed group and post due announcements — richest-"
        "balance records, district events, the weekly gift "
        "proposal — on their own clock, no message required. "
        "Bot-first: an owner-surface runtime defers to the bot's "
        "tick marker. Scheduler-internal; runs every ~5m. "
        "Routine and silent — silent hours hold notices into "
        "the morning digest, each run journals to its group's "
        "audit log.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _group_rhythm_tick_tool() -> dict[str, Any]:
        from ..agents.group_rhythm import run_group_rhythm_tick_once
        from ..agents.notifier import resolve_gateway

        try:
            gateway = resolve_gateway(_context)
            adapters = list(
                (getattr(gateway, "adapters", None) or {}).items()
            ) if gateway is not None else []
            return run_group_rhythm_tick_once(
                context=_context, adapters=adapters)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"group rhythm tick failed: {exc}"}


    # ── channel heartbeat + economy claim ticks, brain channel
    # programming tools, draft one-shot ──────────────────────
    def _channel_surface() -> Any:
        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", ".") or "."
        from ..social.chat.group_surface import default_surface

        return default_surface(ws)

    def _resolve_channel(surface: Any, ref: str) -> str | None:
        wanted = str(ref or "").strip()
        keys = surface.channel_keys()
        if wanted in keys:
            return wanted
        low = wanted.lower()
        matches = [k for k in keys
                   if low and low in k.lower()
                   or low and low in surface.channel_title(
                       k).lower()]
        return matches[0] if len(matches) == 1 else None

    def _channel_gate(surface: Any, ref: str):
        """(key, error_dict): resolve + claim-gate a channel
        for a brain programming action."""
        key = _resolve_channel(surface, ref)
        if key is None:
            return None, {
                "ok": False,
                "error": f"no unique channel matches {ref!r} — "
                         "channel_list shows the channels",
                "channels": surface.channel_keys()}
        if not surface.claim_state(key)["claimed"]:
            return None, {
                "ok": False, "channel": key, "claimed": False,
                "error": "channel is not claimed — the queue "
                         "holds until the bot is an admin there "
                         "or the owner designates it"}
        return key, None

    @registry.register(
        "__channel_heartbeat_tick__",
        description="Run one channel heartbeat tick: drive every "
        "claimed channel's queue/series/digest cycle and post "
        "what is due, with zero traffic required. Bot-first via "
        "the shared tick marker; the cycle's gap and "
        "advance-on-send dedupe against the traffic drive. "
        "WhatsApp newsletter posts ride the channel_send verb; "
        "dead-lettered entries surface to the owner. "
        "Scheduler-internal; runs every ~1m (cadence "
        "configurable, 0/off disables). Routine and silent.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _channel_heartbeat_tick_tool() -> dict[str, Any]:
        from ..agents.channel_heartbeat import \
            run_channel_heartbeat_once
        from ..agents.notifier import resolve_gateway

        try:
            gateway = resolve_gateway(_context)
            adapters = list(
                (getattr(gateway, "adapters", None) or {}).items()
            ) if gateway is not None else None
            return run_channel_heartbeat_once(
                context=_context, gateway=gateway,
                adapters=adapters)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"channel heartbeat tick failed: {exc}"}

    @registry.register(
        "__economy_claim_tick__",
        description="Run one economy claim tick: per claimed, "
        "economy-on group, auto-claim finished quests (and "
        "daily/mining where the group set auto) through the "
        "ledger organs, and batch daily/mining/quest nudges "
        "into one card per group with claim buttons. Modes are "
        "per-group (economy_claims off|nudge|auto); silent "
        "hours hold the pass. Scheduler-internal; runs every "
        "~15m (cadence configurable, 0/off disables). Routine "
        "and silent when nothing is waiting.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _economy_claim_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import resolve_gateway
        from ..community.economy_jobs import \
            run_economy_claim_tick_once

        try:
            gateway = resolve_gateway(_context)
            adapters = list(
                (getattr(gateway, "adapters", None) or {}).items()
            ) if gateway is not None else None
            return run_economy_claim_tick_once(
                context=_context, adapters=adapters)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"economy claim tick failed: {exc}"}

    @registry.register(
        "__arena_tick__",
        description="Run one living-world arena tick: advance "
        "every known tenant's world (NPCs/factions/news, "
        "events, seasons, elections, raids) exactly once per "
        "15m slot through the per-tenant tick ledger, fair-"
        "batched across tenants with persisted rotation, "
        "notify delivered through the shared notification "
        "ledger. Heartbeat every 15m + daily backstop cron "
        "(arena.scheduling.ensure_arena_tick_jobs, ensured at "
        "boot); duplicate firings advance nothing twice. "
        "Scheduler-internal. Routine and silent when nothing "
        "happened. Args: action tick|backstop, tenant "
        "(optional single-tenant firing).",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _arena_tick_tool(action: str = "tick",
                         tenant: str = "") -> dict[str, Any]:
        from ..agents.notifier import resolve_gateway
        from ..arena.binding import run_arena_tick_tool

        try:
            return run_arena_tick_tool(
                _context, action=action or "tick",
                tenant=tenant or "",
                gateway=resolve_gateway(_context))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"arena tick failed: {exc}"}

    @registry.register(
        "__home_tick__",
        description="Run one HomeHub heartbeat: refresh the sun "
        "feed on date change, apply presence-silence transitions, "
        "fire time/sun/presence routines for the current minute, "
        "and sweep energy meters into the ledger (reads only). "
        "Scheduler-internal; every 1m by default "
        "(integrations.home.jobs.ensure_home_jobs, ensured at "
        "boot; NM_HOME_TICK_CADENCE, 0/off retires it). Routine "
        "and silent. Args: action tick|routines|energy.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _home_tick_tool(action: str = "tick") -> dict[str, Any]:
        from ..integrations.home.jobs import run_home_tick_tool

        try:
            return run_home_tick_tool(_context,
                                      action=action or "tick")
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"home tick failed: {exc}"}

    @registry.register(
        "__draft_post__",
        description="Post one scheduled draft now (the one-shot "
        "job drafts.schedule_post arms on the agents "
        "scheduler). Scheduler-internal; draft_id names the "
        "draft. A draft not in scheduled/approved state is "
        "named, never forced.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _draft_post_tool(draft_id: str = "",
                         platforms: Any = None) -> dict[str, Any]:
        from ..social.drafts import fire_draft_post

        try:
            if not str(draft_id or "").strip():
                return {"ok": False, "error": "draft_id required"}
            outcome = fire_draft_post(str(draft_id))
            return outcome if isinstance(outcome, dict) else {
                "ok": True, "result": str(outcome)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"draft post failed: {exc}"}

    @registry.register(
        "channel_list",
        description="List Devon's known channels with claim "
        "state, title, queue depth, series and dead letters. "
        "Read-only.",
        capability=Capability.DB_READ,
        result_protocol="dict_ok",
    )
    def _channel_list_tool() -> dict[str, Any]:
        try:
            surface = _channel_surface()
            rows = []
            for key in surface.channel_keys():
                claim = surface.claim_state(key)
                rows.append({
                    "channel": key,
                    "title": surface.channel_title(key),
                    "claimed": claim["claimed"],
                    "claim_source": claim["source"],
                    "queued": len(surface.channel_queue(key)),
                    "series": len(surface.channel_series(key)),
                    "dead_letters": len(
                        surface.channel_dead_letters(key)),
                })
            return {"ok": True, "channels": rows}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"channel_list failed: {exc}"}

    @registry.register(
        "channel_queue",
        description="Channel queue programming for a claimed "
        "channel (channel is its platform:chat_id key or a "
        "unique title fragment): action list | enqueue (text, "
        "optional due_ts / kind once|daily|weekly + time) | "
        "cancel (position, 1-based as listed) | clear. "
        "Claim-gated: an unclaimed channel refuses with the "
        "reason. Enqueued posts go out on the heartbeat clock.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _channel_queue_tool(channel: str = "",
                            action: str = "list",
                            text: str = "",
                            position: int = 0,
                            kind: str = "once",
                            time_hhmm: str = "",
                            due_ts: float = 0.0,
                            **kwargs: Any) -> dict[str, Any]:
        try:
            surface = _channel_surface()
            act = str(action or "list").strip().lower()
            if act == "list":
                key = _resolve_channel(surface, channel)
                if key is None:
                    return {"ok": False,
                            "error": f"no unique channel matches "
                                     f"{channel!r}",
                            "channels": surface.channel_keys()}
                return {"ok": True, "channel": key,
                        "claimed": surface.claim_state(
                            key)["claimed"],
                        "queue": [
                            {"position": i + 1,
                             "kind": e.get("kind"),
                             "text": str(e.get("text")
                                         or "")[:200],
                             "due": e.get("due"),
                             "attempts": e.get("attempts", 0)}
                            for i, e in enumerate(
                                surface.channel_queue(key))],
                        "dead_letters":
                            surface.channel_dead_letters(key)}
            key, err = _channel_gate(surface, channel)
            if err is not None:
                return err
            if act == "enqueue":
                if not str(text or "").strip():
                    return {"ok": False,
                            "error": "enqueue needs text"}
                entry = surface.channel_enqueue(key, {
                    "kind": kind or "once", "text": text,
                    "time": time_hhmm,
                    "due": float(due_ts or 0) or None,
                    "source": "brain",
                    "created_by": "brain"})
                if entry is None:
                    return {"ok": False, "channel": key,
                            "error": "queue is at the channel's "
                                     "configured queue_cap"}
                return {"ok": True, "channel": key,
                        "queued": entry.get("id"),
                        "depth": len(surface.channel_queue(key))}
            if act == "cancel":
                gone = surface.channel_cancel(
                    key, int(position or 0))
                if gone is None:
                    return {"ok": False, "channel": key,
                            "error": "no queue entry at that "
                                     "position"}
                return {"ok": True, "channel": key,
                        "cancelled": gone.get("id")}
            if act == "clear":
                return {"ok": True, "channel": key,
                        "cleared": surface.channel_clear(key)}
            return {"ok": False,
                    "error": "action must be list|enqueue|"
                             "cancel|clear"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"channel_queue failed: {exc}"}

    @registry.register(
        "channel_series",
        description="Channel series for a claimed channel: "
        "action list | create (name, kind daily|weekly, "
        "time_hhmm) | add (series_id, text) | archive/resume "
        "(series_id) | drop (series_id). Claim-gated for "
        "writes; instalments post on the heartbeat clock.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _channel_series_tool(channel: str = "",
                             action: str = "list",
                             name: str = "",
                             series_id: str = "",
                             text: str = "",
                             kind: str = "daily",
                             time_hhmm: str = "09:00",
                             **kwargs: Any) -> dict[str, Any]:
        try:
            surface = _channel_surface()
            act = str(action or "list").strip().lower()
            if act == "list":
                key = _resolve_channel(surface, channel)
                if key is None:
                    return {"ok": False,
                            "error": f"no unique channel matches "
                                     f"{channel!r}",
                            "channels": surface.channel_keys()}
                return {"ok": True, "channel": key,
                        "series": surface.channel_series(key)}
            key, err = _channel_gate(surface, channel)
            if err is not None:
                return err
            if act == "create":
                row = surface.channel_series_create(
                    key, name,
                    {"kind": kind or "daily",
                     "time": time_hhmm or "09:00"},
                    by="brain")
                if row is None:
                    return {"ok": False, "channel": key,
                            "error": "series refused — bad "
                                     "name/cadence or the "
                                     "configured series_cap"}
                return {"ok": True, "channel": key,
                        "series": row}
            if act == "add":
                row = surface.channel_series_add(
                    key, series_id, text)
                return {"ok": row is not None, "channel": key,
                        "series": row,
                        **({} if row else {
                            "error": "no such series or "
                                     "empty text"})}
            if act in ("archive", "resume"):
                row = surface.channel_series_set_archived(
                    key, series_id, act == "archive")
                return {"ok": row is not None, "channel": key,
                        "series": row}
            if act == "drop":
                row = surface.channel_series_drop(key, series_id)
                return {"ok": row is not None, "channel": key,
                        "dropped": (row or {}).get("id")}
            return {"ok": False,
                    "error": "action must be list|create|add|"
                             "archive|resume|drop"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"channel_series failed: {exc}"}

    @registry.register(
        "channel_post_now",
        description="Post to a claimed channel now: with text, "
        "enqueue and drive immediately; without, drive the "
        "due queue at once. Claim-gated; WhatsApp newsletters "
        "ride the channel_send verb.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _channel_post_now_tool(channel: str = "",
                               text: str = "",
                               **kwargs: Any) -> dict[str, Any]:
        try:
            surface = _channel_surface()
            key, err = _channel_gate(surface, channel)
            if err is not None:
                return err
            if str(text or "").strip():
                entry = surface.channel_enqueue(key, {
                    "kind": "once", "text": text,
                    "source": "brain", "created_by": "brain"})
                if entry is None:
                    return {"ok": False, "channel": key,
                            "error": "queue is at the channel's "
                                     "configured queue_cap"}
            from ..agents.channel_heartbeat import \
                channel_transport
            from ..agents.notifier import resolve_gateway

            gateway = resolve_gateway(_context)
            platform = str(key).split(":", 1)[0]
            adapter = (getattr(gateway, "adapters", None)
                       or {}).get(platform) \
                if gateway is not None else None
            if gateway is None and not callable(
                    getattr(adapter, "channel_send", None)):
                return {"ok": False, "channel": key,
                        "error": "no live gateway — the post "
                                 "stays queued for the "
                                 "heartbeat"}
            send = channel_transport(gateway, adapter, key,
                                     surface)
            posts = surface.channel_cycle(key, send=send,
                                          force=True)
            return {"ok": True, "channel": key,
                    "posted": len(posts),
                    "queue_depth": len(
                        surface.channel_queue(key))}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"channel_post_now failed: {exc}"}


    @registry.register(
        "__group_digest_tick__",
        description="Run one group digest tick (audit gap R2-20): "
        "every claimed WhatsApp group with new messages since its "
        "watermark gets its digest — mentions, decisions, resolved "
        "threads — published to the owner via the Notifier. "
        "Scheduler-internal; runs every ~6h. Routine and silent — "
        "a second run with no new messages publishes nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _group_digest_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..social.chat.whatsapp_digest import run_group_digest_tick_once

        try:
            return run_group_digest_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"group digest tick failed: {exc}"}

    @registry.register(
        "__weekly_review_tick__",
        description="Run one weekly review tick (small remainders "
        "bundle): build the week's review from the real ledgers "
        "(commitments, decisions, focus) and publish it to the owner "
        "via the Notifier, once per week (watermarked) — skipping "
        "empty weeks. Scheduler-internal; runs Sundays 20:00 local. "
        "Routine and silent — a second run in the same week publishes "
        "nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _weekly_review_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..reviews.jobs import run_weekly_review_tick_once

        try:
            return run_weekly_review_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"weekly review tick failed: {exc}"}

    @registry.register(
        "__av_sweep_tick__",
        description="Run one antivirus sweep tick (AV wiring bundle): "
        "scan the media dir, quarantine hits, publish through the "
        "Notifier only when something was found (infected or unknown "
        "files), and write durable last-sweep state. Scheduler-"
        "internal; runs daily 03:00 local. Routine and silent — a "
        "clean sweep publishes nothing.",
        capability=Capability.FS_WRITE,
        result_protocol="dict_ok",
    )
    def _av_sweep_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..security.av_sweep import run_av_sweep_tick_once

        try:
            return run_av_sweep_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"av sweep tick failed: {exc}"}

    @registry.register(
        "__breach_watch_tick__",
        description="Run one breach-watch tick (52-websites #23): check "
        "every watched address against HaveIBeenPwned and publish "
        "through the Notifier exactly once when a NEW breach names "
        "one. Scheduler-internal; runs daily 05:00 local. Routine "
        "and silent — a clean day, or a day with nothing new, "
        "publishes nothing. Without an HIBP key the tick reports "
        "ok False and publishes nothing.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _breach_watch_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..security.breach import run_breach_watch_tick_once

        try:
            return run_breach_watch_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"breach watch tick failed: {exc}"}

    @registry.register(
        "__airport_refresh_tick__",
        description="Run one airport dataset refresh tick (R3-67 "
        "remainder): fetch the canonical OurAirports dump, rebuild "
        "the IATA→country mapping with the generator's rules, "
        "validate it, atomically replace the table, and invalidate "
        "the module cache — a failed fetch or validation leaves the "
        "old table in place. Scheduler-internal; runs monthly on the "
        "1st at 04:00 local. Routine and silent on success; a "
        "failure is published to the owner.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _airport_refresh_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..travel.refresh import (
            COORDS_PATH,
            run_airport_refresh_tick_once,
        )

        try:
            return run_airport_refresh_tick_once(
                context=_context, notifier=Notifier(_context),
                coords_path=COORDS_PATH)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"airport refresh tick failed: {exc}"}

    @registry.register(
        "__flight_track_tick__",
        description="Run one flight-watch tick (FlightRadar24 "
        "build-new): check every armed flight watch against the "
        "live ADS-B feed and publish one Notifier note per watch "
        "that landed, diverted, ran late or vanished — one alert "
        "per event, never twice. Scheduler-internal; runs every "
        "15 minutes. Routine and silent when nothing changed; a "
        "feed failure reports the reason and never kills the job.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _flight_track_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..travel.tracking import run_flight_track_tick_once

        try:
            return run_flight_track_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"flight track tick failed: {exc}"}

    @registry.register(
        "__price_history_tick__",
        description="Run one price-history tick (CamelCamelCamel "
        "extend): check every armed retail price watch against "
        "the live shopping engine and publish one Notifier note "
        "per watch that dropped below target (or a new low) or "
        "came back in stock — one alert per drop level, never "
        "twice. Scheduler-internal; runs daily at 07:00. Routine "
        "and silent when nothing changed; a quiet tick (no "
        "watches) makes no network call at all; a fetch failure "
        "is reported, never a dead job.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _price_history_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..commerce.price_history import run_price_history_tick_once
        from .price_history import build_fetcher

        try:
            try:
                fetcher = build_fetcher()
            except Exception:  # noqa: BLE001 - tick reports, never raises
                fetcher = None
            return run_price_history_tick_once(
                context=_context, notifier=Notifier(_context),
                fetcher=fetcher)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"price history tick failed: {exc}"}

    @registry.register(
        "__price_watch_tick__",
        description="Run one flight-price-watch tick (travel #71): "
        "check every armed flight-price watcher against Duffel and "
        "publish one Notifier note per fare drop (or rise, per the "
        "watch) — one alert per drop level, never twice. "
        "Scheduler-internal; runs daily at 07:00. Routine and "
        "silent when nothing changed; a quiet tick (no watches) "
        "makes no network call at all; a fetch failure is "
        "reported, never a dead job.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _price_watch_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..travel.watchers import run_price_watch_tick_once

        try:
            return run_price_watch_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"price watch tick failed: {exc}"}

    @registry.register(
        "__snapshot_prune_tick__",
        description="Run one snapshot prune tick (Archive.ph "
        "extend): delete page snapshots older than the owner's "
        "retention setting — files and record together — and report "
        "what went. Scheduler-internal; runs daily at 03:00. "
        "Routine and silent when nothing is due; a tick with no "
        "snapshots makes no network call at all.",
        capability=Capability.FS_DELETE,
        # No confirm=True: scheduler-internal expiry sweep — a scheduled
        # job never carries an interactive confirmation token, and
        # CR-11 enforcement made every tick fail. Gated by capability
        # + the scheduler minimal grant, and it deletes expired data only.
        result_protocol="dict_ok",
    )
    def _snapshot_prune_tick_tool() -> dict[str, Any]:
        from ..browser.snapshot import SnapshotStore, prune

        try:
            settings = getattr(_context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = SnapshotStore(home) if home else SnapshotStore()
            return prune(store)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"snapshot prune tick failed: {exc}"}

    @registry.register(
        "__watchtower_tick__",
        description="Run one watchtower tick (Downdetector "
        "build-new): probe every watched external service and "
        "page the owner once when a critical target goes down — "
        "one alert per incident, never twice. Scheduler-internal; "
        "runs every 4 minutes. Routine and silent when nothing "
        "changed; a quiet tick (no targets) makes no network call "
        "at all; a probe failure is a sample, never a dead job.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _watchtower_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..sources.watchtower import run_watchtower_tick_once

        try:
            return run_watchtower_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"watchtower tick failed: {exc}"}

    @registry.register(
        "__offer_reconcile_tick__",
        description="Run one offer-reconcile tick (JustWatch "
        "build-new): re-check every watchlisted film/show against "
        "the streaming catalogues and publish one Notifier note per "
        "unseen change (a new service picking the title up, or one "
        "dropping it) — one alert per event, never twice. "
        "Scheduler-internal; runs daily at 06:00. Routine and "
        "silent when nothing changed; a quiet tick (empty watchlist) "
        "makes no network call at all.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _offer_reconcile_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..media.film_sources import run_offer_reconcile_tick_once

        try:
            return run_offer_reconcile_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"offer reconcile tick failed: {exc}"}

    @registry.register(
        "__burn_note_tick__",
        description="Run one burn-note sweep (Privnote build-new): "
        "delete expired unread burn notes from the durable store "
        "and log each burn with its reason. Scheduler-internal; "
        "runs hourly. Routine and silent — a run with nothing "
        "expired deletes nothing, and a live note is never touched.",
        capability=Capability.DB_WRITE,
        # No confirm=True: see __snapshot_prune_tick__ — a scheduled
        # expiry sweep cannot present an interactive confirmation token.
        result_protocol="dict_ok",
    )
    def _burn_note_tick_tool() -> dict[str, Any]:
        from ..memory.ephemeral_notes import run_burn_note_tick_once

        try:
            return run_burn_note_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"burn note tick failed: {exc}"}

    @registry.register(
        "__own_domain_mail_tick__",
        description="Run one own-domain mail sweep (10MinuteMail "
        "build): delete expired own-domain mailboxes and their "
        "messages from the durable store — deleted, not archived — "
        "and report live counts. Scheduler-internal; runs every 5 "
        "minutes. Routine and silent — a run with nothing expired "
        "deletes nothing, and a live mailbox is never touched.",
        capability=Capability.DB_WRITE,
        # No confirm=True: see __snapshot_prune_tick__ — a scheduled
        # expiry sweep cannot present an interactive confirmation token.
        result_protocol="dict_ok",
    )
    def _own_domain_mail_tick_tool() -> dict[str, Any]:
        from ..accounts.temp_mail import run_own_domain_mail_tick_once

        try:
            return run_own_domain_mail_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"own-domain mail tick failed: {exc}"}

    @registry.register(
        "__share_tick__",
        description="Run one share sweep (File.io build): delete "
        "expired and exhausted file shares from the durable store — "
        "record and blob ref both — and journal each death with its "
        "reason. Scheduler-internal; runs hourly. Routine and silent "
        "— a run with nothing expired deletes nothing, and a live "
        "share is never touched.",
        capability=Capability.DB_WRITE,
        # No confirm=True: see __snapshot_prune_tick__ — a scheduled
        # expiry sweep cannot present an interactive confirmation token.
        result_protocol="dict_ok",
    )
    def _share_tick_tool() -> dict[str, Any]:
        from ..storage.share import run_share_tick_once

        try:
            return run_share_tick_once(context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"share sweep failed: {exc}"}

    @registry.register(
        "__paper_feed_tick__",
        description="Run one paper-feed tick (Semantic Scholar "
        "paper records): check every watched topic against Semantic "
        "Scholar search and publish one Notifier note per topic with "
        "new papers — a paper is reported exactly once. "
        "Scheduler-internal; runs daily 08:00 local. Routine and "
        "silent when nothing is watched or nothing is new.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _paper_feed_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..research.paper_records import run_paper_feed_tick_once

        try:
            return run_paper_feed_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"paper feed tick failed: {exc}"}

    @registry.register(
        "__group_ritual_tick__",
        description="Run one group ritual tick (audit gap R2-29): "
        "every themed community group with a ritual due within a "
        "minute gets it rendered and posted into the group feed as "
        "Devon, then marked delivered. Scheduler-internal; runs "
        "every ~5m. Routine and silent — a run with nothing due "
        "posts nothing.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _group_ritual_tick_tool() -> dict[str, Any]:
        from ..community.digest import run_group_ritual_tick_once

        try:
            return run_group_ritual_tick_once()
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"group ritual tick failed: {exc}"}

    @registry.register(
        "__watch_loop_tick__",
        description="Run one resident watch-loop tick (audit gap R2-22): "
        "re-scan the ops surfaces (stuck missions with one self-heal "
        "attempt, chronic routing roles, unrecovered pivots), redeliver "
        "the durable pending-alert queue the moment a platform is "
        "reachable again, and re-mine the reasoning journal for new "
        "prevention skills. Scheduler-internal; runs every ~5m. "
        "Routine and silent — an all-quiet tick pages nobody.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _watch_loop_tick_tool() -> dict[str, Any]:
        from ..agents.watcher import WatchLoop

        try:
            return {"ok": True, **WatchLoop(_context).tick()}
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"watch loop tick failed: {exc}"}

    @registry.register(
        "__health_drift_tick__",
        description="Run one health drift tick (audit gap R2-28): "
        "check the owner's 3-day sleep/mood/HRV/activity trends "
        "against their baselines and surface a drifted signal — an "
        "\"act\" report pings the owner once a day at most, a "
        "\"watch\" report is returned for the morning briefing and "
        "never pinged. Scheduler-internal; runs daily at 07:00. "
        "Routine and silent — a stable timeline pings nobody.",
        capability=Capability.MEM_READ,
        result_protocol="dict_ok",
    )
    def _health_drift_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..health.drift import run_health_drift_tick_once

        try:
            return run_health_drift_tick_once(
                context=_context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"health drift tick failed: {exc}"}

    @registry.register(
        "__power_tick__",
        description="Run one power tick: sample the live power monitor, "
        "open the power-aware scheduler over the shared database, and "
        "report which power classes flow, which are deferred, and what "
        "is waiting (including tasks escalated past max_deferrals). "
        "Scheduler-internal; runs every ~5m. Routine and silent — a "
        "healthy grid with an empty queue reports and pings nobody. "
        "The tick never starts work itself; admission happens at "
        "poll() time, when a worker claims tasks.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _power_tick_tool() -> dict[str, Any]:
        from ..power.jobs import run_power_tick_once

        try:
            return run_power_tick_once()
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"power tick failed: {exc}"}

    @registry.register(
        "__workflow_tick__",
        description="Run one workflow tick: start every queued "
        "workflow script on a background thread, reap finished "
        "threads, deliver finished summaries into the origin chat, "
        "and mark runs whose thread died with the process "
        "interrupted (record + journal survive; the owner re-runs "
        "the saved script). Scheduler-internal; runs every ~5m. "
        "Routine and silent — nothing queued means nothing happens.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _workflow_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..agents.workflow.runner import run_workflow_tick_once

        try:
            return run_workflow_tick_once(
                _context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"workflow tick failed: {exc}"}

    @registry.register(
        "__swarm_board_tick__",
        description="Run one swarm-board tick: wake stalled swarm boards — a board quiet past 10 minutes with unfinished work gets one @monitor wake-up naming the unfinished workers, and the owner is told once per stall episode. Scheduler-internal; runs every ~5m. Routine and silent — a live board pings nobody.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _swarm_board_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..agents.swarm_board import run_swarm_board_tick_once

        try:
            return run_swarm_board_tick_once(
                _context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"swarm board tick failed: {exc}"}

    @registry.register(
        "__continual_update_tick__",
        description="Run one continual-update tick: harvest fresh owner-correction pairs from the representation ledger into the durable replay buffer and, when due (every ~24h), run one confined adapter-only update against the frozen eval harness. An accepted candidate is saved as the live preference adapter and the owner is told once; a rejection leaves the previous adapter in place. Scheduler-internal; runs every ~24h. Routine and silent — a not-due or deferred tick pings nobody.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _continual_update_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..training.continual_driver import run_continual_update_once

        try:
            return run_continual_update_once(
                _context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"continual update tick failed: {exc}"}

    @registry.register(
        "__distill_tick__",
        description="Run one distillation tick: harvest kept cloud turns from the conversation log into the durable distillation store and, when enough pairs exist (32+), train the local adapter and run it through the TrainingRegistry promotion gate. A promoted adapter notifies the owner once; a failed gate means the candidate never lands. Scheduler-internal; runs every ~24h. Routine and silent — a deferred or not-due tick pings nobody.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _distill_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..training.distill_driver import run_distill_once

        try:
            return run_distill_once(
                _context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"distill tick failed: {exc}"}

    @registry.register(
        "__visual_idle_tick__",
        description="Run one visual idle tick: when the owner has gone idle after acting (danpeg's acted-since-last-check gate — a pause can never fire twice, and an AFK owner never fires at all), and a workflow or plan is still open, publish exactly one note naming it. Scheduler-internal; runs every ~5m. Routine and silent — a tick with nothing open pings nobody.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _visual_idle_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..visuals.idle import run_visual_idle_tick_once

        try:
            settings = getattr(_context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            return run_visual_idle_tick_once(
                home, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"visual idle tick failed: {exc}"}

    @registry.register(
        "__render_tick__",
        description="Run one render tick: every non-terminal render-tagged "
        "mission advances exactly one stage (proxy, then full) through "
        "the real render engine; a stage failure is recorded on the "
        "mission and retried next tick, three in a row fails it, and a "
        "finished render notifies the owner once with the output path. "
        "Scheduler-internal; runs every ~5m. Routine and silent — a "
        "tick with nothing due pings nobody.",
        capability=Capability.MEDIA,
        result_protocol="dict_ok",
    )
    def _render_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..missions.render_driver import run_render_tick_once

        try:
            return run_render_tick_once(
                _context, notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"render tick failed: {exc}"}

    @registry.register(
        "__offline_sync_tick__",
        description="Run one offline sync tick: drain the durable offline queue through the sync engine (FIFO, conflicts flagged, failed actions retried), pump the gateway outbox's queued replies, and publish any new sync conflict once. Scheduler-internal; runs every ~5m. Routine and silent — a tick with nothing queued pings nobody.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _offline_sync_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from ..agents.offline_host import (
            get_offline_host,
            run_offline_sync_tick_once,
        )

        try:
            extras = getattr(_context, "extras", None) or {}
            gateway = extras.get("gateway") if isinstance(extras, dict) else None
            return run_offline_sync_tick_once(
                _context, host=get_offline_host(), gateway=gateway,
                notifier=Notifier(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"offline sync tick failed: {exc}"}

    @registry.register(
        "__show_schedule_tick__",
        description="Run one show-schedule tick: compose a DRAFT "
        "episode for every show whose schedule is due, from the "
        "latest stored morning briefing (the pulse) and fresh "
        "exploration claims (the research). Scheduler-internal; "
        "runs every ~15m. Routine and silent — it never publishes "
        "and never posts anywhere; publishing stays the owner's "
        "tap on /show publish.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _show_schedule_tick_tool() -> dict[str, Any]:
        from ..shows.scheduling import run_show_schedule_tick_once

        try:
            return run_show_schedule_tick_once(
                context=_context,
                pulse=lambda: _show_pulse_sections(_context),
                research=lambda: _show_research_sections(_context))
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"show schedule tick failed: {exc}"}

    @registry.register(
        "__unified_scheduler_tick__",
        description="Run one unified-scheduler pass: every due mission "
        "and organ tick on the boot-built autonomy stack, under the "
        "rhythm + budget gates, each firing explained into the why "
        "store. Scheduler-internal; runs every ~5m. Routine and "
        "silent — the driver the unified scheduler never had: before "
        "this wiring only `nm why run` ever called run_due(), so a "
        "scheduled mission fired only if someone happened to run it.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _unified_scheduler_tick_tool() -> dict[str, Any]:
        from ..autonomy.unified import run_unified_scheduler_tick_once

        try:
            # The ONE stack boot built (context.extras): organ ticks
            # and mission handlers registered on it survive across
            # ticks. When boot never ran (a bare tool call, a test),
            # build a fresh stack from the same home — the mission
            # queue and the why log are files, so a fresh stack sees
            # the same durable state — AND re-register the production
            # mission handlers on it: handlers are in-memory
            # callables, so a fresh stack with none defers every due
            # mission instead of firing it (slice 61: the fallback
            # used to build the stack and then fire nothing).
            # Organ ticks are NOT re-registered here: they are
            # time-based, and re-arming them on a stack rebuilt
            # every tick would fire them on every tick.
            stack = (getattr(_context, "extras", None) or {}).get(
                "autonomy_stack")
            if stack is None:
                home = getattr(
                    getattr(_context, "settings", None), "home", None)
                if not home:
                    return {"ok": False,
                            "error": "unified scheduler tick: no "
                            "autonomy stack on this runtime and no "
                            "nomorals home to build one from"}
                from ..agents.notifier import Notifier
                from ..autonomy import missions as autonomy_missions
                from ..autonomy.wiring import build_stack

                stack = build_stack(home)
                autonomy_missions.register_mission_handlers(
                    stack, Notifier(_context).publish)
            return run_unified_scheduler_tick_once(stack.scheduler)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"unified scheduler tick failed: {exc}"}

    @registry.register(
        "__delegation_manager_tick__",
        description="Run one delegation-manager tick: recover "
        "delegated runs orphaned by a restart, resume what the "
        "restart interrupted, finalize finished workers, and "
        "collect completed runs (delivering their results into the "
        "owner's chat via the notifier). Scheduler-internal; runs "
        "every ~5m. Never raises — a bad tick is recorded, never "
        "fatal to the job.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _delegation_manager_tick_tool() -> dict[str, Any]:
        from ..agents.delegation_manager import (
            run_delegation_manager_tick_once,
        )

        try:
            return run_delegation_manager_tick_once(_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"delegation manager tick failed: {exc}"}

    @registry.register(
        "__organ_bus_drain__",
        description="Drain dst=brain/scheduler organ-bus events "
        "(gap.answered -> weakness proposal/memory, immune -> "
        "notifier, weakness.sandbox_build -> upgrade queue) and "
        "deliver pending presence surfaces. Scheduler-internal; "
        "runs every ~5m. Routine and silent.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def _organ_bus_drain_tool() -> dict[str, Any]:
        try:
            return drain_organ_bus(_context)
        except Exception as exc:  # noqa: BLE001 - never kill the job
            return {"ok": False,
                    "error": f"organ bus drain failed: {exc}"}

    @registry.register(
        "why",
        description="Explain autonomous firings from the why store: "
        "action=last | for (firing_id) | recent (limit).",
        capability=Capability.MEM_READ,
        result_protocol="dict_ok",
        parameters={
            "action": "str — last | for | recent",
            "firing_id": "str — firing id for action=for",
            "limit": "str — count for action=recent",
        },
    )
    def _why_tool(action: str = "last", firing_id: str = "",
                  limit: str = "10") -> dict[str, Any]:
        from ..autonomy.why import why_store_for
        store = why_store_for(_context)
        action = (action or "last").strip().lower()
        if action == "for":
            return {"ok": True, "record": store.why_for(firing_id)}
        if action == "recent":
            try:
                n = int(limit or 10)
            except ValueError:
                n = 10
            return {"ok": True, "records": store.recent(limit=n)}
        return {"ok": True, "record": store.why_last()}

    @registry.register(
        "agency",
        description="Agency systems: action=status | initiatives | "
        "views | readiness | run_shift (core + expansion, separate "
        "allowances).",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
        parameters={"action": "str — status|initiatives|views|"
                              "readiness|run_shift"},
    )
    def _agency_tool(action: str = "status") -> dict[str, Any]:
        from ..agency.initiatives import InitiativeStore
        from ..agency.systems import ActiveSystems, SYSTEM_NAMES
        from ..agency.expansion import EXPANSION_SYSTEMS
        from ..agency.views import now_view, reconciled_agenda
        from ..autonomy.idle import workspace_db

        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", None) or "."
        db = workspace_db(ws)
        settings = getattr(_context, "settings", None)
        action = (action or "status").strip().lower()
        if action == "run_shift":
            return _agency_shift_tool()
        if action == "readiness":
            from ..agency.wiring import compose_agency
            comp = compose_agency(_context, db=db)
            return {"ok": True, "readiness": comp["readiness"]}
        store = InitiativeStore(db)
        if action == "initiatives":
            return {"ok": True, "initiatives": [
                {"id": i.id, "outcome": i.outcome,
                 "objective": i.objective, "status": i.status,
                 "blocker": i.blocker,
                 "next_action": i.next_action,
                 "next_review_at": i.next_review_at}
                for i in store.list_active()]}
        if action == "views":
            return {"ok": True, "now": now_view(store),
                    "agenda": reconciled_agenda(store)}
        return {"ok": True,
                "core_systems": list(SYSTEM_NAMES),
                "expansion_systems": list(EXPANSION_SYSTEMS),
                "core_allowance": ActiveSystems
                .core_shift_allowance(settings),
                "expansion_allowance": ActiveSystems
                .expansion_shift_allowance(settings),
                "active_initiatives": len(store.list_active())}

    @registry.register(
        "unified",
        description="Unified scheduler missions: action=list | "
        "schedule (goal, handler, priority) | cancel (mission_id) | "
        "status.",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list|schedule|cancel|status",
            "goal": "str — mission goal for schedule",
            "handler": "str — plan handler (default notify_owner)",
            "priority": "str — ladder priority for schedule",
            "mission_id": "str — mission id for cancel",
        },
    )
    def _unified_tool(action: str = "list", goal: str = "",
                      handler: str = "notify_owner",
                      priority: str = "scheduled",
                      mission_id: str = "") -> dict[str, Any]:
        stack = _autonomy_stack(_context)
        if stack is None:
            return {"ok": False,
                    "error": "no autonomy stack / nomorals home"}
        action = (action or "list").strip().lower()
        if action == "schedule":
            if not goal.strip():
                return {"ok": False, "error": "schedule needs a goal"}
            mid = stack.schedule_mission({
                "goal": goal, "name": goal[:80],
                "plan": [{"name": handler or "notify_owner",
                          "handler": handler or "notify_owner",
                          "title": goal, "body": goal}],
                "priority": priority or "scheduled",
                "organ": "brain"})
            return {"ok": True, "mission_id": mid}
        if action == "cancel":
            return {"ok": stack.scheduler.cancel_mission(mission_id),
                    "mission_id": mission_id}
        if action == "status":
            return {"ok": True,
                    "handlers": stack.scheduler.handler_names(),
                    "ticks": stack.scheduler.tick_names(),
                    "missing_handlers": stack.scheduler
                    .missing_handlers(due_only=False),
                    "pending": len(stack.scheduler
                                   .pending_missions())}
        return {"ok": True,
                "missions": stack.scheduler.all_missions()}

    @registry.register(
        "presence_surfaces",
        description="Presence surfaces: action=list | deliver | "
        "feedback (surface_id, reaction).",
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list|deliver|feedback",
            "surface_id": "str — surface id for feedback",
            "reaction": "str — engaged|dismissed|ignored or emoji",
        },
    )
    def _presence_surfaces_tool(action: str = "list",
                                surface_id: str = "",
                                reaction: str = "") -> dict[str, Any]:
        from ..autonomy.idle import workspace_db
        from ..autonomy.presence import (
            deliver_pending_surfaces, feedback_from_reaction,
            pending_surfaces)

        ws = getattr(getattr(_context, "settings", None),
                     "workspace_dir", None) or "."
        db = workspace_db(ws)
        action = (action or "list").strip().lower()
        if action == "deliver":
            return {"ok": True, "delivery":
                    deliver_pending_surfaces(db, context=_context)}
        if action == "feedback":
            try:
                sid = int(surface_id)
            except (TypeError, ValueError):
                return {"ok": False,
                        "error": "feedback needs a numeric surface_id"}
            return feedback_from_reaction(db, sid, reaction)
        return {"ok": True, "surfaces": pending_surfaces(db)}

    @registry.register(
        "__orchestration__",
        description="Run one community orchestration tick (AA-18): "
        "heartbeat this device into the fleet session registry, let "
        "the Router pick the device that should speak, and dispatch "
        "due scheduled group posts through the social gateway. "
        "Scheduler-internal; runs every ~1 min.",
        capability=Capability.SOCIAL_POST,
        result_protocol="dict_ok",
    )
    def _orchestration_tool() -> dict[str, Any]:
        from ..community.orchestration import run_orchestration_tick

        def sender(platform: str, target: str, text: str) -> bool:
            from ..community.orchestration import derive_target_kind
            from ..social.chat.base import ChatRef
            from .social import get_gateway

            gateway = get_gateway()
            if gateway is None:
                return False  # no gateway bound: plan stays unsent, honest
            raw_target = target
            if ":" in target:
                plat, _, chat_id = target.partition(":")
                platform, target = plat or platform, chat_id
            kind = derive_target_kind(platform, raw_target)
            chat = ChatRef(platform=platform, chat_id=target,
                           kind=kind)
            surface = None
            if kind == "channel":
                # A KNOWN channel target is claim-gated and
                # journaled like every other channel post; an
                # unknown -100/newsletter target still sends
                # (the owner scheduled it explicitly) with the
                # right kind.
                try:
                    surface = _channel_surface()
                    key = f"{platform}:{target}"
                    if surface.is_channel(key):
                        if not surface.claim_state(
                                key)["claimed"]:
                            surface._audit(
                                key, "orchestration_held",
                                reason="unclaimed channel")
                            surface.store.save()
                            return False
                    else:
                        surface = None
                except Exception:  # noqa: BLE001 - gate read only
                    surface = None
                adapter = (getattr(gateway, "adapters", None)
                           or {}).get(platform)
                verb = getattr(adapter, "channel_send", None) \
                    if adapter is not None else None
                if target.endswith("@newsletter") \
                        and callable(verb):
                    outcome = verb(chat, text)
                    ok = bool(outcome.get("ok")) \
                        if isinstance(outcome, dict) else bool(
                            getattr(outcome, "ok", False))
                    if ok and surface is not None:
                        surface._audit(
                            f"{platform}:{target}",
                            "orchestration_post",
                            via="channel_send")
                        surface.store.save()
                    return ok
            result = gateway.send(platform, chat, text)
            ok = bool(getattr(result, "ok", False))
            if ok and surface is not None:
                surface._audit(f"{platform}:{target}",
                               "orchestration_post", via="gateway")
                surface.store.save()
            return ok

        try:
            summary = run_orchestration_tick(sender, context=_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            return {"ok": False,
                    "error": f"orchestration tick failed: {exc}"}
        return {"ok": True, **summary}


# ── organ-bus drainer + brain tools (agents+cognition round) ─────────
# dst="brain"/"scheduler" events used to accumulate forever: nobody
# drained them. The drainer below is the consumer; the ensure-job
# registrar schedules it (runtime boot wiring calls
# ensure_organ_bus_drain_job — see report).

ORGAN_BUS_DRAIN_JOB = "organ bus drain"
ORGAN_BUS_DRAIN_TOOL = "__organ_bus_drain__"
ORGAN_BUS_DRAIN_SPEC = "every 5m"


def _autonomy_stack(context: Any) -> Any:
    """The boot-built autonomy stack, or a fresh one from home."""
    stack = (getattr(context, "extras", None) or {}).get(
        "autonomy_stack")
    if stack is not None:
        return stack
    home = getattr(getattr(context, "settings", None), "home", None)
    if not home:
        return None
    from ..autonomy.wiring import build_stack
    return build_stack(home, context=context)


def _weakness_id_for_gap(db: Any, payload: dict[str, Any]) -> str:
    """Weakness origin of a gap.answered event, if any: payload
    fields first, then the knowledge_gaps row's stored context."""
    import json as _json
    for key in ("weakness_id",):
        if payload.get(key):
            return str(payload[key])
    ctx = payload.get("context")
    if isinstance(ctx, str):
        try:
            ctx = _json.loads(ctx)
        except ValueError:
            ctx = {}
    if isinstance(ctx, dict) and ctx.get("weakness_id"):
        return str(ctx["weakness_id"])
    if str(payload.get("origin") or "").startswith("weakness"):
        return str(payload.get("weakness_id") or "")
    question = str(payload.get("question") or "")
    if question:
        try:
            row = db.query_one(
                "SELECT context FROM knowledge_gaps WHERE question = ?"
                " ORDER BY id DESC LIMIT 1", (question,))
            if row:
                stored = _json.loads(row.get("context") or "{}")
                if isinstance(stored, dict) and stored.get(
                        "weakness_id"):
                    return str(stored["weakness_id"])
        except Exception:  # noqa: BLE001 - lookup is best-effort
            pass
    return ""


def _route_brain_event(context: Any, db: Any,
                       event: dict[str, Any]) -> str:
    """One dst=brain event -> memory/notifier/why-ledger. Returns
    the route taken. Raises on failure (caller isolates/releases)."""
    from ..autonomy.why import emit_why
    kind = str(event.get("kind") or "")
    payload = event.get("payload") or {}
    if kind == "gap.answered":
        synthesis = str(payload.get("synthesis") or "")
        weakness_id = _weakness_id_for_gap(db, payload)
        if weakness_id:
            from ..autonomy.weakness import record_proposal
            record_proposal(db, weakness_id, synthesis)
            route = "weakness.record_proposal"
        else:
            memory = getattr(context, "memory", None)
            remember = getattr(memory, "remember", None)
            if callable(remember):
                remember(
                    f"Research answer — {payload.get('question', '')}"
                    f"\n{synthesis[:1500]}",
                    kind="fact", importance=0.7,
                    source="organ-bus-drainer", tags="research,gap")
                route = "memory"
            else:
                from ..agency.knowledge import KnowledgeStore
                KnowledgeStore(db).deposit(
                    "research",
                    f"gap answered: {payload.get('question', '')} — "
                    f"{synthesis[:500]}",
                    source="organ-bus-drainer")
                route = "knowledge"
        emit_why(context, f"organ-bus:{kind}",
                 evidence={"question": payload.get("question", ""),
                           "weakness_id": weakness_id},
                 did="drained gap.answered from the organ bus",
                 happened=f"routed to {route}")
        return route
    if kind.startswith("immune") or kind in (
            "threat_detected", "threat_contained"):
        from ..agents.notifier import Notifier
        Notifier(context).publish(
            "immune", f"immune event: {kind}",
            str(payload.get("reason") or payload.get("action")
                or payload)[:500],
            critical=True, alert_subject=f"immune:{kind}")
        emit_why(context, f"organ-bus:{kind}",
                 evidence={"src": event.get("src")},
                 did="drained immune event from the organ bus",
                 happened="published via notifier (critical)")
        return "notifier"
    # links.ready and everything else: durable why-ledger entry so
    # the event is consumed into the record, never dropped silently.
    try:
        from ..agents.autonomy_ledger import record_ledger
        record_ledger(db, "organ-bus", kind or "event",
                      str(event.get("id") or ""),
                      f"{event.get('src')} -> brain {kind}: "
                      f"{str(payload)[:300]}")
    except Exception:  # noqa: BLE001 - ledger is best-effort
        pass
    emit_why(context, f"organ-bus:{kind or 'event'}",
             evidence={"src": event.get("src"),
                       "payload_keys": sorted(payload)[:10]},
             did="drained brain event from the organ bus",
             happened="recorded in why-ledger")
    return "why-ledger"


def _route_scheduler_event(context: Any, db: Any,
                           event: dict[str, Any]) -> str:
    """One dst=scheduler event. weakness.sandbox_build enqueues an
    upgrade proposal (the failure-loop/upgrade seam — delegated,
    not duplicated; UpgradeQueue dedupes exact re-files, so a
    retried drain is idempotent)."""
    from ..autonomy.why import emit_why
    kind = str(event.get("kind") or "")
    payload = event.get("payload") or {}
    if kind == "weakness.sandbox_build":
        from types import SimpleNamespace

        from ..agents.upgrade_queue import UpgradeQueue
        queue_context = SimpleNamespace(
            db=db, settings=getattr(context, "settings", None),
            extras=getattr(context, "extras", None) or {})
        subject = str(payload.get("subject") or "weakness")
        proposal = str(payload.get("proposal") or "")
        rationale = (proposal if len(proposal) >= 20 else
                     f"Approved weakness fix for {subject}: "
                     f"{proposal} (sandbox build requested)")
        migrate = getattr(db, "migrate", None)
        if callable(migrate):
            try:
                migrate()  # upgrade_proposals table on a fresh db
            except Exception:  # noqa: BLE001 - propose will surface it
                pass
        pid = UpgradeQueue(queue_context).propose(
            title=f"sandbox build: {subject}"[:120],
            rationale=rationale,
            patch_plan={"weakness_id": payload.get("weakness_id"),
                        "kind": payload.get("kind"),
                        "subject": subject, "sandbox": True},
            files=[], tests=[],
            source="weakness.sandbox_build")
        emit_why(context, f"organ-bus:{kind}",
                 evidence={"weakness_id": payload.get("weakness_id"),
                           "upgrade_proposal_id": pid},
                 did="drained weakness.sandbox_build",
                 happened=f"enqueued upgrade proposal {pid}")
        return "upgrade_queue"
    try:
        from ..agents.autonomy_ledger import record_ledger
        record_ledger(db, "organ-bus", kind or "event",
                      str(event.get("id") or ""),
                      f"{event.get('src')} -> scheduler {kind}: "
                      f"{str(payload)[:300]}")
    except Exception:  # noqa: BLE001
        pass
    emit_why(context, f"organ-bus:{kind or 'event'}",
             evidence={"src": event.get("src")},
             did="drained scheduler event from the organ bus",
             happened="recorded in why-ledger")
    return "why-ledger"


def drain_organ_bus(context: Any, *, db: Any = None,
                    limit: int | None = None) -> dict[str, Any]:
    """Drain dst=brain + dst=scheduler organ events and deliver
    pending presence surfaces. Idempotent (consumed events never
    re-deliver; upgrade filing dedupes), failure-isolated per
    event (a failing handler releases the event for a bounded
    retry, then dead-letters it), counts reported."""
    from .. import organs as _organs
    from ..autonomy.knobs import knob_int
    from ..autonomy.presence import deliver_pending_surfaces

    settings = getattr(context, "settings", None)
    if db is None:
        db = getattr(context, "db", None) or _db(context)
    _organs.configure_organ_bus(settings=settings)
    if limit is None:
        limit = knob_int(settings, "organ_bus_drain_limit", 50)
    max_attempts = max(1, knob_int(
        settings, "organ_bus_max_attempts", 3))
    report: dict[str, Any] = {
        "ok": True, "brain": 0, "scheduler": 0, "routes": {},
        "failed": 0, "released": 0, "dead_lettered": 0,
        "presence": None}
    for dst, router in (("brain", _route_brain_event),
                        ("scheduler", _route_scheduler_event)):
        try:
            events = _organs.drain(db, dst, limit=int(limit))
        except Exception as exc:  # noqa: BLE001 - one dst never kills
            report["failed"] += 1
            report.setdefault("errors", []).append(
                f"drain {dst}: {exc}")
            continue
        for event in events:
            try:
                route = router(context, db, event)
            except Exception as exc:  # noqa: BLE001 - isolate per event
                report["failed"] += 1
                attempts = int((event.get("payload") or {}).get(
                    "_drain_attempts") or 0) + 1
                if attempts < max_attempts and _organs.release(
                        db, event):
                    report["released"] += 1
                else:
                    report["dead_lettered"] += 1
                report.setdefault("errors", []).append(
                    f"{dst}/{event.get('kind')}: {exc}"[:200])
                continue
            report[dst] += 1
            report["routes"][route] = report["routes"].get(route, 0) + 1
    try:
        report["presence"] = deliver_pending_surfaces(
            db, context=context, settings=settings)
    except Exception as exc:  # noqa: BLE001
        report["presence"] = {"ok": False, "error": str(exc)}
    report["pending"] = {
        dst: _organs.pending_count(db, dst)
        for dst in ("brain", "scheduler")}
    return report


def ensure_organ_bus_drain_job(context_or_scheduler: Any,
                               scheduler: Any = None, *,
                               spec: str = ORGAN_BUS_DRAIN_SPEC) -> Any:
    """Register the organ-bus drainer job. Idempotent by job name
    (mirrors ensure_unified_scheduler_job). Accepts a context (with
    extras['scheduler']) or a bare scheduler. Runtime boot wiring
    calls this; best-effort, never raises."""
    if scheduler is None:
        extras = getattr(context_or_scheduler, "extras", None)
        if isinstance(extras, dict) and extras.get("scheduler"):
            scheduler = extras["scheduler"]
        elif hasattr(context_or_scheduler, "list_jobs"):
            scheduler = context_or_scheduler
    if scheduler is None:
        return None
    try:
        for job in (scheduler.list_jobs() or []):
            name = (job.get("name") if isinstance(job, dict)
                    else getattr(job, "name", None))
            if name == ORGAN_BUS_DRAIN_JOB:
                job_spec = (job.get("spec") if isinstance(job, dict)
                            else getattr(job, "spec", None))
                if job_spec == spec:
                    return job
                try:
                    scheduler.remove(
                        job.get("id") if isinstance(job, dict)
                        else getattr(job, "id", None))
                except Exception:  # noqa: BLE001
                    pass
                break
        return scheduler.add(ORGAN_BUS_DRAIN_JOB, spec, "tool",
                             {"tool": ORGAN_BUS_DRAIN_TOOL,
                              "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
