"""Wave-6 B: location / relay / console corporations, serial queues killed.

Each department: specialists registry, health/QA/standalone proof,
parallel lanes (per-key FIFO, owner reserve, aging/backpressure
posture, error isolation, owner override), durable state with
recovery, and true-labelled department learning on success AND
failure.  No network, credentials or real traffic: fake seams and
temp stores only.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from nomorals.console import department as console_dept
from nomorals.location import department as location_dept
from nomorals.relay import department as relay_dept

DEPTS = [location_dept, relay_dept, console_dept]


# ---------------------------------------------------------------------------
# Shared corporation contract
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dept", DEPTS,
                         ids=[d.DEPARTMENT for d in DEPTS])
def test_corporation_surface(dept):
    assert {"pipeline", "corporation"} <= set(dept.SPECIALISTS)
    assert len(dept.SPECIALISTS) >= 8
    spec = dept.tool_spec()
    assert spec["name"] == f"{dept.DEPARTMENT}_department"
    assert spec["standalone"].startswith(
        f"python -m nomorals.{dept.DEPARTMENT}")
    assert spec["workers_env"] == dept.WORKERS_ENV
    assert {"health", "qa", "proof", "learning"} <= set(spec["actions"])


@pytest.mark.parametrize("dept", DEPTS,
                         ids=[d.DEPARTMENT for d in DEPTS])
def test_lanes_order_fifo_error_isolation(dept):
    assert dept.parallel_map(lambda n: n * n, range(40),
                             workers=8) == [n * n for n in range(40)]
    captured = dept.parallel_map(lambda n: 1 // n, [2, 0, 1],
                                 workers=3, capture_errors=True)
    assert captured[0] == 0 and captured[2] == 1
    assert captured[1]["ok"] is False
    # Per-key FIFO: same key serial in order, keys parallel.
    seen: dict[str, list[int]] = {}
    guard = threading.Lock()

    def work(item):
        key, n = item
        time.sleep(0.004 * (5 - n))
        with guard:
            seen.setdefault(key, []).append(n)
        return item

    items = [(f"k{i % 4}", i // 4) for i in range(20)]
    assert dept.parallel_map(work, items, workers=8,
                             key=lambda it: it[0]) == items
    assert all(v == sorted(v) for v in seen.values())


@pytest.mark.parametrize("dept", DEPTS,
                         ids=[d.DEPARTMENT for d in DEPTS])
def test_owner_override_and_learning_labels(dept, monkeypatch):
    monkeypatch.setenv(dept.WORKERS_ENV, "3")
    assert dept.resolve_workers(items=50) == 3
    monkeypatch.setenv(dept.WORKERS_ENV, "0")  # unlimited: work-sized
    assert dept.resolve_workers(items=50) == 50
    assert dept.resolve_workers(7, items=50) == 7
    # True labels: denied/permission never success or failure.
    before = dept.metrics()["actions"].get("wave6_probe", {})
    dept.record_outcome("wave6_probe", True)
    dept.record_outcome("wave6_probe", False, status="errored")
    dept.record_outcome("wave6_probe", False, status="denied")
    dept.record_outcome("wave6_probe", False, status="permission")
    row = dept.metrics()["actions"]["wave6_probe"]
    assert row["success"] == before.get("success", 0) + 1
    assert row["failure"] == before.get("failure", 0) + 1
    assert row["statuses"].get("denied", 0) >= 1
    stats = dept.learning_stats()
    assert stats["department"] == dept.DEPARTMENT
    assert "shared" in stats and "evolution_targets" in stats


@pytest.mark.parametrize("dept", DEPTS,
                         ids=[d.DEPARTMENT for d in DEPTS])
def test_owner_lane_under_saturation(dept):
    proof = dept._owner_under_saturation(slow_s=0.2,
                                         background_jobs=8)
    assert proof["ok"], proof
    assert proof["interactive_reserve"] >= 1


# ---------------------------------------------------------------------------
# Location
# ---------------------------------------------------------------------------

def test_location_spatial_index_and_bbox():
    from nomorals.location.geofence import circle_fence, polygon_fence
    from nomorals.location.primitives import LatLon

    fences = [circle_fence(f"f-{i}", "x",
                           LatLon(6.5 + i * 0.01, 3.37), 800.0)
              for i in range(40)]
    fences.append(polygon_fence("poly", "p", [
        LatLon(6.50, 3.36), LatLon(6.50, 3.40),
        LatLon(6.54, 3.40), LatLon(6.54, 3.36)]))
    index = location_dept.SpatialIndex(fences)
    for point in (LatLon(6.5244, 3.3792), LatLon(0, 0),
                  LatLon(6.50, 3.36)):
        assert [f.id for f in index.containing(point)] == sorted(
            f.id for f in fences if f.contains(point))
    rows = location_dept.contains_many(LatLon(6.5244, 3.3792), fences)
    assert [r["fence_id"] for r in rows] == [f.id for f in fences]
    near = location_dept.nearest_fences(LatLon(6.5244, 3.3792),
                                        fences, limit=3)
    assert len(near) == 3
    assert near[0]["distance_m"] <= near[-1]["distance_m"]
    # Antimeridian circle: bbox must not wrongly reject.
    edge = circle_fence("edge", "e", LatLon(0.0, 179.95), 20_000.0)
    assert edge.bbox is None
    assert edge.contains(LatLon(0.0, -179.95))


def test_location_evaluate_many_and_denied(tmp_path):
    from nomorals.location.fences import FenceStore
    from nomorals.location.primitives import LatLon
    from nomorals.location.privacy import ConsentStore

    jobs = location_dept._demo_world(tmp_path, people=6)
    assert all(not r["events"]
               for r in location_dept.evaluate_many(jobs, workers=6))
    for job in jobs:
        job["loc"] = LatLon(6.60, 3.50)
    exited = location_dept.evaluate_many(jobs, workers=6)
    assert all([e["event"] for e in r["events"]] == ["exited"]
               for r in exited)
    # No consent: evaluated False, denied label, nothing stored.
    store = FenceStore(tmp_path / "noconsent")
    consent = ConsentStore(tmp_path / "noconsent")
    denied = location_dept.evaluate_many([{
        "store": store, "consent": consent, "person_id": "owner",
        "loc": LatLon(6.5244, 3.3792)}])
    assert denied[0]["evaluated"] is False
    assert denied[0]["reason"] == "no-consent"
    health = location_dept.health(tmp_path / "person-0")
    assert health["ok"] and health["fences"] == 1
    assert health["consent_grants"] == 2


def test_location_corrupt_stores_recover(tmp_path):
    from nomorals.location.fences import FenceStore
    from nomorals.location.privacy import ConsentStore

    consent = ConsentStore(tmp_path)
    (tmp_path / "consent.json").write_text("{bad", encoding="utf-8")
    assert consent.has_consent("owner", "geofence") is False
    assert consent.degraded_reason()
    assert list(tmp_path.glob("consent.json.corrupt-*"))
    store = FenceStore(tmp_path)
    (tmp_path / "fences.json").write_text("{bad", encoding="utf-8")
    assert store.fences() == [] and store.degraded_reason()


def test_location_live_parallel_recipients(tmp_path):
    from nomorals.location.live import LiveLocationBroker
    from nomorals.location.primitives import LatLon
    from nomorals.location.privacy import ConsentStore

    consent = ConsentStore(tmp_path)
    consent.grant("owner", "live-share")
    sent: list[str] = []
    guard = threading.Lock()

    def sender(chat, loc):
        time.sleep(0.03)
        with guard:
            sent.append(chat)
        return True

    broker = LiveLocationBroker(
        tmp_path, consent=consent, sender=sender).with_fanout(
            location_dept.parallel_fanout)
    broker.start_session("owner", [f"chat-{i}" for i in range(8)],
                         ttl_s=600)
    started = time.perf_counter()
    decisions = broker.evaluate("owner", LatLon(6.5244, 3.3792))
    elapsed = time.perf_counter() - started
    assert decisions[0]["decision"] == "forwarded"
    assert sorted(sent) == [f"chat-{i}" for i in range(8)]
    assert elapsed < 0.15  # serial would be >= 0.24


def test_location_qa_and_proof():
    qa = location_dept.qa_self_check()
    assert qa["ok"], qa["checks"]
    proof = location_dept.self_proof(people=12, dispatch_s=0.02)
    assert proof["ok"], proof
    assert proof["speedup"] > 2.0
    assert proof["serial"]["events"] == proof["parallel"]["events"]


# ---------------------------------------------------------------------------
# Relay
# ---------------------------------------------------------------------------

def test_relay_parallel_sync_exactly_once(tmp_path):
    engine, store, github, sent, opened = relay_dept._demo_engine(
        tmp_path / "tickets.json", tickets=12, latency_s=0.02)
    started = time.perf_counter()
    result = relay_dept.sync_many(engine, store, workers=12)
    elapsed = time.perf_counter() - started
    assert result["synced"] == 12 and result["posted"] == 12
    assert elapsed < 0.6  # serial two-call syncs would exceed this
    assert relay_dept.sync_many(engine, store)["posted"] == 0
    assert relay_dept.audit_store(store)["ok"]
    health = relay_dept.health(store)
    assert health["ok"] and health["board"]["open"] == 12


def test_relay_store_indexes_copies_migration_quarantine(tmp_path):
    from nomorals.relay.store import TicketLink, TicketRelayStore

    path = tmp_path / "tickets.json"
    path.write_text(json.dumps([TicketLink(
        ref="T-old", repo="owner/repo", issue_number=7,
        state="open").to_dict()]), encoding="utf-8")
    store = TicketRelayStore(path)
    link = store.get("T-old")
    assert link is not None
    assert store.find_by_issue("owner/repo", 7).ref == "T-old"
    link.title = "mutated copy"
    assert store.get("T-old").title != "mutated copy"  # copy-on-read
    store.update(link)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema"] == 1  # migrated on save
    assert store.update_many([link]) == 1
    with pytest.raises(Exception):
        store.add(TicketLink(ref="T-old", repo="owner/repo"))
    bad = tmp_path / "bad.json"
    bad.write_text("{bad", encoding="utf-8")
    bstore = TicketRelayStore(bad)
    assert bstore.list_all() == [] and bstore.degraded_reason()
    assert list(tmp_path.glob("bad.json.corrupt-*"))


def test_relay_pending_refile_close(tmp_path):
    from nomorals.relay.relay import RelayEngine
    from nomorals.relay.store import TicketRelayStore

    store = TicketRelayStore(tmp_path / "t.json")
    engine = RelayEngine(relay_dept._FakeGitHub(
        fail_repos=("owner/repo",)), send=None)
    refused = engine.open_ticket(store, repo="owner/repo",
                                 title="x", origin_chat="discord:1")
    assert refused["ok"] is False
    engine.github = relay_dept._FakeGitHub()
    refiled = relay_dept.refile_failed(engine, store)
    assert refiled[0]["ok"] and refiled[0]["refiled_from"]
    ref = refiled[0]["ref"]
    engine.github.add_human_comment(
        "owner/repo", refiled[0]["issue_number"], "hi")
    engine.sync_ticket(store, ref)  # no sender: queues pending
    assert relay_dept.board_stats(store)["pending_posts"] >= 1
    delivered: list[str] = []
    engine.send = lambda c, t: delivered.append(t) or {"ok": True}
    flushed = relay_dept.deliver_pending_many(engine, store)
    assert flushed["ok"] and flushed["remaining"] == 0 and delivered
    closed = relay_dept.close_many(engine, store, [ref])
    assert closed[0]["ok"]


def test_relay_qa_and_proof():
    qa = relay_dept.qa_self_check()
    assert qa["ok"], qa["checks"]
    proof = relay_dept.self_proof()
    assert proof["ok"], proof
    assert proof["speedup"] > 2.0


# ---------------------------------------------------------------------------
# Console
# ---------------------------------------------------------------------------

def test_console_event_buffer_bounded_owner_kept():
    from nomorals.console.godconsole import EventBuffer

    buf = EventBuffer(max_events=10, max_pending=50)
    for i in range(500):
        buf.push(f"bg-{i}")
    buf.push("owner-alert", owner=True)
    drained = buf.drain()
    stats = buf.stats()
    assert stats["dropped"] > 0
    assert "owner-alert" in drained
    assert len(drained) <= 20


def test_console_slow_command_never_blocks_ui():
    from nomorals.console.godconsole import GodConsole

    def handler(cmd):
        if cmd == "slow":
            time.sleep(0.4)
        return f"out:{cmd}"

    gc = GodConsole(snapshot=lambda: {}, on_command=handler,
                    command_grace_s=0.02)
    try:
        started = time.perf_counter()
        for ch in "slow":
            gc._handle_key(ch)
        gc._handle_key("\r")
        submit_s = time.perf_counter() - started
        assert submit_s < 0.2
        for ch in "fast":
            gc._handle_key(ch)
        gc._handle_key("\r")
        assert gc.wait_idle(timeout=2.0)
        out = "\n".join(gc._output_lines)
        assert "out:slow" in out and "out:fast" in out
        assert gc.command_stats()["completed"] == 2
    finally:
        gc.close()


def test_console_instant_command_lands_within_grace():
    from nomorals.console.godconsole import GodConsole

    gc = GodConsole(snapshot=lambda: {},
                    on_command=lambda c: f"out:{c}")
    try:
        for ch in "status":
            gc._handle_key(ch)
        gc._handle_key("\r")
        assert gc._show_output
        assert "out:status" in gc._output_lines[-1]
    finally:
        gc.close()


def test_console_panels_commands_search():
    panels = console_dept.render_panels({
        "good": lambda: "fine",
        "bad": lambda: (_ for _ in ()).throw(RuntimeError("boom")),
    })
    assert panels["good"] == "fine"
    assert panels["bad"]["placeholder"] == "bad unavailable"
    views = console_dept.render_views_many({}, ["status", "health"])
    assert len(views) == 2 and all(views.values())
    results = console_dept.run_commands_many(
        lambda c: c.upper(), ["a", "b", "c"])
    assert [r["output"] for r in results] == ["A", "B", "C"]
    assert console_dept.complete_many(["da"])["da"]
    health = console_dept.health()
    assert health["ok"] and health["commands"] > 0


def test_console_qa_and_proof():
    qa = console_dept.qa_self_check()
    assert qa["ok"], qa["checks"]
    proof = console_dept.self_proof(panels=16, panel_s=0.04)
    assert proof["ok"], proof
    assert proof["ui_submit"]["ok"]
    assert proof["speedup"] > 2.0
