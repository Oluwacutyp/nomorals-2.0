"""Wave 30 builder B: arena tick hooks (boss/clash, jail, bunker,
departure, season) + canonical economy binding.

Isolated tmp stores only; fake/no transport — notify are intents,
money is the real group-economy ledger in a tmp dir.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from nomorals.arena import Arena, build_departments, career_slice
from nomorals.arena.careers import depart_member, register_member
from nomorals.arena.config import resolve_config
from nomorals.arena.scheduling import run_tick_batch, tick_slot
from nomorals.community.department import safe_group_stem

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"


def ts(day=5, hour=12):
    return datetime(2026, 1, day, hour, tzinfo=timezone.utc) \
        .timestamp()


DAY = ts()


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


@pytest.fixture()
def dept(arena):
    return build_departments(arena)


def fund(arena, tenant, member, amount, op):
    arena.economy.verify_member(tenant, member)
    entry = arena.economy.award(
        tenant, member, amount, "test fund", ref="test",
        now=DAY, op_id=op)
    assert entry is not None


def balance(arena, tenant, member):
    return arena.economy.balance(tenant, member)


# ── economy binding: one ledger, no double mint ──────────────────

def test_departments_share_one_economy_and_store(arena, dept):
    report = dept.binding_report()
    assert all(report.values()), report
    # cached singleton per store: in-memory state never forks
    assert build_departments(arena) is dept
    assert dept.justice.economy is arena.economy
    assert dept.vaults.economy is arena.economy
    assert dept.land.economy is arena.economy
    assert dept.combat.arena is arena


def test_credit_earn_exactly_once_and_empty_op_refused(
        arena, dept):
    credit = dept.binding.credit_earn
    assert credit(T, "ada", 100, "quest", "q1", DAY, "op-1")
    # retry: same op, even a different amount, mints nothing more
    assert credit(T, "ada", 999, "quest", "q1", DAY, "op-1")
    assert balance(arena, T, "ada") == 100
    # no op id = no dedupe identity = refused, never minted
    assert not credit(T, "ada", 50, "quest", "q2", DAY, "")
    assert balance(arena, T, "ada") == 100
    # pseudo-members are ledger machinery, not earners
    assert not credit(T, "bank:vault", 50, "x", "y", DAY, "op-2")
    assert balance(arena, T, "ada") == 100


def test_ledger_delta_namespaced_exactly_once(arena, dept):
    fund(arena, T, "ada", 1000, "fund-1")
    markets = dept.binding.ledger_delta("markets")
    casino = dept.binding.ledger_delta("casino")
    # same caller op id in two departments = two distinct legs
    assert markets(T, "ada", -200, "shared-op", "buy")
    assert casino(T, "ada", -200, "shared-op", "stake")
    assert balance(arena, T, "ada") == 600
    # retries of either leg move nothing
    assert markets(T, "ada", -200, "shared-op", "buy")
    assert casino(T, "ada", -200, "shared-op", "stake")
    assert balance(arena, T, "ada") == 600
    # payout exactly once; empty op refused both ways
    assert casino(T, "ada", 350, "win-1", "payout")
    assert casino(T, "ada", 350, "win-1", "payout")
    assert not casino(T, "ada", 350, "", "payout")
    assert not markets(T, "ada", -10, "", "buy")
    assert balance(arena, T, "ada") == 950
    # insufficient debit refuses, moves nothing
    assert not markets(T, "ada", -99999, "big", "buy")
    assert balance(arena, T, "ada") == 950
    # department balance reads the canonical wallet, no purse
    assert dept.markets.balance(T, "ada") == 950
    assert dept.casino.balance(T, "ada") == 950


def test_world_hooks_bound_to_canonical_ledger(arena, dept):
    out = dept.world.register(T, "ada", now=DAY, op_id="reg-1")
    assert out["ok"], out
    bonus = balance(arena, T, "ada")
    assert bonus > 0  # welcome bonus landed in canonical wallet
    again = dept.world.register(T, "ada", now=DAY, op_id="reg-2")
    assert again["ok"]
    assert balance(arena, T, "ada") == bonus  # exactly once ever
    assert dept.binding.balance(T, "ada") == bonus


def test_bound_quest_and_career_credits_hit_canonical_wallet(
        arena, dept):
    # career welcome bonus through the bound CareerBook
    out = dept.careers.register(T, "ada", now=DAY, op_id="cr-1")
    assert out["ok"], out
    assert balance(arena, T, "ada") == out["welcome_bonus"]
    replay = dept.careers.register(T, "ada", now=DAY,
                                   op_id="cr-1")
    assert replay.get("duplicate")
    assert balance(arena, T, "ada") == out["welcome_bonus"]
    # quest step reward through the bound QuestBook
    dept.quests.start_starter(T, "ada", now=DAY, op_id="q-1")
    dept.quests.record_event(T, "ada", "registered", now=DAY,
                             op_id="q-2")
    claim = dept.quests.claim_step(T, "ada",
                                   step_id="register",
                                   now=DAY, op_id="q-3")
    assert claim["ok"], claim
    paid = balance(arena, T, "ada")
    assert paid > out["welcome_bonus"]
    # structural exactly-once: a new op cannot re-claim the step
    again = dept.quests.claim_step(T, "ada",
                                   step_id="register",
                                   now=DAY, op_id="q-4")
    assert not again["ok"] or again.get("duplicate")
    assert balance(arena, T, "ada") == paid


# ── tick integration: boss/clash/jail/bunker/departure/season ────

def seed_world(arena, dept):
    """One of everything the tick must advance, all expiring
    before DAY+40d."""
    fund(arena, T, "ada", 5000, "fund-ada")
    fund(arena, T, "bola", 5000, "fund-bola")
    arena.start_season(T, "boss", "group_admin", "Season 3",
                       now=DAY, op_id="season-1")
    arena.checkin(T, "ada", now=DAY, op_id="ci-1")
    # boss + ring (expire 12h/24h)
    boss = dept.combat.spawn_boss(T, "ada", 1, now=DAY,
                                  op_id="boss-1")
    assert boss["ok"], boss
    ring = dept.combat.spawn_ring(T, "ada", 1, now=DAY,
                                  op_id="ring-1")
    assert ring["ok"], ring
    # jail: 60-minute sentence
    sentence = dept.justice.sentence(
        T, "boss", "group_admin", "bola", 60, now=DAY,
        op_id="sentence-1")
    assert sentence["ok"], sentence
    # bunker: enter + confirm airlock (shelter 24h)
    entered = dept.vaults.enter_bunker(
        T, "ada", "member", now=DAY, op_id="bunker-1")
    assert entered["ok"], entered
    confirmed = dept.vaults.confirm_airlock(
        T, "ada", "member", now=DAY + 121, op_id="bunker-2")
    assert confirmed["ok"], confirmed
    # departure: registered + departed in the arena careers slice
    cfg = resolve_config(None)

    def fn(state, _cfg, moment, _op):
        slice_ = career_slice(state, T)
        reg = register_member(slice_, T, "chidi", cfg=cfg,
                              now=moment, op_id="dep-reg",
                              credit=dept.binding.credit_earn)
        assert reg["ok"], reg
        dep = depart_member(slice_, T, "chidi", cfg=cfg,
                            now=moment, op_id="dep-1")
        assert dep["ok"], dep
        return {"ok": True}
    arena._run(T, "seed-departure", DAY, fn)
    # world registration (season reset target)
    world_reg = dept.world.register(T, "ada", now=DAY,
                                    op_id="world-reg-1")
    assert world_reg["ok"], world_reg


def test_tick_advances_every_department_exactly_once(
        arena, dept):
    seed_world(arena, dept)
    ada_before = balance(arena, T, "ada")
    later = DAY + 40 * 86400  # past boss/ring/jail/shelter/
    # departure grace (30d) and season length (30d)
    out = arena.tick(T, now=later, op_id="tick-40d")
    assert out["ok"], out["hook_errors"]
    kinds = [e["kind"] for e in out["events"]]
    for expected in ("boss_escaped", "ring_gone",
                     "sentence_served", "shelter_expired",
                     "departure_purged", "season_closed",
                     "world_season_reset"):
        assert expected in kinds, (expected, kinds)
    notify_kinds = [n["kind"] for n in out["notify"]]
    assert "arena_released" in notify_kinds
    assert "arena_season_reset" in notify_kinds
    # season reward paid once into the canonical wallet
    ada_after = balance(arena, T, "ada")
    assert ada_after > ada_before
    # duplicate firing at a later clock: nothing advances,
    # mints or notifies twice
    dup = arena.tick(T, now=later + 3600, op_id="tick-40d")
    assert dup["duplicate_tick"] is True
    assert dup["events"] == [] and dup["notify"] == []
    assert balance(arena, T, "ada") == ada_after
    # a genuinely new tick does not re-fire settled transitions
    nxt = arena.tick(T, now=later + 7200, op_id="tick-next")
    kinds2 = [e["kind"] for e in nxt["events"]]
    for settled in ("boss_escaped", "sentence_served",
                    "departure_purged", "season_closed"):
        assert settled not in kinds2, (settled, kinds2)
    assert balance(arena, T, "ada") == ada_after


def test_tick_slot_duplicate_and_batch_notify_once(arena, dept):
    seed_world(arena, dept)
    slot = tick_slot(DAY + 40 * 86400)
    batch = run_tick_batch(arena, [T], now=DAY + 40 * 86400)
    assert batch["ok"] and batch["notify"]
    assert batch["results"][T]["duplicate_tick"] is False
    # backstop firing, same slot, later clock: suppressed whole
    again = run_tick_batch(arena, [T], now=DAY + 40 * 86400 + 120)
    assert again["results"][T]["duplicate_tick"] is True
    assert again["notify"] == []
    assert slot == batch["slot"]


def test_tick_skips_unused_departments_without_minting_state(
        arena, dept, tmp_path):
    arena.checkin(T, "ada", now=DAY, op_id="ci-1")
    out = arena.tick(T, now=DAY, op_id="tick-1")
    assert out["ok"] and not out["hook_errors"]
    assert out["hooks"]["justice"]["skipped"] == "no_state"
    assert out["hooks"]["vaults"]["skipped"] == "no_state"
    stem = tmp_path / "arena" / safe_group_stem(T)
    assert not (stem / "justice.json").exists()
    assert not (stem / "vaults.json").exists()
    assert not (stem / "world.json").exists()


def test_hook_failure_isolated_and_named(arena, dept, tmp_path):
    seed_world(arena, dept)
    # corrupt justice state: its hook fails, the world still ticks
    stem = tmp_path / "arena" / safe_group_stem(T)
    (stem / "justice.json").write_text("{not json",
                                       encoding="utf-8")
    out = arena.tick(T, now=DAY + 40 * 86400, op_id="tick-bad")
    assert out["ok"] is False
    assert "justice" in out["hook_errors"]
    kinds = [e["kind"] for e in out["events"]]
    assert "boss_escaped" in kinds
    assert "season_closed" in kinds
    assert "sentence_served" not in kinds


def test_tick_tenant_isolation(arena, dept):
    seed_world(arena, dept)
    arena.checkin(T2, "ada", now=DAY, op_id="ci-t2")
    out = arena.tick(T2, now=DAY + 40 * 86400, op_id="tick-t2")
    kinds = [e["kind"] for e in out["events"]]
    assert "sentence_served" not in kinds
    assert "boss_escaped" not in kinds
    # T's sentence is still active until T itself ticks
    status = dept.justice.jail_status(T, "bola",
                                      now=DAY + 40 * 86400)
    # the transition (and its notify) belongs to T's tick alone:
    # until T ticks, the sentence record is still active
    assert status["status"] == "active"
    ledger = dept.justice.ledger(T, "boss", "group_admin",
                                 now=DAY + 40 * 86400)
    assert ledger["ledger"][0]["status"] == "active"


def test_pressure_spawn_once_per_day_no_fake_member(arena, dept):
    arena.checkin(T, "ada", now=DAY, op_id="ci-1")
    spawned = []
    for day in range(30):
        out = dept.combat.advance(
            T, now=DAY + day * 86400, op_id=f"pressure-{day}",
            spawn_pressure=True)
        spawned += [e for e in out["events"]
                    if e.startswith("boss_spawned")]
        # second advance same day, new op: no respawn stack
        again = dept.combat.advance(
            T, now=DAY + day * 86400 + 3600,
            op_id=f"pressure-{day}-b", spawn_pressure=True)
        fresh = [e for e in again["events"]
                 if e.startswith("boss_spawned")]
        # a same-day second advance may only spawn if the first
        # that day did not (boss was active then, expired since);
        # it can never stack a second active boss
        state = arena._load(T)
        active = [b for b in
                  state["combat"]["bosses"].values()
                  if b["status"] == "active"]
        assert len(active) <= 1
        spawned += fresh
    assert spawned, "35%/day over 30 days must surface a boss"
    # system spawn created no fake member record
    state = arena._load(T)
    assert "system" not in state["members"]
    boss = next(iter(state["combat"]["bosses"].values()))
    assert boss["spawned_by"] in ("system", "ada")


def test_clash_personnel_pruned_by_tick(arena, dept):
    fund(arena, T, "ada", 5000, "fund-ada")
    hired = dept.combat.buy_contract(
        T, "ada", "bodyguard", 1, qty=1, days=1, now=DAY,
        op_id="hire-1")
    assert hired["ok"], hired
    out = arena.tick(T, now=DAY + 3 * 86400, op_id="tick-prune")
    kinds = [e["kind"] for e in out["events"]]
    assert "personnel_pruned" in kinds
