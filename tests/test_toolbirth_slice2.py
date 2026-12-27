import json

from nomorals.toolbirth.query import toolbirth_is_write, toolbirth_query
from nomorals.toolbirth.runner import run_candidate
from nomorals.toolbirth.scenario import commitment_hash, evaluate_candidate

WHO = {"tenant_id": "t-secret", "owner_id": "alice-secret"}
SPEC = {
    "name": "adder_tool", "version": "1.0.0",
    "description": "Adds numbers", "tenant_scope": "per-tenant",
    "tap_walk": "toolbirth registry -> adder_tool shown",
    "inputs": ["a", "b"], "outputs": ["sum"],
    "cost": {"estimate": 0, "unit": "local"},
    "latency": {"budget_ms": 100}, "idempotency": True,
    "surfaces": ["telegram", "whatsapp", "cli", "endpoint"],
}
CODE = "def run(payload):\n    return {'sum': payload['a'] + payload['b']}\n"
CASES = [{"id": "one", "payload": {"a": 1, "b": 2},
          "expected": {"sum": 3}},
         {"id": "zero", "payload": {"a": 0, "b": 0},
          "expected": {"sum": 0}}]


def test_sandbox_run_crash_timeout_and_no_secret_echo():
    ok = run_candidate(CODE, {"a": 2, "b": 3})
    assert ok["ok"] and ok["result"] == {"sum": 5}
    assert ok["verification"] == "unverified"
    crash = run_candidate("def run(p):\n    raise RuntimeError('sekrit')\n", {})
    assert not crash["ok"] and crash["failure"] == "crash"
    assert "sekrit" not in json.dumps(crash)
    slow = run_candidate(
        "import time\ndef run(p):\n    time.sleep(5)\n", {},
        timeout_s=0.2)
    assert not slow["ok"] and slow["failure"] == "timeout"
    bad = run_candidate("def run(p):\n    return {1: 2}\n", {})
    assert not bad["ok"] and bad["failure"] == "bad_output"


def test_held_out_eval_commitment_and_regression():
    out = evaluate_candidate(CODE, CASES)
    assert out["ok"] and out["passed"] == 2 and out["total"] == 2
    assert out["commitment"] == commitment_hash(CASES)
    assert out["regression"] is None
    wrong = evaluate_candidate(
        "def run(p):\n    return {'sum': 99}\n", CASES,
        baseline={"passed": 2, "total": 2})
    assert not wrong["ok"] and wrong["passed"] == 0
    assert wrong["regression"] is True
    assert "expected" not in json.dumps(wrong["case_results"])


def test_full_birth_register_deploy_rollback(tmp_path):
    root = str(tmp_path)
    assert toolbirth_is_write("register")
    assert not toolbirth_is_write("registry")
    sb = toolbirth_query("run_sandbox", root=root, code=CODE,
                         payload={"a": 1, "b": 1}, **WHO)
    assert sb["ok"] and sb["sandbox"]["result"] == {"sum": 2}
    ev = toolbirth_query("evaluate", root=root, code=CODE,
                         cases=CASES, **WHO)
    assert ev["ok"] and ev["eval"]["all_passed"] is True
    # Proof must bind exact code.
    forged = toolbirth_query(
        "register", root=root, code=CODE, spec=SPEC,
        sandbox={"ok": True, "source_hash": "0" * 64},
        eval=ev["eval"], **WHO)
    assert not forged["ok"] and forged["error_kind"] == "refused"
    reg = toolbirth_query("register", root=root, code=CODE, spec=SPEC,
                          sandbox=sb["sandbox"], eval=ev["eval"], **WHO)
    assert reg["ok"] and reg["verification"] == "verified"
    assert reg["census"]["unknowns"] == 0
    assert "def run" not in json.dumps(reg)
    assert "t-secret" not in json.dumps(reg)
    dep = toolbirth_query("deploy", root=root, name="adder_tool",
                          version="1.0.0", **WHO)
    assert dep["ok"] and dep["changed"] is True
    again = toolbirth_query("deploy", root=root, name="adder_tool",
                            version="1.0.0", **WHO)
    assert again["ok"] and again["changed"] is False
    # v2 unverified via owner override, deploy, rollback to v1.
    spec2 = dict(SPEC, version="2.0.0")
    reg2 = toolbirth_query("register", root=root, code=CODE, spec=spec2,
                           owner_override="owner force", **WHO)
    assert reg2["ok"] and reg2["verification"] == "unverified"
    assert toolbirth_query("deploy", root=root, name="adder_tool",
                           version="2.0.0", **WHO)["ok"]
    rb = toolbirth_query("rollback", root=root, name="adder_tool", **WHO)
    assert rb["ok"] and rb["version"] == "1.0.0"
    registry = toolbirth_query("registry", root=root, **WHO)
    assert registry["total"] == 2
    other = toolbirth_query("registry", root=root, tenant_id="other",
                            owner_id="bob")
    assert other["total"] == 0
    verify = toolbirth_query("verify", root=root, **WHO)
    assert verify["ok"] and verify["chain_ok"] is True
    status = toolbirth_query("status", root=root)
    assert status["stats"]["candidates"] == 2
    assert status["stats"]["deployments"] == 1


def test_register_without_proof_or_override_refused(tmp_path):
    out = toolbirth_query("register", root=str(tmp_path), code=CODE,
                          spec=SPEC, **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    garbage = toolbirth_query("run_sandbox", root=str(tmp_path),
                              code=123, **WHO)
    assert not garbage["ok"] and garbage["error_kind"] == "bad_input"
    no_tenant = toolbirth_query("deploy", root=str(tmp_path),
                                name="adder_tool", version="1.0.0")
    assert not no_tenant["ok"]
