"""Wave 29 combat: boss raids, contracts, citizen clash,
scammer-ring bust, heist defence.

Isolated tmp stores only; deterministic clocks/seeds; synthetic
member ids; no network, no shared-file edits under test.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from nomorals.arena import Arena
from nomorals.arena.combat import (
    COMBAT_COMMAND_INTENTS,
    COMBAT_MENUS,
    CombatDepartment,
    build_combat_menu,
    combat_menu_reply,
    dispatch_combat,
    generate_name,
    seeded_rng,
)
from nomorals.arena.menus import parse_reply

T = "whatsapp:combat-a"
T2 = "telegram:combat-b"


def ts(hour=12, day=5):
    return datetime(2026, 1, day, hour,
                    tzinfo=timezone.utc).timestamp()


DAY = ts(12)      # default tenant day 08-20 UTC
NIGHT = ts(23)    # default tenant night 20-08 UTC


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


@pytest.fixture()
def combat(arena):
    return CombatDepartment(arena)


_counter = [0]


def fund(arena, tenant, member, amount=20000):
    _counter[0] += 1
    arena.economy.verify_member(tenant, member)
    entry = arena.economy.award(
        tenant, member, amount, "test fund", ref="test",
        now=DAY, op_id=f"fund-{_counter[0]}")
    assert entry is not None


def citizen(arena, tenant, member, region="North"):
    out = arena.register_citizen(tenant, member, region, now=DAY)
    assert out["ok"], out


class AlwaysWin:
    """RNG stub: every roll succeeds, mid-range uniforms."""
    def random(self):
        return 0.0

    def uniform(self, lo, hi):
        return (lo + hi) / 2

    def choice(self, seq):
        return seq[0]

    def randint(self, lo, hi):
        return lo


class AlwaysLose(AlwaysWin):
    def random(self):
        return 0.999


class SequenceRng(AlwaysWin):
    def __init__(self, randoms):
        self._randoms = list(randoms)

    def random(self):
        return self._randoms.pop(0) if self._randoms else 0.0


# ── seeded living generation ─────────────────────────────────────

def test_seeded_names_reproducible_and_tenant_scoped(arena,
                                                      combat):
    fund(arena, T, "alice")
    fund(arena, T2, "alice")
    a = combat.spawn_boss(T, "alice", 2, seed="weekly",
                          now=DAY, op_id="b1")
    b = combat.spawn_boss(T2, "alice", 2, seed="weekly",
                          now=DAY, op_id="b1")
    assert a["ok"] and b["ok"]
    # same seed, different tenant = different living world
    assert a["boss"]["name"] != b["boss"]["name"]
    assert a["boss"]["id"] != b["boss"]["id"]
    # pure generation replays exactly
    name1 = generate_name(seeded_rng(T, "boss", "weekly"),
                          "en", "boss")
    name2 = generate_name(seeded_rng(T, "boss", "weekly"),
                          "en", "boss")
    assert name1 == name2 and "," in name1  # epithet composed
    # novelty: next boss in same tenant gets a fresh name
    combat.advance(T, now=DAY + 13 * 3600, op_id="tick1")
    c = combat.spawn_boss(T, "alice", 2, seed="weekly",
                          now=DAY + 14 * 3600, op_id="b2")
    assert c["ok"] and c["boss"]["name"] != a["boss"]["name"]


def test_boss_generated_hp_bounty_weakness(arena, combat):
    fund(arena, T, "alice")
    out = combat.spawn_boss(T, "alice", 3, seed="s3", now=DAY,
                            op_id="spawn3")
    boss = out["boss"]
    assert boss["max_hp"] > 1000 and boss["hp"] == boss["max_hp"]
    assert boss["bounty"] > 500
    assert boss["weakness"] in ("precise", "heavy", "support",
                                "standard")
    assert boss["affixes"] and boss["region"]
    assert out["notify"][0]["member"] == "group"
    # one active boss per tenant
    again = combat.spawn_boss(T, "alice", 1, now=DAY,
                              op_id="spawn-again")
    assert not again["ok"] and again["reason"] == "boss_active"


# ── boss raid: team strike, MVP, exactly-once ────────────────────

def test_boss_team_strike_mvp_bounty_exactly_once(arena,
                                                  combat):
    for m in ("alice", "bob", "carol"):
        fund(arena, T, m)
    boss = combat.spawn_boss(T, "alice", 1, seed="raid",
                             now=DAY, op_id="spawn")["boss"]
    # strike before joining is refused, no ammo burned
    early = combat.strike_boss(T, "bob", now=DAY, op_id="early")
    assert not early["ok"] and early["reason"] == "not_on_team"
    for m in ("alice", "bob", "carol"):
        assert combat.join_boss(T, m, now=DAY,
                                op_id=f"join-{m}")["ok"]
        combat.buy_contract(T, m, "ammo", 3, qty=5, now=DAY,
                            op_id=f"ammo-{m}")
        combat.buy_contract(T, m, "mercenary", 3, days=7,
                            now=DAY, op_id=f"merc-{m}")
    before = {m: arena.economy.balance(T, m)
              for m in ("alice", "bob", "carol")}
    killed = None
    for i in range(60):
        striker = ("alice", "bob", "carol")[i % 3]
        # alice strikes heavy with incendiary: she should MVP
        style = "heavy" if striker == "alice" else "standard"
        ammo = "incendiary" if striker == "alice" else "standard"
        out = combat.strike_boss(
            T, striker, style=style, ammo_type=ammo,
            rng=AlwaysWin(), now=DAY + i, op_id=f"strike-{i}")
        assert out["ok"], out
        assert out["damage"] > 0
        if out["killed"]:
            killed = (striker, out)
            break
    assert killed, "boss never died"
    killer, final = killed
    assert final["settled"] and final["killing_blow"] == killer
    assert final["mvp"] == "alice"
    assert sum(final["shares"].values()) == boss["bounty"]
    assert final["shares"]["alice"] == max(
        final["shares"].values())
    for m, share in final["shares"].items():
        assert arena.economy.balance(T, m) == before[m] + share
    status = combat.status(T, "alice", now=DAY)
    assert status["loadout"]["stats"]["mvp"] == 1
    assert status["loadout"]["stats"]["boss_kills"] == 1
    # exactly-once: replay of the killing op pays nothing twice
    replay = combat.strike_boss(
        T, killer, style="standard", rng=AlwaysWin(),
        now=DAY + 99, op_id=f"strike-{i}")
    assert replay.get("duplicate") is True
    for m, share in final["shares"].items():
        assert arena.economy.balance(T, m) == before[m] + share
    # a different op id cannot re-settle a dead boss
    zombie = combat.strike_boss(T, "alice", now=DAY + 100,
                                op_id="zombie")
    assert not zombie["ok"]
    assert zombie["reason"] in ("boss_closed", "no_boss")


def test_boss_counterattack_vest_bodyguard_absorb(arena,
                                                  combat):
    fund(arena, T, "alice")
    combat.spawn_boss(T, "alice", 5, seed="big", now=DAY,
                      op_id="spawn")
    combat.join_boss(T, "alice", now=DAY, op_id="join")
    combat.buy_contract(T, "alice", "vest", 3, now=DAY,
                        op_id="vest")
    combat.buy_contract(T, "alice", "bodyguard", 3, days=7,
                        now=DAY, op_id="guard")
    combat.buy_contract(T, "alice", "ammo", 1, qty=5, now=DAY,
                        op_id="ammo")
    saw_absorb = False
    for i in range(10):
        out = combat.strike_boss(T, "alice", style="heavy",
                                 rng=AlwaysWin(), now=DAY + i,
                                 op_id=f"s{i}")
        assert out["ok"]
        if out["losses"]:
            assert out["losses"]["vest_absorbed"] > 0
            saw_absorb = True
            break
    assert saw_absorb
    loadout = combat.status(T, "alice", now=DAY)["loadout"]
    assert loadout["vest"]["charges"] < 10


def test_boss_escape_via_tick(arena, combat):
    fund(arena, T, "alice")
    combat.spawn_boss(T, "alice", 1, seed="esc", now=DAY,
                      op_id="spawn")
    out = combat.advance(T, now=DAY + 13 * 3600, op_id="tick")
    assert any(e.startswith("boss_escaped") for e in
               out["events"])
    assert out["notify"]
    # tick replay is a receipt, not a second escape
    replay = combat.advance(T, now=DAY + 13 * 3600,
                            op_id="tick")
    assert replay.get("duplicate") is True
    late = combat.join_boss(T, "alice", now=DAY + 13 * 3600,
                            op_id="late")
    assert not late["ok"]


# ── contracts ────────────────────────────────────────────────────

def test_contracts_named_people_gear_and_market(arena, combat):
    fund(arena, T, "alice")
    catalog = combat.catalog(T, now=DAY)
    assert set(catalog["offers"]) == {
        "bodyguard", "mercenary", "vest", "ammo", "pmc",
        "safecracker"}
    assert len(catalog["market"]["firms"]) == 3
    # same tenant+day market is stable
    assert combat.catalog(T, now=DAY + 60)["market"] == \
        catalog["market"]
    guard = combat.buy_contract(T, "alice", "bodyguard", 2,
                                qty=2, days=7, now=DAY,
                                op_id="g1")
    assert guard["ok"] and len(guard["people"]) == 2
    names = [p["name"] for p in guard["people"]]
    assert len(set(names)) == 2 and all(" " in n for n in names)
    merc = combat.buy_contract(T, "alice", "mercenary", 2,
                               days=7, now=DAY, op_id="m1")
    assert merc["people"][0]["skill"] > 0
    vest = combat.buy_contract(T, "alice", "vest", 2, now=DAY,
                               op_id="v1")
    assert vest["vest"]["charges"] == 6
    ammo = combat.buy_contract(T, "alice", "ammo", 2, qty=3,
                               now=DAY, op_id="a1")
    assert ammo["ammo"]["ap"] == 30
    pmc = combat.buy_contract(T, "alice", "pmc", 2, days=7,
                              now=DAY, op_id="p1")
    assert pmc["pmc"]["firm"] and pmc["pmc"]["mult"] > 1
    cracker = combat.buy_contract(T, "alice", "safecracker", 2,
                                  days=7, now=DAY, op_id="c1")
    assert cracker["safecracker"]["level"] == 2
    assert cracker["safecracker"]["name"]
    loadout = combat.status(T, "alice", now=DAY)["loadout"]
    assert loadout["attack_power"] > 20
    assert loadout["defense_power"] > 20
    # duplicate purchase op charges once
    bal = arena.economy.balance(T, "alice")
    dup = combat.buy_contract(T, "alice", "vest", 2, now=DAY,
                              op_id="v1")
    assert dup.get("duplicate") is True
    assert arena.economy.balance(T, "alice") == bal
    # unknown kind / tier refused cleanly
    assert not combat.buy_contract(
        T, "alice", "tank", 1, now=DAY, op_id="x1")["ok"]
    assert not combat.buy_contract(
        T, "alice", "vest", 9, now=DAY, op_id="x2")["ok"]


def test_contracts_expire_and_funds_gate(arena, combat):
    fund(arena, T, "poor", amount=10)
    broke = combat.buy_contract(T, "poor", "bodyguard", 3,
                                days=30, now=DAY, op_id="broke")
    assert not broke["ok"] and broke["reason"] == "funds"
    fund(arena, T, "alice")
    combat.buy_contract(T, "alice", "bodyguard", 1, days=1,
                        now=DAY, op_id="g")
    combat.buy_contract(T, "alice", "pmc", 1, days=1, now=DAY,
                        op_id="p")
    later = combat.status(T, "alice", now=DAY + 2 * 86400)
    assert later["loadout"]["bodyguards"] == []
    assert later["loadout"]["pmc"] is None


def test_recruit_troops(arena, combat):
    fund(arena, T, "alice")
    out = combat.recruit_troops(T, "alice", "atk", 20, now=DAY,
                                op_id="r1")
    assert out["ok"] and out["troops"]["atk"] == 20
    out = combat.recruit_troops(T, "alice", "defence", 15,
                                now=DAY, op_id="r2")
    assert out["troops"]["def"] == 15
    assert not combat.recruit_troops(
        T, "alice", "cavalry", 5, now=DAY, op_id="r3")["ok"]


# ── citizen clash ────────────────────────────────────────────────

def _clash_setup(arena, combat):
    for m in ("alice", "bob"):
        fund(arena, T, m)
        citizen(arena, T, m)
    combat.recruit_troops(T, "alice", "atk", 40, now=DAY,
                          op_id="atk")
    combat.buy_contract(T, "alice", "mercenary", 3, days=7,
                        now=DAY, op_id="merc")
    combat.buy_contract(T, "alice", "safecracker", 3, days=7,
                        now=DAY, op_id="crack")
    combat.recruit_troops(T, "bob", "def", 25, now=DAY,
                          op_id="def")
    combat.buy_contract(T, "bob", "bodyguard", 2, days=7,
                        now=DAY, op_id="guard")
    combat.buy_contract(T, "bob", "vest", 2, now=DAY,
                        op_id="vest")
    # bob banks clean money for the safecracker to crack
    dep = arena.deposit(T, "bob", 5000, now=DAY, op_id="dep")
    assert dep["ok"], dep


def test_clash_win_loot_safecracker_losses(arena, combat):
    _clash_setup(arena, combat)
    bob_before = arena.economy.balance(T, "bob")
    bank_before = arena.economy.bank_balance(T, "bob")
    out = combat.clash(T, "alice", "bob", rng=AlwaysWin(),
                       now=NIGHT, op_id="clash1")
    assert out["ok"] and out["win"], out
    assert out["loot"] > 0
    assert out["bank_cracked"] > 0
    assert arena.economy.bank_balance(T, "bob") == \
        bank_before - out["bank_cracked"]
    assert arena.economy.balance(T, "bob") == \
        bob_before - out["loot"]
    # losses are real and reported on both sides
    assert "attacker_troops" in out["losses"]
    assert "defender_troops" in out["losses"]
    assert out["losses"]["defender"]["vest_absorbed"] > 0
    assert out["notify"][0]["member"] == "bob"
    # loot lands dirty
    wallet = arena.wallet(T, "alice", now=NIGHT)
    assert wallet["dirty"] >= out["loot"] + out["bank_cracked"]
    # protection window + cooldown gate the farm loop
    again = combat.clash(T, "alice", "bob", rng=AlwaysWin(),
                         now=NIGHT + 4 * 3600, op_id="clash2")
    assert not again["ok"]
    assert again["reason"] == "target_protected"
    # duplicate op replays, moves nothing
    bal = arena.economy.balance(T, "alice")
    dup = combat.clash(T, "alice", "bob", rng=AlwaysWin(),
                       now=NIGHT, op_id="clash1")
    assert dup.get("duplicate") is True
    assert arena.economy.balance(T, "alice") == bal


def test_clash_loss_and_citizen_gates(arena, combat):
    _clash_setup(arena, combat)
    fund(arena, T, "mallory")
    # non-citizen attacker refused
    out = combat.clash(T, "mallory", "bob", now=NIGHT,
                       op_id="nc1")
    assert not out["ok"] and out["reason"] == "not_citizen"
    # non-citizen target refused
    out = combat.clash(T, "alice", "mallory", now=NIGHT,
                       op_id="nc2")
    assert not out["ok"]
    assert out["reason"] == "target_not_citizen"
    # daytime clash refused (night verb)
    out = combat.clash(T, "alice", "bob", now=DAY, op_id="nc3")
    assert not out["ok"] and out["reason"] == "closed"
    # losing clash: no loot, attacker bleeds, defender scores
    bob_before = arena.economy.balance(T, "bob")
    out = combat.clash(T, "alice", "bob", rng=AlwaysLose(),
                       now=NIGHT, op_id="lose1")
    assert out["ok"] and not out["win"]
    assert out["loot"] == 0 and out["bank_cracked"] == 0
    assert arena.economy.balance(T, "bob") == bob_before
    stats = combat.status(T, "bob", now=NIGHT)["loadout"]["stats"]
    assert stats["clash_wins"] == 1


def test_clash_pmc_boosts_both_sides(arena, combat):
    _clash_setup(arena, combat)
    base_atk = combat.status(T, "alice", now=DAY)["loadout"][
        "attack_power"]
    combat.buy_contract(T, "alice", "pmc", 3, days=7, now=DAY,
                        op_id="pmc-a")
    boosted = combat.status(T, "alice", now=DAY)["loadout"][
        "attack_power"]
    assert boosted > base_atk
    base_def = combat.status(T, "bob", now=DAY)["loadout"][
        "defense_power"]
    combat.buy_contract(T, "bob", "pmc", 3, days=7, now=DAY,
                        op_id="pmc-b")
    assert combat.status(T, "bob", now=DAY)["loadout"][
        "defense_power"] > base_def


# ── scammer ring ─────────────────────────────────────────────────

def test_ring_bust_team_seizure_exactly_once(arena, combat):
    for m in ("alice", "bob"):
        fund(arena, T, m)
        combat.buy_contract(T, m, "mercenary", 3, qty=2,
                            days=7, now=DAY, op_id=f"merc-{m}")
        combat.recruit_troops(T, m, "atk", 30, now=DAY,
                              op_id=f"atk-{m}")
    ring = combat.spawn_ring(T, "alice", 2, seed="ring1",
                             now=DAY, op_id="ring")["ring"]
    assert ring["stash"] > 0 and len(ring["members"]) >= 3
    assert ring["name"].startswith("The ")
    # bust before joining refused
    early = combat.bust_ring(T, "alice", now=DAY, op_id="early")
    assert not early["ok"] and early["reason"] == "not_on_team"
    for m in ("alice", "bob"):
        assert combat.join_ring(T, m, now=DAY,
                                op_id=f"join-{m}")["ok"]
    before = {m: arena.economy.balance(T, m)
              for m in ("alice", "bob")}
    out = combat.bust_ring(T, "alice", rng=AlwaysWin(),
                           now=DAY + 60, op_id="bust")
    assert out["ok"] and out["bust"], out
    assert out["arrested"] == len(ring["members"])
    assert out["seized"] == ring["stash"]
    assert sum(out["shares"].values()) == ring["stash"]
    for m, share in out["shares"].items():
        assert arena.economy.balance(T, m) == before[m] + share
    # replay + re-bust both move nothing
    dup = combat.bust_ring(T, "alice", rng=AlwaysWin(),
                           now=DAY + 61, op_id="bust")
    assert dup.get("duplicate") is True
    again = combat.bust_ring(T, "alice", rng=AlwaysWin(),
                             now=DAY + 62, op_id="bust2")
    assert not again["ok"]
    for m, share in out["shares"].items():
        assert arena.economy.balance(T, m) == before[m] + share


def test_ring_failed_bust_relocates_and_grows(arena, combat):
    fund(arena, T, "alice")
    ring = combat.spawn_ring(T, "alice", 3, seed="slippery",
                             now=DAY, op_id="ring")["ring"]
    combat.join_ring(T, "alice", now=DAY, op_id="join")
    out = combat.bust_ring(T, "alice", rng=AlwaysLose(),
                           now=DAY + 60, op_id="bust")
    assert out["ok"] and not out["bust"] and not out["partial"]
    assert out["seized"] == 0
    moved = out["ring"]
    assert moved["status"] == "active"
    assert moved["relocations"] == 1
    assert moved["region"] != ring["region"]
    assert moved["stash"] > ring["stash"]
    assert moved["defense"] > ring["defense"]
    assert moved["team"] == []  # team must re-form


# ── heist defence ────────────────────────────────────────────────

def test_heist_defense_hold_bounty_and_losses(arena, combat):
    fund(arena, T, "alice")
    combat.recruit_troops(T, "alice", "def", 40, now=DAY,
                          op_id="def")
    combat.buy_contract(T, "alice", "bodyguard", 3, qty=2,
                        days=7, now=DAY, op_id="guard")
    combat.buy_contract(T, "alice", "vest", 3, now=DAY,
                        op_id="vest")
    armed = combat.arm_defense(T, "alice", "fortress", now=DAY,
                               op_id="arm")
    assert armed["ok"] and armed["defense_power"] > 60
    threat = combat.spawn_heist_threat(
        T, "alice", 2, seed="crew1", now=DAY,
        op_id="threat")["threat"]
    assert threat["crew_name"] and threat["power"] > 0
    before = arena.economy.balance(T, "alice")
    out = combat.resolve_defense(T, "alice", rng=AlwaysWin(),
                                 now=DAY + 60, op_id="resolve")
    assert out["ok"] and out["held"], out
    assert out["bounty"] > 0 and out["loot"] == 0
    assert arena.economy.balance(T, "alice") == \
        before + out["bounty"]
    assert "defender_troops" in out["losses"]
    # exactly-once settlement
    dup = combat.resolve_defense(T, "alice", rng=AlwaysWin(),
                                 now=DAY + 61, op_id="resolve")
    assert dup.get("duplicate") is True
    again = combat.resolve_defense(T, "alice", now=DAY + 62,
                                   op_id="resolve2")
    assert not again["ok"] and again["reason"] == "no_threat"
    assert arena.economy.balance(T, "alice") == \
        before + out["bounty"]


def test_heist_defense_breach_loot_and_crack(arena, combat):
    fund(arena, T, "alice")
    arena.deposit(T, "alice", 4000, now=DAY, op_id="dep")
    # no defence fielded, tier-5 crew with a safecracker roll
    threat = None
    for i in range(20):
        out = combat.spawn_heist_threat(
            T, "alice", 5, seed=f"crew-{i}", now=DAY,
            op_id=f"threat-{i}")
        if out["ok"] and out["threat"]["safecracker"]:
            threat = out["threat"]
            break
        if out["ok"]:
            combat.resolve_defense(T, "alice", rng=AlwaysWin(),
                                   now=DAY, op_id=f"clear-{i}")
    assert threat and threat["safecracker"]
    wallet_before = arena.economy.balance(T, "alice")
    bank_before = arena.economy.bank_balance(T, "alice")
    out = combat.resolve_defense(T, "alice", rng=AlwaysLose(),
                                 now=DAY + 60, op_id="breach")
    # AlwaysLose also fails the crack roll (0.999 >= odds), so
    # wallet loot is the guaranteed leg here
    assert out["ok"] and not out["held"]
    assert out["loot"] > 0
    assert arena.economy.balance(T, "alice") == \
        wallet_before - out["loot"] - out["bank_cracked"]
    assert arena.economy.bank_balance(T, "alice") == \
        bank_before - out["bank_cracked"]
    stats = combat.status(T, "alice", now=DAY)["loadout"]["stats"]
    assert stats["defense_losses"] >= 1


def test_member_led_heist_vs_defense(arena, combat):
    for m in ("alice", "bob"):
        fund(arena, T, m)
    combat.recruit_troops(T, "alice", "atk", 40, now=DAY,
                          op_id="atk")
    combat.buy_contract(T, "alice", "safecracker", 3, days=7,
                        now=DAY, op_id="crack")
    combat.recruit_troops(T, "bob", "def", 10, now=DAY,
                          op_id="def")
    combat.arm_defense(T, "bob", "vault", now=DAY, op_id="arm")
    arena.deposit(T, "bob", 3000, now=DAY, op_id="dep")
    # defence roll fails, safecracker roll succeeds
    out = combat.attack_defense(
        T, "alice", "bob", rng=SequenceRng([0.999, 0.0]),
        now=NIGHT, op_id="heist1")
    assert out["ok"] and not out["held"], out
    assert out["loot"] > 0
    assert out["bank_cracked"] > 0
    assert out["attacker_losses"]["troops"] >= 0
    assert out["notify"][0]["member"] == "bob"
    # loot lands dirty for the attacker
    assert arena.wallet(T, "alice", now=NIGHT)["dirty"] >= \
        out["loot"]
    # cooldown gates repeat heists
    again = combat.attack_defense(T, "alice", "bob",
                                  rng=AlwaysWin(),
                                  now=NIGHT + 3600,
                                  op_id="heist2")
    assert not again["ok"] and again["reason"] == "cooldown"


def test_threat_expires_unopposed_via_tick(arena, combat):
    fund(arena, T, "alice")
    combat.spawn_heist_threat(T, "alice", 1, seed="late",
                              now=DAY, op_id="threat")
    out = combat.advance(T, now=DAY + 7 * 3600, op_id="tick")
    assert any(e.startswith("threat_struck") for e in
               out["events"])
    assert out["notify"]
    status = combat.status(T, "alice", now=DAY + 7 * 3600)
    assert status["threats"] == []


# ── multi-tenancy ────────────────────────────────────────────────

def test_tenant_isolation(arena, combat):
    for tenant in (T, T2):
        fund(arena, tenant, "alice")
    combat.spawn_boss(T, "alice", 1, seed="iso", now=DAY,
                      op_id="same-op")
    # same op id in another tenant is a different operation
    other = combat.spawn_boss(T2, "alice", 1, seed="iso",
                              now=DAY, op_id="same-op")
    assert other["ok"] and not other.get("duplicate")
    combat.join_boss(T, "alice", now=DAY, op_id="join")
    # joining in T does not put alice on T2's team
    strike = combat.strike_boss(T2, "alice", now=DAY,
                                op_id="strike")
    assert not strike["ok"] and strike["reason"] == "not_on_team"
    # contracts bought in T do not leak into T2
    combat.buy_contract(T, "alice", "vest", 3, now=DAY,
                        op_id="vest")
    assert combat.status(T2, "alice", now=DAY)["loadout"][
        "vest"] is None
    assert combat.status(T, "alice", now=DAY)["loadout"][
        "vest"]["charges"] == 10


def test_admin_configure_tenant_sovereignty(arena, combat):
    out = combat.configure(T, "boss", "group_admin",
                           {"boss_hp_scale": 2.0}, now=DAY,
                           op_id="cfg1")
    assert out["ok"]
    assert out["combat_config"]["boss_hp_scale"] == 2.0
    # system owner is not a tenant principal
    denied = combat.configure(T, "root", "system_owner",
                              {"boss_hp_scale": 0.5}, now=DAY,
                              op_id="cfg2")
    assert not denied["ok"] and denied["reason"] == "not_admin"
    bad = combat.configure(T, "boss", "group_admin",
                           {"god_mode": True}, now=DAY,
                           op_id="cfg3")
    assert not bad["ok"]


# ── buttons / menus / dispatch ───────────────────────────────────

def test_combat_menus_buttons_all_surfaces():
    for menu_id, spec in COMBAT_MENUS.items():
        menu = build_combat_menu(menu_id)
        assert menu.action_ids()
        assert len(menu.actions) <= 10  # WA list budget
        for action in menu.actions:
            payload = f"arena:{action.id}"
            assert len(payload.encode()) <= 64  # TG callback
            assert combat_menu_reply(payload, menu) == action.id
            assert parse_reply(payload, menu) == action.id
        assert combat_menu_reply("1", menu) == \
            menu.actions[0].id
        assert combat_menu_reply("hello", menu) is None


def test_dispatch_menu_and_leaf_exactly_once(arena, combat):
    fund(arena, T, "alice")
    menu = dispatch_combat(combat, T, "alice", "combat_home",
                           now=DAY)
    assert menu["ok"]
    assert "Boss raid" in menu["text"]
    assert menu["whatsapp"]["kind"] in ("buttons", "list")
    assert menu["telegram"]["kind"] == "inline_keyboard"
    assert menu["telegram"]["keyboard"]
    # numbered fallback always rides along
    assert "1." in menu["whatsapp"]["text"]
    spawned = dispatch_combat(combat, T, "alice",
                              "arena:combat_boss_spawn", ["1"],
                              now=DAY, op_id="d-spawn")
    assert spawned["ok"] and spawned["boss"]["hp"] > 0
    assert spawned["menu"]["menu_id"] == "combat_boss_menu"
    joined = dispatch_combat(combat, T, "alice",
                             "combat_boss_join", now=DAY,
                             op_id="d-join")
    assert joined["ok"]
    struck = dispatch_combat(combat, T, "alice",
                             "combat_boss_strike", now=DAY,
                             op_id="d-strike")
    assert struck["ok"] and struck["damage"] > 0
    replay = dispatch_combat(combat, T, "alice",
                             "combat_boss_strike", now=DAY,
                             op_id="d-strike")
    assert replay.get("duplicate") is True
    hired = dispatch_combat(combat, T, "alice",
                            "combat_hire_bodyguard",
                            ["1", "1", "7"], now=DAY,
                            op_id="d-hire")
    assert hired["ok"] and hired["people"]
    unknown = dispatch_combat(combat, T, "alice", "combat_nope",
                              now=DAY)
    assert not unknown["ok"]


def test_command_intents_declared_for_integrator():
    names = [c["name"] for c in COMBAT_COMMAND_INTENTS]
    assert len(names) == len(set(names))
    for intent in COMBAT_COMMAND_INTENTS:
        assert intent["menu"] in COMBAT_MENUS
        assert intent["blurb"]
    assert {"arena_combat", "arena_boss", "arena_boss_join",
            "arena_boss_strike", "arena_contracts",
            "arena_troops", "arena_clash", "arena_ring",
            "arena_ring_join", "arena_ring_bust",
            "arena_defense"} <= set(names)


def test_status_snapshot_and_defense_profile(arena, combat):
    fund(arena, T, "alice")
    combat.buy_contract(T, "alice", "bodyguard", 2, days=7,
                        now=DAY, op_id="g")
    combat.arm_defense(T, "alice", "ambush", now=DAY,
                       op_id="arm")
    status = combat.status(T, "alice", now=DAY)
    assert status["ok"] and status["boss"] is None
    assert status["loadout"]["ammo"]["standard"] == 5
    # integrator read over loaded state
    state = arena._load(T)
    profile = combat.defense_profile(state, "alice", DAY)
    assert profile["armed"] and profile["stance"] == "ambush"
    assert profile["bodyguards"] == 1
    assert profile["defense_power"] > 0
    ghost = combat.defense_profile(state, "nobody", DAY)
    assert ghost["defense_power"] == 0.0
