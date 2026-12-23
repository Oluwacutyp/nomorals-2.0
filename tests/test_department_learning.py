"""Department learning contract: every department learns, one system.

Covers the required API other departments code against
(``record_outcome`` / ``department_learning_stats``), true labels,
durability/recovery/compaction, concurrency (no starving),
forwarding into living-learning + failure-digest, the tool/CLI
surface, and department grading crediting real AST wiring over
keyword presence.
"""

import json
import threading
from pathlib import Path

import pytest

from nomorals.core import department_learning as dl


@pytest.fixture()
def home(tmp_path):
    dl.configure(home=tmp_path)
    yield tmp_path
    dl.flush()
    dl.register_forward_hook(None)
    dl.configure(home="")


# -- the contract ----------------------------------------------------

def test_required_api_records_success_and_failure(home):
    ok = dl.record_outcome("vision", "describe", True, latency_ms=120)
    bad = dl.record_outcome("vision", "describe", False,
                            detail="provider timeout")
    assert ok["recorded"] and ok["label"] == "success"
    assert bad["recorded"] and bad["label"] == "errored"
    stats = dl.department_learning_stats("vision")
    assert stats["known"] is True
    assert stats["successes"] == 1 and stats["failures"] == 1
    assert stats["graded"] == 2
    assert stats["latency_ms"]["count"] == 1
    assert stats["actions"][0]["action"] == "describe"


def test_unknown_department_honest_zero(home):
    stats = dl.department_learning_stats("nope")
    assert stats["known"] is False
    assert stats["total"] == 0 and stats["verdict"] == "unknown"


@pytest.mark.parametrize("success,detail,status,label", [
    (True, "", None, "success"),
    (False, "boom", None, "failure"),
    (False, "ValueError exception", None, "errored"),
    (False, "permission denied", None, "denied"),
    (True, "", "denied", "denied"),
    (True, "", "stale_pending", "stale"),
    (False, "abandoned, never finished", None, "stale"),
    (True, "permission granted", None, "permission"),
    (True, "", "allowed", "permission"),
    (True, "", "pending", "pending"),
    (False, "", "error", "errored"),
])
def test_true_labels(success, detail, status, label):
    assert dl.classify_outcome(success, detail, status) == label


def test_denied_and_permission_never_success_or_failure(home):
    dl.record_outcome("wiki", "fetch", False,
                      detail="permission denied")
    dl.record_outcome("wiki", "fetch", True,
                      detail="permission granted")
    dl.record_outcome("wiki", "fetch", True, status="pending")
    stats = dl.department_learning_stats("wiki")
    assert stats["successes"] == 0 and stats["failures"] == 0
    assert stats["graded"] == 0
    assert stats["denied"] == 1 and stats["permission"] == 1
    assert stats["pending"] == 1
    assert stats["access"]["denied_rate"] == 0.5


def test_stale_is_failure_and_teaches(home):
    for _ in range(10):
        dl.record_outcome("files", "sync", True,
                          status="stale_pending")
    stats = dl.department_learning_stats("files")
    assert stats["stale"] == 10 and stats["failures"] == 10
    assert stats["verdict"] == "failing"
    targets = dl.evolution_targets()
    assert targets[0]["department"] == "files"
    assert targets[0]["lever"] == "code evolution"
    assert targets[0]["evidence"]["failures"] == 10


def test_weakest_ranking_and_strong_never_targeted(home):
    for _ in range(30):
        dl.record_outcome("strong", "go", True)
    for _ in range(15):
        dl.record_outcome("weak", "go", False, detail="error")
    for _ in range(5):
        dl.record_outcome("weak", "go", True)
    weakest = dl.weakest_departments(5)
    assert weakest[0]["department"] == "weak"
    targets = dl.evolution_targets()
    assert [t["department"] for t in targets] == ["weak"]
    assert targets[0]["rank"] == 1


def test_batch_record(home):
    result = dl.record_outcomes([
        {"department": "i18n", "action": "translate",
         "success": True},
        {"department": "i18n", "action": "translate",
         "success": False, "detail": "denied"},
    ])
    assert result == {"recorded": 2,
                      "labels": {"success": 1, "denied": 1}}


# -- durability ------------------------------------------------------

def test_journal_recovery_and_corrupt_lines(home):
    for _ in range(5):
        dl.record_outcome("vision", "describe", True)
    dl.record_outcome("vision", "describe", False, detail="error")
    assert dl.flush()
    journal = home / "department_learning" / "journal.jsonl"
    assert journal.is_file()
    with journal.open("a", encoding="utf-8") as fh:
        fh.write("{corrupt\n")
    recovered = dl._Store(home)
    stats = recovered.departments["vision"].stats()
    assert stats["successes"] == 5 and stats["failures"] == 1
    assert recovered.metrics["corrupt_lines"] == 1
    assert recovered.metrics["recovered_events"] == 6


def test_compaction_no_double_count(home):
    for _ in range(7):
        dl.record_outcome("wiki", "search", True)
    assert dl.flush() and dl.compact()
    for _ in range(3):
        dl.record_outcome("wiki", "search", False, detail="error")
    assert dl.flush()
    recovered = dl._Store(home)
    stats = recovered.departments["wiki"].stats()
    assert stats["successes"] == 7 and stats["failures"] == 3
    assert dl.metrics()["compactions"] >= 1


def test_clear_is_owner_override(home):
    dl.record_outcome("vision", "describe", True)
    assert dl.flush() and dl.clear("vision")
    assert dl.department_learning_stats("vision")["known"] is False


def test_concurrent_departments_exact_counts(home):
    def worker(dept: str) -> None:
        for i in range(250):
            dl.record_outcome(dept, "act", i % 5 != 0,
                              detail="" if i % 5 else "error")

    threads = [threading.Thread(target=worker, args=(f"dept{n}",))
               for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert dl.flush()
    for n in range(8):
        stats = dl.department_learning_stats(f"dept{n}")
        assert stats["total"] == 250
        assert stats["successes"] == 200
        assert stats["failures"] == 50
    assert dl.metrics()["journal_errors"] == 0


# -- one system: living-learning + failure-digest --------------------

def test_forwards_into_living_learning(home):
    from nomorals.cognition import department_learning_bridge as bridge
    from nomorals.cognition.living_learning import grade_slices
    from nomorals.storage.db import Database

    db = Database(str(home / "nomorals.db"))
    bridge.install(db)
    for _ in range(9):
        dl.record_outcome("vision", "describe", True)
    dl.record_outcome("vision", "describe", False,
                      detail="provider error")
    dl.record_outcome("vision", "fetch", False,
                      detail="permission denied")
    dl.record_outcome("vision", "fetch", True,
                      detail="permission granted")
    assert dl.flush()
    slices = {(g["kind"], g["name"]): g for g in grade_slices(db)}
    dept_slice = slices[("department:vision", "describe")]
    assert dept_slice["n"] == 10
    # Denied learned as access path, permission never forwarded.
    access = slices[("department_access:vision", "fetch")]
    assert access["n"] == 1 and access["rate"] == 0.0
    assert ("department:vision", "fetch") not in slices
    assert dl.metrics()["forwarded"] >= 11
    bridge.uninstall()


def test_evolution_targets_merge_failure_digest(home):
    from nomorals.cognition import department_learning_bridge as bridge
    from nomorals.storage.db import Database

    db = Database(str(home / "nomorals.db"))
    bridge.install(db)
    for _ in range(12):
        dl.record_outcome("recruitment", "screen", False,
                          detail="parser error")
    assert dl.flush()
    targets = bridge.evolution_targets(20, context_or_db=db)
    bridge.uninstall()
    sources = {t["source"] for t in targets}
    assert "department_learning" in sources
    assert "failure_digest" in sources
    priorities = [t["priority"] for t in targets]
    assert priorities == sorted(priorities, reverse=True)


def test_forward_hook_injection(home):
    seen = []
    dl.register_forward_hook(seen.append)
    try:
        dl.record_outcome("files", "read", False, detail="error")
        dl.record_outcome("files", "read", True,
                          detail="permission granted")
        assert dl.flush()
    finally:
        dl.register_forward_hook(None)
    assert [e["label"] for e in seen] == ["errored"]


# -- surfaces ----------------------------------------------------------

def test_register_tool_hook(home):
    tools = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    dl.register_tool(FakeRegistry())
    tool = tools["department_learning"]
    assert tool(action="record", department="vision",
                action_name="describe", success=True)["ok"]
    out = tool(action="stats", department="vision")
    assert out["stats"]["successes"] == 1
    assert tool(action="qa")["ok"]
    assert tool(action="bogus")["ok"] is False


def test_cli_demo_and_record(home, capsys):
    assert dl.main(["demo"]) == 0
    proof = json.loads(capsys.readouterr().out)
    assert proof["ok"] and proof["weakest"][0] == "wiki"
    assert dl.main(["record", "--department", "vision",
                    "--action-name", "describe",
                    "--success"]) == 0
    capsys.readouterr()
    assert dl.main(["stats", "--department", "vision"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["successes"] == 1
    assert dl.main(["qa"]) == 0


def test_qa_and_health(home):
    dl.record_outcome("vision", "describe", True)
    assert dl.flush()
    qa = dl.qa_self_check()
    assert qa["ok"], qa
    health = dl.health()
    assert health["ok"] and health["departments"] == 1


# -- grading: real wiring beats keywords -------------------------------

def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


WIRED = '''"""Wired department."""
from nomorals.core.department_learning import (
    department_learning_stats, record_outcome)

__all__ = ["run", "main"]


def run(ok):
    """Record success AND failure through the shared contract."""
    try:
        if not ok:
            raise ValueError("boom")
        record_outcome("wireddept", "run", True)
        return department_learning_stats("wireddept")
    except ValueError:
        record_outcome("wireddept", "run", False, detail="error")
        raise


def main():
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

KEYWORDS_ONLY = '''"""We learn and adapt: living_learning evolution feedback.

record_outcome record_action failure_digest learn adapt promot
benchmark deep_eval — all the words, none of the wiring.
"""

__all__ = ["run", "main"]


def run(ok):
    """Learning evolution feedback adaptation."""
    return ok


def main():
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

SUCCESS_ONLY = '''"""Records only success."""
from nomorals.core.department_learning import record_outcome

__all__ = ["run", "main"]


def run(ok):
    record_outcome("successdept", "run", True)
    return ok


def main():
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


@pytest.fixture()
def grading_tree(tmp_path):
    _write(tmp_path / "nomorals" / "__init__.py", '"""Fixture."""\n')
    for dept, body in (("wireddept", WIRED),
                       ("keyworddept", KEYWORDS_ONLY),
                       ("successdept", SUCCESS_ONLY)):
        pkg = tmp_path / "nomorals" / dept
        _write(pkg / "__init__.py", f'"""{dept}."""\n')
        for i in range(5):
            _write(pkg / f"mod{i}.py", body)
    return tmp_path


def test_grading_credits_real_wiring_not_keywords(grading_tree):
    from nomorals.godtier.departments import build_departments

    report = build_departments(grading_tree)
    assert report.qa["ok"], report.qa
    wired = report.find("wireddept").dimensions["learning_evolution"]
    keyword = report.find("keyworddept").dimensions[
        "learning_evolution"]
    success_only = report.find("successdept").dimensions[
        "learning_evolution"]
    assert wired.evidence["record_calls"] >= 10
    assert wired.evidence["imports_department_learning"] is True
    assert wired.evidence["calls_in_except"] >= 5
    assert wired.evidence["failure_evidence"] >= 5
    assert wired.score > keyword.score + 3
    assert keyword.evidence["record_calls"] == 0
    assert "learning-keywords-only" in keyword.flags
    # Keywords alone are capped at a quarter of the dimension.
    assert keyword.score <= keyword.max_score * 0.25 + 0.01
    assert "failure-outcomes-not-recorded" in success_only.flags
    assert wired.score > success_only.score


def test_grading_live_stats_credit_landed_outcomes(grading_tree):
    from nomorals.godtier.departments import build_departments

    live = {"keyworddept": {"graded": 40, "successes": 30,
                            "failures": 10, "verdict": "weak"}}
    report = build_departments(grading_tree, learning_stats=live)
    dim = report.find("keyworddept").dimensions["learning_evolution"]
    assert dim.evidence["live_graded"] == 40
    assert dim.evidence["components"]["live_outcomes"] > 0
    plain = build_departments(grading_tree)
    plain_dim = plain.find("keyworddept").dimensions[
        "learning_evolution"]
    assert dim.score > plain_dim.score
