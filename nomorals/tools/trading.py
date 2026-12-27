"""Trading tool: the `trading` action surface over the FinancialExpert.

Actions: analyze | backtest | signal | compare | strategies | paper_start |
paper_status | paper_stop | doctor | live_unlock | live_order | kill |
read | scan | setups | forecast | judge | judgments (the trading
system's shadow passes) | audit (Pass 5: self-audit + validation —
journaled claims graded against outcomes, locked holdout) |
execute | positions | manage (Pass 4:
demo execution + management) | exness_* (the desk, manual surfaces)

Paper trading here is simulated (Sentinel's PaperBroker) and always
available. CONSOLIDATION (trading system Pass 4): the Sentinel paper
sessions below are a MANUAL research sandbox — strategy-driven
sessions over CCXT data, with their own DB journal. They are not,
and never feed, the trading system's execution: the system executes
only through the TradingDesk (agents/execution.py), whose paper
mode is the simulator rung and whose live mode is the Exness demo
rung. Three paper paths existed; the desk is the system's engine
and the sessions are a surface, not a path.
Live trading is INERT unless every gate passes:

1. ``settings.trading.live_enabled`` is true, AND
2. a live unlock grant exists in the ONE unified live state
   (``finance.live_unlock.LiveUnlockStore`` — one phrase,
   ``"I understand the risks"``, one TTL, one status verb; the old
   CCXT phrase ``"I understand"`` is still accepted during the
   transition and recorded as deprecated; a grant made through the
   Exness desk authorises this path and vice versa), AND
3. today's live loss is under ``settings.trading.max_daily_loss_pct``, AND
4. fewer than 3 consecutive engine errors, AND
5. for ``live_order``: the desk's risk policy (``TradingDesk._check_risk``
   — HALT kill-switch, loss streak, instrument, side, stop-loss
   required + geometry, min reward:risk, position count, daily/weekly
   loss kills), evaluated through a CCXT→desk adapter. A stop-loss
   is required; doctrine sizing applies when ``risk_pct`` is given.

Exchange API keys come ONLY from the credential vault
(any owner credential — seal, power key, or ``NM_VAULT_PASSPHRASE`` —
unlocks it via the one open path) — never from CLI args, env values, or
configs. Live actions are journaled to the SHARED desk journal
(``trading_journal.jsonl`` in the finance home, same record family
as the Exness desk — see ``finance.live_unlock.fold_live_orders``).
The DB ``trade_journal`` table is legacy for live rows: old rows are
still read (daily-loss baseline, audit fold) and kill rows are still
written there (pinned by the storage conformance suite), but no new
live order/fill is written to it; paper sessions keep their own rows.
"""

from __future__ import annotations

import json
import time
from typing import Any

import nomorals.integrations.sentinel_bridge as bridge

from ..agents.financial_expert import FinancialExpert
from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..storage.kv import KVStore

__all__ = ["register", "LiveTradingDisabled",
           "set_exchange_client_factory", "trading"]

_log = get_logger(__name__)

LiveTradingDisabled = bridge.LiveTradingDisabled

# Paper P&L is marked in the quote currency of the symbol; fees in bps.
_PAPER_FEE_BPS = 5.0
#: Consecutive live-engine errors before the auto-kill trips.
#: Registered cap; 0 = never auto-kill on errors (the kill
#: switch stays available by hand via ``nm trade kill``).
_ERROR_BUDGET = register_cap(
    "NM_TOOLS_TRADING_ERROR_BUDGET",
    3,
    area="tools",
    what="most consecutive live-engine errors before the auto-kill "
         "trips (0 = never auto-kill on errors)",
    protective=True,
)


class _DeskRefusal(Exception):
    """A desk-risk-policy refusal of a live order.

    Distinct from engine/exchange failures: a refusal is a gate
    doing its job, so it must NOT bump the consecutive-error budget
    or trip the auto-kill — it is journaled with its reason instead.
    """


# ── exchange client (injectable for tests) ──────────────────────────────
def _default_exchange_client(symbol: str, exchange: str, api_key: str,
                             secret: str) -> Any:
    bridge._ensure_path()
    try:
        from sentinel.live.trader import CCXTBroker
    except ImportError as exc:
        raise bridge.SentinelError(
            f"live broker unavailable ({exc})") from exc
    return CCXTBroker(symbol=symbol, exchange=exchange,
                      api_key=api_key, secret=secret)


_EXCHANGE_CLIENT_FACTORY = _default_exchange_client


def set_exchange_client_factory(fn: Any) -> None:
    """Tests: inject a fake exchange client. Pass None to restore default."""
    global _EXCHANGE_CLIENT_FACTORY
    _EXCHANGE_CLIENT_FACTORY = fn or _default_exchange_client


# ── small helpers ───────────────────────────────────────────────────────
def _ts() -> float:
    return time.time()


def _trading_settings(context: Any) -> Any:
    return getattr(getattr(context, "settings", None), "trading", None)


def _vault(context: Any) -> Any:
    from ..accounts.vault import VaultLockedError, open_vault
    try:
        return open_vault(getattr(context, "db", None), context=context,
                          actor="trading")
    except VaultLockedError as exc:
        raise bridge.SentinelError(str(exc)) from exc


def _exchange_keys(context: Any, exchange: str) -> tuple[str, str]:
    """API key + secret from the vault ONLY. Never from args/env/config."""
    vault = _vault(context)
    service = f"exchange:{exchange.lower()}"
    try:
        cred = vault.get(service, "api")
    except Exception as exc:  # noqa: BLE001
        raise bridge.SentinelError(
            f"no API credentials in the vault for {exchange!r} "
            f"(expected service={service!r}, username='api'): {exc}") from exc
    api_key = getattr(cred, "password", "") or ""
    secret = (getattr(cred, "metadata", {}) or {}).get("secret", "")
    if not api_key or not secret:
        raise bridge.SentinelError(
            f"vault credential {service!r} is missing the key or secret")
    return api_key, secret


def _rows(db: Any, table: str):
    """The seam-backed table for ``table`` (Mongo P3), or None on the
    SQLite default, where the native statements run unchanged."""
    from ..storage.rowstore import attached_rows
    return attached_rows(db, table)


def _journal(db: Any, kind: str, symbol: str, side: str, size: float,
             price: float, order_id: str, reason: str,
             meta: dict[str, Any] | None = None) -> str:
    jid = new_id("tj")
    journal = _rows(db, "trade_journal")
    if journal is not None:
        journal.put({
            "id": jid, "ts": _ts(), "kind": kind, "symbol": symbol,
            "side": side, "size": float(size), "price": float(price),
            "order_id": order_id, "reason": reason,
            "meta_json": json.dumps(meta or {}),
        })
        return jid
    db.execute(
        "INSERT INTO trade_journal "
        "(id, ts, kind, symbol, side, size, price, order_id, reason, meta_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (jid, _ts(), kind, symbol, side, float(size), float(price),
         order_id, reason, json.dumps(meta or {})),
    )
    return jid


def _kv_get(db: Any, key: str, default: str = "") -> str:
    return KVStore(db).get_str(key, default=default)


def _kv_set(db: Any, key: str, value: str) -> None:
    KVStore(db).set_raw(key, value, "str")


def _error_count(db: Any) -> int:
    try:
        return int(_kv_get(db, "trading.live_errors", "0"))
    except ValueError:
        return 0


def _reset_errors(db: Any) -> None:
    _kv_set(db, "trading.live_errors", "0")


def _bump_errors(db: Any) -> int:
    n = _error_count(db) + 1
    _kv_set(db, "trading.live_errors", str(n))
    return n


def _shared_journal(settings: Any, event: str, **fields: Any) -> dict[str, Any] | None:
    """Append one record to the SHARED desk journal (Focus 2).

    The same JSONL journal the Exness desk writes
    (``trading_journal.jsonl`` in the finance home), same record
    family — so one audit fold reads both brokers' live orders.
    Returns the record as written, or None when no finance home is
    resolvable (test stubs with no ``home_path``): the caller must
    never silently write live records into the default home.
    """
    if settings is None or getattr(settings, "home_path", None) is None:
        return None
    from ..finance.live_unlock import desk_journal_path
    from ..finance.trading_journal import _append_record
    rec = {"ts": _ts(), "event": event, **fields}
    return _append_record(desk_journal_path(settings), rec)


def _daily_live_loss_pct(db: Any, settings: Any = None) -> float:
    """Today's live P&L as a fraction of today's starting equity.

    Equity is tracked per journal fill via meta.equity_after (legacy
    ``trade_journal`` rows) or ``equity_after`` on the shared-journal
    fill record (new CCXT fills). Both sources feed the same
    baseline: the LAST fill before today (or the first fill today).
    """
    day_start = _ts() - (_ts() % 86400)
    journal = _rows(db, "trade_journal")
    if journal is not None:
        rows = journal.find({"kind": "live",
                             "ts": {"$gte": day_start - 86400 * 2}})
        rows.sort(key=lambda r: r.get("ts") or 0)
    else:
        rows = db.query(
            "SELECT ts, meta_json FROM trade_journal WHERE kind='live' "
            "AND ts >= ? ORDER BY ts", (day_start - 86400 * 2,))
    equities: list[tuple[float, float]] = []
    for r in rows:
        try:
            eq = float((json.loads(r["meta_json"] or "{}"))
                       .get("equity_after", 0) or 0)
        except (ValueError, TypeError):
            eq = 0.0
        if eq > 0:
            equities.append((float(r["ts"]), eq))
    if settings is not None and getattr(settings, "home_path", None) is not None:
        # New fills live in the shared journal (Focus 2) — fold them
        # in beside the legacy rows; the same baseline rule applies.
        # No home_path means no finance home to read (never the
        # default home — test stubs stay hermetic).
        try:
            from ..finance.live_unlock import fold_live_orders
            for rec in fold_live_orders(settings):
                eq = rec.get("equity_after")
                try:
                    eq = float(eq or 0)
                except (TypeError, ValueError):
                    continue
                if eq > 0 and rec.get("event") in ("live_order", "live_open"):
                    equities.append((float(rec.get("ts") or 0), eq))
        except Exception:  # noqa: BLE001 - shared-journal read is additive
            pass
    equities.sort(key=lambda pair: pair[0])
    if len(equities) < 1:
        return 0.0
    # The day's baseline is the LAST fill before today (the docstring's
    # contract) — not the first one in the lookback window: taking the
    # earliest equity made a losing day read as a gain whenever an older,
    # smaller equity was on record.
    start_eq = equities[0][1]
    for ts, eq in equities:
        if ts < day_start:
            start_eq = eq
        else:
            break
    current_eq = equities[-1][1]
    if start_eq <= 0:
        return 0.0
    return (start_eq - current_eq) / start_eq


def _equity_after_fill(client: Any, fill: Any, symbol: str) -> float:
    """Best-effort post-fill account equity for the journal.

    ``_daily_live_loss_pct`` reads ``meta.equity_after`` — without a
    writer the daily-loss kill switch had no data and could never trip.
    Sources, in order: an equity/balance field on the fill itself, then
    a ccxt-style ``fetch_balance()`` total in the symbol's quote
    currency (the same ``client._ex`` handle the price mark uses).
    Returns 0.0 when nothing trustworthy is available — the journal
    then simply carries no equity, exactly as before.
    """
    if isinstance(fill, dict):
        for key in ("equity_after", "equity", "balance_after", "balance"):
            try:
                val = float(fill.get(key) or 0)
            except (TypeError, ValueError):
                continue
            if val > 0:
                return val
    ex = getattr(client, "_ex", None)
    if ex is not None:
        try:
            balance = ex.fetch_balance() or {}
        except Exception:  # noqa: BLE001 - best effort only
            return 0.0
        total = balance.get("total") or {}
        quote = (symbol.rsplit("/", 1)[-1] if "/" in symbol
                 else "").strip().upper()
        for ccy in (quote, "USDT", "USD"):
            try:
                val = float(total.get(ccy) or 0)
            except (TypeError, ValueError):
                continue
            if val > 0:
                return val
        positives = []
        for val in total.values():
            try:
                val = float(val)
            except (TypeError, ValueError):
                continue
            if val > 0:
                positives.append(val)
        if len(positives) == 1:
            return positives[0]
    return 0.0


def _valid_unlock(db: Any) -> dict[str, Any] | None:
    unlocks = _rows(db, "live_unlocks")
    if unlocks is not None:
        now = _ts()
        live = [r for r in unlocks.all()
                if (r.get("expires_at") or 0) > now]
        if not live:
            return None
        live.sort(key=lambda r: r.get("expires_at") or 0, reverse=True)
        return live[0]
    row = db.query_one(
        "SELECT * FROM live_unlocks WHERE expires_at > ? "
        "ORDER BY expires_at DESC LIMIT 1", (_ts(),))
    return row


def _auto_kill(context: Any, reason: str) -> dict[str, Any]:
    """Revoke all unlocks and journal the kill. Live goes inert."""
    db = context.db
    # Revoke the ONE unified live state (both backends) first, so a
    # kill through either path locks the other too.
    try:
        from ..finance.live_unlock import LiveUnlockStore
        LiveUnlockStore(getattr(context, "settings", None),
                        db).revoke(reason)
    except Exception:  # noqa: BLE001 - legacy rows below still clear
        pass
    unlocks = _rows(db, "live_unlocks")
    if unlocks is not None:
        unlocks.delete_where()
    else:
        db.execute("DELETE FROM live_unlocks")
    _kv_set(db, "trading.last_kill", json.dumps(
        {"ts": _ts(), "reason": reason}))
    # The kill row stays in the legacy trade_journal table: the
    # storage conformance suite pins journal_id to that row. It is
    # ALSO journaled to the shared journal so the audit fold sees it.
    jid = _journal(db, "live", "", "kill", 0, 0, "",
                   f"kill switch: {reason}")
    _shared_journal(getattr(context, "settings", None), "kill",
                    id=new_id("tj"), mode="live", broker="unified",
                    reason=f"kill switch: {reason}")
    _log.warning("trading kill switch: %s", reason)
    return {"ok": True, "reason": reason, "journal_id": jid}


def _check_live_gates(context: Any) -> None:
    """Raise LiveTradingDisabled unless every live gate passes.

    The unlock gate consults the ONE unified live state (Focus 2):
    a grant made through the Exness desk authorises this path and
    vice versa. The other gates are unchanged.
    """
    settings = _trading_settings(context)
    if not getattr(settings, "live_enabled", False):
        raise LiveTradingDisabled(
            "live trading is disabled (settings.trading.live_enabled=false). "
            "Paper trading is always available.")
    from ..finance.live_unlock import LIVE_PHRASE, LiveUnlockStore
    store = LiveUnlockStore(getattr(context, "settings", None), context.db)
    if not store.is_live():
        raise LiveTradingDisabled(
            "no valid live unlock — run "
            f"`nm trade live unlock --confirm \"{LIVE_PHRASE}\"` first "
            "(or unlock from the Exness desk — one state, either path)")
    max_loss = float(getattr(settings, "max_daily_loss_pct", 3.0)) / 100.0
    loss = _daily_live_loss_pct(context.db, getattr(context, "settings", None))
    if loss >= max_loss:
        _auto_kill(context,
                   f"daily loss {loss:.2%} >= limit {max_loss:.2%}")
        raise LiveTradingDisabled(
            f"daily loss limit hit ({loss:.2%}); kill switch engaged")
    if _ERROR_BUDGET and _error_count(context.db) >= _ERROR_BUDGET:
        _auto_kill(context, f"{_ERROR_BUDGET} consecutive engine errors")
        raise LiveTradingDisabled(
            f"{_ERROR_BUDGET} consecutive engine errors; kill switch "
            "engaged")


# ── paper sessions ──────────────────────────────────────────────────────
def _paper_session(db: Any, session_id: str) -> dict[str, Any] | None:
    sessions = _rows(db, "paper_sessions")
    if sessions is not None:
        return sessions.get(session_id)
    return db.query_one("SELECT * FROM paper_sessions WHERE id=?",
                        (session_id,))


def _open_paper_session(db: Any, filt: dict[str, Any], native_sql: str,
                        native_params: tuple) -> dict[str, Any] | None:
    """The newest open paper session matching ``filt`` — each call site
    passes its historical native statement verbatim for the SQL rung and
    the equivalent row filter for the seam."""
    sessions = _rows(db, "paper_sessions")
    if sessions is not None:
        rows = sessions.find(filt)
        if not rows:
            return None
        rows.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
        return rows[0]
    return db.query_one(native_sql, native_params)


def _paper_broker_state(db: Any, session_id: str) -> dict[str, Any]:
    row = _paper_session(db, session_id)
    if not row:
        raise bridge.SentinelError(f"no paper session {session_id}")
    try:
        return json.loads(row["state_json"] or "{}")
    except ValueError:
        return {}


def _paper_save(db: Any, session_id: str, state: dict[str, Any]) -> None:
    sessions = _rows(db, "paper_sessions")
    if sessions is not None:
        sessions.update(session_id, {"state_json": json.dumps(state),
                                     "updated_at": _ts()})
        return
    db.execute("UPDATE paper_sessions SET state_json=?, updated_at=? "
               "WHERE id=?", (json.dumps(state), _ts(), session_id))


def paper_start(context: Any, symbol: str, market: str = "crypto",
                capital: float = 10000.0) -> dict[str, Any]:
    db = context.db
    existing = _open_paper_session(
        db, {"symbol": symbol, "market": market, "status": "open"},
        "SELECT * FROM paper_sessions WHERE symbol=? AND market=? "
        "AND status='open' ORDER BY created_at DESC LIMIT 1",
        (symbol, market))
    if existing:
        return {"ok": True, "session_id": existing["id"],
                "resumed": True, "symbol": symbol, "market": market}
    sid = new_id("paper")
    state = {"cash": float(capital), "units": 0.0, "orders": [],
             "fee_bps": _PAPER_FEE_BPS, "capital": float(capital)}
    sessions = _rows(db, "paper_sessions")
    if sessions is not None:
        sessions.put({
            "id": sid, "symbol": symbol, "market": market,
            "capital": float(capital), "status": "open",
            "state_json": json.dumps(state), "created_at": _ts(),
            "updated_at": _ts(),
        })
    else:
        db.execute(
            "INSERT INTO paper_sessions (id, symbol, market, capital, status,"
            " state_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (sid, symbol, market, float(capital), "open",
             json.dumps(state), _ts(), _ts()),
        )
    _journal(db, "paper", symbol, "start", 0, 0, sid,
             f"paper session opened with {capital:,.2f}")
    _log.info("paper session %s opened for %s", sid, symbol)
    return {"ok": True, "session_id": sid, "resumed": False,
            "symbol": symbol, "market": market, "capital": float(capital)}


def _restore_broker(state: dict[str, Any]) -> Any:
    bridge._ensure_path()
    from sentinel.live.trader import PaperBroker
    broker = PaperBroker(cash=float(state.get("cash", 0.0)),
                         fee_bps=float(state.get("fee_bps", _PAPER_FEE_BPS)))
    broker.units = float(state.get("units", 0.0))
    broker.orders = list(state.get("orders", []))
    return broker


def _snapshot_broker(broker: Any, capital: float) -> dict[str, Any]:
    return {"cash": float(broker.cash), "units": float(broker.units),
            "orders": list(getattr(broker, "orders", [])),
            "fee_bps": float(getattr(broker, "fee", 0.0)) * 1e4,
            "capital": float(capital)}


def paper_status(context: Any, session_id: str = "",
                 symbol: str = "") -> dict[str, Any]:
    """Mark one paper session to market through one live-loop step
    (Sentinel LiveTrader + PaperBroker = simulated fills, never real)."""
    db = context.db
    if session_id:
        row = _paper_session(db, session_id)
    else:
        row = _open_paper_session(
            db, {"symbol": symbol, "status": "open"},
            "SELECT * FROM paper_sessions WHERE symbol=? AND status='open'"
            " ORDER BY created_at DESC LIMIT 1", (symbol,))
    if not row:
        raise bridge.SentinelError("no open paper session found")
    state = _paper_broker_state(db, row["id"])
    broker = _restore_broker(state)
    bridge._ensure_path()
    from sentinel.live.trader import LiveTrader
    engine = bridge.get_engine(row["market"])
    df = bridge.load_data(row["symbol"], row["market"], "1h", 600)
    trader = LiveTrader(engine, broker=broker, dry_run=False)
    action = trader.step(df, symbol=row["symbol"])
    _paper_save(db, row["id"],
                _snapshot_broker(broker, float(row["capital"])))
    equity = float(broker.equity(float(df["close"].iloc[-1])))
    pnl = equity - float(row["capital"])
    return {
        "ok": True, "session_id": row["id"], "symbol": row["symbol"],
        "market": row["market"], "status": row["status"],
        "cash": round(broker.cash, 2), "units": round(broker.units, 6),
        "equity": round(equity, 2),
        "pnl": round(pnl, 2), "pnl_pct": round(pnl / row["capital"], 4),
        "orders": len(broker.orders),
        "last_action": {k: action.get(k) for k in (
            "regime", "bias", "position", "approved", "target_frac")},
    }


def paper_stop(context: Any, session_id: str = "") -> dict[str, Any]:
    db = context.db
    row = None
    if session_id:
        candidate = _paper_session(db, session_id)
        if candidate is not None and candidate.get("status") == "open":
            row = candidate
    if row is None:
        row = _open_paper_session(
            db, {"status": "open"},
            "SELECT * FROM paper_sessions WHERE status='open'"
            " ORDER BY created_at DESC LIMIT 1", ())
    if not row:
        raise bridge.SentinelError("no open paper session to stop")
    sessions = _rows(db, "paper_sessions")
    if sessions is not None:
        sessions.update(row["id"], {"status": "closed",
                                    "updated_at": _ts()})
    else:
        db.execute("UPDATE paper_sessions SET status='closed', updated_at=? "
                   "WHERE id=?", (_ts(), row["id"]))
    _journal(db, "paper", row["symbol"], "stop", 0, 0, row["id"],
             "paper session closed")
    return {"ok": True, "session_id": row["id"], "symbol": row["symbol"]}


# ── live ────────────────────────────────────────────────────────────────
def live_unlock(context: Any, confirm: str = "") -> dict[str, Any]:
    """Unlock live trading in the ONE unified live state (Focus 2).

    The grant lands in the shared store, so this unlock authorises
    the Exness desk too — unlocking one path unlocks the other. The
    canonical phrase is ``"I understand the risks"``; the old CCXT
    phrase ``"I understand"`` is still accepted during the transition
    and recorded as deprecated. The unlock is journaled to the shared
    journal (no new row in the legacy ``trade_journal`` table).
    """
    from ..finance.live_unlock import LiveUnlockStore
    settings = _trading_settings(context)
    if not getattr(settings, "live_enabled", False):
        raise LiveTradingDisabled(
            "settings.trading.live_enabled=false — enable it in config "
            "first, then unlock")
    store = LiveUnlockStore(getattr(context, "settings", None), context.db)
    try:
        out = store.grant(confirm, by="ccxt")
    except ValueError as exc:
        raise bridge.SentinelError(str(exc)) from exc
    _shared_journal(getattr(context, "settings", None), "live_unlocked",
                    id=out["unlock_id"], mode="live", broker="ccxt",
                    note="live trading unlocked",
                    store=out["store"], phrase=out["phrase"],
                    deprecated_phrase=out["deprecated_phrase"])
    return out


def live_status(context: Any) -> dict[str, Any]:
    """The one live-state status verb: unlock, mode, gates, errors."""
    from ..finance.live_unlock import LiveUnlockStore
    out = LiveUnlockStore(getattr(context, "settings", None),
                          context.db).status()
    out["ok"] = True
    out["daily_loss_pct"] = round(
        _daily_live_loss_pct(context.db, getattr(context, "settings", None)), 4)
    out["consecutive_errors"] = _error_count(context.db)
    out["error_budget"] = _ERROR_BUDGET
    return out


class CCXTDeskConnector:
    """A CCXT exchange client dressed as a desk connector (Focus 2).

    The desk's risk policy speaks the Exness connector protocol
    (``get_snapshot`` / ``get_account_details`` / ``get_candles`` /
    ``get_instrument_condition``). This adapter answers that protocol
    from a CCXT client handle so ``live_order`` is evaluated by the
    SAME ``TradingDesk._check_risk`` the Exness desk uses — HALT,
    loss streak, instrument, side, SL required + geometry, min RR,
    position count, daily/weekly loss kills — instead of bypassing it.

    It is a risk gate, never an execution rung: ``open_position`` /
    ``close_position`` refuse outright; orders go through the CCXT
    client itself, after the gate passes. Any account fact the
    exchange does not expose (equity, open positions, contract
    specs for doctrine sizing) is a loud refusal, never a silent
    skip: a snapshot that cannot be verified is not a free pass.
    """

    def __init__(self, client: Any, exchange: str, symbol: str) -> None:
        self.client = client
        self.exchange = (exchange or "").strip().lower()
        self.symbol = symbol
        self._ex = getattr(client, "_ex", None)

    def account_id(self) -> str:
        return f"ccxt:{self.exchange}"

    def _quote(self) -> str:
        return ((self.symbol or "").rsplit("/", 1)[-1]
                if "/" in (self.symbol or "") else "").strip().upper()

    def _balance_total(self) -> dict[str, float]:
        from ..finance.trading_desk import DeskError
        if self._ex is None:
            raise DeskError(
                "cannot verify account state for the risk policy: "
                "the exchange client exposes no balance handle — "
                "refusing the live order")
        try:
            balance = self._ex.fetch_balance() or {}
        except Exception as exc:  # noqa: BLE001
            raise DeskError(
                "cannot verify account state for the risk policy: "
                f"fetch_balance failed ({exc}) — refusing") from exc
        total = balance.get("total") or {}
        out: dict[str, float] = {}
        for key, val in total.items():
            try:
                out[str(key).upper()] = float(val)
            except (TypeError, ValueError):
                continue
        return out

    def _equity(self) -> float:
        from ..finance.trading_desk import DeskError
        total = self._balance_total()
        quote = self._quote()
        for ccy in (quote, "USDT", "USD"):
            val = total.get(ccy, 0.0)
            if val > 0:
                return val
        positives = [v for v in total.values() if v > 0]
        if len(positives) == 1:
            return positives[0]
        raise DeskError(
            "cannot read equity for the risk policy: the exchange "
            "balance carries no usable quote-currency total — refusing")

    def get_snapshot(self) -> dict[str, Any]:
        """Account state + open positions, or a loud refusal."""
        from ..finance.trading_desk import DeskError
        equity = self._equity()
        positions: list[dict[str, Any]] = []
        if self._ex is None:
            raise DeskError(
                "cannot verify open positions for the risk policy — "
                "refusing the live order")
        fetched = False
        if hasattr(self._ex, "fetch_positions"):
            try:
                raw = self._ex.fetch_positions([self.symbol]) or []
                fetched = True
            except Exception:  # noqa: BLE001 - fall through to orders
                raw = []
            for pos in raw:
                if not isinstance(pos, dict):
                    continue
                try:
                    profit = float(pos.get("unrealizedPnl")
                                   or pos.get("unrealizedPNL") or 0)
                except (TypeError, ValueError):
                    profit = 0.0
                positions.append({"id": str(pos.get("id") or pos.get("symbol")
                                            or self.symbol),
                                  "symbol": str(pos.get("symbol") or self.symbol),
                                  "profit": profit})
        if not fetched and hasattr(self._ex, "fetch_open_orders"):
            try:
                raw = self._ex.fetch_open_orders(self.symbol) or []
                fetched = True
            except Exception as exc:  # noqa: BLE001
                raise DeskError(
                    "cannot verify open positions for the risk policy: "
                    f"fetch_open_orders failed ({exc}) — refusing") from exc
            for order in raw:
                if not isinstance(order, dict):
                    continue
                positions.append({"id": str(order.get("id") or ""),
                                  "symbol": str(order.get("symbol")
                                                or self.symbol),
                                  "profit": 0.0})
        if not fetched:
            raise DeskError(
                "cannot verify open positions for the risk policy: "
                "the exchange exposes neither fetch_positions nor "
                "fetch_open_orders — refusing the live order")
        return {"account_state": {"balance": equity, "equity": equity,
                                  "currency": self._quote() or "USD"},
                "positions": positions, "orders": []}

    def get_account_details(self) -> dict[str, Any]:
        """CCXT is never the demo rung (demo is the Exness desk)."""
        return {"settings": {"trade_mode": "real"}}

    def get_candles(self, instrument: str, timeframe: str = "H1",
                    count: int = 200) -> list[dict[str, Any]]:
        from ..finance.trading_desk import DeskError
        if self._ex is None or not hasattr(self._ex, "fetch_ohlcv"):
            raise DeskError(
                f"no candles for {instrument} — the exchange client "
                "exposes no OHLCV; pass entry= explicitly")
        tf = {"H1": "1h", "H4": "4h", "D1": "1d", "M15": "15m",
              "M30": "30m", "M5": "5m"}.get(timeframe, timeframe)
        try:
            rows = self._ex.fetch_ohlcv(instrument, tf, limit=count) or []
        except Exception as exc:  # noqa: BLE001
            raise DeskError(f"no candles for {instrument} ({exc})") from exc
        return [{"close": float(r[4])} for r in rows
                if isinstance(r, (list, tuple)) and len(r) > 4]

    def get_instrument_condition(self, instrument: str) -> dict[str, Any]:
        """Contract terms from the exchange's market info.

        Spot markets are definitional: 1 unit of base, priced in the
        quote currency, so the contract size is 1.0. Anything else
        without a ``contractSize`` is a loud refusal — doctrine sizing
        never invents a contract value.
        """
        from ..finance.trading_desk import DeskError
        if self._ex is None:
            raise DeskError(
                f"no contract conditions for {instrument} — the exchange "
                "client exposes no market info")
        markets = None
        if hasattr(self._ex, "fetch_markets"):
            try:
                markets = self._ex.fetch_markets() or []
            except Exception as exc:  # noqa: BLE001
                raise DeskError(
                    "no contract conditions for "
                    f"{instrument} ({exc})") from exc
        elif isinstance(getattr(self._ex, "markets", None), dict):
            markets = [{"symbol": k, **(v or {})}
                       for k, v in self._ex.markets.items()]
        market = None
        for m in markets or []:
            if isinstance(m, dict) and str(m.get("symbol") or "") == instrument:
                market = m
                break
        if market is None:
            raise DeskError(
                f"no contract conditions for {instrument} — the exchange "
                "lists no market for it")
        quote = str(market.get("quote") or self._quote() or "").upper()
        contract_size = market.get("contractSize")
        try:
            size = float(contract_size) if contract_size else 0
        except (TypeError, ValueError):
            size = 0
        if size <= 0 and market.get("spot"):
            size = 1.0
        if size <= 0:
            raise DeskError(
                f"cannot derive contract value for {instrument} "
                "(no contractSize and not a spot market) — pass an "
                "explicit size instead of risk_pct sizing")
        limits = market.get("limits") or {}
        amount = limits.get("amount") or {}
        precision = market.get("precision") or {}
        step = 0.01
        try:
            amt_prec = precision.get("amount")
            if amt_prec is not None:
                step = 10.0 ** (-int(amt_prec))
        except (TypeError, ValueError):
            pass
        return {"contract_size": size, "quote_currency": quote,
                "volume_min": float(amount.get("min") or 0.01),
                "volume_max": float(amount.get("max") or 100.0),
                "volume_step": step}

    def open_position(self, *args: Any, **kwargs: Any) -> Any:
        from ..finance.trading_desk import DeskError
        raise DeskError(
            "CCXT adapter is a risk gate, not an execution rung — "
            "orders go through the CCXT client after the gate passes")

    def close_position(self, *args: Any, **kwargs: Any) -> Any:
        from ..finance.trading_desk import DeskError
        raise DeskError(
            "CCXT adapter is a risk gate, not an execution rung — "
            "closes go through the CCXT client")


def _ccxt_desk(context: Any, client: Any, exchange: str,
               symbol: str) -> Any:
    """The desk that evaluates a CCXT live order (Focus 2).

    Same policy, same state file, same journal as the Exness desk —
    only the connector is the CCXT adapter. Requires an explicit
    finance home on settings: without one there is no desk journal,
    state or HALT file to consult, and the order is refused loudly
    rather than evaluated against a default home.
    """
    from ..finance.trading_desk import TradingDesk
    settings = getattr(context, "settings", None)
    if settings is None or getattr(settings, "home_path", None) is None:
        raise bridge.SentinelError(
            "live_order needs settings.home_path: the desk risk policy "
            "reads its journal, state and HALT file from the finance "
            "home, and no home is configured on this context")
    adapter = CCXTDeskConnector(client, exchange, symbol)
    return TradingDesk(adapter, mode="live", settings=settings,
                       db=getattr(context, "db", None))


def live_order(context: Any, symbol: str, side: str, size: float,
               exchange: str = "binance", *,
               stop_loss: float | None = None,
               take_profit: float | None = None,
               entry: float | None = None,
               risk_pct: float | None = None) -> dict[str, Any]:
    """Place ONE live market order. Every gate must pass first.

    Gates, in order: the CCXT live gates (``_check_live_gates`` —
    live_enabled, unified unlock, daily loss, error budget), then
    the desk's risk policy (``TradingDesk._check_risk`` via the CCXT
    adapter — HALT, loss streak, instrument, side, stop-loss
    required + geometry, min reward:risk, position count, daily and
    weekly loss kills). A desk refusal is journaled with its reason
    and raised; it is a gate doing its job, not an engine error, so
    it does not bump the error budget.

    Sizing, two designs (exactly one per order): explicit ``size``
    in base units (as before), or ``risk_pct`` for doctrine sizing
    (``size_position`` from the exchange's real contract specs +
    equity + entry/SL). A stop-loss is required either way — the
    policy refuses naked market orders, loudly.
    """
    from ..finance.trading_desk import DeskError, size_position
    _check_live_gates(context)
    side = (side or "").strip().lower()
    if side not in ("buy", "sell"):
        raise bridge.SentinelError("side must be 'buy' or 'sell'")
    if risk_pct is not None and size:
        raise bridge.SentinelError(
            "pass exactly one of size= (explicit units) or risk_pct= "
            "(doctrine sizing), not both")
    if risk_pct is not None:
        try:
            risk_pct = float(risk_pct)
        except (TypeError, ValueError):
            raise bridge.SentinelError("risk_pct must be a number") from None
        if not 0 < risk_pct <= 100:
            raise bridge.SentinelError(
                f"risk_pct must be in (0, 100], got {risk_pct}")
        if stop_loss is None:
            raise bridge.SentinelError(
                "risk_pct sizing needs stop_loss= — the policy "
                "refuses naked market orders")
        size = 0.0
    else:
        size = float(size)
        if size <= 0:
            raise bridge.SentinelError("size must be positive")
    settings = getattr(context, "settings", None)
    account_id = f"ccxt:{(exchange or '').strip().lower()}"
    api_key, secret = _exchange_keys(context, exchange)
    try:
        client = _EXCHANGE_CLIENT_FACTORY(symbol, exchange, api_key, secret)
        price = 0.0
        if entry is not None:
            price = float(entry)
        else:
            try:  # mark price for the journal; best effort
                ticker = client._ex.fetch_ticker(symbol) \
                    if getattr(client, "_ex", None) else None
                price = float((ticker or {}).get("last", 0) or 0)
            except Exception:  # noqa: BLE001
                pass
        if not price or price <= 0:
            raise bridge.SentinelError(
                "no usable entry price for the risk policy — pass "
                "entry= explicitly")
        entry = price
        desk = _ccxt_desk(context, client, exchange, symbol)
        # Doctrine sizing (risk_pct design): volume from the real
        # contract specs + equity + entry/SL. A contract value the
        # exchange does not expose refuses loudly — sizing never
        # invents one.
        risk_sized: dict[str, Any] | None = None
        if risk_pct is not None:
            cond = desk.contract_specs(symbol)
            contract_value = desk._contract_value(symbol)
            equity = desk.equity()
            risk_sized = size_position(
                equity=equity, entry=entry, stop_loss=float(stop_loss),
                risk_pct=float(risk_pct), contract_value=contract_value,
                volume_min=float(cond.get("volume_min") or 0.01),
                volume_max=float(cond.get("volume_max") or 100.0),
                volume_step=float(cond.get("volume_step") or 0.01))
            size = float(risk_sized["volume"])
        # The desk's risk policy — the same evaluation the Exness
        # desk runs. HALT, streak, instrument, side, SL + geometry,
        # min RR, position count, daily/weekly loss kills.
        try:
            desk._check_risk(symbol, side, float(size),
                             (float(stop_loss) if stop_loss is not None
                              else None),
                             (float(take_profit) if take_profit is not None
                              else None),
                             entry)
        except DeskError as exc:
            _shared_journal(settings, "live_order_refused",
                            id=new_id("tj"), mode="live", broker="ccxt",
                            exchange=exchange, account_id=account_id,
                            instrument=symbol, side=side,
                            volume=float(size), entry=entry,
                            stop_loss=stop_loss, take_profit=take_profit,
                            reason=str(exc))
            raise _DeskRefusal(str(exc)) from exc
        units = size if side == "buy" else -size
        # Journal the submission BEFORE the exchange call (the desk's
        # live_open_attempt pattern): if market() raises after the
        # exchange accepted the order, the attempt row is the honest
        # record that money may have moved — previously a failed call
        # left no journal trace at all, and a retry could re-submit
        # with nothing to reconcile against. Now in the SHARED
        # journal, same family as the desk's attempt records.
        _shared_journal(settings, "live_order_attempt",
                        id=new_id("tj"), mode="live", broker="ccxt",
                        exchange=exchange, account_id=account_id,
                        instrument=symbol, side=side, volume=abs(units),
                        entry=price, stop_loss=stop_loss,
                        take_profit=take_profit,
                        reason="manual live order — submitted "
                               "(outcome pending)", attempt=True)
        fill = client.market(units, price, tag="devon:manual")
        order_id = str(fill.get("ccxt_id") or fill.get("order_id")
                       or new_id("ord"))
        _reset_errors(context.db)
        meta: dict[str, Any] = {"fill": str(fill)[:500]}
        equity_after = _equity_after_fill(client, fill, symbol)
        if equity_after > 0:
            meta["equity_after"] = equity_after
        rec = _shared_journal(settings, "live_order",
                              id=new_id("tj"), mode="live", broker="ccxt",
                              exchange=exchange, account_id=account_id,
                              instrument=symbol, side=side,
                              volume=abs(units), entry=price,
                              stop_loss=stop_loss, take_profit=take_profit,
                              order_id=order_id,
                              reason="manual live order", **meta)
        jid = (rec or {}).get("id", "") if rec else ""
        _log.warning("LIVE order placed: %s %s %s (%s)", side, units,
                     symbol, order_id)
        out: dict[str, Any] = {"ok": True, "order_id": order_id,
                               "journal_id": jid, "symbol": symbol,
                               "side": side, "size": abs(units),
                               "exchange": exchange,
                               "stop_loss": stop_loss,
                               "take_profit": take_profit,
                               "entry": entry,
                               "risk_sized": risk_sized}
        if equity_after > 0:
            out["equity_after"] = equity_after
        return out
    except _DeskRefusal as exc:
        raise bridge.SentinelError(
            f"desk risk policy refused the live order: {exc}") from exc
    except LiveTradingDisabled:
        raise
    except Exception as exc:  # noqa: BLE001 - engine/exchange failure
        n = _bump_errors(context.db)
        budget = str(_ERROR_BUDGET) if _ERROR_BUDGET else "unlimited"
        _log.error("live order failed (%d/%s): %s", n, budget, exc)
        if _ERROR_BUDGET and n >= _ERROR_BUDGET:
            _auto_kill(context, f"{n} consecutive engine errors")
        raise bridge.SentinelError(f"live order failed: {exc}") from exc


def kill_switch(context: Any, reason: str = "operator kill") -> dict[str, Any]:
    return _auto_kill(context, reason)


# ── Exness desk (Devon's own trading system) ──────────────────────────
def _desk_vault(context: Any) -> Any:
    from ..accounts.vault import VaultLockedError, open_vault
    try:
        return open_vault(getattr(context, "db", None), context=context,
                          actor="trading-desk")
    except VaultLockedError as exc:
        raise bridge.SentinelError(str(exc)) from exc


def _exness_desk(context: Any, mode: str = "paper") -> Any:
    from ..connectors.exness import ExnessConnector
    from ..finance.trading_desk import TradingDesk
    vault = _desk_vault(context)
    connector = ExnessConnector(vault=vault)
    # The desk consults the ONE unified live state (Focus 2): the db
    # lets it see grants made through the CCXT path and vice versa.
    return TradingDesk(connector, mode=mode,
                       settings=getattr(context, "settings", None),
                       db=getattr(context, "db", None))


def _fmt_desk_error(exc: Exception) -> dict[str, Any]:
    from ..connectors.base import ConnectorError
    from ..finance.trading_desk import DeskError
    msg = str(exc)
    needs_confirmation = isinstance(exc, (DeskError, ConnectorError)) and (
        "confirmation" in msg.lower() or "checkpoint" in msg.lower()
        or "refusing" in msg.lower())
    out: dict[str, Any] = {"ok": False, "error": msg}
    if needs_confirmation:
        out["needs"] = "confirmation"
    return out


def _desk_account(desk: Any) -> dict[str, Any]:
    """Mode + account identity for an exness desk result.

    Best-effort, never raises: desks without ``account_info`` (older
    test doubles) report the account as unknown rather than failing
    the action. ``account_kind`` is ``"demo"`` | ``"real"`` |
    ``"unknown"`` — never claimed without verification."""
    info = getattr(desk, "account_info", None)
    if not callable(info):
        return {"account_id": None, "account_kind": "unknown"}
    try:
        got = info() or {}
    except Exception:  # noqa: BLE001 - display-only, fail to unknown
        return {"account_id": None, "account_kind": "unknown"}
    return {"account_id": got.get("account_id"),
            "account_kind": got.get("kind") or "unknown"}


def exness_action(context: Any, action: str, **kw: Any) -> dict[str, Any]:
    """Exness desk actions. Paper-first; live is confirmation-gated."""
    from ..finance.trading_desk import DeskError, size_position
    if not getattr(_trading_settings(context), "enabled", True):
        return {"ok": False,
                "error": "trading is disabled (NM_TRADING_ENABLED=0 / settings.trading.enabled=false)"}
    mode = str(kw.get("mode")
               or getattr(_trading_settings(context), "mode", "")
               or "paper").lower()
    if mode not in ("paper", "live"):
        raise bridge.SentinelError("mode must be paper|live")
    try:
        desk = _exness_desk(context, mode=mode)
    except Exception as exc:
        return _fmt_desk_error(exc)
    # Account identity rides every result below, so a fill can never
    # be mistaken for another account's (or another mode's) — see
    # _render_exness in cmdline/commands/trade.py.
    acct = _desk_account(desk)
    # Gate 1 of this module's live contract applies to the desk too:
    # settings.trading.live_enabled must be true before real money can
    # move — the desk's own unlock does not override it (the CCXT
    # live_unlock in this same file refuses on exactly this). Demo
    # accounts keep the desk's documented exemption. Reads are not
    # gated: they move no money in either mode.
    if action == "exness_unlock" or (
            mode == "live" and action in ("exness_open", "exness_close")):
        if not getattr(_trading_settings(context), "live_enabled", False) \
                and not desk._is_demo_account():
            return {"ok": False,
                    "error": "live trading is disabled "
                             "(settings.trading.live_enabled=false) — "
                             "enable live in config first; the desk "
                             "unlock does not override it (demo accounts "
                             "are exempt)"}

    def _num(name: str) -> float | None:
        v = kw.get(name)
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            raise bridge.SentinelError(f"{name} must be a number")

    try:
        if action == "exness_snapshot":
            snap = desk.account()
            state = snap.get("account_state") or {}
            return {**acct, "ok": True, "mode": mode,
                    "balance": state.get("balance"),
                    "equity": state.get("equity"),
                    "currency": state.get("currency"),
                    "positions": snap.get("positions") or [],
                    "orders": snap.get("orders") or []}
        if action == "exness_positions":
            if mode == "paper":
                return {**acct, "ok": True, "mode": mode, "positions": [
                    {"id": p.id, "instrument": p.instrument, "side": p.side,
                     "volume": p.volume, "entry": p.entry,
                     "stop_loss": p.stop_loss, "take_profit": p.take_profit}
                    for p in desk.paper_positions()]}
            snap = desk.account()
            return {**acct, "ok": True, "mode": mode,
                    "positions": snap.get("positions") or []}
        if action == "exness_size":
            # Position sizing from real contract specs — never guessed.
            instrument = str(kw.get("symbol") or kw.get("instrument") or "")
            entry, sl = _num("entry"), _num("stop_loss")
            # Default only when absent: `or` also swallowed an explicit
            # risk_pct=0 and sized at 1% instead of refusing.
            risk_pct = _num("risk_pct")
            if risk_pct is None:
                risk_pct = 1.0
            if not instrument or entry is None or sl is None:
                raise bridge.SentinelError(
                    "exness_size needs instrument, entry, stop_loss")
            equity = desk.equity()
            cond = desk.contract_specs(instrument)
            try:
                contract_value = desk._contract_value(instrument)
            except DeskError as exc:
                return {"ok": False, "error": str(exc),
                        "equity": equity, "conditions": cond}
            out = size_position(
                equity=equity, entry=entry, stop_loss=sl,
                risk_pct=risk_pct, contract_value=contract_value,
                volume_min=float(cond.get("volume_min") or 0.01),
                volume_max=float(cond.get("volume_max") or 100.0),
                volume_step=float(cond.get("volume_step") or 0.01))
            return {**acct, "ok": True, "instrument": instrument.upper(),
                    "equity": equity, **out}
        if action == "exness_open":
            instrument = str(kw.get("symbol") or kw.get("instrument") or "")
            side = str(kw.get("side") or "").lower()
            volume = _num("volume")
            if not instrument or not side or not volume:
                raise bridge.SentinelError(
                    "exness_open needs instrument, side, volume")
            if mode == "paper":
                pos = desk.paper_open(
                    instrument, side, volume,
                    entry=_num("entry"),
                    stop_loss=_num("stop_loss"),
                    take_profit=_num("take_profit"))
                return {**acct, "ok": True, "mode": "paper",
                        "position_id": pos.id, "instrument": pos.instrument,
                        "side": pos.side, "volume": pos.volume,
                        "entry": pos.entry, "stop_loss": pos.stop_loss,
                        "take_profit": pos.take_profit}
            result = desk.live_open(
                instrument, side, volume,
                stop_loss=_num("stop_loss"),
                take_profit=_num("take_profit"),
                entry=_num("entry"),
                comment=str(kw.get("comment") or ""),
                confirmed=bool(kw.get("confirmed")),
                db=getattr(context, "db", None), context=context)
            return {**acct, "ok": True, "mode": "live", **result}
        if action == "exness_close":
            pid = str(kw.get("position_id") or "")
            if not pid:
                raise bridge.SentinelError("exness_close needs position_id")
            if mode == "paper":
                return {**acct, "ok": True, "mode": "paper",
                        **desk.paper_close(pid, exit_price=_num("exit_price"))}
            return {**acct, "ok": True, "mode": "live",
                    "position_id": pid,
                    **desk.live_close(
                        pid, confirmed=bool(kw.get("confirmed")),
                        db=getattr(context, "db", None), context=context)}
        if action == "exness_mark":
            # Mark paper positions to market; SL/TP auto-close.
            instrument = str(kw.get("symbol") or kw.get("instrument") or "")
            price = _num("price")
            if mode != "paper":
                raise bridge.SentinelError("exness_mark is paper-only")
            if not instrument or price is None:
                raise bridge.SentinelError(
                    "exness_mark needs instrument and price")
            closes = desk.paper_mark(instrument, price)
            return {**acct, "ok": True, "mode": "paper", "closes": closes,
                    "open": len(desk.paper_positions())}
        if action == "exness_stats":
            stats = desk.stats()
            stats["daily_pnl"] = desk.daily_pnl()
            return {**acct, "ok": True, **stats}
        if action == "exness_journal":
            return {**acct, "ok": True,
                    "entries": desk.journal(limit=int(kw.get("limit") or 20))}
        if action == "exness_unlock":
            return {**acct, "ok": True, **desk.unlock_live(
                str(kw.get("confirm") or ""))}
        if action == "exness_live_status":
            return {"ok": True, **desk.live_status()}
        if action == "exness_risk":
            return {**acct, "ok": True, "mode": mode,
                    "policy": desk.policy.to_dict(),
                    "daily_pnl": desk.daily_pnl()}
        if action == "exness_risk_set":
            # Owner-only by construction: the exness surface runs
            # as the owner (CLI / owner chat). The change is
            # persisted to the desk state file and journaled by
            # the desk itself; live_unlocked is refused there.
            field = str(kw.get("field") or "").strip()
            if not field or kw.get("value") is None:
                raise bridge.SentinelError(
                    "exness_risk_set needs field and value")
            return {"ok": True, "mode": mode,
                    **desk.set_policy_field(
                        field, kw.get("value"),
                        actor=str(kw.get("actor") or "cli"))}
    except Exception as exc:  # noqa: BLE001 - desk/connector errors are results
        return _fmt_desk_error(exc)
    raise bridge.SentinelError(f"unknown exness action {action!r}")


# ── the trading system: demo execution + management (Pass 4) ─────────
def _system_engine(context: Any, mode: str, *,
                   allow_live: bool = False) -> Any:
    """The execution engine over the system desk (see module docstring).

    mode: paper (simulator rung) | demo (Exness live-mode desk on a
    verified demo account) | live (Exness live-mode desk on the live
    account — real money, only with ``allow_live``) | mt5 (the bridge
    rung — reports unavailable where no terminal exists).

    ``allow_live`` arms the engine's real-money path (default off):
    set ONLY by the pipeline tick, and only when the owner has
    explicitly opted autonomous-live in. The manual ``execute``
    path never sets it — a non-demo account is refused there
    whatever the mode. Even armed, every live gate still applies
    per order (``live_enabled`` + ``live_unlocked`` in the engine,
    then the desk's own gates).
    """
    from ..agents.execution import ExecutionEngine, build_system_desk

    settings = getattr(context, "settings", None)
    if mode == "mt5":
        from ..connectors.mt5_bridge import MT5BridgeConnector
        return ExecutionEngine(None, settings=settings,
                               mt5_adapter=MT5BridgeConnector())
    from ..connectors.exness import ExnessConnector
    vault = _desk_vault(context)
    connector = ExnessConnector(vault=vault)
    desk = build_system_desk(connector, "live" if mode in ("demo", "live")
                             else "paper", settings=settings,
                             db=getattr(context, "db", None))
    return ExecutionEngine(desk, settings=settings,
                           allow_live=allow_live)


def system_action(context: Any, action: str, **kw: Any) -> dict[str, Any]:
    """execute | positions | manage — the Pass 4 system surfaces."""
    from ..agents.execution import render_execution_pass, render_manage_pass, render_positions

    if not getattr(_trading_settings(context), "enabled", True):
        return {"ok": False,
                "error": "trading is disabled (NM_TRADING_ENABLED=0 / settings.trading.enabled=false)"}
    mode = str(kw.get("mode") or "paper").lower()
    if mode not in ("paper", "demo", "mt5"):
        raise bridge.SentinelError("mode must be paper|demo|mt5")
    symbol = str(kw.get("symbol") or "")
    market = str(kw.get("market") or "crypto")
    try:
        engine = _system_engine(context, mode)
    except Exception as exc:
        return _fmt_desk_error(exc)
    if action == "execute":
        if not symbol:
            raise bridge.SentinelError("execute needs a symbol")
        rep = engine.execution_pass(symbol, market=market)
        return {"ok": True, "mode": mode, **rep,
                "rendered": render_execution_pass(rep)}
    if action == "positions":
        found = engine.load_positions()
        if symbol:
            found = [p for p in found
                     if p["symbol"] == symbol.strip().upper()]
        return {"ok": True, "mode": mode, "positions": found,
                "rendered": render_positions(found, symbol=symbol)}
    if action == "manage":
        rep = engine.manage_pass(symbol=symbol or None)
        return {"ok": True, "mode": mode, **rep,
                "rendered": render_manage_pass(rep)}
    raise bridge.SentinelError(f"unknown system action {action!r}")


# ── the trading pipeline: brain control + autonomy (Pass 6) ──────────
def pipeline_action(context: Any, action: str, **kw: Any) -> dict[str, Any]:
    """pipeline_status | pipeline_start | pipeline_stop |
    pipeline_autonomous_live | pipeline_tick | pipeline_audit — the
    Pass 6 control surface.

    The orchestration lives in agents/trade_pipeline (journal-folded
    control state, slot-idempotent ticks); this layer only builds
    the Pass 4 engine over the vault seam and hands it in. Engine
    construction failure (locked vault, bad mode) never fails the
    tick: the management stage reports rung-unavailable and the
    shadow chain still runs.
    """
    from ..agents import trade_pipeline as pipeline

    settings = getattr(context, "settings", None)
    cfg = pipeline.pipeline_config(settings)
    if action == "pipeline_status":
        extras = getattr(context, "extras", None)
        scheduler = extras.get("scheduler") if isinstance(
            extras, dict) else None
        status = pipeline.pipeline_status(
            settings=settings, scheduler=scheduler)
        return {"ok": True, **status,
                "rendered": pipeline.render_status(status)}
    if action in ("pipeline_start", "pipeline_stop"):
        out = pipeline.set_control(
            action.removeprefix("pipeline_"), actor="brain",
            reason=str(kw.get("reason") or ""), settings=settings)
        return out
    if action == "pipeline_autonomous_live":
        out = pipeline.set_autonomous_live(
            str(kw.get("state") or ""), phrase=str(kw.get("confirm") or ""),
            actor="brain", reason=str(kw.get("reason") or ""),
            settings=settings)
        return out
    if action == "pipeline_tick":
        engine = None
        build_error = ""
        # Live mode arms the engine's real-money path only with the
        # autonomous-live opt-in (a separate opt-in from the live
        # unlock); every other mode builds the engine demo-only.
        allow_live = cfg.mode == "live" and \
            pipeline.autonomous_live_enabled(settings=settings)
        try:
            engine = _system_engine(context, cfg.mode,
                                    allow_live=allow_live)
        except Exception as exc:  # noqa: BLE001 - stage reports it
            build_error = f"{type(exc).__name__}: {exc}"
        probe = None
        if engine is not None and cfg.mode == "demo" \
                and getattr(engine, "desk", None) is not None:
            def probe(engine: Any = engine) -> tuple[bool, str]:
                try:
                    engine.desk.connector.get_snapshot()
                except Exception as exc:  # noqa: BLE001 - the honest rung state
                    return False, (f"demo rung unavailable: "
                                   f"{type(exc).__name__}: {exc}")
                return True, ""
        result = pipeline.run_tick(
            settings=settings, engine=engine, rung_probe=probe,
            force=True, actor="brain")
        if engine is None and build_error:
            result = {**result, "engine_build_error": build_error}
        return {"ok": True, **result,
                "rendered": pipeline.render_tick(result)}
    if action == "pipeline_audit":
        result = pipeline.run_audit_cycle(settings=settings)
        return {"ok": True, **result,
                "rendered": pipeline.render_audit_cycle(result)}
    raise bridge.SentinelError(f"unknown pipeline action {action!r}")


# ── GoldenSwing supervision: bundle watch + status (Focus 4) ───────
def goldenswing_watch_action(context: Any) -> dict[str, Any]:
    """One bundle-watch scan (the ``goldenswing watch`` scheduler
    job's payload, and the brain's manual trigger).

    Resolves the watcher + supervisor from the runtime context
    (both are built at boot); when absent — a bare brain call
    without a runtime — a fresh watcher is built from env and kept
    in extras for the next run, and the scan still reports its
    findings read-only (no supervisor means banners are recorded
    as unreported, never invented).  Observation only: no process
    is spawned, restarted, or killed here."""
    from ..agents.goldenswing_watch import GoldenSwingBundleWatcher
    from ..connectors.mt5_bridge import GoldenSwingConfig

    extras = getattr(context, "extras", None)
    if not isinstance(extras, dict):
        extras = {}
    supervisor = extras.get("goldenswing_supervisor")
    watcher = extras.get("goldenswing_bundle_watcher")
    if watcher is None:
        cfg = GoldenSwingConfig.from_env()
        watcher = GoldenSwingBundleWatcher(
            supervisor,
            bad_lines_max=cfg.bundle_bad_lines_max,
            stale_after_s=cfg.bundle_stale_after_s)
        try:
            extras["goldenswing_bundle_watcher"] = watcher
        except Exception:  # noqa: BLE001 - extras may be read-only
            pass
    db = getattr(context, "db", None)
    result = watcher.check(db, supervisor=supervisor)
    findings = result.get("findings") or []
    if not result.get("found"):
        rendered = ("goldenswing watch: no state bundle in the "
                    "artifact store yet"
                    + (" — nothing to watch" if not result.get("stale")
                       else " — and the last bundle is stale"))
    elif result.get("new"):
        rendered = (f"goldenswing watch: new state bundle "
                    f"{(result.get('bundle') or {}).get('artifact_id')} — "
                    f"{len(findings)} finding(s)")
    else:
        rendered = ("goldenswing watch: newest bundle already seen — "
                    f"{len(findings)} finding(s)")
    if findings:
        rendered += "\n" + "\n".join(
            f"  • {f.get('kind')}: "
            f"{(f.get('banner') or {}).get('reason') or 'bannered'}"
            for f in findings)
    return {"ok": bool(result.get("ok")), **result, "rendered": rendered}


def goldenswing_status_action(context: Any) -> dict[str, Any]:
    """Read-only supervisor status for the brain: mode, process
    state, last heartbeat, circuit state, banner counts, last
    banner.  The live supervisor from context extras when present,
    else a fresh env-built one (config truth; no process is
    started by reading status)."""
    from ..connectors.mt5_bridge import (
        GoldenSwingConfig,
        GoldenSwingSupervisor,
        render_supervisor_status,
    )

    extras = getattr(context, "extras", None)
    supervisor = extras.get("goldenswing_supervisor") \
        if isinstance(extras, dict) else None
    if supervisor is None:
        supervisor = GoldenSwingSupervisor(GoldenSwingConfig.from_env())
    status = supervisor.status()
    return {"ok": True, **status,
            "rendered": render_supervisor_status(status)}


# ── registry ────────────────────────────────────────────────────────────
def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "trading",
        description=(
            "FinancialExpert trading brain (Sentinel.py engine). "
            "read is the standing whole-market read (D1·H4·H1·M30·M15·M5 "
            "structure bias + zones, per-timeframe provenance, journaled); "
            "scan runs ONE shadow pass of the playbook system (detect + "
            "arm setups from a fresh read, journal every transition — "
            "never executes); setups lists live + recent shadow setups; "
            "forecast builds structured per-horizon forecasts (12h/1d/"
            "3d/7d/15d: direction, point price, interval, excursions, "
            "calibration state — empirical, journaled); judge runs ONE "
            "shadow judgment pass over armed/triggered setups (five "
            "competing scenarios, act/abstain with reasons — never "
            "executes); judgments lists the latest judgment decisions; "
            "audit grades the system's own journaled claims against "
            "their outcomes (forecasts per horizon, judgment "
            "discrimination taken-vs-abstained on medians, playbooks "
            "through their lifecycle + realized R) with a locked "
            "holdout — verdicts are recommendations only, promotion "
            "stays a separate owner decision; "
            "execute runs ONE demo-execution pass over triggered "
            "setups (judgment act + hard invariants above it — "
            "friction gate, 15% drawdown halt, position/loss caps, "
            "kill switch — doctrine sizing, orders on the demo rung "
            "only: mode=paper simulator, mode=demo the Exness demo "
            "account, mode=mt5 the bridge rung which reports "
            "unavailable without a terminal); positions lists the "
            "trading system's own open/closed positions; manage runs "
            "ONE position-management sweep (per-playbook profiles: "
            "QM fixed bracket only, hot-scalp earned lock + staged "
            "targets, generic profit-lock + partial tiers); "
            "pipeline_status inspects the standing Pass 6 pipeline "
            "(control state, HALT, cadence jobs, last tick, last "
            "audit verdicts, last training, execution stage state); "
            "pipeline_start / pipeline_stop stand it up / down (start "
            "is refused while the HALT kill switch is engaged; the "
            "tick honors the stopped state); pipeline_autonomous_live "
            "opts autonomous-live trading in/out (state=enable needs "
            "confirm='I understand autonomous live trading' — a "
            "separate opt-in from the live unlock; state=disable "
            "needs no phrase); pipeline_tick runs ONE tick now "
            "(read → setups → forecast → judgment shadow → "
            "execution stage → management poll — the execution stage "
            "opens ACT setups on the same gates as a manual execute: "
            "on in paper/demo modes, manual-only by design when "
            "pipeline_execute=false, and off in live mode unless "
            "autonomous-live is opted in); pipeline_audit "
            "runs ONE audit cycle (retrain trained forecast "
            "estimators, Pass 5 self-audit, forecast rung "
            "comparison); the pipeline also runs itself on the "
            "durable cadence (tick every 15m, audit every 6h by "
            "default — settings.trading.pipeline_*); "
            "analyze/backtest/signal/compare/strategies are research tools; "
            "paper_* run simulated sessions; live_unlock grants the ONE "
            "unified live state (phrase 'I understand the risks'; the "
            "old 'I understand' is accepted during the transition and "
            "recorded deprecated; a grant here authorises the Exness "
            "desk too and vice versa); live_status reports that state "
            "(live, expiry, phrase, chat mode, gates); live_order is "
            "inert unless every live gate passes (settings + unified "
            "unlock + loss limit + error budget) AND the desk's risk "
            "policy passes (HALT, loss streak, instrument, side, "
            "stop-loss required + geometry, min RR, position count, "
            "daily/weekly loss kills) with doctrine sizing when "
            "risk_pct= is given; live_audit folds the shared journal "
            "so one audit sees both brokers' live orders; "
            "kill revokes live immediately. "
            "exness_* are ALIASES of the finance_trade surface (the "
            "canonical Exness desk: paper-first, risk-managed): "
            "exness_snapshot, exness_positions, exness_size (real-contract "
            "position sizing), exness_open, exness_close, exness_mark "
            "(paper SL/TP), exness_stats, exness_journal, exness_unlock, "
            "exness_live_status, exness_risk — they delegate to the same "
            "desk; prefer finance_trade for Exness work and this tool "
            "for research, shadow passes, paper sessions and CCXT live "
            "orders. mode=paper|live (exness_*, default paper); "
            "paper|demo|mt5 (execute|positions|manage, default paper); "
            "live orders need confirmed=true or a human checkpoint. "
            "feed_status/force_include/retry/release_override are the "
            "signal-feed validation verbs (per-symbol quarantine, "
            "recorded owner override; symbol= picks the symbol, "
            "reason=/ttl_s= shape force_include) and stay available "
            "when trading is disabled, like doctor/kill. "
            "goldenswing_watch runs one GoldenSwing bundle-watch "
            "scan (new state bundle → verification/journal-health "
            "banners, stale output → hang banner; observation "
            "only, never spawns/kills); goldenswing_status reports "
            "the supervisor (mode, process, heartbeat, circuit, "
            "banners). "
            "action=..."),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — read|scan|setups|forecast|judge|judgments|audit|execute|positions|manage|pipeline|pipeline_status|pipeline_start|pipeline_stop|pipeline_tick|pipeline_audit|pipeline_autonomous_live|analyze|backtest|signal|compare|strategies|"
                      "paper_start|paper_status|paper_stop|doctor|"
                      "live_unlock|live_status|live_order|live_audit|kill|goldenswing_watch|goldenswing_status|"
                      "exness_snapshot|exness_positions|exness_size|"
                      "exness_open|exness_close|exness_mark|exness_stats|"
                      "exness_journal|exness_unlock|exness_live_status|"
                      "exness_risk|"
                      "feed_status|force_include|retry|release_override",
            "symbol": "str — e.g. BTC/USDT, XAUUSD",
            "symbols": "str — comma-separated, for compare",
            "market": "str — crypto|forex|stocks",
            "timeframe": "str — 1h, 4h, 1d",
            "bars": "int — bars to load",
            "profile": "str — default|aggressive|conservative",
            "capital": "float — paper starting capital",
            "session_id": "str — paper session",
            "side": "str — buy|sell (live_order, exness_open)",
            "size": "float — order size in units (live_order; omit with risk_pct)",
            "exchange": "str — exchange id (live_order)",
            "confirm": "str — 'I understand the risks' (live_unlock; legacy 'I understand' still accepted, deprecated) | 'I understand autonomous live trading' (pipeline_autonomous_live enable)",
            "reason": "str — why (pipeline_start|pipeline_stop|pipeline_autonomous_live)",
            "state": "str — enable|disable (pipeline_autonomous_live)",
            "mode": "str — paper|live (exness_*, default paper)",
            "instrument": "str — e.g. XAUUSD (exness_*)",
            "volume": "float — lots (exness_open)",
            "entry": "float — entry price (live_order, exness_size, exness_open)",
            "stop_loss": "float — required by the risk policy (live_order, exness_open)",
            "take_profit": "float — optional (live_order, exness_open)",
            "risk_pct": "float — % of equity to risk (live_order doctrine sizing, exness_size)",
            "position_id": "str — (exness_close)",
            "price": "float — mark price (exness_mark)",
            "exit_price": "float — paper close price (exness_close)",
            "comment": "str — order comment (exness_open)",
            "confirmed": "bool — owner approved the exact payload",
            "limit": "int — journal entries (exness_journal)",
            "ttl_s": "float — force_include ttl seconds",
        },
    )
    def trading(action: Any = 'doctor', symbol: Any = None, symbols: Any = None,
            market: Any = None, timeframe: Any = None, bars: Any = None,
            profile: Any = None, capital: Any = None, session_id: Any = None,
            side: Any = None, size: Any = None, exchange: Any = None,
            confirm: Any = None, reason: Any = None, state: Any = None,
            mode: Any = None, instrument: Any = None, volume: Any = None,
            entry: Any = None, stop_loss: Any = None, take_profit: Any = None,
            risk_pct: Any = None, position_id: Any = None, price: Any = None,
            exit_price: Any = None, comment: Any = None, confirmed: Any = None,
            limit: Any = None, ttl_s: Any = None) -> dict[str, Any]:
        kwargs = {k: v for k, v in {"symbol": symbol, "symbols": symbols, "market": market, "timeframe": timeframe, "bars": bars, "profile": profile, "capital": capital, "session_id": session_id, "side": side, "size": size, "exchange": exchange, "confirm": confirm, "reason": reason, "state": state, "mode": mode, "instrument": instrument, "volume": volume, "entry": entry, "stop_loss": stop_loss, "take_profit": take_profit, "risk_pct": risk_pct, "position_id": position_id, "price": price, "exit_price": exit_price, "comment": comment, "confirmed": confirmed, "limit": limit, "ttl_s": ttl_s}.items()
                  if v is not None}
        action = (action or "doctor").strip().lower()
        # NM_TRADING_ENABLED master switch (spec §8.1): disabled refuses
        # every trading action honestly. `doctor` (reports state) and
        # `kill` (safety) always stay available — and so do
        # pipeline_status (a read) and pipeline_stop (safety).
        if action not in ("doctor", "kill", "pipeline_status",
                          "pipeline_stop", "feed_status",
                          "live_status", "live_audit",
                          "force_include", "feed_force_include",
                          "retry", "feed_retry",
                          "release_override",
                          "feed_release_override",
                          "goldenswing_watch", "goldenswing_status"):
            if not getattr(_trading_settings(context), "enabled", True):
                return {"ok": False,
                        "error": "trading is disabled (NM_TRADING_ENABLED=0 / settings.trading.enabled=false)"}
        from ..finance.feed_validation import FEED_TOOL_ACTIONS, feed_tool_action

        if action in FEED_TOOL_ACTIONS:
            return feed_tool_action(
                action,
                str(kwargs.get("symbol")
                    or kwargs.get("instrument") or ""),
                reason=str(kwargs.get("reason") or ""),
                ttl_s=float(kwargs.get("ttl_s") or 0.0))
        if action.startswith("exness_"):
            return exness_action(context, action, **kwargs)
        symbol = str(kwargs.get("symbol") or "")
        market = str(kwargs.get("market") or "crypto")

        if action == "read":
            from ..agents.market_read import render_read, whole_market_read
            rep = whole_market_read(
                symbol, market=market, journal=True,
                settings=getattr(context, "settings", None))
            rep["rendered"] = render_read(rep)
            return rep
        if action == "scan":
            from ..agents.setups import render_pass, shadow_pass
            rep = shadow_pass(
                symbol, market=market,
                settings=getattr(context, "settings", None))
            rep["rendered"] = render_pass(rep)
            return rep
        if action == "setups":
            from ..agents.setups import recent_setups, render_setups
            found = recent_setups(
                symbol, settings=getattr(context, "settings", None))
            return {"symbol": symbol, "setups": found,
                    "rendered": render_setups(found, symbol=symbol)}
        if action == "forecast":
            from ..agents.forecast import make_forecasts, render_forecasts
            rep = make_forecasts(
                symbol, market=market,
                settings=getattr(context, "settings", None))
            return {"symbol": symbol, "forecasts": rep,
                    "rendered": render_forecasts(rep, symbol=symbol)}
        if action == "judge":
            from ..agents.judgment import judgment_pass, render_pass
            rep = judgment_pass(
                symbol, market=market,
                settings=getattr(context, "settings", None))
            rep["rendered"] = render_pass(rep)
            return rep
        if action == "judgments":
            from ..agents.judgment import recent_judgments, render_judgments
            found = recent_judgments(
                symbol, settings=getattr(context, "settings", None))
            return {"symbol": symbol, "judgments": found,
                    "rendered": render_judgments(found, symbol=symbol)}
        if action == "audit":
            from ..agents.trade_audit import render_audit, run_audit
            rep = run_audit(
                symbol or None,
                settings=getattr(context, "settings", None))
            rep["rendered"] = render_audit(rep)
            return rep
        if action in ("execute", "positions", "manage"):
            return system_action(context, action, symbol=symbol,
                                 market=market,
                                 mode=str(kwargs.get("mode") or "paper"))
        if action in ("pipeline", "pipeline_status", "pipeline_start",
                      "pipeline_stop", "pipeline_tick",
                      "pipeline_audit", "pipeline_autonomous_live"):
            return pipeline_action(
                context,
                "pipeline_status" if action == "pipeline" else action,
                **kwargs)
        if action == "goldenswing_watch":
            return goldenswing_watch_action(context)
        if action == "goldenswing_status":
            return goldenswing_status_action(context)
        expert = FinancialExpert(context)
        if action == "analyze":
            return expert.analyze(
                symbol, market,
                timeframe=str(kwargs.get("timeframe") or "1h"),
                bars=int(kwargs.get("bars") or 2000)).to_dict()
        if action == "backtest":
            return expert.backtest(
                symbol, market,
                profile=str(kwargs.get("profile") or "default")).to_dict()
        if action == "signal":
            return expert.signal(symbol, market).to_dict()
        if action == "compare":
            symbols = [s.strip() for s in
                       str(kwargs.get("symbols") or symbol).split(",")
                       if s.strip()]
            return expert.compare(symbols, market).to_dict()
        if action == "strategies":
            names = bridge.list_strategies()
            return {"ok": True, "market": market, "count": len(names),
                    "strategies": names[:200]}
        if action == "paper_start":
            return paper_start(context, symbol, market,
                               float(kwargs.get("capital") or 10000.0))
        if action == "paper_status":
            return paper_status(context,
                                session_id=str(kwargs.get("session_id") or ""),
                                symbol=symbol)
        if action == "paper_stop":
            return paper_stop(context,
                              session_id=str(kwargs.get("session_id") or ""))
        if action == "doctor":
            return bridge.doctor().to_dict()
        if action == "live_unlock":
            return live_unlock(context, str(kwargs.get("confirm") or ""))
        if action == "live_status":
            return live_status(context)
        if action == "live_audit":
            from ..finance.live_unlock import fold_live_orders
            limit = kwargs.get("limit")
            try:
                limit = int(limit) if limit is not None else None
            except (TypeError, ValueError):
                limit = None
            return {"ok": True,
                    "entries": fold_live_orders(
                        getattr(context, "settings", None),
                        getattr(context, "db", None), limit=limit)}
        if action == "live_order":
            def _f(name: str) -> float | None:
                v = kwargs.get(name)
                if v is None or v == "":
                    return None
                try:
                    return float(v)
                except (TypeError, ValueError):
                    raise bridge.SentinelError(f"{name} must be a number")
            return live_order(context, symbol,
                              str(kwargs.get("side") or ""),
                              float(kwargs.get("size") or 0),
                              str(kwargs.get("exchange") or "binance"),
                              stop_loss=_f("stop_loss"),
                              take_profit=_f("take_profit"),
                              entry=_f("entry"),
                              risk_pct=_f("risk_pct"))
        if action == "kill":
            return kill_switch(
                context, str(kwargs.get("reason") or "operator kill"))
        raise bridge.SentinelError(f"unknown trading action {action!r}")
