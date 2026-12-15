"""Error system wiring — one bundle, one boot hook, zero-cost when unwired.

The machinery lives in :mod:`incidents`, :mod:`selfheal`, :mod:`budgets`
and :mod:`degradation`. This module is the *wiring*: it builds the bundle
with a persistent journal, exposes a module-level accessor so subsystems
(LLM router, telegram, voice, scheduler) can record heartbeats without
importing each other, and declares the default degradation ladders and
supervised workers.

Subsystems call :func:`heartbeat` / :func:`record_error`. Both are no-ops
until :func:`set_error_system` runs at boot — so importing this module
costs nothing and un-wired code paths stay fast.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .budgets import BudgetManager
from .degradation import DegradationLadder, LadderManager, Rung
from .failures import record_failure
from .incidents import IncidentJournal
from .logging_setup import get_logger
from .selfheal import SelfHealingExecutor, SubsystemSupervisor

_log = get_logger(__name__)


@dataclass
class ErrorSystem:
    """The whole error-catching apparatus, one object."""

    journal: IncidentJournal
    budgets: BudgetManager
    ladders: LadderManager
    #: The agent context the ladders were wired against (composition
    #: root). Callers that wrap the context's own resources (e.g. the
    #: llm Brain over ``context.router``) check identity against this
    #: before routing through a ladder — a ladder's rung 0 IS the
    #: context's router/gateway, never a private chain.
    context: Any = None
    supervisors: dict[str, SubsystemSupervisor] = field(default_factory=dict)
    _healers: dict[str, SelfHealingExecutor] = field(default_factory=dict)
    #: Subsystems currently frozen by budget enforcement (see
    #: :meth:`enforce_budgets`). A frozen subsystem's breaker is held
    #: open, so tool calls through its healer fail fast instead of
    #: burning more budget.
    _frozen: set[str] = field(default_factory=set)

    def supervisor_for(self, subsystem: str) -> SubsystemSupervisor:
        with _lock:
            sup = self.supervisors.get(subsystem)
            if sup is None:
                sup = SubsystemSupervisor(subsystem, journal=self.journal)
                self.supervisors[subsystem] = sup
            return sup

    def healer_for(self, subsystem: str) -> SelfHealingExecutor:
        """Per-subsystem self-healing executor (created on demand)."""
        with _lock:
            h = self._healers.get(subsystem)
            if h is None:
                from .error_intelligence import shared_intelligence
                from .limits import env_float, env_limit
                from .retry import CircuitBreaker

                # Every subsystem gets a breaker: a chronically failing rung
                # (the rendered browser on a box that cannot launch it) must
                # fail fast after N consecutive failures and stay open for
                # the cooldown — the executor on its own re-escalates every
                # failure forever, which is the loop that wedged the bot.
                # Knobs: NM_ERROR_BREAKER_THRESHOLD / NM_ERROR_BREAKER_RESET_S
                # (0 = unlimited = the breaker never opens on its own).
                _threshold = env_limit("NM_ERROR_BREAKER_THRESHOLD", 5)
                _reset = env_float("NM_ERROR_BREAKER_RESET_S", 300.0)
                breaker = CircuitBreaker(
                    name=subsystem,
                    failure_threshold=(_threshold if _threshold > 0
                                       else 2 ** 31),
                    reset_timeout=(_reset if _reset > 0 else 2 ** 31))
                h = SelfHealingExecutor(
                    subsystem, journal=self.journal, breaker=breaker,
                    intelligence=shared_intelligence())
                self._healers[subsystem] = h
            return h

    def health(self) -> dict[str, Any]:
        """One snapshot for dashboards and the system_health tool."""
        try:
            alerts = self.budgets.check_all()
        except Exception:  # noqa: BLE001 - health must never raise
            alerts = []
        try:
            budget_status = self.budgets.status_all()
        except Exception:  # noqa: BLE001
            budget_status = {}
        try:
            ladder_status = self.ladders.status_all()
            degraded = self.ladders.degraded_subsystems()
        except Exception:  # noqa: BLE001
            ladder_status, degraded = {}, []
        try:
            top_failing = self.journal.top_failing(window_s=86400)
        except Exception:  # noqa: BLE001
            top_failing = []
        try:
            top_subsystems = self.journal.top_subsystems(window_s=86400)
        except Exception:  # noqa: BLE001
            top_subsystems = []
        try:
            mttr = self.journal.mttr(window_s=86400)
        except Exception:  # noqa: BLE001
            mttr = {}
        try:
            from .error_intelligence import shared_intelligence

            top_groups = shared_intelligence().top_groups(5)
        except Exception:  # noqa: BLE001 - KB read is best-effort
            top_groups = []
        frozen = sorted(self._frozen)
        ok = not alerts and not degraded and not frozen
        return {
            "ok": ok,
            "alerts": [
                {"subsystem": a.subsystem, "rule": a.rule,
                 "severity": a.severity, "detail": a.message}
                for a in alerts
            ],
            "degraded_subsystems": degraded,
            "frozen_subsystems": frozen,
            "top_error_groups": [
                {"fingerprint": g.get("fingerprint"),
                 "exc_type": g.get("exc_type"),
                 "count": g.get("count"), "status": g.get("status"),
                 "severity": g.get("severity")}
                for g in top_groups
            ],
            "budgets": budget_status,
            "ladders": ladder_status,
            "top_failing_24h": [
                {"signature": f.get("signature"), "subsystem": f.get("subsystem"),
                 "failures": f.get("n"), "last": f.get("last_ts")}
                for f in top_failing[:10]
            ],
            "top_subsystems_24h": top_subsystems[:10],
            "mttr_24h": mttr,
            "supervised": sorted(self.supervisors),
        }

    def format_health(self, *, color: bool | None = None,
                      theme: Any = None) -> str:
        """A styled one-screen health report for chat and dashboards."""
        from .style import paint, supports_color, status_dot, header

        if color is None:
            color = supports_color()
        snap = self.health()
        dot = status_dot("ok" if snap["ok"] else "error", theme, color=color)
        lines = [header(f"{dot} system health", theme, color=color), ""]
        alerts = snap["alerts"]
        if alerts:
            lines.append(paint("ALERTS", "label", theme, color=color))
            for a in alerts[:8]:
                lines.append(f"  {paint(a['subsystem'], 'error', theme, color=color)}"
                             f" [{a['severity']}] {a['rule']}: {a['detail']}")
            lines.append("")
        degraded = snap["degraded_subsystems"]
        if degraded:
            lines.append(paint("DEGRADED", "label", theme, color=color))
            for d in degraded:
                lines.append(f"  {paint(str(d), 'warn', theme, color=color)}")
            lines.append("")
        top = snap["top_subsystems_24h"]
        if top:
            lines.append(paint("HOT SUBSYSTEMS (24h)", "label", theme, color=color))
            for s in top[:6]:
                lines.append(
                    f"  {paint(s['subsystem'], 'info', theme, color=color)}: "
                    f"{s['n']} incidents ({s['share']:.0%} of total), "
                    f"worst {s['worst_severity']}")
            lines.append("")
        mttr = snap["mttr_24h"] or {}
        if mttr.get("recovered"):
            lines.append(paint("RECOVERY (24h)", "label", theme, color=color))
            lines.append(f"  MTTR {mttr['mean_human']} (median {mttr['median_human']}), "
                         f"{mttr['recovered']} recovered / {mttr['open']} open")
            lines.append("")
        if snap["ok"] and not top:
            lines.append(paint("all quiet — no alerts, no incidents in 24h",
                               "ok", theme, color=color))
        try:
            from .failure_registry import failure_status
            fstat = failure_status(limit=5)
            fdomains = [d for d in fstat["domains"] if d["total"] > 0]
            lines.append("")
            lines.append(paint("FAILURE LEDGERS", "label", theme, color=color))
            if fdomains:
                top_domains = sorted(fdomains, key=lambda d: -d["total"])[:6]
                for d in top_domains:
                    lines.append(
                        f"  {paint(d['namespace'], 'info', theme, color=color)}: "
                        f"{d['total']} total, {d['recent_24h']} in 24h")
                if fstat.get("journal") == "ok":
                    lines.append(
                        f"  unresolved (24h, no verified fix): "
                        f"{fstat['unresolved_count']}; auto-healed "
                        f"(verified): {fstat['auto_healed_count']}")
            else:
                lines.append(paint("  no failures recorded in any domain",
                                   "ok", theme, color=color))
        except Exception:  # noqa: BLE001 - ledger section never breaks health
            pass
        return "\n".join(lines).rstrip()

    def boot_report(self) -> dict[str, Any]:
        """What the operator needs to know about errors at boot.

        Top failing signatures (24h), top learned error groups with
        lifecycle status, and every non-ok budget policy action. This
        is what the EI system knew at boot — previously it never ran
        at boot at all, so a box could restart into the same fire it
        died in without a word. Never raises.
        """
        out: dict[str, Any] = {
            "top_failing_24h": [], "top_groups": [], "policy": {},
            "incidents_24h": 0,
        }
        try:
            out["top_failing_24h"] = [
                {"signature": f.get("signature"),
                 "subsystem": f.get("subsystem"),
                 "failures": f.get("n"), "last": f.get("last_ts")}
                for f in self.journal.top_failing(window_s=86400, limit=5)
            ]
        except Exception:  # noqa: BLE001 - report never breaks boot
            pass
        try:
            subs = self.journal.top_subsystems(window_s=86400, limit=50)
            out["incidents_24h"] = sum(int(s.get("n") or 0) for s in subs)
        except Exception:  # noqa: BLE001
            pass
        try:
            from .error_intelligence import shared_intelligence

            out["top_groups"] = [
                {"fingerprint": g.get("fingerprint"),
                 "exc_type": g.get("exc_type"),
                 "count": g.get("count"), "status": g.get("status"),
                 "severity": g.get("severity"),
                 "last_seen": g.get("last_seen")}
                for g in shared_intelligence().top_groups(5)
            ]
        except Exception:  # noqa: BLE001
            pass
        try:
            out["policy"] = {
                sub: {"action": action, "detail": msg}
                for sub, (action, msg)
                in self.budgets.policy_actions().items()
                if action != "ok"
            }
        except Exception:  # noqa: BLE001
            pass
        return out

    def format_boot_report(self) -> str:
        """One boot-log block from :meth:`boot_report`."""
        rep = self.boot_report()
        lines = ["error system — boot report:"]
        lines.append(f"  incidents (24h): {rep['incidents_24h']}")
        for f in rep["top_failing_24h"]:
            lines.append(
                f"  top failure: {f.get('subsystem')} "
                f"{f.get('signature', '')[:48]} x{f.get('failures')}")
        for g in rep["top_groups"]:
            lines.append(
                f"  group [{g.get('status')}]: {g.get('exc_type')} "
                f"x{g.get('count')} ({str(g.get('fingerprint', ''))[:16]})")
        for sub, pol in rep["policy"].items():
            lines.append(f"  budget {sub}: {pol['action']} — {pol['detail']}")
        if (not rep["top_failing_24h"] and not rep["top_groups"]
                and not rep["policy"]):
            lines.append("  all quiet — no failures or open groups in 24h")
        return "\n".join(lines)

    def enforce_budgets(self) -> list[dict[str, Any]]:
        """Enforce error-budget policy actions — the teeth.

        ``policy_action()`` used to be computed and never acted on.
        Now: ``freeze`` trips the subsystem's breaker open (traffic
        fails fast instead of burning more budget) and marks the
        subsystem frozen in health/digest; ``warn`` is reported for
        the digest. A subsystem whose policy recovers is unfrozen and
        its breaker reset, so a freeze is a pause, not a latch.

        Deliberately NOT journalled: budgets count journal incidents,
        so recording the freeze as an incident would feed the same
        ratio that froze it — a freeze that can never thaw. The
        evidence lives in the log lines here and in the digest
        receipt, not in the journal. Returns the enforced actions.
        Never raises.
        """
        actions: list[dict[str, Any]] = []
        try:
            policies = self.budgets.policy_actions()
        except Exception:  # noqa: BLE001 - enforcement never breaks callers
            return actions
        for subsystem, (action, message) in policies.items():
            try:
                if action == "freeze":
                    healer = self.healer_for(subsystem)
                    if healer.breaker is not None:
                        healer.breaker.trip(
                            f"error budget exhausted: {message}")
                    self._frozen.add(subsystem)
                    _log.error(
                        "error budget FROZE %s — breaker open: %s",
                        subsystem, message)
                    actions.append({"subsystem": subsystem,
                                    "action": "freeze", "detail": message})
                elif action == "warn":
                    actions.append({"subsystem": subsystem,
                                    "action": "warn", "detail": message})
                elif subsystem in self._frozen:
                    # Policy recovered: thaw.
                    healer = self.healer_for(subsystem)
                    if healer.breaker is not None:
                        healer.breaker.reset()
                    self._frozen.discard(subsystem)
                    _log.info("error budget recovered — unfroze %s",
                              subsystem)
                    actions.append({"subsystem": subsystem,
                                    "action": "unfrozen",
                                    "detail": message})
            except Exception as exc:  # noqa: BLE001 - one subsystem never blocks the rest
                _log.warning("budget enforcement failed for %s: %s",
                             subsystem, exc)
        return actions

    def run_digest(self) -> dict[str, Any]:
        """One daily digest pass: enforce budgets, prune retention,
        snapshot health. This is the job the daily ``error digest``
        tick runs (06:30). Returns the digest dict. Never raises.
        """
        actions: list[dict[str, Any]] = []
        pruned: dict[str, int] = {"incidents": 0, "recoveries": 0}
        try:
            actions = self.enforce_budgets()
        except Exception:  # noqa: BLE001 - digest never breaks the scheduler
            pass
        try:
            pruned = self.journal.prune_retention()
        except Exception:  # noqa: BLE001
            pass
        try:
            health = self.health()
        except Exception:  # noqa: BLE001
            health = {"ok": True}
        return {
            "ts": time.time(),
            "ok": bool(health.get("ok", True)),
            "health": health,
            "budget_actions": actions,
            "pruned": pruned,
            "top_failing_24h": health.get("top_failing_24h", []),
            "top_error_groups": health.get("top_error_groups", []),
        }

    def close(self) -> None:
        for sup in list(self.supervisors.values()):
            try:
                sup.stop_all()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.journal.close()
        except Exception:  # noqa: BLE001
            pass


def build_error_system(
    settings: Any = None,
    *,
    context: Any = None,
    kv_factory: Callable[[Any], Any] | None = None,
    message_factory: Callable[[str], Any] | None = None,
    tts_factory: Callable[[Any, str], Any] | None = None,
    tts_probe: Callable[[], bool] | None = None,
) -> ErrorSystem:
    """Build the bundle with a persistent journal.

    Journal lives at ``<home>/data/error_journal.db`` (next to the main
    DB) so incident memory survives restarts. ``settings`` may be None in
    tests — then the journal falls back to ``:memory:``.

    ``context`` is the agent context under construction: the ladder
    handlers resolve ``router`` / ``gateway`` / ``db`` from it LAZILY at
    call time, so resources attached after this build (the router is
    built before, the gateway only exists once the partner runtime
    starts) are still reachable. Without it the ladders register but
    their rung 0s can only fail honestly ("no LLM router on context").

    ``kv_factory`` / ``message_factory`` / ``tts_factory`` /
    ``tts_probe`` are injected by the composition root (see
    :func:`register_default_ladders`): the kernel may not import the
    storage / llm / voice layers. None means the rungs that need them
    fail honestly instead of persisting / building messages.
    """
    journal_path = ":memory:"
    if settings is not None:
        try:
            home = Path(os.path.expanduser(
                getattr(settings, "home", "~/.nomorals"))).resolve()
            data_dir = home / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            journal_path = str(data_dir / "error_journal.db")
        except Exception as exc:  # noqa: BLE001 - never break boot
            _log.warning("error journal dir unavailable (%s); using :memory:", exc)
            journal_path = ":memory:"
    journal = IncidentJournal(path=journal_path)
    budgets = BudgetManager(journal=journal, on_alert=_on_budget_alert)
    ladders = LadderManager()
    es = ErrorSystem(journal=journal, budgets=budgets, ladders=ladders,
                     context=context)
    register_default_ladders(es, context, kv_factory=kv_factory,
                             message_factory=message_factory,
                             tts_factory=tts_factory, tts_probe=tts_probe)
    _log.info("error system built (journal=%s)", journal_path)
    return es


def _on_budget_alert(alert: Any) -> None:
    _log.warning("error budget alert: %s/%s %s",
                 getattr(alert, "subsystem", "?"),
                 getattr(alert, "rule", "?"),
                 getattr(alert, "message", ""))


# ── module-level current system ──────────────────────────────────────────

_lock = threading.RLock()
_current: ErrorSystem | None = None


def run_error_digest_once(context: Any = None) -> dict[str, Any]:
    """Daily error-digest pass (scheduler-tick twin).

    Enforces budgets, prunes the journal per retention, snapshots
    health. Returns ``{\"alerts\": [...], \"digest\": {...}}`` — the
    alerts are what the tick publishes to the owner; the digest is
    also persisted as a receipt at ``<home>/data/error-digest-last.json``
    so a digest that found nothing still leaves proof it ran. Takes
    the agent context (or None → the module-level current system).
    Never raises.
    """
    es = None
    if context is not None:
        es = getattr(context, "error_system", None)
    if es is None:
        es = get_error_system()
    if es is None:
        return {"alerts": [],
                "digest": {"ok": True, "reason": "error system not wired"}}
    digest = es.run_digest()
    alerts: list[str] = []
    for a in digest.get("budget_actions", []):
        if a.get("action") in ("freeze", "warn"):
            alerts.append(
                f"error budget {a['action']}: {a['subsystem']} — "
                f"{a.get('detail', '')}")
    for a in (digest.get("health", {}).get("alerts") or []):
        alerts.append(f"{a.get('subsystem')}: {a.get('rule')} — "
                      f"{a.get('detail', '')}")
    for sub in (digest.get("health", {}).get("frozen_subsystems") or []):
        alerts.append(f"subsystem FROZEN by error budget: {sub}")
    # Receipt: proof the digest ran, even when it found nothing.
    try:
        home = None
        if context is not None:
            home = getattr(getattr(context, "settings", None), "home", None)
        data_dir = Path(os.path.expanduser(home or "~/.nomorals")) / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "error-digest-last.json").write_text(
            json.dumps({"alerts": alerts, "digest": digest}, default=str,
                       indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 - receipt never breaks the digest
        pass
    return {"alerts": alerts, "digest": digest}


ERROR_DIGEST_JOB = "error digest"
ERROR_DIGEST_CRON = "30 6 * * *"  # daily 06:30


def ensure_error_digest_job(scheduler: Any) -> dict[str, Any]:
    """Register the daily error-digest job on the canonical scheduler.

    Idempotent by name via ``ensure_job`` upsert. The tick enforces
    budgets, prunes the journal per retention, and publishes anything
    that needs the owner.
    """
    from ..scheduler.ensure import ensure_job

    job = ensure_job(scheduler, ERROR_DIGEST_JOB,
                     f"cron {ERROR_DIGEST_CRON}",
                     "tool", {"tool": "__error_digest_tick__", "args": {}},
                     routine=True)
    return {"name": ERROR_DIGEST_JOB,
            "scheduled": job.get("status") == "created",
            "already_scheduled": job.get("status") != "created",
            "status": job.get("status"), "job_id": job.get("id")}


def set_error_system(es: ErrorSystem | None) -> None:
    global _current
    with _lock:
        _current = es
    if es is not None:
        # Boot seam: once the system exists, uncaught exceptions anywhere
        # (main thread, worker threads) route through EI + the journal
        # instead of vanishing into stderr. Best-effort, never breaks boot.
        try:
            from .error_hooks import install_error_hooks

            install_error_hooks()
        except Exception:  # noqa: BLE001 - hooks never break boot
            pass


def get_error_system() -> ErrorSystem | None:
    with _lock:
        return _current


def heartbeat(subsystem: str, ok: bool) -> None:
    """Record one success/failure event. No-op until boot wires the system."""
    es = get_error_system()
    if es is None:
        return
    try:
        es.journal.record_heartbeat(subsystem, ok=ok)
    except Exception as exc:  # noqa: BLE001 - telemetry must never break callers
        record_failure("error_system.heartbeat", exc)


def record_error(subsystem: str, exc: BaseException,
                 context: dict[str, Any] | None = None) -> None:
    """Record an incident. No-op until boot wires it.

    Recording only: this entry point carries no callable, so there
    is nothing for a healer to re-run. Healing happens where the
    failing operation itself is invoked — tool calls route through
    :meth:`ErrorSystem.healer_for` in the tool registry (doc 20 P2).
    """
    es = get_error_system()
    if es is None:
        return
    try:
        es.journal.record_incident(exc, subsystem=subsystem,
                                   context=context or {})
    except Exception as exc:  # noqa: BLE001
        record_failure("error_system.record_error", exc)


# ── default degradation ladders ──────────────────────────────────────────

def _llm_probe(router: Any) -> Callable[[], bool]:
    def probe() -> bool:
        try:
            if not router._chain():
                return False
            # A non-empty chain of COOLING providers is not a healed
            # primary: their /models endpoints answer while every chat
            # call is being skipped, and calling that "healthy" made
            # the ladder climb → fail → exhaust in a loop during
            # provider outages. Healthy means at least one provider
            # could actually be attempted now.
            all_cooling = getattr(router, "all_cooling_down", None)
            if callable(all_cooling) and all_cooling():
                return False
            return True
        except Exception:  # noqa: BLE001
            return False
    return probe


def _llm_breaker_hint(context: Any) -> Callable[[], float | None]:
    """Fast-fail window for the llm ladder's all-down circuit breaker.

    Resolves the router lazily (it attaches after registration) and
    reports the earliest provider-cooldown expiry — callers fast-fail
    until a provider could actually answer, then the ladder retries.
    None (no router / no signal) → the ladder's default window.
    """
    def hint() -> float | None:
        router = getattr(context, "router", None) if context else None
        if router is None:
            return None
        next_in = getattr(router, "next_available_in", None)
        if not callable(next_in):
            return None
        try:
            return float(next_in())
        except Exception:  # noqa: BLE001 - a broken hint must not break calls
            return None
    return hint


def _resolve_gateway(context: Any) -> Any | None:
    """Find the live chat gateway for a context (duck-typed mirror of
    ``agents.notifier.resolve_gateway`` — the kernel may not import the
    agents layer). The partner runtime stores the gateway in
    ``context.extras["gateway"]``; older/CLI code may set
    ``context.gateway`` directly. None when no gateway exists yet (it
    attaches after the error system is built — resolution is lazy, at
    call time, for exactly that reason)."""
    if context is None:
        return None
    gw = getattr(context, "gateway", None)
    if gw is not None:
        return gw
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            return extras.get("gateway")
    except Exception:  # noqa: BLE001 - resolution is best-effort
        pass
    return None


def _outbox_chat_ref(chat: Any) -> Any:
    """A duck-typed chat ref for ``Outbox.submit`` — no social-layer
    import in the kernel. ChatRef-shaped objects pass through untouched;
    a ``"platform:chat_id"`` key string is decomposed the same way
    ``ChatRef.parse`` + ``ChatRef.key`` would rebuild it, so the outbox
    topic matches the gateway's own submits for the same chat."""
    if not isinstance(chat, str):
        return chat
    from types import SimpleNamespace

    _platform, _, rest = chat.partition(":")
    return SimpleNamespace(key=chat, chat_id=rest, kind="dm", thread_id="")


def _chat_platform(chat: Any) -> str:
    platform = getattr(chat, "platform", None)
    if platform:
        return str(platform)
    if isinstance(chat, str):
        head, sep, _ = chat.partition(":")
        if sep and head:
            return head
    return "telegram"


def drain_tg_retry_queue(context: Any, gateway: Any, *,
                         kv_factory: Callable[[Any], Any] | None) -> int:
    """Move legacy ``tg_retry:`` KV rows into the gateway's durable outbox.

    The telegram ladder's last rung queues into the KV store when no
    gateway exists (gateway-less processes: CLI one-shots). Those rows
    had NO drainer — the rung's "will be delivered" promise was false.
    The partner runtime calls this once its gateway exists: each row is
    submitted to the durable outbox (whose own drain machinery delivers
    it, in order, with receipts) and removed from the KV store. Returns
    the number of rows moved. Never raises.
    """
    moved = 0
    try:
        db = getattr(context, "db", None) if context is not None else None
        if db is None or gateway is None or kv_factory is None:
            return 0
        outbox = getattr(gateway, "outbox", None)
        if outbox is None:
            return 0
        kv = kv_factory(db)
        for key in kv.keys("tg_retry:"):
            try:
                row = kv.get(key)
                if not isinstance(row, dict):
                    kv.delete(key)
                    continue
                chat = str(row.get("chat") or "")
                text = str(row.get("text") or "")
                if not chat or not text:
                    # Undeliverable row — drop it, don't wedge the queue.
                    kv.delete(key)
                    continue
                outbox.submit(platform=_chat_platform(chat),
                              chat=_outbox_chat_ref(chat), text=text,
                              durable_kind="ladder")
                kv.delete(key)
                moved += 1
            except Exception:  # noqa: BLE001 - one bad row never wedges the rest
                continue
    except Exception:  # noqa: BLE001 - draining is best-effort at boot
        return moved
    if moved:
        _log.info("tg_retry drain: moved %d queued message(s) into the "
                  "durable outbox", moved)
    return moved


def register_default_ladders(
    es: ErrorSystem,
    context: Any = None,
    *,
    kv_factory: Callable[[Any], Any] | None = None,
    message_factory: Callable[[str], Any] | None = None,
    tts_factory: Callable[[Any, str], Any] | None = None,
    tts_probe: Callable[[], bool] | None = None,
) -> None:
    """Declare ladders for the real subsystems.

    Rung 0 is always the primary path; lower rungs degrade honestly.
    Handlers receive the same args the primary got, and resolve their
    resources (router / gateway / db) from ``context`` LAZILY at call
    time — the gateway in particular only exists once the partner
    runtime has started, after the error system is built.

    ``kv_factory`` builds the KV store for the telegram queue rung
    (``kv_factory(db)``); ``message_factory`` builds the LLM request
    messages for a prompt (``message_factory(prompt)``); ``tts_factory``
    is the voice layer's synthesis entry point
    (``tts_factory(context, text) -> audio path``) and ``tts_probe``
    its health check. All are injected by the caller — the kernel must
    not import storage, llm or voice. When a factory is None, the rung
    that needs it fails fast with an honest error instead of silently
    degrading.
    """
    journal = es.journal

    # ── LLM: provider chain as a ladder ──
    def _llm_primary(prompt: str, **kw: Any) -> Any:
        router = getattr(context, "router", None) if context else None
        if router is None:
            raise RuntimeError("no LLM router on context")
        if kw.get("messages"):
            msgs = kw["messages"]
        elif message_factory is not None:
            msgs = message_factory(prompt)
        else:
            raise RuntimeError(
                "no message factory injected — cannot build LLM request")
        # timeout_s is the CALLER's bound (the Brain runs its own
        # bounded thread); it is not a router.chat kwarg — forwarding
        # it would leak into provider payloads.
        kw.pop("timeout_s", None)
        result = router.chat(msgs, **{k: v for k, v in kw.items()
                                      if k != "messages"})
        # The real router REPORTS total failure as a response object
        # (LLMResponse.error), it does not raise. A failed response is
        # a rung failure: step down so the outage is journaled and the
        # honesty clause — not a bare provider error — is what surfaces.
        if result is not None and getattr(result, "ok", True) is False:
            raise RuntimeError(
                str(getattr(result, "error", "")
                    or "LLM router reported failure"))
        return result

    def _llm_probe_lazy() -> bool:
        # Resolves the router at probe time: the probe must work even
        # when the router was attached after registration (and must say
        # "not healthy" while there is no router at all).
        router = getattr(context, "router", None) if context else None
        if router is None:
            return False
        return _llm_probe(router)()

    def _llm_cached(prompt: str, **kw: Any) -> Any:
        raise RuntimeError(
            "all LLM providers unavailable and no cached answer for this prompt")

    es.ladders.register(DegradationLadder("llm", rungs=[
        Rung("primary", _llm_primary,
             probe=(_llm_probe_lazy if context is not None else None)),
        Rung("cached", _llm_cached,
             capability_trade="no live model; answers unavailable",
             honesty="All language models are unreachable right now — "
                     "I can't generate a fresh answer."),
    ], journal=journal, exhausted_hint=_llm_breaker_hint(context)))

    # ── Telegram: live send → durable queue ──
    def _tg_primary(chat: str, text: str, **kw: Any) -> Any:
        gw = _resolve_gateway(context)
        if gw is None:
            raise RuntimeError("no chat gateway on context")
        # durable=False on purpose: rung 0 is the LIVE attempt. A
        # durable rung 0 would park the message in the outbox before
        # the ladder has decided to degrade — and rung 1 would then
        # queue a second copy. The gateway's classified inner retry
        # still applies to the direct path.
        kw.pop("durable", None)
        result = gw.send("telegram", chat, text, durable=False, **kw)
        # gateway.send reports failure on the result, it does not
        # raise — a failed result is a rung failure, never a success.
        if result is not None and getattr(result, "ok", True) is False:
            raise RuntimeError(
                str(getattr(result, "error", "")
                    or "chat gateway reported send failure"))
        return result

    def _tg_queued(chat: str, text: str, **kw: Any) -> Any:
        # Last rung: park the message somewhere that MECHANICALLY
        # delivers it later. First choice: the gateway's durable
        # outbox (pass #38) — rows drain in order on later sends, with
        # receipts. Fallback (no gateway anywhere — CLI processes): the
        # legacy KV queue, whose rows the partner runtime drains into
        # the outbox at boot (drain_tg_retry_queue).
        gw = _resolve_gateway(context)
        outbox = getattr(gw, "outbox", None) if gw is not None else None
        if outbox is not None:
            try:
                job_id = outbox.submit(
                    platform=_chat_platform(chat),
                    chat=_outbox_chat_ref(chat), text=text,
                    durable_kind="ladder")
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(
                    f"could not queue telegram message: {exc}")
            return {"ok": False, "queued": True, "chat": chat,
                    "job_id": job_id}
        db = getattr(context, "db", None) if context else None
        if db is None:
            raise RuntimeError("no database to queue the message")
        if kv_factory is None:
            raise RuntimeError(
                "no KV store factory injected — cannot queue telegram message")
        try:
            kv_factory(db).set(f"tg_retry:{time.time()}:{chat}",
                               {"chat": chat, "text": text})
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"could not queue telegram message: {exc}")
        return {"ok": False, "queued": True, "chat": chat}

    es.ladders.register(DegradationLadder("telegram", rungs=[
        Rung("send", _tg_primary),
        Rung("queued", _tg_queued,
             capability_trade="message queued, not delivered",
             honesty="Telegram is unreachable — your message is queued and "
                     "will be delivered when the connection recovers."),
    ], journal=journal))

    # ── Voice: real TTS engine → silent (text) rung ──
    def _voice_primary(text: str, **kw: Any) -> Any:
        if tts_factory is None:
            raise RuntimeError(
                "voice primary rung has no TTS engine — no TTS factory "
                "was injected by the composition root")
        ctx = kw.get("context") or context
        if ctx is None:
            raise RuntimeError("voice rung has no context to synthesize with")
        path = tts_factory(ctx, text)
        if not path:
            raise RuntimeError("TTS engine returned no audio")
        return {"ok": True, "path": str(path), "silent": False}

    def _voice_silent(text: str, **kw: Any) -> Any:
        return {"ok": False, "silent": True,
                "note": "voice synthesis unavailable"}

    es.ladders.register(DegradationLadder("voice", rungs=[
        Rung("tts", _voice_primary, probe=tts_probe),
        Rung("silent", _voice_silent,
             capability_trade="no audio produced",
             honesty="Voice synthesis is unavailable right now — "
                     "here's the text instead."),
    ], journal=journal))

    _log.info("default degradation ladders registered: llm, telegram, voice")
