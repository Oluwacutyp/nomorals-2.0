"""Golden Swing Focus 3: hard caps -> user-configurable knobs.

Proves, for each converted cap:
  (i)   the new knob changes the behavior when set (and 0 disables
        / unlimits it);
  (ii)  defaults are unchanged (the old numbers still apply);
  (iii) the drawdown gate now uses one value everywhere it applies
        — and the 20% number is a different thing (backtest bar),
        not a second live gate;
  (iv)  the RiskPolicy surface reads and writes round-trip and
        persists;
  (v)   the existing cap tests still pass (run alongside).

All verification on fakes / simulated feeds. No real money, no
live broker, no real credentials.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from nomorals.agents import execution as ex
from nomorals.agents import judgment as jd
from nomorals.core.config import _ENV_MAP, load_settings
from nomorals.core.limits import caps_status, registered_caps
from nomorals.finance import trading_journal
from nomorals.finance.feed_validation import SignalFeedEngine
from nomorals.finance.trading_desk import (
    DeskError,
    RiskPolicy,
    TradingDesk,
)
from nomorals.tools import trading as trading_tool

BASE = 1762362000.0  # 2025-11-05 17:00 UTC

NEW_CAPS = {
    "NM_AGENTS_EXECUTION_FRICTION_LIMIT": 0.10,
    "NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT": 15.0,
    "NM_AGENTS_JUDGMENT_MAX_TARGET_R": 3.0,
    "NM_AGENTS_JUDGMENT_MIN_TARGET_R": 0.25,
    "NM_TOOLS_TRADING_ERROR_BUDGET": 3,
    "NM_FINANCE_FEED_MAX_WORKERS": 32,
}


# ── (ii) defaults unchanged ──────────────────────────────────────────

def test_defaults_are_the_old_numbers():
    assert ex.FRICTION_LIMIT == 0.10
    assert ex.MAX_DRAWDOWN_PCT == 15.0
    assert jd.MAX_TARGET_R == 3.0
    assert jd.MIN_TARGET_R == 0.25
    assert trading_tool._ERROR_BUDGET == 3
    from nomorals.finance.feed_validation import FEED_START_MAX_WORKERS
    assert FEED_START_MAX_WORKERS == 32
    # RiskPolicy defaults untouched.
    pol = RiskPolicy()
    assert pol.max_risk_pct_per_trade == 1.0
    assert pol.max_open_positions == 3
    assert pol.max_daily_loss_pct == 3.0
    assert pol.max_weekly_loss_pct == 7.0
    assert pol.require_stop_loss is True
    assert pol.consec_loss_halt_n == 5
    assert pol.live_unlocked is False
    # JudgmentConfig defaults ride the module caps.
    cfg = jd.JudgmentConfig()
    assert cfg.max_target_r == 3.0 and cfg.min_target_r == 0.25


def test_new_caps_registered_with_right_defaults_and_env_map():
    specs = {s.env_key: s for s in registered_caps()}
    for key, default in NEW_CAPS.items():
        assert key in specs, key
        assert specs[key].default == default, key
        assert key in _ENV_MAP, key
        assert _ENV_MAP[key].startswith("direct:"), key
    status = caps_status()
    mine = {e["env_key"]: e for e in status["caps"]
            if e["env_key"] in NEW_CAPS}
    assert len(mine) == len(NEW_CAPS)
    for key, default in NEW_CAPS.items():
        assert mine[key]["current"] == default
        assert mine[key]["at_default"] is True


# ── (i) env knob changes the value (fresh interpreter) ───────────────

def _probe_constants(env_overrides: dict[str, str]) -> dict[str, Any]:
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import json\n"
        "from nomorals.agents import execution as ex\n"
        "from nomorals.agents import judgment as jd\n"
        "from nomorals.tools import trading as tt\n"
        "from nomorals.finance.feed_validation import "
        "FEED_START_MAX_WORKERS as fw\n"
        "print(json.dumps({\n"
        " 'friction': ex.FRICTION_LIMIT,\n"
        " 'drawdown': ex.MAX_DRAWDOWN_PCT,\n"
        " 'max_target_r': jd.MAX_TARGET_R,\n"
        " 'min_target_r': jd.MIN_TARGET_R,\n"
        " 'error_budget': tt._ERROR_BUDGET,\n"
        " 'feed_workers': fw}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=300,
                          cwd=str(Path(__file__).resolve().parents[1]))
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_overrides_each_knob():
    got = _probe_constants({
        "NM_AGENTS_EXECUTION_FRICTION_LIMIT": "0.5",
        "NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT": "25",
        "NM_AGENTS_JUDGMENT_MAX_TARGET_R": "5",
        "NM_AGENTS_JUDGMENT_MIN_TARGET_R": "0.5",
        "NM_TOOLS_TRADING_ERROR_BUDGET": "1",
        "NM_FINANCE_FEED_MAX_WORKERS": "4",
    })
    assert got == {"friction": 0.5, "drawdown": 25.0, "max_target_r": 5.0,
                   "min_target_r": 0.5, "error_budget": 1,
                   "feed_workers": 4}


def test_env_zero_unlimits_each_knob():
    got = _probe_constants({k: "0" for k in NEW_CAPS})
    assert got == {"friction": 0.0, "drawdown": 0.0, "max_target_r": 0.0,
                   "min_target_r": 0.0, "error_budget": 0,
                   "feed_workers": 0}


def test_unparsable_env_falls_back_to_defaults():
    got = _probe_constants({k: "not-a-number" for k in NEW_CAPS})
    assert got == {"friction": 0.1, "drawdown": 15.0, "max_target_r": 3.0,
                   "min_target_r": 0.25, "error_budget": 3,
                   "feed_workers": 32}


# ── engine fakes (mirroring test_trading_execution) ──────────────────

class FakeConnector:
    """The desk's connector protocol, in memory."""

    def __init__(self, *, equity: float = 10000.0, demo: bool = True,
                 positions: list | None = None) -> None:
        self.equity = equity
        self.demo = demo
        self.positions = positions or []
        self.open_calls: list[dict[str, Any]] = []

    def get_snapshot(self) -> dict[str, Any]:
        return {"account_state": {"equity": self.equity,
                                  "balance": self.equity},
                "positions": list(self.positions)}

    def get_account_details(self) -> dict[str, Any]:
        return {"settings": {"currency": "USD",
                             "trade_mode": "demo" if self.demo else "real"}}

    def get_candles(self, instrument: str, timeframe: str = "H1",
                    count: int = 200) -> list[dict[str, Any]]:
        return [{"o": 2000.0, "h": 2001.0, "l": 1999.0, "c": 2000.0}
                for _ in range(min(count, 5))]

    def get_instrument_condition(self, instrument: str) -> dict[str, Any]:
        return {"contract_size": 100, "quote_currency": "USD",
                "volume_min": 0.01, "volume_max": 100.0,
                "volume_step": 0.01}

    def open_position(self, instrument: str, side: str, volume: float,
                      **kw: Any) -> dict[str, Any]:
        self.open_calls.append({"instrument": instrument, "side": side,
                                "volume": volume, **kw})
        pid = f"ex_{len(self.open_calls)}"
        self.positions.append({"id": pid})
        return {"position_id": pid, "price": 2000.0}

    def close_position(self, position_id: str, **kw: Any
                       ) -> dict[str, Any]:
        self.positions = [p for p in self.positions
                          if p.get("id") != position_id]
        return {"closed": True}


def _quote(price: float = 2000.0, spread: float = 0.2):
    def fn(symbol: str, market: str) -> dict[str, Any]:
        return {"price": price, "bid": price - spread / 2,
                "ask": price + spread / 2, "source": "fake"}
    return fn


def _engine(tmp_path: Path, connector: FakeConnector, *,
            mode: str = "paper", quote: Any = None,
            now: float = BASE) -> ex.ExecutionEngine:
    desk = TradingDesk(
        connector, policy=ex.system_policy(), mode=mode,
        journal_path=tmp_path / "desk.jsonl",
        state_path=tmp_path / "desk_state.json",
        now=lambda: now)
    return ex.ExecutionEngine(
        desk, journal_path=tmp_path / "sys.jsonl",
        quote_fn=quote or _quote(), bars_fn=None,
        now=lambda: now)


def _setup(*, sid: str = "qm_m5_native:XAUUSD:k1",
           entry: float = 2000.0, stop: float = 1990.0,
           targets: tuple = (2030.0,)) -> dict[str, Any]:
    return {
        "setup_id": sid, "symbol": "XAUUSD", "market": "forex",
        "playbook": "qm_m5_native", "route": "qm_m5_native",
        "family": "reversal", "entry_timeframe": "5m", "direction": 1,
        "pattern_key": "k1", "state": "triggered",
        "plan": {"entry_zone": {"top": 2000.0, "bottom": 1995.0},
                 "entry_ref": entry, "invalidation": stop,
                 "targets": list(targets)},
        "evidence": {"atr": 4.0},
        "trigger": {"bar_ts": BASE, "price": entry},
        "read_taken_at": BASE}


def _act(*, confidence: float = 0.5) -> dict[str, Any]:
    return {"decision": "act", "reason_category": "quality",
            "chosen_scenario": "continuation", "expected_r": 0.4,
            "confidence": confidence,
            "why": "continuation wins (p=0.52)",
            "market_state": {"structure_class": "trend"},
            "subject": {"type": "setup", "state": "triggered"}}


# ── (i) friction knob changes the gate ───────────────────────────────

def test_friction_knob_off_opens_what_default_refuses(
        tmp_path, monkeypatch):
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, quote=_quote(spread=4.0))
    # Default 0.10: 4/10 = 0.4 refuses.
    res = engine.execute_setup(_setup(), _act())
    assert res["reason_category"] == "friction_gate"
    # Raised to 0.5: 0.4 passes the gate, the trade opens.
    monkeypatch.setattr(ex, "FRICTION_LIMIT", 0.5)
    res = engine.execute_setup(_setup(sid="qm_m5_native:XAUUSD:k2"),
                               _act())
    assert res["ok"] is True
    # 0 = gate off entirely: any spread passes.
    monkeypatch.setattr(ex, "FRICTION_LIMIT", 0.0)
    engine2 = _engine(tmp_path, FakeConnector(),
                      quote=_quote(spread=9.0))
    res = engine2.execute_setup(_setup(), _act())
    assert res["ok"] is True


# ── (i)+(iii) drawdown knob changes the halt ─────────────────────────

def test_drawdown_knob_moves_the_halt(tmp_path, monkeypatch):
    conn = FakeConnector(equity=10000.0)
    engine = _engine(tmp_path, conn)
    assert engine.execute_setup(_setup(), _act())["ok"] is True
    conn.equity = 8400.0  # 16% below the observed peak
    # Default 15%: halted.
    res = engine.execute_setup(_setup(sid="qm_m5_native:XAUUSD:k2"),
                               _act())
    assert res["reason_category"] == "drawdown_halt"
    # Raised to 25%: 16% passes the halt.
    monkeypatch.setattr(ex, "MAX_DRAWDOWN_PCT", 25.0)
    res = engine.execute_setup(_setup(sid="qm_m5_native:XAUUSD:k3"),
                               _act())
    assert res["ok"] is True
    # 0 = no drawdown halt at any depth.
    monkeypatch.setattr(ex, "MAX_DRAWDOWN_PCT", 0.0)
    conn.equity = 1000.0  # 90% below peak
    res = engine.execute_setup(_setup(sid="qm_m5_native:XAUUSD:k4"),
                               _act())
    assert res["ok"] is True


# ── judgment fixtures (mirroring test_trading_judgment_forecast) ────

def _block(*, phase: str = "uptrend", status: str = "ok"):
    return {"status": status, "phase": phase, "bias": 1,
            "premium_discount": {"premium": 0.8, "zone": "premium",
                                 "range_high": 2100.0,
                                 "range_low": 1900.0}}


def _read():
    def hier(bias):
        return {"timeframe": "1d", "label": "D1", "status": "ok",
                "bias": bias, "bias_label": "UP"}
    return {
        "kind": "market_read", "symbol": "XAUUSD", "market": "forex",
        "taken_at": BASE, "price": {"price": 2000.0},
        "session": {"name": "new_york", "killzone": True},
        "hierarchy": {"swing": hier(1), "intraday": hier(1),
                      "scalp": hier(1)},
        "alignment": "aligned_up",
        "timeframes": {"1d": _block(), "4h": _block(),
                       "1h": _block()},
        "degraded": [], "complete": True}


def _jsetup(*, targets=(106.0, 110.0)):
    return {
        "setup_id": "fake_h1:XAUUSD:k1", "symbol": "XAUUSD",
        "market": "forex", "playbook": "fake_h1", "route": "fake_h1",
        "family": "trend", "entry_timeframe": "1h",
        "direction": 1, "pattern_key": "k1", "state": "armed",
        "plan": {"entry_zone": {"top": 101.0, "bottom": 99.0},
                 "entry_ref": 100.0, "invalidation": 98.0,
                 "targets": list(targets)},
        "evidence": {"committee_stance": "aligned"},
        "read_taken_at": BASE}


def _continuation_payoff(out: dict[str, Any]) -> float:
    scen = {s["name"]: s for s in out["scenarios"]}
    return scen["continuation"]["payoff_r"]


# ── (i) judgment payoff cap/floor knobs ──────────────────────────────

def test_judgment_target_cap_knob():
    # Raw R = (112-100)/2 = 6.0. Default cap 3.0 clips it.
    out = jd.evaluate_setup(_read(), _jsetup(targets=(112.0,)))
    assert _continuation_payoff(out) == pytest.approx(3.0)
    # Raised cap 5.0 clips at 5.0; 0 = uncapped, the raw 6.0 stands.
    cfg = jd.JudgmentConfig(max_target_r=5.0)
    out = jd.evaluate_setup(_read(), _jsetup(targets=(112.0,)),
                            config=cfg)
    assert _continuation_payoff(out) == pytest.approx(5.0)
    cfg = jd.JudgmentConfig(max_target_r=0.0)
    out = jd.evaluate_setup(_read(), _jsetup(targets=(112.0,)),
                            config=cfg)
    assert _continuation_payoff(out) == pytest.approx(6.0)
    # The expansion payoff respects the same cap (3.0 + 0.5 default).
    out = jd.evaluate_setup(_read(), _jsetup(targets=(112.0,)))
    scen = {s["name"]: s for s in out["scenarios"]}
    assert scen["expansion"]["payoff_r"] == pytest.approx(3.5)
    out = jd.evaluate_setup(_read(), _jsetup(targets=(112.0,)),
                            config=jd.JudgmentConfig(max_target_r=0.0))
    scen = {s["name"]: s for s in out["scenarios"]}
    assert scen["expansion"]["payoff_r"] == pytest.approx(6.5)


def test_judgment_target_floor_knob():
    # Raw R = (100.2-100)/2 = 0.1. Default floor 0.25 lifts it.
    out = jd.evaluate_setup(_read(), _jsetup(targets=(100.2,)))
    assert _continuation_payoff(out) == pytest.approx(0.25)
    # 0 = no floor: the raw 0.1 stands.
    cfg = jd.JudgmentConfig(min_target_r=0.0)
    out = jd.evaluate_setup(_read(), _jsetup(targets=(100.2,)),
                            config=cfg)
    assert _continuation_payoff(out) == pytest.approx(0.1)


# ── (iii) the 20% number is a backtest bar, not a second halt ────────

def test_drawdown_numbers_are_two_different_jobs():
    from nomorals.agents.financial_expert import FinancialExpert

    # The expert's bar reads settings.trading.max_drawdown_pct
    # (default 20.0) and nothing else.
    ctx = SimpleNamespace(settings=SimpleNamespace(
        trading=SimpleNamespace(max_drawdown_pct=20.0)))
    assert FinancialExpert(ctx)._bar()["max_drawdown_pct"] == 20.0
    ctx = SimpleNamespace(settings=SimpleNamespace(
        trading=SimpleNamespace(max_drawdown_pct=10.0)))
    assert FinancialExpert(ctx)._bar()["max_drawdown_pct"] == 10.0
    # Env reaches it through the settings map.
    settings = load_settings(
        env={"NM_TRADING_MAX_DRAWDOWN_PCT": "12"},
        use_env_file=False)
    assert settings.trading.max_drawdown_pct == 12.0
    # ...while the execution halt is its own knob at 15.0, and the
    # engine never reads the settings value: a 16% drawdown halts
    # under the default engine cap regardless of the 20% bar.
    assert ex.MAX_DRAWDOWN_PCT == 15.0


# ── (i) error-budget knob ────────────────────────────────────────────

def _live_ctx(live_enabled: bool = True):
    from nomorals.storage.db import Database
    db = Database(":memory:")
    db.migrate()
    return SimpleNamespace(
        db=db,
        settings=SimpleNamespace(
            trading=SimpleNamespace(
                live_enabled=live_enabled,
                max_daily_loss_pct=3.0,
                min_sharpe=1.0,
                max_drawdown_pct=20.0,
                min_profit_factor=1.3,
                unlock_ttl_hours=24.0,
                followed_symbols=[])),
        router=None)


def _grant_unlock(ctx, expired: bool = False):
    now = time.time()
    exp = now - 10 if expired else now + 3600
    ctx.db.execute(
        "INSERT INTO live_unlocks (id, granted_at, expires_at, note)"
        " VALUES (?,?,?,?)", ("u1", now - 100, exp, "test"))


def _set_errors(ctx, n: int):
    trading_tool._kv_set(ctx.db, "trading.live_errors", str(n))


def test_error_budget_gate_default_trips_at_three(monkeypatch):
    from nomorals.integrations import sentinel_bridge as bridge
    ctx = _live_ctx()
    _grant_unlock(ctx)
    _set_errors(ctx, 3)
    with pytest.raises(bridge.LiveTradingDisabled,
                       match="3 consecutive engine errors"):
        trading_tool._check_live_gates(ctx)
    # The kill revoked the unlock.
    assert trading_tool._valid_unlock(ctx.db) is None


def test_error_budget_zero_never_auto_kills(monkeypatch):
    ctx = _live_ctx()
    _grant_unlock(ctx)
    _set_errors(ctx, 99)
    monkeypatch.setattr(trading_tool, "_ERROR_BUDGET", 0)
    # No raise, unlock intact — the budget is off.
    trading_tool._check_live_gates(ctx)
    assert trading_tool._valid_unlock(ctx.db) is not None


def test_error_budget_raised_tolerates_more_errors(monkeypatch):
    ctx = _live_ctx()
    _grant_unlock(ctx)
    _set_errors(ctx, 3)
    monkeypatch.setattr(trading_tool, "_ERROR_BUDGET", 5)
    trading_tool._check_live_gates(ctx)
    assert trading_tool._valid_unlock(ctx.db) is not None


def test_error_budget_zero_in_live_order_failure_path(monkeypatch):
    from nomorals.accounts.vault import CredentialVault
    from nomorals.integrations import sentinel_bridge as bridge
    ctx = _live_ctx()
    monkeypatch.setenv("NM_VAULT_PASSPHRASE", "test-pass")
    vault = CredentialVault(ctx.db, master_passphrase="test-pass")
    vault.store("exchange:binance", "api", "KEY123",
                credential_type="api_key",
                metadata={"secret": "SECRET456"})
    _grant_unlock(ctx)

    def boom(symbol, exchange, api_key, secret):
        raise RuntimeError("exchange exploded")

    monkeypatch.setattr(trading_tool, "_ERROR_BUDGET", 0)
    with patch.object(trading_tool, "_EXCHANGE_CLIENT_FACTORY", boom):
        for _ in range(3):
            with pytest.raises(bridge.SentinelError):
                trading_tool.live_order(ctx, "BTC/USDT", "buy", 0.01)
    # Three failures, budget off: no kill, unlock intact.
    assert trading_tool._valid_unlock(ctx.db) is not None
    kill = ctx.db.query_one(
        "SELECT * FROM trade_journal WHERE side='kill'")
    assert kill is None


# ── (i) feed worker knob ─────────────────────────────────────────────

class _CapturingPool:
    """ThreadPoolExecutor stand-in that records max_workers."""

    seen: list[int] = []

    def __init__(self, *, max_workers: int, work_kind: str = "") -> None:
        self.max_workers = max_workers
        type(self).seen.append(max_workers)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def map(self, fn, items):
        return [fn(item) for item in items]


def _feed_engine(tmp_path: Path) -> SignalFeedEngine:
    return SignalFeedEngine(state_path=tmp_path / "feed.json",
                            clock=lambda: BASE)


def _feed_frames(symbols):
    return {s: {"price": 100.0, "spread_bps": 5.0, "ts": BASE,
                "bid": 99.9, "ask": 100.1} for s in symbols}


def test_feed_worker_knob(tmp_path, monkeypatch):
    from nomorals.finance import feed_validation as fv
    symbols = [f"S{i}" for i in range(5)]
    _CapturingPool.seen.clear()
    monkeypatch.setattr(fv, "ThreadPoolExecutor", _CapturingPool)
    # Default 32: 5 symbols -> 5 workers.
    eng = _feed_engine(tmp_path)
    eng.start(symbols, frames=_feed_frames(symbols))
    assert _CapturingPool.seen[-1] == 5
    # Lowered to 2: capped at 2.
    monkeypatch.setattr(fv, "FEED_START_MAX_WORKERS", 2)
    eng.start(symbols, frames=_feed_frames(symbols))
    assert _CapturingPool.seen[-1] == 2
    # 0 = unbounded: one worker per symbol.
    monkeypatch.setattr(fv, "FEED_START_MAX_WORKERS", 0)
    eng.start(symbols, frames=_feed_frames(symbols))
    assert _CapturingPool.seen[-1] == 5


# ── (iv) RiskPolicy surface: round-trip, persist, validate ───────────

def _desk(tmp_path: Path, **kw) -> TradingDesk:
    return TradingDesk(
        FakeConnector(), mode="paper",
        journal_path=tmp_path / "journal.jsonl",
        state_path=tmp_path / "desk.json", **kw)


def test_policy_set_round_trips_and_persists(tmp_path):
    desk = _desk(tmp_path)
    assert desk.policy.max_daily_loss_pct == 3.0
    out = desk.set_policy_field("max_daily_loss_pct", "5")
    assert out == {"ok": True, "field": "max_daily_loss_pct",
                   "old": 3.0, "new": 5.0,
                   "policy": desk.policy.to_dict()}
    assert desk.policy.max_daily_loss_pct == 5.0
    # A fresh desk on the same state file reads the new value.
    desk2 = _desk(tmp_path)
    assert desk2.policy.max_daily_loss_pct == 5.0
    # The change is journaled.
    events = desk.journal(limit=0)
    change = [e for e in events if e.get("event") == "policy_change"]
    assert len(change) == 1
    assert change[0]["field"] == "max_daily_loss_pct"
    assert change[0]["old"] == 3.0 and change[0]["new"] == 5.0
    assert change[0]["actor"] == "owner"


def test_policy_set_coerces_types(tmp_path):
    desk = _desk(tmp_path)
    desk.set_policy_field("require_stop_loss", "false")
    assert desk.policy.require_stop_loss is False
    desk.set_policy_field("allowed_instruments", "XAUUSD, BTC/USDT")
    assert desk.policy.allowed_instruments == ("XAUUSD", "BTC/USDT")
    desk.set_policy_field("allowed_instruments", "")
    assert desk.policy.allowed_instruments == ()
    desk.set_policy_field("max_open_positions", "0")
    assert desk.policy.max_open_positions == 0
    # 0 = no position-count gate: the desk opens past 3.
    for sym in ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY"):
        desk.paper_open(sym, "buy", 0.01, entry=100.0, stop_loss=99.0)
    assert len(desk.paper_positions()) == 4


def test_policy_set_refuses_bad_fields_and_values(tmp_path):
    desk = _desk(tmp_path)
    with pytest.raises(DeskError, match="live_unlocked"):
        desk.set_policy_field("live_unlocked", True)
    with pytest.raises(DeskError, match="unknown or refused"):
        desk.set_policy_field("no_such_field", 1)
    with pytest.raises(DeskError):
        desk.set_policy_field("max_risk_pct_per_trade", 0)
    with pytest.raises(DeskError):
        desk.set_policy_field("max_risk_pct_per_trade", 101)
    with pytest.raises(DeskError):
        desk.set_policy_field("max_open_positions", -1)
    with pytest.raises(DeskError):
        desk.set_policy_field("max_open_positions", 2.5)
    with pytest.raises(DeskError):
        desk.set_policy_field("streak_win_n", 0)
    with pytest.raises(DeskError):
        desk.set_policy_field("require_stop_loss", "maybe")
    with pytest.raises(DeskError, match="exceeds the cap"):
        desk.set_policy_field("streak_risk_floor_pct", 99.0)
    with pytest.raises(DeskError, match="below the floor"):
        desk.set_policy_field("streak_risk_cap_pct", 0.1)
    # Nothing changed after the refusals.
    assert desk.policy == RiskPolicy()
    assert desk.journal(limit=0) == [] or not any(
        e.get("event") == "policy_change" for e in desk.journal(limit=0))


def test_daily_loss_kill_zero_means_off(tmp_path):
    desk = _desk(tmp_path, policy=RiskPolicy(max_daily_loss_pct=1.0))
    # Lose $150 on $10k equity (> 1%) then try to open -> killed.
    desk.paper_open("XAUUSD", "buy", 0.03, entry=2650.0,
                    stop_loss=2600.0)
    desk.paper_mark("XAUUSD", 2590.0)
    with pytest.raises(DeskError, match="daily loss limit"):
        desk._check_risk("XAUUSD", "buy", 0.01, 2600.0, 2700.0, 2650.0)
    # 0 = kill off: the same losing day passes the gate.
    desk.set_policy_field("max_daily_loss_pct", 0)
    assert desk._check_risk("XAUUSD", "buy", 0.01, 2600.0, 2700.0,
                            2650.0)["instrument"] == "XAUUSD"


# ── (iv) CLI surface ─────────────────────────────────────────────────

def test_cli_risk_policy_parses():
    from nomorals.cmdline.parser import _lazy_parser
    parser = _lazy_parser("trade")
    args = parser.parse_args(["trade", "risk", "policy"])
    assert args.trade_action == "risk" and args.risk_action == "policy"
    args = parser.parse_args(
        ["trade", "risk", "set", "max_daily_loss_pct", "5"])
    assert args.risk_action == "set"
    assert args.field == "max_daily_loss_pct" and args.value == "5"


def test_cli_risk_policy_dispatch(monkeypatch, capsys):
    from nomorals.cmdline.commands.trade import _cmd_trade
    from nomorals.cmdline.parser import _lazy_parser
    calls: list[dict[str, Any]] = []

    def fake_exness_action(context, action, **kw):
        calls.append({"action": action, **kw})
        if action == "exness_risk":
            return {"ok": True, "mode": "paper",
                    "policy": RiskPolicy().to_dict(),
                    "daily_pnl": 0.0}
        return {"ok": True, "mode": "paper", "field": kw["field"],
                "old": 3.0, "new": 5.0,
                "policy": RiskPolicy().to_dict()}

    monkeypatch.setattr(trading_tool, "exness_action", fake_exness_action)
    parser = _lazy_parser("trade")
    args = parser.parse_args(["trade", "risk", "policy"])
    assert _cmd_trade(args, SimpleNamespace(db=None)) == 0
    assert calls[0]["action"] == "exness_risk"
    assert "max_daily_loss_pct = 3.0" in capsys.readouterr().out
    args = parser.parse_args(
        ["trade", "risk", "set", "max_daily_loss_pct", "5"])
    assert _cmd_trade(args, SimpleNamespace(db=None)) == 0
    assert calls[1]["action"] == "exness_risk_set"
    assert calls[1]["field"] == "max_daily_loss_pct"
    assert calls[1]["value"] == "5"
    assert "max_daily_loss_pct 3.0 → 5.0" in capsys.readouterr().out


# ── (iv) chat surface ────────────────────────────────────────────────

def _chat_ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        exness=FakeConnector(),
        settings=SimpleNamespace(home_path=tmp_path),
        db=None)


def test_chat_policy_show_and_set(tmp_path):
    from nomorals.finance.commands import control_trade
    ctx = _chat_ctx(tmp_path)
    out = control_trade("policy", ctx)
    assert "max_daily_loss_pct = 3.0" in out
    assert "live_unlocked" in out
    out = control_trade("policy set max_daily_loss_pct 5", ctx)
    assert "max_daily_loss_pct 3.0 → 5.0" in out
    # Persisted: a fresh chat call reads the new value.
    out = control_trade("policy", SimpleNamespace(
        exness=FakeConnector(),
        settings=SimpleNamespace(home_path=tmp_path), db=None))
    assert "max_daily_loss_pct = 5.0" in out
    # Refusals come back as plain text, never a traceback.
    out = control_trade("policy set live_unlocked true", ctx)
    assert "refused" in out.lower() or "unknown" in out.lower()
    out = control_trade("policy set max_daily_loss_pct 500", ctx)
    assert "desk refused" in out
