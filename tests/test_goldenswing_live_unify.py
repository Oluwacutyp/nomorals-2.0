"""Golden Swing Focus 2 — one live state, every live order through the
desk's risk policy, one journal.

Probes (all on fakes — no real broker, no real money):
  (i)   unlocking via one path unlocks the other (single state);
  (ii)  a live CCXT order is refused when the desk risk policy refuses
        it (HALT on, loss streak, no SL, bad SL geometry, position
        cap, min RR, unreadable account) — and journaled with the reason;
  (iii) a live CCXT order still passes when all gates pass, including
        doctrine sizing via risk_pct;
  (iv)  the old unlock phrase/path still works during the transition
        (legacy phrase accepted + recorded deprecated; legacy DB rows
        still authorise);
  (v)   an audit fold over the shared journal sees both paths' orders.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nomorals.accounts.vault import CredentialVault
from nomorals.finance.live_unlock import (
    LIVE_PHRASE,
    LiveUnlockStore,
    fold_live_orders,
    live_status,
)
from nomorals.finance.trading_desk import (
    DeskError,
    RiskPolicy,
    TradingDesk,
)
from nomorals.integrations import sentinel_bridge as bridge
from nomorals.storage.db import Database
from nomorals.tools import trading as trading_tool

# ── fakes ────────────────────────────────────────────────────────────────

class _FakeEx:
    """Fake ccxt exchange handle: ticker, balance, orders, markets."""

    def __init__(self, equity=100000.0, price=50000.0, orders=None,
                 balance_error=None):
        self._equity = equity
        self._price = price
        self._orders = list(orders or [])
        self._balance_error = balance_error

    def fetch_ticker(self, symbol):
        return {"last": self._price}

    def fetch_balance(self):
        if self._balance_error:
            raise RuntimeError(self._balance_error)
        return {"total": {"USDT": self._equity}}

    def fetch_open_orders(self, symbol=None):
        return list(self._orders)

    def fetch_markets(self):
        return [{"symbol": "BTC/USDT", "spot": True, "quote": "USDT",
                 "limits": {"amount": {"min": 0.0001, "max": 100.0}},
                 "precision": {"amount": 4}}]


class _FakeClient:
    """Fake exchange client: records market() calls, never touches network."""

    def __init__(self, ex=None):
        self.calls = []
        self._ex = ex or _FakeEx()

    def market(self, delta_units, price, tag=""):
        self.calls.append({"delta": delta_units, "price": price,
                           "tag": tag})
        return {"filled": float(delta_units), "ccxt_id": "X1"}


class _FakeExnessConnector:
    """Offline Exness stand-in for the desk (non-demo unless told)."""

    def __init__(self, demo=False, equity=10_000.0):
        self._demo = demo
        self._equity = equity
        self.opened: list[dict] = []

    def get_snapshot(self):
        return {"account_state": {"balance": self._equity,
                                  "equity": self._equity,
                                  "currency": "USD"},
                "positions": [], "orders": []}

    def get_account_details(self):
        return {"settings": {"currency": "USD",
                             "trade_mode": "demo" if self._demo else "real"}}

    def get_candles(self, instrument, timeframe="H1", **kw):
        count = kw.get("count", 200)
        return [{"close": 2650.0 + i * 0.1} for i in range(count)]

    def get_instrument_condition(self, instrument):
        return {"point_digits": 2, "contract_size": 100.0,
                "quote_currency": "USD", "volume_min": 0.01,
                "volume_max": 100.0, "volume_step": 0.01}

    def open_position(self, *args, **kw):
        self.opened.append({"args": args, "kw": kw})
        return {"id": "ex1", "status": "filled"}


def _ctx(home, *, live_enabled=True):
    db = Database(":memory:")
    db.migrate()
    return SimpleNamespace(
        db=db,
        settings=SimpleNamespace(
            home_path=home,
            trading=SimpleNamespace(
                live_enabled=live_enabled,
                max_daily_loss_pct=3.0,
                unlock_ttl_hours=24.0)),
        router=None)


def _store_keys(ctx):
    CredentialVault(ctx.db, master_passphrase="pw").store(
        "exchange:binance", "api", "KEY123",
        metadata={"secret": "SECRET123"})


def _journal_records(home):
    p = Path(home) / "finance" / "trading_journal.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in
            p.read_text(encoding="utf-8").splitlines() if line.strip()]


class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


def _desk(home, connector, mode="live", **kw):
    return TradingDesk(
        connector, mode=mode,
        journal_path=Path(home) / "finance" / "trading_journal.jsonl",
        state_path=Path(home) / "finance" / "trading_desk.json",
        settings=SimpleNamespace(home_path=home), **kw)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.ctx = _ctx(self.home)
        self._prev_pass = os.environ.get("NM_VAULT_PASSPHRASE")
        os.environ["NM_VAULT_PASSPHRASE"] = "pw"
        self.addCleanup(self._restore_pass)
        _store_keys(self.ctx)
        self.client = _FakeClient()
        self._p = patch.object(trading_tool, "_EXCHANGE_CLIENT_FACTORY",
                               return_value=self.client)
        self._p.start()
        self.addCleanup(self._p.stop)
        self.addCleanup(trading_tool.set_exchange_client_factory, None)

    def _restore_pass(self):
        if self._prev_pass is None:
            os.environ.pop("NM_VAULT_PASSPHRASE", None)
        else:
            os.environ["NM_VAULT_PASSPHRASE"] = self._prev_pass

    def _unlock(self, confirm=LIVE_PHRASE):
        return trading_tool.live_unlock(self.ctx, confirm=confirm)

    def _order(self, *args, **kw):
        kw.setdefault("stop_loss", 49000.0)
        return trading_tool.live_order(self.ctx, "BTC/USDT", "buy", 0.01,
                                       **kw)


# ── (i) one live state ───────────────────────────────────────────────────

class SingleStateTests(_Base):
    def test_ccxt_unlock_authorises_the_desk(self):
        out = self._unlock()
        self.assertTrue(out["ok"])
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        st = desk.live_status()
        self.assertTrue(st["live"])
        self.assertEqual(st["store"], "db")
        result = desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                                confirmed=True)
        self.assertTrue(result["ok"])
        self.assertEqual(len(desk.connector.opened), 1)

    def test_desk_unlock_authorises_the_ccxt_path(self):
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        out = desk.unlock_live(LIVE_PHRASE)
        self.assertTrue(out["ok"])
        self.assertEqual(out["store"], "db")
        self.assertIsNotNone(trading_tool._valid_unlock(self.ctx.db))
        self.assertTrue(trading_tool.live_status(self.ctx)["live"])
        placed = self._order()
        self.assertTrue(placed["ok"])
        self.assertEqual(len(self.client.calls), 1)

    def test_one_status_verb_reports_both(self):
        self._unlock()
        st = live_status(self.ctx.settings, self.ctx.db)
        self.assertTrue(st["live"])
        self.assertAlmostEqual(st["expires_in_hours"], 24.0, places=1)
        self.assertEqual(st["phrase"], LIVE_PHRASE)
        self.assertFalse(st["deprecated_phrase"])
        self.assertTrue(st["live_enabled"])

    def test_wrong_phrase_refused_on_both_paths(self):
        with self.assertRaises(bridge.SentinelError):
            trading_tool.live_unlock(self.ctx, confirm="yes please")
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        with self.assertRaises(DeskError):
            desk.unlock_live("yes please")
        self.assertFalse(live_status(self.ctx.settings, self.ctx.db)["live"])

    def test_kill_revokes_both_paths(self):
        self._unlock()
        self.assertTrue(trading_tool.live_status(self.ctx)["live"])
        trading_tool.kill_switch(self.ctx, "test kill")
        self.assertFalse(trading_tool.live_status(self.ctx)["live"])
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        with self.assertRaisesRegex(DeskError, "locked"):
            desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                           confirmed=True)

    def test_file_backend_grant_authorises_db_backed_check(self):
        # A DB-less desk writes the file backend; the DB-backed check
        # still sees it — one live state, not two stores.
        store = LiveUnlockStore(self.ctx.settings, db=None)
        self.assertEqual(store.write_store, "file")
        store.grant(LIVE_PHRASE, by="desk")
        self.assertTrue(
            LiveUnlockStore(self.ctx.settings,
                            self.ctx.db).is_live())

    def test_expired_grant_is_not_live(self):
        self._unlock()
        self.ctx.db.execute(
            "UPDATE live_unlocks SET expires_at=?", (time.time() - 10,))
        self.assertFalse(
            LiveUnlockStore(self.ctx.settings, self.ctx.db).is_live())
        with self.assertRaises(bridge.LiveTradingDisabled):
            self._order()


# ── (ii) desk-policy refusals on the CCXT path ──────────────────────────

class DeskPolicyRefusalTests(_Base):
    def setUp(self):
        super().setUp()
        self._unlock()

    def _assert_refused(self, reason_match, **kw):
        with self.assertRaises(bridge.SentinelError) as cm:
            self._order(**kw)
        self.assertIn(reason_match, str(cm.exception).lower())
        self.assertEqual(self.client.calls, [])
        # Journaled with the reason, in the shared journal.
        refused = [r for r in _journal_records(self.home)
                   if r.get("event") == "live_order_refused"]
        self.assertEqual(len(refused), 1)
        self.assertIn(reason_match, refused[0]["reason"].lower())
        self.assertEqual(refused[0]["broker"], "ccxt")
        # A refusal is a gate doing its job, not an engine error:
        # the error budget does not move.
        self.assertEqual(trading_tool._error_count(self.ctx.db), 0)

    def test_halt_refuses(self):
        (Path(self.home) / "finance" / "HALT").touch()
        self._assert_refused("kill switch")

    def test_loss_streak_refuses(self):
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        for _ in range(5):
            desk._journal("live_close", pnl=-10.0)
        self._assert_refused("consecutive losses")

    def test_no_stop_loss_refuses(self):
        with self.assertRaises(bridge.SentinelError) as cm:
            trading_tool.live_order(self.ctx, "BTC/USDT", "buy", 0.01)
        self.assertIn("stop-loss is required", str(cm.exception))
        self.assertEqual(self.client.calls, [])
        refused = [r for r in _journal_records(self.home)
                   if r.get("event") == "live_order_refused"]
        self.assertEqual(len(refused), 1)

    def test_bad_stop_geometry_refuses(self):
        # Buy with the stop ABOVE the entry (50000) is nonsense.
        self._assert_refused("stop-loss must be below entry",
                             stop_loss=51000.0)

    def test_position_cap_refuses(self):
        self.client._ex = _FakeEx(
            orders=[{"id": "o1", "symbol": "BTC/USDT"}])
        # Policy cap is 3 by default; shrink it to 1 via the desk state.
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db,
                     policy=RiskPolicy(max_open_positions=1))
        desk._save_state()
        self._assert_refused("max open positions")

    def test_min_rr_refuses(self):
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db,
                     policy=RiskPolicy(min_rr=2.0))
        desk._save_state()
        # RR 0.5 (risk 1000, reward 500) is below the 2.0 minimum.
        self._assert_refused("below the minimum", take_profit=50500.0)

    def test_unreadable_account_refuses_loudly(self):
        self.client._ex = _FakeEx(balance_error="exchange down")
        with self.assertRaises(bridge.SentinelError) as cm:
            self._order()
        self.assertIn("cannot verify", str(cm.exception).lower())
        self.assertEqual(self.client.calls, [])

    def test_no_entry_price_refuses_loudly(self):
        class NoTicker(_FakeEx):
            def fetch_ticker(self, symbol):
                return {"last": 0}

        self.client._ex = NoTicker()
        with self.assertRaises(bridge.SentinelError) as cm:
            self._order()
        self.assertIn("entry price", str(cm.exception).lower())
        self.assertEqual(self.client.calls, [])


# ── (iii) happy path + doctrine sizing ──────────────────────────────────

class HappyPathTests(_Base):
    def test_order_passes_when_all_gates_pass(self):
        self._unlock()
        out = self._order()
        self.assertTrue(out["ok"])
        self.assertEqual(out["order_id"], "X1")
        self.assertEqual(len(self.client.calls), 1)
        self.assertAlmostEqual(self.client.calls[0]["delta"], 0.01)
        recs = _journal_records(self.home)
        events = [r["event"] for r in recs
                  if r["event"] in ("live_order_attempt", "live_order")]
        self.assertEqual(events, ["live_order_attempt", "live_order"])
        fill = [r for r in recs if r["event"] == "live_order"][0]
        self.assertEqual(fill["broker"], "ccxt")
        self.assertEqual(fill["account_id"], "ccxt:binance")
        self.assertEqual(fill["mode"], "live")
        self.assertEqual(fill["equity_after"], 100000.0)

    def test_doctrine_sizing_via_risk_pct(self):
        self._unlock()
        out = trading_tool.live_order(
            self.ctx, "BTC/USDT", "buy", 0, risk_pct=1.0,
            stop_loss=49000.0, entry=50000.0)
        self.assertTrue(out["ok"])
        # 1% of 100k = 1000 risk; stop 1000 wide × contract 1.0 → 1.0
        # unit, floored to the 0.0001 step (size_position never rounds
        # UP into extra risk, and 1.0 // 0.0001 floors to 9999 in
        # float) — 0.9999 is the honest sized volume.
        self.assertAlmostEqual(out["size"], 0.9999)
        self.assertAlmostEqual(self.client.calls[0]["delta"], 0.9999)
        self.assertIsNotNone(out["risk_sized"])
        self.assertAlmostEqual(out["risk_sized"]["volume"], 0.9999)

    def test_size_and_risk_pct_together_refused(self):
        self._unlock()
        with self.assertRaises(bridge.SentinelError):
            trading_tool.live_order(self.ctx, "BTC/USDT", "buy", 0.01,
                                    risk_pct=1.0, stop_loss=49000.0)
        self.assertEqual(self.client.calls, [])

    def test_risk_pct_without_stop_loss_refused(self):
        self._unlock()
        with self.assertRaises(bridge.SentinelError) as cm:
            trading_tool.live_order(self.ctx, "BTC/USDT", "buy", 0,
                                    risk_pct=1.0, entry=50000.0)
        self.assertIn("stop_loss", str(cm.exception))
        self.assertEqual(self.client.calls, [])


# ── (iv) transition: legacy phrase + legacy rows ────────────────────────

class TransitionTests(_Base):
    def test_legacy_phrase_accepted_and_recorded_deprecated(self):
        out = trading_tool.live_unlock(self.ctx, confirm="I understand")
        self.assertTrue(out["ok"])
        self.assertTrue(out["deprecated_phrase"])
        self.assertIn("I understand the risks", out["note"])
        st = live_status(self.ctx.settings, self.ctx.db)
        self.assertTrue(st["live"])
        self.assertTrue(st["deprecated_phrase"])
        self.assertEqual(st["phrase"], "I understand")
        # And it authorises the desk too.
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        self.assertTrue(desk.live_status()["live"])

    def test_legacy_db_row_still_authorises(self):
        now = time.time()
        self.ctx.db.execute(
            "INSERT INTO live_unlocks (id, granted_at, expires_at, note)"
            " VALUES (?,?,?,?)", ("u1", now - 100, now + 3600, "test"))
        self.assertTrue(
            LiveUnlockStore(self.ctx.settings, self.ctx.db).is_live())
        out = self._order()
        self.assertTrue(out["ok"])

    def test_desk_legacy_phrase_grants_too(self):
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        out = desk.unlock_live("I understand")
        self.assertTrue(out["ok"])
        self.assertTrue(out["deprecated_phrase"])
        self.assertIsNotNone(trading_tool._valid_unlock(self.ctx.db))


# ── (v) one journal: the audit fold sees both brokers ──────────────────

class SharedJournalTests(_Base):
    def test_fold_sees_both_paths_and_legacy_rows(self):
        # Exness desk order (non-demo, unlocked through the desk).
        desk = _desk(self.home, _FakeExnessConnector(), db=self.ctx.db)
        desk.unlock_live(LIVE_PHRASE)
        desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                       confirmed=True)
        # CCXT order (unlocked through the CCXT path — same grant).
        self._order()
        # One legacy trade_journal row from before the migration.
        now = time.time()
        self.ctx.db.execute(
            "INSERT INTO trade_journal (id, ts, kind, symbol, side, size,"
            " price, order_id, reason, meta_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("j-old", now - 3600, "live", "ETH/USDT", "buy", 1, 3000,
             "o-old", "manual live order",
             json.dumps({"exchange": "binance"})))
        folded = fold_live_orders(self.ctx.settings, self.ctx.db)
        brokers = {(r["broker"], r["event"]) for r in folded}
        self.assertIn(("exness", "live_open"), brokers)
        self.assertIn(("ccxt", "live_order"), brokers)
        self.assertIn(("ccxt", "live_order_legacy"), brokers)
        modes = {r["mode"] for r in folded if r["broker"] in ("exness", "ccxt")}
        self.assertEqual(modes, {"live"})
        accounts = {r["account_id"] for r in folded
                    if r["event"] in ("live_open", "live_order")}
        self.assertIn("ccxt:binance", accounts)

    def test_live_audit_tool_action(self):
        self._unlock()
        self._order()
        reg = _FakeRegistry(self.ctx)
        trading_tool.register(reg)
        out = reg.tools["trading"](action="live_audit")
        self.assertTrue(out["ok"])
        # unlock + attempt + fill, all on the shared journal.
        self.assertEqual(
            {e["event"] for e in out["entries"]},
            {"live_unlocked", "live_order_attempt", "live_order"})
        self.assertTrue(all(e["broker"] == "ccxt"
                            for e in out["entries"]))

    def test_no_new_live_rows_in_legacy_table(self):
        self._unlock()
        self._order()
        rows = self.ctx.db.query(
            "SELECT * FROM trade_journal WHERE kind='live'")
        self.assertEqual(rows, [])


# ── tool surface division ──────────────────────────────────────────────

class ToolSurfaceTests(_Base):
    def test_finance_trade_unlock_and_live_status(self):
        from nomorals.finance.tools import register as register_finance

        ctx = SimpleNamespace(db=self.ctx.db, settings=self.ctx.settings,
                              exness=_FakeExnessConnector())
        reg = _FakeRegistry(ctx)
        register_finance(reg)
        fn = reg.tools["finance_trade"]
        out = fn(context=ctx, action="unlock", confirm=LIVE_PHRASE)
        self.assertTrue(out["ok"])
        self.assertEqual(out["store"], "db")
        st = fn(context=ctx, action="live_status")
        self.assertTrue(st["live"])
        # The grant authorises the CCXT path too.
        self.assertIsNotNone(trading_tool._valid_unlock(self.ctx.db))

    def test_trading_tool_live_status_and_order_kwargs(self):
        reg = _FakeRegistry(self.ctx)
        trading_tool.register(reg)
        fn = reg.tools["trading"]
        out = fn(action="live_status")
        self.assertFalse(out["live"])
        self._unlock()
        out = fn(action="live_status")
        self.assertTrue(out["live"])
        out = fn(action="live_order", symbol="BTC/USDT", side="buy",
                 size=0.01, stop_loss=49000.0)
        self.assertTrue(out["ok"])

    def test_trade_chat_live_verbs(self):
        from nomorals.finance.commands import control_trade
        ctx = SimpleNamespace(db=self.ctx.db, settings=self.ctx.settings,
                              exness=_FakeExnessConnector())
        self.assertIn("OFF", control_trade("live status", ctx))
        out = control_trade("live unlock I understand the risks", ctx)
        self.assertIn("live unlocked", out)
        self.assertIn("ON", control_trade("live status", ctx))


class CliParseTests(unittest.TestCase):
    def test_live_subcommands_parse(self):
        from nomorals.cmdline.parser import parse_cli_args
        a = parse_cli_args(["trade", "live", "status"])
        self.assertEqual(a.live_action, "status")
        a = parse_cli_args(["trade", "live", "order", "BTC/USDT",
                            "--side", "buy", "--risk-pct", "1.0",
                            "--stop-loss", "49000"])
        self.assertEqual(a.live_action, "order")
        self.assertEqual(a.risk_pct, 1.0)
        self.assertEqual(a.stop_loss, 49000.0)
        a = parse_cli_args(["trade", "live", "unlock", "--confirm",
                            "I understand the risks"])
        self.assertEqual(a.confirm, "I understand the risks")
        a = parse_cli_args(["trade", "exness", "live_status",
                            "--mode", "live"])
        self.assertEqual(a.exness_action, "live_status")


if __name__ == "__main__":
    unittest.main()
