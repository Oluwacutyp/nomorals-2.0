"""Provider protocol and shared message types.

Every backend — Hugging Face, an OpenAI-compatible server, llama.cpp, or the
offline mock — implements the same four methods. That uniformity is what makes
hot-swapping a model a one-line operation and what lets the whole test suite run
with no network at all.
"""

from __future__ import annotations

import abc
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Literal, Sequence

from ..core.errors import ModelError

__all__ = [
    "CHAT_TEMPLATES",
    "LLMProvider",
    "LLMResponse",
    "Message",
    "Role",
    "SamplingParams",
    "StreamChunk",
    "ToolCall",
    "Usage",
    "detect_template",
    "messages_to_text",
    "short_error",
    "split_reasoning",
    "validate_messages",
]

#: Reasoning spans inlined into a completion's content channel. A
#: reasoning model served through a plain chat endpoint may carry a
#: dedicated reasoning field (``reasoning_content`` / ``reasoning`` /
#: ``thinking`` — never read into ``text`` by any provider), but some
#: endpoints inline the deliberation in the content itself, wrapped
#: in think tags. An unclosed tag means the generation was cut off
#: mid-deliberation: everything after it is reasoning, not answer.
_THINK_SPAN_RE = re.compile(
    r"<(think|thinking)\b[^>]*>(.*?)(?:</\1\s*>|\Z)",
    re.IGNORECASE | re.DOTALL,
)


def split_reasoning(text: str) -> tuple[str, str]:
    """Split a completion into its ``(answer, reasoning)`` channels.

    The outbound text of a generation is its final-answer channel
    ONLY. Reasoning that a provider inlined into the content channel
    (think-tag spans) is separated here, at extraction, by the one
    helper every provider extraction funnels through — reasoning is
    never concatenated into the answer, never used as a fallback
    body. A completion whose content is entirely a reasoning span
    yields an EMPTY answer: no clean final answer exists, and the
    caller treats that as no generation rather than shipping the
    deliberation. Text without think spans returns unchanged
    (byte-identical apart from the outer strip), so non-reasoning
    models are untouched.
    """
    body = str(text or "")
    if "<" not in body or ("<think" not in body.lower()
                           and "<thinking" not in body.lower()):
        return body.strip(), ""
    reasoning_parts: list[str] = []

    def _take(match: re.Match[str]) -> str:
        reasoning_parts.append(match.group(2))
        return ""

    answer = _THINK_SPAN_RE.sub(_take, body)
    return answer.strip(), "\n".join(reasoning_parts).strip()

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCall:
    """One native tool call requested by a model.

    ``arguments`` is the parsed JSON object when the provider sent valid
    JSON; ``raw_arguments`` always carries the exact wire string so a
    malformed-JSON call is visible instead of silently dropped.
    """

    id: str = ""
    name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    raw_arguments: str = ""

    @classmethod
    def from_wire(cls, raw: Any) -> "ToolCall":
        """Parse an OpenAI-shaped tool_call dict (or pass through)."""
        if isinstance(raw, cls):
            return raw
        data = raw if isinstance(raw, dict) else {}
        fn = data.get("function") if isinstance(data.get("function"), dict) else {}
        args_raw = fn.get("arguments", data.get("arguments", ""))
        if isinstance(args_raw, dict):
            parsed, raw_str = dict(args_raw), json.dumps(args_raw)
        else:
            raw_str = str(args_raw or "")
            try:
                parsed = json.loads(raw_str) if raw_str.strip() else {}
            except (ValueError, TypeError):
                parsed = {}
            if not isinstance(parsed, dict):
                parsed = {"value": parsed}
        return cls(
            id=str(data.get("id") or ""),
            name=str(fn.get("name") or data.get("name") or ""),
            arguments=parsed,
            raw_arguments=raw_str,
        )

    def to_openai(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": self.raw_arguments or json.dumps(self.arguments),
            },
        }

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name,
                "arguments": dict(self.arguments),
                "raw_arguments": self.raw_arguments}


@dataclass
class Message:
    """One turn in a conversation."""

    role: str
    content: str
    name: str = ""
    tool_call_id: str = ""
    images: list[str] = field(default_factory=list)
    #: Native tool calls on an assistant turn (round-tripped to providers
    #: that support them; text-protocol providers ignore the field).
    tool_calls: list[ToolCall] = field(default_factory=list)

    def to_openai(self) -> dict[str, Any]:
        if self.images:
            parts: list[dict[str, Any]] = []
            if self.content:
                parts.append({"type": "text", "text": self.content})
            for image in self.images:
                url = image if image.startswith(("http://", "https://", "data:")) \
                    else f"data:image/jpeg;base64,{image}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
            payload: dict[str, Any] = {"role": self.role, "content": parts}
        else:
            payload = {"role": self.role, "content": self.content}
        if self.name:
            payload["name"] = self.name
        if self.tool_call_id:
            payload["tool_call_id"] = self.tool_call_id
        if self.tool_calls:
            payload["tool_calls"] = [tc.to_openai() for tc in self.tool_calls]
            if not self.content and not self.images:
                payload["content"] = None
        return payload

    @classmethod
    def system(cls, content: str) -> "Message":
        return cls(role="system", content=content)

    @classmethod
    def user(cls, content: str, **kw: Any) -> "Message":
        return cls(role="user", content=content, **kw)

    @classmethod
    def assistant(cls, content: str, **kw: Any) -> "Message":
        return cls(role="assistant", content=content, **kw)

    @classmethod
    def tool(cls, content: str, tool_call_id: str = "", **kw: Any) -> "Message":
        return cls(role="tool", content=content, tool_call_id=tool_call_id, **kw)


def messages_to_text(
    messages: Sequence[Message],
    *,
    template: str = "chatml",
    model: str = "",
) -> str:
    """Render messages to a single prompt string.

    Needed for completion-only endpoints and for any model served without a chat
    template.  ``template="auto"`` (or ``template=""``) detects the model's
    native family from ``model`` via :func:`detect_template` — hand-rolling one
    format for every family costs 10–30% benchmark accuracy on the wrong
    family (ChatML tokens on a Mistral model, …), so the native template is
    the right default when the model id is known.  ChatML stays the default
    because it is what Dolphin-family models are trained on.
    """
    name = (template or "").strip().lower()
    if name in ("auto", ""):
        name = detect_template(model) if model else "chatml"
    if name == "chatml":
        parts = [f"<|im_start|>{m.role}\n{m.content}<|im_end|>" for m in messages]
        parts.append("<|im_start|>assistant\n")
        return "\n".join(parts)
    if name == "llama3":
        parts = []
        for m in messages:
            tag = {"system": "system", "user": "user", "assistant": "assistant"}.get(m.role, m.role)
            parts.append(f"<|start_header_id|>{tag}<|end_header_id|>\n\n{m.content}<|eot_id|>")
        parts.append("<|start_header_id|>assistant<|end_header_id|>\n\n")
        return "".join(parts)
    if name == "llama2":
        # [INST] <<SYS>>…<</SYS>> … [/INST]
        out: list[str] = []
        system = next((m.content for m in messages if m.role == "system"), "")
        turns = [m for m in messages if m.role != "system"]
        sys_block = f"<<SYS>>\n{system}\n<</SYS>>\n\n" if system else ""
        i = 0
        while i < len(turns):
            user_turns = []
            while i < len(turns) and turns[i].role == "user":
                user_turns.append(turns[i].content)
                i += 1
            prompt_part = " ".join(user_turns)
            assistant_part = ""
            if i < len(turns) and turns[i].role == "assistant":
                assistant_part = " " + turns[i].content
                i += 1
            prefix = "<s>[INST] " if not out else "[INST] "
            out.append(f"{prefix}{sys_block if not out else ''}{prompt_part} [/INST]{assistant_part} </s>")
            sys_block = ""
        if not out:
            return f"<s>[INST] {sys_block} [/INST] "
        # generation prompt when the last turn was a user turn
        if turns and turns[-1].role != "assistant":
            out.append("[INST] ")
        return "".join(out)
    if name == "mistral":
        out = []
        for m in messages:
            if m.role == "system":
                out.append(f"<s>[INST] {m.content} [/INST]")
            elif m.role == "user":
                out.append(f"[INST] {m.content} [/INST]")
            elif m.role == "assistant":
                out.append(f" {m.content}</s>")
            else:
                out.append(f"[INST] {m.content} [/INST]")
        text = "".join(out)
        if messages and messages[-1].role != "assistant":
            text += " "
        return text
    if name == "gemma":
        parts = []
        for m in messages:
            tag = "model" if m.role == "assistant" else m.role
            if tag not in ("system", "user", "model"):
                tag = "user"
            parts.append(f"<start_of_turn>{tag}\n{m.content}<end_of_turn>\n")
        parts.append("<start_of_turn>model\n")
        return "".join(parts)
    if name == "qwen":
        # Qwen2/2.5/3 ChatML-family with generation prompt
        parts = [f"<|im_start|>{m.role}\n{m.content}<|im_end|>\n" for m in messages]
        parts.append("<|im_start|>assistant\n")
        return "".join(parts)
    if name == "deepseek":
        parts = []
        for m in messages:
            if m.role == "system":
                parts.append(m.content)
            elif m.role == "user":
                parts.append(f"### Instruction:\n{m.content}\n")
            elif m.role == "assistant":
                parts.append(f"### Response:\n{m.content}\n")
            else:
                parts.append(f"### {m.role}:\n{m.content}\n")
        parts.append("### Response:\n")
        return "\n".join(parts)
    if name == "phi3":
        parts = []
        for m in messages:
            parts.append(f"<|{m.role}|>\n{m.content}<|end|>\n")
        parts.append("<|assistant|>\n")
        return "".join(parts)
    if name == "vicuna":
        parts = []
        for m in messages:
            if m.role == "system":
                parts.append(m.content)
            elif m.role == "user":
                parts.append(f"USER: {m.content}")
            elif m.role == "assistant":
                parts.append(f"ASSISTANT: {m.content}</s>")
            else:
                parts.append(f"{m.role.upper()}: {m.content}")
        parts.append("ASSISTANT:")
        return "\n".join(parts)
    if name == "zephyr":
        parts = []
        for m in messages:
            parts.append(f"<|{m.role}|>\n{m.content}</s>\n")
        parts.append("<|assistant|>\n")
        return "".join(parts)
    if name == "openchat":
        parts = []
        for m in messages:
            if m.role == "system":
                parts.append(f"{m.content}<|end_of_turn|>")
            else:
                parts.append(f"GPT4 Correct {m.role.capitalize()}: {m.content}<|end_of_turn|>")
        parts.append("GPT4 Correct Assistant:")
        return "".join(parts)
    if name == "alpaca":
        system = next((m.content for m in messages if m.role == "system"), "")
        turns = [m for m in messages if m.role != "system"]
        body = "\n".join(f"### {m.role.capitalize()}:\n{m.content}" for m in turns)
        header = f"{system}\n\n" if system else ""
        return f"{header}{body}\n### Assistant:\n"
    # unknown template name → plain fallback (previous default branch)
    return "\n".join(f"{m.role}: {m.content}" for m in messages) + "\nassistant:"


#: Model-id fragments → native chat template family.  Checked in order;
#: first hit wins.  (HF convention: never hand-roll — the template must
#: match what the model was trained on.)
_TEMPLATE_FAMILY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("llama3", ("llama-3", "llama3", "llama-3.1", "llama-3.2", "llama-3.3")),
    ("qwen", ("qwen",)),
    ("mistral", ("mistral", "mixtral")),
    ("gemma", ("gemma",)),
    ("deepseek", ("deepseek",)),
    ("phi3", ("phi-3", "phi3", "phi-4", "phi4")),
    ("vicuna", ("vicuna",)),
    ("zephyr", ("zephyr",)),
    ("openchat", ("openchat",)),
    ("llama2", ("llama-2", "llama2", "codellama")),
    ("chatml", ("dolphin", "chatml", "codebeast", "hermes")),
)


def detect_template(model_id: str) -> str:
    """Native chat-template family for a model id (``"chatml"`` fallback).

    Fragment match, first hit wins — mirrors how ``apply_chat_template``
    picks the model's own Jinja template from its tokenizer config.
    """
    lowered = (model_id or "").lower()
    for family, hints in _TEMPLATE_FAMILY_HINTS:
        if any(h in lowered for h in hints):
            return family
    return "chatml"


#: All template names :func:`messages_to_text` understands.
CHAT_TEMPLATES: tuple[str, ...] = (
    "chatml", "llama3", "llama2", "mistral", "gemma", "qwen",
    "deepseek", "phi3", "vicuna", "zephyr", "openchat", "alpaca", "auto",
)


def validate_messages(messages: Sequence[Message], *, who: str = "chat") -> list[Message]:
    """Fail-fast validation for provider ``chat()`` inputs.

    Every provider's ``chat()`` must call this first so callers get a clear,
    immediate error instead of the cryptic ``AttributeError`` from
    ``m.to_openai()`` or the confusing upstream rejection a
    ``"messages": []`` payload produces.

    Returns the messages as a list. Raises:

    * :class:`TypeError` when ``messages`` is not a sequence of
      :class:`Message` (a bare string, ``None``, a dict list, …);
    * :class:`ValueError` when the sequence is empty — an empty
      conversation is meaningless to send to a model.
    """
    if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence):
        raise TypeError(
            f"{who}: messages must be a sequence of Message, "
            f"got {type(messages).__name__}"
        )
    items = list(messages)
    if not items:
        raise ValueError(f"{who}: messages must not be empty")
    bad = next((m for m in items if not isinstance(m, Message)), None)
    if bad is not None:
        raise TypeError(
            f"{who}: every message must be a Message, "
            f"got {type(bad).__name__}"
        )
    return items


@dataclass
class SamplingParams:
    """Decoding configuration."""

    temperature: float = 0.7
    top_p: float = 0.95
    top_k: int = 0
    max_tokens: int = 1024
    min_p: float = 0.0
    repetition_penalty: float = 1.0
    stop: tuple[str, ...] = ()
    seed: int | None = None
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    json_mode: bool = False
    #: Native tool definitions (OpenAI function shape). Empty = no tools.
    tools: tuple[dict[str, Any], ...] = ()
    #: "auto" | "none" | "required" | {"type":"function","function":{"name":…}}
    tool_choice: Any = None

    def clamped(self) -> "SamplingParams":
        """Return a copy with values inside the range every backend accepts.

        The max_tokens ceiling is operator-configurable
        (``NM_LLM_MAX_TOKENS_CAP``); 0/unset = unlimited (the default —
        the provider's own limit is the only limit)."""
        cap = 0
        try:
            cap = int(os.environ.get("NM_LLM_MAX_TOKENS_CAP", "0") or 0)
        except ValueError:
            cap = 0
        max_tokens = max(1, self.max_tokens)
        if cap > 0:
            max_tokens = min(cap, max_tokens)
        return SamplingParams(
            temperature=max(0.0, min(2.0, self.temperature)),
            top_p=max(0.01, min(1.0, self.top_p)),
            top_k=max(0, self.top_k),
            max_tokens=max_tokens,
            min_p=max(0.0, min(1.0, self.min_p)),
            repetition_penalty=max(0.5, min(2.0, self.repetition_penalty)),
            stop=self.stop,
            seed=self.seed,
            frequency_penalty=max(-2.0, min(2.0, self.frequency_penalty)),
            presence_penalty=max(-2.0, min(2.0, self.presence_penalty)),
            json_mode=self.json_mode,
            tools=self.tools,
            tool_choice=self.tool_choice,
        )

    def to_openai(self) -> dict[str, Any]:
        params: dict[str, Any] = {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
        }
        if self.frequency_penalty:
            params["frequency_penalty"] = self.frequency_penalty
        if self.presence_penalty:
            params["presence_penalty"] = self.presence_penalty
        if self.stop:
            params["stop"] = list(self.stop)
        if self.seed is not None:
            params["seed"] = self.seed
        if self.json_mode:
            params["response_format"] = {"type": "json_object"}
        if self.tools:
            params["tools"] = [dict(t) for t in self.tools]
            if self.tool_choice is not None:
                params["tool_choice"] = self.tool_choice
        return params


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    #: Provider-reported cache-read input tokens (billed ~0.1x).
    cached_tokens: int = 0
    #: Provider-reported reasoning tokens (billed, never shown to the user).
    reasoning_tokens: int = 0

    @property
    def as_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }


@dataclass
class LLMResponse:
    """A completed generation."""

    text: str
    model: str = ""
    provider: str = ""
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = "stop"
    latency_ms: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    #: True when a provider failed and the router served this response from
    #: a fallback instead — the text alone never hides a degradation.
    degraded: bool = False
    #: Names of the providers that failed before the serving one, in order.
    failed_providers: list[str] = field(default_factory=list)
    #: Human-readable degradation line, e.g.
    #: ``"hf_serverless failed (ModelError: 503); served by groq"``.
    fallback_note: str = ""
    #: Typed failure class for a failed response
    #: (``nomorals.llm.failures.FailureClass`` value, e.g. "rate_limited").
    #: Empty on success.  Lets callers recover the RIGHT way — shrink the
    #: context on "context_overflow" instead of blindly retrying.
    failure_class: str = ""
    #: Per-attempt routing trace, filled by the router: one dict per
    #: provider attempt — {"provider", "ok", "latency_ms", "error"} — in
    #: attempt order.  Langfuse-style observability without a service.
    route_trace: list[dict[str, Any]] = field(default_factory=list)
    #: Metered USD cost of this response (estimate_cost).  0.0 = unknown/free.
    cost_usd: float = 0.0
    #: Cost-adaptive budgeting note, e.g. "token budget 80% used …:
    #: truncating context to 4096 tokens …".  Empty when no adaptation
    #: applied — adaptation is always surfaced here, never silent.
    adaptation_note: str = ""
    #: True when the call was deferred (not executed) by the adaptive
    #: budget because non-urgent work was over the defer threshold.
    deferred: bool = False
    #: Native tool calls the model requested (empty for text answers).
    tool_calls: list[ToolCall] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.error

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "model": self.model,
            "provider": self.provider,
            "usage": self.usage.as_dict,
            "finish_reason": self.finish_reason,
            "latency_ms": round(self.latency_ms, 2),
            "error": self.error,
            "degraded": self.degraded,
            "failed_providers": list(self.failed_providers),
            "fallback_note": self.fallback_note,
            "failure_class": self.failure_class,
            "route_trace": [dict(t) for t in self.route_trace],
            "cost_usd": round(self.cost_usd, 9),
            "adaptation_note": self.adaptation_note,
            "deferred": self.deferred,
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
        }


@dataclass
class StreamChunk:
    """One increment of a streamed generation.

    ``text`` is the delta (append it); ``response`` is set only on the
    final chunk and carries the complete assembled LLMResponse (usage,
    tool_calls, finish_reason, cost). ``error`` on a chunk means the
    stream failed — before any text when the provider never started
    (router may fail over), mid-stream otherwise (partial text stands).
    """

    text: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    response: LLMResponse | None = None
    error: str = ""
    failure_class: str = ""
    provider: str = ""
    model: str = ""

    @property
    def delta(self) -> str:
        return self.text

    @property
    def done(self) -> bool:
        return self.response is not None or bool(self.error)


class LLMProvider(abc.ABC):
    """The interface every backend implements."""

    name: str = "provider"

    def __init__(self, *, timeout: float = 120.0, max_retries: int = 3) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.stats = {
            "calls": 0,
            "errors": 0,
            "latency_ms": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }

    # ── core API ─────────────────────────────────────────────────────────────
    @abc.abstractmethod
    def chat(
        self, messages: Sequence[Message], params: SamplingParams | None = None, **kw: Any
    ) -> LLMResponse:
        """Generate a reply to a conversation.

        ``messages`` must be a non-empty sequence of :class:`Message` —
        concrete providers validate via :func:`validate_messages` and raise
        :class:`TypeError` / :class:`ValueError` otherwise.
        """

    def complete(self, prompt: str, params: SamplingParams | None = None, **kw: Any) -> LLMResponse:
        """Raw completion. Defaults to a single-user-turn chat."""
        return self.chat([Message.user(prompt)], params, **kw)

    def chat_stream(
        self, messages: Sequence[Message], params: SamplingParams | None = None, **kw: Any
    ) -> Iterator[StreamChunk]:
        """Stream a reply incrementally.

        Default: one chunk wrapping :meth:`chat` (honest non-streaming
        fallback). Providers with a wire stream override and advertise
        the ``stream`` capability; the router fails over only while no
        text has been emitted yet.
        """
        response = self.chat(messages, params, **kw)
        yield StreamChunk(
            text=response.text, tool_calls=list(response.tool_calls),
            finish_reason=response.finish_reason, response=response,
            error=response.error, failure_class=response.failure_class,
            provider=response.provider or self.name, model=response.model,
        )

    def embed(self, texts: Sequence[str], **kw: Any) -> list[list[float]]:
        """Embed texts. Not every provider supports this."""
        raise ModelError(f"provider {self.name!r} does not support embeddings")

    def describe_image(
        self, image: bytes, prompt: str = "", params: SamplingParams | None = None, **kw: Any
    ) -> LLMResponse:
        """Vision. Not every provider supports this."""
        raise ModelError(f"provider {self.name!r} does not support vision")

    # ── introspection ────────────────────────────────────────────────────────
    def health(self) -> bool:
        """Cheap liveness probe. Defaults to optimistic."""
        return True

    def health_detail(self, *, timeout: float | None = None
                      ) -> tuple[bool, str]:
        """Liveness probe plus the failure reason (``""`` when live).

        The bool-only :meth:`health` swallows *why* a provider is dead,
        which makes ``/providers`` output unactionable (\"probe failed\"
        with no reason). Probes should call this and surface the reason;
        the default derives it from :meth:`health` with no reason.
        """
        return self.health(), ""

    @property
    def capabilities(self) -> set[str]:
        return {"chat"}

    @property
    def model_id(self) -> str:
        return self.name

    def stats_snapshot(self) -> dict[str, Any]:
        calls = self.stats["calls"] or 1
        return {
            **self.stats,
            "avg_latency_ms": round(self.stats["latency_ms"] / calls, 2),
            "error_rate": round(self.stats["errors"] / calls, 4),
        }

    def _record(self, response: LLMResponse, started: float) -> LLMResponse:
        elapsed = (time.perf_counter() - started) * 1000
        self.stats["calls"] += 1
        self.stats["latency_ms"] += elapsed
        self.stats["prompt_tokens"] += response.usage.prompt_tokens
        self.stats["completion_tokens"] += response.usage.completion_tokens
        if response.error:
            self.stats["errors"] += 1
        response.latency_ms = elapsed
        response.provider = self.name
        return response


def short_error(exc: BaseException, limit: int = 120) -> str:
    """One-line error for attempt chains (truncated, no newlines)."""
    text = str(exc).replace("\n", " ").strip() or type(exc).__name__
    return text[:limit] + "…" if len(text) > limit else text


def estimate_tokens(text: str) -> int:
    """Cheap token estimate for budget accounting before a call."""
    from ..core.text import approx_token_count

    return approx_token_count(text)


def estimate_messages(messages: Iterable[Message]) -> int:
    return sum(estimate_tokens(m.content) + 4 for m in messages)
