"""Wave 129: research_query composition over the research organ."""
import sqlite3
import types

from nomorals.tools.research import format_research_query, research_query


def _ctx():
    class FakeDB:
        def __init__(self):
            self._c = sqlite3.connect(":memory:")
            self._c.row_factory = sqlite3.Row

        def execute(self, sql, params=()):
            cur = self._c.execute(sql, params)
            self._c.commit()
            return cur

        def executescript(self, script):
            self._c.executescript(script)
            self._c.commit()

        def query(self, sql, params=()):
            return [dict(r) for r in
                    self._c.execute(sql, params).fetchall()]

        def query_one(self, sql, params=()):
            row = self._c.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    return types.SimpleNamespace(db=FakeDB(), tools=None,
                                 memory=None, gateway=None)


def test_status_no_db_touch():
    out = research_query("status")
    assert out["ok"] and "schedule" in out["actions"]
    assert "Research ready" in format_research_query(out)


def test_validation_before_organ():
    assert research_query("bogus")["error_kind"] == "bad_input"
    assert research_query("watches", limit=True)["ok"] is False
    assert research_query("schedule", topic="x")["ok"] is False
    assert research_query(
        "schedule", topic="x", queries=["q"],
        cadence_hours=0)["ok"] is False
    assert research_query("run")["ok"] is False
    assert research_query("gap")["ok"] is False
    assert research_query("investigate", gap_id="1")["ok"] is False


def test_schedule_watches_paged_remove():
    ctx = _ctx()
    a = research_query("schedule", topic="gold", queries=["xauusd"],
                       cadence_hours=6, context=ctx)
    b = research_query("schedule", topic="oil", queries=["brent"],
                       context=ctx)
    assert a["ok"] and b["ok"] and a["watch_id"] != b["watch_id"]
    page = research_query("watches", limit=1, offset=0, context=ctx)
    assert page["ok"] and page["count"] == 1
    assert page["total"] == 2 and page["has_more"] is True
    page2 = research_query("watches", limit=1, offset=1, context=ctx)
    assert page2["watches"][0]["id"] != page["watches"][0]["id"]
    assert "research watches (2)" in format_research_query(
        research_query("watches", context=ctx))
    gone = research_query("remove", watch_id=a["watch_id"],
                          context=ctx)
    assert gone["ok"]
    rows = research_query("watches", context=ctx)["watches"]
    assert [w["enabled"] for w in rows
            if w["id"] == a["watch_id"]] == [False]


def test_remove_run_not_found():
    ctx = _ctx()
    assert research_query("remove", watch_id="nope",
                          context=ctx)["error_kind"] == "not_found"
    assert research_query("run", watch_id="nope",
                          context=ctx)["error_kind"] == "not_found"


def test_gap_gaps_stats_investigate_not_found():
    ctx = _ctx()
    g = research_query("gap", question="why is the sky blue?",
                       context=ctx)
    assert g["ok"] and g["gap_id"] >= 1
    again = research_query("gap", question="why is the sky blue?",
                           context=ctx)
    assert again["gap_id"] == g["gap_id"]
    gaps = research_query("gaps", limit=1, context=ctx)
    assert gaps["ok"] and gaps["count"] == 1
    assert gaps["has_more"] is False
    stats = research_query("gap_stats", context=ctx)
    assert stats["ok"] and stats["open"] == 1
    assert research_query(
        "investigate", gap_id=99999,
        context=ctx)["error_kind"] == "not_found"


def test_weak_sources_and_defaults():
    ctx = _ctx()
    weak = research_query("weak_sources", context=ctx)
    assert weak["ok"] and weak["total"] == 0
    assert "none proven weak" in format_research_query(weak)
    first = research_query("defaults", context=ctx)
    assert first["ok"] and first["installed"]
    second = research_query("defaults", context=ctx)
    assert second["installed"] == []
    assert second["already_present"] == first["installed"]


def test_home_isolated_store(tmp_path):
    home = str(tmp_path / "nm")
    out = research_query("schedule", topic="fx", queries=["usdngn"],
                         home=home)
    assert out["ok"]
    rows = research_query("watches", home=home)
    assert rows["total"] == 1
    assert rows["watches"][0]["topic"] == "fx"
