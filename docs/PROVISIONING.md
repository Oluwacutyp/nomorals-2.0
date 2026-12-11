# Provisioning — the unified registry

One registry, one orchestrator, every subsystem's installable needs.

- Registry: `nomorals/tools/provisioning_registry.py` (declarative extra
  entries) + the legacy 22 backends in `nomorals/tools/models_provision.py`.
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

After: **68 registry entries, ~133.6 GB nominal** — the 22 legacy
backends plus brain GGUFs (codebeast-3.8b, qwen3.5-4b, phi-4-mini,
qwen3-vl-4b + mmproj), llama-server, Ollama binary + model pull,
literary house, embeddings (fastembed/bge, Qwen3 GGUF,
sentence-transformers), ffmpeg, tesseract, espeak-ng, node, git,
demucs, rembg, soundfont, facemesh, lipsync/avatar delegate,
real-esrgan, sam, yolo, nllb, comfyui, the voice-fetch TTS family
(omnivoice, qwen3tts, cosyvoice, fish-s1/s2, orpheus, dia, kitten,
spark, zonos, bark), pyannote, vosk, kaggle CLI, fonts, learners.
Each entry: id, subsystem, size, source, RAM/disk floors,
weights-aware detector, installer delegate (existing provisioners —
never duplicate download logic; file fetches go through
`core/provision.ensure_resource` with `.part` resume + exact bytes +
sha256), verifier, key/token needs.

## Usage

Chat (owner only; every command individually copyable, buttons match
the items shown):

- `/models status [name…]` — installed/missing, sizes, floors, disk
- `/models plan [name…]` — dry run: totals, per-item source/gate/skip
  reasons, cumulative disk preflight at the NM_HOME volume
- `/models install [name…]` — default: everything missing
- `/models force [name…]` — override profile gate / reinstall present
- `/models repair [name…]` — reinstall corrupt/partial (detector-failing)
- `/models verify [name…]` — smoke/weights verification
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
  and says the server is not answering yet.
- Verify depth `full` is weights+size/sha for most entries; real
  inference smoke runs where a cheap probe exists (provider ping,
  binary `--version`, EICAR-style for clamav).
