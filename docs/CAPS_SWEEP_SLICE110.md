# Caps sweep — slice 110: adjudicate the 3 class-(c) pin-rule contradictions

## What this slice did

Slice 109 classified all 81 upward-import violations and fixed the 3
mechanical ones, leaving 78: 75 class-(b) architecture debt and 3
class-(c) rule questions — contradictions between a `MODULE_PINS`
entry in `tests/test_layering.py` and an import in production code.
This slice adjudicates ONLY those 3. All three resolve, each on its
own evidence, and the violation count drops 78 → 75. No production
code was changed: every fix is a pin adjudication in
`tests/test_layering.py` (plus a one-number consequence in
`ARCHITECTURE.md`). No other pin was changed; the 75 class-(b)
violations and the 6 frozen dynamic imports are untouched.

Worktree `~/workspace/nomorals-2.0-gc-s110`, base `65c84310`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s110/tmp`.

## Decision rule (as tasked)

Per item, independently: the side backed by the module's actual role
and by the newer / more-deliberate evidence governs; the losing side
is aligned (pin corrected, or import re-pointed/inverted). The pin
rule itself is the test's own stated invariant —
`max_imported <= L <= min_importer_layer` — and a candidate resolution
was rejected if it would create a new violation anywhere (checked
against the static importer sets, not assumed). No item was tied, so
none is left open.

## Evidence tables and rulings

### Item 1 — `organs.py:133` (L1 → L5 `autonomy.knobs`)

| Fact | Evidence |
|---|---|
| Pin text | `"nomorals.organs": 1,  # leaf event bus (imports nothing)` — introduced 2026-12-10, commit `73e1daf7` (audit fix). |
| Import line | `nomorals/organs.py:133`, lazy inside `configure_organ_bus`: `from .autonomy.knobs import knob_str` — introduced 2026-12-12, merge `cca6d2b7` (agents-cognition), the same merge that created `autonomy/knobs.py`. The pin predates the import by 2 days; the pin's fact was true when written, stale 2 days later. |
| What the name is used for | `knob_str(settings, "organ_bus_mode", "")` and `knob_str(settings, "organ_bus_path", "")` — binds the bus backend mode/path from config at boot (settings sections → env → default). Genuine: the bus must be configurable from settings. |
| Module's full import list | stdlib (`json`, `os`, `time`, `pathlib`, `typing`) + that one lazy import. The module is the cross-organ event bus (sqlite emit/drain); its docstring states the design is "persisted events, not direct imports… no layering violations". |
| Layers | Importer `nomorals.organs` L1 (pin); target `nomorals.autonomy.knobs` L5 by package (`autonomy: 5`). |
| Other pins on the module | None. Its static importers (verified with the test's own scan): `agents/partner/runtime.py` L5, `autonomy/coordinator.py` L5, `autonomy/presence.py` L5, `autonomy/weakness.py` L5, `cmdline/commands/immune.py` L7, `research/autonomy.py` L4, `tools/autonomy.py` L5, `wisdom/autonomy.py` L5. Min importer layer is 4. |
| Lower-layer home for `knob_str`? | None. No `knob*` exists in `core` (`core/config.py:1043` only names the autonomy-cluster knob keys in a comment). Inlining the resolver in `organs.py` would duplicate the shared resolver — forbidden. Moving `knobs.py` into `core` would re-home the cluster resolver and re-point 9 importing files — a module move, out of scope for a pin adjudication. |
| Re-pin `organs` to L5? | Tested and rejected: `research/autonomy.py:32` (`from .. import organs as _bus`, L4, static top-level) would become a NEW L4 → L5 violation, failing the zero-new-violations check. It would also contradict the module's own leaf design. |

**Ruling: the pin's layer (L1) is right; the pin's fact is stale;
the losing side is the target's package-implied layer.** The import
is genuine and `organs` is genuinely a leaf, so neither the import
nor the organs pin can move. What is wrong is that
`autonomy.knobs` — a 70-line stdlib-only leaf (`os` + `typing`;
`knob` / `knob_int` / `knob_float` / `knob_str` / `settings_of`,
imports nothing from `nomorals`) — inherits L5 from its package.
Its importers span L1 (`organs`) to L5, so L1 is the unique layer
satisfying `max_imported (0) <= 1 <= min_importer (1)`. That is the
exact leaf-pin precedent this file already uses
(`agents.kg` L1, `agency.failures` L1, `scheduler.recurrence` L2,
`research.costs` L3).

**Change:** new pin `"nomorals.autonomy.knobs": 1` with a comment
recording the evidence above; the `organs` pin comment corrected
from "(imports nothing)" to "(imports only the L1 knob leaf,
autonomy.knobs — slice 110: …)" — the layer value stays 1. This one
pin also resolves item 3 (same target); it is not "another pin" in
the unrelated sense — it is the pin whose absence causes two of the
three contradictions, and every alternative resolution was tested
and fails (see the rejected options in each table).

### Item 2 — `integrations/voice_integration.py:475` (L1 → L4 `voice.stt`)

| Fact | Evidence |
|---|---|
| Pin text | `"nomorals.integrations.voice_integration": 1` under the comment "Low-level adapters inside higher-level packages." — introduced 2026-12-08, commit `e6a9545e`. |
| Import line | `nomorals/integrations/voice_integration.py:475`, lazy inside `STTEngine._stt_whisper_api`: `from ..voice.stt import WhisperAPIBackend` — introduced 2026-12-12, merge `27bbeee5` (connectors-standalone). The pin predates the import by 4 days. |
| What the name is used for | The whisper-api STT branch: `backend = WhisperAPIBackend()` then `backend.transcribe(audio_path, language=...)`. The method docstring states the design deliberately: "via the canonical voice.stt backend. No silent fallback: if the cloud path cannot run … this raises an honest error naming the missing piece". The import is deliberate, not incidental. |
| Module's full import list | stdlib + `..core.logging_setup` (L1, top-level) + `..core.audio_convert` (L1, lazy `:556`) + `..voice.stt` (L4, lazy `:475`) + third-party engines (`edge_tts`, `gtts`, `speech_recognition`, `whisper` — unscanned). Max imported layer is 4. |
| Module's role | 728-line `VoiceIntegration` / `STTEngine` / `TTSEngine`: STT (Whisper CLI/API/Google) + TTS (edge-tts/gtts/pyttsx3/ElevenLabs) + Telegram voice send/receive + voice-command recognition. A service composing L4 voice engines — not a low-level adapter. `voice/stt.py` itself describes it as carrying "an older engine (openai-whisper, paid whisper-api, google)". |
| Layers | Importer pinned L1; target `nomorals.voice.stt` L4 (`voice: 4`). `WhisperAPIBackend` is defined only in `voice/stt.py:334` — no lower-layer home exists. |
| Other pins / importers | No other test pins this module's layer. Static importers: `voice/bridge.py:39` (`from ..integrations.voice_integration import VoiceIntegration`, L4) and `integrations/__init__.py:56` (L5). No importer below L4. (`core/audio_convert.py` and `voice/stt.py` mention it only in docstrings.) |
| Re-point / invert the import? | Tested and rejected: the backend lives only at L4; moving the STT engine down would be a module move of the voice organ's engine, out of scope, and the module's whole purpose is composing voice engines. |

**Ruling: the pin is wrong; the import is right.** The module is
genuinely a higher-layer composition, and L4 is the unique layer
satisfying `max_imported (4) <= 4 <= min_importer (4, voice/bridge)`.

**Change:** `"nomorals.integrations.voice_integration": 1 → 4`,
moved out of the "Low-level adapters" block with a comment stating
the role and the pin-rule fit. The import is untouched. No new
violation appears: both static importers sit at or above L4.

### Item 3 — `agency/sourcehealth.py:385` (L3 → L5 `autonomy.knobs`)

| Fact | Evidence |
|---|---|
| Pin text | `"nomorals.agency.sourcehealth": 3` with the comment justifying it by its importers only ("imported by llm/translate (L3) and agents/news (L5)") — introduced 2026-12-10, commit `73e1daf7`. |
| Import line | `nomorals/agency/sourcehealth.py:385`, lazy inside `SourceHealth.__init__`: `from ..autonomy.knobs import knob_int` — introduced 2026-12-12, merge `cca6d2b7`, the same merge that created `autonomy/knobs.py`. The pin predates the import by 2 days. |
| What the name is used for | Reads the three circuit-breaker / pacing thresholds: `sourcehealth_stand_down_after`, `sourcehealth_disable_after`, `sourcehealth_verify_limit` (defaults `STAND_DOWN_AFTER` / `DISABLE_AFTER` / `DEFAULT_VERIFY_LIMIT = 10`; `0` = unlimited — the user-configurable-with-unlimited-as-default convention). Genuine and load-bearing: the thresholds are the module's configurability. |
| Module's full import list | stdlib + `.failures` (`agency.failures`, pinned L1) + that one lazy import. Max imported layer besides knobs is 1. |
| Layers | Importer pinned L3; target `nomorals.autonomy.knobs` L5 by package. |
| Other pins on the module | None. Static importers verified: `llm/translate.py:216,226` (L3, lazy but static AST imports of `SourceHealth`/`SourceSpec`) and `agents/news.py` (L5) — matching the pin comment. Min importer layer is 3. |
| Lower-layer home for `knob_int`? | None — same finding as item 1 (no knob accessor in `core`). |
| Re-pin `sourcehealth` to L5? | Tested and rejected: `llm/translate.py` (L3) statically imports it, so re-pinning would create a NEW L3 → L5 violation. |

**Ruling: the L3 pin is right; the losing side is again the
target's package-implied layer.** Resolved by the same
`autonomy.knobs` L1 pin as item 1: with knobs at L1,
`max_imported (1) <= 3 <= min_importer (3, llm/translate)` holds
and the module's own pin needs no change at all. No production
import was re-pointed, inverted, or moved; no test was added for a
pin change (the pin change itself is the fix, stated honestly —
see Verification).

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | New pin `"nomorals.autonomy.knobs": 1` (+15 comment lines recording the leaf evidence; resolves items 1 and 3). |
| `tests/test_layering.py` | `"nomorals.integrations.voice_integration": 1 → 4` (+14 comment lines recording the role and pin-rule fit; resolves item 2). |
| `tests/test_layering.py` | `"nomorals.organs"` pin comment corrected ("imports nothing" → "imports only the L1 knob leaf…"); layer value unchanged at 1. |
| `ARCHITECTURE.md` | `MODULE_PINS` count 108 → 109 (one-number consequence of the new pin; the count was exact before and after). |

No production file was touched (`git status` shows only these two
files). No shim, no duplication, no behaviour change. `MODULE_PINS`
goes 108 → 109 entries; `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before (base `65c84310`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 78 violations | FAIL — **75 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 3
deleted lines — no other line moved, no new pair appears:
`agency/sourcehealth.py:385`, `integrations/voice_integration.py:475`,
`organs.py:133`. `test_no_upward_imports` still fails — the remaining
75 are class-(b) debt, reported explicitly, not claimed passing.

### Neighbours + own tests

Neighbour set (9 files: `test_layering.py`,
`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`,
`test_world_prosperity.py`, `test_slots_quickstart.py`,
`test_wager_integrity.py`, `test_finance_standalone.py` — 221 tests):

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | 217 / 3 / 1 — **identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

(`test_16_layering_green` in `test_fix17_weaknesses.py` runs
`tests/test_layering.py` as a subprocess and expects it green; it
still fails while the 75 class-(b) violations remain, as before.)

Own test files of the three modules
(`test_agency_sourcehealth.py`, `test_agency_sourcehealth_failures.py`,
`test_integrations_sweep.py`, `test_connectors_standalone.py`,
`test_organ_autonomy.py`, `test_voice_bridge.py`): **164 passed /
0 failed before and after, identical.**

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted` /
`module_layer`): `nomorals.organs` 1, `nomorals.autonomy.knobs` 1,
`nomorals.agency.sourcehealth` 3,
`nomorals.integrations.voice_integration` 4, `nomorals.voice.stt` 4,
`nomorals.voice.bridge` 4, `nomorals.llm.translate` 3,
`nomorals.research.autonomy` 4.

Behaviour probes (no production code changed, so these confirm the
pin-only change disturbed nothing):
- `configure_organ_bus(settings=…)` binds `{'mode': 'persisted',
  'path': '/tmp/x.jsonl'}` from the settings object via `knob_str`;
  `organ_bus_mode()` returns `'persisted'`.
- `SourceHealth(sqlite3 :memory:, settings=…)` reads thresholds
  `3 / 7 / 4` via `knob_int`.
- `STTEngine()._stt_whisper_api(...)` raises the honest
  `RuntimeError: whisper-api STT needs OPENAI_API_KEY set — refusing
  to silently fall back to local whisper` (no key set), i.e. the
  canonical-backend branch still runs through `voice.stt`.

### Ruff on touched files

- Before (base blob): 3 errors — `SIM108` ×2, `SIM102` ×1 (all
  pre-existing, in `imported_nomorals` / `test_public_api_is_declared`).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment lines push them down ~30 lines).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s110/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s110/tmp`.

- Exit code: **0**, single attempt, ~241 s (~4 min).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 92.1GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slice 109. The 8 ✗
  are all "not provisioned/installed on this machine yet — provisions
  on demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s110/doctor.log`.

## Leftovers

### Remaining violations: 75 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The 75 class-(b) redesigns are spelled out in the
slice-109 doc (`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are
for later slices — none was touched here.

### Rejected resolutions (tested, not taken)

- Re-pin `organs` L1 → L5: would create a new L4 → L5 violation
  (`research/autonomy.py:32` statically imports `organs`).
- Re-pin `sourcehealth` L3 → L5: would create a new L3 → L5
  violation (`llm/translate.py:216,226` statically imports it).
- Re-point either knob import at a lower-layer accessor: no knob
  accessor exists in `core`; inlining the resolver would duplicate
  it; moving `knobs.py` into `core` would re-home the cluster
  resolver across 9 importing files.
- Re-point / invert the `voice.stt` import: `WhisperAPIBackend`
  lives only in `voice/stt.py` (L4); moving the engine down is a
  module move, out of scope for a pin adjudication.

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 75 class-(b)
  violations are repaired.

## Files changed

- `tests/test_layering.py` — new `autonomy.knobs` L1 pin + comment;
  `voice_integration` pin 1 → 4 + comment; `organs` pin comment
  corrected (layer value unchanged).
- `ARCHITECTURE.md` — `MODULE_PINS` count 108 → 109.
- `docs/CAPS_SWEEP_SLICE110.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s110/` —
  `upward_violations_before.txt` (78, base),
  `upward_violations_after.txt` (75), `layering_before.txt`,
  `layering_after.txt`, `neighbours_before.txt`,
  `neighbours_after.txt`, `owntests_before.txt`,
  `owntests_after.txt`, `doctor.log`, `nm_home/` (fresh doctor
  home), `ruff_base/` (base blob of `test_layering.py` for the
  ruff before-count).