import json

import pytest

from nomorals.toolbirth.detect import (compose_graph, detect_needs,
                                       eval_gate, generate_stub)
from nomorals.toolbirth.query import toolbirth_is_write, toolbirth_query
from nomorals.toolbirth.runner import run_candidate

WHO = {"tenant_id": "t-secret", "owner_id": "alice-secret"}
SPEC = {
    "name": "echo_tool", "version": "1.0.0",
    "description": "Echoes a value", "tenant_scope": "per-tenant",
    "tap_walk": "toolbirth compose -> echo_tool shown",
    "inputs": ["value"], "outputs": ["value"],
    "cost": {"estimate": 0, "unit": "local"},
    "latency": {"budget_ms": 100}, "idempotency": True,
    "surfaces": ["telegram", "whatsapp", "cli", "endpoint"],
}
CASES = [{"id": "one", "payload": {"value": 7},
          "expected": {"value": 7}},
         {"id": "zero", "payload": {"value": 0},
          "expected": {"value": 0}}]


def test_detect_merges_signals_owner_lane_first():
    out = detect_needs([
        {"kind": "repeated_failure", "capability": "read receipts",
         "count": 3, "evidence": ["ocr crashed"]},
        {"kind": "capability_miss", "capability": "Read  receipts",
         "evidence": ["no tool outputs receipt_text"]},
        {"kind": "anticipation", "capability": "translate menus"},
        {"kind": "owner_ask", "capability": "read receipts"},
    ])
    assert len(out) == 2
    top = out[0]
    assert top["capability"] == "read receipts"
    assert top["lane"] == "owner" and top["source"] == "owner_ask"
    assert top["seen_count"] == 5
    assert set(top["signal_kinds"]) == {
        "repeated_failure", "capability_miss", "owner_ask"}
    assert "ocr crashed" in top["evidence"]


def test_detect_garbage_refused_by_name():
    for bad in ("read receipts", [], [{"kind": "nope",
                                        "capability": "x"}],
                [{"kind": "owner_ask", "capability": "x",
                  "count": True}],
                [{"kind": "owner_ask", "capability": "x",
                  "count": "false"}],
                [{"kind": "owner_ask", "capability": "x",
                  "surprise": 1}]):
        with pytest.raises(ValueError):
            detect_needs(bad)


def test_detect_query_dedupes_and_scopes(tmp_path):
    root = str(tmp_path)
    signals = [{"kind": "capability_miss",
                "capability": "read receipts",
                "evidence": ["miss"]}]
    first = toolbirth_query("detect", root=root, signals=signals, **WHO)
    assert first["ok"] and first["detected"] == 1
    assert first["items"][0]["created"] is True
    again = toolbirth_query("detect", root=root, signals=signals, **WHO)
    assert again["items"][0]["created"] is False
    assert again["items"][0]["seen_count"] == 2
    assert "t-secret" not in json.dumps(again)
    other = toolbirth_query("needs", root=root, tenant_id="other",
                            owner_id="bob")
    assert other["total"] == 0
    assert toolbirth_is_write("detect")
    assert toolbirth_is_write("birth")
    assert not toolbirth_is_write("compose")


def test_generate_polyglot_stub_deterministic_unverified():
    for language in ("python", "javascript", "go", "rust"):
        stub = generate_stub(SPEC, language)
        assert stub["verification"] == "unverified"
        assert stub["language"] == language
        assert stub["source"] == generate_stub(SPEC, language)["source"]
        assert stub["runnable_in_sandbox"] is (language == "python")
    run = run_candidate(generate_stub(SPEC)["source"], {"value": 0})
    assert run["ok"] and run["result"] == {"value": 0}
    with pytest.raises(ValueError):
        generate_stub(SPEC, "cobol")
    with pytest.raises(ValueError):
        generate_stub(dict(SPEC, outputs="unknown"))


def test_compose_graph_edges_plan_and_missing():
    nodes = [
        {"node": "reader@1.0.0", "name": "reader", "version": "1.0.0",
         "dimensions": {"inputs": ["image"],
                        "outputs": ["receipt_text"]}},
        {"node": "summariser@1.0.0", "name": "summariser",
         "version": "1.0.0",
         "dimensions": {"inputs": ["receipt_text"],
                        "outputs": ["summary"]}},
    ]
    graph = compose_graph(nodes, want=["summary"], have=["image"])
    assert graph["satisfied"] is True
    assert graph["plan"] == ["reader@1.0.0", "summariser@1.0.0"]
    assert graph["edges"][0]["via"] == ["receipt_text"]
    stuck = compose_graph(nodes, want=["summary"], have=[])
    assert stuck["satisfied"] is False
    assert stuck["missing"] == ["summary"]
    with pytest.raises(ValueError):
        compose_graph(nodes, want="summary")


def test_eval_gate_promote_block_override():
    code = generate_stub(SPEC)["source"]
    from nomorals.toolbirth.scenario import evaluate_candidate
    sandbox = run_candidate(code, {"value": 1})
    proof = evaluate_candidate(code, CASES)
    gate = eval_gate(sandbox=sandbox, eval_proof=proof, code=code)
    assert gate["decision"] == "promote"
    assert gate["verification"] == "verified"
    regressed = dict(proof, regression=True)
    blocked = eval_gate(sandbox=sandbox, eval_proof=regressed,
                        code=code)
    assert blocked["decision"] == "blocked"
    assert "held_out_regression" in blocked["reasons"]
    forged = eval_gate(sandbox=sandbox, eval_proof=proof,
                       code=code + "\n# changed\n")
    assert forged["decision"] == "blocked"
    assert "eval_hash_mismatch" in forged["reasons"]
    forced = eval_gate(sandbox=None, eval_proof=None, code=code,
                       owner_override="owner force")
    assert forced["decision"] == "promote_unverified"
    assert forced["verification"] == "unverified"
    assert forced["reasons"]


def test_birth_pipeline_generate_prove_compose_pin_rollback(tmp_path):
    root = str(tmp_path)
    born = toolbirth_query("birth", root=root, spec=SPEC, cases=CASES,
                           payload={"value": 1}, **WHO)
    assert born["ok"] and born["generated"] is True
    assert born["gate"]["decision"] == "promote"
    assert born["verification"] == "verified"
    assert born["census"]["unknowns"] == 0
    assert born["graph"]["satisfied"] is True
    assert born["deployment"]["changed"] is True
    assert "def run" not in json.dumps(born)
    assert "t-secret" not in json.dumps(born)
    again = toolbirth_query("birth", root=root, spec=SPEC, cases=CASES,
                            payload={"value": 1}, **WHO)
    assert again["ok"] and again["deployment"]["changed"] is False
    graph = toolbirth_query("compose", root=root, want=["value"],
                            have=["value"], **WHO)
    assert graph["ok"] and graph["graph"]["nodes"]
    spec2 = dict(SPEC, version="2.0.0")
    born2 = toolbirth_query("birth", root=root, spec=spec2, cases=CASES,
                            payload={"value": 1}, **WHO)
    assert born2["ok"]
    rb = toolbirth_query("rollback", root=root, name="echo_tool", **WHO)
    assert rb["ok"] and rb["version"] == "1.0.0"
    verify = toolbirth_query("verify", root=root, **WHO)
    assert verify["ok"] and verify["chain_ok"] is True


def test_birth_blocked_gate_registers_nothing(tmp_path):
    root = str(tmp_path)
    bad_code = "def run(p):\n    return {'value': 99}\n"
    out = toolbirth_query("birth", root=root, spec=SPEC, cases=CASES,
                          code=bad_code, payload={"value": 1}, **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert out["gate"]["decision"] == "blocked"
    registry = toolbirth_query("registry", root=root, **WHO)
    assert registry["total"] == 0
    garbage = toolbirth_query("detect", root=root,
                              signals="read receipts", **WHO)
    assert not garbage["ok"] and garbage["error_kind"] == "bad_input"
    bad_lang = toolbirth_query("generate", root=root, spec=SPEC,
                               language=123, **WHO)
    assert not bad_lang["ok"]
    bad_want = toolbirth_query("compose", root=root, want="value",
                               **WHO)
    assert not bad_want["ok"]
