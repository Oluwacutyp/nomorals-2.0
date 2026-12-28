"""Gemini provider — Google's OpenAI-compatible endpoint.

Google documents OpenAI compatibility for the Gemini Developer API
(https://ai.google.dev/gemini-api/docs/openai): the base URL
``https://generativelanguage.googleapis.com/v1beta/openai/`` serves the
standard ``/v1/chat/completions`` shape with a normal ``Bearer
<API-key>`` header. This subclasses :class:`OpenAICompatProvider` and
only pins the Gemini-specific parts: base URL, ``GEMINI_API_KEY`` /
``GOOGLE_API_KEY`` env
default, and capability set.

The same key also drives the ``google_flow`` connector (Veo video) —
one Google AI Studio key, two surfaces.
"""

from __future__ import annotations

import os
from typing import Any

from .openai_compat import OpenAICompatProvider

__all__ = ["GEMINI_BASE_URL", "GEMINI_KEY_ENV_NAMES", "GEMINI_MODELS", "GeminiProvider"]


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

GEMINI_MODELS: tuple[dict[str, Any], ...] = (
    {"id": "gemini-2.5-flash", "context": 1048576,
     "classes": ("chat", "fast", "long-context", "vision"),
     "notes": "fast + cheap; strong default"},
    {"id": "gemini-2.5-pro", "context": 1048576,
     "classes": ("chat", "planning", "long-context", "vision"),
     "notes": "strongest reasoning"},
    {"id": "gemini-2.0-flash", "context": 1048576,
     "classes": ("chat", "fast", "long-context", "vision"),
     "notes": "previous-gen fast fallback"},
)

#: Env var NAMES the key resolves from, in order (never values).
#: GOOGLE_API_KEY is Google's own name for the same AI Studio key.
GEMINI_KEY_ENV_NAMES = (
    "GEMINI_API_KEY", "GOOGLE_API_KEY",
    "NM_GEMINI_API_KEY", "NM_GOOGLE_API_KEY",
)


class GeminiProvider(OpenAICompatProvider):
    """Gemini models over Google's OpenAI-compatible endpoint."""

    name = "gemini"
    declared_capabilities = frozenset(
        {"chat", "complete", "stream", "tools", "vision"})
    key_env_names = GEMINI_KEY_ENV_NAMES
    requires_api_key = True
    roster_table = GEMINI_MODELS

    def __init__(
        self,
        *,
        base_url: str = GEMINI_BASE_URL,
        api_key: str = "",
        model: str = "gemini-2.5-flash",
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ) -> None:
        from ..provider_keys import resolve_provider_key

        key = resolve_provider_key(
            "gemini", settings_key=api_key).value
        # Embeddings need a dedicated model id on Google's endpoint;
        # walking chat models to /embeddings always failed.
        kwargs.setdefault(
            "embed_model",
            os.environ.get("NM_GEMINI_EMBED_MODEL", "gemini-embedding-001"))
        super().__init__(
            base_url=base_url or GEMINI_BASE_URL,
            api_key=key,
            model=model,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )

    def _fallback_models(self) -> list[str]:
        return [m["id"] for m in GEMINI_MODELS]

    # "embed" is added by the base class from the pinned embed_model.
