# LLM layer — standalone guide

Devon's brain: provider registry, router, budget gate, streaming,
native tool-calling, embeddings/vision/OCR routing, cost accounting.

## Providers (honest matrix)

Capability claims are enforced by the conformance suite
(`tests/test_llm_provider_conformance.py`): the registry spec and a
default-constructed instance must agree, and a capability is only
advertised when a model that can actually serve it is pinned.

| Provider | Chat | Stream | Tools | Embed | Vision | Notes |
|---|---|---|---|---|---|---|
| mock | ✓ | ✓ | ✓ | ✓ | — | offline floor, explicit opt-in only |
| ollama | ✓ | ✓ NDJSON | ✓ | ✓ | model-dependent | native `/api/*`, model management, `OLLAMA_HOST`/`OLLAMA_MODEL`/`OLLAMA_API_KEY`, empty model auto-discovers first installed chat model |
| groq | ✓ | ✓ SSE | ✓ | — | pinned `NM_GROQ_VISION_MODEL` (default `qwen/qwen3.8-27b`, docs-verified) | free roster walks on model-scoped failure |
| anthropic | ✓ | ✓ SSE | ✓ native `tool_use` | — | ✓ | model walk, `NM_ANTHROPIC_BASE_URL`, prompt-cache usage counted |
| deepseek | ✓ | ✓ | ✓ | — | — (chat/reasoner cannot see; no longer advertised) | |
| gemini | ✓ | ✓ | ✓ | pinned `NM_GEMINI_EMBED_MODEL` (default `gemini-embedding-001`) | ✓ | OpenAI-compat endpoint |
| openrouter | ✓ | ✓ | ✓ | pinned `NM_OPENROUTER_EMBED_MODEL` (default `openai/text-embedding-3-small`) | ✓ | `openrouter/free` default, `:free` roster |
| openai_compat | ✓ | ✓ | ✓ | only when `embed_model` pinned | only when `vision_model` pinned | unpinned embed/vision refuse honestly instead of walking chat models to the wrong endpoint |
| hf_serverless | ✓ | ✓ router SSE | ✓ | ✓ | pinned `NM_HF_VISION_MODEL` (default `Qwen/Qwen2.5-VL-7B-Instruct`) | router URL default (`router.huggingface.co/hf-inference`), catalog cached (`NM_HF_CATALOG_TTL_S`), heal swaps `NM_HF_HEAL_SWAPS` (0 = all) |
| llama_cpp | ✓ | ✓ | ✓ | ✓ (`--embedding` server) | ✓ | local GGUF via llama-server |
| venice | ✓ | ✓ | ✓ | pinned `text-embedding-bge-m3` | pinned `mistral-31-24b` | env-overridable pins |
| ocr | — | — | — | — | OCR floor | tesseract; `NM_OCR_BINARY` |

Live verification status per provider lives in
`nomorals/llm/STATUS.md` (generated from the registry specs — never
hand-edit; regenerate with `render_status_markdown()`). Only groq and
hf_serverless have recorded live traffic; the rest are docs/conformance
verified and need a real key on the operator's box to prove live.

## Streaming

Every provider implements `chat_stream(messages, params)` yielding
`StreamChunk`s: text/reasoning deltas, then one final chunk carrying
the assembled `LLMResponse` (usage, tool_calls, finish_reason).
Wire parsers live in `nomorals/llm/streaming.py`
(`parse_openai_sse`, `parse_anthropic_sse`, `parse_ollama_ndjson`).

`LLMRouter.chat_stream(...)` adds chain fallback **before the first
emitted delta**, budget/consent/health gates, and cost recording.
Once deltas are out, a mid-stream error surfaces as a final error
chunk — partial text is never silently restarted.

## Tool-calling

`SamplingParams.tools` / `tool_choice` ride the wire natively
(OpenAI shape; Anthropic converts to `input_schema`/`tool_use`;
Ollama native `tools`). Replies carry `LLMResponse.tool_calls`
(`ToolCall` with parsed `arguments` + preserved `raw_arguments`).
Assistant tool calls and images round-trip through
`Message.to_openai()`.

## Budget & cost truth

- Free/local routes cost $0 in `estimate_cost`: ollama/mock/llama_cpp/
  ocr, `openrouter/free`, any `:free` model. Anthropic/DeepSeek/Gemini
  have real token prices (previously a flat per-call estimate).
  Override any provider with `NM_LLM_PRICE_<PROVIDER>="in,out"` (per 1M).
- Budget gate is a **filter, not a wall**: when spend is not allowed
  (no budget in required mode, or daily cap reached), spendable
  providers are removed and zero-cost providers keep serving; only a
  chain with no free route is blocked. `NM_DAILY_BUDGET_USD` works in
  `.env` (settings field `llm.daily_budget_usd`), and
  `NM_LLM_BUDGET_MODE=unlimited` is the explicit uncapped opt-in.
- Per-role house models are binding: a persona provisioned onto
  `provider:model` routes preferentially to that provider
  (`route={"prefer": [...]}`), with fallback if it is down.
- Stored `/model` override (kv `llm.provider_override`) beats `.env`
  at boot; a keyless cloud override falls back to the mock floor when
  mock fallback is opted in, instead of booting model-less.

## Caps (all configurable, 0 = unlimited)

- `NM_LLM_MAX_TOKENS_CAP` — sampling max_tokens clamp (default unlimited)
- `NM_PROMPT_MAX_CHARS`, `NM_PROMPT_MAX_EXAMPLE_CHARS` — prompt compiler
- guardrails `max_output_chars` config (0 = unlimited)
- `NM_SPECIALIST_MAX_FEATURES` — specialist feature cap

## Brain tools (Devon steering her own brain)

`llm_status`, `llm_providers`, `llm_cost`, `llm_budget`, `llm_test`,
`llm_switch` (`nomorals/tools/llm_control.py`) — parity with the chat
`/models` `/cost` surfaces, over the live router.

## Try it

- `/models` — provider chain + status in chat
- `/cost` — metered spend
- Ask Devon: "check your llm status and test your brain"
