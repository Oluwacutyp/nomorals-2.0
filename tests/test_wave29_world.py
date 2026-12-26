"""Wave 29 world: geography/travel/passes/council/buttons.

Isolated tmp stores, synthetic members, fake economy hooks.
"""
from __future__ import annotations

import pytest

from nomorals.arena.world import (
    INFRA_AUDIT,
    PASS_TIERS,
    PLACES_PRESETS,
    WORLD_COMMANDS,
    World,
    build_places,
    dispatch_text,
    economy_hooks,
    level_cap,
    pass_perks,
    shift_gate,
)

T = "whatsapp:120363000000000001@g.us"
T2 = "telegram:-1002003004006"
NOW = 1767225600.0  # 2026-01-01 UTC
DAY = 86400.0


@pytest.fixture()
def world(tmp_path):
    return World(data_dir=tmp_path / "arena")


def reg(world, member, place="", tenant=T, now=NOW, op=""):
    out = world.register(tenant, member, place, now=now,
                         op_id=op or f"reg-{tenant}-{member}")
    assert out["ok"], out
    return out


# ── geography / assignment ───────────────────────────────────────

def test_six_state_preset_and_global():
    six = build_places("empire_six")
    states = [p for p in six.values() if p["kind"] == "state"]
    assert len(states) == 6
    assert six["enugu"]["epithet"] == "Coal City Highlands"
    glob = build_places("global")
    for country in ("uk", "usa", "uae", "ghana", "kenya", "japan",
                    "monaco", "canada"):
        assert glob[country]["visa_required"] is True
    assert set(PLACES_PRESETS) >= {"empire_six", "global",
                                   "generic"}


def test_custom_places_validated(world):
    with pytest.raises(Exception):
        build_places("nope")
    with pytest.raises(Exception):
        build_places(custom=[{"id": "x", "name": "X",
                              "kind": "region", "parent": "ghost"}])
    out = world.configure(T, {"places": [
        {"id": "realm", "name": "Realm", "kind": "country"},
        {"id": "keep", "name": "The Keep", "kind": "region",
         "parent": "realm", "fare": 10}]}, now=NOW, op_id="cfg1")
    assert out["ok"]
    assert reg(world, "111")["home"] == "keep"
    # system owner is not a tenant principal
    bad = world.configure(T, {"council_seats": 3},
                          role="system_owner", now=NOW, op_id="cfg2")
    assert bad["reason"] == "not_admin"


def test_balanced_assignment_and_welcome_once(world):
    homes = [reg(world, f"100{i}")["home"] for i in range(12)]
    from collections import Counter
    counts = Counter(homes)
    assert len(counts) == 6 and max(counts.values()) == 2
    again = world.register(T, "1000", now=NOW, op_id="reg-again")
    assert again["already"] is True
    dup = world.register(T, "1000", now=NOW,
                         op_id=f"reg-{T}-1000")
    assert dup.get("duplicate") is True
    status = world.status(T, "1000", now=NOW)
    assert status["citizenship"] == "nigeria"
    # welcome bonus landed in standalone purse exactly once:
    # buying a passport (200) succeeds, purse was 2500
    assert world.passport(T, "1000", now=NOW,
                          op_id="pp1")["fee"] == 200


def test_chosen_home_and_unknown_place(world):
    assert reg(world, "222", "Enugu")["home"] == "enugu"
    bad = world.register(T, "223", "Atlantis", now=NOW, op_id="r223")
    assert bad["reason"] == "unknown_place"


# ── passport / visa / travel ─────────────────────────────────────

def test_domestic_travel_free_movement(world):
    reg(world, "111", "lagos")
    out = world.travel(T, "111", "abuja", now=NOW, op_id="tr1")
    assert out["ok"] and out["international"] is False
    assert out["fare"] == 150
    again = world.travel(T, "111", "abuja", now=NOW, op_id="tr1")
    assert again.get("duplicate") is True  # fare not charged twice
    there = world.travel(T, "111", "Abuja FCT", now=NOW, op_id="tr2")
    assert there["already_there"] is True


def test_international_needs_passport_and_visa(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    no_pp = world.travel(T, "111", "london", now=NOW, op_id="tr1")
    assert no_pp["reason"] == "passport_required"
    world.passport(T, "111", now=NOW, op_id="pp1")
    no_visa = world.travel(T, "111", "london", now=NOW, op_id="tr2")
    assert no_visa["reason"] == "visa_required"
    visa = world.visa(T, "111", "uk", now=NOW, op_id="v1")
    assert visa["ok"] and visa["visa"]["country"] == "uk"
    out = world.travel(T, "111", "uk", now=NOW, op_id="tr3")
    assert out["ok"] and out["to"] == "london"  # capital landing
    assert out["international"] is True
    home = world.travel(T, "111", "lagos", now=NOW + DAY,
                        op_id="tr4")
    assert home["ok"]  # citizens re-enter freely


def test_visa_denials_and_single_entry(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    world.passport(T, "111", now=NOW, op_id="pp1")
    hot = world.visa(T, "111", "usa", heat=90, now=NOW, op_id="v1")
    assert hot["reason"] == "visa_denied"
    world.visa(T, "111", "usa", entries="single", now=NOW,
               op_id="v2")
    assert world.travel(T, "111", "new_york", now=NOW,
                        op_id="t1")["ok"]
    world.travel(T, "111", "lagos", now=NOW + DAY, op_id="t2")
    spent = world.travel(T, "111", "new_york", now=NOW + 2 * DAY,
                         op_id="t3")
    assert spent["reason"] == "visa_exhausted"


def test_overstay_fine_on_departure(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    world.passport(T, "111", now=NOW, op_id="pp1")
    world.visa(T, "111", "ghana", now=NOW, op_id="v1")  # 30 days
    world.travel(T, "111", "accra", now=NOW, op_id="t1")
    out = world.travel(T, "111", "lagos", now=NOW + 35 * DAY,
                       op_id="t2")
    assert out["ok"] and out["overstay_fine"] >= 500


def test_relocate_cooldown_and_residence_visa(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    out = world.relocate(T, "111", "enugu", now=NOW, op_id="re1")
    assert out["ok"] and out["home"] == "enugu"
    soon = world.relocate(T, "111", "kano", now=NOW + DAY,
                          op_id="re2")
    assert soon["reason"] == "cooldown"
    abroad = world.relocate(T, "111", "london", now=NOW + 8 * DAY,
                            op_id="re3")
    assert abroad["reason"] == "residence_visa_required"
    world.passport(T, "111", now=NOW, op_id="pp1")
    world.visa(T, "111", "uk", visa_type="residence", now=NOW,
               op_id="v1")
    moved = world.relocate(T, "111", "london", now=NOW + 8 * DAY,
                           op_id="re4")
    assert moved["ok"] and moved["citizenship"] == "uk"


# ── passes ───────────────────────────────────────────────────────

def test_free_tier_frame_anchors():
    perks = pass_perks(None, NOW)
    assert perks["tier"] == "free"
    assert perks["shift_limit"] == 35 and perks["level_cap"] == 10
    assert shift_gate(None, 35, NOW)["allowed"] is False
    assert shift_gate(None, 34, NOW)["left"] == 1
    assert level_cap(None, NOW) == 10
    assert PASS_TIERS["overlord"]["shift_limit"] == 700


def test_buy_stack_upgrade_gift_expiry(world):
    reg(world, "111", "lagos")
    reg(world, "222", "abuja")
    world.grant(T, "111", 500000, now=NOW, op_id="g1")
    out = world.buy_pass(T, "111", "overlord", now=NOW, op_id="p1")
    assert out["ok"] and out["perks"]["shift_limit"] == 700
    assert out["perks"]["visa_fee_discount_pct"] == 100
    stacked = world.buy_pass(T, "111", "overlord", now=NOW,
                             op_id="p2")
    assert stacked["stacks"] == 1
    assert stacked["perks"]["shift_limit"] == 750  # +50 extra pass
    assert stacked["expires_at"] > out["expires_at"]
    down = world.buy_pass(T, "111", "plus", now=NOW, op_id="p3")
    assert down["reason"] == "pass_downgrade"
    gift = world.buy_pass(T, "111", "executive", gift_to="222",
                          now=NOW, op_id="p4")
    assert gift["ok"] and gift["member"] == "222"
    assert world.pass_status(T, "222", now=NOW)["perks"]["tier"] \
        == "executive"
    later = world.pass_status(T, "222", now=NOW + 31 * DAY)
    assert later["perks"]["tier"] == "free"  # expired -> free
    # duplicate buy replays, no double charge/stack
    dup = world.buy_pass(T, "111", "overlord", now=NOW, op_id="p2")
    assert dup.get("duplicate") is True and dup["stacks"] == 1


def test_pass_discounts_travel_and_visa(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 500000, now=NOW, op_id="g1")
    world.buy_pass(T, "111", "overlord", now=NOW, op_id="p1")
    pp = world.passport(T, "111", now=NOW, op_id="pp1")
    assert pp["fee"] == 0  # 100% visa/passport discount
    assert world.visa(T, "111", "uk", now=NOW, op_id="v1")["fee"] == 0
    trip = world.travel(T, "111", "london", now=NOW, op_id="t1")
    full = 100 + 2200
    assert trip["fare"] == full // 2  # 50% travel discount


def test_insufficient_funds_refused(world):
    reg(world, "111", "lagos")  # purse = 2500 welcome only
    out = world.buy_pass(T, "111", "executive", now=NOW, op_id="p1")
    assert out["reason"] == "funds"
    assert world.pass_status(T, "111", now=NOW)["perks"]["tier"] \
        == "free"


# ── council / titles / decrees ───────────────────────────────────

def _council(world):
    for i in range(1, 8):
        reg(world, f"90{i}", "lagos")
    for i in range(1, 7):
        out = world.council_appoint(T, f"90{i}", now=NOW,
                                    op_id=f"seat{i}")
        assert out["ok"] and out["seat"] == i
    full = world.council_appoint(T, "907", now=NOW, op_id="seat7")
    assert full["reason"] == "council_full"


def test_council_seats_elders_titles(world):
    _council(world)
    council = world.council(T, now=NOW)
    assert len(council["seats"]) == 6
    assert council["council_name"] == "Council of Six Flames"
    assert world.status(T, "901", now=NOW)["rank"] == "flame"
    removed = world.council_remove(T, "901", now=NOW, op_id="rm1")
    assert removed["still_elder"] is True
    assert world.status(T, "901", now=NOW)["rank"] == "elder"


def test_singular_titles(world):
    reg(world, "111", "lagos")
    reg(world, "222", "abuja")
    out = world.grant_title(T, "111", "warden", now=NOW, op_id="ti1")
    assert out["title"]["name"] == "The Warden of Eko"
    clash = world.grant_title(T, "222", "warden", scope="Eko",
                              now=NOW, op_id="ti2")
    assert clash["reason"] == "title_held"
    other = world.grant_title(T, "222", "warden", scope="Maitama",
                              now=NOW, op_id="ti3")
    assert other["ok"]  # scoped singularity, not global


def test_decree_jail_bail_ledger_quota(world):
    _council(world)
    reg(world, "555", "enugu")
    reg(world, "556", "enugu")
    out = world.decree(T, "901", "jail", "555", value=60,
                       reason="executive decree", now=NOW,
                       op_id="d1")
    assert out["ok"]
    assert out["decree"]["effect"]["bail"]["flames"] == 100000
    assert world.status(T, "555", now=NOW)["jailed_until"] \
        == NOW + 3600
    # jailed member cannot travel
    blocked = world.travel(T, "555", "lagos", now=NOW, op_id="t1")
    assert blocked["reason"] == "jailed"
    # ally pays bail in flames
    world.grant_flames(T, "556", 100000, now=NOW, op_id="f1")
    freed = world.bail(T, "556", "555", now=NOW, op_id="b1")
    assert freed["ok"] and freed["paid_by"] == "556"
    assert world.status(T, "555", now=NOW)["jailed_until"] == 0
    # public ledger records decree + bail
    ledger = world.council(T, now=NOW)["ledger"]
    assert [e["kind"] for e in ledger] == ["jail", "bail"]
    # flame quota = 3/day (+ pass bonus); 4th refused
    for i in range(2):
        assert world.decree(T, "901", "fine", "555", value=10,
                            now=NOW, op_id=f"d{i + 2}")["ok"]
    over = world.decree(T, "901", "fine", "555", value=10,
                        now=NOW, op_id="d9")
    assert over["reason"] == "decree_quota" and over["quota"] == 3
    # next day quota resets
    assert world.decree(T, "901", "fine", "555", value=10,
                        now=NOW + DAY, op_id="d10")["ok"]


def test_decree_hierarchy_and_sovereign_unlimited(world):
    _council(world)
    reg(world, "555", "enugu")
    # flame cannot jail a fellow flame of equal... equal is allowed,
    # but elder cannot jail flame (higher rank protected)
    world.make_elder(T, "555", now=NOW, op_id="e1")
    denied = world.decree(T, "555", "jail", "901", value=60,
                          now=NOW, op_id="d1")
    assert denied["reason"] == "rank_protected"
    # non-council cannot decree at all
    reg(world, "557", "kano")
    assert world.decree(T, "557", "fine", "555", value=1, now=NOW,
                        op_id="d2")["reason"] == "not_council"
    # sovereign: unlimited quota
    world.grant_title(T, "902", "ascended_sovereign", now=NOW,
                      op_id="ti1")
    for i in range(6):
        out = world.decree(T, "902", "fine", "557", value=1,
                           now=NOW, op_id=f"s{i}")
        assert out["ok"] and out["decree"]["quota"] == "unlimited"


def test_decree_kinds_pardon_exile_ban(world):
    _council(world)
    reg(world, "555", "enugu")
    world.grant(T, "555", 100000, now=NOW, op_id="g1")
    world.passport(T, "555", now=NOW, op_id="pp1")
    world.visa(T, "555", "uk", now=NOW, op_id="v1")
    world.travel(T, "555", "london", now=NOW, op_id="t1")
    out = world.decree(T, "901", "exile", "555", now=NOW, op_id="d1")
    assert out["decree"]["effect"]["exiled_to"] == "enugu"
    assert world.status(T, "555", now=NOW)["current"] == "enugu"
    banned = world.travel(T, "555", "lagos", now=NOW, op_id="t2")
    assert banned["reason"] == "travel_ban"
    world.decree(T, "901", "pardon", "555", now=NOW, op_id="d2")
    assert world.travel(T, "555", "lagos", now=NOW, op_id="t3")["ok"]


# ── kingmakers / season ──────────────────────────────────────────

def test_kingmaker_graduation_and_rich_list(world):
    reg(world, "111", "lagos")
    reg(world, "222", "abuja")
    below = world.record_net_worth(T, "111", 1000, now=NOW,
                                   op_id="w1")
    assert below["kingmaker"] is False
    grad = world.record_net_worth(T, "111", 4000000, now=NOW,
                                  op_id="w2")
    assert grad["graduated"] is True
    again = world.record_net_worth(T, "111", 5000000, now=NOW,
                                   op_id="w3")
    assert again["graduated"] is False  # graduates once
    world.record_net_worth(T, "222", 9000000, now=NOW, op_id="w4")
    board = world.kingmakers(T, now=NOW)
    assert [r["member"] for r in board["rich_list"]] == ["222", "111"]
    assert len(board["kingmakers"]) == 2
    titles = world.status(T, "111", now=NOW)["titles"]
    assert any(t["id"] == "kingmaker" for t in titles)


def test_season_reset_elders_exempt(world):
    _council(world)
    reg(world, "555", "enugu")
    world.record_net_worth(T, "555", 4000000, now=NOW, op_id="w1")
    reg(world, "556", "kano")
    out = world.season_reset(T, now=NOW, op_id="sr1")
    assert out["season"] == 2
    assert "901" in out["exempt_kept"]      # flame/elder
    assert "555" in out["exempt_kept"]      # kingmaker
    assert out["must_reregister"] == ["556", "907"]  # 907: registered, no seat
    assert world.status(T, "901", now=NOW)["registered"] is True
    assert world.status(T, "556", now=NOW)["registered"] is False
    # re-registering in the new season works + bonus again
    assert reg(world, "556", op="reg-s2")["season"] == 2


# ── buttons: multi-tenant exactly once ───────────────────────────

def test_buttons_render_all_surfaces(world):
    reg(world, "111", "lagos")
    menu = world.open_menu(T, "111", now=NOW, op_id="m1")["menu"]
    assert menu["whatsapp"]["kind"] == "list"  # 6 actions > 3
    assert menu["telegram"]["kind"] == "inline_keyboard"
    assert "1." in menu["numbered"]
    small = world.open_menu(T, "111", actions=[
        {"id": "status", "label": "Status"}], now=NOW,
        op_id="m2")["menu"]
    assert small["whatsapp"]["kind"] == "buttons"


def test_button_tap_executes_once(world):
    reg(world, "111", "lagos")
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    menu = world.open_menu(T, "111", actions=[
        {"id": "buy_pass", "label": "Buy executive",
         "params": {"tier": "executive"}}], now=NOW,
        op_id="m1")["menu"]
    payload = menu["actions"][0]["payload"]
    tap = world.tap(T, "111", payload, now=NOW, op_id="msg-1")
    assert tap["ok"] and tap["result"]["tier"] == "executive"
    # redelivery of same message: replay, no second charge/stack
    again = world.tap(T, "111", payload, now=NOW, op_id="msg-1")
    assert again["duplicate"] is True
    assert world.pass_status(T, "111", now=NOW)["perks"]["stacks"] \
        == 0
    # same button, new message: already used
    third = world.tap(T, "111", payload, now=NOW, op_id="msg-2")
    assert third["reason"] == "already_used"


def test_button_binding_tenant_and_member(world):
    reg(world, "111", "lagos")
    reg(world, "222", "abuja")
    reg(world, "111", "lagos", tenant=T2, op="reg-t2-111")
    menu = world.open_menu(T, "111", now=NOW, op_id="m1")["menu"]
    payload = menu["actions"][0]["payload"]
    # another member in same room cannot fire it
    assert world.tap(T, "222", payload, now=NOW,
                     op_id="x1")["reason"] == "menu_not_bound"
    # same member, another tenant cannot fire it
    assert world.tap(T2, "111", payload, now=NOW,
                     op_id="x2")["reason"] == "menu_not_bound"
    # expired menu refused
    assert world.tap(T, "111", payload, now=NOW + 1000,
                     op_id="x3")["reason"] == "menu_expired"
    # rightful tap still works inside the window
    assert world.tap(T, "111", payload, now=NOW + 60,
                     op_id="x4")["ok"]


def test_tenant_isolation(world):
    reg(world, "111", "lagos")
    world.council_appoint(T, "111", now=NOW, op_id="seat1")
    assert world.status(T2, "111", now=NOW)["registered"] is False
    assert world.council(T2, now=NOW)["seats"][0]["holder"] is None
    assert world.council(T, now=NOW)["seats"][0]["holder"] == "111"


# ── economy hooks + text surface + audit data ────────────────────

def test_economy_hooks_debit_credit(tmp_path):
    calls = []

    class FakeEconomy:
        def __init__(self):
            self.balances = {}

        def is_verified(self, t, m):
            return True

        def verify_member(self, t, m):
            return True

        def balance(self, t, m):
            return self.balances.get((t, m), 0)

        def contribute_treasury(self, t, m, amount, now=None,
                                op_id=""):
            if self.balance(t, m) < amount:
                return False
            self.balances[(t, m)] -= amount
            calls.append(("debit", op_id, amount))
            return True

        def wager_credit(self, t, m, amount, reason, ref="",
                         now=None, op_id=""):
            self.balances[(t, m)] = self.balance(t, m) + amount
            calls.append(("credit", op_id, amount))
            return object()

    econ = FakeEconomy()
    world = World(data_dir=tmp_path / "arena", **economy_hooks(econ))
    reg(world, "111", "lagos")  # welcome bonus via credit hook
    assert econ.balance(T, "111") == 2500
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    world.buy_pass(T, "111", "executive", now=NOW, op_id="p1")
    assert econ.balance(T, "111") == 2500 + 100000 - 9000
    assert ("debit", "p1:pass", 9000) in calls


def test_dispatch_text_surface(world):
    out = dispatch_text(world, T, "111", ".register enugu",
                        now=NOW, op_id="m1")
    assert out["ok"] and out["result"]["home"] == "enugu"
    world.grant(T, "111", 100000, now=NOW, op_id="g1")
    out = dispatch_text(world, T, "111", ".pass buy executive",
                        now=NOW, op_id="m2")
    assert out["ok"] and out["result"]["tier"] == "executive"
    out = dispatch_text(world, T, "111", ".travel lagos",
                        now=NOW, op_id="m3")
    assert out["ok"] and out["result"]["to"] == "lagos"
    out = dispatch_text(world, T, "111", ".council ledger",
                        now=NOW, op_id="m4")
    assert out["ok"]
    out = dispatch_text(world, T, "111", ".kingmakers", now=NOW)
    assert out["ok"]
    assert dispatch_text(world, T, "111", ".nope",
                         now=NOW)["reason"] == "unknown_verb"
    assert {c["name"] for c in WORLD_COMMANDS} >= {
        "arena_travel", "arena_pass", "arena_council",
        "arena_kingmakers"}


def test_infra_audit_rows_complete():
    verdicts = {row["verdict"] for row in INFRA_AUDIT}
    assert {"existing", "behind", "elsewhere-not-composed"} <= verdicts
    assert any("rebuilt" in v for v in verdicts)
    assert all(row["evidence"] for row in INFRA_AUDIT)
    systems = {row["system"] for row in INFRA_AUDIT}
    assert {"Pass tiers", "Council/Flames/Elders",
            "Kingmakers/Rich List/titles", "Land/plots/build"} <= systems
