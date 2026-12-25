"""Startup regression: an empty llm.provider must boot, loudly, on the
scripted mock — not hard-fail with ``llm.provider must not be empty``.

Post-audit H-16 changed the LLMSettings.provider default from "mock" to ""
and made the mock opt-in only, so a setup with no NM_LLM_PROVIDER / .env
provider (which previously booted on the scripted mock) could not start
``scripts/run_chat_bot.py`` at all. The fix restores bootability: an empty
provider falls back to the mock with a prominent warning (stderr, once
per process), and NM_LLM_REQUIRE_PROVIDER=1 restores the hard fail for operators who
want strict mode. Explicit provider=mock is itself the opt-in.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from nomorals.core.config import load_settings, reset_settings
from nomorals.core.errors import ConfigError


def _settings(tmp: str, **overrides: str):
    base = {"home": tmp}
    base.update(overrides)
    # Isolated load: no .env file, no ambient environment.
    return load_settings(env={}, overrides=base, use_env_file=False)


class EmptyProviderFallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        # The mock warning is once-per-process; reset it so each test
        # that asserts on the warning actually sees it.
        reset_settings()
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-startup-llm-")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_default_load_succeeds_on_mock_with_loud_warning(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            settings = _settings(self.tmp.name)
        self.assertEqual(settings.llm.provider, "mock")
        self.assertTrue(settings.llm.mock_fallback_active)
        # The fallback must not masquerade as an operator opt-in:
        # allow_mock_fallback keeps its default False.
        self.assertFalse(settings.llm.allow_mock_fallback)
        warning = err.getvalue()
        self.assertIn("SCRIPTED MOCK", warning)
        self.assertIn("NM_LLM_PROVIDER", warning)
        self.assertIn("NM_LLM_REQUIRE_PROVIDER", warning)

    def test_default_load_registers_mock_in_router(self) -> None:
        from nomorals.agents.context import build_context

        settings = _settings(self.tmp.name)
        context = build_context(settings, with_executor=False, with_tools=False)
        try:
            self.assertIn("mock", context.router.providers())
        finally:
            context.close()

    def test_explicit_mock_works(self) -> None:
        from nomorals.agents.context import build_context

        settings = _settings(
            self.tmp.name, **{"llm.provider": "mock", "llm.fallback_chain": ""})
        self.assertEqual(settings.llm.provider, "mock")
        self.assertTrue(settings.llm.allow_mock_fallback)
        context = build_context(settings, with_executor=False, with_tools=False)
        try:
            self.assertIn("mock", context.router.providers())
        finally:
            context.close()

    def test_unknown_provider_still_fails(self) -> None:
        with self.assertRaises(ConfigError) as cm:
            _settings(self.tmp.name,
                      **{"llm.provider": "banana", "llm.fallback_chain": ""})
        message = str(cm.exception)
        self.assertIn("banana", message)
        self.assertIn("known", message)

    def test_real_provider_without_key_still_fails(self) -> None:
        # Re-pinned: a configured provider with no key no longer
        # bricks startup — it boots model-less with a loud warning
        # naming the missing key (never a silent mock), and only
        # strict mode (llm.require_provider) makes it the hard
        # ConfigError this test originally pinned.
        err = io.StringIO()
        with redirect_stderr(err):
            settings = _settings(
                self.tmp.name,
                **{"llm.provider": "groq", "llm.fallback_chain": "",
                   "llm.groq_api_key": ""})
        self.assertEqual(settings.llm.provider, "groq")
        self.assertFalse(settings.llm.mock_fallback_active)
        self.assertIn("groq_api_key", err.getvalue())
        self.assertIn("model-less", err.getvalue())
        with self.assertRaises(ConfigError) as cm:
            _settings(self.tmp.name,
                      **{"llm.provider": "groq", "llm.fallback_chain": "",
                         "llm.groq_api_key": "",
                         "llm.require_provider": "1"})
        self.assertIn("groq_api_key", str(cm.exception))

    def test_real_provider_with_key_loads(self) -> None:
        settings = _settings(self.tmp.name,
                             **{"llm.provider": "groq", "llm.fallback_chain": "",
                                "llm.groq_api_key": "gsk-test-key"})
        self.assertEqual(settings.llm.provider, "groq")

    def test_strict_mode_fails_on_empty_provider(self) -> None:
        with self.assertRaises(ConfigError) as cm:
            _settings(self.tmp.name, **{"llm.require_provider": "1"})
        self.assertIn("llm.provider must not be empty", str(cm.exception))

    def test_strict_mode_env_flag_fails_on_empty_provider(self) -> None:
        with mock.patch.dict(
                os.environ, {"NM_LLM_REQUIRE_PROVIDER": "1"}, clear=False):
            with self.assertRaises(ConfigError) as cm:
                load_settings(env=dict(os.environ), overrides={"home": self.tmp.name},
                              use_env_file=False)
        self.assertIn("llm.provider must not be empty", str(cm.exception))

    def test_strict_mode_with_real_provider_loads(self) -> None:
        settings = _settings(self.tmp.name,
                             **{"llm.provider": "groq", "llm.fallback_chain": "",
                                "llm.groq_api_key": "gsk-test-key",
                                "llm.require_provider": "1"})
        self.assertEqual(settings.llm.provider, "groq")

    # A known provider with no key boots model-less, never mock — covered
    # by NoSilentMockTest.test_broken_chain_boots_model_less_not_fake in
    # tests/test_search_and_model.py (groq, no key, no mock in the router).


if __name__ == "__main__":
    unittest.main()
