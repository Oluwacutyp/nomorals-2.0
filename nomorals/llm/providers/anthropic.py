"""Anthropic provider — native Messages API.

Anthropic has no OpenAI-compatible chat endpoint, so this is a native
implementation of the Messages API
(https://docs.anthropic.com/en/api/messages):

* ``POST https://api.anthropic.com/v1/messages`` with headers
  ``x-api-key``, ``anthropic-version: 2023-06-01``,
  ``anthropic-dangerous-direct-browser-access`` unset (server-side use).
* Body: ``{"model", "max_tokens", "system"?, "messages": [{role, content}]}``.
  ``system`` is a top-level parameter, not a message.
* Response: ``{"content": [{"type": "text", "text": ...}], "usage":
  {"input_tokens", "output_tokens"}, "stop_reason", "model"}``.
* Vision: content blocks ``{"type": "image", "source": {"type":
  "base64", "media_type", "data"}}`` built from ``Message.images``
  (base64 data URIs or raw base64).

Roles map 1:1 except ``tool`` messages, which are folded into the
preceding user turn as text (Devon's tool protocol lives above the
provider layer; the wire format stays honest text).

Sampling: ``temperature`` and ``top_p`` pass through; ``max_tokens`` is
required by the API and defaults to 4096 (clamped from SamplingParams).
"""

from __future__ import annotations

import base64
import os
import time
from typing import Any, Iterator, Sequence

from ...core.errors import ModelError, ProviderError, classify
from ...core.http import HttpClient
from ...core.retry import BackoffPolicy, retry_call
from ..base import (
    LLMProvider,
    LLMResponse,
    Message,
    SamplingParams,
    StreamChunk,
    ToolCall,
    Usage,
    short_error,
    validate_messages,
)
from ..failures import FailureClass, classify_failure
from ..streaming import parse_anthropic_sse, post_stream_lines

__all__ = ["ANTHROPIC_API_URL", "ANTHROPIC_VERSION", "AnthropicProvider"]

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

#: Current Claude model ids (verified against Anthropic's model docs,
#: Oct 2026). Unknown ids are passed through untouched — the API is the
#: authority on what exists.
KNOWN_MODELS = (
    "claude-opus-4-6",
    "claude-sonnet-4-6",
    "claude-haiku-4-5",
)


class AnthropicProvider(LLMProvider):
    """Claude models over the native Anthropic Messages API."""

    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str = "",
        model: str = "claude-sonnet-4-6",
        timeout: float = 120.0,
        max_retries: int = 3,
        extra_headers: dict[str, str] | None = None,
        base_url: str = "",
        fallback_models: Sequence[str] | None = None,
    ) -> None:
        super().__init__(timeout=timeout, max_retries=max_retries)
        key = (
            api_key
            or os.environ.get("ANTHROPIC_API_KEY", "")
            or os.environ.get("NM_ANTHROPIC_API_KEY", "")
        )
        if not key:
            raise ProviderError(
                "anthropic: no API key — set ANTHROPIC_API_KEY "
                "(console.anthropic.com → API keys)"
            )
        self.api_key = key
        self.model = model
        self.base_url = (base_url or os.environ.get(
            "NM_ANTHROPIC_BASE_URL", "")).rstrip("/")
        self._explicit_fallbacks = (
            list(fallback_models) if fallback_models is not None else None)
        headers = {
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            **(extra_headers or {}),
        }
        self.http = HttpClient(timeout=timeout, headers=headers)
        self._policy = BackoffPolicy(max_attempts=max(1, max_retries), cap=30.0)

    @property
    def model_id(self) -> str:
        return self.model

    @property
    def capabilities(self) -> set[str]:
        return {"chat", "complete", "vision", "stream", "tools"}

    @property
    def _url(self) -> str:
        return f"{self.base_url}/v1/messages" if self.base_url else ANTHROPIC_API_URL

    def _fallback_models(self) -> list[str]:
        if self._explicit_fallbacks is not None:
            return list(self._explicit_fallbacks)
        return [m for m in KNOWN_MODELS if m != self.model]

    def _model_chain(self) -> list[str]:
        chain = [self.model]
        for m in self._fallback_models():
            if m and m not in chain:
                chain.append(m)
        return chain

    def health(self) -> bool:
        # The Messages API has no cheap unauthenticated probe; a minimal
        # max_tokens call is the honest liveness check.
        try:
            resp = self.chat(
                [Message.user("ping")],
                SamplingParams(max_tokens=1, temperature=0.0),
            )
            return not resp.error
        except Exception:  # noqa: BLE001 - liveness probe
            return False

    # ── wire format ──────────────────────────────────────────────

    @staticmethod
    def _image_block(image: str) -> dict[str, Any]:
        """A base64 data URI (or raw base64) → Anthropic image block."""
        text = (image or "").strip()
        media_type = "image/jpeg"
        data = text
        if text.startswith("data:"):
            header, _, data = text.partition(",")
            mime = header[5:].split(";")[0].strip()
            if mime:
                media_type = mime
        else:
            # Raw base64 — sniff the container from magic bytes.
            try:
                raw = base64.b64decode(text[:32])
            except Exception:  # noqa: BLE001 - fall back to jpeg
                raw = b""
            if raw.startswith(b"\x89PNG"):
                media_type = "image/png"
            elif raw.startswith(b"GIF8"):
                media_type = "image/gif"
            elif raw.startswith(b"RIFF") and b"WEBP" in raw[:16]:
                media_type = "image/webp"
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": media_type,
                       "data": data},
        }

    def _to_anthropic_messages(
        self, messages: Sequence[Message]
    ) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        turns: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
                continue
            role = "assistant" if m.role == "assistant" else "user"
            blocks: list[dict[str, Any]] = []
            if m.role == "tool" and m.tool_call_id:
                blocks.append({"type": "tool_result",
                               "tool_use_id": m.tool_call_id,
                               "content": m.content})
            elif m.content:
                blocks.append({"type": "text", "text": m.content})
            for tc in m.tool_calls or []:
                blocks.append({"type": "tool_use", "id": tc.id or tc.name,
                               "name": tc.name, "input": tc.arguments})
            for image in m.images or []:
                blocks.append(self._image_block(image))
            if not blocks:
                continue
            # Anthropic alternates user/assistant; merge same-role runs.
            if turns and turns[-1]["role"] == role:
                turns[-1]["content"].extend(blocks)
            else:
                turns.append({"role": role, "content": blocks})
        if not turns:
            raise ModelError("anthropic: no user/assistant turns to send")
        # The API requires the first turn to be from the user.
        if turns[0]["role"] != "user":
            turns.insert(0, {"role": "user",
                             "content": [{"type": "text",
                                          "text": "(begin)"}]})
        return ("\n\n".join(system_parts), turns)

    # ── core API ─────────────────────────────────────────────────

    def chat(
        self,
        messages: Sequence[Message],
        params: SamplingParams | None = None,
        **kw: Any,
    ) -> LLMResponse:
        started = time.perf_counter()
        messages = validate_messages(messages, who="anthropic.chat")
        sampling = (params or SamplingParams()).clamped()
        # A per-call timeout (router verify) bounds the HTTP call —
        # never a wire field in the payload.
        req_timeout = kw.pop("timeout", None)
        system, turns = self._to_anthropic_messages(messages)

        def _payload(model_id: str) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "model": model_id,
                "max_tokens": max(1, int(getattr(sampling, "max_tokens", 0)
                                         or 4096)),
                "messages": turns,
                **kw,
            }
            if system:
                payload["system"] = system
            # Anthropic rejects temperature+top_p together on newer
            # models; temperature wins when both are set.
            if sampling.temperature is not None:
                payload["temperature"] = sampling.temperature
            elif getattr(sampling, "top_p", None) is not None:
                payload["top_p"] = sampling.top_p
            if sampling.stop:
                payload["stop_sequences"] = list(sampling.stop)
            if sampling.tools:
                payload["tools"] = [
                    {"name": (t.get("function") or t).get("name", ""),
                     "description": (t.get("function") or t).get(
                         "description", ""),
                     "input_schema": (t.get("function") or t).get(
                         "parameters") or {"type": "object"}}
                    for t in sampling.tools]
                choice = sampling.tool_choice
                if choice == "required":
                    payload["tool_choice"] = {"type": "any"}
                elif isinstance(choice, dict):
                    name = (choice.get("function") or {}).get("name", "")
                    if name:
                        payload["tool_choice"] = {"type": "tool", "name": name}
            return payload

        attempts: list[tuple[str, str]] = []
        last_error = ""
        for model_id in self._model_chain():
            try:
                raw = retry_call(
                    lambda mid=model_id: self.http.post_json(
                        self._url, _payload(mid),
                        **({"timeout": req_timeout}
                           if req_timeout is not None else {})),
                    policy=self._policy,
                    retryable=lambda exc: classify_failure(
                        str(exc), exc).failure_class in (
                        FailureClass.NETWORK, FailureClass.TIMEOUT,
                        FailureClass.SERVER),
                )
            except Exception as exc:  # noqa: BLE001
                attempts.append((model_id, short_error(exc)))
                info = classify_failure(str(exc), exc)
                last_error = f"{classify(exc).code}: {short_error(exc)}"
                if info.failure_class in (
                        FailureClass.RATE_LIMITED, FailureClass.CONFIG):
                    continue  # model-scoped: walk the roster
                break
            data = raw.json()
            if not isinstance(data, dict):
                return self._record(
                    LLMResponse(text="", model=model_id,
                                error="anthropic returned non-JSON",
                                raw={"body": str(data)[:500]}), started)
            if data.get("type") == "error" or "error" in data:
                err = data.get("error") or {}
                attempts.append((model_id, str(err.get("message", "?"))))
                last_error = (f"anthropic: {err.get('type', 'error')}: "
                              f"{err.get('message', '?')}")
                if err.get("type") in ("not_found_error", "rate_limit_error",
                                       "overloaded_error"):
                    continue
                break
            texts, tool_calls = [], []
            for block in data.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    texts.append(block.get("text", ""))
                elif block.get("type") == "tool_use":
                    tool_calls.append(ToolCall.from_wire({
                        "id": block.get("id", ""),
                        "function": {"name": block.get("name", ""),
                                     "arguments": block.get("input") or {}}}))
            usage = data.get("usage") or {}
            finish = data.get("stop_reason", "stop")
            return self._record(
                LLMResponse(
                    text="".join(texts),
                    model=data.get("model", model_id),
                    usage=Usage(
                        prompt_tokens=int(usage.get("input_tokens") or 0),
                        completion_tokens=int(usage.get("output_tokens") or 0),
                        total_tokens=int(usage.get("input_tokens") or 0)
                        + int(usage.get("output_tokens") or 0),
                        cached_tokens=int(
                            usage.get("cache_read_input_tokens") or 0),
                    ),
                    finish_reason="tool_calls" if finish == "tool_use" else finish,
                    raw=data,
                    tool_calls=tool_calls,
                ),
                started,
            )
        return self._record(
            LLMResponse(
                text="", model=self.model,
                error=last_error or "anthropic: all models failed",
                raw={"model_failover_attempts": [
                    {"model": m, "error": e} for m, e in attempts]},
            ),
            started,
        )

    def chat_stream(
        self, messages: Sequence[Message],
        params: SamplingParams | None = None, **kw: Any,
    ) -> Iterator[StreamChunk]:
        started = time.perf_counter()
        messages = validate_messages(messages, who="anthropic.chat_stream")
        sampling = (params or SamplingParams()).clamped()
        req_timeout = kw.pop("timeout", None)
        system, turns = self._to_anthropic_messages(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max(1, int(sampling.max_tokens or 4096)),
            "messages": turns, "stream": True, **kw,
        }
        if system:
            payload["system"] = system
        if sampling.temperature is not None:
            payload["temperature"] = sampling.temperature
        if sampling.tools:
            payload["tools"] = [
                {"name": (t.get("function") or t).get("name", ""),
                 "description": (t.get("function") or t).get("description", ""),
                 "input_schema": (t.get("function") or t).get("parameters")
                 or {"type": "object"}}
                for t in sampling.tools]
        headers = {"x-api-key": self.api_key,
                   "anthropic-version": ANTHROPIC_VERSION}
        try:
            lines = post_stream_lines(
                self._url, payload, headers=headers,
                timeout=req_timeout if req_timeout is not None else self.timeout)
            for chunk in parse_anthropic_sse(lines, model=self.model):
                if chunk.response is not None:
                    self._record(chunk.response, started)
                yield chunk
        except Exception as exc:  # noqa: BLE001
            yield StreamChunk(error=short_error(exc), provider=self.name,
                              model=self.model)

    def describe_image(
        self,
        image: bytes,
        prompt: str = "",
        params: SamplingParams | None = None,
        **kw: Any,
    ) -> LLMResponse:
        """Vision: describe raw image bytes (PNG/JPEG/GIF/WebP)."""
        # Raw base64: _image_block sniffs PNG/GIF/WebP magic bytes
        # instead of mislabeling everything image/jpeg.
        data_uri = base64.b64encode(image).decode("ascii")
        return self.chat(
            [Message.user(prompt or "Describe this image in detail.",
                          images=[data_uri])],
            params,
            **kw,
        )
