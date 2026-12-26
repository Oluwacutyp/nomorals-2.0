"""Wave 216: mesh parity composition."""
from __future__ import annotations

import json
import math
import os
import sqlite3
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import (
    ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
from nomorals.mesh import (
    LocalTransport, MeshError, MeshTask, NodeRegistry, RetryPolicy,
    TaskNotFound)
from nomorals.storage.db import Database
from nomorals.tools.mesh import (
    MESH_QUERY_ACTIONS, format_mesh_query, mesh_is_write,
    mesh_query, mesh_sync, register)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_home_status_reads_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path / "home")
    out = mesh_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(MESH_QUERY_ACTIONS) == 46
    assert out["has_more"] and "dispatch" in out["post_only"]
    assert mesh_is_write("poll") and not mesh_is_write("nodes")
    names = []
    for offset in range(0, 46, 5):
        page = mesh_query("actions", context=ctx, limit=5,
                          offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(MESH_QUERY_ACTIONS)
    home = mesh_query("home", context=ctx)
    assert home["home"] == str(tmp_path / "home")
    assert home["home_exists"] is False
    errors = mesh_query("errors", context=ctx, query="node_unknown")
    assert [r["code"] for r in errors["errors"]] == ["node_unknown"]
    # Reads create nothing: a missing database is an empty mesh,
    # never a materialised one.
    status = mesh_query("status", context=ctx)
    assert status["db_present"] is False and status["nodes"] == 0
    assert mesh_query("nodes", context=ctx)["total"] == 0
    assert mesh_query("pending", context=ctx)["pending_count"] == 0
    missing = mesh_query("node", context=ctx, node="nope")
    assert missing["error_kind"] == "not_found"
    assert not (tmp_path / "home").exists()
    a = mesh_query("register", context=ctx, name="phone",
                   platform="termux", capabilities=["gpu"],
                   labels={"region": "eu"})
    assert a["ok"] and a["node"]["presence"] == "ready"
    mesh_query("register", context=ctx, name="laptop",
               platform="linux")
    listed = mesh_query("nodes", context=ctx, limit=1)
    assert listed["count"] == 1 and listed["total"] == 2
    page2 = mesh_query("nodes", context=ctx, limit=1, offset=1)
    assert page2["nodes"][0]["node_id"] != \
        listed["nodes"][0]["node_id"]
    selected = mesh_query("select", context=ctx,
                          capabilities=["gpu"],
                          labels={"region": "eu"})
    assert [n["name"] for n in selected["nodes"]] == ["phone"]
    assert mesh_query("status", context=ctx)["active_nodes"] == 2


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path / "home")
    cases = [
        ("bogus", {}),
        ("register", {"capabilities": "gpu"}),      # bare string
        ("register", {"labels": {"region": 3}}),
        ("dispatch", {"task_type": "x", "payload": "raw"}),
        ("dispatch", {"task_type": "x", "priority": True}),
        ("dispatch", {"task_type": "x", "priority": 1.5}),
        ("dispatch", {"task_type": "x", "delay": math.nan}),
        ("dispatch", {"task_type": "x", "max_attempts": 0}),
        ("dispatch", {"task_type": "x", "expire_after": 0}),
        ("dispatch", {"task_type": "x", "target_node": "n",
                      "target_capabilities": ["gpu"]}),
        ("poll", {"node": "n", "batch": 0}),        # never widened
        ("fail", {"job_id": "j", "retry": "false"}),
        ("prune", {"stale_after": 0}),
        ("nodes", {"payload": {"x": 1}}),           # silent-ignore
        ("complete", {"job_id": "j", "result": {"x": math.inf}}),
        ("dispatch", {"task_type": "x",
                      "retry_policy": {"non_retryable_errors": "bad"}}),
        ("register", {"name": 42}),
        ("nodes", {"hub_url": "ftp://example.invalid"}),
    ]
    for action, kwargs in cases:
        out = mesh_query(action, context=ctx, **kwargs)
        assert not out["ok"], (action, kwargs, out)
        assert out["error_kind"] == "bad_input", (action, kwargs)
    assert mesh_query("nodes", context=ctx, limit=0)[
        "error_kind"] == "bad_input"
    assert mesh_query(42, context=ctx)["error_kind"] == "bad_input"
    # Nothing was touched: no home, no database.
    assert not (tmp_path / "home").exists()
    # Falsy-zero is real where it means something.
    node = mesh_query("register", context=ctx, name="zero")["node"]
    job = mesh_query("dispatch", context=ctx, task_type="zero",
                     payload={"n": 0}, priority=0, delay=0)
    assert job["ok"]
    waited = mesh_query("wait", context=ctx, job_id=job["job_id"],
                        timeout=0)
    assert waited["error_kind"] == "unavailable"
    assert mesh_query("poll", context=ctx,
                      node=node["node_id"])["total"] == 1


def test_dispatch_poll_complete_fail_dead_flow(tmp_path):
    ctx = _ctx(tmp_path)
    node = mesh_query("register", context=ctx, name="worker",
                      capabilities=["gpu"])["node"]
    nid = node["node_id"]
    job = mesh_query(
        "dispatch", context=ctx, task_type="echo",
        payload={"n": 1}, target_capabilities=["gpu"],
        dedupe_key="echo-1",
        retry_policy={"max_attempts": 1,
                      "non_retryable_errors": ["validation"]})
    assert job["ok"]
    again = mesh_query("dispatch", context=ctx, task_type="echo",
                       payload={"n": 1}, dedupe_key="echo-1")
    assert again["job_id"] == job["job_id"]  # dedupe, no duplicate
    assert mesh_query("pending", context=ctx)["pending_count"] == 1
    claimed = mesh_query("poll", context=ctx, node=nid, batch=1)
    task = claimed["tasks"][0]
    assert task["target_node"] == nid and task["lease_token"]
    beat = mesh_query("task_heartbeat", context=ctx,
                      job_id=job["job_id"], node=nid,
                      detail={"pct": 0})
    assert beat["lease_alive"] is True
    assert mesh_query("progress", context=ctx,
                      job_id=job["job_id"])["progress"] == {"pct": 0}
    stale = mesh_query("complete", context=ctx, job_id=job["job_id"],
                       result={}, lease_token="stale-token")
    assert stale["error_kind"] == "refused"
    done = mesh_query("complete", context=ctx, job_id=job["job_id"],
                      result={"ok": True},
                      lease_token=task["lease_token"])
    assert done["completed"] is True
    result = mesh_query("result", context=ctx, job_id=job["job_id"])
    assert result["result"] == {"ok": True} and result["finished"]
    # Unknown jobs are named, never a silent ok.
    for action, kwargs in (
            ("complete", {}), ("fail", {}), ("cancel", {}),
            ("result", {}), ("retry_dead", {})):
        out = mesh_query(action, context=ctx, job_id="missing",
                         **kwargs)
        assert out["error_kind"] == "not_found", action
    # Fail to dead-letter, replay, cancel.
    job2 = mesh_query("dispatch", context=ctx, task_type="boom",
                      max_attempts=1)["job_id"]
    mesh_query("poll", context=ctx, node=nid)
    failed = mesh_query("fail", context=ctx, job_id=job2,
                        error="validation: bad", retry=False)
    assert failed["verdict"] == "dead"
    assert mesh_query("dead", context=ctx)["total"] == 1
    assert mesh_query("retry_dead", context=ctx,
                      job_id=job2)["replayed"] is True
    assert mesh_query("cancel", context=ctx,
                      job_id=job2)["cancelled"] is True
    terminal = mesh_query("cancel", context=ctx, job_id=job2)
    assert terminal["error_kind"] == "refused"
    # dispatch_many + labels + heartbeat info + prune/retarget.
    many = mesh_query("dispatch_many", context=ctx,
                      task_type="fan", payloads=[{"i": 0}, {"i": 1}])
    assert many["total"] == 2
    labelled = mesh_query("labels", context=ctx, node=nid,
                          labels={"region": "ng"})
    assert labelled["node"]["labels"] == {"region": "ng"}
    assert mesh_query("heartbeat", context=ctx, node=nid,
                      info={"load": 0})["heartbeat"] is True
    assert mesh_query("node", context=ctx,
                      node=nid)["node"]["info"] == {"load": 0}
    assert mesh_query("prune", context=ctx,
                      stale_after=10**9)["pruned"] == 0
    assert mesh_query("stats", context=ctx)["stats"]["totals"]
    # Shard peers + ephemeral submit/get over the same home.
    added = mesh_query("peer_add", context=ctx, peer_node="peer1",
                       peer_url="http://127.0.0.1:8861")
    assert added["total"] == 1
    peers = mesh_query("peers", context=ctx)
    assert peers["peers"][0]["node_id"] == "peer1"
    submitted = mesh_query("shard_submit", context=ctx, node="w216",
                           key="greeting", payload={"hello": "mesh"})
    assert submitted["ok"], submitted
    got = mesh_query("shard_get", context=ctx, node="w216",
                     key="greeting")
    assert got["ok"] and got["value"], got
    removed = mesh_query("peer_remove", context=ctx,
                         peer_node="peer1")
    assert removed["existed"] is True and removed["total"] == 0


def test_corrupt_symlink_and_hub_honesty(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    mesh_query("register", context=ctx, name="keeper")
    db_path = tmp_path / "nomorals.db"
    # Corrupt node row: named, bytes preserved.
    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE mesh_nodes SET capabilities='not-json'")
    conn.commit()
    conn.close()
    out = mesh_query("nodes", context=ctx)
    assert not out["ok"] and "corrupt" in out["error"]
    conn = sqlite3.connect(db_path)
    assert conn.execute(
        "SELECT capabilities FROM mesh_nodes").fetchone()[0] \
        == "not-json"
    conn.close()
    # Corrupt database file: unavailable, bytes preserved.
    home2 = tmp_path / "h2"
    home2.mkdir()
    (home2 / "nomorals.db").write_bytes(b"not a database at all")
    out = mesh_query("nodes", context=_ctx(home2))
    assert out["error_kind"] == "unavailable"
    assert (home2 / "nomorals.db").read_bytes() \
        == b"not a database at all"
    # Symlinked database refused.
    home3 = tmp_path / "h3"
    home3.mkdir()
    (home3 / "nomorals.db").symlink_to(db_path)
    out = mesh_query("nodes", context=_ctx(home3))
    assert out["error_kind"] == "refused"
    # Hub-unsupported actions answer honestly, no network touched,
    # and credentials never echo.
    out = mesh_query("pending", context=ctx,
                     hub_url="http://127.0.0.1:9",
                     token="sekrit-token")
    assert out["error_kind"] == "unavailable"
    assert "sekrit-token" not in json.dumps(out)
    # Labels + dedupe ride the hub transport (were silently
    # dropped by the old tool surface).
    captured = {}

    class FakeHub:
        def __init__(self, url, token="", timeout=15.0):
            captured["url"] = url
            captured["token"] = token

        def register(self, name, platform="", capabilities=None,
                     node_id=None, labels=None):
            captured["labels"] = labels
            from nomorals.mesh import MeshNode
            return MeshNode(node_id="hub-node", name=name,
                            platform=platform,
                            capabilities=capabilities or [],
                            labels=labels or {})

        def dispatch(self, task_type, payload=None, **kwargs):
            captured["dispatch"] = kwargs
            return "hub-job"

        def close(self):
            pass

    monkeypatch.setattr("nomorals.tools.mesh.HttpTransport",
                        FakeHub)
    reg = mesh_query("register", context=ctx, name="hubby",
                     labels={"region": "eu"},
                     hub_url="http://hub.invalid:8861",
                     token="sekrit-token")
    assert reg["ok"] and captured["labels"] == {"region": "eu"}
    assert "sekrit-token" not in json.dumps(reg)
    mesh_query("dispatch", context=ctx, task_type="echo",
               dedupe_key="k1", delay=0,
               hub_url="http://hub.invalid:8861")
    assert captured["dispatch"]["dedupe_key"] == "k1"


def test_organ_garbage_type_root_fixes(tmp_path):
    db = Database(str(tmp_path / "mesh.db"))
    registry = NodeRegistry(db)
    with pytest.raises(ValueError):
        registry.register("x", capabilities="gpu")  # bare string
    with pytest.raises(ValueError):
        registry.register("x", labels={"region": 3})
    with pytest.raises(ValueError):
        registry.prune(stale_after=0)  # never widened to default
    node = registry.register("worker", capabilities=["gpu"])
    with pytest.raises(ValueError):
        registry.heartbeat(node.node_id, info="load=1")
    with pytest.raises(ValueError):
        RetryPolicy.from_dict(
            {"non_retryable_errors": "validation"})
    with pytest.raises(ValueError):
        RetryPolicy.from_dict({"max_attempts": 0})
    assert RetryPolicy.from_dict(None) is None
    with pytest.raises(ValueError):
        MeshTask.from_dict({"payload": "raw", "priority": "high"})
    transport = LocalTransport(db)
    with pytest.raises(TaskNotFound):
        transport.fail("missing", error="boom")
    with pytest.raises(ValueError):
        transport.tasks.poll(node.node_id, batch=0)
    with pytest.raises(ValueError):
        transport.tasks.dispatch("x", "raw-payload",
                                 origin_node="devon")
    with pytest.raises(ValueError):
        transport.tasks.dispatch("x", {}, origin_node="devon",
                                 max_attempts=0)
    # Corrupt progress checkpoint named, not read as {}.
    job = transport.dispatch("echo", {}, origin_node="devon")
    transport.poll(node.node_id)
    transport.task_heartbeat(job, node.node_id, detail={"pct": 1})
    db.execute(
        "UPDATE mesh_task_progress SET detail='broken' "
        "WHERE job_id=?", (job,))
    with pytest.raises(MeshError, match="corrupt"):
        transport.tasks.progress(job)
    db.close()


def test_home_resolution_order(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    from_context = tmp_path / "context"
    from_env = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(from_env))
    out = mesh_query("home", context=_ctx(from_context),
                     home=str(explicit))
    assert out["home"] == str(explicit)
    out = mesh_query("home", context=_ctx(from_context))
    assert out["home"] == str(from_context)
    out = mesh_query("home")
    assert out["home"] == str(from_env)
    # Blank NM_HOME is no home, never a folder named spaces.
    monkeypatch.setenv("NM_HOME", "   ")
    monkeypatch.setenv("HOME", str(tmp_path))
    out = mesh_query("home")
    assert out["home"] == str(tmp_path / ".nomorals")
    assert mesh_query("home", home="  ")["error_kind"] \
        == "bad_input"


def test_endpoint_brain_cli_chat_parity(tmp_path, monkeypatch,
                                        capsys):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_HUB_URL", raising=False)
    svc = object.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_mesh(request)

    assert ("GET", "/v1/devon/mesh", "devon_mesh") in ROUTES
    assert ("POST", "/v1/devon/mesh", "devon_mesh") in ROUTES
    assert "GET /v1/devon/mesh" in ROUTE_DOCS
    assert "POST /v1/devon/mesh" in ROUTE_DOCS
    status, _, body = call("POST", {"action": "register",
                                    "name": "w216-phone",
                                    "capabilities": ["gpu"],
                                    "labels": {"region": "eu"}})
    assert status == 200
    node_id = json.loads(body)["node"]["node_id"]
    status, _, body = call("GET", {"action": "nodes",
                                   "limit": "1", "offset": "0"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] >= 1
    status, _, body = call(
        "POST", {"action": "dispatch", "task_type": "echo",
                 "payload": {"n": 0}, "priority": 0, "delay": 0})
    job_id = json.loads(body)["job_id"]
    for command, src, want in (
            ("GET", {"action": "dispatch",
                     "task_type": "echo"}, 400),
            ("GET", {"action": "poll", "node": node_id}, 400),
            ("GET", {"action": "nodes", "token": "x"}, 400),
            ("GET", {"action": "node", "node": "nope"}, 404),
            ("POST", {"action": "fail", "job_id": job_id,
                      "retry": "false"}, 400),
            ("POST", {"action": "complete", "job_id": "missing"},
             404),
            ("POST", {"action": "pending",
                      "hub_url": "http://127.0.0.1:9"}, 503),
            ("POST", {"action": "nodes", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
    # Brain tool legacy shapes over the same query.
    legacy = mesh_sync(action="nodes")
    assert any(n["name"] == "w216-phone" for n in legacy["nodes"])
    dispatched = mesh_sync(
        action="dispatch",
        params={"task_type": "legacy", "payload": {},
                "dedupe_key": "legacy-1"})
    assert dispatched["ok"] and dispatched["job_id"]
    refused = mesh_sync(action="complete",
                        params={"job_id": "missing"})
    assert refused["ok"] is False
    assert mesh_sync(action="fly")["ok"] is False
    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _kwargs, fn = captured["mesh"]
    assert fn("nodes")["count"] >= 1
    assert "w216-phone" in format_mesh_query(
        mesh_query("nodes", limit=1000))
    # CLI parity plus the new plain-words reads.
    from nomorals.cmdline.commands.mesh import _cmd_mesh

    context = SimpleNamespace(
        settings=SimpleNamespace(
            home_path=str(tmp_path), home=str(tmp_path),
            hub=SimpleNamespace(url="", token="",
                                request_timeout=15.0)),
        db=None, device_id="w216")
    args = SimpleNamespace(task=["actions"], json=False)
    assert _cmd_mesh(args, context) == 0
    assert "mesh actions" in capsys.readouterr().out
    args = SimpleNamespace(task=["errors", "node_unknown"],
                           json=False)
    assert _cmd_mesh(args, context) == 0
    assert "node_unknown" in capsys.readouterr().out
    args = SimpleNamespace(task=["status"], json=False)
    assert _cmd_mesh(args, context) == 0
    capsys.readouterr()
    args = SimpleNamespace(task=["nodes", "--json"], json=True)
    assert _cmd_mesh(args, context) == 0
    assert "w216-phone" in capsys.readouterr().out
    args = SimpleNamespace(task=["node", "nope"], json=False)
    assert _cmd_mesh(args, context) == 1
    capsys.readouterr()
    # Chat parity (plain words, TG/WA same reply).
    from nomorals.agents.partner.runtime_hardware_mesh import (
        RuntimeHardwareMeshMixin)

    mixin = RuntimeHardwareMeshMixin()
    assert "w216-phone" in mixin._control_mesh("nodes", "test")
    assert "mesh actions" in mixin._control_mesh("actions", "test")
    assert "node_unknown" in mixin._control_mesh(
        "errors node_unknown", "test")
    assert "dispatched" in mixin._control_mesh(
        "dispatch chat-echo", "test")
    assert "/mesh" in mixin._control_mesh("bogus", "test")
    assert os.path.exists(tmp_path / "nomorals.db")
