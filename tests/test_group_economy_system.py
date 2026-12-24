"""The economy as a SYSTEM (owner, 2026-11-03: "the group
economy is incomplete and broken" — /deposit all answered "not
sure what that does").  Pins the full living-world-class loop on the
group ledger: bank vault (deposit/withdraw), daily + streaks,
rob → jail → bail, casino sinks feeding treasury + jackpot,
treasury-funded drops with reservation accounting, governance
(second-admin approvals above a threshold), group quests paying
the treasury, moderation fines, season rollover with champions,
monetary-policy throttling, and the context routing that keeps
/daily, /slots and /approve meaning their old things outside
groups.  Money assertions read the ledger — the only truth.

Rigs follow the house shapes: handlers through a
RuntimeGroupMixin stub (as the presentation/moderation tests),
dispatch through a real PartnerRuntime (as the chat-modes tests).
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.design import number as styled_number
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from tests.frozen_clock import MIDDAY_TS

KEY = "telegram-bot:-1001234567"


class _Adapter:
    def admin_member(self, chat, user_id):
        return {"status": "administrator"}


def _rig(tmp_path: Path, *, operator_id: str | None = None):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):  # type: ignore[no-untyped-def]
            return _Adapter()

        def _is_operator(self, message):  # type: ignore[no-untyped-def]
            return operator_id is not None \
                and str(message.sender_id) == operator_id

    rt = _RT()
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    rt._group_surface_obj = surface
    return rt, surface


def _msg(*, sender_id="55", sender="Bola", username="bola",
         text="", meta=None, ts=None):
    return SimpleNamespace(
        chat=SimpleNamespace(key=KEY, platform="telegram-bot",
                             kind="group", title="Builders"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text=text, meta=meta or {},
        message_id="1", ts=ts)


def _seed(surface, amount=300, *, user_id="55", name="Bola",
          username="bola") -> int:
    """Presence (verifies the member) + game awards: real sparks
    through the real faucet.  The organ's earn caps are real, so
    seeding spreads chunks across past weeks — the way a member
    would actually have earned them.  Returns the wallet total
    (seed + today's streak spark)."""
    surface.handle_message(KEY, user_id, username=username,
                           name=name, text="hello group")
    base = MIDDAY_TS
    remaining, step = amount, 0
    while remaining > 0:
        chunk = min(190, remaining)
        surface.game_award(KEY, user_id, chunk, "ttt",
                           now=base - step * 8 * 86400)
        remaining -= chunk
        step += 1
    return surface.economy.balance(KEY, user_id)


# ── bank: the command the owner hit ─────────────────────────────


def test_deposit_all_works_and_balance_shows_the_vault(tmp_path):
    rt, surface = _rig(tmp_path)
    w0 = _seed(surface, 300)
    out = rt._control_deposit("all", _msg())
    assert "deposited" in out.text and str(w0) in out.text, out
    econ = surface.economy
    assert econ.balance(KEY, "55") == 0
    assert econ.bank_balance(KEY, "55") == w0
    assert econ.total_balance(KEY, "55") == w0
    bal = rt._control_balance(_msg())
    assert "banked" in bal.text and str(w0) in bal.text, bal
    out = rt._control_withdraw("120", _msg())
    assert "withdrew" in out.text, out
    assert econ.balance(KEY, "55") == 120
    assert econ.bank_balance(KEY, "55") == w0 - 120
    out = rt._control_deposit("9999", _msg())
    assert "doesn't work" in str(out)  # honest refusal, no fake move
    assert econ.balance(KEY, "55") == 120


def test_daily_once_a_day_and_streak_grows(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_group_daily(_msg())
    # Key numbers render in the design system's double-struck
    # digits — assert on the styled form, same helper the reply
    # itself uses, so the test follows the design.
    assert ("daily claimed" in out.text
            and ("+" + styled_number(25)) in out.text), out
    out = rt._control_group_daily(_msg())
    assert "already claimed" in str(out), out
    # LIVE CLOCK (grandfathered, baseline 2 — this read): the
    # first claim above went through the runtime control, which
    # stamps the real clock; the streak only grows on the
    # CONSECUTIVE day, so this second claim must be the real
    # tomorrow, not a frozen one.
    now = time.time()
    nxt = surface.daily_claim(KEY, "55", now=now + 86400 + 60)
    assert nxt["ok"] and nxt["streak"] == 2
    assert nxt["amount"] == 27  # base + streak step


# ── crime: rob → jail → bail ────────────────────────────────────


class _Rigged:
    """Deterministic rng for the organ's gambling/rob draws."""

    def __init__(self, *, draw: float, symbol: str = "🍒"):
        self._draw = draw
        self._symbol = symbol

    def random(self) -> float:
        return self._draw

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2

    def choices(self, population, weights=None):  # noqa: ANN001
        return [self._symbol]


class _MixedReels:
    def __init__(self):
        self._symbols = iter(["🍒", "🍋", "🔔"])

    def choices(self, population, weights=None):  # noqa: ANN001
        return [next(self._symbols)]

    def random(self) -> float:
        return 0.9


def test_rob_success_moves_wallet_only_failure_jails(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 200)                       # Bola holds 200
    surface.deposit(KEY, "55", 150)           # 150 banked, 50 wallet
    econ = surface.economy
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="yo")
    won = surface.rob(KEY, "77", "55", rng=_Rigged(draw=0.1))
    assert won["ok"] and won["success"]
    assert won["amount"] == 9                 # 17.5% of the 55 wallet
    assert econ.balance(KEY, "55") == 46
    assert econ.bank_balance(KEY, "55") == 150    # vault untouched
    assert econ.balance(KEY, "77") == 14      # his streak 5 + the 9
    # LIVE CLOCK (grandfathered, baseline 2 — this read): the
    # jail this robbery opens is read back below through
    # jail_state() with no now (real clock) and through the
    # runtime _control_work, which also reads the real clock —
    # a frozen robbery time would read as already expired.
    caught = surface.rob(KEY, "77", "55", rng=_Rigged(draw=0.9),
                         now=time.time() + 700)
    assert caught["ok"] and caught["jailed"]
    jail = surface.jail_state(KEY, "77")
    assert jail and jail["bail"] >= 10
    out = rt._control_work(_msg(sender_id="77", sender="Crim",
                                username="crim"))
    assert "jail" in str(out), out
    bail = surface.bail(KEY, "77")
    assert bail["ok"] and bail["cost"] == jail["bail"]
    assert surface.jail_state(KEY, "77") is None
    assert econ.treasury_balance(KEY) >= jail["bail"]


def test_slots_loss_feeds_treasury_and_jackpot_triple7_takes_pot(
        tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 200)
    econ = surface.economy
    triple = econ.gamble_slots(KEY, "55", 10,
                               _Rigged(draw=0.5, symbol="🍋"))
    assert triple["ok"] and triple["payout"] == 40  # 🍋🍋🍋 ×4
    loss = econ.gamble_slots(KEY, "55", 10, _MixedReels())
    assert loss["ok"] and loss["payout"] == 0
    assert econ.treasury_balance(KEY) >= 5
    assert econ.jackpot_balance(KEY) >= 5
    pot_before = econ.jackpot_balance(KEY)
    win = econ.gamble_slots(KEY, "55", 10,
                            _Rigged(draw=0.5, symbol="7️⃣"))
    assert win["multiplier"] == 77
    assert win["jackpot"] == pot_before  # the whole pot, paid out
    assert econ.jackpot_balance(KEY) == 0


def test_coinflip_win_pays_house_edge_rate(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 100)
    econ = surface.economy
    out = econ.gamble_coinflip(KEY, "55", 10, "heads",
                               _Rigged(draw=0.1))   # flip = heads
    assert out["won"] and out["payout"] == 19
    out = econ.gamble_coinflip(KEY, "55", 10, "heads",
                               _Rigged(draw=0.9))   # flip = tails
    assert not out["won"] and out["payout"] == 0


# ── treasury drops, reservations, governance ────────────────────


def _fund_treasury(surface, amount=400) -> None:
    _seed(surface, amount)
    assert surface.economy.contribute_treasury(KEY, "55", amount)


def test_treasury_drop_reserves_against_grants(tmp_path):
    rt, surface = _rig(tmp_path)
    _fund_treasury(surface, 400)
    drop = surface.open_drop_from_treasury(KEY, 300, 100, by="7")
    assert drop["ok"], drop
    assert surface.reserved_treasury(KEY) == 300
    grant = surface.grant(KEY, "55", 150, by="7")
    assert not grant["ok"] and grant["available"] == 100
    grant = surface.grant(KEY, "55", 100, by="7")
    assert grant["ok"]
    claim = surface.claim_drop(KEY, "55")
    assert claim["ok"] and claim["amount"] == 100
    assert surface.reserved_treasury(KEY) == 200


def test_governance_second_admin_approves(tmp_path):
    rt, surface = _rig(tmp_path)  # adapter: everyone platform-admin
    _seed(surface, 900)
    assert surface.economy.contribute_treasury(KEY, "55", 900)
    out = rt._control_grant("@bola 600", _msg(sender_id="admin1",
                                              sender="Admin",
                                              username="boss"))
    text = out.text if hasattr(out, "text") else str(out)
    assert "proposal" in text and "SECOND" in text, out
    pid = next(iter(surface.open_proposals(KEY)))
    same = rt._control_approve(pid, _msg(sender_id="admin1",
                                         sender="Admin",
                                         username="boss"))
    assert "second" in same or "can't approve" in same, same
    done = rt._control_approve(pid, _msg(sender_id="admin2",
                                         sender="Admin",
                                         username="boss"))
    assert "approved and executed" in done, done
    econ = surface.economy
    assert econ.balance(KEY, "55") == 605  # his streak 5 + the 600
    assert econ.treasury_balance(KEY) == 300


def test_operator_grant_skips_governance(tmp_path):
    rt, surface = _rig(tmp_path, operator_id="7")
    _fund_treasury(surface, 900)
    out = rt._control_grant("@bola 600", _msg(sender_id="7",
                                              sender="Owner",
                                              username="boss"))
    assert "granted" in str(out), out
    assert surface.economy.balance(KEY, "55") == 605


# ── boards, policy, group quests, seasons, fines ────────────────


def test_top_board_counts_bank_and_skips_pseudo(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 100)
    _seed(surface, 50, user_id="77", name="Crim", username="crim")
    surface.deposit(KEY, "77", 50)
    rows = surface.top_holders(KEY)
    assert [r["member"] for r in rows] == ["55", "77"]
    assert rows[1]["total"] == 55 and rows[1]["bank"] == 50
    assert all(not r["member"].startswith("bank:") for r in rows)
    out = rt._control_top(_msg())
    assert "richest" in out and "Bola" in out, out


def test_group_quest_pays_treasury_once(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    econ = surface.economy
    now = MIDDAY_TS
    for _i in range(500):
        econ.record_activity(KEY, "55", "message", now=now)
    extras = surface._extras(KEY)
    extras["quest_check_at"] = 0
    paid = surface.group_quest_cycle(KEY, now=now + 10)
    assert "Loud Week" in {p["name"] for p in paid}, paid
    treasury = econ.treasury_balance(KEY)
    assert treasury >= 200
    extras["quest_check_at"] = 0
    assert surface.group_quest_cycle(KEY, now=now + 20) == []
    assert econ.treasury_balance(KEY) == treasury


def test_season_rollover_crowns_and_archives(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    econ = surface.economy
    from nomorals.community.group_economy import season_key
    old = MIDDAY_TS - 40 * 7 * 86400  # a long-past season
    econ.award(KEY, "55", 50, "old season work", now=old)
    extras = surface._extras(KEY)
    extras["season_seen"] = season_key(old)
    note = surface.season_cycle(KEY, now=MIDDAY_TS)
    assert note and "champions" in note[0] and "Bola" in note[0], note
    assert extras["season_seen"] == season_key(MIDDAY_TS)
    archived = econ._load_json(KEY, f"archive-{season_key(old)}", [])
    assert len(archived) >= 1


def test_economy_gate_refusal_keeps_whole_system_command(tmp_path):
    # Slice 75: the economy-gate refusal used to backtick only
    # "/gsettings system" and leave "output on" outside the span.
    # The gate fires for a WhatsApp room the bot doesn't operate
    # in — the economy is a bot system (§33).
    rt, surface = _rig(tmp_path)
    wa_msg = SimpleNamespace(
        chat=SimpleNamespace(
            key="whatsapp:120363025000000@g.us", platform="whatsapp",
            kind="group", title="WA"),
        sender_id="55", sender="Bola", sender_username="bola",
        text="", meta={}, message_id="1", ts=None)
    out = rt._control_quests("", wa_msg)
    text = getattr(out, "text", out)
    assert "`/gsettings system output on`" in text
    assert "`/gsettings system` output" not in text


def test_quests_ready_line_keeps_whole_claim_command(tmp_path):
    # Slice 75: the ready line used to backtick only
    # "/quests claim" and leave the quest id outside the span
    # (the list renders as a card, so the span is <code>).
    # The quest window is live-clocked, so the activities are
    # stamped with real time, not the frozen MIDDAY_TS.
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "7", username="ada", name="Ada",
                           text="hi")
    surface.economy.verify_member(KEY, "7")
    for _ in range(3):
        surface.economy.record_activity(
            KEY, "7", "helpful_answer", now=time.time())
    out = rt._control_quests("", _msg(sender_id="7"))
    text = getattr(out, "text", out)
    assert "<code>/quests claim helpful_3</code>" in text
    assert "<code>/quests claim</code> helpful_3" not in text


def test_monetary_policy_throttles_the_faucet(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="hi")
    econ = surface.economy
    # 2026-12-11 (games-economy): the issuance throttle is opt-in
    # per group now (unlimited/off by default) — this test opts the
    # group in, then the hot-issuance halving must land.
    econ.set_limit(KEY, "issuance_throttle", True)
    now = MIDDAY_TS
    # Seed HOT ISSUANCE through a channel the policy counts and the
    # earn caps do not bind: conversion-in (§25).  issuance_state
    # counts positive convert legs as earned BY DESIGN (the policy
    # counts the whole supply), and convert legs are the member's
    # own money moving, so no cap applies.  The old fixture seeded
    # through award() — the capped faucet itself — so the seeded
    # total was whatever the caps, the wall clock's period
    # boundaries, and leaked process state happened to allow
    # (800/1200/1600 landed at different hours), and this throttle
    # assertion flipped pass/fail with the calendar and the chunk
    # composition.  A throttle test must seed issuance, not grind.
    seeded = 0
    for member in ("55", "77"):
        entry = econ.convert_credit(KEY, member, 700,
                                    "seed: conversion in",
                                    ref="test:throttle-seed", now=now)
        assert entry is not None  # a silent seed failure fails HERE
        seeded += entry.amount
    state = econ.issuance_state(KEY, now=now)
    assert state["earned"] >= seeded and state["throttled"], state
    entry = econ.record_activity(KEY, "55", "streak_day", now=now)
    assert entry is not None and entry.amount == 2  # 5 halved
    out = rt._control_tax(_msg(ts=now))
    assert "throttled" in out, out


def test_monetary_policy_seed_does_not_ride_the_faucet(tmp_path):
    """Regression pin for the fixture above, at the exact seam
    that flipped: with a member's faucet for today SATURATED,
    award() refuses a seed-sized earn outright — the channel the
    old fixture seeded through — while conversion-in still lands
    whole and issuance_state's earned rises by exactly the
    converted sum.  If throttle seeding (or the convert legs
    themselves) ever routes through the earn caps again, this
    fails loudly instead of flipping with the calendar."""
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="hi")
    econ = surface.economy
    # 2026-12-11 (games-economy): the 200 daily cap and the issuance
    # throttle are opt-in per group now (unlimited/off by default) —
    # this test opts the group into both, then the old saturation
    # logic applies exactly as before.
    econ.set_limit(KEY, "earn_daily", 200)
    econ.set_limit(KEY, "issuance_throttle", True)
    now = MIDDAY_TS
    # Saturate member 55's faucet for today: the message earn (5)
    # + a 195 grind award fills the 200 daily cap exactly.
    assert econ.award(KEY, "55", 195, "grind", now=now) is not None
    # The faucet cannot seed a throttle scenario for her:
    assert econ.award(KEY, "55", 700, "grind", now=now) is None
    before = econ.issuance_state(KEY, now=now)["earned"]
    # Conversion-in can — for BOTH members, whole amounts:
    for member in ("55", "77"):
        entry = econ.convert_credit(KEY, member, 700,
                                    "seed: conversion in",
                                    ref="test:throttle-seed", now=now)
        assert entry is not None and entry.amount == 700
    state = econ.issuance_state(KEY, now=now)
    assert state["earned"] - before == 1400, state
    assert state["throttled"], state
    # …and the throttle's halving still lands for a member whose
    # own faucet has room (77: only her message earn today):
    entry = econ.record_activity(KEY, "77", "streak_day", now=now)
    assert entry is not None and entry.amount == 2  # 5 halved


def test_auto_mute_fine_moves_to_treasury(tmp_path):
    rt, surface = _rig(tmp_path)
    before = _seed(surface, 100, user_id="66", name="Spam",
                   username="spam")
    surface.update_settings(KEY, fine_amount=30)
    econ = surface.economy
    result = {}
    for i in range(8):  # flood: past the limit → a mute action
        result = surface.handle_message(
            KEY, "66", username="spam", name="Spam",
            text=f"spam {i} http://spammy.example/x",
            message_id=str(i))
    assert any(a.get("kind") == "mute"
               for a in result.get("actions") or []), result
    # exactly one fine for the episode, however many mutes fired
    assert econ.balance(KEY, "66") == before - 30, \
        econ.balance(KEY, "66")
    assert econ.treasury_balance(KEY) >= 30


def test_health_excludes_pseudo_members(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 100)
    surface.deposit(KEY, "55", 40)
    econ = surface.economy
    econ.gamble_slots(KEY, "55", 10, _MixedReels())
    health = surface.economy_health(KEY)
    assert health["holders"] == 1, health
    assert health["jackpot"] >= 5


# ── context routing through the real dispatch ───────────────────


def _full_runtime(tmp_path: Path):
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings

    settings = load_settings(overrides={
        "home": str(tmp_path),
        "partner.platforms": "local",
        "chat.local_enabled": "true",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)

    class _Router:
        def chat(self, *a, **k):  # noqa: ANN001, ANN202
            raise AssertionError("test must not call the model")

    context.router = _Router()
    return PartnerRuntime(context), context


def test_daily_and_approve_keep_dm_meanings(tmp_path):
    from nomorals.social.chat.base import (
        ChatKind, ChatMessage, ChatRef)
    from nomorals.social.chat.control import parse_control

    rt, context = _full_runtime(tmp_path)
    try:
        dm = ChatRef(platform="local", chat_id="owner",
                     kind=ChatKind.DM, title="")

        def run(text):
            assert parse_control(text) is not None, text
            msg = ChatMessage(chat=dm, sender="Owner",
                              sender_id="owner", text=text,
                              incoming=True)
            out = rt.handle_control(text, "local:owner",
                                    message=msg)
            return out.text if hasattr(out, "text") else str(out)

        daily = run("/daily")
        assert "group command" not in daily, daily
        approve = run("/approve nope-123")
        assert "group command" not in approve, approve
    finally:
        context.close()
