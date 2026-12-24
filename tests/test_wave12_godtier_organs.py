"""Wave-12 godtier split + organs corporation.

Scorecard/departments monoliths split into department submodules
with identical public API/schema, parallel parsing lanes and
incremental cache (serial == parallel == incremental), plus the
organs flat module completed: atomic drain, both-mode merge
without loss, fair-share parallel dispatch, dead-letter recovery,
metrics/health/learning with true labels, standalone proof.
"""

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from nomorals import organs
from nomorals.godtier import departments, scorecard
from nomorals.godtier.aggregation import AggregationDepartment
from nomorals.godtier.contract import CONTRACT
from nomorals.godtier.dept_studio import build_departments as _bd
from nomorals.godtier.evidence import Evidence
from nomorals.godtier.grading import SPECIALISTS
from nomorals.godtier.inventory import InventoryDepartment
from nomorals.godtier.profile_runtime import profile_runtime_grade
from nomorals.godtier.qa import QADepartment
from nomorals.godtier.records import Scorecard
from nomorals.godtier.reporting import ReportingDepartment
from nomorals.godtier.studio import ScorecardStudio
from nomorals.godtier import (  # noqa: E402
    aggregation,
    contract,
    dept_studio,
    evidence,
    grading,
    inventory,
    profile_runtime,
    qa,
    records,
    reporting,
    studio,
)

assert AggregationDepartment and CONTRACT and _bd and Evidence
assert SPECIALISTS and InventoryDepartment and profile_runtime_grade
assert QADepartment and Scorecard and ReportingDepartment
assert ScorecardStudio
from nomorals.godtier.departments import build_departments
from nomorals.godtier.scorecard import build_scorecard

STRONG = '''"""Strong organ: documented, typed, tested, error-aware."""

__all__ = ["Widget", "build_widget"]


class Widget:
    """A small complete widget."""

    def render(self, width: int) -> str:
        """Render at the given width."""
        if width <= 0:
            raise ValueError("width must be positive")
        return "x" * width


def build_widget(width: int) -> Widget:
    """Build a widget, validating width."""
    try:
        return Widget()
    except ValueError:
        raise
'''


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    pkg = tmp_path / "nomorals" / "core"
    _write(tmp_path / "nomorals" / "__init__.py", '"""Fixture."""\n')
    _write(pkg / "__init__.py", "")
    _write(pkg / "strong.py", STRONG)
    _write(pkg / "stub.py", "def do_thing(x):\n    pass\n")
    for i in range(150):
        _write(pkg / f"mod_{i:03d}.py",
               f'"""Module {i} health metrics pipeline."""\n\n'
               f'__all__ = ["f{i}"]\n\n\n'
               f"def f{i}(value: int) -> int:\n"
               f'    """Return value plus {i}; retry fallback."""\n'
               "    if value < 0:\n"
               '        raise ValueError("negative")\n'
               f"    return value + {i}\n")
    _write(tmp_path / "tests" / "test_strong.py",
           "from nomorals.core.strong import build_widget\n")
    return tmp_path


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("NM_ORGAN_BUS_MODE", "sqlite")
    monkeypatch.delenv("NM_ORGAN_BUS_PATH", raising=False)
    organs.configure_organ_bus(clear=True)
    organs.reset_organ_bus_cache()
    studio.clear_caches()
    dept_studio.clear_caches()
    yield
    organs.reset_organ_bus_cache()
    organs.configure_organ_bus(clear=True)


class ShimDB:
    """Database-shaped sqlite wrapper (execute/query/query_one)."""

    def __init__(self, path=None):
        self.path = str(path) if path else None
        self._conn = sqlite3.connect(
            self.path or ":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()

    def execute(self, sql, params=()):
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def executemany(self, sql, rows):
        with self._lock:
            cur = self._conn.executemany(sql, [tuple(r) for r in rows])
            self._conn.commit()
            return cur

    def query(self, sql, params=()):
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            rows = [dict(r) for r in cur.fetchall()]
            self._conn.commit()
            return rows

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None


# ── godtier split: API identity + identical results ──────────────────
def test_split_facades_reexport_same_objects():
    assert scorecard.Scorecard is records.Scorecard
    assert scorecard.ModuleFacts is records.ModuleFacts
    assert scorecard.InventoryDepartment is inventory.InventoryDepartment
    assert scorecard.SPECIALISTS is grading.SPECIALISTS
    assert scorecard.AggregationDepartment is \
        aggregation.AggregationDepartment
    assert scorecard.QADepartment is qa.QADepartment
    assert scorecard.ReportingDepartment is reporting.ReportingDepartment
    assert scorecard.ScorecardStudio is studio.ScorecardStudio
    assert scorecard.build_scorecard is studio.build_scorecard
    assert scorecard.SCHEMA == "nomorals.godtier.scorecard/v1"
    assert departments.CONTRACT is contract.CONTRACT
    assert departments.DepartmentReport is contract.DepartmentReport
    assert departments.build_departments is dept_studio.build_departments
    assert departments.DEPARTMENTS_SCHEMA == \
        "nomorals.godtier.departments/v1"
    assert evidence.Evidence is evidence._Evidence
    assert profile_runtime.profile_runtime_grade is \
        profile_runtime._profile_runtime_grade
    for module in (records, inventory, grading, aggregation, qa,
                   reporting, studio, contract, evidence,
                   profile_runtime, dept_studio):
        assert module.__all__, module.__name__
        assert module.__doc__, module.__name__


def test_serial_parallel_incremental_identical(tree):
    serial = studio.ScorecardStudio(workers=1).run(tree)
    studio.clear_caches()
    parallel = studio.ScorecardStudio(workers=4).run(tree)
    assert parallel.to_dict() == serial.to_dict()
    assert studio.metrics()["pool_runs"] >= 1
    hits_before = studio.metrics()["fact_cache_hits"]
    incremental = studio.ScorecardStudio(workers=4).run(tree)
    assert incremental.to_dict() == serial.to_dict()
    assert studio.metrics()["fact_cache_hits"] > hits_before
    # Changed file is always re-parsed (incremental, not stale).
    target = tree / "nomorals" / "core" / "stub.py"
    _write(target, STRONG.replace("Widget", "Gadget")
           .replace("build_widget", "build_gadget"))
    refreshed = studio.ScorecardStudio(workers=1).run(tree)
    stub = refreshed.find_module("nomorals.core.stub")
    assert stub is not None and stub.score > 70
    assert refreshed.to_dict() != serial.to_dict()


def test_departments_serial_parallel_incremental_identical(tree):
    serial = build_departments(tree, workers=1)
    dept_studio.clear_caches()
    studio.clear_caches()
    parallel = build_departments(tree, workers=4)
    assert parallel.to_dict() == serial.to_dict()
    hits_before = dept_studio.metrics()["file_cache_hits"]
    incremental = build_departments(tree, workers=4)
    assert incremental.to_dict() == serial.to_dict()
    assert dept_studio.metrics()["file_cache_hits"] > hits_before
    assert serial.qa["ok"] is True
    core = serial.find("core")
    assert core is not None and core.modules >= 150
    json.dumps(serial.to_dict())


def test_departments_median_is_true_median():
    report = contract.DepartmentReport(root="x", departments=[
        contract.DepartmentGrade(
            department=name, kind="package", modules=1, lines=1,
            score=score, grade="solid", completeness_score=score,
            speed_score=score, dimensions={})
        for name, score in (("a", 10.0), ("b", 20.0),
                            ("c", 30.0), ("d", 100.0))])
    assert report.to_dict()["totals"]["score_median"] == 25.0


def test_godtier_health_metrics_and_tool(tree):
    card = build_scorecard(tree)
    assert card.summary_dict()["totals"]["modules"] >= 150
    health = scorecard.health()
    assert health["ok"] is True
    assert health["weights_sum"] == 100.0
    assert departments.health()["ok"] is True
    assert studio.metrics()["builds"] >= 1
    assert dept_studio.metrics()["file_cache_entries"] >= 0

    from nomorals.tools.godtier import register

    registered = {}

    class Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(Registry())
    result = registered["godtier_scorecard"](action="health")
    assert result["ok"] is True
    assert result["health"]["department"] == "godtier"
    assert result["departments_health"]["ok"] is True


def test_godtier_learning_true_labels(tree, monkeypatch):
    captured = []
    import nomorals.core.department_learning as dl

    monkeypatch.setattr(
        dl, "record_outcome",
        lambda dept, action, success, **kw: captured.append(
            (dept, action, success, kw.get("status")))
        or {"recorded": True})
    build_scorecard(tree)
    assert ("godtier", "build_scorecard", True, None) in captured
    with pytest.raises(FileNotFoundError):
        build_scorecard(tree / "missing")
    assert ("godtier", "build_scorecard", False, "errored") in captured
    build_departments(tree, workers=1)
    assert ("godtier", "build_departments", True, None) in captured


def test_godtier_self_proofs_and_cli(tree, capsys):
    proof = scorecard.self_proof(modules=140)
    assert proof["ok"] is True, proof["checks"]
    dept_proof = departments.self_proof(modules=140)
    assert dept_proof["ok"] is True, dept_proof["checks"]
    assert scorecard.main(["health"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert departments.main(["health"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert scorecard.main(
        ["summary", "--root", str(tree), "--workers", "2"]) == 0
    assert "GOD-TIER SCORECARD STUDIO" in capsys.readouterr().out


def test_standalone_scripts(tmp_path):
    env = {**os.environ, "NM_HOME": str(tmp_path),
           "HOME": str(tmp_path)}
    repo = Path(__file__).resolve().parent.parent
    for script in ("nomorals/godtier/scorecard.py",
                   "nomorals/godtier/departments.py",
                   "nomorals/organs.py"):
        proc = subprocess.run(
            [sys.executable, script, "health"], cwd=repo, env=env,
            capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, (script, proc.stderr)
        assert json.loads(proc.stdout)["ok"] is True


def test_learning_wiring_counts_wrapper_call_sites():
    wiring = evidence.LearningWiring("demo")
    wiring.scan("nomorals/demo.py", '''
from ..core.department_learning import record_outcome


def _record_outcome(action, success, **kw):
    return record_outcome("demo", action, success, **kw)


def run():
    try:
        _record_outcome("run", True)
    except Exception:
        _record_outcome("run", False, status="errored")
        raise
''')
    found = wiring.evidence()
    assert found["record_calls"] == 3  # wrapper def + 2 call sites
    assert found["success_evidence"] >= 1
    assert found["failure_evidence"] >= 1
    assert found["calls_in_except"] == 1


def test_resolve_workers_env(monkeypatch):
    monkeypatch.setenv("NM_GODTIER_WORKERS", "3")
    assert studio.resolve_workers(None, files=1000) == 3
    assert studio.resolve_workers(1, files=1000) == 1
    assert studio.resolve_workers(8, files=10) == 1  # small scan
    monkeypatch.setenv("NM_GODTIER_WORKERS", "bogus")
    assert studio.resolve_workers(None, files=1000) >= 1


# ── organs corporation ────────────────────────────────────────────────
def test_organs_emit_drain_fifo_and_validation():
    db = ShimDB()
    assert organs.emit(db, "research", "wisdom", "finding",
                       {"n": 1}) == 1
    ids = organs.emit_many(db, [
        {"src": "a", "dst": "wisdom", "kind": "k",
         "payload": {"n": n}} for n in (2, 3)])
    assert ids == [2, 3]
    assert organs.pending_count(db, "wisdom") == 3
    assert [e["payload"]["n"] for e in organs.peek(db, "wisdom")] == \
        [1, 2, 3]
    assert organs.pending_count(db, "wisdom") == 3  # peek is free
    got = organs.drain(db, "wisdom", limit=2)
    assert [e["payload"]["n"] for e in got] == [1, 2]
    assert organs.drain(db, "wisdom")[0]["payload"]["n"] == 3
    assert organs.drain(db, "wisdom") == []
    with pytest.raises(ValueError):
        organs.emit(db, "", "wisdom", "k", {})
    with pytest.raises(TypeError):
        organs.emit(db, "a", "wisdom", "k", {"bad": object()})
    # Batch validation is atomic: nothing lands past a poison entry.
    with pytest.raises(ValueError):
        organs.emit_many(db, [
            {"src": "a", "dst": "x", "kind": "k", "payload": {}},
            {"src": "", "dst": "x", "kind": "k", "payload": {}}])
    assert organs.pending_count(db, "x") == 0


def test_organs_atomic_drain_exactly_once_under_concurrency():
    db = ShimDB()
    organs.emit_many(db, [
        {"src": "a", "dst": "b", "kind": "k", "payload": {"n": n}}
        for n in range(60)])
    claimed: list[int] = []
    lock = threading.Lock()

    def tick():
        while True:
            batch = organs.drain(db, "b", limit=3)
            if not batch:
                return
            with lock:
                claimed.extend(e["payload"]["n"] for e in batch)

    threads = [threading.Thread(target=tick) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(claimed) == list(range(60))  # no dup, no loss


def test_organs_release_dead_letter_replay_compact():
    db = ShimDB()
    organs.emit(db, "a", "b", "poison", {"n": 9})
    organs.emit(db, "a", "b", "good", {"n": 1})
    event = organs.drain(db, "b", limit=1)[0]
    assert organs.release(db, event) is True
    assert organs.release(db, event) is False  # double-release refused
    again = organs.drain(db, "b", limit=1)[0]
    assert again["payload"]["_drain_attempts"] == 1
    assert organs.dead_letter(db, again, reason="poison") is True
    review = organs.dead_letter_review(db)
    assert len(review) == 1 and review[0]["reason"] == "poison"
    assert organs.health(db)["status"] == "degraded-dead-letters"
    # Compaction keeps pending + dead, drops consumed history.
    organs.drain(db, "b")  # consume the good one
    assert organs.compact(db)["removed"] == 1
    assert len(organs.dead_letter_review(db)) == 1
    assert organs.replay_dead_letters(db)["replayed"] == 1
    assert organs.pending_count(db, "b") == 1
    recovered = organs.drain(db, "b")[0]
    assert recovered["payload"]["n"] == 9
    assert recovered["payload"]["_drain_attempts"] == 0


def test_organs_dispatch_parallel_order_owner_poison():
    db = ShimDB()
    organs.emit_many(db, [
        {"src": "p", "dst": f"topic{t}", "kind": "work",
         "payload": {"n": n}}
        for t in range(5) for n in range(6)])
    organs.emit(db, "p", "owner", "work", {"n": -1})
    handled: dict[str, list[int]] = {}
    lock = threading.Lock()
    inflight = [0]
    peak = [0]

    def handler(event):
        with lock:
            inflight[0] += 1
            peak[0] = max(peak[0], inflight[0])
        time.sleep(0.005)
        with lock:
            inflight[0] -= 1
            handled.setdefault(event["dst"], []).append(
                event["payload"]["n"])

    started = time.perf_counter()
    result = organs.dispatch(db, handler, workers=6, limit=100)
    elapsed = time.perf_counter() - started
    assert result["delivered"] == 31
    assert all(handled[f"topic{t}"] == list(range(6))
               for t in range(5))
    assert handled["owner"] == [-1]
    # Structural parallelism proof (peak in-flight across lanes),
    # not a wall-clock bound a loaded box breaks; elapsed only
    # has to beat the serial shape (31 x 0.005).
    assert peak[0] >= 4, f"dispatch did not parallelise: peak {peak[0]}"
    assert elapsed < 31 * 0.005, "parallel, no HOL blocking"
    # Fair-share limit: total claimed never exceeds the budget and
    # no destination starves.
    organs.emit_many(db, [
        {"src": "p", "dst": f"d{t}", "kind": "k", "payload": {"n": n}}
        for t in range(4) for n in range(10)])
    seen: dict[str, int] = {}

    def counting(event):
        with lock:
            seen[event["dst"]] = seen.get(event["dst"], 0) + 1

    result = organs.dispatch(db, counting, workers=4, limit=8)
    assert result["delivered"] == 8
    assert all(seen.get(f"d{t}", 0) >= 1 for t in range(4))
    # Poison: bounded retry then dead-letter, others unaffected.
    organs.emit(db, "p", "bad", "k", {"n": 99})
    for _ in range(3):
        organs.dispatch(
            db, lambda e: (_ for _ in ()).throw(ValueError("x")),
            dst="bad", max_attempts=3)
    assert len(organs.dead_letter_review(db)) == 1
    assert organs.dispatch(db, None, dst="d0")["unrouted"] >= 0


def test_organs_both_mode_merge_no_loss_no_double(tmp_path,
                                                  monkeypatch):
    db = ShimDB(tmp_path / "nomorals.db")
    monkeypatch.setenv("NM_ORGAN_BUS_MODE", "both")
    monkeypatch.setenv("NM_ORGAN_BUS_PATH",
                       str(tmp_path / "events.jsonl"))
    organs.reset_organ_bus_cache()
    organs.emit(db, "research", "wisdom", "finding", {"n": 1})
    organs.emit(db, "research", "wisdom", "finding", {"n": 2})
    # A persisted-only event (written straight to the JSONL bus).
    bus = organs._persisted_bus(db)
    bus.publish(src="external", dst="wisdom", kind="finding",
                payload={"n": 3})
    # Pending: 2 sqlite + 1 persisted-only; mirrors not double-counted.
    assert organs.pending_count(db, "wisdom") == 3
    # Cap below total: overflow must stay pending, never dropped.
    first = organs.drain(db, "wisdom", limit=1)
    assert len(first) == 1
    rest = organs.drain(db, "wisdom", limit=10)
    assert sorted(e["payload"]["n"] for e in first + rest) == [1, 2, 3]
    assert organs.pending_count(db, "wisdom") == 0
    # Dispatch in both mode delivers each event exactly once.
    organs.emit(db, "a", "brain", "k", {"n": 7})
    bus.publish(src="external", dst="brain", kind="k",
                payload={"n": 8})
    seen: list[int] = []
    result = organs.dispatch(db, lambda e: seen.append(
        e["payload"]["n"]), dst="brain")
    assert result["delivered"] == 2
    assert sorted(seen) == [7, 8]
    assert organs.pending_count(db, "brain") == 0
    organs.reset_organ_bus_cache()


def test_organs_configure_validation_and_health():
    with pytest.raises(ValueError):
        organs.configure_organ_bus(mode="bogus")
    assert organs.configure_organ_bus(mode="sqlite")["mode"] == "sqlite"
    organs.configure_organ_bus(clear=True)
    db = ShimDB()
    organs.emit(db, "a", "b", "k", {})
    report = organs.health(db)
    assert report["ok"] is True
    assert report["stats"]["sqlite"]["pending"] == 1
    assert organs.pending_by_dst(db) == {"b": 1}
    assert organs.metrics()["emitted"] >= 1
    assert organs.stats(db)["mode"] == "sqlite"


def test_organs_learning_true_labels(monkeypatch):
    captured = []
    import nomorals.core.department_learning as dl

    monkeypatch.setattr(
        dl, "record_outcome",
        lambda dept, action, success, **kw: captured.append(
            (dept, action, success, kw.get("status")))
        or {"recorded": True})
    db = ShimDB()
    organs.emit(db, "a", "b", "k", {"n": 1})
    assert ("organs", "emit", True, None) in captured
    assert organs.drain(db, "b")
    assert ("organs", "drain", True, None) in captured

    class BrokenDB(ShimDB):
        def execute(self, sql, params=()):
            raise RuntimeError("disk gone")

    with pytest.raises(RuntimeError):
        organs.emit(BrokenDB(), "a", "b", "k", {})
    assert ("organs", "emit", False, "errored") in captured


def test_organs_qa_and_self_proof():
    qa = organs.qa_self_check()
    assert qa["ok"] is True, qa["checks"]
    proof = organs.self_proof(topics=5, per_topic=5,
                              handler_sleep_s=0.005)
    assert proof["ok"] is True, proof
    assert proof["per_topic_ordering"] is True
    assert proof["head_of_line_blocking"] is False
    assert proof["speed"]["speedup"] > 1
    assert organs.main(["qa"]) == 0
