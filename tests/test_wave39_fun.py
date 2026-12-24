"""Wave 39 arena/design: living day composed, claim exactly
once with persistent ledger, journey shortest-route proof,
poster contrast arithmetic; 61 primaries everywhere."""
import json
from datetime import date

import pytest

from nomorals.arena.binding import ARENA_KINDS
from nomorals.arena.commands import ALL_INTENTS, HANDLERS, \
    catalog_entries, dispatch
from nomorals.arena.today import (ClaimLedger, contrast_ratio,
                                  generate_journey,
                                  living_day_packet, poster_packet)
from nomorals.social.chat import control, wa_routes

DAY = date(2026, 12, 24)
NEW = ("arena_today", "arena_claim", "arena_journey",
       "arena_poster")


def test_living_day_deterministic_and_tenant_sealed():
    a = living_day_packet("t1", day=DAY, member="m1")
    b = living_day_packet("t1", day=DAY, member="m2")
    assert a["fingerprint"] == b["fingerprint"]
    assert a["plain"] == a["plain_twin"] and a["alt_text"]
    assert a["buttons"] and a["design_ok"]
    assert 0 < a["claim_spec"]["coins"] <= 250
    assert a["claim_spec"]["moves_money_here"] is False
    other = living_day_packet("t2", day=DAY)
    assert other["fingerprint"] != a["fingerprint"]


def test_claim_exactly_once_and_persistent(tmp_path):
    path = tmp_path / "claims.json"
    ledger = ClaimLedger(path)
    first = ledger.claim("t1", "m1", day=DAY)
    assert first["ok"] and not first["replayed"]
    assert first["persistent"] is True
    again = ledger.claim("t1", "m1", day=DAY)
    assert again["replayed"]
    assert again["claim"]["coins"] == first["claim"]["coins"]
    # restart: same ledger file replays, never double-pays
    reopened = ClaimLedger(path)
    replay = reopened.claim("t1", "m1", day=DAY)
    assert replay["replayed"]
    # tenant isolation + history
    assert reopened.member_history("t2", "m1")["claims"] == []
    hist = reopened.member_history("t1", "m1")
    assert hist["total_coins"] == first["claim"]["coins"]
    assert not ledger.claim("t1", "", day=DAY)["ok"]


def test_claim_ledger_corrupt_refuses_not_resets(tmp_path):
    path = tmp_path / "claims.json"
    path.write_text("{torn", encoding="utf-8")
    with pytest.raises(ValueError, match="refusing to reset"):
        ClaimLedger(path)
    path.write_text(json.dumps({"nope": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown shape"):
        ClaimLedger(path)


def test_journey_shortest_proof():
    journey = generate_journey("t1", day=DAY, stops=3)
    assert journey["all_legs_shortest"]
    assert len(journey["stops"]) == 3
    assert journey["total_minutes"] == sum(
        leg["minutes"] for leg in journey["legs"])
    assert journey["legs"][0]["path"][0] == "d0"
    assert journey["legs"][-1]["path"][-1] == "d0"
    again = generate_journey("t1", day=DAY, stops=3)
    assert again["fingerprint"] == journey["fingerprint"]
    assert generate_journey("t1", day=DAY, stops=99)["stops"]


def test_poster_contrast_arithmetic():
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    assert contrast_ratio("#ffffff", "#ffffff") == 1.0
    poster = poster_packet("t1", text="Finale Night", day=DAY)
    assert poster["plain_twin"] == "Finale Night"
    assert poster["alt_text"] and poster["buttons"]
    for pair in poster["contrast"]:
        assert pair["ratio"] == contrast_ratio(
            pair["fg"], pair["bg"])
        assert pair["aa_pass"] == (pair["ratio"] >= pair["aa_min"])
    assert poster["contrast_ok"] == all(
        p["aa_pass"] for p in poster["contrast"])


def test_61_primaries_everywhere(tmp_path):
    entries = catalog_entries()
    assert len(entries) == 61 == len(ALL_INTENTS) == len(HANDLERS)
    for name in NEW:
        assert name in HANDLERS
        assert name in control.ARENA_COMMANDS
        assert name in wa_routes.ARENA_WA_COMMANDS
        assert name in ARENA_KINDS
        assert name in control.PUBLIC_COMMANDS

    class FakeArena:
        data_dir = tmp_path

    arena = FakeArena()
    for name, argv in [("arena_today", []),
                       ("arena_claim", []),
                       ("arena_claim", []),   # replay
                       ("arena_journey", ["2"]),
                       ("arena_journey", ["9"]),
                       ("arena_poster", ["Finale"])]:
        out = dispatch(arena, "tenant1", "member1", name, argv)
        if argv == ["9"]:
            assert not out["ok"]
            assert out["result"]["reason"] == "bad_stops"
        else:
            assert out["ok"], (name, out)
            assert out["reply"]
    # claim persisted under the arena data dir
    assert (tmp_path / "claim_ledger.json").exists()
