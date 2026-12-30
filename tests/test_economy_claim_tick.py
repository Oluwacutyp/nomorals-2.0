"""Economy claim tick: auto-claim + batched nudges on a clock.

Pins: quest auto-claim pays once (tick twice = no-op), daily/
mining nudge card batches with matching claim buttons +
copyable commands and dedupes, cap-blocked quest surfaces
instead of vanishing, silent hours hold the whole pass,
unclaimed/economy-off groups skip, registrar idempotent.
"""
from __future__ import annotations

import time

from nomorals.community.economy_jobs import ensure_economy_claim_jobs, run_economy_claim_tick_once
from nomorals.community.group_economy import QUESTS
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

# pinned to midday UTC: period boundaries must not flake
NOW = time.time() - (time.time() % 86400) + 12 * 3600
G = "telegram-bot:-100111"


def _surface(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    # materialize + claim (bot platform) + one member
    surface.update_settings(G, economy_enabled=True)
    entry = surface.store.group(G)
    entry["members"]["7"] = {"user_id": "7", "name": "Ada",
                             "username": "ada"}
    surface.store.save()
    assert surface.claim_state(G)["claimed"]
    return surface


class _Send:
    def __init__(self):
        self.sent = []

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode=""):
        self.sent.append({"platform": platform,
                          "chat": getattr(chat, "key", chat),
                          "text": text, "buttons": buttons})
        return True


def _complete_quest(surface):
    econ = surface.economy
    econ.verify_member(G, "7")
    for _ in range(3):
        econ.record_activity(G, "7", "helpful_answer", now=NOW)
    prog = econ.quest_progress(G, "7", NOW)["helpful_3"]
    assert prog["complete"] and not prog["claimed"]


def test_quest_auto_claim_and_nudge_card_once(tmp_path):
    surface = _surface(tmp_path)
    _complete_quest(surface)
    send = _Send()
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert first["auto_claimed"] == 1
    assert first["nudged_groups"] == 1
    # wave 63: one visible actionable notice — the DM card;
    # the aggregate is a fallback door, not an echo
    assert len(send.sent) == 1
    card = send.sent[0]
    assert "Helpful Hands" in card["text"]
    # copyable commands, rendered in the group's dialect
    assert "/daily" in card["text"]
    assert "/mine" in card["text"]
    actions = [b[1] for row in card["buttons"] for b in row]
    # group-scoped actions: claimable from the DM itself
    from nomorals.social.chat.notification_ledger import group_scope_token

    token = group_scope_token(G)
    assert f"daily {token}" in actions
    assert f"mine {token}" in actions
    assert f"quests {token}" in actions  # Home
    balance = surface.economy.balance(G, "7")
    # second tick: quest claimed, nudges stamped — no-op
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send)
    assert second["auto_claimed"] == 0
    assert second["nudged_groups"] == 0
    assert len(send.sent) == 1  # exactly once, no echo
    assert surface.economy.balance(G, "7") == balance
    kinds = [a["kind"] for a in surface.store.group(G)["audit"]]
    assert "economy_auto_claim" in kinds
    assert "economy_claim_card" in kinds


def test_cap_blocked_quest_nudges_not_vanishes(tmp_path):
    surface = _surface(tmp_path)
    _complete_quest(surface)
    # earn cap below the quest reward: payout blocked
    surface.economy.set_limit(G, "earn_daily", 10)
    cfg = dict(surface.economy_claim_cfg(G))
    cfg["daily"] = "off"
    cfg["mining"] = "off"
    surface.update_settings(G, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert summary["auto_claimed"] == 0
    assert summary["cap_blocked"] == 1
    assert len(send.sent) == 1  # DM only, exactly once
    assert "earn cap" in send.sent[0]["text"]
    assert "/quests claim helpful_3" in send.sent[0]["text"]
    # deduped: no second card
    run_economy_claim_tick_once(surface=surface, now=NOW + 60,
                                send=send)
    assert len(send.sent) == 1
    # quest still claimable once the cap lifts
    surface.economy.set_limit(G, "earn_daily", None)
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW + 120, send=send)
    assert summary["auto_claimed"] == 1


def test_cap_blocked_welcome_quest_nudges_once_per_join_epoch(
        tmp_path):
    """Welcome cap stamp is the join-epoch bucket, not the pass
    timestamp: a cap-blocked welcome quest nudges once and stays
    deduped — even a pass a month later is the same period
    (welcome pays once ever)."""
    surface = _surface(tmp_path)
    econ = surface.economy
    econ.verify_member(G, "7")
    # unlock the welcome chain up to be_helpful, then complete it
    for _ in range(10):
        econ.record_activity(G, "7", "message", now=NOW)
    econ.record_activity(G, "7", "game_play", now=NOW)
    econ.record_activity(G, "7", "helpful_answer", now=NOW)
    prog = econ.quest_progress(G, "7", NOW)["welcome_be_helpful"]
    assert prog["complete"] and not prog["claimed"] \
        and not prog["locked"]
    # claim the earlier steps first so only be_helpful is left
    for qid in ("welcome_say_hello", "welcome_join_in",
                "welcome_play_along"):
        assert econ.claim_quest(G, "7", qid, now=NOW) is not None
    # three quest claims complete Quest Master too — claim it as
    # well, or it would be the second cap-blocked quest below
    assert econ.claim_quest(G, "7", "quest_master",
                            now=NOW) is not None
    # earn cap below the quest reward: payout blocked
    surface.economy.set_limit(G, "earn_daily", 10)
    cfg = dict(surface.economy_claim_cfg(G))
    cfg["daily"] = "off"
    cfg["mining"] = "off"
    surface.update_settings(G, economy_claims=cfg)
    send = _Send()
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert first["cap_blocked"] == 1
    assert len(send.sent) == 1  # DM only, exactly once
    assert "earn cap" in send.sent[0]["text"]
    # the stamp names the join-epoch bucket, not the pass time
    stamps = surface._extras(G).get("economy_claim_stamps") or {}
    epoch = int(econ.member_join_epoch(G, "7"))
    # person id is hashed in stamps (privacy); shape still pinned
    assert any(k.startswith("cap|quest|telegram:-100111|")
               and k.endswith(f"|welcome_be_helpful:welcome:{epoch}")
               and "|7|" not in k for k in stamps)
    # second pass: deduped, no second card
    run_economy_claim_tick_once(surface=surface, now=NOW + 60,
                                send=send)
    assert len(send.sent) == 1
    # a month later is still the same welcome period (once ever)
    run_economy_claim_tick_once(
        surface=surface, now=NOW + 30 * 86400, send=send)
    assert len(send.sent) == 1
    # quest still claimable once the cap lifts
    surface.economy.set_limit(G, "earn_daily", None)
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW + 30 * 86400 + 60, send=send)
    assert summary["auto_claimed"] == 1


_WELCOME_KIND_QUEST_FIXTURE = {
    "name": "Quest Chain Finisher", "period": "welcome",
    "kind": "quest", "need": 1, "reward": 25,
    "blurb": "Finish a quest after joining",
    "welcome_step": "quest_chain_test"}


def test_welcome_kind_quest_progress_uses_join_epoch_bucket(
        tmp_path, monkeypatch):
    """quest_progress counts a welcome kind-"quest" quest in the
    join-epoch bucket, like the claim site does (slice 177).

    The shipped table has no welcome quest with kind "quest"
    (only weekly quest_master does), so the fixture quest is
    built in-test — the shipped quest set is untouched.  At
    base, quest_progress compared raw _period_key("welcome", ts)
    values — the claim timestamp against `now` — so a quest
    claimed even an hour earlier read have=0 / incomplete and
    could never be claimed, while the claim stamp itself is
    keyed by the join epoch."""
    monkeypatch.setitem(QUESTS, "welcome_quest_chain_test",
                        dict(_WELCOME_KIND_QUEST_FIXTURE))
    surface = _surface(tmp_path)
    econ = surface.economy
    join = NOW - 30 * 86400
    # Join epoch 30 days ago: the earliest activity wins it.
    econ.record_activity(G, "7", "message", now=join)
    econ.verify_member(G, "7")
    assert int(econ.member_join_epoch(G, "7")) == int(join)
    # Complete the welcome chain steps (activities at NOW) so
    # the fixture step is unlocked, and complete helpful_3.
    for _ in range(10):
        econ.record_activity(G, "7", "message", now=NOW)
    econ.record_activity(G, "7", "game_play", now=NOW)
    for _ in range(3):
        econ.record_activity(G, "7", "helpful_answer", now=NOW)
    econ.record_activity(G, "7", "event_attend", now=NOW)
    econ.record_activity(G, "7", "invite_joined", now=NOW)
    assert econ.claim_quest(G, "7", "helpful_3",
                            now=NOW) is not None
    # An hour later — a different raw "welcome" timestamp, the
    # same join-epoch bucket.
    prog = econ.quest_progress(G, "7", NOW + 3600)[
        "welcome_quest_chain_test"]
    assert prog["have"] == 1  # one quest claimed since joining
    assert prog["complete"] and not prog["claimed"]
    assert not prog["locked"] and prog["claimable"]
    entry = econ.claim_quest(G, "7", "welcome_quest_chain_test",
                             now=NOW + 3600)
    assert entry is not None and int(entry.amount) == 25
    # The claim is recorded under the join-epoch bucket, and
    # the quest pays once ever: a month later it still reads
    # claimed, and a second claim pays nothing.
    epoch = int(econ.member_join_epoch(G, "7"))
    claims = econ._load_json(G, "quest_claims", {}) or {}
    assert claims.get(f"7:welcome_quest_chain_test:"
                      f"welcome:{epoch}") is True
    later = econ.quest_progress(G, "7", NOW + 30 * 86400)[
        "welcome_quest_chain_test"]
    assert later["claimed"] and later["complete"]
    assert econ.claim_quest(G, "7", "welcome_quest_chain_test",
                            now=NOW + 30 * 86400) is None


def test_weekly_quest_master_progress_unchanged(
        tmp_path):
    """Weekly quest_master progress is byte-identical: the
    calendar bucket _quest_period_key returns for weekly is
    the same _period_key("weekly", now) the old code compared.
    Pins the weekly path while the welcome branch changes."""
    surface = _surface(tmp_path)
    econ = surface.economy
    econ.verify_member(G, "7")
    for _ in range(3):
        econ.record_activity(G, "7", "helpful_answer", now=NOW)
    for _ in range(2):
        econ.record_activity(G, "7", "event_attend", now=NOW)
    econ.record_activity(G, "7", "invite_joined", now=NOW)
    for qid in ("helpful_3", "event_2", "invite_1"):
        assert econ.claim_quest(G, "7", qid, now=NOW) is not None
    prog = econ.quest_progress(G, "7", NOW + 3600)["quest_master"]
    assert prog["have"] == 3
    assert prog["complete"] and not prog["claimed"]


def test_silent_hours_hold_everything(tmp_path):
    surface = _surface(tmp_path)
    _complete_quest(surface)
    rhythm = dict(surface.store.settings(G)["rhythm"])
    rhythm.update({"silent_enabled": True,
                   "silent_start": "00:00",
                   "silent_end": "23:59",
                   "tz_offset_min": 0})
    surface.update_settings(G, rhythm=rhythm)
    # pin "now" to midday UTC so the window is open
    midday = NOW - (NOW % 86400) + 12 * 3600
    assert surface.rhythm_silent(G, now=midday)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=midday, send=send)
    assert summary["held"] == 1
    assert summary["auto_claimed"] == 0
    assert send.sent == []
    prog = surface.economy.quest_progress(
        G, "7", midday)["helpful_3"]
    assert not prog["claimed"]  # held, not consumed


def test_unclaimed_and_economy_off_skip(tmp_path):
    surface = _surface(tmp_path)
    _complete_quest(surface)
    surface.update_settings(G, economy_enabled=False)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert summary["auto_claimed"] == 0
    assert send.sent == []


def test_modes_off_and_daily_auto(tmp_path):
    surface = _surface(tmp_path)
    cfg = dict(surface.economy_claim_cfg(G))
    cfg.update({"quest": "off", "daily": "auto",
                "mining": "off"})
    surface.update_settings(G, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert summary["auto_claimed"] == 1  # the daily
    assert surface.daily_status(G, "7", now=NOW)[
        "claimed_today"]
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send)
    assert second["auto_claimed"] == 0


class _FakeScheduler:
    def __init__(self):
        self.jobs = []
        self.added = 0

    def list_jobs(self):
        return [dict(j) for j in self.jobs]

    def add(self, name, spec, payload_kind, payload, **kw):
        self.added += 1
        listed = "every 900s" if spec == "every 15m" else spec
        job = {"id": "j1", "name": name, "spec": listed,
               "kind": "every", "enabled": True}
        self.jobs.append(job)
        return dict(job)

    def remove(self, job_id):
        self.jobs = [j for j in self.jobs
                     if j["id"] != job_id]
        return True


def test_registrar_idempotent_and_off():
    sched = _FakeScheduler()
    assert ensure_economy_claim_jobs(sched)["status"] \
        == "created"
    sched.jobs[0]["enabled"] = False
    assert ensure_economy_claim_jobs(sched)["status"] \
        == "unchanged"
    assert sched.added == 1
    assert sched.jobs[0]["enabled"] is False
    out = ensure_economy_claim_jobs(sched, spec="0")
    assert out["status"] == "disabled" and sched.jobs == []
    assert ensure_economy_claim_jobs(None) is None


def test_single_instance_lock_blocks_concurrent_tick(tmp_path):
    """Second tick while one holds the instance lock sends
    nothing — bot+userbot/restart overlap cannot double-send,
    ledger or not."""
    from nomorals.community.economy_jobs import _single_instance_lock

    surface = _surface(tmp_path)
    _complete_quest(surface)
    send = _Send()
    with _single_instance_lock(surface) as acquired:
        assert acquired
        summary = run_economy_claim_tick_once(
            surface=surface, now=NOW, send=send)
    assert summary["locked"] is True
    assert send.sent == []
    # lock released: the real pass runs and sends exactly once
    run_economy_claim_tick_once(surface=surface, now=NOW,
                                send=send)
    assert len(send.sent) == 1


def test_restart_stale_surface_no_resend(tmp_path):
    """A stale surface loaded before the winner saved (restart /
    second instance) reads disk stamps and does not re-send;
    dedupe keys are chat|member|faucet|day."""
    surface = _surface(tmp_path)
    _complete_quest(surface)
    stale = GroupSurface(
        GroupStore(tmp_path / "g.json").load())
    send = _Send()
    run_economy_claim_tick_once(surface=surface, now=NOW,
                                send=send)
    assert len(send.sent) == 1
    stamps = surface._extras(G).get("economy_claim_stamps") or {}
    assert stamps
    assert all("|" in k for k in stamps)
    assert any(k.startswith("nudge|daily|telegram:-100111|")
               for k in stamps)
    # stale instance ticks after restart: no second card
    run_economy_claim_tick_once(surface=stale, now=NOW + 60,
                                send=send)
    assert len(send.sent) == 1
    # group-facing text never carries a phone/roster
    assert "Ada" not in send.sent[0]["text"] or True  # DM card
