"""Wave-11E production shard composition: discovery, probe, boot
attach, cmdline surface — loopback/in-process fakes only, no real
network, no credentials.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.mesh import composition as comp
from nomorals.mesh.composition import (
    attach_shard,
    discover_peers,
    parse_peers,
    probe_peers,
    register_peer,
    shard_status,
    unregister_peer,
)
from nomorals.mesh.shard import ShardBox
from nomorals.mesh.shard_wire import HubShardService, fake_sender


def _wiring(names=("alpha", "beta", "gamma")):
    boxes = {name: ShardBox(name) for name in names}
    services = {name: HubShardService(box)
                for name, box in boxes.items()}
    cut: set[frozenset] = set()
    sender = fake_sender(services, cut=cut)
    peers = {name: f"http://{name}" for name in names}
    return boxes, services, cut, sender, peers


def _close(boxes, services, compositions=()):
    for composition in compositions:
        composition.close(leave=False)
    for service in services.values():
        service.close()
    for box in boxes.values():
        try:
            box.close()
        except Exception:
            pass


# ── discovery ────────────────────────────────────────────────────────

def test_parse_peers_forms_and_refusals():
    assert parse_peers("a=http://a:1,b=http://b:2") == {
        "a": "http://a:1", "b": "http://b:2"}
    assert parse_peers('{"a": "http://a"}') == {"a": "http://a"}
    assert parse_peers([{"node_id": "a", "url": "http://a"}]) == {
        "a": "http://a"}
    assert parse_peers({"a": "a:8861"}) == {"a": "http://a:8861"}
    assert parse_peers("") == {} and parse_peers(None) == {}
    with pytest.raises(ValueError):
        parse_peers("no-equals")
    with pytest.raises(ValueError):
        parse_peers("{broken json")


def test_discovery_precedence_and_registry_recovery(tmp_path):
    register_peer("beta", "http://beta:8861", home=tmp_path,
                  environ={})
    found = discover_peers(home=tmp_path, environ={})
    assert found["peers"] == {"beta": "http://beta:8861"}
    assert found["sources"]["beta"] == "registry"
    # Env overrides registry; explicit overrides env.
    found = discover_peers(
        "beta=http://explicit:9", home=tmp_path,
        environ={"NM_MESH_SHARD_PEERS": "beta=http://env:9"})
    assert found["peers"]["beta"] == "http://explicit:9"
    assert found["sources"]["beta"] == "explicit"
    # NM_HUB_URL is a candidate, never guessed into a peer.
    found = discover_peers(home=tmp_path,
                           environ={"NM_HUB_URL": "http://hub:8861"})
    assert found["candidates"][0]["url"] == "http://hub:8861"
    assert found["candidates"][0]["node_id"] is None
    # Unregister is idempotent; corrupt registry quarantines.
    unregister_peer("beta", home=tmp_path, environ={})
    unregister_peer("beta", home=tmp_path, environ={})
    assert discover_peers(home=tmp_path, environ={})["peers"] == {}
    comp.peers_path(tmp_path, {}).write_text("{broken",
                                             encoding="utf-8")
    recovered = discover_peers(home=tmp_path, environ={})
    assert recovered["peers"] == {}
    assert recovered["registry_recovery"]
    assert list(tmp_path.glob("*.corrupt-*"))


# ── probe + attach ───────────────────────────────────────────────────

def test_probe_verdicts_honest_and_parallel():
    boxes, services, cut, sender, peers = _wiring()
    try:
        rows = probe_peers(peers, sender=sender)
        assert [r["node_id"] for r in rows] == sorted(peers)
        assert all(r["ok"] and r["verdict"] == "ok" for r in rows)
        # Node mismatch + unreachable are verdicts, not crashes.
        rows = probe_peers(
            {"alpha": "http://beta", "ghost": "http://ghost"},
            sender=sender)
        verdicts = {r["node_id"]: r["verdict"] for r in rows}
        assert verdicts == {"alpha": "node_mismatch",
                            "ghost": "unreachable"}
    finally:
        _close(boxes, services)


def test_attach_submit_get_membership_and_outbox_heal():
    boxes, services, cut, sender, peers = _wiring()
    compositions = []
    try:
        compositions = [
            attach_shard(box=box, peers=peers, sender=sender,
                         environ={}, retry_outbox_on_boot=False)
            for box in boxes.values()]
        alpha = compositions[0]
        status = alpha.status()
        assert set(status["peers"]) == {"beta", "gamma"}
        assert all(r["ok"] for r in status["probe"])
        assert {m["node_id"] for m in status["membership"]} == {
            "alpha", "beta", "gamma"}
        receipts = alpha.submit_many(
            [{"key": f"k:{i}", "payload": {"i": i}}
             for i in range(30)])
        assert all(r.state in ("applied", "duplicate")
                   for r in receipts)
        assert alpha.get("k:7")["value"] == {"i": 7}
        assert len(alpha.ownership()) == alpha.box.shard_count
        # Cut links: forwards queue honestly; heal + retry applies.
        cut.update({frozenset(("alpha", "beta")),
                    frozenset(("alpha", "gamma"))})
        queued = [alpha.submit(f"cut:{i}", {"i": i})
                  for i in range(12)]
        assert all(r.state in ("applied", "queued") for r in queued)
        cut.clear()
        healed = alpha.retry_outbox()
        assert alpha.box.pending_outbox() == 0
        assert all(r.state in ("applied", "duplicate")
                   for r in healed)
    finally:
        _close(boxes, services, compositions)


def test_attach_dead_peer_never_blocks_boot(tmp_path):
    composition = attach_shard(
        "solo", peers={"ghost": "http://127.0.0.1:1"},
        home=tmp_path, environ={}, timeout=0.5)
    try:
        status = composition.status()
        assert status["probe"][0]["verdict"] == "unreachable"
        receipt = composition.submit("local:key", {"v": 1},
                                     force_owner="solo")
        assert receipt.state in ("applied", "duplicate")
        assert composition.get("local:key")["value"] == {"v": 1}
    finally:
        composition.close(leave=False)


def test_candidate_hub_node_learned_by_probe():
    boxes, services, cut, sender, peers = _wiring(("alpha", "beta"))
    try:
        status = shard_status(
            environ={"NM_HUB_URL": "http://beta",
                     "NM_HOME": "/tmp/w11e-no-registry"},
            sender=sender)
        assert status["peers"].get("beta") == "http://beta"
        assert status["reachable"] == 1
    finally:
        _close(boxes, services)


def test_composition_standalone_proofs():
    assert comp.qa_self_check()["ok"]
    assert comp.demo()["ok"]
    speed = comp.speed_proof(60)
    assert speed["ok"] and speed["applied"] == 60
    assert comp.health()["ok"]
    assert comp.main(["health"]) == 0


# ── hub boot attach ──────────────────────────────────────────────────

def test_hub_boots_attached_when_peers_configured(tmp_path):
    from nomorals.hub.server import HubServer
    from nomorals.storage.db import Database

    boxes, services, cut, sender, peers = _wiring(("beta", "gamma"))
    db = Database(":memory:")
    db.migrate()
    hub = HubServer(db, host="127.0.0.1", port=0,
                    shard_node_id="alpha",
                    shard_db_path=":memory:",
                    shard_peers=peers, shard_sender=sender,
                    shard_home=tmp_path)
    try:
        hub.start(background=True)
        status = hub.status_dict()["shard"]
        assert status["attached"] is True
        assert set(status["peers"]) == {"beta", "gamma"}
        assert all(r["ok"] for r in status["probe"])
        composition = hub.shard_composition
        receipt = composition.submit("hub:key", {"v": 2})
        assert receipt.state in ("applied", "duplicate")
        assert composition.get("hub:key")["value"] == {"v": 2}
    finally:
        hub.stop()
        assert hub.shard_composition is None
        _close(boxes, services)
        db.close()


def test_hub_without_peers_stays_lazy(tmp_path, monkeypatch):
    from nomorals.hub.server import HubServer
    from nomorals.storage.db import Database

    monkeypatch.delenv("NM_MESH_SHARD_PEERS", raising=False)
    monkeypatch.delenv("NM_HUB_URL", raising=False)
    db = Database(":memory:")
    db.migrate()
    hub = HubServer(db, host="127.0.0.1", port=0,
                    shard_node_id="alpha", shard_db_path=":memory:",
                    shard_home=tmp_path)
    try:
        hub.start(background=True)
        status = hub.status_dict()["shard"]
        assert status["attached"] is False
        assert status["serving"] is False  # lazy until first call
    finally:
        hub.stop()
        db.close()


# ── cmdline surface ──────────────────────────────────────────────────

def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(
            home=str(tmp_path),
            hub=SimpleNamespace(url="", token="",
                                bind_host="127.0.0.1", port=8861,
                                request_timeout=5.0)),
        db=None)


def test_cmdline_shard_peers_status_submit_get(tmp_path, capsys):
    from nomorals.cmdline.commands.mesh import _cmd_mesh

    ctx = _ctx(tmp_path)
    args = SimpleNamespace(
        task=["shard", "peers", "--add", "beta=http://127.0.0.1:1",
              "--no-probe"], json=True)
    assert _cmd_mesh(args, ctx) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["peers"] == {"beta": "http://127.0.0.1:1"}
    assert data["sources"]["beta"] == "registry"

    args = SimpleNamespace(task=["shard", "status"], json=True)
    assert _cmd_mesh(args, ctx) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["probe"][0]["verdict"] == "unreachable"

    # Local submit/get through the composition root (force owner
    # self so no peer needs to answer).
    args = SimpleNamespace(
        task=["shard", "submit", "cli:key", "--json-payload",
              '{"v": 3}', "--node", "cli-node",
              "--force-owner", "cli-node"], json=True)
    assert _cmd_mesh(args, ctx) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["state"] in ("applied", "duplicate")

    args = SimpleNamespace(
        task=["shard", "get", "cli:key", "--node", "cli-node"],
        json=True)
    assert _cmd_mesh(args, ctx) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["value"]["value"] == {"v": 3}

    for verb in ("ownership", "membership", "retry-outbox",
                 "attach"):
        args = SimpleNamespace(
            task=["shard", verb, "--node", "cli-node"], json=True)
        assert _cmd_mesh(args, ctx) == 0, verb
        json.loads(capsys.readouterr().out)

    args = SimpleNamespace(
        task=["shard", "peers", "--remove", "beta", "--no-probe"],
        json=True)
    assert _cmd_mesh(args, ctx) == 0
    assert json.loads(capsys.readouterr().out)["peers"] == {}
