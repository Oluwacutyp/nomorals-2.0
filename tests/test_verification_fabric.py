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


class AlertDeliveryAuditWatchDeliveryHardeningTests(
        unittest.TestCase):
    """Cooldown/retry/renderers/proof successor on #164."""

    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self, **policy_over):
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        policy = dict(policy, **policy_over)
        return policy, watch

    def _deliver(self, watch, policy, sender, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        return deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    def test_masked_renderers_no_raw_target_in_plan(self):
        from nomorals.tools.verification_fabric import (
            plan_alert_delivery_audit_watch_delivery)
        policy, watch = self._setup()
        plan = plan_alert_delivery_audit_watch_delivery(
            watch, policy, now=self.NOW)
        self.assertGreater(plan["envelopes_total"], 0)
        for envelope in plan["envelopes"]:
            self.assertNotIn("target_ref", envelope)
            self.assertIn("***", envelope["target_masked"])
            self.assertIn(envelope["renderer"],
                          ("plain_text", "json",
                           "plain_short"))
            self.assertNotIn("team-room-ref",
                             str(envelope["rendered"]))
            self.assertNotIn("oncall-ref",
                             str(envelope["rendered"]))
        for channel in plan["channels"]:
            self.assertNotIn("target_ref", channel)
            self.assertIn("***", channel["target_masked"])
        self.assertEqual(
            plan["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])

    def test_cooldown_suppression_prior_delivery(self):
        policy, watch = self._setup(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        # Same instant, prior report rides as prior_delivery:
        # every envelope cooldown-suppressed, sender idle.
        second = self._deliver(
            watch, policy, failing,
            prior_delivery=first)
        self.assertEqual(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "suppressed_cooldown"
            for o in second["outcomes"]))
        self.assertTrue(all(
            o["proof_level"] == "encoded"
            for o in second["outcomes"]))
        # After the cooldown window the sender is called.
        from datetime import datetime, timedelta, timezone
        later = (datetime.fromisoformat(self.NOW)
                 + timedelta(seconds=3601)).isoformat()
        third = self._deliver(
            watch, policy, failing,
            prior_delivery=second, now=later)
        self.assertGreater(calls["n"], sent)
        self.assertTrue(all(
            o["status"] == "failed"
            for o in third["outcomes"]))

    def test_duplicate_beats_cooldown_and_prior_mismatch(self):
        policy, watch = self._setup(cooldown_s=3600)
        sender = lambda e: {"status": "acked",  # noqa: E731
                            "evidence_label": "live"}
        first = self._deliver(watch, policy, sender)
        second = self._deliver(
            watch, policy, sender, prior_delivery=first)
        self.assertTrue(all(
            o["status"] == "duplicate_skipped"
            for o in second["outcomes"]))
        with self.assertRaises(ValueError):
            self._deliver(
                watch, policy, sender,
                prior_receipts=[],
                prior_delivery=first)

    def test_bounded_retry_injected_clock_dead_letter(self):
        policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        ticks = {"t": 1_800_000_000}

        def clock():
            ticks["t"] += 10
            return ticks["t"]

        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            self.assertIn("target_ref", envelope)
            self.assertIn("attempt", envelope)
            if envelope["attempt"] < 3:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "ack-1"}

        report = self._deliver(
            watch, policy, flaky, clock=clock)
        self.assertTrue(all(
            o["status"] == "delivered_live"
            and o["proof_level"] == "acked"
            and o["attempts"] == 3
            for o in report["outcomes"]))
        self.assertTrue(report["retry_plan"])
        self.assertEqual(
            {r["backoff_s"] for r in report["retry_plan"]},
            {60, 120})
        self.assertTrue(all(
            r["retry_at"] for r in report["retry_plan"]))
        # Exhaustion dead-letters, never claims delivered.
        dead = self._deliver(
            watch, policy,
            lambda e: {"status": "failed",
                       "evidence_label": "live"},
            clock=clock)
        self.assertTrue(all(
            o["status"] == "dead_letter"
            for o in dead["outcomes"]))
        self.assertEqual(dead["live_deliveries"], 0)
        for bad in (0, 6, True, "3"):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, dict(policy, max_attempts=bad),
                    flaky)

    def test_proof_levels_distinct(self):
        policy, watch = self._setup()
        cases = [
            ("handed_off", "handed_off", "handed_off"),
            ("received", "received", "received"),
            ("delivered", "delivered_live", "received"),
            ("acked", "delivered_live", "acked"),
        ]
        for sender_status, status, level in cases:
            report = self._deliver(
                watch, policy,
                lambda e, s=sender_status: {
                    "status": s, "evidence_label": "live"})
            self.assertTrue(all(
                o["status"] == status
                and o["proof_level"] == level
                for o in report["outcomes"]), sender_status)
            self.assertTrue(report["ack_is_not_fixed"])
            self.assertFalse(report["fixed_claimed"])
        # handed_off/received alone claim no live delivery.
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "handed_off",
                       "evidence_label": "live"})
        self.assertEqual(report["live_deliveries"], 0)
        self.assertEqual(report["delivery"],
                         "no_live_delivery_claimed")

    def test_fixture_policy_never_live(self):
        policy, watch = self._setup(fixture=True)
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        self.assertEqual(report["live_deliveries"], 0)
        self.assertTrue(all(
            o["status"] == "failed" and o["fixture"]
            and not o["live"]
            for o in report["outcomes"]))
        self.assertTrue(all(
            "fixture_as_live_refused" in o["detail"]
            for o in report["outcomes"]))
        fixture = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "fixture"})
        self.assertGreater(fixture["fixture_deliveries"], 0)
        self.assertEqual(fixture["live_deliveries"], 0)

    def test_strict_authorize_and_policy_bounds(self):
        policy, watch = self._setup()
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch,
            plan_alert_delivery_audit_watch_delivery)
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                deliver_alert_delivery_audit_watch(
                    watch, policy, authorized=bad,
                    external_authorized=True,
                    sender=lambda e: None, now=self.NOW)
        for over in ({"cooldown_s": -1},
                     {"cooldown_s": 86_401},
                     {"retry_backoff_s": 3_601},
                     {"fixture": "yes"},
                     {"unknown_bound": 1}):
            with self.assertRaises(ValueError):
                plan_alert_delivery_audit_watch_delivery(
                    watch, dict(policy, **over),
                    now=self.NOW)

    def test_verify_rederives_and_refuses_forgery(self):
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery)
        policy, watch = self._setup(
            cooldown_s=60, max_attempts=2)
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        verified = verify_alert_delivery_audit_watch_delivery(
            report, audit_watch_receipt=watch,
            policy=policy, now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, scheduler_claimed=True)):
            with self.assertRaises(ValueError):
                verify_alert_delivery_audit_watch_delivery(
                    forged)
        # Wrong policy does not re-derive the envelopes.
        other = dict(policy)
        other["channels"] = [dict(
            policy["channels"][0],
            target_ref="other-room-ref")]
        with self.assertRaises(ValueError):
            verify_alert_delivery_audit_watch_delivery(
                report, audit_watch_receipt=watch,
                policy=other, now=self.NOW)
        with self.assertRaises(ValueError):
            verify_alert_delivery_audit_watch_delivery(
                report, policy=policy)

    def test_partial_and_sender_secret_withheld(self):
        policy, watch = self._setup()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, mixed)
        if len(report["outcomes"]) > 1:
            self.assertTrue(report["partial_delivery"])
        self.assertNotIn("c" * 24, str(report))

        def raising(envelope):
            raise RuntimeError("token=" + "d" * 24)

        rung = self._deliver(watch, policy, raising)
        self.assertNotIn("d" * 24, str(rung))
        self.assertTrue(all(
            o["status"] == "rung_down_sender_exception"
            for o in rung["outcomes"]))

    def test_surface_endpoint_post_only_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        policy, watch = self._setup(cooldown_s=3600)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_deliver",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    "watch_delivery_now": self.NOW}))
        self.assertEqual(status, 200)
        report = _json.loads(payload)
        # Prior rides POST body; no sender on surface.
        status, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_plan",
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "watch_delivery_prior": report,
                    "watch_delivery_now": self.NOW}))
        self.assertEqual(status, 200)
        plan = _json.loads(payload)
        self.assertNotIn("'target_ref':",
                         str(plan["envelopes"]))
        self.assertNotIn("team-room-ref",
                         str(plan["envelopes"]))
        # Prior/now on GET: 405, never query evidence.
        for field in ("watch_delivery_prior",
                      "watch_delivery_now"):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action":
                            "alert_delivery_audit_watch_"
                            "delivery_verify",
                        field: "{}"}))
            self.assertEqual(caught.exception.status, 405,
                             field)
        # Plain words still plan only, never send.
        self.assertEqual(
            parse_plain("proof alert delivery audit watch "
                        "delivery cooldown retry")
            ["action"],
            "alert_delivery_audit_watch_delivery_plan")


class AlertDeliveryAuditWatchDeliveryHardeningAuditTests(
        unittest.TestCase):
    """Hardening-audit successor stacked on #182.

    Distinct action names from the parallel #173/#178
    delivery-audit chain: this audit verifies the hardening
    semantics (cooldown, retry/clock, masking, proof
    ordering, fixture cap, ack != fixed) themselves.
    """

    NOW = AlertDeliveryAuditTests.NOW

    def _setup(self, **policy_over):
        base = AlertDeliveryAuditWatchDeliveryTests()
        _digest, policy, watch = base._new_finding_watch()
        return dict(policy, **policy_over), watch

    def _deliver(self, watch, policy, sender, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        return deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    def _audit(self, report, **kw):
        from nomorals.tools.verification_fabric import (
            audit_alert_delivery_audit_watch_delivery_hardening)
        return audit_alert_delivery_audit_watch_delivery_hardening(
            report, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rechain(report):
        # Recompute chain + report receipt after a forge so
        # the audit must catch the semantics, not the hash.
        from nomorals.tools.verification_fabric import _sha
        prev = "genesis"
        for index, receipt in enumerate(report["receipts"]):
            receipt["seq"] = index + 1
            receipt["prev_receipt_sha256"] = prev
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            receipt["receipt_sha256"] = _sha(body)
            prev = receipt["receipt_sha256"]
        report["chain_head_sha256"] = prev
        counts = {}
        for outcome in report["outcomes"]:
            counts[outcome["status"]] = counts.get(
                outcome["status"], 0) + 1
        report["outcome_counts"] = counts
        report["live_deliveries"] = counts.get(
            "delivered_live", 0)
        report["fixture_deliveries"] = counts.get(
            "delivered_fixture", 0)
        delivered = sum(counts.get(s, 0) for s in (
            "delivered_live", "delivered_fixture",
            "handed_off", "received"))
        report["partial_delivery"] = bool(
            delivered and delivered < len(report["outcomes"]))
        report["delivery"] = (
            "delivered_live_via_injected_sender"
            if counts.get("delivered_live")
            else "no_live_delivery_claimed")
        report["report_receipt_sha256"] = _sha({
            "plan": report["plan_receipt_sha256"],
            "outcomes": report["outcomes"],
            "retry_plan": report.get("retry_plan") or [],
            "partial_delivery": report["partial_delivery"],
            "chain_head": prev})
        return report

    def _copy(self, report):
        import copy
        return copy.deepcopy(report)

    def test_clean_audit_and_verify_rederives(self):
        policy, watch = self._setup(
            cooldown_s=3600, max_attempts=3,
            retry_backoff_s=60)
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        audit = self._audit(
            report, audit_watch_receipt=watch,
            policy=policy, now=self.NOW)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertEqual(
            audit["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit")
        from nomorals.tools.verification_fabric import (
            verify_alert_delivery_audit_watch_delivery_hardening_audit)
        verified = verify_alert_delivery_audit_watch_delivery_hardening_audit(
            audit, report=report,
            audit_watch_receipt=watch, policy=policy,
            now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_cooldown_suppression_justified_and_unjustified(self):
        policy, watch = self._setup(cooldown_s=3600)
        failing = lambda e: {"status": "failed",  # noqa: E731
                             "evidence_label": "live"}
        first = self._deliver(watch, policy, failing)
        second = self._deliver(
            watch, policy, failing, prior_delivery=first)
        self.assertTrue(all(
            o["status"] == "suppressed_cooldown"
            for o in second["outcomes"]))
        self.assertTrue(
            self._audit(second)["clean"],
            self._audit(second)["findings"])
        # Forge: claim suppression with no prior attempt.
        forged = self._copy(first)
        forged["receipts"][0]["status"] = \
            "suppressed_cooldown"
        forged["receipts"][0]["detail"] = \
            "cooldown: claimed"
        forged["receipts"][0]["attempt"] = 0
        forged["receipts"][0]["proof"] = {
            "encoded": True, "handed_off": False,
            "received": False, "acked": False,
            "level": "encoded"}
        forged["outcomes"][0]["status"] = \
            "suppressed_cooldown"
        forged["outcomes"][0]["proof_level"] = "encoded"
        audit = self._audit(self._rechain(forged))
        self.assertIn("cooldown_suppression_unjustified",
                      self._codes(audit))

    def test_cooldown_violation_sender_called(self):
        policy, watch = self._setup(cooldown_s=3600)
        failing = lambda e: {"status": "failed",  # noqa: E731
                             "evidence_label": "live"}
        first = self._deliver(watch, policy, failing)
        second = self._deliver(
            watch, policy, failing, prior_delivery=first)
        # Forge the suppressed receipt into a fresh attempt
        # inside the cooldown window for a new envelope.
        forged = self._copy(second)
        row = forged["receipts"][-1]
        row["status"] = "failed"
        row["attempt"] = 1
        row["envelope_sha256"] = "a" * 64
        forged["outcomes"][0]["status"] = "failed"
        audit = self._audit(self._rechain(forged))
        self.assertIn("cooldown_violation_sender_called",
                      self._codes(audit))

    def test_retry_bounds_clock_and_dead_letter(self):
        policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        dead = self._deliver(
            watch, policy,
            lambda e: {"status": "failed",
                       "evidence_label": "live"})
        self.assertTrue(self._audit(dead)["clean"],
                        self._audit(dead)["findings"])
        # Tampered retry_at breaks the clock arithmetic.
        forged = self._copy(dead)
        forged["receipts"][0]["retry_at"] = self.NOW
        audit = self._audit(self._rechain(forged))
        self.assertIn("retry_clock_inconsistent",
                      self._codes(audit))
        # A bound below the recorded attempts is exceeded.
        forged = self._copy(dead)
        forged["policy"]["max_attempts"] = 1
        audit = self._audit(self._rechain(forged))
        self.assertIn("retry_bound_exceeded",
                      self._codes(audit))
        # Dropping the dead-letter receipt is named.
        forged = self._copy(dead)
        forged["receipts"] = [
            r for r in forged["receipts"]
            if r["status"] != "dead_letter"]
        audit = self._audit(self._rechain(forged))
        self.assertIn("dead_letter_missing",
                      self._codes(audit))

    def test_masked_targets_no_raw_echo(self):
        policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        self.assertNotIn("team-room-ref", str(report))
        forged = self._copy(report)
        forged["receipts"][0]["target_ref"] = "team-room-ref"
        audit = self._audit(self._rechain(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertNotIn("team-room-ref", str(audit))
        forged = self._copy(report)
        forged["receipts"][0]["target_masked"] = \
            "ops-team@example.com"
        audit = self._audit(self._rechain(forged))
        self.assertTrue(
            "masked_target_raw_echo" in self._codes(audit)
            or "envelope_hash_mismatch"
            in self._codes(audit), self._codes(audit))
        self.assertNotIn("ops-team@example.com", str(audit))
        forged = self._copy(report)
        forged["receipts"][0]["renderer"] = "json"
        audit = self._audit(self._rechain(forged))
        self.assertTrue(
            "renderer_mismatch" in self._codes(audit)
            or "envelope_hash_mismatch"
            in self._codes(audit), self._codes(audit))

    def test_proof_level_ordering(self):
        policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "handed_off",
                       "evidence_label": "live"})
        self.assertTrue(self._audit(report)["clean"])
        forged = self._copy(report)
        forged["receipts"][0]["proof"] = {
            "encoded": True, "handed_off": False,
            "received": False, "acked": True,
            "level": "acked"}
        audit = self._audit(self._rechain(forged))
        self.assertIn("proof_level_ordering_violation",
                      self._codes(audit))
        # Unsent receipt claiming handed_off proof.
        rung = self._deliver(watch, policy, None) \
            if False else None
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch)
        rung = deliver_alert_delivery_audit_watch(
            watch, policy, authorized=True,
            external_authorized=True, sender=None,
            now=self.NOW)
        self.assertTrue(self._audit(rung)["clean"],
                        self._audit(rung)["findings"])
        forged = self._copy(rung)
        forged["receipts"][0]["proof"]["handed_off"] = True
        forged["receipts"][0]["proof"]["level"] = \
            "handed_off"
        audit = self._audit(self._rechain(forged))
        self.assertIn("proof_level_ordering_violation",
                      self._codes(audit))

    def test_fixture_capped_and_ack_not_fixed(self):
        policy, watch = self._setup(fixture=True)
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "fixture"})
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(report["live_deliveries"], 0)
        forged = self._copy(report)
        forged["receipts"][0]["live"] = True
        forged["receipts"][0]["status"] = "delivered_live"
        forged["outcomes"][0]["status"] = "delivered_live"
        forged["outcomes"][0]["live"] = True
        audit = self._audit(self._rechain(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        audit = self._audit(self._rechain(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))
        self.assertIn("forged_authority_claim",
                      self._codes(audit))
        self.assertFalse(audit["fixed_claimed"])

    def test_secret_no_echo_and_chain_broken(self):
        policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        forged = self._copy(report)
        forged["note"] = "token=" + "f" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        self.assertNotIn("f" * 24, str(audit))
        forged = self._copy(report)
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(forged)
        self.assertTrue(
            "chain_head_mismatch" in self._codes(audit)
            or "report_receipt_mismatch"
            in self._codes(audit), self._codes(audit))

    def test_verify_refuses_closed_vocabulary_forgery(self):
        policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        audit = self._audit(report)
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_hardening_audit)
        for mutate in (
                lambda a: a.update(clean=False),
                lambda a: a.update(fixed_claimed=True),
                lambda a: a["findings"].append({
                    "code": "made_up_finding",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}),
                lambda a: a.update(
                    severity_counts={"critical": 9})):
            forged = self._copy(audit["hardening_audit_receipt"])
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "audit_receipt_sha256"}
            forged["audit_receipt_sha256"] = _sha(core)
            verified = verify_alert_delivery_audit_watch_delivery_hardening_audit(
                forged)
            self.assertFalse(verified["valid"], forged)
        with self.assertRaises(ValueError):
            self._audit({"format": "nope"})

    def test_surface_plain_endpoint_get_pure_read(self):
        import json as _json
        policy, watch = self._setup(cooldown_s=3600)
        report = self._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch "
                "delivery hardening audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery audit watch "
                "delivery hardening audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_verify")
        # Parallel-chain words keep their own actions.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch "
                "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        out = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit",
            watch_delivery_report=report)
        self.assertTrue(out["clean"], out)
        status = verification_fabric("status")
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "watch_delivery_hardening_audit_findings"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit",
                    "watch_delivery_report": report}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"])
        # GET pure-read parity with capped JSON evidence.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit_verify",
                    "watch_delivery_hardening_audit_receipt":
                        _json.dumps(
                            audit["hardening_audit_receipt"]),
                    "watch_delivery_report":
                        _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Prior/now still POST-only on the audit surface.
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit",
                    "watch_delivery_prior": "{}"}))
        self.assertEqual(caught.exception.status, 405)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchTests(
        unittest.TestCase):
    """Hardening audit-watch successor stacked on #196."""

    NOW = AlertDeliveryAuditTests.NOW

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditTests()

    def _clean_audit(self):
        base = self._base()
        policy, watch = base._setup(
            cooldown_s=3600, max_attempts=3,
            retry_backoff_s=60)
        report = base._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "live"})
        audit = base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        return base, policy, watch, report, audit

    def _dirty_audit(self, **forge):
        base, policy, watch, report, _audit = \
            self._clean_audit()
        forged = base._copy(report)
        for key, value in forge.items():
            forged[key] = value
        return base, base._audit(base._rechain(forged))

    def _watch(self, audit=None, **kw):
        from nomorals.tools.verification_fabric import (
            verification_fabric)
        return verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch",
            watch_delivery_hardening_audit_receipt=audit,
            **kw)

    def test_baseline_no_change_and_verify(self):
        _b, _p, _w, _r, audit = self._clean_audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertTrue(first["valid"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, previous_hardening_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        from nomorals.tools.verification_fabric import (
            verification_fabric)
        verified = verification_fabric(
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_verify",
            hardening_audit_watch_receipt=second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the hardening-audit receipt.
        third = self._watch(
            audit, previous_hardening_audit_watch=audit)
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _b, _p, _w, report, audit = self._clean_audit()
        from_report = self._watch(
            watch_delivery_report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        recovered = self._watch(
            audit, previous_hardening_audit_watch=rung)
        self.assertIn("recovered", recovered["event_names"])
        # Tampered current audit is rung-down, never compared.
        bad = self._base()._copy(
            audit["hardening_audit_receipt"])
        bad["clean"] = False
        self.assertEqual(
            self._watch(bad)["event_names"], ["rung_down"])

    def test_new_finding_growth_and_resolved(self):
        _b, _p, _w, _r, clean = self._clean_audit()
        first = self._watch(clean)
        _base, dirty = self._dirty_audit(
            ack_is_not_fixed=False, fixed_claimed=True)
        self.assertFalse(dirty["clean"])
        second = self._watch(
            dirty, previous_hardening_audit_watch=first)
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])
        self.assertFalse(second["valid"])
        third = self._watch(
            clean, previous_hardening_audit_watch=second)
        self.assertIn("finding_resolved",
                      third["event_names"])
        # Sealed growth threshold above the change stays
        # quiet on finding_growth (new_finding still gated).
        fourth = self._watch(
            dirty, previous_hardening_audit_watch=first,
            hardening_audit_watch_finding_growth=100)
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        policy, watch = base._setup(fixture=True)
        report = base._deliver(
            watch, policy,
            lambda e: {"status": "acked",
                       "evidence_label": "fixture"})
        forged = base._copy(report)
        forged["receipts"][0]["live"] = True
        forged["receipts"][0]["status"] = "delivered_live"
        forged["outcomes"][0]["status"] = "delivered_live"
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rechain(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(
            audit, previous_hardening_audit_watch=first)
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _b, _p, _w, _r, audit = self._clean_audit()
        first = self._watch(audit)
        tampered = self._base()._copy(
            first["hardening_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(
            audit, previous_hardening_audit_watch=tampered)
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._base()._copy(
            audit["hardening_audit_receipt"])
        forged["fixed_claimed"] = True
        self.assertFalse(self._watch(
            audit,
            previous_hardening_audit_watch=forged)["ok"])
        self.assertFalse(self._watch(
            audit,
            previous_hardening_audit_watch={
                "format": "x"})["ok"])

    def test_sealed_spec_thresholds_strict(self):
        _b, _p, _w, _r, audit = self._clean_audit()
        for kw in (
                {"hardening_audit_watch_finding_growth": 0},
                {"hardening_audit_watch_finding_growth": "2"},
                {"hardening_audit_watch_finding_growth": True},
                {"hardening_audit_watch_finding_severities":
                 "critical,critical"},
                {"hardening_audit_watch_finding_severities":
                 "bogus"},
                {"hardening_audit_watch_label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, hardening_audit_watch_label="nightly",
            hardening_audit_watch_finding_severities=
            "critical,high,medium")
        self.assertEqual(labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _b, _p, _w, _r, audit = self._clean_audit()
        first = self._watch(audit)
        from nomorals.tools.verification_fabric import (
            _sha,
            verify_alert_delivery_audit_watch_delivery_hardening_audit_watch)
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r["spec"].update(finding_growth=9),
                lambda r: r.update(event_names=["no_change"]),
                lambda r: r["snapshot"].update(clean=False)):
            forged = self._base()._copy(
                first["hardening_audit_watch_receipt"])
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = _sha(core)
            verified = verify_alert_delivery_audit_watch_delivery_hardening_audit_watch(
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_below_severity_new_is_named_not_gated(self):
        _b, _p, _w, _r, clean = self._clean_audit()
        first = self._watch(clean)
        # legacy_receipt_unhardened is medium: below the
        # default critical,high gate.
        base, dirty = self._dirty_audit()
        forged_codes = [f["code"] for f in dirty["findings"]]
        self.assertEqual(forged_codes, [])
        report_audit = dirty
        second = self._watch(
            report_audit,
            previous_hardening_audit_watch=first,
            hardening_audit_watch_finding_severities="medium")
        self.assertEqual(second["event_names"], ["no_change"])

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch")
            ["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_verify")
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "hardening audit")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_plan")
        from nomorals.tools.verification_fabric import (
            verification_fabric)
        status = verification_fabric("status")
        self.assertIn(
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch", status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"]["hardening_audit_watch_events"])
        asked = verification_fabric(
            "ask",
            text="proof alert delivery hardening audit watch")
        self.assertEqual(asked["event_names"], ["rung_down"])

    def test_endpoint_get_pure_read(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _p, _w, _r, audit = self._clean_audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch",
                    "watch_delivery_hardening_audit_receipt":
                        _json.dumps(
                            audit["hardening_audit_receipt"]),
                    "hardening_audit_watch_label": "nightly",
                    "hardening_audit_watch_finding_growth":
                        "2"}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch_verify",
                    "hardening_audit_watch_receipt":
                        _json.dumps(
                            first["hardening_audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Prior/now still POST-only on the watch surface.
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action":
                        "alert_delivery_audit_watch_"
                        "delivery_hardening_audit_watch",
                    "watch_delivery_prior": "{}"}))
        self.assertEqual(caught.exception.status, 405)



class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryTests(
        unittest.TestCase):
    """Hardening audit-watch delivery stacked on #204."""

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "hardening_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_verify")

    def _setup(self, **policy_over):
        base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchTests()
        _b, policy, _w, _r, audit = base._clean_audit()
        watch = base._watch(audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return base, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN, hardening_audit_watch_receipt=watch,
            delivery_policy=policy,
            hardening_watch_delivery_now=self.NOW, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    def test_plan_masked_no_change_quiet(self):
        base, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"], "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        # no_change is quiet.
        _b, _p, _w, _r, audit = base._clean_audit()
        second = base._watch(
            audit, previous_hardening_audit_watch=watch)
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_refused(self):
        base, policy, watch = self._setup()
        tampered = base._base()._copy(
            watch["hardening_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy, sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, policy, watch = self._setup(fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_report=report,
            hardening_audit_watch_receipt=watch,
            delivery_policy=policy,
            hardening_watch_delivery_now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_report=forged)
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening "
                "audit watch")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery")["action"],
            self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    "hardening_watch_delivery_now":
                        self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_report":
                        _json.dumps(report),
                    "hardening_audit_watch_receipt":
                        _json.dumps(
                            watch[
                                "hardening_audit_watch_receipt"]),
                    "delivery_policy": _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 "hardening_watch_delivery_prior": "{}"},
                {"action": self.VERIFY,
                 "hardening_watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Hardening-watch delivery audit stacked on #220."""

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_audit_verify")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, policy, watch = base._setup(**policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT,
            hardening_watch_delivery_report=report, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_report=report)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report, hardening_audit_watch_receipt=watch,
            delivery_policy=policy,
            hardening_watch_delivery_now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report, hardening_audit_watch_receipt=watch,
            delivery_policy=other,
            hardening_watch_delivery_now=self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _b, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        # Cooldown-suppressed report audits clean too.
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=supersecretvalue123"
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("supersecretvalue123", str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[
            "hardening_watch_delivery_audit_receipt"]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery")["action"],
            self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery "
                "hardening audit watch delivery")["action"],
            self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    "hardening_watch_delivery_report":
                        _json.dumps(report),
                    "hardening_audit_watch_receipt":
                        _json.dumps(
                            watch[
                                "hardening_audit_watch_receipt"]),
                    "delivery_policy": _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_receipt":
                        _json.dumps(audit[
                            "hardening_watch_delivery_"
                            "audit_receipt"]),
                    "hardening_watch_delivery_report":
                        _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)



class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch stacked on #233."""

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_verify")
    PREV = "previous_hardening_watch_delivery_audit_watch"

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_"
            "finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_"
            "finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_"
                  "watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = "hardening_watch_delivery_audit_watch_"
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery "
                "hardening audit watch delivery "
                "audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_receipt"]),
                    "hardening_watch_delivery_audit_"
                    "watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery on #242."""

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "hardening_audit_watch_delivery_"
               "audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_"
             "delivery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_"
            "delivery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening "
                "audit watch delivery audit watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_"
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_receipt": _json.dumps(
                        watch["hardening_watch_delivery_"
                              "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery audit
    stacked on #254."""

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_verify")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_"
               "delivery_audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery "
                "hardening audit watch delivery audit "
                "watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_"
                            "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)



class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery audit-watch delivery on #289."""

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "hardening_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_delivery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt": _json.dumps(
                        watch["hardening_watch_delivery_"
                              "audit_watch_delivery_"
                              "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery audit
    stacked on #304."""

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_delivery_audit_verify")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_"
               "audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery "
                "hardening audit watch delivery audit "
                "watch delivery audit watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery_audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery
    audit-watch delivery audit-watch stacked on #316."""

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_verify")
    PREV = ("previous_hardening_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_"
                  "watch_delivery_audit_watch_"
                  "delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery "
                "hardening audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt"]),
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit_receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit_receipt"],
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


if __name__ == "__main__":
    unittest.main()


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery
    audit-watch stacked on #273."""

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_verify")
    PREV = ("previous_hardening_watch_delivery_"
            "audit_watch_delivery_audit_watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_"
                  "watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery "
                "hardening audit watch delivery "
                "audit watch delivery audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_receipt"]),
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt": _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "receipt"],
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery on #333."""

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_"
               "hardening_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_"
             "audit_watch_delivery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_"
              "audit_watch_delivery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt": _json.dumps(
                        watch["hardening_watch_delivery_"
                              "audit_watch_delivery_"
                              "audit_watch_delivery_"
                              "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery
    audit-watch delivery audit stacked on #342."""

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_verify")
    REPORT = ("hardening_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_"
              "audit_watch_delivery_report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery "
                "hardening audit watch delivery audit "
                "watch delivery audit watch delivery "
                "audit watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_delivery_"
                    "audit_watch_receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_delivery_"
                            "audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    """Hardening-watch delivery audit-watch delivery
    audit-watch delivery audit-watch delivery
    audit-watch stacked on #366."""

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_"
             "hardening_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_"
             "audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_"
              "hardening_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_"
              "audit_watch_verify")
    PREV = ("previous_hardening_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_"
                  "watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery "
                "hardening audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening "
                "audit watch delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit_watch_receipt"]),
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_"
                 "hardening_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_"
                 "now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit_watch_"
                          "delivery_audit_receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch_"
                        "delivery_audit_watch_receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_receipt":
                    audit["hardening_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_delivery_audit_watch_"
                          "delivery_audit_receipt"],
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery audit-watch " \
    "delivery on #385."

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "verify")
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch_" \
           "delivery_audit_watch_delivery_audit_watch_delivery_" \
           "audit_watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "receipt": _json.dumps(
                        watch["hardening_watch_delivery_audit_watch_delivery_audit_" \
                              "watch_delivery_audit_watch_delivery_audit_watch_" \
                              "receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit stacked on #404."

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_verify")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_audit_watch_delivery_audit_" \
                            "watch_delivery_audit_watch_delivery_audit_watch_" \
                            "receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit-watch delivery audit-" \
    "watch delivery\n    audit-watch stacked on #418."

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_verify")
    PREV = ("previous_hardening_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_receipt"]),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_receipt"],
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery audit-watch " \
    "delivery audit-watch delivery on #439."

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch_" \
           "delivery_audit_watch_delivery_audit_watch_delivery_" \
           "audit_watch_delivery_audit_watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt": _json.dumps(
                        watch["hardening_watch_delivery_audit_watch_delivery_audit_" \
                              "watch_delivery_audit_watch_delivery_audit_watch_" \
                              "delivery_audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit stacked on #449."

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_verify")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_audit_watch_delivery_audit_" \
                            "watch_delivery_audit_watch_delivery_audit_watch_" \
                            "delivery_audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery\n    audit-watch " \
    "stacked on #460."

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_verify")
    PREV = ("previous_hardening_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_finding_" \
            "severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_finding_" \
            "growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_receipt"]),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_watch_delivery_audit_receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_watch_delivery_audit_receipt"],
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery audit-watch " \
    "delivery audit-watch delivery audit-watch delivery " \
    "on #479."

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_watch_delivery_audit_watch_deliver")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_watch_" \
           "delivery_audit_watch_delivery_audit_watch_delivery_" \
           "audit_watch_delivery_audit_watch_delivery_audit_" \
           "watch"
    PRIOR = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "prior")
    DNOW = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "now")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "deliver proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch"
                )["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit "
                "watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_"
            "hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(
                        watch["hardening_watch_delivery_audit_watch_delivery_audit_" \
                              "watch_delivery_audit_watch_delivery_audit_watch_" \
                              "delivery_audit_watch_delivery_audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit stacked on #493."

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "verify")
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "report")
    RECEIPT = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_receipt")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_findings"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_receipt":
                        _json.dumps(watch[
                            "hardening_watch_delivery_audit_watch_delivery_audit_" \
                            "watch_delivery_audit_watch_delivery_audit_watch_" \
                            "delivery_audit_watch_delivery_audit_watch_receipt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_audit_watch_deliver"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "prior": "{}"},
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    " \
    "audit-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery audit-watch " \
    "delivery\n    audit-watch stacked on #501."

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch")
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_verify")
    PREV = ("previous_hardening_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch")

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_finding_growth")
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_delivery_" \
                  "audit_watch_receipt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_delivery_" \
                  "audit_receipt"])
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_delivery_" \
                  "audit_receipt"])
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_delivery_" \
                  "audit_watch_")
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_receipt"]
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery hardening audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_plan")
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_verify")
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_events"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_delivery_" \
                        "audit_receipt"])}))
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_receipt": _json.dumps(audit[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_delivery_" \
                        "audit_receipt"]),
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_delivery_" \
                        "audit_watch_receipt"]),
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_label": "nightly"}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_receipt": _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_delivery_" \
                        "audit_watch_receipt"])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_audit_watch_delivery_plan"},
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "audit_watch_delivery_audit_watch_deliver"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "prior": "{}"},
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_" \
                 "watch_delivery_audit_watch_delivery_audit_watch_" \
                 "delivery_audit_watch_delivery_audit_watch_delivery_" \
                 "now": self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_" \
                  "watch_delivery_audit_watch_delivery_audit_watch_" \
                  "delivery_audit_watch_delivery_audit_watch_delivery_" \
                  "audit_watch_")
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_watch_delivery_audit_watch_delivery_" \
                          "audit_receipt"],
                    self.PREV: first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_" \
                        "watch_delivery_audit_watch_delivery_audit_watch_" \
                        "delivery_audit_watch_delivery_audit_watch_delivery_" \
                        "audit_watch_receipt"]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_receipt":
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_" \
                          "watch_delivery_audit_watch_delivery_audit_watch_" \
                          "delivery_audit_watch_delivery_audit_watch_delivery_" \
                          "audit_receipt"],
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_label":
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_receipt"])
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_receipt": _json.dumps(tampered)}))
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])


class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    "Hardening-watch delivery audit-watch deliv" \
        "ery audit-watch delivery audit-watch deliv" \
        "ery audit-watch delivery audit-watch deliv" \
        "ery audit-watch delivery on #479."

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_harden" \
        "ing_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_plan")
    DELIVER = ("alert_delivery_audit_watch_delivery_harden" \
        "ing_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "er")
    VERIFY = ("alert_delivery_audit_watch_delivery_harden" \
        "ing_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_verify")
    WATCH = ("alert_delivery_audit_watch_delivery_harden" \
        "ing_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch")
    PREV = "previous_hardening_watch_delivery_audit_wa" \
        "tch_delivery_audit_watch_delivery_audit_wa" \
        "tch_delivery_audit_watch_delivery_audit_wa" \
        "tch_delivery_audit_watch_delivery_audit_wa" \
        "tch"
    PRIOR = ("hardening_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_prior")
    DNOW = ("hardening_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_now")
    REPORT = ("hardening_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_audit_watch_delivery_audit_watch_deliv" \
        "ery_report")

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_deliv" \
                "ery_audit_watch_delivery_audit_watch_deliv" \
                "ery_audit_watch_delivery_audit_watch_deliv" \
                "ery_audit_watch_delivery_audit_watch_recei" \
                "pt"])
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain("deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"], self.PLAN)
        self.assertEqual(
            parse_plain("deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.PLAN)
        self.assertEqual(
            parse_plain("verify hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery delivery")["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery plan")["action"],
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_plan")
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch" \
                    "_delivery_audit_watch_delivery_audit_watch" \
                    "_delivery_audit_watch_delivery_audit_watch" \
                    "_delivery_audit_watch_delivery_audit_watch" \
                    "_delivery_event_severity"])

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_recei" \
                        "pt": watch,
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_deliv" \
                        "ery_audit_watch_delivery_audit_watch_recei" \
                        "pt": _json.dumps(
                        watch["hardening_watch_delivery_audit_watch_deliv" \
                            "ery_audit_watch_delivery_audit_watch_deliv" \
                            "ery_audit_watch_delivery_audit_watch_deliv" \
                            "ery_audit_watch_delivery_audit_watch_recei" \
                            "pt"]),
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    audit-watch delivery audit stacked on #537."  # noqa: E501

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    RECEIPT = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=  # noqa: E501
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=  # noqa: E501
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.AUDIT)  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.VERIFY)  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings"])  # noqa: E501
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        _json.dumps(watch[
                            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]),  # noqa: E501
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"},  # noqa: E501
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior": "{}"},  # noqa: E501
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now": self.NOW}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery\n    audit-watch stacked on #573."  # noqa: E501

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
    PREV = ("previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)  # noqa: E501

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities")  # noqa: E501
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth")  # noqa: E501
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])  # noqa: E501
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])  # noqa: E501
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])  # noqa: E501
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]  # noqa: E501
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"], self.VERIFY)  # noqa: E501
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events"])  # noqa: E501
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])}))  # noqa: E501
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]),  # noqa: E501
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]),  # noqa: E501
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label": "nightly"}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(first[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"},  # noqa: E501
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior": "{}"},  # noqa: E501
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now": self.NOW}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":  # noqa: E501
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"],  # noqa: E501
                    self.PREV: first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":  # noqa: E501
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"],  # noqa: E501
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label":  # noqa: E501
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])  # noqa: E501
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(tampered)}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])

class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(  # noqa: E501
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery on #618."  # noqa: E501

    NOW = AlertDeliveryAuditTests.NOW
    PLAN = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
    DELIVER = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    PREV = "previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"  # noqa: E501
    PRIOR = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior")  # noqa: E501
    DNOW = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now")  # noqa: E501
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501

    def _setup(self, **policy_over):
        audit_base = \
            AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501
        _b, policy, _w, report = audit_base._report()
        audit = audit_base._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        watch = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit)  # noqa: E501
        self.assertEqual(watch["event_names"], ["baseline"])
        return audit_base, audit, dict(policy, **policy_over), watch

    def _plan(self, watch, policy, **kw):
        return verification_fabric(
            self.PLAN,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, delivery_policy=policy,
            **{self.DNOW: self.NOW}, **kw)

    def _deliver(self, watch, policy, sender=None, **kw):
        from nomorals.tools.verification_fabric import (
            deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)  # noqa: E501
        kw.setdefault("authorized", True)
        kw.setdefault("external_authorized", True)
        return deliver_alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(  # noqa: E501
            watch, policy, sender=sender,
            now=kw.pop("now", self.NOW), **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_masked_no_change_quiet(self):
        _base, audit, policy, watch = self._setup()
        plan = self._plan(watch, policy)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertNotIn("team-room-ref", str(plan))
        self.assertIn("te***", str(plan["envelopes"]))
        self.assertTrue(plan["ack_is_not_fixed"])
        second = verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,  # noqa: E501
            **{self.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._plan(second, policy)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertIn("quiet_no_change_no_delivery",
                      str(quiet["decisions"]))

    def test_tampered_watch_and_secret_refused(self):
        _base, _audit, policy, watch = self._setup()
        tampered = self._copy(watch[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])  # noqa: E501
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._plan(tampered, policy)
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        secret_policy = self._copy(policy)
        secret_policy["channels"][0]["target_ref"] = (
            "token=" + "g" * 24)
        refused = self._plan(watch, secret_policy)
        self.assertFalse(refused["ok"])
        self.assertNotIn("g" * 24, str(refused))

    def test_strict_authorize_and_no_sender_rung_down(self):
        _base, _audit, policy, watch = self._setup()
        calls = []
        for bad in (1, "yes", None):
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    authorized=bad)
            with self.assertRaises(ValueError):
                self._deliver(
                    watch, policy,
                    sender=lambda e: calls.append(e),
                    external_authorized=bad)
        self.assertEqual(calls, [])
        blocked = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e),
            authorized=False)
        self.assertEqual(blocked["outcome_counts"],
                         {"blocked_unauthorized": 1})
        rung = self._deliver(watch, policy, sender=None)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(rung["external_send_claimed"])
        self.assertEqual(rung["live_deliveries"], 0)
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _base, _audit, policy, watch = self._setup()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(watch, policy, sender)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["live_deliveries"], 1)
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "team-room-ref")
        self.assertNotIn("team-room-ref", str(report))
        calls = []
        again = self._deliver(
            watch, policy,
            sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"},
            prior_delivery=report)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})

    def test_cooldown_suppression_prior(self):
        _base, _audit, policy, watch = self._setup(
            cooldown_s=3600, max_attempts=1)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(watch, policy, failing)
        self.assertEqual(first["outcome_counts"],
                         {"failed": 1})
        second = self._deliver(
            watch, policy, failing, prior_delivery=first,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed_cooldown": 1})

    def test_retry_backoff_dead_letter_partial(self):
        _base, _audit, policy, watch = self._setup(
            max_attempts=3, retry_backoff_s=60)
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(watch, policy, flaky)
        self.assertEqual(report["outcome_counts"],
                         {"delivered_live": 1})
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch, dict(policy, max_attempts=2),
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        self.assertFalse(dead["partial_delivery"])

    def test_fixture_never_live(self):
        _base, _audit, policy, watch = self._setup(
            fixture=True)
        refused = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        self.assertEqual(refused["live_deliveries"], 0)
        self.assertIn("fixture_as_live_refused",
                      str(refused["receipts"]))
        fixture = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_deliveries"], 1)
        self.assertEqual(fixture["live_deliveries"], 0)
        self.assertFalse(fixture["outcomes"][0]["live"])

    def test_verify_rederives_and_refuses_forgery(self):
        _base, _audit, policy, watch = self._setup()
        report = self._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        verified = verification_fabric(
            self.VERIFY, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, **{self.REPORT: report,
                      self.DNOW: self.NOW})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        for forged in (
                dict(report, fixed_claimed=True),
                dict(report, ack_is_not_fixed=False),
                dict(report, partial_delivery=True),
                dict(report, external_send_claimed=True),
                dict(report, outcome_counts={})):
            refused = verification_fabric(
                self.VERIFY, **{self.REPORT: forged})
            self.assertFalse(refused["ok"], forged)

    def test_plain_status_and_neighbours(self):
        self.assertEqual(
            parse_plain("deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"], self.PLAN)  # noqa: E501
        self.assertEqual(
            parse_plain("deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.PLAN)  # noqa: E501
        self.assertEqual(
            parse_plain("verify hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery delivery")["action"], self.VERIFY)  # noqa: E501
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "proof alert delivery hardening audit watch delivery plan")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_plan")  # noqa: E501
        status = verification_fabric("status")
        self.assertIn(self.PLAN, status["actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_event_severity"])  # noqa: E501

    def test_endpoint_post_deliver_get_verify_prior_now(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, policy, watch = self._setup()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": watch,  # noqa: E501
                    "delivery_policy": policy,
                    "authorized": True,
                    "external_authorized": True,
                    self.DNOW: self.NOW}))
        self.assertEqual(code, 200)
        report = _json.loads(payload)
        # No sender on surface: named rung-down.
        self.assertEqual(
            report["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(report["external_send_claimed"])
        # Verify GET pure-read parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(  # noqa: E501
                        watch["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]),  # noqa: E501
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET: 405.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: "{}"},
                {"action": self.VERIFY,
                 self.DNOW: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(  # noqa: E501
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    audit-watch delivery audit stacked on #625."  # noqa: E501

    NOW = AlertDeliveryAuditTests.NOW
    AUDIT = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
    REPORT = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    RECEIPT = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()  # noqa: E501

    def _report(self, sender_status="acked", **policy_over):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            **policy_over)
        report = base._deliver(
            watch, policy,
            sender=lambda e: {"status": sender_status,
                              "evidence_label": "live",
                              "provider_ref": "p-1"})
        return base, policy, watch, report

    def _audit(self, report, **kw):
        return verification_fabric(
            self.AUDIT, **{self.REPORT: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_clean_audit_receipt_and_verify(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        verified = verification_fabric(
            self.VERIFY,
            **{self.RECEIPT: audit, self.REPORT: report})
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["clean"])

    def test_audit_rederives_with_watch_and_policy(self):
        _base, policy, watch, report = self._report()
        audit = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, delivery_policy=policy,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=  # noqa: E501
            self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = self._copy(policy)
        other["channels"][0]["target_ref"] = \
            "other-room-ref"
        bad = self._audit(
            report,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch, delivery_policy=other,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now=  # noqa: E501
            self.NOW)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["fixed_claimed"] = True
        forged["outcomes"][0]["fixture"] = True
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("ack_counted_as_fixed", codes)
        self.assertIn("forged_authority_claim", codes)
        self.assertIn("fixture_as_live", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["fixture_as_live"],
                         "critical")
        self.assertEqual(severities["ack_counted_as_fixed"],
                         "critical")
        self.assertFalse(audit["clean"])

    def test_no_change_delivered_critical(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "no_change"
        forged["outcomes"][0]["event"] = "no_change"
        audit = self._audit(forged)
        self.assertIn("no_change_delivered",
                      self._codes(audit))
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(severities["no_change_delivered"],
                         "critical")

    def test_hash_and_completeness_findings(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["outcome_counts"] = {}
        forged["chain_head_sha256"] = "0" * 64
        forged["receipts"] = []
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertIn("chain_head_mismatch", codes)
        self.assertIn("missing_planned_receipt", codes)
        self.assertIn("missing_final_receipt", codes)
        self.assertIn("report_hash_mismatch", codes)

    def test_dedupe_and_cooldown_audited(self):
        base = self._base()
        _ab, _audit, policy, watch = base._setup(
            cooldown_s=3600, max_attempts=1)
        first = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})
        again = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"},
            prior_delivery=first)
        self.assertEqual(again["outcome_counts"],
                         {"duplicate_skipped": 1})
        audit = self._audit(again)
        self.assertNotIn("duplicate_resent",
                         self._codes(audit))
        self.assertTrue(audit["clean"], audit["findings"])
        failed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        suppressed = base._deliver(
            watch, policy,
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"},
            prior_delivery=failed,
            now="2026-01-03T00:01:00+00:00")
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed_cooldown": 1})
        audit = self._audit(suppressed)
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn(
            "cooldown_suppression_unjustified",
            self._codes(audit))

    def test_retry_dead_letter_and_partial_named(self):
        _base, _policy, _watch, dead = self._report(
            sender_status="failed", max_attempts=2)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 1})
        audit = self._audit(dead)
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        self.assertNotIn("dead_letter_missing",
                         self._codes(audit))
        self.assertIn("incomplete_delivery",
                      self._codes(audit))

    def test_secret_and_raw_target_no_echo(self):
        _base, _policy, _watch, report = self._report()
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = \
            "team-room-ref"
        forged["note"] = "token=" + "s" * 24
        audit = self._audit(forged)
        codes = self._codes(audit)
        self.assertIn("raw_target_in_report", codes)
        self.assertIn("secret_or_path_present", codes)
        self.assertNotIn("s" * 24, str(audit))
        self.assertNotIn("team-room-ref", str(audit))

    def test_verify_refuses_forgery(self):
        _base, _policy, _watch, report = self._report()
        audit = self._audit(report)
        receipt = audit[self.RECEIPT]
        for forged in (
                dict(receipt, clean=False),
                dict(receipt, ack_is_not_fixed=False),
                dict(receipt, fixed_claimed=True),
                dict(receipt, findings=[{
                    "code": "made_up_code",
                    "severity": "low",
                    "envelope_sha256": None,
                    "channel_id": None}])):
            verified = verification_fabric(
                self.VERIFY, **{self.RECEIPT: forged})
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.AUDIT)  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"], self.VERIFY)  # noqa: E501
        self.assertEqual(
            parse_plain(
                "deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(
            "no_change_delivered",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings"])  # noqa: E501
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, policy, watch, report = self._report()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        _json.dumps(watch[
                            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]),  # noqa: E501
                    "delivery_policy":
                        _json.dumps(policy)}))
        self.assertEqual(code, 200)
        audit = _json.loads(payload)
        self.assertTrue(audit["clean"], audit)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.RECEIPT: _json.dumps(
                        audit[self.RECEIPT]),
                    self.REPORT: _json.dumps(report)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"},  # noqa: E501
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior": "{}"},  # noqa: E501
                {"action": self.AUDIT,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now": self.NOW}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

class AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(  # noqa: E501
        unittest.TestCase):
    "Hardening-watch delivery audit-watch delivery\n    audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery\n    audit-watch stacked on #638."  # noqa: E501

    NOW = AlertDeliveryAuditTests.NOW
    WATCH = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    VERIFY = ("alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
    PREV = ("previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501

    def _base(self):
        return AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests()  # noqa: E501

    def _audit(self, sender_status="acked", **policy_over):
        base = self._base()
        _b, _policy, _watch, report = base._report(
            sender_status, **policy_over)
        audit = base._audit(report)
        return base, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return verification_fabric(
            self.WATCH,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=audit,  # noqa: E501
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report=report, **kw)  # noqa: E501

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_baseline_no_change_and_verify(self):
        _base, _report, audit = self._audit()
        self.assertTrue(audit["clean"], audit["findings"])
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertFalse(first["fixed_claimed"])
        self.assertFalse(first["external_send_claimed"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            second)
        self.assertTrue(verified["valid"], verified)
        # Previous may also be the audit receipt itself.
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _r, audit = self._audit()
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_resolved_and_growth(self):
        _base, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _r, dirty = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertFalse(dirty["clean"])
        severities = (
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities")  # noqa: E501
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("finding_growth",
                      second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])
        growth = (
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth")  # noqa: E501
        fourth = self._watch(
            dirty, **{self.PREV: first, growth: 100})
        self.assertNotIn("finding_growth",
                         fourth["event_names"])

    def test_fixture_and_ack_alarms_every_poll(self):
        base, report, _audit = self._audit()
        forged = self._copy(report)
        forged["ack_is_not_fixed"] = False
        forged["outcomes"][0]["fixture"] = True
        audit = base._audit(forged)
        codes = base._codes(audit)
        self.assertIn("fixture_as_live", codes)
        self.assertIn("ack_counted_as_fixed", codes)
        first = self._watch(audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertIn("ack_counted_as_fixed",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = self._copy(
            first["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])  # noqa: E501
        tampered["snapshot"]["outcomes_total"] = 99
        refused = self._watch(audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])  # noqa: E501
        forged["fixed_claimed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = self._copy(
            audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])  # noqa: E501
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501
        for kw in (
                {prefix + "finding_growth": 0},
                {prefix + "finding_growth": True},
                {prefix + "finding_growth": 100001},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "finding_severities": "bogus"},
                {prefix + "label": "x" * 81},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _report, audit = self._audit()
        first = self._watch(audit)
        receipt = first[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]  # noqa: E501
        for mutate in (
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["spec"].update(
                    finding_growth=99),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = self._copy(receipt)
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_receipt_sha256"}
            forged["watch_receipt_sha256"] = \
                fabric._sha(core)
            verified = verification_fabric(
                self.VERIFY,
                hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
                forged)
            self.assertFalse(verified["valid"], forged)

    def test_plain_status_and_endpoint_get_parity(self):
        self.assertEqual(
            parse_plain(
                "watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.WATCH)
        self.assertEqual(
            parse_plain(
                "verify watch proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"], self.VERIFY)  # noqa: E501
        # Neighbours keep their actions.
        self.assertEqual(
            parse_plain(
                "audit proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "deliver hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery plan")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan")  # noqa: E501
        self.assertEqual(
            parse_plain(
                "verify hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery delivery")["action"],  # noqa: E501
            "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
        status = verification_fabric("status")
        self.assertIn(self.WATCH, status["actions"])
        self.assertIn(self.VERIFY, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events"])  # noqa: E501
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"])}))  # noqa: E501
        self.assertEqual(code, 200)
        first = _json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt": _json.dumps(audit[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]),  # noqa: E501
                    self.PREV: _json.dumps(first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]),  # noqa: E501
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label": "nightly"}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(first[  # noqa: E501
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver GET and prior/now GET stay 405.
        for query in (
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan"},  # noqa: E501
                {"action":
                 "alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"},  # noqa: E501
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior": "{}"},  # noqa: E501
                {"action": self.WATCH,
                 "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now": self.NOW}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)

    def test_spec_changed_named_and_rung_carries_snapshot(self):
        _base, _report, audit = self._audit()
        prefix = ("hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501
        first = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertFalse(first["spec_changed"])
        second = self._watch(
            audit, **{self.PREV: first,
                      prefix + "label": "weekly"})
        self.assertTrue(second["spec_changed"])
        self.assertEqual(second["event_names"], ["no_change"])
        rung = self._watch(**{self.PREV: second})
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertIsNotNone(rung["snapshot"])
        verified = verification_fabric(
            self.VERIFY,
            hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            rung)
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_post_secret_label_and_tamper(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _report, audit = self._audit()
        first = self._watch(audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":  # noqa: E501
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"],  # noqa: E501
                    self.PREV: first[
                        "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"]}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        secret = "token=" + "g" * 24
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt":  # noqa: E501
                    audit["hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"],  # noqa: E501
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label":  # noqa: E501
                    secret}))
        self.assertNotIn("g" * 24, str(caught.exception))
        tampered = self._copy(first[
            "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"])  # noqa: E501
        tampered["event_names"] = ["no_change"]
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    "hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt": _json.dumps(tampered)}))  # noqa: E501
        self.assertEqual(code, 200)
        self.assertFalse(_json.loads(payload)["valid"])



class AuditWatch655DeliveryTests(unittest.TestCase):
    """Delivery + verify over PR655 audit-watch receipts
    (stacked on #655): injected sender only, receipt-only
    over HTTP, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, hash verify re-derives
    refusing forged authority, fixture != live,
    ack/watch != fixed, secret refusal without echo,
    caps refuse named, plain-word parity, GET pure-read
    and POST parity."""

    WATCH = fabric._AUDIT_WATCH655_WATCH_ACTION
    PLAN = fabric.AUDIT_WATCH655_DELIVERY_PLAN_ACTION
    DELIVER = fabric.AUDIT_WATCH655_DELIVER_ACTION
    VERIFY = fabric.AUDIT_WATCH655_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    RECEIPT = B + "_receipt"
    REPORT = B + "_delivery_report"
    PRIOR = B + "_delivery_prior"
    NOWP = B + "_delivery_now"
    NOW = "2026-12-26T00:00:00+00:00"

    def _watch_receipt(self):
        base = AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()  # noqa: E501
        _b, _report, audit = base._audit()
        watch = base._watch(audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return base, audit, watch

    @staticmethod
    def _policy(**over):
        policy = {
            "channels": [{
                "channel_id": "ops", "kind": "team_chat",
                "target_ref": "ops-room"}],
            "max_attempts": 2, "retry_backoff_s": 30}
        policy.update(over)
        return policy

    def _deliver(self, watch, policy=None, **kw):
        return fabric.deliver_audit_watch655_delivery(
            watch, policy or self._policy(),
            now=self.NOW, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_blocked_and_no_sender_receipt_only(self):
        _base, _audit, watch = self._watch_receipt()
        plan = fabric.plan_audit_watch655_delivery(
            watch, self._policy(), now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertFalse(plan["external_send_claimed"])
        self.assertNotIn(
            "target_ref", plan["envelopes"][0])
        blocked = self._deliver(watch)
        self.assertEqual(
            blocked["outcome_counts"],
            {"blocked_unauthorized": 1})
        self.assertFalse(blocked["fixed_claimed"])
        self.assertFalse(blocked["external_send_claimed"])
        rung = self._deliver(
            watch, authorized=True,
            external_authorized=True)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertEqual(rung["live_deliveries"], 0)
        verified = fabric.verify_audit_watch655_delivery(
            rung, watch, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        self.assertFalse(verified["fixed_claimed"])

    def test_injected_sender_ack_not_fixed_and_dedupe(self):
        _base, _audit, watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(
            report["outcome_counts"], {"delivered_live": 1})
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertTrue(
            report["outcomes"][0]["ack_is_not_fixed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertEqual(calls[0]["target_ref"], "ops-room")
        self.assertNotIn(
            "ops-room", str(report["envelopes"]))
        again = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender,
            prior_delivery=report)
        self.assertEqual(
            again["outcome_counts"],
            {"duplicate_skipped": 1})
        self.assertEqual(len(calls), 1)
        verified = fabric.verify_audit_watch655_delivery(
            again, watch, self._policy(),
            prior_delivery=report, now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_fixture_never_live(self):
        _base, _audit, watch = self._watch_receipt()
        policy = self._policy(fixture=True, max_attempts=1)
        refused = self._deliver(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "live"})
        self.assertEqual(
            refused["outcome_counts"], {"failed": 1})
        self.assertIn(
            "fixture_as_live_refused",
            refused["outcomes"][0]["detail"])
        self.assertEqual(refused["live_deliveries"], 0)
        fixture = self._deliver(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(
            fixture["outcome_counts"],
            {"delivered_fixture": 1})
        self.assertFalse(fixture["outcomes"][0]["live"])
        self.assertTrue(fixture["outcomes"][0]["fixture"])
        verified = fabric.verify_audit_watch655_delivery(
            fixture, watch, policy, now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_strict_bool_and_secret_refusal_no_echo(self):
        _base, _audit, watch = self._watch_receipt()
        for kw in ({"authorized": "yes"},
                   {"authorized": 1},
                   {"authorized": True,
                    "external_authorized": "true"}):
            with self.assertRaises(ValueError):
                self._deliver(watch, **kw)
        secret = "token=" + "g" * 24
        with self.assertRaises(ValueError) as caught:
            self._deliver(watch, authorized=secret)
        self.assertNotIn("g" * 24, str(caught.exception))
        policy = self._policy()
        policy["channels"][0]["target_ref"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.plan_audit_watch655_delivery(
                watch, policy, now=self.NOW)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_retry_dead_letter_and_cooldown(self):
        _base, _audit, watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope["attempt"])
            return {"status": "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            report["outcome_counts"], {"dead_letter": 1})
        self.assertEqual(len(report["retry_plan"]), 1)
        self.assertEqual(
            report["retry_plan"][0]["backoff_s"], 30)
        self.assertEqual(
            report["retry_plan"][0]["next_attempt"], 2)
        cooled = fabric.deliver_audit_watch655_delivery(
            watch, self._policy(cooldown_s=3600),
            authorized=True, external_authorized=True,
            sender=sender, prior_delivery=report,
            now="2026-12-26T00:00:10+00:00")
        self.assertEqual(
            cooled["outcome_counts"],
            {"suppressed_cooldown": 1})
        self.assertEqual(calls, [1, 2])
        verified = fabric.verify_audit_watch655_delivery(
            report, watch, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_verify_refuses_forged_authority_rehashed(self):
        _base, _audit, watch = self._watch_receipt()
        report = self._deliver(
            watch, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})

        def rehash(forged):
            forged["report_receipt_sha256"] = fabric._sha({
                "plan": forged["plan_receipt_sha256"],
                "outcomes": forged["outcomes"],
                "retry_plan": forged["retry_plan"],
                "partial_delivery":
                    forged["partial_delivery"],
                "chain_head": forged["chain_head_sha256"]})
            return forged

        for mutate in (
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    authority="signed: trust me"),
                lambda r: r["outcomes"][0].update(
                    fixture=True),
                lambda r: r.update(
                    outcome_counts={"delivered_live": 2}),
                lambda r: r["envelopes"][0].update(
                    event="fixture_as_live")):
            forged = rehash(self._copy(report))
            mutate(forged)
            rehash(forged)
            with self.assertRaises(ValueError, msg=str(mutate)):
                fabric.verify_audit_watch655_delivery(
                    forged, watch, self._policy(),
                    now=self.NOW)

    def test_watch_receipt_tamper_refused(self):
        _base, _audit, watch = self._watch_receipt()
        receipt = self._copy(watch[self.RECEIPT])
        receipt["event_names"] = ["fixture_as_live"]
        receipt["events"][0]["event"] = "fixture_as_live"
        core = {k: v for k, v in receipt.items()
                if k != "watch_receipt_sha256"}
        receipt["watch_receipt_sha256"] = fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.plan_audit_watch655_delivery(
                receipt, self._policy(), now=self.NOW)
        refused = verification_fabric(
            self.PLAN, **{self.RECEIPT: receipt,
                          "delivery_policy":
                              self._policy()})
        self.assertFalse(refused["ok"])

    def test_no_change_quiet_and_below_min_severity(self):
        base, audit, watch = self._watch_receipt()
        second = base._watch(
            audit, **{base.PREV: watch})
        self.assertEqual(second["event_names"], ["no_change"])
        plan = fabric.plan_audit_watch655_delivery(
            second, self._policy(), now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(
            plan["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")
        report = self._deliver(second)
        self.assertEqual(report["outcomes"], [])
        verified = fabric.verify_audit_watch655_delivery(
            report, second, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        gated = fabric.plan_audit_watch655_delivery(
            watch, self._policy(min_severity="critical"),
            now=self.NOW)
        self.assertEqual(gated["envelopes_total"], 0)
        self.assertEqual(
            gated["decisions"][0]["decision"],
            "below_min_severity")

    def test_caps_refuse_named(self):
        _base, _audit, watch = self._watch_receipt()
        for policy in (
                self._policy(max_attempts=6),
                self._policy(cooldown_s=86_401),
                self._policy(retry_backoff_s=3_601),
                self._policy(channels=[{
                    "channel_id": f"c{i}",
                    "kind": "team_chat",
                    "target_ref": "room"}
                    for i in range(17)])):
            with self.assertRaises(ValueError) as caught:
                fabric.plan_audit_watch655_delivery(
                    watch, policy, now=self.NOW)
            self.assertTrue(str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            fabric.plan_audit_watch655_delivery(
                watch, self._policy(),
                prior_receipts=[{}] * 1025, now=self.NOW)
        self.assertIn("1024", str(caught.exception))

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        self.assertEqual(
            parse_plain(
                f"deliver {phrase} delivery plan")["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery")["action"],
            self.VERIFY)
        # Neighbour watch keeps its action; plain words
        # never resolve to the executing deliver action.
        self.assertEqual(
            parse_plain(f"watch {phrase}")["action"],
            self.WATCH)
        self.assertNotEqual(
            parse_plain(
                f"deliver {phrase} delivery")["action"],
            self.DELIVER)
        status = verification_fabric("status")
        for action in (self.PLAN, self.DELIVER, self.VERIFY):
            self.assertIn(action, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "audit_watch655_delivery_event_severity"])
        self.assertEqual(
            method_gate("GET", self.PLAN)["http_status"],
            405)
        self.assertEqual(
            method_gate("GET", self.DELIVER)["http_status"],
            405)
        self.assertTrue(
            method_gate("GET", self.VERIFY)["ok"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, watch = self._watch_receipt()
        report = self._deliver(
            watch, authorized=True,
            external_authorized=True)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET verify is a pure read.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    self.RECEIPT: _json.dumps(
                        watch[self.RECEIPT]),
                    "delivery_policy": _json.dumps(
                        self._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET plan/deliver and GET prior are POST-only.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: _json.dumps(report)}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity: deliver over HTTP injects no
        # sender, so it is a named rung-down receipt and
        # no external send is claimed.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    self.RECEIPT: watch[self.RECEIPT],
                    "delivery_policy": self._policy(),
                    "authorized": True,
                    "external_authorized": True,
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertEqual(
            posted["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(posted["external_send_claimed"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    self.REPORT: posted,
                    self.RECEIPT: watch[self.RECEIPT],
                    "delivery_policy": self._policy(),
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery674AuditTests(unittest.TestCase):
    """Read-only audit + verify over PR674 delivery
    receipts (stacked on #674): hash recomputation,
    completeness, dedupe/cooldown/retry re-derived,
    envelopes re-derived from watch + policy,
    fixture-as-live/ack-as-fixed/no_change critical
    even rehashed, secret by code no echo, caps refuse
    named, plain-word parity, GET pure-read and POST
    parity, no sender called."""

    AUDIT = fabric.DELIVERY674_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY674_AUDIT_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    RECEIPT = B + "_receipt"
    REPORT = B + "_delivery_report"
    PRIOR = B + "_delivery_prior"
    NOWP = B + "_delivery_now"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    NOW = "2026-12-26T00:00:00+00:00"

    def _base(self):
        return AuditWatch655DeliveryTests()

    def _report(self, sender=None, policy=None, **kw):
        base = self._base()
        _b, _audit, watch = base._watch_receipt()
        report = base._deliver(
            watch, policy,
            authorized=kw.pop("authorized", True),
            external_authorized=kw.pop(
                "external_authorized", True),
            sender=sender, **kw)
        return base, watch, report

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash_report(forged):
        forged["report_receipt_sha256"] = fabric._sha({
            "plan": forged["plan_receipt_sha256"],
            "outcomes": forged["outcomes"],
            "retry_plan": forged["retry_plan"],
            "partial_delivery": forged["partial_delivery"],
            "chain_head": forged["chain_head_sha256"]})
        return forged

    def _acked(self):
        return self._report(
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})

    def test_clean_audit_and_verify_rederived(self):
        base, watch, report = self._acked()
        audit = fabric.audit_delivery674_delivery(
            report, watch, base._policy(), now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertEqual(
            audit[self.AUDIT_RECEIPT]["audit_receipt_sha256"],
            audit["audit_receipt_sha256"])
        verified = fabric.verify_delivery674_audit(
            audit, report, watch, base._policy(),
            now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["reaudited"])
        self.assertFalse(verified["fixed_claimed"])

    def test_blocked_dead_letter_and_fixture_findings(self):
        _base, _watch, blocked = self._report(
            authorized=False, external_authorized=False)
        audit = fabric.audit_delivery674_delivery(blocked)
        self.assertTrue(audit["clean"], audit["findings"])
        base, watch, dead = self._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(
            dead["outcome_counts"], {"dead_letter": 1})
        audit = fabric.audit_delivery674_delivery(
            dead, watch, base._policy(), now=self.NOW)
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertFalse(audit["clean"])
        verified = fabric.verify_delivery674_audit(
            audit, dead, watch, base._policy(),
            now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        policy = base._policy(fixture=True, max_attempts=1)
        _b, _w, fixture = self._report(
            policy=policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        audit = fabric.audit_delivery674_delivery(fixture)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(
            fixture["outcome_counts"],
            {"delivered_fixture": 1})

    def test_fixture_live_ack_fixed_critical_rehashed(self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["outcomes"][0]["fixture"] = True
        self._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("fixture_as_live", self._codes(audit))
        self.assertEqual(
            audit["severity_counts"].get("critical", 0) >= 1,
            True)
        forged = self._copy(report)
        forged["fixed_claimed"] = True
        forged["ack_is_not_fixed"] = False
        forged["authority"] = "signed: trust me"
        self._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("forged_authority_claim",
                      self._codes(audit))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))
        clean_audit = fabric.audit_delivery674_delivery(
            report)
        verified = fabric.verify_delivery674_audit(
            clean_audit, forged)
        self.assertFalse(verified["valid"])
        self.assertIn("reaudit_findings_mismatch",
                      verified["findings"])

    def test_tamper_chain_envelope_and_counts(self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["receipts"][0]["detail"] = "edited"
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("receipt_chain_broken",
                      self._codes(audit))
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "fixture_as_live"
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        self.assertIn("event_severity_inconsistent",
                      self._codes(audit))
        forged = self._copy(report)
        forged["outcome_counts"] = {"delivered_live": 2}
        forged["live_deliveries"] = 2
        self._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("outcome_counts_mismatch",
                      self._codes(audit))
        self.assertIn("live_deliveries_mismatch",
                      self._codes(audit))

    def test_secret_no_echo_and_raw_target(self):
        _base, _watch, report = self._acked()
        secret = "ghp_" + "g" * 24
        forged = self._copy(report)
        forged["outcomes"][0]["detail"] = secret
        self._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        self.assertNotIn("g" * 24, str(audit))
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = "ops-room"
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        clean = fabric.audit_delivery674_delivery(report)
        poisoned = self._copy(clean[self.AUDIT_RECEIPT])
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.verify_delivery674_audit(poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_dedupe_cooldown_and_retry_bounds(self):
        base, watch, report = self._acked()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        again = base._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender,
            prior_delivery=report)
        self.assertEqual(calls, [])
        audit = fabric.audit_delivery674_delivery(
            again, watch, base._policy(),
            prior_delivery=report, now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        # Forged re-send of the delivered envelope,
        # chain and report rehashed, is critical.
        forged = self._copy(again)
        row = forged["receipts"][-1]
        row["status"] = "delivered_live"
        row["live"] = True
        row["attempt"] = 1
        body = {k: v for k, v in row.items()
                if k != "receipt_sha256"}
        row["receipt_sha256"] = fabric._sha(body)
        forged["chain_head_sha256"] = row["receipt_sha256"]
        forged["outcomes"][0].update(
            status="delivered_live", live=True, attempts=1,
            receipt_sha256=row["receipt_sha256"])
        forged["outcome_counts"] = {"delivered_live": 1}
        forged["live_deliveries"] = 1
        forged["delivery"] = \
            "delivered_live_via_injected_sender"
        self._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("duplicate_resent", self._codes(audit))
        _b, _w, dead = self._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        cooled = fabric.deliver_audit_watch655_delivery(
            watch, base._policy(cooldown_s=3600),
            authorized=True, external_authorized=True,
            sender=sender, prior_delivery=dead,
            now="2026-12-26T00:00:10+00:00")
        audit = fabric.audit_delivery674_delivery(cooled)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = self._copy(dead)
        forged["policy"]["max_attempts"] = 1
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn("retry_bound_exceeded",
                      self._codes(audit))

    def test_caps_refuse_named_and_format(self):
        _base, _watch, report = self._acked()
        for name in ("envelopes", "outcomes", "receipts"):
            forged = self._copy(report)
            forged[name] = [{}] * 1025
            with self.assertRaises(ValueError) as caught:
                fabric.audit_delivery674_delivery(forged)
            self.assertIn("1024", str(caught.exception))
        with self.assertRaises(ValueError):
            fabric.audit_delivery674_delivery(
                {"format": "nope"})
        refused = verification_fabric(self.AUDIT)
        self.assertFalse(refused["ok"])

    def test_verify_refuses_forged_authority_rehashed(self):
        _base, _watch, dead = self._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        audit = fabric.audit_delivery674_delivery(dead)
        self.assertFalse(audit["clean"])

        def rehash(receipt):
            core = {k: v for k, v in receipt.items()
                    if k != "audit_receipt_sha256"}
            receipt["audit_receipt_sha256"] = \
                fabric._sha(core)
            return receipt

        forged = self._copy(audit[self.AUDIT_RECEIPT])
        forged["findings"] = []
        forged["severity_counts"] = {}
        forged["clean"] = True
        rehash(forged)
        # Internal consistency alone cannot prove the
        # findings; re-audit over the report refuses.
        verified = fabric.verify_delivery674_audit(
            forged, dead)
        self.assertFalse(verified["valid"])
        self.assertIn("reaudit_findings_mismatch",
                      verified["findings"])
        forged = self._copy(audit[self.AUDIT_RECEIPT])
        forged["fixed_claimed"] = True
        rehash(forged)
        self.assertFalse(fabric.verify_delivery674_audit(
            forged)["valid"])
        forged = self._copy(audit[self.AUDIT_RECEIPT])
        forged["findings"][0]["severity"] = "low"
        forged["severity_counts"] = {"low": 1}
        rehash(forged)
        verified = fabric.verify_delivery674_audit(forged)
        self.assertFalse(verified["valid"])
        self.assertIn("finding_severity_forged",
                      verified["findings"])

    def test_no_change_quiet_and_partial(self):
        base = self._base()
        _b, audit_watch, watch = base._watch_receipt()
        second = _b._watch(
            audit_watch, **{_b.PREV: watch})
        report = base._deliver(second)
        audit = fabric.audit_delivery674_delivery(
            report, second, base._policy(), now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["envelopes_total"], 0)
        policy = base._policy(channels=[
            {"channel_id": "ops", "kind": "team_chat",
             "target_ref": "ops-room"},
            {"channel_id": "ops2", "kind": "team_chat",
             "target_ref": "ops-room-2"}])

        def sender(envelope):
            if envelope["channel_id"] == "ops":
                return {"status": "acked",
                        "evidence_label": "live"}
            return {"status": "failed",
                    "evidence_label": "live"}

        _b2, _w2, partial = self._report(
            policy=policy, sender=sender)
        self.assertTrue(partial["partial_delivery"])
        audit = fabric.audit_delivery674_delivery(partial)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        self.assertNotIn("partial_delivery_mismatch",
                         self._codes(audit))

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        self.assertEqual(
            parse_plain(
                f"audit {phrase} delivery")["action"],
            self.AUDIT)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit")["action"],
            self.AUDIT_VERIFY)
        # Neighbour delivery actions keep theirs; plain
        # words never resolve to the executing deliver.
        base = self._base()
        self.assertEqual(
            parse_plain(
                f"deliver {phrase} delivery plan")["action"],
            base.PLAN)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery")["action"],
            base.VERIFY)
        status = verification_fabric("status")
        for action in (self.AUDIT, self.AUDIT_VERIFY):
            self.assertIn(action, status["actions"])
        self.assertEqual(
            status["bounds"]["delivery674_audit_findings"]
            ["fixture_as_live"], "critical")
        self.assertTrue(
            method_gate("GET", self.AUDIT)["ok"])
        self.assertTrue(
            method_gate("GET", self.AUDIT_VERIFY)["ok"])
        self.assertEqual(
            method_gate("GET", base.DELIVER)["http_status"],
            405)
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, watch, report = self._acked()
        audit = fabric.audit_delivery674_delivery(
            report, watch, base._policy(), now=self.NOW)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET audit + audit verify are pure reads.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    self.RECEIPT: _json.dumps(
                        watch[self.RECEIPT]),
                    "delivery_policy": _json.dumps(
                        base._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["clean"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT_VERIFY,
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT]),
                    self.REPORT: _json.dumps(report),
                    self.RECEIPT: _json.dumps(
                        watch[self.RECEIPT]),
                    "delivery_policy": _json.dumps(
                        base._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET prior/now and GET deliver are POST-only.
        for query in (
                {"action": base.DELIVER},
                {"action": self.AUDIT,
                 self.PRIOR: _json.dumps(report)},
                {"action": self.AUDIT_VERIFY,
                 self.NOWP: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AUDIT,
                    self.REPORT: report,
                    self.RECEIPT: watch[self.RECEIPT],
                    "delivery_policy": base._policy(),
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertTrue(posted["clean"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AUDIT_VERIFY,
                    self.AUDIT_RECEIPT:
                        posted[self.AUDIT_RECEIPT],
                    self.REPORT: report,
                    self.RECEIPT: watch[self.RECEIPT],
                    "delivery_policy": base._policy(),
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery674AuditWatchTests(unittest.TestCase):
    """Read-only audit-watch + verify over PR680
    delivery audit receipts (stacked on #680):
    previous+current hash-verified before diffing,
    baseline/no_change/clean lost+regained/new+
    resolved+grown findings/severity/chain/totals/
    outcome/partial/rederived shifts, fixture-as-live/
    ack-as-fixed/forged-authority critical, resolved
    never fixed, secret refusal without echo, caps
    refuse named, plain-word parity, GET pure-read
    and POST parity, no sender called."""

    AWATCH = fabric.DELIVERY674_AUDIT_WATCH_ACTION
    AWATCH_VERIFY = \
        fabric.DELIVERY674_AUDIT_WATCH_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    RECEIPT = B + "_receipt"
    REPORT = B + "_delivery_report"
    PRIOR = B + "_delivery_prior"
    NOWP = B + "_delivery_now"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    AWATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    NOW = "2026-12-26T00:00:00+00:00"

    def _audit_base(self):
        return Delivery674AuditTests()

    def _clean_audit(self):
        base = self._audit_base()
        _b, watch, report = base._acked()
        audit = fabric.audit_delivery674_delivery(
            report, watch, base._base()._policy(),
            now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        return base, watch, report, audit

    def _dead_audit(self):
        base = self._audit_base()
        _b, _w, dead = base._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        audit = fabric.audit_delivery674_delivery(dead)
        self.assertFalse(audit["clean"])
        return audit

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    @staticmethod
    def _names(watch):
        return watch["event_names"]

    def test_baseline_clean_and_verify(self):
        _base, _watch, _report, audit = \
            self._clean_audit()
        watched = fabric.watch_delivery674_audit(
            None, audit)
        self.assertEqual(self._names(watched),
                         ["baseline"])
        self.assertTrue(watched["clean"])
        self.assertFalse(watched["fixed_claimed"])
        self.assertFalse(
            watched["external_send_claimed"])
        self.assertEqual(
            watched[self.AWATCH_RECEIPT]
            ["watch_receipt_sha256"],
            watched["watch_receipt_sha256"])
        verified = fabric.verify_delivery674_audit_watch(
            watched, None, audit)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rewatched"])
        self.assertFalse(verified["fixed_claimed"])

    def test_no_change_quiet(self):
        _base, _watch, _report, audit = \
            self._clean_audit()
        watched = fabric.watch_delivery674_audit(
            audit, self._copy(audit))
        self.assertEqual(self._names(watched),
                         ["no_change"])
        self.assertEqual(
            watched["severity_counts"], {"low": 1})
        verified = fabric.verify_delivery674_audit_watch(
            watched, audit, audit)
        self.assertTrue(verified["valid"], verified)

    def test_clean_lost_new_finding(self):
        _base, _watch, _report, clean = \
            self._clean_audit()
        dead = self._dead_audit()
        watched = fabric.watch_delivery674_audit(
            clean, dead)
        self.assertIn("clean_lost", self._names(watched))
        self.assertIn("new_finding",
                      self._names(watched))
        self.assertIn("outcome_shift",
                      self._names(watched))
        self.assertFalse(watched["clean"])
        verified = fabric.verify_delivery674_audit_watch(
            watched, clean, dead)
        self.assertTrue(verified["valid"], verified)

    def test_clean_regained_resolved_not_fixed(self):
        _base, _watch, _report, clean = \
            self._clean_audit()
        dead = self._dead_audit()
        watched = fabric.watch_delivery674_audit(
            dead, clean)
        self.assertIn("clean_regained",
                      self._names(watched))
        self.assertIn("finding_resolved",
                      self._names(watched))
        # Resolved is watch evidence, never a repair.
        self.assertFalse(watched["fixed_claimed"])
        self.assertTrue(watched["ack_is_not_fixed"])
        self.assertIn("never a fix",
                      watched["plain_summary"])

    def test_critical_fixture_ack_forged_events(self):
        base, _watch, report, clean = \
            self._clean_audit()
        forged = self._copy(report)
        forged["outcomes"][0]["fixture"] = True
        forged["fixed_claimed"] = True
        forged["ack_is_not_fixed"] = False
        base._rehash_report(forged)
        audit = fabric.audit_delivery674_delivery(forged)
        self.assertIn(
            "fixture_as_live",
            [f["code"] for f in audit["findings"]])
        watched = fabric.watch_delivery674_audit(
            clean, audit)
        self.assertIn("fixture_as_live",
                      self._names(watched))
        self.assertIn("ack_counted_as_fixed",
                      self._names(watched))
        self.assertIn("forged_authority_claim",
                      self._names(watched))
        self.assertIn("severity_escalated",
                      self._names(watched))
        self.assertGreaterEqual(
            watched["severity_counts"]["critical"], 3)
        verified = fabric.verify_delivery674_audit_watch(
            watched, clean, audit)
        self.assertTrue(verified["valid"], verified)

    def test_finding_growth_and_reduced(self):
        base, _watch, report, _clean = \
            self._clean_audit()
        one = self._copy(report)
        one["outcomes"][0]["fixture"] = True
        base._rehash_report(one)
        audit_one = fabric.audit_delivery674_delivery(one)
        two = self._copy(report)
        two["outcomes"][0]["fixture"] = True
        two["receipts"][-1]["fixture"] = True
        row = two["receipts"][-1]
        body = {k: v for k, v in row.items()
                if k != "receipt_sha256"}
        row["receipt_sha256"] = fabric._sha(body)
        two["chain_head_sha256"] = row["receipt_sha256"]
        two["outcomes"][0]["receipt_sha256"] = \
            row["receipt_sha256"]
        base._rehash_report(two)
        audit_two = fabric.audit_delivery674_delivery(two)
        grown = fabric.watch_delivery674_audit(
            audit_one, audit_two)
        self.assertIn("finding_growth",
                      self._names(grown))
        reduced = fabric.watch_delivery674_audit(
            audit_two, audit_one)
        self.assertIn("finding_reduced",
                      self._names(reduced))

    def test_totals_partial_rederived_shifts(self):
        base, watch, report, clean = \
            self._clean_audit()
        bare = fabric.audit_delivery674_delivery(report)
        self.assertTrue(clean["rederived_envelopes"])
        self.assertFalse(bare["rederived_envelopes"])
        watched = fabric.watch_delivery674_audit(
            clean, bare)
        self.assertIn("rederived_lost",
                      self._names(watched))
        back = fabric.watch_delivery674_audit(
            bare, clean)
        self.assertIn("rederived_regained",
                      self._names(back))
        policy = base._base()._policy(channels=[
            {"channel_id": "ops", "kind": "team_chat",
             "target_ref": "ops-room"},
            {"channel_id": "ops2", "kind": "team_chat",
             "target_ref": "ops-room-2"}])

        def sender(envelope):
            if envelope["channel_id"] == "ops":
                return {"status": "acked",
                        "evidence_label": "live"}
            return {"status": "failed",
                    "evidence_label": "live"}

        _b, _w, partial = base._report(
            policy=policy, sender=sender)
        partial_audit = \
            fabric.audit_delivery674_delivery(partial)
        watched = fabric.watch_delivery674_audit(
            clean, partial_audit)
        self.assertIn("partial_delivery_started",
                      self._names(watched))
        self.assertIn("totals_changed",
                      self._names(watched))
        cleared = fabric.watch_delivery674_audit(
            partial_audit, clean)
        self.assertIn("partial_delivery_cleared",
                      self._names(cleared))

    def test_forged_watch_rehashed_refused(self):
        _base, _watch, _report, clean = \
            self._clean_audit()
        dead = self._dead_audit()
        watched = fabric.watch_delivery674_audit(
            clean, dead)

        def rehash(receipt):
            core = {k: v for k, v in receipt.items()
                    if k != "watch_receipt_sha256"}
            receipt["watch_receipt_sha256"] = \
                fabric._sha(core)
            return receipt

        forged = self._copy(watched[self.AWATCH_RECEIPT])
        forged["events"] = [{
            "event": "no_change", "severity": "low",
            "code": None}]
        forged["event_names"] = ["no_change"]
        forged["severity_counts"] = {"low": 1}
        forged["clean"] = True
        forged["current"]["clean"] = True
        rehash(forged)
        verified = fabric.verify_delivery674_audit_watch(
            forged, clean, dead)
        self.assertFalse(verified["valid"])
        self.assertIn("rewatch_events_mismatch",
                      verified["findings"])
        forged = self._copy(watched[self.AWATCH_RECEIPT])
        forged["fixed_claimed"] = True
        rehash(forged)
        self.assertFalse(
            fabric.verify_delivery674_audit_watch(
                forged)["valid"])
        forged = self._copy(watched[self.AWATCH_RECEIPT])
        forged["events"][0]["severity"] = "low"
        rehash(forged)
        verified = fabric.verify_delivery674_audit_watch(
            forged)
        self.assertFalse(verified["valid"])
        self.assertIn("event_severity_forged",
                      verified["findings"])

    def test_secret_no_echo_caps_and_format(self):
        _base, _watch, _report, clean = \
            self._clean_audit()
        secret = "ghp_" + "g" * 24
        poisoned = self._copy(clean[self.AUDIT_RECEIPT])
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.watch_delivery674_audit(None, poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))
        forged = self._copy(clean[self.AUDIT_RECEIPT])
        forged["findings"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "audit_receipt_sha256"}
        forged["audit_receipt_sha256"] = fabric._sha(core)
        dead = self._dead_audit()
        # Findings edited away + rehashed still
        # recomputes internally; watch accepts only
        # what PR680 verify accepts, and clean claim
        # mismatch against severity counts refuses.
        forged["severity_counts"] = {"medium": 1}
        core = {k: v for k, v in forged.items()
                if k != "audit_receipt_sha256"}
        forged["audit_receipt_sha256"] = fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.watch_delivery674_audit(None, forged)
        with self.assertRaises(ValueError):
            fabric.watch_delivery674_audit(
                None, {"format": "nope"})
        with self.assertRaises(ValueError):
            fabric.watch_delivery674_audit(None, None)
        refused = verification_fabric(self.AWATCH)
        self.assertFalse(refused["ok"])
        watched = fabric.watch_delivery674_audit(
            clean, dead)
        poisoned = self._copy(watched[self.AWATCH_RECEIPT])
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.verify_delivery674_audit_watch(poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        self.assertEqual(
            parse_plain(
                f"watch {phrase} delivery audit")
            ["action"], self.AWATCH)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit watch")
            ["action"], self.AWATCH_VERIFY)
        base = self._audit_base()
        self.assertEqual(
            parse_plain(
                f"audit {phrase} delivery")["action"],
            base.AUDIT)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit")
            ["action"], base.AUDIT_VERIFY)
        status = verification_fabric("status")
        for action in (self.AWATCH, self.AWATCH_VERIFY):
            self.assertIn(action, status["actions"])
        self.assertEqual(
            status["bounds"]
            ["delivery674_audit_watch_events"]
            ["fixture_as_live"], "critical")
        self.assertTrue(
            method_gate("GET", self.AWATCH)["ok"])
        self.assertTrue(
            method_gate("GET", self.AWATCH_VERIFY)["ok"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _b, _watch, _report, audit = self._clean_audit()
        dead = self._dead_audit()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET watch (baseline) + watch verify pure reads.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AWATCH,
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT])}))
        self.assertEqual(code, 200)
        watched = _json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AWATCH_VERIFY,
                    self.AWATCH_RECEIPT: _json.dumps(
                        watched[self.AWATCH_RECEIPT]),
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET previous-audit and GET deliver POST-only.
        for query in (
                {"action": self.AWATCH,
                 self.AUDIT_PRIOR: _json.dumps(
                     audit[self.AUDIT_RECEIPT]),
                 self.AUDIT_RECEIPT: _json.dumps(
                     dead[self.AUDIT_RECEIPT])},
                {"action": self.AWATCH_VERIFY,
                 self.PRIOR: _json.dumps({})},
                {"action": self.AWATCH,
                 self.NOWP: self.NOW}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity with previous audit.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AWATCH,
                    self.AUDIT_PRIOR:
                        audit[self.AUDIT_RECEIPT],
                    self.AUDIT_RECEIPT:
                        dead[self.AUDIT_RECEIPT]}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertIn("clean_lost", posted["event_names"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AWATCH_VERIFY,
                    self.AWATCH_RECEIPT:
                        posted[self.AWATCH_RECEIPT],
                    self.AUDIT_PRIOR:
                        audit[self.AUDIT_RECEIPT],
                    self.AUDIT_RECEIPT:
                        dead[self.AUDIT_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery674AuditWatchDeliveryTests(
        unittest.TestCase):
    """Delivery + verify over PR697 audit-watch receipts
    (stacked on #697): injected sender only, receipt-only
    over HTTP, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, hash verify re-derives
    refusing forged authority, fixture != live,
    ack/watch != fixed, secret refusal without echo,
    caps refuse named, plain-word parity, GET pure-read
    and POST parity."""

    AWATCH = fabric.DELIVERY674_AUDIT_WATCH_ACTION
    PLAN = fabric.DELIVERY674_AUDIT_WATCH_DELIVERY_PLAN_ACTION  # noqa: E501
    DELIVER = fabric.DELIVERY674_AUDIT_WATCH_DELIVER_ACTION
    VERIFY = fabric.DELIVERY674_AUDIT_WATCH_DELIVERY_VERIFY_ACTION  # noqa: E501
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    AWATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    REPORT = B + "_delivery_audit_watch_delivery_report"
    PRIOR = B + "_delivery_audit_watch_delivery_prior"
    NOWP = B + "_delivery_audit_watch_delivery_now"
    NOW = "2026-12-26T00:00:00+00:00"

    def _watch_receipt(self):
        base = Delivery674AuditWatchTests()
        _b, _w, _r, audit = base._clean_audit()
        watch = fabric.watch_delivery674_audit(None, audit)
        self.assertEqual(watch["event_names"], ["baseline"])
        return base, audit, watch

    @staticmethod
    def _policy(**over):
        policy = {
            "channels": [{
                "channel_id": "ops", "kind": "team_chat",
                "target_ref": "ops-room"}],
            "max_attempts": 2, "retry_backoff_s": 30}
        policy.update(over)
        return policy

    def _deliver(self, watch, policy=None, **kw):
        return fabric.deliver_delivery674_audit_watch_delivery(  # noqa: E501
            watch, policy or self._policy(),
            now=self.NOW, **kw)

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def test_plan_blocked_and_no_sender_receipt_only(self):
        _base, _audit, watch = self._watch_receipt()
        plan = fabric.plan_delivery674_audit_watch_delivery(
            watch, self._policy(), now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 1)
        self.assertEqual(
            plan["delivery"],
            "planned_only_no_external_send")
        self.assertFalse(plan["external_send_claimed"])
        self.assertNotIn(
            "target_ref", plan["envelopes"][0])
        blocked = self._deliver(watch)
        self.assertEqual(
            blocked["outcome_counts"],
            {"blocked_unauthorized": 1})
        self.assertFalse(blocked["fixed_claimed"])
        self.assertFalse(blocked["external_send_claimed"])
        rung = self._deliver(
            watch, authorized=True,
            external_authorized=True)
        self.assertEqual(
            rung["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertEqual(rung["live_deliveries"], 0)
        verified = fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
            rung, watch, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_envelopes"])
        self.assertFalse(verified["fixed_claimed"])

    def test_injected_sender_ack_not_fixed_and_dedupe(self):
        _base, _audit, watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(
            report["outcome_counts"], {"delivered_live": 1})
        self.assertEqual(
            report["outcomes"][0]["proof_level"], "acked")
        self.assertTrue(
            report["outcomes"][0]["ack_is_not_fixed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertEqual(calls[0]["target_ref"], "ops-room")
        self.assertNotIn(
            "ops-room", str(report["envelopes"]))
        again = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender,
            prior_delivery=report)
        self.assertEqual(
            again["outcome_counts"],
            {"duplicate_skipped": 1})
        self.assertEqual(len(calls), 1)
        verified = fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
            again, watch, self._policy(),
            prior_delivery=report, now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_fixture_never_live(self):
        _base, _audit, watch = self._watch_receipt()
        policy = self._policy(fixture=True, max_attempts=1)
        refused = self._deliver(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "delivered",
                              "evidence_label": "live"})
        self.assertEqual(
            refused["outcome_counts"], {"failed": 1})
        self.assertIn(
            "fixture_as_live_refused",
            refused["outcomes"][0]["detail"])
        self.assertEqual(refused["live_deliveries"], 0)
        fixture = self._deliver(
            watch, policy, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        self.assertEqual(
            fixture["outcome_counts"],
            {"delivered_fixture": 1})
        self.assertFalse(fixture["outcomes"][0]["live"])
        self.assertTrue(fixture["outcomes"][0]["fixture"])
        verified = fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
            fixture, watch, policy, now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_strict_bool_and_secret_refusal_no_echo(self):
        _base, _audit, watch = self._watch_receipt()
        for kw in ({"authorized": "yes"},
                   {"authorized": 1},
                   {"authorized": True,
                    "external_authorized": "true"}):
            with self.assertRaises(ValueError):
                self._deliver(watch, **kw)
        secret = "ghp_" + "g" * 24
        with self.assertRaises(ValueError) as caught:
            self._deliver(watch, authorized=secret)
        self.assertNotIn("g" * 24, str(caught.exception))
        policy = self._policy()
        policy["channels"][0]["target_ref"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.plan_delivery674_audit_watch_delivery(
                watch, policy, now=self.NOW)
        self.assertNotIn("g" * 24, str(caught.exception))
        forged = self._copy(watch[self.AWATCH_RECEIPT])
        forged["note"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.plan_delivery674_audit_watch_delivery(
                forged, self._policy(), now=self.NOW)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_retry_dead_letter_and_cooldown(self):
        _base, _audit, watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope["attempt"])
            return {"status": "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch, authorized=True,
            external_authorized=True, sender=sender)
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            report["outcome_counts"], {"dead_letter": 1})
        self.assertEqual(len(report["retry_plan"]), 1)
        self.assertEqual(
            report["retry_plan"][0]["backoff_s"], 30)
        self.assertEqual(
            report["retry_plan"][0]["next_attempt"], 2)
        cooled = fabric.deliver_delivery674_audit_watch_delivery(  # noqa: E501
            watch, self._policy(cooldown_s=3600),
            authorized=True, external_authorized=True,
            sender=sender, prior_delivery=report,
            now="2026-12-26T00:00:10+00:00")
        self.assertEqual(
            cooled["outcome_counts"],
            {"suppressed_cooldown": 1})
        self.assertEqual(calls, [1, 2])
        verified = fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
            report, watch, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)

    def test_verify_refuses_forged_authority_rehashed(self):
        _base, _audit, watch = self._watch_receipt()
        report = self._deliver(
            watch, authorized=True,
            external_authorized=True,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})

        def rehash(forged):
            forged["report_receipt_sha256"] = fabric._sha({
                "plan": forged["plan_receipt_sha256"],
                "outcomes": forged["outcomes"],
                "retry_plan": forged["retry_plan"],
                "partial_delivery":
                    forged["partial_delivery"],
                "chain_head": forged["chain_head_sha256"]})
            return forged

        for mutate in (
                lambda r: r.update(fixed_claimed=True),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    authority="signed: trust me"),
                lambda r: r["outcomes"][0].update(
                    fixture=True),
                lambda r: r.update(
                    outcome_counts={"delivered_live": 2}),
                lambda r: r["envelopes"][0].update(
                    event="fixture_as_live")):
            forged = rehash(self._copy(report))
            mutate(forged)
            rehash(forged)
            with self.assertRaises(ValueError, msg=str(mutate)):
                fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
                    forged, watch, self._policy(),
                    now=self.NOW)

    def test_watch_receipt_tamper_refused(self):
        _base, _audit, watch = self._watch_receipt()
        receipt = self._copy(watch[self.AWATCH_RECEIPT])
        receipt["event_names"] = ["no_change"]
        receipt["events"] = [{
            "event": "no_change", "severity": "low",
            "code": None}]
        receipt["severity_counts"] = {"low": 1}
        core = {k: v for k, v in receipt.items()
                if k != "watch_receipt_sha256"}
        receipt["watch_receipt_sha256"] = fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.plan_delivery674_audit_watch_delivery(
                receipt, self._policy(), now=self.NOW)
        refused = verification_fabric(
            self.PLAN, **{self.AWATCH_RECEIPT: receipt,
                          "delivery_policy":
                              self._policy()})
        self.assertFalse(refused["ok"])

    def test_no_change_quiet_and_critical_events(self):
        base, audit, watch = self._watch_receipt()
        quiet = fabric.watch_delivery674_audit(
            audit, self._copy(audit))
        self.assertEqual(quiet["event_names"], ["no_change"])
        plan = fabric.plan_delivery674_audit_watch_delivery(
            quiet, self._policy(), now=self.NOW)
        self.assertEqual(plan["envelopes_total"], 0)
        self.assertEqual(
            plan["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")
        report = self._deliver(quiet)
        self.assertEqual(report["outcomes"], [])
        verified = fabric.verify_delivery674_audit_watch_delivery(  # noqa: E501
            report, quiet, self._policy(), now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        gated = fabric.plan_delivery674_audit_watch_delivery(
            watch, self._policy(min_severity="critical"),
            now=self.NOW)
        self.assertEqual(gated["envelopes_total"], 0)
        self.assertEqual(
            gated["decisions"][0]["decision"],
            "below_min_severity")
        # Clean -> dead audit watch events are enveloped
        # at their sealed severities, never rounded quiet
        # and a resolved/clean claim is never a fix.
        dead = base._dead_audit()
        alarmed = fabric.watch_delivery674_audit(audit, dead)
        self.assertIn("clean_lost", alarmed["event_names"])
        plan = fabric.plan_delivery674_audit_watch_delivery(
            alarmed, self._policy(), now=self.NOW)
        self.assertGreater(plan["envelopes_total"], 1)
        self.assertTrue(any(
            e["severity"] in ("high", "critical")
            for e in plan["envelopes"]))
        self.assertFalse(plan["fixed_claimed"])

    def test_caps_refuse_named(self):
        _base, _audit, watch = self._watch_receipt()
        for policy in (
                self._policy(max_attempts=6),
                self._policy(cooldown_s=86_401),
                self._policy(retry_backoff_s=3_601),
                self._policy(channels=[{
                    "channel_id": f"c{i}",
                    "kind": "team_chat",
                    "target_ref": "room"}
                    for i in range(17)])):
            with self.assertRaises(ValueError) as caught:
                fabric.plan_delivery674_audit_watch_delivery(
                    watch, policy, now=self.NOW)
            self.assertTrue(str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            fabric.plan_delivery674_audit_watch_delivery(
                watch, self._policy(),
                prior_receipts=[{}] * 1025, now=self.NOW)
        self.assertIn("1024", str(caught.exception))

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        self.assertEqual(
            parse_plain(
                f"plan {phrase} delivery audit watch "
                "delivery")["action"], self.PLAN)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit watch "
                "delivery")["action"], self.VERIFY)
        # Neighbour watch keeps its action; plain words
        # never resolve to the executing deliver action.
        self.assertEqual(
            parse_plain(
                f"watch {phrase} delivery audit")["action"],
            self.AWATCH)
        self.assertNotEqual(
            parse_plain(
                f"deliver {phrase} delivery audit watch "
                "delivery")["action"], self.DELIVER)
        status = verification_fabric("status")
        for action in (self.PLAN, self.DELIVER, self.VERIFY):
            self.assertIn(action, status["actions"])
        self.assertIn(
            "fixture_as_live",
            status["bounds"][
                "delivery674_audit_watch_delivery"
                "_event_severity"])
        self.assertEqual(
            method_gate("GET", self.PLAN)["http_status"],
            405)
        self.assertEqual(
            method_gate("GET", self.DELIVER)["http_status"],
            405)
        self.assertTrue(
            method_gate("GET", self.VERIFY)["ok"])
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, watch = self._watch_receipt()
        report = self._deliver(
            watch, authorized=True,
            external_authorized=True)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET verify is a pure read.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(report),
                    self.AWATCH_RECEIPT: _json.dumps(
                        watch[self.AWATCH_RECEIPT]),
                    "delivery_policy": _json.dumps(
                        self._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET plan/deliver and GET prior are POST-only.
        for query in (
                {"action": self.PLAN},
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.PRIOR: _json.dumps(report)}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity: deliver over HTTP injects no
        # sender, so it is a named rung-down receipt and
        # no external send is claimed.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    self.AWATCH_RECEIPT:
                        watch[self.AWATCH_RECEIPT],
                    "delivery_policy": self._policy(),
                    "authorized": True,
                    "external_authorized": True,
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertEqual(
            posted["outcome_counts"],
            {"rung_down_no_sender_injected": 1})
        self.assertFalse(posted["external_send_claimed"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    self.REPORT: posted,
                    self.AWATCH_RECEIPT:
                        watch[self.AWATCH_RECEIPT],
                    "delivery_policy": self._policy(),
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery723AuditWatchTests(unittest.TestCase):
    """Read-only delivery audit + audit-watch + verify
    over PR723 delivery receipts (stacked on #723):
    hash recomputation, completeness, dedupe/cooldown/
    retry re-derived, envelopes re-derived from watch +
    policy, previous+current audit receipts hash-verified
    before diffing, baseline/no_change/clean lost+
    regained/new+resolved+grown findings/severity/chain/
    totals/outcome/partial/rederived shifts, fixture-as-
    live/ack-as-fixed/forged-authority critical even
    rehashed, resolved never fixed, secret refusal
    without echo, caps refuse named, plain-word parity,
    GET pure-read and POST parity, no sender called,
    receipt-only/no external send."""

    AUDIT = fabric.DELIVERY723_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY723_AUDIT_VERIFY_ACTION
    AWATCH = fabric.DELIVERY723_AUDIT_WATCH_ACTION
    AWATCH_VERIFY = \
        fabric.DELIVERY723_AUDIT_WATCH_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    AWATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    REPORT = B + "_delivery_audit_watch_delivery_report"
    PRIOR = B + "_delivery_audit_watch_delivery_prior"
    NOWP = B + "_delivery_audit_watch_delivery_now"
    AUDIT_RECEIPT = (
        B + "_delivery_audit_watch_delivery_audit_receipt")
    AUDIT_PRIOR = (
        B + "_delivery_audit_watch_delivery_audit_prior")
    AWATCH723_RECEIPT = (
        B + "_delivery_audit_watch_delivery_audit_watch"
        "_receipt")
    NOW = "2026-12-26T00:00:00+00:00"

    def _base(self):
        return Delivery674AuditWatchDeliveryTests()

    def _report(self, sender=None, policy=None, **kw):
        base = self._base()
        _b, _audit, watch = base._watch_receipt()
        report = base._deliver(
            watch, policy,
            authorized=kw.pop("authorized", True),
            external_authorized=kw.pop(
                "external_authorized", True),
            sender=sender, **kw)
        return base, watch, report

    def _acked(self):
        return self._report(
            sender=lambda e: {"status": "acked",
                              "evidence_label": "live"})

    def _clean_audit(self):
        base, watch, report = self._acked()
        audit = fabric.audit_delivery723_delivery(
            report, watch, base._policy(), now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        return base, watch, report, audit

    def _dead_audit(self):
        _base, _watch, dead = self._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        audit = fabric.audit_delivery723_delivery(dead)
        self.assertFalse(audit["clean"])
        return audit

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash_report(forged):
        forged["report_receipt_sha256"] = fabric._sha({
            "plan": forged["plan_receipt_sha256"],
            "outcomes": forged["outcomes"],
            "retry_plan": forged["retry_plan"],
            "partial_delivery": forged["partial_delivery"],
            "chain_head": forged["chain_head_sha256"]})
        return forged

    def test_clean_audit_and_verify_rederived(self):
        base, watch, report, audit = self._clean_audit()
        self.assertTrue(audit["rederived_envelopes"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertEqual(
            audit[self.AUDIT_RECEIPT]
            ["audit_receipt_sha256"],
            audit["audit_receipt_sha256"])
        verified = fabric.verify_delivery723_audit(
            audit, report, watch, base._policy(),
            now=self.NOW)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["reaudited"])
        self.assertFalse(verified["fixed_claimed"])

    def test_blocked_dead_letter_and_fixture_findings(self):
        _base, _watch, blocked = self._report(
            authorized=False, external_authorized=False)
        audit = fabric.audit_delivery723_delivery(blocked)
        self.assertTrue(audit["clean"], audit["findings"])
        base, watch, dead = self._report(
            sender=lambda e: {"status": "failed",
                              "evidence_label": "live"})
        self.assertEqual(
            dead["outcome_counts"], {"dead_letter": 1})
        audit = fabric.audit_delivery723_delivery(
            dead, watch, base._policy(), now=self.NOW)
        self.assertIn("incomplete_delivery",
                      self._codes(audit))
        self.assertFalse(audit["clean"])
        policy = base._policy(fixture=True, max_attempts=1)
        _b, _w, fixture = self._report(
            policy=policy,
            sender=lambda e: {"status": "acked",
                              "evidence_label": "fixture"})
        audit = fabric.audit_delivery723_delivery(fixture)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(
            fixture["outcome_counts"],
            {"delivered_fixture": 1})
        self.assertEqual(fixture["live_deliveries"], 0)

    def test_fixture_live_ack_fixed_critical_rehashed(self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["outcomes"][0]["fixture"] = True
        self._rehash_report(forged)
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("fixture_as_live", self._codes(audit))
        self.assertGreaterEqual(
            audit["severity_counts"].get("critical", 0), 1)
        forged = self._copy(report)
        forged["fixed_claimed"] = True
        forged["ack_is_not_fixed"] = False
        forged["authority"] = "signed: trust me"
        self._rehash_report(forged)
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("forged_authority_claim",
                      self._codes(audit))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))
        clean_audit = fabric.audit_delivery723_delivery(
            report)
        verified = fabric.verify_delivery723_audit(
            clean_audit, forged)
        self.assertFalse(verified["valid"])
        self.assertIn("reaudit_findings_mismatch",
                      verified["findings"])

    def test_tamper_chain_envelope_and_counts(self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["receipts"][0]["detail"] = "edited"
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("receipt_chain_broken",
                      self._codes(audit))
        forged = self._copy(report)
        forged["envelopes"][0]["event"] = "fixture_as_live"
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("envelope_hash_mismatch",
                      self._codes(audit))
        self.assertIn("event_severity_inconsistent",
                      self._codes(audit))
        forged = self._copy(report)
        forged["outcome_counts"] = {"delivered_live": 2}
        forged["live_deliveries"] = 2
        self._rehash_report(forged)
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("outcome_counts_mismatch",
                      self._codes(audit))
        self.assertIn("live_deliveries_mismatch",
                      self._codes(audit))

    def test_secret_no_echo_and_raw_target(self):
        _base, _watch, report = self._acked()
        secret = "ghp_" + "g" * 24
        forged = self._copy(report)
        forged["outcomes"][0]["detail"] = secret
        self._rehash_report(forged)
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        self.assertNotIn("g" * 24, str(audit))
        forged = self._copy(report)
        forged["envelopes"][0]["target_ref"] = "ops-room"
        audit = fabric.audit_delivery723_delivery(forged)
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        clean = fabric.audit_delivery723_delivery(report)
        poisoned = self._copy(clean[self.AUDIT_RECEIPT])
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.verify_delivery723_audit(poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            fabric.watch_delivery723_audit(None, poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_caps_refuse_named(self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["envelopes"] = forged["envelopes"] * (
            fabric.MAX_ALERT_ENVELOPES + 1)
        with self.assertRaises(ValueError) as caught:
            fabric.audit_delivery723_delivery(forged)
        self.assertIn("cap", str(caught.exception))
        _b, _w, _r, audit = self._clean_audit()
        forged = self._copy(audit[self.AUDIT_RECEIPT])
        forged["findings"] = [{
            "code": "incomplete_delivery",
            "severity": "medium",
            "envelope_sha256": None,
            "channel_id": None}] * (
                fabric.MAX_ALERT_ENVELOPES * 4 + 1)
        with self.assertRaises(ValueError) as caught:
            fabric.verify_delivery723_audit(forged)
        self.assertIn("cap", str(caught.exception))

    def test_watch_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = \
            self._clean_audit()
        watched = fabric.watch_delivery723_audit(
            None, audit)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertTrue(watched["clean"])
        self.assertFalse(watched["fixed_claimed"])
        self.assertFalse(
            watched["external_send_claimed"])
        self.assertEqual(
            watched[self.AWATCH723_RECEIPT]
            ["watch_receipt_sha256"],
            watched["watch_receipt_sha256"])
        verified = fabric.verify_delivery723_audit_watch(
            watched, None, audit)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rewatched"])
        quiet = fabric.watch_delivery723_audit(audit, audit)
        self.assertEqual(quiet["event_names"],
                         ["no_change"])
        verified = fabric.verify_delivery723_audit_watch(
            quiet)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_clean_lost_regained_resolved_not_fixed(
            self):
        _base, _watch, _report, clean = \
            self._clean_audit()
        dead = self._dead_audit()
        lost = fabric.watch_delivery723_audit(clean, dead)
        self.assertIn("clean_lost", lost["event_names"])
        self.assertIn("new_finding", lost["event_names"])
        self.assertFalse(lost["clean"])
        verified = fabric.verify_delivery723_audit_watch(
            lost, clean, dead)
        self.assertTrue(verified["valid"], verified)
        regained = fabric.watch_delivery723_audit(
            dead, clean)
        self.assertIn("clean_regained",
                      regained["event_names"])
        self.assertIn("finding_resolved",
                      regained["event_names"])
        # A resolved finding is watch evidence only.
        self.assertFalse(regained["fixed_claimed"])
        self.assertTrue(regained["ack_is_not_fixed"])

    def test_watch_critical_and_forged_no_change_rehashed(
            self):
        _base, _watch, report = self._acked()
        forged = self._copy(report)
        forged["fixed_claimed"] = True
        forged["ack_is_not_fixed"] = False
        self._rehash_report(forged)
        audit = fabric.audit_delivery723_delivery(forged)
        watched = fabric.watch_delivery723_audit(
            None, audit)
        self.assertIn("ack_counted_as_fixed",
                      watched["event_names"])
        self.assertIn("forged_authority_claim",
                      watched["event_names"])
        self.assertEqual(
            watched["severity_counts"].get("critical", 0)
            >= 2, True)
        # Alarms edited away into no_change, rehashed:
        # sealed snapshots re-derive, so verify refuses
        # even without resupplied audit receipts.
        edited = self._copy(
            watched[self.AWATCH723_RECEIPT])
        edited["events"] = [{
            "event": "no_change", "severity": "low",
            "code": None}]
        edited["event_names"] = ["no_change"]
        edited["severity_counts"] = {"low": 1}
        core = {k: v for k, v in edited.items()
                if k != "watch_receipt_sha256"}
        edited["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery723_audit_watch(
            edited)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "events_do_not_rederive_from_snapshots",
            verified["findings"])
        verified = fabric.verify_delivery723_audit_watch(
            edited, None, audit)
        self.assertFalse(verified["valid"])

    def test_watch_tamper_forged_authority(self):
        _base, _watch, _report, audit = \
            self._clean_audit()
        watched = fabric.watch_delivery723_audit(
            None, audit)
        forged = self._copy(
            watched[self.AWATCH723_RECEIPT])
        forged["fixed_claimed"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery723_audit_watch(
            forged)
        self.assertFalse(verified["valid"])
        self.assertIn("forged_authority_claim",
                      verified["findings"])
        forged_audit = self._copy(
            audit[self.AUDIT_RECEIPT])
        forged_audit["findings"] = [{
            "code": "fixture_as_live",
            "severity": "low",
            "envelope_sha256": None,
            "channel_id": None}]
        forged_audit["severity_counts"] = {"low": 1}
        forged_audit["clean"] = False
        core = {k: v for k, v in forged_audit.items()
                if k != "audit_receipt_sha256"}
        forged_audit["audit_receipt_sha256"] = \
            fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.watch_delivery723_audit(
                None, forged_audit)

    def test_no_change_quiet_and_partial(self):
        base = self._base()
        _b, _audit, watch = base._watch_receipt()
        # no_change watch receipt delivers nothing; its
        # audit is clean with zero envelopes.
        audit697 = Delivery674AuditWatchTests()
        _b2, _w2, _r2, clean697 = audit697._clean_audit()
        quiet_watch = fabric.watch_delivery674_audit(
            clean697, clean697)
        self.assertEqual(quiet_watch["event_names"],
                         ["no_change"])
        report = base._deliver(quiet_watch)
        audit = fabric.audit_delivery723_delivery(
            report, quiet_watch, base._policy(),
            now=self.NOW)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["envelopes_total"], 0)
        policy = base._policy(channels=[
            {"channel_id": "ops", "kind": "team_chat",
             "target_ref": "ops-room"},
            {"channel_id": "ops2", "kind": "team_chat",
             "target_ref": "ops-room-2"}])

        def sender(envelope):
            if envelope["channel_id"] == "ops":
                return {"status": "acked",
                        "evidence_label": "live"}
            return {"status": "failed",
                    "evidence_label": "live"}

        _b3, _w3, partial = self._report(
            policy=policy, sender=sender)
        self.assertTrue(partial["partial_delivery"])
        audit = fabric.audit_delivery723_delivery(partial)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        self.assertNotIn("partial_delivery_mismatch",
                         self._codes(audit))
        _b4, _w4, _r4, clean = self._clean_audit()
        watched = fabric.watch_delivery723_audit(
            clean, audit)
        self.assertIn("partial_delivery_started",
                      watched["event_names"])

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        self.assertEqual(
            parse_plain(
                f"audit {phrase} delivery audit watch "
                "delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit watch "
                "delivery audit")["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_plain(
                f"watch {phrase} delivery audit watch "
                "delivery audit watch")["action"],
            self.AWATCH)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit watch "
                "delivery audit watch")["action"],
            self.AWATCH_VERIFY)
        # Neighbour delivery actions keep theirs; plain
        # words never resolve to the executing deliver.
        base = self._base()
        self.assertEqual(
            parse_plain(
                f"plan {phrase} delivery audit watch "
                "delivery")["action"], base.PLAN)
        self.assertEqual(
            parse_plain(
                f"verify {phrase} delivery audit watch "
                "delivery")["action"], base.VERIFY)
        status = verification_fabric("status")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.AWATCH, self.AWATCH_VERIFY):
            self.assertIn(action, status["actions"])
        self.assertEqual(
            status["bounds"]["delivery723_audit_findings"]
            ["fixture_as_live"], "critical")
        self.assertEqual(
            status["bounds"]
            ["delivery723_audit_watch_events"]
            ["fixture_as_live"], "critical")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.AWATCH, self.AWATCH_VERIFY):
            self.assertTrue(
                method_gate("GET", action)["ok"])
        self.assertEqual(
            method_gate("GET", base.DELIVER)
            ["http_status"], 405)
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        base2, watch, report, audit = self._clean_audit()
        watched = fabric.watch_delivery723_audit(
            None, audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET audit/audit-verify/watch/watch-verify are
        # pure reads.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.REPORT: _json.dumps(report),
                    self.AWATCH_RECEIPT: _json.dumps(
                        watch[self.AWATCH_RECEIPT]),
                    "delivery_policy": _json.dumps(
                        base2._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["clean"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT_VERIFY,
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT]),
                    self.REPORT: _json.dumps(report),
                    self.AWATCH_RECEIPT: _json.dumps(
                        watch[self.AWATCH_RECEIPT]),
                    "delivery_policy": _json.dumps(
                        base2._policy())}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AWATCH,
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT])}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["baseline"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AWATCH_VERIFY,
                    self.AWATCH723_RECEIPT: _json.dumps(
                        watched[self.AWATCH723_RECEIPT]),
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET prior/now/previous-audit and GET deliver
        # are POST-only.
        for query in (
                {"action": base.DELIVER},
                {"action": self.AUDIT,
                 self.PRIOR: _json.dumps(report)},
                {"action": self.AUDIT_VERIFY,
                 self.NOWP: _json.dumps(self.NOW)},
                {"action": self.AWATCH,
                 self.AUDIT_PRIOR: _json.dumps(
                     audit[self.AUDIT_RECEIPT])}):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", query))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AUDIT,
                    self.REPORT: report,
                    self.AWATCH_RECEIPT:
                        watch[self.AWATCH_RECEIPT],
                    "delivery_policy": base2._policy(),
                    self.NOWP: self.NOW}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertTrue(posted["clean"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AWATCH,
                    self.AUDIT_PRIOR:
                        audit[self.AUDIT_RECEIPT],
                    self.AUDIT_RECEIPT:
                        posted[self.AUDIT_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AWATCH_VERIFY,
                    self.AWATCH723_RECEIPT:
                        watched[self.AWATCH723_RECEIPT],
                    self.AUDIT_RECEIPT:
                        audit[self.AUDIT_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery723AuditWatchDeliveryTests(
        unittest.TestCase):
    """Summary-only delivery + verify over PR740
    delivery-audit-watch receipts (stacked on #740):
    injected sender receives summary+hash only, no
    inline watch receipt, strict-bool authorize,
    plan-only named when no sender / non-True /
    non-callable, dirty watch advisory never a gate,
    verify re-derives refusing forged claims, inline
    payloads and sent-without-sender-hash,
    external_send_claimed=false, fixed_claimed=false,
    plain-word plan/verify only, GET verify pure-read,
    plan/deliver POST-only, POST parity."""

    PLAN = fabric.DELIVERY723_AUDIT_WATCH_DELIVERY_PLAN_ACTION  # noqa: E501
    DELIVER = fabric.DELIVERY723_AUDIT_WATCH_DELIVER_ACTION
    VERIFY = \
        fabric.DELIVERY723_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9)
    WATCH_RECEIPT = (
        B + "_delivery_audit_watch_delivery_audit_watch"
        "_receipt")
    REPORT = (
        B + "_delivery_audit_watch_delivery_audit_watch"
        "_delivery_report")
    RECEIPT_KEY = \
        fabric.DELIVERY723_AUDIT_WATCH_DELIVERY_RECEIPT_KEY

    def _base(self):
        return Delivery723AuditWatchTests()

    def _watch(self):
        base = self._base()
        _b, _w, _r, audit = base._clean_audit()
        watched = fabric.watch_delivery723_audit(
            None, audit)
        self.assertTrue(watched["clean"])
        return base, audit, watched

    def _dirty_watch(self):
        base, audit, _watched = self._watch()
        dead = base._dead_audit()
        watched = fabric.watch_delivery723_audit(
            audit, dead)
        self.assertFalse(watched["clean"])
        return base, watched

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged):
        core = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = fabric._sha(core)
        return forged

    def _sent(self):
        _base, _audit, watched = self._watch()
        calls = []

        def sender(payload):
            calls.append(payload)
            return {"status": "acked",
                    "evidence_label": "live"}

        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched, authorized=True, sender=sender)
        return watched, calls, report

    def test_plan_summary_only_and_verify(self):
        _base, _audit, watched = self._watch()
        plan = fabric.plan_delivery723_audit_watch_delivery(
            watched)
        self.assertEqual(plan["status"], "planned_only")
        self.assertFalse(plan["external_send_claimed"])
        self.assertFalse(plan["fixed_claimed"])
        self.assertTrue(plan["ack_is_not_fixed"])
        self.assertNotIn("summary", plan)
        self.assertNotIn(self.WATCH_RECEIPT, plan)
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                plan, watched)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_summary"])
        self.assertFalse(verified["fixed_claimed"])
        self.assertFalse(
            verified["external_send_claimed"])

    def test_sent_summary_only_to_injected_sender(self):
        watched, calls, report = self._sent()
        self.assertEqual(
            report["status"], "sent_via_injected_sender")
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            set(calls[0]), {"summary", "summary_sha256"})
        summary = calls[0]["summary"]
        self.assertEqual(
            summary["watch_receipt_sha256"],
            watched["watch_receipt_sha256"])
        self.assertNotIn("current", summary)
        self.assertNotIn("events", summary)
        self.assertEqual(
            calls[0]["summary_sha256"],
            report["summary_sha256"])
        self.assertTrue(
            fabric._is_hash(
                report["sender_result_sha256"]))
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                report, watched)
        self.assertTrue(verified["valid"], verified)

    def test_plan_only_no_sender_named(self):
        _base, _audit, watched = self._watch()
        for authorized in (False, True):
            report = \
                fabric.deliver_delivery723_audit_watch_delivery(  # noqa: E501
                    watched, authorized=authorized)
            self.assertEqual(
                report["status"], "plan_only_no_sender")
            self.assertEqual(
                report["delivery"],
                "plan_only_no_external_send")
            self.assertIsNone(
                report["sender_result_sha256"])
            self.assertFalse(
                report["external_send_claimed"])
            verified = \
                fabric.verify_delivery723_audit_watch_delivery(  # noqa: E501
                    report, watched)
            self.assertTrue(verified["valid"], verified)

    def test_plan_only_non_true_authorize_strict_bool(self):
        _base, _audit, watched = self._watch()
        calls = []

        def sender(payload):
            calls.append(payload)
            return {"status": "acked",
                    "evidence_label": "live"}

        for authorized in (False, None, 1, "true", "yes"):
            report = \
                fabric.deliver_delivery723_audit_watch_delivery(  # noqa: E501
                    watched, authorized=authorized,
                    sender=sender)
            self.assertEqual(
                report["status"],
                "plan_only_not_authorized", authorized)
            self.assertFalse(report["authorized"])
        self.assertEqual(calls, [])

    def test_plan_only_non_callable_sender_named(self):
        _base, _audit, watched = self._watch()
        for sender in ("ops-room", 123, {"send": True}):
            report = \
                fabric.deliver_delivery723_audit_watch_delivery(  # noqa: E501
                    watched, authorized=True,
                    sender=sender)
            self.assertEqual(
                report["status"],
                "plan_only_sender_not_callable")
            self.assertFalse(report["sender_callable"])
            self.assertFalse(
                report["external_send_claimed"])
            verified = \
                fabric.verify_delivery723_audit_watch_delivery(  # noqa: E501
                    report, watched)
            self.assertTrue(verified["valid"], verified)

    def test_dirty_watch_advisory_never_gate(self):
        _base, watched = self._dirty_watch()
        calls = []

        def sender(payload):
            calls.append(payload)
            return {"status": "delivered",
                    "evidence_label": "live"}

        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched, authorized=True, sender=sender)
        self.assertEqual(
            report["status"], "sent_via_injected_sender")
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["clean"])
        self.assertTrue(
            calls[0]["summary"]["dirty_watch_advisory"])
        self.assertIn(
            "dirty watch advisory",
            calls[0]["summary"]["plain_summary"])
        self.assertFalse(report["fixed_claimed"])
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                report, watched)
        self.assertTrue(verified["valid"], verified)

    def test_sender_failure_and_invalid_rung_down(self):
        _base, _audit, watched = self._watch()
        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched, authorized=True,
                sender=lambda p: {
                    "status": "failed",
                    "evidence_label": "live"})
        self.assertEqual(
            report["status"], "sender_reported_failed")
        self.assertTrue(
            fabric._is_hash(
                report["sender_result_sha256"]))
        self.assertFalse(report["external_send_claimed"])

        def boom(payload):
            raise RuntimeError("down")

        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched, authorized=True, sender=boom)
        self.assertEqual(
            report["status"],
            "rung_down_sender_exception")
        self.assertIsNone(report["sender_result_sha256"])
        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched, authorized=True,
                sender=lambda p: {"status": "sent-ish"})
        self.assertEqual(
            report["status"],
            "rung_down_sender_result_invalid")
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                report, watched)
        self.assertTrue(verified["valid"], verified)

    def test_tampered_watch_refused_sender_not_called(self):
        _base, _audit, watched = self._watch()
        calls = []

        def sender(payload):
            calls.append(payload)
            return {"status": "acked",
                    "evidence_label": "live"}

        forged = self._copy(watched[self.WATCH_RECEIPT])
        forged["events"] = [{
            "event": "no_change", "severity": "low",
            "code": None}]
        forged["event_names"] = ["no_change"]
        forged["severity_counts"] = {"low": 1}
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery723_audit_watch_delivery(
                forged, authorized=True, sender=sender)
        self.assertEqual(calls, [])
        secret = "ghp_" + "g" * 24
        poisoned = self._copy(watched[self.WATCH_RECEIPT])
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.plan_delivery723_audit_watch_delivery(
                poisoned)
        self.assertNotIn("g" * 24, str(caught.exception))

    def test_verify_refuses_forged_claims_rehashed(self):
        watched, _calls, report = self._sent()
        for claim in ("fixed_claimed",
                      "external_send_claimed",
                      "scheduler_claimed",
                      "persistence_claimed"):
            forged = self._copy(report[self.RECEIPT_KEY])
            forged[claim] = True
            self._rehash(forged)
            verified = \
                fabric.verify_delivery723_audit_watch_delivery(  # noqa: E501
                    forged, watched)
            self.assertFalse(verified["valid"], claim)
            self.assertIn(
                "forged_authority_claim",
                verified["findings"])
        forged = self._copy(report[self.RECEIPT_KEY])
        forged["ack_is_not_fixed"] = False
        forged["authority"] = "signed: trust me"
        self._rehash(forged)
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                forged, watched)
        self.assertIn(
            "ack_counted_as_fixed", verified["findings"])
        self.assertIn(
            "forged_authority_claim",
            verified["findings"])

    def test_verify_refuses_inline_and_sent_no_hash(self):
        watched, _calls, report = self._sent()
        for key, value in (
                ("summary", {"event_names": []}),
                ("watch_receipt", {"format": "x"}),
                (self.WATCH_RECEIPT, {"format": "x"}),
                ("events", []),
                ("sender_result", {"status": "acked"})):
            forged = self._copy(report[self.RECEIPT_KEY])
            forged[key] = value
            self._rehash(forged)
            verified = \
                fabric.verify_delivery723_audit_watch_delivery(  # noqa: E501
                    forged, watched)
            self.assertFalse(verified["valid"], key)
            self.assertIn(
                "inline_payload_present",
                verified["findings"])
        forged = self._copy(report[self.RECEIPT_KEY])
        forged["sender_result_sha256"] = None
        self._rehash(forged)
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                forged, watched)
        self.assertIn(
            "sent_without_sender_hash",
            verified["findings"])
        forged = self._copy(report[self.RECEIPT_KEY])
        forged["status"] = "plan_only_no_sender"
        self._rehash(forged)
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                forged, watched)
        self.assertIn(
            "plan_only_with_sender_hash",
            verified["findings"])

    def test_verify_rederives_summary_mismatch(self):
        watched, _calls, report = self._sent()
        _base, dirty = self._dirty_watch()
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                report, dirty)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "summary_hash_mismatch", verified["findings"])
        self.assertIn(
            "watch_hash_mismatch", verified["findings"])
        forged = self._copy(report[self.RECEIPT_KEY])
        forged["event_names"] = ["no_change"]
        forged["dirty_watch_advisory"] = True
        self._rehash(forged)
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                forged, watched)
        self.assertIn(
            "event_names_mismatch", verified["findings"])
        self.assertIn(
            "dirty_advisory_mismatch",
            verified["findings"])
        # Without the watch receipt, internal claims
        # still recompute; nothing is minted.
        verified = \
            fabric.verify_delivery723_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["rederived_summary"])

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9)
        suffix = (
            " delivery audit watch delivery audit watch"
            " delivery")
        self.assertEqual(
            parse_plain(f"plan {phrase}{suffix}")["action"],
            self.PLAN)
        # Plain deliver wording plans only, never sends
        # or authorizes.
        self.assertEqual(
            parse_plain(
                f"deliver {phrase}{suffix}")["action"],
            self.PLAN)
        self.assertEqual(
            parse_plain(
                f"verify {phrase}{suffix}")["action"],
            self.VERIFY)
        from pathlib import Path as _Path
        root = _Path(__file__).resolve().parents[1]
        for doc in ("README.md", "ARCHITECTURE.md",
                    "docs/SUITE_RUNTIME.md"):
            self.assertGreater(
                (root / doc).stat().st_size, 10_000, doc)
        status = verification_fabric("status")
        for action in (self.PLAN, self.DELIVER,
                       self.VERIFY):
            self.assertIn(action, status["actions"])
        self.assertIn(
            "plan_only_no_sender",
            status["bounds"][
                "delivery723_audit_watch_delivery_"
                "statuses"])
        self.assertTrue(
            method_gate("GET", self.VERIFY)["ok"])
        self.assertEqual(
            method_gate("GET", self.PLAN)["http_status"],
            405)
        self.assertEqual(
            method_gate("GET", self.DELIVER)
            ["http_status"], 405)
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        _base, _audit, watched = self._watch()
        _w, _calls, report = self._sent()

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET verify is a pure read.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(
                        report[self.RECEIPT_KEY]),
                    self.WATCH_RECEIPT: _json.dumps(
                        watched[self.WATCH_RECEIPT])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # GET plan/deliver are POST-only.
        for action in (self.PLAN, self.DELIVER):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(
                    request("GET", {"action": action}))
            self.assertEqual(
                caught.exception.status, 405)
        # POST parity: no sender on the HTTP surface,
        # so deliver is plan-only named even when
        # authorized, and no external send is claimed.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.PLAN,
                    self.WATCH_RECEIPT:
                        watched[self.WATCH_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["status"],
            "planned_only")
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.DELIVER,
                    "authorized": True,
                    self.WATCH_RECEIPT:
                        watched[self.WATCH_RECEIPT]}))
        self.assertEqual(code, 200)
        posted = _json.loads(payload)
        self.assertEqual(
            posted["status"], "plan_only_no_sender")
        self.assertFalse(posted["external_send_claimed"])
        self.assertFalse(posted["fixed_claimed"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    self.REPORT: report[self.RECEIPT_KEY],
                    self.WATCH_RECEIPT:
                        watched[self.WATCH_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery771AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR771 summary-only delivery receipts (stacked on
    #771): sent vs plan-only recount, present-or-null
    totals never zero-filled, delivery keys re-derived
    (mismatch critical, duplicates counted), forged
    external/fixed/gating/fixture-live claims
    critical, sealed zero thresholds,
    external_send_claimed=false, fixed_claimed=false,
    gating_authorized=false always, fixture!=live,
    ack/watch!=fixed, plain-word audit/watch/verify
    only, GET pure-read, previous-audit POST-only,
    POST parity."""

    AUDIT = fabric.DELIVERY771_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY771_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY771_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY771_AUDIT_WATCH_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"

    def _base(self):
        return Delivery723AuditWatchDeliveryTests()

    def _sent(self):
        _watched, _calls, report = self._base()._sent()
        return report[fabric.
                      DELIVERY723_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501

    def _plan_only(self):
        base = self._base()
        _b, _a, watched = base._watch()
        report = \
            fabric.deliver_delivery723_audit_watch_delivery(
                watched)
        return report[fabric.
                      DELIVERY723_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items()
                if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery771_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(
            audit["thresholds"],
            {"critical": 0, "high": 0, "medium": 0,
             "low": 0})
        verified = fabric.verify_delivery771_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])
        self.assertFalse(verified["gating_authorized"])

    def test_present_or_null_totals_never_zero_filled(self):
        audit = fabric.audit_delivery771_delivery(
            [self._sent()])
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertIsNone(
            audit["totals"]["sender_reported_failed"])
        self.assertIsNone(
            audit["totals"]["duplicate_delivery_keys"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery771_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        row = [r for r in claimed["findings"]
               if r["code"] == "zero_filled_total"][0]
        self.assertEqual(row["severity"], "critical")
        self.assertFalse(claimed["clean"])

    def test_claimed_totals_recount_mismatch_critical(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery771_delivery(
            receipts,
            claimed_totals={"sent": 2, "plan_only": 1,
                            "receipts": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(audit))
        self.assertFalse(audit["clean"])
        ok = fabric.audit_delivery771_delivery(
            receipts,
            claimed_totals={"sent": 1, "plan_only": 1,
                            "receipts": 2,
                            "rung_down": None})
        self.assertTrue(ok["clean"], ok)

    def test_delivery_key_rederived_mismatch_critical(self):
        sent = self._sent()
        key = fabric._delivery771_key(sent)
        carried = self._copy(sent)
        carried["delivery_key"] = key
        self._rehash(carried)
        audit = fabric.audit_delivery771_delivery([carried])
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["delivery_keys"], [key])
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        self._rehash(forged)
        audit = fabric.audit_delivery771_delivery([forged])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))
        row = [r for r in audit["findings"]
               if r["code"] == "delivery_key_mismatch"][0]
        self.assertEqual(row["severity"], "critical")

    def test_duplicate_keys_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery771_delivery(
            [sent, self._copy(sent), self._plan_only()])
        self.assertEqual(
            audit["totals"]["duplicate_delivery_keys"], 1)
        self.assertEqual(
            len(audit["duplicate_delivery_keys"]), 1)
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        self.assertFalse(audit["clean"])
        self.assertEqual(audit["totals"]["sent"], 2)

    def test_forged_claims_critical_rehashed(self):
        cases = [
            ("external_send_claimed",
             "forged_external_claim"),
            ("fixed_claimed", "forged_fixed_claim"),
            ("gating_authorized", "forged_gating_claim"),
            ("scheduler_claimed", "forged_gating_claim"),
            ("fixture_as_live", "fixture_as_live"),
            ("live_claimed", "fixture_as_live"),
        ]
        for claim, code in cases:
            forged = self._copy(self._sent())
            forged[claim] = True
            self._rehash(forged)
            audit = fabric.audit_delivery771_delivery(
                [forged])
            self.assertIn(code, self._codes(audit), claim)
            row = [r for r in audit["findings"]
                   if r["code"] == code][0]
            self.assertEqual(
                row["severity"], "critical", claim)
            self.assertFalse(
                audit["external_send_claimed"])
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        self._rehash(forged)
        audit = fabric.audit_delivery771_delivery([forged])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_tamper_status_and_sent_no_hash(self):
        tampered = self._copy(self._sent())
        tampered["status"] = "plan_only_no_sender"
        audit = fabric.audit_delivery771_delivery(
            [tampered])
        self.assertIn("receipt_hash_mismatch",
                      self._codes(audit))
        forged = self._copy(self._sent())
        forged["sender_result_sha256"] = None
        self._rehash(forged)
        audit = fabric.audit_delivery771_delivery([forged])
        self.assertIn("sent_without_sender_hash",
                      self._codes(audit))
        forged = self._copy(self._sent())
        forged["status"] = "delivered_everywhere"
        self._rehash(forged)
        audit = fabric.audit_delivery771_delivery([forged])
        self.assertIn("status_outside_vocabulary",
                      self._codes(audit))
        self.assertIsNone(audit["totals"]["sent"])

    def test_empty_secret_and_caps_refuse_named(self):
        audit = fabric.audit_delivery771_delivery([])
        self.assertIn("empty_receipt_set",
                      self._codes(audit))
        self.assertIsNone(audit["totals"]["receipts"])
        self.assertIsNone(audit["totals"]["sent"])
        secret = "ghp_" + "g" * 24
        poisoned = self._copy(self._sent())
        poisoned["plain_summary"] = secret
        with self.assertRaises(ValueError) as caught:
            fabric.audit_delivery771_delivery([poisoned])
        self.assertNotIn("g" * 24, str(caught.exception))
        with self.assertRaises(ValueError):
            fabric.audit_delivery771_delivery(
                [self._sent()]
                * (fabric.MAX_ALERT_DELIVERY_RECEIPTS + 1))

    def test_watch_baseline_no_change_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery771_delivery(receipts)
        watched = fabric.watch_delivery771_audit(
            None, audit)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertTrue(watched["clean"])
        self.assertFalse(watched["gating_authorized"])
        again = fabric.watch_delivery771_audit(
            audit, audit)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        verified = fabric.verify_delivery771_audit_watch(
            again, audit, audit)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_dirty_resolved_not_fixed(self):
        clean = fabric.audit_delivery771_delivery(
            [self._sent()])
        forged = self._copy(self._sent())
        forged["external_send_claimed"] = True
        self._rehash(forged)
        dirty = fabric.audit_delivery771_delivery([forged])
        watched = fabric.watch_delivery771_audit(
            clean, dirty)
        self.assertFalse(watched["clean"])
        self.assertIn("critical_present",
                      watched["event_names"])
        self.assertIn("forged_claim_present",
                      watched["event_names"])
        self.assertFalse(watched["gating_authorized"])
        recovered = fabric.watch_delivery771_audit(
            dirty, clean)
        self.assertIn("finding_resolved",
                      recovered["event_names"])
        self.assertIn("recovered",
                      recovered["event_names"])
        self.assertFalse(recovered["fixed_claimed"])
        verified = fabric.verify_delivery771_audit_watch(
            recovered, dirty, clean)
        self.assertTrue(verified["valid"], verified)

    def test_verify_refuses_forged_no_change_rehashed(self):
        clean = fabric.audit_delivery771_delivery(
            [self._sent()])
        forged = self._copy(self._sent())
        forged["fixed_claimed"] = True
        self._rehash(forged)
        dirty = fabric.audit_delivery771_delivery([forged])
        watched = fabric.watch_delivery771_audit(
            clean, dirty)
        forged_watch = self._copy(
            watched[self.WATCH_RECEIPT])
        forged_watch["events"] = [{
            "event": "no_change", "severity": "low",
            "code": None}]
        forged_watch["event_names"] = ["no_change"]
        forged_watch["clean"] = True
        self._rehash(forged_watch,
                     key="watch_receipt_sha256")
        verified = fabric.verify_delivery771_audit_watch(
            forged_watch)
        self.assertFalse(verified["valid"])
        # Raised thresholds / gating on the audit
        # receipt itself are refused even rehashed.
        forged_audit = self._copy(
            dirty[self.AUDIT_RECEIPT])
        forged_audit["thresholds"] = {
            "critical": 5, "high": 0, "medium": 0,
            "low": 0}
        forged_audit["gating_authorized"] = True
        forged_audit["totals"]["plan_only"] = 0
        self._rehash(forged_audit,
                     key="audit_receipt_sha256")
        verified = fabric.verify_delivery771_audit(
            forged_audit)
        self.assertFalse(verified["valid"])
        self.assertIn("forged_gating_claim",
                      verified["findings"])
        self.assertIn("zero_filled_total",
                      verified["findings"])
        with self.assertRaises(ValueError):
            fabric.watch_delivery771_audit(
                None, forged_audit)

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9
            + " delivery audit watch delivery audit watch"
            " delivery")
        for text, action in (
                (f"audit {phrase} audit", self.AUDIT),
                (f"verify {phrase} audit",
                 self.AUDIT_VERIFY),
                (f"watch {phrase} audit watch",
                 self.WATCH),
                (f"verify {phrase} audit watch",
                 self.WATCH_VERIFY)):
            parsed = parse_plain(text)
            self.assertEqual(
                parsed["action"], action, text)
        for text in (f"deliver {phrase} audit",
                     f"send {phrase} audit watch",
                     f"authorize {phrase} audit"):
            parsed = parse_plain(text)
            self.assertNotIn(
                (parsed or {}).get("action"),
                (self.AUDIT, self.AUDIT_VERIFY,
                 self.WATCH, self.WATCH_VERIFY), text)
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, fabric.READ_ACTIONS)
        status = verification_fabric("status")
        self.assertEqual(
            status["bounds"]
            ["delivery771_audit_findings"],
            dict(fabric.DELIVERY771_AUDIT_FINDINGS))
        self.assertEqual(
            status["bounds"]
            ["delivery771_audit_watch_events"],
            dict(fabric.DELIVERY771_AUDIT_WATCH_EVENTS))
        # Endpoint parity: GET audit/watch/verify are
        # pure reads, previous-audit evidence is
        # POST-only, POST parity holds.
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery771_delivery(receipts)
        watched = fabric.watch_delivery771_audit(
            None, audit)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET audit is a pure read; POST parity holds.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.AUDIT,
                    self.RECEIPTS: _json.dumps(receipts)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["clean"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.AUDIT,
                    self.RECEIPTS: receipts}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["clean"])
        # Previous-audit evidence is POST-only.
        with self.assertRaises(HttpError) as caught:
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH,
                    self.AUDIT_RECEIPT: _json.dumps(
                        audit[self.AUDIT_RECEIPT]),
                    self.AUDIT_PRIOR: _json.dumps(
                        audit[self.AUDIT_RECEIPT])}))
        self.assertEqual(caught.exception.status, 405)
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.WATCH,
                    self.AUDIT_RECEIPT:
                        audit[self.AUDIT_RECEIPT],
                    self.AUDIT_PRIOR:
                        audit[self.AUDIT_RECEIPT]}))
        self.assertEqual(code, 200)
        self.assertEqual(
            _json.loads(payload)["event_names"],
            ["no_change"])
        # GET watch-verify is a pure read.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.WATCH_VERIFY,
                    self.WATCH_RECEIPT: _json.dumps(
                        watched[self.WATCH_RECEIPT])}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])


class Delivery790AuditWatchDeliveryTests(unittest.TestCase):
    """Delivery-of-audit-watch over PR790 audit-watch
    receipts (stacked on #790): summary-only plan/
    deliver/verify, injected sender only under
    strict-bool authorize, dirty watch advisory never
    gated, forged external/fixed/gating/fixture-live
    claims and ack-as-fixed refused even rehashed,
    external_send_claimed=false, fixed_claimed=false,
    gating_authorized=false always, fixture!=live,
    ack/watch!=fixed, secret refused no echo, caps
    refuse named, plain-word plan/verify only, GET
    verify pure-read, plan/deliver POST-only, POST
    parity, receipt-only/no external send, unkeyed
    sha256 consistency not authenticity."""

    PLAN = fabric.DELIVERY790_AUDIT_WATCH_DELIVERY_PLAN_ACTION
    DELIVER = fabric.DELIVERY790_AUDIT_WATCH_DELIVER_ACTION
    VERIFY = \
        fabric.DELIVERY790_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch")
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    REPORT = B + "_delivery_audit_watch_delivery_receipt"
    KEY = fabric.DELIVERY790_AUDIT_WATCH_DELIVERY_RECEIPT_KEY

    def _watch(self, dirty=False):
        base = Delivery771AuditWatchTests()
        receipts = [base._sent()]
        if dirty:
            forged = base._copy(base._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(base._rehash(forged))
        audit = fabric.audit_delivery771_delivery(receipts)
        watched = fabric.watch_delivery771_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged):
        core = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = fabric._sha(core)
        return forged

    def test_plan_only_summary_no_send_claim(self):
        plan = fabric.plan_delivery790_audit_watch_delivery(
            self._watch())
        self.assertEqual(plan["status"], "planned_only")
        self.assertFalse(plan["sender_injected"])
        self.assertIsNone(plan["sender_result_sha256"])
        self.assertFalse(plan["external_send_claimed"])
        self.assertFalse(plan["fixed_claimed"])
        self.assertFalse(plan["gating_authorized"])
        self.assertTrue(plan["ack_is_not_fixed"])
        self.assertTrue(plan["fixture_is_not_live"])
        self.assertNotIn("events", plan[self.KEY])
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                plan, self._watch())
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_summary"])

    def test_deliver_sent_via_injected_sender_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-1"}
        report = fabric.deliver_delivery790_audit_watch_delivery(
            self._watch(), authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["sender_status"], "acked")
        self.assertTrue(report["sender_result_sha256"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        self.assertNotIn("watch_receipt", calls[0]["summary"])
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                report, self._watch())
        self.assertTrue(verified["valid"], verified)

    def test_no_sender_strict_authorize_plan_only_named(self):
        watched = self._watch()
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: {"status": "acked"}},
                   {"authorized": "true",
                    "sender": lambda e: {"status": "acked"}},
                   {"authorized": True, "sender": "nope"}):
            report = \
                fabric.deliver_delivery790_audit_watch_delivery(
                    watched, **kw)
            self.assertTrue(
                report["status"].startswith("plan_only"),
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
            self.assertFalse(report["external_send_claimed"])

    def test_dirty_watch_advisory_delivered_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        plan = fabric.plan_delivery790_audit_watch_delivery(
            watched)
        self.assertTrue(plan["dirty_watch_advisory"])
        self.assertFalse(plan["clean"])
        self.assertFalse(plan["gating_authorized"])
        self.assertIn("dirty watch advisory",
                      plan["plain_summary"])

    def test_sender_failure_nack_and_rung_down_named(self):
        watched = self._watch()
        for sender, status in (
                (lambda e: {"status": "failed"},
                 "sender_reported_failed"),
                (lambda e: {"status": "nacked"},
                 "sender_reported_nacked"),
                (lambda e: {"status": "bogus"},
                 "rung_down_sender_result_invalid")):
            report = \
                fabric.deliver_delivery790_audit_watch_delivery(
                    watched, authorized=True, sender=sender)
            self.assertEqual(report["status"], status)
            self.assertFalse(report["external_send_claimed"])
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery790_audit_watch_delivery(
            watched, authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))

    def test_forged_claims_refused_even_rehashed(self):
        plan = fabric.plan_delivery790_audit_watch_delivery(
            self._watch())[self.KEY]
        for claim in ("external_send_claimed", "fixed_claimed",
                      "gating_authorized", "scheduler_claimed",
                      "persistence_claimed"):
            forged = self._copy(plan)
            forged[claim] = True
            verified = \
                fabric.verify_delivery790_audit_watch_delivery(
                    self._rehash(forged), self._watch())
            self.assertFalse(verified["valid"], claim)
            self.assertIn("forged_authority_claim",
                          verified["findings"])
        forged = self._copy(plan)
        forged["ack_is_not_fixed"] = False
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                self._rehash(forged), self._watch())
        self.assertIn("ack_counted_as_fixed",
                      verified["findings"])
        forged = self._copy(plan)
        forged["fixture_is_not_live"] = False
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                self._rehash(forged), self._watch())
        self.assertIn("fixture_as_live", verified["findings"])

    def test_sent_without_sender_hash_and_inline_refused(self):
        plan = fabric.plan_delivery790_audit_watch_delivery(
            self._watch())[self.KEY]
        forged = self._copy(plan)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                self._rehash(forged), self._watch())
        self.assertFalse(verified["valid"])
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])
        forged = self._copy(plan)
        forged["summary"] = {"inline": True}
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                self._rehash(forged), self._watch())
        self.assertIn("inline_payload_present",
                      verified["findings"])

    def test_tampered_watch_refused_sender_not_called(self):
        watched = self._watch()
        tampered = self._copy(watched)
        tampered["clean"] = not tampered["clean"]
        calls = []
        with self.assertRaises(ValueError):
            fabric.deliver_delivery790_audit_watch_delivery(
                tampered, authorized=True,
                sender=lambda e: calls.append(e))
        self.assertEqual(calls, [])
        # Rehashed forgery: events edited away, resealed.
        forged = self._copy(watched)
        forged["event_names"] = ["no_change"]
        forged["events"] = [{"event": "no_change",
                             "severity": "low"}]
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        with self.assertRaises(ValueError):
            fabric.plan_delivery790_audit_watch_delivery(forged)

    def test_secret_watch_refused_no_echo(self):
        watched = self._watch()
        watched["note"] = "api_key=" + "y" * 24
        with self.assertRaises(ValueError) as caught:
            fabric.plan_delivery790_audit_watch_delivery(watched)
        self.assertNotIn("y" * 24, str(caught.exception))

    def test_summary_mismatch_verify_refuses(self):
        plan = fabric.plan_delivery790_audit_watch_delivery(
            self._watch(dirty=True))
        verified = \
            fabric.verify_delivery790_audit_watch_delivery(
                plan, self._watch())
        self.assertFalse(verified["valid"])
        self.assertTrue(
            {"watch_hash_mismatch", "summary_hash_mismatch",
             "clean_claim_mismatch",
             "dirty_advisory_mismatch"}
            & set(verified["findings"]))

    def test_dispatch_plan_deliver_verify(self):
        watched = self._watch()
        plan = verification_fabric(
            self.PLAN, **{self.WATCH_RECEIPT: watched})
        self.assertEqual(plan["status"], "planned_only")
        delivered = verification_fabric(
            self.DELIVER, **{self.WATCH_RECEIPT: watched})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.VERIFY,
            **{self.REPORT: plan[self.KEY],
               self.WATCH_RECEIPT: watched})
        self.assertTrue(verified["valid"], verified)
        missing = verification_fabric(self.PLAN)
        self.assertFalse(missing["ok"])

    def test_plain_status_and_endpoint_parity(self):
        phrase = (
            "proof alert delivery hardening audit watch"
            + " delivery audit watch" * 9
            + " delivery audit watch delivery audit watch"
            " delivery audit watch delivery")
        for text, action in (
                (f"plan {phrase}", self.PLAN),
                (f"verify {phrase}", self.VERIFY),
                (f"recompute {phrase}", self.VERIFY)):
            parsed = parse_plain(text)
            self.assertEqual(parsed["action"], action, text)
        for text in (f"deliver {phrase}", f"send {phrase}",
                     f"authorize {phrase}"):
            parsed = parse_plain(text)
            self.assertNotIn(
                (parsed or {}).get("action"),
                (self.PLAN, self.DELIVER, self.VERIFY), text)
        self.assertIn(self.VERIFY, fabric.READ_ACTIONS)
        self.assertIn(self.PLAN, fabric.EXECUTE_ACTIONS)
        self.assertIn(self.DELIVER, fabric.EXECUTE_ACTIONS)
        status = verification_fabric("status")
        self.assertEqual(
            status["bounds"]
            ["delivery790_audit_watch_delivery_statuses"],
            sorted(
                fabric._DELIVERY790_WATCH_DELIVERY_STATUSES))
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        watched = self._watch()
        plan = fabric.plan_delivery790_audit_watch_delivery(
            watched)

        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})

        # GET verify is a pure read; POST parity holds.
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "GET", {
                    "action": self.VERIFY,
                    self.REPORT: _json.dumps(plan[self.KEY]),
                    self.WATCH_RECEIPT: _json.dumps(watched)}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        code, _ctype, payload = \
            service.h_devon_verify_fabric(request(
                "POST", body={
                    "action": self.VERIFY,
                    self.REPORT: plan[self.KEY],
                    self.WATCH_RECEIPT: watched}))
        self.assertEqual(code, 200)
        self.assertTrue(_json.loads(payload)["valid"])
        # Plan/deliver are POST-only (execute actions);
        # no sender is injected on the HTTP surface, so
        # surface delivery is plan-only named.
        for action in (self.PLAN, self.DELIVER):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {
                        "action": action,
                        self.WATCH_RECEIPT:
                            _json.dumps(watched)}))
            self.assertEqual(caught.exception.status, 405)
            code, _ctype, payload = \
                service.h_devon_verify_fabric(request(
                    "POST", body={
                        "action": action,
                        self.WATCH_RECEIPT: watched}))
            self.assertEqual(code, 200)
            body = _json.loads(payload)
            self.assertTrue(
                body["status"] in (
                    "planned_only", "plan_only_no_sender"),
                body["status"])
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])


class Delivery819AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR819 delivery-of-audit-watch receipts
    (stacked on #819): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY819_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY819_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY819_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY819_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY819_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY819_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery790AuditWatchDeliveryTests()

    def _sent(self):
        base = self._base()
        report = \
            fabric.deliver_delivery790_audit_watch_delivery(
                base._watch(), authorized=True,
                sender=lambda e: {"status": "acked",
                                  "ack_ref": "ack-1"})
        return report[base.KEY]

    def _plan_only(self):
        base = self._base()
        report = \
            fabric.deliver_delivery790_audit_watch_delivery(
                base._watch())
        return report[base.KEY]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery819_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery819_delivery(receipts)
        watched = fabric.watch_delivery819_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery819_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery819_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery819_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery819_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery819_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery819_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery819_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery819_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery819_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery819_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery819_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery819_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery819_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery819_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery819_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery819_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery819_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery819_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery819_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery819_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery819_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery819_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery819_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY819_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery819_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery819_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery819_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery819_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery819_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery819_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery819_delivery(receipts)
        watched = fabric.watch_delivery819_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery841AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR841 watch-delivery receipts
    (stacked on #841): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY841_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY841_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY841_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY841_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY841_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY841_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery819AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery819_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery819_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery841_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery841_delivery(receipts)
        watched = fabric.watch_delivery841_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery841_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery841_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery841_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery841_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery841_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery841_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery841_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery841_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery841_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery841_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery841_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery841_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery841_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery841_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery841_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery841_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery841_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery841_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery841_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery841_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery841_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery841_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery841_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY841_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery841_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery841_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery841_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery841_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery841_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery841_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery841_delivery(receipts)
        watched = fabric.watch_delivery841_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery850AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR850 watch-delivery receipts
    (stacked on #850): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY850_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY850_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY850_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY850_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY850_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY850_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery841AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery841_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery841_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery850_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery850_delivery(receipts)
        watched = fabric.watch_delivery850_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery850_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery850_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery850_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery850_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery850_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery850_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery850_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery850_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery850_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery850_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery850_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery850_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery850_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery850_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery850_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery850_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery850_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery850_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery850_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery850_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery850_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery850_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery850_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY850_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery850_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery850_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery850_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery850_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery850_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery850_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery850_delivery(receipts)
        watched = fabric.watch_delivery850_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery862AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR862 watch-delivery receipts
    (stacked on #862): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY862_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY862_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY862_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY862_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY862_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY862_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery850AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery850_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery850_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery862_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery862_delivery(receipts)
        watched = fabric.watch_delivery862_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery862_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery862_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery862_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery862_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery862_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery862_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery862_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery862_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery862_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery862_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery862_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery862_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery862_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery862_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery862_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery862_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery862_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery862_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery862_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery862_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery862_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery862_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery862_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY862_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery862_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery862_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery862_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery862_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery862_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery862_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery862_delivery(receipts)
        watched = fabric.watch_delivery862_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery869AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR869 watch-delivery receipts
    (stacked on #869): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY869_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY869_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY869_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY869_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY869_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY869_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery862AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery862_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery862_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery869_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery869_delivery(receipts)
        watched = fabric.watch_delivery869_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery869_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery869_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery869_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery869_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery869_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery869_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery869_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery869_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery869_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery869_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery869_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery869_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery869_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery869_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery869_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery869_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery869_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery869_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery869_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery869_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery869_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery869_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery869_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY869_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery869_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery869_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery869_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery869_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery869_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery869_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery869_delivery(receipts)
        watched = fabric.watch_delivery869_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery880AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR880 watch-delivery receipts
    (stacked on #880): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY880_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY880_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY880_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY880_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY880_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY880_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery869AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery869_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery869_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery880_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery880_delivery(receipts)
        watched = fabric.watch_delivery880_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery880_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery880_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery880_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery880_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery880_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery880_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery880_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery880_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery880_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery880_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery880_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery880_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery880_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery880_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery880_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery880_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery880_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery880_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery880_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery880_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery880_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery880_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery880_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY880_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery880_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery880_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery880_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery880_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery880_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery880_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery880_delivery(receipts)
        watched = fabric.watch_delivery880_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery900AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR900 watch-delivery receipts
    (stacked on #900): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY900_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY900_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY900_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY900_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY900_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY900_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery880AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery880_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery880_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery900_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery900_delivery(receipts)
        watched = fabric.watch_delivery900_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery900_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery900_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery900_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery900_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery900_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery900_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery900_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery900_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery900_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery900_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery900_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery900_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery900_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery900_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery900_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery900_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery900_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery900_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery900_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery900_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery900_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery900_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery900_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY900_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery900_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery900_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery900_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery900_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery900_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery900_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery900_delivery(receipts)
        watched = fabric.watch_delivery900_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery914AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR914 watch-delivery receipts
    (stacked on #914): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY914_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY914_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY914_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY914_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY914_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY914_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery900AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery900_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery900_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery914_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery914_delivery(receipts)
        watched = fabric.watch_delivery914_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery914_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery914_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery914_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery914_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery914_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery914_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery914_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery914_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery914_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery914_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery914_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery914_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery914_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery914_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery914_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery914_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery914_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery914_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery914_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery914_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery914_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery914_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery914_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY914_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery914_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery914_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery914_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery914_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery914_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery914_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery914_delivery(receipts)
        watched = fabric.watch_delivery914_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")


class Delivery926AuditWatchTests(unittest.TestCase):
    """Delivery audit + audit-watch + watch-delivery
    over PR926 watch-delivery receipts
    (stacked on #926): sent vs plan-only recount,
    present-or-null totals never zero-filled, delivery
    keys re-derived, forged external/fixed/gating/
    fixture-live claims critical even rehashed, sealed
    zero thresholds, watch events re-derived, injected
    sender only strict-bool with dedupe/cooldown/retry/
    dead-letter and masked recipient, secret refused
    no echo, external_send_claimed=false,
    fixed_claimed=false, gating_authorized=false
    always, fixture!=live, ack/watch/audit!=fixed,
    plain-word audit/watch/verify only, GET verify
    pure-read, audit/watch/deliver POST-only, POST
    parity, receipt-only."""

    AUDIT = fabric.DELIVERY926_AUDIT_ACTION
    AUDIT_VERIFY = fabric.DELIVERY926_AUDIT_VERIFY_ACTION
    WATCH = fabric.DELIVERY926_AUDIT_WATCH_ACTION
    WATCH_VERIFY = \
        fabric.DELIVERY926_AUDIT_WATCH_VERIFY_ACTION
    DELIVER = fabric.DELIVERY926_AUDIT_WATCH_DELIVER_ACTION
    DELIVERY_VERIFY = \
        fabric.DELIVERY926_AUDIT_WATCH_DELIVERY_VERIFY_ACTION
    B = ("hardening_watch" + "_delivery_audit_watch" * 9
         + "_delivery_audit_watch_delivery_audit_watch"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery"
         + "_delivery_audit_watch_delivery")
    RECEIPTS = B + "_delivery_receipts"
    CLAIMED = B + "_delivery_claimed_totals"
    AUDIT_RECEIPT = B + "_delivery_audit_receipt"
    AUDIT_PRIOR = B + "_delivery_audit_prior"
    WATCH_RECEIPT = B + "_delivery_audit_watch_receipt"
    DELIVERY_RECEIPT = B + "_audit_watch_delivery_receipt"
    RECIP = "a" * 64

    def _base(self):
        return Delivery914AuditWatchTests()

    def _sent(self):
        base = self._base()
        report = fabric.deliver_delivery914_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "ack-1"})
        return report[base.DELIVERY_RECEIPT]

    def _plan_only(self):
        base = self._base()
        report = fabric.deliver_delivery914_audit_watch(
            base._watch(), recipient_ref=self.RECIP,
            now=100)
        return report[base.DELIVERY_RECEIPT]

    @staticmethod
    def _copy(value):
        import copy as _copy_module
        return _copy_module.deepcopy(value)

    def _rehash(self, forged, key="receipt_sha256"):
        core = {k: v for k, v in forged.items() if k != key}
        forged[key] = fabric._sha(core)
        return forged

    def _codes(self, audit):
        return [row["code"] for row in audit["findings"]]

    def _audit(self, receipts=None):
        return fabric.audit_delivery926_delivery(
            receipts if receipts is not None
            else [self._sent(), self._plan_only()])

    def _watch(self, dirty=False):
        receipts = [self._sent()]
        if dirty:
            forged = self._copy(self._plan_only())
            forged["external_send_claimed"] = True
            receipts.append(self._rehash(forged))
        audit = fabric.audit_delivery926_delivery(receipts)
        watched = fabric.watch_delivery926_audit(None, audit)
        return watched[self.WATCH_RECEIPT]

    def test_clean_audit_recount_and_verify(self):
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery926_delivery(receipts)
        self.assertTrue(audit["clean"], audit)
        self.assertEqual(audit["totals"]["receipts"], 2)
        self.assertEqual(audit["totals"]["sent"], 1)
        self.assertEqual(audit["totals"]["plan_only"], 1)
        self.assertFalse(audit["external_send_claimed"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["gating_authorized"])
        self.assertEqual(audit["thresholds"],
                         {"critical": 0, "high": 0,
                          "medium": 0, "low": 0})
        verified = fabric.verify_delivery926_audit(
            audit, receipts)
        self.assertTrue(verified["valid"], verified)
        self.assertTrue(verified["rederived_audit"])

    def test_present_or_null_never_zero_filled(self):
        audit = fabric.audit_delivery926_delivery(
            [self._sent()])
        self.assertIsNone(audit["totals"]["plan_only"])
        self.assertNotIn(0, audit["totals"].values())
        claimed = fabric.audit_delivery926_delivery(
            [self._sent()],
            claimed_totals={"sent": 1, "plan_only": 0})
        self.assertIn("zero_filled_total",
                      self._codes(claimed))
        mismatch = fabric.audit_delivery926_delivery(
            [self._sent(), self._plan_only()],
            claimed_totals={"sent": 2})
        self.assertIn("totals_recount_mismatch",
                      self._codes(mismatch))

    def test_duplicate_and_key_mismatch_counted(self):
        sent = self._sent()
        audit = fabric.audit_delivery926_delivery(
            [sent, self._copy(sent)])
        self.assertIn("duplicate_delivery_key",
                      self._codes(audit))
        forged = self._copy(sent)
        forged["delivery_key"] = "0" * 64
        audit = fabric.audit_delivery926_delivery(
            [self._rehash(forged)])
        self.assertIn("delivery_key_mismatch",
                      self._codes(audit))

    def test_forged_claims_critical_rehashed(self):
        for claim, code in (
                ("external_send_claimed",
                 "forged_external_claim"),
                ("fixed_claimed", "forged_fixed_claim"),
                ("gating_authorized", "forged_gating_claim"),
                ("fixture_as_live", "fixture_as_live")):
            forged = self._copy(self._sent())
            forged[claim] = True
            audit = fabric.audit_delivery926_delivery(
                [self._rehash(forged)])
            self.assertIn(code, self._codes(audit), claim)
            self.assertFalse(audit["fixed_claimed"])
            self.assertFalse(audit["gating_authorized"])
        forged = self._copy(self._sent())
        forged["ack_is_not_fixed"] = False
        audit = fabric.audit_delivery926_delivery(
            [self._rehash(forged)])
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_watch_events_rederived_forged_refuses(self):
        clean = self._audit([self._sent()])
        watched = fabric.watch_delivery926_audit(None, clean)
        self.assertIn("baseline", watched["event_names"])
        verified = fabric.verify_delivery926_audit_watch(
            watched, None, clean)
        self.assertTrue(verified["valid"], verified)
        dirty = self._audit([])
        grown = fabric.watch_delivery926_audit(clean, dirty)
        self.assertFalse(grown["clean"])
        forged = self._copy(grown[self.WATCH_RECEIPT])
        forged["events"] = []
        forged["event_names"] = []
        forged["clean"] = True
        core = {k: v for k, v in forged.items()
                if k != "watch_receipt_sha256"}
        forged["watch_receipt_sha256"] = fabric._sha(core)
        verified = fabric.verify_delivery926_audit_watch(
            forged, clean, dirty)
        self.assertFalse(verified["valid"], verified)

    def test_watch_delivery_sent_masked_ack_not_fixed(self):
        calls = []
        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "ack_ref": "ack-9"}
        report = fabric.deliver_delivery926_audit_watch(
            self._watch(), recipient_ref=self.RECIP,
            now=100, authorized=True, sender=sender)
        self.assertEqual(report["status"],
                         "sent_via_injected_sender")
        self.assertEqual(report["recipient_masked"],
                         "aaaaaaaa***")
        self.assertNotIn(self.RECIP, str(calls[0]))
        self.assertNotIn("events", calls[0])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["fixed_claimed"])
        self.assertFalse(report["gating_authorized"])
        verified = \
            fabric.verify_delivery926_audit_watch_delivery(
                report)
        self.assertTrue(verified["valid"], verified)

    def test_strict_authorize_fixture_plan_only(self):
        watched = self._watch()
        calls = []
        for kw in ({}, {"authorized": 1,
                        "sender": lambda e: calls.append(e)},
                   {"authorized": "true",
                    "sender": lambda e: calls.append(e)},
                   {"authorized": True, "sender": "nope"},
                   {"authorized": True, "mode": "fixture",
                    "sender": lambda e: calls.append(e)}):
            report = fabric.deliver_delivery926_audit_watch(
                watched, recipient_ref=self.RECIP, now=100,
                **kw)
            self.assertTrue(
                report["status"].endswith("plan_only")
                or "plan_only" in report["status"],
                report["status"])
            self.assertIsNone(report["sender_result_sha256"])
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_retry_dead_letter(self):
        watched = self._watch()
        sent = fabric.deliver_delivery926_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        dup = fabric.deliver_delivery926_audit_watch(
            watched, prior_attempts=[sent],
            recipient_ref=self.RECIP, now=101,
            authorized=True,
            sender=lambda e: {"status": "acked",
                              "ack_ref": "a"})
        self.assertEqual(dup["status"],
                         "duplicate_suppressed")
        chain = []
        for i in range(3):
            report = fabric.deliver_delivery926_audit_watch(
                watched, prior_attempts=chain,
                recipient_ref=self.RECIP, now=200 + i * 10,
                cooldown_seconds=5, max_attempts=3,
                authorized=True,
                sender=lambda e: {"status": "failed"})
            chain.append(report)
            if i == 0:
                cooled = \
                    fabric.deliver_delivery926_audit_watch(
                        watched, prior_attempts=chain,
                        recipient_ref=self.RECIP, now=201,
                        cooldown_seconds=5, authorized=True,
                        sender=lambda e: {"status": "acked",
                                          "ack_ref": "a"})
                self.assertEqual(cooled["status"],
                                 "cooldown_suppressed")
        self.assertEqual(chain[-1]["status"], "dead_letter")
        self.assertEqual(chain[-1]["attempt"], 3)

    def test_sender_rung_down_secret_no_echo(self):
        watched = self._watch()
        def boom(envelope):
            raise RuntimeError("api_key=" + "x" * 24)
        report = fabric.deliver_delivery926_audit_watch(
            watched, recipient_ref=self.RECIP, now=100,
            authorized=True, sender=boom)
        self.assertEqual(report["status"],
                         "rung_down_sender_exception")
        self.assertNotIn("x" * 24, str(report))
        with self.assertRaises(ValueError) as ctx:
            fabric.audit_delivery926_delivery(
                [{"note": "api_key=" + "y" * 24}])
        self.assertNotIn("y" * 24, str(ctx.exception))

    def test_delivery_verify_forged_rehashed_refuses(self):
        report = fabric.deliver_delivery926_audit_watch(
            self._watch(), recipient_ref=self.RECIP, now=100)
        receipt = report[
            fabric.DELIVERY926_AUDIT_WATCH_DELIVERY_RECEIPT_KEY]  # noqa: E501
        for claim in ("external_send_claimed",
                      "fixed_claimed", "gating_authorized"):
            forged = self._copy(receipt)
            forged[claim] = True
            verified = \
                fabric.verify_delivery926_audit_watch_delivery(
                    self._rehash(forged))
            self.assertFalse(verified["valid"], claim)
        forged = self._copy(receipt)
        forged["status"] = "sent_via_injected_sender"
        forged["authorized"] = True
        verified = \
            fabric.verify_delivery926_audit_watch_delivery(
                self._rehash(forged))
        self.assertIn("sent_without_sender_hash",
                      verified["findings"])

    def test_dirty_watch_advisory_never_gated(self):
        watched = self._watch(dirty=True)
        self.assertFalse(watched["clean"])
        report = fabric.deliver_delivery926_audit_watch(
            watched, recipient_ref=self.RECIP, now=100)
        self.assertTrue(report["dirty_watch_advisory"])
        self.assertFalse(report["gating_authorized"])

    def test_caps_refuse_named(self):
        with self.assertRaises(ValueError):
            fabric.deliver_delivery926_audit_watch(
                self._watch(), max_attempts=99)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery926_audit_watch(
                self._watch(), cooldown_seconds=99999999)
        with self.assertRaises(ValueError):
            fabric.deliver_delivery926_audit_watch(
                self._watch(), mode="prod")

    def test_plain_status_and_dispatch_parity(self):
        phrase = ("proof alert delivery hardening audit watch"
                  + " delivery audit watch" * 9
                  + " delivery audit watch"
                    " delivery audit watch"
                    " delivery audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery"
                    " audit watch delivery")
        self.assertEqual(
            fabric.parse_plain(f"audit {phrase} audit")
            ["action"], self.AUDIT)
        self.assertEqual(
            fabric.parse_plain(f"verify {phrase} audit")
            ["action"], self.AUDIT_VERIFY)
        self.assertEqual(
            fabric.parse_plain(f"watch {phrase} audit watch")
            ["action"], self.WATCH)
        self.assertEqual(
            fabric.parse_plain(
                f"verify {phrase} audit watch")["action"],
            self.WATCH_VERIFY)
        status = verification_fabric("status")
        self.assertIn(self.AUDIT, status["actions"])
        self.assertIn(self.AUDIT_VERIFY,
                      status["read_actions"])
        self.assertIn(self.DELIVER,
                      status["execute_actions_post_only"])
        receipts = [self._sent(), self._plan_only()]
        audit = verification_fabric(
            self.AUDIT,
            **{self.RECEIPTS: receipts})
        self.assertTrue(audit["clean"], audit)
        watched = verification_fabric(
            self.WATCH,
            **{self.AUDIT_RECEIPT: audit})
        self.assertIn("baseline", watched["event_names"])
        delivered = verification_fabric(
            self.DELIVER,
            **{self.WATCH_RECEIPT:
               watched[self.WATCH_RECEIPT]})
        self.assertEqual(delivered["status"],
                         "plan_only_no_sender")
        verified = verification_fabric(
            self.DELIVERY_VERIFY,
            **{self.DELIVERY_RECEIPT: delivered})
        self.assertTrue(verified["valid"], verified)

    def test_endpoint_parity(self):
        import json as _json
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        service = object.__new__(DevonEndpoints)
        receipts = [self._sent(), self._plan_only()]
        audit = fabric.audit_delivery926_delivery(receipts)
        watched = fabric.watch_delivery926_audit(None, audit)
        watch_receipt = watched[self.WATCH_RECEIPT]
        def request(method, query=None, body=None):
            return SimpleNamespace(
                handler=SimpleNamespace(command=method),
                query=query or {},
                json=lambda: body or {})
        # GET verify pure-read; POST parity.
        for action, payload in (
                (self.AUDIT_VERIFY,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT],
                  self.RECEIPTS: receipts}),
                (self.WATCH_VERIFY,
                 {self.WATCH_RECEIPT: watch_receipt,
                  self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]})):
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            self.assertTrue(
                _json.loads(payload_out)["valid"], action)
        # Audit/watch/deliver POST-only; surface delivery
        # plan-only (no sender injected on HTTP).
        for action, payload in (
                (self.AUDIT, {self.RECEIPTS: receipts}),
                (self.WATCH,
                 {self.AUDIT_RECEIPT: audit[self.AUDIT_RECEIPT]}),
                (self.DELIVER,
                 {self.WATCH_RECEIPT: watch_receipt})):
            with self.assertRaises(HttpError) as caught:
                service.h_devon_verify_fabric(request(
                    "GET", {"action": action, **{
                        k: _json.dumps(v)
                        for k, v in payload.items()}}))
            self.assertEqual(caught.exception.status, 405)
            code, _c, payload_out = \
                service.h_devon_verify_fabric(request(
                    "POST", body={"action": action,
                                  **payload}))
            self.assertEqual(code, 200, action)
            body = _json.loads(payload_out)
            self.assertFalse(body["external_send_claimed"])
            self.assertFalse(body["fixed_claimed"])
            self.assertFalse(body["gating_authorized"])
            if action == self.DELIVER:
                self.assertEqual(body["status"],
                                 "plan_only_no_sender")
