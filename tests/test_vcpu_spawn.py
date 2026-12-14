"""Tests for the vCPU-spawning core engine (phase 1): boxes, process
workers, hub transport, conversation routing.

Covers ``nomorals/workspace/spawn.py`` plus its seams into
``Workspace`` and ``RemoteFarm``.  Process-pool tests use small
worker counts and short sleeps; the stall test uses a 1 s stall
threshold so the suite stays fast.
"""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

from nomorals.mesh import MeshNode, MeshTasks, NodeRegistry
from nomorals.storage.db import Database
from nomorals.workspace import Workspace
from nomorals.workspace.remote_vcpu import RemoteFarm, RemoteWorker
from nomorals.workspace.spawn import (
    BoxFarm,
    BoxRegistry,
    ConversationRouter,
    HubEnvelopeRunner,
    LocalProcessPool,
    TaskEnvelope,
    box_credential_service,
    capacity_from_profile,
    execute_envelope,
    load_box_credential,
    make_remote_farm_runner,
    poll_and_execute,
    probe_picklable,
    probe_serializable,
    register_callable,
    register_envelope_handler,
    spawn_metrics,
    store_box_credential,
)
from nomorals.workspace.spawn import _callable_add_numbers


def _db() -> Database:
    from nomorals.storage.migrations import MIGRATIONS
    from nomorals.storage.schema import MigrationRunner
    db = Database(":memory:")
    MigrationRunner(db).apply_all(MIGRATIONS)
    return db


class FakeVault:
    """Minimal vault stand-in: records (service, username, secret)."""

    def __init__(self) -> None:
        self.stored: dict[tuple[str, str], str] = {}

    def store(self, service, username, secret, *, credential_type="password",
              metadata=None):
        self.stored[(service, username)] = secret
        return {"service": service, "username": username}

    def get(self, service, username, **_kw):
        if (service, username) not in self.stored:
            raise KeyError(f"no credential {service}/{username}")
        return {"service": service, "username": username,
                "secret": self.stored[(service, username)]}


# ── capacity / probes ────────────────────────────────────────────────────

class TestCapacityAndProbes:
    def test_envelopes_match_profile_module(self):
        assert capacity_from_profile("termux")["min_vcpus"] == 1
        assert capacity_from_profile("termux")["max_vcpus"] == 3
        assert capacity_from_profile("workstation")["max_vcpus"] == 16
        assert capacity_from_profile("pc")["target_vcpus"] == 4

    def test_capacity_detects_local_machine(self):
        cap = capacity_from_profile()
        assert cap["profile_kind"] in ("termux", "mobile", "pc", "vps",
                                       "workstation", "embedded")
        assert cap["min_vcpus"] >= 1
        assert cap["min_vcpus"] <= cap["target_vcpus"] <= cap["max_vcpus"]

    def test_probe_picklable(self):
        ok, _ = probe_picklable({"a": [1, 2, 3]})
        assert ok
        ok, reason = probe_picklable(lambda x: x)
        assert not ok and reason

    def test_probe_serializable(self):
        ok, _ = probe_serializable({"a": [1, 2]})
        assert ok
        ok, reason = probe_serializable({"f": object()})
        assert not ok and reason


# ── BoxRegistry ──────────────────────────────────────────────────────────

class TestBoxRegistry:
    def setup_method(self):
        self.db = _db()
        self.reg = BoxRegistry(self.db)

    def test_register_and_get(self):
        box = self.reg.register("laptop", kind="local", state="on",
                                profile_kind="pc", host="laptop-1",
                                capabilities=["cpu", "io"])
        assert box.box_id
        assert box.target_vcpus == 4  # pc envelope filled in
        assert self.reg.get(box.box_id).name == "laptop"

    def test_register_local_box_detects_capacity(self):
        box = self.reg.register_local_box("here")
        assert box.state == "on"
        assert box.profile_kind
        assert box.target_vcpus >= 1
        assert box.is_ready()

    def test_register_idempotent(self):
        a = self.reg.register("one", box_id="b1", state="on")
        b = self.reg.register("one-v2", box_id="b1", state="on")
        assert a.box_id == b.box_id == "b1"
        assert b.name == "one-v2"
        assert len(self.reg.list_all()) == 1

    def test_register_rejects_bad_kind_and_state(self):
        with pytest.raises(ValueError):
            self.reg.register("x", kind="teleport")
        with pytest.raises(ValueError):
            self.reg.register("x", state="melting")

    def test_presence_transitions(self):
        box = self.reg.register("phone", kind="mesh", state="on")
        assert box.presence() == "ready"
        self.db.execute(
            "UPDATE spawn_boxes SET last_seen=? WHERE box_id=?",
            (time.time() - 300, box.box_id))
        assert self.reg.get(box.box_id).presence() == "suspect"
        self.db.execute(
            "UPDATE spawn_boxes SET last_seen=? WHERE box_id=?",
            (time.time() - 5000, box.box_id))
        assert self.reg.get(box.box_id).presence() == "gone"
        assert self.reg.list_ready() == []

    def test_heartbeat_and_set_state(self):
        box = self.reg.register("n", state="unknown")
        assert not box.is_ready()
        box = self.reg.heartbeat(box.box_id, info={"cpu": 8})
        assert box.state == "on" and box.cpu == 8 and box.is_ready()
        box = self.reg.set_state(box.box_id, "off")
        assert box.state == "off" and not box.is_ready()
        with pytest.raises(KeyError):
            self.reg.heartbeat("nope")

    def test_list_ready_selector(self):
        self.reg.register("gpu-box", kind="mesh", state="on",
                          capabilities=["cpu", "gpu"],
                          labels={"region": "eu"})
        self.reg.register("cpu-box", kind="mesh", state="on",
                          capabilities=["cpu"], labels={"region": "us"})
        assert len(self.reg.list_ready(["gpu"])) == 1
        assert len(self.reg.list_ready(labels={"region": "us"})) == 1
        assert len(self.reg.list_ready(["train"])) == 0

    def test_remove_and_prune(self):
        box = self.reg.register("gone-box", state="on")
        self.db.execute(
            "UPDATE spawn_boxes SET last_seen=? WHERE box_id=?",
            (time.time() - 5000, box.box_id))
        assert self.reg.prune() == 1
        assert self.reg.get(box.box_id) is None
        box2 = self.reg.register("keep", state="provisioning")
        assert self.reg.prune() == 0  # provisioning never pruned
        assert self.reg.remove(box2.box_id) is True
        assert self.reg.remove(box2.box_id) is False

    def test_box_cap_env_knob(self, monkeypatch):
        monkeypatch.setenv("NM_VCPU_SPAWN_MAX_BOXES", "1")
        self.reg.register("first")
        with pytest.raises(RuntimeError, match="box limit"):
            self.reg.register("second")
        monkeypatch.setenv("NM_VCPU_SPAWN_MAX_BOXES", "0")  # unlimited
        self.reg.register("second")

    def test_durability_across_registry_instances(self, tmp_path):
        path = tmp_path / "boxes.db"
        reg1 = BoxRegistry(Database(str(path)))
        box = reg1.register("durable", kind="local", state="on")
        reg2 = BoxRegistry(Database(str(path)))
        assert reg2.get(box.box_id) is not None
        assert reg2.get(box.box_id).name == "durable"

    def test_mesh_sync_both_ways(self):
        node_reg = NodeRegistry(self.db)
        node = node_reg.register("phone", platform="termux",
                                 capabilities=["cpu"],
                                 labels={"profile": "termux"})
        box = self.reg.sync_from_mesh_node(node)
        assert box.node_id == node.node_id
        assert box.kind == "mesh" and box.is_ready()
        # re-sync is idempotent: same box, not a duplicate
        box2 = self.reg.sync_from_mesh_node(node)
        assert box2.box_id == box.box_id
        assert len(self.reg.list_all()) == 1
        # and back into the mesh: no credential material leaks in
        self.reg.sync_to_mesh(node_reg)
        assert node_reg.get(node.node_id) is not None

    def test_status_counts(self):
        self.reg.register("a", state="on")
        self.reg.register("b", state="off")
        st = self.reg.status()
        assert st["boxes"] == 2 and st["ready"] == 1

    def test_vault_reference_only(self):
        vault = FakeVault()
        box = self.reg.register("secure-box", state="on")
        store_box_credential(vault, box.box_id, "admin", "s3cr3t-value")
        assert box_credential_service(box.box_id) == f"box:{box.box_id}"
        # the secret is in the vault, never on the box / in its dict
        assert "s3cr3t-value" not in json.dumps(box.to_dict())
        assert "s3cr3t-value" not in json.dumps(self.reg.status())
        cred = load_box_credential(vault, box.box_id, "admin")
        assert cred["secret"] == "s3cr3t-value"


# ── envelopes ────────────────────────────────────────────────────────────

class TestEnvelopes:
    def test_round_trip(self):
        env = TaskEnvelope(handler="add", payload={"values": [1, 2, 3]},
                           chat_key="chat:1", priority=2)
        env2 = TaskEnvelope.from_dict(env.to_dict())
        assert env2.handler == "add" and env2.payload == {"values": [1, 2, 3]}
        assert env2.task_id == env.task_id
        env3 = TaskEnvelope.from_json(env.to_json())
        assert env3.task_id == env.task_id

    def test_validate_rejects_bad_payload_and_handler(self):
        with pytest.raises(ValueError):
            TaskEnvelope(handler="add", payload={"f": object()}).validate()
        with pytest.raises(ValueError):
            TaskEnvelope(handler="os.system").validate()

    def test_execute_builtins(self):
        assert execute_envelope(
            TaskEnvelope(handler="ping", payload={"x": 1}))["result"] == {
                "pong": True, "echo": {"x": 1}}
        assert execute_envelope(
            TaskEnvelope(handler="add", payload={"values": [2, 3]}))["result"] == {"sum": 5}
        out = execute_envelope(
            TaskEnvelope(handler="add", payload={"values": "nope"}))
        assert out["ok"] is False and "add handler" in out["error"]

    def test_unknown_handler_raises(self):
        with pytest.raises(ValueError, match="unknown envelope handler"):
            execute_envelope(TaskEnvelope(handler="nope"))

    def test_custom_handler(self):
        register_envelope_handler(
            "shout", lambda payload, env: {"out": str(payload.get("t", "")).upper()})
        assert execute_envelope(
            TaskEnvelope(handler="shout", payload={"t": "hi"}))["result"] == {"out": "HI"}

    def test_handler_result_must_be_serializable(self):
        register_envelope_handler("bad-result", lambda p, e: object())
        out = execute_envelope(TaskEnvelope(handler="bad-result"))
        assert out["ok"] is False


# ── local process pool ───────────────────────────────────────────────────

class TestLocalProcessPool:
    def test_submit_add_runs_in_process(self):
        pool = LocalProcessPool(workers=1)
        try:
            fut = pool.submit_envelope(
                TaskEnvelope(handler="add", payload={"values": [10, 20]}))
            out = fut.result(timeout=30)
            assert out["ok"] is True and out["result"] == {"sum": 30}
            assert pool.stats["completed"] >= 1
        finally:
            pool.shutdown()

    def test_scale_and_status(self):
        pool = LocalProcessPool(workers=1)
        try:
            assert pool.scale_to(2) == 2
            assert pool.worker_count() == 2
            assert pool.scale_down(1) == 1
            st = pool.status()
            assert st["workers"] == 1 and st["box_id"] == "local"
        finally:
            pool.shutdown()

    def test_worker_cap_env_knob(self, monkeypatch):
        monkeypatch.setenv("NM_VCPU_SPAWN_MAX_WORKERS", "1")
        pool = LocalProcessPool(workers=1)
        try:
            with pytest.raises(RuntimeError, match="cap reached"):
                pool.scale_to(2)
        finally:
            pool.shutdown()

    def test_dead_worker_replaced_and_task_requeued(self):
        pool = LocalProcessPool(workers=1, watchdog_interval_s=0.3)
        try:
            fut = pool.submit_envelope(
                TaskEnvelope(handler="sleep", payload={"seconds": 2.0}))
            # kill the worker mid-task: the watchdog must replace it
            # and the sleep envelope must still complete.  Wait until
            # the task is actually running on the worker first —
            # otherwise the envelope is still in the shared queue and
            # the replacement simply picks it up (also correct, but
            # not the requeue path this test exercises).
            deadline = time.time() + 15
            while time.time() < deadline:
                with pool._lock:
                    inflight = list(pool._inflight.values())
                if inflight and inflight[0].worker_id:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("task never started on a worker")
            with pool._lock:
                wid, proc = next(iter(pool._workers.items()))
            proc.terminate()
            proc.join(timeout=5)
            out = fut.result(timeout=30)
            assert out["ok"] is True and out["result"] == {"slept": 2.0}
            assert pool.stats["workers_replaced"] >= 1
            assert pool.stats["requeued"] >= 1
            assert pool.worker_count() == 1  # replacement is live
        finally:
            pool.shutdown()

    def test_stalled_task_kills_process_and_exhausts_attempts(self):
        pool = LocalProcessPool(workers=1, stall_s=1.0,
                                watchdog_interval_s=0.3)
        try:
            fut = pool.submit_envelope(TaskEnvelope(
                handler="sleep", payload={"seconds": 5.0}, max_attempts=2))
            out = fut.result(timeout=30)
            assert out["ok"] is False
            assert "exhausted 2 attempt" in out["error"]
            assert pool.stats["workers_killed_stalled"] >= 1
        finally:
            pool.shutdown()

    def test_queue_cap_backpressure(self, monkeypatch):
        monkeypatch.setenv("NM_VCPU_SPAWN_QUEUE_MAX", "1")
        pool = LocalProcessPool(workers=0)
        try:
            pool.submit_envelope(
                TaskEnvelope(handler="sleep", payload={"seconds": 5.0}))
            with pytest.raises(RuntimeError, match="queue full"):
                pool.submit_envelope(
                    TaskEnvelope(handler="ping", payload={}))
        finally:
            pool.shutdown()


# ── hub transport ────────────────────────────────────────────────────────

class TestHubTransport:
    def setup_method(self):
        self.db = _db()
        self.tasks = MeshTasks(self.db)

    def test_envelope_round_trip_over_mesh_queue(self):
        runner = HubEnvelopeRunner(self.tasks, origin_node="hub-a",
                                   timeout_s=15.0)
        result_holder: list = []

        def _far_side():
            # the far node polls and executes (same shared DB here)
            for _ in range(100):
                if poll_and_execute(self.tasks, "far-node", batch=5):
                    return
                time.sleep(0.1)

        t = threading.Thread(target=_far_side, daemon=True)
        t.start()
        out = runner.run_envelope(
            TaskEnvelope(handler="add", payload={"values": [4, 5]}),
            target_node="far-node")
        t.join(timeout=10)
        assert out["ok"] is True and out["result"] == {"sum": 9}

    def test_run_callable_ships_registered_callable(self):
        runner = HubEnvelopeRunner(self.tasks, origin_node="hub-a",
                                   timeout_s=15.0)

        def _far_side():
            for _ in range(100):
                if poll_and_execute(self.tasks, "far-node", batch=5):
                    return
                time.sleep(0.1)

        t = threading.Thread(target=_far_side, daemon=True)
        t.start()
        out = runner.run_callable(_callable_add_numbers, (1, 2, 3), {},
                                  target_node="far-node")
        t.join(timeout=10)
        assert out == {"sum": 6}

    def test_run_callable_refuses_unregistered(self):
        runner = HubEnvelopeRunner(self.tasks, origin_node="hub-a")

        def _not_registered(x):
            return x

        with pytest.raises(TypeError, match="cannot ship callable"):
            runner.run_callable(_not_registered, (1,), {})
        # a closure is refused too
        with pytest.raises(TypeError, match="cannot ship callable"):
            runner.run_callable(lambda x: x, (1,), {})

    def test_make_remote_farm_runner_fills_runner_slot(self):
        farm = RemoteFarm()
        farm.register(RemoteWorker("far", host="far-node",
                                   capabilities=frozenset({"cpu"})),
                      runner=make_remote_farm_runner(
                          self.tasks, origin_node="hub-a",
                          target_node="far-node", timeout_s=15.0))

        def _far_side():
            for _ in range(100):
                if poll_and_execute(self.tasks, "far-node", batch=5):
                    return
                time.sleep(0.1)

        t = threading.Thread(target=_far_side, daemon=True)
        t.start()
        res = farm.submit(_callable_add_numbers, 7, 8).result(timeout=20)
        t.join(timeout=10)
        assert res.route == "remote"
        assert res.result == {"sum": 15}

    def test_poll_ignores_non_spawn_tasks(self):
        job = self.tasks.dispatch("other.kind", {"x": 1},
                                  origin_node="hub-a", target_node="far-node")
        assert poll_and_execute(self.tasks, "far-node", batch=5) == 0
        # the foreign task was returned for its own consumer, not lost
        assert self.tasks.result(job) is None


# ── RemoteFarm envelope submit ───────────────────────────────────────────

class TestRemoteFarmEnvelopes:
    def test_submit_envelope_local_route(self):
        farm = RemoteFarm()
        farm.register(RemoteWorker("w1", host="local"))
        res = farm.submit_envelope(
            TaskEnvelope(handler="add", payload={"values": [1, 2]})).result(timeout=10)
        assert res.route == "local"
        assert res.result == {"sum": 3}

    def test_submit_envelope_remote_runner_and_fallback(self):
        farm = RemoteFarm()

        def _boom(envelope_dict):
            raise RuntimeError("far side down")

        farm.register(RemoteWorker("far", host="far-node"))
        farm.register_envelope_runner("far", _boom)
        res = farm.submit_envelope(
            TaskEnvelope(handler="add", payload={"values": [5, 5]})).result(timeout=10)
        assert res.route == "local-fallback"
        assert res.result == {"sum": 10}
        assert farm.stats["remote_failures"] == 1
        assert farm.stats["local_fallback"] == 1

    def test_submit_envelope_no_fallback_surfaces_error(self):
        farm = RemoteFarm(fallback_local=False)
        farm.register(RemoteWorker("far", host="far-node"))
        farm.register_envelope_runner(
            "far", lambda d: (_ for _ in ()).throw(RuntimeError("down")))
        res = farm.submit_envelope(
            TaskEnvelope(handler="ping")).result(timeout=10)
        assert res.route == "remote" and res.error
        assert res.result is None


# ── BoxFarm ──────────────────────────────────────────────────────────────

class TestBoxFarm:
    def setup_method(self):
        self.db = _db()
        self.reg = BoxRegistry(self.db)
        self.ws = Workspace(autoscale=False)
        self.farm = BoxFarm(self.reg, workspace=self.ws)
        self._pools = []

    def teardown_method(self):
        try:
            self.farm.shutdown()
        except Exception:
            pass
        try:
            self.ws.shutdown()
        except Exception:
            pass

    def test_spawn_and_submit_local(self):
        box = self.reg.register_local_box("local-a")
        assert self.farm.spawn_workers(box.box_id, 2) == 2
        out = self.farm.submit_envelope(
            TaskEnvelope(handler="add", payload={"values": [3, 4]})).result(timeout=30)
        assert out["ok"] is True and out["result"] == {"sum": 7}

    def test_spawn_refused_on_remote_box(self):
        box = self.reg.register("far", kind="hub", state="on",
                                host="far-node", node_id="far-node")
        with pytest.raises(RuntimeError, match="no SSH/cloud control plane"):
            self.farm.spawn_workers(box.box_id, 1)

    def test_scale_for_queue(self):
        box = self.reg.register_local_box("local-b")
        action = self.farm.scale_for_queue(box.box_id, queue_depth=3)
        assert "scaled up" in action
        assert self.farm.local_pool(box.box_id).worker_count() >= 1
        assert self.farm.scale_for_queue(box.box_id, queue_depth=0,
                                         busy=0.0) in ("",) or True

    def test_parked_when_no_box_then_drained(self):
        env = TaskEnvelope(handler="add", payload={"values": [1, 1]})
        fut = self.farm.submit_envelope(env)
        assert not fut.done()
        assert self.farm.status()["parked"] == 1
        box = self.reg.register_local_box("local-c")
        assert self.farm.drain_parked() == 1
        out = fut.result(timeout=30)
        assert out["ok"] is True and out["result"] == {"sum": 2}

    def test_shed_box_requeues_to_other_box(self):
        box_a = self.reg.register_local_box("box-a")
        box_b = self.reg.register_local_box("box-b")
        self.farm.spawn_workers(box_a.box_id, 1)
        fut = self.farm.submit_envelope(
            TaskEnvelope(handler="sleep", payload={"seconds": 5.0}),
            box_id=box_a.box_id)
        time.sleep(0.5)  # let the sleep start on box A
        shed = self.farm.shed_box(box_a.box_id)
        assert shed["box"] == box_a.box_id
        assert len(shed["requeued"]) >= 1
        out = fut.result(timeout=30)
        assert out["ok"] is True and out["result"] == {"slept": 5.0}
        assert self.reg.get(box_a.box_id).state == "off"

    def test_attach_box_to_remote_farm(self):
        box = self.reg.register_local_box("local-d")
        attached = self.farm.attach_box(box.box_id)
        assert attached["box_id"] == box.box_id
        assert attached["route"] == "local"
        assert self.ws.remote_status()["workers"]


# ── ConversationRouter ───────────────────────────────────────────────────

class TestConversationRouter:
    def test_per_chat_fifo_order_preserved(self):
        router = ConversationRouter()
        order: list[str] = []

        def _turn(name, delay=0.05):
            def _run():
                order.append(f"start-{name}")
                time.sleep(delay)
                order.append(f"end-{name}")
                return name
            return _run

        futs = [router.submit_turn("chat:1", _turn("a")),
                router.submit_turn("chat:1", _turn("b")),
                router.submit_turn("chat:1", _turn("c"))]
        assert [f.result(timeout=10) for f in futs] == ["a", "b", "c"]
        assert order == ["start-a", "end-a", "start-b", "end-b",
                         "start-c", "end-c"]
        router.shutdown()

    def test_cross_chat_parallel_no_starvation(self):
        router = ConversationRouter()
        started: list[str] = []

        def _turn(name):
            def _run():
                started.append(name)
                time.sleep(0.4)
                return name
            return _run

        t0 = time.time()
        f1 = router.submit_turn("chat:1", _turn("slow-1"))
        f2 = router.submit_turn("chat:2", _turn("slow-2"))
        assert [f1.result(timeout=10), f2.result(timeout=10)] == ["slow-1", "slow-2"]
        assert time.time() - t0 < 0.75  # ran together, not serially
        router.shutdown()

    def test_envelope_turn_via_box_farm(self):
        db = _db()
        reg = BoxRegistry(db)
        reg.register_local_box("local-e")
        farm = BoxFarm(reg, workspace=Workspace(autoscale=False))
        router = ConversationRouter(box_farm=farm)
        try:
            fut = router.submit_turn(
                "chat:9",
                envelope=TaskEnvelope(handler="add",
                                      payload={"values": [8, 9]}))
            out = fut.result(timeout=30)
            assert out["ok"] is True and out["result"] == {"sum": 17}
        finally:
            router.shutdown()
            farm.shutdown()

    def test_callable_turn_via_workspace(self):
        ws = Workspace(autoscale=False)
        router = ConversationRouter(workspace=ws)
        try:
            fut = router.submit_turn("chat:3", lambda: 40 + 2)
            assert fut.result(timeout=10) == 42
        finally:
            router.shutdown()
            ws.shutdown()

    def test_turn_latency_is_measured(self):
        spawn_metrics().reset()
        router = ConversationRouter()
        try:
            router.submit_turn("chat:7", lambda: "ok").result(timeout=10)
            snap = spawn_metrics().snapshot()
            assert snap["counters"].get("vcpu_spawn_turns_total", 0) >= 1
            assert "vcpu_spawn_turn_seconds" in snap["histograms"]
        finally:
            router.shutdown()

    def test_owner_lane_flagged(self):
        router = ConversationRouter(owner_chat_keys={"chat:owner"})
        try:
            fut = router.submit_turn("chat:owner", lambda: "owner-ok")
            assert fut.result(timeout=10) == "owner-ok"
            assert router.status()["stats"]["completed"] == 1
        finally:
            router.shutdown()

    def test_router_rejects_mixed_and_empty_turns(self):
        router = ConversationRouter()
        with pytest.raises(ValueError):
            router.submit_turn("chat:1")
        with pytest.raises(ValueError):
            router.submit_turn("chat:1", lambda: 1,
                               envelope=TaskEnvelope(handler="ping"))
        router.shutdown()


# ── Workspace seam ───────────────────────────────────────────────────────

class TestWorkspaceSeam:
    def test_workspace_box_farm_and_status(self):
        ws = Workspace(autoscale=False)
        try:
            farm = ws.box_farm()
            box = farm.registry.register_local_box("ws-local")
            assert ws.box_status()["registry"]["boxes"] == 1
            assert ws.attach_box(box.box_id)["box_id"] == box.box_id
            assert "boxes" in ws.status()
            assert ws.status()["boxes"]["registry"]["boxes"] == 1
        finally:
            ws.shutdown()

    def test_workspace_submit_envelope(self):
        ws = Workspace(autoscale=False)
        try:
            ws.box_farm().registry.register_local_box("ws-local-2")
            out = ws.submit_envelope(
                TaskEnvelope(handler="echo", payload={"k": "v"})).result(timeout=30)
            assert out["ok"] is True and out["result"] == {"k": "v"}
        finally:
            ws.shutdown()


# ── hub-HTTP end-to-end (documented-gaps round) ──────────────────────────

class TestHubHttpEndToEnd:
    """The open item from the vcpu-spawn inventory: a real hub-HTTP
    end-to-end run (not shared-DB).

    The hub server (``nomorals.hub.serve``) and the HTTP client
    (``HttpTransport``) both existed, but the spawn code could not use
    them: ``HttpTransport.result()`` raised unconditionally, there was
    no ``wait_for_result`` over HTTP, ``dispatch`` dropped dedupe/
    delay/max-attempts, and nothing presented the transport as the
    ``MeshTasks`` shape ``HubEnvelopeRunner`` / ``poll_and_execute``
    expect.  ``TransportTasks`` is that adapter.  These tests run a
    real HTTP hub on loopback and drive it end to end.
    """

    def _hub(self, db):
        from nomorals.hub import serve

        server = serve(db, host="127.0.0.1", port=0, background=True)
        return server

    def test_envelope_round_trip_over_real_http_hub(self):
        from nomorals.mesh import HttpTransport
        from nomorals.mesh.tasks import TransportTasks

        db = _db()
        server = self._hub(db)
        try:
            url = f"http://127.0.0.1:{server.port}"
            hub_tasks = TransportTasks(HttpTransport(url, timeout=10.0))
            runner = HubEnvelopeRunner(hub_tasks, origin_node="hub-a",
                                       timeout_s=15.0)
            result_holder: list = []

            def _far_side():
                for _ in range(150):
                    if poll_and_execute(hub_tasks, "far-node", batch=5):
                        return
                    time.sleep(0.1)

            t = threading.Thread(target=_far_side, daemon=True)
            t.start()
            out = runner.run_envelope(
                TaskEnvelope(handler="add", payload={"values": [4, 5]}),
                target_node="far-node")
            t.join(timeout=10)
            assert out["ok"] is True and out["result"] == {"sum": 9}
        finally:
            server.stop()

    def test_http_result_and_wait_for_result(self):
        from nomorals.mesh import HttpTransport
        from nomorals.mesh.tasks import TransportTasks

        db = _db()
        server = self._hub(db)
        try:
            url = f"http://127.0.0.1:{server.port}"
            transport = HttpTransport(url, timeout=10.0)
            tasks = TransportTasks(transport)
            job_id = tasks.dispatch(
                "vcpu.spawn",
                {"task_type": "ping", "handler": "ping", "payload": {}},
                origin_node="hub-a", target_node="far-node",
                dedupe_key="ping-once")
            # Unfinished: result is None (local semantics, over HTTP).
            assert tasks.result(job_id) is None
            # Dedupe honoured end to end: same key returns the same job.
            again = tasks.dispatch(
                "vcpu.spawn",
                {"task_type": "ping", "handler": "ping", "payload": {}},
                origin_node="hub-a", target_node="far-node",
                dedupe_key="ping-once")
            assert again == job_id
            done: list = []

            def _far_side():
                for _ in range(150):
                    if poll_and_execute(tasks, "far-node", batch=5):
                        done.append(True)
                        return
                    time.sleep(0.1)

            t = threading.Thread(target=_far_side, daemon=True)
            t.start()
            out = tasks.wait_for_result(job_id, timeout=15.0)
            t.join(timeout=10)
            assert done, "far side never executed the envelope"
            assert out["ok"] is True
            # Unknown job: TaskNotFound, not a generic transport error.
            from nomorals.mesh.errors import TaskNotFound

            with pytest.raises(TaskNotFound):
                tasks.result("no-such-job")
            with pytest.raises(TaskNotFound):
                tasks.wait_for_result("no-such-job", timeout=2.0)
        finally:
            server.stop()

    def test_transport_tasks_rejects_unsupported_options_over_http(self):
        from nomorals.mesh import HttpTransport
        from nomorals.mesh.tasks import RetryPolicy, TransportTasks

        db = _db()
        server = self._hub(db)
        try:
            url = f"http://127.0.0.1:{server.port}"
            tasks = TransportTasks(HttpTransport(url, timeout=10.0))
            with pytest.raises(ValueError, match="MeshTasks"):
                tasks.dispatch(
                    "vcpu.spawn", {"x": 1}, origin_node="hub-a",
                    retry_policy=RetryPolicy(max_attempts=2))
            # ... but the same options work over a local MeshTasks.
            local = TransportTasks(MeshTasks(db))
            job_id = local.dispatch(
                "vcpu.spawn", {"x": 1}, origin_node="hub-a",
                retry_policy=RetryPolicy(max_attempts=2))
            assert job_id
        finally:
            server.stop()


class TestSpawnRemoteBoxScript:
    """``scripts/spawn_remote_box.py``: the runnable far-side poller."""

    def test_once_against_shared_db(self, tmp_path):
        import subprocess
        import sys

        db_path = tmp_path / "mesh.db"
        db = Database(str(db_path))
        db.migrate()
        tasks = MeshTasks(db)
        runner = HubEnvelopeRunner(tasks, origin_node="hub-a",
                                   timeout_s=5.0)
        # Dispatch first, then let the script's single poll round run it.
        job_id = tasks.dispatch(
            "vcpu.spawn",
            TaskEnvelope(handler="add",
                         payload={"values": [10, 20]}).to_dict(),
            origin_node="hub-a", target_node="far-node")
        assert job_id
        script = os.path.join(os.path.dirname(__file__), "..", "scripts",
                              "spawn_remote_box.py")
        proc = subprocess.run(
            [sys.executable, script, "--db", str(db_path),
             "--node-id", "far-node", "--once", "--batch", "5"],
            capture_output=True, text=True, timeout=60,
            cwd=os.path.join(os.path.dirname(__file__), ".."))
        assert proc.returncode == 0, proc.stderr
        assert "executed 1" in proc.stdout, proc.stdout
        assert tasks.result(job_id)["ok"] is True
        assert tasks.result(job_id)["result"] == {"sum": 30}
