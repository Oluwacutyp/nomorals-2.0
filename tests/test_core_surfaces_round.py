"""Core/context/meta standalone round — coordinator slice tests.

Config truth (provenance), surfaces data/format, command inventory
honesty, brain context-budget layer.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.core.config import (
    ConfigError,
    config_env_status,
    config_truth,
    explain_config,
    load_settings,
    record_provenance,
    validate_settings,
)


class ConfigTruthTest(unittest.TestCase):
    def _home(self, toml="", dotenv=""):
        tmp = tempfile.TemporaryDirectory()
        home = Path(tmp.name)
        if toml:
            (home / "config.toml").write_text(toml, encoding="utf-8")
        if dotenv:
            (home / ".env").write_text(dotenv, encoding="utf-8")
        self.addCleanup(tmp.cleanup)
        return home

    def test_precedence_and_provenance(self):
        home = self._home(
            toml='[llm]\nprovider = "groq"\n[log]\nlevel = "WARNING"\n',
            dotenv="NM_LLM_PROVIDER=ollama\nNM_LOG_LEVEL=DEBUG\n")
        with mock.patch.dict(os.environ, {"NM_HOME": str(home),
                                          "NM_LOG_LEVEL": "ERROR"},
                             clear=False):
            settings = load_settings()
        self.assertEqual(settings.llm.provider, "ollama")
        self.assertEqual(settings.log.level, "ERROR")
        prov = explain_config(settings, "llm.provider")
        self.assertTrue(prov["source"].startswith(".env:"), prov)
        shadowed = {s["source"].split(":")[0] for s in prov["shadowed"]}
        self.assertIn("toml", shadowed)
        log = explain_config(settings, "log.level")
        self.assertTrue(log["source"].startswith("env:"), log)
        sources = " ".join(s["source"] for s in log["shadowed"])
        self.assertIn(".env:", sources)
        self.assertIn("toml:", sources)

    def test_truth_lists_non_defaults_and_masks_secrets(self):
        home = self._home(dotenv="NM_LLM_PROVIDER=ollama\n"
                                 "NM_OPENAI_API_KEY=sk-secret-value\n")
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            settings = load_settings()
        truth = config_truth(settings)
        self.assertIn("llm.provider", truth["keys"])
        for row in truth["keys"].values():
            self.assertNotIn("sk-secret-value", str(row["value"]))

    def test_stored_override_provenance(self):
        home = self._home(dotenv="NM_LLM_PROVIDER=ollama\n")
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            settings = load_settings()
        settings.llm.provider = "openrouter"
        record_provenance(settings, "llm.provider",
                          "stored:kv llm.provider_override", "openrouter")
        prov = explain_config(settings, "llm.provider")
        self.assertEqual(prov["value"], "openrouter")
        self.assertIn("stored:kv", prov["source"])
        self.assertTrue(any(".env:" in s["source"]
                            for s in prov["shadowed"]))

    def test_empty_env_is_not_set(self):
        home = self._home(toml='[llm]\nprovider = "groq"\n'
                               'groq_api_key = "gsk-test"\n')
        with mock.patch.dict(os.environ, {"NM_HOME": str(home),
                                          "NM_LLM_PROVIDER": ""},
                             clear=False):
            settings = load_settings()
        self.assertEqual(settings.llm.provider, "groq")

    def test_explicit_missing_config_raises(self):
        home = self._home()
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            with self.assertRaises(ConfigError):
                load_settings(home / "nope.toml")

    def test_bool_typo_raises(self):
        home = self._home(dotenv="NM_LLM_ALLOW_MOCK_FALLBACK=ture\n")
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            with self.assertRaises(ConfigError):
                load_settings()

    def test_zero_means_unlimited_validates(self):
        home = self._home(
            toml="[memory]\ncontext_budget_tokens = 0\nrecall_limit = 0\n"
                 "[backup]\nkeep = 0\ninterval_seconds = 0\n"
                 "[concurrency]\nmax_subagents = 0\n"
                 "[budget]\nwall_seconds = 0\n")
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            settings = load_settings()
        self.assertEqual(validate_settings(settings), [])

    def test_env_status_empty_not_mapped(self):
        with mock.patch.dict(os.environ, {"NM_LLM_PROVIDER": ""},
                             clear=False):
            status = config_env_status()
        self.assertIn("NM_LLM_PROVIDER", status["set_empty"])
        self.assertNotIn("NM_LLM_PROVIDER", status["set_mapped"])

    def test_provenance_not_in_to_dict(self):
        home = self._home()
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}, clear=False):
            settings = load_settings()
        self.assertNotIn("provenance", settings.to_dict())


class SurfacesTest(unittest.TestCase):
    def test_core_data_and_format(self):
        from nomorals.tools.core_surfaces import core_data, format_core_reply
        data = core_data("explain", "llm.provider")
        self.assertTrue(data["ok"])
        text = format_core_reply(data, title="core explain")
        self.assertIn("`/core explain llm.provider`", text)

    def test_context_data_budget_preview(self):
        from nomorals.tools.core_surfaces import (context_data,
                                                  format_context_reply)
        data = context_data("budget")
        self.assertTrue(data["ok"])
        self.assertAlmostEqual(sum(data["allocations"].values()), 1.0,
                               places=3)
        preview = context_data("preview", "hello world " * 50, budget=200)
        self.assertTrue(preview["ok"], preview)
        self.assertIn("total_tokens", preview)
        self.assertIn("`/context`", format_context_reply(data))

    def test_organs_data(self):
        from nomorals.tools.core_surfaces import (format_organs_reply,
                                                  organs_data)
        data = organs_data("list")
        self.assertTrue(data["ok"], data)
        self.assertGreater(data["counts"]["wired"], 0)
        self.assertIn("`/organs`", format_organs_reply(data))

    def test_brain_tools_registered(self):
        from nomorals.tools.registry import ToolRegistry
        reg = ToolRegistry()
        reg.register_builtins()
        for name in ("core_config", "context_engine", "organs"):
            self.assertIn(name, reg._tools)


class InventoryTest(unittest.TestCase):
    def test_unclassified_is_real(self):
        from nomorals.core.command_inventory import inventory
        inv = inventory(cli_commands={"core", "context"},
                        chat_commands={"core", "context", "organs",
                                       "thanks"},
                        classified_chat={"core", "context", "organs"})
        self.assertEqual(inv["unclassified"], ["thanks"])
        self.assertEqual(inv["overlap"], ["context", "core"])


class BrainBudgetTest(unittest.TestCase):
    def test_compresses_over_budget_keeps_order(self):
        from nomorals.agents.partner.brain import apply_context_budget
        lines = ["short one", " ".join(f"fact{i} matters here."
                                       for i in range(400)), "tail"]
        out = apply_context_budget(lines, 60)
        self.assertEqual(out[0], "short one")
        self.assertTrue(any("context budget" in ln for ln in out))
        from nomorals.context.sections import token_count
        self.assertLess(sum(token_count(ln) for ln in out),
                        sum(token_count(ln) for ln in lines))

    def test_unlimited_and_off(self):
        from nomorals.agents.partner.brain import apply_context_budget
        lines = ["x " * 500]
        self.assertEqual(apply_context_budget(lines, 0), lines)
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_BRAIN_BUDGET": "off"}):
            self.assertEqual(apply_context_budget(lines, 10), lines)


if __name__ == "__main__":
    unittest.main()
