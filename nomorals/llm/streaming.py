"""Wire streaming for LLM providers — SSE + NDJSON over urllib.

The provider layer was blocking request/response only. This module is
the transport + parsers every streaming provider shares:

* :func:`post_stream_lines` — POST JSON, yield decoded lines as they
  arrive (urllib, same TLS/proxy posture as ``core.http`` where
  practical; errors raise the same typed ``http_error``).
* :func:`parse_openai_sse` — OpenAI/Groq/OpenRouter/DeepSeek/Gemini/
  Venice/llama.cpp ``data:`` chunks, incl. tool_call deltas and the
  ``stream_options.include_usage`` final usage chunk.
* :func:`parse_anthropic_sse` — Messages API named events
  (``message_start``/``content_block_delta`` text + input_json /
  ``message_delta`` stop+usage / ``message_stop``).
* :func:`parse_ollama_ndjson` — native Ollama newline JSON.

Parsers are pure line-iterable -> StreamChunk generators so they are
unit-testable against recorded wire shapes with no network. Each
yields text/reasoning deltas as they come and exactly one final chunk
carrying the assembled :class:`LLMResponse`.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Iterable, Iterator, Mapping

from ..core.errors import ProviderError
from ..core.http import http_error, tls_cafile
from .base import LLMResponse, StreamChunk, ToolCall, Usage, split_reasoning

__all__ = [
    "parse_anthropic_sse",
    "parse_ollama_ndjson",
    "parse_openai_sse",
    "post_stream_lines",
]


def post_stream_lines(
    url: str,
    payload: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float = 120.0,
) -> Iterator[str]:
    """POST ``payload`` as JSON and yield response lines incrementally.

    Raises the typed ``core.http.http_error`` on a non-2xx status
    (body read for the snippet, same as the blocking client) and
    ``ProviderError`` on transport failure, so callers classify stream
    failures exactly like blocking ones.
    """
    body = json.dumps(dict(payload)).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "text/event-stream, application/x-ndjson")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    context = None
    cafile = tls_cafile()
    if cafile:
        import ssl

        context = ssl.create_default_context(cafile=cafile)
    try:
        response = urllib.request.urlopen(request, timeout=timeout, context=context)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - snippet is best-effort
            detail = ""
        raise http_error(exc.code, detail, url,
                         headers=dict(exc.headers or {})) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"stream transport failed: {exc}") from exc
    with response:
        for raw in response:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


def _usage_from(raw: Any) -> Usage:
    data = raw if isinstance(raw, dict) else {}
    details = data.get("prompt_tokens_details") or {}
    completion_details = data.get("completion_tokens_details") or {}
    prompt = int(data.get("prompt_tokens") or data.get("input_tokens") or 0)
    completion = int(
        data.get("completion_tokens") or data.get("output_tokens") or 0)
    return Usage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=int(data.get("total_tokens") or 0) or prompt + completion,
        cached_tokens=int(
            data.get("cache_read_input_tokens")
            or (details.get("cached_tokens") if isinstance(details, dict) else 0)
            or 0),
        reasoning_tokens=int(
            (completion_details.get("reasoning_tokens")
             if isinstance(completion_details, dict) else 0) or 0),
    )


def parse_openai_sse(
    lines: Iterable[str], *, provider: str = "", model: str = "",
) -> Iterator[StreamChunk]:
    """Assemble an OpenAI-shaped SSE stream into StreamChunks."""
    started = time.perf_counter()
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_buf: dict[int, dict[str, str]] = {}
    usage = Usage()
    finish = ""
    served_model = model
    for line in lines:
        line = line.strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
        if line == "[DONE]":
            break
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("error"):
            err = event["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            yield StreamChunk(error=str(message or "stream error"),
                              provider=provider, model=served_model)
            return
        served_model = str(event.get("model") or served_model)
        if event.get("usage"):
            usage = _usage_from(event["usage"])
        for choice in event.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta") or choice.get("message") or {}
            if choice.get("finish_reason"):
                finish = str(choice["finish_reason"])
            content = delta.get("content")
            if isinstance(content, str) and content:
                text_parts.append(content)
                yield StreamChunk(text=content, provider=provider,
                                  model=served_model)
            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                reasoning_parts.append(reasoning)
                yield StreamChunk(reasoning=reasoning, provider=provider,
                                  model=served_model)
            for tc in delta.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                index = int(tc.get("index") or 0)
                slot = tool_buf.setdefault(
                    index, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = str(tc["id"])
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += str(fn["name"])
                if fn.get("arguments"):
                    slot["arguments"] += str(fn["arguments"])
    answer, inline_reasoning = split_reasoning("".join(text_parts))
    if inline_reasoning:
        reasoning_parts.append(inline_reasoning)
    tool_calls = [
        ToolCall.from_wire({"id": slot["id"], "function": {
            "name": slot["name"], "arguments": slot["arguments"]}})
        for _index, slot in sorted(tool_buf.items()) if slot["name"]
    ]
    if tool_calls and not finish:
        finish = "tool_calls"
    response = LLMResponse(
        text=answer, model=served_model, provider=provider, usage=usage,
        finish_reason=finish or "stop", tool_calls=tool_calls,
        latency_ms=(time.perf_counter() - started) * 1000,
        raw={"reasoning": "\n".join(reasoning_parts)} if reasoning_parts else {},
    )
    yield StreamChunk(finish_reason=response.finish_reason, response=response,
                      tool_calls=tool_calls, provider=provider,
                      model=served_model)


def parse_anthropic_sse(
    lines: Iterable[str], *, provider: str = "anthropic", model: str = "",
) -> Iterator[StreamChunk]:
    """Assemble an Anthropic Messages SSE stream into StreamChunks."""
    started = time.perf_counter()
    text_parts: list[str] = []
    tool_buf: dict[int, dict[str, str]] = {}
    usage = Usage()
    finish = ""
    served_model = model
    for line in lines:
        line = line.strip()
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "error":
            err = event.get("error") or {}
            yield StreamChunk(
                error=str(err.get("message") or "stream error"),
                provider=provider, model=served_model)
            return
        if kind == "message_start":
            message = event.get("message") or {}
            served_model = str(message.get("model") or served_model)
            if message.get("usage"):
                usage = _usage_from(message["usage"])
        elif kind == "content_block_start":
            block = event.get("content_block") or {}
            if block.get("type") == "tool_use":
                tool_buf[int(event.get("index") or 0)] = {
                    "id": str(block.get("id") or ""),
                    "name": str(block.get("name") or ""),
                    "arguments": "",
                }
            elif block.get("type") == "text" and block.get("text"):
                text_parts.append(str(block["text"]))
                yield StreamChunk(text=str(block["text"]), provider=provider,
                                  model=served_model)
        elif kind == "content_block_delta":
            delta = event.get("delta") or {}
            dtype = delta.get("type")
            if dtype == "text_delta" and delta.get("text"):
                text_parts.append(str(delta["text"]))
                yield StreamChunk(text=str(delta["text"]), provider=provider,
                                  model=served_model)
            elif dtype == "thinking_delta" and delta.get("thinking"):
                yield StreamChunk(reasoning=str(delta["thinking"]),
                                  provider=provider, model=served_model)
            elif dtype == "input_json_delta":
                slot = tool_buf.setdefault(
                    int(event.get("index") or 0),
                    {"id": "", "name": "", "arguments": ""})
                slot["arguments"] += str(delta.get("partial_json") or "")
        elif kind == "message_delta":
            delta = event.get("delta") or {}
            if delta.get("stop_reason"):
                finish = str(delta["stop_reason"])
            if event.get("usage"):
                merged = _usage_from(event["usage"])
                usage.completion_tokens = (
                    merged.completion_tokens or usage.completion_tokens)
                usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
    tool_calls = [
        ToolCall.from_wire({"id": slot["id"], "function": {
            "name": slot["name"], "arguments": slot["arguments"]}})
        for _index, slot in sorted(tool_buf.items()) if slot["name"]
    ]
    if finish == "tool_use":
        finish = "tool_calls"
    response = LLMResponse(
        text="".join(text_parts).strip(), model=served_model,
        provider=provider, usage=usage, finish_reason=finish or "stop",
        tool_calls=tool_calls,
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    yield StreamChunk(finish_reason=response.finish_reason, response=response,
                      tool_calls=tool_calls, provider=provider,
                      model=served_model)


def parse_ollama_ndjson(
    lines: Iterable[str], *, provider: str = "ollama", model: str = "",
) -> Iterator[StreamChunk]:
    """Assemble a native Ollama NDJSON chat stream into StreamChunks."""
    started = time.perf_counter()
    text_parts: list[str] = []
    tool_calls: list[ToolCall] = []
    usage = Usage()
    finish = ""
    served_model = model
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("error"):
            yield StreamChunk(error=str(event["error"]), provider=provider,
                              model=served_model)
            return
        served_model = str(event.get("model") or served_model)
        message = event.get("message") or {}
        content = message.get("content") or event.get("response") or ""
        if content:
            text_parts.append(str(content))
            yield StreamChunk(text=str(content), provider=provider,
                              model=served_model)
        thinking = message.get("thinking")
        if thinking:
            yield StreamChunk(reasoning=str(thinking), provider=provider,
                              model=served_model)
        for tc in message.get("tool_calls") or []:
            tool_calls.append(ToolCall.from_wire(tc))
        if event.get("done"):
            finish = str(event.get("done_reason") or "stop")
            usage = Usage(
                prompt_tokens=int(event.get("prompt_eval_count") or 0),
                completion_tokens=int(event.get("eval_count") or 0),
            )
            usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
    answer, _reasoning = split_reasoning("".join(text_parts))
    if tool_calls and finish in ("", "stop"):
        finish = "tool_calls"
    response = LLMResponse(
        text=answer, model=served_model, provider=provider, usage=usage,
        finish_reason=finish or "stop", tool_calls=tool_calls,
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    yield StreamChunk(finish_reason=response.finish_reason, response=response,
                      tool_calls=tool_calls, provider=provider,
                      model=served_model)
