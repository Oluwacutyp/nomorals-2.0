"""Legacy safe claim -> Personal Vault bank:<member> migration.

Lazy, deterministic, no fee, exactly-once.  Treasury shortfall
/ council freeze / bank-deposit blacklist hold the claim
intact and named.  Wire dest ``safe`` reroutes to bank, the
Treasury Card counts Personal Vault money once, and offshore
+ bunker are preserved.  Isolated tmp stores only.
"""
from __future__ import annotations

import json

import pytest

from nomorals.arena.engine import Arena
from nomorals.arena.treasury_card import (
    aggregate_snapshot, core_snapshot)
from nomorals.arena.vaults import Vaults
from nomorals.community.group_economy import GroupEconomy

NOW = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000001@g.us"
MEMBER = "111"
ADMIN = "999"


@pytest.fixture()
def env(tmp_path):
    economy = GroupEconomy(str(tmp_path / "e"))
    vaults = Vaults(economy, data_dir=str(tmp_path / "a"))
    return economy, vaults


def seed_legacy_claim(economy, vaults, claim=1000, *,
                      treasury=None, member=MEMBER):
    """A pre-migration safe deposit: claim in vaults.json
    accounts[].safe, backed by amount+fee in the treasury."""
    backing = claim + 10 if treasury is None else treasury
    economy.wager_credit(T, member, backing, "seed", now=NOW,
                         op_id=f"seed:{member}:{backing}")
    assert economy.contribute_treasury(
        T, member, backing, now=NOW, op_id=f"back:{member}")
    path = vaults._path(T)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = vaults._empty()
    state["tenant"] = T
    acct = vaults._acct(state, member)
    acct["safe"] = claim
    acct["ledger"] = [{
        "seq": 1, "kind": "safe_deposit", "amount": claim,
        "fee": 10, "at": NOW, "safe_after": claim,
        "offshore_after": 0, "detail": ""}]
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def test_lazy_migration_no_fee_exactly_once(env):
    economy, vaults = env
    seed_legacy_claim(economy, vaults, 1000)
    before = vaults._path(T).read_bytes()

    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["migration"]["status"] == "migrated"
    assert bal["migration"]["fee"] == 0
    assert bal["bank"] == bal["locked"] == bal["safe"] == 1000
    assert bal["legacy_safe_claim"] == 0
    assert economy.bank_balance(T, MEMBER) == 1000
    # only the claim leaves the treasury; the old fee surplus
    # (10) stays — migration itself charges nothing
    assert economy.treasury_balance(T) == 10
    assert vaults.reserve_requirement(T) == 0

    # second touch: no double pay
    again = vaults.balances(T, MEMBER, now=NOW)
    assert again["bank"] == 1000
    assert again["migration"]["status"] == "none"

    # crash replay: ledger leg landed, vaults.json save lost
    # (claim restored byte-for-byte) — deterministic op_id
    # replays the receipt instead of paying twice
    vaults._path(T).write_bytes(before)
    replay = vaults.balances(T, MEMBER, now=NOW)
    assert replay["bank"] == 1000
    assert replay["legacy_safe_claim"] == 0
    assert economy.treasury_balance(T) == 10

    stmt = vaults.statement(T, MEMBER, "member", now=NOW)
    kinds = [e["kind"] for e in stmt["entries"]]
    assert "safe_migration" in kinds
    mig = [e for e in stmt["entries"]
           if e["kind"] == "safe_migration"][-1]
    assert mig["amount"] == 1000 and mig["fee"] == 0
    assert mig["bank_after"] == 1000


def test_shortfall_holds_claim_intact_named(env):
    economy, vaults = env
    seed_legacy_claim(economy, vaults, 1000, treasury=400)
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == 0
    assert bal["legacy_safe_claim"] == 1000
    assert bal["migration"]["status"] == "held"
    assert bal["migration"]["reason"] == "treasury_shortfall"
    assert bal["migration"]["shortfall"] == 600
    assert bal["migration"]["claim_held"] == 1000
    # reserve still owes the held claim
    assert vaults.reserve_requirement(T) == 1000
    # withdraw cannot net the held claim silently
    refused = vaults.safe_withdraw_share(
        T, MEMBER, "member", "all", now=NOW, op_id="wd-held")
    assert not refused["ok"]
    assert refused["reason"] == "migration_held"
    assert refused["legacy_safe_claim"] == 1000
    # refill the reserve: next touch migrates in full
    economy.wager_credit(T, ADMIN, 600, "refill", now=NOW,
                         op_id="refill-seed")
    assert economy.contribute_treasury(
        T, ADMIN, 600, now=NOW, op_id="refill")
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == 1000
    assert bal["legacy_safe_claim"] == 0


def test_frozen_holds_claim_deposits_land(env):
    economy, vaults = env
    seed_legacy_claim(economy, vaults, 1000)
    assert vaults.freeze_account(
        T, ADMIN, "group_admin", MEMBER, "safe",
        reason="review", now=NOW, op_id="freeze-1")["ok"]
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == 0
    assert bal["legacy_safe_claim"] == 1000
    assert bal["migration"]["reason"] == "account_frozen"
    refused = vaults.safe_withdraw(
        T, MEMBER, "member", 100, now=NOW, op_id="wd-frozen")
    assert refused["reason"] == "account_frozen"
    assert refused["legacy_safe_claim"] == 1000
    # deposits still land in the Personal Vault while frozen
    economy.wager_credit(T, MEMBER, 200, "seed2", now=NOW,
                         op_id="seed2")
    dep = vaults.safe_deposit(T, MEMBER, "member", 200,
                              now=NOW, op_id="dep-frozen")
    assert dep["ok"] and dep["bank"] == 200
    assert dep["legacy_safe_claim"] == 1000
    # unfreeze: next touch migrates on top
    assert vaults.unfreeze_account(
        T, ADMIN, "group_admin", MEMBER, "safe", now=NOW,
        op_id="unfreeze-1")["ok"]
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == 1200
    assert bal["legacy_safe_claim"] == 0


def test_blacklist_holds_claim_and_deposit(env):
    economy, vaults = env
    seed_legacy_claim(economy, vaults, 1000)
    economy.open_heist_case(
        T, heist_id="h1", target={"kind": "bank", "id": "x"},
        crew=[MEMBER], leader=MEMBER, evidence={}, now=NOW)
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == 0
    assert bal["legacy_safe_claim"] == 1000
    assert bal["migration"]["reason"] == "bank_blacklisted"
    assert bal["migration"]["case_id"] == "case-h1"
    economy.wager_credit(T, MEMBER, 100, "seed2", now=NOW,
                         op_id="seed2")
    dep = vaults.safe_deposit(T, MEMBER, "member", 100,
                              now=NOW, op_id="dep-bl")
    assert not dep["ok"]
    assert dep["reason"] == "bank_blacklisted"
    assert dep["legacy_safe_claim"] == 1000
    assert economy.balance(T, MEMBER) == 100  # nothing moved
    # blacklist lifts on its own (48h): migration lands
    bal = vaults.balances(T, MEMBER, now=NOW + 49 * 3600)
    assert bal["bank"] == 1000
    assert bal["legacy_safe_claim"] == 0


def test_wire_dest_safe_reroutes_to_bank(env):
    economy, vaults = env
    economy.wager_credit(T, MEMBER, 2000, "seed", now=NOW,
                         op_id="seed")
    assert vaults.safe_deposit(T, MEMBER, "member", 2000,
                               now=NOW, op_id="dep")["ok"]
    out = vaults.wire(T, MEMBER, "member", "222", 500, "safe",
                      dest="safe", now=NOW, op_id="wire-1")
    assert out["ok"], out
    assert out["wire"]["rail"] == "bank"
    assert out["wire"]["dest"] == "bank"
    assert economy.bank_balance(T, "222") == 500
    recip = vaults.balances(T, "222", now=NOW)
    assert recip["bank"] == 500
    assert recip["legacy_safe_claim"] == 0
    # sender debited amount + wire fee; fee lands in treasury
    assert economy.bank_balance(T, MEMBER) == 2000 - 513
    assert economy.treasury_balance(T) == 13


def test_offshore_wire_dest_safe_settles_to_bank(env):
    economy, vaults = env
    economy.wager_credit(T, MEMBER, 20000, "seed", now=NOW,
                         op_id="seed")
    assert vaults.offshore_deposit(
        T, MEMBER, "member", 10000, "aurora_isles", now=NOW,
        op_id="off-dep")["ok"]
    out = vaults.wire(T, MEMBER, "member", "222", 1000,
                      "offshore", jurisdiction="aurora_isles",
                      dest="safe", now=NOW, op_id="off-wire")
    assert out["ok"], out
    assert out["wire"]["dest"] == "bank"
    assert out["wire"]["status"] == "pending"
    settled = vaults.advance(T, now=NOW + 7 * 3600,
                             op_id="tick-1")
    assert [e["kind"] for e in settled["events"]] == \
        ["wire_settled"]
    assert economy.bank_balance(T, "222") == 1000
    assert vaults.balances(T, "222", now=NOW)[
        "legacy_safe_claim"] == 0


def test_treasury_card_counts_personal_vault_once(env):
    economy, vaults = env
    economy.wager_credit(T, MEMBER, 1000, "seed", now=NOW,
                         op_id="seed")
    assert vaults.safe_deposit(T, MEMBER, "member", 1000,
                               now=NOW, op_id="dep")["ok"]
    core = core_snapshot(
        T, MEMBER, {"ok": True, "clean": 0, "dirty": 0,
                    "bank": 1000, "wallet": 0})
    snap = aggregate_snapshot(
        T, MEMBER, core=core,
        readers={"vaults": lambda t, m: vaults.balances(
            t, m, now=NOW)})
    ids = [s["id"] for s in snap["sections"]]
    assert "bank_vault" in ids
    assert "vault_safe" not in ids
    assert "legacy_safe_claim" not in ids
    bank_sections = [s for s in snap["sections"]
                     if s["amount"] == 1000]
    assert len(bank_sections) == 1

    # a held claim is a separate named asset, counted once
    held = aggregate_snapshot(
        T, MEMBER, core=core,
        readers={"vaults": lambda t, m: {
            "member": m, "safe": 1000, "bank": 1000,
            "legacy_safe_claim": 700,
            "migration": {"status": "held",
                          "reason": "treasury_shortfall"},
            "offshore": {}, "offshore_total": 0,
            "yield_owed": 0}})
    by_id = {s["id"]: s for s in held["sections"]}
    assert "vault_safe" not in by_id
    assert by_id["legacy_safe_claim"]["amount"] == 700
    assert "treasury_shortfall" in \
        by_id["legacy_safe_claim"]["detail"]


def test_offshore_and_bunker_preserved(env):
    economy, vaults = env
    economy.wager_credit(T, MEMBER, 20000, "seed", now=NOW,
                         op_id="seed")
    dep = vaults.offshore_deposit(
        T, MEMBER, "member", 10000, "aurora_isles", now=NOW,
        op_id="off-dep")
    assert dep["ok"] and dep["fee"] == 250
    wd = vaults.offshore_withdraw(
        T, MEMBER, "member", 1000, "aurora_isles", now=NOW,
        op_id="off-wd")
    assert wd["ok"] and wd["net"] == 1000 - wd["fee"]
    assert vaults.balances(T, MEMBER, now=NOW)[
        "offshore_total"] == 9000
    status = vaults.bunker_status(T, MEMBER, now=NOW)
    assert status["ok"] and status["capacity"] >= 1
    menu = vaults.menu("home")
    labels = [a.get("label", "") for a in menu["actions"]]
    assert any("Personal Vault" in label for label in labels)
    assert not any("Ìpamọ" in label for label in labels)


def test_arena_safe_plain_alias_and_labels(tmp_path):
    arena = Arena(data_dir=str(tmp_path / "a"),
                  economy_dir=str(tmp_path / "e"))
    from nomorals.arena.departments import resolve_departments
    hub = resolve_departments(arena=arena)
    arena.economy.wager_credit(T, MEMBER, 1000, "seed", now=NOW,
                               op_id="seed")
    out = hub.dispatch("arena_safe", T, MEMBER, "deposit half",
                       role="member", op_id="alias-1", now=NOW)
    assert out["ok"], out
    assert "Personal Vault" in out["reply"]
    assert "Ìpamọ" not in out["reply"]
    assert arena.economy.bank_balance(T, MEMBER) == 500
    stmt = hub.dispatch("arena_safe", T, MEMBER, "statement",
                        role="member", op_id="alias-2", now=NOW)
    assert stmt["ok"] and "bank: 500" in stmt["reply"]


def test_balance_snapshot_one_bank_counted_once(env):
    economy, vaults = env
    economy.wager_credit(T, MEMBER, 5000, "seed", now=NOW,
                         op_id="snap-seed")
    out = vaults.safe_deposit(T, MEMBER, "member", 2000,
                              now=NOW, op_id="snap-dep")
    assert out["ok"], out
    snap = vaults.balance_snapshot(T, MEMBER, now=NOW)
    assert snap["bank"] == snap["personal_vault"] == 2000
    assert snap["safe"] == snap["locked"] == 2000
    assert snap["pocket"] == snap["wallet"] == 3000
    # Vault counted once: pocket + bank, never + safe again.
    assert snap["total"] == 5000
    bal = vaults.balances(T, MEMBER, now=NOW)
    assert bal["bank"] == snap["bank"]
    assert bal["pocket"] == snap["pocket"]
