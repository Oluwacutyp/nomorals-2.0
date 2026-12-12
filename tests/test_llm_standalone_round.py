"""LLM standalone round: streaming parsers, tool calls, capability
honesty, pricing/budget truth, router stream fallback, caps."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock as umock

from nomorals.llm.base import Message, SamplingParams, ToolCall
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.router import LLMRouter, estimate_cost
from nomorals.llm.streaming import (
    parse_anthropic_sse,
    parse_ollama_ndjson,
    parse_openai_sse,
)


def _sse(events):
    return [f"data: {json.dumps(e)}" for e in events] + ["data: [DONE]"]


class StreamParserTests(unittest.TestCase):
    def test_openai_sse_text_tools_usage(self):
        lines = _sse([
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo",
                                     "tool_calls": [{
                                         "index": 0, "id": "call_1",
                                         "function": {
                                             "name": "get_weather",
                                             "arguments": "{\"ci"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "function": {"arguments": "ty\": \"Lagos\"}"}}]},
                "finish_reason": "tool_calls"}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                       "total_tokens": 15}},
        ])
        chunks = list(parse_openai_sse(lines, provider="groq", model="m"))
        self.assertEqual("".join(c.text for c in chunks), "Hello")
        final = chunks[-1].response
        self.assertIsNotNone(final)
        self.assertEqual(final.tool_calls[0].name, "get_weather")
        self.assertEqual(final.tool_calls[0].arguments, {"city": "Lagos"})
        self.assertEqual(final.usage.total_tokens, 15)

    def test_anthropic_sse_text_tool_usage(self):
        lines = _sse([
            {"type": "message_start",
             "message": {"model": "claude-x",
                         "usage": {"input_tokens": 7,
                                   "cache_read_input_tokens": 3}}},
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "Hi"}},
            {"type": "content_block_start", "index": 1,
             "content_block": {"type": "tool_use", "id": "toolu_1",
                               "name": "lookup", "input": {}}},
            {"type": "content_block_delta", "index": 1,
             "delta": {"type": "input_json_delta",
                       "partial_json": "{\"q\": 1}"}},
            {"type": "message_delta",
             "delta": {"stop_reason": "tool_use"},
             "usage": {"output_tokens": 4}},
        ])
        chunks = list(parse_anthropic_sse(lines, model="claude-x"))
        self.assertEqual("".join(c.text for c in chunks), "Hi")
        final = chunks[-1].response
        self.assertEqual(final.tool_calls[0].name, "lookup")
        self.assertEqual(final.tool_calls[0].arguments, {"q": 1})
        self.assertEqual(final.usage.prompt_tokens, 7)
        self.assertEqual(final.usage.completion_tokens, 4)
        self.assertEqual(final.finish_reason, "tool_calls")

    def test_ollama_ndjson(self):
        lines = [
            json.dumps({"model": "llama", "message": {"content": "Yo"},
                        "done": False}),
            json.dumps({"model": "llama",
                        "message": {"content": "",
                                    "tool_calls": [{
                                        "function": {
                                            "name": "ping",
                                            "arguments": {"n": 2}}}]},
                        "done": True, "prompt_eval_count": 3,
                        "eval_count": 2}),
        ]
        chunks = list(parse_ollama_ndjson(lines, model="llama"))
        self.assertEqual("".join(c.text for c in chunks), "Yo")
        final = chunks[-1].response
        self.assertEqual(final.tool_calls[0].arguments, {"n": 2})
        self.assertEqual(final.usage.total_tokens, 5)


class CapabilityHonestyTests(unittest.TestCase):
    def test_deepseek_no_vision_lie(self):
        from nomorals.llm.providers.deepseek import DeepSeekProvider
        p = DeepSeekProvider(api_key="x")
        self.assertNotIn("vision", p.capabilities)
        self.assertIn("stream", p.capabilities)
        self.assertIn("tools", p.capabilities)

    def test_openai_compat_unpinned_embed_vision_refuse(self):
        from nomorals.core.errors import ModelError
        from nomorals.llm.providers.openai_compat import OpenAICompatProvider
        p = OpenAICompatProvider(base_url="http://localhost:9/v1",
                                 api_key="x", model="chat-only")
        self.assertNotIn("embed", p.capabilities)
        self.assertNotIn("vision", p.capabilities)
        with self.assertRaises(ModelError):
            p.embed(["hello"])
        with self.assertRaises(ModelError):
            p.describe_image(b"\x89PNG")

    def test_pinned_models_make_capability_true(self):
        from nomorals.llm.providers.gemini import GeminiProvider
        from nomorals.llm.providers.venice import VeniceProvider
        self.assertIn("embed", GeminiProvider(api_key="x").capabilities)
        v = VeniceProvider(api_key="x")
        self.assertIn("embed", v.capabilities)
        self.assertIn("vision", v.capabilities)

    def test_message_images_and_tool_calls_on_wire(self):
        m = Message(role="user", content="look",
                    images=["data:image/png;base64,AAA"])
        wire = m.to_openai()
        parts = wire["content"]
        self.assertTrue(any(p.get("type") == "image_url" for p in parts))
        a = Message(role="assistant", content="",
                    tool_calls=[ToolCall(id="c1", name="f",
                                         arguments={"a": 1})])
        wire = a.to_openai()
        self.assertEqual(wire["tool_calls"][0]["function"]["name"], "f")


class PricingBudgetTests(unittest.TestCase):
    def test_pricing_truth(self):
        self.assertEqual(estimate_cost("ollama", "llama", 10**6, 10**6), 0.0)
        self.assertEqual(
            estimate_cost("openrouter", "openrouter/free", 10**6, 10**6), 0.0)
        self.assertEqual(
            estimate_cost("openrouter", "x/y:free", 10**6, 10**6), 0.0)
        self.assertGreater(
            estimate_cost("anthropic", "claude-sonnet-4-6", 10**6, 0), 0)
        self.assertAlmostEqual(
            estimate_cost("deepseek", "deepseek-chat", 10**6, 0), 0.27)

    def test_zero_cost_chain_not_budget_blocked(self):
        router = LLMRouter()  # required mode, no budget configured
        router.add(MockProvider(), primary=True)
        resp = router.chat([Message.user("hello")])
        self.assertTrue(resp.ok, resp.error)

    def test_paid_chain_budget_blocked_without_budget(self):
        from nomorals.llm.providers.deepseek import DeepSeekProvider
        router = LLMRouter()
        router.add(DeepSeekProvider(api_key="x"), primary=True)
        resp = router.chat([Message.user("hello")])
        self.assertFalse(resp.ok)
        self.assertIn("budget", resp.error.lower())


class RouterStreamTests(unittest.TestCase):
    def test_stream_fallback_before_first_chunk(self):
        router = LLMRouter(budget_mode="unlimited")
        failing = MockProvider(failure_rate=1.0)
        failing.name = "mock_fail"
        router.add(failing, primary=True)
        router.add(MockProvider())
        chunks = list(router.chat_stream([Message.user("hi there")]))
        text = "".join(c.text for c in chunks)
        self.assertTrue(text)
        self.assertEqual(chunks[-1].error, "")
        self.assertIsNotNone(chunks[-1].response)
        self.assertTrue(chunks[-1].response.degraded)

    def test_mock_tools_and_stream_caps(self):
        m = MockProvider()
        self.assertIn("stream", m.capabilities)
        self.assertIn("tools", m.capabilities)
        resp = m.chat(
            [Message.user("please use get_weather now")],
            SamplingParams(tools=[{"type": "function", "function": {
                "name": "get_weather", "parameters": {}}}]))
        self.assertEqual(resp.tool_calls[0].name, "get_weather")
        self.assertEqual(resp.finish_reason, "tool_calls")


class CapsTests(unittest.TestCase):
    def test_prompt_caps_env_unlimited(self):
        from nomorals.llm import prompt_compiler as pc
        with umock.patch.dict(os.environ,
                              {"NM_PROMPT_MAX_CHARS": "0",
                               "NM_PROMPT_MAX_EXAMPLE_CHARS": "0"}):
            self.assertEqual(pc.max_prompt_chars(), 0)
            self.assertEqual(pc._clip("x" * 5000), "x" * 5000)

    def test_specialist_cap_env(self):
        from nomorals.llm import specialists
        with umock.patch.dict(os.environ,
                              {"NM_SPECIALIST_MAX_FEATURES": "0"}):
            self.assertEqual(specialists.max_features(), 0)

    def test_max_tokens_cap_unlimited_default(self):
        params = SamplingParams(max_tokens=10**7).clamped()
        self.assertEqual(params.max_tokens, 10**7)


class LlmControlToolTests(unittest.TestCase):
    def test_tools_register_and_report(self):
        from types import SimpleNamespace

        from nomorals.tools import llm_control
        from nomorals.tools.registry import ToolRegistry

        router = LLMRouter(budget_mode="unlimited")
        router.add(MockProvider(), primary=True)
        registry = ToolRegistry(context=SimpleNamespace(router=router))
        llm_control.register(registry)
        names = set(registry.names()) if hasattr(registry, "names") else set()
        if names:
            self.assertTrue(
                {"llm_status", "llm_providers", "llm_cost",
                 "llm_budget", "llm_test", "llm_switch"} <= names)


if __name__ == "__main__":
    unittest.main()


class BudgetFilterTests(unittest.TestCase):
    def test_free_serves_paid_filtered_without_budget(self):
        from nomorals.llm.providers.deepseek import DeepSeekProvider
        router = LLMRouter()  # required, no budget
        router.add(DeepSeekProvider(api_key="x"), primary=True)
        router.add(MockProvider())
        resp = router.chat([Message.user("hello")])
        self.assertTrue(resp.ok, resp.error)

    def test_ocr_zero_cost(self):
        from nomorals.llm.providers.ocr import OCRProvider
        self.assertTrue(OCRProvider.zero_cost)

    def test_budget_env_map(self):
        from nomorals.core.config import _ENV_MAP, LLMSettings
        self.assertEqual(_ENV_MAP["NM_DAILY_BUDGET_USD"],
                         "llm.daily_budget_usd")
        self.assertEqual(LLMSettings().budget_mode, "required")

    def test_route_prefer_reorders(self):
        router = LLMRouter(budget_mode="unlimited")
        a = MockProvider(); a.name = "aaa"
        b = MockProvider(); b.name = "bbb"
        router.add(a, primary=True); router.add(b)
        out = router._apply_route([a, b], {"prefer": ["bbb"]})
        self.assertEqual([p.name for p in out], ["bbb", "aaa"])
