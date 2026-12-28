"""Groq + Gemini as model classes: env names, discovery, ladder, honesty.

HTTP is mocked — no network, no real keys (fake strings only).
Covers: GOOGLE_API_KEY alias, no-key fail-closed (chat/health/catalog
raise naming the env var, zero HTTP), dynamic catalog discovery with
class metadata (chat/planning/fast/long-context), offline model cards,
registry env_keys, and the defaults ladder seeing GOOGLE_API_KEY alone.
"""

from __future__ import annotations

import os
import unittest
from typing import Any
from unittest import mock

from nomorals.core.errors import ProviderError
from nomorals.llm.base import Message
from nomorals.llm.providers.gemini import GeminiProvider
from nomorals.llm.providers.groq import GroqProvider
from nomorals.llm.providers.registry import get_provider_spec

_CLEAR = {"GROQ_API_KEY": "", "NM_GROQ_API_KEY": "",
          "GEMINI_API_KEY": "", "NM_GEMINI_API_KEY": "",
          "GOOGLE_API_KEY": "", "NM_GOOGLE_API_KEY": ""}


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload
        self.ok = True
        self.status_code = 200

    def json(self) -> Any:
        return self._payload


class FakeHttp:
    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.gets: list[str] = []
        self.posts: list[str] = []

    def get(self, url: str, **kw: Any) -> FakeResponse:
        self.gets.append(url)
        return FakeResponse(self.payload)

    def post_json(self, url: str, payload: Any, **kw: Any) -> FakeResponse:
        self.posts.append(url)
        return FakeResponse(self.payload)


def _env(**kw: str):
    env = dict(_CLEAR)
    env.update(kw)
    return mock.patch.dict(os.environ, env)


class EnvKeyTest(unittest.TestCase):
    def test_google_api_key_alias(self):
        with _env(GOOGLE_API_KEY="fake-google"):
            self.assertEqual(GeminiProvider().api_key, "fake-google")
        with _env(GEMINI_API_KEY="fake-gemini",
                  GOOGLE_API_KEY="fake-google"):
            self.assertEqual(GeminiProvider().api_key, "fake-gemini")

    def test_registry_env_keys_name_both(self):
        spec = get_provider_spec("gemini")
        self.assertIn("GEMINI_API_KEY", spec.auth.env_keys)
        self.assertIn("GOOGLE_API_KEY", spec.auth.env_keys)
        self.assertIn("GROQ_API_KEY",
                      get_provider_spec("groq").auth.env_keys)


class NoKeyHonestyTest(unittest.TestCase):
    def test_groq_no_key_no_http(self):
        with _env():
            p = GroqProvider()
            p.http = FakeHttp({})
            self.assertFalse(p.available)
            self.assertIn("GROQ_API_KEY", p.unavailable_reason())
            ok, why = p.health_detail()
            self.assertFalse(ok)
            self.assertIn("GROQ_API_KEY", why)
            with self.assertRaises(ProviderError) as ctx:
                p.chat([Message.user("hi")])
            self.assertIn("GROQ_API_KEY", str(ctx.exception))
            with self.assertRaises(ProviderError):
                p.catalog()
            self.assertEqual(p.http.gets, [])
            self.assertEqual(p.http.posts, [])

    def test_gemini_no_key_no_http(self):
        with _env():
            p = GeminiProvider()
            p.http = FakeHttp({})
            self.assertFalse(p.available)
            self.assertIn("GEMINI_API_KEY", p.unavailable_reason())
            self.assertIn("GOOGLE_API_KEY", p.unavailable_reason())
            with self.assertRaises(ProviderError) as ctx:
                p.chat([Message.user("hi")])
            self.assertIn("GOOGLE_API_KEY", str(ctx.exception))
            self.assertEqual(p.http.posts, [])


class DiscoveryTest(unittest.TestCase):
    def test_groq_catalog_dynamic_with_classes(self):
        payload = {"data": [
            {"id": "openai/gpt-oss-120b", "owned_by": "OpenAI"},
            {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI"},
            {"id": "whisper-large-v3", "owned_by": "OpenAI"},
            {"id": "brand/new-model-9b", "owned_by": "Brand"},
        ]}
        with _env(GROQ_API_KEY="fake"):
            p = GroqProvider()
            p.http = FakeHttp(payload)
            cards = {c["id"]: c for c in p.catalog()}
        self.assertEqual(p.http.gets,
                         ["https://api.groq.com/openai/v1/models"])
        self.assertIn("planning", cards["openai/gpt-oss-120b"]["classes"])
        self.assertIn("chat", cards["openai/gpt-oss-120b"]["classes"])
        self.assertIn("fast", cards["openai/gpt-oss-20b"]["classes"])
        self.assertNotIn("chat", cards["whisper-large-v3"]["classes"])
        # Unknown live ids still surface (dynamic, not a closed list).
        self.assertIn("brand/new-model-9b", cards)
        self.assertTrue(p.available)

    def test_gemini_catalog_dynamic_with_classes(self):
        payload = {"data": [
            {"id": "models/gemini-2.5-pro"},
            {"id": "models/gemini-2.5-flash"},
            {"id": "models/gemini-embedding-001"},
        ]}
        with _env(GOOGLE_API_KEY="fake"):
            p = GeminiProvider()
            p.http = FakeHttp(payload)
            cards = {c["id"]: c for c in p.catalog()}
        pro = cards["models/gemini-2.5-pro"]
        self.assertIn("planning", pro["classes"])
        self.assertIn("long-context", pro["classes"])
        self.assertGreaterEqual(pro["context"], 1_000_000)
        flash = cards["models/gemini-2.5-flash"]
        self.assertIn("fast", flash["classes"])
        self.assertIn("long-context", flash["classes"])
        self.assertNotIn("chat",
                         cards["models/gemini-embedding-001"]["classes"])

    def test_offline_model_cards_carry_classes(self):
        with _env():
            groq = {c["id"]: c for c in GroqProvider().model_cards()}
            gem = {c["id"]: c for c in GeminiProvider().model_cards()}
        self.assertIn("planning", groq["openai/gpt-oss-120b"]["classes"])
        self.assertIn("fast", groq["openai/gpt-oss-20b"]["classes"])
        self.assertFalse(groq["openai/gpt-oss-120b"]["available"])
        self.assertIn("long-context", gem["gemini-2.5-flash"]["classes"])
        self.assertIn("planning", gem["gemini-2.5-pro"]["classes"])


class LadderTest(unittest.TestCase):
    def test_google_key_alone_enters_defaults_ladder(self):
        from nomorals.llm.defaults import specs_from_env
        with mock.patch.dict(os.environ, {"GOOGLE_API_KEY": "fake"},
                             clear=True):
            names = [s.name for s in specs_from_env()]
        self.assertIn("gemini", names)
        self.assertNotIn("groq", names)

    def test_broker_card_tags(self):
        from nomorals.llm.defaults import CARD_HINTS
        self.assertIn("fast", CARD_HINTS["groq"].get("tags", ()))
        self.assertIn("long-context", CARD_HINTS["gemini"].get("tags", ()))
        self.assertIn("planning", CARD_HINTS["gemini"].get("tags", ()))


if __name__ == "__main__":
    unittest.main()
