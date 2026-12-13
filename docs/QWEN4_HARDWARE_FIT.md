# Qwen4-35B-A3B — hardware fit

> Source of facts: the Qwen4 release (2026-12-04, Alibaba Qwen team,
> Apache 2.0, HF `Qwen/Qwen4-35B-A3B`), verified live 2026-12-13.
> The user's current machine has **no GPU** (verified 2026-12-11 —
> they rent a free Kaggle GPU when they need one). **VRAM, RAM, and
> free-disk figures are unknown** — this document claims no local fit
> that depends on them, and says so where the gap matters.

## The model

| Fact | Value |
|---|---|
| Release | 2026-12-04, Alibaba Qwen team |
| Licence | Apache 2.0 |
| HF repo | `Qwen/Qwen4-35B-A3B` |
| Architecture | Multimodal MoE (text + vision) |
| Core params | 35B |
| Activated per token | ~3B (8 routed + 1 shared of 256 experts) |
| Extra params | +20B n-gram embedding table (offloadable to SSD/RAM) + 2B MTP head |
| Total params | ~56.8B |
| Native context | 1M tokens |
| Day-0 support | vLLM, SGLang, llama.cpp, Ollama, Transformers |
| Qwen Cloud API | $0.06 in / $0.36 out per 1M tokens |

The ~3B activated per token is what makes the model interesting:
inference cost tracks the activated slice, not the 35B core — but the
weights still have to live somewhere, and the 20B n-gram embedding
table is the part that punishes small VRAM (it is the piece that can
be offloaded to SSD/RAM, at a speed cost).

## Quant options (GGUF, published sizes)

| Quant | Size | Notes |
|---|---|---|
| BF16 | 113 GB | Full precision; only for very large VRAM / CPU-RAM rigs |
| Q4_K_M (ggml-org) | **32.9 GB** | The registry default for `brain-qwen4-35b-a3b` |
| UD-Q4_K_XL (Unsloth) | 36.2 GB | Higher-quality 4-bit variant |
| NVFP4 | 46.9 GB | NVIDIA FP4 path (vLLM / TensorRT-LLM) |

11.5 GB of the Q4_K_M file is the n-gram embedding table — it can
live on SSD/RAM instead of VRAM, which is the difference between
"needs a 40 GB card" and "needs a ~24 GB card plus fast disk".

## Fit verdict per GPU tier (from the published quant sizes)

| Tier | Verdict |
|---|---|
| No GPU (the user's current box) | **Local inference is not possible.** llama.cpp CPU-only can load the weights, but 35B MoE at 1M context on CPU is not a working path — it is a stall. Do not install the weights here; use the API or a rented GPU (below). |
| 8–16 GB VRAM | No. Q4_K_M alone is 32.9 GB; even with the n-gram table offloaded, the rest of the model does not fit. |
| 24 GB VRAM (e.g. RTX 4090) | **Marginal, works with offload.** Q4_K_M with the 11.5 GB n-gram table on SSD/RAM leaves ~21 GB of weights — fits, with slower first-token latency while the table streams. Usable for chat-length context; 1M-token context needs far more KV cache than 24 GB holds. |
| 40–48 GB VRAM | **Comfortable for Q4_K_M.** Full weights in VRAM, generous KV cache for long context. |
| 80 GB VRAM (A100/H100) | **Comfortable for Q4_K_M and NVFP4 (46.9 GB).** The tier this model was sized for. |
| 2× 24 GB / 2× 40 GB | Works via tensor parallelism (vLLM/SGLang) — the supported path for BF16-adjacent quality. |

These verdicts are from the published quant sizes, not from a run
on the user's hardware — because **the user's VRAM, RAM, and
free-disk figures are unknown**. Before any local install, measure
the box (`nvidia-smi`, RAM, free disk) and re-check this table
against the real numbers. The registry entry will not install
itself: it is opt-in and never in install-all.

## Working paths today

1. **Qwen Cloud API** — `$0.06 in / $0.36 out per 1M tokens`. No
   local weights, no GPU. Select it as a provider model through the
   normal brain chain (`/model qwen …`) once a Qwen API key is in
   the vault; the model id is `Qwen/Qwen4-35B-A3B`.
2. **Kaggle GPU** — the user already rents a free Kaggle GPU. The
   Q4_K_M GGUF (32.9 GB) fits a Kaggle T4/P100 session's disk with
   room to spare; run it under llama.cpp or Ollama there, and point
   the brain at that endpoint. This is the working local-weights
   path until the user's own box has a GPU.

## Selecting Qwen4 in NoMorals

The registry entry is `brain-qwen4-35b-a3b` (opt-in — installable
only by explicit name, never by install-all):

```
/models install brain-qwen4-35b-a3b
/models verify brain-qwen4-35b-a3b --depth full
```

Per-role selection in the literary house (strong-tier roles only;
small/standard roles keep their concrete defaults):

```
NM_LITERARY_MODEL_NOVELIST=brain-qwen4-35b-a3b
NM_LITERARY_MODEL_POET=brain-qwen4-35b-a3b
NM_LITERARY_MODEL_CRITIC=brain-qwen4-35b-a3b
NM_LITERARY_MODEL_DEVELOPMENTAL_EDITOR=brain-qwen4-35b-a3b
NM_LITERARY_MODEL_TRANSLATOR=brain-qwen4-35b-a3b
```

Or in settings (`provisioning` section) via the same env names. The
house provisioner installs the per-role models first, then assigns
+ ping-verifies; a role keeps Qwen4 only when the ping proves the
model is actually answering.

## Caveats

- The `ggml-org/Qwen4-35B-A3B-Q4_K_M-GGUF` repo id is the naming
  convention from the release facts; the Hugging Face API returned
  401 (gated/private) when checked live on 2026-12-13, so the exact
  repo id and file pattern were **not** live-verified. A first
  install may fail honestly if the id or pattern is wrong — that is
  a download failure, not a silent wrong model.
- The n-gram table offload is a llama.cpp / vLLM feature, not
  something the registry entry configures for you — the entry
  downloads the weights; the serving config decides the offload.
