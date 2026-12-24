"""Golden Swing Focus 1: demo<->live chat switch + structured demo detection.

All verification uses fakes / simulated feeds — never a real broker, never
real money, never real credentials.

Probes:
  (i)   demo is the default on a fresh state
  (ii)  a chat flip to live without confirmation is refused
  (iii) a chat flip to live WITH the confirmation works and the mode
        persists across a rebuild
  (iv)  a live account whose server/label contains "Demo" is NOT demo
  (v)   a real demo account still gets the demo exemption
  (vi)  no order can cross modes (paper never routes live, live never
        routes demo)
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nomorals.finance.commands import control_trade
from nomorals.finance.trading_desk import DeskError, TradingDesk
from nomorals.finance.trading_mode import (
    LIVE_PHRASE,
    TradingModeStore,
)


class _FakeRegistry:
    def __init__(self, context=None):
        self.tools = {}
        self.context = context

    def register(self, name, **kwargs):
        def _wrap(fn):
            self.tools[name] = (fn, kwargs)
            return fn

        return _wrap


def _finance_trade_fn():
    from nomorals.finance.tools import register
    registry = _FakeRegistry(context=SimpleNamespace())
    register(registry)
    fn, _spec = registry.tools["finance_trade"]
    return fn


finance_trade = _finance_trade_fn()

NOW = 1_700_000_000.0
PHRASE = "I understand the risks"


# ── fakes ────────────────────────────────────────────────────────────

class _FakeConnector:
    """Offline Exness stand-in. ``details`` is the raw account-details
    payload — the structured shape the real API returns."""

    def __init__(self, details: dict | None = None,
                 account_id: str = "EX123"):
        self.details = (details if details is not None
                        else {"settings": {"trade_mode": "demo"}})
        self._account_id = account_id
        self.open_calls: list[dict[str, Any]] = []
        self.close_calls: list[dict[str, Any]] = []

    def account_id(self) -> str:
        return self._account_id

    def get_snapshot(self):
        return {"account_state": {"balance": 10_000.0, "equity": 10_000.0,
                                  "currency": "USD"},
                "positions": [], "orders": []}

    def get_account_details(self):
        return self.details

    def get_candles(self, instrument, timeframe="H1", **kw):
        count = kw.get("count", 200)
        return [{"close": 2650.0 + i * 0.1} for i in range(count)]

    def get_instrument_condition(self, instrument):
        return {"point_digits": 2, "contract_size": 100.0,
                "quote_currency": "USD", "volume_min": 0.01,
                "volume_max": 100.0, "volume_step": 0.01}

    def open_position(self, *a, **kw):
        self.open_calls.append({"args": a, **kw})
        return {"position_id": "ex_1", "price": 2650.0}

    def close_position(self, position_id, **kw):
        self.close_calls.append({"position_id": position_id, **kw})
        return {"closed": True}


def _settings(tmp_path: Path, *, live_enabled: bool = False,
              mode: str = "paper", mode_source: str = "file") -> Any:
    trading = SimpleNamespace(live_enabled=live_enabled, mode=mode,
                              mode_source=mode_source)
    return SimpleNamespace(home_path=str(tmp_path), trading=trading)


def _ctx(tmp_path: Path, connector: _FakeConnector, **settings_kw: Any) -> Any:
    return SimpleNamespace(settings=_settings(tmp_path, **settings_kw),
                            exness=connector, db=None)


def _desk(tmp_path: Path, connector: _FakeConnector, mode: str,
          name: str = "d") -> TradingDesk:
    return TradingDesk(connector, mode=mode,
                       journal_path=tmp_path / f"{name}.jsonl",
                       state_path=tmp_path / f"{name}.json",
                       now=lambda: NOW)


# ── (a) structured demo detection ────────────────────────────────────

def test_demo_detection_structured_demo(tmp_path):
    desk = _desk(tmp_path, _FakeConnector(), "live")
    assert desk._is_demo_account() is True


def test_demo_detection_structured_real(tmp_path):
    conn = _FakeConnector({"settings": {"trade_mode": "real"}})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is False


def test_demo_detection_flat_trade_mode(tmp_path):
    # The field is also accepted flat at the top level.
    conn = _FakeConnector({"trade_mode": "demo", "currency": "USD"})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is True
    conn = _FakeConnector({"trade_mode": "real"})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is False


def test_demo_detection_boolean_flag(tmp_path):
    conn = _FakeConnector({"is_demo": True})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is True
    conn = _FakeConnector({"demo": False})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is False


@pytest.mark.parametrize("details", [
    # (iv) a LIVE account whose server/label contains "Demo" is NOT demo.
    {"settings": {"trade_mode": "real"}, "server": "Exness-Demo2"},
    {"settings": {"trade_mode": "real"}, "label": "My Demo account"},
    {"settings": {"trade_mode": "real"}, "nickname": "demo king"},
    {"settings": {"trade_mode": "real"},
     "account": "demo trading account"},
    {"settings": {"trade_mode": "REAL"}, "server": "Exness-Demo"},
    # Unknown/absent field = NOT demo (fail closed).
    {"settings": {"currency": "USD"}},
    {"settings": {}},
    {},
    {"trade_mode": "something-else"},
    {"trade_mode": "demoo"},
])
def test_demo_detection_never_substring(tmp_path, details):
    # ...except the one exact-value case, which IS demo.
    conn = _FakeConnector(details)
    assert _desk(tmp_path, conn, "live")._is_demo_account() is False


def test_demo_detection_trailing_space_is_demo(tmp_path):
    # Whitespace around the exact value is tolerated, not a substring.
    conn = _FakeConnector({"settings": {"trade_mode": " demo "}})
    assert _desk(tmp_path, conn, "live")._is_demo_account() is True


def test_demo_detection_details_down_is_not_demo(tmp_path):
    class _Down(_FakeConnector):
        def get_account_details(self):
            raise RuntimeError("details down")

    assert _desk(tmp_path, _Down(), "live")._is_demo_account() is False


def test_account_info_unknown_when_details_unreadable(tmp_path):
    class _Down(_FakeConnector):
        def get_account_details(self):
            raise RuntimeError("details down")

    info = _desk(tmp_path, _Down(), "live").account_info()
    assert info["kind"] == "unknown"
    assert info["demo"] is None
    assert info["account_id"] == "EX123"


def test_account_info_demo_and_real(tmp_path):
    demo = _desk(tmp_path, _FakeConnector(), "live").account_info()
    assert demo == {"account_id": "EX123", "demo": True,
                    "kind": "demo", "mode": "live"}
    real = _desk(tmp_path,
                 _FakeConnector({"settings": {"trade_mode": "real"},
                                 "server": "Exness-Demo2"}),
                 "live").account_info()
    assert real["kind"] == "real" and real["demo"] is False


# ── (v) the demo exemption still works, live still locked ────────────

def test_live_open_refused_for_real_account_while_locked(tmp_path):
    # (iv) at the gate: a "Demo"-labelled live account gets no exemption.
    conn = _FakeConnector({"settings": {"trade_mode": "real"},
                           "server": "Exness-Demo2"})
    desk = _desk(tmp_path, conn, "live")
    with pytest.raises(DeskError, match="locked"):
        desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0)
    assert conn.open_calls == []


def test_demo_account_exempt_from_unlock_but_not_confirmation(tmp_path):
    # (v) a verified demo account: unlock returns the demo note, and a
    # live open still needs its per-order confirmation at the connector.
    conn = _FakeConnector()
    desk = _desk(tmp_path, conn, "live")
    assert desk.unlock_live(PHRASE) == {
        "ok": True, "mode": "demo",
        "note": "demo account — confirmation gates still apply, "
                "no unlock needed"}
    assert desk.policy.live_unlocked is False
    out = desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                         take_profit=2700.0, confirmed=True)
    assert out["ok"] is True
    assert len(conn.open_calls) == 1
    assert conn.open_calls[0]["confirmed"] is True


def test_real_account_unlock_needs_phrase_then_opens(tmp_path):
    conn = _FakeConnector({"settings": {"trade_mode": "real"}})
    desk = _desk(tmp_path, conn, "live")
    with pytest.raises(DeskError, match="I understand the risks"):
        desk.unlock_live("nope")
    assert desk.unlock_live(PHRASE)["mode"] == "live"
    assert desk.policy.live_unlocked is True
    desk.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                   take_profit=2700.0, confirmed=True)
    assert len(conn.open_calls) == 1


# ── (b) the persistent mode store ────────────────────────────────────

def test_store_defaults_to_demo_on_fresh_state(tmp_path):
    # (i) demo is the default on a fresh state.
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"
    assert TradingModeStore(_settings(tmp_path)).desk_mode() == "paper"


def test_store_survives_rebuild(tmp_path):
    settings = _settings(tmp_path)
    TradingModeStore(settings).write("live", by="test")
    # A fresh store instance (a restart) reads the same mode.
    assert TradingModeStore(settings).read() == "live"
    assert TradingModeStore(settings).desk_mode() == "live"


def test_store_corrupt_or_unknown_state_is_demo(tmp_path):
    path = Path(tmp_path) / "finance" / "trading_mode.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"
    path.write_text(json.dumps({"mode": "bogus"}), encoding="utf-8")
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"


def test_store_rejects_unknown_mode(tmp_path):
    with pytest.raises(ValueError, match="demo\\|live"):
        TradingModeStore(_settings(tmp_path)).write("paper")


def test_store_config_source_reads_settings(tmp_path):
    settings = _settings(tmp_path, mode="live", mode_source="config")
    store = TradingModeStore(settings)
    assert store.source == "config"
    assert store.read() == "live"
    assert store.desk_mode() == "live"
    with pytest.raises(RuntimeError, match="config-managed"):
        store.write("demo")
    settings2 = _settings(tmp_path, mode="paper", mode_source="config")
    assert TradingModeStore(settings2).read() == "demo"


def test_store_env_source_falls_back_to_file(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_TRADING_MODE_SOURCE", "bogus")
    assert TradingModeStore(_settings(tmp_path)).source == "file"
    monkeypatch.setenv("NM_TRADING_MODE_SOURCE", "config")
    settings = _settings(tmp_path, mode="live")
    # Settings wins over env when it names a source explicitly.
    assert TradingModeStore(settings).source == "file"


# ── (c) the chat flip ────────────────────────────────────────────────

def test_chat_flip_to_live_without_confirmation_refused(tmp_path):
    # (ii) no phrase, no flip — and the refusal names the exact step.
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = control_trade("mode live", ctx)
    assert "NOT FLIPPED" in out
    assert PHRASE in out
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"
    out = control_trade("live", ctx)
    assert "NOT FLIPPED" in out
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"
    out = control_trade('mode live "wrong phrase"', ctx)
    assert "NOT FLIPPED" in out
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"


def test_chat_flip_to_live_with_phrase_works_and_persists(tmp_path):
    # (iii) demo account + phrase: flips, and the flip survives a rebuild.
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = control_trade(f'mode live "{PHRASE}"', ctx)
    assert "mode is now LIVE" in out
    assert "DEMO account" in out
    # Persistence across a rebuild (a fresh store + a fresh desk).
    assert TradingModeStore(_settings(tmp_path)).read() == "live"
    from nomorals.finance.commands import _trade_desk
    assert _trade_desk(ctx).mode == "live"
    # The flip is journaled.
    assert any(e.get("event") == "mode_flip"
               for e in _trade_desk(ctx).journal(limit=100))
    # Shorthand works the same way for the flip back — no phrase needed.
    out = control_trade("demo", ctx)
    assert "mode is now demo" in out
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"


def test_chat_flip_to_live_refused_when_live_disabled_real_account(tmp_path):
    # Real account + live_enabled off: refused even WITH the phrase,
    # naming the config step still needed.
    conn = _FakeConnector({"settings": {"trade_mode": "real"}})
    ctx = _ctx(tmp_path, conn, live_enabled=False)
    out = control_trade(f'mode live "{PHRASE}"', ctx)
    assert "NOT FLIPPED" in out
    assert "NM_TRADING_ALLOW_LIVE=1" in out
    assert TradingModeStore(_settings(tmp_path)).read() == "demo"


def test_chat_flip_to_live_real_account_with_live_enabled(tmp_path):
    conn = _FakeConnector({"settings": {"trade_mode": "real"}})
    ctx = _ctx(tmp_path, conn, live_enabled=True)
    out = control_trade(f'mode live "{PHRASE}"', ctx)
    assert "mode is now LIVE" in out
    assert "REAL account" in out
    assert TradingModeStore(_settings(tmp_path)).read() == "live"
    # The flip unlocked the desk too (the phrase did real work).
    from nomorals.finance.commands import _trade_desk
    assert _trade_desk(ctx).policy.live_unlocked is True


def test_chat_flip_refused_when_mode_is_config_managed(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn, mode="paper", mode_source="config")
    out = control_trade("mode live", ctx)
    assert "config-managed" in out
    assert "NM_TRADING_MODE" in out


def test_chat_flip_to_demo_always_works(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    control_trade(f'mode live "{PHRASE}"', ctx)
    assert TradingModeStore(_settings(tmp_path)).read() == "live"
    out = control_trade("mode demo", ctx)
    assert "mode is now demo" in out
    # Already-demo is a no-op answer, not an error.
    out = control_trade("mode demo", ctx)
    assert "already in demo mode" in out


def test_trade_mode_card_and_bare_card_show_mode(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    card = control_trade("mode", ctx)
    assert "trading mode: demo" in card
    assert "EX123" in card
    assert "DEMO account" in card
    bare = control_trade("", ctx)
    assert "mode: demo" in bare
    assert "EX123" in bare


# ── (vi) no order can cross modes ────────────────────────────────────

def test_desk_modes_never_cross(tmp_path):
    conn = _FakeConnector()
    paper = _desk(tmp_path, conn, "paper", "p")
    paper.paper_open("XAUUSD", "buy", 0.01, entry=2650.0,
                     stop_loss=2600.0, take_profit=2700.0)
    assert conn.open_calls == []
    with pytest.raises(DeskError, match="paper mode"):
        paper.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0)
    live = _desk(tmp_path, conn, "live", "l")
    with pytest.raises(DeskError, match="live mode"):
        live.paper_open("XAUUSD", "buy", 0.01, entry=2650.0,
                        stop_loss=2600.0)
    live.live_open("XAUUSD", "buy", 0.01, stop_loss=2600.0,
                   take_profit=2700.0, confirmed=True)
    assert len(conn.open_calls) == 1


def test_chat_open_never_routes_live_in_demo_mode(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = control_trade("open XAUUSD buy 0.5 --sl 2600 --tp 2700", ctx)
    assert out.startswith("paper opened:")
    assert "mode: demo" in out
    assert conn.open_calls == []


def test_chat_open_in_live_mode_needs_confirm(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    control_trade(f'mode live "{PHRASE}"', ctx)
    out = control_trade("open XAUUSD buy 0.5 --sl 2600 --tp 2700", ctx)
    assert "NOT PLACED" in out
    assert "--confirm" in out
    assert conn.open_calls == []
    out = control_trade(
        "open XAUUSD buy 0.5 --sl 2600 --tp 2700 --confirm", ctx)
    assert out.startswith("LIVE opened:")
    assert "mode: live" in out
    assert "REAL" not in out  # the account is demo, honestly labelled
    assert "DEMO account" in out
    assert len(conn.open_calls) == 1
    assert conn.open_calls[0]["confirmed"] is True


def test_chat_close_routes_by_mode(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = control_trade("open XAUUSD buy 0.5 --sl 2600 --tp 2700", ctx)
    pid = out.split()[2]
    out = control_trade(f"close {pid}", ctx)
    assert out.startswith("closed ")
    assert "mode: demo" in out
    assert conn.close_calls == []
    # Live close without --confirm is refused, with it it routes live.
    control_trade(f'mode live "{PHRASE}"', ctx)
    out = control_trade("close ex_9", ctx)
    assert "NOT PLACED" in out
    assert conn.close_calls == []
    out = control_trade("close ex_9 --confirm", ctx)
    assert out.startswith("live closed ex_9")
    assert len(conn.close_calls) == 1


def test_chat_positions_route_by_mode(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = control_trade("positions", ctx)
    assert out.startswith("no open paper positions.")
    control_trade("open XAUUSD buy 0.5 --sl 2600 --tp 2700", ctx)
    out = control_trade("positions", ctx)
    assert out.startswith("paper positions:")
    assert "mode: demo" in out
    control_trade(f'mode live "{PHRASE}"', ctx)
    out = control_trade("positions", ctx)
    assert out.startswith("no open live positions.")
    assert "mode: live" in out


def test_journal_lines_carry_mode_and_account(tmp_path):
    conn = _FakeConnector()
    desk = _desk(tmp_path, conn, "paper")
    desk.paper_open("XAUUSD", "buy", 0.01, entry=2650.0,
                    stop_loss=2600.0, take_profit=2700.0)
    recs = desk.journal(limit=100)
    assert recs
    assert all(r.get("mode") == "paper" for r in recs)
    assert all(r.get("account_id") == "EX123" for r in recs)


# ── finance_trade follows the same state ─────────────────────────────

def test_finance_trade_mode_action(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = finance_trade(ctx, action="mode")
    assert out["ok"] is True
    assert out["mode"] == "demo"
    assert out["desk_mode"] == "paper"
    assert out["account_kind"] == "demo"
    assert out["account_id"] == "EX123"


def test_finance_trade_open_routes_by_mode(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = finance_trade(ctx, action="open", instrument="XAUUSD",
                        side="buy", volume=0.5, entry=2650.0,
                        stop_loss=2600.0, take_profit=2700.0)
    assert out["ok"] is True
    assert out["mode"] == "demo"
    assert out["position_id"].startswith("px_")
    assert conn.open_calls == []
    control_trade(f'mode live "{PHRASE}"', ctx)
    out = finance_trade(ctx, action="open", instrument="XAUUSD",
                        side="buy", volume=0.5, entry=2650.0,
                        stop_loss=2600.0, take_profit=2700.0)
    assert out["ok"] is False
    assert "confirmed=True" in out["error"]
    assert conn.open_calls == []
    out = finance_trade(ctx, action="open", instrument="XAUUSD",
                        side="buy", volume=0.5, entry=2650.0,
                        stop_loss=2600.0, take_profit=2700.0,
                        confirmed=True)
    assert out["ok"] is True
    assert out["mode"] == "live"
    assert out["position_id"] == "ex_1"
    assert len(conn.open_calls) == 1


def test_finance_trade_stats_carries_mode_and_account(tmp_path):
    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    out = finance_trade(ctx, action="stats")
    assert out["ok"] is True
    assert out["mode"] == "demo"
    assert out["account_id"] == "EX123"
    assert out["account_kind"] == "demo"
    assert "trading desk — paper" in out["text"]
    assert "EX123" in out["text"]


# ── nm trade exness render ───────────────────────────────────────────

def test_render_exness_open_shows_mode_account_and_kind():
    from nomorals.cmdline.commands.trade import _render_exness

    live = _render_exness("open", {
        "mode": "live", "account_id": "EX123", "account_kind": "real",
        "position_id": "ex_1", "side": "buy", "volume": 0.1,
        "instrument": "XAUUSD", "entry": 2650.0})
    assert "mode=live" in live
    assert "EX123" in live
    assert "REAL account" in live
    paper = _render_exness("open", {
        "mode": "paper", "account_id": "EX123", "account_kind": "demo",
        "position_id": "px_1", "side": "buy", "volume": 0.1,
        "instrument": "XAUUSD", "entry": 2650.0})
    assert "mode=paper" in paper
    assert "DEMO account" in paper
    # A live open whose id lives inside the connector response.
    nested = _render_exness("open", {
        "mode": "live", "account_id": "EX123", "account_kind": "demo",
        "side": "buy", "volume": 0.1, "instrument": "XAUUSD",
        "response": {"operation_id": "op_9", "price": 2651.5}})
    assert "op_9" in nested and "2651.5" in nested
    # No account identity at all: renders exactly as before.
    assert _render_exness("open", {
        "position_id": "px_1", "side": "buy", "volume": 0.1,
        "instrument": "XAUUSD", "entry": 2650.0}) == (
        "opened px_1 buy 0.1 XAUUSD @ 2650.0")


def test_render_exness_snapshot_stats_and_close_show_marker():
    from nomorals.cmdline.commands.trade import _render_exness

    snap = _render_exness("snapshot", {
        "mode": "live", "account_id": "EX123", "account_kind": "demo",
        "balance": 10000.0, "equity": 10000.0, "currency": "USD",
        "positions": []})
    assert "0 open position(s)" in snap
    assert "mode=live" in snap and "DEMO account" in snap
    stats = _render_exness("stats", {
        "total_trades": 2, "win_rate": 0.5, "realized_pnl": 3.0,
        "daily_pnl": None, "mode": "paper",
        "account_id": "EX123", "account_kind": "demo"})
    assert "daily_pnl=unknown" in stats
    assert "mode=paper" in stats and "EX123" in stats
    close = _render_exness("close", {
        "mode": "live", "account_id": "EX123", "account_kind": "real",
        "position_id": "ex_1"})
    assert close.startswith("closed ex_1")
    assert "REAL account" in close


def test_exness_action_results_carry_account(tmp_path):
    from unittest import mock

    from nomorals.tools import trading as trading_tool

    conn = _FakeConnector()
    ctx = _ctx(tmp_path, conn)
    desk = _desk(tmp_path, conn, "paper")
    with mock.patch.object(trading_tool, "_exness_desk",
                           lambda c, mode="paper": desk):
        out = trading_tool.exness_action(ctx, "exness_snapshot",
                                         mode="paper")
    assert out["ok"] is True
    assert out["account_id"] == "EX123"
    assert out["account_kind"] == "demo"
    assert out["mode"] == "paper"


def test_config_mode_source_env(tmp_path):
    # NM_TRADING_MODE_SOURCE=config + NM_TRADING_MODE=live → live.
    from nomorals.core.config import load_settings

    settings = load_settings(
        env={"NM_TRADING_MODE_SOURCE": "config",
             "NM_TRADING_MODE": "live"},
        use_env_file=False)
    assert settings.trading.mode_source == "config"
    assert TradingModeStore(settings).read() == "live"
