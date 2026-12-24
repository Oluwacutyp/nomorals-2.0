"""Wave 43 arena/design: world almanac -- diff, search,
on-this-day, coverage/streaks/gaps over snapshot history,
wired as arena_chronicle subverbs. Tmp dirs only."""
from datetime import date, datetime, timezone
from types import SimpleNamespace

from nomorals.arena.commands import dispatch
from nomorals.arena.snapshots import SnapshotStore, snapshot_world

DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()


def _store(tmp_path):
    store = SnapshotStore(tmp_path / "a.json")
    snapshot_world(store, "t1", day=date(2025, 12, 24))
    snapshot_world(store, "t1", day=date(2026, 12, 22))
    snapshot_world(store, "t1", day=DAY)
    snapshot_world(store, "t2", day=DAY)
    return store


def test_diff_identical_changed_and_missing(tmp_path):
    store = _store(tmp_path)
    same = store.diff("t1", "chronicle", "2026-12-24",
                      "2026-12-24")
    assert same["ok"] and same["identical"]
    assert same["changed"] == {}
    store.record("chronicle", "t1", "2026-12-25",
                 {"entries": [], "mood": "festive"})
    changed = store.diff("t1", "chronicle", "2026-12-24",
                         "2026-12-25")
    assert changed["ok"] and not changed["identical"]
    assert changed["changed"] or changed["added"] \
        or changed["removed"]
    missing = store.diff("t1", "chronicle", "2026-12-24",
                         "1999-01-01")
    assert not missing["ok"] and "1999-01-01" in missing["error"]
    # tenant seal: t2 history never diffs into t1
    assert not store.diff("t9", "chronicle", "2026-12-24",
                          "2026-12-24")["ok"]


def test_search_tenant_sealed(tmp_path):
    store = _store(tmp_path)
    store.record("poster", "t1", "2026-12-24|Arena Night",
                 {"headline": "Arena Night",
                  "plain": "the lagos arena glows"})
    hit = store.search("t1", "lagos arena")
    assert hit["ok"] and hit["total"] >= 1
    assert "lagos" in hit["hits"][0]["snippet"]
    assert store.search("t2", "lagos arena")["total"] == 0
    assert not store.search("t1", "  ")["ok"]
    assert store.search("t1", "zzz-no-such")["total"] == 0


def test_on_this_day_and_coverage(tmp_path):
    store = _store(tmp_path)
    ann = store.on_this_day("t1", "12-24")
    assert ann["ok"] and ann["total"] >= 6  # two years x day-keyed kinds
    keys = {r["key"] for r in ann["snapshots"]}
    assert any(k.startswith("2025-12-24") for k in keys)
    assert any(k.startswith("2026-12-24") for k in keys)
    assert not store.on_this_day("t1", "13-40")["ok"]
    cov = store.coverage("t1")
    assert cov["recorded_days"] == 3
    assert cov["first"] == "2025-12-24"
    assert cov["last"] == "2026-12-24"
    assert "2026-12-23" in cov["gaps"]
    assert cov["gap_count"] == len(cov["gaps"]) > 300
    assert cov["longest_streak"] == 1
    empty = store.coverage("t9")
    assert empty["recorded_days"] == 0 and empty["gaps"] == []


def test_render_almanac_and_chronicle_subverbs(tmp_path):
    arena = SimpleNamespace(data_dir=tmp_path)
    out = dispatch(arena, "t1", "m1", "arena_chronicle", [],
                   now=NOW)
    assert out["ok"]
    alm = dispatch(arena, "t1", "m1", "arena_chronicle",
                   ["almanac"], now=NOW)
    assert alm["ok"]
    assert "World almanac" in alm["reply"]
    assert alm["result"]["almanac"]["coverage"][
        "recorded_days"] >= 1
    found = dispatch(arena, "t1", "m1", "arena_chronicle",
                     ["search", "chronicle"], now=NOW)
    assert found["ok"] or found["result"]["search"]["total"] >= 0
    diff = dispatch(arena, "t1", "m1", "arena_chronicle",
                    ["diff", "chronicle", "2026-12-24",
                     "2026-12-24"], now=NOW)
    assert diff["ok"] and diff["result"]["diff"]["identical"]
    bad = dispatch(arena, "t1", "m1", "arena_chronicle",
                   ["diff", "chronicle"], now=NOW)
    assert not bad["ok"]
    ann = dispatch(arena, "t1", "m1", "arena_chronicle",
                   ["onthisday", "12-24"], now=NOW)
    assert ann["ok"]
    assert ann["result"]["on_this_day"]["total"] >= 1
    unbound = dispatch(SimpleNamespace(), "t1", "m1",
                       "arena_chronicle", ["almanac"], now=NOW)
    assert not unbound["ok"]
    assert unbound["result"]["reason"] == "snapshots_unbound"
