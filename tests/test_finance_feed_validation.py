"""Wave 14J: MT5/signal feed validation — absurd spread quarantines
one symbol, never kills engine start (screenshot banner regression).

Fake frames only; no network, credentials or terminal.
"""
from __future__ import annotations

import math

import pytest

from nomorals.finance.feed_validation import (
    REASON_ABSURD_SPREAD,
    REASON_EMPTY,
    REASON_FUTURE,
    REASON_INVERTED,
    REASON_JUMP,
    REASON_NAN,
    REASON_STALE,
    FeedPolicy,
    SignalFeedEngine,
    qa_self_check,
    validate_frame,
)

NOW = 1_800_000_000.0


def engine(**policy_kw):
    learned = []
    eng = SignalFeedEngine(
        FeedPolicy(**policy_kw),
        recorder=lambda a, s, **kw: learned.append((a, s, kw)),
        clock=lambda: NOW)
    return eng, learned


def gold_candles(spread_points, close=2650.0, t=NOW):
    return [{"time": t, "open": close, "high": close + 1,
             "low": close - 1, "close": close,
             "spread": spread_points}]


def tick(bid, ask, t=NOW):
    return [{"time": t, "bid": bid, "ask": ask}]


# -- the screenshot regression --------------------------------------

def test_absurd_spread_dataframe_degrades_start_not_kills_it():
    eng, learned = engine()
    report = eng.start(
        ["XAUUSD", "EURUSD", "GBPUSD"],
        frames={"XAUUSD": gold_candles(9_000_000),   # absurd points
                "EURUSD": tick(1.0850, 1.0851),
                "GBPUSD": tick(1.2700, 1.2702)},
        now=NOW)
    assert report["started"] is True
    assert report["degraded"] is True
    assert report["quarantined"] == ["XAUUSD"]
    assert report["active"] == ["EURUSD", "GBPUSD"]
    plain = report["symbols"]["XAUUSD"]["plain"]
    assert "spread is absurd" in plain and "bps" in plain
    assert "FAILED to start" not in report["rendered"]
    assert "DEGRADED" in report["rendered"]
    assert "quarantined XAUUSD" in report["rendered"]
    assert "self-provision" in report["rendered"]
    assert "force-include" in report["rendered"]
    # Learning: quarantine = failure, degraded start != success.
    assert ("feed_quarantine", False) in [(a, s) for a, s, _ in learned]
    assert ("feed_engine_start", False) in [(a, s) for a, s, _ in learned]


def test_all_symbols_bad_still_starts_degraded_honest():
    eng, _ = engine()
    report = eng.start(["XAUUSD"], frames={"XAUUSD": []}, now=NOW)
    assert report["started"] and report["degraded"]
    assert report["active"] == [] and report["quarantined"] == ["XAUUSD"]


def test_provider_exception_quarantines_only_that_symbol():
    eng, _ = engine()

    def provider(sym):
        if sym == "XAUUSD":
            raise RuntimeError("worker died")
        return tick(1.0850, 1.0851)

    report = eng.start(["XAUUSD", "EURUSD"], provider=provider, now=NOW)
    assert report["started"] and report["active"] == ["EURUSD"]
    assert report["symbols"]["XAUUSD"]["reason"] == "feed_error"
    assert "worker died" in report["symbols"]["XAUUSD"]["plain"]


# -- each validation class ------------------------------------------

@pytest.mark.parametrize("frame,reason", [
    (tick(2650.0, 2649.0), REASON_INVERTED),          # bid > ask
    (tick(float("nan"), 2650.3), REASON_NAN),
    (tick(2650.0, float("inf")), REASON_NAN),
    ([{"time": NOW, "bid": "garbage", "ask": 1.0}], REASON_NAN),
    (tick(0.0, 0.1), "nonpositive_price"),
    (tick(2650.0, 2650.3, t=NOW - 10_000), REASON_STALE),
    (tick(2650.0, 2650.3, t=NOW + 10_000), REASON_FUTURE),
    ([], REASON_EMPTY),
    (None, REASON_EMPTY),
    ("not a frame", "garbled_frame"),
    (gold_candles(30, close=2650.0)[:1] and
     [{"time": NOW, "open": 1, "high": 0.5, "low": 2.0,
       "close": 1.0, "spread": 1}], REASON_INVERTED),  # high < low
])
def test_each_garbage_class_quarantines_with_plain_reason(frame, reason):
    eng, _ = engine()
    out = eng.ingest("XAUUSD", frame, now=NOW)
    assert out["ok"] is False and out["included"] is False
    assert out["result"]["reason"] == reason
    assert out["plain"] and out["hints"]  # self-provision path


def test_normal_mt5_candle_spread_points_is_sane():
    # 30 points on XAUUSD (point 0.01) = 0.30 spread on 2650.
    result = validate_frame("XAUUSD", gold_candles(30),
                            FeedPolicy(), now=NOW)
    assert result.ok and result.spread_bps == pytest.approx(1.13, abs=0.1)


def test_column_dict_and_dataframe_like_frames():
    cols = {"time": [NOW], "bid": [2650.0], "ask": [2650.3]}
    assert validate_frame("XAUUSD", cols, FeedPolicy(), now=NOW).ok

    class FakeDF:
        def to_dict(self, orient):
            assert orient == "records"
            return gold_candles(9_000_000)

    result = validate_frame("XAUUSD", FakeDF(), FeedPolicy(), now=NOW)
    assert not result.ok and result.reason == REASON_ABSURD_SPREAD


def test_absurd_price_jump_quarantines():
    eng, _ = engine()
    assert eng.ingest("XAUUSD", tick(2650.0, 2650.3), now=NOW)["ok"]
    out = eng.ingest("XAUUSD", tick(1200.0, 1200.3), now=NOW + 5)
    assert out["result"]["reason"] == REASON_JUMP
    assert out["included"] is False


def test_stable_new_level_recovers_after_jump():
    eng, _ = engine(recover_streak=2)
    eng.ingest("XAUUSD", tick(2650.0, 2650.3), now=NOW)
    eng.ingest("XAUUSD", tick(2900.0, 2900.3), now=NOW + 5)   # gap
    out = eng.ingest("XAUUSD", tick(2900.5, 2900.8), now=NOW + 10)
    assert out["transition"] == "recovered_level_shift"
    assert out["included"] is True


# -- hysteresis / flap / recovery ------------------------------------

def test_recovery_needs_streak_inside_hysteresis_band():
    eng, learned = engine(recover_streak=3, max_spread_bps=100.0)
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW)
    # 90 bps: under quarantine cap, outside 0.8 recovery band.
    wide = tick(2650.0, 2650.0 * 1.009)
    for i in range(3):
        out = eng.ingest("XAUUSD", wide, now=NOW + 5 + i)
        assert out["included"] is False
    sane = tick(2650.0, 2650.3)
    eng.ingest("XAUUSD", sane, now=NOW + 10)
    eng.ingest("XAUUSD", sane, now=NOW + 11)
    assert eng.status(now=NOW + 11)["quarantined"] == ["XAUUSD"]
    out = eng.ingest("XAUUSD", sane, now=NOW + 12)
    assert out["transition"] == "recovered"
    assert ("feed_recovery", True) in [(a, s) for a, s, _ in learned]


def test_bad_frame_resets_recovery_streak_and_flap_raises_bar():
    eng, _ = engine(recover_streak=2, flap_window_s=60.0)
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW)
    sane = tick(2650.0, 2650.3)
    eng.ingest("XAUUSD", sane, now=NOW + 1)
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW + 2)
    eng.ingest("XAUUSD", sane, now=NOW + 3)
    assert eng.status(now=NOW + 3)["quarantined"] == ["XAUUSD"]
    eng.ingest("XAUUSD", sane, now=NOW + 4)          # recovered
    assert eng.status(now=NOW + 4)["active"] == ["XAUUSD"]
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW + 5)  # flap
    st = eng.status(now=NOW + 5)["symbols"]["XAUUSD"]
    assert st["flaps"] == 1 and st["required_streak"] == 4


# -- owner override ---------------------------------------------------

def test_owner_force_include_recorded_and_release():
    eng, learned = engine()
    eng.start(["XAUUSD"], frames={"XAUUSD": gold_candles(9_000_000)},
              now=NOW)
    out = eng.force_include("XAUUSD", by="Stephanie",
                            reason="trade the news spread", now=NOW + 1)
    assert out["status"] == "force_included"
    status = eng.status(now=NOW + 1)
    assert status["included"] == ["XAUUSD"] and not status["degraded"]
    assert status["symbols"]["XAUUSD"]["override"]["by"] == "Stephanie"
    assert any(e["event"] == "owner_override"
               for e in status["symbols"]["XAUUSD"]["history"])
    # Validation keeps reporting honestly while overridden.
    bad = eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW + 2)
    assert bad["ok"] is False and bad["included"] is True
    assert bad["transition"] == "override_holds"
    # True label: permission slice, never a data success.
    assert any(a == "feed_owner_override" and not s
               and kw.get("status") == "permission"
               for a, s, kw in learned)
    released = eng.release_override("XAUUSD", now=NOW + 3)
    assert released["status"] == "quarantined"


def test_override_ttl_expires_back_to_quarantine():
    eng, _ = engine()
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW)
    eng.force_include("XAUUSD", ttl_s=10, now=NOW)
    assert eng.status(now=NOW + 5)["force_included"] == ["XAUUSD"]
    assert eng.status(now=NOW + 11)["quarantined"] == ["XAUUSD"]


def test_owner_can_disable_checks_and_override_per_symbol():
    # 0 = check disabled (owner sovereignty over thresholds).
    eng, _ = engine(max_spread_bps=0, max_age_s=0)
    out = eng.ingest("XAUUSD", tick(2650.0, 3000.0, t=NOW - 99999),
                     now=NOW)
    assert out["ok"] is True
    policy = FeedPolicy(symbol_overrides={
        "XAUUSD": {"max_spread_bps": 5.0, "point_size": 0.001}})
    # 30 points * 0.001 = 0.03 -> sane even under the tight cap.
    assert validate_frame("XAUUSD", gold_candles(30), policy,
                          now=NOW).ok


# -- retry / persistence / wiring -------------------------------------

def test_retry_backoff_and_self_provision_retry():
    eng, _ = engine(retry_base_s=5.0, recover_streak=1)
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW)
    assert eng.retry_due(now=NOW + 1) == []
    assert eng.retry_due(now=NOW + 6) == ["XAUUSD"]
    out = eng.retry("XAUUSD", frame=tick(2650.0, 2650.3), now=NOW + 6)
    assert out["transition"] == "recovered"


def test_state_persists_quarantine_and_override(tmp_path):
    path = tmp_path / "feed.json"
    eng = SignalFeedEngine(FeedPolicy(), state_path=path,
                           recorder=lambda *a, **k: None,
                           clock=lambda: NOW)
    eng.ingest("XAUUSD", gold_candles(9_000_000), now=NOW)
    eng.force_include("XAUUSD", by="owner", reason="mine", now=NOW)
    again = SignalFeedEngine(FeedPolicy(), state_path=path,
                             recorder=lambda *a, **k: None,
                             clock=lambda: NOW)
    status = again.status(now=NOW)
    assert status["force_included"] == ["XAUUSD"]
    assert status["symbols"]["XAUUSD"]["override"]["reason"] == "mine"


def test_mt5_bridge_start_signal_engine_degraded_not_failed():
    from nomorals.connectors.mt5_bridge import MT5BridgeConnector

    eng, _ = engine()
    bridge = MT5BridgeConnector(feed_engine=eng)
    # Construction/start never raise even with no terminal present.
    report = bridge.start_signal_engine(
        ["XAUUSD", "EURUSD"],
        frames={"XAUUSD": gold_candles(9_000_000),
                "EURUSD": tick(1.0850, 1.0851)})
    assert report["started"] and report["degraded"]
    assert report["quarantined"] == ["XAUUSD"]
    assert "rung_available" in report  # honest about the terminal
    assert bridge.feed_status()["quarantined"] == ["XAUUSD"]
    forced = bridge.force_include_symbol("XAUUSD", reason="owner call")
    assert forced["status"] == "force_included"


def test_department_registry_and_health_carry_feed():
    from nomorals.finance import department

    assert department.SPECIALISTS["feed_validation"]["module"] == \
        "nomorals.finance.feed_validation"
    health = department.health()
    assert "feed_validation" in health["specialists"]
    assert "quarantined" in health["feed"]


def test_qa_self_check_and_stale_true_label():
    assert qa_self_check()["ok"] is True
    eng, learned = engine()
    eng.ingest("XAUUSD", tick(2650.0, 2650.3, t=NOW - 10_000), now=NOW)
    assert any(a == "feed_quarantine" and not s
               and kw.get("status") == "stale"
               for a, s, kw in learned)
    assert not math.isnan(NOW)  # sanity: fixed clock, no wall time


# -- root-cause units: points are not price (Stephanie correction) --

def test_reproduce_absurd_spread_was_points_treated_as_price():
    """The bug class: MT5 spread=30 POINTS read as 30.00 price."""
    from nomorals.finance.feed_validation import normalize_mt5_quote

    frame = gold_candles(30)  # sane XAUUSD worker dataframe
    naive_bps = 30.0 / 2650.0 * 10_000          # points-as-price
    assert naive_bps > 100.0                    # -> "spread absurd"
    quote = normalize_mt5_quote("XAUUSD", frame, now=NOW)
    assert quote["ok"] is True
    assert quote["point_size"] == 0.01
    assert quote["spread_points"] == 30
    assert quote["spread_price"] == pytest.approx(0.30)
    assert quote["spread_bps"] == pytest.approx(1.13, abs=0.1)
    assert quote["ask"] - quote["bid"] == pytest.approx(0.30)


def test_spec_digits_and_point_override_units():
    from nomorals.finance.feed_validation import normalize_mt5_quote

    # Broker spec wins over defaults: digits=3 -> point 0.001.
    quote = normalize_mt5_quote("XAUUSD", gold_candles(300),
                                spec={"digits": 3}, now=NOW)
    assert quote["ok"] and quote["spread_price"] == pytest.approx(0.30)
    quote = normalize_mt5_quote("XAUUSD", gold_candles(30),
                                spec={"point": 0.01}, now=NOW)
    assert quote["ok"] and quote["spread_bps"] < 2.0
    # Genuinely absurd AFTER correct conversion is labelled plainly
    # (honest surfacing alongside GoldenSwing's root fix, not a
    # quarantine-as-fix remedy).
    bad = normalize_mt5_quote("XAUUSD", gold_candles(9_000_000), now=NOW)
    assert bad["ok"] is False and bad["reason"] == REASON_ABSURD_SPREAD
    assert "spread is absurd" in bad["plain"]


def test_sane_xauusd_quote_passes_trading_friction_path():
    """Trading path works: execution friction gate sees 0.30, not 30."""
    from nomorals.agents.execution import _spread_from_quote
    from nomorals.connectors.mt5_bridge import MT5BridgeConnector

    bridge = MT5BridgeConnector(feed_engine=engine()[0])
    quote = bridge.normalize_worker_frame("XAUUSD", gold_candles(30), now=NOW)
    assert quote["ok"] is True
    spread = _spread_from_quote(quote)
    assert spread == pytest.approx(0.30)
    stop_distance = 10.0  # typical gold stop
    assert spread / stop_distance < 0.10  # friction gate passes
    # And the engine starts with this symbol ACTIVE, not quarantined.
    report = bridge.start_signal_engine(
        ["XAUUSD"], frames={"XAUUSD": gold_candles(30)})
    assert report["started"] and not report["degraded"]
    assert report["active"] == ["XAUUSD"]
