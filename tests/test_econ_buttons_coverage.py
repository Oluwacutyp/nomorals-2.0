"""Button coverage for the group economy surface (owner report
2026-12-02: /rent with no property shipped a bare string naming
/property and /buyproperty but no buttons).

Every reply on the 44-handler economy surface that names a next
step must ship that step as a tappable button; purely
informational replies stay plain, and those are pinned plain
here too.  The full enumeration — every covered path and its
buttons, wired or deliberately left plain — lives in
~/workspace/econ-buttons-verify/COVERAGE.md; this file pins the
stageable paths through the real handlers and the shared seams
(_reason_reply, _exchange_refusal, _conflict_refusal,
_tagged_reply, _economy_gate) directly.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from tests.frozen_clock import MIDDAY_TS

KEY = "telegram-bot:-1001234567"

EARN = [("⛏️ Mine", "mine"), ("🛠️ Work", "work")]
BAIL = [("🔓 Pay bail", "bail")]
PROPERTY = [("🏘️ Property", "property")]
SETTINGS = [("⚙️ Group settings", "gsettings")]


class _Adapter:
    def admin_member(self, chat, user_id):
        return {"status": "administrator"}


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


def _mode(surface, mode: str) -> None:
    """Turn the conflict layer on (heist/gang/war/bounty/bunker/
    gear all refuse first while the mode is off)."""
    cfg = dict(surface.store.settings(KEY)["conflict"])
    cfg["mode"] = mode
    surface.update_settings(KEY, conflict=cfg)


def _rig(tmp_path: Path, *, operator_id: str | None = None):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):  # type: ignore[no-untyped-def]
            return _Adapter()

        def _is_operator(self, message):  # type: ignore[no-untyped-def]
            return operator_id is not None \
                and str(message.sender_id) == operator_id

        def _game_engine(self):
            # Only construction runs on the usage path (the wallet
            # is never touched); store + db are what its __init__
            # reads.
            return SimpleNamespace(store=SimpleNamespace(),
                                   db=SimpleNamespace())

    rt = _RT()
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    rt._group_surface_obj = surface
    return rt, surface


def _msg(*, key=KEY, sender_id="55", sender="Bola", username="bola",
         text="", platform="telegram-bot"):
    return SimpleNamespace(
        chat=SimpleNamespace(key=key, platform=platform,
                             kind="group", title="Builders"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text=text, meta={},
        message_id="1", ts=None)


def _seed(surface, amount=300, *, user_id="55", name="Bola",
          username="bola") -> int:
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


def _cmds(out):
    """Flattened button commands, or None for a plain string."""
    if isinstance(out, str):
        return None
    return [cmd for row in (out.buttons or [])
            for (_label, cmd) in row]


def _labels(out):
    if isinstance(out, str):
        return None
    return [label for row in (out.buttons or [])
            for (label, _cmd) in row]


def _jail_rig(tmp_path):
    """Bola seeded; Crim (77) robs, gets caught, sits in jail."""
    rt, surface = _rig(tmp_path)
    _seed(surface, 200)
    surface.deposit(KEY, "55", 150)
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="yo")
    won = surface.rob(KEY, "77", "55", rng=_Rigged(draw=0.1))
    assert won["ok"] and won["success"]
    caught = surface.rob(KEY, "77", "55", rng=_Rigged(draw=0.9),
                         now=time.time() + 700)
    assert caught["ok"] and caught["jailed"]
    assert surface.jail_state(KEY, "77") is not None
    return rt, surface


# ── the reported case ────────────────────────────────────────────


def test_rent_no_property_carries_property_and_buy_buttons(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_rent(_msg())
    assert not isinstance(out, str), out
    assert "don't own property yet" in out.text, out
    assert _cmds(out) == ["property", "buyproperty"], out
    assert _labels(out) == ["🏘️ Property", "🛒 Buy property"], out


def test_rent_market_off_carries_settings(tmp_path, monkeypatch):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    monkeypatch.setattr(
        surface, "estate_collect_rent",
        lambda *a, **k: {"ok": False, "reason": "off"})
    out = rt._control_rent(_msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gsettings"], out


def test_rent_jailed_carries_bail_and_manager(tmp_path):
    rt, _surface = _jail_rig(tmp_path)
    out = rt._control_rent(_msg(sender_id="77", sender="Crim",
                                username="crim"))
    assert not isinstance(out, str), out
    assert _cmds(out) == ["bail", "property manager"], out


# ── jail state ───────────────────────────────────────────────────


def test_mine_and_work_jailed_carry_bail(tmp_path):
    rt, _surface = _jail_rig(tmp_path)
    msg = _msg(sender_id="77", sender="Crim", username="crim")
    for out in (rt._control_mine(msg), rt._control_work(msg)):
        assert not isinstance(out, str), out
        assert _cmds(out) == ["bail"], out


def test_slots_and_coinflip_jailed_carry_bail(tmp_path):
    rt, _surface = _jail_rig(tmp_path)
    msg = _msg(sender_id="77", sender="Crim", username="crim")
    for out in (rt._control_slots("10", msg),
                rt._control_coinflip("10 heads", msg)):
        assert not isinstance(out, str), out
        assert _cmds(out) == ["bail"], out


def test_bail_not_in_jail_stays_plain(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_bail(_msg())
    assert isinstance(out, str), out
    assert "not in jail" in out


# ── can't afford → earn ──────────────────────────────────────────


def test_pay_shortfall_carries_earn_pair(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 300)
    surface.handle_message(KEY, "u2", username="u2", name="U Two",
                           text="hi")
    out = rt._control_pay("9999 u2", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["mine", "work"], out


def test_deposit_empty_wallet_carries_earn_pair(tmp_path):
    rt, _surface = _rig(tmp_path)
    out = rt._control_deposit("all", _msg())
    assert not isinstance(out, str), out
    assert "wallet is empty" in out.text, out
    assert _cmds(out) == ["mine", "work"], out


def test_slots_and_coinflip_shortfall_carry_earn_pair(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    for out in (rt._control_slots("100", _msg()),
                rt._control_coinflip("100 heads", _msg())):
        assert not isinstance(out, str), out
        assert "not enough sparks" in out.text, out
        assert _cmds(out) == ["mine", "work"], out


def test_gshop_shortfall_carries_earn_pair(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_gshop("buy shout_out", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["mine", "work"], out


def test_gshop_shelf_buttons_cover_every_item_even_when_broke(
        tmp_path):
    # The shelf used to button only what the balance could cover:
    # every other item was type-the-id only. Every buyable item
    # now gets its Buy button — a tap on one the member cannot
    # afford yet answers the shortfall (pinned above) instead of
    # the id being typed. Admin-minted gear is the one exception:
    # it has no buy path at all, so no button.
    from nomorals.community.group_conflict import ARSENAL
    from nomorals.community.group_economy import STATUS_SHOP
    from nomorals.community.group_real_estate import PREMIUM_SHELF

    rt, surface = _rig(tmp_path)
    _mode(surface, "crime")
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    # Nearly broke (saying hi awards a few sparks): most of the
    # shelf is unaffordable, which is exactly the case the old
    # afford-gate left buttonless.
    assert surface.economy.balance(KEY, "55") < 100
    out = rt._control_gshop("", _msg())
    assert not isinstance(out, str), out
    cmds = _cmds(out)
    for item_id in list(STATUS_SHOP) + list(PREMIUM_SHELF):
        assert f"gshop buy {item_id}" in cmds, (item_id, cmds)
    for item_id, item in ARSENAL.items():
        if item.get("admin_mint"):
            assert f"gshop buy {item_id}" not in cmds, item_id
        else:
            assert f"gshop buy {item_id}" in cmds, (item_id, cmds)
    # The shelf still says plainly what the balance cannot
    # cover yet (the card renders the "*not yet*" marker as
    # italics, so the text carries the words, not the stars),
    # and the screen keeps its way back.
    assert "not yet" in out.text, out
    assert "balance" in cmds and "gear" in cmds, cmds


# ── empty boards / unknown items ─────────────────────────────────


def test_top_empty_carries_work_and_mine(tmp_path):
    rt, _surface = _rig(tmp_path)
    out = rt._control_top(_msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["work", "mine"], out


def test_gshop_unknown_item_carries_shop(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_gshop("buy nosuchitem", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gshop"], out


def test_withdraw_empty_vault_carries_deposit(tmp_path):
    rt, _surface = _rig(tmp_path)
    out = rt._control_withdraw("all", _msg())
    assert not isinstance(out, str), out
    assert "vault is empty" in out.text, out
    assert _cmds(out) == ["deposit all"], out


# ── heist / gang ─────────────────────────────────────────────────


def test_heist_bare_carries_targets(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_heist("", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["heist targets"], out


def test_gang_list_empty_carries_form(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_gang("list", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gang create"], out


def test_gang_bare_not_in_gang_carries_form_and_list(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_gang("", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gang create", "gang list"], out


def test_gang_join_unknown_carries_list(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_gang("join NoSuchGang", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gang list"], out


def test_war_declare_no_gang_carries_list(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    # The handler's gate asks for crime, but the war organ itself
    # needs warfare — with crime mode the declare dies on the
    # organ's mode refusal instead of reaching no_gang.
    _mode(surface, "warfare")
    out = rt._control_war("declare SomeGang", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gang list"], out


def test_bounty_post_shortfall_carries_earn_pair(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 300)
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="yo")
    _mode(surface, "crime")
    out = rt._control_bounty("post Crim 9999", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["mine", "work"], out


# ── estate usages + receipts ─────────────────────────────────────


def test_buyproperty_and_sellproperty_usage_carry_property(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    for out in (rt._control_buyproperty("", _msg()),
                rt._control_sellproperty("", _msg())):
        assert not isinstance(out, str), out
        assert _cmds(out) == ["property"], out


def test_mortgage_usage_carries_mortgages(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    for out in (rt._control_mortgage("borrow", _msg()),
                rt._control_mortgage("repay", _msg())):
        assert not isinstance(out, str), out
        assert _cmds(out) == ["mortgage"], out


def test_auctions_usage_carries_auctions(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    for out in (rt._control_auctions("start", _msg()),
                rt._control_auctions("bid", _msg())):
        assert not isinstance(out, str), out
        assert _cmds(out) == ["auctions"], out


def test_insure_buy_unknown_carries_property(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_insure("buy nosuchid", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["property"], out


def test_listproperty_receipt_and_auction_open_carry_boards(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 400)
    assert rt._control_buyproperty("old_town room", _msg()).text
    assert rt._control_buyproperty("old_town room", _msg()).text
    props = surface.estate_summary(KEY, "55")["properties"]
    assert len(props) == 2, props
    pid_list, pid_auction = props[0]["id"], props[1]["id"]
    out = rt._control_listproperty(f"{pid_list} 200", _msg())
    assert not isinstance(out, str), out
    assert "listed for 200 sparks" in out.text, out
    assert _cmds(out) == ["listproperty"], out
    out = rt._control_auctions(f"start {pid_auction} 100", _msg())
    assert not isinstance(out, str), out
    assert "is open" in out.text, out
    assert _cmds(out) == ["auctions"], out


def test_sellproperty_listed_carries_cancel(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 400)
    rt._control_buyproperty("old_town room", _msg())
    pid = surface.estate_summary(KEY, "55")["properties"][0]["id"]
    rt._control_listproperty(f"{pid} 200", _msg())
    out = rt._control_sellproperty(pid, _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == [f"listproperty cancel {pid}"], out


def test_buyproperty_unknown_district_carries_property(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_buyproperty("nowhere room", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["property"], out


def test_property_card_carries_estate_manager(tmp_path):
    rt, surface = _rig(tmp_path)
    _seed(surface, 400)
    rt._control_buyproperty("old_town room", _msg())
    out = rt._control_property("", _msg())
    assert not isinstance(out, str), out
    assert "property manager" in _cmds(out), out


def test_property_card_buttons_cover_every_tier(tmp_path):
    # The property screen used to button only the cheapest
    # affordable tier per district: every other tier was
    # type-the-id only. Every tier of every district now gets
    # its Buy button — a tap on one the wallet cannot cover yet
    # answers the shortfall (pinned by the buyproperty funds
    # tests) instead of the id being typed.
    from nomorals.community.group_real_estate import (
        DISTRICTS, TIERS)

    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_property("", _msg())
    assert not isinstance(out, str), out
    cmds = _cmds(out)
    for district in DISTRICTS:
        for tier in TIERS:
            assert f"buyproperty {district} {tier}" in cmds, (
                district, tier, cmds)


# ── quests: the screenshotted surface ────────────────────────────


def test_quests_empty_list_carries_my_balance_only(tmp_path):
    # "hi" is a first message: it completes welcome step 1
    # (say_hello), so the list carries that claim + balance —
    # and nothing else (no other quest is complete).
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_quests("", _msg())
    assert not isinstance(out, str), out
    # wave 63: claim/balance actions carry the group scope
    # token so they also claim from DM/ephemeral cards
    from nomorals.social.chat.notification_ledger import (
        group_scope_token)

    token = group_scope_token(KEY)
    assert _cmds(out) == [
        f"quests claim welcome_say_hello {token}",
        f"balance {token}"], out


def test_quests_complete_carries_claim_button(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.economy.record_activity(KEY, "55", "invite_joined")
    out = rt._control_quests("", _msg())
    assert not isinstance(out, str), out
    assert any(c.startswith("quests claim invite_1 #")
               for c in _cmds(out)), out
    assert "🎁 Claim: Bring a Friend" in _labels(out), out


# ── governance / exchange / gate ─────────────────────────────────


def test_deny_open_proposals_carries_proposals(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.propose_spend(KEY, kind="grant",
                          payload={"amount": 100, "to": "77"},
                          by="55")
    out = rt._control_deny("", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["approve"], out


def test_economy_gate_off_room_carries_settings(tmp_path):
    rt, _surface = _rig(tmp_path)
    out = rt._control_balance(_msg(key="whatsapp:123@g.us",
                                   platform="whatsapp"))
    assert not isinstance(out, str), out
    assert "aren't running in this group" in out.text, out
    assert _cmds(out) == ["gsettings"], out


def test_convert_usage_carries_rates(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    out = rt._control_exchange_convert("sparks xx", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["convert"], out


def test_bunker_usage_carries_bunker(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_bunker("buy xx", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["bunker"], out


def test_gear_install_usage_carries_loadout(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    _mode(surface, "crime")
    out = rt._control_conflict_gear("install medkit nowhere", _msg())
    assert not isinstance(out, str), out
    assert _cmds(out) == ["gear"], out


# ── shared seams, direct ─────────────────────────────────────────


def test_reason_reply_wires_only_mapped_reasons():
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    fn = RuntimeGroupMixin._reason_reply
    wired = fn({"a": "go here", "b": "stay"},
               {"a": [[("🏘️ Property", "property")]]}, "a", "nope")
    assert not isinstance(wired, str) and _cmds(wired) == ["property"]
    assert fn({"a": "go here", "b": "stay"},
              {"a": [[("🏘️ Property", "property")]]},
              "b", "nope") == "stay"
    assert fn({"a": "go here"}, {}, "zzz", "nope") == "nope"


def test_exchange_refusal_wires_each_next_step():
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    fn = RuntimeGroupMixin._exchange_refusal
    assert _cmds(fn({"reason": "off"})) == ["gsettings exchange"]
    assert _cmds(fn({"reason": "closed"})) == ["gsettings exchange"]
    assert _cmds(fn({"reason": "allowance",
                     "allowance_left": 5})) == ["convert max"]
    assert _cmds(fn({"reason": "funds_coins"})) == ["slots",
                                                    "coinflip"]
    assert _cmds(fn({"reason": "funds_sparks"})) == ["mine", "work"]
    assert _cmds(fn({"reason": "usage"})) == ["convert"]
    assert isinstance(fn({"reason": "pool", "pool_left": 3,
                          "quote": {"rate": 100}}), str)


def test_conflict_refusal_wires_mode_frozen_hospital_and_fallback():
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    rt = RuntimeGroupMixin()
    fn = rt._conflict_refusal
    assert _cmds(fn(None, "", {"reason": "mode", "need": "crime",
                               "mode": "off"})) == ["gsettings conflict"]
    assert _cmds(fn(None, "", {"reason": "frozen"})) == ["glog"]
    assert _cmds(fn(None, "", {"reason": "hospital",
                               "hospital": {"bill": 0}})) == [
        "gear use medkit"]
    assert _cmds(fn(None, "", {"reason": "hospital",
                               "hospital": {"bill": 40}})) == ["bail"]
    assert _cmds(fn(None, "", {"reason": "jailed",
                               "jail": {"bail": 10}})) == ["bail"]
    # The fallback rides the call site's buttons only for a
    # reason the call site names.
    mapped = {"funds": [[("⛏️ Mine", "mine"), ("🛠️ Work", "work")]]}
    assert _cmds(fn(None, "", {"reason": "funds"},
                    buttons_by_reason=mapped)) == ["mine", "work"]
    assert fn(None, "", {"reason": "other"},
              buttons_by_reason=mapped) == "that doesn't work as written."
    assert fn(None, "", {"reason": "cooldown",
                         "wait_s": 120}).startswith("🥷 too soon")


def test_tagged_reply_carries_buttons_when_given(tmp_path):
    rt, _surface = _rig(tmp_path)
    out = rt._tagged_reply(_msg(), "frozen — see the log.", "55",
                           buttons=[[("📋 Group log", "glog")]])
    assert not isinstance(out, str), out
    assert _cmds(out) == ["glog"], out
    plain = rt._tagged_reply(_msg(), "claimed.", "55")
    assert plain.buttons == [], plain
