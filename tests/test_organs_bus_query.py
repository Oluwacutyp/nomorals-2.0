import json
import os
from types import SimpleNamespace

import pytest

from nomorals.organs_bus.query import (format_organs_bus_query,
                                       organs_bus_is_write,
                                       organs_bus_query)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = organs_bus_query("status", root=root)
    assert out["ok"] and out["stats"]["pending"] == 0
    assert out["stats"]["store_state"] == "absent"
    assert out["provenance"] == "organs_bus organ"
    for action in ("home", "actions", "help", "topics", "pending",
                   "dead", "audit", "triage", "retention",
                   "replay_plan", "health"):
        assert organs_bus_query(action, root=root)["ok"], action
    specs = organs_bus_query("specialists", root=root, limit=2)
    assert specs["total"] >= 10 and len(specs["items"]) == 2
    assert specs["has_more"] is True
    assert "Organs bus specialists" in format_organs_bus_query(specs)
    assert organs_bus_is_write("publish")
    assert organs_bus_is_write("command")
    assert not organs_bus_is_write("pending")
    assert organs_bus_query("event", root=root,
                            event_id="nope")["error_kind"] == \
        "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_publish_pending_topics_drain_round_trip(tmp_path):
    root = str(tmp_path)
    first = organs_bus_query(
        "publish", root=root, kind="finding", dst="organ-a",
        src="probe", payload={"n": 1}, priority=0, owner=False)
    assert first["ok"] and first["published"] == 1
    event = first["events"][0]
    assert event["priority"] == 0.0 and event["owner"] is False
    batch = organs_bus_query("publish_many", root=root, events=[
        {"kind": "finding", "dst": "organ-a", "payload": {"n": 2}},
        {"kind": "alert", "dst": "organ-b", "payload": {"n": 3}},
    ])
    assert batch["published"] == 2
    status = organs_bus_query("status", root=root)
    assert status["stats"]["pending"] == 3
    assert status["stats"]["pending_by_topic"] == {
        "organ-a": 2, "organ-b": 1}
    assert str(tmp_path) not in str(status)
    topics = organs_bus_query("topics", root=root, limit=1)
    assert topics["total"] == 2 and topics["has_more"] is True
    pending = organs_bus_query("pending", root=root, dst="organ-a",
                               limit=1)
    assert pending["total"] == 2 and len(pending["items"]) == 1
    found = organs_bus_query("event", root=root,
                             event_id=event["id"])
    assert found["ok"] and found["consumed"] is False
    drained = organs_bus_query("drain", root=root, dst="organ-a",
                               limit=10)
    assert [e["payload"]["n"] for e in drained["events"]] == [1, 2]
    assert drained["pending"] == 0
    # Exactly once: a second drain never re-delivers.
    assert organs_bus_query("drain", root=root, dst="organ-a")[
        "drained"] == 0
    released = organs_bus_query("release", root=root,
                                event_id=event["id"])
    assert released["ok"] and released["attempts"] == 1
    assert organs_bus_query("pending", root=root)["total"] == 2
    compacted = organs_bus_query("compact", root=root)
    assert compacted["ok"] and compacted["compact"]["kept"] == 2


def test_dead_letter_replay_dispatch_and_audit(tmp_path):
    root = str(tmp_path)
    organs_bus_query("publish", root=root, kind="poison",
                     dst="organ-a", payload={"n": 9},
                     event_id="wave250-poison")
    # Dispatch with no subscriber: unrouted, still pending.
    result = organs_bus_query("dispatch", root=root, workers=0)
    assert result["ok"] and result["dispatch"]["unrouted"] == 1
    assert organs_bus_query("pending", root=root)["total"] == 1
    dead = organs_bus_query("dead_letter", root=root,
                            event_id="wave250-poison",
                            reason="probe failure")
    assert dead["ok"] and dead["dead_lettered"] is True
    review = organs_bus_query("dead", root=root)
    assert review["total"] == 1
    assert review["items"][0]["reason"] == "probe failure"
    triage = organs_bus_query("triage", root=root)
    assert triage["triage"]["by_destination"] == {"organ-a": 1}
    plan = organs_bus_query("replay_plan", root=root)
    assert plan["replay_plan"]["would_replay"] == 1
    audit = organs_bus_query("audit", root=root)
    assert audit["ok"] and audit["audit"]["dead_lettered"] == 1
    assert str(tmp_path) not in str(audit)
    replayed = organs_bus_query("replay", root=root,
                                event_id="wave250-poison")
    assert replayed["replayed"] == 1
    assert organs_bus_query("pending", root=root)["total"] == 1
    assert organs_bus_query("replay", root=root,
                            event_id="wave250-poison")[
        "error_kind"] == "not_found"
    retention = organs_bus_query("retention", root=root)
    assert retention["retention"]["kept"] == 1


def test_backpressure_owner_override_and_command(tmp_path):
    root = str(tmp_path)
    organs_bus_query("publish", root=root, kind="k", dst="organ-a",
                     max_pending=1)
    full = organs_bus_query("publish", root=root, kind="k",
                            dst="organ-a", max_pending=1)
    assert full["error_kind"] == "refused"
    # Owner lane bypasses the bound; max_pending=0 is unlimited.
    owner = organs_bus_query("publish", root=root, kind="k",
                             dst="organ-a", max_pending=1,
                             owner=True)
    assert owner["ok"]
    assert organs_bus_query("publish", root=root, kind="k",
                            dst="organ-a", max_pending=0)["ok"]
    cmd = organs_bus_query("command", root=root, text="bus status")
    assert cmd["ok"] and cmd["action"] == "status"
    cmd = organs_bus_query("command", root=root,
                           text="pending for organ-a")
    assert cmd["ok"] and cmd["action"] == "pending"
    assert cmd["total"] == 3
    cmd = organs_bus_query("command", root=root,
                           text="dead letters")
    assert cmd["ok"] and cmd["action"] == "dead"
    bad = organs_bus_query("command", root=root,
                           text="frobnicate secret")
    assert bad["error_kind"] == "bad_input"
    assert "secret" not in str(bad)


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "publish", "owner": "false"},
        {"action": "publish", "priority": "false"},
        {"action": "publish", "priority": True},
        {"action": "publish", "payload": "bare-string"},
        {"action": "publish", "event": "bare-string"},
        {"action": "publish_many", "events": "bare-string"},
        {"action": "publish_many", "events": [{"kind": 123}]},
        {"action": "publish_many", "events": []},
        {"action": "pending", "kinds": "finding"},
        {"action": "pending", "limit": "false"},
        {"action": "pending", "limit": True},
        {"action": "pending", "limit": 0},
        {"action": "drain", "offset": 1},
        {"action": "dispatch", "workers": 1.5},
        {"action": "publish", "max_pending": -1},
        {"action": "event"},
        {"action": "dead_letter", "event_id": "x"},
        {"action": "release", "event_id": 123},
        {"action": "status", "bogus": 1},
        {"action": "nope-secret"},
        {"action": 123},
    )
    for kw in cases:
        out = organs_bus_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
        assert "secret" not in str(out)
    assert not os.path.exists(tmp_path / "home")
    assert organs_bus_query("status", root="   ")[
        "error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_sibling_strictness(tmp_path):
    log = tmp_path / "organ_events.jsonl"
    log.write_text("{corrupt\n", encoding="utf-8")
    for action in ("status", "pending", "publish", "drain",
                   "compact", "audit"):
        out = organs_bus_query(action, root=str(tmp_path))
        assert out["error_kind"] == "unavailable", action
        assert "quarantined by name" in out["error"]
    # The damaged store is left exactly as found, never emptied.
    assert log.read_text(encoding="utf-8") == "{corrupt\n"
    # Catalog reads do not depend on the store.
    assert organs_bus_query("specialists", root=str(tmp_path),
                            limit=1)["ok"]
    log.write_text(json.dumps(
        {"id": "e1", "kind": "k", "dst": "organ-a"}) + "\n",
        encoding="utf-8")
    state = tmp_path / "organ_events.jsonl.state.json"
    state.write_text("{corrupt", encoding="utf-8")
    assert organs_bus_query("status", root=str(tmp_path))[
        "error_kind"] == "unavailable"
    assert state.read_text(encoding="utf-8") == "{corrupt"
    state.unlink()
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert organs_bus_query("status", root=str(link))[
        "error_kind"] == "refused"
    # Sibling strictness in the touched organ.
    from nomorals.organs_bus import department
    from nomorals.organs_bus.bus import PersistedBus
    from nomorals.organs_bus.lanes import (TopicLaneExecutor,
                                           resolve_lane_workers)
    from nomorals.organs_bus.specialists import (audit, recovery,
                                                 retention, routing)

    with pytest.raises(ValueError):
        PersistedBus("   ")
    with pytest.raises(TypeError):
        PersistedBus(tmp_path / "b.jsonl", max_attempts="false")
    with pytest.raises(TypeError):
        PersistedBus(tmp_path / "b.jsonl", retry_backoff_s="false")
    bus = PersistedBus(tmp_path / "b.jsonl")
    with pytest.raises(TypeError):
        bus.publish_many("bare-string")
    with pytest.raises(TypeError):
        bus.drain(limit="false")
    with pytest.raises(TypeError):
        bus.drain(kinds="finding")
    with pytest.raises(TypeError):
        bus.dead_letter("bare-string", "reason")
    with pytest.raises(TypeError):
        bus.replay_dead_letters(limit=True)
    bus.close()
    with pytest.raises(TypeError):
        resolve_lane_workers(True)
    with pytest.raises(TypeError):
        TopicLaneExecutor(owner_reserve="false")
    with TopicLaneExecutor(workers=1) as lanes:
        with pytest.raises(TypeError):
            lanes.submit("topic", lambda: None, owner="false")
        with pytest.raises(TypeError):
            lanes.map_keyed("bare-string", str, lambda x: x)
        with pytest.raises(TypeError):
            lanes.shutdown(wait="false")
    with pytest.raises(TypeError):
        department.record_outcome("organs_bus", "probe", "false")
    with pytest.raises(TypeError):
        department.evolution_targets("false")
    unknown = department.run_organs_bus_department("nope-secret")
    assert unknown["ok"] is False and "secret" not in str(unknown)
    with pytest.raises(TypeError):
        routing.route_keys("bare-string")
    with pytest.raises(ValueError):
        routing.TopicRouter().subscribe("  ", lambda e: None)
    with pytest.raises(ValueError):
        audit.audit_files("   ")
    with pytest.raises(TypeError):
        recovery.replay_plan(bus, limit="false")
    with pytest.raises(TypeError):
        retention.RetentionPolicy(keep_all="false")
    with pytest.raises(TypeError):
        retention.RetentionPolicy().should_compact("bare-string")


def test_health_metrics_learning_qa_shapes(tmp_path):
    root = str(tmp_path / "home")
    health = organs_bus_query("health", root=root)
    assert health["ok"] and health["health"]["status"] == "ok"
    assert str(tmp_path) not in str(health)
    metrics = organs_bus_query("metrics", root=root)
    assert metrics["ok"] and "actions" in metrics["metrics"]
    learning = organs_bus_query("learning", root=root)
    assert learning["ok"] and "shared" in learning["learning"]
    targets = organs_bus_query("targets", root=root, limit=2)
    assert targets["ok"] and len(targets["items"]) <= 2
    caps = organs_bus_query("capabilities", root=root)
    assert caps["ok"] and caps["capabilities"]["specialists"]
    qa = organs_bus_query("qa", root=root)
    assert qa["ok"] and qa["qa"]["ok"] is True
    assert not os.path.exists(tmp_path / "home")


def test_endpoint_post_only_cli_and_brain_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_ORGAN_BUS_PATH", raising=False)
    monkeypatch.delenv("NM_AUTONOMY_ORGAN_BUS_PATH", raising=False)
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints,
                                              HttpError)
    assert ("GET", "/v1/devon/organs_bus",
            "devon_organs_bus") in ROUTES
    assert "GET /v1/devon/organs_bus" in ROUTE_DOCS
    assert "POST /v1/devon/organs_bus" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_organs_bus(
        req("GET", {"action": "status"}))
    payload = json.loads(raw)
    assert status == 200 and payload["stats"]["pending"] == 0
    assert "reply" not in payload and "items" not in payload
    assert str(tmp_path) not in raw.decode()
    assert not os.path.exists(tmp_path / "organ_events.jsonl")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_organs_bus(req("GET", {"action": "publish"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_organs_bus(req("GET", {"action": "pending"}))
    with pytest.raises(HttpError):
        svc.h_devon_organs_bus(req("GET", {
            "action": "status", "dst": "organ-a"}))
    with pytest.raises(HttpError):
        svc.h_devon_organs_bus(req("POST", body={
            "action": "publish", "owner": "false"}))
    status, _ct, raw = svc.h_devon_organs_bus(req("POST", body={
        "action": "publish", "kind": "finding", "dst": "organ-a",
        "payload": {"n": 1}, "priority": 0}))
    assert status == 200 and json.loads(raw)["published"] == 1
    assert str(tmp_path) not in raw.decode()
    status, _ct, raw = svc.h_devon_organs_bus(req("POST", body={
        "action": "pending", "dst": "organ-a"}))
    assert json.loads(raw)["total"] == 1
    from nomorals.organs_bus.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["pending", "--root", str(tmp_path),
                 "--limit", "2"]) == 0
    assert main(["dead", "--root", str(tmp_path), "--json"]) == 0
    assert main(["health"]) == 0  # legacy no-flag shape preserved
    # Brain tool: legacy shapes preserved, query actions delegated.
    from nomorals.tools.organs_bus import register

    class _Registry:
        def register(self, *_a, **_k):
            return lambda fn: fn

    tool = register(_Registry())
    assert set(tool("health")) == {"ok", "health"}
    assert set(tool("metrics")) == {"ok", "metrics"}
    assert set(tool("learning")) == {"ok", "learning"}
    assert set(tool("status")) == {"ok", "health"}
    assert tool("qa")["ok"] is True
    assert tool("pending")["ok"] is True
    unknown = tool("frobnicate-secret")
    assert unknown["ok"] is False and "secret" not in str(unknown)
