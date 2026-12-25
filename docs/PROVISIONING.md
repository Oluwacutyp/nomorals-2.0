# Provisioning — the unified registry

One registry, one orchestrator, every subsystem's installable needs.

- Registry: `nomorals/tools/provisioning_registry.py` (declarative extra
  entries) + the legacy 23 backends in `nomorals/tools/models_provision.py`.
- Orchestrator: `nomorals/tools/models_provision.py`
  (`provision_models`, `plan_models`, `verify_models`, `purge_models`,
  `update_report`, `key_health`).
- Surfaces: chat `/models`, CLI `nm models …`, brain tools
  (`provisioning_status/plan/install/verify/key_health`), and a scheduler
  housekeeping beat (`provisioning health`, routine job).

## Census

Before this round: 22 backends (~50.6 GB nominal) + 10 status-only
learners, chat-only, no plan/force/repair/verify/uninstall, no lock, no
brain tool, unknown names silently filtered, disk measured at
`Path.home()`, several broken rungs (cwd `TypeError` in trellis/unirig,
ACE-Step `uv sync` in the process cwd, `nm models setup` unreachable,
lifecycle download shape, piper kwarg, madmom Windows paths).

After: **111 registry entries, ~1008.8 GB nominal if everything were
installed** — the 23 legacy backends plus 88 extra entries (rembg is
a legacy backend only; it is not re-registered as an extra entry).
The default working set — what bare `/models install` actually pulls
— is **83 entries, ~237.6 GB nominal**; the other **28 entries
(~771.2 GB) are opt-in** (see below) and install only by explicit
name. New since the 68-entry round: brain-qwen3-0.6b (house small
tier), brain-qwen4-35b-a3b (opt-in), brain-codebeast-7b-vl and
brain-qwen2.5-vl-7b (opt-in), the full llm MODEL_CATALOG (19 entries:
17 `catalog-*` opt-in + `embeddings-minilm` + `embeddings-bge-m3`),
the 7 image-router models (`img-*`, opt-in) + `img-instruct-pix2pix`
(the diffusers default), `video-ltx-distilled` (the LTX backend
default), `video-stableanimator` (delegates to the existing
provisioner), RVC weights (`rvc-hubert`, `rvc-miku`, SHA-pinned
delegates), `vits-tinybert`, `tts-orpheus-snac`, `stt-vosk-model`
(named Vosk model), `stt-openai-whisper`, `sam-weights` and
`realesrgan-weights` (delegates to the existing self-provisioners, so
`/models verify` can see the weights), and
`train-base-qwen2.5-7b-abliterated` (opt-in fine-tune base), and
`playwright-chromium` (the browser engine for the non-visual DOM
driver — pip package + headless Chromium via the existing
`browser/provision.ensure_playwright` self-provisioner, in the
default working set, not opt-in). Corrected
in the same round: `video-wan` is now the model the backend actually
loads (Wan2.2-TI2V-5B-Diffusers, ~34.2 GB — it was the wrong
Wan2.1-T2V-1.3B); `video-ltx` fetches the diffusers layout only
(~19 GB, not the repo's ~281 GB of single-file variants);
`tts-orpheus` is now the runtime-default repo
(`canopylabs/orpheus-tts-0.1-finetune-prod`, weights-only fetch,
~15.1 GB — the two ids are the same repo); `avatar` no longer
double-counts the lipsync delegate's 6 GB (size 0, counted under
`lipsync`); the legacy total is 48.7 GB, not the 50.6 GB the doc used
to say. Each entry: id, subsystem, size, source, RAM/disk floors,
weights-aware detector, installer delegate (existing provisioners —
never duplicate download logic; file fetches go through
`core/provision.ensure_resource` with `.part` resume + exact bytes +
sha256), verifier, key/token needs.

## Opt-in entries

Entries flagged opt-in are **skipped by install-all** (bare
`/models`, `provision` with no names, the `all` keyword) and
**excluded from plan totals** — but installable by explicit name, and
listed by a bare `/models plan` as opt-in with their size (a plan
for explicitly named items stays about those items). The rule: the
default working set is what the system loads by default; opt-in is
for large optional models — the curated `catalog-*` starting points,
heavy alternates (Qwen4-35B-A3B, the 7B VL models, the 7 image-router
models, the fine-tune base). Qwen4-35B-A3B is opt-in by design: a
~33 GB download must never be forced. `/models status` still shows
opt-in entries (marked opt-in) so nothing is hidden.

## Literary house — per-role models

Each house role has a concrete default local model
(`books/literary_house.py:ROLE_MODELS`): the 4 small-tier roles
(copy_editor, beta_reader, archivist, librarian) run on
`brain-qwen3-0.6b`; the 9 standard-tier roles run on
`brain-qwen3.5-4b`; the 5 strong-tier roles (novelist, poet,
developmental_editor, critic, translator) keep today's
broker/provider-default behaviour — no fixed local model. The
documented opt-in alternative for strong roles is Qwen4-35B-A3B,
selectable per role via the existing
`NM_LITERARY_MODEL_<ROLE>=brain-qwen4-35b-a3b` env (see
`docs/QWEN4_HARDWARE_FIT.md` for the hardware fit). `/models house`
installs the per-role registry models first, then assigns +
ping-verifies; the GGUF fallback now also **starts** llama-server on
the standard-tier GGUF and retries, instead of telling the owner to
start it by hand. Precedence, in order: env override
(`NM_LITERARY_MODEL_<ROLE>`) > persisted assignment > provisioner
`assign` (ping-verified) > live available-pool pick (by tier) >
role default (`ROLE_MODELS`). The role default is the fallback, not
a mandate — a live pool offer beats it — and it only fills when the
tier in effect is the role's default tier (a persona/env tier
override to another tier gets no default-tier model).
`LiteraryHouse.provision()` never persists an unverified assignment
(fixed at the root; the `_provision_house` rollback wrapper is
defence-in-depth now). The `house` registry entry reads real state
from `personas.json` (every role with a persisted model assignment =
installed) instead of always reporting not-installed.

## Repair, verify depth, and the small census fixes

- `/models repair <name>` force-reinstalls: HF weights are deleted
  and re-downloaded, pip packages get `--force-reinstall`, present
  binaries are re-installed, and delegates that short-circuit on
  existing files (voice-fetch, RVC, SAM, Real-ESRGAN, Vosk) clear
  their bytes first. The legacy engine and the character backends
  honour it too (previously the `repair` flag was passed around and
  never read).
- `/models verify` takes a depth: `/models verify --depth full`
  (chat and CLI; the brain tool already took one). `full` is now a
  real step up for HF weights: every file non-empty and total bytes
  ≥ 50% of the nominal size, so a partial download fails loudly
  instead of reading "verified".
- `NM_PROVISION_CONCURRENCY=0` (unlimited) is now accepted by the
  settings validator, as the docs always promised; the env path
  already permitted it.
- `NM_PROVISION_PINS` / `NM_PROVISION_FLOORS` are read from settings
  (`provisioning.pins` / `provisioning.floors`) as well as env, env
  winning — they used to be env-only.
- `nm models provision` prints per-item progress in text mode
  (the `progress`/`cancel` parameters were honoured inside
  `provision_models` but wired at no call site).
- The detector cache was keyed by `id(detector)`, so a fresh lambda
  could reuse a dead lambda's id inside the 30 s TTL and return a
  stale result (flaky `test_whisperx_inventory_detail_names_token`).
  It now keys by name and keeps a strong reference to the detector
  it measured with, comparing by identity (`is`).

## Usage

Chat (owner only; every command individually copyable, buttons match
the items shown):

- `/models status [name…]` — installed/missing, sizes, floors, disk
- `/models plan [name…]` — dry run: totals, per-item source/gate/skip
  reasons, cumulative disk preflight at the NM_HOME volume
- `/models install [name…]` — default: everything missing
- `/models force [name…]` — override profile gate / reinstall present
- `/models repair [name…]` — reinstall corrupt/partial (detector-failing); force-reinstalls even when the detector says installed
- `/models verify [name…] [--depth quick|smoke|full]` — smoke/weights verification (depth now honoured in chat and CLI, not just the brain tool)
- `/models purge <name…>` — remove bytes (+ rows); explicit names only
- `/models update` — drift report (missing, keys, disk)
- `/models learners` — learner journal status

CLI parity (provisioning verbs are settings-only — they do not boot
the brain/DB just to print a plan):

```
nm models plan --names ffmpeg,piper
nm models provision [--names a,b] [--force]
nm models status|verify|repair|purge|update [--names a,b] [--depth quick|smoke|full]
nm models setup …          # broker setup (parser/flag/import fixed)
```

Unknown names are an honest error naming the offenders — never
silently filtered. Concurrent runs are refused by a cross-process
lock at `$NM_HOME/provisioning.lock`. Profile-skipped and
GPU/floor-unavailable items are reported distinctly; the verdict line
says COMPLETE or INCOMPLETE and why. Skipped ≠ ok.

## Options (all configurable; no hard caps)

| Env | Values | Default |
|---|---|---|
| `NM_PROVISION_PROFILE_GATE` | `respect` \| `force` | respect |
| `NM_PROVISION_VERIFY_DEPTH` | `quick` \| `smoke` \| `full` | smoke |
| `NM_PROVISION_CONCURRENCY` | int, 0 = unlimited | 1 |
| `NM_PROVISION_TIMEOUT_S` | seconds, 0 = unlimited | 0 |
| `NM_PROVISION_PURGE_MODE` | `bytes` \| `rows` \| `both` | both |
| `NM_PROVISION_AUTO` | `off` \| `ask` \| `auto` | ask |
| `NM_PROVISION_ACE_WEIGHTS` | `install` \| `defer` | install |
| `NM_PROVISION_HEALTH_INTERVAL_HOURS` | hours, 0 disables beat | 24 |
| `NM_PROVISION_PINS` | `pkg==x,pkg2>=y` pip pin overrides | — |
| `NM_PROVISION_FLOORS` | `id:ram_gb/disk_gb,…` | — |
| `NM_HOUSE_BINDING` | `binding` \| `tier` | binding |

## Keys and providers

`/keys set <service>` validates with the service validator **before**
storing (rejected keys are never vaulted; inconclusive is reported as
inconclusive, not success), then takes effect **live**: settings sync
+ router rebuild, no restart. Services: numverify, dehashed, intelx,
truecaller, leakcheck, groq, openrouter, venice, anthropic, deepseek,
gemini, openai, huggingface, hf_serverless. Ollama and llama.cpp are
local/keyless registry entries.

`/model <provider> [fallback…]` validates every chain name, checks
keys, builds the candidate router and pings **before** persisting —
a keyless switch can no longer persist a model-less chain.
`/model reset` clears the stored override; `/model` status shows
override vs `NM_LLM_PROVIDER`.

`/model house` provisions the literary house for real: already-
answering providers first, then Ollama pull, then local GGUF +
llama-server (also `/models house`). Persona `provider:model`
bindings are honored at call time (`NM_HOUSE_BINDING=binding`,
default); `tier` restores pure tier routing.

## First run / NM_HOME

Boot reads `$NM_HOME/.env` (default `~/.nomorals/.env`); a repo-root
`.env` is ignored unless `NM_LOAD_CWD_ENV=1`. The Windows installer
writes `$NM_HOME/.env` + `$NM_HOME/config.toml` (the dead
`config/*.yaml` templates are gone) and Piper voices into
`$NM_HOME/models/piper-voices`, where the detector looks. Model paths
route through NM_HOME (specialists, imggen, ACE-Step, characters,
learners, lifecycle, voice fetch, soundfonts, madmom venv); disk is
measured at the NM_HOME volume; `platform.supports('gpu')` reports
the real GPU probe. `nm setup` offers groq/venice/anthropic/
deepseek/gemini with masked key input on a terminal.

## Honest limits

- Package-manager installs (ffmpeg/tesseract/espeak-ng/node/git via
  winget/brew/apt) and GPU backends (trellis/unirig/ACE-Step weights)
  need the owner's box to prove end-to-end.
- Ollama pull and house live ping need a running Ollama or a keyed
  provider; without either, `house` provisions the GGUF + llama-server
  and starts it (the provisioner now reports honestly if the server
  will not start, instead of pretending a manual start is fine).
- Verify depth `full` is weights+size/sha for most entries; real
  inference smoke runs where a cheap probe exists (provider ping,
  binary `--version`, EICAR-style for clamav). For HF weights, `full`
  now requires every file non-empty and total bytes ≥ 50% of the
  nominal size.
- **Remaining gaps (no provisioner, so no entry — not invented):**
  MimicMotion (~5 GB), Kimodo-SOMA-RP-v1 (~4–6 GB), SynthLight,
  LivePortrait — no provisioner or downloadable weight wired in yet.
  ComfyUI checkpoints — the app is provisioned, no checkpoints are
  downloaded. CogVideoX-5b / HunyuanVideo — training encoders only,
  no inference registry entries. TTS alt repos — Qwen3-TTS 1.7B /
  CustomVoice, CosyVoice-300M, Dia-1.6B (original), Zonos
  transformer, Kitten mini, Orpheus GGUF — no provisioner wired in.
  BiRefNet / the `buffalo_l` insightface pack — not provisioned.
  DiffSinger — no repo by design (it synthesises from a model the
  user supplies). pyannote weights — gated at use time, not
  provisioned. The llm MODEL_CATALOG is fully covered now (19
  entries: 17 `catalog-*` opt-in + the two embeddings entries); the
  API-only catalog entries need no download and are recorded here,
  not as fake weight entries.
- **Sizes not verified live:** `brain-codebeast-7b-vl` (16 GB
  nominal) — its HF repo returned 401 (gated/private) on
  2026-12-13; `brain-qwen4-35b-a3b` — the `ggml-org` Q4_K_M repo id
  is the convention from the Qwen4 release facts, also 401 on
  2026-12-13, so a first install may fail honestly if the id/file
  pattern is wrong. Local vision is wired (lifecycle
  `ensure_vision_model` + `describe_image_local`), but the
  Qwen3-VL-4B mmproj path is still awaiting upstream validation
  (Unsloth #3899, noted in `llm/model_catalog.py`) — the server
  start will report its own failure rather than faking success.
- **Self-provisioners still bypassing `/models`** (§14 of the
  census): 16 lazy-download sites remain outside the registry. The
  ones with registry delegates now (SAM, Real-ESRGAN, OSNet, RVC,
  Vosk, StableAnimator) are visible to `/models verify`; the rest
  are still invisible to it.
- Qwen4-35B-A3B hardware fit is its own document:
  `docs/QWEN4_HARDWARE_FIT.md` — the user's current box has no GPU
  and VRAM/RAM/disk are unknown, so no local fit is claimed; the
  API and Kaggle-GPU routes are the working paths today.
