"""Wave 282 living-economy doors: aggregated net worth
across land/vaults/empire (plots, safe/offshore, till,
garage upkeep, tax due), deep doors, named unavailable,
member-mismatch fail-closed, hub wiring.

Fake legs only; isolated tmp dirs; synthetic members.
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena import DEEP_DOORS
from nomorals.arena.binding import classify_arena_verb
from nomorals.arena.commands import dispatch, parse_command_text
from nomorals.arena.departments import DepartmentHub
from nomorals.arena.engine import Arena
from nomorals.arena.treasury_card import (
    TreasuryCardError, aggregate_snapshot)

T = "whatsapp:arena-a"
DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def fund(arena, amount=200000):
    arena.economy.verify_member(T, "alice")
    assert arena.economy.award(
        T, "alice", amount, "test fund", ref="test",
        now=DAY, op_id="fund-1") is not None


def test_hub_aggregates_all_departments(arena):
    fund(arena)
    hub = DepartmentHub(arena)
    out = hub.treasury_card(T, "alice", now=DAY,
                            display_name="Alice")
    snap = out["treasury_card"]["snapshot"]
    ids = {s["id"] for s in snap["sections"]}
    # Canonical empire: bank counted once in bank_vault,
    # no empire_vault section beside it.
    assert {"wallet_clean", "bank_vault", "markets",
            "land_plots", "vault_offshore",
            "empire_pending", "garage"} <= ids
    assert "empire_vault" not in ids
    assert snap["net_worth"] == 200000
    assert snap["complete"] is True
    assert snap["unavailable"] == []
    assert snap["net_worth"] == snap["assets"] \
        - snap["liabilities"]
    for needle in ("Real estate (land plots)", "Bank vault",
                   "Offshore vaults", "Business till",
                   "Luxury garage", "Net worth"):
        assert needle in out["reply_text"], needle


def test_wallet_command_aggregates_when_hub_bound(arena):
    fund(arena)
    DepartmentHub(arena)  # binds readers onto the arena
    out = dispatch(arena, T, "alice", "arena_wallet", (),
                   now=DAY, op_id="w1")
    snap = out["result"]["treasury_card"]["snapshot"]
    assert snap["complete"] is True
    assert "Luxury garage" in out["reply"]


def test_unbound_departments_named_not_zeroed(arena):
    fund(arena)
    out = arena.treasury_packet(T, "alice", now=DAY)
    snap = out["treasury_card"]["snapshot"]
    assert snap["complete"] is False
    assert {u["section"] for u in snap["unavailable"]} == {
        "land", "vaults", "empire"}
    assert "partial" in out["reply_text"]
    assert "unavailable" in out["reply_text"]


def test_tax_due_and_garage_subtract_and_show(arena):
    fund(arena)
    core = arena.wallet(T, "alice", now=DAY)["treasury"]
    snap = aggregate_snapshot(T, "alice", core=core, readers={
        "land": lambda t, m: {"member": m, "count": 2,
                              "total_valuation": 10000,
                              "rent_due_gross": 300,
                              "rent_per_day_est": 120},
        "vaults": lambda t, m: {"member": m, "safe": 4000,
                                "offshore": {"aurora": 1000},
                                "offshore_total": 1000,
                                "yield_owed": 25},
        "empire": lambda t, m: {"pending": 2000, "safe": 500,
                                "tax_due": 700, "diamonds": 3,
                                "garage_value": 25000,
                                "garage_upkeep_per_day": 25,
                                "garage_detail": "Keke lvl 0"},
    })
    assert snap["complete"] is True
    assert snap["liabilities"] == 700
    assert snap["facts"]["tax_due"] == 700
    assert snap["facts"]["garage_upkeep_per_day"] == 25
    expected = core["net_worth"] + 10000 + 1000 \
        + 2000 + 500 + 25000 - 700
    assert snap["net_worth"] == expected


def test_reader_failure_and_member_mismatch_named(arena):
    fund(arena)
    core = arena.wallet(T, "alice", now=DAY)["treasury"]

    def boom(t, m):
        raise RuntimeError("store corrupt: plots")

    snap = aggregate_snapshot(T, "alice", core=core, readers={
        "land": boom,
        "vaults": lambda t, m: {"member": "mallory",
                                "safe": 999999,
                                "offshore_total": 0},
        "empire": None,
    })
    assert snap["complete"] is False
    reasons = {u["section"]: u["reason"]
               for u in snap["unavailable"]}
    assert reasons["land"] == "RuntimeError"
    assert reasons["vaults"] == "member_mismatch"
    assert reasons["empire"] == "reader_not_bound"
    assert snap["net_worth"] == core["net_worth"]


def test_cross_tenant_core_refused(arena):
    fund(arena)
    core = arena.wallet(T, "alice", now=DAY)["treasury"]
    with pytest.raises(TreasuryCardError, match="another tenant"):
        aggregate_snapshot("telegram:arena-b", "alice",
                           core=core, readers={})


def test_deep_doors_resolve_plain_words():
    for door in DEEP_DOORS:
        assert parse_command_text(door["plain"]) is not None \
            or classify_arena_verb(
                door["plain"].replace(" ", "_")) is not None, door
        assert door["command"].startswith("arena_")


def test_empire_treasury_read_garage(arena):
    fund(arena)
    hub = DepartmentHub(arena)
    read = hub.empire.treasury_read(T, "alice")
    assert read["garage_value"] == 0
    assert "no vehicle" in read["garage_detail"]
    assert read["tax_due"] == 0
