"""Wave 29 quests + careers: starter quest, quickstart,
promotion/CEO ladder + level-cap pass, paycheck roles/shifts/
daily limits, registration/region/welcome bonus, departure
archive/grace.  Fake ledger only; opaque ids, no real traffic.
"""
from __future__ import annotations

import json

import pytest

from nomorals.arena.careers import (
    CAREER_COMMAND_INTENTS,
    CAREER_LADDER,
    CareerBook,
    level_for_xp,
    resolve_career_policy,
    xp_for_level,
)
from nomorals.arena.config import JOB_LADDER, resolve_config
from nomorals.arena.menus import parse_reply
from nomorals.arena.quests import (
    QUEST_COMMAND_INTENTS,
    QuestBook,
    generate_daily_quest,
    generate_starter_quest,
    quest_menu,
    resolve_quest_policy,
)

DAY = 1767225600.0 + 12 * 3600  # 2026-01-01 12:00 UTC (day window)
T = "test:room-alpha"
T2 = "test:room-beta"
M = "member-ada"
M2 = "member-bola"


class FakeLedger:
    """Group-economy-shaped credit: dedupes by op_id."""

    def __init__(self, refuse=False):
        self.entries = []
        self.seen = set()
        self.refuse = refuse

    def __call__(self, tenant, member, amount, reason, ref, now,
                 op_id):
        if self.refuse:
            return False
        if op_id in self.seen:
            return True
        self.seen.add(op_id)
        self.entries.append({"tenant": tenant, "member": member,
                             "amount": amount, "reason": reason,
                             "ref": ref, "op_id": op_id})
        return True

    def total(self, member=None, tenant=None):
        return sum(e["amount"] for e in self.entries
                   if (member is None or e["member"] == member)
                   and (tenant is None or e["tenant"] == tenant))


def cfg(**over):
    base = resolve_config({"regions": ["North", "South", "East"]})
    base.update(over)
    return base


# ── starter quest generation ────────────────────────────────────

def test_starter_is_five_steps_deterministic_variant():
    a = generate_starter_quest(T, M, cfg(), region="North", now=DAY)
    b = generate_starter_quest(T, M, cfg(), region="North", now=DAY)
    assert a == b
    assert [s["id"] for s in a["steps"]] == [
        "register", "checkin", "work", "deposit", "explore"]
    assert a["steps"][0]["title"]  # region-flavoured
    assert "North" in a["title"] or any(
        "North" in s["title"] for s in a["steps"])
    assert all(s["reward"] >= 5 for s in a["steps"])
    assert a["bonus"] > 0 and a["guide"]


def test_generated_variants_differ_across_members_and_tenants():
    variants = {
        json.dumps(generate_starter_quest(t, m, cfg(), now=DAY),
                   sort_keys=True)
        for t in (T, T2)
        for m in (M, M2, "member-cid", "member-dee")}
    assert len(variants) > 4  # genuinely generated, not one preset
    epoch1 = generate_starter_quest(T, M, cfg(), epoch=1, now=DAY)
    epoch0 = generate_starter_quest(T, M, cfg(), epoch=0, now=DAY)
    assert epoch1["seed"] != epoch0["seed"]


def test_daily_quest_generated_per_tenant_local_day():
    book = QuestBook()
    r1 = book.start_daily(T, M, cfg=cfg(), now=DAY, op_id="d1")
    r2 = book.start_daily(T, M, cfg=cfg(), now=DAY + 3600,
                          op_id="d2")
    assert r1["ok"] and r2["already"]
    assert r1["quest"]["id"] == r2["quest"]["id"] == \
        "daily:2026-01-01"
    assert len(r1["quest"]["steps"]) == 3
    nxt = book.start_daily(T, M, cfg=cfg(), now=DAY + 86400,
                           op_id="d3")
    assert nxt["quest"]["id"] == "daily:2026-01-02"
    assert generate_daily_quest(T, M, "2026-01-01", cfg()) == \
        generate_daily_quest(T, M, "2026-01-01", cfg())


# ── quest progress / claims exactly-once ────────────────────────

def _complete_starter(book, tenant=T, member=M, now=DAY):
    book.start_starter(tenant, member, cfg=cfg(), region="North",
                       now=now, op_id="qs-start")
    for i, (event, amount) in enumerate([
            ("registered", 1), ("checkin", 1), ("work_shift", 1),
            ("deposit", 500), ("club", 1)]):
        book.record_event(tenant, member, event, amount=amount,
                          cfg=cfg(), now=now + i, op_id=f"ev-{i}")


def test_starter_flow_claims_and_bonus_exactly_once():
    ledger = FakeLedger()
    book = QuestBook(credit=ledger)
    _complete_starter(book)
    status = book.status(T, M)["starter"]
    assert status["steps_done"] == 5
    assert len(status["claimable"]) == 5
    claim = book.claim_step(T, M, now=DAY + 10, op_id="claim-1")
    assert claim["ok"] and len(claim["paid"]) == 5
    assert claim["bonus_paid"] > 0
    assert claim["quest"]["status"] == "completed"
    assert ledger.total(M, T) == claim["total"]
    # replay same op: receipt, no new money
    replay = book.claim_step(T, M, now=DAY + 11, op_id="claim-1")
    assert replay["duplicate"] and ledger.total(M, T) == \
        claim["total"]
    # fresh op: structurally nothing left to claim
    again = book.claim_step(T, M, now=DAY + 12, op_id="claim-2")
    assert not again["ok"] and again["reason"] == \
        "nothing_to_claim"
    assert ledger.total(M, T) == claim["total"]


def test_out_of_order_progress_banks_and_aliases_count():
    book = QuestBook()
    book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="s")
    r = book.record_event(T, M, "work", cfg=cfg(), now=DAY,
                          op_id="e1")  # alias of work_shift
    assert r["completed"] == [{"quest": "starter", "step": "work",
                               "reward": r["completed"][0]
                               ["reward"]}]
    r = book.record_event(T, M, "markets", cfg=cfg(), now=DAY,
                          op_id="e2")  # explore alias
    assert any(c["step"] == "explore" for c in r["completed"])
    quest = book.status(T, M)["starter"]
    assert quest["current_step"] == "register"  # order preserved
    assert quest["steps_done"] == 2


def test_deposit_step_needs_target_amount():
    book = QuestBook()
    start = book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="s")
    target = next(s["target"] for s in start["quest"]["steps"]
                  if s["id"] == "deposit")
    book.record_event(T, M, "deposit", amount=target - 1,
                      cfg=cfg(), now=DAY, op_id="e1")
    early = book.claim_step(T, M, step_id="deposit", now=DAY,
                            op_id="c1")
    assert not early["ok"] and early["reason"] == "step_incomplete"
    book.record_event(T, M, "deposit", amount=1, cfg=cfg(),
                      now=DAY, op_id="e2")
    claim = book.claim_step(T, M, step_id="deposit", now=DAY,
                            op_id="c2")
    assert claim["ok"] and claim["paid"][0]["step"] == "deposit"


def test_reset_cannot_refarm_claimed_rewards():
    ledger = FakeLedger()
    book = QuestBook(credit=ledger)
    _complete_starter(book)
    first = book.claim_step(T, M, now=DAY, op_id="claim-1")
    book.reset_starter(T, M, cfg=cfg(), now=DAY, op_id="reset-1")
    quest = book.status(T, M)["starter"]
    assert quest["status"] == "completed"  # bonus already settled
    assert all(s["claimed"] for s in quest["steps"])
    again = book.claim_step(T, M, now=DAY, op_id="claim-2")
    assert not again["ok"]
    assert ledger.total(M, T) == first["total"]


def test_reroll_bounded_and_locked_after_claim():
    book = QuestBook()
    book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="s")
    r = book.reroll_starter(T, M, cfg=cfg(), now=DAY, op_id="r1")
    assert r["ok"] and r["quest"]["epoch"] == 1
    assert r["rerolls_left"] == 2
    book.record_event(T, M, "checkin", cfg=cfg(), now=DAY,
                      op_id="e1")
    book.claim_step(T, M, step_id="checkin", now=DAY, op_id="c1")
    locked = book.reroll_starter(T, M, cfg=cfg(), now=DAY,
                                 op_id="r2")
    assert not locked["ok"] and locked["reason"] == \
        "variant_locked"


def test_auto_claim_policy_pays_on_completion():
    ledger = FakeLedger()
    book = QuestBook(credit=ledger)
    pol = {"auto_claim": True}
    book.start_starter(T, M, cfg=cfg(), policy=pol, now=DAY,
                       op_id="s")
    r = book.record_event(T, M, "checkin", cfg=cfg(), policy=pol,
                          now=DAY, op_id="e1")
    assert r["settlements"][0]["total"] > 0
    assert ledger.total(M, T) == r["settlements"][0]["total"]


def test_ledger_refusal_rolls_back_whole_op():
    book = QuestBook(credit=FakeLedger(refuse=True))
    book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="s")
    book.record_event(T, M, "checkin", cfg=cfg(), now=DAY,
                      op_id="e1")
    claim = book.claim_step(T, M, step_id="checkin", now=DAY,
                            op_id="c1")
    assert not claim["ok"] and claim["reason"] == "ledger_refused"
    step = next(s for s in book.status(T, M)["starter"]["steps"]
                if s["id"] == "checkin")
    assert step["claimed"] is False  # no half-applied claim


def test_op_id_conflict_never_replays_wrong_receipt():
    book = QuestBook()
    book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="same")
    conflict = book.start_starter(T, M2, cfg=cfg(), now=DAY,
                                  op_id="same")
    assert not conflict["ok"] and conflict["reason"] == \
        "op_id_conflict"


def test_quest_tenant_isolation_and_snapshot():
    book = QuestBook()
    _complete_starter(book, tenant=T)
    book.start_starter(T2, M, cfg=cfg(), now=DAY, op_id="s2")
    assert book.status(T, M)["starter"]["steps_done"] == 5
    assert book.status(T2, M)["starter"]["steps_done"] == 0
    snap = json.loads(json.dumps(book.snapshot()))
    restored = QuestBook()
    restored.restore(snap)
    assert restored.status(T, M)["starter"]["steps_done"] == 5


def test_quest_menu_payloads_all_surfaces():
    book = QuestBook()
    start = book.start_starter(T, M, cfg=cfg(), now=DAY, op_id="s")
    menu = start["menu"]
    assert menu["numbered"].startswith("🎯 Quests")
    assert menu["whatsapp"]["kind"] in ("buttons", "list")
    assert menu["telegram"]["kind"] == "inline_keyboard"
    assert "quest_claim" not in menu["actions"]  # nothing yet
    assert "quickstart" in menu["actions"]  # register is next
    book.record_event(T, M, "registered", cfg=cfg(), now=DAY,
                      op_id="e1")
    menu2 = book.status(T, M)["menu"]
    assert "quest_claim" in menu2["actions"]
    # numbered/button replies resolve through the existing parser
    quest = book.state(T)["members"][M]["quests"]["starter"]
    live = quest_menu(quest)
    assert parse_reply("arena:quest_claim", live) == "quest_claim"
    assert parse_reply("1", live) == live.actions[0].id


# ── registration / region / welcome bonus ───────────────────────

def test_register_chosen_region_welcome_bonus_once():
    ledger = FakeLedger()
    book = CareerBook(credit=ledger)
    r = book.register(T, M, "south", cfg=cfg(), now=DAY,
                      op_id="reg-1")
    assert r["ok"] and r["registration"]["region"] == "South"
    assert r["citizen"] == {"region": "South", "since": DAY}
    assert r["welcome_bonus"] == 250
    assert ledger.total(M, T) == 250
    again = book.register(T, M, "North", cfg=cfg(), now=DAY,
                          op_id="reg-2")
    assert again["already"] and again["welcome_bonus"] == 0
    assert again["registration"]["region"] == "South"
    assert ledger.total(M, T) == 250
    replay = book.register(T, M, "south", cfg=cfg(), now=DAY,
                           op_id="reg-1")
    assert replay["duplicate"] and ledger.total(M, T) == 250


def test_register_unknown_region_refused_with_options():
    book = CareerBook()
    r = book.register(T, M, "Atlantis", cfg=cfg(), now=DAY,
                      op_id="reg-1")
    assert not r["ok"] and r["reason"] == "unknown_region"
    assert r["regions"] == ["North", "South", "East"]


def test_balanced_region_assignment_spreads_and_is_deterministic():
    def fill():
        book = CareerBook()
        return [book.register(T, f"member-{i}", cfg=cfg(), now=DAY,
                              op_id=f"reg-{i}")
                ["registration"]["region"] for i in range(9)]
    first, second = fill(), fill()
    assert first == second  # deterministic
    for region in ("North", "South", "East"):
        assert first.count(region) == 3  # balanced, no pile-up


def test_change_region_cooldown_and_citizen_since_kept():
    book = CareerBook()
    book.register(T, M, "North", cfg=cfg(), now=DAY, op_id="r1")
    early = book.change_region(T, M, "South", cfg=cfg(),
                               now=DAY + 3600, op_id="mv-1")
    assert not early["ok"] and early["reason"] == "cooldown"
    moved = book.change_region(T, M, "South", cfg=cfg(),
                               now=DAY + 8 * 86400, op_id="mv-2")
    assert moved["ok"] and moved["from"] == "North"
    assert moved["citizen"] == {"region": "South", "since": DAY}


def test_registration_tenant_isolation():
    ledger = FakeLedger()
    book = CareerBook(credit=ledger)
    book.register(T, M, "North", cfg=cfg(), now=DAY, op_id="r1")
    other = book.register(T2, M, "East", cfg=cfg(), now=DAY,
                          op_id="r2")
    assert other["ok"] and other["welcome_bonus"] == 250
    assert ledger.total(M, T) == 250
    assert ledger.total(M, T2) == 250  # per-tenant, both legit


# ── shifts / paycheck / daily limits ────────────────────────────

def _registered_book(ledger=None, **policy):
    book = CareerBook(credit=ledger)
    book.register(T, M, "North", cfg=cfg(), policy=policy or None,
                  now=DAY, op_id="reg")
    return book


def test_shift_accrues_paycheck_claim_pays_net_once():
    ledger = FakeLedger()
    book = _registered_book(ledger)
    shift = book.work_shift(T, M, cfg=cfg(), now=DAY, op_id="w1")
    assert shift["ok"] and shift["job"]["id"] == "errand_runner"
    assert shift["gross"] == 30 and shift["tax"] == 1  # 5% of 30
    assert shift["net"] == 29
    assert shift["pending_paycheck"]["net"] == 29
    assert ledger.total(M, T) == 250  # wages not yet paid out
    claim = book.claim_paycheck(T, M, cfg=cfg(), now=DAY,
                                op_id="pay-1")
    assert claim["ok"] and claim["payslip"]["net"] == 29
    assert ledger.total(M, T) == 279
    replay = book.claim_paycheck(T, M, cfg=cfg(), now=DAY,
                                 op_id="pay-1")
    assert replay["duplicate"] and ledger.total(M, T) == 279
    empty = book.claim_paycheck(T, M, cfg=cfg(), now=DAY,
                                op_id="pay-2")
    assert not empty["ok"] and empty["reason"] == "no_paycheck"
    assert len(book.status(T, M, cfg=cfg())["payslips"]) == 1


def test_shift_gates_registration_window_cooldown_role():
    book = CareerBook()
    unreg = book.work_shift(T, M, cfg=cfg(), now=DAY, op_id="w0")
    assert unreg["reason"] == "not_registered"
    book = _registered_book()
    night = book.work_shift(T, M, cfg=cfg(), now=DAY + 12 * 3600,
                            op_id="w-night")
    assert night["reason"] == "closed" and night["phase"] == "day"
    locked = book.work_shift(T, M, "lead", cfg=cfg(), now=DAY,
                             op_id="w-lead")
    assert locked["reason"] == "role_locked"
    bad = book.work_shift(T, M, "boss", cfg=cfg(), now=DAY,
                          op_id="w-bad")
    assert bad["reason"] == "unknown_role"
    assert book.work_shift(T, M, cfg=cfg(), now=DAY,
                           op_id="w1")["ok"]
    cool = book.work_shift(T, M, cfg=cfg(), now=DAY + 60,
                           op_id="w2")
    assert cool["reason"] == "cooldown" and cool["wait_s"] > 0


def test_daily_shift_limit_and_next_day_reset():
    book = _registered_book()
    pol = {"max_shifts_per_day": 2}
    open_cfg = cfg(enforce_windows=False)
    assert book.work_shift(T, M, cfg=open_cfg, policy=pol,
                           now=DAY, op_id="w1")["ok"]
    assert book.work_shift(T, M, cfg=open_cfg, policy=pol,
                           now=DAY + 2 * 3600, op_id="w2")["ok"]
    third = book.work_shift(T, M, cfg=open_cfg, policy=pol,
                            now=DAY + 4 * 3600, op_id="w3")
    assert third["reason"] == "daily_shift_limit"
    assert third["limit"] == 2
    tomorrow = book.work_shift(T, M, cfg=open_cfg, policy=pol,
                               now=DAY + 86400, op_id="w4")
    assert tomorrow["ok"] and tomorrow["shifts_today"] == 1


def test_daily_gross_cap_from_tenant_config():
    book = _registered_book()
    capped_cfg = cfg(enforce_windows=False,
                     daily_caps={"work": 40})
    first = book.work_shift(T, M, cfg=capped_cfg, now=DAY,
                            op_id="w1")
    assert first["gross"] == 30 and not first["capped"]
    second = book.work_shift(T, M, cfg=capped_cfg,
                             now=DAY + 2 * 3600, op_id="w2")
    assert second["gross"] == 10 and second["capped"]
    third = book.work_shift(T, M, cfg=capped_cfg,
                            now=DAY + 4 * 3600, op_id="w3")
    assert third["reason"] == "daily_cap"


def test_shift_roles_pay_and_xp_multipliers():
    book = _registered_book()
    # seed rank 1 directly in the integrator-owned state slice
    record = book.state(T)["members"][M]
    record["career"]["job_id"] = "shop_assistant"
    record["career"]["shifts"] = 5
    open_cfg = cfg(enforce_windows=False)
    front = book.work_shift(T, M, "frontline", cfg=open_cfg,
                            now=DAY, op_id="w1")
    assert front["gross"] == round(45 * 1.15)
    assert front["xp_gain"] == 10
    support = book.work_shift(T, M, "support", cfg=open_cfg,
                              now=DAY + 3 * 3600, op_id="w2")
    assert support["gross"] == round(45 * 0.95)
    assert support["xp_gain"] == 15


# ── promotion / CEO ladder / level-cap pass ─────────────────────

def test_ladder_extends_engine_jobs_past_ceo():
    assert [j["id"] for j in CAREER_LADDER[:7]] == \
        [j["id"] for j in JOB_LADDER]
    assert [j["pay"] for j in CAREER_LADDER[:7]] == \
        [j["pay"] for j in JOB_LADDER]
    assert [j["id"] for j in CAREER_LADDER[7:]] == \
        ["chair", "founder", "tycoon"]
    ceo = next(j for j in CAREER_LADDER if j["id"] == "ceo")
    assert ceo["req_level"] > 15  # above default starting cap
    assert xp_for_level(1) == 0
    assert level_for_xp(xp_for_level(19)) == 19


def _seed_career(book, *, shifts, xp, job_id, level_cap=15):
    career = book.state(T)["members"][M]["career"]
    career.update({"shifts": shifts, "xp": xp, "job_id": job_id,
                   "level_cap": level_cap})
    return career


def test_promotion_blocked_by_level_cap_then_pass_unblocks_ceo():
    book = _registered_book()
    # Director with CEO shift gate met and XP for level 19,
    # but capped at 15: promotion must wait for a cap pass.
    _seed_career(book, shifts=250, xp=xp_for_level(19),
                 job_id="director")
    facts = book.promotion_status(T, M, cfg=cfg())
    assert facts["next"]["id"] == "ceo"
    assert facts["blocked_by"] == "level_cap"
    assert facts["level"] == 15 and facts["raw_level"] == 19
    assert facts["banked_xp"] > 0  # XP banked, never lost
    no_pass = book.use_cap_pass(T, M, cfg=cfg(), now=DAY,
                                op_id="pass-0")
    assert no_pass["reason"] == "no_cap_pass"
    book.grant_cap_pass(T, M, cfg=cfg(), now=DAY, op_id="grant-1",
                        source="event")
    used = book.use_cap_pass(T, M, cfg=cfg(), now=DAY,
                             op_id="pass-1")
    assert used["ok"] and used["level_cap"] == 25
    assert used["level"] == 19
    assert [p["id"] for p in used["promoted"]] == ["ceo"]
    assert book.status(T, M, cfg=cfg())["job"]["id"] == "ceo"
    replay = book.use_cap_pass(T, M, cfg=cfg(), now=DAY,
                               op_id="pass-1")
    assert replay["duplicate"]  # pass spent exactly once


def test_promotion_by_shifts_and_level_through_work():
    book = _registered_book()
    _seed_career(book, shifts=4, xp=xp_for_level(4),
                 job_id="errand_runner")
    shift = book.work_shift(T, M, cfg=cfg(enforce_windows=False),
                            now=DAY, op_id="w1")
    assert [p["id"] for p in shift["promoted"]] == \
        ["shop_assistant"]


def test_promotion_exam_deterministic_pass_and_fail_cooldown():
    def fresh():
        book = _registered_book()
        _seed_career(book, shifts=250, xp=xp_for_level(19),
                     job_id="director")
        return book
    book_a, book_b = fresh(), fresh()
    exam_a = book_a.start_exam(T, M, cfg=cfg(), now=DAY, op_id="x1")
    exam_b = book_b.start_exam(T, M, cfg=cfg(), now=DAY, op_id="x1")
    assert exam_a["questions"] == exam_b["questions"]
    assert len(exam_a["questions"]) == 3
    assert "answers" not in exam_a  # server-side only
    answers = book_a.state(T)["members"][M]["career"]["exam"][
        "answers"]
    passed = book_a.submit_exam(T, M, answers, cfg=cfg(), now=DAY,
                                op_id="x2")
    assert passed["passed"] and passed["correct"] == 3
    assert passed["level_cap"] == 25
    assert [p["id"] for p in passed["promoted"]] == ["ceo"]
    # failing path: cooldown, no cap raise, one submission only
    failed = book_b.submit_exam(T, M, [0, 0, 0], cfg=cfg(),
                                now=DAY, op_id="x2")
    assert not failed["passed"] and failed["retry_at"] > DAY
    assert book_b.promotion_status(T, M, cfg=cfg())[
        "level_cap"] == 15
    again = book_b.submit_exam(T, M, answers, cfg=cfg(), now=DAY,
                               op_id="x3")
    assert again["reason"] == "no_exam"
    cooled = book_b.start_exam(T, M, cfg=cfg(), now=DAY + 60,
                               op_id="x4")
    assert cooled["reason"] == "cooldown"


# ── departure: archive / grace / purge / wipe policy ────────────

def test_departure_archive_grace_return_restores_everything():
    ledger = FakeLedger()
    book = _registered_book(ledger)
    book.work_shift(T, M, cfg=cfg(), now=DAY, op_id="w1")
    left = book.depart(T, M, cfg=cfg(), now=DAY + 3600,
                       op_id="leave-1", reason="taking a break")
    assert left["ok"] and left["mode"] == "archive_grace"
    assert left["wiped"] is False and left["data_retained"]
    assert left["grace_until"] == DAY + 3600 + 30 * 86400
    # perks frozen, data intact
    frozen = book.work_shift(T, M, cfg=cfg(), now=DAY + 7200,
                             op_id="w2")
    assert frozen["reason"] == "departed"
    status = book.status(T, M, cfg=cfg())
    assert status["shifts"] == 1
    assert status["pending_paycheck"]["net"] == 29
    # wages still claimable in grace
    claim = book.claim_paycheck(T, M, cfg=cfg(), now=DAY + 7200,
                                op_id="pay-1")
    assert claim["ok"] and claim["payslip"]["net"] == 29
    # re-register is refused in favour of return; return restores
    rereg = book.register(T, M, "South", cfg=cfg(), now=DAY + 7200,
                          op_id="reg-2")
    assert rereg["reason"] == "departed_in_grace"
    back = book.return_member(T, M, cfg=cfg(), now=DAY + 10800,
                              op_id="back-1")
    assert back["ok"] and back["restored"]
    assert back["welcome_bonus"] == 0
    assert back["registration"]["region"] == "North"
    assert back["registration"]["return_count"] == 1
    assert ledger.total(M, T) == 250 + 29  # no second bonus


def test_departure_sweep_purges_after_grace_tombstone_guards():
    ledger = FakeLedger()
    book = _registered_book(ledger)
    book.depart(T, M, cfg=cfg(), now=DAY, op_id="leave-1")
    early = book.sweep(T, cfg=cfg(), now=DAY + 29 * 86400)
    assert early["purged"] == []
    swept = book.sweep(T, cfg=cfg(), now=DAY + 31 * 86400)
    assert swept["purged"] == [M]
    assert book.sweep(T, cfg=cfg(), now=DAY + 32 * 86400)[
        "purged"] == []  # idempotent
    late_return = book.return_member(T, M, cfg=cfg(),
                                     now=DAY + 32 * 86400,
                                     op_id="back-1")
    assert late_return["reason"] == "not_registered"
    # fresh registration works, but tombstone blocks bonus farming
    fresh = book.register(T, M, "East", cfg=cfg(),
                          now=DAY + 32 * 86400, op_id="reg-2")
    assert fresh["ok"] and fresh["welcome_bonus"] == 0
    assert ledger.total(M, T) == 250


def test_instant_wipe_only_under_explicit_tenant_policy():
    book = _registered_book()
    pol = {"departure_mode": "instant_wipe"}
    unconfirmed = book.depart(T, M, cfg=cfg(), policy=pol, now=DAY,
                              op_id="leave-1")
    assert unconfirmed["reason"] == "confirm_required"
    assert book.status(T, M, cfg=cfg())["registration"][
        "status"] == "active"  # nothing wiped
    wiped = book.depart(T, M, cfg=cfg(), policy=pol, now=DAY,
                        op_id="leave-2", confirm_wipe=True)
    assert wiped["ok"] and wiped["wiped"] is True
    assert wiped["tombstone_kept"] is True
    assert M not in book.state(T)["members"]


def test_archive_forever_never_purges():
    book = _registered_book()
    pol = {"departure_mode": "archive_forever"}
    left = book.depart(T, M, cfg=cfg(), policy=pol, now=DAY,
                       op_id="leave-1")
    assert left["grace_until"] is None
    swept = book.sweep(T, cfg=cfg(), policy=pol,
                       now=DAY + 3650 * 86400)
    assert swept["purged"] == []
    back = book.return_member(T, M, cfg=cfg(), policy=pol,
                              now=DAY + 3650 * 86400, op_id="back-1")
    assert back["ok"] and back["restored"]


def test_departure_authority_tenant_sovereignty():
    book = _registered_book()
    stranger = book.depart(T, M, actor=M2, role="member",
                           cfg=cfg(), now=DAY, op_id="leave-x")
    assert stranger["reason"] == "not_admin"
    system = book.depart(T, M, actor="system", role="system_owner",
                         cfg=cfg(), now=DAY, op_id="leave-y")
    assert system["reason"] == "not_admin"
    admin = book.depart(T, M, actor=M2, role="group_admin",
                        cfg=cfg(), now=DAY, op_id="leave-1")
    assert admin["ok"]


# ── quickstart composition ──────────────────────────────────────

def test_quickstart_one_tap_register_quest_menu_idempotent():
    ledger = FakeLedger()
    careers = CareerBook(credit=ledger)
    quests = QuestBook(credit=ledger)
    r = careers.quickstart(T, M, quest_book=quests, cfg=cfg(),
                           now=DAY, op_id="qs-1")
    assert r["ok"] and r["welcome_bonus"] == 250
    assert r["registration"]["region"] in ("North", "South",
                                           "East")
    assert r["quest_persisted"] is True
    starter = r["quest"]
    assert starter["steps_done"] == 1  # register step banked
    assert r["next_step"] == "checkin"
    assert r["menu"]["whatsapp"]["kind"] in ("buttons", "list")
    assert r["menu"]["telegram"]["kind"] == "inline_keyboard"
    assert "1. " in r["menu"]["numbered"]
    # second tap, new op: same member/quest, nothing re-paid
    again = careers.quickstart(T, M, quest_book=quests, cfg=cfg(),
                               now=DAY + 60, op_id="qs-2")
    assert again["already"] and again["welcome_bonus"] == 0
    assert again["quest"]["seed"] == starter["seed"]
    assert ledger.total(M, T) == 250
    # replayed op_id: receipts all the way down
    replay = careers.quickstart(T, M, quest_book=quests, cfg=cfg(),
                                now=DAY + 120, op_id="qs-1")
    assert replay["welcome_bonus"] == 250  # original receipt value
    assert ledger.total(M, T) == 250  # but no new money


def test_quickstart_after_departure_returns_member():
    careers = CareerBook()
    quests = QuestBook()
    careers.quickstart(T, M, quest_book=quests, cfg=cfg(), now=DAY,
                       op_id="qs-1")
    careers.depart(T, M, cfg=cfg(), now=DAY + 3600, op_id="leave")
    back = careers.quickstart(T, M, quest_book=quests, cfg=cfg(),
                              now=DAY + 7200, op_id="qs-2")
    assert back["ok"] and back["returned"] is True
    assert back["welcome_bonus"] == 0
    assert back["quest"]["steps_done"] == 1  # quest survived


def test_quickstart_without_quest_book_labels_preview():
    careers = CareerBook()
    r = careers.quickstart(T, M, "East", cfg=cfg(), now=DAY,
                           op_id="qs-1")
    assert r["ok"] and r["quest_persisted"] is False
    assert r["registration"]["region"] == "East"
    assert len(r["quest"]["steps"]) == 5


def test_career_menu_states_and_payloads():
    book = CareerBook()
    menu = book.status(T, M, cfg=cfg())["menu"]
    assert menu["actions"] == ["quickstart", "register", "home"]
    book.register(T, M, "North", cfg=cfg(), now=DAY, op_id="r1")
    menu = book.status(T, M, cfg=cfg())["menu"]
    assert "work" in menu["actions"]
    assert "paycheck" in menu["actions"]
    assert menu["telegram"]["keyboard"]
    book.depart(T, M, cfg=cfg(), now=DAY, op_id="leave")
    menu = book.status(T, M, cfg=cfg())["menu"]
    assert menu["actions"][0] == "return"


def test_declared_intents_and_policy_validation():
    names = [c["name"] for c in
             QUEST_COMMAND_INTENTS + CAREER_COMMAND_INTENTS]
    assert "arena_quest" in names and "arena_quickstart" in names
    assert "arena_paycheck" in names and "arena_depart" in names
    with pytest.raises(ValueError):
        resolve_quest_policy(overrides={"bogus": 1})
    with pytest.raises(ValueError):
        resolve_career_policy(overrides={"departure_mode": "wipe"})
    with pytest.raises(ValueError):
        resolve_career_policy(overrides={"max_shifts_per_day": 0})
    # tenant policy via cfg section, the integrator's route
    pol = resolve_career_policy({"careers": {"welcome_bonus": 99}})
    assert pol["welcome_bonus"] == 99
