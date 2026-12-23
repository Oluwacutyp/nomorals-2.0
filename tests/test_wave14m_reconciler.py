"""Wave-14M final reconciler: pulse CLI verbs, stat-point owner
surface + startup sweep, finance feed tool verbs.

Isolated: temp workspace/NM_HOME, in-memory DB, fake frames only —
no network, no credentials, no real traffic.
"""
from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    yield


def _pulse_ctx(ws=None):
    ws = ws or tempfile.mkdtemp()
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=ws, pulse=None),
        router=None, db=None, extras={})


def _no_scheduler():
    sched = MagicMock()
    sched.list_jobs.return_value = []
    sched.add.return_value = {"id": "job-1"}
    return patch("nomorals.agents.scheduler.Scheduler",
                 return_value=sched)


# ── 1) pulse CLI: every verb parses, tz keyword form works ───────

@pytest.mark.parametrize("argv,action,rest", [
    (["pulse"], "status", []),
    (["pulse", "status"], "status", []),
    (["pulse", "config", "morning"], "config", ["morning"]),
    (["pulse", "set", "morning", "time", "07:00", "tz",
      "Africa/Lagos"], "set",
     ["morning", "time", "07:00", "tz", "Africa/Lagos"]),
    (["pulse", "add", "gym-brief", "05:30", "tz", "Africa/Lagos",
      "voice"], "add",
     ["gym-brief", "05:30", "tz", "Africa/Lagos", "voice"]),
    (["pulse", "remove", "gym-brief"], "remove", ["gym-brief"]),
    (["pulse", "rename", "morning", "First", "Light"], "rename",
     ["morning", "First", "Light"]),
    (["pulse", "voice", "morning", "off"], "voice",
     ["morning", "off"]),
    (["pulse", "on", "evening"], "on", ["evening"]),
    (["pulse", "off", "evening"], "off", ["evening"]),
    (["pulse", "policy", "catchup"], "policy", ["catchup"]),
    (["pulse", "catchup", "morning"], "catchup", ["morning"]),
    (["pulse", "run", "morning"], "run", ["morning"]),
    (["pulse", "ensure"], "ensure", []),
])
def test_pulse_cli_verbs_parse(argv, action, rest):
    from nomorals.cmdline.parser import parse_cli_args

    args = parse_cli_args(argv)
    assert args.command == "pulse"
    assert args.action == action
    assert args.rest == rest


def test_pulse_set_tz_keyword_form_applies():
    """`nm pulse set morning time 07:00 tz Africa/Lagos` end to end:
    parser -> handler -> durable prefs (the wave-14M style)."""
    from nomorals.agents import morning_pulse as mp
    from nomorals.cmdline.commands.pulse import _cmd_pulse
    from nomorals.cmdline.parser import parse_cli_args

    ctx = _pulse_ctx()
    args = parse_cli_args(
        ["pulse", "set", "morning", "time", "07:00", "tz",
         "Africa/Lagos"])
    with _no_scheduler():
        assert _cmd_pulse(args, ctx) == 0
    prefs = mp._slot_prefs(ctx, "morning")
    assert prefs["time"] == "07:00"
    assert prefs["timezone"] == "Africa/Lagos"
    # The bare-zone and timezone-keyword forms keep working too.
    with _no_scheduler():
        r = mp.handle_pulse_command(
            ctx, "set morning time 08:00 timezone America/Denver")
        assert r["ok"], r
        r = mp.handle_pulse_command(
            ctx, "set morning time 09:00 Africa/Lagos")
        assert r["ok"], r
    prefs = mp._slot_prefs(ctx, "morning")
    assert (prefs["time"], prefs["timezone"]) == \
        ("09:00", "Africa/Lagos")


def test_pulse_help_names_health_vs_editable():
    from nomorals.cmdline.parser import _parser, command_index

    help_text = {name: text for name, _a, text in command_index()}
    assert "status=health" in help_text["pulse"]
    assert "config=editable" in help_text["pulse"]
    sub = [a for a in _parser()._actions
           if getattr(a, "choices", None) and "pulse" in a.choices]
    pulse_help = sub[0].choices["pulse"].format_help()
    assert "HEALTH" in pulse_help and "EDITABLE" in pulse_help
    assert "tz Africa/Lagos" in pulse_help


def test_control_usage_strings_match_pulse_and_news_truth():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS, CONTROL_COMMANDS)

    pulse_usage = COMMAND_DETAILS["pulse"]["usage"]
    for verb in ("status", "config", "set", "add", "remove",
                 "rename", "voice", "on|off", "policy", "run",
                 "catchup", "ensure"):
        assert verb in pulse_usage, verb
    assert "health" in pulse_usage and "editable" in pulse_usage
    news_usage = COMMAND_DETAILS["news"]["usage"]
    for verb in ("run", "briefing", "poll", "brief", "status",
                 "interest", "pin", "unpin", "target", "original"):
        assert verb in news_usage, verb
    # Multi-word tails (pin <topic>, target ... for <scope>) must
    # not be arity-truncated.
    assert CONTROL_COMMANDS["news"][1] is None
    assert CONTROL_COMMANDS["pulse"][1] is None


# ── 2) stat points: owner tool + startup sweep ───────────────────

class _FakeRegistry:
    def __init__(self, context=None):
        self.tools = {}
        self.context = context

    def register(self, name, **kwargs):
        def _wrap(fn):
            self.tools[name] = (fn, kwargs)
            return fn

        return _wrap


def _games_registry(db):
    from nomorals.tools import games as games_tools

    registry = _FakeRegistry(context=SimpleNamespace(db=db))
    games_tools.register(registry)
    return registry


def test_games_stat_points_owner_tool_backfill_and_ledger():
    from nomorals.core.policy import Capability
    from nomorals.games.players import Player
    from nomorals.games.progression import xp_for_level
    from nomorals.games.stats import POINTS_PER_LEVEL, StatStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    registry = _games_registry(db)
    assert "games_stat_points" in registry.tools
    fn, spec = registry.tools["games_stat_points"]
    # Owner administration, same gate shape as trivia_bank_purge.
    assert spec["capability"] == Capability.DB_ADMIN

    ada = Player.from_sender("telegram", "456", "Ada")
    from nomorals.tools.games import _engine as _games_engine

    eng = _games_engine(registry)
    try:
        prof = eng.store.get_for(ada)
        prof.xp = xp_for_level(3)
        eng.store._upsert(prof)
        StatStore(db).set_levelup_pref(ada.key, mode="manual")

        out = fn(action="backfill")
        assert out["ok"] and out["points_granted"] == \
            2 * POINTS_PER_LEVEL, out
        again = fn(action="backfill")
        assert again["ok"] and again["points_granted"] == 0
        ledger = fn(action="ledger", name="Ada")
        assert ledger["ok"] and ledger["player"] == ada.key
        assert "backfill" in ledger["note"]
        assert fn(action="ledger", name="nobody")["ok"] is False
        assert fn(action="bogus")["ok"] is False
    finally:
        eng.shutdown()


def test_games_trivia_bank_action_is_reachable():
    """Regression: trivia_bank was dead code after profile's return,
    so the documented action answered 'unknown action'."""
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    registry = _games_registry(db)
    fn, _spec = registry.tools["games"]
    from nomorals.tools.games import _engine as _games_engine

    eng = _games_engine(registry)
    try:
        out = fn("trivia_bank", sub="status")
        assert out["ok"] is True, out
        refused = fn("trivia_bank", sub="purge")
        assert refused["ok"] is False
        assert "owner-only" in refused["error"]
    finally:
        eng.shutdown()


def test_engine_startup_sweep_backfills_owed_points():
    from nomorals.games.engine import GameEngine
    from nomorals.games.players import Player
    from nomorals.games.progression import xp_for_level
    from nomorals.games.stats import POINTS_PER_LEVEL, StatStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    eng = GameEngine(SimpleNamespace(db=db),
                     send=lambda chat, text: None)
    try:
        ada = Player.from_sender("telegram", "789", "Ada")
        prof = eng.store.get_for(ada)
        prof.xp = xp_for_level(2)
        eng.store._upsert(prof)
        StatStore(db).set_levelup_pref(ada.key, mode="manual")
        assert StatStore(db).get(ada.key).unspent == 0

        eng._maybe_backfill_stat_points(1_000_000.0)
        assert eng._stat_points_backfill["points_granted"] == \
            POINTS_PER_LEVEL
        assert StatStore(db).get(ada.key).unspent == \
            POINTS_PER_LEVEL
        # Throttled: an immediate second sweep is a no-op, and the
        # hourly one grants nothing more (exactly-once).
        eng._maybe_backfill_stat_points(1_000_100.0)
        eng._maybe_backfill_stat_points(1_000_000.0 + 3601)
        assert eng._stat_points_backfill["points_granted"] == 0
        assert StatStore(db).get(ada.key).unspent == \
            POINTS_PER_LEVEL
    finally:
        eng.shutdown()


# ── 3) finance feed verbs on the trading tool surfaces ───────────

def _feed_engine_with_quarantine():
    import time as _time

    from nomorals.finance.feed_validation import (
        FeedPolicy, SignalFeedEngine)

    now = _time.time()
    eng = SignalFeedEngine(FeedPolicy(recover_streak=1),
                           recorder=lambda *a, **k: None)
    eng.start(["XAUUSD", "EURUSD"], frames={
        "XAUUSD": [{"time": now, "open": 2650, "high": 2651,
                    "low": 2649, "close": 2650,
                    "spread": 9_000_000}],
        "EURUSD": [{"time": now, "bid": 1.0850, "ask": 1.0851}],
    }, now=now)
    assert eng.status(now=now)["quarantined"] == ["XAUUSD"]
    return eng


def test_feed_tool_action_status_override_retry():
    from nomorals.finance.feed_validation import feed_tool_action

    eng = _feed_engine_with_quarantine()
    status = feed_tool_action("feed_status", engine=eng)
    assert status["ok"] and status["quarantined"] == ["XAUUSD"]
    assert "DEGRADED" in status["text"]

    # Retry with no fresh frame: honest awaiting_frame, state and
    # retry counters untouched (no empty-ingest re-quarantine).
    before = eng.status()["symbols"]["XAUUSD"]
    retry = feed_tool_action("retry", "XAUUSD", engine=eng)
    assert retry["transition"] == "awaiting_frame"
    assert retry["status"] == "quarantined"
    after = eng.status()["symbols"]["XAUUSD"]
    assert after["retries"] == before["retries"]
    assert after["quarantines"] == before["quarantines"]

    over = feed_tool_action("force_include", "XAUUSD",
                            reason="owner call", engine=eng)
    assert over["ok"] and over["status"] == "force_included"
    assert eng.status()["force_included"] == ["XAUUSD"]
    rel = feed_tool_action("release_override", "XAUUSD", engine=eng)
    assert rel["ok"] and rel["status"] == "quarantined"
    assert feed_tool_action("force_include", "",
                            engine=eng)["ok"] is False
    assert feed_tool_action("bogus", "XAUUSD",
                            engine=eng)["ok"] is False


def test_finance_trade_feed_verbs_need_no_connector(monkeypatch):
    from nomorals.finance import feed_validation as fv
    from nomorals.finance.tools import register

    eng = _feed_engine_with_quarantine()
    monkeypatch.setattr(fv, "_default_engine", eng)
    registry = _FakeRegistry(context=SimpleNamespace())
    register(registry)
    fn, _spec = registry.tools["finance_trade"]
    # Context-first family: the fake registry does not bind context,
    # so pass it the way _ContextBoundRegistry would.
    status = fn(SimpleNamespace(), action="feed_status")
    assert status["ok"] and status["quarantined"] == ["XAUUSD"]
    over = fn(SimpleNamespace(), action="force_include",
              instrument="XAUUSD", reason="owner call")
    assert over["ok"] and over["status"] == "force_included"
    retry = fn(SimpleNamespace(), action="retry",
               instrument="XAUUSD")
    assert retry["transition"] == "awaiting_frame"


def test_trading_tool_feed_verbs(monkeypatch):
    from nomorals.finance import feed_validation as fv
    from nomorals.tools.trading import register

    eng = _feed_engine_with_quarantine()
    monkeypatch.setattr(fv, "_default_engine", eng)
    registry = _FakeRegistry(context=SimpleNamespace(
        settings=SimpleNamespace(
            trading=SimpleNamespace(enabled=False))))
    register(registry)
    fn, spec = registry.tools["trading"]
    assert "feed_status" in spec["parameters"]["action"]
    # Feed verbs stay available with trading disabled (doctor/kill
    # class: reads + recorded owner override, never an order).
    status = fn("feed_status")
    assert status["ok"] and status["quarantined"] == ["XAUUSD"]
    over = fn("force_include", symbol="XAUUSD", reason="owner")
    assert over["ok"] and over["status"] == "force_included"


def test_model_is_mock_reads_real_router_shape():
    """Regression: brain_dispatch read router.providers as a list;
    the real LLMRouter exposes a method, so a live router read as
    mock. The canonical llm-layer check accepts both shapes."""
    from nomorals.agents.partner.brain_dispatch import (
        brain_available, model_is_mock)
    from nomorals.llm.brain import model_is_mock as canonical

    class MethodRouter:  # LLMRouter shape
        def __init__(self, names):
            self._names = names

        def providers(self):
            return list(self._names)

    class ListRouter:  # test-double shape
        def __init__(self, names):
            self.providers = list(names)

    for router_cls in (MethodRouter, ListRouter):
        live = SimpleNamespace(router=router_cls(["groq", "mock"]))
        mock = SimpleNamespace(router=router_cls(["mock"]))
        assert canonical(live) is False
        assert model_is_mock(live) is False
        assert brain_available(live) is True
        assert canonical(mock) is True
        assert brain_available(mock) is False
    assert canonical(SimpleNamespace(router=None)) is True
    assert canonical(None) is True
