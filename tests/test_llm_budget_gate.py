"""Budget gate: free models must not be blocked; paid models still are.

A real ``router.chat`` dispatch (not the ``llm verify`` probe, which
bypasses the gate) through a chain of the free models (groq
gpt-oss-120b, openrouter/free) must reach the provider with no daily
budget configured.  A paid model must still be blocked until a budget
is set (via ``NM_DAILY_BUDGET_USD``), and the cap must still bite
when it is reached.  Runs fully offline: the providers' ``chat`` is
stubbed, so no API is ever called — the assertions are about the
gate, not about a model being smart.
"""

from __future__ import annotations

import os
import time
import unittest
from unittest import mock

from nomorals.llm import router as router_module
from nomorals.llm.base import LLMResponse, Message
from nomorals.llm.defaults import ProviderSpec, build_chain
from nomorals.llm.providers.groq import GroqProvider
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.providers.openrouter import OpenRouterProvider
from nomorals.llm.router import LLMRouter
from nomorals.os.services import _factory_model

#: A model id Groq serves that is NOT on its free-tier roster (and not a
#: near-miss of one, so the provider never heals it onto the roster).
PAID_GROQ_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"
#: A paid OpenRouter model (not ``:free``, not the ``openrouter/free`` alias).
PAID_OPENROUTER_MODEL = "anthropic/claude-sonnet-4"


def _stub_chat(provider, text="stubbed reply"):
    """Make a real provider answer without touching the network."""
    provider.chat = lambda messages, params=None, **kw: LLMResponse(
        text=text, model=provider.model, provider=provider.name)
    return provider


def _chat(router):
    return router.chat([Message.user("hi")])


class ZeroCostTests(unittest.TestCase):
    def test_groq_free_model_is_zero_cost(self):
        provider = GroqProvider(model="openai/gpt-oss-120b", api_key="test")
        self.assertIs(provider.zero_cost, True)

    def test_groq_paid_model_is_not_zero_cost(self):
        provider = GroqProvider(model=PAID_GROQ_MODEL, api_key="test")
        self.assertIs(provider.zero_cost, False)

    def test_groq_paid_fallback_defeats_zero_cost(self):
        # The provider can call any model in its chain — a paid fallback
        # means the chain can spend, so the exemption must not apply.
        provider = GroqProvider(
            model="openai/gpt-oss-120b", api_key="test",
            fallback_models=[PAID_GROQ_MODEL])
        self.assertIs(provider.zero_cost, False)

    def test_groq_free_fallbacks_keep_zero_cost(self):
        provider = GroqProvider(
            model="openai/gpt-oss-120b", api_key="test",
            fallback_models=["openai/gpt-oss-20b", "qwen/qwen3.6-27b"])
        self.assertIs(provider.zero_cost, True)

    def test_openrouter_free_alias_is_zero_cost(self):
        provider = OpenRouterProvider(model="openrouter/free", api_key="test")
        self.assertIs(provider.zero_cost, True)

    def test_openrouter_free_suffix_is_zero_cost(self):
        provider = OpenRouterProvider(model="qwen/qwen3-8b:free", api_key="test")
        self.assertIs(provider.zero_cost, True)

    def test_openrouter_paid_model_is_not_zero_cost(self):
        provider = OpenRouterProvider(model=PAID_OPENROUTER_MODEL, api_key="test")
        self.assertIs(provider.zero_cost, False)

    def test_mock_is_zero_cost(self):
        self.assertIs(MockProvider().zero_cost, True)


class DispatchTests(unittest.TestCase):
    def test_free_groq_chain_reaches_provider_without_budget(self):
        router = LLMRouter()
        router.add(_stub_chat(GroqProvider(
            model="openai/gpt-oss-120b", api_key="test")),
            primary=True, name="groq")
        response = _chat(router)
        self.assertEqual(response.text, "stubbed reply")
        self.assertEqual(response.error, "")

    def test_free_openrouter_chain_reaches_provider_without_budget(self):
        router = LLMRouter()
        router.add(_stub_chat(OpenRouterProvider(
            model="openrouter/free", api_key="test")),
            primary=True, name="openrouter")
        response = _chat(router)
        self.assertEqual(response.text, "stubbed reply")
        self.assertEqual(response.error, "")

    def test_free_chain_with_paid_fallback_still_blocked_without_budget(self):
        router = LLMRouter()
        router.add(_stub_chat(GroqProvider(
            model="openai/gpt-oss-120b", api_key="test",
            fallback_models=[PAID_GROQ_MODEL])),
            primary=True, name="groq")
        response = _chat(router)
        self.assertEqual(response.failure_class, "budget")
        self.assertIn("no daily LLM budget configured", response.error)

    def test_paid_groq_chain_blocked_without_budget(self):
        router = LLMRouter()
        router.add(_stub_chat(GroqProvider(
            model=PAID_GROQ_MODEL, api_key="test")),
            primary=True, name="groq")
        response = _chat(router)
        self.assertEqual(response.failure_class, "budget")
        self.assertIn("no daily LLM budget configured", response.error)

    def test_paid_openrouter_chain_blocked_without_budget(self):
        router = LLMRouter()
        router.add(_stub_chat(OpenRouterProvider(
            model=PAID_OPENROUTER_MODEL, api_key="test")),
            primary=True, name="openrouter")
        response = _chat(router)
        self.assertEqual(response.failure_class, "budget")
        self.assertIn("no daily LLM budget configured", response.error)

    def test_mock_chain_still_exempt_without_budget(self):
        router = LLMRouter()
        router.add(MockProvider(model="mock-7b"), primary=True, name="mock")
        response = _chat(router)
        self.assertEqual(response.error, "")

    def test_unlimited_never_blocks_paid_chain(self):
        router = LLMRouter(budget_mode="unlimited")
        router.add(_stub_chat(GroqProvider(
            model=PAID_GROQ_MODEL, api_key="test")),
            primary=True, name="groq")
        response = _chat(router)
        self.assertEqual(response.text, "stubbed reply")
        self.assertEqual(response.error, "")

    def test_budget_cap_still_blocks_when_reached(self):
        # A configured cap that the metered spend has reached still
        # blocks — the fix must not turn the gate off, only give it a knob.
        router = LLMRouter(daily_budget_usd=1.0)
        router.add(_stub_chat(GroqProvider(
            model=PAID_GROQ_MODEL, api_key="test")),
            primary=True, name="groq")
        router._budget_checked_at = time.time()
        router._budget_cached_spent = 1.0
        response = _chat(router)
        self.assertEqual(response.failure_class, "budget")
        self.assertIn("daily LLM budget $1.00 reached", response.error)

    def test_budget_cap_allows_spend_below_cap(self):
        router = LLMRouter(daily_budget_usd=1.0)
        router.add(_stub_chat(GroqProvider(
            model=PAID_GROQ_MODEL, api_key="test")),
            primary=True, name="groq")
        router._budget_checked_at = time.time()
        router._budget_cached_spent = 0.5
        response = _chat(router)
        self.assertEqual(response.text, "stubbed reply")
        self.assertEqual(response.error, "")


class EnvBudgetTests(unittest.TestCase):
    def _helper(self):
        # Resolved lazily so this module still collects on the base,
        # where the helper does not exist yet — the tests then fail
        # cleanly instead of erroring at import time.
        helper = getattr(router_module, "daily_budget_from_env", None)
        self.assertIsNotNone(helper, "daily_budget_from_env missing")
        return helper

    def test_daily_budget_from_env_parses(self):
        helper = self._helper()
        with mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": "2.5"}):
            self.assertEqual(helper(), 2.5)
        with mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": "  10  "}):
            self.assertEqual(helper(), 10.0)

    def test_daily_budget_from_env_missing_or_invalid_is_none(self):
        helper = self._helper()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DAILY_BUDGET_USD", None)
            self.assertIsNone(helper())
        for bad in ("", "junk", "0", "-1", "0.0"):
            with mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": bad}):
                self.assertIsNone(helper(), bad)

    def test_build_chain_honours_env_budget(self):
        specs = [ProviderSpec(
            "groq", "groq",
            kwargs={"model": PAID_GROQ_MODEL, "api_key": "test"})]
        with mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": "5"}):
            router = build_chain(specs)
        self.assertEqual(router.daily_budget_usd, 5.0)
        _stub_chat(router._by_name["groq"])
        response = _chat(router)
        self.assertEqual(response.text, "stubbed reply")
        self.assertEqual(response.error, "")

    def test_build_chain_without_env_budget_leaves_gate_shut_for_paid(self):
        specs = [ProviderSpec(
            "groq", "groq",
            kwargs={"model": PAID_GROQ_MODEL, "api_key": "test"})]
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DAILY_BUDGET_USD", None)
            router = build_chain(specs)
        self.assertEqual(router.daily_budget_usd, 0.0)
        _stub_chat(router._by_name["groq"])
        response = _chat(router)
        self.assertEqual(response.failure_class, "budget")

    def test_services_factory_honours_env_budget(self):
        with mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": "2"}):
            router = _factory_model()
        self.assertEqual(router.daily_budget_usd, 2.0)

    def test_services_factory_without_env_budget_is_unconfigured(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DAILY_BUDGET_USD", None)
            router = _factory_model()
        self.assertEqual(router.daily_budget_usd, 0.0)

    def test_build_router_honours_env_budget(self):
        # The box's chain (run_chat_bot -> build_context -> build_router)
        # must honour the env budget too — it is a live construction site,
        # not just the defaults/services paths.
        import tempfile
        from pathlib import Path

        from nomorals.agents.context import build_router
        from nomorals.core.config import Settings
        from nomorals.core.events import EventBus

        with (mock.patch.dict(os.environ, {"NM_DAILY_BUDGET_USD": "7"}),
              tempfile.TemporaryDirectory() as tmp):
            router = build_router(Settings(home=Path(tmp) / "h1"), EventBus())
        self.assertEqual(router.daily_budget_usd, 7.0)


if __name__ == "__main__":
    unittest.main()
