"""Wave 17 G: sparks-ready privacy / identity.

Reproduces the 2026-12-23 screenshot shape: a Devon group of
18 ledger identities — Devon herself, another bot, one person
twice (Precious), raw phone / [SMD] numbers — where the claim
tick posted one giant per-identity "ready" list into the
group.  Pins: canonical person dedupe, bots/self/system/left
excluded, only actually-claimable faucets counted, personal
details by DM only, exactly one concise group summary with a
count + claim commands and no names/phones/raw ids, and the
off|nudge|auto modes per faucet.
"""
from __future__ import annotations

import re
import time

from nomorals.community.economy_jobs import (
    run_economy_claim_tick_once)
from nomorals.social.chat.group_surface import (
    GroupStore, GroupSurface)

NOW = time.time() - (time.time() % 86400) + 12 * 3600
G = "whatsapp:120363000000000000@g.us"

PHONE_RE = re.compile(r"\d{7,}")


def _member(name="", username="", **extra):
    row = {"name": name, "username": username,
           "message_count": 5, "last_seen": NOW - 3600,
           "joined_ts": NOW - 86400, "left_ts": None}
    row.update(extra)
    return row


def _screenshot_surface(tmp_path):
    """18 ledger identities, 12 canonical claimants.

    Excluded: Devon herself, Xauusd bot, a flagged bot, a
    system account, a member who left.  Precious appears
    twice (phone JID + @lid) and counts once.  Two members
    have no safe name (raw phone / [SMD] number) and must
    label as plain "member", never as their number.
    """
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    surface.update_settings(G, economy_enabled=True)
    claim = dict(surface.store.settings(G)["system_claim"])
    claim["designated"] = True
    surface.update_settings(G, system_claim=claim)
    # Wave 29: WhatsApp is an own-account surface — bulk DM
    # requires explicit per-group opt-in.  This fixture opts in
    # to keep pinning the wave-17 privacy shape; the default
    # (no opt-in -> pending + aggregate) is pinned in
    # test_wave29_sparks_regression.py.
    cfg = dict(surface.economy_claim_cfg(G))
    cfg["allow_userbot_dm"] = True
    surface.update_settings(G, economy_claims=cfg)
    members = {
        # Devon herself + bots + machinery + gone: never claim
        "2348000000001@s.whatsapp.net":
            _member("Nomorals-2.0 Devon"),
        "2348000000002@s.whatsapp.net": _member("Xauusd bot"),
        "2348000000003@s.whatsapp.net":
            _member("Helper", is_bot=True),
        "bank:treasury": _member("Bank"),
        "2348000000004@s.whatsapp.net":
            _member("Gone Person", left_ts=NOW - 100),
        # Precious, twice: phone JID and privacy LID
        "2348011111111@s.whatsapp.net": _member("Precious"),
        "998877665544@lid": _member("Precious"),
        # No safe display name: raw numbers only
        "2348022222222@s.whatsapp.net":
            _member("[SMD] +234 802 222 2222"),
        "2348033333333@s.whatsapp.net": _member(""),
        # Ordinary members
        "2348044444444@s.whatsapp.net": _member("Adaeze"),
        "2348055555555@s.whatsapp.net": _member("Bola"),
        "2348066666666@s.whatsapp.net": _member("Chidi"),
        "2348077777777@s.whatsapp.net": _member("Damilola"),
        "2348088888888@s.whatsapp.net": _member("Efe"),
        "2348099999999@s.whatsapp.net": _member("Funmi"),
        "2348101010101@s.whatsapp.net": _member("Gbenga"),
        "2348111111112@s.whatsapp.net": _member("Halima"),
        "2348121212121@s.whatsapp.net": _member("Ibrahim"),
    }
    assert len(members) == 18
    entry = surface.store.group(G)
    entry["members"] = members
    surface.store.save()
    assert surface.claim_state(G)["claimed"]
    return surface


class _Send:
    def __init__(self, fail_dms=False):
        self.sent = []
        self.fail_dms = fail_dms

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode=""):
        kind = getattr(chat, "kind", "")
        self.sent.append({
            "platform": platform, "kind": kind,
            "chat": getattr(chat, "chat_id", chat),
            "text": text, "buttons": buttons})
        if self.fail_dms and kind == "dm":
            return False
        return True

    @property
    def group(self):
        return [s for s in self.sent if s["kind"] == "group"]

    @property
    def dms(self):
        return [s for s in self.sent if s["kind"] == "dm"]


def test_screenshot_shape_one_summary_no_phones(tmp_path):
    surface = _screenshot_surface(tmp_path)
    people = surface.economy_claimants(G)
    # 18 identities -> 12 canonical claimants (Precious once;
    # Devon, 2 bots, bank, left member excluded)
    assert len(people) == 12
    labels = [p["label"] for p in people]
    assert labels.count("Precious") == 1
    assert labels.count("member") == 2  # phone/[SMD] fallbacks
    assert not any(PHONE_RE.search(label) for label in labels)

    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    # daily + mining nudge defaults: every claimant is ready
    assert summary["ready_members"] == 12
    assert summary["dm_nudged"] == 12
    assert summary["dm_failed"] == 0
    # ONE group message: count + claim commands, no roster
    assert len(send.group) == 1
    group_text = send.group[0]["text"]
    assert "12 members have sparks ready" in group_text
    assert "/daily" in group_text and "/mine" in group_text
    for leaked in ("Precious", "Adaeze", "Devon", "Xauusd",
                   "SMD", "@lid", "@s.whatsapp"):
        assert leaked not in group_text
    assert not PHONE_RE.search(group_text)
    # personal details: one DM per canonical person, with
    # their own faucets; Precious gets exactly one
    assert len(send.dms) == 12
    precious = [d for d in send.dms if "Precious" in d["text"]]
    assert len(precious) == 1
    assert "daily unclaimed" in precious[0]["text"]
    assert "mining ready" in precious[0]["text"]
    for dm in send.dms:
        assert "Devon" not in dm["text"]
        assert "Xauusd" not in dm["text"]
        assert not PHONE_RE.search(dm["text"])
    # second pass: stamps hold — no repeat summary, no DMs
    again = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send)
    assert again["dm_nudged"] == 0
    assert len(send.group) == 1
    assert len(send.dms) == 12


def test_modes_off_nudge_auto_and_audience(tmp_path):
    surface = _screenshot_surface(tmp_path)
    cfg = dict(surface.economy_claim_cfg(G))
    cfg.update({"quest": "off", "daily": "off",
                "mining": "auto"})
    surface.update_settings(G, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    # mining auto-claims once per canonical person (not per
    # identity, never for bots/self)
    assert summary["auto_claimed"] == 12
    assert len(send.group) == 1
    assert "auto-claimed" in send.group[0]["text"]
    assert not PHONE_RE.search(send.group[0]["text"])
    assert len(send.dms) == 12  # receipts, personal
    assert all("mining +" in d["text"] for d in send.dms)
    # ledger idempotency: a second pass pays nobody twice
    again = run_economy_claim_tick_once(
        surface=surface, now=NOW + 30, send=send)
    assert again["auto_claimed"] == 0

    # everything off: silence
    cfg.update({"mining": "off"})
    surface.update_settings(G, economy_claims=cfg)
    quiet = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW + 120, send=quiet)
    assert summary["ready_members"] == 0
    assert quiet.sent == []

    # summary-only audience: no DMs, one summary, stamps
    # commit on the summary so it does not repeat
    cfg.update({"daily": "nudge", "audience": "summary"})
    surface.update_settings(G, economy_claims=cfg)
    send2 = _Send()
    run_economy_claim_tick_once(
        surface=surface, now=NOW + 180, send=send2)
    assert send2.dms == []
    assert len(send2.group) == 1
    run_economy_claim_tick_once(
        surface=surface, now=NOW + 240, send=send2)
    assert len(send2.group) == 1

    # a legacy "group" audience never resurrects the roster:
    # it normalizes to the private default
    cfg.update({"audience": "group"})
    surface.update_settings(G, economy_claims=cfg)
    assert surface.economy_claim_cfg(G)["audience"] \
        == "dm+summary"


def test_canonical_claim_state_across_identities(tmp_path):
    """A daily claimed under one identity is claimed for the
    person; a quest completed under one and claimed under the
    other is done; neither is counted or nudged again."""
    surface = _screenshot_surface(tmp_path)
    # Precious claimed her daily under the phone identity
    result = surface.daily_claim(
        G, "2348011111111@s.whatsapp.net", now=NOW)
    assert result["ok"]
    cfg = dict(surface.economy_claim_cfg(G))
    cfg.update({"quest": "off", "daily": "nudge",
                "mining": "off"})
    surface.update_settings(G, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send)
    assert summary["ready_members"] == 11  # not Precious
    assert not any("Precious" in d["text"] for d in send.dms)
    assert "11 members have sparks ready" \
        in send.group[0]["text"]


def test_dm_failure_holds_stamp_and_summary_caps(tmp_path):
    surface = _screenshot_surface(tmp_path)
    cfg = dict(surface.economy_claim_cfg(G))
    cfg.update({"quest": "off"})
    surface.update_settings(G, economy_claims=cfg)
    failing = _Send(fail_dms=True)
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=failing)
    assert summary["dm_failed"] == 12
    assert summary["dm_nudged"] == 0
    assert len(failing.group) == 1  # summary still informs
    # stamps held: next pass retries the DMs, but the group
    # summary does not re-post inside its cooldown
    retry = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW + 900, send=retry)
    assert summary["dm_nudged"] == 12
    assert retry.group == []
    # and once delivered, everything is stamped quiet
    done = _Send()
    run_economy_claim_tick_once(
        surface=surface, now=NOW + 1800, send=done)
    assert done.sent == []


def test_same_name_distinct_people_stay_apart(tmp_path):
    """Name-only merging yields to contradictory proof: two
    Preciouses with distinct usernames are two claimants."""
    surface = _screenshot_surface(tmp_path)
    entry = surface.store.group(G)
    entry["members"]["2348011111111@s.whatsapp.net"][
        "username"] = "precious_one"
    entry["members"]["998877665544@lid"][
        "username"] = "precious_two"
    surface.store.save()
    labels = [p["label"] for p in surface.economy_claimants(G)]
    assert labels.count("Precious") == 2
