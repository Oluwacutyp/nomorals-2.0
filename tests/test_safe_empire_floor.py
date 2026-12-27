"""Safe benchmark slice B: Ìpamọ Safe (locked) vs Àpò Purse
(pocket) in Empire; on the Septorch floor the duplicate safe
folded into the bank Personal Vault (.safe/.vault alias,
legacy balances lazy-fold exactly once, vault keeps the
safe's hostile protection with safecracker counterplay
disclosed instead of a false immunity claim).
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena.empire import (
    EmpireError, EmpireWorld, catalog_entries, control_entries,
    resolve_safe_amount, resolve_vault_amount)
from nomorals.arena.septorch_floor import (
    SHOP, Floor, parse_floor_text)

DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
NIGHT = datetime(2026, 1, 5, 23, tzinfo=timezone.utc).timestamp()
T = "whatsapp:safe-b"
PRICES = {"BTC": 49414.0, "ETH": 1579.43}


# ── Empire ────────────────────────────────────────────────────

def test_empire_amount_specs():
    assert resolve_safe_amount("all", 101) == 101
    assert resolve_vault_amount("half", 101) == 50
    assert resolve_safe_amount("25%", 101) == 25
    assert resolve_safe_amount("25 percent", 101) == 25
    assert resolve_safe_amount(7, 101) == 7
    assert resolve_safe_amount("lots", 101) is None
    assert resolve_safe_amount("150%", 101) is None
    assert resolve_safe_amount(True, 101) is None


def test_empire_safe_doors_alias_personal_vault_bank():
    w = EmpireWorld()
    w.grant(T, "ada", 200_000, op_id="g1", now=DAY)
    # Safe door deposits into the one Personal Vault (bank).
    d = w.deposit(T, "ada", "half", to="safe", op_id="d1",
                  now=DAY)
    assert d["ok"] and d["amount"] == 100_000
    assert d["pocket"] == 100_000
    assert d["bank"] == d["vault"] == 100_000
    assert d["safe"] == d["locked"] == d["bank"]  # alias, counted once
    assert "Personal Vault" in d["reply"]
    assert "Àpò Purse" in d["reply"]
    assert "cannot touch your Personal Vault" in d["reply"]
    assert d["actions"] == [
        "empire_vault_deposit_all", "empire_vault_deposit_half",
        "empire_vault_withdraw_all",
        "empire_vault_withdraw_half", "empire_vault_statement"]
    assert "Safe" not in " ".join(d["actions"])
    assert w.audit_conservation()["ok"]

    out = w.safe_withdraw(T, "ada", "25%", op_id="w1", now=DAY)
    assert out["ok"] and out["withdrawn"] == 25_000
    assert out["pocket"] == 125_000
    assert out["bank"] == out["vault"] == 75_000
    # Exactly-once: replayed tap returns receipt, moves nothing.
    dup = w.vault_withdraw(T, "ada", "25%", op_id="w1", now=DAY)
    assert dup["duplicate"] is True
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 125_000
    assert bal["bank"] == bal["vault"] == 75_000
    assert bal["safe"] == bal["locked"] == bal["bank"]
    assert bal["total"] == bal["pocket"] + bal["bank"]
    assert w.audit_conservation()["ok"]

    stmt = w.safe_statement(T, "ada")
    assert stmt["ok"] and stmt["pocket"] == 125_000
    assert stmt["bank"] == stmt["vault"] == 75_000
    assert stmt["safe"] == stmt["bank"] and "cap" not in stmt
    assert "Personal Vault statement" in stmt["reply"]
    assert "tier" not in stmt["reply"].split("statement")[1] \
        .split("Move money")[0].replace(
            "no tier, cap or upgrade charge", "")
    labels = [r["title"] for r in stmt["whatsapp"]["rows"]]
    assert labels == ["Deposit All", "Deposit Half",
                      "Withdraw All", "Withdraw Half",
                      "Statement"]
    assert stmt["action_args"]["empire_vault_withdraw_all"] == \
        ["withdraw", "all"]

    # New vault button and delivered safe button both work.
    rest = w.dispatch(T, "ada", "empire_vault_withdraw_all",
                      op_id="w2", now=DAY)
    assert rest["ok"] and rest["vault"] == 0
    assert rest["pocket"] == 200_000
    again = w.dispatch(T, "ada", "empire_safe_deposit_half",
                       op_id="d2", now=DAY)
    assert again["ok"] and again["vault"] == 100_000
    # Plain words: vault and safe are the same door.
    plain = w.dispatch(T, "ada", "vault",
                       {"args": ["withdraw", "25", "percent"]},
                       op_id="w3", now=DAY)
    assert plain["ok"] and plain["withdrawn"] == 25_000
    plain2 = w.dispatch(T, "ada", "safe",
                        {"args": ["statement"]}, now=DAY)
    assert plain2["ok"] and plain2["vault"] == 75_000
    assert w.audit_conservation()["ok"]


def _legacy_world():
    member = {
        "name": "Ada", "wallet": 40_000, "bank": 10_000,
        "safe": 60_000, "safe_tier": 0, "pending": 0,
        "diamonds": 0, "bunker_diamonds": 0, "tax_due": 0,
        "xp": 0, "rank": 0, "vehicle": "", "vehicle_level": 0,
        "gun": "", "pass": "free", "plots": [], "quest": None,
        "counters": {}, "materials": {}}
    tenant = {
        "members": {"ada": member}, "treasury": 0, "escrow": 0,
        "receipts": {}, "council": [], "decrees": {}, "jail": {},
        "tax_rate_bps": 1000, "rent_cap_bps": 0,
        "tz_offset": 1.0, "season": 1, "hidden": None,
        "world_first": None, "checkouts": {}, "seq": 0}
    return EmpireWorld(state={
        "tenants": {T: tenant}, "minted": 110_000,
        "burned": 0})


def test_empire_lazy_fold_safe_to_bank_exactly_once():
    w = _legacy_world()
    # Audit first: folds, counts the vault once (not bank+safe).
    audit = w.audit_conservation()
    assert audit["ok"] and audit["held"] == 110_000
    bal = w.balance(T, "ada")
    assert bal["bank"] == bal["vault"] == 70_000
    assert bal["safe"] == bal["locked"] == bal["bank"]
    assert bal["safe_folded"] is True
    assert bal["safe_folded_amount"] == 60_000
    # Second and third touches fold nothing more.
    assert w.balance(T, "ada")["bank"] == 70_000
    stmt = w.vault_statement(T, "ada")
    assert stmt["vault"] == 70_000
    assert stmt["safe_folded_amount"] == 60_000
    stored = w.state["tenants"][T]["members"]["ada"]
    assert stored["safe"] == 0
    assert stored["safe_folded"] is True
    # Folded money withdraws through the vault door, once.
    out = w.vault_withdraw(T, "ada", "all", op_id="w1",
                           now=DAY)
    assert out["ok"] and out["withdrawn"] == 70_000
    assert out["pocket"] == 110_000 and out["vault"] == 0
    assert w.audit_conservation()["ok"]


def test_empire_vault_refusals_move_nothing():
    w = EmpireWorld()
    w.grant(T, "ada", 50_000, op_id="g1", now=DAY)
    w.deposit(T, "ada", 20_000, to="vault", op_id="d1", now=DAY)
    for bad in (0, "0", -5, "lots", "150%"):
        with pytest.raises(EmpireError):
            w.vault_withdraw(T, "ada", bad, op_id=f"bad{bad}",
                             now=DAY)
        with pytest.raises(EmpireError):
            w.deposit(T, "ada", bad, to="safe",
                      op_id=f"baddep{bad}", now=DAY)
    with pytest.raises(EmpireError):
        w.deposit(T, "ada", 100, to="pocket", op_id="badto",
                  now=DAY)
    over = w.safe_withdraw(T, "ada", 20_001, op_id="over",
                           now=DAY)
    assert not over["ok"] and over["shortfall"] == 1
    unknown = w.dispatch(T, "ada", "safe",
                         {"args": ["dance", "all"]}, now=DAY)
    assert not unknown["ok"] and "Unknown" in unknown["reply"]
    assert "Personal Vault" in unknown["reply"]
    assert "amount|all|half|percent" in unknown["reply"]
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 30_000 and bal["vault"] == 20_000
    assert w.audit_conservation()["ok"]


def test_empire_tier_cap_and_upgrade_charge_retired():
    w = EmpireWorld()
    w.grant(T, "ada", 5_000_000, op_id="g1", now=DAY)
    # No tier cap: deposit all past the old 1M tier-0 cap.
    d = w.deposit(T, "ada", "all", to="safe", op_id="d1",
                  now=DAY)
    assert d["ok"] and d["vault"] == 5_000_000
    assert "cap" not in d
    # Upgrade alias explains, charges and moves nothing.
    up = w.safe_upgrade(T, "ada", op_id="u1")
    assert up["ok"] and up["retired"] is True
    assert up["charged"] == 0 and up["cost"] == 0
    assert "No upgrade needed" in up["reply"]
    assert "Nothing was charged" in up["reply"]
    assert "Personal Vault" in up["reply"]
    dup = w.vault_upgrade(T, "ada", op_id="u1")
    assert dup["duplicate"] is True
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 0 and bal["vault"] == 5_000_000
    assert w.audit_conservation()["ok"]


def test_empire_rob_loots_pocket_vault_untouched():
    for i in range(50):
        w = _legacy_world()
        w.grant(T, "bola", 10_000, op_id="g2", now=DAY)
        r = w.rob(T, "bola", "ada", op_id=f"rob{i}", now=NIGHT)
        if r["ok"]:
            break
    assert r["ok"], r
    assert r["loot"] == 10_000  # quarter of the 40k pocket
    assert r["vault_untouched"] is True
    assert r["bank_untouched"] is True
    assert "Personal Vault untouched" in r["reply"]
    bal = w.balance(T, "ada")
    # Legacy safe folded into bank and rob never touched it.
    assert bal["pocket"] == 30_000
    assert bal["bank"] == bal["vault"] == 70_000
    assert bal["safe"] == bal["bank"]
    assert w.audit_conservation()["ok"]


def test_empire_catalog_args_text_amount_all():
    # 19 vault-era doors + 4 hub doors landed on main
    assert len(catalog_entries()) == len(control_entries()) == 23
    by_cmd = {e["command"]: e for e in catalog_entries()}
    assert "amount|all|half|percent" in \
        by_cmd["arena_empire_deposit"]["usage"]
    assert "Personal Vault" in \
        by_cmd["arena_empire_deposit"]["usage"]
    safe = by_cmd["arena_empire_safe"]
    assert "withdraw" in safe["usage"]
    assert "amount|all|half|percent" in safe["usage"]
    assert "Personal Vault" in safe["usage"]
    assert "Personal Vault" in safe["what"]
    assert "Àpò" in safe["usage"]
    assert "Ìpamọ Safe locked" not in safe["usage"]
    ctl = {e["command"]: e for e in control_entries()}
    assert "amount|all" in \
        ctl["arena_empire_safe"]["help"]["usage"]
    # Plain /arena empire_vault alias, same primary as safe.
    from nomorals.arena.binding import classify_arena_verb
    assert classify_arena_verb("empire_vault") == \
        "arena_empire_safe"
    assert classify_arena_verb("empire_safe") == \
        "arena_empire_safe"


# ── Septorch floor ────────────────────────────────────────────
# The floor Ìpamọ Safe duplicate folded into the bank Personal
# Vault: .safe/.vault/buttons are one ungated vault surface,
# legacy safe balances lazy-fold exactly once, and the vault
# keeps the safe's hostile protection (only disclosed hired
# safecrackers crack it; rob/clash loot/hack are pocket-only).

def make(tmp_path):
    return Floor(tmp_path, price_fn=lambda: dict(PRICES),
                 ngn_fn=lambda: 1400.0)


def fund(floor, member, amount, now=1000.0):
    out = floor.dispatch("g", member, "grant", [str(amount)],
                         role="group_owner", now=now,
                         op_id=f"grant:{member}:{now}")
    assert out["ok"], out
    return out


def wallet(floor, member, now=2000.0):
    return floor.dispatch("g", member, "wallet", [],
                          now=now)["result"]


def menu_rows(out):
    return out["menu"]["whatsapp"]["sections"][0]["rows"]


def seed_legacy(floor, member, *, safe, bank=0, wallet_amt=0):
    """Write a pre-fold player record straight to floor.json."""
    import json
    path = floor._path("g")
    data = json.loads(path.read_text("utf-8")) \
        if path.exists() else {"players": {}}
    player = data["players"].setdefault(member, {})
    player.update({"wallet": wallet_amt, "bank": bank,
                   "safe": safe, "items": {"safe": 1}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), "utf-8")


def test_floor_vault_statement_deposit_withdraw_specs(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    # No buy-a-safe gate: the vault is open from the start.
    early = floor.dispatch("g", "ada", "safe", [], now=1001.0)
    assert early["ok"] and "Personal Vault" in early["reply"]
    assert "safecracker" in early["reply"].lower()
    assert "cannot touch Personal Vault" in early["reply"]
    assert menu_rows(early)
    pocket = wallet(floor, "ada")["pocket"]

    dep = floor.dispatch("g", "ada", "safe", ["deposit", "half"],
                         now=1003.0, op_id="dep-half")
    assert dep["ok"], dep
    assert dep["result"]["vault"] == pocket // 2
    assert dep["result"]["bank"] == pocket // 2
    assert dep["result"]["locked"] == pocket // 2
    assert dep["result"]["safe"] == dep["result"]["bank"]
    assert dep["result"]["pocket"] == pocket - pocket // 2
    assert "Àpò Purse pocket" in dep["reply"]
    assert "Locked in Personal Vault" in dep["reply"]
    rows = menu_rows(dep)
    assert [r["title"] for r in rows] == [
        "Deposit All", "Deposit Half", "Withdraw All",
        "Withdraw Half", "Statement"]
    assert [r["id"] for r in rows] == [
        "floor:vault:deposit:all", "floor:vault:deposit:half",
        "floor:vault:withdraw:all", "floor:vault:withdraw:half",
        "floor:vault:statement"]
    assert dep["menu"]["whatsapp"]["title"] == \
        "🔐 Personal Vault"
    assert dep["menu"]["telegram"]["inline_keyboard"]
    assert dep["menu"]["numbered"][0] == "1. Deposit All"

    locked = dep["result"]["locked"]
    out = floor.dispatch("g", "ada", "vault",
                         ["withdraw", "25", "percent"],
                         now=1004.0, op_id="wd-25")
    assert out["ok"] and out["result"]["moved"] == locked // 4
    # Exactly-once replay of the same op_id moves nothing more.
    dup = floor.dispatch("g", "ada", "safe",
                         ["withdraw", "25", "percent"],
                         now=1005.0, op_id="wd-25")
    assert dup.get("duplicate") is True
    assert wallet(floor, "ada")["locked"] == \
        out["result"]["locked"]

    # New and legacy button ids dispatch into the same verb.
    tap = floor.dispatch("g", "ada", "floor:vault:withdraw:all",
                         [], now=1006.0, op_id="tap-wd-all")
    assert tap["ok"] and tap["result"]["locked"] == 0
    assert parse_floor_text("floor:vault:deposit:all") == \
        ("safe", ["deposit", "all"])
    assert parse_floor_text("floor:safe:deposit:all") == \
        ("safe", ["deposit", "all"])
    assert parse_floor_text(".vault deposit all") == \
        ("safe", ["deposit", "all"])
    legacy = floor.dispatch("g", "ada", "floor:safe:deposit:all",
                            [], now=1007.0, op_id="legacy-tap")
    assert legacy["ok"] and legacy["result"]["pocket"] == 0
    # .bank is the same vault statement, not a second balance.
    stmt = floor.dispatch("g", "ada", "bank", [], now=1008.0)
    assert stmt["ok"] and "Personal Vault statement" in \
        stmt["reply"]
    assert stmt["result"]["vault"] == \
        legacy["result"]["vault"] == 1_000_000
    assert stmt["result"]["safe"] == stmt["result"]["bank"]


def test_floor_vault_unknown_zero_negative_overdraw(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 500_000)
    floor.dispatch("g", "ada", "safe", ["deposit", "100000"],
                   now=1002.0, op_id="dep")
    before = wallet(floor, "ada")
    cases = [["dance"], ["deposit", "0"], ["withdraw", "0"],
             ["deposit", "-5000"], ["withdraw", "-5000"],
             ["deposit", "lots"], ["withdraw", "100001"],
             ["deposit", "999999999"], ["withdraw"],
             ["deposit", "150%"]]
    for i, args in enumerate(cases):
        out = floor.dispatch("g", "ada", "safe", args,
                             now=1010.0 + i, op_id=f"bad{i}")
        assert not out["ok"], (args, out)
        assert out["reply"].strip()
        assert menu_rows(out)
    unknown = floor.dispatch("g", "ada", "safe", ["dance"],
                             now=1100.0)
    assert "Unknown" in unknown["reply"]
    assert "Personal Vault" in unknown["reply"]
    after = wallet(floor, "ada")
    assert after["pocket"] == before["pocket"]
    assert after["locked"] == before["locked"] == 100_000


def test_floor_bank_half_percent_and_zero_refusal(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 100_001)
    dep = floor.dispatch("g", "ada", "deposit", ["half"],
                         now=1001.0, op_id="bank-dep")
    assert dep["ok"] and dep["result"]["amount"] == 50_000
    assert dep["result"]["vault"] == 50_000
    zero = floor.dispatch("g", "ada", "withdraw", ["0"],
                          now=1002.0, op_id="bank-zero")
    assert not zero["ok"]
    out = floor.dispatch("g", "ada", "withdraw", ["50%"],
                         now=1003.0, op_id="bank-wd")
    assert out["ok"] and out["result"]["amount"] == 25_000


def test_floor_legacy_safe_lazy_folds_exactly_once(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 10_000)
    seed_legacy(floor, "ada", safe=300_000, bank=50_000,
                wallet_amt=10_000)
    first = floor.dispatch("g", "ada", "wallet", [], now=1001.0)
    assert first["result"]["vault"] == 350_000
    assert first["result"]["bank"] == 350_000
    assert first["result"]["safe"] == first["result"]["bank"]
    assert first["result"]["safe_folded"] == 300_000
    assert "folded into your Personal Vault" in first["reply"]
    # Second touch (fresh Floor over the same state) folds
    # nothing again and shows no second notice.
    floor2 = make(tmp_path)
    second = floor2.dispatch("g", "ada", "safe", ["statement"],
                             now=1002.0)
    assert second["result"]["vault"] == 350_000
    assert "folded into" not in second["reply"]
    third = floor2.dispatch("g", "ada", "bank", [], now=1003.0)
    assert third["result"]["vault"] == 350_000
    assert wallet(floor2, "ada")["pocket"] == 10_000


def test_floor_inflation_and_accidental_spend_spare_vault(
        tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    # The duplicate shop surface is gone; buying a safe is a
    # named refusal pointing at the ungated vault.
    assert "safe" not in SHOP
    buy_safe = floor.dispatch("g", "ada", "buy", ["safe"],
                              now=1001.0, op_id="buy-safe")
    assert not buy_safe["ok"]
    assert "Personal Vault" in buy_safe["reply"]
    assert wallet(floor, "ada")["pocket"] == 1_000_000
    floor.dispatch("g", "ada", "safe", ["deposit", "all"],
                   now=1002.0, op_id="lock-all")
    locked = wallet(floor, "ada")["locked"]
    assert locked == 1_000_000
    assert wallet(floor, "ada")["pocket"] == 0
    shop = floor.dispatch("g", "ada", "shop", [], now=1003.0)
    assert shop["ok"] and shop["result"]["inflation"] > 0
    assert "never debit locked" in shop["reply"]
    assert "Personal Vault" in shop["reply"]
    assert "Ìpamọ" not in shop["reply"]
    assert shop["result"]["locked"] == locked
    assert all("safe" not in r["id"]
               for r in menu_rows(shop))
    # Surge-priced buy cannot reach into the vault by accident.
    buy = floor.dispatch("g", "ada", "buy", ["rod"], now=1004.0,
                         op_id="buy-rod")
    assert not buy["ok"] and "never spent for you" in buy["reply"]
    assert wallet(floor, "ada")["locked"] == locked
    floor.dispatch("g", "ada", "safe", ["withdraw", "10000"],
                   now=1005.0, op_id="wd")
    rod = floor.dispatch("g", "ada", "buy", ["rod"], now=1006.0,
                         op_id="buy-rod2")
    assert rod["ok"] and rod["result"]["locked"] == locked - 10_000
    shop2 = floor.dispatch("g", "ada", "shop", [], now=1007.0)
    assert shop2["result"]["locked"] == locked - 10_000


def test_floor_rob_loots_pocket_vault_untouched(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    fund(floor, "bola", 500_000, now=1000.5)
    floor.dispatch("g", "ada", "safe", ["deposit", "800000"],
                   now=1002.0, op_id="ada-lock")
    before = wallet(floor, "ada")
    floor.dispatch("g", "bola", "buy", ["gun"], now=1003.0,
                   op_id="bola-gun")
    rob = floor.dispatch("g", "bola", "rob", ["@ada"],
                         now=1004.0, op_id="rob1")
    assert rob["ok"], rob
    assert rob["result"]["loot"] == before["pocket"] // 10
    assert rob["result"]["vault_taken"] == 0
    assert rob["result"]["locked_untouched"] is True
    assert "Personal Vault" in rob["reply"]
    assert "safecrackers" in rob["reply"]
    after = wallet(floor, "ada")
    assert after["locked"] == before["locked"] == 800_000
    assert after["pocket"] == \
        before["pocket"] - before["pocket"] // 10
    # rob vault without hired safecrackers still cannot crack.
    rob2 = floor.dispatch("g", "bola", "rob", ["@ada", "vault"],
                          now=1100.0, op_id="rob2")
    assert rob2["ok"] and rob2["result"]["vault_taken"] == 0
    assert rob2["result"]["vault"]["attempted"] is False
    assert wallet(floor, "ada")["locked"] == 800_000


def test_floor_safecracker_cracks_vault_disclosed(tmp_path):
    # Hired safecrackers are the one disclosed hostile route
    # into the vault (rob vault), capped per cracker.
    for i in range(30):
        floor = make(tmp_path / f"t{i}")
        fund(floor, "ada", 5_000_000)
        fund(floor, "bola", 50_000_000, now=1000.5)
        seed_legacy(floor, "ada", safe=4_000_000, bank=0,
                    wallet_amt=1_000_000)
        floor.dispatch("g", "bola", "buy", ["gun"], now=1001.0,
                       op_id="gun")
        floor.dispatch("g", "bola", "hire", ["safecracker", "15"],
                       now=1002.0, op_id="hire")
        rob = floor.dispatch("g", "bola", "rob",
                             ["@ada", "vault"], now=1003.0 + i,
                             op_id="rob")
        if rob["result"].get("vault_taken"):
            break
    taken = rob["result"]["vault_taken"]
    assert taken > 0, rob
    assert taken <= 15 * 100_000
    assert "safecracker vault crack" in rob["reply"]
    assert "Personal Vault" in rob["reply"]
    # Legacy safe folded before the crack: 4m vault - taken.
    assert wallet(floor, "ada")["locked"] == 4_000_000 - taken
    assert wallet(floor, "ada")["safe"] == \
        wallet(floor, "ada")["bank"]


def test_floor_clash_and_hack_cannot_downgrade_vault(tmp_path):
    # Clash ordinary loot and hack are pocket-only even when
    # the vault holds folded legacy safe money; only the
    # disclosed safecracker crack can touch it.
    clash = hack = None
    for i in range(40):
        floor = make(tmp_path / f"c{i}")
        fund(floor, "atk", 100_000_000)
        fund(floor, "def", 20_000_000, now=1000.5)
        seed_legacy(floor, "def", safe=9_000_000, bank=1_000_000,
                    wallet_amt=400_000)
        floor.dispatch("g", "atk", "hire", ["pmc", "30"],
                       now=1001.0, op_id="pmc")
        floor.dispatch("g", "atk", "hire", ["militant", "50"],
                       now=1002.0, op_id="mil")
        out = floor.dispatch("g", "atk", "clash", ["@def"],
                             now=1003.0 + i, op_id="clash")
        if out["ok"] and out["result"].get("won"):
            clash = (floor, out)
            break
    assert clash, "no winning clash in 40 seeded attempts"
    floor, out = clash
    assert out["result"]["loot"] <= 400_000 // 4
    assert out["result"]["safecrack"]["vault_protected"] is True
    assert "Personal Vault untouched" in out["reply"]
    assert wallet(floor, "def")["locked"] == 10_000_000

    for i in range(40):
        floor = make(tmp_path / f"h{i}")
        fund(floor, "atk", 1_000_000)
        fund(floor, "def", 20_000_000, now=1000.5)
        seed_legacy(floor, "def", safe=9_000_000, bank=1_000_000,
                    wallet_amt=400_000)
        out = floor.dispatch("g", "atk", "hack", ["@def"],
                             now=1003.0 + i, op_id="hack")
        if out["ok"] and out["result"].get("won"):
            hack = (floor, out)
            break
    assert hack, "no winning hack in 40 seeded attempts"
    floor, out = hack
    assert out["result"]["loot"] == 400_000 // 20
    assert out["result"]["vault_untouched"] is True
    assert "Personal Vault protected" in out["reply"]
    after = wallet(floor, "def")
    assert after["locked"] == 10_000_000
    assert after["pocket"] == 400_000 - 20_000


def test_floor_vault_deposit_blacklist_covers_safe_alias(tmp_path):
    import json
    floor = make(tmp_path)
    fund(floor, "ada", 100_000)
    path = floor._path("g")
    data = json.loads(path.read_text("utf-8"))
    data["players"]["ada"]["deposit_blacklist_until"] = 9999.0
    path.write_text(json.dumps(data), "utf-8")
    for cmd, args in (("deposit", ["1000"]),
                      ("safe", ["deposit", "1000"]),
                      ("vault", ["deposit", "all"])):
        out = floor.dispatch("g", "ada", cmd, args, now=1001.0,
                             op_id=f"bl-{cmd}")
        assert not out["ok"], out
        assert "blacklist" in out["reply"].lower()
    assert wallet(floor, "ada")["pocket"] == 100_000
    assert wallet(floor, "ada")["locked"] == 0
    # Withdraw/statement are not deposit-blocked.
    stmt = floor.dispatch("g", "ada", "safe", [], now=1002.0)
    assert stmt["ok"] and "blacklist" not in stmt["reply"]


def test_floor_clash_safecracker_cracks_vault_only_route(tmp_path):
    cracked = None
    for i in range(40):
        floor = make(tmp_path / f"s{i}")
        fund(floor, "atk", 200_000_000)
        fund(floor, "def", 20_000_000, now=1000.5)
        seed_legacy(floor, "def", safe=9_000_000, bank=1_000_000,
                    wallet_amt=400_000)
        floor.dispatch("g", "atk", "hire", ["pmc", "30"],
                       now=1001.0, op_id="pmc")
        floor.dispatch("g", "atk", "hire", ["safecracker", "15"],
                       now=1002.0, op_id="sc")
        out = floor.dispatch("g", "atk", "clash", ["@def"],
                             now=1003.0 + i, op_id="clash")
        if out["ok"] and out["result"].get("won") and \
                out["result"]["safecrack"].get("cracked"):
            cracked = (floor, out)
            break
    assert cracked, "no cracked clash in 40 seeded attempts"
    floor, out = cracked
    taken = out["result"]["safecrack"]["taken"]
    assert taken > 0
    assert "safecracker cracked Personal Vault" in out["reply"]
    # Pocket loot (<=100k) plus exactly the crack from vault.
    assert wallet(floor, "def")["locked"] == 10_000_000 - taken
    assert out["result"]["loot"] <= 100_000 + taken
