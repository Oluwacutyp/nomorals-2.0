"""Wave 29 builder D: justice (cyber jail/council/decree/bail/
pardon/ledger/sentence + support tickets) and vaults (bunker
airlock/shelter, safe/offshore wire fees).

Isolated tmp stores only; fake/no transport — notifications are
intents, buttons are renders, money is the real group-economy
ledger in a tmp dir.  No shared state, no network.
"""
from __future__ import annotations

import json

import pytest

from nomorals.arena.justice import (
    Justice, ai_triage, bind_buttons, normalize_role)
from nomorals.arena.vaults import Vaults, fee_for

NOW = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000000@g.us"
T2 = "telegram:-1002003004005"
ADMIN = "999"
MEMBERS = ("111", "112", "113", "222", "333", "444",
           "555", "999")


@pytest.fixture()
def justice(tmp_path):
    return Justice(data_dir=tmp_path / "arena",
                   economy_dir=tmp_path / "econ")


@pytest.fixture()
def vaults(justice, tmp_path):
    return Vaults(economy=justice.economy,
                  data_dir=tmp_path / "arena")


def fund(justice, tenant=T, amount=20000, members=MEMBERS):
    for member in members:
        justice.economy.wager_credit(
            tenant, member, amount, "seed", now=NOW,
            op_id=f"seed:{tenant}:{member}")


def seat_council(justice, tenant=T, members=("111", "112", "113")):
    for i, member in enumerate(members):
        result = justice.appoint_council(
            tenant, ADMIN, "group_admin", member, now=NOW,
            op_id=f"seat:{tenant}:{member}")
        assert result["ok"], result


# ── authority: multi-tenant, group admins + council ─────────────

def test_system_owner_and_bare_owner_have_no_standing(justice):
    fund(justice)
    assert normalize_role("owner") == ""
    for role in ("system_owner", "owner", "stranger", "member"):
        result = justice.sentence(T, "111", role, "222", 30,
                                  now=NOW, op_id=f"s:{role}")
        assert not result["ok"], role
        assert result["reason"] == "not_authorized"
    assert not justice.configure(
        T, "111", "system_owner", {"jail": {"bail_base": 1}},
        now=NOW, op_id="cfg:sys")["ok"]
    assert not justice.appoint_council(
        T, "111", "member", "222", now=NOW,
        op_id="seat:bad")["ok"]


def test_council_and_admin_dual_authority_moderator_charges(justice):
    fund(justice)
    seat_council(justice, members=("111",))
    # council seat (platform role merely "member") sentences
    result = justice.sentence(T, "111", "member", "222", 30,
                              now=NOW, op_id="s:council")
    assert result["ok"] and \
        result["sentence"]["authority"] == "council"
    # moderator may charge but not sentence
    charge = justice.file_charge(T, "333", "moderator", "444",
                                 "spam", now=NOW, op_id="c:mod")
    assert charge["ok"]
    assert not justice.sentence(
        T, "333", "moderator", "444", 30, now=NOW,
        op_id="s:mod")["ok"]
    # admin sentences on the charge; case closes as sentenced
    result = justice.sentence(
        T, ADMIN, "group_admin", "444", 30,
        case_id=charge["case"]["id"], now=NOW, op_id="s:admin")
    assert result["ok"]
    assert result["sentence"]["case_id"] == charge["case"]["id"]


def test_council_standing_does_not_cross_tenants(justice):
    fund(justice)
    fund(justice, tenant=T2)
    seat_council(justice, members=("111",))
    result = justice.sentence(T2, "111", "member", "222", 30,
                              now=NOW, op_id="s:cross")
    assert not result["ok"]
    assert result["reason"] == "not_authorized"
    # same op_id + member in another tenant is independent
    assert justice.sentence(T2, ADMIN, "group_admin", "222", 30,
                            now=NOW, op_id="s:cross2")["ok"]
    assert justice.jail_status(T, "222", now=NOW)["jailed"] \
        is False


def test_council_appoint_remove_term_and_config(justice):
    fund(justice)
    assert justice.configure(
        T, ADMIN, "group_admin", {"council": {"max_seats": 1}},
        now=NOW, op_id="cfg:seats")["ok"]
    seat_council(justice, members=("111",))
    full = justice.appoint_council(T, ADMIN, "group_admin", "112",
                                   now=NOW, op_id="seat:full")
    assert full["reason"] == "council_full"
    assert justice.remove_council(T, ADMIN, "group_admin", "111",
                                  now=NOW, op_id="seat:out")["ok"]
    assert justice.council_roster(T, now=NOW)["size"] == 0
    # term expiry ends standing without removal
    justice.appoint_council(T, ADMIN, "group_admin", "112",
                            term_days=1, now=NOW, op_id="seat:term")
    later = NOW + 2 * 86400
    assert justice.council_roster(T, now=later)["size"] == 0
    assert not justice.sentence(T, "112", "member", "222", 10,
                                now=later, op_id="s:expired")["ok"]
    # config validation: unknown keys and out-of-bounds refused
    for patch in ({"jail": {"nope": 1}}, {"nope": {}},
                  {"jail": {"bail_fee_pct": 99}},
                  {"support": {"sla_minutes":
                               {"high": [100, 10]}}}):
        result = justice.configure(T, ADMIN, "group_admin", patch,
                                   now=NOW,
                                   op_id=f"cfg:bad:{patch}")
        assert not result["ok"], patch
        assert result["reason"] == "bad_config"


# ── cyber jail: sentence, ledger, fine, cells ───────────────────

def test_sentence_fine_partial_ledger_restrictions(justice):
    justice.economy.wager_credit(T, "222", 300, "seed", now=NOW,
                                 op_id="seed:poor")
    fund(justice, members=("333",))
    result = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                              reason="spam", fine=500, now=NOW,
                              op_id="s:fine")
    rec = result["sentence"]
    assert rec["fine_collected"] == 300
    assert rec["fine_outstanding"] == 200
    assert justice.is_jailed(T, "222", now=NOW)
    assert "work" in justice.restrictions_for(T, "222", now=NOW)
    # another member may pay the rest of the fine
    paid = justice.pay_fine(T, "333", "member", rec["id"],
                            now=NOW, op_id="fine:pay")
    assert paid["ok"] and paid["paid"] == 200
    assert paid["sentence"]["fine_outstanding"] == 0
    # ledger privacy: own record yes, someone else's no
    assert justice.ledger(T, "222", "member", now=NOW)["total"] == 1
    assert not justice.ledger(T, "333", "member", member="222",
                              now=NOW)["ok"]
    assert justice.ledger(T, ADMIN, "group_admin",
                          now=NOW)["total"] == 1
    # expiry tick releases exactly once
    tick = justice.advance(T, now=NOW + 3601, op_id="tick:1")
    assert [e["kind"] for e in tick["events"]] == \
        ["sentence_served"]
    assert tick["notify"][0]["member"] == "222"
    again = justice.advance(T, now=NOW + 3602, op_id="tick:2")
    assert again["events"] == [] and again["notify"] == []
    assert not justice.is_jailed(T, "222", now=NOW + 3602)


def test_sentence_guards_stack_and_cells(justice):
    fund(justice)
    justice.configure(T, ADMIN, "group_admin",
                      {"jail": {"cell_capacity": 1}},
                      now=NOW, op_id="cfg:cell")
    first = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                             now=NOW, op_id="s:1")["sentence"]
    assert first["cell"] == 1
    again = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                             now=NOW, op_id="s:2")
    assert again["reason"] == "already_jailed"
    stacked = justice.sentence(T, ADMIN, "group_admin", "222", 30,
                               stack=True, now=NOW, op_id="s:3")
    assert stacked["sentence"]["minutes"] == 90
    assert stacked["sentence"]["jail_until"] == NOW + 90 * 60
    second = justice.sentence(T, ADMIN, "group_admin", "333", 60,
                              now=NOW, op_id="s:4")["sentence"]
    assert second["cell"] == 2  # cell 1 at capacity
    assert justice.sentence(T, ADMIN, "group_admin", ADMIN, 10,
                            now=NOW, op_id="s:self")["reason"] == \
        "self_sentence"
    protected = justice.sentence(
        T, "111", "group_admin", "222", 10,
        target_role="group_owner", now=NOW, op_id="s:prot")
    assert protected["reason"] == "protected_target"
    assert justice.sentence(T, ADMIN, "group_admin", "444",
                            999999, now=NOW,
                            op_id="s:long")["reason"] == \
        "bad_minutes"


# ── bail / pardon / appeal ──────────────────────────────────────

def test_bail_quote_post_surrender_refund_fee(justice):
    fund(justice)
    rec = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                           now=NOW, op_id="s:bail")["sentence"]
    quote = justice.quote_bail(T, rec["id"], now=NOW)["quote"]
    assert quote["amount"] == 170  # 50 base + 2/min * 60
    before = justice.economy.balance(T, "222")
    posted = justice.post_bail(T, "222", "member", rec["id"],
                               now=NOW, op_id="b:post")
    assert posted["ok"] and posted["bail"]["escrow"] == 170
    assert justice.economy.balance(T, "222") == before - 170
    assert not justice.is_jailed(T, "222", now=NOW)
    surrendered = justice.surrender(T, "222", "member", rec["id"],
                                    now=NOW + 600, op_id="b:sur")
    assert surrendered["refund"] == 153  # 10% fee kept
    assert surrendered["sentence"]["status"] == "active"
    assert surrendered["sentence"]["jail_until"] == \
        NOW + 600 + 3600
    assert justice.economy.balance(T, "222") == before - 17


def test_bail_forfeit_and_repeat_multiplier(justice):
    fund(justice)
    rec = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                           now=NOW, op_id="s:1")["sentence"]
    justice.post_bail(T, "333", "member", rec["id"], now=NOW,
                      op_id="b:1")
    tick = justice.advance(T, now=NOW + 73 * 3600, op_id="tick:f")
    assert [e["kind"] for e in tick["events"]] == ["bail_forfeited"]
    status = justice.jail_status(T, "222", now=NOW + 73 * 3600)
    assert status["jailed"] and status["remaining_s"] == 3600
    # second sentence after this one: repeat multiplier 1.25x
    justice.pardon(T, ADMIN, "group_admin", rec["id"],
                   now=NOW + 73 * 3600, op_id="p:1")
    rec2 = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                            now=NOW + 73 * 3600,
                            op_id="s:2")["sentence"]
    quote = justice.quote_bail(T, rec2["id"],
                               now=NOW + 73 * 3600)["quote"]
    assert quote["priors"] == 1 and quote["multiplier"] == 1.25
    assert quote["amount"] == 213  # ceil(170 * 1.25)


def test_pardon_refund_waive_and_self_guard(justice):
    fund(justice)
    seat_council(justice, members=("111",))
    rec = justice.sentence(T, ADMIN, "group_admin", "111", 60,
                           fine=400, now=NOW,
                           op_id="s:councillor")["sentence"]
    # a councillor cannot pardon themselves
    assert justice.pardon(T, "111", "member", rec["id"], now=NOW,
                          op_id="p:self")["reason"] == "self_pardon"
    justice.post_bail(T, "333", "member", rec["id"], now=NOW,
                      op_id="b:p")
    assert justice.request_pardon(T, "111", "member", rec["id"],
                                  "sorry", now=NOW,
                                  op_id="p:req")["ok"]
    before = justice.economy.balance(T, "333")
    pardoned = justice.pardon(T, ADMIN, "group_admin", rec["id"],
                              now=NOW, op_id="p:grant")
    assert pardoned["ok"] and pardoned["refund"] == 170
    assert pardoned["effects"]["clear_heat"] is True
    assert justice.economy.balance(T, "333") == before + 170
    assert pardoned["sentence"]["status"] == "pardoned"


def test_bail_refund_shortfall_becomes_claim(justice):
    fund(justice)
    rec = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                           now=NOW, op_id="s:short")["sentence"]
    justice.post_bail(T, "222", "member", rec["id"], now=NOW,
                      op_id="b:short")
    # drain the treasury elsewhere: refund cannot be covered
    treasury = justice.economy.treasury_balance(T)
    assert justice.economy.treasury_grant(
        T, ADMIN, treasury, "drain", now=NOW, op_id="drain")
    pardoned = justice.pardon(T, ADMIN, "group_admin", rec["id"],
                              now=NOW, op_id="p:short")
    assert pardoned["refund"] == 170
    assert pardoned["sentence"]["refund_owed"] == 170
    assert not justice.claim_refund(T, "222", "member", rec["id"],
                                    now=NOW,
                                    op_id="claim:1")["ok"]
    justice.economy.contribute_treasury(T, ADMIN, 1000, now=NOW,
                                        op_id="refill")
    claimed = justice.claim_refund(T, "222", "member", rec["id"],
                                   now=NOW, op_id="claim:2")
    assert claimed["ok"] and claimed["refunded"] == 170


def test_appeal_separation_reduce_release(justice):
    fund(justice)
    seat_council(justice, members=("111",))
    rec = justice.sentence(T, "111", "member", "222", 120,
                           now=NOW, op_id="s:appeal")["sentence"]
    assert justice.appeal(T, "222", "member", rec["id"],
                          "mistaken identity", now=NOW,
                          op_id="a:file")["ok"]
    # the sentencer cannot decide their own appeal
    refused = justice.decide_appeal(T, "111", "member", rec["id"],
                                    "release", now=NOW,
                                    op_id="a:self")
    assert refused["reason"] == "sentencer_cannot_decide"
    reduced = justice.decide_appeal(T, ADMIN, "group_admin",
                                    rec["id"], "reduce",
                                    new_minutes=30, now=NOW,
                                    op_id="a:reduce")
    assert reduced["ok"]
    assert reduced["sentence"]["jail_until"] == NOW + 1800
    # one appeal per sentence; window enforced on a fresh one
    assert justice.appeal(T, "222", "member", rec["id"], "again",
                          now=NOW, op_id="a:again")["reason"] == \
        "already_appealed"


# ── decrees ─────────────────────────────────────────────────────

def test_decree_needs_council_majority(justice):
    fund(justice)
    seat_council(justice)  # 111, 112, 113
    rec = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                           now=NOW, op_id="s:dec")["sentence"]
    proposed = justice.propose_decree(
        T, ADMIN, "group_admin", "bail_discount", {"pct": 50},
        title="Half-price bail", now=NOW, op_id="dec:1")
    decree = proposed["decree"]
    assert decree["status"] == "voting"  # admin cannot enact alone
    assert proposed["threshold"] == 2
    # admin without a seat cannot vote
    assert justice.vote_decree(T, ADMIN, "group_admin",
                               decree["id"], True, now=NOW,
                               op_id="dec:v0")["reason"] == \
        "not_council"
    justice.vote_decree(T, "111", "member", decree["id"], True,
                        now=NOW, op_id="dec:v1")
    assert justice.decrees(T, now=NOW)["decrees"][0]["status"] == \
        "voting"
    enacted = justice.vote_decree(T, "112", "member", decree["id"],
                                  True, now=NOW, op_id="dec:v2")
    assert enacted["decree"]["status"] == "active"
    quote = justice.quote_bail(T, rec["id"], now=NOW)["quote"]
    assert quote["discount_pct"] == 50 and quote["amount"] == 85
    # repeal needs a council majority too (admin aside)
    justice.repeal_decree(T, "111", "member", decree["id"],
                          now=NOW, op_id="dec:r1")
    assert justice.decrees(T, now=NOW)["decrees"][0]["status"] == \
        "active"
    repealed = justice.repeal_decree(T, "113", "member",
                                     decree["id"], now=NOW,
                                     op_id="dec:r2")
    assert repealed["decree"]["status"] == "repealed"
    assert justice.quote_bail(T, rec["id"], now=NOW)["quote"][
        "amount"] == 170


def test_decree_bootstrap_cap_lockdown_amnesty_expiry(justice):
    fund(justice, tenant=T2)
    # no council seated: admin decree enacts immediately
    cap = justice.propose_decree(T2, ADMIN, "group_admin",
                                 "sentence_cap", {"minutes": 30},
                                 now=NOW, op_id="dec:cap")
    assert cap["decree"]["status"] == "active"
    refused = justice.sentence(T2, ADMIN, "group_admin", "222", 60,
                               now=NOW, op_id="s:cap")
    assert refused["reason"] == "bad_minutes"
    assert refused["cap"] == 30  # council law binds admins too
    rec = justice.sentence(T2, ADMIN, "group_admin", "222", 30,
                           now=NOW, op_id="s:ok")["sentence"]
    justice.propose_decree(T2, ADMIN, "group_admin",
                           "jail_lockdown", {}, now=NOW,
                           op_id="dec:lock")
    assert justice.post_bail(T2, "222", "member", rec["id"],
                             now=NOW, op_id="b:lock")["reason"] == \
        "jail_lockdown"
    amnesty = justice.propose_decree(T2, ADMIN, "group_admin",
                                     "amnesty", {}, now=NOW,
                                     op_id="dec:amn")
    assert amnesty["decree"]["status"] == "active"
    assert not justice.is_jailed(T2, "222", now=NOW)
    assert any(n["kind"] == "arena_amnesty"
               for n in amnesty["notify"])
    tick = justice.advance(T2, now=NOW + 8 * 86400, op_id="tick:d")
    assert {e["kind"] for e in tick["events"]} == \
        {"decree_expired"}


def test_decree_rejection(justice):
    fund(justice)
    seat_council(justice)
    decree = justice.propose_decree(
        T, "111", "member", "fine_waiver", {}, now=NOW,
        op_id="dec:rej")["decree"]
    justice.vote_decree(T, "112", "member", decree["id"], False,
                        now=NOW, op_id="dec:n1")
    rejected = justice.vote_decree(T, "113", "member", decree["id"],
                                   False, now=NOW, op_id="dec:n2")
    assert rejected["decree"]["status"] == "rejected"


# ── exactly-once + audit ────────────────────────────────────────

def test_exactly_once_receipts_and_op_conflict(justice, vaults):
    fund(justice)
    first = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                             fine=100, now=NOW, op_id="op:1")
    balance = justice.economy.balance(T, "222")
    replay = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                              fine=100, now=NOW, op_id="op:1")
    assert replay["duplicate"] is True
    assert replay["sentence"]["id"] == first["sentence"]["id"]
    assert justice.economy.balance(T, "222") == balance
    audit = justice.audit_log(T, ADMIN, "group_admin", now=NOW)
    assert audit["total"] == 1  # one mutation, one audit entry
    conflict = justice.sentence(T, ADMIN, "group_admin", "333", 60,
                                now=NOW, op_id="op:1")
    assert conflict["reason"] == "op_id_conflict"
    assert justice.audit_log(T, ADMIN, "group_admin",
                             now=NOW)["total"] == 1
    # refusals audit once; their replay does not re-audit
    refused = justice.post_bail(T, "444", "member", "sen-9999",
                                now=NOW, op_id="op:refuse")
    assert not refused["ok"]
    replay = justice.post_bail(T, "444", "member", "sen-9999",
                               now=NOW, op_id="op:refuse")
    assert replay["duplicate"] is True
    assert justice.audit_log(T, ADMIN, "group_admin",
                             now=NOW)["total"] == 2
    # vault money legs are exactly-once too
    vaults.safe_deposit(T, "222", "member", 1000, now=NOW,
                        op_id="op:dep")
    again = vaults.safe_deposit(T, "222", "member", 1000, now=NOW,
                                op_id="op:dep")
    assert again["duplicate"] is True
    assert vaults.balances(T, "222", now=NOW)["safe"] == 1000
    assert vaults.audit_log(T, ADMIN, "group_admin",
                            now=NOW)["total"] == 1


def test_audit_hash_chain_and_tamper_detection(justice, tmp_path):
    fund(justice)
    seat_council(justice, members=("111",))
    justice.sentence(T, "111", "member", "222", 30, now=NOW,
                     op_id="s:audit")
    verified = justice.verify_audit(T)
    assert verified["verified"] and verified["entries"] == 2
    # members cannot read the audit ledger
    assert not justice.audit_log(T, "222", "member",
                                 now=NOW)["ok"]
    path = next((tmp_path / "arena").rglob("justice.json"))
    data = json.loads(path.read_text())
    data["audit"][0]["detail"] = "forged"
    path.write_text(json.dumps(data))
    broken = justice.verify_audit(T)
    assert broken["verified"] is False
    assert broken["bad_seq"] == 1


# ── support tickets ─────────────────────────────────────────────

def test_ai_triage_categories_and_safety_escalation():
    assert ai_triage("wallet money missing",
                     "paid but balance wrong")["category"] == \
        "billing"
    assert ai_triage("he is threatening me",
                     "harassment and blackmail")["priority"] == \
        "high"
    assert ai_triage("urgent outage",
                     "everything down now")["priority"] == \
        "critical"
    # member-chosen low priority cannot bury a safety signal
    triage = ai_triage("scam stole my sparks", "",
                       priority="low")
    assert triage["category"] == "safety"
    assert triage["priority"] == "high"
    assert triage["suggested_reply"]


def test_ticket_lifecycle_resolve_notify_csat(justice):
    fund(justice)
    opened = justice.open_ticket(
        T, "222", "member", "wallet money missing",
        "paid 500 but balance is wrong", now=NOW, op_id="t:1")
    ticket = opened["ticket"]
    assert ticket["category"] == "billing"
    assert ticket["assignee"] == "billing-desk"
    assert opened["notify"][0]["kind"] == "arena_ticket"
    # near-duplicate merges instead of forking the queue
    dup = justice.open_ticket(
        T, "222", "member", "wallet money missing",
        "paid 500 but balance is wrong", now=NOW, op_id="t:2")
    assert dup["duplicate_detected"] is True
    assert dup["ticket"]["id"] == ticket["id"]
    # privacy: another member cannot reply; staff can
    assert not justice.reply_ticket(T, "333", "member",
                                    ticket["id"], "me too",
                                    now=NOW, op_id="t:r0")["ok"]
    replied = justice.reply_ticket(T, "111", "moderator",
                                   ticket["id"], "tracing it",
                                   now=NOW + 60, op_id="t:r1")
    assert replied["ticket"]["first_response_at"] == NOW + 60
    resolved = justice.resolve_ticket(
        T, ADMIN, "group_admin", ticket["id"],
        "ledger leg reversed, 500 restored", now=NOW + 120,
        op_id="t:res")
    assert resolved["ok"] and resolved["within_sla"]
    notify = resolved["notify"][0]
    assert notify["member"] == "222"
    assert notify["kind"] == "arena_ticket_resolved"
    assert "rate" in resolved["menu"]["text"].lower() or \
        "⭐" in resolved["menu"]["text"]
    # reopen, resolve again, rate -> closed
    assert justice.reopen_ticket(T, "222", "member", ticket["id"],
                                 "still wrong", now=NOW + 180,
                                 op_id="t:re")["ok"]
    justice.resolve_ticket(T, ADMIN, "group_admin", ticket["id"],
                           "fixed for real", now=NOW + 240,
                           op_id="t:res2")
    rated = justice.rate_ticket(T, "222", "member", ticket["id"],
                                5, now=NOW + 300, op_id="t:rate")
    assert rated["ticket"]["status"] == "closed"
    assert rated["ticket"]["csat"] == 5
    report = justice.sla_report(T, ADMIN, "group_admin", now=NOW)
    assert report["tickets_total"] == 1
    assert report["csat_avg"] == 5


def test_ticket_queue_order_and_brain_injection(tmp_path):
    brain = Justice(data_dir=tmp_path / "a",
                    economy_dir=tmp_path / "e",
                    triage_fn=lambda s, b, category="",
                    priority="": {"category": "account",
                                  "priority": "high",
                                  "lane": "vip-desk",
                                  "confidence": 0.9,
                                  "suggested_reply": "on it"})
    opened = brain.open_ticket(T, "222", "member", "hello",
                               now=NOW, op_id="t:brain")
    assert opened["ticket"]["lane"] == "vip-desk"
    assert opened["ticket"]["triage"]["source"] == "brain"

    def boom(*a, **k):
        raise RuntimeError("model down")
    fallback = Justice(data_dir=tmp_path / "a2",
                       economy_dir=tmp_path / "e2",
                       triage_fn=boom)
    opened = fallback.open_ticket(T, "222", "member",
                                  "wallet money missing",
                                  now=NOW, op_id="t:fb")
    assert opened["ticket"]["triage"]["source"] == \
        "deterministic_fallback"
    assert opened["ticket"]["category"] == "billing"


def test_ticket_queue_priority_order(justice):
    justice.open_ticket(T, "222", "member", "a small question",
                        now=NOW, op_id="t:low")
    justice.open_ticket(T, "333", "member",
                        "urgent outage down now", now=NOW + 10,
                        op_id="t:crit")
    queue = justice.ticket_queue(T, ADMIN, "group_admin",
                                 now=NOW + 20)["queue"]
    assert queue[0]["priority"] == "critical"
    assert queue[0]["queue_score"] > queue[1]["queue_score"]
    # members do not see the staff queue
    assert not justice.ticket_queue(T, "222", "member",
                                    now=NOW)["ok"]


def test_sla_warn_breach_escalate_credit_autoclose(justice):
    fund(justice)
    justice.economy.contribute_treasury(T, ADMIN, 1000, now=NOW,
                                        op_id="treasury:seed")
    ticket = justice.open_ticket(
        T, "222", "member", "urgent wallet money missing",
        now=NOW, op_id="t:sla")["ticket"]
    assert ticket["priority"] == "critical"
    warn = justice.advance(T, now=NOW + 12 * 60, op_id="tick:w")
    assert [e["kind"] for e in warn["events"]] == \
        ["sla_first_warning"]
    breach = justice.advance(T, now=NOW + 16 * 60, op_id="tick:b")
    assert [e["kind"] for e in breach["events"]] == \
        ["sla_first_breach"]
    # owner may now escalate; second tick re-notifies nothing
    assert justice.escalate_ticket(T, "222", "member",
                                   ticket["id"], now=NOW + 17 * 60,
                                   op_id="t:esc")["ok"]
    assert justice.advance(T, now=NOW + 17 * 60,
                           op_id="tick:b2")["events"] == []
    before = justice.economy.balance(T, "222")
    resolve_breach = justice.advance(T, now=NOW + 241 * 60,
                                     op_id="tick:rb")
    assert [e["kind"] for e in resolve_breach["events"]] == \
        ["sla_resolve_breach"]
    assert justice.economy.balance(T, "222") == before + 25
    report = justice.sla_report(T, ADMIN, "group_admin", now=NOW)
    assert report["credits_paid"] == 25
    assert report["resolve_breaches"] == 1
    # resolve late, then auto-close after the reopen window
    justice.resolve_ticket(T, ADMIN, "group_admin", ticket["id"],
                           "done", now=NOW + 242 * 60,
                           op_id="t:late")
    closed = justice.advance(T, now=NOW + 242 * 60 + 73 * 3600,
                             op_id="tick:close")
    assert [e["kind"] for e in closed["events"]] == \
        ["ticket_auto_closed"]


# ── buttons ─────────────────────────────────────────────────────

def test_buttons_all_surfaces_and_parse(justice, vaults):
    menu = justice.menu()
    assert menu["whatsapp"]["kind"] == "list"  # 9 actions
    assert len(menu["whatsapp"]["rows"]) == 9
    assert "1. 🔒 My jail status" in menu["text"]
    for row in menu["telegram"]["keyboard"]:
        for button in row:
            assert len(button["callback_data"].encode()) <= 64
    assert justice.parse_menu_reply("2", menu) == "bail_quote"
    assert justice.parse_menu_reply("justice:appeal", menu) == \
        "appeal"
    assert justice.parse_menu_reply("🏛 Council roster", menu) == \
        "council"
    assert justice.parse_menu_reply("hello there", menu) is None
    council = justice.menu("council")
    assert justice.parse_menu_reply("1", council) == \
        "decree_propose"
    vault_menu = vaults.menu()
    assert vaults.parse_menu_reply("vault:bunker",
                                   vault_menu) == "bunker"
    assert vaults.parse_menu_reply("3", vault_menu) == "offshore"
    # contextual menus encode their target in the action id
    fund(justice)
    rec = justice.sentence(T, ADMIN, "group_admin", "222", 60,
                           now=NOW, op_id="s:menu")["sentence"]
    smenu = justice.jail_status(T, "222", now=NOW)["menu"]
    assert justice.parse_menu_reply(
        f"justice:bail:{rec['id']}", smenu) == f"bail:{rec['id']}"
    assert smenu["whatsapp"]["kind"] == "list"
    json.dumps(smenu)  # receipts must stay JSON-safe


def test_bind_buttons_registry(justice):
    from nomorals.social.chat.interactive import InteractiveRegistry
    registry = InteractiveRegistry()
    bound = bind_buttons(justice.menu(), tenant=T,
                         room="120363000000000000@g.us",
                         member="222", registry=registry, now=NOW)
    assert bound is not None
    assert bound.wire_id("appeal").startswith("ix:")
    assert justice.parse_menu_reply(bound.wire_id("appeal"),
                                    justice.menu()) == "appeal"


# ── bunker ──────────────────────────────────────────────────────

def test_bunker_airlock_shelter_exit(justice, vaults):
    fund(justice)
    entered = vaults.enter_bunker(T, "222", "member", now=NOW,
                                  op_id="bk:1")
    assert entered["bunker"]["status"] == "airlock_in"
    assert not vaults.is_sheltered(T, "222", now=NOW)
    early = vaults.confirm_airlock(T, "222", "member", now=NOW + 10,
                                   op_id="bk:early")
    assert early["reason"] == "airlock_cycling"
    assert early["wait_s"] == 110
    inside = vaults.confirm_airlock(T, "222", "member",
                                    now=NOW + 121, op_id="bk:2")
    assert inside["bunker"]["status"] == "inside"
    status = vaults.bunker_status(T, "222", now=NOW + 121)
    assert status["sheltered"] and status["effects"][
        "raid_immune"]
    assert vaults.exit_bunker(T, "222", "member", now=NOW + 200,
                              op_id="bk:3")["bunker"]["status"] == \
        "airlock_out"
    tick = vaults.advance(T, now=NOW + 400, op_id="bk:tick")
    assert [e["kind"] for e in tick["events"]] == \
        ["airlock_completed"]
    assert vaults.bunker_status(T, "222", now=NOW + 400)[
        "bunker"]["status"] == "outside"


def test_bunker_capacity_waitlist_promotion_lockdown(
        justice, vaults):
    fund(justice)
    vaults.configure(T, ADMIN, "group_admin",
                     {"bunker": {"capacity": 1,
                                 "airlock_cycle_s": 10}},
                     now=NOW, op_id="bk:cfg")
    vaults.enter_bunker(T, "222", "member", now=NOW, op_id="bk:a")
    full = vaults.enter_bunker(T, "333", "member", now=NOW,
                               op_id="bk:b")
    assert full["reason"] == "bunker_full"
    assert vaults.join_waitlist(T, "333", "member", now=NOW,
                                op_id="bk:w")["position"] == 1
    vaults.confirm_airlock(T, "222", "member", now=NOW + 11,
                           op_id="bk:a2")
    vaults.exit_bunker(T, "222", "member", now=NOW + 20,
                       op_id="bk:a3")
    tick = vaults.advance(T, now=NOW + 40, op_id="bk:tick")
    kinds = [e["kind"] for e in tick["events"]]
    assert "waitlist_promoted" in kinds
    assert vaults.bunker_status(T, "333", now=NOW + 40)[
        "bunker"]["status"] == "reserved"
    assert vaults.enter_bunker(T, "333", "member", now=NOW + 41,
                               op_id="bk:b2")["ok"]
    # lockdown by council (seated via justice roster) blocks entry
    seat_council(justice, members=("111",))
    assert vaults.set_lockdown(T, "111", "member", True,
                               reason="storm", now=NOW + 50,
                               op_id="bk:lock")["ok"]
    vaults.confirm_airlock(T, "333", "member", now=NOW + 60,
                           op_id="bk:b3")
    vaults.exit_bunker(T, "333", "member", now=NOW + 70,
                       op_id="bk:b4")
    vaults.advance(T, now=NOW + 90, op_id="bk:tick2")
    refused = vaults.enter_bunker(T, "444", "member", now=NOW + 91,
                                  op_id="bk:c")
    assert refused["reason"] == "bunker_lockdown"
    # a plain member cannot lift it; admin can
    assert not vaults.set_lockdown(T, "444", "member", False,
                                   now=NOW + 92,
                                   op_id="bk:unlock0")["ok"]
    assert vaults.set_lockdown(T, ADMIN, "group_admin", False,
                               now=NOW + 92, op_id="bk:unlock")["ok"]


def test_bunker_supplies_and_shelter_expiry(justice, vaults):
    fund(justice)
    vaults.configure(T, ADMIN, "group_admin",
                     {"bunker": {"airlock_cycle_s": 0,
                                 "shelter_hours": 1,
                                 "supplies": 3, "low_supplies": 2}},
                     now=NOW, op_id="bk:cfg2")
    vaults.enter_bunker(T, "222", "member", now=NOW, op_id="bk:s1")
    vaults.confirm_airlock(T, "222", "member", now=NOW,
                           op_id="bk:s2")
    tick = vaults.advance(T, now=NOW + 2 * 3600, op_id="bk:tick3")
    kinds = [e["kind"] for e in tick["events"]]
    assert "shelter_expired" in kinds
    assert vaults.bunker_status(T, now=NOW + 2 * 3600)[
        "supplies"] == 1  # 2 occupant-hours consumed
    assert vaults.restock_bunker(T, ADMIN, "group_admin", 50,
                                 now=NOW + 2 * 3600,
                                 op_id="bk:restock")["supplies"] == 51


# ── safe / offshore / wires ─────────────────────────────────────

def test_safe_fees_freeze_statement(justice, vaults):
    fund(justice)
    assert fee_for(100, 1.5, 5) == 7
    deposited = vaults.safe_deposit(T, "222", "member", 1000,
                                    now=NOW, op_id="sf:d")
    assert deposited["fee"] == 10 and deposited["safe"] == 1000
    before = justice.economy.balance(T, "222")
    withdrawn = vaults.safe_withdraw(T, "222", "member", 500,
                                     now=NOW, op_id="sf:w")
    assert withdrawn["fee"] == 5 and withdrawn["net"] == 495
    assert justice.economy.balance(T, "222") == before + 495
    assert vaults.safe_withdraw(T, "222", "member", 9999, now=NOW,
                                op_id="sf:big")["reason"] == \
        "insufficient_vault"
    # freeze stops outbound, deposits still land
    assert vaults.freeze_account(T, ADMIN, "group_admin", "222",
                                 "safe", reason="review", now=NOW,
                                 op_id="sf:freeze")["ok"]
    assert vaults.safe_withdraw(T, "222", "member", 100, now=NOW,
                                op_id="sf:w2")["reason"] == \
        "account_frozen"
    assert vaults.safe_deposit(T, "222", "member", 100, now=NOW,
                               op_id="sf:d2")["ok"]
    assert vaults.unfreeze_account(T, ADMIN, "group_admin", "222",
                                   "safe", now=NOW,
                                   op_id="sf:unfreeze")["ok"]
    statement = vaults.statement(T, "222", "member", now=NOW)
    assert [e["kind"] for e in statement["entries"]] == \
        ["safe_deposit", "safe_withdraw", "safe_deposit"]
    assert not vaults.statement(T, "333", "member", member="222",
                                now=NOW)["ok"]


def test_offshore_fees_wire_settle_cancel(justice, vaults):
    fund(justice)
    deposited = vaults.offshore_deposit(
        T, "222", "member", 10000, "aurora_isles", now=NOW,
        op_id="off:d")
    assert deposited["fee"] == 250  # 2% + 0.5% surcharge
    quote = vaults.quote_wire(T, "222", "333", 1000, "offshore",
                              jurisdiction="aurora_isles",
                              now=NOW)["quote"]
    assert quote["fee"] == 40  # 2.5% + 10 flat + 0.5% surcharge
    assert quote["total_debit"] == 1040
    assert quote["delay_hours"] == 6
    # stale quote refuses instead of charging the new schedule
    assert vaults.wire(T, "222", "member", "333", 1000,
                       "offshore", jurisdiction="aurora_isles",
                       expected_fee=1, now=NOW,
                       op_id="off:w0")["reason"] == \
        "quote_changed"
    wire = vaults.wire(T, "222", "member", "333", 1000,
                       "offshore", jurisdiction="aurora_isles",
                       expected_fee=40, now=NOW,
                       op_id="off:w1")["wire"]
    assert wire["status"] == "pending"
    assert vaults.balances(T, "222", now=NOW)[
        "offshore_total"] == 10000 - 1040
    early = vaults.advance(T, now=NOW + 3600, op_id="off:tick1")
    assert early["events"] == []
    before = justice.economy.balance(T, "333")
    settled = vaults.advance(T, now=NOW + 6 * 3600 + 1,
                             op_id="off:tick2")
    assert [e["kind"] for e in settled["events"]] == \
        ["wire_settled"]
    assert justice.economy.balance(T, "333") == before + 1000
    # cancel refunds amount + fee in full
    wire2 = vaults.wire(T, "222", "member", "333", 500,
                        "offshore", jurisdiction="aurora_isles",
                        now=NOW, op_id="off:w2")["wire"]
    cancelled = vaults.cancel_wire(T, "222", "member", wire2["id"],
                                   now=NOW, op_id="off:c")
    assert cancelled["refunded"] == wire2["total_debit"]
    assert vaults.balances(T, "222", now=NOW)[
        "offshore_total"] == 10000 - 1040
    assert vaults.offshore_deposit(
        T, "222", "member", 100, "nowhere", now=NOW,
        op_id="off:bad")["reason"] == "unknown_jurisdiction"


def test_safe_wire_and_daily_cap_and_jurisdiction_config(
        justice, vaults):
    fund(justice)
    vaults.safe_deposit(T, "222", "member", 2000, now=NOW,
                        op_id="w:d")
    wire = vaults.wire(T, "222", "member", "333", 100, "safe",
                       now=NOW, op_id="w:1")["wire"]
    assert wire["status"] == "settled" and wire["fee"] == 7
    assert vaults.balances(T, "222", now=NOW)["safe"] == 2000 - 107
    # safe -> safe dest credits the recipient's safe
    vaults.wire(T, "222", "member", "333", 100, "safe",
                dest="safe", now=NOW, op_id="w:2")
    assert vaults.balances(T, "333", now=NOW)["safe"] == 100
    # tenant replaces jurisdictions + sets a daily offshore cap
    configured = vaults.configure(
        T, ADMIN, "group_admin",
        {"offshore": {"daily_wire_cap": 600,
                      "jurisdictions": [
                          {"id": "test_isle", "name": "Test Isle",
                           "surcharge_pct": 0, "delay_hours": 0,
                           "yield_bps_day": 0}]}},
        now=NOW, op_id="w:cfg")
    assert configured["ok"], configured
    vaults.offshore_deposit(T, "222", "member", 5000, "test_isle",
                            now=NOW, op_id="w:d2")
    assert vaults.wire(T, "222", "member", "333", 500, "offshore",
                       jurisdiction="test_isle", now=NOW,
                       op_id="w:3")["ok"]
    capped = vaults.wire(T, "222", "member", "333", 200,
                         "offshore", jurisdiction="test_isle",
                         now=NOW, op_id="w:4")
    assert capped["reason"] == "daily_wire_cap"
    bad = vaults.configure(
        T, ADMIN, "group_admin",
        {"offshore": {"jurisdictions": [{"id": "Bad Id!"}]}},
        now=NOW, op_id="w:cfg2")
    assert bad["reason"] == "bad_config"


def test_reserve_shortfall_preserves_claim(justice, vaults):
    fund(justice)
    vaults.safe_deposit(T, "222", "member", 1000, now=NOW,
                        op_id="r:d")
    report = vaults.reserve_report(T, ADMIN, "group_admin",
                                   now=NOW)
    assert report["liabilities"]["safe"] == 1000
    assert report["treasury"] == 1010
    assert report["surplus"] == 10
    assert vaults.reserve_requirement(T) == 1000
    # drain the reserve elsewhere: claim survives, withdraw refuses
    justice.economy.treasury_grant(T, ADMIN, 1010, "drain",
                                   now=NOW, op_id="r:drain")
    refused = vaults.safe_withdraw(T, "222", "member", 500,
                                   now=NOW, op_id="r:w")
    assert refused["reason"] == "treasury_shortfall"
    assert vaults.balances(T, "222", now=NOW)["safe"] == 1000
    report = vaults.reserve_report(T, ADMIN, "group_admin",
                                   now=NOW)
    assert report["shortfall"] == 1000
    # members cannot read the reserve report
    assert not vaults.reserve_report(T, "222", "member",
                                     now=NOW)["ok"]


def test_offshore_yield_surplus_and_owed(justice, vaults):
    fund(justice)
    vaults.offshore_deposit(T, "222", "member", 10000,
                            "aurora_isles", now=NOW, op_id="y:d")
    tick = vaults.advance(T, now=NOW + 86400, op_id="y:tick")
    yields = [e for e in tick["events"]
              if e["kind"] == "yield_accrued"]
    assert yields and yields[0]["earned"] == 5  # 5bps of 10000
    assert yields[0]["paid"] == 5  # fee surplus covers it
    assert vaults.balances(T, "222", now=NOW)[
        "offshore_total"] == 10005
    # drain everything: next yield is owed, not invented
    treasury = justice.economy.treasury_balance(T)
    justice.economy.treasury_grant(T, ADMIN, treasury, "drain",
                                   now=NOW, op_id="y:drain")
    tick = vaults.advance(T, now=NOW + 2 * 86400, op_id="y:tick2")
    yields = [e for e in tick["events"]
              if e["kind"] == "yield_accrued"]
    assert yields[0]["paid"] == 0 and yields[0]["owed"] == 5
    assert not vaults.claim_yield(T, "222", "member", now=NOW,
                                  op_id="y:claim0")["ok"]
    justice.economy.contribute_treasury(T, ADMIN, 20000, now=NOW,
                                        op_id="y:refill")
    claimed = vaults.claim_yield(T, "222", "member", now=NOW,
                                 op_id="y:claim")
    assert claimed["ok"] and claimed["yield_claimed"] == 5
    assert vaults.verify_audit(T)["verified"]


def test_vault_config_fees_apply_and_authority(justice, vaults):
    fund(justice)
    assert not vaults.configure(
        T, "222", "member", {"safe": {"deposit_fee_pct": 0}},
        now=NOW, op_id="v:cfg0")["ok"]
    assert not vaults.configure(
        T, ADMIN, "system_owner", {"safe": {"deposit_fee_pct": 0}},
        now=NOW, op_id="v:cfg1")["ok"]
    vaults.configure(T, ADMIN, "group_admin",
                     {"safe": {"deposit_fee_pct": 0,
                               "deposit_flat": 3}},
                     now=NOW, op_id="v:cfg2")
    deposited = vaults.safe_deposit(T, "222", "member", 1000,
                                    now=NOW, op_id="v:d")
    assert deposited["fee"] == 3
    # strangers move no money
    assert not vaults.safe_deposit(T, "222", "stranger", 10,
                                   now=NOW, op_id="v:d2")["ok"]
    assert not vaults.enter_bunker(T, "222", "system_owner",
                                   now=NOW, op_id="v:bk")["ok"]


def test_partial_sla_config_and_canonical_identity(justice):
    fund(justice)
    # patching one SLA priority keeps the other three
    assert justice.configure(
        T, ADMIN, "group_admin",
        {"support": {"sla_minutes": {"high": [30, 720]}}},
        now=NOW, op_id="cfg:sla")["ok"]
    cfg = justice.config(T)["config"]
    assert cfg["support"]["sla_minutes"]["high"] == [30, 720]
    assert cfg["support"]["sla_minutes"]["critical"] == [15, 240]
    opened = justice.open_ticket(T, "222", "member",
                                 "a small question", now=NOW,
                                 op_id="t:partial")
    assert opened["ok"]
    # JID spellings are one person in jail and ledger alike
    rec = justice.sentence(T, ADMIN, "group_admin",
                           "333@s.whatsapp.net", 30, now=NOW,
                           op_id="s:jid")["sentence"]
    assert rec["member"] == "333"
    assert justice.is_jailed(T, "+333", now=NOW)
    assert justice.ledger(T, "333@c.us", "member",
                          now=NOW)["total"] == 1
