"""MT5 / signal-feed data validation + per-symbol quarantine.

The failure this organ exists to kill (owner screenshot banner):

    Xauusd signal alert bot: MT5 engine FAILED to start:
    worker dataframe spread absurd...

Scope, per Stephanie's correction: GoldenSwing is its own repo
(``Oluwacutyp/goldenswing``) and owns the root-cause fix in its
MT5 worker.  Quarantining/suppressing an error is NOT a fix, here
or there.  What nomorals owns is (a) correct units/spec handling
on THIS side of the integration — MT5 candle ``spread`` is in
POINTS, not price; treating 30 points on XAUUSD as a 30.00 price
spread is exactly how a sane 0.30 spread (1.1 bps) gets labelled
"absurd" (113 bps) — so :func:`normalize_mt5_quote` converts with
the symbol's point size/digits and sane frames pass and trade;
and (b) honest integration/error surfacing for genuinely bad
external data: plain labelled reasons, learning records, no
engine-kill cascade inside nomorals, owner override and
self-provisioning intact.  Quarantine below is that labelling/
isolation alongside the root fix — never the remedy itself.

One symbol's bad dataframe — an absurd spread, a stale tick, an
inverted bid/ask, NaNs, a price that teleported — must never kill
the engine for every other symbol.  The contract here:

- **Validate per symbol, quarantine per symbol.**  Absurd spread,
  inverted/zero/negative bid-ask, NaN/inf/non-numeric fields, stale
  or future ticks, absurd price jumps, empty/garbled frames and
  provider exceptions quarantine *that symbol/feed only*, with a
  plain-language reason the owner can act on.
- **Engine starts degraded-honest.**  :meth:`SignalFeedEngine.start`
  never raises for per-symbol data problems.  It starts with the
  sane symbols, lists the quarantined ones with reasons, retry
  times and self-provisioning hints, and says ``degraded`` out
  loud — never a fake all-green, never a total failure banner.
- **Auto-recovery with hysteresis, no flap.**  A quarantined symbol
  returns only after N consecutive sane frames *inside a stricter
  spread band* than the quarantine line; a bad frame resets the
  streak; repeated quarantine/recovery flapping raises the streak
  required.  A genuine price-level shift (weekend gap) is accepted
  once the new level proves stable, instead of quarantining
  forever against a dead reference price.
- **Owner override, recorded.**  The owner can force-include a
  quarantined symbol (Devon's autonomy is never caged by a data
  check); the override, who/when/why, lands in the symbol history
  and the learning ledger under its true label (``permission`` —
  an access grant, never dressed as a data success).  Validation
  keeps running and reporting while overridden.
- **Learning, true labels.**  Quarantine = failure (``stale`` when
  the tick is stale), recovery/engine-start = success only when
  actually so (degraded start is recorded as the partial it is),
  override = ``permission`` slice.  Via the finance department's
  shared ``record_outcome``; fail-open, injectable for tests.
- **Self-provisioning path.**  Every quarantine carries retry
  scheduling (exponential backoff, owner-overridable) and concrete
  provision hints (check the terminal's symbol spec / point size,
  resubscribe the symbol, market-hours check, feed-worker restart)
  so Devon can heal the feed herself instead of waiting on a human.
- **Owner sovereignty over every threshold.**  All limits are
  env-configurable (``NM_FINANCE_FEED_*``); ``0`` disables a check.
  Per-symbol overrides (spread cap, point size) beat globals.
  Nothing here filters content or restricts Devon — it only refuses
  to *trust* numbers that cannot be true, and the owner can always
  overrule even that.

Frames accepted (no pandas dependency — duck-typed): a single tick
dict/object, a list of tick/candle dicts or objects, a column dict
``{"bid": [...], "ask": [...]}``, or a dataframe-like object
(``to_dict("records")`` / ``iterrows()`` / ``records``).  MT5 candle
frames (``time/open/high/low/close/spread`` with spread in points)
and tick frames (``bid/ask/last/time``) are both first-class: the
screenshot's "worker dataframe spread" is the candle ``spread``
column, converted with the symbol's point size.

Standalone proof: ``python -m nomorals.finance.feed_validation``
(fake frames only; no network, no credentials, no terminal).
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from ..core.limits import is_unlimited, register_cap
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

__all__ = [
    "REASON_ABSURD_SPREAD", "REASON_INVERTED", "REASON_NAN",
    "REASON_STALE", "REASON_FUTURE", "REASON_JUMP", "REASON_EMPTY",
    "REASON_GARBLED", "REASON_FEED_ERROR", "REASON_NONPOSITIVE",
    "FeedPolicy", "Tick", "ValidationResult", "SymbolState",
    "SignalFeedEngine", "normalize_frame", "normalize_mt5_quote",
    "validate_frame",
    "validate_tick", "default_engine", "feed_tool_action",
    "FEED_TOOL_ACTIONS", "qa_self_check", "main",
    "PROVISION_HINTS",
]

REASON_ABSURD_SPREAD = "absurd_spread"
REASON_INVERTED = "inverted_bid_ask"
REASON_NAN = "nan_or_missing"
REASON_STALE = "stale_tick"
REASON_FUTURE = "future_tick"
REASON_JUMP = "absurd_price_jump"
REASON_EMPTY = "empty_frame"
REASON_GARBLED = "garbled_frame"
REASON_FEED_ERROR = "feed_error"
REASON_NONPOSITIVE = "nonpositive_price"

#: What Devon/the owner can actually do about each reason — the
#: self-provisioning path, in plain words, attached to every
#: quarantine instead of a dead-end error banner.
PROVISION_HINTS: dict[str, list[str]] = {
    REASON_ABSURD_SPREAD: [
        "check the terminal symbol spec: spread is in points, so a "
        "wrong point size (or a mis-scaled worker dataframe) makes "
        "a normal spread look absurd — set the symbol point size "
        "override if the broker's spec differs",
        "resubscribe the symbol in the terminal / restart the feed "
        "worker for this symbol only",
        "if the market is genuinely this wide (news, rollover), "
        "wait for the retry or force-include as owner override",
    ],
    REASON_INVERTED: [
        "bid above ask means the feed columns are swapped or the "
        "worker dataframe is misaligned — check the worker's "
        "column mapping for this symbol",
        "resubscribe the symbol; if it persists, restart the feed "
        "worker for this symbol only",
    ],
    REASON_NAN: [
        "NaN/missing fields usually mean the terminal had no tick "
        "for this symbol yet — ensure the symbol is selected in "
        "Market Watch / subscribed",
        "restart the feed worker for this symbol if NaNs persist",
    ],
    REASON_STALE: [
        "check market hours for this symbol (weekend/rollover "
        "closure looks exactly like a stale tick)",
        "check the terminal connection and that the symbol is "
        "subscribed; resubscribe if the tick does not advance",
    ],
    REASON_FUTURE: [
        "tick timestamp is ahead of local time — check terminal/"
        "worker clock skew and timezone handling (MT5 server time "
        "vs UTC is the usual culprit)",
    ],
    REASON_JUMP: [
        "price teleported vs the last sane price: either a bad "
        "print / wrong symbol mapping, or a genuine gap (news, "
        "weekend open) — a stable new level is auto-accepted "
        "after the recovery streak",
        "verify the symbol mapping in the worker if the new level "
        "matches a different instrument",
    ],
    REASON_EMPTY: [
        "worker returned no rows: ensure the symbol is subscribed "
        "and the requested timeframe has history in the terminal",
    ],
    REASON_GARBLED: [
        "frame shape was not recognisable as ticks or candles — "
        "check the worker dataframe columns for this symbol",
    ],
    REASON_FEED_ERROR: [
        "the feed provider raised for this symbol — check the "
        "terminal/worker for this symbol; other symbols are "
        "unaffected and this one retries with backoff",
    ],
    REASON_NONPOSITIVE: [
        "zero/negative prices mean no real quote — ensure the "
        "symbol is subscribed and the market is open",
    ],
}

#: Default MT5 point sizes (price units per point) for common
#: symbols; owner/per-symbol override always wins.  Unknown symbols
#: fall back to a points-only absurdity bound (see FeedPolicy).
_DEFAULT_POINT_SIZES: dict[str, float] = {
    "XAUUSD": 0.01, "XAGUSD": 0.001, "BTCUSD": 0.01, "ETHUSD": 0.01,
    "EURUSD": 0.00001, "GBPUSD": 0.00001, "USDJPY": 0.001,
    "AUDUSD": 0.00001, "USDCAD": 0.00001, "USDCHF": 0.00001,
    "NZDUSD": 0.00001, "EURGBP": 0.00001, "EURJPY": 0.001,
    "GBPJPY": 0.001, "US30": 0.01, "NAS100": 0.01, "SPX500": 0.01,
}


def _env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class FeedPolicy:
    """Validation thresholds.  ``0`` disables that check (owner
    sovereignty: no threshold here is imposed on the owner)."""

    #: Spread wider than this fraction of mid (bps) is absurd.
    #: XAUUSD normally runs ~1-3 bps; 100 bps = 1% of price.
    max_spread_bps: float = 100.0
    #: Recovery requires spread inside this factor of the cap
    #: (hysteresis band, so a borderline feed cannot flap).
    recovery_spread_factor: float = 0.8
    #: Tick older than this (seconds) is stale.
    max_age_s: float = 600.0
    #: Tick further than this into the future is clock-skew garbage.
    max_future_s: float = 300.0
    #: Mid move vs last sane mid beyond this (bps) is a teleport.
    max_jump_bps: float = 500.0
    #: Jump reference older than this is not trusted (0 = always).
    jump_reference_max_age_s: float = 3600.0
    #: Consecutive sane frames required to leave quarantine.
    recover_streak: int = 3
    #: Re-quarantine within this window counts as a flap and
    #: doubles the required recovery streak (capped x8).
    flap_window_s: float = 60.0
    #: Retry backoff for quarantined symbols.
    retry_base_s: float = 5.0
    retry_max_s: float = 300.0
    #: Points-only absurdity bound when no point size is known.
    max_spread_points_unknown: float = 100_000.0
    #: Per-symbol history rows kept (0 = unlimited).
    history_max: int = 200
    #: Per-symbol overrides: {symbol: {max_spread_bps, point_size,
    #: max_age_s, max_jump_bps, recover_streak}}.
    symbol_overrides: dict[str, dict[str, float]] = field(
        default_factory=dict)
    point_sizes: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "FeedPolicy":
        return cls(
            max_spread_bps=_env_float(
                "NM_FINANCE_FEED_MAX_SPREAD_BPS", 100.0),
            recovery_spread_factor=_env_float(
                "NM_FINANCE_FEED_RECOVERY_SPREAD_FACTOR", 0.8),
            max_age_s=_env_float("NM_FINANCE_FEED_MAX_AGE_S", 600.0),
            max_future_s=_env_float(
                "NM_FINANCE_FEED_MAX_FUTURE_S", 300.0),
            max_jump_bps=_env_float(
                "NM_FINANCE_FEED_MAX_JUMP_BPS", 500.0),
            jump_reference_max_age_s=_env_float(
                "NM_FINANCE_FEED_JUMP_REFERENCE_MAX_AGE_S", 3600.0),
            recover_streak=max(1, int(_env_float(
                "NM_FINANCE_FEED_RECOVER_STREAK", 3))),
            flap_window_s=_env_float(
                "NM_FINANCE_FEED_FLAP_WINDOW_S", 60.0),
            retry_base_s=_env_float(
                "NM_FINANCE_FEED_RETRY_BASE_S", 5.0),
            retry_max_s=_env_float(
                "NM_FINANCE_FEED_RETRY_MAX_S", 300.0),
            history_max=int(_env_float(
                "NM_FINANCE_FEED_HISTORY_MAX", 200)),
        )

    def for_symbol(self, symbol: str) -> "FeedPolicy":
        over = self.symbol_overrides.get(symbol.upper()) or {}
        if not over:
            return self
        merged = FeedPolicy(**{**asdict(self),
                               "symbol_overrides": dict(
                                   self.symbol_overrides),
                               "point_sizes": dict(self.point_sizes)})
        for key, value in over.items():
            # point_size is read via point_size() from the override
            # dict; setting it as an attribute would shadow the
            # method.  Only real policy fields merge.
            if key in FeedPolicy.__dataclass_fields__:
                setattr(merged, key, value)
        return merged

    def point_size(self, symbol: str) -> float | None:
        sym = symbol.upper()
        over = (self.symbol_overrides.get(sym) or {}).get("point_size")
        if over:
            return float(over)
        if sym in self.point_sizes:
            return float(self.point_sizes[sym])
        # Broker suffixes (XAUUSDm, EURUSD.pro) share the base spec.
        for base, size in _DEFAULT_POINT_SIZES.items():
            if sym.startswith(base):
                return size
        return None


@dataclass
class Tick:
    """One normalised quote/candle row, whatever the frame shape."""

    symbol: str
    bid: float | None = None
    ask: float | None = None
    last: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    spread_points: float | None = None
    timestamp: float | None = None  # epoch seconds
    #: Fields present in the frame but not numeric (named, not
    #: silently dropped — "garbage" bid is a broken feed).
    invalid_fields: tuple[str, ...] = ()

    @property
    def mid(self) -> float | None:
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / 2.0
        for value in (self.close, self.last, self.bid, self.ask):
            if value is not None:
                return value
        return None


@dataclass
class ValidationResult:
    symbol: str
    ok: bool
    reason: str = ""          # REASON_* when not ok
    plain: str = ""           # owner-readable sentence
    spread_bps: float | None = None
    mid: float | None = None
    age_s: float | None = None
    rows: int = 0
    bad_rows: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out  # NaN/inf preserved: validation names them


def _epoch(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(
            tzinfo=timezone.utc)
        return dt.timestamp()
    num = _num(value)
    if num is not None and math.isfinite(num):
        # MT5 time_msc / millisecond epochs vs second epochs.
        return num / 1000.0 if num > 1e11 else num
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return None


_ALIASES = {
    "bid": ("bid", "bid_price", "best_bid"),
    "ask": ("ask", "ask_price", "best_ask"),
    "last": ("last", "price", "last_price", "mid"),
    "open": ("open", "o"), "high": ("high", "h"),
    "low": ("low", "l"), "close": ("close", "c"),
    "spread_points": ("spread", "spread_points", "spread_pts"),
    "timestamp": ("time", "timestamp", "ts", "datetime", "date",
                  "time_msc", "epoch"),
}


def _row_to_tick(symbol: str, row: Any) -> Tick | None:
    if isinstance(row, Tick):
        return row
    get: Callable[[str], Any]
    if isinstance(row, Mapping):
        lowered = {str(k).lower(): v for k, v in row.items()}
        get = lambda name: lowered.get(name)  # noqa: E731
    elif hasattr(row, "__dict__") or hasattr(row, "bid") \
            or hasattr(row, "close"):
        get = lambda name: getattr(row, name, None)  # noqa: E731
    else:
        return None
    values: dict[str, Any] = {}
    for field_name, aliases in _ALIASES.items():
        for alias in aliases:
            value = get(alias)
            if value is not None:
                values[field_name] = value
                break
    if not values:
        return None
    invalid = tuple(
        name for name in ("bid", "ask", "last", "open", "high",
                          "low", "close", "spread_points")
        if name in values and _num(values[name]) is None)
    return Tick(
        symbol=symbol, invalid_fields=invalid,
        bid=_num(values.get("bid")), ask=_num(values.get("ask")),
        last=_num(values.get("last")), open=_num(values.get("open")),
        high=_num(values.get("high")), low=_num(values.get("low")),
        close=_num(values.get("close")),
        spread_points=_num(values.get("spread_points")),
        timestamp=_epoch(values.get("timestamp")),
    )


def normalize_frame(symbol: str, frame: Any) -> list[Tick]:
    """Any worker frame shape -> list[Tick] (possibly empty).

    Never raises: an unrecognisable frame is an empty list, which
    validation then names honestly (empty/garbled) per symbol.
    """
    sym = (symbol or "").strip().upper()
    if frame is None:
        return []
    rows: Any = None
    try:
        if isinstance(frame, (Tick, Mapping)) and not _is_column_dict(frame):
            rows = [frame]
        elif _is_column_dict(frame):
            cols = {str(k).lower(): list(v)  # type: ignore[arg-type]
                    for k, v in frame.items()}  # type: ignore[union-attr]
            n = max((len(v) for v in cols.values()), default=0)
            rows = [{k: (v[i] if i < len(v) else None)
                     for k, v in cols.items()} for i in range(n)]
        elif hasattr(frame, "to_dict"):
            try:
                rows = frame.to_dict("records")
            except Exception:
                rows = None
        if rows is None and hasattr(frame, "iterrows"):
            rows = [row for _idx, row in frame.iterrows()]
        if rows is None and hasattr(frame, "records"):
            rows = list(frame.records)
        if rows is None and isinstance(frame, Iterable) \
                and not isinstance(frame, (str, bytes)):
            rows = list(frame)
    except Exception:
        return []
    if rows is None:
        return []
    ticks = []
    for row in rows:
        tick = _row_to_tick(sym, row)
        if tick is not None:
            ticks.append(tick)
    return ticks


def _is_column_dict(frame: Any) -> bool:
    if not isinstance(frame, Mapping) or not frame:
        return False
    keys = {str(k).lower() for k in frame}
    known = {a for aliases in _ALIASES.values() for a in aliases}
    if not keys & known:
        return False
    return any(isinstance(v, (list, tuple)) for v in frame.values())


def validate_tick(tick: Tick, policy: FeedPolicy, *,
                  now: float | None = None,
                  reference_mid: float | None = None,
                  reference_at: float | None = None,
                  recovery: bool = False) -> ValidationResult:
    """Judge one tick/candle.  Pure; plain reason on failure."""
    now = time.time() if now is None else now
    sym = tick.symbol
    if tick.invalid_fields:
        return ValidationResult(
            sym, False, REASON_NAN,
            f"{sym}: field(s) {', '.join(tick.invalid_fields)} "
            f"present but not numeric — the worker dataframe is "
            f"garbled for this symbol")
    present = [v for v in (tick.bid, tick.ask, tick.last, tick.open,
                           tick.high, tick.low, tick.close)
               if v is not None]
    if not present:
        return ValidationResult(
            sym, False, REASON_NAN,
            f"{sym}: frame row has no price fields at all "
            f"(bid/ask/last/OHLC all missing)")
    for value in present + ([tick.spread_points]
                            if tick.spread_points is not None else []):
        if not math.isfinite(value):
            return ValidationResult(
                sym, False, REASON_NAN,
                f"{sym}: price/spread is NaN or infinite — the "
                f"feed sent a non-number, not a quote")
    if any(v <= 0 for v in present):
        return ValidationResult(
            sym, False, REASON_NONPOSITIVE,
            f"{sym}: price is zero or negative "
            f"({min(present):g}) — no real quote behind it")
    if tick.bid is not None and tick.ask is not None \
            and tick.ask < tick.bid:
        return ValidationResult(
            sym, False, REASON_INVERTED,
            f"{sym}: bid {tick.bid:g} is above ask {tick.ask:g} "
            f"(inverted bid/ask — columns swapped or feed broken)",
            mid=tick.mid)
    if tick.high is not None and tick.low is not None \
            and tick.high < tick.low:
        return ValidationResult(
            sym, False, REASON_INVERTED,
            f"{sym}: candle high {tick.high:g} is below low "
            f"{tick.low:g} (inverted candle — dataframe misaligned)",
            mid=tick.mid)

    mid = tick.mid
    spread_bps: float | None = None
    spread_price: float | None = None
    if tick.bid is not None and tick.ask is not None:
        spread_price = tick.ask - tick.bid
    elif tick.spread_points is not None:
        point = policy.point_size(sym)
        if point:
            spread_price = tick.spread_points * point
        elif policy.max_spread_points_unknown > 0 and \
                tick.spread_points > policy.max_spread_points_unknown:
            return ValidationResult(
                sym, False, REASON_ABSURD_SPREAD,
                f"{sym}: dataframe spread is "
                f"{tick.spread_points:g} points with no known "
                f"point size — absurd on its face; set the symbol "
                f"point-size override if this broker differs",
                mid=mid)
    if spread_price is not None and mid:
        spread_bps = spread_price / mid * 10_000.0
        cap = policy.max_spread_bps
        if recovery and cap > 0:
            cap = cap * max(0.0, min(1.0,
                                     policy.recovery_spread_factor))
        if cap > 0 and spread_bps > cap:
            return ValidationResult(
                sym, False, REASON_ABSURD_SPREAD,
                f"{sym}: spread is absurd — {spread_price:g} "
                f"({spread_bps:.1f} bps of mid {mid:g}, cap "
                f"{cap:g} bps); the worker dataframe/feed for "
                f"this symbol cannot be trusted right now",
                spread_bps=spread_bps, mid=mid)

    age_s: float | None = None
    if tick.timestamp is not None:
        age_s = now - tick.timestamp
        if policy.max_age_s > 0 and age_s > policy.max_age_s:
            return ValidationResult(
                sym, False, REASON_STALE,
                f"{sym}: tick is stale — {age_s:.0f}s old "
                f"(cap {policy.max_age_s:g}s); market closed or "
                f"feed stopped advancing",
                spread_bps=spread_bps, mid=mid, age_s=age_s)
        if policy.max_future_s > 0 and age_s < -policy.max_future_s:
            return ValidationResult(
                sym, False, REASON_FUTURE,
                f"{sym}: tick timestamp is {-age_s:.0f}s in the "
                f"future — clock/timezone skew in the feed worker",
                spread_bps=spread_bps, mid=mid, age_s=age_s)

    if reference_mid and mid and policy.max_jump_bps > 0:
        ref_age_ok = (
            policy.jump_reference_max_age_s <= 0
            or reference_at is None
            or now - reference_at <= policy.jump_reference_max_age_s)
        if ref_age_ok:
            jump_bps = abs(mid - reference_mid) / reference_mid * 10_000
            if jump_bps > policy.max_jump_bps:
                return ValidationResult(
                    sym, False, REASON_JUMP,
                    f"{sym}: price jumped absurdly — mid {mid:g} "
                    f"vs last sane {reference_mid:g} "
                    f"({jump_bps:.0f} bps, cap "
                    f"{policy.max_jump_bps:g} bps)",
                    spread_bps=spread_bps, mid=mid, age_s=age_s)
    return ValidationResult(sym, True, spread_bps=spread_bps,
                            mid=mid, age_s=age_s)


def validate_frame(symbol: str, frame: Any, policy: FeedPolicy, *,
                   now: float | None = None,
                   reference_mid: float | None = None,
                   reference_at: float | None = None,
                   recovery: bool = False) -> ValidationResult:
    """Judge a whole frame by its latest row (+ row sanity census).

    Historical bad rows inside a candle frame do not quarantine a
    symbol whose latest row is sane — they are counted honestly in
    ``bad_rows``.  The latest row is what signals would trade on.
    """
    sym = (symbol or "").strip().upper() or "?"
    ticks = normalize_frame(sym, frame)
    if not ticks:
        empty = frame is None or (isinstance(frame, (list, tuple, dict))
                                  and len(frame) == 0)
        reason = REASON_EMPTY if empty else REASON_GARBLED
        plain = (f"{sym}: worker dataframe is empty — no rows to "
                 f"validate or signal on" if empty else
                 f"{sym}: worker dataframe shape not recognisable "
                 f"as ticks/candles")
        return ValidationResult(sym, False, reason, plain, rows=0)
    pol = policy.for_symbol(sym)
    latest = ticks[-1]
    result = validate_tick(latest, pol, now=now,
                           reference_mid=reference_mid,
                           reference_at=reference_at,
                           recovery=recovery)
    result.rows = len(ticks)
    if len(ticks) > 1:
        # Census of older rows without stale/jump judgement (they
        # are history); structural garbage still counts.
        bad = 0
        for tick in ticks[:-1]:
            probe = validate_tick(
                tick, FeedPolicy(max_spread_bps=pol.max_spread_bps,
                                 max_age_s=0, max_future_s=0,
                                 max_jump_bps=0,
                                 point_sizes=pol.point_sizes,
                                 symbol_overrides=pol.symbol_overrides),
                now=now)
            if not probe.ok:
                bad += 1
        result.bad_rows = bad
    return result


def normalize_mt5_quote(symbol: str, frame: Any,
                        policy: FeedPolicy | None = None, *,
                        spec: Mapping[str, Any] | None = None,
                        now: float | None = None) -> dict[str, Any]:
    """Worker dataframe -> correct-units quote for the trading path.

    THE unit fix on the nomorals side: MT5 ``copy_rates`` candle
    ``spread`` is in POINTS.  XAUUSD point = 0.01, so spread=30 is
    a 0.30 price spread (~1.1 bps at 2650), NOT 30.00 (~113 bps,
    "absurd").  Point size precedence: explicit terminal symbol
    ``spec`` (``point`` / ``digits`` / ``tick_size``) > per-symbol
    owner override > built-in defaults.  Returns bid/ask/mid/
    spread_price/spread_bps the execution friction gate can use
    directly, plus the validation verdict under correct units.
    """
    pol = policy or FeedPolicy.from_env()
    sym = (symbol or "").strip().upper() or "?"
    spec = dict(spec or {})
    point = _num(spec.get("point")) or _num(spec.get("tick_size"))
    if not point and spec.get("digits") is not None:
        try:
            point = 10.0 ** -int(spec["digits"])
        except (TypeError, ValueError):
            point = None
    if point:
        pol = FeedPolicy(**{**asdict(pol),
                            "point_sizes": {**pol.point_sizes,
                                            sym: float(point)}})
    ticks = normalize_frame(sym, frame)
    result = validate_frame(sym, frame, pol, now=now)
    quote: dict[str, Any] = {
        "symbol": sym, "ok": result.ok, "reason": result.reason,
        "plain": result.plain, "point_size": pol.point_size(sym),
        "spread_bps": result.spread_bps, "price": result.mid,
        "mid": result.mid, "bid": None, "ask": None,
        "spread_price": None, "spread_points": None,
        "units": "mt5 spread column is points; converted with "
                 "symbol point size",
    }
    if ticks:
        latest = ticks[-1]
        quote["spread_points"] = latest.spread_points
        if latest.bid is not None and latest.ask is not None:
            quote["bid"], quote["ask"] = latest.bid, latest.ask
            quote["spread_price"] = latest.ask - latest.bid
        elif latest.spread_points is not None and result.mid \
                and pol.point_size(sym):
            spread_price = latest.spread_points * pol.point_size(sym)
            quote["spread_price"] = spread_price
            quote["bid"] = result.mid - spread_price / 2.0
            quote["ask"] = result.mid + spread_price / 2.0
    return quote


@dataclass
class SymbolState:
    symbol: str
    status: str = "active"  # active | quarantined | force_included
    reason: str = ""
    plain: str = ""
    since: float | None = None
    sane_streak: int = 0
    required_streak: int = 1
    flaps: int = 0
    last_recovered_at: float | None = None
    quarantines: int = 0
    recoveries: int = 0
    retries: int = 0
    next_retry_at: float | None = None
    last_sane_mid: float | None = None
    last_sane_at: float | None = None
    candidate_mid: float | None = None  # stable new level tracking
    candidate_streak: int = 0
    last_result: dict[str, Any] = field(default_factory=dict)
    override: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


#: Most feed workers ``SignalFeedEngine.start`` runs in parallel.
#: Registered cap; 0 = one worker per wanted symbol (unbounded).
#: Unbounded is safe here, not just allowed: the symbol list is
#: owner-controlled (a handful in practice), each fetch is IO-bound
#: against its own provider, and workers share nothing but the
#: per-symbol outcomes dict — a slow symbol can never queue the
#: others, and there is no shared buffer to exhaust.
FEED_START_MAX_WORKERS = register_cap(
    "NM_FINANCE_FEED_MAX_WORKERS",
    32,
    area="finance",
    what="most feed workers started in parallel by the signal-feed "
         "engine (0 = one worker per symbol)",
    protective=True,
)


class SignalFeedEngine:
    """Signal engine feed gate: starts degraded, heals per symbol.

    Thread-safe; per-symbol state under one lock (validation itself
    is pure and runs outside it).  ``start`` fetches frames in
    parallel — one slow/broken symbol never queues the others.
    """

    def __init__(self, policy: FeedPolicy | None = None, *,
                 state_path: str | Path | None = None,
                 recorder: Callable[..., Any] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.policy = policy or FeedPolicy.from_env()
        self.state_path = Path(state_path) if state_path else None
        self._recorder = recorder
        self._clock = clock
        self._lock = threading.Lock()
        self._symbols: dict[str, SymbolState] = {}
        self.started = False
        self.started_at: float | None = None
        self.load_note = ""
        if self.state_path:
            self._load()

    # -- learning (true labels, fail-open) -------------------------
    def _learn(self, action: str, success: bool, *, detail: str = "",
               status: str | None = None) -> None:
        try:
            if self._recorder is not None:
                self._recorder(action, success, detail=detail,
                               status=status)
                return
            # Core contract directly (L1): importing the L5
            # department corporation from this L4 standalone
            # organ was an upward import (wave-14M layering fix).
            from ..core.department_learning import record_outcome

            record_outcome("finance", action, success,
                           detail=detail, status=status)
        except Exception:
            pass  # learning never breaks the feed

    # -- persistence (override/quarantine survive restart) ---------
    def _load(self) -> None:
        try:
            raw = json.loads(self.state_path.read_text(  # type: ignore[union-attr]
                encoding="utf-8"))
            for sym, row in (raw.get("symbols") or {}).items():
                known = {k: v for k, v in row.items()
                         if k in SymbolState.__dataclass_fields__}
                self._symbols[sym.upper()] = SymbolState(**known)
        except FileNotFoundError:
            pass
        except Exception as exc:  # corrupt state named, not hidden
            self.load_note = (f"feed state unreadable "
                              f"({type(exc).__name__}); starting "
                              f"fresh, nothing quarantined by it")

    def _save(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                {"schema": "nomorals.finance.feed_validation/v1",
                 "symbols": {s: st.to_dict()
                             for s, st in self._symbols.items()}},
                indent=1), encoding="utf-8")
            tmp.replace(self.state_path)
        except Exception:
            pass  # persistence failure never kills the engine

    def _state(self, symbol: str) -> SymbolState:
        sym = symbol.strip().upper()
        st = self._symbols.get(sym)
        if st is None:
            st = SymbolState(symbol=sym)
            self._symbols[sym] = st
        return st

    def _history(self, st: SymbolState, event: str, detail: str,
                 now: float) -> None:
        st.history.append({"at": now, "event": event,
                           "detail": detail[:300]})
        cap = self.policy.history_max
        if cap > 0 and len(st.history) > cap:
            del st.history[:len(st.history) - cap]

    def _backoff(self, st: SymbolState, now: float) -> None:
        base = max(0.0, self.policy.retry_base_s)
        delay = min(self.policy.retry_max_s or base,
                    base * (2 ** min(st.retries, 10))) if base else 0
        st.next_retry_at = now + delay

    # -- core ingest ------------------------------------------------
    def ingest(self, symbol: str, frame: Any, *,
               now: float | None = None) -> dict[str, Any]:
        """Validate one frame; quarantine/recover that symbol only."""
        now = self._clock() if now is None else now
        sym = (symbol or "").strip().upper() or "?"
        with self._lock:
            st = self._state(sym)
            ref_mid, ref_at = st.last_sane_mid, st.last_sane_at
            was = st.status
        result = validate_frame(
            sym, frame, self.policy, now=now,
            reference_mid=ref_mid, reference_at=ref_at,
            recovery=(was == "quarantined"))
        transition = ""
        with self._lock:
            st = self._state(sym)
            st.last_result = result.to_dict()
            if st.status == "force_included":
                # Owner override stands; validation keeps reporting.
                if result.ok:
                    st.last_sane_mid, st.last_sane_at = result.mid, now
                transition = "override_holds"
            elif result.ok:
                st.sane_streak += 1
                st.candidate_mid, st.candidate_streak = None, 0
                if st.status == "quarantined":
                    if st.sane_streak >= st.required_streak:
                        st.status = "active"
                        st.reason = st.plain = ""
                        st.since = None
                        st.next_retry_at = None
                        st.recoveries += 1
                        st.last_recovered_at = now
                        st.last_sane_mid, st.last_sane_at = \
                            result.mid, now
                        transition = "recovered"
                        self._history(
                            st, "recovered",
                            f"sane streak {st.sane_streak}/"
                            f"{st.required_streak} inside hysteresis "
                            f"band; auto-recovered", now)
                    else:
                        transition = "recovering"
                        self._backoff(st, now)
                else:
                    st.last_sane_mid, st.last_sane_at = result.mid, now
                    transition = "sane"
            elif result.reason == REASON_JUMP and \
                    st.status == "quarantined" and result.mid:
                # Genuine level shift?  A stable new level earns
                # recovery instead of eternal quarantine vs a dead
                # reference.  Stability = consecutive mids within
                # the jump cap of each other.
                if st.candidate_mid and abs(
                        result.mid - st.candidate_mid) \
                        / st.candidate_mid * 10_000 \
                        <= max(self.policy.max_jump_bps, 1.0):
                    st.candidate_streak += 1
                else:
                    st.candidate_mid = result.mid
                    st.candidate_streak = 1
                st.sane_streak = 0
                if st.candidate_streak >= st.required_streak:
                    st.status = "active"
                    st.reason = st.plain = ""
                    st.since = None
                    st.next_retry_at = None
                    st.recoveries += 1
                    st.last_recovered_at = now
                    st.last_sane_mid, st.last_sane_at = result.mid, now
                    st.candidate_mid, st.candidate_streak = None, 0
                    transition = "recovered_level_shift"
                    self._history(
                        st, "recovered",
                        "stable new price level accepted after "
                        "jump quarantine (genuine gap, not garbage)",
                        now)
                else:
                    transition = "level_shift_candidate"
                    self._backoff(st, now)
            else:
                st.sane_streak = 0
                if result.reason == REASON_JUMP and result.mid:
                    # First sighting of a possible new level.
                    st.candidate_mid, st.candidate_streak = \
                        result.mid, 1
                else:
                    st.candidate_mid, st.candidate_streak = None, 0
                if st.status != "quarantined":
                    st.status = "quarantined"
                    st.since = now
                    st.quarantines += 1
                    if st.last_recovered_at is not None and \
                            now - st.last_recovered_at \
                            <= self.policy.flap_window_s:
                        st.flaps += 1
                    base = self.policy.for_symbol(sym).recover_streak
                    st.required_streak = base * (
                        2 ** min(st.flaps, 3))
                    transition = "quarantined"
                    self._history(st, "quarantined", result.plain, now)
                else:
                    transition = "still_quarantined"
                st.reason, st.plain = result.reason, result.plain
                self._backoff(st, now)
            snapshot = st.to_dict()
            self._save()
        # Learning outside the lock, transitions only (no tick spam).
        if transition == "quarantined":
            self._learn(
                "feed_quarantine", False,
                detail=f"{sym} {result.reason}",
                status="stale" if result.reason == REASON_STALE
                else None)
        elif transition in ("recovered", "recovered_level_shift"):
            self._learn("feed_recovery", True,
                        detail=f"{sym} {transition}")
        return {"symbol": sym, "ok": result.ok,
                "included": snapshot["status"] != "quarantined",
                "status": snapshot["status"],
                "transition": transition,
                "result": result.to_dict(),
                "plain": result.plain or f"{sym}: feed sane",
                "hints": PROVISION_HINTS.get(result.reason, [])
                if not result.ok else [],
                "next_retry_at": snapshot["next_retry_at"]}

    # -- engine start: degraded-honest, never all-or-nothing -------
    def start(self, symbols: Sequence[str], *,
              frames: Mapping[str, Any] | None = None,
              provider: Callable[[str], Any] | None = None,
              now: float | None = None) -> dict[str, Any]:
        """Start over ``symbols``; bad symbols quarantine, rest run.

        Frames come from ``frames`` mapping or ``provider(symbol)``
        (fetched in parallel; a provider exception quarantines only
        its symbol).  This method does not raise for data/provider
        problems — the screenshot banner becomes a degraded start.
        """
        now = self._clock() if now is None else now
        wanted = [s.strip().upper() for s in symbols if s and s.strip()]

        def fetch(sym: str) -> tuple[str, Any, str]:
            if frames is not None and sym in frames:
                return sym, frames[sym], ""
            if provider is None:
                return sym, (frames or {}).get(sym), ""
            try:
                return sym, provider(sym), ""
            except Exception as exc:  # isolated to this symbol
                return sym, None, f"{type(exc).__name__}: {exc}"

        fetched: dict[str, tuple[Any, str]] = {}
        if wanted:
            workers = (len(wanted) if is_unlimited(FEED_START_MAX_WORKERS)
                       else min(len(wanted), FEED_START_MAX_WORKERS))
            with ThreadPoolExecutor(
                    max_workers=workers, work_kind="io") as pool:
                for sym, frame, error in pool.map(fetch, wanted):
                    fetched[sym] = (frame, error)
        outcomes = []
        for sym in wanted:
            frame, error = fetched[sym]
            if error:
                outcomes.append(self._quarantine_feed_error(
                    sym, error, now))
            else:
                outcomes.append(self.ingest(sym, frame, now=now))
        with self._lock:
            self.started = True
            self.started_at = now
            self._save()
        status = self.status(now=now)
        degraded = bool(status["quarantined"])
        self._learn(
            "feed_engine_start", not degraded,
            detail=(f"degraded: {len(status['active'])} active, "
                    f"quarantined {status['quarantined']}"
                    if degraded else
                    f"all {len(status['active'])} symbols sane"))
        return {"started": True, "degraded": degraded,
                "started_at": now, "outcomes": outcomes, **status,
                "rendered": self.render_status(now=now)}

    def _quarantine_feed_error(self, sym: str, error: str,
                               now: float) -> dict[str, Any]:
        with self._lock:
            st = self._state(sym)
            if st.status != "force_included":
                if st.status != "quarantined":
                    st.quarantines += 1
                    st.since = now
                st.status = "quarantined"
                st.reason = REASON_FEED_ERROR
                st.plain = (f"{sym}: feed provider failed "
                            f"({error}) — this symbol only")
                st.sane_streak = 0
                self._backoff(st, now)
                self._history(st, "quarantined", st.plain, now)
            snapshot = st.to_dict()
            self._save()
        self._learn("feed_quarantine", False,
                    detail=f"{sym} {REASON_FEED_ERROR}")
        return {"symbol": sym, "ok": False,
                "included": snapshot["status"] != "quarantined",
                "status": snapshot["status"],
                "transition": "quarantined",
                "result": {"symbol": sym, "ok": False,
                           "reason": REASON_FEED_ERROR,
                           "plain": snapshot["plain"]},
                "plain": snapshot["plain"],
                "hints": PROVISION_HINTS[REASON_FEED_ERROR],
                "next_retry_at": snapshot["next_retry_at"]}

    # -- owner override / retry / status ----------------------------
    def force_include(self, symbol: str, *, by: str = "owner",
                      reason: str = "", ttl_s: float | None = None,
                      now: float | None = None) -> dict[str, Any]:
        """Owner overrules quarantine.  Recorded, never silent."""
        now = self._clock() if now is None else now
        sym = symbol.strip().upper()
        with self._lock:
            st = self._state(sym)
            st.override = {
                "by": by, "at": now, "reason": reason,
                "expires_at": (now + ttl_s) if ttl_s else None,
                "was_status": st.status, "was_reason": st.reason}
            st.status = "force_included"
            st.next_retry_at = None
            self._history(
                st, "owner_override",
                f"force-included by {by}"
                + (f": {reason}" if reason else "")
                + (f" (was {st.override['was_status']}"
                   f"/{st.override['was_reason'] or 'sane'})"), now)
            snapshot = st.to_dict()
            self._save()
        # True label: a permission grant, not a data success.
        self._learn("feed_owner_override", False, status="permission",
                    detail=f"{sym} force-included by {by}")
        return {"symbol": sym, "status": "force_included",
                "override": snapshot["override"],
                "plain": f"{sym}: force-included by {by} "
                         f"(owner override recorded); validation "
                         f"keeps reporting on this symbol"}

    def release_override(self, symbol: str, *, by: str = "owner",
                         now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        sym = symbol.strip().upper()
        with self._lock:
            st = self._state(sym)
            st.override = {}
            last = st.last_result or {}
            st.status = "active" if last.get("ok", True) \
                else "quarantined"
            if st.status == "quarantined":
                st.since = st.since or now
                self._backoff(st, now)
            self._history(st, "override_released",
                          f"released by {by}; back to {st.status}",
                          now)
            snapshot = st.to_dict()
            self._save()
        self._learn("feed_owner_override", False, status="permission",
                    detail=f"{sym} override released by {by}")
        return {"symbol": sym, "status": snapshot["status"]}

    def _expire_overrides(self, now: float) -> None:
        for st in self._symbols.values():
            expires = (st.override or {}).get("expires_at")
            if st.status == "force_included" and expires \
                    and now >= expires:
                st.override = {}
                last = st.last_result or {}
                st.status = "active" if last.get("ok", True) \
                    else "quarantined"
                self._history(st, "override_expired",
                              f"ttl elapsed; back to {st.status}", now)

    def retry_due(self, *, now: float | None = None) -> list[str]:
        now = self._clock() if now is None else now
        with self._lock:
            self._expire_overrides(now)
            return sorted(
                s for s, st in self._symbols.items()
                if st.status == "quarantined"
                and st.next_retry_at is not None
                and now >= st.next_retry_at)

    def retry(self, symbol: str, *,
              frame: Any = None,
              provider: Callable[[str], Any] | None = None,
              now: float | None = None) -> dict[str, Any]:
        """Self-provisioning retry for one quarantined symbol.

        With no frame and no provider there is nothing fresh to
        validate: report ``awaiting_frame`` with the retry schedule
        instead of ingesting emptiness — an empty ingest would
        re-quarantine/count against the symbol for the caller's
        lack of data, which is labelling, not a fix (wave-14M).
        """
        now = self._clock() if now is None else now
        sym = symbol.strip().upper()
        if frame is None and provider is None:
            with self._lock:
                self._expire_overrides(now)
                st = self._symbols.get(sym)
                snapshot = st.to_dict() if st is not None else None
            if snapshot is None:
                return {"symbol": sym, "ok": False,
                        "status": "unknown",
                        "transition": "awaiting_frame",
                        "plain": f"{sym}: no feed state yet — a "
                                 f"fresh frame/provider starts it; "
                                 f"nothing was quarantined",
                        "next_retry_at": None,
                        "retry_due": []}
            return {"symbol": sym,
                    "ok": snapshot["status"] != "quarantined",
                    "status": snapshot["status"],
                    "transition": "awaiting_frame",
                    "plain": f"{sym}: {snapshot['status']} — retry "
                             f"needs a fresh frame/provider; state "
                             f"left exactly as it was",
                    "next_retry_at": snapshot["next_retry_at"],
                    "retry_due": self.retry_due(now=now)}
        with self._lock:
            st = self._state(sym)
            st.retries += 1
            self._save()
        if provider is not None:
            try:
                frame = provider(sym)
            except Exception as exc:
                return self._quarantine_feed_error(
                    sym, f"{type(exc).__name__}: {exc}", now)
        return self.ingest(sym, frame, now=now)

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        with self._lock:
            self._expire_overrides(now)
            symbols = {s: st.to_dict()
                       for s, st in sorted(self._symbols.items())}
        active = [s for s, st in symbols.items()
                  if st["status"] == "active"]
        forced = [s for s, st in symbols.items()
                  if st["status"] == "force_included"]
        quarantined = [s for s, st in symbols.items()
                       if st["status"] == "quarantined"]
        return {
            "schema": "nomorals.finance.feed_validation/v1",
            "started": self.started, "started_at": self.started_at,
            "degraded": bool(quarantined),
            "active": active, "force_included": forced,
            "quarantined": quarantined,
            "included": sorted(active + forced),
            "symbols": symbols,
            "load_note": self.load_note,
            "retry_due": self.retry_due(now=now),
        }

    def render_status(self, *, now: float | None = None) -> str:
        """Owner-visible banner replacing 'engine FAILED to start'."""
        st = self.status(now=now)
        head = ("MT5 signal engine started"
                + (" DEGRADED" if st["degraded"] else ""))
        lines = [f"{head}: {len(st['included'])} symbol(s) live"
                 + (f" ({', '.join(st['included'])})"
                    if st["included"] else "")]
        for sym in st["quarantined"]:
            row = st["symbols"][sym]
            lines.append(f"  quarantined {sym}: {row['plain']}")
            if row["next_retry_at"]:
                lines.append(
                    f"    auto-retry at "
                    f"{datetime.fromtimestamp(row['next_retry_at'], timezone.utc).isoformat()}"
                    f"; owner can force-include {sym} (override "
                    f"recorded)")
            for hint in PROVISION_HINTS.get(row["reason"], [])[:2]:
                lines.append(f"    self-provision: {hint}")
        for sym in st["force_included"]:
            over = st["symbols"][sym]["override"]
            lines.append(
                f"  force-included {sym} by {over.get('by')}"
                + (f" ({over['reason']})" if over.get("reason")
                   else ""))
        if st["load_note"]:
            lines.append(f"  note: {st['load_note']}")
        return "\n".join(lines)


#: Tool-surface verbs over the feed engine (wave-14M): both trading
#: tools (``finance_trade`` and ``trading``) dispatch these through
#: :func:`feed_tool_action` so the surfaces can never drift.
FEED_TOOL_ACTIONS = frozenset({
    "feed_status", "force_include", "feed_force_include",
    "retry", "feed_retry", "release_override",
    "feed_release_override",
})


def feed_tool_action(action: str, symbol: str = "", *,
                     reason: str = "", ttl_s: float = 0.0,
                     engine: SignalFeedEngine | None = None,
                     ) -> dict[str, Any]:
    """One feed verb for a tool surface; no connector, no frame
    fabrication. ``force_include`` is the recorded owner override;
    ``retry`` with no fresh frame reports the schedule and leaves
    state untouched (see :meth:`SignalFeedEngine.retry`)."""
    eng = engine or default_engine()
    verb = (action or "").strip().lower()
    if verb == "feed_status":
        return {"ok": True, "action": "feed_status",
                **eng.status(), "text": eng.render_status()}
    sym = (symbol or "").strip().upper()
    if verb not in FEED_TOOL_ACTIONS:
        return {"ok": False, "action": verb,
                "error": f"unknown feed action {action!r} — "
                         f"feed_status|force_include|retry|"
                         f"release_override"}
    if not sym:
        return {"ok": False, "action": verb,
                "error": f"{verb} needs a symbol (e.g. XAUUSD)"}
    if verb in ("force_include", "feed_force_include"):
        return {"ok": True, "action": "force_include",
                **eng.force_include(sym, by="owner", reason=reason,
                                    ttl_s=float(ttl_s) or None)}
    if verb in ("release_override", "feed_release_override"):
        return {"ok": True, "action": "release_override",
                **eng.release_override(sym, by="owner")}
    return {"action": "retry", **eng.retry(sym)}


_default_engine: SignalFeedEngine | None = None
_default_lock = threading.Lock()


def default_engine() -> SignalFeedEngine:
    """Process-wide engine (department health / MT5 bridge share it)."""
    global _default_engine
    with _default_lock:
        if _default_engine is None:
            _default_engine = SignalFeedEngine()
        return _default_engine


def qa_self_check() -> dict[str, Any]:
    """Standalone proof with fake frames; no network/credentials."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    now = 1_800_000_000.0
    learned: list[tuple] = []
    engine = SignalFeedEngine(
        FeedPolicy(recover_streak=2),
        recorder=lambda a, s, **kw: learned.append((a, s, kw)),
        clock=lambda: now)
    absurd = [{"time": now, "open": 2650, "high": 2651, "low": 2649,
               "close": 2650, "spread": 9_000_000}]  # points!
    sane_eur = [{"time": now, "bid": 1.0850, "ask": 1.0851}]
    report = engine.start(["XAUUSD", "EURUSD"],
                          frames={"XAUUSD": absurd,
                                  "EURUSD": sane_eur}, now=now)
    check("degraded_start_not_failure",
          report["started"] and report["degraded"]
          and report["quarantined"] == ["XAUUSD"]
          and report["active"] == ["EURUSD"],
          report["rendered"].splitlines()[0])
    check("plain_reason_and_hints",
          "spread is absurd" in report["symbols"]["XAUUSD"]["plain"]
          and "FAILED" not in report["rendered"])
    sane_gold = [{"time": now, "bid": 2650.0, "ask": 2650.3}]
    engine.ingest("XAUUSD", sane_gold, now=now + 5)
    mid = engine.status(now=now + 5)
    check("hysteresis_no_instant_recovery",
          mid["quarantined"] == ["XAUUSD"],
          "one sane frame inside streak=2 stays quarantined")
    out = engine.ingest("XAUUSD", sane_gold, now=now + 10)
    check("auto_recovery", out["transition"] == "recovered"
          and engine.status(now=now + 10)["active"]
          == ["EURUSD", "XAUUSD"])
    engine.ingest("XAUUSD", absurd, now=now + 20)
    over = engine.force_include("XAUUSD", by="owner",
                                reason="news spread, trade anyway",
                                now=now + 21)
    check("owner_override_recorded",
          over["status"] == "force_included"
          and engine.status(now=now + 21)["included"]
          == ["EURUSD", "XAUUSD"]
          and any(a == "feed_owner_override"
                  and kw.get("status") == "permission"
                  for a, _s, kw in learned))
    check("learning_true_labels",
          any(a == "feed_quarantine" and not s
              for a, s, _kw in learned)
          and any(a == "feed_engine_start" and not s
                  for a, s, _kw in learned)
          and any(a == "feed_recovery" and s
                  for a, s, _kw in learned),
          str([(a, s) for a, s, _ in learned]))
    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "department": "finance",
            "organ": "feed_validation"}


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.finance.feed_validation",
        description="MT5/signal feed validation + quarantine proof")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=["demo", "doctor", "json"])
    args = parser.parse_args(argv)
    proof = qa_self_check()
    if args.command == "json":
        print(json.dumps(proof, indent=1))
    else:
        for row in proof["checks"]:
            print(f"{'ok ' if row['ok'] else 'FAIL'} {row['name']}"
                  + (f" — {row['detail']}" if row["detail"] else ""))
        print("feed_validation standalone:",
              "ok" if proof["ok"] else "FAILED")
    return 0 if proof["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
