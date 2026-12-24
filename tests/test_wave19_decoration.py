"""Wave19 builder C: decoration remainder, enforced in owned code.

Pins: games_enabled verb + gate + purse refusal, captcha
question rotation (joins + failed attempts), goodbye_text,
rules truth lines, digest policy decision, and economy
notifications claimed exactly-once through the notification
ledger (aggregate card, suppressed events drop out, one group
summary, no phone/bot/self spam).  Isolated: tmp stores, fake
senders, in-memory ledger — no real traffic.
"""
from __future__ import annotations

import time

from nomorals.community.economy_jobs import (
    run_economy_claim_tick_once)
from nomorals.community.truth_matrix import (
    SETTING_TRUTH, digest_decision, digest_policy, game_gate,
    games_allowed)
from nomorals.social.chat.group_surface import (
    GroupStore, GroupSurface)
from nomorals.social.chat.notification_ledger import (
    NotificationLedger)

NOW = time.time() - (time.time() % 86400) + 12 * 3600
G = "telegram-bot:-100111"


def _surface(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    surface.update_settings(G, economy_enabled=True)
    entry = surface.store.group(G)
    entry["members"]["7"] = {"user_id": "7", "name": "Ada",
                             "username": "ada"}
    surface.store.save()
    assert surface.claim_state(G)["claimed"]
    return surface


class _Send:
    def __init__(self, ok=True):
        self.sent = []
        self.ok = ok

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode=""):
        self.sent.append({"platform": platform,
                          "chat": getattr(chat, "key", chat),
                          "text": text, "buttons": buttons})
        return self.ok


# ── games_enabled ─────────────────────────────────────────────

def test_games_verb_gate_and_purse(tmp_path):
    surface = _surface(tmp_path)
    assert surface.games_enabled(G) is True
    assert surface.game_gate(G, "trivia")["allowed"] is True
    out = surface.apply_setting_verb(G, "games", "off", by="admin")
    assert out["ok"] and out["value"] is False
    assert surface.games_enabled(G) is False
    gate = surface.game_gate(G, "trivia")
    assert gate["allowed"] is False
    assert "/gsettings games on" in gate["reply"]
    # purse side enforced in the surface itself
    surface.economy.verify_member(G, "7")
    assert surface.game_award(G, "7", 50, "trivia", now=NOW) == 0
    assert surface.economy.balance(G, "7") == 0
    assert surface.game_wager_available(G) is False
    assert surface.game_wager_debit(G, "7", 10, "stake") is False
    # wager credit never gated: settled money is not trapped
    assert surface.game_wager_credit(G, "7", 10, "push") == 10
    # tenant isolation: another group is untouched
    assert surface.games_enabled("telegram-bot:-100222") is True
    # report + usage + unknown verb falls through
    assert "off" in surface.apply_setting_verb(G, "games")["reply"]
    assert surface.apply_setting_verb(G, "games", "maybe")["ok"] \
        is False
    assert surface.apply_setting_verb(G, "flood", "off") is None
    surface.apply_setting_verb(G, "games", "on")
    assert surface.game_award(G, "7", 50, "trivia", now=NOW) == 50
    # predicate spellings cannot bypass the gate
    assert games_allowed({"games_enabled": "off"}) is False
    assert game_gate({"games_enabled": False})["allowed"] is False


# ── captcha rotation ──────────────────────────────────────────

def test_captcha_questions_rotate(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(
        G, captcha_mode="question",
        captcha_questions=[
            {"question": "colour of the sky?", "answer": "blue"},
            {"question": "two plus two?", "answer": "4"},
            {"question": "", "answer": "skipped"},
            {"question": "capital of France?", "answer": "paris"},
        ])
    asked = []
    for uid in ("11", "12", "13", "14"):
        hold = surface.captcha_hold(G, uid, now=NOW)
        assert hold["held"]
        asked.append(hold["challenge"])
    assert "sky" in asked[0] and "two plus" in asked[1]
    assert "France" in asked[2] and "sky" in asked[3]  # wraps
    # failed attempt rotates to the next question on the record
    res = surface.captcha_answer(G, "11", "green", now=NOW)
    assert res["state"] == "pending_captcha"
    assert res.get("rotated") and "two plus" in res["challenge"] \
        or "France" in res.get("challenge", "")
    # the rotated answer is the one that admits
    rec = surface.store.group(G)["captcha"]["11"]
    res = surface.captcha_answer(G, "11", rec["expected"], now=NOW)
    assert res["state"] == "admitted"
    # verb management
    out = surface.apply_setting_verb(
        G, "captcha-question", "add first pet? | rex")
    assert out["ok"] and len(out["value"]) == 5
    out = surface.apply_setting_verb(
        G, "captcha-question", "remove 5")
    assert out["ok"] and len(out["value"]) == 4
    assert surface.apply_setting_verb(
        G, "captcha-question", "add no separator")["ok"] is False


# ── goodbye_text ──────────────────────────────────────────────

def test_goodbye_text_custom_and_brace_safe(tmp_path):
    surface = _surface(tmp_path)
    surface.note_join(G, "7", name="Ada", ts=NOW)
    out = surface.apply_setting_verb(
        G, "goodbye", "Bye {member}, {group} will miss you {oops}")
    assert out["ok"]
    assert surface.store.settings(G)["goodbye_enabled"] is True
    text = surface.record_leave(G, "7", group_name="Room", ts=NOW)
    assert "Bye Ada, Room will miss you" in text
    surface.apply_setting_verb(G, "goodbye", "clear")
    surface.note_join(G, "7", name="Ada", ts=NOW)
    text = surface.record_leave(G, "7", group_name="Room", ts=NOW)
    assert "left Room" in text  # fixed template again
    surface.apply_setting_verb(G, "goodbye", "off")
    surface.note_join(G, "7", name="Ada", ts=NOW)
    assert surface.record_leave(G, "7", ts=NOW) == ""


# ── rules truth lines ─────────────────────────────────────────

def test_rules_text_truth_lines(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(G, rules=["Be kind"])
    text = surface.rules_text(G)
    assert "Be kind" in text
    assert "admins" in text  # prose labelled admin-enforced
    assert "Flood:" in text and "Repeats:" in text
    assert "Links: open" in text  # OFF stage named, not hidden
    assert "Word filters: none" in text
    mod = dict(surface.store.settings(G)["moderation"])
    mod["link_allowlist"] = ["example.com"]
    mod["word_filters"] = ["spamword"]
    surface.update_settings(G, moderation=mod)
    text = surface.rules_text(G)
    assert "example.com" in text and "Word filters: 1" in text


# ── digest policy ─────────────────────────────────────────────

def test_digest_policy_decision_and_verb(tmp_path):
    surface = _surface(tmp_path)
    assert surface.digest_policy(G) == "only-when-mentioned"
    assert surface.digest_decision(G)["included"] is False
    assert surface.digest_decision(G, mentions=1)["included"]
    assert surface.digest_decision(G, decisions=2)["included"]
    out = surface.apply_setting_verb(G, "digest", "never")
    assert out["ok"] and out["value"] == "never"
    assert surface.digest_decision(
        G, mentions=9, decisions=9)["included"] is False
    surface.apply_setting_verb(G, "digest", "always")
    assert surface.digest_decision(G)["included"] is True
    assert surface.apply_setting_verb(G, "digest", "sometimes")[
        "ok"] is False
    # pure helpers: corrupt values fail closed to the default
    assert digest_policy({"digest_policy": "junk"}) == \
        "only-when-mentioned"
    assert digest_decision(None, mentions=0)["included"] is False


# ── economy notifications via the ledger ──────────────────────

def _complete_quest(surface):
    econ = surface.economy
    econ.verify_member(G, "7")
    for _ in range(3):
        econ.record_activity(G, "7", "helpful_answer", now=NOW)


def test_economy_notifications_exactly_once_aggregate(tmp_path):
    surface = _surface(tmp_path)
    _complete_quest(surface)
    ledger = NotificationLedger(None)
    send = _Send()
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=ledger)
    assert first["ledger"] is True and first["auto_claimed"] == 1
    dms = [m for m in send.sent if m["chat"].endswith(":7")]
    assert len(dms) == 1  # ONE aggregated DM card
    assert "Helpful Hands" in dms[0]["text"]
    assert "/daily" in dms[0]["text"]
    assert "/mine" in dms[0]["text"]
    # wave 63: personally reached -> no aggregate echo
    group = [m for m in send.sent if m["chat"].endswith("-100111")]
    assert group == []
    # second pass (another surface/process sharing the ledger):
    # stamps + ledger agree — nothing re-sends
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send,
        notification_ledger=ledger)
    assert second["auto_claimed"] == 0 and len(send.sent) == 1


def test_economy_event_delivered_elsewhere_drops_out(tmp_path):
    surface = _surface(tmp_path)
    ledger = NotificationLedger(None)
    person = surface.economy_claimants(G)[0]
    # Another surface already delivered today's daily nudge.
    from nomorals.community.economy_jobs import claim_person_key

    claim = ledger.claim(
        person=("economy:telegram:-100111:"
                + claim_person_key("telegram-bot",
                                   person["dm_id"])),
        event_key=(f"id:economy:telegram:-100111:nudge:daily:"
                   f"{time.strftime('%Y-%m-%d', time.gmtime(NOW))}"),
        notification_class="sparks", surface="telegram-personal",
        now=NOW)
    assert claim.claimed
    ledger.mark_delivered(claim, surface="telegram-personal",
                          now=NOW)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=ledger)
    assert summary["dm_suppressed"] >= 1
    dms = [m for m in send.sent if m["chat"].endswith(":7")]
    assert len(dms) == 1  # mining nudge still rides the card
    assert "daily unclaimed" not in dms[0]["text"]
    assert "mining ready" in dms[0]["text"]


def test_economy_failed_dm_opens_one_failover(tmp_path):
    surface = _surface(tmp_path)
    ledger = NotificationLedger(None)
    bad = _Send(ok=False)
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=bad,
        notification_ledger=ledger)
    assert first["dm_failed"] == 1
    good = _Send()
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=good,
        notification_ledger=ledger)
    # failover DM delivered; aggregate suppressed (covered)
    assert second["dm_nudged"] == 1 and len(good.sent) == 1
    third = run_economy_claim_tick_once(
        surface=surface, now=NOW + 120, send=good,
        notification_ledger=ledger)
    assert third["dm_nudged"] == 0 and len(good.sent) == 1


def test_economy_no_phone_bot_self_spam(tmp_path):
    surface = _surface(tmp_path)
    entry = surface.store.group(G)
    entry["members"]["8"] = {"user_id": "8", "name": "+15551234567",
                             "username": ""}
    entry["members"]["9"] = {"user_id": "9", "name": "HelperBot",
                             "username": "helper_bot",
                             "is_bot": True}
    entry["members"]["10"] = {"user_id": "10", "name": "Devon",
                              "username": "devon", "is_self": True}
    surface.store.save()
    send = _Send()
    run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=NotificationLedger(None))
    blob = "\n".join(m["text"] for m in send.sent)
    assert "15551234567" not in blob
    assert "HelperBot" not in blob and "Devon" not in blob


def test_truth_matrix_verdicts_wave19():
    by_setting = {r["setting"]: r for r in SETTING_TRUTH}
    assert by_setting["captcha_questions"]["verdict"] == "enforced"
    assert by_setting["goodbye_text"]["verdict"] == "enforced"
    for name in ("games_enabled", "digest_policy",
                 "economy_claims notifications"):
        row = by_setting[name]
        assert row["verdict"] == "partial" and row["seam"], row
    assert not [r for r in SETTING_TRUTH
                if r["verdict"] == "decoration"]
