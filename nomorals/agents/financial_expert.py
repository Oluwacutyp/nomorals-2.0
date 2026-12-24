"""FinancialExpert: Devon's conversational trading brain (Prompt 07).

Runs Devon's native TA stack (:mod:`nomorals.ta` — regime detection,
strategy committee, signal fusion, event backtester, risk manager ported
from the user's own Sentinel.py bot) over keyless market data, and explains
it in plain language: regime briefs, backtest verdicts, directional signals,
and side-by-side comparisons. Everything is research/education — never
financial advice.

The TA stack is imported lazily inside methods; importing this module must
stay cheap (no pandas at module top level).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..integrations import sentinel_bridge as bridge
from ..integrations.market_data import SentinelMarketProvider

__all__ = [
    "FinancialExpert",
    "AnalysisReport",
    "BacktestSummary",
    "Signal",
    "Comparison",
    "TradeIdea",
    "MacroReport",
    "SentinelMarketProvider",
    "DISCLAIMER",
]

_log = get_logger(__name__)

#: Daily bars fetched per macro leg (120d of history feeds the 55-bar
#: trinity window; 200 asks for a 6-month Yahoo range).
_MACRO_BARS = 200

#: A daily reading older than this is stale (matches the market-data
#: layer's own daily grace: 5 days covers weekends + holidays).
_MACRO_STALE_AFTER_S = 5 * 86400.0


def _fmt_date(ts: float | None) -> str:
    """Epoch → YYYY-MM-DD (UTC), or "unknown"."""
    if not ts:
        return "unknown"
    try:
        return time.strftime("%Y-%m-%d", time.gmtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "unknown"


def _reading_line(label: str, reading: dict[str, Any] | None,
                  now: float) -> str:
    """One plain-language macro leg: value, as-of date, source, staleness."""
    if not reading or reading.get("status") != "ok":
        err = (reading or {}).get("error") or "no data"
        return f"{label}: missing — {err}"
    value = reading.get("close")
    ts = reading.get("ts")
    stale = (isinstance(ts, (int, float)) and (now - ts) > _MACRO_STALE_AFTER_S)
    return (f"{label} {value:,.3f} (as of {_fmt_date(ts)}, "
            f"via {reading.get('source') or 'unknown'}"
            f"{', stale' if stale else ''})")


def _macro_summary_line(macro: dict[str, Any]) -> str:
    """One line on the macro wind for a report: live values, or the
    honest reason the read ran without them. Never invents a bias."""
    if not macro:
        return "Macro feed: no read attempted."
    status = macro.get("status")
    if status == "live":
        bias = macro.get("bias") or {}
        readings = macro.get("readings") or {}
        now = time.time()
        dxy = _reading_line("DXY", readings.get("dxy"), now)
        tny = _reading_line("US10Y", readings.get("tny"), now)
        reasons = bias.get("reasons") or []
        return (f"Macro wind: {dxy}; {tny} — "
                f"{bias.get('bias', 'neutral')} for gold"
                + (f" ({reasons[0]})" if reasons else ""))
    if status == "partial":
        readings = macro.get("readings") or {}
        bad = [f"{k}: {(v or {}).get('error') or 'no data'}"
               for k, v in readings.items() if (v or {}).get("status") != "ok"]
        return ("Macro wind partial — " + "; ".join(bad)
                + " — analysis ran without the macro read.")
    return (f"Macro feed unavailable: {macro.get('reason') or 'no data'} "
            "— analysis ran without the macro read.")


def _equity_summary_line(equity: dict[str, Any],
                         adaptive: dict[str, Any]) -> str:
    """One line on the desk equity feed: curve state + throttle."""
    points = (equity or {}).get("points") or []
    if not points:
        return "Desk equity: no journal history — sizing unthrottled."
    last = (equity or {}).get("last")
    return (f"Desk equity ${last:,.2f} ({len(points)} observations, "
            f"last {_fmt_date((equity or {}).get('last_ts'))}); "
            f"drawdown {(adaptive or {}).get('drawdown', 0.0):.1%}, "
            f"throttle {(adaptive or {}).get('throttle_factor', 1.0):.2f}.")

DISCLAIMER = (
    "For research and education only — not financial advice. "
    "Past performance does not predict future results."
)

_REGIME_WORDS = {
    "trend": "trending — price is moving with direction and momentum",
    "range": "ranging — price is bouncing between support and resistance",
    "squeeze": "squeezing — volatility is compressed, a breakout is brewing",
    "panic": "panicking — fear is driving sharp, disorderly moves",
}


def _regime_plain(label: str) -> str:
    low = (label or "").strip().lower()
    for key, words in _REGIME_WORDS.items():
        if key in low:
            return words
    return f"in a {label.strip() or 'neutral'} state"


def _top_strategies(ranked: Any, n: int = 3) -> list[dict[str, Any]]:
    """Top-n strategies from the engine's ranked DataFrame, JSON-safe."""
    out: list[dict[str, Any]] = []
    try:
        frame = ranked.head(n) if hasattr(ranked, "head") else ranked
        for name, row in frame.iterrows():
            get = row.get if hasattr(row, "get") else (lambda k, d=None: d)
            out.append({
                "name": str(name),
                "score": round(float(get("score", 0.0) or 0.0), 3),
                "sharpe": round(float(get("sharpe", 0.0) or 0.0), 2),
                "hit_rate": round(float(get("hit_rate", 0.0) or 0.0), 3),
                "turnover": round(float(get("turnover", 0.0) or 0.0), 3),
            })
    except Exception:  # noqa: BLE001 - best effort on odd frames
        pass
    return out


@dataclass
class AnalysisReport:
    id: str = ""
    symbol: str = ""
    market: str = "crypto"
    timeframe: str = "1h"
    bars: int = 0
    regime_label: str = ""
    regime_plain: str = ""
    bias: float = 0.0
    agreement: float = 0.0
    position_now: float = 0.0
    approved: bool = False
    size_fraction: float = 0.0
    stop_distance_pct: float = 0.0
    strategies: list[dict[str, Any]] = field(default_factory=list)
    n_strategies: int = 0
    created_at: float = 0.0
    # Honest-partial note (spec §6.2): "" when the full requested history
    # was available; otherwise names the shortfall, e.g.
    # "zone book thinner than requested (1h: 729/2000 bars)".
    bars_note: str = ""
    # Live macro read (see FinancialExpert._macro_read): bias dict +
    # per-symbol readings (DXY / US10Y / gold closes with timestamps).
    # {} when the feed was unavailable — never invented.
    macro: dict[str, Any] = field(default_factory=dict)
    # Desk equity feed (trading journal): {"points", "last", "last_ts",
    # "count"}. {} / empty points when the journal has no observations.
    equity: dict[str, Any] = field(default_factory=dict)
    # The pipeline's adaptive record: adjustments, throttle_factor,
    # drawdown, macro — proves which feeds actually shaped the read.
    adaptive: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "symbol": self.symbol, "market": self.market,
            "timeframe": self.timeframe, "bars": self.bars,
            "bars_note": self.bars_note,
            "regime_label": self.regime_label, "regime_plain": self.regime_plain,
            "bias": self.bias, "agreement": self.agreement,
            "position_now": self.position_now, "approved": self.approved,
            "size_fraction": self.size_fraction,
            "stop_distance_pct": self.stop_distance_pct,
            "strategies": self.strategies, "n_strategies": self.n_strategies,
            "created_at": self.created_at, "disclaimer": DISCLAIMER,
            "macro": self.macro, "equity": self.equity,
            "adaptive": self.adaptive,
        }

    def summary_text(self) -> str:
        lines = [
            f"{self.symbol} [{self.market} {self.timeframe}] — "
            f"{self.regime_plain} (regime: {self.regime_label.strip()}).",
            f"Engine bias {self.bias:+.2f} with {self.agreement:.0%} strategy "
            f"agreement; current stance "
            f"{'LONG' if self.position_now > 0 else 'SHORT' if self.position_now < 0 else 'FLAT'}"
            f"{' (ML-approved)' if self.approved else ''}.",
        ]
        if self.strategies:
            lines.append("Top strategies for this regime:")
            for i, s in enumerate(self.strategies, 1):
                lines.append(
                    f"  {i}. {s['name']} — score {s['score']}, "
                    f"sharpe {s['sharpe']}, hit-rate {s['hit_rate']:.0%}")
            unranked = self.n_strategies - len(self.strategies)
            if unranked > 0:
                lines.append(f"  ({unranked} more in the committee — too few "
                             "trades to rank)")
        if self.size_fraction:
            lines.append(
                f"Suggested risk size ~{self.size_fraction:.1%} of equity, "
                f"stop ~{self.stop_distance_pct:.1%} away.")
        lines.append(_macro_summary_line(self.macro))
        lines.append(_equity_summary_line(self.equity, self.adaptive))
        lines.append(DISCLAIMER)
        return "\n".join(lines)


@dataclass
class BacktestSummary:
    id: str = ""
    symbol: str = ""
    market: str = "crypto"
    profile: str = "default"
    metrics: dict[str, Any] = field(default_factory=dict)
    verdict: str = ""
    passes: bool = False
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "symbol": self.symbol, "market": self.market,
            "profile": self.profile, "metrics": self.metrics,
            "verdict": self.verdict, "passes": self.passes,
            "created_at": self.created_at, "disclaimer": DISCLAIMER,
        }

    def summary_text(self) -> str:
        m = self.metrics
        lines = [
            f"Backtest {self.symbol} [{self.market}, {self.profile}]:",
            f"  return {m.get('total_return', 0):+.1%} | CAGR "
            f"{m.get('cagr', 0):+.1%} | sharpe {m.get('sharpe', 0):.2f} | "
            f"sortino {m.get('sortino', 0):.2f}",
            f"  max drawdown {m.get('max_dd', 0):.1%} | profit factor "
            f"{m.get('profit_factor', 0):.2f} | win rate "
            f"{m.get('win_rate', 0):.0%} | trades {m.get('trades', 0)}",
            f"Verdict: {self.verdict}",
            DISCLAIMER,
        ]
        return "\n".join(lines)


@dataclass
class Signal:
    id: str = ""
    symbol: str = ""
    market: str = "crypto"
    direction: str = "flat"          # bullish | bearish | flat
    confidence: float = 0.0
    invalidation: str = ""
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "symbol": self.symbol, "market": self.market,
            "direction": self.direction, "confidence": self.confidence,
            "invalidation": self.invalidation,
            "created_at": self.created_at, "disclaimer": DISCLAIMER,
        }

    def summary_text(self) -> str:
        return (
            f"Signal {self.symbol} [{self.market}]: {self.direction.upper()} "
            f"(confidence {self.confidence:.0%}).\n"
            f"{self.invalidation}\n{DISCLAIMER}"
        )


@dataclass
class Comparison:
    symbols: list[str] = field(default_factory=list)
    market: str = "crypto"
    rows: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbols": self.symbols, "market": self.market,
            "rows": self.rows, "created_at": self.created_at,
            "disclaimer": DISCLAIMER,
        }

    def summary_text(self) -> str:
        lines = [f"Comparison [{self.market}]:"]
        for r in self.rows:
            lines.append(
                f"  {r['symbol']:14s} {r['regime_label'].strip():10s} "
                f"bias {r['bias']:+.2f} stance {r['stance']:5s} "
                f"top: {r['top_strategy']}")
        lines.append(DISCLAIMER)
        return "\n".join(lines)


@dataclass
class TradeIdea:
    id: str = ""
    symbol: str = ""
    market: str = "crypto"
    profile: str = "default"
    direction: str = "flat"          # long | short | flat
    entry: float = 0.0
    stop: float = 0.0
    target_1: float = 0.0
    target_2: float = 0.0
    size_fraction: float = 0.0
    risk_reward: float = 0.0
    confidence: float = 0.0
    rationale: str = ""
    created_at: float = 0.0
    # Same live feeds as AnalysisReport (see there for the contract).
    macro: dict[str, Any] = field(default_factory=dict)
    equity: dict[str, Any] = field(default_factory=dict)
    adaptive: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "symbol": self.symbol, "market": self.market,
            "profile": self.profile, "direction": self.direction,
            "entry": self.entry, "stop": self.stop,
            "target_1": self.target_1, "target_2": self.target_2,
            "size_fraction": self.size_fraction,
            "risk_reward": self.risk_reward, "confidence": self.confidence,
            "rationale": self.rationale,
            "created_at": self.created_at, "disclaimer": DISCLAIMER,
            "macro": self.macro, "equity": self.equity,
            "adaptive": self.adaptive,
        }

    def summary_text(self) -> str:
        if self.direction == "flat":
            return (f"Trade idea {self.symbol} [{self.market}, {self.profile}]: "
                    f"FLAT — {self.rationale}\n"
                    f"{_macro_summary_line(self.macro)}\n"
                    f"{_equity_summary_line(self.equity, self.adaptive)}\n"
                    f"{DISCLAIMER}")
        lines = [
            f"Trade idea {self.symbol} [{self.market}, {self.profile}]: "
            f"{self.direction.upper()} (confidence {self.confidence:.0%})",
            f"  entry ~{self.entry:,.4g} | stop {self.stop:,.4g} | "
            f"target1 {self.target_1:,.4g} | target2 {self.target_2:,.4g}",
            f"  risk:reward ~1:{self.risk_reward:.1f} | "
            f"size ~{self.size_fraction:.1%} of equity",
            f"  why: {self.rationale}",
            _macro_summary_line(self.macro),
            _equity_summary_line(self.equity, self.adaptive),
            DISCLAIMER,
        ]
        return "\n".join(lines)


@dataclass
class MacroReport:
    """The live macro wind + desk equity state, on its own.

    ``status`` is live | partial | unavailable; ``bias`` is the
    trinity-bias dict ({} when unavailable); ``readings`` maps
    xau/dxy/tny → {close, ts, source, status, error}; ``equity`` is
    the journal equity curve dict. Nothing here is ever filled from
    another source — a missing leg says so.
    """
    status: str = "unavailable"
    bias: dict[str, Any] = field(default_factory=dict)
    readings: dict[str, Any] = field(default_factory=dict)
    fetched_at: float = 0.0
    reason: str = ""
    equity: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status, "bias": self.bias,
            "readings": self.readings, "fetched_at": self.fetched_at,
            "reason": self.reason, "equity": self.equity,
            "created_at": self.created_at, "disclaimer": DISCLAIMER,
        }

    def summary_text(self) -> str:
        now = time.time()
        if self.status == "live":
            lines = [f"Macro wind (live, fetched {_fmt_date(self.fetched_at)}):"]
            for label, key in (("DXY", "dxy"), ("US10Y", "tny"),
                               ("Gold GC=F", "xau")):
                lines.append("  " + _reading_line(
                    label, (self.readings or {}).get(key), now))
            bias = self.bias or {}
            reasons = bias.get("reasons") or []
            lines.append(f"  Bias: {bias.get('bias', 'neutral')} for gold"
                         + (f" — {reasons[0]}" if reasons else ""))
            if bias.get("decoupled"):
                lines.append("  XAU/DXY decoupled — treat the bias with "
                             "skepticism.")
        elif self.status == "partial":
            lines = ["Macro wind (partial — bias needs all three legs):"]
            for label, key in (("DXY", "dxy"), ("US10Y", "tny"),
                               ("Gold GC=F", "xau")):
                lines.append("  " + _reading_line(
                    label, (self.readings or {}).get(key), now))
        else:
            lines = [f"Macro feed unavailable: "
                     f"{self.reason or 'no data'}."]
        lines.append(_equity_summary_line(self.equity, {}))
        lines.append(DISCLAIMER)
        return "\n".join(lines)


class FinancialExpert:
    """The conversational trading brain. Paper-first; live is gated elsewhere."""

    def __init__(self, context: Any, macro_fetcher=None) -> None:
        self.context = context
        self.db = getattr(context, "db", None)
        self.settings = getattr(context, "settings", None)
        # Test seam / override: ``macro_fetcher(symbol)`` returns
        # (closes, last_bar_ts, source). None → the keyless
        # market-data chain (Yahoo chart API → stooq).
        self._macro_fetcher = macro_fetcher
        self._macro = None

    # ── internals ─────────────────────────────────────────────────────
    def _bar(self) -> dict[str, float]:
        """The backtest quality bar (pass/fail on a backtest report).

        NOTE — this ``max_drawdown_pct`` (default 20%) is NOT the
        live account halt. It only grades a backtest: a strategy
        whose max drawdown exceeds it FAILS the bar. The number
        that can refuse a real order is the execution engine's
        ``MAX_DRAWDOWN_PCT`` (default 15%,
        ``agents/execution.py``, env
        ``NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT``) — the sole
        account halt. Two different jobs, two different knobs;
        see the comment on ``MAX_DRAWDOWN_PCT``. This one is env-
        configurable as ``NM_TRADING_MAX_DRAWDOWN_PCT``.
        """
        trading = getattr(self.settings, "trading", None)
        get = (lambda name, default: getattr(trading, name, default)
               if trading is not None else default)
        return {
            "min_sharpe": float(get("min_sharpe", 1.0)),
            "max_drawdown_pct": float(get("max_drawdown_pct", 20.0)),
            "min_profit_factor": float(get("min_profit_factor", 1.3)),
        }

    def _load_bars(self, symbol: str, market: str, timeframe: str,
                   bars: int):
        """OHLCV bars via the keyless market-data layer.

        Raises :exc:`bridge.SentinelError` (not raw network errors) so the
        /finance chat handler's existing error mapping keeps working.
        """
        from ..integrations import market_data
        try:
            return market_data.get_ohlcv(symbol, market=market,
                                         timeframe=timeframe, bars=bars)
        except market_data.MarketDataError as exc:
            raise bridge.SentinelError(
                f"market data unreachable for {symbol} [{market}]: {exc}"
            ) from exc

    @staticmethod
    def _ta():
        """Lazy import of the native TA stack (keeps module import cheap)."""
        from ..ta import backtest as ta_backtest
        from ..ta import pipeline as ta_pipeline
        from ..ta import risk as ta_risk
        from ..ta import strategies as ta_strategies
        return ta_pipeline, ta_strategies, ta_backtest, ta_risk

    def _room_log(self, text: str) -> None:
        """Best-effort log to the current Prompt-05 room, if any."""
        try:
            rooms = getattr(self.context, "rooms", None)
            room = getattr(self.context, "current_room", None)
            if rooms is not None and room is not None:
                log = getattr(rooms, "append_log", None)
                if callable(log):
                    log(room, text)
        except Exception:  # noqa: BLE001 - logging never breaks analysis
            pass

    # ── live feeds: macro (DXY / US10Y) + journal equity ─────────────
    @staticmethod
    def _market_data_closes(symbol: str):
        """Daily closes for one Yahoo macro symbol via the keyless
        market-data chain (Yahoo chart API → stooq, stdlib only).

        Returns ``(closes, last_bar_ts, source)``. Raises
        ``MarketDataError`` when every source fails — the caller
        records it, never invents a value.
        """
        from ..integrations import market_data

        df = market_data.get_ohlcv(symbol, market="stocks",
                                   timeframe="1d", bars=_MACRO_BARS)
        closes = [float(c) for c in df["close"].dropna().tolist()]
        if not closes:
            raise market_data.MarketDataError(f"no closes for {symbol}")
        last_ts = None
        try:
            idx = df.index
            if len(idx):
                last = idx[-1]
                last_ts = (float(last.value // 10 ** 9)
                           if hasattr(last, "value") else float(last))
        except Exception:  # noqa: BLE001 - ts is surface only
            pass
        source = getattr(df, "attrs", {}).get("source")
        return closes, last_ts, source or "market_data"

    def _macro_provider(self):
        """The cached TrinityBias provider (one per expert instance)."""
        if self._macro is None:
            from ..ta.macro import TrinityBias

            fetcher = self._macro_fetcher or self._market_data_closes
            self._macro = TrinityBias(fetch_closes=fetcher)
        return self._macro

    def _macro_read(self) -> dict[str, Any]:
        """Live macro read: bias + per-symbol readings. Never raises.

        Sync-refreshes when the cache is empty/stale (bounded by the
        fetchers' own timeouts); a failed fetch reports
        ``status="unavailable"`` (or ``"partial"`` when some legs
        landed) with the reason named.
        """
        provider = self._macro_provider()
        try:
            if provider.get() is None:
                provider.refresh()
        except Exception as exc:  # noqa: BLE001 - feed failure ≠ crash
            _log.debug("financial_expert macro refresh failed: %s", exc,
                       exc_info=True)
        bias = provider.get()
        readings = provider.readings()
        if bias is not None:
            return {"status": "live", "bias": bias, "readings": readings,
                    "fetched_at": bias.get("_ts"), "reason": ""}
        ok_legs = [v for v in (readings or {}).values()
                   if (v or {}).get("status") == "ok"]
        if readings is not None and ok_legs:
            bad = "; ".join(
                f"{k}: {(v or {}).get('error') or 'no data'}"
                for k, v in readings.items()
                if (v or {}).get("status") != "ok")
            return {"status": "partial", "bias": {}, "readings": readings,
                    "fetched_at": provider.fetched_at,
                    "reason": bad or "bias needs all three legs"}
        return {"status": "unavailable", "bias": {}, "readings": readings or {},
                "fetched_at": provider.fetched_at,
                "reason": provider.last_error or "no macro data fetched"}

    def equity_curve(self) -> dict[str, Any]:
        """The desk's equity curve from the trading journal.

        ``{"points", "last", "last_ts", "count"}`` — chronological
        ``equity_observation`` records. Empty when the journal has
        none; never raises.
        """
        try:
            from ..finance import trading_journal

            return trading_journal.equity_curve(settings=self.settings)
        except Exception as exc:  # noqa: BLE001 - feed failure ≠ crash
            _log.debug("financial_expert equity_curve failed: %s", exc,
                       exc_info=True)
            return {"points": [], "last": None, "last_ts": None, "count": 0}

    def macro_report(self) -> MacroReport:
        """The live macro wind + desk equity state, on its own."""
        read = self._macro_read()
        return MacroReport(
            status=read["status"], bias=read.get("bias") or {},
            readings=read.get("readings") or {},
            fetched_at=read.get("fetched_at") or 0.0,
            reason=read.get("reason") or "",
            equity=self.equity_curve(), created_at=time.time(),
        )

    # ── public API ────────────────────────────────────────────────────
    def analyze(self, symbol: str, market: str = "crypto",
                timeframe: str = "1h", bars: int = 2000) -> AnalysisReport:
        """Regime + committee read-out, fully native (no submodule needed).

        The live macro wind (DXY / US10Y) and the desk equity curve
        feed the pipeline as live inputs — a macro bias opposing the
        committee halves the bias, and the equity curve throttles
        sizing by drawdown. Either feed missing runs without it and
        says so in the report.
        """
        ta_pipeline, _, _, _ = self._ta()
        df = self._load_bars(symbol, market, timeframe, bars)
        macro_read = self._macro_read()
        equity = self.equity_curve()
        try:
            res = ta_pipeline.analyze(
                df, macro=self._macro_provider(),
                equity=equity["points"] or None)
        except ValueError as exc:
            raise bridge.SentinelError(f"analysis failed: {exc}") from exc
        # Honest partial (spec §6.2): a thin zone book must say so in the
        # output, never imply full history. res["bars"] is what the
        # pipeline saw; len(df) is what the feed actually returned.
        bars_note = ""
        try:
            got = len(df)
        except TypeError:
            got = int(res.get("bars") or 0)
        if got < bars:
            bars_note = (f"zone book thinner than requested "
                         f"({timeframe}: {got}/{bars} bars)")
        out = AnalysisReport(
            id=new_id("ta"), symbol=symbol, market=market,
            timeframe=timeframe, bars=res["bars"],
            bars_note=bars_note,
            regime_label=res["regime_label"],
            regime_plain=_regime_plain(res["regime_label"]),
            bias=res["bias"],
            agreement=res["agreement"],
            position_now=res["position_now"],
            approved=res["approved"],
            size_fraction=res["size_fraction"],
            # pipeline reports a percent number; the dataclass/format below
            # expect a fraction (also fixes the old engine's ×100 display bug).
            stop_distance_pct=res["stop_distance_pct"] / 100.0,
            strategies=_top_strategies(res["ranked"]),
            n_strategies=res["n_strategies"],
            created_at=time.time(),
            macro=macro_read, equity=equity,
            adaptive=res.get("adaptive") or {},
        )
        self._room_log(f"analyze {symbol}: {out.regime_label.strip()} "
                       f"bias={out.bias:+.2f}")
        _log.info("financial_expert.analyze %s -> %s", symbol,
                  out.regime_label.strip())
        return out

    def backtest(self, symbol: str, market: str = "crypto",
                 strategy: str | None = None,
                 profile: str = "default",
                 timeframe: str = "1h") -> BacktestSummary:
        """Event-driven backtest over the named strategy (or the committee).

        Unlike the old engine path, ``strategy`` is actually honored here:
        pass e.g. ``"trend_follow"`` to backtest just that strategy, or omit
        it to backtest the fused committee. Runs Sentinel's bar-by-bar
        broker simulator (fees, spread, ATR slippage, 1-bar latency).
        """
        ta_pipeline, ta_strategies, ta_backtest, ta_risk = self._ta()
        profile = (profile or "default").strip().lower()
        if profile not in ta_risk.PROFILES:
            raise bridge.SentinelError(
                f"unknown profile {profile!r}")
        df = self._load_bars(symbol, market, timeframe, 2000)
        names: list[str]
        if strategy:
            # Validates the name; KeyError -> clean SentinelError.
            try:
                ta_strategies.get_strategy(strategy)
            except KeyError as exc:
                raise bridge.SentinelError(str(exc)) from exc
            names = [strategy.strip().lower().replace("-", "_")]
            label = names[0]
        else:
            names = ta_strategies.list_strategies()
            label = f"committee({len(names)})"
        frames = ta_strategies.run_zoo(names, df)
        if not frames:
            raise bridge.SentinelError(
                f"no strategy produced signals for {symbol}")
        if strategy:
            sig = frames[names[0]]
            pos = (sig["signal"].astype(float)
                   * sig["confidence"].astype(float)
                   * sig["gate"].astype(float))
            position = pos.rename("position")
        else:
            position = ta_pipeline.committee_position(
                df, names, min_agreement=0.0)
        raw = ta_backtest.EventBacktester().run(df, position)
        metrics = {
            k: raw.get(k) for k in (
                "final_equity", "total_return", "cagr", "sharpe", "sortino",
                "max_dd", "profit_factor", "win_rate", "trades", "turnover",
                "exposure")
        }
        bar = self._bar()
        checks = [
            (f"sharpe ≥ {bar['min_sharpe']}",
             float(metrics.get("sharpe") or 0) >= bar["min_sharpe"]),
            (f"max drawdown ≤ {bar['max_drawdown_pct']}%",
             abs(float(metrics.get("max_dd") or 0)) * 100
             <= bar["max_drawdown_pct"]),
            (f"profit factor ≥ {bar['min_profit_factor']}",
             float(metrics.get("profit_factor") or 0)
             >= bar["min_profit_factor"]),
        ]
        passes = all(ok for _, ok in checks)
        verdict = (
            f"{'PASSES' if passes else 'FAILS'} the bar "
            f"[{label}]: "
            + ", ".join(f"{name} {'✓' if ok else '✗'}"
                        for name, ok in checks))
        out = BacktestSummary(
            id=new_id("tb"), symbol=symbol, market=market, profile=profile,
            metrics={k: (round(float(v), 4) if isinstance(v, (int, float))
                         else v) for k, v in metrics.items()},
            verdict=verdict, passes=passes, created_at=time.time(),
        )
        self._room_log(f"backtest {symbol} [{label}]: {verdict}")
        _log.info("financial_expert.backtest %s [%s] passes=%s", symbol,
                  label, passes)
        return out

    def signal(self, symbol: str, market: str = "crypto",
               timeframe: str = "1h") -> Signal:
        rep = self.analyze(symbol, market=market, timeframe=timeframe,
                           bars=600)
        pos = rep.position_now
        direction = ("bullish" if pos > 0 else
                     "bearish" if pos < 0 else "flat")
        confidence = min(0.95, abs(rep.bias) * 0.5 + rep.agreement * 0.5)
        # Invalidation from the stop distance: price from the last scan.
        invalidation = (
            f"{direction.capitalize()} while the regime holds; "
            f"invalid below a {rep.stop_distance_pct:.1f}% adverse move "
            f"(engine stop distance)."
            if direction != "flat" else
            "No directional edge right now — agreement too low or "
            "ML gate not approving. Waiting is the position.")
        return Signal(
            id=new_id("ts"), symbol=symbol, market=market,
            direction=direction, confidence=round(confidence, 2),
            invalidation=invalidation, created_at=time.time(),
        )

    def compare(self, symbols: list[str],
                market: str = "crypto") -> Comparison:
        rows: list[dict[str, Any]] = []
        for symbol in symbols:
            try:
                rep = self.analyze(symbol, market=market, bars=600)
                pos = rep.position_now
                rows.append({
                    "symbol": symbol,
                    "regime_label": rep.regime_label,
                    "bias": round(rep.bias, 3),
                    "stance": ("LONG" if pos > 0 else
                               "SHORT" if pos < 0 else "FLAT"),
                    "top_strategy": (rep.strategies[0]["name"]
                                     if rep.strategies else "—"),
                    "ok": True,
                })
            except Exception as exc:  # noqa: BLE001 - one bad symbol ≠ no table
                rows.append({"symbol": symbol, "ok": False,
                             "error": str(exc)[:160]})
        return Comparison(symbols=list(symbols), market=market, rows=rows,
                          created_at=time.time())

    def trade_idea(self, symbol: str, market: str = "crypto",
                   profile: str = "default") -> TradeIdea:
        """A full trade plan: direction, entry, stop, targets, size.

        Runs the native committee under the requested risk profile
        (default|aggressive|conservative) and turns the fused signal +
        ATR stop ladder + risk-manager sizing into plain language.
        Research only.
        """
        ta_pipeline, _, _, ta_risk = self._ta()
        profile = (profile or "default").strip().lower()
        if profile not in ta_risk.PROFILES:
            raise bridge.SentinelError(
                f"unknown profile {profile!r}")
        df = self._load_bars(symbol, market, "1h", 600)
        macro_read = self._macro_read()
        equity = self.equity_curve()
        try:
            res = ta_pipeline.analyze(df, profile=profile,
                                      macro=self._macro_provider(),
                                      equity=equity["points"] or None)
        except ValueError as exc:
            raise bridge.SentinelError(f"analysis failed: {exc}") from exc
        pos = res["position_now"]
        direction = "long" if pos > 0 else "short" if pos < 0 else "flat"
        entry = res["entry"]
        stops = res["stops"]
        stop = stops["stop"]
        target_1 = stops["target_1"]
        target_2 = stops["target_2"]
        risk = abs(entry - stop)
        reward = abs(target_2 - entry)
        rr = round(reward / risk, 2) if risk > 0 and reward > 0 else 0.0
        bias = res["bias"]
        agreement = res["agreement"]
        confidence = round(min(0.95, abs(bias) * 0.5 + agreement * 0.5), 2)
        regime = res["regime_label"].strip()
        top = (res["ranked"].index[0] if len(res["ranked"]) else "committee")
        gate = res["approval_method"]
        if direction == "flat":
            rationale = (
                f"committee is flat on {symbol}: "
                f"{_regime_plain(regime)}, agreement "
                f"{agreement:.0%} below the entry bar. Waiting is the "
                f"position.")
        else:
            rationale = (
                f"{regime} regime with {agreement:.0%} committee agreement "
                f"(top: {top}); {gate} "
                f"{'approved' if res['approved'] else 'did not approve'} "
                f"the {direction}. Stop = {ta_risk.PROFILES[profile]['stop_atr']}×ATR, "
                f"targets = 1R/2R.")
        out = TradeIdea(
            id=new_id("ti"), symbol=symbol, market=market, profile=profile,
            direction=direction, entry=entry, stop=stop,
            target_1=target_1, target_2=target_2,
            size_fraction=res["size_fraction"],
            risk_reward=rr, confidence=confidence, rationale=rationale,
            created_at=time.time(),
            macro=macro_read, equity=equity,
            adaptive=res.get("adaptive") or {},
        )
        self._room_log(f"trade idea {symbol}: {direction} rr={rr}")
        return out

    def strategies(self) -> list[dict[str, Any]]:
        """The native strategy zoo: name, kind, params, one-line blurb."""
        _, ta_strategies, _, _ = self._ta()
        blurbs = {
            "trend_follow": "EMA-rail trend riding, momentum-confirmed",
            "mean_reversion": "z-score fade with hysteresis + squeeze guard",
            "breakout": "Donchian breakout, ADX-confirmed",
            "momentum": "RSI + MACD agreement, ADX-gated",
            "ichimoku_trend": "price vs Ichimoku cloud + tenkan/kijun",
            "vwap_bounce": "fade VWAP deviations, ADX-gated",
            "rsi_divergence": "RSI/price divergence reversals at extremes",
            "bollinger_squeeze": "volatility-squeeze release breakouts",
            "sar_reversal": "Parabolic SAR stop-and-reverse",
            "connors_rsi2": "Connors RSI(2) mean-reversion at extremes",
            "heikin_ashi_trend": "Heikin-Ashi candle-run trend following",
            "keltner_breakout": "Keltner-channel breakout, volume-confirmed",
            "macd_cross": "MACD signal-line crossovers",
            "pattern_confluence": "multi-pattern confluence scoring",
            "stoch_cross": "stochastic %K/%D crossovers at extremes",
            "supertrend": "Supertrend + ADX trend filter",
        }
        out = []
        for name in ta_strategies.list_strategies():
            strat = ta_strategies.get_strategy(name)
            out.append({
                "name": name,
                "kind": strat.kind,
                "params": strat.describe()["params"],
                "blurb": blurbs.get(name, ""),
            })
        return out

    def quote(self, symbol: str,
              market: str = "crypto") -> dict[str, Any] | None:
        """Keyless spot quote (no engine needed)."""
        return SentinelMarketProvider().quote(symbol, market=market)

    def watch_price(self, symbol: str, market: str = "crypto",
                    condition: dict[str, Any] | None = None,
                    name: str = "") -> dict[str, Any]:
        """Register a price alert through the watchers system.

        ``condition`` is a watcher condition dict, e.g.
        ``{"op": "lt", "field": "value", "value": 60000}`` (fires when the
        price drops below 60000) or ``{"op": "changed_by_pct",
        "field": "value", "value": 5}``. Reuses the existing ``price``
        watcher kind — no duplicate alert machinery.
        """
        from .watchers import WatcherAgent
        agent = WatcherAgent(self.context)
        target = {"source": "market",
                  "symbol": (symbol or "").strip().upper(),
                  "market": (market or "crypto").strip().lower()}
        text = (f"watch {market} price {symbol} "
                f"{name or 'price alert'}").strip()
        return agent.add(
            text, kind="price", target=target,
            condition=dict(condition) if condition else None,
            name=name or f"{target['symbol']} price alert")
