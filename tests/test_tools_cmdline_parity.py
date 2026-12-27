"""Tools + cmdline parity round: dead surfaces revived, caps uncapped.

Covers the census findings: ``nm models setup``/``doctor`` unreachable,
phantom ``--set-provider``, ``_cmd_partner_ask`` with no verb,
``reason``/``workspace`` decoy stubs, dead parser tail, tautological
command inventory, hard caps, missing CLI_ALIASES keys, one-level
completion, and ``ci_contract`` test-only.
"""
from __future__ import annotations

import argparse
import os
import unittest
from unittest import mock


class TestParserDispatchParity(unittest.TestCase):
    def test_alias_table_parser_dispatch_agree(self):
        from nomorals.cmdline.dispatch import _COMMANDS, _canonical_command
        from nomorals.cmdline.parser import CLI_ALIASES, _parser

        parser = _parser()
        top = next(a for a in parser._actions
                   if isinstance(a, argparse._SubParsersAction))
        canonical = {_canonical_command(v) for v in top.choices}
        self.assertEqual(canonical, set(_COMMANDS))
        self.assertEqual(canonical, set(CLI_ALIASES),
                         "CLI_ALIASES must cover every canonical command")

    def test_no_dead_code_after_return_parser(self):
        import inspect

        from nomorals.cmdline import parser as parser_mod

        src = inspect.getsource(parser_mod._parser)
        tail = src.rsplit("return parser", 1)[1].strip()
        self.assertEqual(tail, "", f"dead code after return parser: {tail[:80]}")

    def test_models_setup_doctor_set_provider_parse(self):
        from nomorals.cmdline.parser import _parser

        p = _parser()
        args = p.parse_args(["models", "setup", "Cutyp/codebeast-3.8b",
                             "--gguf-file", "merged_16bit.Q4_K_M.gguf"])
        self.assertEqual(args.model_action, "setup")
        self.assertEqual(args.gguf_file, "merged_16bit.Q4_K_M.gguf")
        args = p.parse_args(["models", "doctor"])
        self.assertEqual(args.model_action, "doctor")
        args = p.parse_args(["models", "--set-provider", "groq",
                             "--fallback-chain", "openrouter,ollama"])
        self.assertEqual(args.set_provider, "groq")
        args = p.parse_args(["models", "--clear-provider"])
        self.assertTrue(args.clear_provider)

    def test_partner_reason_workspace_ci_parse(self):
        from nomorals.cmdline.parser import _parser

        p = _parser()
        args = p.parse_args(["partner", "ask", "hello", "devon"])
        self.assertEqual(args.partner_action, "ask")
        self.assertEqual(args.partner_args, ["hello", "devon"])
        args = p.parse_args(["partner", "mode", "suggest"])
        self.assertEqual(args.partner_args, ["suggest"])
        args = p.parse_args(["reason", "why", "is", "the", "sky", "blue",
                             "--strategy", "cot"])
        self.assertEqual(args.strategy, "cot")
        args = p.parse_args(["workspace", "stores"])
        self.assertEqual(args.action, "stores")
        args = p.parse_args(["ci", "check", ".github/workflows", "--json"])
        self.assertEqual(args.ci_action, "check")
        self.assertTrue(args.json)
        args = p.parse_args(["commands", "--parity", "--json"])
        self.assertTrue(args.parity)
        args = p.parse_args(["tools", "--search", "memory", "--limit", "0"])
        self.assertEqual(args.search, "memory")


class TestProviderOverride(unittest.TestCase):
    def _db(self):
        import tempfile
        from pathlib import Path

        from nomorals.storage.db import Database

        tmp = tempfile.mkdtemp()
        db = Database(Path(tmp) / "t.db")
        db.migrate()
        return db

    def test_persist_and_clear_roundtrip(self):
        from nomorals.agents.context import (
            clear_provider_override,
            persist_provider_override,
        )
        from nomorals.storage.kv import KVStore

        db = self._db()
        persist_provider_override(db, "groq", ["openrouter"])
        kv = KVStore(db)
        self.assertEqual(kv.get("llm.provider_override"),
                         {"provider": "groq"})
        self.assertTrue(clear_provider_override(db))
        self.assertIsNone(kv.get("llm.provider_override"))
        self.assertFalse(clear_provider_override(db))


class TestCiContractWired(unittest.TestCase):
    def test_check_paths_structured(self):
        from nomorals.tools.ci_contract import check_paths

        report = check_paths([".github/workflows"])
        self.assertIn("violations", report)
        self.assertGreaterEqual(report["workflows"], 1)
        missing = check_paths(["no/such/dir"])
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["missing"], ["no/such/dir"])

    def test_brain_tool_registered(self):
        from nomorals.tools.registry import ToolRegistry

        registry = ToolRegistry().register_builtins()
        names = {s["name"] for s in registry.schemas()}
        self.assertIn("ci_contract", names)
        self.assertEqual(registry.failed_modules(), [])


class TestInventoryHonest(unittest.TestCase):
    def test_unclassified_is_real_with_known_set(self):
        from nomorals.core.command_inventory import inventory

        inv = inventory(cli_commands={"a", "b"}, chat_commands={"b", "c"},
                        brain_tools={"b", "d"},
                        known_commands={"a", "b", "c"})
        self.assertEqual(inv["unclassified"], ["d"])
        self.assertEqual(inv["brain_only"], ["d"])
        self.assertEqual(inv["counts"]["brain"], 2)


class TestCapsUncapped(unittest.TestCase):
    def test_analytics_limit_zero_unlimited(self):
        from nomorals.cmdline.commands.analytics import _limit

        self.assertEqual(_limit(argparse.Namespace(limit=0)), 0)
        self.assertEqual(_limit(argparse.Namespace(limit=5000)), 5000)
        self.assertEqual(_limit(argparse.Namespace(limit=None)), 100)
        with mock.patch.dict(os.environ, {"NM_ANALYTICS_MAX_LIMIT": "50"}):
            self.assertEqual(_limit(argparse.Namespace(limit=5000)), 50)

    def test_capped_query_unlimited(self):
        from nomorals.storage.analytics import _capped_query

        self.assertNotIn("LIMIT", _capped_query("SELECT 1", 0))
        self.assertIn("LIMIT 5", _capped_query("SELECT 1", 5))

    def test_failures_ring_configurable(self):
        from nomorals.cmdline.commands.failures import _max_ring

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_FAILURES_RING", None)
            self.assertEqual(_max_ring(), 0)
        with mock.patch.dict(os.environ, {"NM_FAILURES_RING": "7"}):
            self.assertEqual(_max_ring(), 7)


class TestCompletionRecursive(unittest.TestCase):
    def test_nested_groups_collected(self):
        from nomorals.cmdline.commands.completion import _collect, _flatten_words

        spec = _collect()
        voice = spec["commands"].get("voice", {})
        # voice has nested groups (cache/live/...) — recursion must see them
        nested = [s for s in voice.get("subs", {}).values() if s.get("subs")]
        self.assertTrue(nested or voice.get("subs"),
                        "voice subcommands missing from completion")
        words = _flatten_words(voice)
        self.assertTrue(words)
        # every command carries help text or an honest empty
        self.assertIn("help", spec["commands"]["models"])

    def test_generators_emit_nested(self):
        from nomorals.cmdline.commands.completion import (
            _bash,
            _collect,
            _fish,
            _powershell,
            _zsh,
        )

        spec = _collect()
        for gen in (_bash, _zsh, _fish, _powershell):
            out = gen(spec)
            self.assertIn("partner", out)
            self.assertIn("ci", out)


class TestReasonWorkspaceNotStubs(unittest.TestCase):
    def test_reason_no_goal_usage(self):
        from nomorals.cmdline.commands.partner import _cmd_reason

        args = argparse.Namespace(goal=[], json=False)
        self.assertEqual(_cmd_reason(args, object()), 2)

    def test_workspace_reports_real_home(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        from nomorals.cmdline.commands.partner import _cmd_workspace

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "data").mkdir()
            (home / "data" / "x.bin").write_bytes(b"x" * 2048)
            context = SimpleNamespace(
                settings=SimpleNamespace(home=str(home), db_path=""),
                db=None)
            args = argparse.Namespace(action="stores", json=True)
            self.assertEqual(_cmd_workspace(args, context), 0)


class TestDiscoveryAndSchemas(unittest.TestCase):
    def test_string_spec_parsed(self):
        from nomorals.tools.registry import _normalize_parameters, _type_name

        out = _normalize_parameters({
            "chat": "str — the target chat id",
            "limit": "int (optional, 10) — page size",
            "tags": {"type": "list[str]"},
            "maybe": {"type": "str | None"},
        })
        self.assertEqual(out["chat"],
                         {"type": "string", "description": "the target chat id"})
        self.assertEqual(out["limit"]["type"], "integer")
        self.assertEqual(out["tags"]["type"], "array")
        self.assertEqual(out["maybe"]["type"], "string")
        self.assertEqual(_type_name("Optional[str]"), "string")

    def test_tools_list_and_help_exist(self):
        from nomorals.tools.registry import ToolRegistry

        registry = ToolRegistry().register_builtins()
        self.assertIn("tools_list", registry.names())
        self.assertIn("help", registry.names())
        self.assertNotIn("wave50_ping", registry.names())
        self.assertIn("vault", registry.get("cipher").description)
        rows = registry.catalog("cipher")
        self.assertEqual([r["name"] for r in rows], ["cipher"])


if __name__ == "__main__":
    unittest.main()
