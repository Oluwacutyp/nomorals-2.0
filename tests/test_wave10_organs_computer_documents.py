"""Wave-10 worker B: organs_bus + computer + documents corporations.

Machinery only: temp homes, labelled fake bridge/handlers, sample
documents.  No network, credentials, real desktop, or real traffic.
Every module of the three departments is imported by name below so
the QA surface is real: each must declare ``__all__``, carry a
docstring, and every declared name must exist.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest

# -- every module in the three departments, imported by name ---------------
import nomorals.computer
import nomorals.computer.__main__
import nomorals.computer.department
import nomorals.computer.failures
import nomorals.computer.loop
import nomorals.computer.protocol
import nomorals.computer.provision
import nomorals.computer.screen_join
import nomorals.computer.service
import nomorals.computer.sessions
import nomorals.computer.watch
import nomorals.documents
import nomorals.documents.__main__
import nomorals.documents.citations
import nomorals.documents.compare
import nomorals.documents.contracts
import nomorals.documents.convert
import nomorals.documents.corpus
import nomorals.documents.decks
import nomorals.documents.decks.attribution
import nomorals.documents.decks.edit
import nomorals.documents.decks.model
import nomorals.documents.decks.ooxml
import nomorals.documents.decks.parity
import nomorals.documents.decks.render
import nomorals.documents.department
import nomorals.documents.errors
import nomorals.documents.expose
import nomorals.documents.indd
import nomorals.documents.indd.attribution
import nomorals.documents.indd.attrs
import nomorals.documents.indd.container
import nomorals.documents.indd.convert
import nomorals.documents.indd.database
import nomorals.documents.indd.errors
import nomorals.documents.indd.fidelity
import nomorals.documents.indd.header
import nomorals.documents.indd.idml
import nomorals.documents.indd.idml_animation
import nomorals.documents.indd.idml_applied
import nomorals.documents.indd.idml_attrs
import nomorals.documents.indd.idml_designmap
import nomorals.documents.indd.idml_export
import nomorals.documents.indd.idml_graphic
import nomorals.documents.indd.idml_media
import nomorals.documents.indd.idml_resources
import nomorals.documents.indd.idml_spread
import nomorals.documents.indd.idml_story
import nomorals.documents.indd.idml_storylink
import nomorals.documents.indd.idml_styles
import nomorals.documents.indd.idml_transparency
import nomorals.documents.indd.idml_values
import nomorals.documents.indd.idml_xml
import nomorals.documents.indd.ids
import nomorals.documents.indd.model
import nomorals.documents.indd.object
import nomorals.documents.indd.parity
import nomorals.documents.index
import nomorals.documents.limits
import nomorals.documents.manifest
import nomorals.documents.model
import nomorals.documents.ocr
import nomorals.documents.pagewise
import nomorals.documents.parsers
import nomorals.documents.pdf_tables
import nomorals.documents.pdfcraft
import nomorals.documents.pdfcraft.attribution
import nomorals.documents.pdfcraft.cos
import nomorals.documents.pdfcraft.edit
import nomorals.documents.pdfcraft.model
import nomorals.documents.pdfcraft.parity
import nomorals.documents.requirements
import nomorals.documents.sheets
import nomorals.documents.sheets.attribution
import nomorals.documents.sheets.calc
import nomorals.documents.sheets.edit
import nomorals.documents.sheets.formula
import nomorals.documents.sheets.fuzz
import nomorals.documents.sheets.model
import nomorals.documents.sheets.ooxml
import nomorals.documents.sheets.parity
import nomorals.documents.summarize
import nomorals.documents.versions
import nomorals.documents.word
import nomorals.documents.word.attribution
import nomorals.documents.word.edit
import nomorals.documents.word.model
import nomorals.documents.word.ooxml
import nomorals.documents.word.parity
import nomorals.documents.writers
import nomorals.organs_bus
import nomorals.organs_bus.__main__
import nomorals.organs_bus.bus
import nomorals.organs_bus.department
import nomorals.organs_bus.lanes
import nomorals.organs_bus.specialists
import nomorals.organs_bus.specialists.audit
import nomorals.organs_bus.specialists.recovery
import nomorals.organs_bus.specialists.retention
import nomorals.organs_bus.specialists.routing

_MODULE_NAMES = [
    "nomorals.computer",
    "nomorals.computer.__main__",
    "nomorals.computer.department",
    "nomorals.computer.failures",
    "nomorals.computer.loop",
    "nomorals.computer.protocol",
    "nomorals.computer.provision",
    "nomorals.computer.screen_join",
    "nomorals.computer.service",
    "nomorals.computer.sessions",
    "nomorals.computer.watch",
    "nomorals.documents",
    "nomorals.documents.__main__",
    "nomorals.documents.citations",
    "nomorals.documents.compare",
    "nomorals.documents.contracts",
    "nomorals.documents.convert",
    "nomorals.documents.corpus",
    "nomorals.documents.decks",
    "nomorals.documents.decks.attribution",
    "nomorals.documents.decks.edit",
    "nomorals.documents.decks.model",
    "nomorals.documents.decks.ooxml",
    "nomorals.documents.decks.parity",
    "nomorals.documents.decks.render",
    "nomorals.documents.department",
    "nomorals.documents.errors",
    "nomorals.documents.expose",
    "nomorals.documents.indd",
    "nomorals.documents.indd.attribution",
    "nomorals.documents.indd.attrs",
    "nomorals.documents.indd.container",
    "nomorals.documents.indd.convert",
    "nomorals.documents.indd.database",
    "nomorals.documents.indd.errors",
    "nomorals.documents.indd.fidelity",
    "nomorals.documents.indd.header",
    "nomorals.documents.indd.idml",
    "nomorals.documents.indd.idml_animation",
    "nomorals.documents.indd.idml_applied",
    "nomorals.documents.indd.idml_attrs",
    "nomorals.documents.indd.idml_designmap",
    "nomorals.documents.indd.idml_export",
    "nomorals.documents.indd.idml_graphic",
    "nomorals.documents.indd.idml_media",
    "nomorals.documents.indd.idml_resources",
    "nomorals.documents.indd.idml_spread",
    "nomorals.documents.indd.idml_story",
    "nomorals.documents.indd.idml_storylink",
    "nomorals.documents.indd.idml_styles",
    "nomorals.documents.indd.idml_transparency",
    "nomorals.documents.indd.idml_values",
    "nomorals.documents.indd.idml_xml",
    "nomorals.documents.indd.ids",
    "nomorals.documents.indd.model",
    "nomorals.documents.indd.object",
    "nomorals.documents.indd.parity",
    "nomorals.documents.index",
    "nomorals.documents.limits",
    "nomorals.documents.manifest",
    "nomorals.documents.model",
    "nomorals.documents.ocr",
    "nomorals.documents.pagewise",
    "nomorals.documents.parsers",
    "nomorals.documents.pdf_tables",
    "nomorals.documents.pdfcraft",
    "nomorals.documents.pdfcraft.attribution",
    "nomorals.documents.pdfcraft.cos",
    "nomorals.documents.pdfcraft.edit",
    "nomorals.documents.pdfcraft.model",
    "nomorals.documents.pdfcraft.parity",
    "nomorals.documents.requirements",
    "nomorals.documents.sheets",
    "nomorals.documents.sheets.attribution",
    "nomorals.documents.sheets.calc",
    "nomorals.documents.sheets.edit",
    "nomorals.documents.sheets.formula",
    "nomorals.documents.sheets.fuzz",
    "nomorals.documents.sheets.model",
    "nomorals.documents.sheets.ooxml",
    "nomorals.documents.sheets.parity",
    "nomorals.documents.summarize",
    "nomorals.documents.versions",
    "nomorals.documents.word",
    "nomorals.documents.word.attribution",
    "nomorals.documents.word.edit",
    "nomorals.documents.word.model",
    "nomorals.documents.word.ooxml",
    "nomorals.documents.word.parity",
    "nomorals.documents.writers",
    "nomorals.organs_bus",
    "nomorals.organs_bus.__main__",
    "nomorals.organs_bus.bus",
    "nomorals.organs_bus.department",
    "nomorals.organs_bus.lanes",
    "nomorals.organs_bus.specialists",
    "nomorals.organs_bus.specialists.audit",
    "nomorals.organs_bus.specialists.recovery",
    "nomorals.organs_bus.specialists.retention",
    "nomorals.organs_bus.specialists.routing",
]

import importlib as _importlib

# importlib, not attribute access: some package __init__ exports
# shadow submodule attributes (e.g. indd.convert the function).
_MODULES = [_importlib.import_module(name) for name in _MODULE_NAMES]


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    for var in list(os.environ):
        if var.startswith(("NM_ORGANS_BUS_", "NM_COMPUTER_",
                           "NM_DOCUMENTS_")):
            monkeypatch.delenv(var, raising=False)
    yield


def test_every_module_declares_surface_and_docstring():
    assert len(_MODULES) >= 90
    for module in _MODULES:
        assert module.__doc__ and module.__doc__.strip(), module.__name__
        declared = getattr(module, "__all__", None)
        assert declared, f"{module.__name__} declares no __all__"
        for name in declared:
            assert hasattr(module, name), \
                f"{module.__name__}.__all__ names missing {name!r}"


# -- organs_bus: idempotency, coercion, recovery, lock-free handler --------


def test_organs_bus_duplicate_publish_is_idempotent(tmp_path):
    from nomorals.organs_bus.bus import PersistedBus

    bus = PersistedBus(tmp_path / "bus.jsonl")
    first = bus.publish(kind="k", dst="organ-a", id="evt-1",
                        payload={"n": 1})
    again = bus.publish(kind="k", dst="organ-a", id="evt-1",
                        payload={"n": 2})
    assert again["id"] == first["id"]
    assert again["payload"] == {"n": 1}  # stored event stands
    batch = bus.publish_many([
        {"kind": "k", "dst": "organ-a", "id": "evt-2",
         "payload": {"n": 3}},
        {"kind": "k", "dst": "organ-a", "id": "evt-2",
         "payload": {"n": 4}},
        {"kind": "k", "dst": "organ-a", "id": "evt-1",
         "payload": {"n": 5}},
    ])
    assert [e["payload"]["n"] for e in batch] == [3, 3, 1]
    assert bus.pending_count() == 2
    assert bus.stats()["counters"]["duplicates"] == 3
    drained = bus.drain(limit=10)
    assert [e["payload"]["n"] for e in drained] == [1, 3]
    bus.close()


def test_organs_bus_priority_owner_coercion(tmp_path):
    from nomorals.organs_bus.bus import PersistedBus

    bus = PersistedBus(tmp_path / "bus.jsonl", max_pending=1)
    weird = bus.publish(kind="k", dst="organ-a", priority="high",
                        owner="false", payload={})
    assert weird["priority"] == 0.0 and weird["owner"] is False
    nan_evt = bus.publish(kind="k", dst="organ-a",
                          priority=float("nan"), owner=True, payload={})
    assert nan_evt["priority"] == 0.0 and nan_evt["owner"] is True
    result = bus.dispatch(handler=lambda e: None, workers=2)
    assert result["delivered"] == 2
    bus.close()


def test_organs_bus_replay_after_compaction(tmp_path):
    from nomorals.organs_bus.bus import PersistedBus

    bus = PersistedBus(tmp_path / "bus.jsonl", max_attempts=1)
    bus.publish(kind="poison", dst="organ-a", payload={"n": 9})
    out = bus.dispatch(
        handler=lambda e: (_ for _ in ()).throw(ValueError("poison")),
        workers=1)
    assert out["dead_lettered"] == 1
    bus.compact()  # log line leaves; dead letter must stay replayable
    replayed = bus.replay_dead_letters()
    assert replayed["replayed"] == 1
    recovered = []
    bus.dispatch(handler=lambda e: recovered.append(e["payload"]["n"]),
                 workers=1)
    assert recovered == [9]
    bus.close()


def test_organs_bus_drain_and_handle_never_blocks_publish(tmp_path):
    from nomorals.organs_bus.bus import PersistedBus

    bus = PersistedBus(tmp_path / "bus.jsonl")
    bus.publish(kind="k", dst="organ-a", payload={"n": 1})
    started = threading.Event()
    release = threading.Event()

    def slow_handler(event):
        started.set()
        release.wait(timeout=10)

    box = {}
    thread = threading.Thread(
        target=lambda: box.update(bus.drain_and_handle(slow_handler)),
        daemon=True)
    thread.start()
    assert started.wait(timeout=5)
    t0 = time.perf_counter()
    bus.publish(kind="k", dst="owner", payload={"n": 2})  # owner lane
    assert time.perf_counter() - t0 < 2.0, "publish blocked by handler"
    release.set()
    thread.join(timeout=5)
    assert box == {"delivered": 1, "dead_lettered": 0, "retried": 0}
    assert bus.pending_count("owner") == 1
    bus.close()


def test_organs_bus_lane_cancelled_job_leaves_queue():
    from nomorals.organs_bus.lanes import TopicLaneExecutor

    with TopicLaneExecutor(workers=1, owner_reserve=0) as lanes:
        gate = threading.Event()
        lanes.submit("slow", gate.wait, 5)
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        queued = lanes.submit("topic", lambda: "never")
        assert lanes.stats()["pending"] == 1
        assert queued.cancel()
        deadline = time.monotonic() + 5
        while lanes.stats()["pending"] and time.monotonic() < deadline:
            time.sleep(0.005)
        assert lanes.stats()["pending"] == 0
        assert lanes.stats()["metrics"]["cancelled"] >= 1
        gate.set()


def test_organs_bus_department_surface_and_learning():
    from nomorals.organs_bus import department as dept

    for action in ("health", "metrics", "learning", "targets",
                   "capabilities", "specialists", "status"):
        result = dept.run_organs_bus_department(action)
        assert result["ok"], (action, result)
    assert dept.run_organs_bus_department("nope")["ok"] is False
    assert dept.capability_matrix()["capability_invariant"] \
        if "capability_invariant" in dept.capability_matrix() else True
    assert dept.specialist_registry()["count"] >= 5
    qa = dept.qa_self_check()
    assert qa["ok"], qa


# -- computer: protocol, sessions, loop, service, department ---------------


def test_computer_protocol_parallel_and_no_resurrection(tmp_path):
    from nomorals.computer.department import _FAKE_BRIDGE, parallel_map
    from nomorals.computer.protocol import DriverClient, DriverError

    bridge = tmp_path / "fake_bridge.py"
    bridge.write_text(_FAKE_BRIDGE, encoding="utf-8")
    client = DriverClient([sys.executable, str(bridge)],
                          name="fake-bridge[test]")
    try:
        assert client.probe()["available"] and client.ping()
        results = parallel_map(
            list(range(16)),
            lambda n: client.call("mouse_click", {"x": n}),
            workers=8)
        assert [r["params"]["x"] for r in results] == list(range(16))
        with pytest.raises(DriverError):
            client.call("mouse_click", params="not-a-dict")
        stats = client.stats()
        assert stats["completed"] >= 18 and stats["alive"]
    finally:
        client.close()
    with pytest.raises(DriverError):
        client.call("ping", timeout=2)  # closed never resurrects
    assert client.stats()["closed"]


def test_computer_sessions_corrupt_quarantine_and_redaction(tmp_path):
    from nomorals.computer.sessions import (ComputerSessionManager,
                                           SessionRecord,
                                           _params_summary)

    manager = ComputerSessionManager(home=tmp_path)
    rec = SessionRecord(id="desk-1", mode="host", display=":0",
                        created=time.time(), last_activity=time.time())
    manager._save({rec.id: rec})
    assert manager.resolve("desk-").id == "desk-1"  # unique prefix
    assert manager.journal_tail(0) == []
    summary = _params_summary({"text": "hunter2-secret", "x": 5})
    assert "hunter2" not in summary and "redacted" in summary
    store = manager._store_path
    store.write_text("{corrupt", encoding="utf-8")
    assert manager.sessions() == []
    assert (tmp_path / "computer" / "sessions.json.corrupt").exists()
    # Cache copies: mutating a returned record cannot poison the store.
    manager._save({rec.id: rec})
    got = manager.get("desk-1")
    got.owner_stop = True
    assert manager.get("desk-1").owner_stop is False
    assert manager.stats()["sessions"] == 1


def test_computer_loop_json_braces_in_strings_and_capture_parallel():
    from nomorals.computer import loop

    action = loop.parse_action_reply(
        'note {"action": {"kind": "type", "args": '
        '{"text": "a {brace} and \\"quote\\""}}, "note": "x"} tail')
    assert action is not None and action.kind == "type"
    assert action.args["text"] == 'a {brace} and "quote"'
    assert loop.parse_action_reply('{"done": true}') is None


def test_computer_service_learning_true_labels(tmp_path, monkeypatch):
    from nomorals.computer import department as dept
    from nomorals.computer.service import ComputerService
    from nomorals.computer.sessions import (ComputerSessionManager,
                                           SessionRecord)

    manager = ComputerSessionManager(home=tmp_path,
                                     brain_probe=lambda: True)
    rec = SessionRecord(id="desk-1", mode="host", display=":0",
                        created=time.time(), last_activity=time.time())
    manager._save({rec.id: rec})
    service = ComputerService(manager=manager)
    before = dept.metrics()["actions"].get("act", {}).get("failure", 0)
    manager.set_owner_stop("desk-1", True)
    refused = service.act("click", {"x": 1, "y": 2}, "desk-1")
    assert refused["ok"] is False and refused["gate"]
    after = dept.metrics()["actions"]["act"]["failure"]
    assert after == before + 1
    unknown = service.act("explode", {}, "desk-1")
    assert unknown["ok"] is False and "unknown action kind" in \
        unknown["error"]
    stats = dept.learning_stats()
    assert stats["shared"]["known"] in (True, False)
    assert dept.evolution_targets(5) is not None


def test_computer_department_batch_owner_speed_qa():
    from nomorals.computer import department as dept
    from nomorals.computer.sessions import GateRefused

    def fn(request):
        if request.get("gated"):
            raise GateRefused(["owner stop"])
        if request.get("poison"):
            raise ValueError("poison")
        return request["n"]

    with dept.suppress_learning():
        batch = dept.run_computer_batch([
            {"session": "a", "n": 1, "action": "t", "owner": True},
            {"session": "b", "n": 2, "action": "t"},
            {"session": "b", "n": 3, "action": "t", "gated": True},
            {"session": "c", "n": 4, "action": "t", "poison": True},
        ], fn, workers=3)
    assert batch["ok"] == 2 and batch["failed"] == 2
    denied = [r for r in batch["results"] if r.get("denied")]
    assert len(denied) == 1
    assert dept.resolve_workers(0, items=500) >= 500
    assert dept.sizing("embedded")["specialists"] == \
        dept.sizing("server")["specialists"]
    speed = dept.speed_proof(items=12, sleep_s=0.01)
    assert speed["ok"] and speed["per_session_ordering"]
    assert speed["owner_wait_s"] < 1.0
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    for action in ("health", "metrics", "learning", "targets",
                   "capabilities", "specialists"):
        assert dept.run_computer_department(action)["ok"]


def test_computer_standalone_proof():
    from nomorals.computer import department as dept

    proof = dept.self_proof(sessions=4, per_session=3,
                            handler_sleep_s=0.01)
    assert proof["ok"] and proof["batch_ok"] == 12
    assert proof["corrupt_state_quarantined"]


# -- documents: versions, index, batch, department --------------------------


def test_documents_versions_concurrent_monotonic_ambiguous(tmp_path):
    from nomorals.documents.department import parallel_map
    from nomorals.documents.errors import DocumentError
    from nomorals.documents.versions import VersionStore

    store = VersionStore(tmp_path / "home")
    parallel_map(
        list(range(12)),
        lambda i: store.snapshot(
            f"# Doc\n\nversion {i} body text here.\n".encode(),
            source="doc.md", filename="doc.md", label=f"v{i}"),
        workers=6)
    versions = store.list("doc.md")
    assert len(versions) == 12, "concurrent snapshots lost versions"
    ids = [v.id for v in versions]
    assert len(set(ids)) == 12
    store.prune("doc.md", keep=2)
    newest = store.snapshot(b"# Doc\n\nnewest body text.\n",
                            source="doc.md", filename="doc.md")
    assert newest.id not in ids, "version id reused after prune"
    with pytest.raises(DocumentError):
        store.get("doc.md", "")
    with pytest.raises(DocumentError):
        store.get("doc.md", "zzzz-nope")
    assert store.stats("doc.md")["versions"] == 3


def test_documents_versions_corrupt_manifest_quarantine(tmp_path):
    from nomorals.documents.errors import DocumentError
    from nomorals.documents.versions import VersionStore

    store = VersionStore(tmp_path / "home")
    store.snapshot(b"# Doc\n\nbody text here.\n", source="doc.md",
                   filename="doc.md")
    manifest = store._manifest_path("doc.md")
    manifest.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(DocumentError):
        store.list("doc.md")
    assert (manifest.parent / "manifest.json.corrupt").exists()


def test_documents_index_batch_and_health():
    from nomorals.documents.expose import read_document
    from nomorals.documents.index import DocumentIndex

    index = DocumentIndex()
    docs = []
    for i in range(5):
        doc = read_document(
            data=f"# Report {i}\n\nRevenue growth region {i}.\n".encode(),
            filename=f"r{i}.md")
        doc.id = f"r{i}"
        docs.append(doc)
    empty = read_document(data=b"# Empty\n", filename="e.md")
    empty.id = ""
    result = index.add_many([*docs, empty])
    assert result["added"] == 5 and result["failed"] == 1
    assert index.search("revenue growth")
    assert index.health()["status"] == "ok"


def test_documents_batch_poison_isolation_and_learning():
    from nomorals.documents import department as dept

    items = [{"source": f"d{i}.md", "filename": f"d{i}.md",
              "data": f"# Doc {i}\n\nBody text {i} here.\n".encode(),
              "owner": i == 0} for i in range(8)]
    items.append({"source": "poison.docx", "filename": "poison.docx",
                  "data": b"not a zip"})
    with dept.suppress_learning():
        parsed = dept.parse_batch(items, workers=4)
        converted = dept.convert_batch(items[:-1], "html", workers=4)
    assert parsed["ok"] == 8 and parsed["failed"] == 1
    assert converted["ok"] == 8
    assert dept.resolve_workers(0, items=500) >= 500
    assert dept.sizing("embedded")["specialists"] == \
        dept.sizing("server")["specialists"]
    speed = dept.speed_proof(items=12, sleep_s=0.01)
    assert speed["ok"] and speed["per_source_ordering"]
    assert speed["owner_wait_s"] < 1.0
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    for action in ("health", "metrics", "learning", "targets",
                   "capabilities", "specialists"):
        assert dept.run_documents_department(action)["ok"]


def test_documents_standalone_proof():
    from nomorals.documents import department as dept

    proof = dept.self_proof(documents=6, handler_sleep_s=0.01)
    assert proof["ok"] and proof["parsed_ok"] == 6
    assert proof["poison_isolated"] == 1
    assert proof["corrupt_manifest_quarantined"]


def test_documents_parse_path_missing_records_denied(tmp_path):
    from nomorals.documents import department as dept
    from nomorals.documents.errors import DocumentError
    from nomorals.documents.parsers import parse_path

    with pytest.raises(DocumentError):
        parse_path(tmp_path / "missing.md")
    stats = dept.learning_stats()
    assert "shared" in stats and "local" in stats


# -- tool surfaces (existing tools, department actions) ---------------------


class _Registry:
    def __init__(self):
        self.tools = {}

    def register(self, name, description="", capability=None,
                 parameters=None):
        def decorator(fn):
            self.tools[name] = fn
            return fn
        return decorator


def test_tool_surfaces_department_actions(tmp_path):
    from nomorals.tools import computer as computer_tool
    from nomorals.tools import documents as documents_tool
    from nomorals.tools import organs_bus as organs_tool

    registry = _Registry()
    organs_tool.register(registry)
    assert registry.tools["organs_bus_department"]("health")["ok"]
    assert registry.tools["organs_bus_department"]("capabilities")["ok"]
    assert registry.tools["organs_bus_department"]("nope")["ok"] is False

    registry = _Registry()
    computer_tool.register(registry)
    assert registry.tools["computer"](action="health")["ok"]
    assert registry.tools["computer"](action="specialists")["ok"]

    registry = _Registry()
    documents_tool.register(registry)
    assert registry.tools["documents"](action="health")["ok"]
    assert registry.tools["documents"](
        action="department", subaction="specialists")["ok"]
    sample = tmp_path / "sample.md"
    sample.write_text("# Title\n\nBody text here.\n", encoding="utf-8")
    read = registry.tools["documents"](action="read",
                                       source=str(sample))
    assert "Body text" in read["text"]


def test_organs_bus_specialists_routing_audit_retention_recovery(tmp_path):
    from nomorals.organs_bus.bus import PersistedBus
    from nomorals.organs_bus.specialists.recovery import recover
    from nomorals.organs_bus.specialists.retention import (
        RetentionPolicy, apply_retention)
    from nomorals.organs_bus.specialists.routing import TopicRouter

    router = TopicRouter()
    calls = []
    handler = lambda e: calls.append(e["id"])  # noqa: E731
    router.subscribe("organ-a", handler)
    router.subscribe("*", handler)  # same handler, two matching keys
    handlers = router.handlers_for({"dst": "organ-a", "kind": "k"})
    assert handlers == [handler], "duplicate delivery via two keys"
    assert router.handlers_for({"dst": "organ-b", "kind": "k"}) == [handler]
    assert router.stats()["routed"] == 2

    bus = PersistedBus(tmp_path / "bus.jsonl", max_attempts=1)
    bus.publish(kind="k", dst="organ-a", payload={"n": 1})
    bus.publish(kind="poison", dst="organ-a", payload={"n": 2})
    bus.dispatch(handler=lambda e: (_ for _ in ()).throw(
        ValueError("poison")) if e["kind"] == "poison" else None,
        workers=2)
    audit = bus.audit()
    assert audit["ok"], audit
    assert audit["dead_lettered"] == 1 and audit["pending"] == 0
    triage = bus.triage_dead_letters()
    assert triage["by_destination"] == {"organ-a": 1}
    plan = bus.retention_plan()
    assert plan["removed"] == 2 and plan["kept"] == 0
    kept = apply_retention(bus, RetentionPolicy(keep_all=True))
    assert kept["compacted"] is False
    recovered = recover(bus, handler=lambda e: calls.append(
        e["payload"]["n"]))
    assert recovered["replayed"] == 1
    assert 2 in calls
    bus.close()
