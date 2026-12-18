"""Chat must never fall back to the OCR provider (nomorals.llm.router).

Regression: with Groq + OpenRouter down, a chat request fell through to
the OCR provider and failed with "the ocr provider reads images; it does
not chat".  The router filtered embed() and describe_image() by
capability but chat()/complete() took the unfiltered chain, and OCR
advertised "vision" — so it looked like a candidate for everything.

These tests pin: chat/complete only select providers with that
capability; vision reads accept vision OR ocr (the OCR floor still
serves describe_image); an all-down chat fleet fails honestly naming
the down chat providers, never OCR.
"""

from __future__ import annotations

import unittest

from nomorals.core.errors import ProviderError
from nomorals.llm.base import LLMProvider, LLMResponse, Message
from nomorals.llm.capabilities import Capability, ModelCard
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.providers.ocr import OCRProvider
from nomorals.llm.router import LLMRouter


class _BoomChat(MockProvider):
    """A chat-capable provider whose chat() always blows up (API down)."""

    def chat(self, messages, params=None, **kw):
        raise RuntimeError(f"{self.name} probe failed: connection refused")


class _StubOCR(LLMProvider):
    """Stand-in for the real OCR provider (no tesseract binary needed)."""

    name = "ocr"

    # Slice 84: zero-cost by construction — scripted reply, no network,
    # spends nothing, exactly like the real OCRProvider it stands in for
    # (nomorals/llm/providers/ocr.py, ``zero_cost = True`` — "local
    # tesseract spends nothing") and like MockProvider. The router's
    # H-15 budget gate (budget_mode="required", the default) blocks
    # dispatches to spendable providers until a daily budget is set,
    # exempting only zero-cost chains (nomorals/llm/router.py,
    # _budget_block/_budget_filter). Without this the stub was treated
    # as spendable and describe_image came back as a typed budget error
    # with image_calls == 0 — the test_vision_still_routes_to_ocr
    # failure fixed here (same root cause as slices 82/83 stubs).
    zero_cost = True

    def __init__(self) -> None:
        super().__init__()
        self.chat_calls = 0
        self.complete_calls = 0
        self.image_calls = 0

    @property
    def capabilities(self) -> set[str]:
        return {"ocr"}

    def chat(self, messages, params=None, **kw):
        self.chat_calls += 1
        raise ProviderError("the ocr provider reads images; it does not chat")

    def complete(self, prompt, params=None, **kw):
        self.complete_calls += 1
        raise ProviderError("the ocr provider reads images; it does not chat")

    def describe_image(self, image, prompt="", params=None, **kw):
        self.image_calls += 1
        return LLMResponse(text="HELLO", model="tesseract", provider="ocr")


def _router(**kw):
    return LLMRouter(cooldown_seconds=60.0, failure_threshold=2, **kw)


class ChatCapabilityRoutingTests(unittest.TestCase):
    def test_chat_never_selects_ocr_when_chat_providers_down(self):
        r = _router()
        r.add(_BoomChat(model="gpt-oss-120b"), name="groq", primary=True)
        r.add(_BoomChat(model="qwen3-8b"), name="openrouter")
        ocr = _StubOCR()
        r.add(ocr, name="ocr")
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        # OCR was never attempted: the error must not blame it.
        self.assertEqual(ocr.chat_calls, 0)
        self.assertEqual(resp.failed_providers, ["groq", "openrouter"])
        self.assertNotIn("ocr", (resp.error or "").lower())
        self.assertNotIn("ocr", (resp.fallback_note or "").lower())
        self.assertNotIn("does not chat", resp.error or "")

    def test_chat_with_only_ocr_returns_typed_no_chat_provider_error(self):
        """No chat-capable provider -> clean typed error, no raise.

        Slice 84: this test was written (e6a9545) against a router that
        raised ModelError from _dispatch when no provider could do the
        job. The H-15 redesign (merge 957615f) deliberately replaced
        that raise with a typed error response — "routing failures are
        typed errors, never raises" (nomorals/llm/router.py, _dispatch,
        router.py:1858) — so the raise expectation is stale, not the
        acceptance. The substance is unchanged and still asserted here
        with equal strength: not ok, a clean domain error naming chat
        and the registered provider (ocr(ocr)), typed "config", no
        traceback leak, and OCR never attempted. Restoring the raise
        would contradict the deliberate H-15 design and the no-raise
        empty-router guarantee, so the test tracks the current
        contract instead (same fix slice 82 applied to the vision
        sibling in tests/test_vision.py).
        """
        r = _router()
        ocr = _StubOCR()
        r.add(ocr, name="ocr")
        resp = r.chat([Message.user("hi")])
        self.assertFalse(resp.ok)
        self.assertIn("no registered provider supports chat", resp.error or "")
        self.assertIn("ocr(ocr)", resp.error or "")
        self.assertEqual(resp.failure_class, "config")
        self.assertNotIn("Traceback", resp.error or "")
        self.assertEqual(ocr.chat_calls, 0)

    def test_complete_with_only_ocr_returns_typed_no_complete_provider_error(self):
        """No complete-capable provider -> clean typed error, no raise.

        Slice 84: same H-15 story as the chat sibling above (e6a9545
        expected a ModelError raise; merge 957615f replaced it with a
        typed error response, router.py:1858). Asserted with equal
        strength: not ok, error names complete and the registered
        provider, typed "config", no traceback leak, and OCR never
        attempted.
        """
        r = _router()
        ocr = _StubOCR()
        r.add(ocr, name="ocr")
        resp = r.complete("hi")
        self.assertFalse(resp.ok)
        self.assertIn("no registered provider supports complete", resp.error or "")
        self.assertIn("ocr(ocr)", resp.error or "")
        self.assertEqual(resp.failure_class, "config")
        self.assertNotIn("Traceback", resp.error or "")
        self.assertEqual(r.get("ocr").complete_calls, 0)

    def test_cooling_down_chat_error_names_down_providers(self):
        r = _router()
        r.add(_BoomChat(model="gpt-oss-120b"), name="groq", primary=True)
        r.add(_BoomChat(model="qwen3-8b"), name="openrouter")
        r.add(_StubOCR(), name="ocr")
        r.chat([Message.user("hi")])  # failure 1 each
        r.chat([Message.user("hi")])  # failure 2 each -> cooling down
        resp = r.chat([Message.user("hi")])  # nothing attempted
        self.assertFalse(resp.ok)
        self.assertIn("no chat provider available", resp.error or "")
        self.assertIn("groq (cooling down)", resp.error or "")
        self.assertIn("openrouter (cooling down)", resp.error or "")
        self.assertIn("cooling down", resp.error or "")
        self.assertNotIn("ocr", (resp.error or "").lower())
        self.assertEqual(r.get("ocr").chat_calls, 0)

    def test_vision_still_routes_to_ocr(self):
        r = _router()
        ocr = _StubOCR()
        r.add(ocr, name="ocr")
        resp = r.describe_image(b"\x89PNG fake bytes", "what does it say?")
        self.assertTrue(resp.ok)
        self.assertEqual(resp.text, "HELLO")
        self.assertEqual(ocr.image_calls, 1)

    def test_real_ocr_provider_advertises_ocr_only(self):
        self.assertEqual(OCRProvider().capabilities, {"ocr"})

    def test_broker_card_for_ocr_is_ocr_not_vision(self):
        card = ModelCard.from_provider(OCRProvider())
        self.assertEqual(card.capabilities, {Capability.OCR})


if __name__ == "__main__":
    unittest.main()
