"""RuntimeCognitionMixin: /cognition, /agency, /autonomy, /braineval.

Chat faces of the cognition inspection surface + agency/autonomy
parity with the CLI. These kinds ARE in the control catalog
(CONTROL_COMMANDS + COMMAND_DETAILS in social/chat/control.py),
but runtime.py routes them through a pre-parse interception — the
same shape as /proposals — so the full tail reaches the handler,
owner-gated there. Replies are designed system messages: framed
(output_style), every command individually copyable on its own line
(buttons derive from those lines), Home (/menu) last.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from ...core.logging_setup import get_logger

_log = get_logger(__name__)


def _render(title: str, body: str, commands: list[str]) -> str:
    seen: list[str] = []
    for cmd in commands:
        if cmd and cmd not in seen and cmd != "/menu":
            seen.append(cmd)
    seen.append("/menu")
    # Each command on its own copyable line, Home last — the same
    # shape render_cognition_reply uses for /cognition. Buttons
    # derive (mine) from these lines; dropping them (wave 64)
    # removed BOTH the copyable text and anything to mine, so
    # /agency, /autonomy and /braineval replies carried no
    # actionable next step at all.
    text = "\n".join([body, "", "├─ actions ─────────────"]
                     + [f"`{cmd}`" for cmd in seen])
    try:
        from ...social.chat.output_style import frame_panel
        return frame_panel(title, text, kind="system")
    except Exception:  # noqa: BLE001 — art never breaks the reply
        return f"╭─ {title} ─────\n{text}\n╰──────────────────"


# Slice 139: the L5 tick providers for one cognition verb, injected
# into the L3 engine (the slice-112 ``frame=`` shape) — this L5
# runtime owns the organs, so it passes them down instead of the
# engine importing them. Only the verb that needs a tick pays its
# import; a tick whose import fails stays unwired and the engine
# reports that honestly instead of crashing chat. Verbs that need
# no tick get ``None`` (the engine then consults the boot registry).
_COGNITION_TICK_VERBS = (
    "weakness_approve", "golden_run", "mission_health",
    "braineval_feed", "proposal_approve",
)


def _cognition_ticks_for(verb: str) -> dict[str, Any] | None:
    """L5 tick providers for one ``/cognition`` verb (slice 139).

    The twin of the helper in ``cmdline/commands/cognition.py`` —
    the CLI is the other direct caller that injects instead of
    relying on the boot registry.
    """
    if verb not in _COGNITION_TICK_VERBS:
        return None
    ticks: dict[str, Any] = {}
    if verb == "weakness_approve":
        try:
            from ...autonomy.weakness import weakness_approve

            ticks["weakness_approve"] = weakness_approve
        except Exception:  # noqa: BLE001 — unwired tick is honest
            _log.debug("weakness_approve tick unavailable",
                       exc_info=True)
    elif verb == "golden_run":
        try:
            from ...missions.golden import run_golden_suite

            ticks["golden_run"] = run_golden_suite
        except Exception:  # noqa: BLE001 — unwired tick is honest
            _log.debug("golden_run tick unavailable", exc_info=True)
    elif verb == "mission_health":
        try:
            from ...missions.golden import mission_health_tick

            ticks["mission_health"] = mission_health_tick
        except Exception:  # noqa: BLE001 — unwired tick is honest
            _log.debug("mission_health tick unavailable", exc_info=True)
    elif verb == "braineval_feed":
        try:
            from ..improvement import braineval_feed_tick

            ticks["braineval_feed"] = braineval_feed_tick
        except Exception:  # noqa: BLE001 — unwired tick is honest
            _log.debug("braineval_feed tick unavailable", exc_info=True)
    elif verb == "proposal_approve":
        try:
            from ..upgrade_queue import UpgradeQueue

            ticks["upgrade_queue"] = UpgradeQueue
        except Exception:  # noqa: BLE001 — unwired tick is honest
            _log.debug("upgrade_queue tick unavailable", exc_info=True)
    return ticks


class RuntimeCognitionMixin:
    """RuntimeCognitionMixin for :class:`PartnerRuntime`."""

    # ── /cognition ────────────────────────────────────────────────────
    def _control_cognition(self, tail: str, chat_key: str = "") -> str:
        """``/cognition [failures|calibration|thresholds|trajectories|
        thinking [id]|abstention|lessons|proposals [approve <n>]|
        weakness approve <id>]`` — thin shell over
        cognition.surfaces.cognition_action."""
        from ...cognition.surfaces import (
            cognition_action, render_cognition_reply)
        # Slice 112: the framer is injected, not imported by the L3
        # cognition engine — this L5 runtime owns the style layer,
        # so it passes frame_panel down (render_cognition_reply
        # falls back to its plain panel without one).
        from ...social.chat.output_style import frame_panel

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "overview"
        rest = parts[1:]
        kw: dict[str, Any] = {}
        if verb == "proposals" and rest and rest[0].lower() == "approve":
            verb = "proposal_approve"
            ref = rest[1] if len(rest) > 1 else ""
            if ref.isdigit():
                kw["index"] = int(ref)
            else:
                kw["cluster_key"] = ref
        elif verb == "weakness" and rest and rest[0].lower() == "approve":
            verb = "weakness_approve"
            kw["weakness_id"] = rest[1] if len(rest) > 1 else ""
        elif verb == "thinking" and rest:
            kw["plan_id"] = rest[0]
        elif verb == "trajectories" and rest:
            kw["task_kind"] = rest[0]
            if len(rest) > 1:
                kw["candidates"] = rest[1]
        # Slice 139: the L5 tick organs are injected (see
        # _cognition_ticks_for above) — the L3 engine never imports
        # them, and the chat path works at both runtime construction
        # sites (bot + voice) with no boot dependency.
        result = cognition_action(verb, context=self.context,
                                  ticks=_cognition_ticks_for(verb), **kw)
        return render_cognition_reply(result, frame=frame_panel)

    # ── /agency ───────────────────────────────────────────────────────
    def _control_agency(self, tail: str, chat_key: str = "") -> str:
        """``/agency status|initiatives|views|shift`` — read-only
        views over agency/views.py + InitiativeStore; shift runs one
        agency worker shift (background by default; knob
        ``agency_shift_mode`` = background|sync)."""
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "status"
        commands = ["/agency status", "/agency initiatives",
                    "/agency views", "/agency shift"]
        try:
            from ...agency.initiatives import InitiativeStore
            from ...agency.views import (
                now_view, reconciled_agenda, since_view)

            store = InitiativeStore(self.context.db)
            if verb == "initiatives":
                rows = store.list_active()
                lines = [f"🧭 agency initiatives ({len(rows)} active)"]
                for item in rows[:15]:
                    lines.append(
                        f"• [{item.status}] {str(item.outcome)[:80]}"
                        + (f" — next: {str(item.next_action)[:60]}"
                           if item.next_action else "")
                        + (f" ⛔ {str(item.blocker)[:60]}"
                           if item.blocker else ""))
                if not rows:
                    lines.append("No active initiatives.")
                return _render("agency initiatives",
                               "\n".join(lines), commands)
            if verb == "views":
                now = now_view(store)
                since = since_view(store, since_ts=time.time() - 86400)
                agenda = reconciled_agenda(store)
                lines = [
                    "🧭 agency views",
                    f"now: {len(now['running'])} running, "
                    f"{len(now['waiting'])} waiting, "
                    f"{now['queued']} queued "
                    f"({now['total_active']} active)",
                    f"last 24h: {since['events']} events "
                    f"{since['by_kind']}",
                    f"agenda: {agenda['open']} open, "
                    f"{agenda['closed']} closed",
                ]
                for item in now["running"][:8]:
                    lines.append(f"▶ {str(item['outcome'])[:70]}"
                                 f" ({item['owner']})")
                for item in now["waiting"][:8]:
                    lines.append(f"⏸ {str(item['outcome'])[:70]}"
                                 f" — {str(item['blocker'])[:60]}")
                return _render("agency views", "\n".join(lines), commands)
            if verb == "shift":
                return self._agency_shift(commands)
            # status (default)
            now = now_view(store)
            agency = getattr(self, "_agency", None)
            readiness = {}
            if isinstance(agency, dict):
                readiness = agency.get("readiness") or {}
            lines = [
                "🧭 agency status",
                f"active initiatives: {now['total_active']} "
                f"({len(now['running'])} running, "
                f"{len(now['waiting'])} waiting, {now['queued']} queued)",
            ]
            if readiness:
                ready = sum(1 for v in readiness.values()
                            if v == "ready" or v is True)
                lines.append(f"systems ready: {ready}/{len(readiness)}")
            else:
                lines.append("composition readiness: not booted "
                             "in this process")
            return _render("agency status", "\n".join(lines), commands)
        except Exception as exc:  # noqa: BLE001 — never crash chat
            return _render("agency", f"agency surface failed: {exc}",
                           commands)

    def _agency_shift(self, commands: list[str]) -> str:
        from ...cognition.surfaces import knob

        settings = getattr(self.context, "settings", None)
        mode = str(knob(settings, "agency_shift_mode",
                        "background")).lower()

        def _run() -> dict[str, Any]:
            from ...agency.systems import ActiveSystems
            from ...agency.wiring import compose_agency
            comp = compose_agency(self.context, db=self.context.db)
            systems = ActiveSystems(
                db=self.context.db, adapters=comp["adapters"],
                authority=comp["authority"],
                research_organ=comp["research_organ"],
                wisdom_organ=comp["wisdom_organ"],
                impossible=comp["impossible"])
            return systems.work_shift(
                max_turns=ActiveSystems.SHIFT_TURN_ALLOWANCE)

        if mode == "sync":
            try:
                shift = _run()
                turns = (shift.get("cycle") or {}).get("turns", 0)
                return _render(
                    "agency shift",
                    f"🧭 agency shift done — {turns} turn(s) worked.",
                    commands)
            except Exception as exc:  # noqa: BLE001
                return _render("agency shift",
                               f"agency shift failed: {exc}", commands)
        threading.Thread(
            target=lambda: _run(), name="agency-shift-chat",
            daemon=True).start()
        return _render(
            "agency shift",
            "🧭 agency shift started in the background — "
            "/agency status for the result.",
            commands)

    # ── /autonomy ─────────────────────────────────────────────────────
    def _control_autonomy(self, tail: str, chat_key: str = "") -> str:
        """``/autonomy status|tick|on|off`` — chat parity with
        ``nm autonomy`` (same CognitiveLoop + durable dial). Turning
        it on also registers the cognitive/golden/health/braineval
        jobs (cognitive job registration on autonomy-on)."""
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "status"
        commands = ["/autonomy status", "/autonomy tick",
                    "/autonomy on", "/autonomy off", "/cognition"]
        try:
            from ..cognition import (
                CognitiveLoop, autonomy_enabled, set_autonomy_enabled)

            if verb in ("on", "enable"):
                set_autonomy_enabled(self.context, True)
                self._register_cognition_jobs(
                    getattr(self, "_scheduler", None))
                return _render(
                    "autonomy",
                    "🤖 autonomy: ON (persisted for the next boot; "
                    "cognitive jobs registered)", commands)
            if verb in ("off", "disable"):
                set_autonomy_enabled(self.context, False)
                return _render(
                    "autonomy",
                    "🤖 autonomy: OFF (persisted for the next boot)",
                    commands)
            if verb == "tick":
                tick = CognitiveLoop(self.context).tick()
                stages = tick.get("stages", {})
                bits = ", ".join(
                    f"{name}:{next(iter(st.keys()))}" if st
                    else f"{name}:ok"
                    for name, st in stages.items())
                return _render(
                    "autonomy tick",
                    f"🤖 cognitive loop tick in "
                    f"{tick.get('seconds', 0)}s — {bits}", commands)
            enabled = autonomy_enabled(self.context)
            status = CognitiveLoop(self.context).status()
            lines = [
                f"🤖 autonomy: {'ON' if enabled else 'OFF'} "
                f"(interval {status.get('interval_hours', 0)}h)",
            ]
            for key in ("runs", "last_tick", "budget"):
                if status.get(key) is not None:
                    lines.append(f"{key}: {str(status[key])[:120]}")
            return _render("autonomy status", "\n".join(lines), commands)
        except Exception as exc:  # noqa: BLE001
            return _render("autonomy",
                           f"autonomy surface failed: {exc}", commands)

    # ── /braineval ────────────────────────────────────────────────────
    def _control_braineval(self, tail: str, chat_key: str = "") -> str:
        """``/braineval [status|last|compare|run [rung]]`` — chat
        parity with ``nm braineval``. Run defaults to background
        (knob ``braineval_chat_run_mode`` = background|sync)."""
        from ...cognition.surfaces import knob

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "status"
        commands = ["/braineval status", "/braineval last",
                    "/braineval compare", "/braineval run"]
        try:
            from ..braineval import BrainEvalEngine
            from ..braineval.report import render_run

            engine = BrainEvalEngine(self.context)
            if verb == "last":
                return _render("braineval last",
                               engine.render_last(), commands)
            if verb == "compare":
                return _render("braineval compare",
                               engine.render_compare(
                                   parts[1] if len(parts) > 1 else "",
                                   parts[2] if len(parts) > 2 else ""),
                               commands)
            if verb == "run":
                settings = getattr(self.context, "settings", None)
                rung = parts[1] if len(parts) > 1 else str(
                    knob(settings, "braineval_rung", "chain"))
                mode = str(knob(settings, "braineval_chat_run_mode",
                                "background")).lower()
                if mode == "sync":
                    run = engine.run(rung)
                    body = run.get("error") or render_run(run)
                    return _render("braineval run", body, commands)
                threading.Thread(
                    target=lambda: engine.run(rung),
                    name="braineval-chat", daemon=True).start()
                return _render(
                    "braineval run",
                    f"🧪 braineval run ({rung}) started in the "
                    "background — /braineval last when it lands.",
                    commands)
            return _render("braineval status",
                           engine.render_status(), commands)
        except Exception as exc:  # noqa: BLE001
            return _render("braineval",
                           f"braineval surface failed: {exc}", commands)

    # ── boot wiring ───────────────────────────────────────────────────
    def _register_cognition_jobs(self, scheduler: Any) -> dict[str, Any]:
        """Register this round's durable jobs (idempotent, best
        effort): organ-bus drain (chunk2's registrar, imported
        defensively by name), golden weekly, mission health,
        braineval weekly. Called at boot and on autonomy-on."""
        settings = getattr(getattr(self, "context", None),
                           "settings", None)
        out: dict[str, Any] = {}
        if scheduler is None:
            return out
        # Organ-bus drain: chunk2 exposes ensure_organ_bus_drain_job
        # (module TBD there) — try the likely homes by name.
        drain = None
        for module_name in ("nomorals.autonomy.organs",
                            "nomorals.organs",
                            "nomorals.autonomy.wiring",
                            "nomorals.tools.autonomy"):
            try:
                import importlib
                module = importlib.import_module(module_name)
                drain = getattr(module, "ensure_organ_bus_drain_job",
                                None)
                if drain is not None:
                    break
            except Exception:  # noqa: BLE001 — try next home
                continue
        if drain is not None:
            try:
                out["organ_bus_drain"] = drain(scheduler)
            except Exception as exc:  # noqa: BLE001
                _log.warning("organ bus drain job not registered: %s",
                             exc)
        else:
            _log.info("ensure_organ_bus_drain_job not present yet — "
                      "organ-bus drain wiring deferred to its chunk")
            out["organ_bus_drain"] = None
        try:
            from ...missions.golden import (
                ensure_golden_job, ensure_mission_health_job)
            out["golden"] = ensure_golden_job(scheduler,
                                              settings=settings)
            out["mission_health"] = ensure_mission_health_job(
                scheduler, settings=settings)
        except Exception as exc:  # noqa: BLE001
            _log.warning("golden/health jobs not registered: %s", exc)
        try:
            from ..improvement import ensure_braineval_job
            out["braineval"] = ensure_braineval_job(
                scheduler, settings=settings)
        except Exception as exc:  # noqa: BLE001
            _log.warning("braineval job not registered: %s", exc)
        return out
