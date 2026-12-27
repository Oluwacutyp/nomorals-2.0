"""Arena armoury: prices/ATK/DEF/loadout/expiry read, dispatch
aliases (armoury/hire/militant), tenant loot+crack caps, vest
stacking cap + pooled absorb (no upgrade exploit), ammo cap,
PMC/safecracker rehire extension, tier-arg buttons, themed
titles.  Isolated tmp stores; deterministic clocks; synthetic
member ids; exactly-once rides the existing arena receipts.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from nomorals.arena import Arena
from nomorals.arena.combat import (
    COMBAT_COMMAND_INTENTS, COMBAT_MENUS, CombatDepartment,
    build_combat_menu, dispatch_combat)

T = "whatsapp:armoury-a"


def ts(hour=12, day=5):
    return datetime(2026, 1, day, hour,
                    tzinfo=timezone.utc).timestamp()


DAY = ts(12)
NIGHT = ts(23)


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


@pytest.fixture()
def combat(arena):
    return CombatDepartment(arena)


_counter = [0]


def fund(arena, member, amount=60000):
    _counter[0] += 1
    arena.economy.verify_member(T, member)
    entry = arena.economy.award(
        T, member, amount, "test fund", ref="test", now=DAY,
        op_id=f"fund-{_counter[0]}")
    assert entry is not None


class AlwaysWin:
    def random(self):
        return 0.0

    def uniform(self, lo, hi):
        return (lo + hi) / 2

    def choice(self, seq):
        return seq[0]

    def randint(self, lo, hi):
        return lo


# ── armoury read ─────────────────────────────────────────────────

def test_armoury_read_prices_atk_def_loadout_expiry(arena,
                                                    combat):
    fund(arena, "alice")
    combat.recruit_troops(T, "alice", "atk", 25, now=DAY,
                          op_id="atk")
    combat.recruit_troops(T, "alice", "def", 16, now=DAY,
                          op_id="def")
    combat.buy_contract(T, "alice", "bodyguard", 2, days=7,
                        now=DAY, op_id="g")
    combat.buy_contract(T, "alice", "pmc", 2, days=7, now=DAY,
                        op_id="p")
    combat.buy_contract(T, "alice", "safecracker", 2, days=7,
                        now=DAY, op_id="c")
    combat.buy_contract(T, "alice", "vest", 2, now=DAY,
                        op_id="v")
    combat.buy_contract(T, "alice", "ammo", 2, qty=2, now=DAY,
                        op_id="a")
    out = combat.armoury(T, "alice", now=DAY)
    assert out["ok"] and "Armoury" in out["title"]
    assert out["world"]  # tenant theme world rides the title
    assert out["title"].endswith(f"{out['world']} Armoury")
    # prices: every kind/tier, today's drifted price, unit named
    assert set(out["offers"]) == {
        "bodyguard", "mercenary", "vest", "ammo", "pmc",
        "safecracker"}
    catalog = combat.catalog(T, now=DAY)
    for kind, tiers in out["offers"].items():
        assert [t["tier"] for t in tiers] == [1, 2, 3]
        for tier in tiers:
            assert tier["price_today"] > 0 and tier["unit"]
    assert out["offers"]["vest"][1]["price_today"] == \
        catalog["offers"]["vest"][1]["price_today"]
    assert out["troop_price_today"]["atk"] > 0
    assert out["troop_price_today"]["def"] > 0
    # ATK/DEF + loadout agree with status
    status = combat.status(T, "alice", now=DAY)["loadout"]
    assert out["attack_power"] == out["atk"] == \
        status["attack_power"] > 20
    assert out["defense_power"] == out["def"] == \
        status["defense_power"] > 20
    assert out["loadout"]["troops"] == {"atk": 25, "def": 16}
    # expiry: timed contracts listed with time left, soonest first
    kinds = {e["kind"] for e in out["expiry"]}
    assert {"bodyguard", "pmc", "safecracker"} <= kinds
    for entry in out["expiry"]:
        assert entry["until"] == pytest.approx(DAY + 7 * 86400)
        assert entry["seconds_left"] == 7 * 86400
        assert entry["days_left"] == 7.0 and entry["name"]
    assert out["loadout"]["expiry"] == out["expiry"]
    # stock + caps
    assert out["vest_stock"]["charges"] == 6
    assert out["vest_stock"]["cap"] == out["caps"][
        "vest_charges"] == 30
    assert out["ammo_stock"]["ammo"]["ap"] == 20
    assert out["ammo_stock"]["room"]["ap"] == 480
    assert out["caps"]["ammo_per_type"] == 500
    assert out["caps"]["clash_loot_cap"] == 10000
    assert out["caps"]["crack_cap"] == 5000
    # spelling alias reads the same
    assert combat.armory(T, "alice", now=DAY)["atk"] == \
        out["atk"]


# ── dispatch aliases + tier buttons ──────────────────────────────

def test_dispatch_armoury_hire_militant_aliases(arena, combat):
    fund(arena, "alice")
    read = dispatch_combat(combat, T, "alice", "armoury",
                           now=DAY)
    assert read["ok"] and read["offers"]["pmc"]
    assert dispatch_combat(combat, T, "alice", "armory",
                           now=DAY)["ok"]
    assert dispatch_combat(combat, T, "alice",
                           "arena:combat_armoury",
                           now=DAY)["ok"]
    # hire with no kind opens the contracts menu, themed title
    menu = dispatch_combat(combat, T, "alice", "hire", now=DAY)
    assert menu["ok"] and menu["menu_id"] == \
        "combat_contracts_menu"
    assert "The Arena" in menu["title"]
    assert "The Arena" in menu["text"]
    # hire <kind> [tier] [qty] [days]
    vest = dispatch_combat(combat, T, "alice", "hire",
                           ["vest", "2"], now=DAY, op_id="h-vest")
    assert vest["ok"] and vest["vest"]["charges"] == 6
    # militant = mercenary, named Devon-side as mercenary people
    mil = dispatch_combat(combat, T, "alice", "militant",
                          ["2", "1", "7"], now=DAY, op_id="h-mil")
    assert mil["ok"] and mil["kind"] == "mercenary"
    assert mil["people"][0]["tier"] == 2
    assert mil["people"][0]["name"]
    # hire militant <tier> composes too
    mil2 = dispatch_combat(combat, T, "alice", "hire",
                           ["militant", "1", "1", "7"], now=DAY,
                           op_id="h-mil2")
    assert mil2["ok"] and mil2["kind"] == "mercenary"
    # bare kind word buys
    ammo = dispatch_combat(combat, T, "alice", "ammo", ["1"],
                           now=DAY, op_id="h-ammo")
    assert ammo["ok"] and ammo["ammo"]["standard"] == 15
    # kind alias at the department surface too
    direct = combat.buy_contract(T, "alice", "militant", 1,
                                 days=7, now=DAY, op_id="h-direct")
    assert direct["ok"] and direct["kind"] == "mercenary"
    # exactly-once: replaying an alias hire charges nothing twice
    bal = arena.economy.balance(T, "alice")
    dup = dispatch_combat(combat, T, "alice", "militant",
                          ["2", "1", "7"], now=DAY, op_id="h-mil")
    assert dup.get("duplicate") is True
    assert arena.economy.balance(T, "alice") == bal


def test_button_tier_args_and_menus(arena, combat):
    fund(arena, "alice")
    # tier-suffix button buys that tier with no args
    vest = dispatch_combat(combat, T, "alice",
                           "combat_buy_vest_2", now=DAY,
                           op_id="b-vest2")
    assert vest["ok"] and vest["tier"] == 2
    assert vest["vest"]["charges"] == 6
    assert vest["vest"]["pools"] == {"2": 6}
    # explicit arg overrides the suffix
    pmc = dispatch_combat(combat, T, "alice", "combat_hire_pmc_3",
                          ["1", "1", "7"], now=DAY, op_id="b-pmc")
    assert pmc["ok"] and pmc["pmc"]["tier"] == 1
    # menu taps carry their tier arg; armoury door present,
    # WA 10-row budget respected on every menu
    contracts = build_combat_menu("combat_contracts_menu")
    assert len(contracts.actions) <= 10
    by_id = {a.id: a for a in contracts.actions}
    assert by_id["combat_buy_vest"].args == ("1",)
    assert "combat_armoury" in by_id
    for spec in COMBAT_MENUS.values():
        assert len(spec["actions"]) <= 10
    names = {c["name"]: c for c in COMBAT_COMMAND_INTENTS}
    assert "armoury" in names["arena_armoury"]["aliases"]
    assert "militant" in names["arena_hire"]["aliases"]
    assert "hire" in names["arena_hire"]["aliases"]


# ── tenant loot / crack caps ─────────────────────────────────────

def _clash_pair(arena, combat):
    for m in ("alice", "bob"):
        fund(arena, m)
        out = arena.register_citizen(T, m, "North", now=DAY)
        assert out["ok"], out
    combat.recruit_troops(T, "alice", "atk", 40, now=DAY,
                          op_id="atk")
    combat.buy_contract(T, "alice", "safecracker", 3, days=7,
                        now=DAY, op_id="crack")
    dep = arena.deposit(T, "bob", 20000, now=DAY, op_id="dep")
    assert dep["ok"], dep


def test_tenant_clash_loot_and_crack_caps_apply(arena, combat):
    _clash_pair(arena, combat)
    cfg = combat.configure(
        T, "boss", "group_admin",
        {"clash_loot_cap": 100, "crack_cap": 50},
        now=DAY, op_id="cfg-caps")
    assert cfg["ok"]
    assert cfg["combat_config"]["clash_loot_cap"] == 100
    assert cfg["combat_config"]["crack_cap"] == 50
    # caps are visible on the armoury read
    caps = combat.armoury(T, "alice", now=DAY)["caps"]
    assert caps["clash_loot_cap"] == 100
    assert caps["crack_cap"] == 50
    bob_wallet = arena.economy.balance(T, "bob")
    bob_bank = arena.economy.bank_balance(T, "bob")
    out = combat.clash(T, "alice", "bob", rng=AlwaysWin(),
                       now=NIGHT, op_id="clash-capped")
    assert out["ok"] and out["win"], out
    # uncapped rolls would take far more than the ceilings
    assert out["loot"] == 100
    assert out["bank_cracked"] == 50
    assert out["clash_loot_cap"] == 100
    assert out["crack_cap"] == 50
    assert arena.economy.balance(T, "bob") == bob_wallet - 100
    assert arena.economy.bank_balance(T, "bob") == bob_bank - 50
    # 0 lifts a ceiling; out-of-range and non-admin refused
    lifted = combat.configure(
        T, "boss", "group_admin", {"clash_loot_cap": 0},
        now=DAY, op_id="cfg-lift")
    assert lifted["ok"]
    assert lifted["combat_config"]["clash_loot_cap"] == 0
    bad = combat.configure(
        T, "boss", "group_admin", {"crack_cap": -5},
        now=DAY, op_id="cfg-bad")
    assert not bad["ok"]
    denied = combat.configure(
        T, "root", "system_owner", {"crack_cap": 1},
        now=DAY, op_id="cfg-denied")
    assert not denied["ok"] and denied["reason"] == "not_admin"


# ── vest stacking cap / pooled absorb / ammo cap ─────────────────

def test_vest_stacking_cap_refuses_before_debit(arena, combat):
    fund(arena, "alice")
    out = combat.buy_contract(T, "alice", "vest", 1, qty=9,
                              now=DAY, op_id="v9")
    assert out["ok"] and out["vest"]["charges"] == 27
    bal = arena.economy.balance(T, "alice")
    over = combat.buy_contract(T, "alice", "vest", 3, qty=1,
                               now=DAY, op_id="v-over")
    assert not over["ok"] and over["reason"] == "vest_cap"
    assert over["held"] == 27 and over["max"] == 30
    assert arena.economy.balance(T, "alice") == bal  # no debit
    # exactly to the cap is fine
    top = combat.buy_contract(T, "alice", "vest", 1, qty=1,
                              now=DAY, op_id="v-top")
    assert top["ok"] and top["vest"]["charges"] == 30


def test_vest_pools_no_absorb_upgrade_exploit(arena, combat):
    fund(arena, "alice")
    # cheap charges first, then one premium vest on top
    combat.buy_contract(T, "alice", "vest", 1, qty=2, now=DAY,
                        op_id="v-cheap")      # 6 charges @40%
    out = combat.buy_contract(T, "alice", "vest", 3, qty=1,
                              now=DAY, op_id="v-premium")
    assert out["vest"]["charges"] == 16
    assert out["vest"]["pools"] == {"1": 6, "3": 10}
    # settle hits against the pooled vest: the 10 premium
    # charges absorb 80%, then cheap charges absorb only the
    # 40% they were bought at — never upgraded
    profile = {"vest": dict(out["vest"]), "bodyguards": [],
               "hp": 100.0}
    profile["vest"] = {**out["vest"],
                       "pools": dict(out["vest"]["pools"])}
    pcts = []
    for _ in range(16):
        profile["hp"] = 100.0
        hit = combat._absorb(profile, 100.0, AlwaysWin())
        pcts.append(hit["vest_absorb_pct"])
    assert pcts == [80] * 10 + [40] * 6
    assert profile["vest"] is None  # spent vest is gone
    # legacy single-tier vest migrates into its own pool
    legacy = {"vest": {"tier": 2, "charges": 4,
                       "absorb_pct": 60},
              "bodyguards": [], "hp": 100.0}
    hit = combat._absorb(legacy, 100.0, AlwaysWin())
    assert hit["vest_absorb_pct"] == 60
    assert legacy["vest"]["pools"] == {"2": 3}


def test_ammo_cap_refuses_before_debit(arena, combat):
    fund(arena, "alice")
    for i in range(2):
        out = combat.buy_contract(T, "alice", "ammo", 1, qty=20,
                                  now=DAY, op_id=f"a{i}")
        assert out["ok"]
    assert out["ammo"]["standard"] == 405  # 5 welcome + 400
    bal = arena.economy.balance(T, "alice")
    over = combat.buy_contract(T, "alice", "ammo", 1, qty=20,
                               now=DAY, op_id="a-over")
    assert not over["ok"] and over["reason"] == "ammo_cap"
    assert over["max"] == 500
    assert arena.economy.balance(T, "alice") == bal
    # another type still has its own room
    ap = combat.buy_contract(T, "alice", "ammo", 2, qty=20,
                             now=DAY, op_id="a-ap")
    assert ap["ok"] and ap["ammo"]["ap"] == 200


# ── PMC / safecracker rehire extends ─────────────────────────────

def test_pmc_and_safecracker_rehire_extends(arena, combat):
    fund(arena, "alice")
    pmc = combat.buy_contract(T, "alice", "pmc", 2, days=7,
                              now=DAY, op_id="p1")
    cracker = combat.buy_contract(T, "alice", "safecracker", 2,
                                  days=7, now=DAY, op_id="c1")
    assert pmc["rehired"] is False
    # rehire a day later at a LOWER tier: same firm/cracker,
    # remaining days kept + 7 more, tier/level never downgrade
    pmc2 = combat.buy_contract(T, "alice", "pmc", 1, days=7,
                               now=DAY + 86400, op_id="p2")
    assert pmc2["ok"] and pmc2["rehired"] is True
    assert pmc2["extended_days"] == 7
    assert pmc2["pmc"]["firm"] == pmc["pmc"]["firm"]
    assert pmc2["pmc"]["tier"] == 2
    assert pmc2["pmc"]["mult"] == pmc["pmc"]["mult"]
    assert pmc2["pmc"]["until"] == DAY + 14 * 86400
    cracker2 = combat.buy_contract(
        T, "alice", "safecracker", 1, days=7,
        now=DAY + 86400, op_id="c2")
    assert cracker2["rehired"] is True
    assert cracker2["safecracker"]["name"] == \
        cracker["safecracker"]["name"]
    assert cracker2["safecracker"]["level"] == 2
    assert cracker2["safecracker"]["until"] == DAY + 14 * 86400
    # duplicate rehire op does not extend twice
    dup = combat.buy_contract(T, "alice", "pmc", 1, days=7,
                              now=DAY + 86400, op_id="p2")
    assert dup.get("duplicate") is True
    loadout = combat.status(T, "alice", now=DAY)["loadout"]
    assert loadout["pmc"]["until"] == DAY + 14 * 86400
    # upgrade rehire raises tier and still extends from expiry
    pmc3 = combat.buy_contract(T, "alice", "pmc", 3, days=7,
                               now=DAY + 2 * 86400, op_id="p3")
    assert pmc3["pmc"]["tier"] == 3
    assert pmc3["pmc"]["until"] == DAY + 21 * 86400
    # after real expiry a fresh contract starts from now
    fresh = combat.buy_contract(T, "alice", "safecracker", 1,
                                days=7, now=DAY + 30 * 86400,
                                op_id="c3")
    assert fresh["rehired"] is False
    assert fresh["safecracker"]["until"] == DAY + 37 * 86400


def test_rehire_priced_at_kept_tier_not_requested(arena, combat):
    # Breaker: rehire keeps tier/level, so it must be priced
    # at the kept tier — tier-1 ask must not buy another
    # week of tier-2 cover at the tier-1 rate.
    fund(arena, "alice")
    fund(arena, "bob")
    pmc = combat.buy_contract(T, "alice", "pmc", 2, days=7,
                              now=DAY, op_id="kp1")
    cracker = combat.buy_contract(T, "alice", "safecracker", 2,
                                  days=7, now=DAY, op_id="kc1")
    # same market day, lower-tier ask, same days: exact
    # tier-2 price again for both kinds
    pmc2 = combat.buy_contract(T, "alice", "pmc", 1, days=7,
                               now=DAY, op_id="kp2")
    assert pmc2["rehired"] is True and pmc2["pmc"]["tier"] == 2
    assert pmc2["tier"] == 2 and pmc2["requested_tier"] == 1
    assert pmc2["price"] == pmc["price"]
    cracker2 = combat.buy_contract(
        T, "alice", "safecracker", 1, days=7, now=DAY,
        op_id="kc2")
    assert cracker2["rehired"] is True
    assert cracker2["safecracker"]["level"] == 2
    assert cracker2["tier"] == 2
    assert cracker2["requested_tier"] == 1
    assert cracker2["price"] == cracker["price"]
    # a genuinely fresh tier-1 hire really is cheaper
    fresh = combat.buy_contract(T, "bob", "pmc", 1, days=7,
                                now=DAY, op_id="kp3")
    assert fresh["rehired"] is False and fresh["tier"] == 1
    assert fresh["price"] < pmc2["price"]
    # wallet was debited the kept-tier prices, not tier-1
    assert arena.economy.balance(T, "alice") == \
        60000 - 2 * pmc["price"] - 2 * cracker["price"]
