"""Standalone TA tests for the census #18 ta slice (nomorals/tools/ta.py
+ the meta/evidence revival + the NM_TA_* cap envs + user lessons).

No network, no submodule, no live services: bars are synthetic fixtures,
feeds are faked connectors, stores live in tmp dirs. sklearn is optional
here (this VM has none): meta tests assert the honest degradation path
and exercise the sklearn-free helpers (triple-barrier labels, purged CV).
"""
from __future__ import annotations

import os
import types
import unittest

import numpy as np
import pandas as pd

from nomorals.ta import backtest as bt
from nomorals.ta import evidence as ev
from nomorals.ta import feeds as fd
from nomorals.ta import indicators as ind
from nomorals.ta import lessons as ls
from nomorals.ta import meta as mt
from nomorals.ta import risk as rk
from nomorals.tools import ta as ta_tools


def _bars(n: int = 300, start: float = 100.0, drift: float = 0.15,
          wiggle: float = 0.4, seed: int = 7) -> pd.DataFrame:
    """Synthetic OHLCV: steady uptrend with deterministic wiggle."""
    rng = np.random.default_rng(seed)
    closes = [start]
    for _ in range(1, n):
        closes.append(closes[-1] + drift
                      + float(rng.normal(0, wiggle)))
    closes = np.asarray(closes, dtype=float)
    highs = closes + np.abs(rng.normal(0.2, 0.1, n))
    lows = closes - np.abs(rng.normal(0.2, 0.1, n))
    opens = np.concatenate([[closes[0]], closes[:-1]])
    idx = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes,
         "volume": 1000.0},
        index=idx)


def _ctx():
    return types.SimpleNamespace(
        db=None,
        settings=types.SimpleNamespace(
            trading=types.SimpleNamespace(live_enabled=False,
                                          max_daily_loss_pct=3.0)))


class _Env:
    """Temporarily set env vars (incl. an isolated NM_HOME)."""

    def __init__(self, test: unittest.TestCase, tmp: str, **extra: str):
        self.test = test
        self.tmp = tmp
        self.extra = {"NM_HOME": tmp, **extra}
        self.saved: dict[str, str | None] = {}

    def __enter__(self):
        for key, val in self.extra.items():
            self.saved[key] = os.environ.get(key)
            os.environ[key] = val
        return self

    def __exit__(self, *exc):
        for key, val in self.saved.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        return False


class IndicatorProbeTests(unittest.TestCase):
    def test_compute_all_latest_values_sane(self):
        df = _bars()
        latest = ta_tools._latest_values(ind.compute_all(df))
        self.assertIn("rsi", latest)
        self.assertTrue(0.0 <= float(latest["rsi"]) <= 100.0)
        self.assertGreater(float(latest["atr"]), 0.0)
        self.assertIn("macd", latest)
        self.assertIsInstance(latest["macd"], dict)
        self.assertIn("macd", latest["macd"])

    def test_indicator_probe_filters_by_name(self):
        df = _bars()
        out = ta_tools._latest_values(
            {k: v for k, v in ind.compute_all(df).items()
             if "rsi" in k.lower()})
        self.assertEqual(set(out), {"rsi", "stoch_rsi", "connors_rsi"})


class BacktestFixtureTests(unittest.TestCase):
    def test_event_backtester_on_uptrend_is_positive(self):
        df = _bars()
        position = pd.Series(1.0, index=df.index, name="position")
        res = bt.EventBacktester().run(df, position)
        for key in ("final_equity", "total_return", "sharpe",
                    "max_dd", "profit_factor", "win_rate", "trades",
                    "exposure"):
            self.assertIn(key, res)
        self.assertGreater(res["final_equity"], 100_000.0)
        self.assertGreater(res["total_return"], 0.0)
        self.assertGreater(res["trades"], 0)

    def test_event_backtester_flat_position_is_flat(self):
        df = _bars()
        position = pd.Series(0.0, index=df.index, name="position")
        res = bt.EventBacktester().run(df, position)
        self.assertAlmostEqual(res["total_return"], 0.0, places=6)
        self.assertEqual(res["trades"], 0)

    def test_backtest_verdict_keys(self):
        df = _bars()
        position = pd.Series(1.0, index=df.index, name="position")
        res = bt.EventBacktester().run(df, position)
        self.assertLessEqual(res["max_dd"], 0.0)
        self.assertGreaterEqual(res["win_rate"], 0.0)
        self.assertLessEqual(res["win_rate"], 1.0)


class RiskCalcTests(unittest.TestCase):
    def test_position_size_matches_risk_budget(self):
        out = rk.position_size(10000.0, 2650.0, 18.0)
        # default profile risks 1% of equity per stop: 100 over a 36 stop.
        self.assertAlmostEqual(out["risk_frac"], 0.01)
        self.assertAlmostEqual(out["shares"] * out["stop_dist"],
                               100.0, delta=100.0 * 0.2)
        self.assertEqual(out["stops"]["stop"], 2650.0 - 2.0 * 18.0)

    def test_risk_tool_size_stops_kelly_allow(self):
        ctx = _ctx()
        size = ta_tools.ta_risk(ctx, "size", equity=10000, entry=2650,
                                atr=18)
        self.assertEqual(size["action"], "size")
        self.assertIn("2.7778 shares", size["rendered"])
        stops = ta_tools.ta_risk(ctx, "stops", entry=2650, atr=18)
        self.assertEqual(stops["stops"]["stop"], 2614.0)
        kelly = ta_tools.ta_risk(ctx, "kelly", win_rate=0.55, payoff=1.8)
        self.assertAlmostEqual(kelly["kelly_fraction"], 0.3, places=3)
        allow = ta_tools.ta_risk(ctx, "allow", equity=10000,
                                 current_exposure=0.2)
        self.assertTrue(allow["allow"])
        blocked = ta_tools.ta_risk(ctx, "allow", equity=10000,
                                   current_exposure=0.95)
        self.assertFalse(blocked["allow"])

    def test_risk_tool_heat_from_json_positions(self):
        ctx = _ctx()
        out = ta_tools.ta_risk(
            ctx, "heat", equity=10000,
            positions='[{"symbol":"XAUUSD","side":1,"entry":2650,'
                      '"shares":0.5,"stop":2600}]')
        self.assertEqual(out["count"], 1)
        self.assertAlmostEqual(out["gross"], 1325.0)
        self.assertAlmostEqual(out["at_risk"], 25.0)
        self.assertIn("13.25%", out["rendered"])

    def test_risk_tool_rejects_bad_inputs(self):
        ctx = _ctx()
        with self.assertRaises(Exception):
            ta_tools.ta_risk(ctx, "size", equity=10000, entry=0, atr=18)
        with self.assertRaises(Exception):
            ta_tools.ta_risk(ctx, "kelly", win_rate=1.5, payoff=1.0)
        with self.assertRaises(Exception):
            ta_tools.ta_risk(ctx, "nope")


class LessonRecordRetrieveTests(unittest.TestCase):
    def test_record_then_check_beats_builtin(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                rec = ls.record_lesson(
                    "TESTSYM", "1h", "DO NOT TRADE",
                    "test 1h: -5%, PF 0.5, 12 trades")
                self.assertIsNotNone(rec)
                self.assertTrue(str(rec["id"]).startswith("user-"))
                got = ls.check_lesson("TESTSYM", "1h")
                self.assertEqual(got["verdict"], "DO NOT TRADE")
                self.assertIn("-5%", got["evidence"])
                items = ls.list_lessons()
                self.assertEqual(items[0]["id"], rec["id"])
                self.assertEqual(items[0]["source"], "user")

    def test_suffix_strip_only_for_known_quotes(self):
        # Regression: lesson_for used to strip a trailing "M" from ANY
        # symbol longer than 6 chars (TESTSYM -> TESTSY, no match).
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                ls.record_lesson("TESTSYM", "1h", "DO NOT TRADE",
                                 "test evidence")
                self.assertEqual(
                    ls.check_lesson("TESTSYM", "1h")["verdict"],
                    "DO NOT TRADE")
                # ...while the real broker suffix still strips.
                self.assertEqual(
                    ls.check_lesson("XAUUSDm", "1h")["verdict"],
                    "DO NOT TRADE")

    def test_lessons_tool_check_list_record(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                ctx = _ctx()
                out = ta_tools.ta_lessons(ctx, "check", symbol="XAUUSD",
                                          timeframe="1h")
                self.assertEqual(out["verdict"], "DO NOT TRADE")
                self.assertIn("DO NOT TRADE", out["rendered"])
                listed = ta_tools.ta_lessons(ctx, "list")
                self.assertGreaterEqual(listed["count"], 6)
                recorded = ta_tools.ta_lessons(
                    ctx, "record", symbol="FOO", timeframe="4h",
                    verdict="TRADE WITH CAUTION",
                    evidence="foo 4h: +2%, PF 1.1")
                self.assertTrue(recorded["ok"])
                self.assertEqual(
                    ta_tools.ta_lessons(ctx, "check", symbol="FOO",
                                        timeframe="4h")["verdict"],
                    "TRADE WITH CAUTION")

    def test_lessons_tool_needs_fields(self):
        ctx = _ctx()
        with self.assertRaises(Exception):
            ta_tools.ta_lessons(ctx, "check")
        with self.assertRaises(Exception):
            ta_tools.ta_lessons(ctx, "record", symbol="FOO")


class MetaEvidenceTests(unittest.TestCase):
    def test_evidence_record_list_weighted_monitor_retire(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                ctx = _ctx()
                rec = ta_tools.ta_evidence(
                    ctx, "record", setup="test:setup", timeframe="1h",
                    result="win", symbol="BTC/USDT", notes="fixture")
                self.assertTrue(rec["ok"])
                rid = rec["record"]["record_id"]
                ta_tools.ta_evidence(ctx, "record", setup="test:setup",
                                     timeframe="1h", result="loss")
                weighted = ta_tools.ta_evidence(
                    ctx, "weighted", setup="test:setup")
                self.assertEqual(weighted["weights"]["win"], 1.0)
                self.assertEqual(weighted["weights"]["loss"], 1.0)
                self.assertEqual(weighted["decayed_win_rate"], 0.5)
                listed = ta_tools.ta_evidence(ctx, "list")
                self.assertEqual(listed["count"], 2)
                self.assertIn("age_days", listed["records"][0])
                monitor = ta_tools.ta_evidence(ctx, "monitor")
                self.assertEqual(monitor["total"], 2)
                self.assertEqual(monitor["stale_count"], 0)
                retired = ta_tools.ta_evidence(
                    ctx, "retire", record_id=rid)
                self.assertTrue(retired["retired"])
                self.assertEqual(
                    ta_tools.ta_evidence(ctx, "list")["count"], 1)

    def test_evidence_store_stale_flagging(self):
        import tempfile
        import time

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "evidence.json")
            store = ev.EvidenceStore(path)
            old = time.time() - 200 * 86400  # 200 days ago
            store.record("old:setup", "1h", result="win",
                         timestamp=old)
            store.record("new:setup", "1h", result="win")
            mon = store.monitor()
            self.assertEqual(mon["stale_count"], 1)
            self.assertEqual(mon["stale"][0]["setup"], "old:setup")
            self.assertIn("old:setup", mon["stale_setups"])
            # Nothing is silently dropped: the stale record is still there.
            self.assertEqual(len(store.list()), 2)

    def test_triple_barrier_labels_and_purged_splits_no_sklearn(self):
        df = _bars()
        side = pd.Series(1.0, index=df.index)
        tb = mt.triple_barrier_labels(df, side)
        self.assertIn("bin", tb.columns)
        self.assertTrue(set(tb["bin"].unique()) <= {-1.0, 0.0, 1.0})
        labels = mt.meta_labels_from_barriers(tb)
        self.assertTrue(set(labels.unique()) <= {0, 1})
        splits = list(mt.purged_kfold_splits(len(df), n_splits=5,
                                              embargo=2))
        self.assertEqual(len(splits), 5)
        for train, test in splits:
            self.assertTrue(len(train) > 0 and len(test) > 0)
            self.assertEqual(len(set(train) & set(test)), 0)

    def test_meta_status_and_fit_degrade_honestly_without_sklearn(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                ctx = _ctx()
                status = ta_tools.ta_meta(ctx, "status")
                self.assertEqual(status["sklearn_available"],
                                 mt.sklearn_available())
                self.assertFalse(status["trained"])
                self.assertIn("sklearn", status["rendered"])
                if not mt.sklearn_available():
                    with self.assertRaises(Exception) as cm:
                        ta_tools.ta_meta(ctx, "fit", symbol="BTC/USDT")
                    self.assertIn("sklearn", str(cm.exception))


class FeedCapTests(unittest.TestCase):
    def test_max_bars_env_unlimited_by_default(self):
        os.environ.pop("NM_TA_MAX_BARS", None)
        self.assertEqual(fd._max_bars(2000), 2000)
        self.assertEqual(fd._max_bars(5000), 5000)
        os.environ["NM_TA_MAX_BARS"] = "150"
        try:
            self.assertEqual(fd._max_bars(2000), 150)
            self.assertEqual(fd._max_bars(100), 100)
        finally:
            os.environ.pop("NM_TA_MAX_BARS", None)

    def test_coinbase_page_env_clamped_to_exchange_max(self):
        os.environ.pop("NM_TA_COINBASE_PAGE_CANDLES", None)
        self.assertEqual(fd._coinbase_page(), 300)
        os.environ["NM_TA_COINBASE_PAGE_CANDLES"] = "999"
        try:
            self.assertEqual(fd._coinbase_page(), 300)
        finally:
            os.environ.pop("NM_TA_COINBASE_PAGE_CANDLES", None)
        os.environ["NM_TA_COINBASE_PAGE_CANDLES"] = "100"
        try:
            self.assertEqual(fd._coinbase_page(), 100)
        finally:
            os.environ.pop("NM_TA_COINBASE_PAGE_CANDLES", None)

    def test_binance_paginates_past_1000(self):
        all_rows = [[i * 60_000, 100.0 + i * 0.01, 101.0, 99.0,
                     100.5 + i * 0.01, 10.0] for i in range(1500)]

        class FakeConn:
            def status(self):
                return types.SimpleNamespace(connected=True)

            def _public(self, method, path, params):
                limit = params["limit"]
                end = params.get("endTime")
                rows = [r for r in all_rows
                        if end is None or r[0] < end]
                return rows[-limit:]

        df = fd.fetch_binance("BTCUSDT", "1h", 1500,
                              connector=FakeConn())
        self.assertEqual(len(df), 1500)
        self.assertAlmostEqual(float(df["close"].iloc[-1]),
                               100.5 + 1499 * 0.01)

    def test_coinbase_paginates_in_page_chunks(self):
        seen: list[dict] = []

        class FakeConn:
            def status(self):
                return types.SimpleNamespace(connected=True)

            def _api(self, method, path, params):
                seen.append(dict(params))
                start = params["start"]
                # 100 fresh candles per call, newest-first window.
                return {"candles": [
                    {"start": start + i * 3600, "open": 100.0,
                     "high": 101.0, "low": 99.0, "close": 100.5,
                     "volume": 5.0}
                    for i in range(100)]}

        os.environ["NM_TA_COINBASE_PAGE_CANDLES"] = "100"
        try:
            df = fd.fetch_coinbase("BTC-USD", "1h", 250,
                                   connector=FakeConn())
        finally:
            os.environ.pop("NM_TA_COINBASE_PAGE_CANDLES", None)
        self.assertEqual(len(seen), 3)  # 100 + 100 + 50
        first = seen[0]
        self.assertEqual((first["end"] - first["start"]) // 3600, 100)
        self.assertEqual(len(df), 250)

    def test_evidence_max_chars_env_unlimited_by_default(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "evidence.json")
            os.environ.pop("NM_TA_EVIDENCE_MAX_CHARS", None)
            store = ev.EvidenceStore(path)
            long_setup = "s" * 500
            rec = store.record(long_setup, "1h", result="win")
            self.assertIsNotNone(rec)
            self.assertEqual(len(rec.setup), 500)
            os.environ["NM_TA_EVIDENCE_MAX_CHARS"] = "10"
            try:
                rec2 = store.record("t" * 500, "1h", result="win")
                self.assertEqual(len(rec2.setup), 10)
            finally:
                os.environ.pop("NM_TA_EVIDENCE_MAX_CHARS", None)


class ToolRegistrationTests(unittest.TestCase):
    def test_register_adds_all_seven_ta_tools(self):
        seen: dict[str, dict] = {}

        class FakeRegistry:
            context = _ctx()

            def register(self, name, **kw):
                def deco(fn):
                    seen[name] = {"fn": fn, **kw}
                    return fn
                return deco

        ta_tools.register(FakeRegistry())
        for name in ("ta_backtest", "ta_indicators", "ta_risk",
                     "ta_lessons", "ta_meta", "ta_evidence", "ta_status"):
            self.assertIn(name, seen)
            self.assertTrue(seen[name]["description"])
            self.assertTrue(seen[name]["parameters"])

    def test_status_probe_false_is_offline_safe(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                out = ta_tools.ta_status(_ctx(), probe=False)
                self.assertTrue(out["ok"])
                self.assertEqual(out["feeds"]["kraken"]["status"],
                                 "not probed")
                self.assertTrue(out["live_gates"]["live_inert"])
                self.assertIn("LIVE INERT", out["rendered"])
                self.assertIn("NM_TA_MAX_BARS", out["caps"])


class ChatSurfaceTests(unittest.TestCase):
    def test_trade_ta_verbs_without_desk(self):
        """The /trade TA verbs must not need the Exness vault/desk."""
        import tempfile

        from nomorals.finance.commands import _trade_ta

        with tempfile.TemporaryDirectory() as tmp:
            with _Env(self, tmp):
                ctx = _ctx()
                self.assertIn("DO NOT TRADE",
                              _trade_ta("lessons", ["XAUUSD", "1h"], ctx))
                self.assertIn("Kelly",
                              _trade_ta("risk", ["kelly", "0.55", "1.8"],
                                        ctx))
                self.assertIn("lessons",
                              _trade_ta("lessons", ["list"], ctx))
                self.assertIn("evidence",
                              _trade_ta("evidence", ["monitor"], ctx))
                self.assertIn("meta gate",
                              _trade_ta("meta", ["status"], ctx))
                self.assertIn("needs a symbol",
                              _trade_ta("lessons", [], ctx))


if __name__ == "__main__":
    unittest.main()
