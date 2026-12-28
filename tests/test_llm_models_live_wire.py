"""Models live-wire: keyed providers auto-join the live settings chain.

Groq/Gemini model classes shipped with catalog discovery, but neither
auto-included in the settings chain: a bare ``GROQ_API_KEY`` (the name
every other tool uses) was skipped by build_router's settings-field
gate, a settings-held Gemini key was skipped by its env-only gate, and
a keyed provider absent from provider/fallback_chain never registered
at all.  These tests pin the single resolution point
(``llm/provider_keys.py``), the off/default/value inclusion modes,
catalog surfacing without key values, and forced failover journaling.

HTTP is never touched: fake key strings, mocked provider chat.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_CLEAR = {
    "GROQ_API_KEY": "", "NM_GROQ_API_KEY": "",
    "GEMINI_API_KEY": "", "NM_GEMINI_API_KEY": "",
    "GOOGLE_API_KEY": "", "NM_GOOGLE_API_KEY": "",
    "ANTHROPIC_API_KEY": "", "NM_ANTHROPIC_API_KEY": "",
    "DEEPSEEK_API_KEY": "", "NM_DEEPSEEK_API_KEY": "",
    "OPENROUTER_API_KEY": "", "NM_OPENROUTER_API_KEY": "",
    "VENICE_API_KEY": "", "NM_VENICE_API_KEY": "",
    "HF_TOKEN": "", "NM_HF_TOKEN": "",
}


def _env(**kw: str):
    env = dict(_CLEAR)
    env.update(kw)
    return mock.patch.dict(os.environ, env)


def _settings(**llm_overrides):
    from nomorals.core.config import Settings

    home = Path(tempfile.mkdtemp(
        dir=os.environ.get("NM_TEST_TMPDIR") or None))
    settings = Settings(home=home)
    for key, value in llm_overrides.items():
        setattr(settings.llm, key, value)
    return settings


class ResolutionTest(unittest.TestCase):
    def test_bare_and_twin_env_names_resolve(self):
        from nomorals.llm.provider_keys import resolve_provider_key

        with _env(GROQ_API_KEY="fake-bare"):
            got = resolve_provider_key("groq")
        self.assertTrue(got.present)
        self.assertEqual(got.source, "GROQ_API_KEY")
        with _env(NM_GROQ_API_KEY="fake-twin"):
            got = resolve_provider_key("groq")
        self.assertEqual(got.source, "NM_GROQ_API_KEY")
        with _env(GOOGLE_API_KEY="fake-google"):
            got = resolve_provider_key("gemini")
        self.assertEqual(got.source, "GOOGLE_API_KEY")

    def test_settings_value_wins_and_never_surfaces(self):
        from nomorals.llm.provider_keys import resolve_provider_key

        with _env(GEMINI_API_KEY="fake-env"):
            got = resolve_provider_key(
                "gemini", settings_key="fake-settings")
        self.assertEqual(got.source, "settings")
        self.assertEqual(got.value, "fake-settings")
        blob = json.dumps(got.to_dict()) + repr(got)
        self.assertNotIn("fake-settings", blob)
        self.assertNotIn("fake-env", blob)

    def test_no_key_reason_names_env_vars(self):
        from nomorals.llm.provider_keys import resolve_provider_key

        with _env():
            got = resolve_provider_key("gemini")
        self.assertFalse(got.present)
        self.assertIn("GEMINI_API_KEY", got.unavailable_reason())
        self.assertIn("GOOGLE_API_KEY", got.unavailable_reason())


class InclusionModeTest(unittest.TestCase):
    def test_default_auto_includes_keyed_in_ladder_order(self):
        from nomorals.llm.provider_keys import auto_include_kinds

        with _env(GROQ_API_KEY="fake", GOOGLE_API_KEY="fake"):
            kinds = auto_include_kinds(explicit=["mock"])
        # Defaults-ladder order: Gemini (long-context) before Groq
        # (last-resort free tier), whatever the env order was.
        self.assertEqual(kinds, ["gemini", "groq"])

    def test_off_and_value_modes(self):
        from nomorals.llm.provider_keys import auto_include_kinds

        with _env(GROQ_API_KEY="fake", GOOGLE_API_KEY="fake"):
            self.assertEqual(
                auto_include_kinds(explicit=[], mode="off"), [])
            self.assertEqual(
                auto_include_kinds(explicit=[], mode="groq"), ["groq"])
            # An explicit value naming a keyless provider adds nothing.
        with _env(GROQ_API_KEY="fake"):
            self.assertEqual(
                auto_include_kinds(explicit=[], mode="gemini,groq"),
                ["groq"])

    def test_explicit_and_keyless_never_duplicate(self):
        from nomorals.llm.provider_keys import auto_include_kinds

        with _env(GROQ_API_KEY="fake"):
            self.assertEqual(
                auto_include_kinds(explicit=["groq"]), [])
        with _env():
            self.assertEqual(auto_include_kinds(explicit=[]), [])


class SettingsChainTest(unittest.TestCase):
    def test_keyed_providers_auto_join_settings_chain(self):
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus

        settings = _settings(provider="mock", allow_mock_fallback=True,
                             fallback_chain=[])
        with _env(GROQ_API_KEY="fake-groq",
                  GOOGLE_API_KEY="fake-google"):
            router = build_router(settings, EventBus())
        names = router.providers()
        self.assertIn("gemini", names)
        self.assertIn("groq", names)
        self.assertLess(names.index("gemini"), names.index("groq"))
        self.assertEqual(router.get("groq").api_key, "fake-groq")
        self.assertEqual(router.get("gemini").api_key, "fake-google")

    def test_bare_groq_key_registers_explicit_provider(self):
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus

        settings = _settings(provider="groq", fallback_chain=[])
        with _env(GROQ_API_KEY="fake-bare"):
            router = build_router(settings, EventBus())
        self.assertIn("groq", router.providers())

    def test_settings_held_gemini_key_registers_without_env(self):
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus

        settings = _settings(provider="mock", allow_mock_fallback=True,
                             fallback_chain=[],
                             gemini_api_key="fake-settings")
        with _env():
            router = build_router(settings, EventBus())
        self.assertIn("gemini", router.providers())
        self.assertEqual(router.get("gemini").api_key, "fake-settings")
        self.assertNotIn("groq", router.providers())

    def test_mode_off_keeps_explicit_chain_only(self):
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus

        settings = _settings(provider="mock", allow_mock_fallback=True,
                             fallback_chain=[],
                             auto_include_keyed="off")
        with _env(GROQ_API_KEY="fake", GOOGLE_API_KEY="fake"):
            router = build_router(settings, EventBus())
        self.assertNotIn("groq", router.providers())
        self.assertNotIn("gemini", router.providers())
        self.assertIn("mock", router.providers())

    def test_env_map_wires_inclusion_mode(self):
        from nomorals.core.config import load_settings

        settings = load_settings(
            env={"NM_LLM_AUTO_INCLUDE_KEYED": "off"},
            use_env_file=False)
        self.assertEqual(settings.llm.auto_include_keyed, "off")


class DefaultsLadderTest(unittest.TestCase):
    def test_nm_twin_alone_enters_defaults_ladder(self):
        from nomorals.llm.defaults import specs_from_env

        with mock.patch.dict(
                os.environ, {"NM_GROQ_API_KEY": "fake"}, clear=True):
            names = [s.name for s in specs_from_env()]
        self.assertIn("groq", names)


class CatalogSurfacingTest(unittest.TestCase):
    def test_rows_carry_state_classes_and_no_key_value(self):
        from nomorals.llm.provider_keys import provider_catalog_rows

        with _env(GROQ_API_KEY="fake-secret-value"):
            rows = {r["provider"]: r for r in provider_catalog_rows(
                explicit=["mock"], mode="default")}
        self.assertEqual(rows["groq"]["state"], "default")
        self.assertTrue(rows["groq"]["available"])
        self.assertEqual(rows["gemini"]["state"], "unavailable")
        self.assertFalse(rows["gemini"]["available"])
        self.assertIn("planning", rows["groq"]["classes"])
        self.assertIn("long-context", rows["gemini"]["classes"])
        self.assertNotIn("fake-secret-value", json.dumps(rows))

    def test_value_and_off_states(self):
        from nomorals.llm.provider_keys import provider_catalog_rows

        with _env(GROQ_API_KEY="fake", GOOGLE_API_KEY="fake"):
            rows = {r["provider"]: r for r in provider_catalog_rows(
                explicit=["groq"], mode="off")}
        self.assertEqual(rows["groq"]["state"], "value")
        self.assertEqual(rows["gemini"]["state"], "off")

    def test_doctor_rows_surface_catalog(self):
        from nomorals.cmdline.commands.doctor import (
            _model_provider_rows,
        )

        settings = _settings(provider="mock", fallback_chain=[])
        with _env(GROQ_API_KEY="fake"):
            rows = {r["provider"]: r
                    for r in _model_provider_rows(settings)}
        self.assertEqual(rows["groq"]["state"], "default")
        self.assertEqual(rows["gemini"]["state"], "unavailable")


class ForcedFailoverTest(unittest.TestCase):
    def test_primary_failure_falls_over_and_journals(self):
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus
        from nomorals.llm.base import LLMResponse, Message

        settings = _settings(provider="groq", fallback_chain=[],
                             daily_budget_usd=1.0)
        with _env(GROQ_API_KEY="fake-groq",
                  GOOGLE_API_KEY="fake-google"):
            router = build_router(settings, EventBus())
        self.assertEqual(router.providers()[:2], ["groq", "gemini"])

        def _boom(messages, params=None, **kw):
            return LLMResponse(
                text="", model="openai/gpt-oss-120b",
                provider="groq", error="forced failure for test")

        def _answer(messages, params=None, **kw):
            return LLMResponse(
                text="fallback answer", model="gemini-2.5-flash",
                provider="gemini")

        router.get("groq").chat = _boom
        router.get("gemini").chat = _answer
        # Prefer the primary explicitly: capability routing may
        # otherwise pick Gemini's card first and never attempt Groq.
        resp = router.chat([Message.user("hi")],
                           route={"prefer": ["groq"]})
        self.assertTrue(resp.ok)
        self.assertEqual(resp.text, "fallback answer")
        self.assertTrue(resp.degraded)
        self.assertEqual(resp.failed_providers, ["groq"])
        self.assertIn("served by gemini", resp.fallback_note)
        self.assertEqual(router.stats["failovers"], 1)
        trace = [(t["provider"], t["ok"]) for t in resp.route_trace]
        self.assertEqual(trace, [("groq", False), ("gemini", True)])


if __name__ == "__main__":
    unittest.main()
