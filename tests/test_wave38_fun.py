"""Wave 38 arena/design: festival month, chronicle, world map,
design audit; primaries dispatched everywhere (61 after wave-39)."""
from datetime import date

from nomorals.arena.commands import (ALL_INTENTS, HANDLERS,
                                     catalog_entries, dispatch)
from nomorals.arena.festival import (design_audit,
                                     generate_festival_month,
                                     generate_world_map,
                                     world_chronicle)
from nomorals.arena.fun import MAX_REWARD_COINS
from nomorals.social.chat import control, wa_routes
from nomorals.social.chat.parity import ARENA_KINDS

NEW = ("arena_festival", "arena_chronicle", "arena_world_map",
       "arena_design_audit")


def test_festival_month_shape_caps_determinism():
    fest = generate_festival_month("t1", year=2026, month=12)
    assert fest["day_count"] == 31
    assert fest["days"][0]["beat"] == "opener"
    assert fest["days"][-1]["beat"] == "finale"
    assert fest["rest_days"] >= 4
    assert fest["comeback_doors"] >= 4
    beats = [d["beat"] for d in fest["days"]]
    assert "boss" in beats
    assert all(a != b for a, b in zip(beats, beats[1:]))
    assert all(d["reward_coins"] <= MAX_REWARD_COINS
               for d in fest["days"])
    assert fest["pool_coins"] <= fest["pool_cap"]
    assert fest["plain_twin"] and fest["alt_text"]
    assert fest["buttons"]
    again = generate_festival_month("t1", year=2026, month=12)
    assert again["fingerprint"] == fest["fingerprint"]
    assert again["days"] == fest["days"]
    other = generate_festival_month("t2", year=2026, month=12)
    assert other["fingerprint"] != fest["fingerprint"]
    feb = generate_festival_month("t1", year=2027, month=2)
    assert feb["day_count"] == 28 and feb["rest_days"] >= 3


def test_chronicle_roles_not_people_deterministic():
    chron = world_chronicle("t1", count=8)
    assert chron["entry_count"] == 8
    assert all(e["role"].startswith("the ")
               for e in chron["entries"])
    years = [e["era_year"] for e in chron["entries"]]
    assert years == sorted(years)
    assert world_chronicle("t1")["entries"] == chron["entries"]
    assert world_chronicle("t2")["fingerprint"] \
        != chron["fingerprint"]


def test_world_map_connected_proof():
    world = generate_world_map("t1", districts=10)
    assert world["connected"] is True
    assert len(world["hops_from_home"]) == 10
    assert world["hops_from_home"]["d0"] == 0
    ids = {d["id"] for d in world["districts"]}
    for route in world["routes"]:
        assert route["from"] in ids and route["to"] in ids
        assert route["minutes"] > 0
    assert generate_world_map("t1", districts=10)["districts"] \
        == world["districts"]


def test_design_audit_scores_by_law():
    audit = design_audit("t1", text="The Arena",
                         day=date(2026, 12, 23))
    assert audit["ok"] and audit["score"] == 100
    assert audit["findings"] == []
    assert all(audit["checks"].values())
    stale = design_audit(
        "t1", day=date(2026, 12, 23),
        seen_fingerprints=[
            generate_festival_month(
                "t1", year=2026, month=12)["fingerprint"]])
    assert not stale["ok"]
    assert "check failed: novel" in stale["findings"]


def test_primaries_everywhere():
    entries = catalog_entries()
    assert len(entries) == 61 == len(ALL_INTENTS) == len(HANDLERS)  # +4 wave-39
    for name in NEW:
        assert name in HANDLERS
        assert name in control.ARENA_COMMANDS
        assert name in wa_routes.ARENA_WA_COMMANDS
        assert name in ARENA_KINDS
        assert name in control.PUBLIC_COMMANDS
    for name, argv in [("arena_festival", []),
                       ("arena_festival", ["13"]),
                       ("arena_chronicle", []),
                       ("arena_world_map", []),
                       ("arena_design_audit", ["Arena"])]:
        out = dispatch(None, "tenant1", "member1", name, argv)
        if argv == ["13"]:
            assert not out["ok"]
            assert out["result"]["reason"] == "bad_month"
        else:
            assert out["ok"], (name, out)
            assert out["reply"]
    # tenant isolation: different tenants, different worlds
    a = dispatch(None, "t1", "m", "arena_festival", [])
    b = dispatch(None, "t2", "m", "arena_festival", [])
    assert a["result"]["festival"]["fingerprint"] \
        != b["result"]["festival"]["fingerprint"]
