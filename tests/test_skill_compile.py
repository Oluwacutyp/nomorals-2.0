"""Tests for nomorals/skills/compiler.py — skill-to-pipeline compiler.

A bench-passing skill compiles into a deterministic typed pipeline:
frozen wiring, typed Input/Output dataclasses, plan() that matches the
interpreted runner's dry-run step for step, and run() that returns the
same outputs as the runner on the same input. A skill that has NOT
passed the bench refuses honestly instead of compiling.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nomorals.skills.bench import SkillBench
from nomorals.skills.registry import SkillRegistry
from nomorals.skills.repair import RepairTicketStore
from nomorals.skills.runner import SkillRunner
from nomorals.storage.db import Database
from nomorals.tools import datatools
from nomorals.tools.registry import ToolRegistry

PROOF_NAME = "json_validate_then_format"


def _proof_manifest(**overrides):
    data = {
        "name": PROOF_NAME,
        "version": "1.0.0",
        "tools": ["validate_text", "format_text"],
        "input_schema": {"text": "str", "format": "str"},
        "output_schema": {"text": "str", "ok": "bool"},
        "wiring": [{}, {"text": "$0.text", "format": "$input.format"}],
        "owner": "devon",
        "description": "Validate text as a format, then beautify it.",
    }
    data.update(overrides)
    return data


SAMPLE = {"text": '{"b": 2}', "format": "json"}


class CompilerHarness(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.registry = SkillRegistry(self.db)
        self.bench = SkillBench(self.db)
        self.tickets = RepairTicketStore(self.db)
        self.tools = ToolRegistry(enforce=False)
        datatools.register(self.tools)
        self.runner = SkillRunner(self.registry, self.tools,
                                  bench=self.bench, tickets=self.tickets)
        self.tmp = tempfile.TemporaryDirectory()
        self.store_dir = Path(self.tmp.name) / "compiled"

    def tearDown(self):
        self.tmp.cleanup()

    def install_proof(self, **overrides):
        return self.registry.install(_proof_manifest(**overrides))

    def prove_bench(self, runs=20, input_data=None):
        """Run the proof skill through the real runner `runs` times so
        its bench record passes the canary gate."""
        self.install_proof()
        payload = dict(input_data or SAMPLE)
        for _ in range(runs):
            result = self.runner.run(PROOF_NAME, payload)
            self.assertTrue(result.ok, result.error)

    def store(self):
        from nomorals.skills.compiler import CompiledSkillStore
        return CompiledSkillStore(self.store_dir)

    def compile_proof(self, **kwargs):
        from nomorals.skills.compiler import compile_skill
        kwargs.setdefault("store", self.store())
        kwargs.setdefault("tools", self.tools)
        return compile_skill(self.registry, self.bench, PROOF_NAME,
                             **kwargs)


class BenchGateTests(CompilerHarness):
    def test_unproven_skill_refuses_with_the_gate_named(self):
        self.install_proof()
        outcome = self.compile_proof()
        self.assertEqual(outcome.status, "insufficient")
        self.assertIsNone(outcome.compiled)
        self.assertIn("20", outcome.reason)
        self.assertIn("0", outcome.reason)

    def test_partly_proven_skill_still_refuses(self):
        self.prove_bench(runs=5)
        outcome = self.compile_proof()
        self.assertEqual(outcome.status, "insufficient")
        self.assertIn("5", outcome.reason)

    def test_failing_skill_refuses_on_success_rate(self):
        self.install_proof()
        # An unknown format makes validate_text raise, so the
        # run fails (invalid JSON alone would not: the tool returns
        # ok=False inside a successful result).
        bad = {"text": '{"a": 1}', "format": "bogus"}
        for _ in range(20):
            result = self.runner.run(PROOF_NAME, bad)
            self.assertFalse(result.ok)
        outcome = self.compile_proof()
        self.assertEqual(outcome.status, "insufficient")
        self.assertIn("0.0%", outcome.reason)

    def test_proven_skill_compiles(self):
        self.prove_bench()
        outcome = self.compile_proof()
        self.assertEqual(outcome.status, "compiled", outcome.reason)
        self.assertIsNotNone(outcome.compiled)
        self.assertEqual(outcome.compiled.skill_name, PROOF_NAME)
        self.assertEqual(outcome.compiled.skill_version, "1.0.0")
        self.assertEqual(outcome.compiled.version, "1")


class EmissionTests(CompilerHarness):
    def test_emitted_module_is_typed_and_frozen(self):
        self.prove_bench()
        compiled = self.compile_proof().compiled
        self.assertTrue(compiled.module_path.exists())
        source = compiled.module_path.read_text()
        # Typed boundaries: dataclasses named after the schemas.
        self.assertIn("class Input", source)
        self.assertIn("class Output", source)
        self.assertIn("text: str", source)
        # Frozen wiring: every param is a pre-parsed spec list, never a
        # bare "$..." string the module would have to parse at run time.
        # (The original "$..." text survives only as the third element
        # of a spec, for <deferred: ...> markers and error messages.)
        from nomorals.skills.compiler import load_compiled_module
        module = load_compiled_module(compiled)
        for step in module.STEPS:
            for spec in step["params"].values():
                self.assertIsInstance(spec, list)
                self.assertIn(spec[0], ("lit", "input", "step", "env"))
        # The manifest hash pins the source skill (rug-pull defense).
        self.assertEqual(len(compiled.manifest_hash), 16)
        expected = self.registry.get(PROOF_NAME).manifest.manifest_hash()
        self.assertEqual(compiled.manifest_hash, expected)

    def test_emitted_source_is_deterministic(self):
        self.prove_bench()
        first = self.compile_proof().compiled
        second = self.compile_proof(version="1.0.0").compiled
        def _strip(path):
            return "\n".join(
                line for line in path.read_text().splitlines()
                if not line.startswith("COMPILED_AT"))
        self.assertEqual(_strip(first.module_path),
                         _strip(second.module_path))

    def test_plan_matches_runner_dry_run(self):
        self.prove_bench()
        compiled = self.compile_proof().compiled
        from nomorals.skills.compiler import load_compiled_module
        module = load_compiled_module(compiled)
        planned = module.plan(SAMPLE)
        dry = self.runner.run(PROOF_NAME, SAMPLE, dry_run=True)
        self.assertTrue(dry.ok, dry.error)
        self.assertEqual(len(planned), len(dry.steps))
        for step, dry_step in zip(planned, dry.steps, strict=True):
            self.assertEqual(step["tool"], dry_step.tool)
            self.assertEqual(step["params"], dry_step.input)

    def test_compiled_run_matches_runner(self):
        self.prove_bench()
        compiled = self.compile_proof().compiled
        from nomorals.skills.compiler import run_compiled
        got = run_compiled(compiled, self.tools, SAMPLE)
        want = self.runner.run(PROOF_NAME, SAMPLE)
        self.assertTrue(want.ok, want.error)
        self.assertEqual(got, want.outputs["1"])
        self.assertTrue(got["ok"])
        self.assertEqual(json.loads(got["text"]), {"b": 2})

    def test_compiled_run_is_deterministic(self):
        self.prove_bench()
        compiled = self.compile_proof().compiled
        from nomorals.skills.compiler import run_compiled
        first = run_compiled(compiled, self.tools, SAMPLE)
        second = run_compiled(compiled, self.tools, SAMPLE)
        self.assertEqual(first, second)

    def test_typed_boundary_rejects_bad_input(self):
        self.prove_bench()
        compiled = self.compile_proof().compiled
        from nomorals.skills.compiler import run_compiled
        with self.assertRaises(ValueError) as caught:
            run_compiled(compiled, self.tools,
                         {"text": 123, "format": "json"})
        self.assertIn("text", str(caught.exception))

    def test_unparseable_wiring_refuses(self):
        from nomorals.skills.compiler import compile_skill
        bad = _proof_manifest(wiring=[{"text": "$bogus.text"}])
        outcome = compile_skill(self.registry, self.bench, PROOF_NAME,
                                manifest_dict=bad, store=self.store(),
                                tools=self.tools)
        self.assertEqual(outcome.status, "refused")
        self.assertIn("bogus", outcome.reason)


class StoreTests(CompilerHarness):
    def test_store_round_trip_and_versioning(self):
        self.prove_bench()
        first = self.compile_proof().compiled
        self.assertEqual(self.store().latest_version(PROOF_NAME), "1")
        second = self.compile_proof(version="1.0.0").compiled
        self.assertEqual(second.version, "2")
        self.assertEqual(self.store().latest_version(PROOF_NAME), "2")
        loaded = self.store().load(PROOF_NAME, "1")
        self.assertEqual(loaded.module_path, first.module_path)
        self.assertEqual(loaded.manifest_hash, first.manifest_hash)

    def test_policy_markers_match_the_runner(self):
        # The compiled path reuses the runner's permanent-failure
        # markers: a silent drift between the two would change what
        # a compiled pipeline retries vs the interpreted chain.
        from nomorals.skills import compiler, runner
        self.assertEqual(compiler._PERMANENT_MARKERS,
                         runner._PERMANENT_MARKERS)


class RegisteredToolTests(CompilerHarness):
    def test_compiled_skill_registers_as_a_tool(self):
        self.prove_bench()
        self.compile_proof()
        from nomorals.skills.compiler import register_compiled
        tool_name = register_compiled(self.tools, self.store(), PROOF_NAME)
        self.assertEqual(tool_name, f"compiled.{PROOF_NAME}")
        outcome = self.tools.call(tool_name, **SAMPLE)
        self.assertTrue(outcome.ok, outcome.error)
        value = outcome.value
        if hasattr(value, "to_dict"):
            value = value.to_dict()
        self.assertTrue(value["ok"])
        self.assertEqual(json.loads(value["text"]), {"b": 2})


class ToolSurfaceTests(CompilerHarness):
    def test_skill_compile_tool_compiles_and_registers(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch

        from nomorals.tools import skill_compiler

        self.prove_bench()
        with patch.dict(os.environ,
                        {"NM_SKILLS_COMPILED_DIR": str(self.store_dir)}):
            tools = ToolRegistry(enforce=False)
            datatools.register(tools)
            tools.context = SimpleNamespace(db=self.db)
            skill_compiler.register(tools)
            outcome = tools.call("skill_compile", name=PROOF_NAME)
            self.assertTrue(outcome.ok, outcome.error)
            self.assertEqual(outcome.value["status"], "compiled",
                             outcome.value)
            # The compiled tool is registered in this same process.
            result = tools.call(f"compiled.{PROOF_NAME}", **SAMPLE)
            self.assertTrue(result.ok, result.error)
            self.assertTrue(result.value["ok"])
            self.assertEqual(json.loads(result.value["text"]), {"b": 2})
            status = tools.call("skill_compiled_status", name=PROOF_NAME)
            self.assertTrue(status.ok, status.error)
            self.assertTrue(status.value["compiled"])
            self.assertEqual(len(status.value["skills"]), 1)

    def test_skill_compile_tool_refuses_without_a_name(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch

        from nomorals.tools import skill_compiler

        with patch.dict(os.environ,
                        {"NM_SKILLS_COMPILED_DIR": str(self.store_dir)}):
            tools = ToolRegistry(enforce=False)
            tools.context = SimpleNamespace(db=self.db)
            skill_compiler.register(tools)
            outcome = tools.call("skill_compile", name="")
            self.assertTrue(outcome.ok, outcome.error)
            self.assertEqual(outcome.value["status"], "refused")


class CliTests(CompilerHarness):
    def test_parser_accepts_compile_and_compiled(self):
        from nomorals.cmdline.parser import _parser

        args = _parser().parse_args(
            ["skill", "compile", PROOF_NAME, "--min-runs", "5",
             "--min-success-rate", "0.9"])
        self.assertEqual(args.action, "compile")
        self.assertEqual(args.name, PROOF_NAME)
        self.assertEqual(args.min_runs, 5)
        self.assertEqual(args.min_success_rate, 0.9)
        args = _parser().parse_args(["skill", "compiled"])
        self.assertEqual(args.action, "compiled")

    def test_cli_compile_end_to_end(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch

        from nomorals.cmdline.commands.skills import _cmd_skill_pkg
        from nomorals.cmdline.parser import _parser

        self.prove_bench()
        with patch.dict(os.environ,
                        {"NM_SKILLS_COMPILED_DIR": str(self.store_dir)}):
            args = _parser().parse_args(["skill", "compile", PROOF_NAME])
            context = SimpleNamespace(
                db=self.db,
                tools=SimpleNamespace(
                    register_builtins=lambda: self.tools))
            rc = _cmd_skill_pkg(args, context)
            self.assertEqual(rc, 0)
            args = _parser().parse_args(["skill", "compiled", PROOF_NAME])
            rc = _cmd_skill_pkg(args, context)
            self.assertEqual(rc, 0)
            self.assertEqual(self.store().latest_version(PROOF_NAME), "1")


class UnknownSkillTests(CompilerHarness):
    def test_unknown_skill_refuses(self):
        outcome = self.compile_proof()
        # compile_proof compiles PROOF_NAME, which is not installed here.
        self.assertEqual(outcome.status, "refused")
        self.assertIn(PROOF_NAME, outcome.reason)


if __name__ == "__main__":
    unittest.main()
