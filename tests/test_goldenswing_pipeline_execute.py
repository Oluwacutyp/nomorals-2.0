"""Golden Swing Focus 5 — the autonomous pipeline execution stage.

The tick gains an execution stage (and a manual-only mode), both
built as user-configurable options: the stage runs Pass 4's
``execution_pass`` — the same ``execute_setup`` the manual
``execute`` action uses, every gate identical — after judgment,
and every autonomous open is journaled with ``autonomous: true``.
The default is the safe one: ON for paper/demo, OFF for live
unless the owner explicitly opts autonomous-live in (a separate
opt-in from the live unlock).

Every test here is a NEW-BEHAVIOR test: on pristine main the tick
has no execution stage (``run_tick`` never opens) and the engine
has no ``allow_live`` path. Fakes only — no real broker, no real
orders, no real credentials. The demo/live rungs run against the
in-memory fake connector from the Pass 4 suite.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from nomorals.agents import execution as ex
from nomorals.agents import forecast as fc
from nomorals.agents import forecast_trained as ft
from nomorals.agents import trade_pipeline as pipeline
from nomorals.finance import trading_journal
from nomorals.finance.trading_desk import TradingDesk

BASE = 1762362000.0  # 2025-11-05 17:00 UTC
PHRASE = "I understand autonomous live trading"


# ── fakes ────────────────────────────────────────────────────────────

class _Clock:
    """A movable engine/desk clock (the engine stamps its pass
    summaries with it, so the daily-budget fold sees tick time)."""

    def __init__(self, now: float = BASE) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeConnector:
    """The desk's connector protocol, in memory (Pass 4's shape)."""

    def __init__(self, *, equity: float = 10000.0, demo: bool = True,
                 positions: list | None = None) -> None:
        self.equity = equity
        self.demo = demo
        self.positions = positions or []
        self.open_calls: list[dict[str, Any]] = []
        self.close_calls: list[dict[str, Any]] = []

    def get_snapshot(self) -> dict[str, Any]:
        return {"account_state": {"equity": self.equity,
                                  "balance": self.equity},
                "positions": list(self.positions)}

    def get_account_details(self) -> dict[str, Any]:
        # Structured demo shape (Focus 1): the desk reads only the
        # pinned trade_mode field — a "demo" label anywhere else is
        # not a demo account.
        return {"settings": {"trade_mode": "demo" if self.demo
                             else "real"}}

    def get_candles(self, instrument: str, timeframe: str = "H1",
                    count: int = 200) -> list[dict[str, Any]]:
        return [{"o": 2000.0, "h": 2001.0, "l": 1999.0, "c": 2000.0}
                for _ in range(min(count, 5))]

    def get_instrument_condition(self, instrument: str
                                 ) -> dict[str, Any]:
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
        self.close_calls.append({"position_id": position_id, **kw})
        self.positions = [p for p in self.positions
                          if p.get("id") != position_id]
        return {"closed": True}

    def deals_history(self, *, limit: int = 50, **filters: Any
                      ) -> dict[str, Any]:
        return {"deals": []}


def _quote(price: float = 2000.0, spread: float = 0.2):
    def fn(symbol: str, market: str) -> dict[str, Any]:
        return {"price": price, "bid": price - spread / 2,
                "ask": price + spread / 2, "source": "fake"}
    return fn


def _engine(tmp_path: Path, connector: FakeConnector, *,
            mode: str = "paper", allow_live: bool = False,
            live_enabled: bool = True, clock: _Clock | None = None,
            journal: Path) -> ex.ExecutionEngine:
    clock = clock or _Clock()
    desk = TradingDesk(
        connector, policy=ex.system_policy(),
        mode="live" if mode in ("demo", "live") else "paper",
        journal_path=tmp_path / "desk.jsonl",
        state_path=tmp_path / "desk_state.json",
        now=clock)
    settings = SimpleNamespace(
        trading=SimpleNamespace(live_enabled=live_enabled))
    return ex.ExecutionEngine(
        desk, journal_path=journal, settings=settings,
        quote_fn=_quote(), now=clock, allow_live=allow_live)


def _plan() -> dict[str, Any]:
    return {"entry_zone": {"top": 2000.0, "bottom": 1995.0},
            "entry_ref": 2000.0, "invalidation": 1990.0,
            "targets": [2030.0]}


def _seed_setup(journal: Path, *,
                sid: str = "qm_m5_native:XAUUSD:k1") -> None:
    """A TRIGGERED setup in the journal, as the shadow pass would
    have left it."""
    trading_journal.append_event(
        "setup_detected", path=journal, setup_id=sid,
        symbol="XAUUSD", market="forex", playbook="qm_m5_native",
        route="qm_m5_native", family="reversal",
        entry_timeframe="5m", direction=1, pattern_key="k1",
        plan=_plan(), evidence={"atr": 4.0}, read_taken_at=BASE,
        expires_at=BASE + 86400, detected_bar_ts=BASE, ts=BASE)
    trading_journal.append_event(
        "setup_triggered", path=journal, setup_id=sid,
        symbol="XAUUSD", market="forex", playbook="qm_m5_native",
        route="qm_m5_native", family="reversal",
        entry_timeframe="5m", direction=1, pattern_key="k1",
        from_state="armed", to_state="triggered",
        reason_category="trigger",
        reason="trigger bar closed beyond entry",
        trigger={"bar_ts": BASE, "price": 2000.0},
        plan=_plan(), ts=BASE)


def _seed_judgment(journal: Path, *,
                   sid: str = "qm_m5_native:XAUUSD:k1",
                   decision: str = "act") -> None:
    verdict = {"decision": decision, "reason_category": "quality",
               "chosen_scenario": "continuation", "expected_r": 0.4,
               "confidence": 0.5,
               "why": "continuation wins (p=0.52)",
               "market_state": {"structure_class": "trend"},
               "subject": {"type": "setup", "setup_id": sid,
                           "playbook": "qm_m5_native",
                           "route": "qm_m5_native",
                           "family": "reversal", "state": "triggered"}}
    trading_journal.append_event(
        "judgment", path=journal, judged_at=BASE, **verdict, ts=BASE)


def _cfg(**kw: Any) -> pipeline.PipelineConfig:
    base: dict[str, Any] = {"symbols": ["XAUUSD"], "market": "forex",
                            "mode": "paper", "tick_spec": "every 15m",
                            "audit_spec": "every 6h", "bucket_s": 900}
    base.update(kw)
    return pipeline.PipelineConfig(**base)


@pytest.fixture
def stages(monkeypatch):
    """Stage fakes at the real module seams — the tick's read /
    shadow / forecast / judgment run as stubs, so the execution
    stage is the only real stage under test."""
    calls = {"read": 0, "shadow": 0, "judge": 0, "forecast": 0,
             "resolve": 0}

    def fake_read(symbol, market="crypto", **kw):
        calls["read"] += 1
        return {"symbol": symbol, "taken_at": kw.get("now")}

    def fake_shadow(symbol, market="crypto", **kw):
        calls["shadow"] += 1
        return {"created": [], "armed": [], "triggered": [],
                "invalidated": [], "expired": [],
                "detector_errors": []}

    def fake_judge(symbol, market="crypto", **kw):
        calls["judge"] += 1
        return {"counts": {"judged": 1, "act": 1, "abstain": 0}}

    def fake_forecasts(symbol, market="crypto", **kw):
        calls["forecast"] += 1
        return [{"horizon": tag, "method": fc.METHOD,
                 "direction": "NEUTRAL"} for tag in fc.HORIZONS]

    def fake_resolve(symbol, market="crypto", **kw):
        calls["resolve"] += 1
        return 0

    monkeypatch.setattr(pipeline.market_read, "whole_market_read",
                        fake_read)
    monkeypatch.setattr(pipeline.setups_mod, "shadow_pass",
                        fake_shadow)
    monkeypatch.setattr(pipeline.judgment_mod, "judgment_pass",
                        fake_judge)
    monkeypatch.setattr(fc, "make_forecasts", fake_forecasts)
    monkeypatch.setattr(fc, "resolve_due_forecasts", fake_resolve)
    monkeypatch.setattr(ft, "latest_model",
                        lambda *a, **kw: None)
    return calls


def _events(journal: Path, kind: str) -> list[dict[str, Any]]:
    return trading_journal.read_events(limit=0, path=journal,
                                       event=kind)


def _tick(journal: Path, engine: Any, *, now: float = BASE,
          config: pipeline.PipelineConfig | None = None,
          **kw: Any) -> dict[str, Any]:
    return pipeline.run_tick(journal_path=journal, now=now,
                             engine=engine,
                             config=config or _cfg(), **kw)


# ── config: the new knobs ────────────────────────────────────────────

def test_config_defaults_are_the_safe_ones():
    cfg = pipeline.pipeline_config(None)
    assert cfg.execute is True  # stage on in paper/demo
    assert cfg.autonomous_live is False  # live stays manual-only
    assert cfg.max_new_per_tick is None  # unset = unlimited
    assert cfg.daily_autonomous_budget == 0  # 0 = unlimited
    settings = SimpleNamespace(trading=SimpleNamespace(
        pipeline_execute=False, pipeline_autonomous_live=True,
        pipeline_max_new_per_tick=2,
        pipeline_daily_autonomous_budget=3,
        pipeline_mode="live"))
    cfg = pipeline.pipeline_config(settings)
    assert cfg.execute is False and cfg.autonomous_live is True
    assert cfg.max_new_per_tick == 2
    assert cfg.daily_autonomous_budget == 3
    assert cfg.mode == "live"


# ── (i) an ACT setup in demo mode is executed by the tick ───────────

def test_tick_executes_act_setup_on_paper(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    out = _tick(journal, engine)
    assert out["state"] == "ran"
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran" and stage["autonomous"] is True
    assert stage["counts"] == {"considered": 1, "executed": 1,
                               "refused": 0, "skipped": 0,
                               "cap_skipped": 0}
    assert stage["refused_reasons"] == {}
    # The desk really holds the simulated position.
    assert len(engine.desk.paper_positions()) == 1
    # Journal order: intent lands BEFORE the fill record, and both
    # carry the autonomous marker — as do the pass summary and the
    # tick record itself.
    intents = _events(journal, "order_intent")
    opened = _events(journal, "position_opened")
    assert len(intents) == 1 and len(opened) == 1
    assert intents[0]["autonomous"] is True
    assert opened[0]["autonomous"] is True
    raw = [e["event"] for e in reversed(
        trading_journal.read_events(limit=0, path=journal))]
    assert raw.index("order_intent") < raw.index("position_opened")
    passes = _events(journal, "execution_pass")
    assert len(passes) == 1 and passes[0]["autonomous"] is True
    ticks = _events(journal, "pipeline_tick")
    assert ticks[0]["stages"]["XAUUSD"]["execute"]["state"] == "ran"
    # The render and the status surface show what happened.
    rendered = pipeline.render_tick(out)
    assert "execute ran (autonomous): considered 1, opened 1" \
        in rendered
    status = pipeline.pipeline_status(journal_path=journal, now=BASE)
    assert status["execution"]["enabled"] is True
    assert status["execution"]["opened_today"] == 1
    assert status["execution"]["last"]["per_symbol"]["XAUUSD"][
        "state"] == "ran"
    rendered_status = pipeline.render_status(status)
    assert "execution stage: on · mode paper" in rendered_status
    assert "last execution:" in rendered_status
    assert "1 opened, 0 refused" in rendered_status


def test_tick_executes_act_setup_on_demo(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector(demo=True)
    engine = _engine(tmp_path, conn, mode="demo", journal=journal)
    out = _tick(journal, engine, config=_cfg(mode="demo"))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran"
    assert stage["counts"]["executed"] == 1
    # The demo rung: a real Exness call on the demo account.
    assert len(conn.open_calls) == 1
    assert conn.open_calls[0]["confirmed"] is True
    assert conn.open_calls[0]["instrument"] == "XAUUSD"


# ── manual-only mode ─────────────────────────────────────────────────

def test_execute_off_is_manual_only(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    out = _tick(journal, engine, config=_cfg(execute=False))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "manual_only"
    assert "manual-only by design" in stage["detail"]
    assert engine.desk.paper_positions() == []
    assert _events(journal, "order_intent") == []
    assert _events(journal, "execution_pass") == []
    assert "execute manual_only" in pipeline.render_tick(out)


def test_manual_execution_pass_is_unchanged_and_unmarked(tmp_path):
    """Probe (vi): the manual path — ``execution_pass`` with no
    autonomous flag — behaves exactly as before and journals
    ``autonomous: false``."""
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    rep = engine.execution_pass("XAUUSD", market="forex", read={})
    assert rep["counts"] == {"executed": 1, "refused": 0, "skipped": 0}
    assert rep["autonomous"] is False
    assert _events(journal, "order_intent")[0]["autonomous"] is False
    assert _events(journal, "position_opened")[0]["autonomous"] is False
    # The manual ``nm trade execute`` path calls the same pass with
    # no autonomous flag: prove it through the tool seam with the
    # vault stubbed out (and the market read faked — the tool's
    # execute builds its own read when the pass gets none).
    from nomorals.agents import market_read
    from nomorals.tools import trading as trading_tool

    journal2 = tmp_path / "j2.jsonl"
    _seed_setup(journal2)
    _seed_judgment(journal2)
    engine2 = _engine(tmp_path, conn, journal=journal2)
    settings = SimpleNamespace(
        home_path=tmp_path,
        trading=SimpleNamespace(enabled=True))
    context = SimpleNamespace(settings=settings, extras={})
    with mock.patch.object(
            trading_tool, "_system_engine",
            lambda ctx, mode, **kw: engine2), mock.patch.object(
            market_read, "whole_market_read",
            lambda *a, **kw: {"symbol": "XAUUSD",
                              "taken_at": BASE}):
        out = trading_tool.system_action(
            context, "execute", symbol="XAUUSD", market="forex",
            mode="paper")
    assert out["ok"] is True
    assert out["counts"]["executed"] == 1
    assert _events(journal2, "order_intent")[0]["autonomous"] is False


# ── (ii) live mode without the opt-in never executes ────────────────

def test_live_mode_without_optin_skips(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector(demo=False)  # a REAL account
    engine = _engine(tmp_path, conn, mode="live", journal=journal)
    out = _tick(journal, engine, config=_cfg(mode="live"))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "skipped"
    assert "autonomous-live" in stage["detail"]
    assert "live unlock" in stage["detail"]
    assert conn.open_calls == []
    assert _events(journal, "order_intent") == []
    assert _events(journal, "execution_pass") == []
    ticks = _events(journal, "pipeline_tick")
    assert ticks[0]["stages"]["XAUUSD"]["execute"]["state"] \
        == "skipped"


# ── (iii) live mode WITH the opt-in: the full live gate chain ───────

def _live_engine(tmp_path, journal, *, clock=None, **kw):
    """A live-mode engine over a REAL account, armed for
    autonomous-live (allow_live=True) — the opt-in half; the live
    gates themselves are still enforced per order."""
    conn = FakeConnector(demo=False)
    engine = _engine(tmp_path, conn, mode="live", allow_live=True,
                     journal=journal, clock=clock, **kw)
    return conn, engine


def test_live_mode_with_optin_executes(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn, engine = _live_engine(tmp_path, journal)
    engine.desk.unlock_live("I understand the risks")
    out = _tick(journal, engine,
                config=_cfg(mode="live", autonomous_live=True))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran"
    assert stage["counts"]["executed"] == 1
    assert len(conn.open_calls) == 1
    assert conn.open_calls[0]["confirmed"] is True
    assert _events(journal, "order_intent")[0]["autonomous"] is True
    assert _events(journal, "position_opened")[0]["autonomous"] is True


def test_live_mode_with_optin_but_locked_refuses(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn, engine = _live_engine(tmp_path, journal)
    # Opted in, but live was never unlocked: the live gate refuses.
    out = _tick(journal, engine,
                config=_cfg(mode="live", autonomous_live=True))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran"
    assert stage["counts"] == {"considered": 1, "executed": 0,
                               "refused": 1, "skipped": 0,
                               "cap_skipped": 0}
    assert stage["refused_reasons"] == {"live_not_authorized": 1}
    assert conn.open_calls == []
    refusals = _events(journal, "execution_refused")
    assert len(refusals) == 1
    assert refusals[0]["reason_category"] == "live_not_authorized"
    assert "not unlocked" in refusals[0]["reason"]
    assert refusals[0]["autonomous"] is True


def test_live_mode_with_optin_but_live_disabled_refuses(tmp_path,
                                                        stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn, engine = _live_engine(tmp_path, journal, live_enabled=False)
    engine.desk.unlock_live("I understand the risks")
    out = _tick(journal, engine,
                config=_cfg(mode="live", autonomous_live=True))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["counts"]["executed"] == 0
    assert stage["refused_reasons"] == {"live_not_authorized": 1}
    assert conn.open_calls == []
    assert "not enabled" in _events(journal, "execution_refused")[
        0]["reason"]


def test_halt_blocks_the_tick_and_the_engine(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn, engine = _live_engine(tmp_path, journal)
    engine.desk.unlock_live("I understand the risks")
    halt = pipeline.halt_path(journal_path=journal)
    halt.write_text("halt", encoding="utf-8")
    # Tick level: the kill switch stops the whole tick.
    out = _tick(journal, engine,
                config=_cfg(mode="live", autonomous_live=True))
    assert out["state"] == "halted"
    assert conn.open_calls == []
    assert _events(journal, "order_intent") == []
    # Engine level: the same switch refuses inside execute_setup.
    halt.unlink()
    halt.write_text("halt", encoding="utf-8")
    res = engine.execute_setup(
        {"setup_id": "qm_m5_native:XAUUSD:k1", "symbol": "XAUUSD",
         "market": "forex", "playbook": "qm_m5_native",
         "route": "qm_m5_native", "family": "reversal",
         "entry_timeframe": "5m", "direction": 1,
         "plan": _plan(), "evidence": {"atr": 4.0},
         "trigger": {"bar_ts": BASE, "price": 2000.0}},
        {"decision": "act", "reason_category": "quality",
         "chosen_scenario": "continuation", "expected_r": 0.4,
         "confidence": 0.5, "why": "x",
         "market_state": {"structure_class": "trend"}},
        autonomous=True)
    assert res["ok"] is False
    assert res["reason_category"] == "kill_switch"
    halt.unlink()


# ── the opt-in itself ────────────────────────────────────────────────

def test_autonomous_live_optin_needs_the_exact_phrase(tmp_path):
    journal = tmp_path / "j.jsonl"
    assert pipeline.autonomous_live_enabled(
        journal_path=journal) is False
    refused = pipeline.set_autonomous_live(
        "enable", journal_path=journal, now=BASE)
    assert refused["ok"] is False and refused["enabled"] is False
    assert "autonomous live trading" in refused["error"]
    refused = pipeline.set_autonomous_live(
        "enable", phrase="I understand the risks",
        journal_path=journal, now=BASE + 1)
    assert refused["ok"] is False  # the live unlock phrase is NOT it
    assert pipeline.autonomous_live_enabled(
        journal_path=journal) is False
    out = pipeline.set_autonomous_live(
        "enable", phrase=PHRASE, actor="owner",
        journal_path=journal, now=BASE + 2)
    assert out["ok"] is True and out["enabled"] is True
    state = pipeline.autonomous_live_state(journal_path=journal)
    assert state["enabled"] is True and state["actor"] == "owner"
    # A refused enable after opting in never silently opts out.
    refused = pipeline.set_autonomous_live(
        "enable", phrase="nope", journal_path=journal, now=BASE + 3)
    assert refused["ok"] is False and refused["enabled"] is True
    assert pipeline.autonomous_live_enabled(
        journal_path=journal) is True
    # Disable needs no phrase and is never refused.
    out = pipeline.set_autonomous_live(
        "disable", journal_path=journal, now=BASE + 4)
    assert out["ok"] is True and out["enabled"] is False
    assert pipeline.autonomous_live_enabled(
        journal_path=journal) is False
    # The env/config knob arms it with no journal event at all.
    cfg = _cfg(mode="live", autonomous_live=True)
    assert pipeline.autonomous_live_enabled(
        journal_path=journal, config=cfg) is True


# ── (iv) per-tick cap + daily budget ────────────────────────────────

def test_per_tick_cap_one_executes_one(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k1")
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k2")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k1")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k2")
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    out = _tick(journal, engine, config=_cfg(max_new_per_tick=1))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["counts"]["executed"] == 1
    assert stage["counts"]["cap_skipped"] == 1
    assert len(engine.desk.paper_positions()) == 1
    # The cap-skipped setup was NOT refused: no terminal refusal
    # record, so the next tick may still take it.
    refusals = _events(journal, "execution_refused")
    assert refusals == []
    assert "cap-skipped 1" in pipeline.render_tick(out)


def test_per_tick_cap_zero_is_stage_off(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    out = _tick(journal, engine, config=_cfg(max_new_per_tick=0))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "off"
    assert engine.desk.paper_positions() == []
    assert _events(journal, "execution_pass") == []


def test_daily_budget_exhausts_then_resets_next_day(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k1")
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k2")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k1")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k2")
    clock = _Clock()
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal, clock=clock)
    cfg = _cfg(daily_autonomous_budget=1)
    # Tick 1 opens one (the budget); the second setup is capped by
    # the day's remaining budget, not refused.
    out = _tick(journal, engine, now=BASE, config=cfg)
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["counts"]["executed"] == 1
    assert stage["counts"]["cap_skipped"] == 1
    assert pipeline.autonomous_opened_today(
        journal_path=journal, now=BASE) == 1
    # Tick 2, same day: the budget is exhausted — nothing opens.
    clock.now = BASE + 901
    out = _tick(journal, engine, now=BASE + 901, config=cfg)
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "budget_exhausted"
    assert "1/1 opened today" in stage["detail"]
    assert len(engine.desk.paper_positions()) == 1
    # The next UTC day the budget resets: the fold counts zero.
    assert pipeline.autonomous_opened_today(
        journal_path=journal, now=BASE + 86400) == 0
    clock.now = BASE + 86400
    out = _tick(journal, engine, now=BASE + 86400, config=cfg)
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran"
    assert stage["counts"]["executed"] == 1  # the second setup
    assert len(engine.desk.paper_positions()) == 2


def test_manual_opens_do_not_count_toward_the_budget(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k1")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k1")
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    # A manual open first: it must not consume the autonomous budget.
    rep = engine.execution_pass("XAUUSD", market="forex", read={})
    assert rep["counts"]["executed"] == 1  # setup k1, manual
    assert pipeline.autonomous_opened_today(
        journal_path=journal, now=BASE) == 0
    # Only now does the second setup arrive for the tick.
    _seed_setup(journal, sid="qm_m5_native:XAUUSD:k2")
    _seed_judgment(journal, sid="qm_m5_native:XAUUSD:k2")
    out = _tick(journal, engine,
                config=_cfg(daily_autonomous_budget=1))
    stage = out["stages"]["XAUUSD"]["execute"]
    assert stage["counts"]["executed"] == 1  # setup k2, autonomous
    assert pipeline.autonomous_opened_today(
        journal_path=journal, now=BASE) == 1


# ── (v) no re-execution on the next tick ─────────────────────────────

def test_executed_setup_is_not_reexecuted_next_tick(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    _seed_setup(journal)
    _seed_judgment(journal)
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    first = _tick(journal, engine, now=BASE)
    assert first["stages"]["XAUUSD"]["execute"]["counts"][
        "executed"] == 1
    second = _tick(journal, engine, now=BASE + 901)
    stage = second["stages"]["XAUUSD"]["execute"]
    assert stage["state"] == "ran"
    assert stage["counts"]["executed"] == 0
    assert stage["counts"]["skipped"] == 1  # open position
    assert len(_events(journal, "order_intent")) == 1
    assert len(engine.desk.paper_positions()) == 1


# ── rung failures report, never crash the tick ───────────────────────

def test_execute_stage_reports_unavailable_rungs(tmp_path, stages):
    journal = tmp_path / "j.jsonl"
    # No engine at all (vault seam failed upstream).
    out = _tick(journal, None)
    assert out["state"] == "ran"
    assert out["stages"]["XAUUSD"]["execute"]["state"] \
        == "rung_unavailable"
    # Bridge rung: no desk, no execution.
    conn = FakeConnector()
    engine = _engine(tmp_path, conn, journal=journal)
    engine.desk = None  # rung is now mt5_bridge by construction
    out = _tick(journal, engine, now=BASE + 1000)
    assert out["stages"]["XAUUSD"]["execute"]["state"] \
        == "rung_unavailable"
    assert _events(journal, "order_intent") == []


# ── brain + CLI surfaces ─────────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


def _tool(tmp_path):
    from nomorals.tools import trading as trading_tool

    settings = SimpleNamespace(
        home_path=tmp_path,
        trading=SimpleNamespace(enabled=True))
    context = SimpleNamespace(settings=settings, extras={})
    reg = _FakeRegistry(context)
    trading_tool.register(reg)
    return reg.tools["trading"], settings


def test_brain_autonomous_live_action(tmp_path, stages):
    trading, settings = _tool(tmp_path)
    journal = trading_journal.journal_path(settings)
    out = trading(action="pipeline_autonomous_live", state="enable")
    assert out["ok"] is False  # no phrase
    assert pipeline.autonomous_live_enabled(settings=settings) is False
    out = trading(action="pipeline_autonomous_live", state="enable",
                  confirm="I understand the risks")
    assert out["ok"] is False  # the live unlock phrase is not it
    out = trading(action="pipeline_autonomous_live", state="enable",
                  confirm=PHRASE)
    assert out["ok"] is True and out["enabled"] is True
    assert pipeline.autonomous_live_enabled(settings=settings) is True
    out = trading(action="pipeline_autonomous_live", state="disable")
    assert out["ok"] is True and out["enabled"] is False
    status = trading(action="pipeline_status")
    assert status["execution"]["autonomous_live"] is False
    assert "autonomous-live off" in status["rendered"]


def test_cli_autonomous_live_parse_and_dispatch(tmp_path, capsys,
                                               stages):
    from nomorals.cmdline.commands.trade import _cmd_trade
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(
        ["trade", "pipeline", "autonomous-live", "enable",
         "--confirm", PHRASE])
    assert args.trade_action == "pipeline"
    assert args.pipeline_action == "autonomous-live"
    assert args.state == "enable"
    assert args.confirm == PHRASE
    settings = SimpleNamespace(
        home_path=tmp_path,
        trading=SimpleNamespace(enabled=True))
    context = SimpleNamespace(settings=settings, extras={})
    args = argparse.Namespace(trade_action="pipeline",
                              pipeline_action="autonomous-live",
                              state="enable", confirm=PHRASE,
                              json=False)
    assert _cmd_trade(args, context) == 0
    assert pipeline.autonomous_live_enabled(settings=settings) is True
    # Without the phrase the dispatch fails honestly (exit 1).
    args = argparse.Namespace(trade_action="pipeline",
                              pipeline_action="autonomous-live",
                              state="enable", confirm="",
                              json=False)
    assert _cmd_trade(args, context) == 1
    assert "autonomous live trading" in capsys.readouterr().out
