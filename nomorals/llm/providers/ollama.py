"""Native Ollama provider.

Ollama exposes two wire formats: a native REST API under ``/api`` and an
OpenAI-compatible shim under ``/v1``.  The generic
:class:`~nomorals.llm.providers.openai_compat.OpenAICompatProvider` already
covers the shim; this module talks to the native API because it exposes
capabilities the shim hides:

* model management — ``/api/tags`` (list), ``/api/pull`` (download),
  ``/api/delete`` (remove), ``/api/show`` (capabilities/details),
  ``/api/ps`` (what is loaded right now);
* per-request ``options`` (``num_predict``, ``keep_alive``, …) and exact
  token counters in every non-streaming response;
* vision through the native ``images`` message field (base64, no data-URL
  wrapper needed).

Fully local and free: no account, no key, no network beyond the machine.
"""

from __future__ import annotations

import base64
import os
import time
from typing import Any, Callable, Iterator, Sequence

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
    split_reasoning,
    validate_messages,
)
from ..streaming import parse_ollama_ndjson, post_stream_lines

__all__ = ["OllamaProvider", "OLLAMA_DEFAULT_HOST"]


OLLAMA_DEFAULT_HOST = "http://localhost:11434"

#: SamplingParams → Ollama ``options`` key mapping.
_OPTIONS_MAP = {
    "temperature": "temperature",
    "top_p": "top_p",
    "top_k": "top_k",
    "max_tokens": "num_predict",
    "min_p": "min_p",
    "repetition_penalty": "repeat_penalty",
    "frequency_penalty": "frequency_penalty",
    "presence_penalty": "presence_penalty",
    "seed": "seed",
}


def _options(params: SamplingParams) -> dict[str, Any]:
    """Translate clamped sampling params to Ollama's ``options`` object."""
    sampling = params.clamped()
    out: dict[str, Any] = {}
    for attr, key in _OPTIONS_MAP.items():
        value = getattr(sampling, attr)
        out[key] = value
    if sampling.stop:
        out["stop"] = list(sampling.stop)
    return out


class OllamaProvider(LLMProvider):
    """Talks to Ollama's native API (``/api/*``), plus model management."""

    name = "ollama"

    #: Local inference spends nothing — the router's budget gate exempts
    #: zero-cost providers from the "no daily budget configured" block,
    #: so a local-only chain (e.g. a literary house provisioned onto
    #: Ollama models) is never budget-blocked for want of
    #: NM_DAILY_BUDGET_USD.
    zero_cost = True

    def __init__(
        self,
        *,
        base_url: str = OLLAMA_DEFAULT_HOST,
        model: str = "",
        keep_alive: str = "5m",
        options: dict[str, Any] | None = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        api_key: str = "",  # accepted for shared-wiring compat; Ollama needs no key
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(timeout=timeout, max_retries=max_retries)
        # Tolerate a shim URL (http://host:11434/v1) handed over by the shared
        # provider wiring: the native API lives one level up.
        base = (base_url if base_url != OLLAMA_DEFAULT_HOST else
                os.environ.get("OLLAMA_HOST", "") or base_url).rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        self.base_url = base or OLLAMA_DEFAULT_HOST
        self.model = model or os.environ.get("OLLAMA_MODEL", "")
        self.embed_model = os.environ.get("NM_OLLAMA_EMBED_MODEL", "")
        self._resolved_model = ""
        self.keep_alive = keep_alive
        self.options = dict(options or {})
        hdrs = dict(headers or {})
        key = api_key or os.environ.get("OLLAMA_API_KEY", "")
        if key:  # Ollama Cloud bearer; local ignores it
            hdrs.setdefault("Authorization", f"Bearer {key}")
        self.http = HttpClient(timeout=timeout, headers=hdrs)
        # Ollama always runs on the operator's own machine (loopback,
        # same as llama-server). The SSRF guard would block 127.0.0.1 —
        # allow it here only. This is the operator's own box talking to
        # itself, not an SSRF attack: base_url comes from operator config
        # (OLLAMA_HOST), never from untrusted input. Without this, every
        # Ollama call dies with "SSRF block" before the router can even
        # fail over — which is how the reasoning tool failed outright on
        # a chain whose only local provider was Ollama.
        self.http.allow_private_ips = True
        self._policy = BackoffPolicy(max_attempts=max(1, max_retries), cap=30.0)

    # ── introspection ────────────────────────────────────────────────────────
    @property
    def model_id(self) -> str:
        return self.model or "ollama"

    @property
    def capabilities(self) -> set[str]:
        # Vision is model-dependent (llava / llama3.2-vision serve it, a pure
        # chat model rejects images) — same "advertise, surface real errors"
        # convention as OpenAICompatProvider.
        return {"chat", "complete", "embed", "vision", "stream", "tools"}

    def health(self) -> bool:
        try:
            response = self.http.get(f"{self.base_url}/api/version",
                                     timeout=min(10.0, self.timeout))
            return response.ok
        except Exception:  # noqa: BLE001 - liveness probe
            return False

    def _resolve_model(self) -> str:
        """Configured model, else first installed chat-capable model.

        Empty-model construction used to fail at call time with a
        confusing upstream error; discovery makes a bare Ollama install
        work out of the box. Cached after first resolution."""
        if self.model:
            return self.model
        if self._resolved_model:
            return self._resolved_model
        try:
            names = self.model_names()
        except Exception:  # noqa: BLE001 - discovery is best-effort
            names = []
        embedish = ("embed", "bge", "minilm", "nomic")
        chat_names = [n for n in names
                      if not any(e in n.lower() for e in embedish)]
        self._resolved_model = (chat_names or names or [""])[0]
        return self._resolved_model

    # ── inference ────────────────────────────────────────────────────────────
    def chat(
        self, messages: Sequence[Message], params: SamplingParams | None = None, **kw: Any
    ) -> LLMResponse:
        started = time.perf_counter()
        messages = validate_messages(messages, who="ollama.chat")
        # A per-call timeout (router verify) bounds the HTTP call —
        # never a wire field in the payload.
        req_timeout = kw.pop("timeout", None)
        payload = self._chat_payload(messages, params, **kw)
        try:
            data = self._post("/api/chat", payload, operation="chat",
                              timeout=req_timeout)
        except Exception as exc:  # noqa: BLE001 - error-response contract
            return self._record(
                LLMResponse(text="", model=payload.get("model", self.model),
                            error=f"{classify(exc).code}: {short_error(exc)}"),
                started)
        message = data.get("message") or {}
        tool_calls = [ToolCall.from_wire(tc)
                      for tc in message.get("tool_calls") or []]
        prompt_t = int(data.get("prompt_eval_count") or 0)
        completion_t = int(data.get("eval_count") or 0)
        return self._record(
            LLMResponse(
                text=split_reasoning(str(message.get("content") or ""))[0],
                model=data.get("model", self.model),
                usage=Usage(prompt_tokens=prompt_t,
                            completion_tokens=completion_t,
                            total_tokens=prompt_t + completion_t),
                finish_reason=("tool_calls" if tool_calls else
                               "stop" if data.get("done") else "length"),
                raw=data,
                tool_calls=tool_calls,
            ),
            started,
        )

    def chat_stream(
        self, messages: Sequence[Message],
        params: SamplingParams | None = None, **kw: Any,
    ) -> Iterator[StreamChunk]:
        started = time.perf_counter()
        messages = validate_messages(messages, who="ollama.chat_stream")
        req_timeout = kw.pop("timeout", None)
        payload = self._chat_payload(messages, params, **kw)
        payload["stream"] = True
        headers = {}
        auth = self.http._headers.get("Authorization") \
            if hasattr(self.http, "_headers") else None
        if auth:
            headers["Authorization"] = auth
        try:
            lines = post_stream_lines(
                f"{self.base_url}/api/chat", payload, headers=headers,
                timeout=req_timeout if req_timeout is not None else self.timeout)
            for chunk in parse_ollama_ndjson(
                    lines, model=payload.get("model", self.model)):
                if chunk.response is not None:
                    self._record(chunk.response, started)
                yield chunk
        except Exception as exc:  # noqa: BLE001
            yield StreamChunk(error=short_error(exc), provider=self.name,
                              model=self.model)

    def complete(self, prompt: str, params: SamplingParams | None = None, **kw: Any) -> LLMResponse:
        started = time.perf_counter()
        req_timeout = kw.pop("timeout", None)
        payload: dict[str, Any] = {
            "model": self._resolve_model(),
            "prompt": prompt,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {**_options(params or SamplingParams()), **kw.pop("options", {})},
            **kw,
        }
        data = self._post("/api/generate", payload, operation="complete",
                          timeout=req_timeout)
        return self._record(
            LLMResponse(
                text=split_reasoning(str(data.get("response") or ""))[0],
                model=data.get("model", self.model),
                usage=Usage(
                    prompt_tokens=int(data.get("prompt_eval_count") or 0),
                    completion_tokens=int(data.get("eval_count") or 0),
                ),
                finish_reason="stop" if data.get("done") else "length",
                raw=data,
            ),
            started,
        )

    def embed(self, texts: Sequence[str], *, model: str = "", **kw: Any) -> list[list[float]]:
        payload = {"model": model or self.embed_model or self._resolve_model(),
                   "input": list(texts)}
        data = self._post("/api/embed", payload, operation="embed")
        vectors = data.get("embeddings") or []
        if len(vectors) != len(texts):
            raise ModelError(
                f"ollama returned {len(vectors)} embeddings for {len(texts)} inputs"
            )
        return [list(v) for v in vectors]

    def describe_image(
        self, image: bytes, prompt: str = "", params: SamplingParams | None = None, **kw: Any
    ) -> LLMResponse:
        """Vision through the native ``images`` message field (raw base64)."""
        started = time.perf_counter()
        encoded = base64.b64encode(image).decode("ascii")
        message = Message(
            role="user",
            content=prompt or "Describe this image in detail.",
            images=[encoded],
        )
        req_timeout = kw.pop("timeout", None)
        payload = self._chat_payload([message], params, **kw)
        data = self._post("/api/chat", payload, operation="vision",
                          timeout=req_timeout)
        content = (data.get("message") or {}).get("content") or ""
        return self._record(
            LLMResponse(text=split_reasoning(str(content))[0],
                        model=data.get("model", self.model), raw=data),
            started,
        )

    # ── model management ─────────────────────────────────────────────────────
    def list_models(self) -> list[dict[str, Any]]:
        """Every model installed locally (``ollama list`` over the API)."""
        data = self._get("/api/tags")
        return list(data.get("models") or [])

    def model_names(self) -> list[str]:
        return [m.get("name", "") for m in self.list_models() if m.get("name")]

    def has_model(self, name: str) -> bool:
        wanted = name.split(":")[0]
        return any(n == name or n.split(":")[0] == wanted for n in self.model_names())

    def show(self, name: str = "") -> dict[str, Any]:
        """Modelfile, parameters, template, and capabilities of one model."""
        return self._post("/api/show", {"name": name or self.model}, operation="show")

    def model_capabilities(self, name: str = "") -> list[str]:
        """What the model itself reports (e.g. ``["completion"]`` or
        ``["vision", "completion"]``).  Empty when the model is unknown."""
        try:
            return list(self.show(name).get("capabilities") or [])
        except ProviderError:
            return []

    def running_models(self) -> list[dict[str, Any]]:
        """Models currently loaded in memory (``ollama ps`` over the API)."""
        data = self._get("/api/ps")
        return list(data.get("models") or [])

    def pull(
        self,
        name: str,
        *,
        insecure: bool = False,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Download a model from the Ollama library (``ollama pull``).

        Uses a non-streaming request, so very large models take a while but the
        call either returns ``{"status": "success"}`` or raises.  ``progress``
        is accepted for API symmetry and currently unused with stream=False.
        """
        payload: dict[str, Any] = {"name": name, "stream": progress is not None}
        if insecure:
            payload["insecure"] = True
        if progress is None:
            return self._post("/api/pull", payload, operation="pull",
                              timeout=self.timeout)
        last: dict[str, Any] = {}
        for line in post_stream_lines(f"{self.base_url}/api/pull", payload,
                                      timeout=self.timeout):
            try:
                import json as _json
                last = _json.loads(line)
            except ValueError:
                continue
            progress(last)
        return last

    def delete_model(self, name: str) -> bool:
        """Remove a local model (``ollama rm``). Returns True when gone."""
        try:
            raw = self.http.request("DELETE", f"{self.base_url}/api/delete",
                                    json={"name": name}, timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001 - surface as a clean provider error
            error = classify(exc)
            raise ProviderError(f"ollama delete failed: {error.message}",
                                retryable=error.retryable) from exc
        return raw.ok

    def unload(self, name: str = "") -> None:
        """Unload a model from memory (``ollama stop``): a generate call with
        ``keep_alive: 0`` and an empty prompt unloads it."""
        self._post("/api/generate",
                   {"model": name or self.model, "prompt": "", "keep_alive": 0,
                    "stream": False},
                   operation="unload")

    # ── internals ────────────────────────────────────────────────────────────
    def _chat_payload(
        self, messages: Sequence[Message], params: SamplingParams | None, **kw: Any
    ) -> dict[str, Any]:
        sampling = (params or SamplingParams()).clamped()
        wire: list[dict[str, Any]] = []
        for message in messages:
            entry: dict[str, Any] = {"role": message.role, "content": message.content}
            if message.images:
                # Native API wants raw base64, not data URIs.
                entry["images"] = [
                    img.split(",", 1)[1] if img.startswith("data:") else img
                    for img in message.images]
            if message.tool_calls:
                entry["tool_calls"] = [tc.to_openai() for tc in message.tool_calls]
            wire.append(entry)
        payload: dict[str, Any] = {
            "model": self._resolve_model(),
            "messages": wire,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {**_options(sampling), **kw.pop("options", {})},
        }
        if sampling.json_mode:
            payload["format"] = "json"
        if sampling.tools:
            payload["tools"] = [dict(t) for t in sampling.tools]
        payload.update(kw)
        return payload

    def _post(self, path: str, payload: dict[str, Any], *,
              operation: str, timeout: float | None = None) -> dict[str, Any]:
        try:
            raw = retry_call(
                lambda: self.http.post_json(f"{self.base_url}{path}", payload,
                                           timeout=timeout or self.timeout),
                policy=self._policy,
            )
        except Exception as exc:  # noqa: BLE001 - normalise to provider errors
            error = classify(exc)
            raise ProviderError(f"ollama {operation} failed: {error.message}",
                                retryable=error.retryable) from exc
        data = raw.json()
        if isinstance(data, dict) and data.get("error"):
            raise ProviderError(f"ollama {operation} failed: {data['error']}")
        if not isinstance(data, dict):
            raise ProviderError(f"ollama {operation} returned a non-JSON body")
        return data

    def _get(self, path: str) -> dict[str, Any]:
        try:
            raw = retry_call(
                lambda: self.http.get(f"{self.base_url}{path}", timeout=self.timeout),
                policy=self._policy,
            )
        except Exception as exc:  # noqa: BLE001 - normalise to provider errors
            error = classify(exc)
            raise ProviderError(f"ollama request failed: {error.message}",
                                retryable=error.retryable) from exc
        data = raw.json()
        if not isinstance(data, dict):
            raise ProviderError("ollama returned a non-JSON body")
        return data
