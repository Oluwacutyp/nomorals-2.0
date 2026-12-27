"""Personal Vault benchmark: bank vault vs Àpò Purse pocket.

There is no safe: ``arena_safe``/plain ``safe``/``safe_*``
button ids alias the core Personal Vault ``bank:<member>``.
Deposit/withdraw amount|all|half|% with no fee, protected
line, safe_home menu (WA/TG/numbered), exactly-once share
resolution, tenant isolation.  Isolated tmp stores only.
"""
from __future__ import annotations

import pytest

from nomorals.arena import departments
from nomorals.arena.departments import DEPARTMENT_ACTIONS, _MENUS
from nomorals.arena.engine import Arena

NOW = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000001@g.us"
T2 = "telegram:-1002003004006"
MEMBER = "111"


@pytest.fixture()
def hub(tmp_path):
    arena = Arena(data_dir=str(tmp_path / "a"),
                  economy_dir=str(tmp_path / "e"))
    from nomorals.arena.departments import resolve_departments
    return resolve_departments(arena=arena)


def fund(hub, amount=1000, tenant=T, member=MEMBER):
    hub.arena.economy.wager_credit(
        tenant, member, amount, "seed", now=NOW,
        op_id=f"seed:{tenant}:{member}:{amount}")


def safe(hub, tail="", tenant=T, member=MEMBER, op_id=""):
    return hub.dispatch("arena_safe", tenant, member, tail,
                        role="member", op_id=op_id, now=NOW)


def balances(hub, tenant=T, member=MEMBER):
    return hub.vaults.balances(tenant, member, now=NOW)


def test_status_locked_pocket_protected_and_menu(hub):
    fund(hub, 1000)
    out = safe(hub, op_id="status-1")
    assert out["ok"], out
    for needle in ("Personal Vault", "bank: 0",
                   "Àpò Purse pocket: 1,000",
                   "can't be robbed, inflated away, or spent "
                   "by accident", "No fee",
                   "safe deposit all", "🎨"):
        assert "Ìpamọ" not in out["reply"]
        assert needle in out["reply"], needle
    result = out["result"]
    assert result["menu"] == "safe_home"
    actions = result["menu_actions"]
    assert [(a["id"], a["command"], a["args"]) for a in actions] == [
        ("safe_deposit_all", "arena_safe", "deposit all"),
        ("safe_deposit_half", "arena_safe", "deposit half"),
        ("safe_withdraw_all", "arena_safe", "withdraw all"),
        ("safe_withdraw_half", "arena_safe", "withdraw half"),
        ("safe_statement", "arena_safe", "statement"),
        ("safe_vaults_home", "arena_safe", "vaults"),
    ]
    # WA + TG + numbered renders ride the same menu
    assert result["whatsapp"] and result["telegram"]
    assert "Deposit all" in result["numbered"]
    # ids unique across every department menu (no setdefault
    # shadowing in DEPARTMENT_ACTIONS)
    for aid, _label, cmd, preset in _MENUS["safe_home"][1]:
        owners = [mid for mid, (_t, acts) in _MENUS.items()
                  for a in acts if a[0] == aid]
        assert owners == ["safe_home"], (aid, owners)
        assert DEPARTMENT_ACTIONS[aid] == (cmd, preset)


def test_deposit_all_exact_no_fee(hub):
    fund(hub, 1000)
    out = safe(hub, "deposit all", op_id="dep-all-1")
    assert out["ok"], out
    result = out["result"]
    # Personal Vault bank deposit: whole pocket, no fee, and
    # the money is bank:<member> on the core ledger
    assert result["deposited"] == 1000
    assert result["fee"] == 0
    assert result["bank"] == result["locked"] == 1000
    assert result["legacy_safe_claim"] == 0
    assert hub.arena.economy.bank_balance(T, MEMBER) == 1000
    assert hub.arena.economy.treasury_balance(T) == 0
    assert result["pocket_left"] == 0
    assert "fee 0" in out["reply"]
    assert "Àpò pocket left 0" in out["reply"]
    assert balances(hub)["pocket"] == 0


@pytest.mark.parametrize("word,deposited,fee,pocket_left", [
    ("half", 500, 0, 500),
    ("25%", 250, 0, 750),
    ("50%", 500, 0, 500),
    ("75%", 750, 0, 250),
])
def test_deposit_shares(hub, word, deposited, fee, pocket_left):
    fund(hub, 1000)
    out = safe(hub, f"deposit {word}", op_id=f"dep-{word}")
    assert out["ok"], out
    assert out["result"]["deposited"] == deposited
    assert out["result"]["fee"] == fee
    assert out["result"]["pocket_left"] == pocket_left
    assert out["result"]["spec"] == word


def test_withdraw_all_exact_and_shares(hub):
    fund(hub, 2000)
    assert safe(hub, "deposit 1000", op_id="dep-amt")["ok"]
    half = safe(hub, "withdraw half", op_id="wd-half")
    assert half["result"]["withdrawn"] == 500
    assert half["result"]["fee"] == 0
    assert half["result"]["net"] == 500
    assert half["result"]["locked"] == 500
    rest = safe(hub, "withdraw all", op_id="wd-all")
    assert rest["result"]["withdrawn"] == 500  # exact remainder
    assert rest["result"]["locked"] == 0
    assert "bank left 0" in rest["reply"]
    # pocket: 2000 -1000 deposit leg +500 +500 back, no fees
    assert balances(hub)["pocket"] == 2000


@pytest.mark.parametrize("word,withdrawn", [
    ("25%", 250), ("50%", 500), ("75%", 750)])
def test_withdraw_percent(hub, word, withdrawn):
    fund(hub, 2000)
    assert safe(hub, "deposit 1000", op_id="dep-amt")["ok"]
    out = safe(hub, f"withdraw {word}", op_id=f"wd-{word}")
    assert out["result"]["withdrawn"] == withdrawn
    assert out["result"]["locked"] == 1000 - withdrawn


def test_share_replay_dedupes_in_vault_not_reresolved(hub):
    fund(hub, 1000)
    first = hub.vaults.safe_deposit_share(
        T, MEMBER, "member", "all", now=NOW, op_id="share-1")
    assert first["ok"] and first["deposited"] == 1000
    # pocket is now empty: a re-resolve would move 0 / refuse,
    # the stored receipt must replay instead
    replay = hub.vaults.safe_deposit_share(
        T, MEMBER, "member", "all", now=NOW, op_id="share-1")
    assert replay["duplicate"] is True
    assert replay["deposited"] == 1000
    assert balances(hub)["locked"] == 1000
    conflict = hub.vaults.safe_deposit_share(
        T, MEMBER, "member", "half", now=NOW, op_id="share-1")
    assert conflict["reason"] == "op_id_conflict"
    # hub-level redelivery also stands down
    out = safe(hub, "withdraw all", op_id="wd-1")
    again = safe(hub, "withdraw all", op_id="wd-1")
    assert out["ok"] and again.get("duplicate")
    assert balances(hub)["locked"] == 0


def test_empty_pocket_and_locked_refuse_honestly(hub):
    out = safe(hub, "deposit all", op_id="dep-empty")
    assert not out["ok"]
    assert "nothing in the Àpò pocket" in out["reply"]
    out = safe(hub, "withdraw all", op_id="wd-empty")
    assert not out["ok"]
    assert "nothing in the Personal Vault" in out["reply"]
    assert safe(hub, "deposit banana", op_id="dep-bad")["ok"] is False


def test_menu_numbered_and_payload_taps_move_money(hub):
    fund(hub, 1000)
    safe(hub, op_id="open-1")
    picked = hub.handle_menu_text(
        "1", T, MEMBER, role="member", op_id="tap-1", now=NOW)
    assert picked["ok"], picked
    assert balances(hub)["locked"] == 1000
    tapped = hub.handle_menu_text(
        "arena:safe_withdraw_half", T, MEMBER, role="member",
        op_id="tap-2", now=NOW)
    assert tapped["ok"], tapped
    assert balances(hub)["locked"] == 500
    # vaults-home leaf returns to the generic vault menu
    home = hub.handle_menu_text(
        "arena:safe_vaults_home", T, MEMBER, role="member",
        op_id="tap-3", now=NOW)
    assert home["result"]["menu"] == "vault_home"
    assert "safe" in [a["id"] for a in home["result"]["menu_actions"]]
    labels = [a["label"] for a in home["result"]["menu_actions"]]
    assert any("Personal Vault" in label for label in labels)
    assert not any("Ìpamọ" in label for label in labels)


def test_statement_and_tenant_isolation(hub):
    fund(hub, 1000)
    fund(hub, 700, tenant=T2)
    assert safe(hub, "deposit half", op_id="dep-t1")["ok"]
    # other tenant untouched: own pocket, nothing locked
    other = balances(hub, tenant=T2)
    assert other["locked"] == 0 and other["pocket"] == 700
    out = safe(hub, "statement", op_id="stmt-1")
    assert out["ok"], out
    assert "safe_deposit +500" in out["reply"]
    assert "bank: 500" in out["reply"]
    assert out["result"]["menu"] == "safe_home"


def test_quest_events_use_resolved_deposit_amount(hub):
    fund(hub, 1000)
    out = safe(hub, "deposit all", op_id="dep-quest")
    events, _ = departments.department_quest_events(
        "arena_safe", ["deposit", "all"], out["result"])
    assert [(e["event"], e["amount"]) for e in events
            if e["event"] == "deposit"] == [("deposit", 1000)]
