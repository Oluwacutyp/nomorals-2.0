"""Verification fabric: contract/property/fuzz/mutation/minimize
harness. Fixture runners only here; proof levels are derived,
never caller-mintable. Striker Breaker regressions F1-F8 each have
a named test class below."""

import inspect
import time
import unittest
from types import SimpleNamespace

from nomorals.tools import verification_fabric as fabric
from nomorals.tools.verification_fabric import (
    chain_receipts, contract_check, fuzz_tool, generate_cases,
    method_gate, minimize_case, mutate_contracts, normalize_spec,
    parse_plain, resolve_action, run_cases, safety_class,
    verification_fabric, verify_chain,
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


if __name__ == "__main__":
    unittest.main()
