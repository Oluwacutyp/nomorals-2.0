"""Wave-118 travel_query composition over fake runner."""
from nomorals.tools.travel import format_travel_query, travel_query


def _run(tail):
    return {
        "": "travel status\nwatchers 1",
        "visa NG GH NG": "NG -> GH: visa_free\ndocuments: passport",
        "visa ZZ YY ZZ": "ZZ -> YY: unknown",
        "airports LOS": "LOS: NG",
        "airports XXX": "'XXX': unknown — the airport table does not know it, never guessed.",
        "watches": "\n".join(f"watch {i}" for i in range(12)),
        "trip list": "trip a\ntrip b",
        "watch add LOS LHR 2027-01-15": "watching LOS->LHR",
    }.get(tail, f"ran {tail}")

def test_status_home_no_store():
    for a in ("status", "home"):
        out = travel_query(a)
        assert out["ok"] and "visa" in out["actions"]
    assert "Travel:" in format_travel_query(travel_query("status"))

def test_visa_and_airport():
    out = travel_query("visa", origin="ng", destination="gh",
                       passport="ng", runner=_run)
    assert out["ok"] and "visa_free" in out["text"]
    out = travel_query("airport", code="los", runner=_run)
    assert out["ok"] and "LOS: NG" in format_travel_query(out)

def test_unknown_not_found():
    out = travel_query("visa", origin="ZZ", destination="YY",
                       passport="ZZ", runner=_run)
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = travel_query("airport", code="XXX", runner=_run)
    assert not out["ok"] and out["error_kind"] == "not_found"

def test_lines_paged():
    out = travel_query("watches", limit=5, offset=5, runner=_run)
    page = out["lines"]
    assert page["rows"] == [f"watch {i}" for i in range(5, 10)]
    assert (page["count"], page["total"], page["has_more"]) == (5, 12, True)

def test_watch_mutation_delegates():
    out = travel_query("watch", origin="LOS", destination="LHR",
                       date="2027-01-15", runner=_run)
    assert out["ok"] and "watching" in out["text"]

def test_bad_input_before_organ():
    def boom(tail): raise AssertionError("organ touched")
    for kw in ({"action": "nope"}, {"action": "visa", "origin": "NG"},
               {"action": "airport", "code": "LO"},
               {"action": "watch", "origin": "LOS",
                "destination": "LHR", "date": "15/01/2027"},
               {"action": "watches", "limit": True},
               {"action": "watches", "offset": -1},
               {"action": "history"},
               {"action": "grid", "origin": "LOS",
                "destination": "LHR", "date": "2027-01-15",
                "days": 999}):
        out = travel_query(runner=boom, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw

def test_upstream_named():
    def boom(tail): raise RuntimeError("store down")
    out = travel_query("watches", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "store down" in format_travel_query(out)
