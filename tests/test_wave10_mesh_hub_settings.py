"""Wave 10 worker E: mesh shard wire via hub, RuntimeSettings
sizing fields, planning/visuals/books departments.

Fixture-free, fake transport only — no sockets, no network, no
credentials.  Every test pins a wave-10 contract or a bug found
in the audit (replication-under-shard-lock deadlock, rebalance
epoch churn, 0-sentinel sizing fields clamping auto widths,
Optional[bool] env coercion).
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest


# ── mesh shard wire transport (hub endpoints, fake sender) ──────────

def _wiring(shards=32):
    from nomorals.mesh.shard_wire import _demo_wiring
    return _demo_wiring(shards=shards)


def _close(boxes, services):
    from nomorals.mesh.shard_wire import _close as close
    close(boxes, services)


def test_wire_qa_demo_speed():
    from nomorals.mesh.shard_wire import demo, qa_self_check, speed_proof
    qa = qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]
    names = {c["name"] for c in qa["checks"]}
    assert "stale epoch fenced over wire" in names
    assert "partition queues honestly" in names
    assert demo()["applied"] == 30
    speed = speed_proof()
    assert speed["ok"] and speed["applied"] == 240


def test_wire_retry_after_lost_ack_applies_exactly_once():
    """Ack lost on the wire -> client retries same msg_id -> the
    owner's inbox dedupes; handler runs exactly once."""
    from nomorals.mesh.shard import ShardBox, shard_for_key
    from nomorals.mesh.shard_wire import (
        HubShardService, ShardWireTransport, fake_sender)
    applied = []
    boxes, services = {}, {}
    for i in range(2):
        box = ShardBox(
            f"box-{i}", shard_count=32,
            handler=lambda k, p, ctx: applied.append(ctx["msg_id"]))
        boxes[box.node_id] = box
        services[box.node_id] = HubShardService(box, workers=2)
    real = fake_sender(services)
    state = {"dropped": False}

    def flaky(method, url, body, headers, timeout):
        status, hdrs, data = real(method, url, body, headers, timeout)
        env = (body or {}).get("envelope") or {}
        if (not state["dropped"] and method == "POST"
                and url.endswith("/mesh/shard/accept")
                and env.get("msg_id") == "lost-ack-1"):
            state["dropped"] = True
            raise ConnectionError("ack lost on the wire")
        return status, hdrs, data

    peers = {n: f"http://{n}" for n in boxes}
    transports = {}
    for node, box in boxes.items():
        t = ShardWireTransport(peers, sender=flaky, retries=2,
                               backoff_base=0.0)
        t.attach(box)
        transports[node] = t
    for box in boxes.values():
        box.heartbeat()
    try:
        key = next(f"k:{i}" for i in range(1000)
                   if boxes["box-0"].owner_of(
                       shard_for_key(f"k:{i}", 32)) == "box-1")
        receipt = boxes["box-0"].submit(key, {"n": 1},
                                        msg_id="lost-ack-1")
        assert receipt.state == "duplicate" and receipt.duplicate
        assert applied.count("lost-ack-1") == 1
        assert transports["box-0"].metrics()["retries"] >= 1
    finally:
        _close(boxes, services)


def test_wire_auth_never_retried_and_queues_honestly():
    from nomorals.mesh.errors import AuthError
    from nomorals.mesh.shard import Envelope, shard_for_key
    from nomorals.mesh.shard_wire import ShardWireTransport
    calls = {"n": 0}

    def unauthorized(method, url, body, headers, timeout):
        calls["n"] += 1
        assert headers.get("Authorization") == "Bearer secret"
        return 401, {}, {"ok": False, "code": "unauthorized",
                         "detail": "missing or invalid bearer token"}

    boxes, services, transports, _cut = _wiring()
    try:
        t = ShardWireTransport(
            {n: f"http://{n}" for n in boxes}, token="secret",
            sender=unauthorized, retries=3, backoff_base=0.0)
        t.local = boxes["box-0"]
        env = Envelope(msg_id="auth-1", key="k", payload={},
                       origin="box-0", shard=shard_for_key("k", 32))
        with pytest.raises(AuthError):
            t.deliver("box-0", "box-1", env)
        assert calls["n"] == 1  # auth is a verdict, never retried
        assert t.metrics()["auth_failed"] == 1
    finally:
        _close(boxes, services)


def test_wire_unknown_peer_queues_in_outbox():
    from nomorals.mesh.shard import ShardBox
    from nomorals.mesh.shard_wire import ShardWireTransport, fake_sender
    box = ShardBox("solo", shard_count=32)
    t = ShardWireTransport({"ghost": "http://ghost"},
                           sender=fake_sender({}), retries=0,
                           backoff_base=0.0)
    t.attach(box)
    try:
        receipt = box.submit("chat:1", {"n": 1}, force_owner="ghost")
        assert receipt.state == "queued"
        assert "no hub service" in receipt.detail or \
            "unreachable" in receipt.detail
        assert box.pending_outbox() == 1
    finally:
        box.close()


def test_wire_lease_expiry_fences_ownership():
    boxes, services, transports, _cut = _wiring()
    try:
        box = boxes["box-0"]
        assert "box-1" in [n for n, _w in box.ready_nodes()]
        # Stale gossip (an old lease deadline) must not fence the
        # fresher lease already heard.
        status, _data = services["box-0"].handle(
            "POST", "/mesh/shard/membership", {},
            {"node_id": "box-1", "lease_until": time.time() - 10,
             "weight": 1.0, "state": "ready"})
        assert status == 200
        assert "box-1" in [n for n, _w in box.ready_nodes()]
        # A gone/expired lease fences the node out of ranking.
        status, data = services["box-0"].handle(
            "POST", "/mesh/shard/membership", {},
            {"node_id": "box-1", "lease_until": time.time() - 10,
             "weight": 1.0, "state": "gone"})
        assert status == 200
        assert "box-1" not in [n for n, _w in box.ready_nodes()]
        member = next(m for m in data["membership"]
                      if m["node_id"] == "box-1")
        assert not member["ready"]
    finally:
        _close(boxes, services)


def test_wire_owner_lane_never_waits_behind_background():
    """Background accepts saturate their lane; an owner-priority
    accept still executes on the reserved lane."""
    from nomorals.mesh.shard import Envelope, ShardBox
    from nomorals.mesh.shard_wire import HubShardService
    release = threading.Event()
    started = threading.Event()

    def handler(key, payload, ctx):
        if payload.get("block"):
            started.set()
            release.wait(timeout=10)

    box = ShardBox("owner-box", shard_count=32, handler=handler)
    service = HubShardService(box, workers=2, owner_reserve=1)
    results = {}

    def call(name, env):
        results[name] = service.handle(
            "POST", "/mesh/shard/accept", {},
            {"envelope": env.to_dict()})

    try:
        bg = Envelope(msg_id="bg-1", key="a", payload={"block": True},
                      origin="x", shard=1, force_owner="owner-box")
        thread = threading.Thread(target=call, args=("bg", bg))
        thread.start()
        assert started.wait(timeout=5)
        # Second background job (different shard) queues behind the
        # reserve; owner-priority must not.
        bg2 = Envelope(msg_id="bg-2", key="b", payload={"block": True},
                       origin="x", shard=2, force_owner="owner-box")
        thread2 = threading.Thread(target=call, args=("bg2", bg2))
        thread2.start()
        time.sleep(0.2)
        prio = Envelope(msg_id="prio-1", key="c", payload={},
                        origin="x", shard=3, owner_priority=True,
                        force_owner="owner-box")
        started_at = time.perf_counter()
        status, data = service.handle(
            "POST", "/mesh/shard/accept", {},
            {"envelope": prio.to_dict()})
        elapsed = time.perf_counter() - started_at
        assert status == 200
        assert data["receipt"]["state"] == "applied"
        assert elapsed < 2.0
        assert service.metrics()["owner_lane"] == 1
    finally:
        release.set()
        thread.join(timeout=5)
        thread2.join(timeout=5)
        service.close()
        box.close()


def test_cross_replication_same_shard_no_deadlock():
    """Two boxes forced as owners for the same shard replicate to
    each other concurrently.  Replication under the shard lock
    deadlocked this shape; it must complete."""
    from nomorals.mesh.shard import ShardBox
    from nomorals.mesh.shard_wire import (
        HubShardService, ShardWireTransport, fake_sender)
    boxes, services = {}, {}
    for i in range(2):
        box = ShardBox(f"box-{i}", shard_count=32)
        boxes[box.node_id] = box
        services[box.node_id] = HubShardService(box, workers=4)
    peers = {n: f"http://{n}" for n in boxes}
    for node, box in boxes.items():
        ShardWireTransport(peers, sender=fake_sender(services),
                           retries=0, backoff_base=0.0).attach(box)
    for box in boxes.values():
        box.heartbeat()
    results = {}
    try:
        def submit(node, other):
            results[node] = boxes[node].submit(
                "same:key", {"from": node}, force_owner=node)
        threads = [threading.Thread(target=submit,
                                    args=(n, o))
                   for n, o in (("box-0", "box-1"),
                                ("box-1", "box-0"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert all(not t.is_alive() for t in threads), "deadlock"
        assert all(r.state == "applied" for r in results.values())
    finally:
        _close(boxes, services)


def test_wire_rebalance_promotion_and_honest_data_gap():
    from nomorals.mesh.shard import shard_for_key
    boxes, services, transports, cut = _wiring()
    try:
        box0 = boxes["box-0"]
        key = next(f"gap:{i}" for i in range(1000)
                   if box0.owner_of(shard_for_key(f"gap:{i}", 32))
                   != "box-0")
        shard = shard_for_key(key, 32)
        owner = box0.owner_of(shard)
        replica = box0.ranking(shard)[1]
        # Cut owner->replica so no shadow copy lands, then write.
        cut.add(frozenset((owner, replica)))
        receipt = box0.submit(key, {"n": 1}, msg_id="gap-1")
        assert receipt.state == "applied"
        assert not receipt.replica_acked
        # Owner dies (cut from everyone); promote the replica.
        for peer in boxes:
            if peer != owner:
                cut.add(frozenset((owner, peer)))
        # Expire the owner's lease in box-0's view so ranking moves.
        services["box-0"].handle(
            "POST", "/mesh/shard/membership", {},
            {"node_id": owner, "lease_until": time.time() - 10,
             "weight": 1.0, "state": "gone"})
        result = transports["box-0"].rebalance(
            force={shard: replica})
        moved = [m for m in result["moved"] if m["shard"] == shard]
        assert moved and moved[0]["via"] == "replica_promotion"
        assert moved[0]["data_gap"] is True  # honest: no shadow copy
    finally:
        _close(boxes, services)


def test_wire_rebalance_fresh_shards_no_epoch_churn():
    boxes, services, transports, _cut = _wiring()
    try:
        result = transports["box-0"].rebalance()
        assert result["moved_count"] == 0
    finally:
        _close(boxes, services)


def test_hub_shard_endpoints_route_status_and_disable(monkeypatch):
    from nomorals.hub.server import ROUTE_INDEX, HubServer, _HttpError
    from nomorals.storage.db import Database
    assert "POST /mesh/shard/accept" in ROUTE_INDEX
    hub = HubServer(Database(":memory:"), host="127.0.0.1", port=0,
                    device_id="hub-box")
    try:
        status = hub.status_dict()
        assert status["shard"]["enabled"] is True
        assert status["shard"]["node_id"] == "hub-box"
        assert status["shard"]["serving"] is False  # lazy
        health = hub._route(None, "GET", "/mesh/shard/health", {}, {})
        assert health["ok"] and health["node_id"] == "hub-box"
        assert hub.status_dict()["shard"]["serving"] is True
        from nomorals.mesh.shard import Envelope, shard_for_key
        env = Envelope(msg_id="hub-1", key="chat:9",
                       payload={"n": 9}, origin="peer",
                       shard=shard_for_key("chat:9", 64),
                       force_owner="hub-box")
        data = hub._route(None, "POST", "/mesh/shard/accept", {},
                          {"envelope": env.to_dict()})
        assert data["receipt"]["state"] == "applied"
        got = hub._route(None, "GET", "/mesh/shard/get",
                         {"key": ["chat:9"]}, {})
        assert got["value"]["value"] == {"n": 9}
        comps = hub._component_status()
        assert comps["shard"]["status"] == "SERVING"
    finally:
        hub.stop()
    monkeypatch.setenv("NM_HUB_SHARD", "0")
    hub2 = HubServer(Database(":memory:"), host="127.0.0.1", port=0)
    try:
        with pytest.raises(_HttpError) as excinfo:
            hub2._route(None, "GET", "/mesh/shard/health", {}, {})
        assert excinfo.value.status == 503
        assert excinfo.value.code == "shard_disabled"
        assert hub2._ready()["ready"] is True  # mesh/sync unaffected
    finally:
        hub2.stop()


def test_mesh_department_covers_shard_wire():
    from nomorals.mesh import department
    matrix = department.capability_matrix()
    assert not matrix["uncovered"]
    assert "shard_wire" in matrix["modules"]


# ── RuntimeSettings sizing fields ───────────────────────────────────

def _profile(kind="pc"):
    from nomorals.core.profile import EnvironmentProfile
    return EnvironmentProfile(kind=kind, min_vcpus=2, target_vcpus=4,
                              max_vcpus=8, cpu=8, memory_mb=16384,
                              detail="test")


def _calm(prof):
    from nomorals.core.profile import detect_live_signals
    return detect_live_signals(
        prof, cpu=8, load=0.1, ram_total_mb=16384,
        ram_available_mb=8192, battery_percent=None, charging=None,
        thermal_c=None, gpu=False)


def _settings(**runtime):
    from nomorals.core.config import RuntimeSettings, Settings
    settings = Settings()
    settings.runtime = RuntimeSettings(**runtime)
    return settings


def test_runtime_settings_defaults_are_auto_sentinels():
    from nomorals.core.config import RuntimeSettings
    from nomorals.core.runtune import SIZING_KNOBS
    rt = RuntimeSettings()
    for knob in SIZING_KNOBS:
        assert getattr(rt, knob) == 0, knob
    assert rt.download_width == rt.mission_width == rt.chat_width == 0
    assert rt.aging_s == 0.0
    assert rt.use_processes is None
    assert rt.mission_autonomy is None
    assert rt.context_budget_tokens == 0 and rt.model_pref == ""


def test_default_settings_do_not_clamp_auto_sizing():
    """Regression: 0-default sizing fields must mean auto, not an
    explicit pin of 1."""
    from nomorals.core.runtune import build_tune
    prof = _profile("embedded")
    from nomorals.core.profile import detect_live_signals
    live = detect_live_signals(
        prof, cpu=1, load=0.1, ram_total_mb=1024,
        ram_available_mb=512, battery_percent=None, charging=None,
        thermal_c=None, gpu=False)
    tune = build_tune(_settings(), profile=prof, live=live,
                      environ={})
    assert tune.sizing.lane_workers >= 4
    assert tune.sizing.group_actor_parallelism >= 2
    assert tune.sizing.owner_reserve >= 1
    assert any("auto:" in n for n in tune.sizing.notes)


def test_runtime_sizing_pins_win_with_provenance():
    from nomorals.core.runtune import build_tune
    prof = _profile()
    tune = build_tune(
        _settings(lane_workers=99, group_actor_parallelism=7,
                  browser_session_lanes=3, aging_s=2.5,
                  download_width=11, chat_width=6, mission_width=5),
        profile=prof, live=_calm(prof), environ={})
    assert tune.sizing.lane_workers == 99
    assert tune.sizing.group_actor_parallelism == 7
    assert tune.sizing.browser_session_lanes == 3
    assert tune.sizing.aging_s == 2.5
    assert tune.max_concurrent_downloads == 11
    assert tune.sizing.download_width == 11
    assert tune.max_parallel_chats == 6
    assert tune.mission_max_concurrent == 5
    notes = "\n".join(tune.notes)
    assert "lane_workers = 99 (explicit runtime.lane_workers" in notes
    assert "runtime.download_width" in notes
    assert "runtime.aging_s" in notes


def test_env_pin_beats_runtime_field():
    from nomorals.core.runtune import build_tune
    prof = _profile()
    tune = build_tune(_settings(lane_workers=99), profile=prof,
                      live=_calm(prof),
                      environ={"NM_LANES_WORKERS": "12"})
    assert tune.sizing.lane_workers == 12
    assert any("env NM_LANES_WORKERS" in n for n in tune.notes)


def test_capability_invariants_and_owner_pins():
    from nomorals.core.runtune import CAPABILITY_INVARIANTS, build_tune
    caps = []
    for kind in ("embedded", "termux", "vps", "pc", "workstation"):
        prof = _profile(kind)
        tune = build_tune(_settings(), profile=prof,
                          live=_calm(prof), environ={})
        caps.append(tune.capability_dict())
    assert all(c == caps[0] for c in caps)
    assert caps[0]["context_budget_tokens"] == \
        CAPABILITY_INVARIANTS["context_budget_tokens"]
    prof = _profile("embedded")
    pinned = build_tune(
        _settings(context_budget_tokens=64000, model_pref="best",
                  mission_autonomy=0.0, use_processes=False),
        profile=prof, live=_calm(prof), environ={})
    assert pinned.context_budget_tokens == 64000
    assert pinned.model_pref == "best"
    assert pinned.mission_autonomy == 0.0  # deliberate zero pin
    assert pinned.use_processes is False    # deliberate False pin


def test_load_settings_env_provenance_and_optional_coercion():
    from nomorals.core.config import load_settings
    settings = load_settings(
        env={"NM_HOME": "/tmp/nm10-nonexistent-home",
             "NM_RUNTIME_LANE_WORKERS": "42",
             "NM_RUNTIME_USE_PROCESSES": "false",
             "NM_RUNTIME_MISSION_AUTONOMY": "0",
             "NM_RUNTIME_AGING_S": "1.5"},
        use_env_file=False)
    assert settings.runtime.lane_workers == 42
    assert settings.runtime.use_processes is False
    assert settings.runtime.mission_autonomy == 0.0
    assert settings.runtime.aging_s == 1.5
    provenance = settings.provenance["runtime.lane_workers"]
    assert any(p["source"] == "env:NM_RUNTIME_LANE_WORKERS"
               and p["value"] == 42 for p in provenance)
    # TOML-shaped overrides land on the same fields.
    settings2 = load_settings(
        env={"NM_HOME": "/tmp/nm10-nonexistent-home"},
        overrides={"runtime.tool_batch_width": 9},
        use_env_file=False)
    assert settings2.runtime.tool_batch_width == 9
    assert any(p["source"] == "override"
               for p in settings2.provenance[
                   "runtime.tool_batch_width"])


def test_profile_gap_no_longer_claims_missing_fields():
    from nomorals.core.runtune import profile_department_gap
    gap = profile_department_gap()
    assert not any("RuntimeSettings" in g for g in gap["gaps"])


# ── planning / visuals / books departments ──────────────────────────

def _counts(department):
    from nomorals.core.department_learning import (
        department_learning_stats)
    return dict(department_learning_stats(department)["counts"])


@pytest.mark.parametrize("package", ["planning", "visuals", "books"])
def test_department_matrix_covers_every_module(package):
    import importlib
    from pathlib import Path
    dept = importlib.import_module(f"nomorals.{package}.department")
    matrix = dept.capability_matrix()
    assert not matrix["uncovered"]
    root = Path(dept.__file__).parent
    on_disk = {p.stem for p in root.glob("*.py")}
    assert on_disk <= set(matrix["modules"]), \
        on_disk - set(matrix["modules"])
    assert dept.TOOL_SPEC["department"] == package
    assert dept.SPECIALISTS


@pytest.mark.parametrize("package", ["planning", "visuals", "books"])
def test_department_qa_health_speed_demo(package):
    import importlib
    dept = importlib.import_module(f"nomorals.{package}.department")
    qa = dept.qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]
    assert dept.health()["ok"]
    assert dept.speed_proof()["ok"]
    assert dept.demo()
    assert "stats" in dept.learning_stats()


def test_planning_learning_wired_into_service_and_tool():
    before = _counts("planning")
    from nomorals.planning.service import PlanningService
    svc = PlanningService()
    assert svc.montecarlo("t", [{"id": "a", "optimistic": 1,
                                 "most_likely": 2,
                                 "pessimistic": 3}],
                          iterations=20, seed=1)["ok"]
    assert not svc.montecarlo("t", [], iterations=20)["ok"]
    after = _counts("planning")
    assert after.get("success", 0) > before.get("success", 0)
    assert after.get("denied", 0) > before.get("denied", 0)
    from nomorals.tools.planning_standalone import planning_tool
    for action in ("health", "qa", "learning", "capabilities"):
        assert planning_tool(action)["ok"] is True


def test_visuals_learning_wired_into_action():
    before = _counts("visuals")
    from nomorals.visuals.standalone import visuals_action
    assert visuals_action("profile",
                          spec={"kind": "diagram",
                                "nodes": [{"id": "a"}]})["target"]
    with pytest.raises(ValueError):
        visuals_action("render", spec=None)
    after = _counts("visuals")
    assert after.get("success", 0) > before.get("success", 0)
    assert after.get("denied", 0) > before.get("denied", 0)
    assert visuals_action("capabilities")["ok"] is True
    assert visuals_action("health")["ok"] is True


def test_books_learning_wired_into_status_and_action():
    before = _counts("books")
    from nomorals.books.standalone import books_action, books_status
    assert books_status(None)["ok"]
    with pytest.raises(ValueError):
        books_action("no-such-action")
    after = _counts("books")
    assert after.get("success", 0) > before.get("success", 0)
    assert after.get("denied", 0) > before.get("denied", 0)
    assert books_action("capabilities")["ok"] is True
    assert books_action("health")["ok"] is True
    status = books_action("status")
    assert "card_text" in status
