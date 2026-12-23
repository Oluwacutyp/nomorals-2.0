"""Wave 7 worker A: codews + preferences departments to corporation grade.

Covers the department organs (specialist registry, capability
invariant, profile sizing with owner override, parallel priority
lanes with per-key FIFO + reserved owner lane, learning with true
labels, metrics/health/doctor/QA, standalone proof, speed proof),
the learning wiring on the real operations, and every bug fixed
in the audit. Isolated: temp NM_HOME, temp stores/repos, no
network/credentials/model.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Learning ledger + stores land in a temp home, never real."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    yield


# ---------------------------------------------------------------------------
# Shared corporation shape (both departments)
# ---------------------------------------------------------------------------

def _depts():
    from nomorals.codews import department as codews
    from nomorals.preferences import department as prefs

    return [("codews", codews, "NM_CODEWS"),
            ("preferences", prefs, "NM_PREFERENCES")]


def test_registry_owns_every_capability():
    for name, dept, _env in _depts():
        registry = dept.specialist_registry()
        assert registry["department"] == name
        assert registry["unowned_capabilities"] == []
        assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
        assert len(registry["specialists"]) >= 8
        for spec in registry["specialists"]:
            assert spec["entrypoint"].startswith(f"nomorals.{name}")
            assert spec["capabilities"] and spec["backends"]


def test_capability_invariant_and_owner_override(monkeypatch):
    for _name, dept, env in _depts():
        matrix = dept.capability_matrix()
        assert matrix["capability_invariant_holds"] is True
        for kind in dept.PROFILE_KINDS:
            assert matrix["profiles"][kind]["capabilities"] == list(
                dept.CAPABILITIES)
        sizing_fn = getattr(dept, f"{dept.DEPARTMENT}_sizing")
        monkeypatch.setenv(f"{env}_WORKERS", "64")
        monkeypatch.setenv(f"{env}_OWNER_RESERVE", "8")
        sizing = sizing_fn("termux")
        assert sizing["workers"] == 64  # owner override, unlimited
        assert sizing["owner_reserve"] == 8
        assert sizing["capabilities"] == list(dept.CAPABILITIES)
        monkeypatch.delenv(f"{env}_WORKERS")
        monkeypatch.delenv(f"{env}_OWNER_RESERVE")


def test_learning_true_labels():
    from nomorals.core.department_learning import classify_outcome

    assert classify_outcome(False, "x", "errored") == "errored"
    assert classify_outcome(False, "", "denied") == "denied"
    assert classify_outcome(True, "", "permission") == "permission"
    assert classify_outcome(False, "", "stale") == "stale"
    for _name, dept, _env in _depts():
        record = getattr(dept, f"record_{dept.DEPARTMENT}_outcome")
        denied = record("probe", False, detail="owner-only surface",
                        status="denied")
        assert denied["label"] == "denied"
        assert denied["success"] is False
        stats = dept.learning_stats()
        assert stats["shared_available"] is True
        assert stats["shared"]["access"]["denied"] >= 1
        # Denied never counts as department failure or success.
        assert stats["shared"]["failures"] == 0
        assert "evolution_targets" in stats


def test_owner_lane_not_starved_and_per_key_fifo():
    for _name, dept, _env in _depts():
        pipeline_cls = (dept.CodewsPipeline
                        if dept.DEPARTMENT == "codews"
                        else dept.PreferencesPipeline)
        with pipeline_cls(workers=4, owner_reserve=1) as pipe:
            blockers = [pipe.submit(lambda: time.sleep(0.5),
                                    background=True)
                        for _ in range(8)]
            time.sleep(0.05)
            started = time.perf_counter()
            result = pipe.submit(lambda: "owner-done",
                                 owner=True).result(timeout=5)
            owner_wait = time.perf_counter() - started
            assert result == "owner-done"
            assert owner_wait < 0.3
            for blocker in blockers:
                blocker.result(timeout=5)  # background not starved
        order: list[int] = []
        lock = threading.Lock()

        def job(i: int) -> None:
            time.sleep(0.02 * (3 - i % 3))
            with lock:
                order.append(i)

        with pipeline_cls(workers=4, owner_reserve=1) as pipe:
            futures = [pipe.submit(lambda i=i: job(i), key="same-key")
                       for i in range(6)]
            for future in futures:
                future.result(timeout=5)
        assert order == list(range(6))


def test_circuit_breaker_retry_fallback():
    for _name, dept, _env in _depts():
        pipeline_cls = (dept.CodewsPipeline
                        if dept.DEPARTMENT == "codews"
                        else dept.PreferencesPipeline)
        with pipeline_cls(workers=2, owner_reserve=1) as pipe:
            attempts = {"n": 0}

            def flaky():
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise RuntimeError("connection timeout")
                return "live"

            assert pipe.run_stage("fetch", "seam", flaky,
                                  retries=3) == "live"
            assert attempts["n"] == 3

            def dead():
                raise RuntimeError("boom")

            assert pipe.run_stage("fetch", "dead-seam", dead,
                                  fallback=lambda: "fallback") == "fallback"
            breaker = pipe.breaker("dead-seam")
            for _ in range(5):
                breaker.record_failure()
            assert breaker.status()["state"] == "open"
            assert pipe.run_stage("fetch", "dead-seam", dead,
                                  fallback=lambda: "fallback") == "fallback"
            breaker.reset()  # owner override
            assert breaker.status()["state"] == "closed"


def test_doctor_qa_status_dispatch_and_main(capsys):
    for _name, dept, _env in _depts():
        assert dept.qa_self_check()["ok"] is True
        assert dept.doctor()["ok"] is True
        assert dept.health()["ok"] is True
        status = dept.department_status()
        assert status["registry"]["unowned_capabilities"] == []
        assert status["tool_spec"]["department_actions"]
        run = getattr(dept, f"run_{dept.DEPARTMENT}_department")
        out = run("health")
        assert out["ok"] is True and out["action"] == "health"
        with pytest.raises(ValueError):
            run("nope")
        assert dept.main(["self-test"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is True and payload["standalone"] is True
        assert dept.main(["doctor"]) == 0
        capsys.readouterr()


def test_tool_register_surface():
    class _Registry:
        def __init__(self):
            self.tools = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    from nomorals.tools.codews_department import register as reg_codews
    from nomorals.tools.preferences_department import (
        register as reg_prefs)

    for register, tool_name in ((reg_codews, "codews_department"),
                                (reg_prefs, "preferences_department")):
        registry = _Registry()
        register(registry)
        tool = registry.tools[tool_name]
        assert tool("health")["ok"] is True
        assert tool("metrics")["ok"] is True
        assert tool("learning")["ok"] is True
        assert tool("qa")["ok"] is True
        assert tool("bogus")["ok"] is False


def test_speed_proof_parallel_and_owner_lane():
    for _name, dept, _env in _depts():
        proof = dept.speed_proof(24, workers=8)
        assert proof["batch_ok"] == 24
        assert proof["lane_batch_s"] < proof["serial_s"]
        assert proof["speedup"] > 2
        assert proof["owner_wait_s_under_saturation"] < 0.3
        assert proof["owner_result"] == "owner-done"


# ---------------------------------------------------------------------------
# Codews department operations + fixed bugs
# ---------------------------------------------------------------------------

def test_codews_batch_jobs_and_failure_isolation():
    from nomorals.codews import department as dept

    jobs = dept.synthetic_jobs(8)
    with dept.CodewsPipeline(workers=4, owner_reserve=1) as pipe:
        batch = pipe.batch(lambda job: dept.run_job(job), jobs,
                           keys=[f"chat-{i % 3}" for i in range(8)])
    assert len(batch) == 8
    assert all(row["ok"] for row in batch)
    bad = dept.run_job({"kind": "compute", "query": ""})
    assert bad["ok"] is False
    stats = dept.learning_stats()["shared"]
    assert stats["successes"] >= 1
    assert stats["failures"] >= 1  # empty query = failure, true label


def test_codews_compute_bugs_fixed():
    from nomorals.codews.compute import compute_answer

    # "..% of 100" raised InvalidOperation out of the never-raises API.
    assert compute_answer("..% of 100").ok is False
    # Negative temperatures could not convert at all.
    comp = compute_answer("-40 f to c")
    assert comp.ok is True and comp.result == "-40"
    # Nested power built a million-digit int and crashed formatting.
    assert compute_answer("(10**1000)**1000").ok is False
    assert compute_answer("0.1 + 0.2").result == "0.3"


def test_codews_detect_stack_robust_and_pruned(tmp_path):
    from nomorals.codews.run import detect_stack

    (tmp_path / "package.json").write_text('["not", "a", "dict"]')
    stack = detect_stack(tmp_path)  # used to raise AttributeError
    assert stack["language"] == "node"
    (tmp_path / "package.json").write_text(
        '{"scripts": "oops", "dependencies": [1, 2]}')
    assert detect_stack(tmp_path)["test"] is None
    # Test files buried in .venv must not mark the stack python.
    venv = tmp_path / ".venv" / "lib"
    venv.mkdir(parents=True)
    (venv / "test_hidden.py").write_text("def test_x(): pass\n")
    (tmp_path / "package.json").unlink()
    assert detect_stack(tmp_path)["language"] == "unknown"
    (tmp_path / "test_real.py").write_text("def test_x(): pass\n")
    assert detect_stack(tmp_path)["language"] == "python"


def test_codews_workspace_duplicate_push_and_probe_cache(tmp_path):
    from nomorals.codews.workspace import CodeWorkspace

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config",
                    "user.email", "t@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config",
                    "user.name", "Test"], check=True)
    (tmp_path / "a.txt").write_text("hello\n")
    ws = CodeWorkspace(tmp_path)
    committed = ws.commit("first")
    assert committed["committed"] is True
    # set_upstream exists on the surviving push() definition.
    import inspect

    assert "set_upstream" in inspect.signature(ws.push).parameters
    assert ws._git_verified is True  # probe cached, not per-op
    from nomorals.codews import department as dept

    snap = dept.workspace_snapshot(str(tmp_path))
    assert snap["ok"] is True
    assert snap["status"]["branch"]
    assert snap["log"][0]["message"] == "first"


def test_codews_patch_cumulative_same_file(tmp_path):
    from nomorals.codews.patch import apply_edit_blocks, apply_patch

    (tmp_path / "a.txt").write_text("one\ntwo\n")
    blocks = (
        "a.txt\n<<<<<<< SEARCH\none\n=======\nONE\n>>>>>>> REPLACE\n"
        "a.txt\n<<<<<<< SEARCH\nONE\n=======\n1\n>>>>>>> REPLACE\n")
    dry = apply_edit_blocks(blocks, dry_run=True, root=tmp_path)
    assert all(r["ok"] for r in dry)  # dry-run == real apply now
    real = apply_edit_blocks(blocks, dry_run=False, root=tmp_path)
    assert all(r["ok"] for r in real)
    assert (tmp_path / "a.txt").read_text() == "1\ntwo\n"

    (tmp_path / "b.txt").write_text("x\n")
    diff = ("--- a/b.txt\n+++ b/b.txt\n@@ -1 +1 @@\n-x\n+y\n"
            "--- a/b.txt\n+++ b/b.txt\n@@ -1 +1 @@\n-y\n+z\n")
    results = apply_patch(diff, dry_run=False, root=tmp_path)
    assert all(r["ok"] for r in results)
    assert (tmp_path / "b.txt").read_text() == "z\n"


def test_codews_explanation_store_thread_safe_and_recovery(tmp_path):
    from nomorals.codews.explain import ExplanationStore

    path = tmp_path / "expl.json"
    path.write_text("{corrupt")
    store = ExplanationStore(path)
    assert store.recovered_from_corruption is True
    assert store.corrupt_backup and os.path.exists(store.corrupt_backup)
    store._data["explanations"]["bad"] = {"foo": 1}
    assert store.list()  # malformed row no longer KeyErrors

    def save(i: int) -> None:
        store.save({"explanation_id": f"id{i}", "command": "ls",
                    "created_at": "t"})

    threads = [threading.Thread(target=save, args=(i,))
               for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    reopened = ExplanationStore(path)
    assert len(reopened.list()) >= 16


def test_codews_textfmt_csv_bugs_fixed():
    from nomorals.codews.textfmt import convert, validate

    dup = convert("a,a\n1,2\n", "csv", "json")
    assert dup.ok is False  # was silently dropping a column
    assert "duplicate" in dup.error
    ragged = validate("a,b\n\n1\n", "csv")
    assert ragged.ok is False
    assert ragged.diagnostics[0].line == 3  # real line, not filtered


def test_codews_man_corpus_parallel_ingest_and_like_escape(tmp_path):
    from nomorals.codews.man_corpus import ManCorpus

    man1 = tmp_path / "man" / "man1"
    man1.mkdir(parents=True)
    for i in range(6):
        (man1 / f"cmd{i}.1").write_text(
            f'.TH CMD{i} 1\n.SH NAME\ncmd{i} \\- synthetic {i}\n'
            ".SH OPTIONS\n.TP\n"
            f"\\fB\\-\\-flag\\-{i}\\fR\nDoes thing {i}.\n"
            ".TP\n\\fB\\-\\-under_score\\fR\nUnderscored flag.\n")
    corpus = ManCorpus(tmp_path / "corpus.sqlite")
    try:
        stats = corpus.ingest([tmp_path / "man"])
        assert stats["pages"] == 6
        assert corpus.status()["pages"] == 6
        assert corpus.status()["options"] >= 6
        page, record = corpus.find_option("--under_score", "cmd0")
        assert page is not None and record is not None
        # Wildcard flag must not match literally-different options.
        page, record = corpus.find_option("--underXscore", "cmd0")
        assert record is None
        again = corpus.ingest([tmp_path / "man"])
        assert again["skipped"] == 6  # incremental ingest intact
    finally:
        corpus.close()


def test_codews_learning_wired_into_real_ops():
    from nomorals.codews import department as dept
    from nomorals.codews.compute import compute_answer
    from nomorals.codews.textfmt import transform

    assert compute_answer("2 + 2").result == "4"
    assert compute_answer("not a computation at all ???").ok is False
    assert transform('{"a":1}', operation="beautify",
                     format_in="json").ok is True
    actions = dept.metrics()["actions"]
    assert actions["compute"]["success"] >= 1
    assert actions["compute"]["failure"] >= 1
    assert actions["textfmt_beautify"]["success"] >= 1


# ---------------------------------------------------------------------------
# Preferences department operations + fixed bugs
# ---------------------------------------------------------------------------

def test_preferences_teach_rank_and_person_isolation():
    from nomorals.preferences import department as dept
    from nomorals.preferences.feedback import record_signal, suggest
    from nomorals.preferences.store import PreferenceStore

    taught = dept.teach_and_rank()
    assert taught["ok"] is True
    assert taught["reader_order"][0] == "synthetic-afrobeats"
    store = PreferenceStore()
    try:
        record_signal(store, "music", {"genre": "jazz"}, True,
                      person_id="member")
        record_signal(store, "music", {"genre": "rock"}, True)
        rows = suggest(store, "music",
                       [{"genre": "rock"}, {"genre": "jazz"}],
                       person_id="member")
        # Was ranked by the OWNER's weights (person_id dropped).
        assert rows[0]["item"]["genre"] == "jazz"
        assert rows[0]["score"] == 1.0
    finally:
        store.close()


def test_preferences_zero_feedback_is_not_disapproval():
    from nomorals.preferences.feedback import (
        _feedback_to_bool, learn_from_representation)
    from nomorals.preferences.store import PreferenceStore

    assert _feedback_to_bool(0) is None
    assert _feedback_to_bool(0.0) is None
    assert _feedback_to_bool("0") is None
    assert _feedback_to_bool(1) is True
    assert _feedback_to_bool(-1) is False
    assert _feedback_to_bool(True) is True
    assert _feedback_to_bool(False) is False
    store = PreferenceStore()
    try:
        out = learn_from_representation(store, [
            {"domain": "music", "owner_feedback": 0,
             "item": {"genre": "jazz"}}])
        assert out["recorded"] == 0 and out["skipped"] == 1
        assert store.get_weights("music") == {}
    finally:
        store.close()


def test_preferences_store_parent_wal_corrupt_and_atomic(tmp_path):
    from nomorals.preferences.feedback import record_signal
    from nomorals.preferences.store import PreferenceStore

    # Parent directory creation (used to raise OperationalError).
    path = tmp_path / "sub" / "deep" / "prefs.sqlite"
    store = PreferenceStore(str(path))
    try:
        record_signal(store, "music",
                      {"genre": "jazz", "energy": "high"}, True)
        assert store.signal_counts()["music"] == 1
        mode = store._conn.execute(
            "PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
        # Concurrent increments are not lost.
        def bump() -> None:
            for _ in range(25):
                store.update_weight("music", "genre", "jazz", 1.0)

        threads = [threading.Thread(target=bump) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert store.get_weight("music", "genre", "jazz") == 101.0
    finally:
        store.close()

    json_path = tmp_path / "prefs.json"
    json_path.write_text("{corrupt")
    json_store = PreferenceStore(str(json_path))
    assert json_store.recovered_from_corruption is True
    assert json_store.corrupt_backup
    assert os.path.exists(json_store.corrupt_backup)
    record_signal(json_store, "music", {"genre": "jazz"}, True)
    assert json_store.get_weight("music", "genre", "jazz") == 1.0


def test_preferences_reader_weights_fetched_once():
    from nomorals.preferences.feedback import record_signal
    from nomorals.preferences.reader import rank_candidates
    from nomorals.preferences.store import PreferenceStore

    store = PreferenceStore()
    try:
        record_signal(store, "music", {"genre": "jazz"}, True)
        selects = {"n": 0}

        def trace(sql: str) -> None:
            if "FROM preferences" in sql:
                selects["n"] += 1

        store._conn.set_trace_callback(trace)
        try:
            candidates = [{"genre": "rock"}, {"genre": "jazz"}] * 10
            ranked = rank_candidates("music", candidates, store=store)
        finally:
            store._conn.set_trace_callback(None)
        assert ranked[0]["genre"] == "jazz"
        # Weights DB-read once (store cache), not per candidate.
        assert selects["n"] <= 1
        # Cache invalidates on mutation: new taste is seen at once.
        record_signal(store, "music", {"genre": "rock"}, True)
        record_signal(store, "music", {"genre": "rock"}, True)
        ranked = rank_candidates("music", candidates, store=store)
        assert ranked[0]["genre"] == "rock"
    finally:
        store.close()


def test_preferences_batch_record_per_key_fifo():
    from nomorals.preferences import department as dept
    from nomorals.preferences.store import PreferenceStore

    store = PreferenceStore()
    try:
        signals = [
            {"domain": "music", "item": {"genre": "jazz"},
             "approve": True, "person_id": "member"}
            for _ in range(6)
        ] + [
            {"domain": "books", "item": {"genre": "scifi"},
             "approve": True, "person_id": "owner"}
            for _ in range(6)
        ]
        results = dept.batch_record(signals, store=store)
        assert all(r["recorded"] for r in results)
        assert store.get_weight(
            "music", "genre", "jazz", "member") == 6.0
        assert store.get_weight("books", "genre", "scifi") == 6.0
        assert store.signal_counts("member")["music"] == 6
    finally:
        store.close()


def test_preferences_learning_wired_into_real_ops():
    from nomorals.preferences import department as dept
    from nomorals.preferences.feedback import record_signal, suggest
    from nomorals.preferences.reader import rank_candidates
    from nomorals.preferences.store import PreferenceStore

    store = PreferenceStore()
    try:
        record_signal(store, "music", {"genre": "jazz"}, True)
        record_signal(store, "nope", {"genre": "jazz"}, True)
        suggest(store, "music", [{"genre": "jazz"}])
        rank_candidates("music", [{"genre": "jazz"},
                                  {"genre": "rock"}], store=store)
    finally:
        store.close()
    actions = dept.metrics()["actions"]
    assert actions["record_signal"]["success"] >= 1
    assert actions["record_signal"]["failure"] >= 1
    assert actions["suggest"]["success"] >= 1
    assert actions["rank_candidates"]["success"] >= 1
    stats = dept.learning_stats()["shared"]
    assert stats["successes"] >= 1 and stats["failures"] >= 1
