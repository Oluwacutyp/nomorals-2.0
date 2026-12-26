"""Verification fabric: contract/property/fuzz/mutation/minimize
harness. Fixture runners only here; proof levels are derived,
never caller-mintable. Striker Breaker regressions F1-F8 each have
a named test class below."""

import inspect
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

from nomorals.tools import verification_fabric as fabric
from nomorals.tools.verification_fabric import (
    EXECUTE_ACTIONS, ProofLedger, acknowledge_proof_alert,
    chain_receipts, contract_check,
    contract_hash, fuzz_tool, generate_cases, method_gate,
    live_registry_sweep, minimize_case, mutate_contracts,
    normalize_spec, parse_plain, proof_coverage_dashboard,
    proof_paydown_plan, proof_paydown_run, proof_trend_alerts,
    resolve_action,
    resolve_registry, run_cases, safety_class, sweep_registry,
    verification_fabric, verify_chain,
)
from nomorals.tools.verification_fabric import (
    register as register_fabric,
)


def _spec(**over):
    spec = {
        "name": "echo_tool", "description": "Echo a word n times.",
        "capability": "mem.read",
        "parameters": {"type": "object", "properties": {
            "word": {"type": "string", "maxLength": 32},
            "times": {"type": "integer", "minimum": 1,
                      "maximum": 5},
            "loud": {"type": "boolean"}},
            "required": ["word"]},
        "annotations": {"read_only": True, "destructive": False},
        "metadata": {"graph": {"idempotency": True}},
        "needs_brain": False, "confirm": False,
    }
    spec.update(over)
    return spec


def _echo(word, times=1, loud=False):
    if not isinstance(word, str) or not isinstance(times, int) \
            or isinstance(times, bool) \
            or not isinstance(loud, bool):
        return {"ok": False, "error": "bad types",
                "error_kind": "bad_input"}
    if len(word) > 32 or not 1 <= times <= 5:
        return {"ok": False, "error": "out of bounds",
                "error_kind": "bad_input"}
    text = " ".join([word] * times)
    return {"ok": True, "text": text.upper() if loud else text}


class ContractTests(unittest.TestCase):
    def test_clean_contract_and_safety(self):
        out = contract_check(_spec(fn=_echo))
        self.assertTrue(out["contract_clean"], out["findings"])
        self.assertTrue(out["safety"]["safe_to_execute"])
        self.assertEqual(out["proof_level"], "unknown")

    def test_findings_named(self):
        bad = _spec(capability="", description="",
                    parameters={"type": "object", "properties": {
                        "x": {"type": "frobnicate"}},
                        "required": ["ghost"]})
        out = contract_check(bad)
        codes = {f["code"] for f in out["findings"]}
        self.assertTrue({"missing_capability",
                         "missing_description",
                         "required_undeclared",
                         "unknown_type"} <= codes)

    def test_unsafe_blockers_named(self):
        out = contract_check(_spec(capability="fs.write",
                                   needs_brain=None,
                                   annotations={}))
        self.assertFalse(out["safety"]["safe_to_execute"])
        self.assertGreaterEqual(len(out["safety"]["blockers"]), 3)


class GenerateTests(unittest.TestCase):
    def test_deterministic_seed(self):
        a = generate_cases(_spec(), seed=7, count=6)
        b = generate_cases(_spec(), seed=7, count=6)
        self.assertEqual(a["cases"], b["cases"])
        self.assertEqual(a["shortfall"], 0)
        for case in a["cases"]:
            self.assertIn("word", case)

    def test_caps_refuse_not_clamp(self):
        with self.assertRaises(ValueError):
            generate_cases(_spec(), count=10_000)
        with self.assertRaises(ValueError):
            run_cases(_spec(), _echo, total_budget_s=10_000)


class RunTests(unittest.TestCase):
    def test_property_run_passes_fixture(self):
        out = run_cases(_spec(), _echo, seed=3, count=6)
        self.assertTrue(out["passed"], out["findings"])
        self.assertEqual(out["proof_level"], "fixture")
        self.assertIn("receipt_sha256", out["receipt"])
        self.assertNotIn("result_sha256", out["rows"][0])

    def test_nondeterminism_caught_when_declared_idempotent(self):
        state = {"n": 0}

        def flaky(word="", times=1, loud=False):
            state["n"] += 1
            return {"ok": True, "n": state["n"]}

        out = run_cases(_spec(), flaky, seed=3, count=3)
        self.assertFalse(out["passed"])
        self.assertTrue(any(
            f["code"] == "idempotency_violation"
            for f in out["findings"]))

    def test_crash_named_without_exception_text(self):
        def boom(word="", times=1, loud=False):
            raise RuntimeError("secret kaboom detail")

        out = run_cases(_spec(), boom, seed=1, count=2)
        self.assertTrue(any(f["code"] == "raised"
                            for f in out["findings"]))
        self.assertNotIn("secret kaboom", str(out["findings"]))

    def test_unsafe_execution_refused_even_with_runner(self):
        out = verification_fabric(
            "run", spec=_spec(capability="fs.write", fn=_echo))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "unsafe_to_execute")
        self.assertEqual(out["proof_level"], "unknown")
        out = run_cases(_spec(capability="fs.write"), _echo)
        self.assertFalse(out["ok"])


class FuzzMutationMinimizeTests(unittest.TestCase):
    def test_fuzz_graceful(self):
        out = fuzz_tool(_spec(), _echo, seed=5)
        self.assertTrue(out["passed"], out["findings"])
        self.assertGreater(out["variants_run"], 5)

    def test_fuzz_crash_caught(self):
        def fragile(word="", times=1, loud=False):
            return {"ok": True, "text": word * times}

        out = fuzz_tool(_spec(), fragile, seed=5)
        self.assertFalse(out["passed"])

    def test_mutation_score_clean_baseline(self):
        out = mutate_contracts(_spec(fn=_echo))
        self.assertTrue(out["baseline_clean"],
                        out["baseline_findings"])
        self.assertEqual(out["mutants_killed"],
                         out["mutants_total"])
        self.assertEqual(out["mutation_score"], 1.0)

    def test_minimize_shrinks(self):
        def still_fails(args):
            return "boom" in str(args.get("word", "")) \
                and args.get("times", 0) >= 2

        out = minimize_case(
            {"word": "xxboomyy" * 8, "times": 64, "loud": True,
             "extra": [1, 2, 3]}, still_fails)
        self.assertIsNotNone(out["minimized"])
        self.assertNotIn("extra", out["minimized"])
        self.assertLess(len(out["minimized"]["word"]), 64)

    def test_minimize_non_reproducing(self):
        out = minimize_case({"word": "calm"},
                            lambda args: False)
        self.assertIsNone(out["minimized"])


class SurfaceTests(unittest.TestCase):
    def test_plain_words(self):
        self.assertEqual(parse_plain("verify tool echo_tool seed 7"),
                         {"action": "run", "tool": "echo_tool",
                          "seed": 7})
        self.assertEqual(parse_plain("proof status"),
                         {"action": "status"})
        self.assertIsNone(parse_plain("make me a sandwich"))

    def test_status_and_ask_fixture(self):
        out = verification_fabric("status")
        self.assertTrue(out["ok"])
        self.assertIn("unknown", out["proof_levels"])
        out = verification_fabric(
            "ask", text="contract check echo_tool",
            spec=_spec(fn=_echo))
        self.assertTrue(out["contract_clean"])

    def test_receipt_chain_recomputes(self):
        run = run_cases(_spec(), _echo, seed=2, count=2)
        fuzz = fuzz_tool(_spec(), _echo, seed=2)
        chained = chain_receipts([run["receipt"], fuzz["receipt"]])
        self.assertTrue(chained["ok"], chained)
        self.assertTrue(
            verify_chain(chained["receipts"])["chain_valid"])
        tampered = [dict(r) for r in chained["receipts"]]
        tampered[0]["receipt_sha256"] = "0" * 64
        self.assertFalse(verify_chain(tampered)["chain_valid"])


# ------------------------------------------------------------------
# Striker Breaker regressions (PR53, head a2d317f)
# ------------------------------------------------------------------

class F1GetExecutesTools(unittest.TestCase):
    def test_method_gate_rejects_every_get_execution_shape(self):
        for action, text in (
                ("RUN", ""), (" run ", ""), ("Fuzz", ""),
                ("status", "fuzz echo_tool"),
                ("status", "verify tool echo_tool seed 7"),
                ("ask", "fuzz echo_tool"),
                ("contract", "verify echo_tool")):
            gate = method_gate("GET", action, text)
            self.assertFalse(gate["ok"], (action, text, gate))
            self.assertEqual(gate["http_status"], 405)
        for action in ("status", "contract", "generate",
                       "mutate"):
            self.assertTrue(method_gate("GET", action)["ok"])
        self.assertTrue(method_gate("POST", "RUN")["ok"])
        self.assertTrue(
            method_gate("POST", "ask", "fuzz echo_tool")["ok"])

    def test_endpoint_handler_get_cannot_execute(self):
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)

        def request(method, query):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query, json=lambda: {})

        for query in ({"action": "RUN", "tool": "help"},
                      {"action": " run ", "tool": "help"},
                      {"text": "fuzz help"},
                      {"action": "ask", "text": "fuzz help"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405, query)


class F2TautologyPass(unittest.TestCase):
    def test_always_broken_tool_fails_run(self):
        out = run_cases(
            _spec(), lambda **kw: {"ok": False,
                                   "error": "always broken",
                                   "error_kind": "bad_input"},
            seed=1, count=2)
        self.assertFalse(out["passed"])
        self.assertTrue(any(f["code"] == "valid_case_failed"
                            for f in out["findings"]))

    def test_raw_scalar_fails_dict_ok_protocol(self):
        out = run_cases(_spec(), lambda **kw: 42,
                        seed=1, count=2)
        self.assertFalse(out["passed"])

    def test_output_schema_validated(self):
        spec = _spec(output_schema={
            "type": "object",
            "properties": {"ok": {"const": True},
                           "text": {"type": "string"}},
            "required": ["ok", "text"],
            "additionalProperties": False})
        out = run_cases(spec, lambda **kw: {"ok": True, "n": 1},
                        seed=1, count=2)
        self.assertFalse(out["passed"])
        self.assertIn("output_schema", str(out["findings"]))

    def test_fuzz_accepting_everything_fails(self):
        out = fuzz_tool(_spec(), lambda **kw: {"ok": True},
                        seed=1)
        self.assertFalse(out["passed"])
        self.assertTrue(any(f["code"] == "fuzz_accepted"
                            for f in out["findings"]))

    def test_fuzz_base_case_must_succeed(self):
        out = fuzz_tool(
            _spec(), lambda **kw: {"ok": False,
                                   "error_kind": "bad_input"},
            seed=1)
        self.assertFalse(out["passed"])
        self.assertTrue(any(
            f["code"] == "fuzz_base_case_failed"
            for f in out["findings"]))


class F3ReceiptMinting(unittest.TestCase):
    def test_no_proof_level_parameter_anywhere(self):
        for fn in (run_cases, fuzz_tool, verification_fabric):
            self.assertNotIn(
                "proof_level",
                inspect.signature(fn).parameters, fn.__name__)

    def test_injected_runner_is_fixture_never_live(self):
        out = verification_fabric(
            "run", spec=_spec(), fn=_echo, count=2)
        self.assertEqual(out["proof_level"], "fixture")
        self.assertEqual(out["receipt"]["proof_level"], "fixture")

    def test_tampered_receipt_body_breaks_chain(self):
        run = run_cases(_spec(), _echo, seed=2, count=2)
        chained = chain_receipts([run["receipt"]])["receipts"]
        for field, value in (("tool", "other_tool"),
                             ("proof_level", "live"),
                             ("findings", 99),
                             ("passed", False)):
            tampered = [dict(chained[0])]
            tampered[0][field] = value
            self.assertFalse(
                verify_chain(tampered)["chain_valid"], field)

    def test_fabricated_receipt_refused_by_chain(self):
        fake = {"tool": "echo_tool", "action": "run",
                "proof_level": "live",
                "receipt_sha256": "a" * 64}
        self.assertFalse(chain_receipts([fake])["ok"])
        self.assertFalse(verify_chain([fake])["chain_valid"])

    def test_receipt_binds_spec_bounds_and_rows(self):
        out = run_cases(_spec(), _echo, seed=2, count=2,
                        deadline_s=3, total_budget_s=9)
        receipt = out["receipt"]
        self.assertEqual(receipt["bounds"]["deadline_s"], 3)
        self.assertEqual(receipt["bounds"]["total_budget_s"], 9)
        self.assertEqual(len(receipt["spec_sha256"]), 64)
        self.assertEqual(len(receipt["rows_sha256"]), 64)
        self.assertIn("code_sha256", receipt["implementation"])
        self.assertIn("externally anchored", receipt["claim"])


class F4LiveSchemaShape(unittest.TestCase):
    def test_flat_map_required_and_any(self):
        live = {
            "name": "live_tool", "description": "x",
            "capability": "mem.read",
            "parameters": {
                "word": {"type": "string", "required": True},
                "n": {"type": "any"}},
            "annotations": {"read_only": True},
            "needs_brain": False,
            "fn": lambda word="", n=None: {"ok": True},
        }
        normalized = normalize_spec(live)
        self.assertEqual(normalized["required"], ["word"])
        out = contract_check(live)
        codes = {f["code"] for f in out["findings"]}
        self.assertNotIn("unknown_type", codes)
        self.assertNotIn("accepted_required_undeclared", codes)
        generated = generate_cases(live, seed=3, count=8)
        self.assertTrue(generated["ok"], generated)
        for case in generated["cases"]:
            self.assertIn("word", case)
        fuzz = fuzz_tool(live, live["fn"], seed=3)
        kinds = {row["kind"] for row in fuzz["rows"]}
        self.assertIn("drop_required:word", kinds)

    def test_real_toolspec_flat_shape(self):
        from nomorals.tools.registry import ToolSpec
        spec = ToolSpec(
            name="live_tool", fn=lambda word, n=None: {"ok": True},
            description="x", capability="mem.read",
            parameters={"word": {"type": "string",
                                 "required": True},
                        "n": {"type": "any"}},
            annotations={"read_only": True}, needs_brain=False)
        normalized = normalize_spec(spec)
        self.assertEqual(normalized["required"], ["word"])
        self.assertTrue(
            normalized["resolved_annotations"]["read_only"])
        generated = generate_cases(spec, seed=3, count=4)
        for case in generated["cases"]:
            self.assertIn("word", case)


class F5CapabilityAndDispatch(unittest.TestCase):
    def test_self_never_safe_and_capability_is_verify_run(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)
                return lambda fn: fn

        fabric.register(FakeRegistry())
        self.assertEqual(captured["name"], "verify_fabric")
        self.assertEqual(captured["capability"], "verify.run")
        self.assertFalse(captured["annotations"]["read_only"])
        self.assertFalse(captured["annotations"]["idempotent"])
        self.assertEqual(
            captured["metadata"]["graph"]["idempotency"], "false")
        safety = safety_class(_spec(
            name="verify_fabric", capability="verify.run",
            annotations={"read_only": True}))
        self.assertFalse(safety["safe_to_execute"])
        out = verification_fabric("run", tool="verify_fabric")
        self.assertFalse(out["ok"])
        self.assertEqual(out["proof_level"], "unknown")

    def test_network_and_write_rungs_blocked(self):
        for capability in ("net.out", "fs.write", "social.read",
                           "verify.run"):
            safety = safety_class(_spec(capability=capability))
            self.assertFalse(safety["safe_to_execute"], capability)
        safety = safety_class(_spec(
            action_capabilities={"read": "mem.read",
                                 "write": "fs.write"}))
        self.assertFalse(safety["safe_to_execute"])
        safety = safety_class(_spec(effects=1 << 2))
        self.assertFalse(safety["safe_to_execute"])
        safety = safety_class(_spec(deprecated=True))
        self.assertFalse(safety["safe_to_execute"])

    def test_live_execution_needs_allowlist_or_opt_in(self):
        safety = safety_class(_spec())
        self.assertTrue(safety["safe_to_execute"])
        self.assertFalse(safety["live_execution_allowed"])
        opted = _spec(metadata={
            "graph": {"idempotency": True},
            "verification": {"execute": True}})
        self.assertTrue(
            safety_class(opted)["live_execution_allowed"])
        listed = _spec(name="help", capability="none")
        self.assertTrue(
            safety_class(listed)["live_execution_allowed"])

    def test_live_dispatch_through_registry(self):
        from nomorals.tools.registry import ToolRegistry
        registry = ToolRegistry(needs_brain_cache=False)
        calls = []

        @registry.register(
            "echo_tool", description="Echo.",
            capability="mem.read", needs_brain=False,
            annotations={"read_only": True},
            metadata={"graph": {"idempotency": True},
                      "verification": {"execute": True}},
            parameters={"word": {"type": "string",
                                 "required": True,
                                 "maxLength": 32}})
        def echo_tool(word=""):
            calls.append(word)
            if not isinstance(word, str) or len(word) > 32:
                return {"ok": False, "error_kind": "bad_input",
                        "error": "bad"}
            return {"ok": True, "text": word}

        fabric._REGISTRY_CACHE["registry"] = registry
        try:
            out = verification_fabric(
                "run", tool="echo_tool", seed=1, count=2)
        finally:
            fabric._reset_live_registry_cache()
        self.assertTrue(out["passed"], out["findings"])
        self.assertEqual(out["proof_level"], "live")
        self.assertEqual(
            out["receipt"]["implementation"]["dispatch"],
            "ToolRegistry.call")
        self.assertTrue(calls)


class F6TotalBounds(unittest.TestCase):
    def test_total_budget_bounds_whole_run(self):
        def slow(word="", times=1, loud=False):
            time.sleep(0.4)
            return {"ok": True}

        started = time.monotonic()
        out = run_cases(_spec(), slow, seed=1, count=8,
                        deadline_s=5, total_budget_s=1)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 3)
        self.assertFalse(out["passed"])
        self.assertGreater(out["shortfall"], 0)

    def test_timeout_stops_execution(self):
        calls = {"n": 0}

        def hang(word="", times=1, loud=False):
            calls["n"] += 1
            time.sleep(2)
            return {"ok": True}

        out = run_cases(_spec(), hang, seed=1, count=4,
                        deadline_s=1, total_budget_s=10)
        self.assertFalse(out["passed"])
        self.assertEqual(out["stopped"], "timeout_stop")
        self.assertEqual(calls["n"], 1)

    def test_registry_cached(self):
        self.assertIn("registry_cached",
                      verification_fabric("status"))


class F7ContractMutationScoring(unittest.TestCase):
    def test_garbage_contract_not_clean(self):
        out = contract_check(_spec(
            capability="admin.root",
            annotations={"read_only": True, "destructive": True},
            metadata={"graph": {"inputs": 123, "bogus": True}}))
        self.assertFalse(out["contract_clean"])
        codes = {f["code"] for f in out["findings"]}
        self.assertTrue({"unknown_capability",
                         "annotation_contradiction",
                         "graph_unknown_dimension",
                         "graph_value_malformed"} <= codes)
        self.assertNotIn("bogus",
                         out["graph_declared_dimensions"])

    def test_dirty_baseline_not_scored(self):
        out = mutate_contracts(_spec(capability="",
                                     description=""))
        self.assertFalse(out["baseline_clean"])
        self.assertIsNone(out["mutation_score"])


class F8GenerationHonesty(unittest.TestCase):
    def test_constraints_honoured(self):
        spec = _spec(parameters={"type": "object", "properties": {
            "code": {"type": "string", "minLength": 3,
                     "pattern": "^Z+$"},
            "n": {"type": "number", "exclusiveMinimum": 5,
                  "maximum": 6},
            "arr": {"type": "array", "minItems": 3,
                    "items": {"type": "integer"}},
            "obj": {"type": "object",
                    "properties": {"req": {"type": "string"}},
                    "required": ["req"]}},
            "required": ["code", "n", "arr", "obj"]})
        generated = generate_cases(spec, seed=1, count=4)
        self.assertTrue(generated["ok"], generated)
        self.assertEqual(generated["case_count"], 4)
        for case in generated["cases"]:
            self.assertRegex(case["code"], r"^Z+$")
            self.assertGreater(case["n"], 5)
            self.assertLessEqual(case["n"], 6)
            self.assertGreaterEqual(len(case["arr"]), 3)
            self.assertIn("req", case["obj"])

    def test_unsupported_schema_refused_by_name(self):
        spec = _spec(parameters={"type": "object", "properties": {
            "x": {"type": "string", "$ref": "#/defs/x"}},
            "required": ["x"]})
        generated = generate_cases(spec, seed=1, count=2)
        self.assertFalse(generated["ok"])
        self.assertEqual(generated["error_kind"],
                         "unsupported_schema")
        self.assertEqual(generated["shortfall"], 2)

    def test_shortfall_named_in_output_and_receipt(self):
        spec = _spec(parameters={"type": "object", "properties": {
            "b": {"type": "boolean"}}, "required": ["b"]})
        generated = generate_cases(spec, seed=1, count=64)
        self.assertEqual(generated["case_count"], 2)
        self.assertEqual(generated["shortfall"], 62)
        out = run_cases(spec, lambda b=True: {"ok": True},
                        seed=1, count=64)
        self.assertFalse(out["passed"])
        self.assertEqual(out["receipt"]["shortfall"], 62)

    def test_fuzz_truncation_named(self):
        many = {f"p{i}": {"type": "string", "maxLength": 4}
                for i in range(40)}
        spec = _spec(parameters={"type": "object",
                                 "properties": many,
                                 "required": []})
        out = fuzz_tool(spec, lambda **kw: {
            "ok": False, "error_kind": "bad_input"},
            seed=1, count=8)
        # Base case refuses too, so use a refusing-only-on-fuzz fn.
        self.assertFalse(out["passed"])

        def picky(**kw):
            if set(kw) - set(many):
                return {"ok": False, "error_kind": "bad_input"}
            for value in kw.values():
                if not isinstance(value, str) or len(value) > 4:
                    return {"ok": False,
                            "error_kind": "bad_input"}
            return {"ok": True}

        out = fuzz_tool(spec, picky, seed=1, count=8)
        self.assertFalse(out["passed"])
        self.assertTrue(out["truncated"])
        self.assertTrue(any(f["code"] == "fuzz_truncated"
                            for f in out["findings"]))

    def test_ask_without_text_and_metadata_shape(self):
        out = verification_fabric("ask", spec=_spec(fn=_echo))
        self.assertFalse(out["ok"])
        self.assertIn("plain words", out["error"])
        out = run_cases(_spec(metadata={"graph": "nope"}),
                        _echo, count=1)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "unsafe_to_execute")
        out = contract_check(_spec(metadata="nope"))
        self.assertFalse(out["contract_clean"])

    def test_canonical_type_faithful(self):
        self.assertNotEqual(fabric._canonical(b"x"),
                            fabric._canonical("b'x'"))
        self.assertNotEqual(fabric._canonical({1: "a"}),
                            fabric._canonical({"1": "a"}))
        self.assertNotEqual(fabric._canonical(1),
                            fabric._canonical(1.0))
        self.assertNotEqual(fabric._canonical(1),
                            fabric._canonical(True))
        self.assertNotEqual(fabric._canonical([1, 2]),
                            fabric._canonical((1, 2)))

    def test_resolve_action_conflict_named(self):
        out = resolve_action("contract", "fuzz echo_tool")
        self.assertFalse(out["ok"])
        self.assertIn("conflicts", out["error"])



def _registry():
    return {
        "echo_tool": _spec(fn=_echo),
        "writer_tool": _spec(name="writer_tool",
                             capability="fs.write", fn=_echo),
        "brain_tool": _spec(name="brain_tool", needs_brain=True,
                            fn=_echo),
        "broken_tool": _spec(
            name="broken_tool", capability="", fn=_echo),
    }


class SweepTests(unittest.TestCase):
    def test_contract_sweep_deterministic_and_unknown(self):
        out = sweep_registry(_registry(), seed=7)
        self.assertEqual([r["tool"] for r in out["rows"]],
                         sorted(_registry()))
        self.assertEqual(out["mode"], "fixture")
        self.assertEqual(out["by_proof_level"]["unknown"], 4)
        self.assertEqual(out["executed"], 0)
        self.assertEqual(out["by_outcome"]["contract_only"], 3)
        self.assertEqual(out["by_outcome"]["contract_findings"], 1)
        again = sweep_registry(_registry(), seed=7)
        self.assertEqual(
            [r["receipt_sha256"] for r in out["rows"]],
            [r["receipt_sha256"] for r in again["rows"]])

    def test_executing_sweep_only_eligible(self):
        book = ProofLedger()
        out = sweep_registry(_registry(), seed=3, count=3,
                             execute=True, ledger=book)
        rows = {r["tool"]: r for r in out["rows"]}
        self.assertEqual(rows["echo_tool"]["outcome"], "passed",
                         rows["echo_tool"])
        self.assertEqual(rows["echo_tool"]["proof_level"],
                         "fixture")
        for name in ("writer_tool", "brain_tool"):
            self.assertEqual(rows[name]["outcome"],
                             "contract_only")
            self.assertEqual(rows[name]["proof_level"], "unknown")
            self.assertTrue(rows[name]["execution_refused"])
        self.assertEqual(rows["broken_tool"]["outcome"],
                         "contract_findings")
        self.assertEqual(out["executed"], 1)
        self.assertEqual(book.summary()["entries"], 4)
        self.assertTrue(book.verify()["chain_valid"])
        self.assertFalse(book.summary()["authenticated"])

    def test_cap_truncation_named_and_caps_refuse(self):
        out = sweep_registry(_registry(), cap=2, offset=1)
        self.assertEqual(out["selected"], 2)
        self.assertEqual(out["truncated"], 1)
        self.assertEqual(out["next_offset"], 3)
        for kwargs in ({"cap": 0}, {"cap": 10_000},
                       {"offset": -1}, {"count": 10_000},
                       {"sweep_deadline_s": 0},
                       {"names": ["ghost_tool"]},
                       {"names": ["echo_tool", "echo_tool"]}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                sweep_registry(_registry(), **kwargs)

    def test_names_selection_and_deadline_skipped(self):
        out = sweep_registry(_registry(),
                             names=["echo_tool", "writer_tool"])
        self.assertEqual([r["tool"] for r in out["rows"]],
                         ["echo_tool", "writer_tool"])
        ticks = iter([0.0, 100.0, 100.0, 100.0, 100.0, 100.0])
        out = sweep_registry(
            {"echo_tool": _spec(fn=_echo)}, execute=True,
            sweep_deadline_s=10,
            _monotonic=lambda: next(ticks))
        self.assertEqual(out["rows"][0]["outcome"],
                         "deadline_skipped")
        self.assertEqual(out["rows"][0]["proof_level"], "unknown")

    def test_contract_hash_moves_with_rungs_and_schema(self):
        base = contract_hash(_spec(fn=_echo))
        self.assertEqual(base, contract_hash(_spec()))
        runged = _spec(action_capabilities={"wipe": "fs.write"})
        self.assertNotEqual(base, contract_hash(runged))
        changed = _spec()
        changed["parameters"]["properties"]["word"] = {
            "type": "string", "maxLength": 64}
        self.assertNotEqual(base, contract_hash(changed))
        self.assertEqual(
            normalize_spec(runged)["action_capabilities"],
            {"wipe": "fs.write"})


class LedgerTests(unittest.TestCase):
    def _book(self):
        book = ProofLedger()
        sweep_registry(_registry(), seed=3, count=2,
                       execute=True, ledger=book)
        return book

    def test_export_import_roundtrip(self):
        book = self._book()
        exported = book.export()
        restored = ProofLedger.from_export(book.export_json())
        self.assertEqual(restored.summary()["entries"], 4)
        self.assertEqual(restored.summary()["head_hash"],
                         exported["head_hash"])
        self.assertEqual(
            restored.latest_per_tool()["echo_tool"]["outcome"],
            "passed")
        self.assertFalse(exported["authenticated"])

    def test_tamper_detected_by_index(self):
        book = self._book()
        for mutate in (
                lambda e: e["entries"][1].update(
                    outcome="passed"),
                lambda e: e["entries"][0].update(
                    proof_level="live"),
                lambda e: e.update(head_hash="0" * 64),
                lambda e: e.update(count=99),
                lambda e: e["entries"].pop()):
            exported = book.export()
            mutate(exported)
            with self.assertRaises(ValueError):
                ProofLedger.from_export(exported)

    def test_latest_and_summary(self):
        book = self._book()
        sweep_registry({"echo_tool": _spec(fn=_echo)}, seed=9,
                       count=2, execute=True, ledger=book)
        latest = book.latest_per_tool()["echo_tool"]
        self.assertEqual(latest["seed"], 9)
        summary = book.summary()
        self.assertEqual(summary["entries"], 5)
        self.assertEqual(summary["tools_covered"], 4)
        self.assertEqual(summary["by_proof_level"]["fixture"], 2)
        self.assertEqual(summary["by_proof_level"]["unknown"], 3)
        self.assertTrue(summary["chain_valid"])
        self.assertFalse(summary["authenticated"])
        self.assertIn("does not authenticate origin",
                      summary["integrity"])

    def test_stale_hash_age_missing_and_no_proof(self):
        book = ProofLedger()
        book.append(
            tool="echo_tool",
            contract_hash=contract_hash(_spec()), seed=1,
            proof_level="fixture", outcome="passed",
            receipt_hash="a" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        book.append(
            tool="gone_tool", contract_hash="b" * 64, seed=1,
            proof_level="live", outcome="passed",
            receipt_hash="c" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        changed = _spec()
        changed["description"] = "Echo differently now."
        out = book.stale(
            {"echo_tool": changed, "new_tool": _spec(
                name="new_tool")},
            max_age_s=3600, now="2026-01-03T00:00:00+00:00")
        self.assertEqual(out["summary"]["stale"], 1)
        self.assertEqual(
            set(out["stale"][0]["reasons"]),
            {"contract_hash_changed", "age_exceeded"})
        self.assertEqual(out["no_proof"], ["new_tool"])
        self.assertEqual(out["tool_missing"], ["gone_tool"])
        fresh = book.stale({"echo_tool": _spec()},
                           max_age_s=10**7,
                           now="2026-01-01T01:00:00+00:00")
        self.assertEqual(fresh["summary"]["fresh"], 1)
        with self.assertRaises(ValueError):
            book.stale({}, max_age_s=-1)

    def test_append_refuses_bad_labels(self):
        book = ProofLedger()
        with self.assertRaises(ValueError):
            book.append(tool="x", contract_hash="a" * 64, seed=1,
                        proof_level="proven", outcome="passed",
                        receipt_hash="b" * 64)
        with self.assertRaises(ValueError):
            book.append(tool="x", contract_hash="short", seed=1,
                        proof_level="live", outcome="passed",
                        receipt_hash="b" * 64)
        self.assertEqual(book.summary()["entries"], 0)


class SweepSurfaceTests(unittest.TestCase):
    def test_plain_words_sweep_ledger_stale(self):
        self.assertEqual(parse_plain("sweep registry proofs"),
                         {"action": "sweep", "seed": 1})
        self.assertEqual(
            parse_plain("run sweep registry proofs seed 7 cap 9"),
            {"action": "sweep_run", "seed": 7, "cap": 9})
        self.assertEqual(parse_plain("proof ledger summary"),
                         {"action": "ledger_summary"})
        self.assertEqual(parse_plain("stale proofs 7 days"),
                         {"action": "ledger_stale",
                          "max_age_s": 604800})
        self.assertEqual(parse_plain("latest proofs"),
                         {"action": "ledger_latest"})

    def test_surface_sweep_records_only_on_execute(self):
        book = ProofLedger()
        out = verification_fabric("sweep", specs=_registry(),
                                  ledger=book, count=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(book.summary()["entries"], 0)
        out = verification_fabric(
            "ask", text="run sweep registry proofs seed 3",
            specs=_registry(), ledger=book, count=2)
        self.assertEqual(out["executed"], 1, out)
        self.assertEqual(book.summary()["entries"], 4)
        summary = verification_fabric("ledger_summary",
                                      ledger=book)
        self.assertEqual(summary["tools_covered"], 4)
        stale = verification_fabric(
            "ledger_stale", specs=_registry(), ledger=book,
            max_age_s=10**7)
        # Fresh requires latest passed proof: only echo_tool
        # passed; contract-only/contract-findings rows are
        # stale debt by outcome, never fresh by timestamp.
        self.assertEqual(stale["summary"]["fresh"], 1)
        self.assertEqual(stale["summary"]["stale"], 3)
        self.assertEqual(
            stale["summary"]["outcome_not_passed"], 3)

    def test_surface_import_tamper_refused_unchanged(self):
        book = ProofLedger()
        sweep_registry(_registry(), count=2, execute=True,
                       ledger=book)
        exported = book.export()
        target = ProofLedger()
        out = verification_fabric("ledger_import", ledger=target,
                                  ledger_data=exported)
        self.assertTrue(out["ok"], out)
        self.assertEqual(target.summary()["entries"], 4)
        exported["entries"][0]["outcome"] = "passed"
        out = verification_fabric("ledger_import", ledger=target,
                                  ledger_data=exported)
        self.assertFalse(out["ok"])
        self.assertEqual(target.summary()["entries"], 4)


class Striker58Finding1GetCase(unittest.TestCase):
    """GET executes via case bypass (sweep_run/run/fuzz/import)."""

    def test_every_execute_action_mixed_case_is_405_on_get(self):
        for action in EXECUTE_ACTIONS:
            for spelling in (action.upper(), action.title(),
                             " " + action.upper() + " ",
                             action.replace("_", "-").upper()):
                gate = method_gate("GET", spelling)
                self.assertFalse(gate["ok"], (action, spelling))
                self.assertEqual(gate["http_status"], 405,
                                 (action, spelling))

    def test_endpoint_get_mixed_case_is_405(self):
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        for action in EXECUTE_ACTIONS:
            request = SimpleNamespace(
                handler=SimpleNamespace(command="GET"),
                query={"action": action.upper(), "cap": "1"})
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request)
            self.assertEqual(caught.exception.status, 405, action)
        request = SimpleNamespace(
            handler=SimpleNamespace(command="GET"),
            query={"text": "run sweep registry proofs"})
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request)
        self.assertEqual(caught.exception.status, 405)


class Striker58Finding2ActionCapabilities(unittest.TestCase):
    """Write sub-actions must not ride a read grant."""

    def test_write_subaction_never_executes_in_sweep(self):
        calls = []

        def wipe(action="wipe"):
            calls.append(action)
            return {"ok": True}

        spec = _spec(
            name="wiper",
            action_capabilities={"wipe": "fs.write"},
            parameters={"type": "object", "properties": {
                "action": {"type": "string",
                           "enum": ["wipe"]}},
                "required": ["action"]},
            fn=wipe)
        out = sweep_registry({"wiper": spec}, execute=True,
                             count=1)
        row = out["rows"][0]
        self.assertEqual(calls, [])
        self.assertEqual(row["outcome"], "contract_only")
        self.assertEqual(row["proof_level"], "unknown")
        self.assertTrue(any("fs.write" in blocker
                            for blocker in row["blockers"]))

    def test_fabric_declaration_is_honest(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(name=name, **kwargs)

                def decorate(fn):
                    captured["fn"] = fn
                    return fn
                return decorate

        register_fabric(FakeRegistry())
        self.assertEqual(captured["capability"], "verify.run")
        self.assertFalse(captured["annotations"]["read_only"])
        self.assertFalse(captured["annotations"]["idempotent"])
        self.assertEqual(
            captured["metadata"]["graph"]["idempotency"],
            "false")
        declared = _spec(
            name="verify_fabric",
            capability=captured["capability"],
            annotations=captured["annotations"],
            metadata=captured["metadata"])
        self.assertFalse(safety_class(
            normalize_spec(declared))["safe_to_execute"])


class Striker58Finding3LedgerHonesty(unittest.TestCase):
    """Forgeable/rollback-able ledger must not overclaim."""

    def _entry(self, book, tool="echo_tool", **over):
        kwargs = {"tool": tool, "contract_hash": "a" * 64,
                  "seed": 1, "proof_level": "fixture",
                  "outcome": "passed", "receipt_hash": "b" * 64}
        kwargs.update(over)
        return book.append(**kwargs)

    def test_import_never_rolls_back_or_diverges(self):
        book = ProofLedger()
        self._entry(book)
        self._entry(book, seed=2)
        with self.assertRaises(ValueError):
            book.load_export(ProofLedger().export())
        shorter = ProofLedger()
        shorter.load_export(book.export())
        self._entry(book, seed=3)
        with self.assertRaises(ValueError):
            book.load_export(shorter.export())
        divergent = ProofLedger()
        for seed in (1, 2, 3):
            self._entry(divergent, tool="other_tool", seed=seed)
        with self.assertRaises(ValueError):
            book.load_export(divergent.export())
        self.assertEqual(book.summary()["entries"], 3)
        self.assertEqual(
            book.latest_per_tool()["echo_tool"]["seed"], 3)

    def test_import_extends_and_identical_is_noop(self):
        book = ProofLedger()
        self._entry(book)
        target = ProofLedger()
        self.assertEqual(
            target.load_export(book.export())["imported_added"],
            1)
        self.assertEqual(
            target.load_export(book.export())["imported_added"],
            0)
        self._entry(book, seed=2)
        extended = target.load_export(book.export())
        self.assertEqual(extended["imported_added"], 1)
        self.assertEqual(extended["entries"], 2)

    def test_forgery_is_labelled_unauthenticated(self):
        forged = ProofLedger()
        self._entry(forged, tool="never_ran",
                    proof_level="live")
        target = ProofLedger()
        summary = target.load_export(forged.export())
        self.assertFalse(summary["authenticated"])
        self.assertIn("does not authenticate origin",
                      summary["integrity"])
        claiming = forged.export()
        claiming["authenticated"] = True
        with self.assertRaises(ValueError):
            ProofLedger.from_export(claiming)

    def test_future_and_inconsistent_entries_refused(self):
        book = ProofLedger()
        with self.assertRaises(ValueError):
            self._entry(
                book,
                recorded_at="2999-01-01T00:00:00+00:00")
        with self.assertRaises(ValueError):
            self._entry(book, outcome="contract_only",
                        proof_level="live")
        with self.assertRaises(ValueError):
            self._entry(book, outcome="passed",
                        proof_level="unknown")
        with self.assertRaises(ValueError):
            self._entry(book, action="sweep")
        entry = {
            "seq": 0, "tool": "never_ran",
            "contract_hash": "c" * 64, "seed": 1,
            "proof_level": "live", "outcome": "passed",
            "action": "sweep_run",
            "recorded_at": "2999-01-01T00:00:00+00:00",
            "retrieved_at": "2999-01-01T00:00:00+00:00",
            "receipt_hash": "d" * 64,
            "previous_hash": "genesis"}
        entry["entry_hash"] = ProofLedger._entry_hash(entry)
        export = {"format": fabric.LEDGER_FORMAT, "count": 1,
                  "head_hash": entry["entry_hash"],
                  "entries": [entry]}
        with self.assertRaises(ValueError):
            ProofLedger.from_export(export)
        self.assertEqual(book.summary()["entries"], 0)


class Striker58Finding4SweepDeadline(unittest.TestCase):
    """Sweep deadline must bound execution, not just its start."""

    def test_slow_tool_is_bounded_by_sweep_deadline(self):
        def slow(word, times=1, loud=False):
            time.sleep(2)
            return {"ok": True}

        book = ProofLedger()
        started = time.monotonic()
        out = sweep_registry(
            {"slow_tool": _spec(name="slow_tool", fn=slow)},
            execute=True, count=1, deadline_s=5,
            sweep_deadline_s=1, ledger=book)
        self.assertLess(time.monotonic() - started, 1.6)
        row = out["rows"][0]
        self.assertEqual(row["outcome"], "deadline_exceeded", row)
        self.assertTrue(row["executed"])
        self.assertEqual(
            out["by_outcome"]["deadline_exceeded"], 1)
        self.assertEqual(
            book.latest_per_tool()["slow_tool"]["outcome"],
            "deadline_exceeded")

    def test_tool_after_budget_is_skipped_unexecuted(self):
        calls = []

        def slow(word, times=1, loud=False):
            calls.append("slow")
            time.sleep(2)
            return {"ok": True}

        def fast(word, times=1, loud=False):
            calls.append("fast")
            return {"ok": True}

        out = sweep_registry(
            {"a_slow": _spec(name="a_slow", fn=slow),
             "b_fast": _spec(name="b_fast", fn=fast)},
            execute=True, count=1, deadline_s=5,
            sweep_deadline_s=1)
        rows = {r["tool"]: r for r in out["rows"]}
        self.assertEqual(rows["a_slow"]["outcome"],
                         "deadline_exceeded")
        self.assertEqual(rows["b_fast"]["outcome"],
                         "deadline_skipped")
        self.assertEqual(rows["b_fast"]["proof_level"],
                         "unknown")
        self.assertNotIn("fast", calls)


class Striker58Finding5LedgerCap(unittest.TestCase):
    """Cap failure must not leave partial execution/appends."""

    def test_cap_refusal_happens_before_any_execution(self):
        calls = []

        def echo(word, times=1, loud=False):
            calls.append(word)
            return {"ok": True}

        registry = {"a_tool": _spec(name="a_tool", fn=echo),
                    "b_tool": _spec(name="b_tool", fn=echo)}
        book = ProofLedger()
        with patch.object(fabric, "MAX_LEDGER_ENTRIES", 1):
            with self.assertRaises(ValueError):
                sweep_registry(registry, execute=True, count=1,
                               ledger=book)
        self.assertEqual(calls, [])
        self.assertEqual(book.summary()["entries"], 0)

    def test_reservation_cannot_be_stolen_by_direct_append(self):
        book = ProofLedger()
        book.append(tool="a_tool", contract_hash="a" * 64,
                    seed=1, proof_level="fixture",
                    outcome="passed", receipt_hash="b" * 64)
        with patch.object(fabric, "MAX_LEDGER_ENTRIES", 2):
            with book.reservation(1) as token:
                with self.assertRaises(ValueError):
                    book.append(
                        tool="b_tool",
                        contract_hash="a" * 64, seed=1,
                        proof_level="fixture",
                        outcome="passed",
                        receipt_hash="b" * 64)
                book.append(tool="b_tool",
                            contract_hash="a" * 64, seed=1,
                            proof_level="fixture",
                            outcome="passed",
                            receipt_hash="b" * 64,
                            _reservation=token)
        self.assertEqual(book.summary()["entries"], 2)
        self.assertEqual(book.summary()["reserved_entries"], 0)



class PaydownTests(unittest.TestCase):
    def _debt_book(self):
        book = ProofLedger()
        book.append(
            tool="echo_tool", contract_hash="d" * 64, seed=1,
            proof_level="fixture", outcome="passed",
            receipt_hash="a" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        return book

    def test_plan_orders_debt_and_records_nothing(self):
        book = self._debt_book()
        out = proof_paydown_plan(
            _registry(), book, max_age_s=3600, cap=2,
            now="2026-01-03T00:00:00+00:00")
        self.assertEqual(out["debt_total"], 4)
        self.assertEqual(out["batch"][0]["tool"], "echo_tool")
        self.assertEqual(out["batch"][0]["primary_reason"],
                         "contract_hash_changed")
        self.assertTrue(out["batch"][0]["eligible_to_execute"])
        self.assertEqual(out["truncated"], 2)
        self.assertEqual(out["next_offset"], 2)
        self.assertEqual(book.summary()["entries"], 1)
        with self.assertRaises(ValueError):
            proof_paydown_plan(_registry(), book, cap=257)

    def test_run_only_executed_passed_leaves_debt(self):
        book = self._debt_book()
        out = proof_paydown_run(
            _registry(), book, max_age_s=3600, cap=4, count=2,
            now="2026-01-03T00:00:00+00:00")
        self.assertEqual([r["tool"] for r in out["paid_down"]],
                         ["echo_tool"])
        self.assertEqual(out["paid_down_count"], 1)
        self.assertEqual(out["remaining_in_batch"], 3)
        remaining = {r["tool"]: r for r in out["remaining_debt"]}
        self.assertEqual(remaining["writer_tool"]
                         ["remaining_reason"], "not_executed")
        self.assertEqual(remaining["broken_tool"]["outcome"],
                         "contract_findings")
        # Fresh timestamps alone do not erase remaining debt:
        # the recount and an immediate replan still name the
        # three unpaid tools as debt (Striker B1 regression).
        self.assertEqual(out["debt_before"], 4)
        self.assertEqual(out["debt_after"], 3)
        self.assertEqual(out["remaining_debt_total"], 3)
        replan = proof_paydown_plan(
            _registry(), book, max_age_s=3600, cap=4,
            now="2026-01-03T00:00:00+00:00")
        self.assertEqual(replan["debt_total"], 3)
        self.assertEqual(replan["fresh_passed"], 1)
        self.assertEqual(
            set(replan["debt_tools"]),
            {"brain_tool", "broken_tool", "writer_tool"})
        self.assertEqual(book.latest_per_tool()["echo_tool"]
                         ["outcome"], "passed")
        self.assertTrue(book.verify()["chain_valid"])

    def test_surface_plain_words_and_execute_class(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS)
        self.assertEqual(
            parse_plain("plan stale proof paydown cap 9"),
            {"action": "ledger_paydown_plan", "seed": 1,
             "cap": 9})
        self.assertEqual(
            parse_plain("run pay down stale proofs seed 3"),
            {"action": "ledger_paydown_run", "seed": 3})
        self.assertIn("ledger_paydown_plan", READ_ACTIONS)
        self.assertIn("ledger_paydown_run", EXECUTE_ACTIONS)
        book = self._debt_book()
        out = verification_fabric(
            "ledger_paydown_plan", specs=_registry(), ledger=book,
            max_age_s=3600, now="2026-01-03T00:00:00+00:00")
        self.assertTrue(out["ok"])
        self.assertEqual(book.summary()["entries"], 1)

    def test_fresh_nonpassing_and_unproven_rows_are_debt(self):
        book = ProofLedger()
        sweep_registry(_registry(), count=2, execute=True,
                       ledger=book)
        plan = proof_paydown_plan(_registry(), book,
                                  max_age_s=10**7)
        self.assertEqual(plan["debt_total"], 3)
        self.assertEqual(plan["fresh_passed"], 1)
        self.assertEqual(plan["fresh_tools"], ["echo_tool"])
        for row in plan["batch"]:
            self.assertIn("outcome_not_passed", row["reasons"])
        # Passed-but-unknown and future-dated rows cannot even
        # enter the ledger on the new fabric (label + clock-skew
        # refusal at append); stale() still names both reasons
        # defensively if such a claim is ever present.
        for kwargs in (
                {"proof_level": "unknown", "outcome": "passed",
                 "recorded_at": "2026-01-01T00:00:00+00:00"},
                {"proof_level": "fixture", "outcome": "passed",
                 "recorded_at": "2999-01-01T00:00:00+00:00"}):
            with self.assertRaises(ValueError):
                ProofLedger().append(
                    tool="echo_tool",
                    contract_hash=contract_hash(_spec()), seed=1,
                    receipt_hash="a" * 64, **kwargs)
        book2 = ProofLedger()
        book2.append(
            tool="echo_tool",
            contract_hash=contract_hash(_spec()), seed=1,
            proof_level="unknown", outcome="contract_only",
            receipt_hash="a" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        plan = proof_paydown_plan(
            {"echo_tool": _spec(fn=_echo)}, book2,
            max_age_s=10**7, now="2026-01-02T00:00:00+00:00")
        self.assertEqual(plan["debt_total"], 1)
        self.assertIn("proof_level_unknown",
                      plan["batch"][0]["reasons"])
        self.assertIn("outcome_not_passed",
                      plan["batch"][0]["reasons"])
        # Future relative to the check moment (not wall clock):
        # a row recorded after `now` is debt, never fresh.
        plan = proof_paydown_plan(
            {"echo_tool": _spec(fn=_echo)}, book2,
            max_age_s=10**7, now="2025-12-31T00:00:00+00:00")
        self.assertIn("recorded_in_future",
                      plan["batch"][0]["reasons"])

    def test_cap_2048_refused_never_clamped(self):
        book = self._debt_book()
        for kwargs in ({"cap": 2048}, {"cap": 257}):
            out = verification_fabric(
                "ledger_paydown_plan", specs=_registry(),
                ledger=book, **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertIn("cap", out["error"])
        out = verification_fabric(
            "ask", text="plan stale proof paydown cap 2048",
            specs=_registry(), ledger=book)
        self.assertFalse(out["ok"])
        # Absent cap still defaults to the 64 paydown batch,
        # and an explicit in-bound cap is honoured as given.
        out = verification_fabric(
            "ledger_paydown_plan", specs=_registry(),
            ledger=book)
        self.assertTrue(out["ok"])
        self.assertEqual(out["cap"], 64)
        out = verification_fabric(
            "ledger_paydown_plan", specs=_registry(),
            ledger=book, cap=256)
        self.assertTrue(out["ok"])
        self.assertEqual(out["cap"], 256)
        self.assertEqual(book.summary()["entries"], 1)

    def test_plain_words_negation_live_and_tool_name(self):
        for text in (
                "plan stale proof paydown, do not run it",
                "paydown plan only, never execute",
                "live paydown plan",
                "pay down stale proofs, don't execute",
                "dry run paydown"):
            self.assertEqual(
                parse_plain(text)["action"],
                "ledger_paydown_plan", text)
        self.assertEqual(
            parse_plain("run pay down stale proofs")["action"],
            "ledger_paydown_run")
        self.assertEqual(
            parse_plain("verify tool paydown_helper"),
            {"action": "run", "tool": "paydown_helper",
             "seed": 1})
        self.assertEqual(
            parse_plain("verify tool sweep_tool")["tool"],
            "sweep_tool")
        self.assertEqual(
            parse_plain("sweep registry proofs, do not run it")
            ["action"], "sweep")
        # "live" names the registry (live_sweep read), it
        # never executes by itself.
        self.assertEqual(
            parse_plain("live sweep registry proofs")["action"],
            "live_sweep")
        # Striker B3 residual: autocorrect/hyphenated and
        # modal negations must plan, never execute, for both
        # paydown and sweep. Curly apostrophe is U+2019.
        for text in (
                "don’t run paydown",
                "no-run paydown",
                "not to run paydown",
                "do-not run paydown",
                "do-not-run paydown",
                "don’t-run paydown",
                "cannot run paydown",
                "can't run paydown",
                "can’t run paydown",
                "won't run paydown",
                "shouldn't run paydown",
                "pay-down stale proofs, don’t execute"):
            self.assertEqual(
                parse_plain(text)["action"],
                "ledger_paydown_plan", text)
        for text in (
                "don’t run sweep",
                "no-run sweep",
                "not to run sweep",
                "do-not-run sweep",
                "don’t-run sweep",
                "cannot run sweep",
                "can’t run sweep",
                "won't run sweep",
                "shouldn't run sweep"):
            self.assertEqual(
                parse_plain(text)["action"], "sweep", text)
        # Hyphen normalization is not a blanket plan: an
        # affirmative hyphenated instruction still executes.
        self.assertEqual(
            parse_plain("run-paydown")["action"],
            "ledger_paydown_run")
        self.assertEqual(
            parse_plain("run sweep registry proofs")["action"],
            "sweep_run")
        # B3 x live_sweep: negated live sweep is the read,
        # never live_sweep_run; affirmative hyphenated runs.
        for text in ("don’t run live sweep",
                     "no-run live registry proof sweep",
                     "cannot execute live sweep"):
            self.assertEqual(
                parse_plain(text)["action"], "live_sweep", text)
        self.assertEqual(
            parse_plain("run-live-sweep")["action"],
            "live_sweep_run")

    def test_ledger_capacity_precheck_before_execution(self):
        from unittest import mock
        from nomorals.tools import verification_fabric as fabric
        calls = {"n": 0}

        def counting(word="", times=1, loud=False):
            calls["n"] += 1
            return _echo(word=word, times=times, loud=loud)

        registry = _registry()
        registry["echo_tool"] = _spec(fn=counting)
        book = self._debt_book()
        with mock.patch.object(fabric, "MAX_LEDGER_ENTRIES", 2):
            with self.assertRaises(ValueError) as caught:
                proof_paydown_run(
                    registry, book, max_age_s=3600, cap=4,
                    count=2, now="2026-01-03T00:00:00+00:00")
        self.assertIn("capacity pre-check", str(caught.exception))
        self.assertEqual(calls["n"], 0)
        self.assertEqual(len(book.entries()), 1)

    def test_plan_hash_binds_identity_and_expected_checked(self):
        registry = {"echo_tool": _spec(fn=_echo)}
        aged = ProofLedger()
        aged.append(
            tool="echo_tool",
            contract_hash=contract_hash(_spec()), seed=1,
            proof_level="fixture", outcome="passed",
            receipt_hash="a" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        changed = ProofLedger()
        changed.append(
            tool="echo_tool", contract_hash="d" * 64, seed=1,
            proof_level="fixture", outcome="passed",
            receipt_hash="a" * 64,
            recorded_at="2026-01-01T00:00:00+00:00")
        now = "2026-01-03T00:00:00+00:00"
        plan_age = proof_paydown_plan(
            registry, aged, max_age_s=3600, count=2, now=now)
        plan_chg = proof_paydown_plan(
            registry, changed, max_age_s=3600, count=2, now=now)
        self.assertNotEqual(plan_age["plan_hash"],
                            plan_chg["plan_hash"])
        self.assertNotEqual(
            plan_age["plan_hash"],
            proof_paydown_plan(registry, aged, max_age_s=3600,
                               count=2, seed=9, now=now)["plan_hash"])
        # A mismatched expected hash refuses before executing
        # or appending; the matching hash runs.
        with self.assertRaises(ValueError):
            proof_paydown_run(
                registry, aged, max_age_s=3600, count=2,
                expected_plan_hash="0" * 64, now=now)
        self.assertEqual(len(aged.entries()), 1)
        out = proof_paydown_run(
            registry, aged, max_age_s=3600, count=2,
            expected_plan_hash=plan_age["plan_hash"], now=now)
        self.assertEqual(out["paid_down_count"], 1)
        self.assertEqual(out["debt_after"], 0)

    def test_offset_past_debt_refuses_empty_batch_names_debt(self):
        book = self._debt_book()
        with self.assertRaises(ValueError):
            proof_paydown_plan(_registry(), book, cap=4,
                               offset=2048,
                               now="2026-01-03T00:00:00+00:00")
        out = proof_paydown_run(
            _registry(), book, max_age_s=3600, cap=4, offset=4,
            now="2026-01-03T00:00:00+00:00")
        self.assertEqual(out["executed_batch"], 0)
        self.assertEqual(out["debt_before"], 4)
        self.assertEqual(out["debt_after"], 4)
        self.assertEqual(out["remaining_debt_total"], 4)
        self.assertEqual(len(out["debt_beyond_batch"]), 4)
        self.assertEqual(book.summary()["entries"], 1)



class _LiveSpec:
    """Live-like ToolSpec: flat parameters, kind-derived
    annotations, per-action capability rungs."""

    def __init__(self, name, fn, **over):
        self.name = name
        self.fn = fn
        self.description = over.get("description", f"{name} tool.")
        self.capability = over.get("capability", "mem.read")
        self.parameters = over.get("parameters", {})
        self.confirm = over.get("confirm", False)
        self.kind = over.get("kind", "query")
        self.metadata = over.get("metadata", {})
        self.annotations = over.get("annotations", {})
        self.needs_brain = over.get("needs_brain", False)
        self.action_capabilities = over.get(
            "action_capabilities", {})
        self.deprecated = over.get("deprecated", False)
        self.replaced_by = over.get("replaced_by", "")
        self.version = over.get("version", "1")
        self.result_protocol = "dict_ok"
        self.output_schema = {}
        self.title = name
        if over.get("no_capability_for"):
            self.capability_for = None

    def resolved_annotations(self):
        merged = {"read_only": self.kind in ("query", "read"),
                  "destructive": False, "idempotent": True,
                  "open_world": False}
        merged.update(self.annotations)
        return merged

    def capability_for(self, kwargs):
        action = str((kwargs or {}).get("action") or "").lower()
        return self.action_capabilities.get(
            action, self.capability)


class _LiveRegistry:
    """Live-like registry: names()/get() public API, failed
    modules and needs-brain provenance reported."""

    def __init__(self, specs, ghost=()):
        self._specs = dict(specs)
        self._ghost = list(ghost)

    def names(self):
        return sorted(list(self._specs) + self._ghost)

    def get(self, name):
        return self._specs.get(name)

    def failed_modules(self):
        return [{"module": "nomorals.tools.broken_mod",
                 "error": "ImportError: nope"}]

    def incident_counts(self):
        return {"module_failed": 1}

    def call(self, name, actor=None, capabilities=None,
             **kwargs):
        # ToolRegistry.call seam: live execution dispatches
        # here, never calls the raw fn directly.
        spec = self._specs[name]
        return SimpleNamespace(ok=True, value=spec.fn(**kwargs))

    def needs_brain_provenance(self, name):
        spec = self._specs.get(name)
        if spec is not None and spec.needs_brain is not None:
            return ("declared", "declared at registration")
        return ("undeclared", "never declared, not yet derived")


def _live_registry(calls):
    def alpha(word="", times=1):
        calls.append(("alpha_echo", word))
        return {"ok": True, "text": " ".join([word] * times)}

    def delta(action="read"):
        calls.append(("delta_actions", action))
        return {"ok": True, "action": action}

    def never(name):
        def handler(**kwargs):
            calls.append((name, kwargs))
            return {"ok": True}
        return handler

    specs = {
        "alpha_echo": _LiveSpec(
            "alpha_echo", alpha,
            metadata={"verification": {"execute": True}},
            parameters={
                "word": {"type": "string", "maxLength": 16,
                         "required": True},
                "times": {"type": "integer", "minimum": 1,
                          "maximum": 3, "default": 1}}),
        "beta_writer": _LiveSpec(
            "beta_writer", never("beta_writer"),
            capability="fs.write", kind="write",
            annotations={"read_only": False}),
        "delta_actions": _LiveSpec(
            "delta_actions", delta, no_capability_for=True,
            parameters={"action": {
                "type": "string", "enum": ["read", "wipe"],
                "required": True}},
            action_capabilities={"read": "mem.read",
                                 "wipe": "fs.delete"}),
        "gamma_brain": _LiveSpec(
            "gamma_brain", never("gamma_brain"),
            needs_brain=None),
        "zeta_old": _LiveSpec(
            "zeta_old", never("zeta_old"), deprecated=True,
            replaced_by="alpha_echo"),
    }
    return _LiveRegistry(specs, ghost=["epsilon_ghost"])


class LiveRegistrySweepTests(unittest.TestCase):
    def test_injected_registry_fixture_never_live(self):
        calls = []
        book = ProofLedger()
        out = live_registry_sweep(
            _live_registry(calls), execute=True, seed=3, count=8,
            cap=16, ledger=book, append_ledger=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["provenance"], "injected_registry")
        rows = {r["tool"]: r for r in out["rows"]}
        self.assertEqual(rows["alpha_echo"]["outcome"], "passed")
        self.assertEqual(rows["alpha_echo"]["proof_level"],
                         "fixture")
        self.assertTrue(rows["alpha_echo"]["handler_resolved"])
        self.assertIn("alpha", rows["alpha_echo"]["handler"])
        # Declared non-read rung blocks the tool outright on
        # the fixed fabric (guard is defense-in-depth, never a
        # bypass): contract-only, unknown, wipe never armed.
        self.assertEqual(rows["delta_actions"]["outcome"],
                         "contract_only")
        self.assertEqual(rows["delta_actions"]["proof_level"],
                         "unknown")
        self.assertIn("fs.delete",
                      " ".join(rows["delta_actions"]["blockers"]))
        self.assertNotIn(("delta_actions", "wipe"), calls)
        self.assertNotIn(("delta_actions", "read"), calls)
        for name in ("beta_writer", "gamma_brain", "zeta_old",
                     "epsilon_ghost", "delta_actions"):
            self.assertEqual(rows[name]["proof_level"], "unknown",
                             name)
            self.assertFalse(rows[name]["executed"], name)
            self.assertTrue(rows[name]["blockers"], name)
        self.assertFalse(rows["epsilon_ghost"]
                         ["handler_resolved"])
        self.assertEqual(out["summary"]["registry_complete"],
                         False)
        self.assertEqual(out["registry"]["failed_modules"][0]
                         ["module"], "nomorals.tools.broken_mod")
        self.assertEqual(out["summary"]["unresolved"], 1)
        self.assertEqual(out["summary"]["ledger_appended"], 6)
        self.assertEqual(book.summary()["entries"], 6)
        latest = book.latest_per_tool()
        self.assertEqual(latest["alpha_echo"]["proof_level"],
                         "fixture")
        self.assertEqual(latest["beta_writer"]["proof_level"],
                         "unknown")
        self.assertEqual(
            len(out["registry"]["fingerprint_sha256"]), 64)
        self.assertEqual(len(out["live_sweep_receipt_sha256"]),
                         64)
        again = live_registry_sweep(_live_registry([]), cap=16)
        self.assertEqual(
            again["registry"]["fingerprint_sha256"],
            out["registry"]["fingerprint_sha256"])

    def test_live_surface_live_only_for_executed(self):
        from nomorals.tools import verification_fabric as fabric
        calls = []
        book = ProofLedger()
        with mock.patch.object(
                fabric, "_build_live_registry",
                return_value=_live_registry(calls)):
            out = verification_fabric(
                "live_sweep_run", cap=16, count=8, seed=3,
                ledger=book)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["provenance"], "live_registry")
        rows = {r["tool"]: r for r in out["rows"]}
        self.assertEqual(rows["alpha_echo"]["proof_level"],
                         "live")
        self.assertEqual(rows["delta_actions"]["proof_level"],
                         "unknown")
        for name in ("beta_writer", "gamma_brain", "zeta_old",
                     "epsilon_ghost", "delta_actions"):
            self.assertEqual(rows[name]["proof_level"], "unknown",
                             name)
        refused = verification_fabric(
            "live_sweep_run", specs=_registry(), ledger=book)
        self.assertFalse(refused["ok"])
        self.assertIn("never relabeled", refused["error"])
        self.assertEqual(
            parse_plain("live registry proof sweep cap 9"),
            {"action": "live_sweep", "seed": 1, "cap": 9})
        self.assertEqual(
            parse_plain(
                "run live registry proof sweep cap 9 offset 2 "
                "seed 7"),
            {"action": "live_sweep_run", "seed": 7, "cap": 9,
             "offset": 2})
        self.assertIn("live_sweep", fabric.READ_ACTIONS)
        self.assertIn("live_sweep_run", fabric.EXECUTE_ACTIONS)

    def test_bounds_paging_and_deadline(self):
        out = live_registry_sweep(
            _live_registry([]), cap=2, offset=1)
        self.assertEqual([r["tool"] for r in out["rows"]],
                         ["beta_writer", "delta_actions"])
        self.assertEqual(out["truncated"], 3)
        self.assertEqual(out["next_offset"], 3)
        self.assertEqual(out["executed"], 0)
        for kwargs in ({"cap": 0}, {"cap": 10_000},
                       {"offset": -1}, {"count": 10_000},
                       {"sweep_deadline_s": 0},
                       {"names": ["ghost_tool"]}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                live_registry_sweep(_live_registry([]), **kwargs)
        ticks = iter([0.0] + [100.0] * 20)
        out = live_registry_sweep(
            _live_registry([]), execute=True, cap=1,
            sweep_deadline_s=10,
            _monotonic=lambda: next(ticks))
        self.assertEqual(out["rows"][0]["outcome"],
                         "deadline_skipped")
        self.assertEqual(out["rows"][0]["proof_level"], "unknown")

    def test_ledger_append_option_and_read_sweep(self):
        calls = []
        book = ProofLedger()
        out = live_registry_sweep(
            _live_registry(calls), execute=True, cap=16, count=2,
            ledger=book, append_ledger=False)
        self.assertEqual(out["summary"]["ledger_appended"], 0)
        self.assertEqual(book.summary()["entries"], 0)
        with self.assertRaises(ValueError):
            live_registry_sweep(
                _live_registry([]), ledger=book,
                append_ledger=True)
        with self.assertRaises(ValueError):
            live_registry_sweep(
                _live_registry([]), execute=True,
                append_ledger=True)
        calls.clear()
        out = live_registry_sweep(_live_registry(calls), cap=16)
        self.assertEqual(out["executed"], 0)
        self.assertEqual(calls, [])
        self.assertEqual(out["by_proof_level"]["unknown"], 6)
        self.assertEqual(out["eligible_to_execute"], 1)

    def test_flat_required_resolved_annotations_and_rungs(self):
        registry = _live_registry([])
        resolved = resolve_registry(registry)
        alpha = resolved["specs"]["alpha_echo"]
        self.assertEqual(alpha["required"], ["word"])
        self.assertTrue(alpha["resolved_annotations"]["read_only"])
        cases = generate_cases(alpha, seed=5, count=6)["cases"]
        self.assertTrue(all("word" in case for case in cases))
        delta = resolved["specs"]["delta_actions"]
        unguarded = safety_class(delta)
        self.assertFalse(unguarded["safe_to_execute"])
        self.assertIn("fs.delete",
                      unguarded["strong_action_rungs"])
        # Guarded introspection never bypasses the blocker.
        guarded = safety_class(delta, guarded=True)
        self.assertFalse(guarded["safe_to_execute"])
        self.assertTrue(guarded["guarded"])
        self.assertEqual(normalize_spec(alpha)["required"],
                         ["word"])

    def test_all_cases_guarded_earns_no_proof(self):
        calls = []

        def wipe_only(action="wipe"):
            calls.append(action)
            return {"ok": True}

        class _DynamicSpec(_LiveSpec):
            def capability_for(self, kwargs):
                # Declared rungs read safe; the dynamic rung
                # for this case does not. The guard must veto.
                return "fs.delete"

        registry = _LiveRegistry({"wipe_tool": _DynamicSpec(
            "wipe_tool", wipe_only, parameters={"action": {
                "type": "string", "enum": ["wipe"],
                "required": True}},
            action_capabilities={"wipe": "mem.read"})})
        out = live_registry_sweep(
            registry, execute=True, cap=4, count=4)
        row = out["rows"][0]
        self.assertEqual(row["outcome"], "contract_only")
        self.assertFalse(row["executed"])
        self.assertEqual(row["proof_level"], "unknown")
        self.assertIn("fs.delete",
                      " ".join(row["execution_refused"]))
        self.assertEqual(calls, [])
        self.assertEqual(out["summary"]["executed"], 0)


class DashboardTests(unittest.TestCase):
    NOW = "2026-01-03T00:00:00+00:00"

    def _specs(self):
        return {
            "live_tool": _spec(
                name="live_tool", fn=_echo,
                metadata={"department": "proof",
                          "graph": {"surfaces": ["brain", "http"]}}),
            "fixture_tool": _spec(
                name="fixture_tool", fn=_echo,
                metadata={"department": "proof",
                          "verification": {"execute": True},
                          "graph": {"surfaces": ["brain"]}}),
            "contract_tool": _spec(name="contract_tool", fn=_echo),
            "blocked_tool": _spec(
                name="blocked_tool", capability="fs.write",
                fn=_echo),
            "stale_tool": _spec(name="stale_tool", fn=_echo),
            "missing_tool": _spec(name="missing_tool", fn=_echo),
        }

    def _book(self, specs):
        book = ProofLedger()
        for tool, level, chash, stamp in (
                ("live_tool", "live",
                 contract_hash(specs["live_tool"]),
                 "2026-01-02T00:00:00+00:00"),
                ("fixture_tool", "fixture",
                 contract_hash(specs["fixture_tool"]),
                 "2026-01-02T00:00:00+00:00"),
                ("contract_tool", "unknown",
                 contract_hash(specs["contract_tool"]),
                 "2026-01-02T00:00:00+00:00"),
                ("stale_tool", "live", "d" * 64,
                 "2026-01-02T00:00:00+00:00")):
            book.append(
                tool=tool, contract_hash=chash, seed=1,
                proof_level=level,
                outcome=("contract_only" if level == "unknown"
                         else "passed"),
                receipt_hash="a" * 64, recorded_at=stamp)
        return book

    def test_all_states_and_fixture_never_live(self):
        specs = self._specs()
        out = proof_coverage_dashboard(
            specs, ledger=self._book(specs), max_age_s=604_800,
            now=self.NOW)
        self.assertTrue(out["ok"], out)
        states = {r["tool"]: r["state"] for r in out["rows"]}
        self.assertEqual(states, {
            "live_tool": "live", "fixture_tool": "fixture",
            "contract_tool": "contract_only",
            "blocked_tool": "blocked", "stale_tool": "stale",
            "missing_tool": "missing"})
        self.assertEqual(out["denominator"]["tools"], 6)
        self.assertEqual(out["coverage"]["live"]["pct"], 16.67)
        self.assertEqual(out["coverage"]["fixture"]["pct"], 16.67)
        executed = out["coverage"]["executed_including_fixture"]
        self.assertEqual(executed["numerator"], 2)
        self.assertIn("not live coverage", executed["note"])
        stale = next(r for r in out["rows"]
                     if r["tool"] == "stale_tool")
        self.assertEqual(stale["stale_reasons"],
                         ["contract_hash_changed"])
        self.assertEqual(stale["proof_level"], "live")
        self.assertEqual(len(out["dashboard_receipt_sha256"]), 64)
        again = proof_coverage_dashboard(
            specs, ledger=self._book(specs), max_age_s=604_800,
            now=self.NOW)
        self.assertEqual(again["dashboard_receipt_sha256"],
                         out["dashboard_receipt_sha256"])
        self.assertEqual(again["snapshot"], out["snapshot"])

    def test_unknown_denominator_named_pct_null(self):
        specs = self._specs()
        out = proof_coverage_dashboard(
            None, ledger=self._book(specs), now=self.NOW)
        self.assertIsNone(out["denominator"]["tools"])
        self.assertIn("unknown", out["denominator"]["note"])
        for metric in out["coverage"].values():
            self.assertIsNone(metric["pct"])
            self.assertIsNone(metric["denominator"])
        # Evidence rows only; missing/blocked cannot be invented
        # without a registry denominator.
        self.assertEqual(out["counts_by_state"]["missing"], 0)
        self.assertEqual(out["counts_by_state"]["live"], 2)

    def test_partial_denominator_and_orphans_named(self):
        specs = self._specs()
        book = self._book(specs)
        book.append(tool="gone_tool", contract_hash="b" * 64,
                    seed=1, proof_level="live", outcome="passed",
                    receipt_hash="a" * 64,
                    recorded_at="2026-01-02T00:00:00+00:00")
        out = proof_coverage_dashboard(
            specs, ledger=book, now=self.NOW,
            failed_modules=[{"module": "nomorals.tools.broken",
                             "error": "ImportError: nope"}])
        self.assertFalse(out["denominator"]["complete"])
        self.assertTrue(
            out["denominator"]["unknown_beyond_resolved"])
        self.assertIn("resolved denominator only",
                      out["denominator"]["note"])
        self.assertEqual(out["not_in_denominator"], ["gone_tool"])
        self.assertEqual(out["denominator"]["tools"], 6)

    def test_breakdowns_department_capability_surface(self):
        specs = self._specs()
        out = proof_coverage_dashboard(
            specs, ledger=self._book(specs), now=self.NOW)
        dept = out["breakdowns"]["by_department"]
        self.assertEqual(dept["proof"]["total"], 2)
        self.assertEqual(dept["proof"]["by_state"]["live"], 1)
        self.assertEqual(dept["undeclared"]["total"], 4)
        cap = out["breakdowns"]["by_capability"]
        self.assertEqual(cap["fs.write"]["by_state"]["blocked"], 1)
        surface = out["breakdowns"]["by_surface"]
        self.assertEqual(surface["http"]["total"], 1)
        self.assertEqual(surface["brain"]["total"], 2)
        self.assertEqual(surface["undeclared"]["total"], 4)

    def test_trend_hash_bound_and_tamper_refused(self):
        specs = self._specs()
        first = proof_coverage_dashboard(
            specs, ledger=ProofLedger(), now=self.NOW)
        self.assertFalse(first["trend"]["available"])
        second = proof_coverage_dashboard(
            specs, ledger=self._book(specs), now=self.NOW,
            prior_snapshot=first["snapshot"])
        trend = second["trend"]
        self.assertTrue(trend["available"])
        self.assertEqual(trend["counts_delta"]["live"], 1)
        self.assertEqual(trend["improved_to_live"], 1)
        self.assertEqual(trend["live_pct_delta"], 16.67)
        self.assertFalse(trend["denominator_changed"])
        tampered = dict(first["snapshot"])
        tampered["counts_by_state"] = dict(
            tampered["counts_by_state"], live=99)
        with self.assertRaises(ValueError):
            proof_coverage_dashboard(
                specs, now=self.NOW, prior_snapshot=tampered)

    def test_debt_ordering_cap_and_caps_refuse(self):
        specs = self._specs()
        out = proof_coverage_dashboard(
            specs, ledger=self._book(specs), now=self.NOW, cap=3)
        queue = out["debt_queue"]
        self.assertEqual(queue["debt_total"], 5)
        self.assertEqual(
            [row["tool"] for row in queue["queue"]],
            ["stale_tool", "missing_tool", "blocked_tool"])
        self.assertEqual(queue["truncated"], 2)
        self.assertEqual(queue["next_offset"], 3)
        rest = proof_coverage_dashboard(
            specs, ledger=self._book(specs), now=self.NOW, cap=3,
            offset=3)
        self.assertEqual(
            [row["tool"] for row in rest["debt_queue"]["queue"]],
            ["contract_tool", "fixture_tool"])
        fixture_row = rest["debt_queue"]["queue"][1]
        self.assertEqual(fixture_row["primary_reason"],
                         "fixture_not_live")
        self.assertEqual(fixture_row["paydown_route"],
                         "upgrade_to_live")
        for kwargs in ({"cap": 0}, {"cap": 257},
                       {"offset": -1},
                       {"dashboard_format": "pdf"},
                       {"max_age_s": -1}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                proof_coverage_dashboard(specs, **kwargs)

    def test_rendering_escaped_deterministic(self):
        specs = self._specs()
        specs["evil|<script>"] = _spec(
            name="evil|<script>", fn=_echo,
            metadata={"department": "a|b<script>"})
        book = self._book(specs)
        for fmt, needle in (("markdown", "evil\\|\\<script\\>"),
                            ("html", "evil|&lt;script&gt;"),
                            ("ascii", "evil|<script>")):
            out = proof_coverage_dashboard(
                specs, ledger=book, now=self.NOW,
                dashboard_format=fmt)
            content = out["rendered"]["content"]
            self.assertIn(needle, content, fmt)
            self.assertIn("never counted live", content, fmt)
            again = proof_coverage_dashboard(
                specs, ledger=book, now=self.NOW,
                dashboard_format=fmt)
            self.assertEqual(again["rendered"]["content"],
                             content, fmt)
            self.assertEqual(
                again["rendered"]["sha256"],
                out["rendered"]["sha256"], fmt)
        html_out = proof_coverage_dashboard(
            specs, ledger=book, now=self.NOW,
            dashboard_format="html")["rendered"]["content"]
        self.assertNotIn("<script>", html_out)

    def test_sweep_evidence_and_live_claim_guard(self):
        specs = self._specs()
        sweep = sweep_registry(
            {"fixture_tool": specs["fixture_tool"]}, execute=True,
            count=2)
        out = proof_coverage_dashboard(
            specs, sweep=sweep, now=self.NOW)
        states = {r["tool"]: r["state"] for r in out["rows"]}
        self.assertEqual(states["fixture_tool"], "fixture")
        self.assertEqual(out["evidence"]["sweep"]["rows"], 1)
        forged = {"provenance": "injected_registry", "rows": [{
            "tool": "fixture_tool", "outcome": "passed",
            "executed": True, "proof_level": "live",
            "contract_hash": contract_hash(
                specs["fixture_tool"])}]}
        with self.assertRaises(ValueError):
            proof_coverage_dashboard(specs, sweep=forged,
                                     now=self.NOW)
        unprovenanced = {"rows": [dict(forged["rows"][0])]}
        with self.assertRaises(ValueError):
            proof_coverage_dashboard(
                specs, sweep=unprovenanced, now=self.NOW)
        exported = self._book(specs).export()
        out = proof_coverage_dashboard(
            specs, ledger=exported, now=self.NOW)
        self.assertEqual(out["counts_by_state"]["live"], 1)
        exported["entries"][0]["outcome"] = "findings"
        with self.assertRaises(ValueError):
            proof_coverage_dashboard(
                specs, ledger=exported, now=self.NOW)

    def test_age_stale_and_surface_plain_words(self):
        from nomorals.tools.verification_fabric import READ_ACTIONS
        specs = self._specs()
        out = proof_coverage_dashboard(
            specs, ledger=self._book(specs), max_age_s=3600,
            now=self.NOW)
        states = {r["tool"]: r["state"] for r in out["rows"]}
        self.assertEqual(states["live_tool"], "stale")
        self.assertEqual(
            parse_plain("proof coverage dashboard markdown cap 9"),
            {"action": "dashboard", "seed": 1,
             "dashboard_format": "markdown", "cap": 9})
        self.assertEqual(
            parse_plain("run proof dashboard html")["action"],
            "dashboard")
        # B3 normalization: hyphenated/curly forms still read.
        self.assertEqual(
            parse_plain("proof-coverage dashboard")["action"],
            "dashboard")
        self.assertEqual(
            parse_plain("don’t run dashboard")["action"],
            "dashboard")
        self.assertIn("dashboard", READ_ACTIONS)
        book = self._book(specs)
        surface = verification_fabric(
            "ask", text="proof coverage dashboard ascii",
            specs=specs, ledger=book, now=self.NOW)
        self.assertTrue(surface["ok"], surface)
        self.assertEqual(surface["rendered"]["format"], "ascii")
        self.assertEqual(book.summary()["entries"], 4)
        status = verification_fabric("status")
        self.assertIn("dashboard", status["actions"])
        self.assertIn("dashboard", status["read_actions"])

    def test_live_surface_dashboard_denominator(self):
        from nomorals.tools import verification_fabric as fabric
        calls = []
        book = ProofLedger()
        with mock.patch.object(
                fabric, "_build_live_registry",
                return_value=_live_registry(calls)):
            out = verification_fabric(
                "dashboard", ledger=book, now=self.NOW,
                dashboard_format="markdown")
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls, [])
        self.assertEqual(out["denominator"]["tools"], 6)
        self.assertEqual(out["denominator"]["source"],
                         "live_registry_resolution")
        self.assertFalse(out["denominator"]["complete"])
        self.assertEqual(
            out["denominator"]["failed_modules"][0]["module"],
            "nomorals.tools.broken_mod")
        states = {r["tool"]: r["state"] for r in out["rows"]}
        self.assertEqual(states["alpha_echo"], "missing")
        self.assertEqual(states["epsilon_ghost"], "blocked")
        self.assertEqual(states["beta_writer"], "blocked")
        self.assertEqual(out["coverage"]["live"]["pct"], 0.0)
        self.assertIn("resolved denominator only",
                      out["rendered"]["content"]
                      .replace("\\n", " ")
                      + out["denominator"]["note"])

class AlertTests(unittest.TestCase):
    NOW = "2026-01-03T00:00:00+00:00"

    def _snap(self, states, denom="auto", fingerprint=None):
        from nomorals.tools import verification_fabric as fabric
        counts = {state: 0 for state in fabric.PROOF_STATES}
        for value in states.values():
            counts[value] += 1
        denominator = {
            "tools": len(states) if denom == "auto" else denom,
            "source": "injected_specs", "complete": None,
            "fingerprint_sha256": fingerprint,
        }
        rows = [{"tool": tool, "state": state}
                for tool, state in states.items()]
        return fabric._dashboard_snapshot(
            denominator, counts, rows)

    def _pair(self):
        prior = self._snap({
            "t1": "live", "t2": "live", "t3": "fixture",
            "t4": "missing"})
        current = self._snap({
            "t1": "stale", "t2": "fixture", "t3": "fixture",
            "t4": "missing", "t5": "missing"})
        return prior, current

    def test_all_rules_fire_with_evidence_and_arithmetic(self):
        prior, current = self._pair()
        out = proof_trend_alerts(
            [prior, current], tool_ages={"t1": 999_999},
            now=self.NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery"],
                         "digest_only_no_external_send")
        rules = {a["rule"]: a for a in out["alerts"]}
        self.assertEqual(set(rules), {
            "coverage_regression_live_down",
            "coverage_regression_stale_up",
            "coverage_regression_missing_up",
            "denominator_changed", "fixture_inflation",
            "debt_queue_growth", "stale_age_breach"})
        live = rules["coverage_regression_live_down"]
        self.assertEqual(live["severity"], "critical")
        self.assertEqual(live["tools"], ["t1", "t2"])
        arith = live["delta_arithmetic"]
        self.assertEqual(
            (arith["prior"], arith["current"], arith["delta"]),
            (2, 0, -2))
        self.assertEqual(
            arith["delta"], arith["current"] - arith["prior"])
        self.assertEqual(
            live["evidence"]["prior_snapshot_sha256"],
            prior["snapshot_sha256"])
        self.assertEqual(
            live["evidence"]["current_snapshot_sha256"],
            current["snapshot_sha256"])
        self.assertEqual(len(live["evidence_sha256"]), 64)
        self.assertEqual(len(live["dedupe_key"]), 64)
        fixture = rules["fixture_inflation"]
        self.assertEqual(fixture["severity"], "high")
        self.assertEqual(
            fixture["delta_arithmetic"]["live_delta"], -2)
        self.assertIn("not live coverage", fixture["summary"])
        denom = rules["denominator_changed"]
        self.assertEqual(denom["denominator"]["delta"], 1)
        self.assertEqual(
            denom["delta_arithmetic"]["tools_added"], ["t5"])
        debt = rules["debt_queue_growth"]["delta_arithmetic"]
        self.assertEqual((debt["prior"], debt["current"]), (2, 5))
        stale_age = rules["stale_age_breach"]
        self.assertEqual(stale_age["tools"], ["t1"])
        self.assertEqual(
            stale_age["delta_arithmetic"]["ages_s"],
            {"t1": 999_999})
        self.assertIn("never proof", out["plain_summary"])
        self.assertIn("no external send", out["honesty"])
        again = proof_trend_alerts(
            [prior, current], tool_ages={"t1": 999_999},
            now=self.NOW)
        self.assertEqual(again["digest_receipt_sha256"],
                         out["digest_receipt_sha256"])

    def test_strict_threshold_boundary(self):
        prior, current = self._pair()
        # Live fell by exactly 2: threshold 2 must not fire
        # (strict greater-than), threshold 1 must.
        at = proof_trend_alerts(
            [prior, current], thresholds={"live_drop": 2},
            now=self.NOW)
        self.assertNotIn(
            "coverage_regression_live_down",
            {a["rule"] for a in at["alerts"]})
        beyond = proof_trend_alerts(
            [prior, current], thresholds={"live_drop": 1},
            now=self.NOW)
        self.assertIn(
            "coverage_regression_live_down",
            {a["rule"] for a in beyond["alerts"]})
        self.assertIn("strict", beyond["threshold_semantics"])
        with self.assertRaises(ValueError):
            proof_trend_alerts(
                [prior, current],
                thresholds={"live_dropp": 1}, now=self.NOW)
        with self.assertRaises(ValueError):
            proof_trend_alerts(
                [prior, current],
                thresholds={"live_drop": -1}, now=self.NOW)

    def test_no_regression_no_alerts_and_fixture_with_live_up(self):
        prior = self._snap({"t1": "fixture", "t2": "missing"})
        current = self._snap({"t1": "live", "t2": "fixture"})
        out = proof_trend_alerts([prior, current], now=self.NOW)
        self.assertEqual(out["alerts_total"], 0)
        self.assertIn("No proof trend alerts",
                      out["plain_summary"])
        # Fixture up with live also up is not inflation.
        prior = self._snap({"t1": "missing", "t2": "missing"})
        current = self._snap({"t1": "live", "t2": "fixture"})
        out = proof_trend_alerts([prior, current], now=self.NOW)
        self.assertNotIn("fixture_inflation",
                         {a["rule"] for a in out["alerts"]})

    def test_denominator_unknown_pct_null_never_rebaselined(self):
        prior = self._snap({"t1": "live", "t2": "missing"})
        current = self._snap({"t1": "live"}, denom=None)
        out = proof_trend_alerts([prior, current], now=self.NOW)
        rules = {a["rule"]: a for a in out["alerts"]}
        self.assertIn("denominator_unknown", rules)
        changed = rules["denominator_changed"]
        self.assertEqual(changed["severity"], "critical")
        self.assertIsNone(changed["denominator"]["delta"])
        self.assertIsNone(
            changed["denominator"]["current_live_pct"])
        self.assertIsNone(out["coverage"]["live"]["pct"])
        self.assertIsNone(out["coverage"]["live"]["denominator"])
        self.assertIn("never silently rebaselined",
                      changed["denominator"]["note"])

    def test_dedupe_occurrences_and_tamper_refused(self):
        prior, current = self._pair()
        out = proof_trend_alerts(
            [prior, current, prior, current], now=self.NOW)
        live = next(a for a in out["alerts"] if a["rule"]
                    == "coverage_regression_live_down")
        self.assertEqual(live["occurrences"], 2)
        self.assertEqual(live["pair_indices"], [1, 3])
        keys = [a["dedupe_key"] for a in out["alerts"]]
        self.assertEqual(len(keys), len(set(keys)))
        tampered = dict(current)
        tampered["counts_by_state"] = dict(
            current["counts_by_state"], live=99)
        with self.assertRaises(ValueError):
            proof_trend_alerts([prior, tampered], now=self.NOW)
        with self.assertRaises(ValueError):
            proof_trend_alerts([], now=self.NOW)

    def test_ack_chain_expiry_and_history_retained(self):
        prior, current = self._pair()
        out = proof_trend_alerts([prior, current], now=self.NOW)
        target = out["alerts"][0]
        ack = acknowledge_proof_alert(
            target, actor="anu", reason="seen, paydown queued",
            expires_at="2026-01-10T00:00:00+00:00",
            now=self.NOW)
        self.assertEqual(ack["receipt"]["seq"], 1)
        self.assertEqual(ack["receipt"]["prev_receipt_sha256"],
                         "genesis")
        self.assertIn("not a fix", ack["honesty"])
        marked = proof_trend_alerts(
            [prior, current],
            acknowledgements=ack["acknowledgements"],
            now=self.NOW)
        # Acked alert stays listed; total is unchanged.
        self.assertEqual(marked["alerts_total"],
                         out["alerts_total"])
        first = marked["alerts"][0]
        self.assertEqual(first["status"], "acknowledged")
        self.assertEqual(
            first["acknowledgement"]["actor"], "anu")
        self.assertEqual(marked["acknowledgements"]["receipts"],
                         1)
        expired = proof_trend_alerts(
            [prior, current],
            acknowledgements=ack["acknowledgements"],
            now="2026-01-11T00:00:00+00:00")
        self.assertEqual(expired["alerts"][0]["status"],
                         "active")
        self.assertEqual(
            expired["alerts"][0]["acknowledgement"]["status"],
            "ack_expired")
        second = acknowledge_proof_alert(
            target, actor="merlin", reason="re-ack",
            expires_at="2026-01-20T00:00:00+00:00",
            acknowledgements=ack["acknowledgements"],
            now="2026-01-11T00:00:00+00:00")
        self.assertEqual(second["receipt"]["seq"], 2)
        self.assertEqual(
            second["receipt"]["prev_receipt_sha256"],
            ack["receipt"]["receipt_sha256"])
        forged = [dict(ack["acknowledgements"][0],
                       actor="mallory")]
        with self.assertRaises(ValueError):
            proof_trend_alerts(
                [prior, current], acknowledgements=forged,
                now=self.NOW)
        with self.assertRaises(ValueError):
            acknowledge_proof_alert(
                target, actor="",
                expires_at="2026-01-10T00:00:00+00:00",
                now=self.NOW)
        with self.assertRaises(ValueError):
            acknowledge_proof_alert(
                target, actor="anu",
                expires_at="2026-01-01T00:00:00+00:00",
                now=self.NOW)

    def test_suppression_quiet_period_receipted_retained(self):
        prior, current = self._pair()
        window = {
            "rule": "debt_queue_growth", "actor": "anu",
            "reason": "planned registry import",
            "starts_at": "2026-01-02T00:00:00+00:00",
            "ends_at": "2026-01-04T00:00:00+00:00"}
        out = proof_trend_alerts(
            [prior, current], suppressions=[window], now=self.NOW)
        debt = next(a for a in out["alerts"] if a["rule"]
                    == "debt_queue_growth")
        self.assertEqual(debt["status"], "suppressed")
        self.assertEqual(
            len(debt["suppression"]["windows"][0][
                "suppression_receipt_sha256"]), 64)
        self.assertTrue(out["suppressions"][0]["active_now"])
        self.assertEqual(out["alerts_by_status"]["suppressed"],
                         1)
        later = proof_trend_alerts(
            [prior, current], suppressions=[window],
            now="2026-01-05T00:00:00+00:00")
        debt = next(a for a in later["alerts"] if a["rule"]
                    == "debt_queue_growth")
        self.assertEqual(debt["status"], "active")
        self.assertFalse(later["suppressions"][0]["active_now"])
        for bad in (dict(window, rule="nope"),
                    dict(window, actor=""),
                    dict(window,
                         ends_at="2026-01-01T00:00:00+00:00")):
            with self.assertRaises(ValueError):
                proof_trend_alerts(
                    [prior, current], suppressions=[bad],
                    now=self.NOW)

    def test_rendering_escaped_deterministic_digest_only(self):
        prior = self._snap({"evil|<script>": "live",
                            "t2": "live"})
        current = self._snap({"evil|<script>": "stale",
                              "t2": "live"})
        for fmt, needle in (("markdown", "digest only"),
                            ("html", "digest only"),
                            ("ascii", "digest only")):
            out = proof_trend_alerts(
                [prior, current], now=self.NOW,
                tool_ages={"evil|<script>": 999_999},
                alert_format=fmt)
            content = out["rendered"]["content"]
            self.assertIn(needle, content, fmt)
            self.assertIn("never counted live", content, fmt)
            again = proof_trend_alerts(
                [prior, current], now=self.NOW,
                tool_ages={"evil|<script>": 999_999},
                alert_format=fmt)
            self.assertEqual(again["rendered"]["content"],
                             content, fmt)
        html_out = proof_trend_alerts(
            [prior, current], now=self.NOW,
            tool_ages={"evil|<script>": 999_999},
            alert_format="html")["rendered"]["content"]
        self.assertNotIn("<script>", html_out)
        self.assertIn("evil|&lt;script&gt;", html_out)
        md_out = proof_trend_alerts(
            [prior, current], now=self.NOW,
            tool_ages={"evil|<script>": 999_999},
            alert_format="markdown")["rendered"]["content"]
        self.assertIn("evil\\|\\<script\\>", md_out)

    def test_caps_refuse_named_and_paging(self):
        prior, current = self._pair()
        with self.assertRaises(ValueError):
            proof_trend_alerts([prior] * 65, now=self.NOW)
        for kwargs in ({"cap": 0}, {"cap": 257},
                       {"offset": -1},
                       {"alert_format": "pdf"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                proof_trend_alerts([prior, current],
                                   now=self.NOW, **kwargs)
        with self.assertRaises(ValueError):
            proof_trend_alerts(
                [prior, current], now=self.NOW,
                suppressions=[{"rule": "*", "actor": "a",
                               "starts_at": self.NOW,
                               "ends_at":
                               "2026-01-04T00:00:00+00:00"}] * 129)
        page = proof_trend_alerts(
            [prior, current], now=self.NOW, cap=2)
        self.assertEqual(page["selected"], 2)
        self.assertEqual(page["next_offset"], 2)
        self.assertEqual(
            page["truncated"], page["alerts_total"] - 2)
        rest = proof_trend_alerts(
            [prior, current], now=self.NOW, cap=2, offset=2)
        self.assertNotEqual(
            rest["alerts"][0]["dedupe_key"],
            page["alerts"][0]["dedupe_key"])

    def test_single_snapshot_trend_named_unavailable(self):
        current = self._snap({"t1": "stale", "t2": "live"})
        out = proof_trend_alerts(
            [current], tool_ages={"t1": 999_999, "t2": 999_999},
            now=self.NOW)
        self.assertFalse(out["trend_available"])
        self.assertIn("one snapshot", out["trend_note"])
        # Stale-age still runs; a live tool never breaches.
        self.assertEqual(
            [a["rule"] for a in out["alerts"]],
            ["stale_age_breach"])
        self.assertEqual(out["alerts"][0]["tools"], ["t1"])

    def test_surface_plain_words_and_ack_post_only(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS)
        self.assertIn("alerts", READ_ACTIONS)
        self.assertIn("alert_ack", EXECUTE_ACTIONS)
        self.assertEqual(
            parse_plain("proof trend alerts markdown cap 9"),
            {"action": "alerts", "seed": 1,
             "alert_format": "markdown", "cap": 9})
        self.assertEqual(
            parse_plain("run proof alerts html")["action"],
            "alerts")
        # B3 normalization: hyphenated/curly forms still read,
        # never alert_ack.
        self.assertEqual(
            parse_plain("proof-trend alerts")["action"],
            "alerts")
        self.assertEqual(
            parse_plain("don’t run proof alerts")["action"],
            "alerts")
        specs = DashboardTests()._specs()
        book = DashboardTests()._book(specs)
        prior = proof_coverage_dashboard(
            specs, ledger=ProofLedger(),
            now=DashboardTests.NOW)["snapshot"]
        out = verification_fabric(
            "alerts", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            alert_format="ascii")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["snapshot_count"], 2)
        self.assertEqual(out["rendered"]["format"], "ascii")
        self.assertEqual(book.summary()["entries"], 4)
        status = verification_fabric("status")
        self.assertIn("alerts", status["actions"])
        self.assertIn("alert_ack",
                      status["execute_actions_post_only"])
        self.assertIn("coverage_regression_live_down",
                      status["bounds"]["alert_rules"])

    def test_surface_ack_flow_and_unknown_alert(self):
        specs = DashboardTests()._specs()
        book = DashboardTests()._book(specs)
        # Prior had every tool live, so current regresses.
        prior = self._snap(
            {name: "live" for name in specs})
        digest = verification_fabric(
            "alerts", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW)
        self.assertTrue(digest["ok"], digest)
        self.assertGreater(digest["alerts_total"], 0)
        target = digest["alerts"][0]
        ack = verification_fabric(
            "alert_ack", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            alert_dedupe_key=target["dedupe_key"],
            actor="anu", reason="seen",
            expires_at="2026-01-10T00:00:00+00:00")
        self.assertTrue(ack["ok"], ack)
        self.assertEqual(ack["receipt"]["actor"], "anu")
        marked = verification_fabric(
            "alerts", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            acknowledgements=ack["acknowledgements"])
        first = next(a for a in marked["alerts"]
                     if a["dedupe_key"]
                     == target["dedupe_key"])
        self.assertEqual(first["status"], "acknowledged")
        unknown = verification_fabric(
            "alert_ack", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            alert_dedupe_key="0" * 64, actor="anu",
            expires_at="2026-01-10T00:00:00+00:00")
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error_kind"], "unknown_alert")



class AlertDeliveryTests(unittest.TestCase):
    NOW = "2026-01-03T00:00:00+00:00"

    def _digest(self, **kwargs):
        prior, current = AlertTests()._pair()
        return proof_trend_alerts(
            [prior, current], now=self.NOW, **kwargs)

    def _policy(self, **over):
        policy = {
            "channels": [
                {"channel_id": "team", "kind": "team_chat",
                 "target_ref": "team-room-ref",
                 "severities": ["critical", "high",
                                "medium", "low"]},
                {"channel_id": "oncall",
                 "kind": "incident_queue",
                 "target_ref": "oncall-ref",
                 "severities": ["critical"]},
            ],
            "escalation_tiers": [
                {"level": 1, "after_s": 3600,
                 "channel_ids": ["oncall"],
                 "severities": ["critical", "high"]},
                {"level": 2, "after_s": 86400,
                 "channel_ids": ["team", "oncall"],
                 "severities": ["critical"]},
            ],
        }
        policy.update(over)
        return policy

    def test_plan_envelopes_allowlisted_no_send(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        digest = self._digest()
        plan = plan_alert_delivery(
            digest, self._policy(), now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        channels = {e["channel_id"]
                    for e in plan["envelopes"]}
        self.assertEqual(channels, {"team", "oncall"})
        for envelope in plan["envelopes"]:
            self.assertEqual(
                len(envelope["envelope_sha256"]), 64)
            self.assertEqual(
                len(envelope["target_ref_sha256"]), 64)
            self.assertTrue(envelope["ack_is_not_fixed"])
        # Receipt-facing plan channels never carry the target.
        for channel in plan["channels"]:
            self.assertNotIn("target_ref", channel)
        self.assertIn("nothing has been sent",
                      plan["plain_summary"])

    def test_policy_refusals_never_widen(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        digest = self._digest()
        bad_policies = [
            {"channels": []},
            {"channels": [{"channel_id": "x", "kind": "sms",
                           "target_ref": "r"}]},
            {"channels": [{"channel_id": "Bad Id",
                           "kind": "email",
                           "target_ref": "r"}]},
            {"channels": [{"channel_id": "x",
                           "kind": "email",
                           "target_ref": ""}]},
            dict(self._policy(), typo_key=True),
            self._policy(escalation_tiers=[
                {"level": 2, "after_s": 1,
                 "channel_ids": ["team"]}]),
            self._policy(escalation_tiers=[
                {"level": 1, "after_s": 10,
                 "channel_ids": ["nowhere"]}]),
            self._policy(escalation_tiers=[
                {"level": 1, "after_s": 10,
                 "channel_ids": ["team"]},
                {"level": 2, "after_s": 10,
                 "channel_ids": ["team"]}]),
            self._policy(min_severity="urgent"),
        ]
        for policy in bad_policies:
            with self.assertRaises(ValueError, msg=str(policy)):
                plan_alert_delivery(digest, policy,
                                    now=self.NOW)

    def test_tampered_or_truncated_digest_refused(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        digest = self._digest()
        tampered = dict(digest, alerts_total=999)
        with self.assertRaises(ValueError):
            plan_alert_delivery(tampered, self._policy(),
                                now=self.NOW)
        prior, current = AlertTests()._pair()
        page = proof_trend_alerts(
            [prior, current], now=self.NOW, cap=1)
        self.assertGreater(page["truncated"], 0)
        with self.assertRaises(ValueError):
            plan_alert_delivery(page, self._policy(),
                                now=self.NOW)
        forged = dict(digest)
        forged["alerts"] = [dict(a, severity="low")
                            if a["severity"] == "critical"
                            else a for a in digest["alerts"]]
        with self.assertRaises(ValueError):
            plan_alert_delivery(forged, self._policy(),
                                now=self.NOW)

    def test_ack_pauses_delivery_not_fixed_suppressed_quiet(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        prior, current = AlertTests()._pair()
        digest = proof_trend_alerts(
            [prior, current], now=self.NOW)
        target = digest["alerts"][0]
        ack = acknowledge_proof_alert(
            target, actor="anu", reason="seen",
            expires_at="2026-01-10T00:00:00+00:00",
            now=self.NOW)
        marked = proof_trend_alerts(
            [prior, current],
            acknowledgements=ack["acknowledgements"],
            suppressions=[{
                "rule": "debt_queue_growth", "actor": "anu",
                "reason": "import",
                "starts_at": "2026-01-02T00:00:00+00:00",
                "ends_at": "2026-01-04T00:00:00+00:00"}],
            now=self.NOW)
        plan = plan_alert_delivery(
            marked, self._policy(), now=self.NOW)
        decisions = {d["dedupe_key"]: d
                     for d in plan["decisions"]}
        self.assertEqual(
            decisions[target["dedupe_key"]]["decision"],
            "paused_acknowledged_not_fixed")
        debt = next(a for a in marked["alerts"]
                    if a["rule"] == "debt_queue_growth")
        self.assertEqual(
            decisions[debt["dedupe_key"]]["decision"],
            "quiet_suppressed")
        delivered_keys = {e["alert_dedupe_key"]
                          for e in plan["envelopes"]}
        self.assertNotIn(target["dedupe_key"], delivered_keys)
        self.assertNotIn(debt["dedupe_key"], delivered_keys)
        # After ack expiry the alert is active and deliverable.
        expired = proof_trend_alerts(
            [prior, current],
            acknowledgements=ack["acknowledgements"],
            now="2026-01-11T00:00:00+00:00")
        plan2 = plan_alert_delivery(
            expired, self._policy(),
            now="2026-01-11T00:00:00+00:00")
        self.assertIn(target["dedupe_key"],
                      {e["alert_dedupe_key"]
                       for e in plan2["envelopes"]})

    def test_escalation_age_tiers_unacked_critical(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        digest = self._digest()
        critical = next(a for a in digest["alerts"]
                        if a["severity"] == "critical")
        first_seen = {
            critical["dedupe_key"]:
                "2026-01-01T00:00:00+00:00"}
        plan = plan_alert_delivery(
            digest, self._policy(),
            alert_first_seen=first_seen, now=self.NOW)
        decision = next(
            d for d in plan["decisions"]
            if d["dedupe_key"] == critical["dedupe_key"])
        # 2 days old: highest due tier is level 2.
        self.assertEqual(decision["escalation_level"], 2)
        self.assertEqual(decision["age_s"], 172800)
        self.assertGreaterEqual(plan["escalated_alerts"], 1)
        levels = {e["escalation_level"]
                  for e in plan["envelopes"]
                  if e["alert_dedupe_key"]
                  == critical["dedupe_key"]}
        self.assertEqual(levels, {2})
        # Unknown age escalates nothing and is named.
        plan2 = plan_alert_delivery(
            digest, self._policy(), now=self.NOW)
        decision2 = next(
            d for d in plan2["decisions"]
            if d["dedupe_key"] == critical["dedupe_key"])
        self.assertEqual(decision2["escalation_level"], 0)
        self.assertTrue(decision2["age_unknown"])
        with self.assertRaises(ValueError):
            plan_alert_delivery(
                digest, self._policy(),
                alert_first_seen={
                    critical["dedupe_key"]:
                        "2027-01-01T00:00:00+00:00"},
                now=self.NOW)

    def test_min_severity_and_disabled_channel(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery)
        digest = self._digest()
        policy = self._policy(min_severity="critical")
        policy["channels"][0]["enabled"] = False
        plan = plan_alert_delivery(digest, policy,
                                   now=self.NOW)
        self.assertTrue(plan["envelopes"])
        self.assertEqual(
            {e["channel_id"] for e in plan["envelopes"]},
            {"oncall"})
        self.assertTrue(all(
            e["severity"] == "critical"
            for e in plan["envelopes"]))
        below = [d for d in plan["decisions"]
                 if d["decision"] == "below_min_severity"]
        self.assertTrue(below)

    def test_delivery_requires_strict_authorization(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest)
        digest = self._digest()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "delivered",
                    "evidence_label": "live"}

        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                deliver_alert_digest(
                    digest, self._policy(), authorized=bad,
                    external_authorized=True, sender=sender,
                    now=self.NOW)
            with self.assertRaises(ValueError):
                deliver_alert_digest(
                    digest, self._policy(), authorized=True,
                    external_authorized=bad, sender=sender,
                    now=self.NOW)
        blocked = deliver_alert_digest(
            digest, self._policy(), authorized=False,
            external_authorized=True, sender=sender,
            now=self.NOW)
        self.assertEqual(calls, [])
        self.assertEqual(blocked["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        blocked2 = deliver_alert_digest(
            digest, self._policy(), authorized=True,
            external_authorized=False, sender=sender,
            now=self.NOW)
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in blocked2["outcomes"]))

    def test_no_sender_rung_down_never_claimed_sent(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest, verify_alert_delivery_chain)
        report = deliver_alert_digest(
            self._digest(), self._policy(), authorized=True,
            external_authorized=True, sender=None,
            now=self.NOW)
        self.assertEqual(report["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        self.assertIn("nothing was sent",
                      report["outcomes"][0]["detail"])
        chain = verify_alert_delivery_chain(report["receipts"])
        self.assertTrue(chain["valid"], chain)
        self.assertEqual(chain["chain_head_sha256"],
                         report["chain_head_sha256"])

    def test_fixture_sender_never_live_live_sender_claimed(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest)
        digest = self._digest()
        fixture = deliver_alert_digest(
            digest, self._policy(), authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"},
            now=self.NOW)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertIn("fixture delivery is not live",
                      fixture["outcomes"][0]["detail"])
        live = deliver_alert_digest(
            digest, self._policy(), authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "live",
                              "provider_ref": "live-1"},
            now=self.NOW)
        self.assertGreater(live["live_deliveries"], 0)
        self.assertEqual(
            live["delivery"],
            "delivered_live_via_injected_sender")
        for receipt in live["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["live"])

    def test_sender_failure_exception_invalid_named(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest)
        digest = self._digest()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "live",
                        "detail": "rejected"}, "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: {"status": "ok",
                        "evidence_label": "live"},
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = deliver_alert_digest(
                digest, self._policy(), authorized=True,
                external_authorized=True, sender=sender,
                now=self.NOW)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), expected)
            self.assertEqual(report["live_deliveries"], 0)

    def test_duplicate_delivered_never_resent_chain_tamper(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest, verify_alert_delivery_chain)
        digest = self._digest()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = deliver_alert_digest(
            digest, self._policy(), authorized=True,
            external_authorized=True, sender=sender,
            now=self.NOW)
        sent = len(calls)
        self.assertGreater(sent, 0)
        second = deliver_alert_digest(
            digest, self._policy(), authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"], now=self.NOW)
        self.assertEqual(len(calls), sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        self.assertTrue(verify_alert_delivery_chain(
            second["receipts"])["valid"])
        forged = [dict(r) for r in second["receipts"]]
        forged[0] = dict(forged[0], status="delivered_live",
                         channel_id="mallory")
        self.assertFalse(verify_alert_delivery_chain(
            forged)["valid"])
        with self.assertRaises(ValueError):
            deliver_alert_digest(
                digest, self._policy(), authorized=True,
                external_authorized=True, sender=sender,
                prior_receipts=forged, now=self.NOW)

    def test_surface_plan_deliver_plain_words_post_only(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS)
        self.assertIn("alert_delivery_plan", READ_ACTIONS)
        self.assertIn("alert_deliver", EXECUTE_ACTIONS)
        self.assertEqual(
            parse_plain("proof alert delivery plan")["action"],
            "alert_delivery_plan")
        self.assertEqual(
            parse_plain("run proof alert delivery")["action"],
            "alert_delivery_plan")
        # B3 normalization x delivery: hyphenated/curly/modal
        # negations still plan only, never alert_deliver.
        for text in ("proof-alert delivery plan",
                     "don’t run proof alert delivery",
                     "no-run proof alert delivery",
                     "cannot execute proof alert delivery"):
            self.assertEqual(
                parse_plain(text)["action"],
                "alert_delivery_plan", text)
        specs = DashboardTests()._specs()
        book = DashboardTests()._book(specs)
        prior = AlertTests()._snap(
            {name: "live" for name in specs})
        no_policy = verification_fabric(
            "alert_delivery_plan", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW)
        self.assertFalse(no_policy["ok"])
        self.assertIn("allowlist", no_policy["error"])
        plan = verification_fabric(
            "alert_delivery_plan", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            delivery_policy=self._policy())
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        # No sender on the surface: deliver rung-downs honestly.
        report = verification_fabric(
            "alert_deliver", specs=specs, ledger=book,
            snapshots=[prior], now=DashboardTests.NOW,
            delivery_policy=self._policy(), authorized=True,
            external_authorized=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        # Carry adaptations: delivery plan/deliver are POST-only
        # at the method gate in every casing, plain words never
        # send, and an explicit tool request wins over alert
        # keywords.
        from nomorals.tools.verification_fabric import (
            method_gate, resolve_action)
        for gate_action in ("alert_delivery_plan",
                            "ALERT_DELIVER"):
            gate = method_gate("GET", gate_action)
            self.assertFalse(gate["ok"], gate)
            self.assertEqual(gate["http_status"], 405)
        self.assertFalse(resolve_action(
            "alert_deliver",
            "proof alert delivery plan")["ok"])
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        status = verification_fabric("status")
        self.assertIn("alert_deliver",
                      status["execute_actions_post_only"])
        self.assertIn("team_chat",
                      status["bounds"]["alert_channel_kinds"])


class AlertDeliveryAuditTests(unittest.TestCase):
    NOW = "2026-01-03T00:00:00+00:00"

    def _setup(self):
        base = AlertDeliveryTests()
        digest = base._digest()
        policy = base._policy()
        return digest, policy

    def _delivered(self, digest, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest)
        return deliver_alert_digest(
            digest, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {
                "status": "delivered",
                "evidence_label": label,
                "provider_ref": "ref-1"},
            now=self.NOW, **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        # Recompute hashes so a forged receipt is chain-valid
        # and only the semantic audit can catch it.
        from nomorals.tools.verification_fabric import _sha
        out, prev = [], "genesis"
        for index, receipt in enumerate(receipts):
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            body["seq"] = index + 1
            body["prev_receipt_sha256"] = prev
            body["receipt_sha256"] = _sha(body)
            prev = body["receipt_sha256"]
            out.append(body)
        return out

    def test_clean_audit_and_verify_recomputation(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery,
            verify_alert_delivery_audit)
        digest, policy = self._setup()
        report = self._delivered(digest, policy)
        audit = audit_alert_delivery(
            digest, policy, report["receipts"], now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertTrue(audit["authority"].startswith("none:"))
        verified = verify_alert_delivery_audit(audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Duplicate-skipped re-delivery stays clean.
        from nomorals.tools.verification_fabric import (
            deliver_alert_digest)
        second = deliver_alert_digest(
            digest, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "live",
                              "provider_ref": "ref-2"},
            prior_receipts=report["receipts"], now=self.NOW)
        audit2 = audit_alert_delivery(
            digest, policy, second["receipts"], now=self.NOW)
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_findings_not_silent_pass(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy = self._setup()
        receipts = [dict(r) for r in
                    self._delivered(digest, policy)["receipts"]]
        receipts[0]["channel_id"] = "mallory"
        audit = audit_alert_delivery(
            digest, policy, receipts, now=self.NOW)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        critical = [f for f in audit["findings"]
                    if f["severity"] == "critical"]
        self.assertTrue(critical)
        gapped = receipts[1:]
        audit2 = audit_alert_delivery(
            digest, policy, gapped, now=self.NOW)
        self.assertIn("chain_seq_gap", self._codes(audit2))
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(audit2))

    def test_fixture_as_live_critical(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy = self._setup()
        fixture = self._delivered(digest, policy,
                                  label="fixture")
        clean = audit_alert_delivery(
            digest, policy, fixture["receipts"],
            now=self.NOW)
        self.assertEqual(clean["verdict"], "clean", clean)
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = audit_alert_delivery(
            digest, policy, self._rechain(forged),
            now=self.NOW)
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")

    def test_delivered_while_acknowledged_critical(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        prior, current = AlertTests()._pair()
        digest = proof_trend_alerts(
            [prior, current], now=self.NOW)
        target = digest["alerts"][0]
        ack = acknowledge_proof_alert(
            target, actor="anu", reason="seen",
            expires_at="2026-01-10T00:00:00+00:00",
            now=self.NOW)
        marked = proof_trend_alerts(
            [prior, current],
            acknowledgements=ack["acknowledgements"],
            now=self.NOW)
        _, policy = self._setup()
        # Receipts from the pre-ack digest, audited against
        # the acknowledged digest + ack chain.
        report = self._delivered(digest, policy)
        audit = audit_alert_delivery(
            marked, policy, report["receipts"],
            acknowledgements=ack["acknowledgements"],
            now=self.NOW)
        self.assertIn("delivered_while_acknowledged",
                      self._codes(audit))
        self.assertIn("ack is never a fix",
                      audit["plain_summary"])

    def test_escalation_tier_and_channel_missing(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy = self._setup()
        critical = next(a for a in digest["alerts"]
                        if a["severity"] == "critical")
        first_seen = {critical["dedupe_key"]:
                      "2026-01-01T00:00:00+00:00"}
        # Delivered at level 0 (no age), audited with age:
        # tier mismatch + escalation envelopes missing.
        report = self._delivered(digest, policy)
        audit = audit_alert_delivery(
            digest, policy, report["receipts"],
            alert_first_seen=first_seen, now=self.NOW)
        self.assertIn("escalation_tier_mismatch",
                      self._codes(audit))
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(audit))
        # Correctly escalated delivery audits clean.
        escalated = self._delivered(
            digest, policy, alert_first_seen=first_seen)
        clean = audit_alert_delivery(
            digest, policy, escalated["receipts"],
            alert_first_seen=first_seen, now=self.NOW)
        self.assertEqual(clean["verdict"], "clean", clean)
        self.assertGreaterEqual(clean["escalated_alerts"], 1)

    def test_partial_failed_dead_letter_completeness(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery, deliver_alert_digest)
        digest, policy = self._setup()
        calls = {"n": 0}

        def flaky(envelope):
            calls["n"] += 1
            if envelope["channel_id"] == "oncall":
                return {"status": "failed",
                        "evidence_label": "live",
                        "detail": "rejected"}
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "ref-1"}

        receipts = None
        for _ in range(3):
            report = deliver_alert_digest(
                digest, policy, authorized=True,
                external_authorized=True, sender=flaky,
                prior_receipts=receipts, now=self.NOW)
            receipts = report["receipts"]
        audit = audit_alert_delivery(
            digest, policy, receipts, now=self.NOW,
            cooldown_s=0)
        codes = self._codes(audit)
        self.assertIn("partial_delivery", codes)
        self.assertIn("dead_letter_missing", codes)
        # One failure only: incomplete, not dead-letter.
        one = deliver_alert_digest(
            digest, policy, authorized=True,
            external_authorized=True, sender=flaky,
            now=self.NOW)
        audit2 = audit_alert_delivery(
            digest, policy, one["receipts"], now=self.NOW)
        self.assertIn("incomplete_delivery",
                      self._codes(audit2))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit2))
        # No receipts at all: every envelope missing.
        empty = audit_alert_delivery(
            digest, policy, [], now=self.NOW)
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["verdict"], "findings")

    def test_duplicate_delivery_and_cooldown(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery, deliver_alert_digest)
        digest, policy = self._setup()
        first = self._delivered(digest, policy)
        # Forge a second delivered receipt per envelope by
        # re-delivering without the prior chain, then
        # concatenating and rechaining.
        again = self._delivered(digest, policy)
        doubled = self._rechain(
            first["receipts"] + again["receipts"])
        audit = audit_alert_delivery(
            digest, policy, doubled, now=self.NOW)
        self.assertIn("duplicate_delivery",
                      self._codes(audit))
        self.assertIn("cooldown_violation",
                      self._codes(audit))
        # Failed retries inside cooldown violate; spaced
        # retries with cooldown 0 do not.
        failing = lambda e: {"status": "failed",  # noqa: E731
                             "evidence_label": "live"}
        r1 = deliver_alert_digest(
            digest, policy, authorized=True,
            external_authorized=True, sender=failing,
            now=self.NOW)
        r2 = deliver_alert_digest(
            digest, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=r1["receipts"], now=self.NOW)
        audit2 = audit_alert_delivery(
            digest, policy, r2["receipts"], now=self.NOW,
            cooldown_s=3600)
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        audit3 = audit_alert_delivery(
            digest, policy, r2["receipts"], now=self.NOW,
            cooldown_s=0)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit3))

    def test_allowlist_kind_target_disabled_severity(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy = self._setup()
        receipts = [dict(r) for r in
                    self._delivered(digest, policy)["receipts"]]
        receipts[0]["channel_kind"] = "email"
        receipts[0]["target_ref_sha256"] = "0" * 64
        audit = audit_alert_delivery(
            digest, policy, self._rechain(receipts),
            now=self.NOW)
        self.assertIn("channel_kind_mismatch",
                      self._codes(audit))
        self.assertIn("target_ref_hash_mismatch",
                      self._codes(audit))
        disabled = AlertDeliveryTests()._policy()
        disabled["channels"][0]["enabled"] = False
        audit2 = audit_alert_delivery(
            digest, disabled,
            self._delivered(digest, policy)["receipts"],
            now=self.NOW)
        self.assertIn("disabled_channel_delivered",
                      self._codes(audit2))

    def test_secret_shaped_refused_no_echo(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery,
            verify_alert_delivery_audit)
        digest, policy = self._setup()
        receipts = [dict(r) for r in
                    self._delivered(digest, policy)["receipts"]]
        secret = "sk-" + "a" * 32
        receipts[0]["detail"] = f"sender said {secret}"
        with self.assertRaises(ValueError) as ctx:
            audit_alert_delivery(
                digest, policy, self._rechain(receipts),
                now=self.NOW)
        self.assertNotIn(secret, str(ctx.exception))
        self.assertIn("not echoed", str(ctx.exception))
        bad_policy = AlertDeliveryTests()._policy()
        bad_policy["channels"][0]["target_ref"] = (
            "token=" + "b" * 24)
        with self.assertRaises(ValueError) as ctx2:
            audit_alert_delivery(
                digest, bad_policy, [], now=self.NOW)
        self.assertNotIn("b" * 24, str(ctx2.exception))
        with self.assertRaises(ValueError):
            verify_alert_delivery_audit(
                {"format": "x", "note": secret})

    def test_verify_refuses_forged_authority_and_tamper(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery,
            verify_alert_delivery_audit)
        digest, policy = self._setup()
        audit = audit_alert_delivery(
            digest, policy,
            self._delivered(digest, policy)["receipts"],
            now=self.NOW)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="clean",
                     findings=[{
                         "code": "fixture_as_live",
                         "severity": "critical", "seq": 1,
                         "envelope_sha256": None,
                         "channel_id": None,
                         "alert_dedupe_key": None,
                         "detail": "x"}],
                     findings_total=1),
                dict(audit, findings=[{
                    "code": "made_up_code",
                    "severity": "low", "seq": None,
                    "envelope_sha256": None,
                    "channel_id": None,
                    "alert_dedupe_key": None,
                    "detail": "x"}], findings_total=1,
                    verdict="findings"),
                dict(audit, receipts_audited=999)):
            with self.assertRaises(ValueError, msg=str(
                    forged.get("verdict"))):
                verify_alert_delivery_audit(forged)

    def test_escaped_digest_rendering(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy = self._setup()
        receipts = [dict(r) for r in
                    self._delivered(digest, policy)["receipts"]]
        receipts[0]["channel_id"] = "team"
        receipts[0]["status"] = "failed"
        receipts[0]["live"] = False
        receipts[0]["evidence_label"] = "live"
        for fmt in ("markdown", "html", "ascii"):
            audit = audit_alert_delivery(
                digest, policy, self._rechain(receipts),
                now=self.NOW, audit_format=fmt)
            rendered = audit["rendered"]
            self.assertEqual(rendered["format"], fmt)
            self.assertIn("delivery audit",
                          rendered["content"].lower())
            self.assertEqual(
                rendered["bytes"],
                len(rendered["content"].encode()))
        with self.assertRaises(ValueError):
            audit_alert_delivery(
                digest, policy, [], now=self.NOW,
                audit_format="pdf")
        with self.assertRaises(ValueError):
            audit_alert_delivery(
                digest, policy, [], now=self.NOW,
                cooldown_s=-1)
        with self.assertRaises(ValueError):
            audit_alert_delivery(
                digest, policy, [{}] * 1025, now=self.NOW)

    def test_surface_plain_words_get_pure_read(self):
        from nomorals.tools.verification_fabric import (
            READ_ACTIONS, method_gate, resolve_action)
        self.assertIn("alert_delivery_audit", READ_ACTIONS)
        self.assertIn("alert_delivery_audit_verify",
                      READ_ACTIONS)
        self.assertEqual(
            parse_plain("proof alert delivery audit")
            ["action"], "alert_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit markdown")
            ["audit_format"], "markdown")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit")
            ["action"], "alert_delivery_audit_verify")
        # Explicit tool wins over audit keywords; explicit
        # action conflicting with plain words still refuses.
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_deliver",
            "proof alert delivery audit")["ok"])
        # GET audit is a pure read; GET deliver/plan and GET
        # plain words stay 405 in every casing.
        self.assertTrue(method_gate(
            "GET", "alert_delivery_audit")["ok"])
        self.assertTrue(method_gate(
            "GET", "ALERT-DELIVERY-AUDIT-VERIFY")["ok"])
        for gate_action in ("alert_deliver",
                            "ALERT_DELIVERY_PLAN"):
            gate = method_gate("GET", gate_action)
            self.assertFalse(gate["ok"], gate)
            self.assertEqual(gate["http_status"], 405)
        gate = method_gate(
            "GET", "alert_delivery_audit",
            "proof alert delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn("alert_delivery_audit",
                      status["read_actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"]
            ["alert_delivery_audit_findings"])

    def test_surface_audit_with_supplied_digest(self):
        digest, policy = self._setup()
        report = self._delivered(digest, policy)
        audit = verification_fabric(
            "alert_delivery_audit",
            delivery_digest=digest, delivery_policy=policy,
            delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_verify",
            delivery_audit=audit)
        self.assertTrue(verified["valid"], verified)
        no_policy = verification_fabric(
            "alert_delivery_audit", delivery_digest=digest)
        self.assertFalse(no_policy["ok"])
        no_report = verification_fabric(
            "alert_delivery_audit_verify")
        self.assertFalse(no_report["ok"])
        # Plain words audit (never send) via ask.
        asked = verification_fabric(
            "ask", text="proof alert delivery audit",
            delivery_digest=digest, delivery_policy=policy,
            delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"],
                         "alert_delivery_audit")


    def test_endpoint_parity_get_pure_read_post_body(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        digest, policy = self._setup()
        report = self._delivered(digest, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": "alert_delivery_audit",
                    "delivery_digest": _json.dumps(digest),
                    "delivery_policy": _json.dumps(policy),
                    "delivery_receipts": _json.dumps(
                        report["receipts"])}))
        self.assertEqual(status, 200)
        out = _json.loads(payload)
        self.assertEqual(out["action"],
                         "alert_delivery_audit")
        # POST body parity, incl. audit-verify.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": "alert_delivery_audit",
                    "delivery_digest": digest,
                    "delivery_policy": policy,
                    "delivery_receipts": report["receipts"]}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_verify",
                    "delivery_audit": _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Strict endpoint: unknown field refused; GET
        # deliver still 405; bad JSON evidence refused.
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": "alert_delivery_audit",
                    "delivery_digest": digest,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {"action": "ALERT_DELIVER"}))
        self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": "alert_delivery_audit",
                    "delivery_digest": "{not json"}))
        self.assertEqual(caught.exception.status, 400)



class AlertDeliveryAuditWatchTests(unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _clean_audit(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        base = AlertDeliveryAuditTests()
        digest, policy = base._setup()
        report = base._delivered(digest, policy)
        audit = audit_alert_delivery(
            digest, policy, report["receipts"], now=self.NOW)
        self.assertEqual(audit["verdict"], "clean", audit)
        return digest, policy, report, audit

    def _watch(self, audit, **kw):
        return verification_fabric(
            "alert_delivery_audit_watch",
            delivery_audit=audit, now=self.NOW, **kw)

    def test_baseline_no_change_verify_receipt_only(self):
        _, _, _, audit = self._clean_audit()
        first = self._watch(audit, audit_watch_label="nightly")
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertTrue(first["authority"].startswith("none:"))
        second = self._watch(
            audit, previous_audit_watch=first["watch_receipt"],
            audit_watch_label="nightly")
        self.assertEqual(second["event_names"], ["no_change"])
        self.assertEqual(second["previous_hash"],
                         first["watch_receipt_sha256"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_verify",
            audit_watch_receipt=second["watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["event_names"], ["no_change"])
        # Bare prior audit report is a baseline snapshot too.
        third = self._watch(audit, previous_audit_watch=audit)
        self.assertEqual(third["event_names"], ["no_change"])

    def test_new_finding_and_resolved(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        digest, policy, _, audit = self._clean_audit()
        first = self._watch(audit)
        empty = audit_alert_delivery(
            digest, policy, [], now=self.NOW)
        self.assertEqual(empty["verdict"], "findings")
        second = self._watch(
            empty, previous_audit_watch=first)
        self.assertIn("new_finding", second["event_names"])
        codes = {r["code"] for e in second["events"]
                 if e["event"] == "new_finding"
                 for r in e["findings"]}
        self.assertIn("missing_receipt_for_envelope", codes)
        third = self._watch(
            audit, previous_audit_watch=second["watch_receipt"])
        self.assertIn("finding_resolved", third["event_names"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_verify",
            audit_watch_receipt=third)
        self.assertTrue(verified["valid"], verified)

    def test_fixture_as_live_alarms_every_poll(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        base = AlertDeliveryAuditTests()
        digest, policy = base._setup()
        fixture = base._delivered(digest, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = audit_alert_delivery(
            digest, policy, base._rechain(forged), now=self.NOW)
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertIn("baseline", first["event_names"])
        second = self._watch(
            audit, previous_audit_watch=first["watch_receipt"])
        self.assertEqual(second["event_names"],
                         ["fixture_as_live"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _, _, _, audit = self._clean_audit()
        expected = audit["expected_envelopes"]
        self.assertGreater(expected, 0)
        acks = [{"dedupe_key": f"k{i}"}
                for i in range(expected)]
        first = self._watch(
            audit, delivery_receipts=[],
            acknowledgements=acks,
            audit_watch_dead_letter_growth=2,
            audit_watch_ack_rate_floor=0.5)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        second = self._watch(
            audit, previous_audit_watch=first["watch_receipt"],
            delivery_receipts=[{"status": "dead_letter"}] * 2,
            acknowledgements=[],
            audit_watch_dead_letter_growth=2,
            audit_watch_ack_rate_floor=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        drop = next(e for e in second["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual(set(drop["triggers"]),
                         {"drop", "floor"})
        # Below threshold growth is named no_change, not alarm.
        third = self._watch(
            audit, previous_audit_watch=first["watch_receipt"],
            delivery_receipts=[{"status": "dead_letter"}],
            acknowledgements=acks,
            audit_watch_dead_letter_growth=2)
        self.assertEqual(third["event_names"], ["no_change"])

    def test_rung_down_carries_snapshot_then_recovered(self):
        _, _, _, audit = self._clean_audit()
        first = self._watch(audit)
        tampered = dict(audit, receipts_audited=999)
        down = self._watch(
            tampered,
            previous_audit_watch=first["watch_receipt"])
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertTrue(down["rung_down"])
        self.assertEqual(down["snapshot"],
                         first["snapshot"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_verify",
            audit_watch_receipt=down["watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            audit, previous_audit_watch=down["watch_receipt"])
        self.assertIn("recovered", back["event_names"])
        # No evidence at all is rung_down, never a clean pass.
        bare = verification_fabric(
            "alert_delivery_audit_watch", now=self.NOW)
        self.assertEqual(bare["event_names"], ["rung_down"])

    def test_previous_tamper_spec_and_secret_refused(self):
        _, _, _, audit = self._clean_audit()
        first = self._watch(audit)
        forged = dict(first["watch_receipt"],
                      event_names=["no_change"])
        refused = self._watch(
            audit, previous_audit_watch=forged)
        self.assertFalse(refused["ok"])
        self.assertIn("tampered state refused",
                      refused["error"])
        for kw in ({"audit_watch_ack_rate_drop": True},
                   {"audit_watch_ack_rate_floor": 1.5},
                   {"audit_watch_dead_letter_growth": 0},
                   {"audit_watch_finding_severities": "bogus"},
                   {"audit_watch_label": "x" * 81}):
            out = self._watch(audit, **kw)
            self.assertFalse(out["ok"], kw)
        secret = "token=" + "c" * 24
        out = self._watch(audit, audit_watch_label=secret)
        self.assertFalse(out["ok"])
        self.assertNotIn("c" * 24, out["error"])
        # Spec change is named, never silent re-baseline.
        changed = self._watch(
            audit, previous_audit_watch=first["watch_receipt"],
            audit_watch_ack_rate_drop=0.9)
        self.assertTrue(changed["spec_changed"])
        self.assertNotEqual(
            changed["spec"]["spec_sha256"],
            first["spec"]["spec_sha256"])
        # Forged authority on verify refused.
        bad = dict(first["watch_receipt"], signed=True)
        out = verification_fabric(
            "alert_delivery_audit_watch_verify",
            audit_watch_receipt=bad)
        self.assertFalse(out["ok"])
        self.assertIn("forged authority", out["error"])

    def test_derive_current_audit_from_evidence(self):
        digest, policy, report, _ = self._clean_audit()
        out = verification_fabric(
            "alert_delivery_audit_watch",
            delivery_digest=digest, delivery_policy=policy,
            delivery_receipts=report["receipts"], now=self.NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["snapshot"]["verdict"], "clean")

    def test_plain_read_status_endpoint_parity(self):
        import json as _json
        from nomorals.tools.verification_fabric import (
            READ_ACTIONS, method_gate)
        self.assertIn("alert_delivery_audit_watch",
                      READ_ACTIONS)
        self.assertIn("alert_delivery_audit_watch_verify",
                      READ_ACTIONS)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch")
            ["action"], "alert_delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery audit watch")
            ["action"], "alert_delivery_audit_watch_verify")
        gate = method_gate(
            "GET", "alert_delivery_audit_watch")
        self.assertTrue(gate["ok"], gate)
        status = verification_fabric("status")
        self.assertIn(
            "rung_down",
            status["bounds"]
            ["alert_delivery_audit_watch_events"])
        _, _, _, audit = self._clean_audit()
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = DevonEndpoints.__new__(DevonEndpoints)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": "alert_delivery_audit_watch",
                    "delivery_audit": _json.dumps(audit)}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_verify",
                    "audit_watch_receipt": _json.dumps(
                        first["watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": "alert_delivery_audit_watch",
                    "delivery_audit": audit,
                    "previous_audit_watch":
                        first["watch_receipt"],
                    "audit_watch_ack_rate_drop": 0.5}))
        self.assertEqual(code, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["no_change"])
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": "alert_delivery_audit_watch",
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)

class AlertDeliveryAuditWatchDeliveryTests(unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _watch(self, events_audit=None):
        watch_base = AlertDeliveryAuditWatchTests()
        digest, policy, _report, audit = \
            watch_base._clean_audit()
        watch = watch_base._watch(
            events_audit if events_audit is not None else audit)
        return digest, policy, audit, watch

    def _new_finding_watch(self):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery)
        watch_base = AlertDeliveryAuditWatchTests()
        digest, policy, _report, audit = \
            watch_base._clean_audit()
        first = watch_base._watch(audit)
        empty = audit_alert_delivery(
            digest, policy, [], now=self.NOW)
        watch = watch_base._watch(
            empty, previous_audit_watch=first)
        self.assertIn("new_finding", watch["event_names"])
        return digest, policy, watch

    def test_plan_baseline_no_send_no_change_quiet(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery)
        _digest, policy, _audit, watch = self._watch()
        plan = plan_alert_delivery_audit_watch_delivery(
            watch, policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertNotIn("target_ref", plan["channels"][0])
        # no_change plans no envelope, named quiet.
        watch_base = AlertDeliveryAuditWatchTests()
        _d, _p, _r, audit = watch_base._clean_audit()
        first = watch_base._watch(audit)
        second = watch_base._watch(
            audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = plan_alert_delivery_audit_watch_delivery(
            second, policy, now=self.NOW)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(
            quiet["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_and_channel_severity(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery)
        _digest, policy, _audit, watch = self._watch()
        strict = dict(policy, min_severity="critical")
        plan = plan_alert_delivery_audit_watch_delivery(
            watch, strict, now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_injected_sender_live_and_fixture(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch,
            verify_alert_delivery_audit_watch_delivery,
            verify_alert_delivery_audit_watch_delivery_chain)
        _digest, policy, watch = self._new_finding_watch()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=sender,
            now=self.NOW)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_chain(
                report["receipts"])["valid"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery(
                report)["valid"])
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
        # Fixture sender never live.
        fixture = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"},
            now=self.NOW)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")

    def test_duplicate_delivered_never_resent(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        _digest, policy, watch = self._new_finding_watch()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=sender,
            now=self.NOW)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"], now=self.NOW)
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_authorization_and_no_sender_rung_down(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        _digest, policy, watch = self._new_finding_watch()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                deliver_alert_delivery_audit_watch(
                    watch, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e),
                    now=self.NOW)
        blocked = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e), now=self.NOW)
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        rung = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=None,
            now=self.NOW)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        _digest, policy, watch = self._new_finding_watch()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "live"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = deliver_alert_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True, sender=sender,
                now=self.NOW)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), expected)
            self.assertEqual(report["live_deliveries"], 0)

    def test_tampered_watch_and_chain_refused(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch,
            plan_alert_delivery_audit_watch_delivery)
        _digest, policy, watch = self._new_finding_watch()
        forged = dict(watch["watch_receipt"],
                      event_names=["baseline"])
        with self.assertRaises(ValueError):
            plan_alert_delivery_audit_watch_delivery(
                forged, policy, now=self.NOW)
        report = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "live"},
            now=self.NOW)
        bad_chain = [dict(r) for r in report["receipts"]]
        bad_chain[0]["channel_id"] = "mallory"
        with self.assertRaises(ValueError):
            deliver_alert_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "delivered",
                                  "evidence_label": "live"},
                prior_receipts=bad_chain, now=self.NOW)

    def test_verify_refuses_fixture_as_live_and_forgery(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch,
            verify_alert_delivery_audit_watch_delivery)
        _digest, policy, watch = self._new_finding_watch()
        report = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"},
            now=self.NOW)
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery(
                report)["valid"])
        for forged in (
                dict(report, signed=True),
                dict(report, authority="signed by operator"),
                dict(report, live_deliveries=999),
                dict(report,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(report, outcome_counts={})):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery(
                    forged)

    def test_secret_policy_refused_no_echo(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery)
        _digest, policy, watch = self._new_finding_watch()
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "b" * 24
        with self.assertRaises(ValueError) as ctx:
            plan_alert_delivery_audit_watch_delivery(
                watch, bad, now=self.NOW)
        self.assertNotIn("b" * 24, str(ctx.exception))

    def test_surface_plain_words_post_only_plan(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        self.assertIn(
            "alert_delivery_audit_watch_delivery_plan",
            READ_ACTIONS)
        self.assertIn(
            "alert_delivery_audit_watch_delivery_verify",
            READ_ACTIONS)
        self.assertIn("alert_delivery_audit_watch_deliver",
                      EXECUTE_ACTIONS)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        # Plain words never send: deliver wording plans.
        self.assertEqual(
            parse_plain("run proof alert delivery audit "
                        "watch deliver")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_verify")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "plan")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN",
                "ALERT_DELIVER", "alert_delivery_plan"):
            gate = method_gate("GET", gate_action)
            self.assertEqual(gate["http_status"], 405,
                             gate_action)
        self.assertTrue(method_gate(
            "GET",
            "alert_delivery_audit_watch_delivery_verify")
            ["ok"])
        gate = method_gate(
            "GET",
            "alert_delivery_audit_watch_delivery_verify",
            "proof alert delivery audit watch delivery")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_deliver",
            status["execute_actions_post_only"])

    def test_surface_plan_deliver_rung_down_verify(self):
        _digest, policy, watch = self._new_finding_watch()
        plan = verification_fabric(
            "alert_delivery_audit_watch_delivery_plan",
            audit_watch_receipt=watch,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # No sender on the surface: named rung-down.
        report = verification_fabric(
            "alert_delivery_audit_watch_deliver",
            audit_watch_receipt=watch,
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_verify",
            watch_delivery_report=report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_plan",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_verify")
            ["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery plan",
            audit_watch_receipt=watch,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_plan")

    def test_endpoint_parity_post_plan_deliver_get_verify(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _digest, policy, watch = self._new_finding_watch()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_plan",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_deliver",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        # GET pure-read verify with JSON-encoded report.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_verify",
                    "watch_delivery_report":
                        _json.dumps(report)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET plan/deliver/text stay 405 every casing;
        # unknown sender field refused strict.
        for action in (
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVER",
                "alert_delivery_audit_watch_delivery_plan",
                "ALERT_DELIVER", "alert_delivery_plan"):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action}))
            self.assertEqual(caught.exception.status, 405,
                             action)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_verify",
                    "text": "proof alert delivery audit "
                            "watch delivery"}))
        self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_deliver",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)



class AlertDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        return deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {
                "status": "delivered",
                "evidence_label": label,
                "provider_ref": "ref-1"},
            now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery)
        return audit_alert_delivery_audit_watch_delivery(
            watch, policy, receipts,
            now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit)
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        report = self._delivered(watch, policy)
        audit = self._audit(watch, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit(
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(watch, policy,
                                  label="fixture")
        audit_fx = self._audit(watch, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            watch, policy,
            prior_receipts=report["receipts"])
        audit2 = self._audit(watch, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            watch, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(watch, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            watch, wide,
            self._delivered(watch, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(watch, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        fixture = self._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(watch, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(watch, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(watch, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, _audit0, watch = base._watch()
        report = self._delivered(watch, policy)
        # Baseline (low) audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(watch, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        _d, policy2, watch2 = base._new_finding_watch()
        rows = [dict(r) for r in self._delivered(
            watch2, policy2)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(watch2, policy2,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        watch_base = AlertDeliveryAuditWatchTests()
        _d2, _p2, _r2, clean = watch_base._clean_audit()
        first = watch_base._watch(clean)
        quiet = watch_base._watch(
            clean, previous_audit_watch=first)
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()

        def nack(now, prior=None):
            return deliver_alert_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=prior, now=now)

        one = nack(self.NOW)
        audit = self._audit(watch, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            watch, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            watch, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            watch, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(watch, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            watch, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(watch, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit)
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        report = self._delivered(watch, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(watch, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(watch, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(watch, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(watch, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit(
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit)
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        audit = self._audit(
            watch, policy,
            self._delivered(watch, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit(
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit(
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit",
                "alert_delivery_audit_watch_delivery_"
                "audit_verify"):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_verify")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes and explicit tool still win
        # their own lanes; negation never sends.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET",
            "alert_delivery_audit_watch_delivery_audit",
            "proof alert delivery audit watch delivery "
            "audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit",
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_findings", status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        report = self._delivered(watch, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit",
            audit_watch_receipt=watch,
            delivery_policy=policy,
            watch_delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_verify", watch_delivery_audit=audit)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit",
            audit_watch_receipt=watch)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit",
            audit_watch_receipt=watch,
            delivery_policy=policy,
            watch_delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        report = self._delivered(watch, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_receipt":
                        _json.dumps(watch),
                    "delivery_policy": _json.dumps(policy),
                    "watch_delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_VERIFY",
                    "watch_delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "watch_delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)



class AlertDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditTests()
        delivery = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = delivery._new_finding_watch()
        report = base._delivered(watch, policy)
        clean = base._audit(watch, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(watch, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, watch, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit)
        return watch_alert_delivery_audit_watch_delivery_audit(
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch(
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_watch_delivery_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_watch_delivery_audit_watch=clean)
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_watch_delivery_audit_watch=first)
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_watch_delivery_audit_watch=worse)
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_watch_delivery_audit_watch=first)
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_watch_delivery_audit_watch=first,
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit, previous_watch_delivery_audit_watch=first)
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_watch_delivery_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean, previous_watch_delivery_audit_watch=rung)
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean, previous_watch_delivery_audit_watch=bare)
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_watch_delivery_audit_watch=tampered)
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_watch_delivery_audit_watch=dict(
                    clean, verdict="findings"))
        secret = dict(clean, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty, previous_watch_delivery_audit_watch=first)
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch(
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: seal breaks
        # only if spec hash is stale; re-sealing changes the
        # events the bound snapshots derive.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch(
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_receipt=watch,
            delivery_policy=policy,
            watch_delivery_receipts=report["receipts"])
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_receipt=watch,
            delivery_policy={"channels": []},
            watch_delivery_receipts=[])
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_verify"):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_verify")
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch",
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_"
            "watch_events", status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch",
            watch_delivery_audit=clean, now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_verify",
            previous_watch_delivery_audit_watch=first)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch",
            watch_delivery_audit=empty,
            previous_watch_delivery_audit_watch=first,
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "watch_delivery_audit":
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH",
                    "watch_delivery_audit":
                        _json.dumps(empty),
                    "previous_watch_delivery_audit_watch":
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_verify",
                    "previous_watch_delivery_audit_watch":
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "watch_delivery_audit": clean}))
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "watch_delivery_audit": clean,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)

class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchTests()
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty, previous_watch_delivery_audit_watch=first)
        quiet = base._watch(
            clean, previous_watch_delivery_audit_watch=first)
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def test_plan_baseline_and_no_change_quiet(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, first, _worse, quiet = self._setup()
        plan = \
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                first, policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = \
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                quiet, policy, now=self.NOW)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, first, _w, _q = self._setup()
        plan = \
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                first, dict(policy, min_severity="critical"),
                now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_chain)
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender,
                now=self.NOW)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_chain(
                report["receipts"])["valid"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                report)["valid"])
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
        fixture = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "delivered",
                                  "evidence_label":
                                      "fixture",
                                  "provider_ref": "fx-1"},
                now=self.NOW)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender,
                now=self.NOW)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender,
                prior_receipts=first["receipts"],
                now=self.NOW)
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch,
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=failing,
                cooldown_s=3600, now=self.NOW)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        # Inside cooldown: plan marks it, deliver skips
        # named without calling the sender.
        plan = \
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                worse, policy,
                prior_receipts=first["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=failing,
                prior_receipts=first["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        # Cooldown zero disables; expired window retries.
        third = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=failing,
                prior_receipts=first["receipts"],
                cooldown_s=0, now=self.NOW)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        with self.assertRaises(ValueError):
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=failing,
                cooldown_s=-1, now=self.NOW)
        with self.assertRaises(ValueError):
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=failing,
                cooldown_s=True, now=self.NOW)

    def test_strict_authorize_and_no_sender_rung_down(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                deliver_alert_delivery_audit_watch_delivery_audit_watch(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e),
                    now=self.NOW)
            with self.assertRaises(ValueError):
                deliver_alert_delivery_audit_watch_delivery_audit_watch(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e),
                    now=self.NOW)
        blocked = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=False,
                external_authorized=True,
                sender=lambda e: calls.append(e),
                now=self.NOW)
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=False,
                sender=lambda e: calls.append(e),
                now=self.NOW)
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                now=self.NOW)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = \
                deliver_alert_delivery_audit_watch_delivery_audit_watch(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=sender,
                    now=self.NOW)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory",
                now=self.NOW)

    def test_tampered_watch_and_chain_refused(self):
        import copy
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch,
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                tampered, policy, now=self.NOW)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                worse, secret, now=self.NOW)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                now=self.NOW)
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken, now=self.NOW)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            deliver_alert_delivery_audit_watch_delivery_audit_watch,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, _f, worse, _q = self._setup()
        fixture = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "delivered",
                                  "evidence_label":
                                      "fixture"},
                now=self.NOW)
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                fixture)["valid"])
        # Fixture relabeled live then fully rehashed: the
        # evidence label still refuses it.
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery(
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        plan_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify")
        deliver_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_deliver")
        for action in (plan_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(deliver_action, EXECUTE_ACTIONS)
        self.assertTrue(
            method_gate("GET", verify_action)["ok"])
        self.assertTrue(method_gate(
            "GET", verify_action.upper())["ok"])
        for action in (plan_action, deliver_action,
                       plan_action.upper(),
                       deliver_action.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"],
                405)
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            plan_action)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery audit watch "
                "delivery audit watch delivery")["action"],
            plan_action)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery audit watch "
                "delivery audit watch delivery")["action"],
            verify_action)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            deliver_action,
            "proof alert delivery audit watch delivery "
            "audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(plan_action, status["read_actions"])
        self.assertIn(deliver_action,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_"
            "watch_delivery_statuses", status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan",
            watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_deliver",
            watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            audit_watch_delivery_report=report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify")["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan",
            delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery plan",
            watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"],
                         "alert_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_plan")

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # POST plan + deliver (no sender: rung-down named).
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_plan",
                    "watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_deliver",
                    "watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        # GET verify pure-read, every casing; POST parity.
        for action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_verify",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_VERIFY"):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_report":
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_verify",
                    "audit_watch_delivery_report": report}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET plan/deliver/text stay 405 every casing.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_plan"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_verify",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        # No sender field on the surface; strict bool only.
        for body in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_deliver",
                 "watch_delivery_audit_watch_receipt": worse,
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_deliver",
                 "watch_delivery_audit_watch_receipt": worse,
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)




class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch(
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy,
            audit_watch_delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_verify",
            audit_watch_delivery_audit=audit)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            watch_delivery_audit_watch_receipt=worse)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit",
            watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy,
            audit_watch_delivery_receipts=report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit",
                    "watch_delivery_audit_watch_receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_VERIFY",
                    "audit_watch_delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit",
                    "watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit",
                    "watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)



class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit",
            audit_watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_receipts=
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify",
            audit_watch_delivery_audit_watch_delivery_audit=audit)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit",
            audit_watch_delivery_audit_watch_receipt=worse)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit",
            audit_watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_receipts=
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_"
                        "delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_"
                        "delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)



class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_verify")

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_statuses",
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": worse,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": worse,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "report":
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "report": report}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-"
                "watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_VERIFY",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit",
                    "audit_watch_delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_verify")

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_statuses",
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": worse,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": worse,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_report":
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_report": report}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-"
                "watch-delivery-audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit",
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt": worse,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt": worse,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_report":
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_report": report}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-"
                "watch-delivery-audit-watch-delivery-"
                "audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",  # noqa: E501
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()

class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=clean)
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch=first)
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=worse)
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch)
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch=first)
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch=first,
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch=first)
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=rung)
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=bare)
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch=tampered)
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch=dict(
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch=first)
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, watch_delivery_audit_watch_receipt=watch,
            delivery_policy=policy,
            audit_watch_delivery_receipts=report["receipts"])
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, watch_delivery_audit_watch_receipt=watch,
            delivery_policy={"channels": []},
            audit_watch_delivery_receipts=[])
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_verify"):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_verify")
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_events",
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            audit_watch_delivery_audit=clean, now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_verify",
            previous_audit_watch_delivery_audit_watch=first)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit watch",
            audit_watch_delivery_audit=empty,
            previous_audit_watch_delivery_audit_watch=first,
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch",
                    "audit_watch_delivery_audit":
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH",
                    "audit_watch_delivery_audit":
                        _json.dumps(empty),
                    "previous_audit_watch_delivery_"
                    "audit_watch": _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_verify",
                    "previous_audit_watch_delivery_"
                    "audit_watch": _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch",
                    "audit_watch_delivery_audit": clean}))
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch",
                    "audit_watch_delivery_audit": clean,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_delivery_verify")

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch=first)
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch=first)
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_statuses",
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_report=report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "plan",
            audit_watch_delivery_audit_watch_receipt=worse,
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_"
                    "receipt": worse,
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "receipt": worse,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_"
                        "delivery_report":
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_report": report}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "receipt": worse,
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first,
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_receipt=watch,
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_receipt=watch,
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_receipts=[])
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify")
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_events",
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            audit_watch_delivery_audit_watch_delivery_audit=clean,
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify",
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit=empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch=first,
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit":
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_WATCH",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit": _json.dumps(empty),
                    "previous_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch":
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_verify",
                    "previous_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch":
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit": clean}))
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit": clean,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch",
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_verify"):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify")
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_events",
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify",
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit":
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH_DELIVERY_"
                        "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                        "DELIVERY_AUDIT_WATCH",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit": _json.dumps(empty),
                    "previous_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch":
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_verify",
                    "previous_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch":
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit": clean}))
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch",
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit": clean,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report":  # noqa: E501
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report": report}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-"
                "watch-delivery-audit-watch-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
        verify_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings",
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch delivery audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report":  # noqa: E501
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report": report}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-"
                "watch-delivery-audit-watch-delivery-"
                "audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        verify_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):  # noqa: E501
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                 "text": "proof alert delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVER"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit "
                        "watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report":  # noqa: E501
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report": report}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-audit-"
                "watch-delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        verify_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):  # noqa: E501
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                 "text": "proof alert delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVER"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report":  # noqa: E501
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report": report}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self):
        base = \
            AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501
        return base._setup()

    def _delivered(self, watch, policy, label="live",
                   **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        return \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {
                    "status": "delivered",
                    "evidence_label": label,
                    "provider_ref": "ref-1"},
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _audit(self, watch, policy, receipts, **kwargs):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return \
            audit_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                watch, policy, receipts,
                now=kwargs.pop("now", self.NOW), **kwargs)

    def _codes(self, report):
        return {f["code"] for f in report["findings"]}

    def _rechain(self, receipts):
        return AlertDeliveryAuditTests()._rechain(receipts)

    def _forge_envelope(self, row):
        from nomorals.tools.verification_fabric import _sha
        row["envelope_sha256"] = _sha({
            "format":
                "verification-fabric-proof-alert-delivery-audit-"
                "watch-delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery-audit-watch-"
                "delivery-audit-watch-delivery/1",
            "watch_receipt_sha256":
                row["watch_receipt_sha256"],
            "event_index": row["event_index"],
            "event": row["event"],
            "event_sha256": row["event_sha256"],
            "severity": row["severity"],
            "channel_id": row["channel_id"],
            "channel_kind": row["channel_kind"],
            "target_ref_sha256": row["target_ref_sha256"],
            "ack_is_not_fixed": True,
            "fixture_is_not_live": True})
        return row

    def test_clean_audit_verify_and_duplicate_skip(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = self._audit(worse, policy,
                            report["receipts"])
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["delivery"],
                         "audit_only_no_external_send")
        self.assertFalse(audit["ack_is_fix"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertGreater(audit["acked_deliveries"], 0)
        self.assertEqual(audit["fixture_deliveries"], 0)
        self.assertTrue(audit["authority"].startswith(
            "none:"))
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["verdict"], "clean")
        # Fixture delivery audited clean stays fixture.
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        audit_fx = self._audit(worse, policy,
                               fixture["receipts"])
        self.assertEqual(audit_fx["verdict"], "clean",
                         audit_fx)
        self.assertEqual(audit_fx["live_deliveries"], 0)
        self.assertGreater(audit_fx["fixture_deliveries"], 0)
        # Duplicate-skipped re-delivery stays clean.
        second = self._delivered(
            worse, policy,
            prior_receipts=report["receipts"])
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        audit2 = self._audit(worse, policy,
                             second["receipts"])
        self.assertEqual(audit2["verdict"], "clean", audit2)

    def test_chain_tamper_missing_and_partial(self):
        policy, _first, worse, _quiet = self._setup()
        wide = dict(policy, channels=[
            dict(c, severities=["critical", "high",
                                "medium", "low"])
            for c in policy["channels"]])
        receipts = [dict(r) for r in self._delivered(
            worse, wide)["receipts"]]
        self.assertGreater(len(receipts), 1)
        receipts[0]["channel_id"] = "mallory"
        audit = self._audit(worse, wide, receipts)
        self.assertEqual(audit["verdict"], "findings")
        self.assertIn("chain_hash_mismatch",
                      self._codes(audit))
        self.assertIn("channel_not_allowlisted",
                      self._codes(audit))
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        # Only the first envelope acked: missing + partial.
        partial = self._audit(
            worse, wide,
            self._delivered(worse, wide)["receipts"][:1])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(partial))
        self.assertIn("partial_delivery",
                      self._codes(partial))
        empty = self._audit(worse, policy, [])
        self.assertIn("missing_receipt_for_envelope",
                      self._codes(empty))
        self.assertEqual(empty["receipts_audited"], 0)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        policy, _first, worse, _quiet = self._setup()
        fixture = self._delivered(worse, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live",
                       live=True)
                  for r in fixture["receipts"]]
        audit = self._audit(worse, policy,
                            self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = next(f for f in audit["findings"]
                       if f["code"] == "fixture_as_live")
        self.assertEqual(finding["severity"], "critical")
        live = self._delivered(worse, policy)
        ack_fixed = [dict(r, ack_status="fixed")
                     for r in live["receipts"]]
        audit2 = self._audit(worse, policy,
                             self._rechain(ack_fixed))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit2))
        finding2 = next(
            f for f in audit2["findings"]
            if f["code"] == "ack_counted_as_fixed")
        self.assertEqual(finding2["severity"], "critical")

    def test_no_change_below_min_and_routing(self):
        from nomorals.tools.verification_fabric import _sha
        policy, first, worse, quiet = self._setup()
        report = self._delivered(first, policy)
        # Baseline audited under a critical floor.
        strict = dict(policy, min_severity="critical")
        audit = self._audit(first, strict,
                            report["receipts"])
        self.assertIn("below_min_severity_delivered",
                      self._codes(audit))
        self.assertIn("envelope_not_in_plan",
                      self._codes(audit))
        # Severity routing re-derived, not receipt-trusted.
        rows = [dict(r) for r in self._delivered(
            worse, policy)["receipts"]]
        rows[0]["severity"] = "low"
        self._forge_envelope(rows[0])
        audit2 = self._audit(worse, policy,
                             self._rechain(rows))
        self.assertIn("severity_routing_mismatch",
                      self._codes(audit2))
        # no_change delivered is critical, never quiet spam.
        self.assertEqual(quiet["event_names"], ["no_change"])
        event = quiet["watch_receipt"]["events"][0]
        row = dict(report["receipts"][0])
        row.update({
            "watch_receipt_sha256":
                quiet["watch_receipt"]
                ["watch_receipt_sha256"],
            "event_index": 0, "event": "no_change",
            "event_sha256": _sha(event),
            "severity": "low"})
        self._forge_envelope(row)
        audit3 = self._audit(quiet, policy,
                             self._rechain([row]))
        self.assertIn("no_change_delivered",
                      self._codes(audit3))
        finding = next(f for f in audit3["findings"]
                       if f["code"] == "no_change_delivered")
        self.assertEqual(finding["severity"], "critical")
        # A quiet watch with no receipts audits clean.
        audit4 = self._audit(quiet, policy, [])
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertEqual(audit4["expected_envelopes"], 0)

    def test_nack_retry_dead_letter_cooldown_dedupe(self):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()

        def nack(now, prior=None):
            return \
                deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    worse, policy, authorized=True,
                    external_authorized=True,
                    sender=lambda e: {
                        "status": "failed",
                        "evidence_label": "live"},
                    prior_receipts=prior, cooldown_s=0,
                    now=now)

        one = nack(self.NOW)
        audit = self._audit(worse, policy, one["receipts"])
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertGreater(audit["nacked_deliveries"], 0)
        # Retry inside cooldown is named.
        two = nack("2026-01-03T00:01:00+00:00",
                   prior=one["receipts"])
        audit2 = self._audit(
            worse, policy, two["receipts"],
            now="2026-01-03T01:00:00+00:00")
        self.assertIn("cooldown_violation",
                      self._codes(audit2))
        # Three spaced nacks, no dead letter parked.
        chain = one["receipts"]
        for hour in (1, 2):
            chain = nack(
                f"2026-01-03T0{hour}:00:00+00:00",
                prior=chain)["receipts"]
        audit3 = self._audit(
            worse, policy, chain,
            now="2026-01-03T03:00:00+00:00")
        self.assertIn("dead_letter_missing",
                      self._codes(audit3))
        # Dead-letter receipts complete the envelopes.
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit4 = self._audit(
            worse, policy,
            self._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertEqual(audit4["verdict"], "clean", audit4)
        self.assertGreater(audit4["dead_lettered"], 0)
        # Attempt after ack and skip-without-ack are named.
        live = self._delivered(worse, policy)
        retry = list(live["receipts"]) + [dict(
            live["receipts"][0], status="failed",
            live=False,
            attempted_at="2026-01-03T01:00:00+00:00")]
        audit5 = self._audit(
            worse, policy, self._rechain(retry),
            now="2026-01-03T02:00:00+00:00")
        self.assertIn("retry_after_delivered",
                      self._codes(audit5))
        skipped = [dict(r, status="duplicate_skipped",
                        live=False, evidence_label=None)
                   for r in live["receipts"]]
        audit6 = self._audit(worse, policy,
                             self._rechain(skipped))
        self.assertIn("duplicate_skip_without_delivery",
                      self._codes(audit6))
        # Cooldown skip with no prior attempt is named;
        # a real cooldown skip after a nack is clean of it.
        cooled = [dict(r, status="cooldown_skipped",
                       live=False, evidence_label=None)
                  for r in live["receipts"]]
        audit7 = self._audit(worse, policy,
                             self._rechain(cooled))
        self.assertIn("cooldown_skip_without_attempt",
                      self._codes(audit7))
        second = \
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                worse, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=one["receipts"],
                cooldown_s=3600, now=self.NOW)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        audit8 = self._audit(worse, policy,
                             second["receipts"])
        self.assertNotIn("cooldown_skip_without_attempt",
                         self._codes(audit8))

    def test_secret_refusal_no_echo_and_escaped_digest(self):
        from nomorals.tools.verification_fabric import (
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        rows = [dict(r) for r in report["receipts"]]
        rows[0]["detail"] = "token=" + "c" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, policy, rows)
        self.assertNotIn("c" * 24, str(ctx.exception))
        bad = AlertDeliveryTests()._policy()
        bad["channels"][0]["target_ref"] = "token=" + "d" * 24
        with self.assertRaises(ValueError) as ctx:
            self._audit(worse, bad, report["receipts"])
        self.assertNotIn("d" * 24, str(ctx.exception))
        for fmt in ("markdown", "html", "ascii"):
            audit = self._audit(worse, policy,
                                report["receipts"],
                                audit_format=fmt)
            self.assertEqual(audit["rendered"]["format"], fmt)
            self.assertIn("not sent",
                          audit["rendered"]["content"])
            self.assertIn(audit["audit_receipt_sha256"],
                          audit["rendered"]["content"])
        # Hostile finding text is escaped in html/markdown.
        audit = self._audit(worse, policy, [])
        audit["findings"][0]["detail"] = "<script>|x|"
        rendered = \
            render_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit, "html")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_verify_refuses_forged_authority_and_vocab(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        policy, _first, worse, _quiet = self._setup()
        audit = self._audit(
            worse, policy,
            self._delivered(worse, policy)["receipts"],
            audit_format="markdown")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                audit)["valid"])
        tampered_render = dict(audit)
        tampered_render["rendered"] = dict(
            audit["rendered"], content="forged")
        bad_vocab = dict(audit, findings=[{
            "code": "invented_code", "severity": "low",
            "seq": None, "envelope_sha256": None,
            "channel_id": None, "event": None,
            "event_index": None, "detail": "x"}],
            findings_total=1)
        for forged in (
                dict(audit, signed=True),
                dict(audit, authority="signed by operator"),
                dict(audit, verdict="findings"),
                dict(audit, findings_total=999),
                dict(audit, delivery="delivered_live"),
                dict(audit, ack_is_fix=True),
                dict(audit, fixture_is_live=True),
                tampered_render, bad_vocab):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
                    forged)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        audit_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        verify_action = (
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
        for action in (audit_action, verify_action):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            audit_action)
        self.assertEqual(
            parse_plain("verify proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit")["action"],
            verify_action)
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit markdown")
            ["audit_format"], "markdown")
        # Prior plain routes keep their own lanes; plan/
        # deliver stay POST-only, plain words never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("deliver proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver",  # noqa: E501
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN"):  # noqa: E501
            self.assertEqual(
                method_gate("GET", gate_action)
                ["http_status"], 405)
        gate = method_gate(
            "GET", audit_action,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit")
        self.assertEqual(gate["http_status"], 405)
        status = verification_fabric("status")
        self.assertIn(audit_action, status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_audit_and_verify(self):
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)
        audit = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean", audit)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=audit)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            delivery_policy=policy)["ok"])
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse)["ok"])  # noqa: E501
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            report["receipts"],
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(
            asked["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _first, worse, _quiet = self._setup()
        report = self._delivered(worse, policy)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET pure-read audit with JSON-encoded evidence.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        _json.dumps(worse),
                    "delivery_policy": _json.dumps(policy),
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        _json.dumps(report["receipts"])}))
        self.assertEqual(status, 200)
        audit = _json.loads(payload)
        self.assertEqual(audit["verdict"], "clean", audit)
        # GET pure-read audit-verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_VERIFY",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(audit)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts":  # noqa: E501
                        report["receipts"]}))
        self.assertEqual(status, 200)
        self.assertEqual(
            _json.loads(payload)["verdict"], "clean")
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                 "text": "proof alert delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVER"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        worse,
                    "delivery_policy": policy,
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW

    def _audits(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        policy, _first, worse, _quiet = base._setup()
        report = base._delivered(worse, policy)
        clean = base._audit(worse, policy, report["receipts"])
        assert clean["verdict"] == "clean", clean
        empty = base._audit(worse, policy, [])
        assert empty["verdict"] == "findings", empty
        return base, policy, worse, report, clean, empty

    def _watch(self, audit=None, **kwargs):
        from nomorals.tools.verification_fabric import (
            watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit)  # noqa: E501
        return watch_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(  # noqa: E501
            audit, now=self.NOW, **kwargs)

    def test_baseline_no_change_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["ack_is_fix"])
        self.assertFalse(first["fixture_is_live"])
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            first["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            first["event_vocabulary"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                first)
        self.assertTrue(verified["valid"], verified)
        second = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(second["event_names"], ["no_change"])
        # Bare prior audit report is a hash-verified baseline.
        third = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=clean)  # noqa: E501
        self.assertEqual(third["event_names"], ["no_change"])
        self.assertEqual(third["previous_hash"],
                         clean["audit_receipt_sha256"])

    def test_new_finding_resolved_and_ack_rate_drop(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("new_finding", worse["event_names"])
        self.assertIn("ack_rate_drop", worse["event_names"])
        drop = next(e for e in worse["events"]
                    if e["event"] == "ack_rate_drop")
        self.assertEqual((drop["was"], drop["now"]), (1.0, 0.0))
        self.assertIn("never a fix", drop["note"])
        better = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=worse)  # noqa: E501
        self.assertIn("finding_resolved",
                      better["event_names"])
        self.assertNotIn("new_finding", better["event_names"])

    def test_dead_letter_growth_sealed_threshold(self):
        base, policy, watch, _r, clean, _e = self._audits()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        chain = None
        for hour in (0, 1, 2):
            out = deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                watch, policy, authorized=True,
                external_authorized=True,
                sender=lambda e: {"status": "failed",
                                  "evidence_label": "live"},
                prior_receipts=chain,
                now=f"2026-01-03T0{hour}:00:00+00:00")
            chain = out["receipts"]
        dead = []
        seen = set()
        for row in chain:
            if row["envelope_sha256"] not in seen:
                seen.add(row["envelope_sha256"])
                dead.append(dict(
                    row, status="dead_letter", live=False,
                    evidence_label=None, provider_ref=None,
                    attempted_at="2026-01-03T02:30:00+00:00"))
        audit_dead = base._audit(
            watch, policy, base._rechain(list(chain) + dead),
            now="2026-01-03T03:00:00+00:00")
        self.assertGreater(audit_dead["dead_lettered"], 0)
        first = self._watch(clean)
        grown = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("dead_letter_growth",
                      grown["event_names"])
        # Sealed threshold above the growth: no event, and
        # the threshold is bound into the spec hash.
        sealed = self._watch(
            audit_dead,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            audit_watch_dead_letter_growth=1000,
            audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         sealed["event_names"])
        self.assertNotEqual(sealed["spec"]["spec_sha256"],
                            grown["spec"]["spec_sha256"])
        self.assertTrue(sealed["spec_changed"])

    def test_fixture_as_live_always_named(self):
        base, policy, watch, _r, clean, _e = self._audits()
        fixture = base._delivered(watch, policy,
                                  label="fixture")
        forged = [dict(r, status="delivered_live", live=True)
                  for r in fixture["receipts"]]
        audit = base._audit(watch, policy,
                            base._rechain(forged))
        self.assertIn("fixture_as_live",
                      audit["findings_by_code"])
        first = self._watch(audit)
        self.assertEqual(first["event_names"][0],
                         "fixture_as_live")
        self.assertIn("baseline", first["event_names"])
        again = self._watch(
            audit,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertIn("fixture_as_live", again["event_names"])
        self.assertNotIn("no_change", again["event_names"])

    def test_rung_down_carries_and_recovered(self):
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        rung = self._watch(
            dict(clean, verdict="findings"),
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertEqual(rung["snapshot"],
                         first["snapshot"])
        self.assertFalse(rung["events"][0]
                         ["comparison_claimed"])
        recovered = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=rung)  # noqa: E501
        self.assertIn("recovered", recovered["event_names"])
        bare = self._watch()
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertIsNone(bare["snapshot"])
        back = self._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=bare)  # noqa: E501
        self.assertEqual(back["event_names"], ["recovered"])

    def test_previous_tamper_and_secret_refused(self):
        import json
        _b, _p, _w, _r, clean, _e = self._audits()
        first = self._watch(clean)
        tampered = json.loads(json.dumps(first))
        tampered["watch_receipt"]["snapshot"][
            "findings_total"] = 99
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=tampered)  # noqa: E501
        with self.assertRaises(ValueError):
            self._watch(
                clean,
                previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=dict(  # noqa: E501
                    clean, verdict="findings"))
        secret = dict(clean, note="sk-" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._watch(secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        with self.assertRaises(ValueError):
            self._watch(clean, audit_watch_ack_rate_drop=2)
        with self.assertRaises(ValueError):
            self._watch(clean,
                        audit_watch_dead_letter_growth=0)

    def test_verify_refuses_forged_authority_and_events(self):
        import json
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        _b, _p, _w, _r, clean, empty = self._audits()
        first = self._watch(clean)
        worse = self._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        receipt = worse["watch_receipt"]
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                receipt)["valid"])
        # Events forged then rehashed still do not re-derive.
        forged = json.loads(json.dumps(receipt))
        forged["events"] = [{"event": "no_change"}]
        forged["event_names"] = ["no_change"]
        body = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = _sha(body)
        # Spec thresholds forged then rehashed: the stale
        # spec seal breaks verification.
        resealed = json.loads(json.dumps(receipt))
        resealed["spec"]["ack_rate_drop"] = 1.0
        body = {k: v for k, v in resealed.items()
                if k != "watch_receipt_sha256"}
        resealed["watch_receipt_sha256"] = _sha(body)
        for bad in (dict(receipt, signed=True),
                    dict(receipt, authority="signed"),
                    dict(receipt,
                         delivery="delivered_live"),
                    forged, resealed):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
                    bad)

    def test_rederived_current_audit(self):
        _b, policy, watch, report, clean, _e = self._audits()
        derived = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy=policy,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=report["receipts"])  # noqa: E501
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["snapshot"]["audit_receipt_sha256"],
            clean["audit_receipt_sha256"])
        underivable = self._watch(
            None, audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=watch,  # noqa: E501
            delivery_policy={"channels": []},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])  # noqa: E501
        self.assertEqual(underivable["event_names"],
                         ["rung_down"])

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"):  # noqa: E501
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
            self.assertTrue(method_gate("GET", action)["ok"])
            self.assertTrue(method_gate(
                "GET", action.upper())["ok"])
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify proof alert delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch "
                        "delivery audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch "
                        "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery audit watch delivery "
                        "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver",
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        for gate_action in (
                "alert_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "watch_deliver",
                "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                "WATCH_DELIVERY_PLAN"):
            self.assertEqual(
                method_gate("GET", gate_action)["http_status"],
                405)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            status["read_actions"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_watch_and_verify(self):
        _b, _p, _w, _r, clean, empty = self._audits()
        first = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=clean,  # noqa: E501
            now=self.NOW)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")["ok"])  # noqa: E501
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit=empty,  # noqa: E501
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first,  # noqa: E501
            now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertIn("new_finding", asked["event_names"])

    def test_endpoint_get_pure_read_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, clean, empty = self._audits()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":  # noqa: E501
                        _json.dumps(clean)}))
        self.assertEqual(status, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        # GET watch vs previous + verify, every casing.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": _json.dumps(empty),  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(first)}))
        self.assertEqual(status, 200)
        worse = _json.loads(payload)
        self.assertIn("new_finding", worse["event_names"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify",  # noqa: E501
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":  # noqa: E501
                        _json.dumps(worse)}))
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # POST parity.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["event_names"],
                         ["baseline"])
        # GET text/plan/deliver stay 405; unknown refused.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                 "text": "proof alert delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch delivery "
                         "audit watch delivery audit watch"},
                {"action":
                 "ALERT_DELIVERY_AUDIT_WATCH_DELIVERY_"
                 "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                 "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVER"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_"
                 "watch_delivery_plan"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit": clean,  # noqa: E501
                    "sender": "mallory"}))
        self.assertEqual(caught.exception.status, 400)


class AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501

    def _setup(self):
        base = AlertDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, policy, _w, _r, clean, empty = base._audits()
        first = base._watch(clean)
        worse = base._watch(
            empty,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        quiet = base._watch(
            clean,
            previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch=first)  # noqa: E501
        assert "new_finding" in worse["event_names"], worse
        assert quiet["event_names"] == ["no_change"], quiet
        return policy, first, worse, quiet

    def _plan(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        return plan_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
            watch, policy, now=self.NOW, **kwargs)

    def _deliver(self, watch, policy, **kwargs):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kwargs.setdefault("now", self.NOW)
        return deliver_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, **kwargs)

    def test_plan_baseline_and_no_change_quiet(self):
        policy, first, _worse, quiet = self._setup()
        plan = self._plan(first, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["action"], self.PLAN)
        self.assertEqual(plan["delivery"],
                         "planned_only_no_external_send")
        self.assertGreater(plan["envelopes_total"], 0)
        self.assertFalse(plan["ack_is_fix"])
        self.assertFalse(plan["fixture_is_live"])
        for envelope in plan["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertTrue(envelope["ack_is_not_fixed"])
            self.assertTrue(envelope["fixture_is_not_live"])
            self.assertFalse(envelope["duplicate_of_delivered"])
            self.assertFalse(envelope["cooldown_active"])
        self.assertNotIn("target_ref", plan["channels"][0])
        hushed = self._plan(quiet, policy)
        self.assertEqual(hushed["envelopes_total"], 0)
        self.assertEqual(
            hushed["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")

    def test_plan_min_severity_named(self):
        policy, first, _w, _q = self._setup()
        plan = self._plan(
            first, dict(policy, min_severity="critical"))
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(plan["decisions"][0]["decision"],
                         "below_min_severity")

    def test_deliver_live_fixture_and_verify(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,  # noqa: E501
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        calls = []

        def sender(envelope):
            calls.append(envelope["envelope_sha256"])
            return {"status": "delivered",
                    "evidence_label": "live",
                    "provider_ref": "live-1"}

        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(report["action"], self.DELIVER)
        self.assertGreater(report["live_deliveries"], 0)
        self.assertEqual(len(calls), report["live_deliveries"])
        self.assertEqual(
            report["delivery"],
            "delivered_live_via_injected_sender")
        self.assertFalse(report["ack_is_fix"])
        self.assertFalse(report["fixture_is_live"])
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_chain(  # noqa: E501
                report["receipts"])["valid"])
        verified = \
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["action"], self.VERIFY)
        for receipt in report["receipts"]:
            self.assertNotIn("target_ref", receipt)
            self.assertTrue(receipt["ack_is_not_fixed"])
            self.assertTrue(receipt["fixture_is_not_live"])
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture",
                              "provider_ref": "fx-1"})
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])

    def test_duplicate_delivered_never_resent(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def sender(envelope):
            calls["n"] += 1
            return {"status": "delivered",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=sender,
            prior_receipts=first["receipts"])
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))

    def test_cooldown_skips_then_expires(self):
        policy, _f, worse, _q = self._setup()
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            cooldown_s=3600)
        attempted = calls["n"]
        self.assertGreater(attempted, 0)
        plan = self._plan(
            worse, policy, prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(plan["cooldown_active"],
                         plan["envelopes_total"])
        second = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"],
            cooldown_s=3600)
        self.assertEqual(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "cooldown_skipped"
            for o in second["outcomes"]))
        third = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=failing,
            prior_receipts=first["receipts"], cooldown_s=0)
        self.assertGreater(calls["n"], attempted)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))
        for bad in (-1, True, "3600"):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=True, sender=failing,
                    cooldown_s=bad)

    def test_strict_authorize_and_no_sender_rung_down(self):
        policy, _f, worse, _q = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: calls.append(e))
            with self.assertRaises(ValueError):
                self._deliver(
                    worse, policy, authorized=True,
                    external_authorized=bad,
                    sender=lambda e: calls.append(e))
        blocked = self._deliver(
            worse, policy, authorized=False,
            external_authorized=True,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"] == "blocked_unauthorized"
            for o in blocked["outcomes"]))
        external = self._deliver(
            worse, policy, authorized=True,
            external_authorized=False,
            sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        self.assertTrue(all(
            o["status"]
            == "blocked_external_authorization_required"
            for o in external["outcomes"]))
        rung = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True, sender=None)
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(rung["delivery"],
                         "no_live_delivery_claimed")
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in rung["outcomes"]))

    def test_sender_failure_exception_invalid_named(self):
        policy, _f, worse, _q = self._setup()

        def raising(envelope):
            raise RuntimeError("channel down")

        cases = [
            (raising, "rung_down_sender_exception"),
            (lambda e: {"status": "failed",
                        "evidence_label": "fixture"},
             "failed"),
            (lambda e: {"status": "delivered"},
             "rung_down_sender_result_invalid"),
            (lambda e: "delivered",
             "rung_down_sender_result_invalid"),
        ]
        for sender, expected in cases:
            report = self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=sender)
            self.assertEqual(report["live_deliveries"], 0)
            self.assertTrue(all(
                o["status"] == expected
                for o in report["outcomes"]), report)
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender="mallory")

    def test_tampered_watch_and_chain_refused(self):
        import copy
        policy, _f, worse, _q = self._setup()
        tampered = copy.deepcopy(worse)
        tampered["watch_receipt"]["events"] = [
            {"event": "no_change"}]
        with self.assertRaises(ValueError):
            self._plan(tampered, policy)
        secret = dict(policy, detail="token=" + "e" * 24)
        with self.assertRaises(ValueError) as ctx:
            self._plan(worse, secret)
        self.assertNotIn("e" * 24, str(ctx.exception))
        report = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        broken = copy.deepcopy(report["receipts"])
        broken[0]["status"] = "delivered_live"
        with self.assertRaises(ValueError):
            self._deliver(
                worse, policy, authorized=True,
                external_authorized=True, sender=None,
                prior_receipts=broken)

    def test_verify_refuses_forged_claims(self):
        import copy
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery)  # noqa: E501
        policy, _f, worse, _q = self._setup()
        fixture = self._deliver(
            worse, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "fixture"})
        self.assertTrue(
            verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                fixture)["valid"])
        forged = copy.deepcopy(fixture)
        for receipt in forged["receipts"]:
            receipt["status"] = "delivered_live"
            receipt["live"] = True
        prev = "genesis"
        for receipt in forged["receipts"]:
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        for bad in (
                forged,
                dict(fixture, signed=True),
                dict(fixture, authority="signed"),
                dict(fixture, ack_is_fix=True),
                dict(fixture, fixture_is_live=True),
                dict(fixture,
                     delivery=
                     "delivered_live_via_injected_sender"),
                dict(fixture, live_deliveries=99)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(  # noqa: E501
                    bad)

    def test_surface_plain_words_and_method_gate(self):
        from nomorals.tools.verification_fabric import (
            EXECUTE_ACTIONS, READ_ACTIONS, method_gate,
            resolve_action)
        for action in (self.PLAN, self.VERIFY):
            self.assertIn(action, READ_ACTIONS)
            self.assertNotIn(action, EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, EXECUTE_ACTIONS)
        self.assertTrue(method_gate("GET", self.VERIFY)["ok"])
        self.assertTrue(method_gate(
            "GET", self.VERIFY.upper())["ok"])
        for action in (self.PLAN, self.DELIVER,
                       self.PLAN.upper(),
                       self.DELIVER.upper()):
            self.assertEqual(
                method_gate("GET", action)["http_status"], 405)
        phrase = ("proof alert delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery")
        self.assertEqual(
            parse_plain(phrase + " plan")["action"], self.PLAN)
        # Plain deliver words plan only, never send.
        self.assertEqual(
            parse_plain("deliver " + phrase)["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain("verify " + phrase)["action"],
            self.VERIFY)
        # Prior plain routes keep their own lanes.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain("verify tool alert_helper")["action"],
            "run")
        self.assertFalse(resolve_action(
            self.DELIVER,
            "proof alert delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch delivery "
            "audit watch delivery audit watch")["ok"])
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_statuses",  # noqa: E501
            status["bounds"])

    def test_surface_dispatch_plan_deliver_verify(self):
        policy, _f, worse, _q = self._setup()
        plan = verification_fabric(
            self.PLAN,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(plan["ok"], plan)
        self.assertGreater(plan["envelopes_total"], 0)
        # Surface has no sender: deliver rung-downs named.
        report = verification_fabric(
            self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, authorized=True,
            external_authorized=True, now=self.NOW)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        verified = verification_fabric(
            self.VERIFY,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report)  # noqa: E501
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verification_fabric(self.VERIFY)["ok"])
        self.assertFalse(verification_fabric(
            self.PLAN, delivery_policy=policy)["ok"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery plan",
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=worse,  # noqa: E501
            delivery_policy=policy, now=self.NOW)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.PLAN)

    def test_endpoint_get_verify_post_deliver_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, _f, worse, _q = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy}))
        self.assertEqual(status, 200)
        self.assertGreater(
            _json.loads(payload)["envelopes_total"], 0)
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "rung_down_no_sender_injected"
            for o in report["outcomes"]))
        for action in (self.VERIFY, self.VERIFY.upper()):
            status, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report":  # noqa: E501
                            _json.dumps(report)}))
            self.assertEqual(status, 200)
            self.assertTrue(_json.loads(payload)["valid"])
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report": report}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER.upper()},
                {"action": self.VERIFY,
                 "text": "proof alert delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405)
        for body in (
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "sender": "mallory"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": worse,  # noqa: E501
                 "delivery_policy": policy,
                 "authorized": "yes"}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("POST", body=body))
            self.assertEqual(caught.exception.status, 400)
