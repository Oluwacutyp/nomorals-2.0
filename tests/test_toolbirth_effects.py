import json

import pytest

from nomorals.toolbirth.detect import compose_graph, generate_stub
from nomorals.toolbirth.effects import (effect_signature, fake_provide,
                                        provision_check)
from nomorals.toolbirth.query import toolbirth_is_write, toolbirth_query
from nomorals.toolbirth.spec import validate_spec

WHO = {"tenant_id": "t-secret", "owner_id": "alice-secret"}
SPEC = {
    "name": "note_saver", "version": "1.0.0",
    "description": "Saves a note with a timestamp",
    "tenant_scope": "per-tenant",
    "tap_walk": "toolbirth effects -> needs shown",
    "inputs": ["body"], "outputs": ["saved"],
    "cost": {"estimate": 0, "unit": "local"},
    "latency": {"budget_ms": 100}, "idempotency": True,
    "surfaces": ["telegram", "whatsapp", "cli", "endpoint"],
    "needs": ["fs.write", {"service": "clock"}],
    "fails": ["io_error"],
    "provides": ["notes"],
}
CASES = [{"id": "one", "payload": {"saved": True},
          "expected": {"saved": True}}]


def test_spec_declares_needs_fails_provides():
    assert validate_spec(SPEC) == []
    sig = effect_signature(SPEC)
    assert sig == {"needs": ["fs.write", "clock"],
                   "fails": ["io_error"], "provides": ["notes"],
                   "pure": False}
    pure = {k: v for k, v in SPEC.items()
            if k not in ("needs", "fails", "provides")}
    assert effect_signature(pure)["pure"] is True
    for bad in (dict(SPEC, needs="fs.write"),
                dict(SPEC, needs=["unknown"]),
                dict(SPEC, needs=[{"service": "fs", "x": 1}]),
                dict(SPEC, fails=["IO Error"]),
                dict(SPEC, needs=["notes"])):
        assert validate_spec(bad), bad


def test_provision_refusal_named_root_covers_child():
    check = provision_check(["fs.read", "clock"], ["fs"])
    assert not check["ok"]
    assert check["unprovided"] == ["clock"]
    assert "clock" in check["refusal"]
    assert provision_check(["fs.read"], ["fs"])["ok"]
    assert not provision_check(["fs"], ["fs.read"])["ok"]
    assert provision_check([], None)["ok"]


def test_fake_provide_harness_deterministic():
    harness = fake_provide(
        ["fs.write", "clock", "http.get", "random"],
        {"clock": 123, "fs": {"a.txt": "hi"},
         "http": {"https://x.test": {"ok": True}}, "seed": 7})
    assert harness.services["clock"]() == 123
    assert harness.services["fs"]("read", path="a.txt") == "hi"
    harness.services["fs"]("write", path="b.txt", body="yo")
    assert harness.services["fs"]("list") == ["a.txt", "b.txt"]
    assert harness.services["http"](
        "get", url="https://x.test") == {"ok": True}
    with pytest.raises(LookupError):
        harness.services["http"]("get", url="https://no.test")
    again = fake_provide(["random"], {"seed": 7})
    assert again.services["random"]() == \
        fake_provide(["random"], {"seed": 7}).services["random"]()
    receipt = harness.receipt()
    assert receipt["fake"] is True and receipt["calls"] >= 5
    assert "never live proof" in receipt["note"]
    with pytest.raises(ValueError, match="no fake for service"):
        fake_provide(["telepathy"])
    custom = fake_provide(["telepathy"],
                          {"telepathy": lambda op, **a: "thought"})
    assert custom.services["telepathy"]() == "thought"


def test_compose_refuses_unprovided_need():
    nodes = [
        {"node": "saver@1.0.0", "name": "saver", "version": "1.0.0",
         "dimensions": {"inputs": ["body"], "outputs": ["saved"]},
         "effects": {"needs": ["fs.write"], "fails": ["io_error"],
                     "provides": ["clock"]}},
        {"node": "stamper@1.0.0", "name": "stamper",
         "version": "1.0.0",
         "dimensions": {"inputs": ["saved"], "outputs": ["stamp"]},
         "effects": {"needs": ["clock"]}},
    ]
    stuck = compose_graph(nodes, want=["stamp"], have=["body"])
    assert stuck["satisfied"] is False
    assert stuck["unprovided"] == ["clock", "fs.write"]
    assert stuck["refusals"][0]["node"] == "saver@1.0.0"
    ok = compose_graph(nodes, want=["stamp"], have=["body"],
                       provided=["fs"])
    assert ok["satisfied"] is True
    assert ok["plan"] == ["saver@1.0.0", "stamper@1.0.0"]
    assert ok["refusals"] == []


def test_effects_action_and_stub_signature(tmp_path):
    root = str(tmp_path)
    out = toolbirth_query("effects", root=root, spec=SPEC,
                          provided=["fs"], **WHO)
    assert out["ok"] and out["provision"]["unprovided"] == ["clock"]
    assert out["fake_harness"]["fake"] is True
    assert not toolbirth_is_write("effects")
    stub = generate_stub(SPEC)
    assert stub["effects"]["needs"] == ["fs.write", "clock"]
    bad = toolbirth_query("effects", root=root,
                          spec=dict(SPEC, needs=["telepathy"]), **WHO)
    assert not bad["ok"] and "no fake" in bad["error"]


def test_birth_fake_provide_receipt_and_graph_refusal(tmp_path):
    root = str(tmp_path)
    born = toolbirth_query("birth", root=root, spec=SPEC, cases=CASES,
                           payload={"saved": True}, **WHO)
    assert born["ok"], born
    assert born["effects"]["needs"] == ["fs.write", "clock"]
    assert born["fake_harness"]["fake"] is True
    assert born["graph"]["satisfied"] is True
    assert "t-secret" not in json.dumps(born)
    receipts = toolbirth_query("receipts", root=root, **WHO)
    stages = [r["stage"] for r in receipts["items"]]
    assert "effects_checked" in stages
    registry = toolbirth_query("registry", root=root, **WHO)
    assert registry["items"][0]["effects"]["provides"] == ["notes"]

    root2 = str(tmp_path / "two")
    alien = dict(SPEC, name="mind_reader", needs=["telepathy"],
                 provides=[])
    refused = toolbirth_query("birth", root=root2, spec=alien,
                              cases=CASES, payload={"saved": True},
                              **WHO)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert "unprovided service" in refused["error"]
    assert toolbirth_query("registry", root=root2,
                           **WHO)["total"] == 0
    provided = toolbirth_query(
        "birth", root=root2, spec=alien, cases=CASES,
        payload={"saved": True}, provided=["telepathy"], **WHO)
    assert provided["ok"], provided
    assert provided["provision"]["ok"] is True
