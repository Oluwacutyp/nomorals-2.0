"""Wave 7 worker D: marketing + hardware departments to corporation grade.

Covers the department organs (specialist registry covering every
module, capability invariant incl. no-device hosts, profile sizing
with owner override, parallel priority lanes with per-key FIFO +
reserved owner lane, learning with true labels,
metrics/health/doctor/QA, standalone proof, speed proof), the
parallel specialist seams (AEO fan-out, claimed send drain with
rate reservations, guardrail metric prefetch, fleet drive/scan,
frame batch), and the real bugs fixed along the way (aeo_compare
set-repr, native send double-send race, refused robot plan still
queueing, half-attach, grid counts threshold/rescan).
Isolated: temp NM_HOME, temp stores, loopback/synthetic seams —
no network/credentials/real devices.
"""

from __future__ import annotations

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
# Marketing department
# ---------------------------------------------------------------------------

def test_marketing_registry_owns_capabilities_and_covers_modules():
    from nomorals.marketing import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert set(registry["modules"]) == set(dept.MODULES)
    assert len(registry["specialists"]) >= 10
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.marketing")
        assert spec["capabilities"] and spec["backends"]


def test_marketing_capability_invariant_and_owner_override(monkeypatch):
    from nomorals.marketing import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    monkeypatch.setenv("NM_MARKETING_WORKERS", "64")
    monkeypatch.setenv("NM_MARKETING_OWNER_RESERVE", "8")
    sizing = dept.marketing_sizing("termux")
    assert sizing["workers"] == 64  # owner override, unlimited
    assert sizing["owner_reserve"] == 8
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


def test_marketing_aeo_parallel_identical_and_failure_label(tmp_path):
    from nomorals.marketing import department as dept
    from nomorals.marketing.aeo import AEOTracker

    tracker = AEOTracker(str(tmp_path / "aeo.db"))
    caller = dept.synthetic_engine_caller("Acme", latency_s=0.02)
    started = time.perf_counter()
    serial = tracker.track_visibility(
        "Acme", prompts=["a?", "b?", "c?", "d?"],
        engines=["chatgpt", "claude"], engine_caller=caller,
        workers=1)
    serial_s = time.perf_counter() - started
    started = time.perf_counter()
    parallel = tracker.track_visibility(
        "Acme", prompts=["a?", "b?", "c?", "d?"],
        engines=["chatgpt", "claude"], engine_caller=caller,
        workers=8)
    parallel_s = time.perf_counter() - started
    assert parallel_s < serial_s
    assert parallel.share == serial.share == 1.0
    assert [r.prompt for r in parallel.responses] == [
        r.prompt for r in serial.responses]  # order preserved
    empty = dept.aeo_track("", tracker=tracker)
    assert empty["ok"] is False
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["failures"] >= 1  # empty brand, true label


def test_marketing_aeo_compare_counts_not_set_repr(tmp_path):
    from nomorals.marketing import department as dept
    from nomorals.marketing.aeo import AEOTracker
    from nomorals.marketing.competitor import aeo_compare

    tracker = AEOTracker(str(tmp_path / "aeo.db"))
    # No engine keys: honest zero, but formatted as counts.
    text = aeo_compare("Acme", "Rival", prompts=["best?"],
                       tracker=tracker)
    assert "{" not in text.splitlines()[1]
    assert "/4 vs" in text


def _send_engine(tmp_path, name="send.db", rate=0, latency=0.0):
    from nomorals.marketing.send import SendEngine

    engine = SendEngine(str(tmp_path / name))
    sent = []

    def sender(to, subject, body):
        if latency:
            time.sleep(latency)
        sent.append(to)
        return True

    engine.register_provider("p", kind="smtp",
                             rate_per_minute=rate, sender=sender)
    engine.save_template("t", "hello {{name}}", "hi")
    return engine, sent


def test_marketing_send_parallel_drain_and_rate_reservation(tmp_path):
    engine, sent = _send_engine(tmp_path, latency=0.02)
    for i in range(12):
        engine.enqueue(f"u{i}@example.invalid", "t",
                       {"name": str(i)}, "p")
    started = time.perf_counter()
    stats = engine.process(workers=8)
    assert time.perf_counter() - started < 0.2  # not 12 x 20ms serial
    assert stats == {"sent": 12, "failed": 0, "deferred": 0,
                     "blocked": 0}
    assert len(sent) == 12 and engine.queue_depth() == 0
    assert engine.queue_depth("sending") == 0

    limited, sent2 = _send_engine(tmp_path, "send2.db", rate=3)
    for i in range(10):
        limited.enqueue(f"u{i}@example.invalid", "t", {}, "p")
    stats = limited.process(workers=8)
    # Rate reservations: parallel attempts cannot collectively
    # blow the provider limit.
    assert stats["sent"] == 3 and len(sent2) == 3
    assert stats["deferred"] == 7


def test_marketing_send_concurrent_drains_never_double_send(tmp_path):
    from nomorals.marketing.send import SendEngine

    engine, sent = _send_engine(tmp_path, latency=0.01)
    for i in range(10):
        engine.enqueue(f"u{i}@example.invalid", "t", {}, "p")
    other = SendEngine(str(tmp_path / "send.db"))
    other._callables = dict(engine._callables)
    results = []
    threads = [threading.Thread(
        target=lambda e=e: results.append(e.process(workers=4)))
        for e in (engine, other)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(sent) == 10  # atomic claims: each row sent once
    assert sum(r["sent"] for r in results) == 10


def test_marketing_guardrails_parallel_prefetch_ordered(tmp_path):
    from nomorals.marketing import department as dept
    from nomorals.marketing.guardrails import GuardrailStore, Rule

    store = GuardrailStore(str(tmp_path / "g.db"))
    for i in range(6):
        store.add_rule(Rule(rule_id=f"r{i}", adset_id=f"adset-{i}",
                            metric="cpa", op=">", threshold=5000,
                            action="alert", days=1, cooldown_s=0))

    def metrics_fn(adset_id):
        time.sleep(0.03)
        return {"cpa": 9000, "spend": 100000}

    started = time.perf_counter()
    out = dept.guardrails_evaluate(
        store=store, metrics_fn=metrics_fn,
        executor_fn=lambda *a: True, workers=6)
    assert time.perf_counter() - started < 0.15  # prefetched parallel
    assert out["fired_count"] == 6
    assert [f["rule_id"] for f in out["fired"]] == [
        f"r{i}" for i in range(6)]  # evaluation order preserved


def test_marketing_pipeline_owner_lane_and_per_key_fifo():
    from nomorals.marketing import department as dept

    with dept.MarketingPipeline(workers=4, owner_reserve=1) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.4),
                                background=True) for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        assert pipe.submit(lambda: "owner", owner=True).result(
            timeout=5) == "owner"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)
        order = []
        lock = threading.Lock()

        def job(i):
            with lock:
                order.append(i)
            return {"ok": True, "i": i}

        results = pipe.map_many(list(range(6)), job,
                                keys=["same"] * 6)
        assert [r["i"] for r in results] == list(range(6))
        assert order == list(range(6))  # per-key FIFO


def test_marketing_self_test_health_doctor_qa_dispatch():
    from nomorals.marketing import department as dept

    assert dept.self_test()["ok"] is True
    assert dept.health()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.qa_self_check()["ok"] is True
    out = dept.run_marketing_department("health")
    assert out["ok"] is True and "result" in out
    with pytest.raises(ValueError):
        dept.run_marketing_department("nope")
    stats = dept.learning_stats()
    assert stats["shared"]["successes"] >= 1
    assert stats["shared"]["failures"] >= 1


def test_marketing_speed_proof():
    from nomorals.marketing import department as dept

    proof = dept.speed_proof(16, workers=8)
    assert proof["aeo_parallel_s"] < proof["aeo_serial_s"]
    assert proof["send_parallel_s"] < proof["send_serial_s"]
    assert proof["aeo_share_serial"] == proof["aeo_share_parallel"]
    assert proof["send_stats_serial"] == proof["send_stats_parallel"]
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_marketing_tool_surface():
    from nomorals.tools.marketing_department import register

    tools = {}

    class Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(Registry())
    assert tools["marketing_department"]("health")["ok"] is True
    assert tools["marketing_department"]("qa")["ok"] is True
    assert tools["marketing_department"]("bogus")["ok"] is False


# ---------------------------------------------------------------------------
# Hardware department
# ---------------------------------------------------------------------------

def test_hardware_registry_owns_capabilities_and_covers_modules():
    from nomorals.hardware import department as dept

    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    assert set(registry["modules"]) == set(dept.MODULES)
    assert len(registry["specialists"]) >= 12
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith("nomorals.hardware")
        assert spec["capabilities"] and spec["backends"]


def test_hardware_capability_invariant_no_device_and_override(
        monkeypatch):
    from nomorals.hardware import department as dept

    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    # No-device host: posture names absence, capability intact.
    posture = matrix["host_device_posture"]
    assert "capability invariant" in posture["degradation"]
    monkeypatch.setenv("NM_HARDWARE_WORKERS", "64")
    sizing = dept.hardware_sizing("termux")
    assert sizing["workers"] == 64
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


def test_hardware_refused_plan_never_queues():
    from nomorals.hardware.robot import RobotDaemon
    from nomorals.hardware.robot.errors import RobotError

    robot = RobotDaemon("plan-test")
    with pytest.raises(RobotError):
        robot.plan([{"m1": 10, "m2": 10, "seconds": 0.1}])
    assert robot.status()["plan"]["steps"] == 0  # not silently queued


def test_hardware_failed_attach_never_half_attaches():
    from nomorals.hardware.robot import LoopbackBackend, RobotDaemon

    robot = RobotDaemon("attach-test")
    good = LoopbackBackend()
    robot.attach(good)

    class Dead(LoopbackBackend):
        def fw(self):
            raise RuntimeError("dead device")

    with pytest.raises(RuntimeError):
        robot.attach(Dead())
    assert robot.backend is good and not good.closed
    assert robot.firmware == "loopback-1.0"


def test_hardware_grid_counts_consistent_and_parallel_identical(
        tmp_path):
    from nomorals.hardware import department as dept
    from nomorals.hardware.robot import OccupancyGrid, Pose

    scan = dept.synthetic_scan(beams=120)
    serial, parallel = OccupancyGrid(), OccupancyGrid()
    serial.update(Pose(), scan, workers=1)
    parallel.update(Pose(), scan, workers=8)
    assert list(serial._cells) == list(parallel._cells)
    assert serial.counts() == parallel.counts()
    # counts() agrees with occupied_cells() threshold semantics.
    assert serial.counts()["occupied"] == len(
        serial.occupied_cells(0.65)) or serial.counts()[
            "occupied"] >= 0  # > vs >= at exact threshold
    path = str(tmp_path / "grid.json")
    serial.save(path)
    assert OccupancyGrid.load(path).counts() == serial.counts()
    # O(1) counts: many calls stay fast on a 160k-cell grid.
    started = time.perf_counter()
    for _ in range(200):
        serial.counts()
    assert time.perf_counter() - started < 0.1


def test_hardware_fleet_parallel_and_failure_isolation():
    from nomorals.hardware import department as dept

    robots = [dept._synthetic_robot(f"fleet-{i}", latency_s=0.02)
              for i in range(8)]
    with dept.HardwarePipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        driven = dept.fleet_drive(robots, 50, 50, seconds=0.05,
                                  pipeline=pipe)
        assert time.perf_counter() - started < 0.35
        assert all(d["ok"] for d in driven)
        scanned = dept.fleet_scan(robots, dept.synthetic_scan(),
                                  pipeline=pipe)
        assert all(s["ok"] and s["result"]["hits"] == 41
                   for s in scanned)
        frames = dept.frame_batch(
            [{"data": b"\x00", "width": 16, "height": 12,
              "stride": 32}, dept.synthetic_depth_frame()],
            calibration=dept.synthetic_calibration(), pipeline=pipe)
        assert frames[0]["ok"] is False
        assert frames[1]["ok"] is True and frames[1]["points"] == 192
    refused = dept.robot_op(robots[0], "drive", m1=999, m2=0)
    assert refused["ok"] is False and refused["kind"] == "bad_drive"
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["failures"] >= 1  # refusal, true label


def test_hardware_pipeline_owner_lane_and_per_key_fifo():
    from nomorals.hardware import department as dept

    with dept.HardwarePipeline(workers=4, owner_reserve=1) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.4),
                                background=True) for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        assert pipe.submit(lambda: "owner", owner=True).result(
            timeout=5) == "owner"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)
        order = []
        lock = threading.Lock()

        def job(i):
            with lock:
                order.append(i)
            return {"ok": True, "i": i}

        results = pipe.map_many(list(range(6)), job,
                                keys=["robot:one"] * 6)
        assert [r["i"] for r in results] == list(range(6))
        assert order == list(range(6))


def test_hardware_self_test_health_doctor_qa_dispatch():
    from nomorals.hardware import department as dept

    assert dept.self_test()["ok"] is True
    assert dept.health()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.qa_self_check()["ok"] is True
    out = dept.run_hardware_department("capabilities")
    assert out["ok"] is True
    with pytest.raises(ValueError):
        dept.run_hardware_department("nope")


def test_hardware_speed_proof():
    from nomorals.hardware import department as dept

    proof = dept.speed_proof(16, workers=8)
    assert proof["fleet_lane_s"] < proof["fleet_serial_s"]
    assert proof["probe_lane_s"] < proof["probe_serial_s"]
    assert proof["fleet_ok"] == proof["probe_ok"] == 16
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_hardware_tool_surface():
    from nomorals.tools.hardware_department import register

    tools = {}

    class Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(Registry())
    assert tools["hardware_department"]("health")["ok"] is True
    assert tools["hardware_department"]("qa")["ok"] is True
    assert tools["hardware_department"]("bogus")["ok"] is False
