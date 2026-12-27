"""Wave 11A: api + cognition + integrations department completeness.

Real-bug regressions + corporation organs + speed/starvation proofs.
Isolated: temp DBs/dirs, fake callables, no network/credentials.
"""
from __future__ import annotations

import io
import json
import threading
import time

import pytest

# ---------------------------------------------------------------- cognition

def _db(tmp_path):
    from nomorals.storage.db import Database

    return Database(str(tmp_path / "cog.db"))


def test_trajectory_import_rules_idempotent_and_skips_bad(tmp_path):
    from nomorals.cognition.trajectories import TrajectoryStore

    src = TrajectoryStore(_db(tmp_path))
    src.record(task_kind="chat", capability="a", success=False,
               error="TimeoutError: slow", sync=True)
    src.add_fingerprint_rule("substring", "TimeoutError", "timeout")
    path = tmp_path / "sub" / "export.json"
    src.export_json(path)  # parent dir created, atomic write
    dst = TrajectoryStore(_db(tmp_path / "x"))
    first = dst.import_json(path)
    second = dst.import_json(path)
    assert first["rules"] == second["rules"] == 1
    assert len(dst.fingerprint_rules()) == 1  # no duplication on restore
    payload = json.loads(path.read_text())
    payload["trajectories"].append({"id": "bad", "latency_s": "NaN-ish"})
    payload["trajectories"].append("not-a-dict")
    path.write_text(json.dumps(payload))
    out = dst.import_json(path)
    assert out["skipped"] == 2 and out["trajectories"] == 1


def test_trajectory_rank_one_query_and_kind_validation(tmp_path):
    from nomorals.cognition.trajectories import TrajectoryStore

    store = TrajectoryStore(_db(tmp_path))
    for i in range(6):
        store.record(task_kind="t", capability="c", model_id="good",
                     success=True, sync=True)
        store.record(task_kind="t", capability="c", model_id="bad",
                     success=False, error="ValueError: x", sync=True)
    assert store.rank("t", "c", ["bad", "good", "good"])[0] == "good"
    best, details = store.recommend("t", "c", ["bad", "good"],
                                    strategy="wilson")
    assert best == "good" and details["candidates"]["good"]["n"] == 6
    with pytest.raises(ValueError):
        store.rank("t", "c", ["good"], kind="bogus")
    with pytest.raises(ValueError):
        store.trend("t", "c", window_days=0)


def test_thinking_remember_idempotent_and_terminal_guard(tmp_path):
    from nomorals.cognition.thinking import ThinkingStore, make_plan
    from nomorals.cognition.trajectories import TrajectoryStore

    store = ThinkingStore(TrajectoryStore(_db(tmp_path)))
    plan = store.new_plan("goal", ["a", "b"], task_kind="m",
                          capability="c")
    store.act(plan.id, 0, "write", True)
    assert store.remember(plan.id)["trajectories_written"] == 1
    assert store.remember(plan.id)["trajectories_written"] == 0
    with pytest.raises(ValueError):
        store.act(plan.id, 1, "write", True)  # no resurrection
    empty = store.new_plan("later", ["x"])
    assert store.remember(empty.id)["trajectories_written"] == 0
    assert store.plan(empty.id).status == "planned"  # not graded done
    with pytest.raises(ValueError):
        make_plan("g", ["s"], predicted_confidence=float("nan"))


def test_calibration_single_pass_numbers_and_prune(tmp_path):
    from nomorals.cognition.calibration import CalibrationStore

    cal = CalibrationStore(_db(tmp_path))
    rows = [("chat", "m", 0.9, i < 5, time.time()) for i in range(10)]
    rows.append(("chat", "m", 2.0, True, time.time()))  # invalid, skipped
    assert cal.record_many(rows) == 10
    assert cal.calibration_gap("chat", "m") == pytest.approx(0.4)
    snap = cal.as_dict()["chat::m"]
    assert snap["n"] == 10
    assert snap["brier"] == pytest.approx(cal.brier_score("chat", "m"))
    assert snap["calibrated_brier"] == pytest.approx(
        cal.calibrated_brier("chat", "m"))
    assert "overconfident" in cal.summary()
    with pytest.raises(ValueError):
        cal.calibrated_confidence("chat", "m", float("inf"))
    cal.record("old", "m", 0.5, True,
               created_at=time.time() - 200 * 86400)
    assert cal.prune(90) == 1


def test_calibration_loop_stale_threshold_recovery(tmp_path):
    from nomorals.cognition.calibration_loop import calibrated_thresholds, run_calibration_loop_once
    from nomorals.cognition.trajectories import TrajectoryStore

    db = _db(tmp_path)
    store = TrajectoryStore(db)
    for i in range(6):
        store.record(task_kind="chat", capability="a", model_id="m",
                     success=i % 2 == 0, sync=True)
    out = run_calibration_loop_once(db)
    assert "chat::m" in out["thresholds"]
    assert "chat::m" in calibrated_thresholds(db)
    # Slice leaves the replay window: threshold must not govern forever.
    db.execute("DELETE FROM cog_trajectories")
    run_calibration_loop_once(db)
    assert calibrated_thresholds(db) == {}


def test_living_learning_true_labels_and_idempotent_lessons(tmp_path):
    from nomorals.cognition.living_learning import (
        extract_lessons,
        grade_slices,
        lessons,
        record_action,
    )

    db = _db(tmp_path)
    for i in range(10):
        record_action(db, kind="command", name="deploy",
                      success=i < 2, detail="boom", sync=True)
    record_action(db, kind="tool", name="shell", success=True,
                  status="denied", sync=True)
    record_action(db, kind="tool", name="shell", success=False,
                  status="permission", sync=True)
    record_action(db, kind="job", name="nightly", success=True,
                  status="stale", sync=True)
    slices = {(g["kind"], g["name"]): g for g in grade_slices(db)}
    assert slices[("command", "deploy")]["verdict"] in ("weak", "failing")
    assert ("tool", "shell") not in slices  # permission never success
    assert slices[("tool_access", "shell")]["n"] == 2
    assert slices[("job", "nightly")]["rate"] == 0.0  # stale = failure
    # Targeted slice query (dispatch hot path) agrees with full grade.
    one = grade_slices(db, kind="command", name="deploy")
    assert len(one) == 1 and one[0]["n"] == 10
    first = extract_lessons(db)
    second = extract_lessons(db)
    assert first and second == []  # hourly pass is idempotent
    assert len(lessons(db)) == len(first)


def test_living_learning_legacy_ledger_permission_not_success(tmp_path):
    from nomorals.cognition.living_learning import grade_slices

    db = _db(tmp_path)
    db.execute("CREATE TABLE tool_calls (tool TEXT, decision TEXT,"
               " created_at REAL)")
    now = time.time()
    for _ in range(9):
        db.execute("INSERT INTO tool_calls VALUES ('shell','allow',?)",
                   (now,))
    db.execute("INSERT INTO tool_calls VALUES ('shell','deny',?)", (now,))
    slices = {(g["kind"], g["name"]): g for g in grade_slices(db)}
    assert ("tool", "shell") not in slices
    assert slices[("tool_access", "shell")]["n"] == 10


def test_strategies_atomic_outcomes_parallel(tmp_path):
    from nomorals.cognition import strategies

    db = _db(tmp_path)
    strategies.promote_lesson(
        db, lesson={"kind": "command", "name": "deploy", "n": 0,
                    "rate": 0.0, "bound": 0.0},
        tactic="verify first", domains=["coding"])
    threads = [threading.Thread(
        target=lambda: strategies.record_outcome(
            db, name="deploy", success=True)) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rec = strategies.get_strategy(db, "deploy")
    assert rec["wins"] == 20 and rec["n"] == 20  # no lost updates
    assert strategies.match_strategies(db, domain="coding")[0][
        "name"] == "deploy"


def test_cognition_department_proof_and_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.cognition import department as dept

    proof = dept.self_proof()
    assert proof["ok"], proof["checks"]
    assert dept.qa_self_check()["ok"]
    assert dept.catalog()["specialist_count"] >= 20
    registered = {}

    class Registry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    fn = dept.register_tool(Registry())
    assert fn("catalog")["ok"] and fn("qa")["ok"]
    assert fn("bogus")["ok"] is False
    assert "cognition_department" in registered


# ------------------------------------------------------------- integrations

def test_market_batch_quotes_parallel_order_and_skip(monkeypatch):
    from nomorals.integrations import market_data as md

    def fake_quote(sym, market="crypto"):
        time.sleep(0.2)
        if sym == "BAD":
            raise md.MarketDataError("nope")
        return {"symbol": sym, "price": 1.0}

    monkeypatch.setattr(md, "quote", fake_quote)
    t0 = time.monotonic()
    out = md.batch_quotes(["BTC", "ETH", "BAD", "SOL", "ADA", "DOT"])
    elapsed = time.monotonic() - t0
    assert [q["symbol"] for q in out] == ["BTC", "ETH", "SOL", "ADA", "DOT"]
    assert elapsed < 0.9  # serial would be 1.2s


def test_mqtt_condition_wait_copy_and_topic_grammar():
    from nomorals.integrations.mqtt_client import MQTTBridge

    bridge = MQTTBridge(host="127.0.0.1", client_factory=lambda: None)
    assert bridge._topic_matches("a/+/c", "a/b/c")
    assert bridge._topic_matches("a/#", "a/b/c")
    assert not bridge._topic_matches("a/#/c", "a/b/c")
    timer = threading.Timer(
        0.05, lambda: bridge._handle_message(
            "zigbee2mqtt/lamp", b'{"state": "ON"}'))
    timer.start()
    t0 = time.monotonic()
    assert bridge.wait_for_state("lamp", "ON", timeout=2)
    assert time.monotonic() - t0 < 0.5
    state = bridge.device_state("lamp")
    state["state"] = "HACKED"
    assert bridge.device_state("lamp")["state"] == "ON"


def test_calendar_cursor_home_under_nm_home(tmp_path, monkeypatch):
    from nomorals.integrations import calendar_integration as cal

    monkeypatch.setattr(cal, "_SYNC_DB", None)
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    assert cal._sync_db_path() == str(tmp_path / "calendar" / "sync.db")


def test_integrations_department_proof_and_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.integrations import department as dept

    proof = dept.self_proof()
    assert proof["ok"], proof["checks"]
    assert dept.qa_self_check()["ok"]
    backends = dept.backends()
    assert all(b["available"] for group in backends.values()
               for b in group)
    out = dept.dispatch_batch(
        [{"name": "a", "fn": lambda: 1, "key": "acct"},
         {"name": "b", "fn": lambda: 2, "key": "acct"}], owner=True)
    assert out["ok"] and [r["result"] for r in out["results"]] == [1, 2]


# ---------------------------------------------------------------------- api

def test_mcp_batch_parallel_order_and_subscription_bound(monkeypatch):
    from nomorals.api.mcp_server import MCPServer, _Subscription

    monkeypatch.setenv("NM_MCP_SUBSCRIPTION_QUEUE", "3")
    sub = _Subscription("s1", {})
    for i in range(10):
        sub.offer({"i": i})
    assert sub.queue.qsize() == 3 and sub.dropped == 7
    assert sub.queue.get()["i"] == 7  # drop-oldest

    server = MCPServer()
    msgs = [{"jsonrpc": "2.0", "id": i, "method": "ping", "params": {}}
            for i in range(5)]
    out = server.handle_batch(msgs, lambda n: None)
    assert [r["id"] for r in out] == list(range(5))


def test_mcp_stdio_ping_not_starved_by_slow_tool(monkeypatch):
    from nomorals.api import mcp_server as mcp_mod

    server = mcp_mod.MCPServer()
    real_dispatch = server.dispatch

    def slow_dispatch(msg, emit, **kw):
        if isinstance(msg, dict) and msg.get("method") == "tools/call":
            time.sleep(0.6)
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {}}
        return real_dispatch(msg, emit, **kw)

    monkeypatch.setattr(server, "dispatch", slow_dispatch)
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "slow"}},
        {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}},
    ]
    stdin = io.BytesIO(b"".join(
        (json.dumps(m) + "\n").encode() for m in lines))
    stdout = io.BytesIO()
    assert server.run_stdio(stdin, stdout) == 0
    ids = [json.loads(line)["id"]
           for line in stdout.getvalue().splitlines() if line.strip()]
    assert ids[0] == 2  # ping answered before the slow tool finished


def test_acp_batch_and_stdio_cancel_not_blocked(monkeypatch):
    from nomorals.api.acp import ACPServer

    server = ACPServer()
    out = server.handle_batch(
        [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {}},
         {"jsonrpc": "2.0", "id": 2, "method": "session/new",
          "params": {}}],
        lambda n: None)
    assert [r["id"] for r in out] == [1, 2]

    real = server.handle_batch

    def slow_batch(msg, emit, **kw):
        if isinstance(msg, dict) and msg.get("method") == "session/prompt":
            time.sleep(0.6)
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {}}
        return real(msg, emit, **kw)

    monkeypatch.setattr(server, "handle_batch", slow_batch)
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "session/prompt",
         "params": {"sessionId": "s1"}},
        {"jsonrpc": "2.0", "method": "session/cancel",
         "params": {"sessionId": "s1"}},
        {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {}},
    ]
    stdin = io.BytesIO(b"".join(
        (json.dumps(m) + "\n").encode() for m in lines))
    stdout = io.BytesIO()
    t0 = time.monotonic()
    assert server.run_stdio(stdin, stdout) == 0
    assert time.monotonic() - t0 >= 0.6  # drained the prompt at EOF
    ids = [json.loads(line).get("id")
           for line in stdout.getvalue().splitlines() if line.strip()]
    assert ids[0] == 3  # initialize not blocked behind the prompt


def test_devon_job_terminal_final_and_orphan_recovery(tmp_path):
    from nomorals.api.devon_endpoints import JobStore

    store = JobStore(tmp_path)
    job = store.new("image", {})
    store.update(job["id"], status="cancelled")
    store.update(job["id"], status="completed", result={"file": "x"})
    assert store.get(job["id"])["status"] == "cancelled"
    orphan = store.new("video", {})
    store.update(orphan["id"], status="running")
    assert store.recover_orphans() == 1
    recovered = store.get(orphan["id"])
    assert recovered["status"] == "failed"
    assert recovered["error"]["code"] == "interrupted_by_restart"
    assert store.list()  # listing survives


def test_department_learning_true_labels(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.cognition import department as cog
    from nomorals.core import department_learning as dl
    from nomorals.integrations import department as integ

    cog.record_outcome("probe", True)
    cog.record_outcome("probe", False, status="denied")
    integ.record_outcome("probe", False, status="stale")
    dl.flush()
    stats = cog.learning_stats()["shared"]
    assert stats  # shared ledger knows the department
    assert cog.metrics()["calls"] >= 2
    assert integ.metrics()["failures"] >= 1
