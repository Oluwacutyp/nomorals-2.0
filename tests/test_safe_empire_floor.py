"""Safe benchmark slice B: Ìpamọ Safe (locked) vs Àpò Purse
(pocket) across Empire + Septorch floor.

Locked money moves only by the owner's deposit/withdraw
``amount|all|half|percent`` (exactly-once), ordinary rob /
inflation surges / accidental pocket spend cannot touch it,
and the floor's safecracker counterplay is disclosed in the
statement + shop blurb instead of a false immunity claim.
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena.empire import (
    EmpireError, EmpireWorld, catalog_entries, control_entries,
    resolve_safe_amount)
from nomorals.arena.septorch_floor import (
    SHOP, Floor, parse_floor_text)

DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
NIGHT = datetime(2026, 1, 5, 23, tzinfo=timezone.utc).timestamp()
T = "whatsapp:safe-b"
PRICES = {"BTC": 49414.0, "ETH": 1579.43}


# ── Empire ────────────────────────────────────────────────────

def test_empire_amount_specs():
    assert resolve_safe_amount("all", 101) == 101
    assert resolve_safe_amount("half", 101) == 50
    assert resolve_safe_amount("25%", 101) == 25
    assert resolve_safe_amount("25 percent", 101) == 25
    assert resolve_safe_amount(7, 101) == 7
    assert resolve_safe_amount("lots", 101) is None
    assert resolve_safe_amount("150%", 101) is None
    assert resolve_safe_amount(True, 101) is None


def test_empire_deposit_withdraw_all_half_percent_once():
    w = EmpireWorld()
    w.grant(T, "ada", 200_000, op_id="g1", now=DAY)
    d = w.deposit(T, "ada", "half", to="safe", op_id="d1",
                  now=DAY)
    assert d["ok"] and d["amount"] == 100_000
    assert d["pocket"] == 100_000 and d["locked"] == 100_000
    assert "Ìpamọ Safe" in d["reply"]
    assert "Àpò Purse" in d["reply"]
    assert "cannot touch locked" in d["reply"]
    assert w.audit_conservation()["ok"]

    out = w.safe_withdraw(T, "ada", "25%", op_id="w1", now=DAY)
    assert out["ok"] and out["withdrawn"] == 25_000
    assert out["pocket"] == 125_000 and out["locked"] == 75_000
    # Exactly-once: replayed tap returns receipt, moves nothing.
    dup = w.safe_withdraw(T, "ada", "25%", op_id="w1", now=DAY)
    assert dup["duplicate"] is True
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 125_000 and bal["locked"] == 75_000
    assert w.audit_conservation()["ok"]

    stmt = w.safe_statement(T, "ada")
    assert stmt["ok"] and stmt["pocket"] == 125_000
    assert stmt["locked"] == 75_000 and stmt["bank"] == 0
    assert "safecracker" not in stmt["reply"].lower() or \
        "disclosed" in stmt["reply"].lower()
    labels = [r["title"] for r in stmt["whatsapp"]["rows"]]
    assert labels == ["Deposit All", "Deposit Half",
                      "Withdraw All", "Withdraw Half",
                      "Statement"]
    assert stmt["action_args"]["empire_safe_withdraw_all"] == \
        ["withdraw", "all"]

    rest = w.dispatch(T, "ada", "empire_safe_withdraw_all",
                      op_id="w2", now=DAY)
    assert rest["ok"] and rest["locked"] == 0
    assert rest["pocket"] == 200_000
    assert w.audit_conservation()["ok"]


def test_empire_safe_refusals_move_nothing():
    w = EmpireWorld()
    w.grant(T, "ada", 50_000, op_id="g1", now=DAY)
    w.deposit(T, "ada", 20_000, to="safe", op_id="d1", now=DAY)
    for bad in (0, "0", -5, "lots", "150%"):
        with pytest.raises(EmpireError):
            w.safe_withdraw(T, "ada", bad, op_id=f"bad{bad}",
                            now=DAY)
        with pytest.raises(EmpireError):
            w.deposit(T, "ada", bad, to="safe",
                      op_id=f"baddep{bad}", now=DAY)
    over = w.safe_withdraw(T, "ada", 20_001, op_id="over",
                           now=DAY)
    assert not over["ok"] and over["shortfall"] == 1
    unknown = w.dispatch(T, "ada", "safe",
                         {"args": ["dance", "all"]}, now=DAY)
    assert not unknown["ok"] and "Unknown" in unknown["reply"]
    assert "amount|all|half|percent" in unknown["reply"]
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 30_000 and bal["locked"] == 20_000
    assert w.audit_conservation()["ok"]


def test_empire_deposit_all_respects_safe_cap():
    w = EmpireWorld()
    w.grant(T, "ada", 5_000_000, op_id="g1", now=DAY)
    capped = w.deposit(T, "ada", "all", to="safe", op_id="d1",
                       now=DAY)
    assert not capped["ok"] and capped["cap"] == 1_000_000
    assert capped["pocket"] == 5_000_000
    assert capped["locked"] == 0
    assert w.audit_conservation()["ok"]


def test_empire_rob_loots_pocket_locked_untouched():
    for i in range(50):
        w = EmpireWorld()
        w.grant(T, "ada", 100_000, op_id="g1", now=DAY)
        w.grant(T, "bola", 10_000, op_id="g2", now=DAY)
        w.deposit(T, "ada", 60_000, to="safe", op_id="d1",
                  now=DAY)
        r = w.rob(T, "bola", "ada", op_id=f"rob{i}", now=NIGHT)
        if r["ok"]:
            break
    assert r["ok"], r
    assert r["loot"] == 10_000  # quarter of the 40k pocket
    bal = w.balance(T, "ada")
    assert bal["pocket"] == 30_000 and bal["locked"] == 60_000
    assert w.audit_conservation()["ok"]


def test_empire_catalog_args_text_amount_all():
    assert len(catalog_entries()) == len(control_entries()) == 19
    by_cmd = {e["command"]: e for e in catalog_entries()}
    assert "amount|all|half|percent" in \
        by_cmd["arena_empire_deposit"]["usage"]
    safe = by_cmd["arena_empire_safe"]
    assert "withdraw" in safe["usage"]
    assert "amount|all|half|percent" in safe["usage"]
    assert "Ìpamọ" in safe["usage"] and "Àpò" in safe["usage"]
    ctl = {e["command"]: e for e in control_entries()}
    assert "amount|all" in \
        ctl["arena_empire_safe"]["help"]["usage"]


# ── Septorch floor ────────────────────────────────────────────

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


def test_floor_safe_statement_deposit_withdraw_specs(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    # No safe yet: named refusal, still tappable.
    early = floor.dispatch("g", "ada", "safe", [], now=1001.0)
    assert not early["ok"] and "Ìpamọ Safe" in early["reply"]
    assert menu_rows(early)
    bought = floor.dispatch("g", "ada", "buy", ["safe"],
                            now=1002.0, op_id="buy-safe")
    assert bought["ok"] and "Ìpamọ Safe" in bought["reply"]
    pocket = wallet(floor, "ada")["pocket"]

    dep = floor.dispatch("g", "ada", "safe", ["deposit", "half"],
                         now=1003.0, op_id="dep-half")
    assert dep["ok"], dep
    assert dep["result"]["locked"] == pocket // 2
    assert dep["result"]["pocket"] == pocket - pocket // 2
    assert "Àpò Purse pocket" in dep["reply"]
    assert "Locked in Ìpamọ Safe" in dep["reply"]
    # Honest protection: safecracker counterplay disclosed.
    assert "safecracker" in dep["reply"].lower()
    assert "cannot touch locked" in dep["reply"]
    rows = menu_rows(dep)
    assert [r["title"] for r in rows] == [
        "Deposit All", "Deposit Half", "Withdraw All",
        "Withdraw Half", "Statement"]
    assert [r["id"] for r in rows] == [
        "floor:safe:deposit:all", "floor:safe:deposit:half",
        "floor:safe:withdraw:all", "floor:safe:withdraw:half",
        "floor:safe:statement"]
    assert dep["menu"]["telegram"]["inline_keyboard"]
    assert dep["menu"]["numbered"][0] == "1. Deposit All"

    locked = dep["result"]["locked"]
    out = floor.dispatch("g", "ada", "safe",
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

    # Button tap id dispatches into the same verb.
    tap = floor.dispatch("g", "ada", "floor:safe:withdraw:all",
                         [], now=1006.0, op_id="tap-wd-all")
    assert tap["ok"] and tap["result"]["locked"] == 0
    assert parse_floor_text("floor:safe:deposit:all") == \
        ("safe", ["deposit", "all"])
    stmt = floor.dispatch("g", "ada", "safe", ["statement"],
                          now=1007.0)
    assert stmt["ok"] and "statement" in stmt["reply"]


def test_floor_safe_unknown_zero_negative_overdraw(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 500_000)
    floor.dispatch("g", "ada", "buy", ["safe"], now=1001.0,
                   op_id="buy-safe")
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
    after = wallet(floor, "ada")
    assert after["pocket"] == before["pocket"]
    assert after["locked"] == before["locked"] == 100_000


def test_floor_bank_half_percent_and_zero_refusal(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 100_001)
    dep = floor.dispatch("g", "ada", "deposit", ["half"],
                         now=1001.0, op_id="bank-dep")
    assert dep["ok"] and dep["result"]["amount"] == 50_000
    zero = floor.dispatch("g", "ada", "withdraw", ["0"],
                          now=1002.0, op_id="bank-zero")
    assert not zero["ok"]
    out = floor.dispatch("g", "ada", "withdraw", ["50%"],
                         now=1003.0, op_id="bank-wd")
    assert out["ok"] and out["result"]["amount"] == 25_000


def test_floor_inflation_and_accidental_spend_spare_locked(
        tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    floor.dispatch("g", "ada", "buy", ["safe"], now=1001.0,
                   op_id="buy-safe")
    floor.dispatch("g", "ada", "safe", ["deposit", "all"],
                   now=1002.0, op_id="lock-all")
    locked = wallet(floor, "ada")["locked"]
    assert locked > 0 and wallet(floor, "ada")["pocket"] == 0
    shop = floor.dispatch("g", "ada", "shop", [], now=1003.0)
    assert shop["ok"] and shop["result"]["inflation"] > 0
    assert "never debit locked" in shop["reply"]
    assert shop["result"]["locked"] == locked
    # Surge-priced buy cannot reach into the safe by accident.
    buy = floor.dispatch("g", "ada", "buy", ["rod"], now=1004.0,
                         op_id="buy-rod")
    assert not buy["ok"] and "never spent for you" in buy["reply"]
    assert wallet(floor, "ada")["locked"] == locked
    # Even a successful pocket spend leaves locked untouched,
    # and the demand it creates only raises prices.
    floor.dispatch("g", "ada", "safe", ["withdraw", "10000"],
                   now=1005.0, op_id="wd")
    rod = floor.dispatch("g", "ada", "buy", ["rod"], now=1006.0,
                         op_id="buy-rod2")
    assert rod["ok"] and rod["result"]["locked"] == locked - 10_000
    shop2 = floor.dispatch("g", "ada", "shop", [], now=1007.0)
    assert shop2["result"]["locked"] == locked - 10_000
    # Shop blurb discloses safecrackers; no absolute claim.
    blurb = SHOP["safe"]["blurb"]
    assert "Safecrackers" in blurb
    assert "Safe from rob + inflation" not in blurb
    assert SHOP["safe"]["name"] == "Ìpamọ Safe"


def test_floor_rob_loots_pocket_locked_untouched(tmp_path):
    floor = make(tmp_path)
    fund(floor, "ada", 1_000_000)
    fund(floor, "bola", 500_000, now=1000.5)
    floor.dispatch("g", "ada", "buy", ["safe"], now=1001.0,
                   op_id="ada-safe")
    floor.dispatch("g", "ada", "safe", ["deposit", "800000"],
                   now=1002.0, op_id="ada-lock")
    before = wallet(floor, "ada")
    floor.dispatch("g", "bola", "buy", ["gun"], now=1003.0,
                   op_id="bola-gun")
    rob = floor.dispatch("g", "bola", "rob", ["@ada"],
                         now=1004.0, op_id="rob1")
    assert rob["ok"], rob
    assert rob["result"]["loot"] == before["pocket"] // 10
    assert rob["result"]["safe_taken"] == 0
    assert rob["result"]["locked_untouched"] is True
    assert "locked untouched" in rob["reply"]
    after = wallet(floor, "ada")
    assert after["locked"] == before["locked"] == 800_000
    assert after["pocket"] == \
        before["pocket"] - before["pocket"] // 10
