"""Wave-46 suite-campaign queue pins (fake legs only).

Product roots behind the shard1-chunk019/020/021 queue:
rob take clamped to the 10-25% law against a misbehaving
rng, Telegram injected session is the authoritative leg
(keep-alive never bypasses it; lock lazy for revived
adapters), skill-evolution schedule failures recorded.
"""
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))


def test_rob_take_clamped_against_misbehaving_rng(tmp_path):
    from nomorals.social.chat.group_surface import (
        GroupStore, GroupSurface)
    from tests.test_group_conflict import _mode, _seed, KEY
    from tests.frozen_clock import MIDDAY_TS

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    _mode(surface, KEY, "crime")
    _seed(surface, KEY, "66", 5000, name="Peer")
    _seed(surface, KEY, "77", 5000, name="PeerTwo")
    before = surface.economy.balance(KEY, "77")

    class WildRng:
        def random(self):
            return 0.0

        def uniform(self, a, b):
            return 1.0  # outside [a, b]: must not drain wallet

    out = surface.rob(KEY, "66", "77", rng=WildRng(),
                      now=MIDDAY_TS)
    assert out["ok"] and out["success"], out
    assert out["amount"] <= int(before * 0.25)
    assert surface.economy.balance(KEY, "77") >= before * 0.75


def test_telegram_injected_session_is_authoritative_leg():
    from nomorals.social.chat.telegram import TelegramBotAdapter
    ad = TelegramBotAdapter.__new__(TelegramBotAdapter)
    ad.token = "tok"
    ad.poll_timeout = 1
    calls = []

    class Sess:
        def post_json(self, url, params, timeout=None):
            calls.append(params)
            return SimpleNamespace(
                json=lambda: {"ok": True,
                              "result": {"message_id": 7}})

    ad._session = Sess()
    # No _api_conn_lock exists (revived adapter): the injected
    # leg must serve the call without touching a raw socket.
    assert ad._api("sendMessage", chat_id=1, text="hi") == {
        "message_id": 7}
    assert len(calls) == 1
    # Lazy lock builds exactly once and is stable.
    assert ad._api_lock() is ad._api_lock()


def test_skill_schedule_failure_recorded():
    from nomorals.agents import failures as af
    from nomorals.agents import skill_evolution as se

    class BoomDB:
        def query_one(self, *a, **k):
            raise RuntimeError("boom query")

        def execute(self, *a, **k):
            raise RuntimeError("boom query")

    af.clear_failures()
    ctx = SimpleNamespace(
        db=BoomDB(), extras={},
        settings=SimpleNamespace(
            improvement=SimpleNamespace(mode="off")))
    out = se.ensure_improvement_schedule(ctx)
    assert len(out) == 2 and all("error" in o for o in out)
    sites = [f.site for f in af.recent_failures()]
    assert "skill_evolution.ensure_schedule_query" in sites
    af.clear_failures()
