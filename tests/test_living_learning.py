"""Living-learning organ: journal -> grade -> lesson -> policy."""
from types import SimpleNamespace

from nomorals.cognition.living_learning import (
    MIN_EVIDENCE,
    digest_for_brain,
    extract_lessons,
    grade_slices,
    lessons,
    policy_promotes_brain,
    policy_weight,
    record_action,
    run_learning_pass,
)
from nomorals.storage.db import Database


def _db(tmp_path):
    return Database(str(tmp_path / "ll.db"))


def _seed(db, kind, name, wins, losses):
    for _ in range(wins):
        record_action(db, kind=kind, name=name, success=True)
    for _ in range(losses):
        record_action(db, kind=kind, name=name, success=False,
                      detail="boom")
    # record() is async by default; flush via sync read path
    import time
    for _ in range(50):
        rows = grade_slices(db, kind=kind)
        got = next((g["n"] for g in rows if g["name"] == name), 0)
        if got >= wins + losses:
            return
        time.sleep(0.1)


def test_record_and_grade_strong_and_failing(tmp_path):
    db = _db(tmp_path)
    _seed(db, "command", "status", 30, 1)
    _seed(db, "command", "flaky", 2, 20)
    grades = {g["name"]: g for g in grade_slices(db, kind="command")}
    assert grades["status"]["verdict"] == "strong"
    assert grades["flaky"]["verdict"] == "failing"
    assert grades["flaky"]["bound"] < grades["status"]["bound"]


def test_below_evidence_floor_is_unknown_and_inert(tmp_path):
    db = _db(tmp_path)
    _seed(db, "command", "rare", 0, MIN_EVIDENCE - 1)
    promote, _ = policy_promotes_brain(db, kind="command", name="rare")
    assert promote is False
    assert policy_weight(db, kind="command", name="rare") == 1.0


def test_weak_slice_promotes_brain_and_weighs_down(tmp_path):
    db = _db(tmp_path)
    _seed(db, "command", "flaky", 3, 17)
    promote, why = policy_promotes_brain(db, kind="command",
                                         name="flaky")
    assert promote is True
    assert "living-learning" in why
    assert policy_weight(db, kind="command", name="flaky") < 1.0


def test_lessons_persist_and_digest(tmp_path):
    db = _db(tmp_path)
    _seed(db, "mission", "research", 25, 2)
    _seed(db, "tool", "browser", 1, 15)
    made = extract_lessons(db)
    assert len(made) == 2
    rows = lessons(db)
    assert {r["name"] for r in rows} == {"research", "browser"}
    digest = digest_for_brain(db)
    assert "Living-learning lessons" in digest
    assert "browser" in digest


def test_run_pass_reports_shape(tmp_path):
    db = _db(tmp_path)
    _seed(db, "command", "status", 30, 0)
    out = run_learning_pass(db)
    assert out["slices"] >= 1
    assert "command:status" in out["strong"]


def test_tool_ledger_grades_outcomes_not_permission(tmp_path):
    """Failed tasks teach: allowed-but-errored calls grade as
    failures, stale pending grades as failure, and denials are
    learned as a separate access-path slice — never as success,
    and never as tool incompetence."""
    import time
    import uuid

    db = _db(tmp_path)
    db.execute(
        "CREATE TABLE IF NOT EXISTS tool_calls ("
        "id TEXT PRIMARY KEY, tool TEXT NOT NULL, "
        "decision TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'pending', "
        "error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL)")
    now = time.time()
    rows = (
        # (decision, status, error, count, age_s)
        ("allow", "ok", "", 2, 0),
        ("allow", "error", "boom", 18, 0),
        ("deny", "denied", "", 30, 0),
        ("allow", "pending", "", 30, 0),       # fresh: ungraded
        ("allow", "pending", "", 10, 7200),    # stale: failure
    )
    for decision, status, error, count, age_s in rows:
        for _ in range(count):
            db.execute(
                "INSERT INTO tool_calls "
                "(id, tool, decision, status, error, created_at) "
                "VALUES (?, 'flaky_tool', ?, ?, ?, ?)",
                (uuid.uuid4().hex, decision, status, error,
                 now - age_s))
    grades = {g["name"]: g for g in grade_slices(db, kind="tool")}
    assert grades["flaky_tool"]["n"] == 30
    assert grades["flaky_tool"]["rate"] < 0.1
    assert grades["flaky_tool"]["verdict"] == "failing"
    access = {g["name"]: g
              for g in grade_slices(db, kind="tool_access")}
    # 60 allowed attempts vs 30 denied: the access path is learned
    # separately from the tool's own competence.
    assert access["flaky_tool"]["n"] == 90
    assert access["flaky_tool"]["rate"] > 0.6


def test_record_action_fail_open():
    assert record_action(None, kind="command", name="x",
                         success=True) is False
    assert record_action(object(), kind="", name="",
                         success=True) is False


def test_dispatch_promotion_wired(tmp_path):
    """consult_brain promotes a graded-weak standalone kind."""
    from nomorals.agents.partner.brain_dispatch import consult_brain

    db = _db(tmp_path)
    _seed(db, "command", "status", 1, 20)
    ctx = SimpleNamespace(db=db, tools=None, extras={})
    decision = consult_brain("status", None, ctx)
    # status may classify standalone or needs_brain by derivation;
    # either way a weak grade must not leave it standalone.
    assert decision.mode == "needs_brain"
