"""Trading pipeline — Devon trading system, Pass 6 (brain control
+ autonomy).

Passes 1–5 built organs that only move when poked (``nm trade`` /
the ``trading`` tool). This module is the standing loop that runs
them, on the seams Devon already has — no parallel scheduler:

* **Cadence** rides the durable DB-backed Scheduler
  (:mod:`nomorals.finance.trading_jobs` registers two jobs whose
  payloads call the ``trading`` tool's ``pipeline_tick`` /
  ``pipeline_audit`` actions; jobs persist in the schedule store,
  so the cadence survives restarts and re-registration is
  idempotent by name).
* **State** folds from the Pass 1 trading journal, like every
  other organ: ``pipeline_control`` events carry start/stop,
  ``pipeline_tick`` events carry each tick's stages, the Pass 5
  ``trade_audit`` events carry the verdicts. No new store, no
  migration.
* **Brain control** is the ``trading`` tool's pipeline actions
  (tools/trading.py) calling :func:`set_control` / :func:`run_tick`
  / :func:`pipeline_status` here — natural-language reachable
  through the same tool surface as every other system.

One tick, per configured symbol, in order: a fresh whole-market
read → the shadow pass (setup detection + lifecycle) → due
forecast outcomes resolved → a forecast pass (trained rung where a
fresh fitted model exists, empirical otherwise) → the shadow
judgment pass → the EXECUTION stage (Pass 4's ``execution_pass``
over the setups judgment marked ACT — the same ``execute_setup``
the manual ``execute`` action uses, every gate identical) → the
execution-desk MANAGEMENT poll (open positions managed under
their Pass 4 profiles).

THE EXECUTION STAGE, AND THE MANUAL-ONLY MODE (the Focus 5
decision — both built, as user-configurable options):

* The stage is ON by default in paper and demo modes
  (``pipeline_execute``, env ``NM_TRADING_PIPELINE_EXECUTE``):
  the tick opens positions on the same rungs, under the same
  gates, as a manual execute — paper fills are simulated, demo
  fills go to the verified demo account.
* ``pipeline_execute=false`` turns the stage off entirely: the
  tick runs read → shadow → forecast → judgment → manage and
  never opens — manual-only by design, recorded as such on the
  tick and the status surface.
* LIVE mode (``pipeline_mode=live``) is manual-only UNLESS the
  owner has explicitly opted autonomous-live in — a separate
  opt-in from the live unlock (unlocking live authorises single
  live orders; it never implies autonomous live trading). The
  opt-in has two designs, either of which arms it: the journaled
  ``pipeline_autonomous_live`` control (enable needs the exact
  phrase ``I understand autonomous live trading``; disable needs
  none) or the env/config knob
  ``NM_TRADING_PIPELINE_AUTONOMOUS_LIVE``. With the opt-in on,
  the tick executes through the FULL live gate chain
  (``live_enabled`` + ``live_unlocked`` in the engine, then the
  desk's mode/unlock/risk/confirmation gates); a missing gate
  refuses with ``live_not_authorized`` and no order is placed.
  Without the opt-in, the stage reports ``skipped`` with the
  reason named.
* Safety rails on the autonomous stage: the HALT kill switch is
  checked before any stage runs (and again inside the engine);
  ``pipeline_max_new_per_tick`` caps new positions per tick
  (unset = unlimited, 0 = the stage opens nothing that tick);
  ``pipeline_daily_autonomous_budget`` caps autonomous opens per
  UTC day (0 = unlimited), counted from the journal's own
  autonomous ``execution_pass`` records — no new store. Every
  autonomous open is journaled with ``autonomous: true`` on the
  order intent, the opened position, and the pass summary.
* Idempotency is the existing lifecycle state, not a parallel
  store: a setup executed in one tick has an open position (or a
  terminal refusal) in the next, and ``execution_pass`` skips it.
  A doubled tick is still slot-idempotent on top of that.

Idempotency: a scheduled tick is keyed by its cadence slot
(``floor(now / bucket)`` per symbol set). A doubled fire — retry,
catch-up, overlap — folds the journal, sees the slot's tick
record, and returns ``already_ran`` without re-running a stage or
journaling a second record. Brain-poked ticks (``force=True``)
are keyed by their exact start time and always run.

Halts outrank everything: while the desk HALT file (the Pass 4
kill switch, shared finance home) is present, a tick journals a
``halted`` record and runs nothing, and a pipeline START is
refused — the system stays halted until the owner's own reset
path (remove the HALT file; the desk states it on its face). Stop
is never refused: halting the pipeline is always allowed.

Demo seam: the management poll's engine is built by the caller
(the tools layer's ``_system_engine`` over the vault). Paper mode
is the simulator rung and always available; demo mode probes the
broker snapshot first — absent vault credentials surface as the
stage's honest ``rung_unavailable`` with the connector's own
message, the rest of the tick still runs, and nothing anywhere
fabricates a fill.

Placement: ``agents/`` beside the organs it drives.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..finance import trading_journal
from . import forecast as forecast_mod
from . import forecast_trained, market_read
from . import judgment as judgment_mod
from . import setups as setups_mod
from . import trade_audit as audit_mod

_log = logging.getLogger(__name__)

#: Defaults (settings.trading.pipeline_* override each).
DEFAULT_SYMBOLS: tuple[str, ...] = ("XAUUSD",)
DEFAULT_MARKET = "forex"
DEFAULT_MODE = "paper"
DEFAULT_TICK_SPEC = "every 15m"
DEFAULT_AUDIT_SPEC = "every 6h"
#: Fallback slot bucket when the tick spec can't be parsed.
DEFAULT_BUCKET_S = 900


@dataclass
class PipelineConfig:
    symbols: list[str] = field(
        default_factory=lambda: list(DEFAULT_SYMBOLS))
    market: str = DEFAULT_MARKET
    mode: str = DEFAULT_MODE
    tick_spec: str = DEFAULT_TICK_SPEC
    audit_spec: str = DEFAULT_AUDIT_SPEC
    bucket_s: int = DEFAULT_BUCKET_S
    #: Execution-stage master switch. False = manual-only by
    #: design: the tick never opens, whatever the mode.
    execute: bool = True
    #: Autonomous-live opt-in (the env/config half — the journaled
    #: ``pipeline_autonomous_live`` control is the other half;
    #: either arms it). False = live mode never executes.
    autonomous_live: bool = False
    #: Most NEW autonomous positions per tick. None (unset) =
    #: unlimited; 0 = the stage opens nothing that tick.
    max_new_per_tick: int | None = None
    #: Most autonomous opens per UTC day. 0 = unlimited.
    daily_autonomous_budget: int = 0


def _bucket_from_spec(spec: str) -> int:
    match = re.fullmatch(r"every\s+(\d+)\s*([mh])", (spec or "").strip())
    if not match:
        return DEFAULT_BUCKET_S
    n = int(match.group(1))
    return n * 60 if match.group(2) == "m" else n * 3600


def pipeline_config(settings: Any = None) -> PipelineConfig:
    """The pipeline config from ``settings.trading`` (getattr
    chain — every field optional, defaults stated above)."""
    trading = getattr(settings, "trading", None)

    def get(name: str, default: Any) -> Any:
        value = getattr(trading, name, None)
        return default if value is None else value

    symbols = [str(s).strip().upper()
               for s in get("pipeline_symbols", DEFAULT_SYMBOLS)
               if str(s).strip()] or list(DEFAULT_SYMBOLS)
    tick_spec = str(get("pipeline_tick_spec", DEFAULT_TICK_SPEC))
    max_new = get("pipeline_max_new_per_tick", None)
    if max_new is not None:
        try:
            max_new = int(max_new)
        except (TypeError, ValueError):
            max_new = None
    try:
        daily_budget = int(get("pipeline_daily_autonomous_budget", 0))
    except (TypeError, ValueError):
        daily_budget = 0
    return PipelineConfig(
        symbols=symbols,
        market=str(get("pipeline_market", DEFAULT_MARKET)),
        mode=str(get("pipeline_mode", DEFAULT_MODE)).lower(),
        tick_spec=tick_spec,
        audit_spec=str(get("pipeline_audit_spec", DEFAULT_AUDIT_SPEC)),
        bucket_s=_bucket_from_spec(tick_spec),
        execute=bool(get("pipeline_execute", True)),
        autonomous_live=bool(get("pipeline_autonomous_live", False)),
        max_new_per_tick=max_new,
        daily_autonomous_budget=daily_budget)


# ── the halt seam (Pass 4's kill switch, respected, never reset) ─────

def halt_path(settings: Any = None,
              journal_path: Any = None) -> Path:
    """The desk HALT file: the finance home beside the journal
    (the system desk's state lives in the same home — one switch,
    as Pass 4 built it)."""
    if journal_path is not None:
        return Path(journal_path).parent / "HALT"
    return trading_journal.journal_path(settings=settings).parent / "HALT"


def halt_engaged(settings: Any = None,
                  journal_path: Any = None) -> bool:
    return halt_path(settings=settings,
                     journal_path=journal_path).exists()


# ── control state: journaled start/stop, folded ──────────────────────

def control_state(settings: Any = None, journal_path: Any = None
                  ) -> dict[str, Any]:
    """Latest pipeline_control event wins; no event = running
    (the standing posture: the system runs unattended until the
    owner stands it down). Reads just the newest control record
    from the end of the journal — never the whole file.
    """
    rec = trading_journal.latest_event(
        "pipeline_control", settings=settings, path=journal_path)
    if rec is not None:
        return {"state": rec.get("state") or "running",
                "since": rec.get("ts"), "actor": rec.get("actor"),
                "reason": rec.get("reason") or "",
                "result": rec.get("result") or "applied"}
    return {"state": "running", "since": None, "actor": None,
            "reason": "", "result": "default"}


def set_control(action: str, *, actor: str = "brain",
                reason: str = "", settings: Any = None,
                journal_path: Any = None, now: float | None = None
                ) -> dict[str, Any]:
    """Start/stop the pipeline. A journaled control event either
    way — including a refused start, so the journal shows the
    attempt and its reason.

    Start is refused while the HALT kill switch is engaged (the
    system stays halted until the owner's reset: remove the HALT
    file). Stop is always applied — safety never refuses.
    """
    taken = float(now if now is not None else time.time())
    action = (action or "").strip().lower()
    if action not in ("start", "stop"):
        return {"ok": False, "error": f"unknown control action "
                                      f"{action!r} (start|stop)"}
    if action == "start" and halt_engaged(
            settings=settings, journal_path=journal_path):
        trading_journal.append_event(
            "pipeline_control", settings=settings, path=journal_path,
            state="stopped", action="start", result="refused_halt",
            actor=actor, reason=reason, ts=taken)
        return {"ok": False, "state": "stopped",
                "error": "kill switch engaged (HALT file present) — "
                         "the pipeline stays halted until the HALT "
                         "file is removed (the owner's reset path)"}
    state = "running" if action == "start" else "stopped"
    trading_journal.append_event(
        "pipeline_control", settings=settings, path=journal_path,
        state=state, action=action, result="applied", actor=actor,
        reason=reason, ts=taken)
    return {"ok": True, "state": state, "actor": actor,
            "reason": reason, "ts": taken}


# ── autonomous-live opt-in: journaled control + daily budget ──────

#: The exact phrase that opts autonomous-live trading in. Distinct
#: from the live unlock phrase ("I understand the risks") on
#: purpose: unlocking live authorises single live orders; it never
#: implies autonomous live trading.
AUTONOMOUS_LIVE_PHRASE = "i understand autonomous live trading"


def autonomous_live_state(settings: Any = None,
                          journal_path: Any = None
                          ) -> dict[str, Any]:
    """The journaled autonomous-live opt-in, folded like control
    state. Latest ``pipeline_autonomous_live`` event wins; no event
    = not opted in."""
    rec = trading_journal.latest_event(
        "pipeline_autonomous_live", settings=settings,
        path=journal_path)
    if rec is not None:
        return {"enabled": bool(rec.get("enabled")),
                "since": rec.get("ts"), "actor": rec.get("actor"),
                "reason": rec.get("reason") or "",
                "result": rec.get("result") or "applied"}
    return {"enabled": False, "since": None, "actor": None,
            "reason": "", "result": "default"}


def autonomous_live_enabled(*, settings: Any = None,
                            journal_path: Any = None,
                            config: PipelineConfig | None = None
                            ) -> bool:
    """Effective autonomous-live opt-in: the env/config knob OR the
    journaled control. Both default off; either arms it."""
    cfg = config or pipeline_config(settings)
    if cfg.autonomous_live:
        return True
    return bool(autonomous_live_state(
        settings=settings, journal_path=journal_path)["enabled"])


def set_autonomous_live(action: str, *, phrase: str = "",
                        actor: str = "brain", reason: str = "",
                        settings: Any = None, journal_path: Any = None,
                        now: float | None = None) -> dict[str, Any]:
    """Opt autonomous-live trading in or out. A journaled control
    event either way — including a refused enable, so the journal
    shows the attempt and its reason (a refusal never changes the
    standing state: the record carries the state as it stands).

    Enable needs the exact phrase — the explicit owner act,
    distinct from the live unlock. Disable is never refused:
    standing autonomous trading down is always allowed. Enabling
    arms nothing by itself: the engine still enforces the full
    live gate chain (``live_enabled`` + ``live_unlocked`` + the
    desk's gates) at order time, and the stage only runs in live
    mode.
    """
    taken = float(now if now is not None else time.time())
    action = (action or "").strip().lower()
    if action not in ("enable", "disable"):
        return {"ok": False,
                "error": f"unknown autonomous-live action {action!r} "
                         f"(enable|disable)"}
    if action == "enable" and (phrase or "").strip().lower() != \
            AUTONOMOUS_LIVE_PHRASE:
        current = autonomous_live_state(
            settings=settings, journal_path=journal_path)["enabled"]
        trading_journal.append_event(
            "pipeline_autonomous_live", settings=settings,
            path=journal_path, enabled=current, action="enable",
            result="refused_phrase", actor=actor, reason=reason,
            ts=taken)
        return {"ok": False, "enabled": current,
                "error": "autonomous-live opt-in needs the exact "
                         "phrase 'I understand autonomous live "
                         "trading' — it is a separate opt-in from "
                         "the live unlock"}
    enabled = action == "enable"
    trading_journal.append_event(
        "pipeline_autonomous_live", settings=settings,
        path=journal_path, enabled=enabled, action=action,
        result="applied", actor=actor, reason=reason, ts=taken)
    return {"ok": True, "enabled": enabled, "actor": actor,
            "reason": reason, "ts": taken}


def autonomous_opened_today(*, settings: Any = None,
                            journal_path: Any = None,
                            now: float | None = None) -> int:
    """Autonomous opens so far this UTC day, folded from the
    journal — the count the daily budget enforces. Reads the
    autonomous ``execution_pass`` summaries newest-first and stops
    at the day boundary; the journal is the state, no new store."""
    taken = float(now if now is not None else time.time())
    day_start = int(taken // 86400) * 86400
    total = 0
    for rec in trading_journal.read_events(
            limit=2000, event="execution_pass", settings=settings,
            path=journal_path):
        when = float(rec.get("taken_at") or rec.get("ts") or 0)
        if when < day_start:
            break
        if not rec.get("autonomous"):
            continue
        total += int((rec.get("counts") or {}).get("executed") or 0)
    return total


# ── one tick ─────────────────────────────────────────────────────────

def _slot_for(taken: float, bucket_s: int) -> int:
    return int(taken // bucket_s) * bucket_s


def _tick_seen(tick_id: str, *, settings: Any, journal_path: Any
               ) -> dict[str, Any] | None:
    """The tick's record if it already ran, else None. Tick ids are
    bucketed, so a matching record can only be the NEWEST
    pipeline_tick record: read just that one from the end of the
    journal instead of parsing the whole (unbounded) file on every
    tick — the full parse cost grows with the journal and cost the
    2026-11-14 timeout ~15s in ``json.loads`` alone.
    """
    latest = trading_journal.latest_event(
        "pipeline_tick", settings=settings, path=journal_path)
    if latest is not None and latest.get("tick_id") == tick_id:
        return latest
    return None


def _forecast_stage(symbol: str, cfg: PipelineConfig, *,
                    settings: Any, journal_path: Any, taken: float
                    ) -> dict[str, Any]:
    """Resolve due outcomes, then one forecast pass — the trained
    rung where a fresh fitted model exists for any horizon, else
    the empirical pass (which also merges any GS seed samples the
    owner configured)."""
    resolved = forecast_mod.resolve_due_forecasts(
        symbol, market=cfg.market, settings=settings,
        journal_path=journal_path, now=taken)
    has_model = any(
        forecast_trained.latest_model(
            symbol, tag, settings=settings,
            journal_path=journal_path, now=taken) is not None
        for tag in forecast_mod.HORIZONS)
    if has_model:
        records = forecast_trained.make_trained_forecasts(
            symbol, market=cfg.market, settings=settings,
            journal_path=journal_path, now=taken)
    else:
        seed = None
        seed_path = getattr(getattr(settings, "trading", None),
                            "forecast_seed_path", None)
        if seed_path:
            seed = forecast_mod.load_seed_samples(seed_path)
        records = forecast_mod.make_forecasts(
            symbol, market=cfg.market, settings=settings,
            journal_path=journal_path, now=taken, seed_samples=seed)
    return {"state": "ran", "resolved_outcomes": resolved,
            "rungs": {r["horizon"]: r.get("method")
                      for r in records},
            "directions": {r["horizon"]: r.get("direction")
                           for r in records}}


def _execute_stage(engine: Any,
                   rung_probe: Callable[[], tuple[bool, str]] | None,
                   symbol: str, cfg: PipelineConfig, *,
                   settings: Any, journal_path: Any, taken: float,
                   read: dict[str, Any]) -> dict[str, Any]:
    """The execution stage for one symbol: the Pass 4 execution
    pass over the setups judgment just marked ACT.

    The stage calls the SAME ``execution_pass`` the manual
    ``execute`` action uses — no second execution path, every gate
    identical — and marks the pass autonomous so the journal can
    tell its orders apart from manual ones. The rails, in order:
    no engine / bridge rung (nothing to execute on); the
    per-mode master switch (``pipeline_execute=false`` is
    manual-only by design); live mode without the autonomous-live
    opt-in (skipped, reason named); the per-tick cap (0 = the stage
    opens nothing that tick); the daily autonomous-open budget
    (counted from the journal); then the pass, capped at the
    smaller of the per-tick cap and the day's remaining budget.
    """
    if engine is None:
        return {"state": "rung_unavailable",
                "detail": "execution engine could not be built "
                          "(vault/connector seam — see log)"}
    if getattr(engine, "desk", None) is None:
        return {"state": "rung_unavailable", "rung": engine.rung,
                "detail": "bridge rung — Pass 4 executes no orders "
                          "on it (execution reports unavailable there "
                          "too)"}
    if rung_probe is not None:
        ok, detail = rung_probe()
        if not ok:
            return {"state": "rung_unavailable", "rung": engine.rung,
                    "detail": detail}
    execute_pass = getattr(engine, "execution_pass", None)
    if execute_pass is None:
        return {"state": "unavailable",
                "detail": "engine has no execution pass (older engine "
                          "surface) — nothing executed"}
    if not cfg.execute:
        return {"state": "manual_only",
                "detail": "execution stage off by configuration "
                          "(pipeline_execute=false) — setups stay "
                          "manual-only by design"}
    if cfg.mode == "live" and not autonomous_live_enabled(
            settings=settings, journal_path=journal_path, config=cfg):
        return {"state": "skipped",
                "detail": "live mode: autonomous execution is off — "
                          "the owner has not opted autonomous-live in "
                          "(a separate opt-in from the live unlock); "
                          "setups stay manual-only"}
    if cfg.max_new_per_tick is not None and cfg.max_new_per_tick <= 0:
        return {"state": "off",
                "detail": "per-tick cap is 0 — no autonomous opens "
                          "this tick"}
    max_new = cfg.max_new_per_tick
    if cfg.daily_autonomous_budget and cfg.daily_autonomous_budget > 0:
        opened = autonomous_opened_today(
            settings=settings, journal_path=journal_path, now=taken)
        remaining = cfg.daily_autonomous_budget - opened
        if remaining <= 0:
            return {"state": "budget_exhausted",
                    "detail": f"daily autonomous-open budget exhausted "
                              f"({opened}/{cfg.daily_autonomous_budget} "
                              f"opened today) — no autonomous opens "
                              f"until tomorrow (UTC)"}
        max_new = remaining if max_new is None \
            else min(max_new, remaining)
    try:
        rep = execute_pass(symbol, market=cfg.market, read=read,
                           autonomous=True, max_new=max_new)
    except Exception as exc:  # noqa: BLE001 - a stage reports, never crashes the tick
        return {"state": "error", "rung": engine.rung,
                "detail": f"{type(exc).__name__}: {exc}"}
    counts = rep.get("counts") or {}
    refused_reasons: dict[str, int] = {}
    for res in rep.get("refused") or []:
        cat = str(res.get("reason_category") or "?")
        refused_reasons[cat] = refused_reasons.get(cat, 0) + 1
    opened: list[str] = []
    for res in rep.get("executed") or []:
        pos = res.get("position") or {}
        if pos.get("position_id"):
            opened.append(str(pos["position_id"]))
    return {"state": "ran", "rung": rep.get("rung"),
            "autonomous": True,
            "counts": {"considered": len(rep.get("executed") or [])
                       + len(rep.get("refused") or [])
                       + int(counts.get("skipped") or 0)
                       + int(rep.get("cap_skipped") or 0),
                       "executed": counts.get("executed", 0),
                       "refused": counts.get("refused", 0),
                       "skipped": counts.get("skipped", 0),
                       "cap_skipped": rep.get("cap_skipped", 0)},
            "refused_reasons": refused_reasons,
            "opened": opened}


def _manage_stage(engine: Any, rung_probe: Callable[[], tuple[bool, str]] | None,
                  symbol: str) -> dict[str, Any]:
    """The execution-desk management poll for one symbol."""
    if engine is None:
        return {"state": "rung_unavailable",
                "detail": "execution engine could not be built "
                          "(vault/connector seam — see log)"}
    if getattr(engine, "desk", None) is None:
        return {"state": "rung_unavailable", "rung": engine.rung,
                "detail": "bridge rung — Pass 4 manages no positions "
                          "on it (execution reports unavailable there "
                          "too)"}
    if rung_probe is not None:
        ok, detail = rung_probe()
        if not ok:
            return {"state": "rung_unavailable", "rung": engine.rung,
                    "detail": detail}
    try:
        rep = engine.manage_pass(symbol=symbol)
    except Exception as exc:  # noqa: BLE001 - a stage reports, never crashes the tick
        return {"state": "error", "rung": engine.rung,
                "detail": f"{type(exc).__name__}: {exc}"}
    return {"state": "ran", "rung": engine.rung,
            "counts": rep.get("counts")}


def run_tick(*, settings: Any = None, journal_path: Any = None,
             now: float | None = None, engine: Any = None,
             rung_probe: Callable[[], tuple[bool, str]] | None = None,
             force: bool = False, actor: str = "scheduler",
             config: PipelineConfig | None = None
             ) -> dict[str, Any]:
    """One pipeline tick over every configured symbol.

    Scheduled ticks (``force=False``) are slot-keyed and
    idempotent: a slot whose tick record already exists returns
    ``already_ran`` with no stage re-run and no second record.
    """
    taken = float(now if now is not None else time.time())
    cfg = config or pipeline_config(settings)
    slot = int(taken) if force else _slot_for(taken, cfg.bucket_s)
    tick_id = f"pipe:{slot}:{'/'.join(cfg.symbols)}"
    if not force:
        seen = _tick_seen(tick_id, settings=settings,
                          journal_path=journal_path)
        if seen is not None:
            return {"kind": "pipeline_tick", "tick_id": tick_id,
                    "slot": slot, "state": "already_ran",
                    "original_state": seen.get("state"),
                    "taken_at": taken}
    base: dict[str, Any] = {"kind": "pipeline_tick",
                            "tick_id": tick_id, "slot": slot,
                            "taken_at": taken, "actor": actor,
                            "symbols": cfg.symbols,
                            "market": cfg.market, "mode": cfg.mode}
    control = control_state(settings=settings,
                            journal_path=journal_path)
    if control["state"] != "running":
        result = {**base, "state": "stopped",
                  "detail": "pipeline is stopped (control state) — "
                            "tick skipped"}
        trading_journal.append_event(
            "pipeline_tick", settings=settings, path=journal_path,
            **result)
        return result
    if halt_engaged(settings=settings, journal_path=journal_path):
        result = {**base, "state": "halted",
                  "detail": "kill switch engaged (HALT file present)"
                            " — no stage ran; the system stays "
                            "halted until the HALT file is removed"}
        trading_journal.append_event(
            "pipeline_tick", settings=settings, path=journal_path,
            **result)
        return result
    per_symbol: dict[str, Any] = {}
    for symbol in cfg.symbols:
        stages: dict[str, Any] = {}
        read = market_read.whole_market_read(
            symbol, market=cfg.market, journal=True,
            settings=settings, journal_path=journal_path, now=taken)
        shadow = setups_mod.shadow_pass(
            symbol, market=cfg.market, settings=settings,
            journal_path=journal_path, now=taken, read=read)
        stages["shadow"] = {
            "state": "ran",
            "counts": {k: len(shadow[k]) for k in
                       ("created", "armed", "triggered",
                        "invalidated", "expired")},
            "detector_errors": shadow.get("detector_errors") or []}
        stages["forecast"] = _forecast_stage(
            symbol, cfg, settings=settings,
            journal_path=journal_path, taken=taken)
        judged = judgment_mod.judgment_pass(
            symbol, market=cfg.market, settings=settings,
            journal_path=journal_path, now=taken, read=read)
        stages["judgment"] = {"state": "ran",
                              "counts": judged.get("counts")}
        stages["execute"] = _execute_stage(
            engine, rung_probe, symbol, cfg, settings=settings,
            journal_path=journal_path, taken=taken, read=read)
        stages["manage"] = _manage_stage(engine, rung_probe, symbol)
        per_symbol[symbol] = stages
    result = {**base, "state": "ran", "stages": per_symbol}
    trading_journal.append_event(
        "pipeline_tick", settings=settings, path=journal_path,
        **result)
    return result


# ── the audit cycle ──────────────────────────────────────────────────

def run_audit_cycle(*, settings: Any = None, journal_path: Any = None,
                    now: float | None = None, retrain: bool = True,
                    config: PipelineConfig | None = None
                    ) -> dict[str, Any]:
    """One audit cycle per configured symbol: refit the trained
    estimators, grade the journal (Pass 5 — journals its own
    ``trade_audit`` event), and compare the forecast rungs in the
    audit's terms. The cycle itself journals one ``pipeline_audit``
    summary. Verdicts remain recommendations; nothing here
    promotes, gates or executes."""
    taken = float(now if now is not None else time.time())
    cfg = config or pipeline_config(settings)
    per_symbol: dict[str, Any] = {}
    for symbol in cfg.symbols:
        entry: dict[str, Any] = {}
        if retrain:
            trained = forecast_trained.train_all(
                symbol, market=cfg.market, settings=settings,
                journal_path=journal_path, now=taken)
            entry["training"] = {
                r["horizon"]: {"state": r["state"],
                               "fit_n": r["fit_n"]}
                for r in trained}
        report = audit_mod.run_audit(
            symbol, settings=settings, journal_path=journal_path,
            now=taken)
        entry["verdicts"] = report["verdicts"]
        entry["comparison"] = forecast_trained.rung_comparison(
            symbol, settings=settings, journal_path=journal_path)
        per_symbol[symbol] = entry
    result: dict[str, Any] = {
        "kind": "pipeline_audit", "taken_at": taken,
        "symbols": cfg.symbols, "per_symbol": per_symbol}
    trading_journal.append_event(
        "pipeline_audit", settings=settings, path=journal_path,
        taken_at=taken,
        verdicts={sym: e["verdicts"] for sym, e in per_symbol.items()},
        training={sym: e.get("training") for sym, e in
                  per_symbol.items()})
    return result


# ── status: the brain's inspect surface ──────────────────────────────

def pipeline_status(*, settings: Any = None, journal_path: Any = None,
                    scheduler: Any = None, now: float | None = None
                    ) -> dict[str, Any]:
    """Folded pipeline state: control, halt, cadence jobs (when a
    scheduler is attached), last tick, last audit verdicts, last
    training run."""
    taken = float(now if now is not None else time.time())
    cfg = pipeline_config(settings)
    control = control_state(settings=settings,
                            journal_path=journal_path)
    jobs = None
    if scheduler is not None:
        jobs = [{"name": j.get("name"), "spec": j.get("spec"),
                 "next_run": j.get("next_run"),
                 "enabled": j.get("enabled", True)}
                for j in scheduler.list_jobs()
                if j.get("name") in ("trading pipeline",
                                     "trading audit")]
    last_tick = None
    last_execution = None
    rec = trading_journal.latest_event(
        "pipeline_tick", settings=settings, path=journal_path)
    if rec is not None:
        last_tick = {"tick_id": rec.get("tick_id"),
                     "state": rec.get("state"),
                     "taken_at": rec.get("ts"),
                     "actor": rec.get("actor")}
        per_symbol: dict[str, Any] = {}
        for sym, st in (rec.get("stages") or {}).items():
            ex = st.get("execute") or {}
            per_symbol[sym] = {"state": ex.get("state"),
                               "counts": ex.get("counts"),
                               "refused_reasons":
                                   ex.get("refused_reasons"),
                               "detail": ex.get("detail")}
        last_execution = {"tick_id": rec.get("tick_id"),
                          "taken_at": rec.get("ts"),
                          "per_symbol": per_symbol}
    execution = {
        "enabled": cfg.execute, "mode": cfg.mode,
        "autonomous_live": autonomous_live_enabled(
            settings=settings, journal_path=journal_path, config=cfg),
        "max_new_per_tick": cfg.max_new_per_tick,
        "daily_budget": cfg.daily_autonomous_budget,
        "opened_today": autonomous_opened_today(
            settings=settings, journal_path=journal_path, now=taken),
        "last": last_execution}
    last_audit = None
    rec = trading_journal.latest_event(
        "trade_audit", settings=settings, path=journal_path)
    if rec is not None:
        last_audit = {"taken_at": rec.get("taken_at"),
                      "symbol": rec.get("symbol"),
                      "verdicts": rec.get("verdicts")}
    last_training = None
    rec = trading_journal.latest_event(
        "forecast_training", settings=settings, path=journal_path)
    if rec is not None:
        last_training = {"trained_at": rec.get("trained_at"),
                         "symbol": rec.get("symbol"),
                         "horizons": rec.get("horizons")}
    return {"kind": "pipeline_status", "taken_at": taken,
            "state": control["state"], "control": control,
            "halted": halt_engaged(settings=settings,
                                   journal_path=journal_path),
            "config": {"symbols": cfg.symbols, "market": cfg.market,
                       "mode": cfg.mode, "tick_spec": cfg.tick_spec,
                       "audit_spec": cfg.audit_spec},
            "execution": execution,
            "jobs": jobs, "last_tick": last_tick,
            "last_audit": last_audit, "last_training": last_training}


# ── surfaces ─────────────────────────────────────────────────────────

def _iso(taken: float | None) -> str:
    if taken is None:
        return "never"
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(float(taken)))


def render_status(status: dict[str, Any]) -> str:
    cfg = status["config"]
    lines = [
        f"trading pipeline — {status['state']}"
        + (" · HALTED (kill switch)" if status["halted"] else ""),
        f"symbols {', '.join(cfg['symbols'])} · market {cfg['market']}"
        f" · desk rung {cfg['mode']} · tick {cfg['tick_spec']}"
        f" · audit {cfg['audit_spec']}"]
    if status["jobs"] is None:
        lines.append("cadence jobs: scheduler not attached in this "
                     "process (jobs persist in the schedule store)")
    elif not status["jobs"]:
        lines.append("cadence jobs: NOT registered — the runtime "
                     "registers them at boot")
    else:
        for job in status["jobs"]:
            lines.append(f"cadence job: {job['name']} "
                         f"({job.get('spec')})")
    tick = status["last_tick"]
    lines.append(f"last tick: {_iso(tick['taken_at']) if tick else 'never'}"
                 + (f" — {tick['state']} (by {tick['actor']})"
                    if tick else ""))
    exec_cfg = status["execution"]
    cap = exec_cfg["max_new_per_tick"]
    budget = exec_cfg["daily_budget"]
    lines.append(
        f"execution stage: "
        f"{'on' if exec_cfg['enabled'] else 'OFF (manual-only)'}"
        f" · mode {exec_cfg['mode']}"
        f" · autonomous-live "
        f"{'OPTED IN' if exec_cfg['autonomous_live'] else 'off'}"
        f" · per-tick cap {'unlimited' if cap is None else cap}"
        f" · daily budget {'unlimited' if not budget else budget}"
        f" · opened today {exec_cfg['opened_today']}")
    last_ex = exec_cfg["last"]
    if last_ex:
        bits: list[str] = []
        for sym, ex in (last_ex["per_symbol"] or {}).items():
            counts = ex.get("counts") or {}
            if ex.get("state") == "ran":
                bits.append(
                    f"{sym} {counts.get('executed', 0)} opened, "
                    f"{counts.get('refused', 0)} refused, "
                    f"{counts.get('skipped', 0)} skipped"
                    + (f", {counts.get('cap_skipped')} cap-skipped"
                       if counts.get("cap_skipped") else ""))
            elif ex.get("state"):
                bits.append(f"{sym} {ex.get('state')}")
        lines.append(f"last execution: {_iso(last_ex['taken_at'])} — "
                     + ("; ".join(bits) if bits
                        else "no execute stage"))
    else:
        lines.append("last execution: never")
    audit = status["last_audit"]
    if audit:
        flat = [f"{k}={v}" for group in (audit["verdicts"] or {}).values()
                for k, v in group.items()]
        lines.append(f"last audit: {_iso(audit['taken_at'])} — "
                     + (", ".join(flat) if flat else "no verdicts yet")
                     + " (recommendations only)")
    else:
        lines.append("last audit: never")
    training = status["last_training"]
    if training:
        states = ", ".join(
            f"{tag} {h.get('state')}" for tag, h in
            (training["horizons"] or {}).items())
        lines.append(f"last training: {_iso(training['trained_at'])}"
                     f" — {states}")
    return "\n".join(lines)


def _execute_fragment(stage: dict[str, Any] | None) -> str:
    """One symbol's execution stage as a render fragment."""
    if not stage:
        return " · execute —"
    state = stage.get("state")
    if state == "ran":
        counts = stage.get("counts") or {}
        reasons = stage.get("refused_reasons") or {}
        text = (f" · execute ran (autonomous): considered "
                f"{counts.get('considered', 0)}, opened "
                f"{counts.get('executed', 0)}, refused "
                f"{counts.get('refused', 0)}, skipped "
                f"{counts.get('skipped', 0)}")
        if counts.get("cap_skipped"):
            text += f", cap-skipped {counts['cap_skipped']}"
        if reasons:
            text += " (" + ", ".join(
                f"{k} {v}" for k, v in sorted(reasons.items())) + ")"
        return text
    detail = stage.get("detail") or ""
    return f" · execute {state}" + (f": {detail}" if detail else "")


def render_tick(result: dict[str, Any]) -> str:
    head = (f"pipeline tick {result['tick_id']} — {result['state']}")
    if result["state"] != "ran":
        return head + (f"\n{result['detail']}"
                       if result.get("detail") else "")
    lines = [head]
    for symbol, stages in result["stages"].items():
        fc_stage = stages["forecast"]
        lines.append(
            f"{symbol}: setups "
            + " ".join(f"{k} {v}" for k, v in
                       stages["shadow"]["counts"].items())
            + " · forecasts "
            + ", ".join(f"{tag} {d or '—'}"
                        for tag, d in fc_stage["directions"].items())
            + f" ({fc_stage['resolved_outcomes']} outcomes resolved)"
            + f" · judged {stages['judgment']['counts']}"
            + _execute_fragment(stages.get("execute"))
            + f" · manage {stages['manage']['state']}")
    return "\n".join(lines)


def render_audit_cycle(result: dict[str, Any]) -> str:
    lines = [f"pipeline audit cycle — {_iso(result['taken_at'])} UTC"]
    for symbol, entry in result["per_symbol"].items():
        flat = [f"{k}={v}" for group in entry["verdicts"].values()
                for k, v in group.items()]
        lines.append(f"{symbol}: verdicts "
                     + (", ".join(flat) if flat else "none yet")
                     + " (recommendations only)")
        if entry.get("training"):
            lines.append("  training: " + ", ".join(
                f"{tag} {t['state']} (fit n={t['fit_n']})"
                for tag, t in entry["training"].items()))
        lines.append(forecast_trained.render_comparison(
            entry["comparison"]))
    return "\n".join(lines)
