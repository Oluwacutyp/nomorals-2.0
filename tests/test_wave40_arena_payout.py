"""Wave 40 arena: claim payout binding into the canonical
economy, exactly once across both ledgers and restarts."""
from datetime import date
from types import SimpleNamespace

from nomorals.arena.commands import dispatch
from nomorals.arena.tick_hooks import EconomyBinding, claim_and_pay
from nomorals.arena.today import ClaimLedger
from nomorals.community.group_economy import GroupEconomy

DAY = date(2026, 12, 24)


def _arena(tmp_path):
    economy = GroupEconomy(tmp_path / "economy")
    return SimpleNamespace(economy=economy, data_dir=tmp_path)


def test_claim_pays_wallet_exactly_once(tmp_path):
    arena = _arena(tmp_path)
    ledger = ClaimLedger(tmp_path / "claim_ledger.json")
    first = claim_and_pay(arena, ledger, "t1", "m1", day=DAY)
    assert first["ok"] and first["payout_status"] == "paid"
    coins = first["claim"]["coins"]
    assert first["balance"] == coins
    assert arena.economy.balance("t1", "m1") == coins
    # redelivery: replay, balance unmoved
    again = claim_and_pay(arena, ledger, "t1", "m1", day=DAY)
    assert again["replayed"] and again["payout_status"] == "paid"
    assert arena.economy.balance("t1", "m1") == coins
    hist = ledger.member_history("t1", "m1")
    assert hist["paid_coins"] == coins
    assert hist["pending_coins"] == 0
    assert ledger.pending_payouts("t1") == []


def test_crash_between_ledgers_replays_same_op(tmp_path):
    """Award landed, mark didn't: retry gets the receipt."""
    arena = _arena(tmp_path)
    ledger = ClaimLedger(tmp_path / "claim_ledger.json")
    reserved = ledger.claim("t1", "m1", day=DAY)
    claim = reserved["claim"]
    assert claim["payout_status"] == "pending"
    payout = EconomyBinding(arena.economy).pay_claim(claim)
    assert payout["ok"]
    # crash here: no mark_payout. Restart both ledgers.
    ledger2 = ClaimLedger(tmp_path / "claim_ledger.json")
    arena2 = SimpleNamespace(
        economy=GroupEconomy(tmp_path / "economy"),
        data_dir=tmp_path)
    result = claim_and_pay(arena2, ledger2, "t1", "m1", day=DAY)
    assert result["replayed"]
    assert result["payout_status"] == "paid"
    assert arena2.economy.balance("t1", "m1") == claim["coins"]


def test_earn_cap_pending_never_lost(tmp_path):
    arena = _arena(tmp_path)
    arena.economy.set_limit("t1", "earn_daily", 1)
    ledger = ClaimLedger(tmp_path / "claim_ledger.json")
    result = claim_and_pay(arena, ledger, "t1", "m1", day=DAY)
    if result["claim"]["coins"] > 1:
        assert result["payout_status"] == "pending"
        assert arena.economy.balance("t1", "m1") == 0
        assert len(ledger.pending_payouts("t1")) == 1
        # cap lifted: retry pays the same reserved claim once
        arena.economy.set_limit("t1", "earn_daily", None)
        retry = claim_and_pay(arena, ledger, "t1", "m1", day=DAY)
        assert retry["payout_status"] == "paid"
        assert arena.economy.balance("t1", "m1") == \
            result["claim"]["coins"]


def test_dispatch_arena_claim_pays(tmp_path):
    arena = _arena(tmp_path)
    import datetime as _dt
    now = _dt.datetime(2026, 12, 24, tzinfo=_dt.timezone.utc) \
        .timestamp()
    out = dispatch(arena, "t1", "m1", "arena_claim", [], now=now)
    assert out["ok"], out
    assert out["result"]["payout_status"] == "paid"
    assert "Paid into your wallet" in out["reply"]
    again = dispatch(arena, "t1", "m1", "arena_claim", [], now=now)
    assert again["result"]["replayed"]
    assert arena.economy.balance("t1", "m1") == \
        out["result"]["claim"]["coins"]


def test_unbound_arena_says_so(tmp_path):
    ledger = ClaimLedger(tmp_path / "claim_ledger.json")
    result = claim_and_pay(SimpleNamespace(), ledger, "t1", "m1",
                           day=DAY)
    assert result["ok"] and result["payout_status"] == "unbound"
