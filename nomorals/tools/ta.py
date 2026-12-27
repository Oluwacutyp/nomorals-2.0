"""TA brain tools: Devon's direct front door to :mod:`nomorals.ta`.

The old surface funnelled everything through one brain tool (``trading``
→ ``FinancialExpert``): Devon could ask for an analysis, a backtest or a
signal, but had no separate handle on the TA organs underneath — no direct
backtest with evidence, no indicator probe, no risk sizing, no lesson
check, and no way at all to reach the meta-labeling gate (``ta/meta.py``)
or the evidence store (``ta/evidence.py``), which had no production
callers at all (verified by grep: only tests import them; the meta gate
inside ``ta/pipeline.py`` fits a fresh throwaway model per analysis and
never persists one).

These tools fix that by delegation, never duplication:

- ``ta_backtest`` — the event backtester over a strategy or the fused
  committee, with the pass/fail bar; every run is recorded as evidence
  (``ta/evidence.py`` is now a live production writer, not a test-only
  module) and the decay-weighted history for that setup comes back too.
- ``ta_indicators`` — every indicator in :func:`ta.indicators.compute_all`
  on live bars, latest values, with an optional persisted meta-gate
  approval of the fused vote.
- ``ta_risk`` — sizing, stop ladders, portfolio heat, Kelly, pre-trade
  allow gate over :mod:`nomorals.ta.risk`.
- ``ta_lessons`` — the hard lessons from real backtests
  (``ta/lessons.py``): check before trading, list, and record new ones
  from real outcomes (persisted under ``$NM_HOME/ta/``).
- ``ta_meta`` — fit / approve / status for the persisted meta-labeling
  gate (``ta/meta.py``). Fitting needs sklearn; without it the tool says
  so honestly instead of pretending to gate.
- ``ta_evidence`` — the evidence store directly: record, list,
  decay-weighted results, staleness monitor, retire.
- ``ta_status`` — honest backend status: which feeds are live-proven
  right now (keyless Kraken/Bybit probed live; Binance/Coinbase report
  connector state), paper vs live labels, the live-trading gates, the
  meta/evidence store state, and the active ``NM_TA_*`` caps.

Paper-first, like everything in trading: nothing here moves money. Live
trading stays gated exactly where it was (``tools/trading.py``'s gates:
settings + 24h unlock + daily-loss limit + error budget) — these tools
never bypass, weaken, or re-implement those gates.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

# Absolute form on purpose: sentinel_bridge is pinned L2 in
# tests/test_layering.py, but `from ..integrations import ...` is
# attributed to the L5 integrations package by the layering scan.
import nomorals.integrations.sentinel_bridge as bridge

from ..core.logging_setup import get_logger
from ..core.policy import Capability

__all__ = [
    "register",
    "ta_backtest", "ta_indicators", "ta_risk", "ta_lessons", "ta_meta",
    "ta_evidence", "ta_status",
    "render_backtest", "render_indicators", "render_risk",
    "render_lessons", "render_meta", "render_evidence", "render_status",
    "evidence_store", "meta_gate_path",
]

_log = get_logger(__name__)


# ── paths ────────────────────────────────────────────────────────────────
def _ta_home() -> str:
    home = os.environ.get("NM_HOME") or "~/.nomorals"
    return os.path.join(os.path.expanduser(home), "ta")


def evidence_store_path() -> str:
    """Evidence JSON path: ``NM_TA_EVIDENCE_PATH`` wins, else
    ``$NM_HOME/ta/evidence.json``."""
    override = (os.environ.get("NM_TA_EVIDENCE_PATH") or "").strip()
    if override:
        return os.path.expanduser(override)
    return os.path.join(_ta_home(), "evidence.json")


def meta_gate_path() -> str:
    """Persisted meta-gate path: ``NM_TA_META_PATH`` wins, else
    ``$NM_HOME/ta/meta_gate.pkl``."""
    override = (os.environ.get("NM_TA_META_PATH") or "").strip()
    if override:
        return os.path.expanduser(override)
    return os.path.join(_ta_home(), "meta_gate.pkl")


def evidence_store() -> Any:
    from ..ta.evidence import EvidenceStore

    return EvidenceStore(evidence_store_path())


# ── bars ─────────────────────────────────────────────────────────────────
def _load_bars(context: Any, symbol: str, market: str, timeframe: str,
               bars: int):
    """OHLCV bars via the keyless market-data layer (same source the
    FinancialExpert uses). Raises SentinelError, never raw network
    errors, so chat/CLI error mapping keeps working."""
    # Absolute form on purpose: market_data is pinned L2 in
    # tests/test_layering.py; the relative form is attributed to the
    # L5 integrations package by the layering scan.
    import nomorals.integrations.market_data as market_data

    try:
        return market_data.get_ohlcv(symbol, market=market,
                                     timeframe=timeframe, bars=bars)
    except market_data.MarketDataError as exc:
        raise bridge.SentinelError(
            f"market data unreachable for {symbol} [{market}]: {exc}"
        ) from exc


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ── ta_backtest ──────────────────────────────────────────────────────────
def ta_backtest(context: Any, symbol: str, market: str = "crypto",
                timeframe: str = "1h", profile: str = "default",
                strategy: str = "", record_evidence: bool = True
                ) -> dict[str, Any]:
    """Backtest a strategy (or the fused committee) + record the outcome
    as evidence. Delegates the run to FinancialExpert — this tool adds
    the evidence write and the decay-weighted history, nothing else."""
    from ..agents.financial_expert import FinancialExpert

    expert = FinancialExpert(context)
    rep = expert.backtest(symbol, market=market, profile=profile,
                          strategy=strategy or None, timeframe=timeframe)
    out = rep.to_dict()
    label = (strategy or "").strip().lower().replace("-", "_") \
        or "committee"
    setup = f"backtest:{label}:{profile}"
    evidence: dict[str, Any] = {"recorded": False, "setup": setup}
    if record_evidence:
        try:
            store = evidence_store()
            rec = store.record(
                setup, timeframe,
                result="win" if rep.passes else "loss",
                symbol=symbol,
                notes=f"{rep.verdict} — "
                      f"sharpe {rep.metrics.get('sharpe')}, "
                      f"PF {rep.metrics.get('profit_factor')}, "
                      f"WR {rep.metrics.get('win_rate')}, "
                      f"trades {rep.metrics.get('trades')}, "
                      f"maxDD {rep.metrics.get('max_dd')}")
            if rec is not None:
                evidence["recorded"] = True
                evidence["record_id"] = rec.record_id
                evidence["weighted"] = store.weighted_results(setup)
        except Exception as exc:  # noqa: BLE001 - evidence never breaks a run
            _log.debug("ta_backtest evidence record failed: %s", exc)
            evidence["error"] = str(exc)
    out["evidence"] = evidence
    out["rendered"] = render_backtest(out)
    return out


def render_backtest(out: dict[str, Any]) -> str:
    m = out.get("metrics") or {}
    lines = [
        f"┌─ backtest {out.get('symbol')} [{out.get('profile')}] "
        f"{out.get('timeframe', '')} ─────────",
        f"│ verdict: {out.get('verdict')}",
        f"│ equity {m.get('final_equity')} · return "
        f"{(m.get('total_return') or 0):+.2%} · sharpe {m.get('sharpe')} · "
        f"sortino {m.get('sortino')}",
        f"│ maxDD {m.get('max_dd')} · PF {m.get('profit_factor')} · "
        f"win rate {m.get('win_rate')} · trades {m.get('trades')} · "
        f"exposure {m.get('exposure')}",
    ]
    ev = out.get("evidence") or {}
    if ev.get("recorded"):
        w = (ev.get("weighted") or {}).get("weights") or {}
        lines.append(
            f"│ evidence recorded ({ev.get('record_id')}) — "
            f"decay-weighted for this setup: "
            f"{w.get('win', 0):.2f}W/{w.get('loss', 0):.2f}L "
            f"(decayed win rate "
            f"{(ev.get('weighted') or {}).get('decayed_win_rate')})")
    elif ev.get("error"):
        lines.append(f"│ evidence NOT recorded: {ev['error']}")
    lines.append(
        "└─ paper only — re-run it: "
        f"`nm trade backtest {out.get('symbol')} "
        f"--market {out.get('market')} --profile {out.get('profile')}`")
    return "\n".join(lines)


# ── ta_indicators ────────────────────────────────────────────────────────
def _latest_values(computed: dict[str, Any]) -> dict[str, Any]:
    """Last non-null value per indicator: scalars plain, frames as a
    last-row dict."""
    out: dict[str, Any] = {}
    for name, val in computed.items():
        try:
            if hasattr(val, "iloc"):  # Series or DataFrame
                if len(val) == 0:
                    continue
                last = val.iloc[-1]
                if hasattr(last, "to_dict"):
                    out[name] = {str(k): _round(v)
                                 for k, v in last.to_dict().items()}
                else:
                    out[name] = _round(last)
            else:
                out[name] = _round(val)
        except Exception:  # noqa: BLE001 - one bad indicator ≠ no report
            continue
    return out


def _round(value: Any) -> Any:
    try:
        return round(float(value), 4)
    except (TypeError, ValueError):
        return value


def _meta_approve_latest(df: Any) -> dict[str, Any]:
    """Approve the latest fused vote with the PERSISTED meta gate.

    This is the wiring ``ta/meta.py`` never had: the pipeline fits a
    fresh throwaway gate per analysis; here a gate trained by
    ``ta_meta fit`` is loaded and used. Without a saved gate (or
    without sklearn) the result says so and falls back to the rule
    verdict — never a silent pretend-approval."""
    from ..ta.meta import MetaGate, labeled_matrix, sklearn_available

    if not sklearn_available():
        return {"available": False,
                "reason": "sklearn is not installed — "
                          "pip install nomorals[ta] (or scikit-learn) "
                          "to use the meta gate"}
    path = meta_gate_path()
    gate = MetaGate()
    if not os.path.isfile(path) or not gate.load(path):
        return {"available": False,
                "reason": f"no trained gate at {path} — "
                          "run `nm trade meta fit SYMBOL` first",
                "method": "rule"}
    try:
        from ..ta.regime import RegimeDetector
        from ..ta.signals import fuse_all
        from ..ta.strategies import list_strategies, run_zoo

        frames = run_zoo(list_strategies(), df)
        if not frames:
            return {"available": False, "reason": "no strategy frames"}
        blend = fuse_all(frames)
        vote = blend["position"]
        agreement = blend.get("agreement")
        if agreement is None:
            import pandas as _pd

            agreement = _pd.Series(0.5, index=df.index)
        try:
            regime = RegimeDetector().features(df)
        except Exception:  # noqa: BLE001 - regime cols are optional
            import pandas as _pd

            regime = _pd.DataFrame(index=df.index)
        X, _y, _mask = labeled_matrix(vote, agreement, regime,
                                      df["close"])
        prob = float(gate.predict_proba(X.iloc[[-1]])[0])
        approved = bool(gate.approve(X.iloc[[-1]])[0])
        return {"available": True, "method": "meta-gate",
                "approved": approved, "prob": round(prob, 3),
                "threshold": gate.threshold,
                "position_now": round(float(vote.iloc[-1]), 3),
                "model": gate.summary()}
    except Exception as exc:  # noqa: BLE001 - gate failure is a result
        return {"available": False, "reason": f"gate failed: {exc}",
                "method": "rule"}


def ta_indicators(context: Any, symbol: str, market: str = "crypto",
                  timeframe: str = "1h", bars: int = 600,
                  names: str = "", meta_gate: bool = False
                  ) -> dict[str, Any]:
    """Every indicator on live bars, latest values. ``names`` filters
    (comma-separated, substring match). ``meta_gate=true`` also approves
    the latest fused vote with the persisted meta gate."""
    from ..ta.indicators import compute_all

    df = _load_bars(context, symbol, market, timeframe, bars)
    computed = compute_all(df)
    wanted = [n.strip().lower() for n in (names or "").split(",")
              if n.strip()]
    if wanted:
        computed = {k: v for k, v in computed.items()
                    if any(w in k.lower() for w in wanted)}
    latest = _latest_values(computed)
    out: dict[str, Any] = {
        "ok": True, "symbol": symbol, "market": market,
        "timeframe": timeframe, "bars": int(len(df)),
        "last_close": _round(df["close"].iloc[-1]),
        "last_ts": str(df.index[-1]),
        "indicators": latest,
    }
    if meta_gate:
        out["meta_gate"] = _meta_approve_latest(df)
    out["rendered"] = render_indicators(out)
    return out


def render_indicators(out: dict[str, Any]) -> str:
    lines = [
        f"┌─ indicators {out.get('symbol')} {out.get('timeframe')} "
        f"({out.get('bars')} bars, close {out.get('last_close')}) ──",
    ]
    for name, val in (out.get("indicators") or {}).items():
        if isinstance(val, dict):
            inner = ", ".join(f"{k}={v}" for k, v in val.items())
            lines.append(f"│ {name}: {inner}")
        else:
            lines.append(f"│ {name}: {val}")
    gate = out.get("meta_gate") or {}
    if gate:
        if gate.get("available"):
            verdict = ("APPROVED" if gate.get("approved")
                       else "REJECTED")
            lines.append(
                f"│ meta-gate [{gate.get('method')}]: {verdict} "
                f"(p={gate.get('prob')}, threshold {gate.get('threshold')})")
        else:
            lines.append(f"│ meta-gate: unavailable — {gate.get('reason')}")
    lines.append(
        "└─ re-run: "
        f"`nm trade indicators {out.get('symbol')} "
        f"--timeframe {out.get('timeframe')}`")
    return "\n".join(lines)


# ── ta_risk ──────────────────────────────────────────────────────────────
_RISK_ACTIONS = ("size", "stops", "heat", "kelly", "allow")


def ta_risk(context: Any, action: str = "size", **kw: Any
            ) -> dict[str, Any]:
    """Risk math over :mod:`nomorals.ta.risk` — no market data, no money
    moved. Actions: size | stops | heat | kelly | allow.

    size: equity, entry, atr, profile, side → shares + stop ladder.
    stops: side, entry, atr → stop/target ladder (+ chandelier exit).
    heat: equity, positions (JSON list of {symbol, side, entry, shares,
    stop}) → gross/net heat. kelly: win_rate, payoff, current_dd →
    Kelly fraction + drawdown shrink. allow: equity, current_exposure,
    correlation → pre-trade gate verdict.
    """
    from ..ta.risk import (
        PROFILES,
        RiskManager,
        chandelier_exit,
        kelly_drawdown_shrink,
        portfolio_heat,
        position_size,
    )

    action = (action or "size").strip().lower()
    if action not in _RISK_ACTIONS:
        raise bridge.SentinelError(
            f"unknown ta_risk action {action!r}; choose from "
            f"{', '.join(_RISK_ACTIONS)}")
    equity = _num(kw.get("equity"), 10000.0)
    profile = str(kw.get("profile") or "default")
    if action == "size":
        entry, atr = _num(kw.get("entry")), _num(kw.get("atr"))
        if entry <= 0 or atr <= 0:
            raise bridge.SentinelError(
                "ta_risk size needs entry > 0 and atr > 0")
        side = 1 if _num(kw.get("side"), 1) >= 0 else -1
        out = position_size(equity, entry, atr, profile=profile,
                            side=side)
        out.update({"ok": True, "action": "size", "symbol":
                    str(kw.get("symbol") or ""), "equity": equity,
                    "entry": entry, "atr": atr,
                    "risk_amount": round(
                        equity * float(out.get("risk_frac") or 0), 2),
                    "risk_pct": round(
                        100 * float(out.get("risk_frac") or 0), 2)})
        out["rendered"] = render_risk(out)
        return out
    if action == "stops":
        entry, atr = _num(kw.get("entry")), _num(kw.get("atr"))
        if entry <= 0 or atr <= 0:
            raise bridge.SentinelError(
                "ta_risk stops needs entry > 0 and atr > 0")
        side = 1 if _num(kw.get("side"), 1) >= 0 else -1
        rm = RiskManager(PROFILES.get(profile, PROFILES["default"]))
        df = kw.get("_df")  # injection seam for chandelier tests
        out: dict[str, Any] = {
            "ok": True, "action": "stops",
            "stops": rm.stop_levels(side, entry, atr),
            "profile": profile, "equity": equity,
        }
        if df is not None:
            try:
                out["chandelier"] = chandelier_exit(df, side)
            except Exception as exc:  # noqa: BLE001 - optional extra
                out["chandelier_error"] = str(exc)
        out["rendered"] = render_risk(out)
        return out
    if action == "heat":
        raw = kw.get("positions") or "[]"
        try:
            positions = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError as exc:
            raise bridge.SentinelError(
                f"positions must be a JSON list: {exc}") from exc
        if not isinstance(positions, list):
            raise bridge.SentinelError("positions must be a JSON list")
        norm = []
        for p in positions:
            if not isinstance(p, dict):
                continue
            entry = _num(p.get("entry"))
            shares = _num(p.get("shares"))
            stop = _num(p.get("stop")) or None
            norm.append({
                "symbol": str(p.get("symbol") or ""),
                "side": 1 if _num(p.get("side"), 1) >= 0 else -1,
                "entry": entry, "shares": shares,
                "notional": entry * shares,
                "risk": abs(entry - stop) * shares if stop else 0.0,
            })
        heat = portfolio_heat(norm, equity) if norm else {
            "gross": 0.0, "net": 0.0, "count": 0,
            "at_risk": 0.0, "gross_pct": 0.0, "at_risk_pct": 0.0}
        # portfolio_heat only sums stop-risk for Position objects; the
        # JSON list carries dicts, so sum the dicts' own risk here.
        at_risk = sum(p["risk"] for p in norm)
        heat = {**heat, "at_risk": round(at_risk, 2),
                "at_risk_pct": round(100 * at_risk / equity, 2)
                if equity else 0.0}
        out = {"ok": True, "action": "heat", "equity": equity,
               "positions": norm, **heat,
               "heat_pct": round(float(heat.get("gross_pct") or 0), 2)}
        out["rendered"] = render_risk(out)
        return out
    if action == "kelly":
        win_rate = _num(kw.get("win_rate"))
        payoff = _num(kw.get("payoff"), 1.0)
        if not 0.0 < win_rate < 1.0 or payoff <= 0:
            raise bridge.SentinelError(
                "ta_risk kelly needs 0 < win_rate < 1 and payoff > 0")
        frac = RiskManager.kelly_fraction(win_rate, payoff)
        max_dd = abs(_num(kw.get("max_dd"),
                          abs(PROFILES.get(profile,
                                           PROFILES["default"])
                              .get("max_drawdown", -0.15))))
        out = {"ok": True, "action": "kelly", "win_rate": win_rate,
               "payoff": payoff,
               "kelly_fraction": round(float(frac), 4),
               "quarter_kelly": round(float(frac) / 4, 4),
               "shrunk": kelly_drawdown_shrink(
                   float(frac), _num(kw.get("current_dd")), max_dd)}
        out["rendered"] = render_risk(out)
        return out
    # allow
    rm = RiskManager(PROFILES.get(profile, PROFILES["default"]))
    verdict = rm.allow_trade(equity, _num(kw.get("current_exposure")),
                             correlation=_num(kw.get("correlation")))
    out = {"ok": True, "action": "allow", "profile": profile,
           "equity": equity, **verdict}
    out["rendered"] = render_risk(out)
    return out


def render_risk(out: dict[str, Any]) -> str:
    action = out.get("action")
    if action == "size":
        stops = out.get("stops") or {}
        shares = out.get("shares")
        try:
            shares = round(float(shares), 4)
        except (TypeError, ValueError):
            pass
        return (
            f"size [{out.get('profile')}]: {shares} shares "
            f"@ {out.get('entry')} (risk {out.get('risk_amount')}, "
            f"{out.get('risk_pct')}% of {out.get('equity')} equity) — "
            f"stop {stops.get('stop')}, T1 {stops.get('target_1')}, "
            f"T2 {stops.get('target_2')}")
    if action == "stops":
        stops = out.get("stops") or {}
        extra = ""
        if out.get("chandelier") is not None:
            extra = f" · chandelier {out['chandelier']}"
        return (f"stops: stop {stops.get('stop')}, "
                f"T1 {stops.get('target_1')}, "
                f"T2 {stops.get('target_2')}{extra}")
    if action == "heat":
        return (f"portfolio heat: gross {out.get('gross')} "
                f"({out.get('heat_pct')}% of {out.get('equity')} equity) "
                f"· net {out.get('net')} · at risk {out.get('at_risk')} "
                f"({out.get('at_risk_pct')}%) · "
                f"{out.get('count')} position(s)")
    if action == "kelly":
        return (f"Kelly: {out.get('kelly_fraction')} full / "
                f"{out.get('quarter_kelly')} quarter-Kelly "
                f"(win rate {out.get('win_rate')}, payoff "
                f"{out.get('payoff')}) — drawdown-shrunk "
                f"{out.get('shrunk')}")
    return (f"pre-trade gate: {'ALLOW' if out.get('allow') else 'BLOCK'} "
            f"— {out.get('reason')} "
            f"(drawdown {out.get('drawdown')}, "
            f"throttle {out.get('throttle_factor')})")


# ── ta_lessons ───────────────────────────────────────────────────────────
_LESSON_ACTIONS = ("check", "list", "record")


def ta_lessons(context: Any, action: str = "check", **kw: Any
               ) -> dict[str, Any]:
    """Hard lessons from real backtests. check: the verdict for a
    symbol/timeframe (DO NOT TRADE blocks with evidence). list: every
    lesson, user-recorded first. record: store a new lesson from a real
    outcome (symbol, timeframe, verdict, evidence required)."""
    from ..ta import lessons as _lessons

    action = (action or "check").strip().lower()
    if action not in _LESSON_ACTIONS:
        raise bridge.SentinelError(
            f"unknown ta_lessons action {action!r}; choose from "
            f"{', '.join(_LESSON_ACTIONS)}")
    if action == "record":
        lesson = _lessons.record_lesson(
            str(kw.get("symbol") or ""), str(kw.get("timeframe") or "*"),
            str(kw.get("verdict") or ""), str(kw.get("evidence") or ""),
            why=str(kw.get("why") or ""),
            conditions_to_revisit=str(kw.get("conditions") or ""))
        if lesson is None:
            raise bridge.SentinelError(
                "ta_lessons record needs symbol, verdict and evidence")
        out = {"ok": True, "action": "record", "lesson": lesson}
        out["rendered"] = render_lessons(out)
        return out
    if action == "list":
        items = _lessons.list_lessons()
        out = {"ok": True, "action": "list", "count": len(items),
               "lessons": items}
        out["rendered"] = render_lessons(out)
        return out
    symbol = str(kw.get("symbol") or "")
    timeframe = str(kw.get("timeframe") or "")
    if not symbol:
        raise bridge.SentinelError("ta_lessons check needs a symbol")
    out = {"ok": True, "action": "check",
           **_lessons.check_lesson(symbol, timeframe)}
    out["rendered"] = render_lessons(out)
    return out


def render_lessons(out: dict[str, Any]) -> str:
    if out.get("action") == "record":
        lesson = out.get("lesson") or {}
        return (f"lesson recorded: {lesson.get('id')} — "
                f"{lesson.get('symbol')} {lesson.get('verdict')} "
                f"({lesson.get('evidence')})")
    if out.get("action") == "list":
        lines = [f"lessons ({out.get('count')}):"]
        for item in out.get("lessons") or []:
            lines.append(
                f"  • [{item.get('source', 'builtin')}] "
                f"{item.get('id')} {item.get('symbol')} — "
                f"{item.get('verdict')}")
        return "\n".join(lines)
    verdict = out.get("verdict")
    if verdict == "DO NOT TRADE":
        return (f"⛔ DO NOT TRADE {out.get('symbol')} "
                f"{out.get('timeframe')} — {out.get('evidence')} "
                f"Why: {out.get('why')}")
    if verdict == "NO DATA":
        return (f"no lesson on file for {out.get('symbol')} "
                f"{out.get('timeframe')} — proceed with standard risk "
                f"controls; this config has not been validated. "
                f"Record one after a backtest: "
                f"`nm trade lessons record {out.get('symbol')} "
                f"--verdict \"...\" --evidence \"...\"`")
    return (f"lesson {out.get('lesson_id')} for {out.get('symbol')}: "
            f"{verdict} — {out.get('evidence')}")


# ── ta_meta ──────────────────────────────────────────────────────────────
_META_ACTIONS = ("fit", "approve", "status")


def _meta_features(df: Any) -> tuple[Any, Any, Any]:
    """(vote, agreement, regime frame) for the meta gate, from the live
    committee — the same inputs ``ta/pipeline.py`` uses, but built once
    here so a trained gate can be re-used instead of re-fit per call."""
    from ..ta.regime import RegimeDetector
    from ..ta.signals import fuse_all
    from ..ta.strategies import list_strategies, run_zoo

    frames = run_zoo(list_strategies(), df)
    if not frames:
        raise bridge.SentinelError("no strategy produced signals")
    blend = fuse_all(frames)
    vote = blend["position"]
    agreement = blend.get("agreement")
    if agreement is None:
        import pandas as _pd

        agreement = _pd.Series(0.5, index=df.index)
    try:
        regime = RegimeDetector().features(df)
    except Exception:  # noqa: BLE001 - regime cols are optional
        import pandas as _pd

        regime = _pd.DataFrame(index=df.index)
    return vote, agreement, regime


def ta_meta(context: Any, action: str = "status", **kw: Any
            ) -> dict[str, Any]:
    """The persisted meta-labeling gate (``ta/meta.py``), revived as a
    first-class tool. fit: train on triple-barrier labels over live bars
    and save the gate (needs sklearn — honest error without it).
    approve: load the saved gate and approve/reject the latest fused
    vote. status: sklearn presence + saved-gate summary."""
    from ..ta.meta import MetaGate, sklearn_available

    action = (action or "status").strip().lower()
    if action not in _META_ACTIONS:
        raise bridge.SentinelError(
            f"unknown ta_meta action {action!r}; choose from "
            f"{', '.join(_META_ACTIONS)}")
    path = meta_gate_path()
    if action == "status":
        gate = MetaGate()
        loaded = os.path.isfile(path) and gate.load(path)
        out: dict[str, Any] = {
            "ok": True, "action": "status",
            "sklearn_available": sklearn_available(),
            "path": path, "trained": bool(loaded),
        }
        if loaded:
            out["summary"] = gate.summary()
        if not sklearn_available():
            out["note"] = ("sklearn is not installed — the gate cannot "
                           "train or predict; install scikit-learn "
                           "(pip install nomorals[ta])")
        out["rendered"] = render_meta(out)
        return out
    if action == "fit":
        if not sklearn_available():
            raise bridge.SentinelError(
                "cannot fit the meta gate: sklearn is not installed "
                "(pip install nomorals[ta])")
        symbol = str(kw.get("symbol") or "")
        if not symbol:
            raise bridge.SentinelError("ta_meta fit needs a symbol")
        df = _load_bars(context, symbol, str(kw.get("market") or "crypto"),
                        str(kw.get("timeframe") or "1h"),
                        int(kw.get("bars") or 600))
        vote, agreement, regime = _meta_features(df)
        from ..ta.meta import labeled_matrix

        X, y, mask = labeled_matrix(vote, agreement, regime, df["close"])
        threshold = _num(kw.get("threshold"), 0.55)
        gate = MetaGate(threshold=threshold)
        gate.fit(X[mask], y[mask])
        gate.save(path)
        out = {"ok": True, "action": "fit", "symbol": symbol,
               "path": path, "bars": int(len(df)),
               "train_rows": int(mask.sum()),
               "trained": gate.model is not None,
               "summary": gate.summary()}
        if gate.model is None:
            out["note"] = ("labels were one-sided — no model trained; "
                           "the gate will predict 0.5 until the vote "
                           "produces both outcomes")
        out["rendered"] = render_meta(out)
        return out
    # approve
    symbol = str(kw.get("symbol") or "")
    if not symbol:
        raise bridge.SentinelError("ta_meta approve needs a symbol")
    df = _load_bars(context, symbol, str(kw.get("market") or "crypto"),
                    str(kw.get("timeframe") or "1h"),
                    int(kw.get("bars") or 600))
    verdict = _meta_approve_latest(df)
    out = {"ok": True, "action": "approve", "symbol": symbol,
           "timeframe": str(kw.get("timeframe") or "1h"),
           "meta_gate": verdict}
    out["rendered"] = render_meta(out)
    return out


def render_meta(out: dict[str, Any]) -> str:
    if out.get("action") == "fit":
        summary = out.get("summary") or {}
        note = f"\nnote: {out['note']}" if out.get("note") else ""
        return (f"meta gate trained on {out.get('symbol')} "
                f"({out.get('train_rows')} labeled bars) → "
                f"{out.get('path')} — "
                f"pos rate {summary.get('train_pos_rate')} · "
                f"features {summary.get('n_features')}{note}")
    if out.get("action") == "approve":
        gate = out.get("meta_gate") or {}
        if gate.get("available"):
            verdict = ("APPROVED" if gate.get("approved")
                       else "REJECTED")
            return (f"meta-gate [{gate.get('method')}] {out.get('symbol')}: "
                    f"{verdict} (p={gate.get('prob')}, "
                    f"threshold {gate.get('threshold')})")
        return (f"meta-gate unavailable for {out.get('symbol')}: "
                f"{gate.get('reason')}")
    summary = out.get("summary") or {}
    state = (f"trained — {summary}" if out.get("trained")
             else "not trained yet")
    note = f"\nnote: {out['note']}" if out.get("note") else ""
    return (f"meta gate: sklearn={'yes' if out.get('sklearn_available') else 'no'} · "
            f"{state} · path {out.get('path')}{note}")


# ── ta_evidence ──────────────────────────────────────────────────────────
_EVIDENCE_ACTIONS = ("record", "list", "weighted", "monitor", "retire")


def ta_evidence(context: Any, action: str = "list", **kw: Any
                ) -> dict[str, Any]:
    """The evidence store, directly. record: one outcome (setup,
    timeframe, result win|loss|breakeven|unknown). list: records newest
    first. weighted: decay-weighted win/loss for a setup. monitor:
    stale setups, explicitly flagged, never silently dropped. retire:
    remove one record by id."""
    action = (action or "list").strip().lower()
    if action not in _EVIDENCE_ACTIONS:
        raise bridge.SentinelError(
            f"unknown ta_evidence action {action!r}; choose from "
            f"{', '.join(_EVIDENCE_ACTIONS)}")
    store = evidence_store()
    if action == "record":
        rec = store.record(
            str(kw.get("setup") or ""), str(kw.get("timeframe") or ""),
            result=str(kw.get("result") or "unknown"),
            symbol=str(kw.get("symbol") or ""),
            notes=str(kw.get("notes") or ""))
        if rec is None:
            raise bridge.SentinelError(
                "ta_evidence record needs setup and timeframe")
        out = {"ok": True, "action": "record", "record": rec.to_dict()}
        out["rendered"] = render_evidence(out)
        return out
    if action == "list":
        items = store.list(setup=str(kw.get("setup") or ""),
                           timeframe=str(kw.get("timeframe") or ""))
        limit = int(kw.get("limit") or 0)
        if limit > 0:
            items = items[:limit]
        now = time.time()
        records = []
        for r in items:
            d = r.to_dict()
            d["age_days"] = round(max(0.0, (now - r.timestamp) / 86400),
                                  1)
            records.append(d)
        out = {"ok": True, "action": "list", "count": len(records),
               "records": records}
        out["rendered"] = render_evidence(out)
        return out
    if action == "weighted":
        setup = str(kw.get("setup") or "")
        if not setup:
            raise bridge.SentinelError("ta_evidence weighted needs a setup")
        out = {"ok": True, "action": "weighted", "setup": setup,
               **store.weighted_results(setup)}
        out["rendered"] = render_evidence(out)
        return out
    if action == "monitor":
        out = {"ok": True, "action": "monitor",
               **store.monitor()}
        out["rendered"] = render_evidence(out)
        return out
    record_id = str(kw.get("record_id") or "")
    if not record_id:
        raise bridge.SentinelError("ta_evidence retire needs record_id")
    out = {"ok": True, "action": "retire", "record_id": record_id,
           "retired": store.retire(record_id)}
    out["rendered"] = render_evidence(out)
    return out


def render_evidence(out: dict[str, Any]) -> str:
    if out.get("action") == "record":
        rec = out.get("record") or {}
        return (f"evidence recorded: {rec.get('record_id')} — "
                f"{rec.get('setup')} {rec.get('timeframe')} "
                f"→ {rec.get('result')}")
    if out.get("action") == "list":
        lines = [f"evidence ({out.get('count')} record(s)):"]
        for rec in out.get("records") or []:
            lines.append(
                f"  • {rec.get('record_id')} {rec.get('setup')} "
                f"{rec.get('timeframe')} → {rec.get('result')} "
                f"(age {rec.get('age_days', 0):.1f}d)")
        return "\n".join(lines) or "no evidence on file yet."
    if out.get("action") == "weighted":
        weights = out.get("weights") or {}
        rate = out.get("decayed_win_rate")
        return (f"decay-weighted {out.get('setup')}: "
                f"{weights.get('win', 0):.2f}W / "
                f"{weights.get('loss', 0):.2f}L / "
                f"{weights.get('breakeven', 0):.2f}BE "
                f"({out.get('records', 0)} record(s), "
                f"decayed win rate "
                f"{f'{rate:.0%}' if rate is not None else 'n/a'})")
    if out.get("action") == "monitor":
        stale = out.get("stale") or []
        lines = [f"evidence monitor: {out.get('total', 0)} record(s), "
                 f"{len(stale)} stale"]
        for rec in stale:
            lines.append(
                f"  • STALE {rec.get('record_id')} {rec.get('setup')} "
                f"{rec.get('timeframe')} (age {rec.get('age_days', 0):.0f}d)")
        return "\n".join(lines)
    return (f"retired {out.get('record_id')}: "
            f"{'done' if out.get('retired') else 'not found'}")


# ── ta_status ────────────────────────────────────────────────────────────
def _probe_keyless(source: str, symbol: str = "BTCUSDT") -> dict[str, Any]:
    """Live-prove one keyless feed with a 2-bar fetch (no cache). Never
    raises — a failure is a reported fact, not an exception."""
    from ..ta import feeds as _feeds

    started = time.monotonic()
    try:
        fn = {"kraken": _feeds.fetch_kraken,
              "bybit": _feeds.fetch_bybit}[source]
        df = fn(symbol, "1h", 2)
        return {"source": source, "status": "live",
                "bars": int(len(df)),
                "last_close": round(float(df["close"].iloc[-1]), 2),
                "latency_ms": round((time.monotonic() - started) * 1000)}
    except Exception as exc:  # noqa: BLE001 - probe outcome is data
        return {"source": source, "status": "down",
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": round((time.monotonic() - started) * 1000)}


def _probe_connector(context: Any, source: str) -> dict[str, Any]:
    """Connector-gated feed state (Binance/Coinbase): needs the vault.
    Reports configured vs live-proven honestly — a locked vault is
    'not probed', never 'down'."""
    try:
        from ..accounts.vault import open_vault

        vault = open_vault(getattr(context, "db", None),
                           context=context, actor="ta-status")
    except Exception as exc:  # noqa: BLE001 - vault state is a result
        return {"source": source, "status": "not probed",
                "error": f"vault unavailable: {exc}"}
    try:
        # Static import (slice 141): the registry is a same-layer
        # (L5) peer of this L5-pinned tool module, and it imports
        # only accounts/vault + core + its own base — no cycle.
        from ..connectors.registry import create_connector

        conn = create_connector(source, vault)
        status = conn.status()
        connected = bool(getattr(status, "connected", False))
        return {"source": source,
                "status": "live" if connected else "not connected",
                "detail": (f"run `nm connectors connect --name {source}`"
                           if not connected else "")}
    except Exception as exc:  # noqa: BLE001 - probe outcome is data
        return {"source": source, "status": "not probed",
                "error": f"{type(exc).__name__}: {exc}"}


def ta_status(context: Any, probe: bool = True) -> dict[str, Any]:
    """Honest backend status: feeds (live-proven vs configured),
    paper vs live labels, the live-trading gates, meta/evidence store
    state, and the active NM_TA_* caps. ``probe=false`` skips the live
    feed checks (for tests / offline runs)."""
    from ..ta import feeds as _feeds

    feeds: dict[str, Any] = {}
    if probe:
        for src in ("kraken", "bybit"):
            feeds[src] = _probe_keyless(src)
        for src in ("binance", "coinbase"):
            feeds[src] = _probe_connector(context, src)
    else:
        for src in _feeds.SOURCES:
            feeds[src] = {"source": src, "status": "not probed"}
    # Live gates — read through the trading module's own helpers, so
    # the status can never drift from the gates that actually guard
    # live orders. Live is INERT unless every one passes.
    gates: dict[str, Any] = {"live_enabled": False}
    try:
        from .trading import _daily_live_loss_pct, _error_count, _trading_settings, _valid_unlock

        db = getattr(context, "db", None)
        if db is None:
            raise bridge.SentinelError(
                "no database in this context — gates unreadable, "
                "live treated as inert")
        settings = _trading_settings(context)
        gates = {
            "live_enabled": bool(getattr(settings, "live_enabled", False)),
            "unlock_valid": _valid_unlock(db) is not None,
            "max_daily_loss_pct": float(
                getattr(settings, "max_daily_loss_pct", 3.0)),
            "daily_loss_pct": round(_daily_live_loss_pct(db), 4),
            "consecutive_errors": _error_count(db),
        }
        gates["live_inert"] = not (
            gates["live_enabled"] and gates["unlock_valid"]
            and gates["daily_loss_pct"]
            < gates["max_daily_loss_pct"] / 100.0
            and gates["consecutive_errors"] < 3)
    except Exception as exc:  # noqa: BLE001 - gates unreadable is a fact
        gates["error"] = f"{type(exc).__name__}: {exc}"
        gates["live_inert"] = True
    store = evidence_store()
    evidence_state = {"path": evidence_store_path(),
                      "records": len(store.list())}
    try:
        evidence_state["stale"] = store.monitor()["stale_count"]
    except Exception:  # noqa: BLE001
        evidence_state["stale"] = 0
    from ..ta.meta import sklearn_available

    caps = {
        "NM_TA_MAX_BARS": os.environ.get("NM_TA_MAX_BARS", "0")
                          + " (0 = unlimited)",
        "NM_TA_COINBASE_PAGE_CANDLES": os.environ.get(
            "NM_TA_COINBASE_PAGE_CANDLES", "300"),
        "NM_TA_EVIDENCE_MAX_CHARS": os.environ.get(
            "NM_TA_EVIDENCE_MAX_CHARS", "0") + " (0 = unlimited)",
    }
    out: dict[str, Any] = {
        "ok": True,
        "mode": "paper (default) — live is inert unless every gate passes",
        "feeds": feeds,
        "live_gates": gates,
        "evidence": evidence_state,
        "meta_gate": {"path": meta_gate_path(),
                      "trained": os.path.isfile(meta_gate_path()),
                      "sklearn_available": sklearn_available()},
        "caps": caps,
    }
    out["rendered"] = render_status(out)
    return out


def render_status(out: dict[str, Any]) -> str:
    lines = ["┌─ TA status ────────────────────────────────────"]
    for src, info in (out.get("feeds") or {}).items():
        state = info.get("status")
        extra = ""
        if state == "live" and info.get("last_close") is not None:
            extra = (f" — last close {info['last_close']} "
                     f"({info.get('latency_ms')}ms)")
        elif info.get("error"):
            extra = f" — {info['error']}"
        elif info.get("detail"):
            extra = f" — {info['detail']}"
        lines.append(f"│ feed {src}: {state}{extra}")
    gates = out.get("live_gates") or {}
    lines.append(
        f"│ mode: {out.get('mode')}")
    lines.append(
        f"│ live gates: enabled={gates.get('live_enabled')} · "
        f"unlock={gates.get('unlock_valid')} · "
        f"daily loss {gates.get('daily_loss_pct')} vs "
        f"max {gates.get('max_daily_loss_pct')}% · "
        f"errors {gates.get('consecutive_errors')}/3 → "
        f"{'LIVE INERT' if gates.get('live_inert') else 'LIVE ARMED'}")
    ev = out.get("evidence") or {}
    lines.append(
        f"│ evidence: {ev.get('records')} record(s), "
        f"{ev.get('stale')} stale — {ev.get('path')}")
    meta = out.get("meta_gate") or {}
    lines.append(
        f"│ meta gate: {'trained' if meta.get('trained') else 'not trained'} "
        f"(sklearn={'yes' if meta.get('sklearn_available') else 'no'}) — "
        f"{meta.get('path')}")
    caps = out.get("caps") or {}
    lines.append("│ caps: " + "; ".join(f"{k}={v}" for k, v in caps.items()))
    lines.append("└─ paper is always available; live needs "
                 "`nm trade live unlock --confirm \"I understand\"`")
    return "\n".join(lines)


# ── registry ─────────────────────────────────────────────────────────────
def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "ta_backtest",
        description=(
            "TA backtest over a strategy or the fused committee, with the "
            "pass/fail bar — and every run recorded as decay-weighted "
            "evidence. Delegates the run to FinancialExpert; this adds "
            "the evidence write. Paper/research only, never executes. "
            "action-less: symbol, market, timeframe, profile, strategy, "
            "record_evidence."),
        capability=Capability.NET_OUT,
        parameters={
            "symbol": "str — e.g. BTC/USDT, XAUUSD",
            "market": "str — crypto|forex|stocks",
            "timeframe": "str — 1h, 4h, 1d",
            "profile": "str — default|aggressive|conservative",
            "strategy": "str — one strategy name, or empty for the committee",
            "record_evidence": "bool — record the outcome as evidence (default true)",
        },
    )
    def ta_backtest_tool(symbol: str = "", market: str = "crypto",
                         timeframe: str = "1h", profile: str = "default",
                         strategy: str = "",
                         record_evidence: bool = True,
                         **_kw: Any) -> dict[str, Any]:
        return ta_backtest(context, symbol, market, timeframe, profile,
                           strategy, record_evidence)

    @registry.register(
        "ta_indicators",
        description=(
            "Every TA indicator on live bars, latest values "
            "(RSI/MACD/Bollinger/ATR/ADX/stochastic/Ichimoku/supertrend/…). "
            "names filters (comma-separated, substring). "
            "meta_gate=true also approves the latest fused vote with the "
            "persisted meta gate (honest 'unavailable' when no gate is "
            "trained or sklearn is missing). Research only."),
        capability=Capability.NET_OUT,
        parameters={
            "symbol": "str — e.g. BTC/USDT, XAUUSD",
            "market": "str — crypto|forex|stocks",
            "timeframe": "str — 1h, 4h, 1d",
            "bars": "int — bars to load",
            "names": "str — comma-separated indicator filter",
            "meta_gate": "bool — approve the latest vote with the saved meta gate",
        },
    )
    def ta_indicators_tool(symbol: str = "", market: str = "crypto",
                           timeframe: str = "1h", bars: int = 600,
                           names: str = "", meta_gate: bool = False,
                           **_kw: Any) -> dict[str, Any]:
        return ta_indicators(context, symbol, market, timeframe, bars,
                             names, meta_gate)

    @registry.register(
        "ta_risk",
        description=(
            "Risk math, no market data, no money moved. "
            "size: shares + stop ladder from equity/entry/ATR/profile. "
            "stops: stop/target ladder. heat: portfolio heat from a JSON "
            "position list. kelly: Kelly fraction + drawdown shrink. "
            "allow: pre-trade gate verdict (governors, exposure cap)."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — size|stops|heat|kelly|allow",
            "equity": "float — account equity",
            "entry": "float — entry price",
            "atr": "float — ATR in price units",
            "profile": "str — default|aggressive|conservative",
            "side": "float — 1 long, -1 short",
            "symbol": "str — label only",
            "positions": "str — JSON list for heat: [{symbol, side, entry, shares, stop}]",
            "win_rate": "float — 0..1 (kelly)",
            "payoff": "float — avg win / avg loss (kelly)",
            "current_dd": "float — current drawdown fraction (kelly)",
            "current_exposure": "float — 0..1 (allow)",
            "correlation": "float — 0..1 (allow)",
        },
    )
    def ta_risk_tool(action: Any = 'size', equity: Any = None, entry: Any = None,
            atr: Any = None, profile: Any = None, side: Any = None, symbol: Any = None,
            positions: Any = None, win_rate: Any = None, payoff: Any = None,
            current_dd: Any = None, current_exposure: Any = None,
            correlation: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"equity": equity, "entry": entry, "atr": atr, "profile": profile, "side": side, "symbol": symbol, "positions": positions, "win_rate": win_rate, "payoff": payoff, "current_dd": current_dd, "current_exposure": current_exposure, "correlation": correlation}.items() if v is not None}
        return ta_risk(context, action, **_kw)

    @registry.register(
        "ta_lessons",
        description=(
            "Hard lessons from real backtests. check: the verdict for a "
            "symbol/timeframe — DO NOT TRADE blocks with evidence. "
            "list: every lesson, user-recorded first. record: store a "
            "new lesson from a real outcome (symbol, verdict, evidence)."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — check|list|record",
            "symbol": "str — e.g. XAUUSD",
            "timeframe": "str — e.g. 1h",
            "verdict": "str — e.g. DO NOT TRADE (record)",
            "evidence": "str — the backtest numbers (record)",
            "why": "str — why it happened (record)",
            "conditions": "str — conditions to revisit (record)",
        },
    )
    def ta_lessons_tool(action: Any = 'check', symbol: Any = None,
            timeframe: Any = None, verdict: Any = None, evidence: Any = None,
            why: Any = None, conditions: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"symbol": symbol, "timeframe": timeframe, "verdict": verdict, "evidence": evidence, "why": why, "conditions": conditions}.items() if v is not None}
        return ta_lessons(context, action, **_kw)

    @registry.register(
        "ta_meta",
        description=(
            "The persisted meta-labeling gate (ta/meta.py). fit: train on "
            "triple-barrier labels over live bars and save the gate "
            "(needs sklearn — honest error without it). approve: load "
            "the saved gate and approve/reject the latest fused vote. "
            "status: sklearn presence + saved-gate summary."),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — fit|approve|status",
            "symbol": "str — e.g. BTC/USDT",
            "market": "str — crypto|forex|stocks",
            "timeframe": "str — 1h, 4h, 1d",
            "bars": "int — bars to train/approve on",
            "threshold": "float — approval threshold (fit, default 0.55)",
        },
    )
    def ta_meta_tool(action: Any = 'status', symbol: Any = None, market: Any = None,
            timeframe: Any = None, bars: Any = None,
            threshold: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"symbol": symbol, "market": market, "timeframe": timeframe, "bars": bars, "threshold": threshold}.items() if v is not None}
        return ta_meta(context, action, **_kw)

    @registry.register(
        "ta_evidence",
        description=(
            "The TA evidence store, directly. record: one outcome "
            "(setup, timeframe, result win|loss|breakeven|unknown). "
            "list: records newest first. weighted: decay-weighted "
            "win/loss for a setup. monitor: stale setups, flagged "
            "explicitly, never silently dropped. retire: remove one "
            "record by id."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — record|list|weighted|monitor|retire",
            "setup": "str — e.g. backtest:committee:default",
            "timeframe": "str — e.g. 1h",
            "result": "str — win|loss|breakeven|unknown",
            "symbol": "str — e.g. BTC/USDT",
            "notes": "str — free text",
            "record_id": "str — for retire",
            "limit": "int — max records for list (0 = all)",
        },
    )
    def ta_evidence_tool(action: Any = 'list', setup: Any = None,
            timeframe: Any = None, result: Any = None, symbol: Any = None,
            notes: Any = None, record_id: Any = None, limit: Any = None) -> dict[str,
            Any]:
        _kw = {k: v for k, v in {"setup": setup, "timeframe": timeframe, "result": result, "symbol": symbol, "notes": notes, "record_id": record_id, "limit": limit}.items() if v is not None}
        return ta_evidence(context, action, **_kw)

    @registry.register(
        "ta_status",
        description=(
            "Honest TA backend status: which feeds are live-proven right "
            "now (keyless Kraken/Bybit probed live; Binance/Coinbase "
            "report connector state), paper vs live labels, the "
            "live-trading gates (live is inert unless every gate passes), "
            "meta/evidence store state, and the active NM_TA_* caps. "
            "probe=false skips the live feed checks."),
        capability=Capability.NET_OUT,
        parameters={
            "probe": "bool — live-probe the feeds (default true)",
        },
    )
    def ta_status_tool(probe: bool = True, **_kw: Any
                       ) -> dict[str, Any]:
        return ta_status(context, probe)
