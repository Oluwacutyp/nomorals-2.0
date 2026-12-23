"""Wave-13 worker C: compat + tui + verification completion.

Compat: probing never raises, version probing never imports, owner
version floors, binary versions, missing-vs-broken loads, parallel
feature report.  TUI: display-width layout, wrap cache + windowed
render, paste, follow-output, atomic history, tracked submit lanes
with cancel generations, diff drawing.  Verification: parallel
intake with error isolation + seed cache, locked ledger with
history/compaction, staleness, QA date validation, owner domains,
query/diff.  Learning wiring is real in all three (true labels).
"""

from __future__ import annotations

import json
import sys
import threading
import time

import pytest

import nomorals.compat as compat
import nomorals.compat.department as compat_dept
import nomorals.tui as tui
import nomorals.tui.app as tui_app
import nomorals.tui.department as tui_dept
import nomorals.tui.model as tui_model
import nomorals.verification as verification
import nomorals.verification.department as verif_dept
import nomorals.verification.matrix as matrix
from nomorals.compat import Feature
from nomorals.tui.app import TuiApp
from nomorals.tui.model import Line, TuiState, render
from nomorals.verification.matrix import Row


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    yield


# ── compat ───────────────────────────────────────────────────────────

def test_compat_probe_dotted_missing_parent_never_raises():
    assert compat.available("no_such_parent_xyz.sub") is False
    compat.register_feature(Feature(
        "wave13_sub", "no_such_parent_xyz.sub", "probe",
        "pip install x", "fallback"))
    try:
        assert compat.available("wave13_sub") is False
    finally:
        compat.unregister_feature("wave13_sub")


def test_compat_version_probe_never_imports():
    sys.modules.pop("PIL", None)
    verdict = compat.version_status("PIL")
    assert verdict["dist_name"] == "pillow"
    assert "PIL" not in sys.modules  # metadata answered, no import
    assert compat.version_status("yaml")["dist_name"] == "pyyaml"
    assert compat.version_status(
        "nomorals_no_such_module_xyz")["status"] == "absent"


def test_compat_version_floor_too_old():
    compat.register_feature(Feature(
        "wave13_json", "json", "probe", "pip install json", "stdlib",
        min_version="999.0"))
    try:
        verdict = compat.version_status("wave13_json")
        assert verdict["available"] is True
        assert verdict["status"] in ("too_old", "unknown")
        if verdict["version"]:
            assert verdict["status"] == "too_old"
    finally:
        compat.unregister_feature("wave13_json")


def test_compat_binary_version_and_missing():
    version = compat.binary_version("python3")
    assert version and "Python" in version
    assert compat.binary_version("nomorals-no-such-binary-xyz") is None


def test_compat_load_detailed_missing_vs_broken(tmp_path, monkeypatch):
    assert compat.load_optional_detailed(
        "nomorals_no_such_module_xyz")["status"] == "missing"
    broken = tmp_path / "wave13_broken_mod.py"
    broken.write_text("raise RuntimeError('boom on import')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    compat.refresh_caches()
    verdict = compat.load_optional_detailed("wave13_broken_mod")
    assert verdict["status"] == "broken"
    assert "boom on import" in verdict["error"]
    with pytest.raises(RuntimeError, match="broken"):
        compat.require("wave13_broken_mod")
    compat.refresh_caches()


def test_compat_feature_report_parallel_shape():
    report = compat.feature_report()
    assert report["summary"]["features_total"] == len(compat.features())
    assert [f["name"] for f in report["features"]] == \
        [f.name for f in compat.features()]
    assert all("version_status" in f for f in report["features"])
    assert report["native"] is None


def test_compat_parallel_map_huge_owner_width():
    out = compat.parallel_map(lambda n: n * 2, range(3000), workers=0)
    assert out == [n * 2 for n in range(3000)]


def test_compat_registry_concurrent_mutation():
    def churn(n):
        for i in range(30):
            compat.register_feature(Feature(
                f"wave13_churn_{n}_{i}", "json", "p", "pip", "fb"))
            compat.unregister_feature(f"wave13_churn_{n}_{i}")

    threads = [threading.Thread(target=churn, args=(n,))
               for n in range(4)]
    for thread in threads:
        thread.start()
    census = compat.probe_all(record=False)
    for thread in threads:
        thread.join()
    assert census["summary"]["features_total"] >= 40
    assert not any(f.name.startswith("wave13_churn")
                   for f in compat.features())


def test_compat_department_qa_and_health():
    assert compat_dept.qa_self_check()["ok"]
    health = compat_dept.compat_health()
    assert health["status"] == "ok"
    stats = compat.learning_stats()
    assert "shared" in stats and "evolution_targets" in stats


# ── tui model ────────────────────────────────────────────────────────

def test_tui_display_width_layout():
    assert tui_model.display_width("你好a") == 5
    assert tui_model.display_width("é") == 1  # combining
    rows = Line("你好世界 hello world").render(10)
    assert all(tui_model.display_width(r) <= 10 for r in rows)
    assert Line("abc").render(0) == ["a", "b", "c"]  # clamped, ends
    state = TuiState(lines=[Line("你好世界" * 10)])
    frame = render(state, width=30, height=10)
    assert all(tui_model.display_width(text) <= 30
               for text, _kind in frame.rows)


def test_tui_render_cache_and_window():
    state = TuiState(lines=[
        Line(kind="assistant", text=f"line {i} " + "word " * 20)
        for i in range(500)])
    first = render(state, width=100, height=40)
    stats_before = tui_model.render_cache_stats()
    second = render(state, width=100, height=40)
    stats_after = tui_model.render_cache_stats()
    assert first.rows == second.rows
    assert stats_after["hits"] > stats_before["hits"]
    assert len(second.rows) == 40


def test_tui_paste_one_undo_and_no_self_submit():
    state = TuiState()
    state.insert_paste("one\ntwo\r\nthree")
    assert state.buffer == "one two three"
    state.undo()
    assert state.buffer == ""


def test_tui_follow_output_preserves_scroll():
    state = TuiState(follow_output=False)
    for i in range(30):
        state.say(f"line {i}")
    state.scroll = 5
    state.say("new output")
    assert state.scroll > 5
    following = TuiState()
    for i in range(30):
        following.say(f"line {i}")
    following.scroll = 5
    following.say("new output")
    assert following.scroll == 0  # default contract preserved


def test_tui_history_atomic_roundtrip_and_corrupt_load(tmp_path):
    path = tmp_path / "history.txt"
    state = TuiState(history=["alpha", "beta"])
    assert state.save_history(str(path)) is True
    loaded = TuiState()
    assert loaded.load_history(str(path)) == 2
    assert loaded.history == ["alpha", "beta"]
    path.write_bytes(b"good\n\xff\xfe corrupt bytes\n")
    assert loaded.load_history(str(path)) == 2
    assert loaded.history[0] == "good"


def test_tui_search_indices_survive_trim():
    state = TuiState(max_lines=5)
    for i in range(5):
        state.say(f"needle {i}" if i == 4 else f"hay {i}")
    state.open_search()
    state.search_type("needle")
    assert state.search.matches == [4]
    state.say("extra")  # trims line 0
    assert state.search.matches == [3]


# ── tui app: submit lanes ────────────────────────────────────────────

def test_tui_submit_busy_refcount_and_cancel_generation():
    release = threading.Event()
    started = []

    def handler(text):
        started.append(text)
        release.wait(timeout=5)

    app = TuiApp(state=TuiState(), on_submit=handler)
    app._screen = object()  # live mode: lanes, not inline
    app._submit_text("first")
    app._submit_text("second")
    deadline = time.time() + 5
    while len(started) < 2 and time.time() < deadline:
        time.sleep(0.01)
    assert app.inflight() == 2
    assert app.state.busy is True
    retired = app.cancel_submits()
    assert retired == 2
    assert app.state.busy is False
    assert app.inflight() == 0
    release.set()
    time.sleep(0.2)
    # Stale completions never resurrect busy or overwrite status.
    assert app.state.busy is False
    assert app.state.status == "cancelled"


def test_tui_submit_error_surfaces_and_records():
    def handler(text):
        raise ValueError("handler boom")

    app = TuiApp(state=TuiState(), on_submit=handler)
    app._submit_text("go")
    assert any("handler boom" in line.text
               for line in app.state.lines)
    assert app.state.busy is False
    actions = tui_dept.metrics()["actions"]
    assert actions.get("submit", {}).get("errored", 0) >= 1


def test_tui_paste_via_handle():
    app = TuiApp(state=TuiState())
    app.handle("pasted text\nsecond line")
    assert app.state.buffer == "pasted text second line"


def test_tui_draw_diff_repaints_only_changed():
    from types import SimpleNamespace
    from unittest import mock
    import curses as real_curses

    class Screen:
        def __init__(self):
            self.calls = 0
            self.refreshed = 0

        def getmaxyx(self):
            return (10, 40)

        def erase(self):
            pass

        def addnstr(self, *args):
            self.calls += 1

        def move(self, *args):
            pass

        def refresh(self):
            self.refreshed += 1

    fake = SimpleNamespace(
        curs_set=lambda *a: None, has_colors=lambda: False,
        color_pair=lambda n: 0, error=real_curses.error,
        A_NORMAL=0, A_REVERSE=0, A_BOLD=0, LINES=24, COLORS=256)
    app = TuiApp(state=TuiState())
    app.state.say("hello frame")
    screen = Screen()
    app._screen = screen
    with mock.patch.object(tui_app, "curses", fake):
        app.draw()
        first_calls = screen.calls
        assert first_calls > 0
        app.draw()  # identical frame: no repaint
        assert screen.calls == first_calls
        assert screen.refreshed == 2


def test_tui_department_qa_health_proof():
    assert tui_dept.qa_self_check()["ok"]
    health = tui_dept.health()
    assert health["status"] == "ok"
    assert "render_cache" in health
    proof = tui_dept.self_proof()
    assert proof["ok"]
    assert proof["demo"]["frame_speed"]["warm_frame_ms"] < \
        proof["demo"]["frame_speed"]["cold_frame_ms"] + 5
    assert tui.self_proof is tui_dept.self_proof
    assert tui_app.CURSES_AVAILABLE in (True, False)


# ── verification ─────────────────────────────────────────────────────

def test_verification_seed_cache_isolated_copies():
    matrix.clear_seed_cache()
    first = matrix.seed_rows()
    first[0].status = "verified_live"  # mutate caller's copy
    second = matrix.seed_rows()
    assert second[0].status != "verified_live" or \
        first[0].name != second[0].name
    assert [r.name for r in first] == [r.name for r in second]


def test_verification_intake_error_isolation():
    def bad_seeder(root):
        raise RuntimeError("seeder exploded")

    matrix.register_domain("wave13bad", bad_seeder, risk="test")
    try:
        rows = matrix.seed_rows(use_cache=False)
        bad = [r for r in rows if r.domain == "wave13bad"]
        assert len(bad) == 1
        assert bad[0].status == "unknown"
        assert "seeder exploded" in bad[0].evidence
        assert len(rows) > 40  # other specialists unaffected
    finally:
        with matrix._registry_lock:
            matrix._REGISTERED_DOMAINS.pop("wave13bad", None)
        matrix.clear_seed_cache()


def test_verification_owner_domain_record_and_query(tmp_path):
    matrix.register_domain(
        "wave13dom",
        lambda root: [Row("thing", "wave13dom", "unknown", "seeded")],
        risk="test risk", weight=2)
    try:
        entry = matrix.record_verification(
            "thing", "wave13dom", "verified_live", "ran it, saw it",
            result="passed", home=tmp_path)
        assert entry["status"] == "verified_live"
        built = matrix.build_matrix(home=tmp_path)
        found = matrix.query_rows(
            [Row(**r) for r in built["rows"]], domain="wave13dom")
        assert found and found[0]["status"] == "verified_live"
    finally:
        with matrix._registry_lock:
            matrix._REGISTERED_DOMAINS.pop("wave13dom", None)
        matrix.clear_seed_cache()


def test_verification_ledger_concurrent_records(tmp_path):
    def record(n):
        matrix.record_verification(
            f"cap-{n}", "tools", "docs_verified", f"checked {n}",
            result="passed", home=tmp_path)

    threads = [threading.Thread(target=record, args=(n,))
               for n in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    entries, error = matrix.load_ledger(tmp_path)
    assert error is None
    assert len(entries) == 12  # no lost appends under the lock
    data = json.loads(matrix.ledger_path(tmp_path).read_text())
    assert data["version"] == 2


def test_verification_ledger_history_stats_compact(tmp_path):
    for note in ("first", "second"):
        matrix.record_verification(
            "cap", "tools", "verified_live", note,
            result="passed", home=tmp_path)
    assert len(matrix.ledger_history("cap", home=tmp_path)) == 2
    stats = matrix.ledger_stats(tmp_path)
    assert stats["entries"] == 2 and stats["capabilities"] == 1
    compacted = matrix.compact_ledger(tmp_path)
    assert compacted["before"] == 2 and compacted["after"] == 1
    assert compacted["backup"]
    entries, _ = matrix.load_ledger(tmp_path)
    assert entries[0]["evidence"] == "second"


def test_verification_staleness_and_gaps(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_VERIFICATION_STALE_DAYS", "90")
    matrix.record_verification(
        "deepseek", "llm", "verified_live", "ran it long ago",
        result="passed", home=tmp_path,
        when="2020-01-01T00:00:00+00:00")
    built = matrix.build_matrix(home=tmp_path)
    row = next(r for r in built["rows"] if r["name"] == "deepseek")
    assert row["stale"] is True and row["age_days"] > 90
    assert built["summary"]["stale"] >= 1
    gap_rows = matrix.gaps([Row(**r) for r in built["rows"]])
    assert any(g["name"] == "deepseek" for g in gap_rows)
    monkeypatch.setenv("NM_VERIFICATION_STALE_DAYS", "0")
    fresh = matrix.build_matrix(home=tmp_path)
    row = next(r for r in fresh["rows"] if r["name"] == "deepseek")
    assert row["stale"] is False  # owner: never stale


def test_verification_qa_date_and_domain_validation():
    rows = [
        Row("future", "llm", "verified_live", "ev",
            last_verified="2999-01-01"),
        Row("garbage", "llm", "verified_live", "ev",
            last_verified="not-a-date"),
        Row("alien", "no_such_domain", "unknown", ""),
    ]
    qa = matrix.run_evidence_qa(rows)
    assert rows[0].status == "unknown"
    assert rows[1].status == "unknown"
    assert qa["demoted"] == 2
    assert any("not registered" in v["problem"]
               for v in qa["violations"])


def test_verification_diff_matrices():
    before = {"rows": [{"domain": "llm", "name": "a",
                        "status": "unknown"},
                       {"domain": "llm", "name": "gone",
                        "status": "unknown"}]}
    after = {"rows": [{"domain": "llm", "name": "a",
                       "status": "verified_live"},
                      {"domain": "llm", "name": "new",
                       "status": "unknown"}]}
    diff = matrix.diff_matrices(before, after)
    assert diff["transitions"][0]["now"] == "verified_live"
    assert diff["added"][0]["name"] == "new"
    assert diff["removed"][0]["name"] == "gone"


def test_verification_department_qa_health_proof():
    assert verif_dept.qa_self_check()["ok"]
    health = verif_dept.health()
    assert health["status"] in ("ok", "degraded")
    assert "ledger" in health and "matrix" in health
    proof = verif_dept.self_proof()
    assert proof["ok"]
    assert verification.self_proof is verif_dept.self_proof
    stats = verif_dept.learning_stats()
    assert "shared" in stats
