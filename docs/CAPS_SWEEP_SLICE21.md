# Caps sweep — slice 21 (round 4)

Branch: `feat/games-classes-improve-slice21` (base `5f86a8b`, slice 20).
Registry before: **449 caps** (173 unlimited, 157 protective).
Registry after: **484 caps** (187 unlimited, 163 protective) — **+35**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s21` worktree arrived mid-checkout (the
coordinator's `git worktree add` was still running its hard reset;
the first `git status` showed the familiar 7,713 deleted files).
Waited for the checkout to finish; verified `git status` clean at
`5f86a8b` before touching anything.

## Part 0 — the archive zip-bomb guard fix (slice 20's leftover)

**The bug, reproduced live first** (`/tmp/s21_repro.py`): a 1-entry
zip refused at the default — `ToolError: unzip: archive has 1
entries — over the 0 file cap (zip-bomb guard); refusing to extract`.
`nomorals/tools/archive.py:75` said `MAX_EXTRACT_FILES = 0  # 0 =
unlimited`, but `:161` ran `if len(infos) > MAX_EXTRACT_FILES`
with no `> 0` guard (same for `MAX_EXTRACT_BYTES` at `:166`), so
the default refused *every* archive with ≥1 entry / ≥1 byte.

**The decision — 0 = unlimited stays the default, guards added.**
This was a real design decision, not a drive-by, and it went the
way the code already pointed:

* The Archivist engine underneath (`nomorals/archives.py`) already
  treats 0 as unlimited at *every* enforcement point (`if max_files
  and ...` / `if max_bytes and ...`: `:1017,1055,1127,1148,1200,
  1230,1236,1278,2260,2281`), and its module constants are 0 with
  the comment "env … opts in".
* This module's own comment always said 0 = unlimited, and its
  docstring's "default 2048 / 10000" was stale — the code never had
  those defaults.
* Restoring finite defaults here alone would have contradicted the
  engine's 0 = unlimited defaults and changed the documented
  contract; the user rule is unlimited as the default where safe,
  with protective bounds as an opt-in.

So: the two preflight guards gained the missing `> 0` checks, the
`_env_int` resolution became `register_cap` calls (area
`"archive"`, defaults 0, not protective), the docstring now states
the 0 default and the opt-in (`NM_ARCHIVE_MAX_EXTRACT_FILES=10000`,
`NM_ARCHIVE_MAX_EXTRACT_MB=2048`), and the stale
`test_caps_are_env_overridable` expectations (10000 / 2048 MiB) were
updated to 0 / 0. Zip-slip protection (unsafe entries skipped and
reported) is independent of the caps and is unaffected by 0; the
live byte budget in the Archivist still applies whenever a cap is
set. `nomorals/tools/archive.py` joins `CAP_OWNER_MODULES`.

**Verified end-to-end** (new tests in `tests/test_caps_slice21.py`):
valid archive extracts at the default; a 6-entry archive is refused
with the named zip-bomb error when the file cap is opted in to 5
(and a fat archive when the byte cap is opted in to 100), with
nothing written; explicitly setting either cap to 0 lifts it; and
the old 10000 / 2048 MiB bounds still work as an env opt-in. The
three pre-existing `test_media_pipeline_g3.py` failures from slice
20's baseline are now fixed (see Tests).

## What this slice converted

Per-key probing at the enforcement point first — no limits-table
existed in any of the four packages (slice 20's note), so each
key's 0 semantics were read off its call site. Registration only
everywhere; call sites keep their own resolution, behaviour
unchanged. `_ENV_MAP` already covered every CONTEXT / NOVEL / VOICE
/ ARCHIVE key; the seven SCHEDULER keys were added
(`direct:nomorals/agents/scheduler.py`, the canonical engine;
`nomorals/scheduler/scheduler.py` reads the same keys).

### Part A — 11 CONTEXT caps (+11)

New `CONTEXT_CAPS` table + import-time registration loop in
`nomorals/context/caps.py` (new module, the audio/caps.py pattern),
area `"context"`. All defaults are the finite values the call
sites already used; 0 opts out at the enforcement point:

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_CONTEXT_ALLOCATION_FLOOR` | 16 | `budget.py:126` (0 disables the floor) |
| `NM_CONTEXT_CACHE_BREAKPOINTS` | 4 | `cache.py:181` (0 = breakpoint after every stable block) |
| `NM_CONTEXT_GOALS_MAX` | 8 | `engine.py:1128` via `_capped` (0 = unlimited) |
| `NM_CONTEXT_SKILLS_ROUTE_LIMIT` | 2 | `engine.py:919` (0 = unlimited) |
| `NM_CONTEXT_OUTPUTS_KEPT` | 3 | `engine.py:985` (0 = unlimited) |
| `NM_CONTEXT_OUTPUT_CHARS` | 200 | `engine.py:989` via `_capped_text` |
| `NM_CONTEXT_ARTIFACT_SUMMARY_CHARS` | 240 | `engine.py:1036` via `_capped_text` |
| `NM_CONTEXT_ECHO_MAX_TOKENS` | 200 | `engine.py:852` (`cap > 0` guard) |
| `NM_CONTEXT_PROJECT_ENTRIES_MAX` | 8 | `engine.py:1187` via `_capped` |
| `NM_CONTEXT_PROJECT_VALUE_CHARS` | 160 | `engine.py:1188` via `_capped_text` |
| `NM_CONTEXT_SNAPSHOT_KEEP` | 10 | `snapshots.py:364` (0 = nothing pruned) |

### Part B — 4 NOVEL caps (+4)

`NOVEL_CAPS` table + loop in `nomorals/books/limits.py` (already
an owner module), area `"novel"` — kept out of `ALL_CAPS` so it
does not change `effective_caps()` / the books surface:

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_NOVEL_SEARCH_FETCH` | 0 | `novel_engine.py:320` via `limits.cap` |
| `NM_NOVEL_REPEAT_WINDOW` | 6 | `novel_engine.py:2641` (0 = whole history) |
| `NM_NOVEL_STYLE_SAMPLE` | 30 | `novel_engine.py:3065` (`sample <= 0` = all) |
| `NM_NOVEL_CONTINUE_MAX` | 0 | `agents/partner/runtime_search.py:2173,3643` (only caps when set > 0) |

### Part C — 7 SCHEDULER caps (+7)

`SCHEDULER_CAPS` table + loop in `nomorals/agents/limits.py`
(already an owner module), area `"scheduler"`:

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_SCHEDULER_MIN_INTERVAL_S` | 10.0 | ✓ | `agents/scheduler.py:672` (`floor > 0` guard; busy-loop floor) |
| `NM_SCHEDULER_RESULT_LIMIT` | 2000 | ✓ | `agents/scheduler.py:1325`, `scheduler/scheduler.py:3994` (stored-result storage bound) |
| `NM_SCHEDULER_MIN_TICK_S` | 5.0 | ✓ | `agents/scheduler.py:1067` (`max(min_tick_s, …)`) |
| `NM_SCHEDULER_MIN_WALL_S` | 10.0 | | `agents/scheduler.py:1084` (`max(min_wall_s, …)`) |
| `NM_SCHEDULER_RETRY_DELAY_FLOOR_S` | 10.0 | | `agents/scheduler.py:1990,2408` (`max(floor, delay)`) |
| `NM_SCHEDULER_MAX_INTERVAL_S` | 0.0 | | `agents/scheduler.py:2516` (`ceiling > 0` guard) |
| `NM_SCHEDULER_RUN_HISTORY_LIMIT` | 200 | ✓ | `agents/scheduler.py:4032,4052` (0 skips the trim; storage bound) |

### Part D — 11 VOICE caps (+11)

Registration loop over the existing `_CAPS` table in
`nomorals/voice/standalone.py` (the table already listed all 11
keys with their rules; a `_VOICE_CAP_DEFAULTS` dict supplies the
defaults), area `"voice"`. All ten registered defaults are 0 =
unlimited except the two protective ingest ceilings:

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_VOICE_CACHE_MAX_ENTRIES` | 0 | | `cache.py:367` (`> 0` guard) |
| `NM_VOICE_CACHE_MAX_BYTES` | 0 | | `cache.py:369` (`> 0` guard) |
| `NM_VOICE_SEGMENT_CACHE_MAX_ENTRIES` | 0 | | `efficiency.py:43` (0 = unlimited) |
| `NM_VOICE_FAILURE_LEDGER_MAX` | 0 | | `failures.py` `_max_failures` / `_trim_ledger` (`cap > 0`) — **see the enforcement fix below** |
| `NM_VOICE_LONGFORM_MAX_CHARS` | 0 | | `longform.py:59` (0 = one chunk) |
| `NM_VOICE_LONGFORM_TARGET_CHARS` | 0 | | `longform.py:55` (0 = unlimited) |
| `NM_VOICE_NOTE_MAX_CHARS` | 0 | | `pingpong.py:238` (`if _cap and …`) |
| `NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES` | 0 | | `livekit_call.py:193` (0 = unbounded) |
| `NM_VOICE_PIPER_MAX_LOADED` | 0 | | `lifecycle.py:187` (`max_loaded > 0`) |
| `NM_VOICE_MAX_AUDIO_BYTES` | 256 MiB | ✓ | `model_files.py:200` (`if max_bytes and size > max_bytes`) |
| `NM_VOICE_MAX_MODEL_BYTES` | 2 GiB | ✓ | `model_files.py:200` (same gate) |

### Part E — enforcement fix found while probing VOICE

`nomorals/voice/failures.py` defined `_max_failures()` **twice**:
the first read `NM_VOICE_FAILURE_LEDGER_MAX`, the second (added
by the core round) read `NM_CORE_FAILURES_MAX_ENTRIES` and
shadowed the first — so the voice key was never enforced and the
ledger grew unbounded. `test_failure_ledger_unlimited_then_bounded`
failed `6 != 2` on the pristine base (verified in the
`nomorals-2.0-gc-s21-base` worktree at `5f86a8b`). Fixed by
merging the two definitions: the voice-specific key wins when set,
otherwise the core-wide backstop applies — the same two-tier shape
the triggers ledger uses (`config.failure_ledger_max()` at record
time plus the core trim). A sibling sweep found no other
`failures.py` with a duplicate definition (all 60+ others define
`_max_failures` once). Regression test in
`tests/test_caps_slice21.py` covers both tiers.

### Part F — wiring

- `CAP_OWNER_MODULES` gains `nomorals.tools.archive`,
  `nomorals.context.caps`, `nomorals.voice.standalone`
  (`nomorals.books.limits` and `nomorals.agents.limits` were
  already there). Slice 19's guard test (every `register_cap`
  call site must be an owner module) stays green.
- `_ENV_MAP` gains the 7 `NM_SCHEDULER_*` entries
  (`direct:nomorals/agents/scheduler.py`).

## Exclusion list (verified, with evidence)

35 keys probed and deliberately not registered — the registry
contract is "0 = unlimited", and registering any of these would lie.

**`0` does not mean unlimited (slice-13 finance precedent):**
- `NM_CONTEXT_COMPACT_KEEP_LAST_N` — 0 keeps nothing verbatim
  (`context/engine.py` compact docstring).
- `NM_CONTEXT_COMPACT_SUMMARY_TOKENS` — 0 means "auto" (a quarter
  of the older span, min 64 tokens; `engine.py:709-712`).
- `NM_NOVEL_SEARCH_ENRICH` (default −1) — 0 disables enrichment
  outright (`novel_engine.py:392-394`); −1 = enrich all.
- `NM_NOVEL_AI_TELLS_MAX_PER_1K` (20.0) — `tells_limit >= 0` gates
  the check (`novel_engine.py:2171`); 0 is the strictest (zero
  tells allowed), negative disables.
- `NM_NOVEL_QA_ATTEMPTS` (2) — budget is −1 = unlimited, 0 = zero
  rework attempts (`novel_engine.py:2369-2390,2565`).
- `NM_SCHEDULER_WALL_S` (300.0) — 0 is clamped by MIN_WALL_S
  (`agents/scheduler.py:1084`: `max(min_wall_s, …)`), not unlimited.
- `NM_SCHEDULER_MAX_CONCURRENT` (2) — `max(1, …)`
  (`agents/scheduler.py:1074`); a parallelism count, like
  `NM_NOVEL_SEARCH_WORKERS` (8, `max(1, …)`).

**Thresholds, not caps (slice-20 SCAM/RETRIEVAL precedent):**
- `NM_NOVEL_CLEAR_SCORE` (0.8) / `NM_NOVEL_CLEAR_MARGIN` (0.15),
  `NM_NOVEL_TENSION_MIN` (0.35), `NM_NOVEL_REPEAT_MAX` (0.35),
  `NM_NOVEL_VOICE_DRIFT_MAX` (0.75), `NM_NOVEL_HUMAN_LIKENESS_MIN`
  (0.55) — score floors/ceilings; 0 loosens or tightens the
  verdict, never lifts a bound.
- `NM_SCHEDULER_CLAIM_STALE_S` (300.0) / `NM_SCHEDULER_MISSED_GRACE_S`
  (300.0) — staleness/grace thresholds; 0 means "any age is stale"
  / "no grace".

**Sizing knobs / multipliers / counts, not bounds:**
- `NM_NOVEL_WORDS` (1500, `max(100, …)`), `NM_NOVEL_ARC_CHAPTERS`
  (10, `max(1, …)`), `NM_NOVEL_EXTENDED_FACTOR` (a multiplier).

**Cadences (slice-20 `NM_TRIGGER_WATCH_CADENCE` precedent):**
- `NM_SCHEDULER_TICK_S` (60.0), `NM_SCHEDULER_REDELIVER_S` (120.0).

**No single numeric default (slice-20 `NM_AUDIO_SUBPROCESS_TIMEOUT_S`
precedent):**
- `NM_SCHEDULER_DETACHED_CAP` — unset means profile-adapted
  (termux 2 / laptop 4 / else 8, `max(…, 2 * max_concurrent)`);
  0 = unlimited when explicitly set
  (`agents/scheduler.py:1021-1033,1075-1079`).
- `NM_SCHEDULER_DUE_BATCH` — unset means 128 (unified) or 32/128
  by profile (legacy); 0 = one unbounded query when explicitly set
  (`agents/scheduler.py:1038-1045`,
  `scheduler/scheduler.py:775-781,2479-2481`).

**Not caps at all:**
- `NM_CONTEXT_BRAIN_BUDGET` ("compress") — a mode string.
- `NM_NOVEL_SOURCES` — a source-pool flag string.
- `NM_SCHEDULER_ENABLED` (boolean), `NM_SCHEDULER_TOOL_GRANT_MODE`
  (mode string).
- `NM_VOICE_CACHE_DIR` (a path), `NM_VOICE_PUBLIC` /
  `NM_VOICE_PRIVATE` (voice names), `NM_VOICE_TTS_PROVIDER` /
  `NM_VOICE_TTS_ENGINE` / `NM_VOICE_STT_PROVIDER` /
  `NM_VOICE_STT_MODEL` (provider/engine names),
  `NM_VOICE_BUNDLE_SECRET` (a secret).

## What is left for later slices

- **Cap-like env knobs still unregistered** (same token-filter
  script run on base and branch, `/tmp/s21_measure.py`: 397 →
  **364** after this slice's 35 conversions — the other 2
  conversions, `NM_CONTEXT_CACHE_BREAKPOINTS` and
  `NM_CONTEXT_OUTPUTS_KEPT`, fall outside the filter's tokens;
  the filter is wider than slice 20's, so the two numbers are not
  directly comparable with its 306). Next targets, already scoped:
  RETRIEVAL 8 / ARENA 7 / CAPTCHA 7 / MEMORY 7 / PROPERTY 7 /
  SEARCH 7 / SKILL 7 / STORAGE 7 / ADAPTIVE 6 / LLM 6 / POWER 6 /
  TRAIN 6 — same treatment. The precise `env_limit`/`env_float`
  scan remainder (RESOURCE 19 throttles/thresholds, RETRIEVAL 4
  ranking params, SCAM 3 thresholds, plus the slice-19 CORE
  exclusions) stands.
- **354 enforced hardcoded constants** (slice 19's AST scan, not
  re-measured this slice).
- **91 legacy constants** (definition only, no code use).
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- Pre-existing failures found on the base and **not** fixed here
  (verified identical on pristine `5f86a8b` in the
  `nomorals-2.0-gc-s21-base` worktree): the 4 scheduler-truth /
  unified-scheduler failures and the 13-finding voice error-scan
  failure in `test_voice_failures.py` (E10x findings in
  `voice/cache.py`, `livekit_call.py`, `model_bundle.py`,
  `rvc_runtime/`, `vits/` — none in files this slice touched).
  The voice failure-ledger shadowing *was* fixed here because it
  is this slice's own cluster and its registered cap's enforcement.

## Tests

New: `tests/test_caps_slice21.py` — 21 tests (registry totals,
per-table registration, owner-module coverage, `_ENV_MAP`
coverage for the 37 new keys, the 35-key exclusion list, the
archive fix: valid extract at default, bomb refused when capped,
0 lifts the cap, protective-bounds env opt-in; enforcement probes
for context `_capped`/cache-plan, scheduler interval floor +
result truncation, voice lifecycle/longform/ingest policy, novel
search-fetch cap, and the voice failure-ledger regression).

Updated: `tests/test_media_pipeline_g3.py::test_caps_are_env_overridable`
(stale 10000 / 2048 MiB defaults → 0 / 0); totals +
`EXPECTED_AREAS` in `tests/test_caps_slice13.py`,
`tests/test_caps_slice19.py` (also the caps-view counts:
`+409 more` → `+444 more`, `+447 more` → `+482 more`, counts
449 → 484), `tests/test_caps_slice20.py`.

Affected suites, branch vs pristine-`5f86a8b` baseline (same files;
pytest under `~/.venv-s10/bin/python`):
- Cap suites (`test_caps_slice21/13/19/20`, `test_core_caps_round`,
  `test_media_caps`, `test_config_mapping`, `test_media_pipeline_g3`):
  baseline 152 test cases — 149 passed, **3 failed + 5 subfailed** (all
  the pre-existing archive 0-cap failures); branch **173 test cases
  (+21 new slice-21 tests), 0 failed** — the 3 baseline failures are
  fixed by the archive guard fix. The final combined run with
  `test_voice_standalone.py` shows **194 dots, 0 failed** (test cases
  plus g3 subtests).
- Wide suites (context engine/budget/compress/standalone-round,
  books limits, novel engine, scheduler deep/surfaces/truth/
  gapfix-claim/gapfix-unified/oom-bounds, archive unification/
  depth/gapfix/life, slice17 books): branch **275 tests — 271
  passed, 4 failed**; the 4 failures are identical on the pristine
  base (`test_pass71_scheduler_truth` ×1,
  `test_gapfix_unified_scheduler` ×3), pre-existing, untouched by
  this slice.
- Voice standalone + slice21: branch **38 passed, 0 failed**
  (includes the previously failing
  `test_failure_ledger_unlimited_then_bounded`, fixed by the
  `_max_failures` merge).
- `test_voice_failures.py::test_error_scan_subsystem_clean`: fails
  identically on branch and base (13 pre-existing E10x findings);
  not fixed here — see "left for later slices".

## Boot probe

`NM_HOME=<fresh dir> python3 -m nomorals core caps` → exit 0 in
~7 s, header `caps: 484 · unlimited: 187 · protective: 163`.
`--json` agrees (484/187/163) and the new keys
(`NM_ARCHIVE_MAX_EXTRACT_FILES`, `NM_CONTEXT_GOALS_MAX`,
`NM_NOVEL_CONTINUE_MAX`, `NM_SCHEDULER_RESULT_LIMIT`,
`NM_VOICE_FAILURE_LEDGER_MAX`) are present. The only stderr is
the pre-existing "no llm.provider configured — SCRIPTED MOCK
provider" warning (isolated home, no provider configured).
"Devon: ready" was **not** observed and is not claimed — the caps
command does not print it.
