"""Failure-learning surface: digest real stores, rank evolution targets."""
import json
import time
import uuid

from nomorals.cognition.failure_digest import (
    PRIORITY_FORMULA,
    access_report,
    digest,
    evolution_targets,
    main,
    stale_report,
)
from nomorals.cognition.living_learning import extract_lessons
from nomorals.storage.db import Database

from tests.frozen_clock import MIDDAY_TS

NOW = MIDDAY_TS  # frozen ruler; production judged via now=NOW


def _db(tmp_path):
    return Database(str(tmp_path / "fd.db"))


def _traj(db, task_kind, tool, success, error="", n=1, age_s=0,
          failure_class=""):
    db.execute(
        "CREATE TABLE IF NOT EXISTS cog_trajectories ("
        "id TEXT PRIMARY KEY, task_kind TEXT NOT NULL DEFAULT '',"
        " capability TEXT NOT NULL DEFAULT '',"
        " model_id TEXT NOT NULL DEFAULT '',"
        " skill_id TEXT NOT NULL DEFAULT '',"
        " tool TEXT NOT NULL DEFAULT '',"
        " success INTEGER NOT NULL DEFAULT 0,"
        " latency_s REAL NOT NULL DEFAULT 0,"
        " cost REAL NOT NULL DEFAULT 0,"
        " error TEXT NOT NULL DEFAULT '',"
        " failure_class TEXT NOT NULL DEFAULT '',"
        " created_at REAL NOT NULL)")
    for _ in range(n):
        db.execute(
            "INSERT INTO cog_trajectories (id, task_kind, capability,"
            " tool, success, error, failure_class, created_at)"
            " VALUES (?, ?, 'test', ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, task_kind, tool, int(success), error,
             failure_class, NOW - age_s))


def _ledger(db, tool, decision, status, error="", n=1, age_s=0):
    db.execute(
        "CREATE TABLE IF NOT EXISTS tool_calls ("
        "id TEXT PRIMARY KEY, tool TEXT NOT NULL,"
        " decision TEXT NOT NULL DEFAULT '',"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL)")
    for _ in range(n):
        db.execute(
            "INSERT INTO tool_calls"
            " (id, tool, decision, status, error, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, tool, decision, status, error,
             NOW - age_s))


def _seeded(tmp_path):
    db = _db(tmp_path)
    # Strong slice: proven, must NOT become an evolution target.
    _traj(db, "action:command", "strong_cmd", True, n=30)
    _traj(db, "action:command", "strong_cmd", False, "rare boom")
    # Failing slice.
    _traj(db, "action:command", "flaky_cmd", True, n=2)
    _traj(db, "action:command", "flaky_cmd", False, "flaky boom", n=18)
    # Recurring failure cluster (non-action trajectories).
    _traj(db, "chat", "", True, n=3)
    _traj(db, "chat", "", False, "provider exploded", n=12,
          failure_class="server")
    # Auth cluster -> access route, not code.
    _traj(db, "login", "", False, "401 unauthorized", n=9,
          failure_class="auth")
    # Ledger: errored tool, denied tool, stale pending, fresh pending.
    _ledger(db, "errored_tool", "allow", "error", "boom", n=18)
    _ledger(db, "errored_tool", "allow", "ok", n=2)
    _ledger(db, "blocked_tool", "deny", "denied", n=30)
    _ledger(db, "blocked_tool", "allow", "ok", n=2)
    _ledger(db, "stale_tool", "allow", "pending", n=10, age_s=7200)
    _ledger(db, "stale_tool", "allow", "ok", n=10)
    _ledger(db, "fresh_tool", "allow", "pending", n=5, age_s=60)
    extract_lessons(db, now=NOW)
    return db


def test_empty_state_is_honest(tmp_path):
    d = digest(_db(tmp_path), now=NOW)
    assert d["empty"] is True
    assert d["targets"] == []
    assert "no failures journaled yet" in d["text"]
    json.dumps(d)  # JSON shape, no sets/objects leaking


def test_missing_db_is_reported_never_created(tmp_path, monkeypatch):
    missing = tmp_path / "nope.db"
    d = digest(str(missing), now=NOW)
    assert d["empty"] is True
    assert "no failures journaled yet" in d["text"]
    assert not missing.exists()
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    d = digest(now=NOW)  # default $NM_HOME/nomorals.db
    assert d["empty"] is True
    assert not (tmp_path / "home" / "nomorals.db").exists()


def test_digest_ranks_targets_with_evidence_and_levers(tmp_path):
    db = _seeded(tmp_path)
    d = digest(db, limit=50, now=NOW)
    assert d["empty"] is False
    json.dumps(d)
    assert d["priority_formula"] == PRIORITY_FORMULA
    assert d["summary"]["ledger"] == {
        "ok": 14, "errored": 18, "denied": 30, "stale_pending": 10,
        "fresh_pending": 5, "ungraded": 0}
    assert d["lessons"], "living-learning lessons are digested"
    assert {c["task_kind"] for c in d["clusters"]} >= {"chat", "login"}

    targets = d["targets"]
    priorities = [t["priority"] for t in targets]
    assert priorities == sorted(priorities, reverse=True)
    for t in targets:
        assert set(t["evidence"]) >= {"n", "rate", "bound", "kind",
                                      "failures"}
        assert t["priority_formula"] == PRIORITY_FORMULA
        assert t["priority_components"]
        assert t["shape"] and t["lever"] in {
            "brain pass", "access route", "code evolution",
            "skill evolution", "investigation"}
    by_id = {t["id"]: t for t in targets}
    # Strong slice is proven, not a target; fresh pending teaches nothing yet.
    assert "command:strong_cmd" not in by_id
    assert not any("fresh_tool" in t["id"] for t in targets)
    assert any(g["name"] == "strong_cmd" for g in d["strong"])
    # Denied = access path, never tool incompetence.
    assert by_id["tool_access:blocked_tool"]["lever"] == "access route"
    # Errored + failing slices evolve code; auth cluster finds a way in.
    assert by_id["tool:errored_tool"]["lever"] == "code evolution"
    assert by_id["command:flaky_cmd"]["lever"] == "code evolution"
    auth = next(t for t in targets if t["kind"] == "failure_cluster"
                and t["cluster"]["failure_class"] == "auth")
    assert auth["lever"] == "access route"
    chat = next(t for t in targets if t["kind"] == "failure_cluster"
                and t["cluster"]["task_kind"] == "chat")
    assert chat["evidence"]["failures"] == 12
    assert chat["lever"] == "code evolution"
    # Stale pending is its own investigation target.
    assert by_id["stale_pending:stale_tool"]["lever"] == "investigation"
    assert "Failure digest" in d["text"]
    assert evolution_targets(db, limit=3, now=NOW) == targets[:3]


def test_access_and_stale_views(tmp_path):
    db = _seeded(tmp_path)
    access = access_report(db, now=NOW)
    assert [a["tool"] for a in access["access"]] == ["blocked_tool"]
    assert access["access"][0]["denied"] == 30
    assert any(g["name"] == "blocked_tool"
               for g in access["access_slices"])
    stale = stale_report(db, now=NOW)
    assert [s["tool"] for s in stale["stale"]] == ["stale_tool"]
    assert stale["stale"][0]["oldest_stale_s"] >= 7200
    assert stale["targets"][0]["kind"] == "stale_pending"


def test_digest_is_read_only(tmp_path):
    db = _seeded(tmp_path)
    before = {t: db.query(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"]
              for t in ("cog_trajectories", "tool_calls", "cog_lessons")}
    digest(db, now=NOW)
    digest(str(tmp_path / "fd.db"), now=NOW)  # path opens readonly
    after = {t: db.query(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"]
             for t in before}
    assert after == before


def test_tool_surface_and_cli(tmp_path, capsys):
    db = _seeded(tmp_path)
    db_path = str(tmp_path / "fd.db")
    from nomorals.tools.failure_digest import register

    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            captured.update(name=name, **kwargs)
            return lambda fn: captured.update(fn=fn) or fn

    register(FakeRegistry())
    assert captured["name"] == "failure_digest"
    assert captured["capability"] == "db.read"
    fn = captured["fn"]
    # Tool resolves the default/explicit DB itself; seed is at db_path.
    out = fn("targets", db_path=db_path)
    assert out["ok"] is True and out["targets"]
    assert fn("access", db_path=db_path)["access"]
    assert fn("stale", db_path=db_path)["stale"]
    assert fn("bogus", db_path=db_path)["ok"] is False

    assert main(["targets", "--db", db_path, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["targets"] and payload["priority_formula"]
    assert main(["digest", "--db", str(tmp_path / "missing.db")]) == 0
    assert "no failures journaled yet" in capsys.readouterr().out
    assert main(["bogus"]) == 2


def test_context_and_strong_only(tmp_path):
    from types import SimpleNamespace

    db = _db(tmp_path)
    _traj(db, "action:command", "strong_cmd", True, n=30)
    d = digest(SimpleNamespace(db=db), now=NOW)
    assert d["empty"] is True  # no failures, honestly
    assert "no failures journaled yet" in d["text"]
    assert "strong" in d["text"]
    assert NOW > 0  # NOW is a fixed past ruler, by design


def test_studio_departments_and_pipeline_structure(tmp_path):
    """The organ stands as a studio: named departments with
    responsibilities, specialists, quality bars, per-run counts,
    and an inspectable pipeline — in JSON and text."""
    from nomorals.cognition.failure_digest import (
        DEPARTMENTS,
        STUDIO,
        studio_departments,
    )

    db = _seeded(tmp_path)
    d = digest(db, limit=50, now=NOW)
    json.dumps(d)
    assert d["studio"]["name"] == STUDIO["name"]
    assert d["studio"]["quality_bar"]

    names = [dept["name"] for dept in d["departments"]]
    assert names == ["intake", "classification", "direction",
                     "evolution_targets", "qa"]
    assert names == [dept["name"] for dept in DEPARTMENTS]
    assert [dept["name"] for dept in studio_departments()] == names
    for dept in d["departments"]:
        assert dept["title"] and dept["responsibility"]
        assert dept["specialists"] and dept["quality_bar"]
        assert isinstance(dept["counts"], dict) and dept["counts"]
    by_name = {dept["name"]: dept for dept in d["departments"]}

    # Intake counts trace to the seeded stores.
    intake = by_name["intake"]["counts"]
    assert intake["trajectory_failures_read"] == (
        d["summary"]["trajectory_failures"])
    assert intake["ledger_rows_read"] == sum(
        d["summary"]["ledger"].values())
    # Classification specialists counted each shape under its label.
    cls = by_name["classification"]["counts"]
    assert cls["denied"] == 30 and cls["errored"] == 18
    assert cls["stale_pending"] == 10
    assert cls["fresh_pending_ungraded"] == 5
    assert cls["slices_strong"] >= 1
    assert "access specialist" in (
        by_name["classification"]["specialists"])
    # Direction ranked; evolution-targets packaged with levers.
    assert by_name["direction"]["counts"]["candidates_ranked"] == (
        len(d["targets"]))
    evo = by_name["evolution_targets"]["counts"]
    assert evo["targets_total"] == len(d["targets"])
    assert evo["by_lever"]["access route"] >= 1
    assert evo["by_specialist"]["access specialist"] >= 1
    assert all(t["department"] == "evolution_targets"
               and t["classified_by"] for t in d["targets"])
    assert next(t for t in d["targets"]
                if t["id"] == "tool_access:blocked_tool"
                )["classified_by"] == "access specialist"
    assert next(t for t in d["targets"]
                if t["kind"] == "stale_pending"
                )["classified_by"] == "stale-pending specialist"

    # Pipeline stages are ordered and inspectable.
    assert [s["stage"] for s in d["pipeline"]] == [1, 2, 3, 4, 5]
    assert [s["department"] for s in d["pipeline"]] == names
    for stage in d["pipeline"]:
        assert stage["input"] and stage["output"] and stage["counts"]

    # QA department actually verified honesty, and it passed.
    assert d["qa"]["passed"] is True
    assert by_name["qa"]["passed"] is True
    check_names = {c["name"] for c in d["qa"]["checks"]}
    assert check_names >= {
        "empty_state_honesty", "evidence_completeness",
        "ranking_monotonic", "strong_never_targeted",
        "resolved_never_targeted", "fresh_pending_never_failure",
        "denied_is_access_not_incompetence",
        "priority_recomputation", "json_shape", "read_only"}
    assert all(c["passed"] and c["detail"] for c in d["qa"]["checks"])
    assert by_name["qa"]["counts"]["checks_failed"] == 0

    # Text carries the departments section too.
    assert "Departments (failure-learning studio pipeline):" in d["text"]
    for title in ("Intake Department", "Classification Department",
                  "Direction & Ranking Department",
                  "Evolution Targets Department", "QA Department"):
        assert title in d["text"]
    assert "QA passed:" in d["text"]


def test_studio_structure_on_empty_and_views(tmp_path):
    """Even the honest empty state ships the full studio: every
    department present with zero counts, QA passing, pipeline
    inspectable — and access/stale/targets views carry it too."""
    d = digest(_db(tmp_path), now=NOW)
    assert d["empty"] is True
    assert "no failures journaled yet" in d["text"]
    assert [dept["name"] for dept in d["departments"]] == [
        "intake", "classification", "direction",
        "evolution_targets", "qa"]
    assert d["departments"][0]["counts"]["trajectories_read"] == 0
    assert d["qa"]["passed"] is True
    assert "Departments (failure-learning studio pipeline):" in d["text"]
    json.dumps(d)

    db = _seeded(tmp_path)
    for view in (access_report(db, now=NOW),
                 stale_report(db, now=NOW)):
        assert len(view["departments"]) == 5
        assert len(view["pipeline"]) == 5
        assert view["qa"]["passed"] is True
