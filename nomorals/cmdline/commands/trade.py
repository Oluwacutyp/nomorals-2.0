"""``nm trade`` — trading surfaces."""

from __future__ import annotations

__all__ = [
    "_cmd_trade",
    "_cmd_trade_exness",
]

import argparse
import sys
from typing import Any

from ..emit import _emit


def _cmd_trade(args: argparse.Namespace, context: Any) -> int:
    """Route `nm trade` to the FinancialExpert / trading tool actions."""
    from ...agents.financial_expert import FinancialExpert
    from ...integrations import sentinel_bridge as bridge
    from ...tools import trading as trading_tool

    as_json = getattr(args, "json", False)
    action = args.trade_action
    try:
        if action == "read":
            from ...agents.market_read import render_read, whole_market_read
            rep = whole_market_read(
                args.symbol, market=args.market, journal=True,
                settings=getattr(context, "settings", None))
            _emit(args, rep, render_read(rep))
            # Honest exit: a read with every timeframe missing failed.
            return 0 if any(b["status"] != "missing"
                            for b in rep["timeframes"].values()) else 1
        if action == "scan":
            from ...agents.setups import render_pass, shadow_pass
            rep = shadow_pass(
                args.symbol, market=args.market,
                settings=getattr(context, "settings", None))
            _emit(args, rep, render_pass(rep))
            return 0
        if action == "setups":
            from ...agents.setups import recent_setups, render_setups
            found = recent_setups(
                args.symbol,
                settings=getattr(context, "settings", None))
            _emit(args, {"symbol": args.symbol, "setups": found},
                  render_setups(found, symbol=args.symbol))
            return 0
        if action == "forecast":
            from ...agents.forecast import make_forecasts, render_forecasts
            rep = make_forecasts(
                args.symbol, market=args.market,
                settings=getattr(context, "settings", None))
            _emit(args, {"symbol": args.symbol, "forecasts": rep},
                  render_forecasts(rep, symbol=args.symbol))
            return 0 if any(r.get("direction") is not None
                            for r in rep) else 1
        if action == "judge":
            from ...agents.judgment import judgment_pass, render_pass
            rep = judgment_pass(
                args.symbol, market=args.market,
                settings=getattr(context, "settings", None))
            _emit(args, rep, render_pass(rep))
            return 0
        if action == "judgments":
            from ...agents.judgment import recent_judgments, render_judgments
            found = recent_judgments(
                args.symbol,
                settings=getattr(context, "settings", None))
            _emit(args, {"symbol": args.symbol, "judgments": found},
                  render_judgments(found, symbol=args.symbol))
            return 0
        if action == "audit":
            from ...agents.trade_audit import render_audit, run_audit
            rep = run_audit(
                args.symbol or None,
                settings=getattr(context, "settings", None))
            _emit(args, rep, render_audit(rep))
            return 0
        if action == "pipeline":
            if args.pipeline_action == "autonomous-live":
                out = trading_tool.pipeline_action(
                    context, "pipeline_autonomous_live",
                    state=args.state,
                    confirm=getattr(args, "confirm", ""))
            else:
                out = trading_tool.pipeline_action(
                    context, f"pipeline_{args.pipeline_action}")
            if not out.get("ok"):
                _emit(args, out, f"trade pipeline failed: "
                                 f"{out.get('error')}")
                return 1
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action in ("execute", "positions", "manage"):
            out = trading_tool.system_action(
                context, action, symbol=args.symbol or "",
                market=getattr(args, "market", "crypto"),
                mode=getattr(args, "mode", "paper") or "paper")
            if not out.get("ok"):
                _emit(args, out, f"trade {action} failed: "
                                 f"{out.get('error')}")
                return 1
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "analyze":
            rep = FinancialExpert(context).analyze(
                args.symbol, market=args.market,
                timeframe=args.timeframe, bars=args.bars)
            _emit(args, rep.to_dict(), rep.summary_text())
            return 0
        if action == "backtest":
            rep = FinancialExpert(context).backtest(
                args.symbol, market=args.market, profile=args.profile)
            _emit(args, rep.to_dict(), rep.summary_text())
            return 0
        if action == "signal":
            rep = FinancialExpert(context).signal(args.symbol,
                                                  market=args.market)
            _emit(args, rep.to_dict(), rep.summary_text())
            return 0
        if action == "compare":
            symbols = [s.strip() for s in args.symbols.split(",")
                       if s.strip()]
            rep = FinancialExpert(context).compare(symbols,
                                                   market=args.market)
            _emit(args, rep.to_dict(), rep.summary_text())
            return 0
        if action == "strategies":
            names = bridge.list_strategies()[: args.limit]
            _emit(args, {"market": args.market, "count": len(names),
                         "strategies": names},
                  "\n".join(f"  {n}" for n in names) or "no strategies")
            return 0
        if action == "indicators":
            from ...tools import ta as ta_tools

            out = ta_tools.ta_indicators(
                context, args.symbol, market=args.market,
                timeframe=args.timeframe, bars=args.bars,
                names=args.names, meta_gate=getattr(args, "meta", False))
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "risk":
            raction = args.risk_action
            if raction in ("policy", "set"):
                # Desk risk policy (persisted state), not TA math:
                # policy reads it, set changes one field (owner-only,
                # persisted + journaled by the desk; live_unlocked
                # is refused there — use the unlock phrase).
                from ...finance.trading_desk import TradingDesk
                if raction == "policy":
                    out = trading_tool.exness_action(
                        context, "exness_risk")
                    if not out.get("ok"):
                        _emit(args, out,
                              f"trade risk policy failed: "
                              f"{out.get('error')}")
                        return 1
                    desk_policy = out.get("policy") or {}
                    lines = ["risk policy (Exness desk, persisted):"]
                    for field, rule in TradingDesk.policy_fields().items():
                        lines.append(
                            f"  {field} = {desk_policy.get(field)}"
                            f"  ({rule})")
                    lines.append(
                        "  live_unlocked = "
                        f"{desk_policy.get('live_unlocked')}  "
                        "(set via unlock only)")
                    _emit(args, {**out, "policy_text": "\n".join(lines)},
                          "\n".join(lines))
                    return 0
                out = trading_tool.exness_action(
                    context, "exness_risk_set",
                    field=args.field, value=args.value, actor="cli")
                if not out.get("ok"):
                    _emit(args, out,
                          f"trade risk set failed: {out.get('error')}")
                    return 1
                _emit(args, out,
                      f"risk policy updated: {out['field']} "
                      f"{out['old']} → {out['new']} "
                      f"(persisted to desk state, journaled)")
                return 0
            from ...tools import ta as ta_tools

            kw: dict[str, Any] = {}
            for name in ("equity", "entry", "atr", "profile", "side",
                         "symbol", "positions", "win_rate", "payoff",
                         "current_dd", "max_dd", "current_exposure",
                         "correlation"):
                val = getattr(args, name, None)
                if val is not None and val != "":
                    kw[name] = val
            out = ta_tools.ta_risk(context, raction, **kw)
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "lessons":
            from ...tools import ta as ta_tools

            laction = args.lessons_action
            if laction == "check":
                out = ta_tools.ta_lessons(
                    context, "check", symbol=args.symbol,
                    timeframe=getattr(args, "timeframe", "") or "")
            elif laction == "list":
                out = ta_tools.ta_lessons(context, "list")
            else:
                out = ta_tools.ta_lessons(
                    context, "record", symbol=args.symbol,
                    timeframe=getattr(args, "timeframe", "*") or "*",
                    verdict=args.verdict, evidence=args.evidence,
                    why=getattr(args, "why", "") or "",
                    conditions=getattr(args, "conditions", "") or "")
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "meta":
            from ...tools import ta as ta_tools

            maction = args.meta_action
            if maction == "status":
                out = ta_tools.ta_meta(context, "status")
            elif maction == "fit":
                out = ta_tools.ta_meta(
                    context, "fit", symbol=args.symbol,
                    market=args.market, timeframe=args.timeframe,
                    bars=args.bars, threshold=args.threshold)
            else:
                out = ta_tools.ta_meta(
                    context, "approve", symbol=args.symbol,
                    market=args.market, timeframe=args.timeframe,
                    bars=args.bars)
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "evidence":
            from ...tools import ta as ta_tools

            eaction = args.evidence_action
            if eaction == "record":
                out = ta_tools.ta_evidence(
                    context, "record", setup=args.setup,
                    timeframe=args.timeframe, result=args.result,
                    symbol=getattr(args, "symbol", "") or "",
                    notes=getattr(args, "notes", "") or "")
            elif eaction == "list":
                out = ta_tools.ta_evidence(
                    context, "list", setup=getattr(args, "setup", "") or "",
                    timeframe=getattr(args, "timeframe", "") or "",
                    limit=getattr(args, "limit", 0) or 0)
            elif eaction == "weighted":
                out = ta_tools.ta_evidence(
                    context, "weighted", setup=args.setup)
            elif eaction == "monitor":
                out = ta_tools.ta_evidence(context, "monitor")
            else:
                out = ta_tools.ta_evidence(
                    context, "retire", record_id=args.record_id)
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "status":
            from ...tools import ta as ta_tools

            out = ta_tools.ta_status(
                context, probe=not getattr(args, "no_probe", False))
            _emit(args, out, out.get("rendered") or str(out))
            return 0
        if action == "paper":
            paction = args.paper_action
            if paction == "start":
                out = trading_tool.paper_start(context, args.symbol,
                                               market=args.market,
                                               capital=args.capital)
                _emit(args, out,
                      f"paper session {out['session_id']} "
                      f"({'resumed' if out.get('resumed') else 'opened'}): "
                      f"{args.symbol} capital={out.get('capital')}")
                return 0
            if paction == "status":
                out = trading_tool.paper_status(
                    context, session_id=args.session, symbol=args.symbol)
                _emit(args, out,
                      f"{out['symbol']} equity={out['equity']:,.2f} "
                      f"pnl={out['pnl']:+,.2f} ({out['pnl_pct']:+.2%}) "
                      f"units={out['units']} orders={out['orders']} "
                      f"regime={out['last_action'].get('regime')}")
                return 0
            if paction == "stop":
                out = trading_tool.paper_stop(context,
                                              session_id=args.session)
                _emit(args, out,
                      f"paper session {out['session_id']} closed "
                      f"({out['symbol']})")
                return 0
        if action == "live":
            laction = args.live_action
            if laction == "unlock":
                out = trading_tool.live_unlock(context,
                                               confirm=args.confirm)
                note = (" (legacy phrase — next time use "
                        "\"I understand the risks\")"
                        if out.get("deprecated_phrase") else "")
                _emit(args, out,
                      f"live unlocked for {out['expires_in_hours']}h "
                      f"(id {out['unlock_id']}){note}")
                return 0
            if laction == "status":
                out = trading_tool.live_status(context)
                _emit(args, out,
                      f"live: {'ON' if out.get('live') else 'OFF'}"
                      + (f" expires in {out.get('expires_in_hours')}h "
                         f"(store: {out.get('store')})"
                         if out.get("live") else "")
                      + f" · chat mode: {out.get('chat_mode')} · "
                        f"live_enabled: {out.get('live_enabled')} · "
                        f"daily loss: {out.get('daily_loss_pct', 0):.2%} · "
                        f"errors: {out.get('consecutive_errors', 0)}"
                        f"/{out.get('error_budget', 3)}")
                return 0
            if laction == "order":
                out = trading_tool.live_order(
                    context, args.symbol, args.side, args.size,
                    exchange=args.exchange,
                    stop_loss=getattr(args, "stop_loss", None),
                    take_profit=getattr(args, "take_profit", None),
                    entry=getattr(args, "entry", None),
                    risk_pct=getattr(args, "risk_pct", None))
                _emit(args, out,
                      f"LIVE {out['side']} {out['size']} {out['symbol']} "
                      f"order={out['order_id']}")
                return 0
        if action == "kill":
            out = trading_tool.kill_switch(context, "nm trade kill")
            _emit(args, out,
                  f"kill switch engaged: {out['reason']} "
                  f"(journal {out['journal_id']})")
            return 0
        if action == "supervision":
            return _cmd_trade_supervision(args, context)
        if action == "doctor":
            rep = bridge.doctor()
            _emit(args, rep.to_dict(), rep.summary_text())
            return 0 if rep.ok else 1
        if action == "exness":
            return _cmd_trade_exness(args, context)
    except bridge.LiveTradingDisabled as exc:
        print(f"trade: live trading disabled: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(f"trade: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"unknown trade action: {action}", file=sys.stderr)
    return 2


def _cmd_trade_supervision(args: argparse.Namespace,
                           context: Any) -> int:
    """Route `nm trade supervision <status|start|stop|reset>`.

    The CLI has no live supervisor object — it builds one from env
    for config truth and reads the durable own-process registry
    for process truth (a ``goldenswing`` row still recorded running
    is a process Devon spawned, whatever process launched it).
    Start refuses when such a row already runs (no double launch);
    stop kills only registered rows through the fenced kill (an
    external GoldenSwing has no row and is never touched); reset
    cannot reach the in-memory circuit from here and says so
    honestly instead of pretending.
    """
    from ...connectors.mt5_bridge import (
        GoldenSwingConfig,
        GoldenSwingSupervisor,
        render_supervisor_status,
        stop_registered_goldenswing,
    )
    from ...core.own_processes import default_own_process_registry

    saction = args.supervision_action
    supervisor = GoldenSwingSupervisor(GoldenSwingConfig.from_env())
    try:
        registry = default_own_process_registry()
        running = [r for r in registry.all()
                   if str(r.get("label") or "") == "goldenswing"
                   and str(r.get("state") or "") == "running"]
    except Exception:  # noqa: BLE001 - a missing registry is "none running"
        running = []
    if saction == "status":
        status = supervisor.status()
        rendered = render_supervisor_status(status)
        if running:
            rendered += "\nregistry: " + "; ".join(
                f"goldenswing pid {r.get('pid')} running "
                f"(proc {r.get('proc_id')}, spawned by "
                f"{r.get('spawned_by') or '?'})" for r in running)
        else:
            rendered += ("\nregistry: no GoldenSwing process recorded "
                         "running")
        _emit(args, {**status, "registry_running": running}, rendered)
        return 0
    if saction == "start":
        if running:
            rendered = ("a GoldenSwing process is already recorded "
                        "running: " + "; ".join(
                            f"pid {r.get('pid')} "
                            f"(proc {r.get('proc_id')})" for r in running)
                        + " — refusing a second launch; "
                        "`nm trade supervision stop` first if it "
                        "should not be running.")
            _emit(args, {"ok": False, "error": rendered,
                         "registry_running": running}, rendered)
            return 1
        out = supervisor.start(force=bool(getattr(args, "force", False)),
                               by="cli")
        rendered = render_supervisor_status(out)
        if out.get("started"):
            rendered += ("\nnote: this process exits after launching — "
                         "no live monitor survives it. The runtime "
                         "supervisor (Devon booted with NM_GS_ENABLED) "
                         "is the monitored home; restart-on-crash and "
                         "hang detection run there.")
        else:
            rendered += f"\nnot started: {out.get('reason', '')}"
        _emit(args, out, rendered)
        return 0 if out.get("started") else 1
    if saction == "stop":
        out = stop_registered_goldenswing(by="cli")
        if out["stopped"]:
            rendered = "\n".join(
                f"stopped {s.get('label')} pid {s.get('pid')} "
                f"(proc {s.get('proc_id')}, via {s.get('signal')})"
                for s in out["stopped"])
        else:
            rendered = ("no registered GoldenSwing process running — "
                        "nothing to stop (an external GoldenSwing is "
                        "never touched).")
        if out["refused"]:
            rendered += "\n" + "\n".join(
                f"refused {r.get('proc_id')}: {r.get('reason')}"
                for r in out["refused"])
        _emit(args, {"ok": True, **out}, rendered)
        return 0
    if saction == "reset":
        rendered = ("the circuit lives in the running supervisor's "
                    "memory, which this command cannot reach — use "
                    "`/trade supervision reset` on the owner's chat, "
                    "where the live supervisor runs.")
        _emit(args, {"ok": False, "error": rendered}, rendered)
        return 1
    print(f"unknown supervision action: {saction}", file=sys.stderr)
    return 2


def _cmd_trade_exness(args: argparse.Namespace, context: Any) -> int:
    """Route `nm trade exness <action>` to the Exness desk."""
    from ...tools import trading as trading_tool

    xaction = args.exness_action
    kw: dict[str, Any] = {"mode": getattr(args, "mode", "paper") or "paper"}
    for name in ("instrument", "side", "volume", "entry", "stop_loss",
                 "take_profit", "risk_pct", "position_id", "price",
                 "exit_price", "comment", "limit", "confirm"):
        val = getattr(args, name, None)
        if val is not None and val != "":
            kw[name] = val
    # argparse gives `instrument` positionally; the desk also accepts it
    # as `symbol`.
    if "instrument" in kw:
        kw["symbol"] = kw["instrument"]
    if getattr(args, "confirmed", False):
        kw["confirmed"] = True
    out = trading_tool.exness_action(context, f"exness_{xaction}", **kw)
    as_json = getattr(args, "json", False)
    if not out.get("ok"):
        _emit(args, out, f"exness {xaction} failed: {out.get('error')}")
        return 1
    _emit(args, out, _render_exness(xaction, out))
    return 0


def _fmt_day_pnl(out: dict[str, Any]) -> str:
    """daily_pnl renders as a signed number, or "unknown" when the
    desk could not verify it (None — a failed live snapshot)."""
    day = out.get("daily_pnl")
    return f"{day:+.2f}" if isinstance(day, (int, float)) else "unknown"


def _acct_marker(out: dict[str, Any]) -> str:
    """Mode + account + demo/real marker for an exness result.

    Empty when the result carries no account identity (older callers);
    ``unknown`` when the kind was never verified — never claimed.
    A live fill and a paper fill must never render identically."""
    mode = out.get("mode")
    aid = out.get("account_id")
    kind = out.get("account_kind")
    if not mode and not aid and not kind:
        return ""
    mark = {"demo": "DEMO account",
            "real": "REAL account — real money",
            "unknown": "account kind unknown"}.get(
                str(kind or ""), str(kind or "account kind unknown"))
    bits = []
    if mode:
        bits.append(f"mode={mode}")
    bits.append(f"account {aid or '?'}")
    bits.append(mark)
    return " [" + " · ".join(bits) + "]"


def _render_exness(action: str, out: dict[str, Any]) -> str:
    """One-line-ish human rendering per exness action."""
    if action == "snapshot":
        n = len(out.get("positions") or [])
        return (f"balance={out.get('balance')} equity={out.get('equity')} "
                f"{out.get('currency')} · {n} open position(s)"
                f"{_acct_marker(out)}")
    if action == "positions":
        poss = out.get("positions") or []
        if not poss:
            return "no open positions" + _acct_marker(out)
        return "\n".join(
            f"  {p.get('id')} {p.get('side')} {p.get('volume')} "
            f"{p.get('instrument')} @ {p.get('entry')}"
            for p in poss) + _acct_marker(out)
    if action == "size":
        return (f"{out.get('instrument')}: volume={out.get('volume')} "
                f"(risk {out.get('actual_risk')} = "
                f"{out.get('actual_risk_pct')}%){_acct_marker(out)}")
    if action == "open":
        # Live opens carry no top-level position_id: the connector's
        # response holds the position/operation id and fill price.
        resp = out.get("response") or {}
        pid = (out.get("position_id") or resp.get("position_id")
               or resp.get("operation_id") or "?")
        entry = (out.get("entry") or resp.get("price")
                 or resp.get("entry") or "?")
        return (f"opened {pid} "
                f"{out.get('side')} {out.get('volume')} "
                f"{out.get('instrument')} @ {entry}"
                f"{_acct_marker(out)}")
    if action == "close":
        # Live closes carry no pnl/reason in the result — the connector
        # reports the close, not the fill economics.
        if out.get("pnl") is None and out.get("reason") is None:
            return (f"closed {out.get('position_id')}"
                    f"{_acct_marker(out)}")
        return (f"closed {out.get('position_id')}: "
                f"pnl={out.get('pnl', 0):+.2f} ({out.get('reason')})"
                f"{_acct_marker(out)}")
    if action == "mark":
        closes = out.get("closes") or []
        lines = [f"marked — {out.get('open')} still open"]
        for c in closes:
            lines.append(f"  closed {c['position_id']}: "
                         f"pnl={c['pnl']:+.2f} ({c['reason']})")
        return "\n".join(lines)
    if action == "stats":
        return (f"trades={out.get('total_trades')} "
                f"win_rate={out.get('win_rate', 0):.0%} "
                f"realized_pnl={out.get('realized_pnl', 0):+.2f} "
                f"daily_pnl={_fmt_day_pnl(out)}{_acct_marker(out)}")
    if action == "journal":
        entries = out.get("entries") or []
        if not entries:
            return "journal is empty"
        return "\n".join(
            f"  {e.get('event')} {e.get('instrument', '')} "
            f"{e.get('side', '')} pnl={e.get('pnl', '')}"
            for e in entries)
    if action == "unlock":
        return (f"live unlocked: {out.get('note', '')}"
                f"{_acct_marker(out)}")
    if action == "live_status":
        return (f"live: {'ON' if out.get('live') else 'OFF'}"
                + (f" expires in {out.get('expires_in_hours')}h "
                   f"(store: {out.get('store')})" if out.get("live") else "")
                + f" · chat mode: {out.get('chat_mode')} · desk mode: "
                  f"{out.get('desk_mode')} · account: "
                  f"{out.get('account_kind')}")
    if action == "risk":
        pol = out.get("policy") or {}
        return ("risk policy: "
                f"{pol.get('max_risk_pct_per_trade')}%/trade, "
                f"max {pol.get('max_open_positions')} positions, "
                f"daily loss kill at {pol.get('max_daily_loss_pct')}%, "
                f"SL required={pol.get('require_stop_loss')}, "
                f"live_unlocked={pol.get('live_unlocked')} · "
                f"daily pnl={_fmt_day_pnl(out)}{_acct_marker(out)}")
    return str(out)
