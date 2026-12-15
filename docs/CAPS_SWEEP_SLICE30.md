# Caps sweep, slice 30 — remaining enforced constants (round 8) + pre-existing cap contradictions

Branch `feat/games-classes-improve-slice30`, worktree
`~/workspace/nomorals-2.0-gc-s30`, base `9358718` on
`feat/games-classes-improve-slice29` (slices 1–29). Commit on the
branch only; do not merge to main; do not push yet.

## Worktree incident

The worktree arrived with 7,739 deleted files and `index.lock` held
because the parent's `git worktree add` / `git reset --hard` was
still running. Waited for it to finish; verified clean at `9358718`,
branch `feat/games-classes-improve-slice30`, 0 modified files before
edits.

Mid-slice the VM restarted: the background focused-batch run was
killed mid-flight (its exec-log is empty, the pytest log truncated
mid-line) and the system site-packages were wiped — `pytest` 9.2.0
was gone (`/usr/local/lib/python3.12/dist-packages` empty).
`nomorals` itself still imports (zero mandatory third-party deps).
Reinstalled `pytest` 8.4.2 to `~/.local` (`pip install
--break-system-packages --user`); the user site is disabled for
root (`site.ENABLE_USER_SITE` is `False`), so all post-restart runs
use `PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`.
The cap-suites result (438 passed) was recorded pre-restart under
pytest 9.2.0; the contradiction files were re-run post-restart
under 8.4.2 and pass (63 tests). One exec during batch 1b returned
a `userConfirmationRequired` / timed-out flag after the run had
already completed and delivered its output; nothing was retried on
that flag — the baseline check that followed is a different command
in a different worktree, and it ran without any flag.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python3 -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 867 | **892** |
| Unlimited (default 0) | 219 | **224** |
| Protective | 258 | **263** |
| Union scan total / enforced / legacy | 387 / 262 / 125 | **364 / 239 / 125** |
| Slice-19-shape scan total / enforced / legacy | 201 / 131 / 70 | **198 / 128 / 70** |
| `_ENV_MAP` size | 1430 | **1454** (+25 − 1) |

Area changes: storage 3 → 10, immune 0 → 5, api 0 → 5, llm 3 → 4,
workspace 0 → 5, codews 8 → 10. No registry key was removed.

The union enforced count drops by 23, not 25: the 2 man-corpus
literals were inline `[:2000]` / `[:1000]`, never module constants,
so they never entered the scan. Legacy is unchanged in both scans
(125 / 70) — no new legacy constants, none deleted in this slice.
The scan is trend only; the registry diff (exactly 25 new keys, 0
removed) is the authoritative count.

## Conversions (25 new registry keys)

### Storage (7)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_STORAGE_ARTIFACT_MAX_INDEX_BODY_BYTES` | `storage.artifacts._MAX_INDEX_BODY_BYTES` | 4,000,000 | yes | Enforcement already 0-guarded; constructor params / settings override still exist; there are no `artifact_max_index_body_bytes` settings fields in `config.py`, so that path was aspirational — env now supplies the import-time constructor default. |
| `NM_STORAGE_ARTIFACT_MAX_INDEX_TEXT_CHARS` | `storage.artifacts._MAX_INDEX_TEXT_CHARS` | 1,000,000 | yes | Enforcement already 0-guarded. |
| `NM_STORAGE_KV_MAX_SCAN` | `storage.kv._MAX_SCAN` | 100,000 | yes | Enforcement fixed (see 0-traps). |
| `NM_STORAGE_PARITY_MAX_REPORTED` | `storage.parity._MAX_REPORTED` | 50 | no | Enforcement already 0-safe in both parity paths; docstring already said `max_reported=0` reports every divergent id. |
| `NM_STORAGE_ROUTER_TELEMETRY_MAX_ERROR_LEN` | `storage.router_telemetry._MAX_ERROR_LEN` | 500 | no | Added `_clip_error()` helper; bare `[:_MAX_ERROR_LEN]` slices replaced at both sites so 0 keeps the whole text. A separate inline `goal[:200]` was left untouched as a non-scan inline literal / leftover. |
| `NM_STORAGE_SHARE_LOG_MAX` | `storage.share.SHARE_LOG_MAX` | 200 | no | `_save()` now uses `tail(journal, SHARE_LOG_MAX)`; `_log()` now uses `trim_inplace(journal, SHARE_LOG_MAX)`. |
| `NM_STORAGE_DB_INLINE_RESTART_MAX` | `storage.db._INLINE_RESTART_MAX` | 3 | yes | Guard changed to `if _INLINE_RESTART_MAX and len(restarts) >= _INLINE_RESTART_MAX`. Comment warns 0 removes the hot-restart-loop guard by owner choice. Sibling `_LOCK_RETRY_MAX_DELAY_S = 2.0` excluded as a backoff ceiling (slice-28 `_DISPATCH_MAX_BACKOFF_S` precedent). |

### Immune (5)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_IMMUNE_CHAT_MAX_LEARN_PER_SCAN` | `immune.chat._MAX_LEARN_PER_SCAN` | 3 | no | Guard changed to `if _MAX_LEARN_PER_SCAN and learned >= _MAX_LEARN_PER_SCAN`. |
| `NM_IMMUNE_FEED_MAX_DETAIL_CITATIONS` | `immune.feeds._MAX_DETAIL_CITATIONS` | 10 | no | `group[:_MAX_DETAIL_CITATIONS]` replaced with `take(group, _MAX_DETAIL_CITATIONS)`. |
| `NM_IMMUNE_POLICE_CANCER_MAX_PROCESSES` | `immune.police.CANCER_MAX_PROCESSES` | 100 | no | Guard changed to `if CANCER_MAX_PROCESSES and spawned >= CANCER_MAX_PROCESSES`. Protective is `False` because this is a detection threshold; the enforcement it triggers is what bounds the runaway. Sibling hardcoded rule `spawned >= 20 and growth >= 3` left as a threshold, not converted. `FEVER_MAX_SECONDS = 3600` excluded as duration/timeout-like. |
| `NM_IMMUNE_WIRING_MAX_RECEIPTS` | `immune.wiring._MAX_RECEIPTS` | 100 | no | `del self.receipts[:-_MAX_RECEIPTS]` replaced with `trim_inplace(...)`. |
| `NM_IMMUNE_WIRING_MAX_ANNOUNCEMENTS` | `immune.wiring._MAX_ANNOUNCEMENTS` | 20 | no | Both announcement trims replaced with `trim_inplace(...)`. |

### API (5; all default 0, protective False)

| Key | Module constant |
| --- | --- |
| `NM_API_MAX_BODY_BYTES` | `api.server.DEFAULT_MAX_BODY_BYTES` |
| `NM_API_MAX_JSON_DEPTH` | `api.server.DEFAULT_MAX_JSON_DEPTH` |
| `NM_API_MAX_JSON_STRING_LEN` | `api.server.DEFAULT_MAX_JSON_STRING_LEN` |
| `NM_API_MAX_JSON_TOTAL_STRING_BYTES` | `api.server.DEFAULT_MAX_JSON_TOTAL_STRING_BYTES` |
| `NM_API_MAX_JSON_ELEMENTS` | `api.server.DEFAULT_MAX_JSON_ELEMENTS` |

No enforcement changes needed; verified: `_read_capped(cap)`
treats `cap <= 0` as unlimited, `_json_limit_error()` guards
every check with cap truthiness, body-length checks use
`if server.max_body_bytes and ...`. Protective is `False`
because defaults are already 0 = unlimited. A separate settings
layer remains: `settings.api.max_body_mb` defaults to 64 in
`config.py`; constructor `max_body_bytes=None` uses settings
first, else `DEFAULT_MAX_BODY_BYTES`. The env knob therefore
flows through when no settings override supplies a body cap.

### LLM (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_LLM_JUDGE_MAX_TOKENS` | `llm.adjudicate._JUDGE_MAX_TOKENS` | 600 | no | Added `_judge_params()` helper; both judge call sites use it. Exact 0 semantics: **no judge-specific budget** — the helper omits `max_tokens`, so the `SamplingParams` default 1024 applies. It does **not** pass `max_tokens=0` to a provider (which would return nothing), and it is not literally provider-unlimited: the provider limit and `NM_LLM_MAX_TOKENS_CAP` still apply downstream. `NM_LLM_MAX_TOKENS_CAP` was already registered via `nomorals/llm/caps.py` (default 0); not re-registered. |

### Workspace (5)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_WORKSPACE_ROOM_MAX_DECISIONS` | `workspace.rooms._MAX_DECISIONS` | 100 | no | Registration-only: `max_decisions()` already read env at call time; enforcement already `if _cap:` guarded. |
| `NM_WORKSPACE_ROOM_MAX_SLUG` | `workspace.rooms._MAX_SLUG` | 60 | no | `slugify()` avoids the `s[:0]` empty-slug fallback at 0; dedup suffix site fixed (see 0-traps). Separate inline `title[:200]` left as a non-scan leftover. |
| `NM_WORKSPACE_MAX_RESTARTS` | `workspace.vcpu.MAX_RESTARTS` | 3 | yes | Registration-only: `max_restarts()` already read env at call time; crash site already `if _cap and self._restarts >= _cap`. |
| `NM_WORKSPACE_SCALE_UP_STEP` | `workspace.workspace._SCALE_UP_MAX_STEP` | 2 | no | Resolvers changed from `max(1, ...)` to `max(0, ...)`; previously env 0 meant step 1, not unlimited. Autoscale enforcement fixed (see 0-traps). |
| `NM_WORKSPACE_SCALE_DOWN_STEP` | `workspace.workspace._SCALE_DOWN_MAX_STEP` | 1 | no | Same as scale-up. |

Existing `tests/test_craft_webgames_standalone.py` already covers
resolver values 5/3, `max_restarts()` 0, and `max_decisions()` 0;
no existing test pinned scale-step 0 → 1.

### Codews (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_CODEWS_MAN_DESCRIPTION_MAX_CHARS` | `codews.man_corpus._MAX_DESCRIPTION_CHARS` | 2000 | no | Replaced the inline `[:2000]` literal; added `_clip(text, cap)` returning the whole text at 0; existing `_excerpt()` left as-is. |
| `NM_CODEWS_MAN_SYNOPSIS_MAX_CHARS` | `codews.man_corpus._MAX_SYNOPSIS_CHARS` | 1000 | no | Replaced the inline `[:1000]` literal. Synopsis is not stored as a page attribute — it is folded into `page.text`, so the behavioural test counts characters in `page.text`. |

## Pre-existing contradictions resolved (4)

### 1. `NM_MEDIA_TIMING_MAX_SAMPLES` — registered 0 vs legacy 50

Decision: keep the registered default 0 (keep all); fix the test
instead of changing the default.

- `nomorals/media/caps.py` deliberately documents `0 = keep
  all; old code silently dropped samples past 50`.
- `tests/test_caps_slice6.py::test_timing_samples_unlimited_by_default`
  explicitly pins unlimited-by-default.
- The older ring test pins ring behaviour, not necessarily the
  default. Changing the default to 50 would have churned registry
  totals across 12 cap test files.

Edits: `tests/test_gapfix_gpu_route_timing.py::test_ring_cap_keeps_newest`
now sets `NM_MEDIA_TIMING_MAX_SAMPLES=50` via `patch.dict` and
proves the ring keeps the newest 50, then sets the knob to 0 and
proves all 60 samples are kept. `nomorals/media/imggen/timing.py`
docstring updated to "last `NM_MEDIA_TIMING_MAX_SAMPLES`
durations, 0 = keep all"; `MAX_SAMPLES = 50` remains as a legacy
label (slice-29 dead-constant guard keeps it in the kept-12 list).

### 2. `NM_MASTODON_TOKEN` — in `_ENV_MAP`, tests expect removal

Removed `"NM_MASTODON_TOKEN": "direct:nomorals/social/__init__.py"`
from `_ENV_MAP` in `nomorals/core/config.py`. Evidence: the only
code mention was a docstring example in `nomorals/social/__init__.py`
showing the generic `credentials="env:NM_MASTODON_TOKEN"` Account
credential reference; adapters take credentials from Account
objects, and no code reads it as a config knob. Both previously
failing tests pass now (`test_config_env.py::test_removed_dead_knobs_resolve_to_none`,
`test_deadthings_jobs.py::test_d8_dead_social_and_partner_knobs_are_unknown`).

### 3. `memory.recall_limit = 0` — `_validate` contradiction

`nomorals/core/config.py`: removed the contradictory `_validate`
check `if settings.memory.recall_limit < 1`; kept
`if settings.memory.recall_limit < 0` with message
`memory.recall_limit must be >= 0 (0 = unlimited)`, and added the
field comment `recall_limit: int = 12 # 0 = unlimited (recall ranks
everything)`. During the edit the unrelated
`backup.interval_seconds < 0` check was accidentally removed, then
immediately restored and verified in context; it is present.

`nomorals/memory/manager.py`: added `_UNLIMITED_LIMIT = 10 ** 9`;
`MemoryManager.recall()` and `MemoryManager._recent()` translate
`limit == 0` to it (after `limit = limit or self.limit`). Before
the fix, 0 at enforcement meant `[:0]` / SQL `LIMIT 0` — recall
nothing — despite documented 0 = unlimited. Sentinel precedent
already exists in the same file (`10**9` fetch and `10**18`
core-chars fetch).

### 4. `'\k'` SyntaxWarning — `media_edit/captions.py:243`

Docstring changed from `{\kf}` to `{\\kf}` in source. Verified by
compiling the file with warnings recorded: no `SyntaxWarning`s
remain. Pinned by a test in `tests/test_caps_slice30.py`.

## 0-semantics traps found and fixed

Every 0 semantic was verified at its enforcement point, never
assumed:

- **KV scan** (`storage/kv.py`): `find(limit=0)` would be SQL
  `LIMIT 0`, while `limit=None` reads all — `namespaces()` now
  passes `limit=_MAX_SCAN or None`. `scan_cursor()` / `keys()` /
  `scan()` changed from `min(max(1, n), _MAX_SCAN)` to floor first,
  then clamp only `if _MAX_SCAN`.
- **Share journal** (`storage/share.py`): old 0 traps — `[-0:]`
  accidentally returned everything in `_save`, while
  `del journal[:len - 0]` deleted everything in `_log`. Both now
  go through `tail()` / `trim_inplace()`.
- **DB inline restarts** (`storage/db.py`): `0` meant
  `len(restarts) >= 0`, always true, so restarts were disabled
  rather than unlimited. Guard is now `if _INLINE_RESTART_MAX
  and ...`.
- **Immune learn-per-scan** (`immune/chat.py`): `0` meant
  `learned >= 0`, always true, so nothing was ever learned.
  Guard is now `if _MAX_LEARN_PER_SCAN and ...`.
- **Immune cancer threshold** (`immune/police.py`): `0` meant
  `spawned >= 0`, always true, so everything counted as cancer.
  Guard is now `if CANCER_MAX_PROCESSES and ...`; the explicit
  `unbounded` flag still trips at 0.
- **Immune wiring** (`immune/wiring.py`): old `del x[:-0]`
  deleted nothing only accidentally because `-0 == 0`; now
  explicit via `trim_inplace()`.
- **Room slug** (`workspace/rooms.py`): `s[:0]` empty-slug
  fallback at 0; dedup site `base[:0 - len(suffix)]` chopped the
  tail. At 0 the full slug stands and the suffix appends whole.
  (Also found while testing: the capped slug strips a trailing
  separator, so an 80-char title caps to 59, not 60, when the
  60th char is a separator — the test pins 59/60, not 60/60.)
- **Autoscale steps** (`workspace/workspace.py`): resolvers used
  `max(1, ...)`, so env 0 meant step 1. Now `max(0, ...)`; the
  tick treats 0 as "no per-decision rate limit" (scale-up: whole
  desired jump; scale-down: shrink to `min_vcpus`).
- **Judge tokens** (`llm/adjudicate.py`): 0 omits `max_tokens`
  (provider default 1024), never passes 0 to a provider.
- **Artifact indexing** (`storage/artifacts.py`): enforcement
  was already 0-guarded; verified by test (10-byte body cap
  skips, 0 indexes whole; text cap clips at 500, whole at 0).
- **Parity / router telemetry / API**: verified 0-safe by
  inspection and test (parity reports all divergent ids at 0;
  error text kept whole at 0; JSON/body checks all pass at 0).

## Design decisions (no new registry key)

- **Books**: no new keys. `_FETCH_MAX_BYTES`,
  `_FEED_SEEN_CAP`, `_MAX_PASSAGE_BYTES` in
  `nomorals/books/library.py` are monkeypatch seams over already
  registered knobs (`NM_BOOKS_FETCH_MAX_BYTES` default 0,
  `NM_BOOKS_FEED_SEEN` default 0, `NM_BOOKS_PASSAGE_BYTES`
  default 15,000,000 protective). `_FETCH_TIMEOUT = 30.0` is a
  timeout; `TURN_RECALL_MIN` / `CHARACTER_RECALL_MIN = 0.5` are
  thresholds.
- **Visuals**: no new keys. Bridge/flight constants are already
  env-driven and registered via `nomorals/visuals/limits.py`
  (`NM_VISUALS_BRIDGE_MAX_BODY_BYTES`,
  `NM_VISUALS_BRIDGE_RATE_REQUESTS`,
  `NM_VISUALS_BRIDGE_RATE_WINDOW_S`,
  `NM_VISUALS_FLIGHT_MAX_DURATION_S`,
  `NM_VISUALS_FLIGHT_MAX_ARC_PX`, plus flight min-duration /
  speed keys).
- **LLM exclusions**: `_LORA_MAX_BASE_FRACTION = 0.4` is a
  RAM-fit fraction threshold (0 would mean LoRA never loads, not
  unlimited); `_PROBE_TTL = 60.0` is a TTL;
  `_IN_LEG_RETRY_AFTER_MAX_S = 5.0` is a retry-window bound;
  `llm/swallow_failures.py._MAX_FAILURES = 0` is covered by
  registered `NM_CORE_FAILURES_MAX_ENTRIES`.
- **Storage/immune/workspace siblings**: backoff ceilings
  (`_LOCK_RETRY_MAX_DELAY_S`), durations/timeouts
  (`FEVER_MAX_SECONDS`), detection thresholds (the hardcoded
  `spawned >= 20 and growth >= 3` rule), and fractions — not
  caps.

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`): +15
  modules — `nomorals.storage.artifacts`, `.kv`, `.parity`,
  `.router_telemetry`, `.share`, `.db`,
  `nomorals.immune.chat`, `.feeds`, `.police`, `.wiring`,
  `nomorals.api.server`, `nomorals.llm.adjudicate`,
  `nomorals.workspace.rooms`, `.vcpu`, `.workspace`. (The tuple
  already contained duplicates from earlier slices; membership
  is what the guard checks.)
- `_ENV_MAP` (`nomorals/core/config.py`): +25 `direct:` entries
  (API keys after `NM_AGENT_MODES_STORE`; codews man keys before
  `NM_CODEWS_MAX_COMMAND_CHARS`; immune keys inside the existing
  immune group; `NM_LLM_JUDGE_MAX_TOKENS` after cassette keys,
  before `NM_LLM_MAX_TOKENS_CAP`; storage keys before
  `NM_STUDIO_MAX_APPS`; workspace keys appended at the end after
  the slice-appended `NM_AGENTS_*` tail block), −1 Mastodon
  entry. Net +24 → size 1454 (verified live).
- Prior cap test files updated (12): `tests/test_caps_slice13.py`,
  `test_caps_slice19.py`, `test_caps_slice20.py` …
  `test_caps_slice29.py` — counts 867 → 892, unlimited 219 →
  224, protective 258 → 263 (unchanged), `EXPECTED_AREAS`:
  storage 3 → 10, llm 3 → 4, codews 8 → 10, added api 5,
  immune 5, workspace 5. Every updated `EXPECTED_AREAS` sums to
  892 across 56 areas. Historical docstrings mentioning older
  totals were intentionally left alone; only assertions and area
  dicts changed. One stale count was missed in the first pass and
  caught by the suite run: `test_caps_slice19.py::test_caps_show_small_number`
  expected `… +865 more` (867 − 2); fixed to `+890 more`
  (892 − 2). Grepped the whole `tests/` tree: no other tests pin
  old registry totals, `_ENV_MAP` size, or `CAP_OWNER_MODULES`
  length.

## Tests

New file `tests/test_caps_slice30.py` (26 tests), mirroring
`tests/test_caps_slice29.py`:

- Registry totals / all 25 specs registered with right
  defaults/areas/protective flags/modules / all 25 keys in
  `_ENV_MAP` with `direct:` values / owner modules cover slice
  30 / every knob resolves default / env override / 0 via
  `cap_value`.
- Fresh-interpreter subprocess probes for module constants at
  `default + 1` and at 0 (all slice-30 defaults are ints, so
  `default + 1` is safe).
- Behavioural 0-probes (in-process `monkeypatch.setattr` on
  module constants; resolver-based keys via `monkeypatch.setenv`):
  KV scan keys/cursor/namespaces, parity max-reported, router
  telemetry error length, share journal (memory + on-disk),
  DB inline-restart guard, immune learn-per-scan, feed detail
  citations, cancer threshold, wiring receipts/announcements,
  API JSON limits + body read, judge params, room slugs
  (including the 59-char truncation quirk), workspace resolvers,
  man-corpus description/synopsis, artifact index caps,
  recall-limit-0 (empty-query recall returns all 3 memories;
  scored recall finds its match).
- Contradiction pins: `NM_MASTODON_TOKEN` resolves to `None`;
  `captions.py` compiles with no `SyntaxWarning`.

Results (logs in `~/workspace/cap-sweep-scratch/s30/`):

| Suite | Result |
| --- | --- |
| Cap suites, slices 6/13/19–30 (`cap_suites_after.log`) | **438 passed, exit 0** (baseline 412 for slices 6/13/19–29; +26 new slice-30 tests). Run pre-restart under pytest 9.2.0. |
| Slice-30 file alone | 26 passed. |
| Contradiction files (`test_gapfix_gpu_route_timing.py`, `test_config_env.py`, `test_core_surfaces_round.py`) | **63 passed, exit 0** — re-run post-restart under pytest 8.4.2. The four baseline contradiction failures from slice start are all fixed. |
| Focused batch 1a — storage (`test_storage_sweep`, `test_storage`, `test_storage_failures`, `test_gapfix_share`, `test_artifacts`, `test_docstore`) | 9 failed, all reproduced identically on base `9358718` (see below). |
| Focused batch 1b — immune/api/llm (`test_immune_system`, `test_immune_wiring`, `test_immune_wiring_failures`, `test_immune_pass28`, `test_api_server_failures`, `test_api_surface`, `test_api_sweep`, `test_llm_adjudicate`, `test_llm_adjudicate_failures`) | 5 failed, all in `test_api_sweep.py`, all reproduced identically on base. |
| Focused batch 2 — workspace/codews/memory (`test_rooms`, `test_workspace_rooms_failures`, `test_workspace_vcpu_failures`, `test_workspace_sweep`, `test_codews_sweep`, `test_codews_k`, `test_memory_manager_failures`, `test_memory_sweep`, `test_craft_webgames_standalone`, `test_deadthings_jobs`) | 4 failed, all in `test_memory_manager_failures.py`, all reproduced identically on base. |

Baselines were run in the existing `~/workspace/nomorals-2.0-gc-s29`
worktree (clean at `9358718`, apart from an untracked
`nomorals/games/data/ghosts/` directory) — no stash was used
anywhere in this slice.

## Wide-suite comparison (focused batches — pre-existing failures)

All 18 focused-batch failures reproduce identically on base
`9358718`; none is a slice-30 regression. The pre-restart
interrupted batch-1 run showed the same failure clusters (5
consecutive F's, then single F's) before the restart.

| Failure | Symptom | Slice-30 relation |
| --- | --- | --- |
| `test_storage.py::TestLockRetry` (5 tests) | `flaky.calls == 0` — the patched connection is never called; `StorageError` not raised after max attempts | None — the retry loop in `Database.execute` was not touched (db.py diff is only the import + inline-restart guard). |
| `test_storage_failures.py::test_ledger_bounded` | 250 failures recorded, `recent_failures(1000)` returns 250, expected 200 | None — failure-ledger module untouched. Same 200-cap question as the memory store below. |
| `test_storage_failures.py::test_scan_storage_subsystem_clean` | 6 error-scan findings: `backup.py:670,819 [E103]`, `blob.py:130 [E102]`, `db.py:324 [E103], 348 [E102]`, `vectors.py:423 [E104]` | None in files/lines touched by slice 30 (db.py findings are at pre-existing silent sites; line numbers shifted +6 from the added import + register block). |
| `test_gapfix_share.py::TickTests::test_job_shape_and_ensure` | second `ensure_share_job` returns a new dict (`status: unchanged`) instead of the identical first object | None — `ensure_share_job` untouched (share.py diff is only journal trimming). |
| `test_gapfix_share.py::ChatRegistrationTests::test_registered_everywhere_owner_only` | `len(PUBLIC_COMMANDS)` is 335, test expects 321 | Drift pin — 14 commands added since the pin was written; no commands added in slice 30. |
| `test_api_sweep.py` (5 tests) | `ValidationError: tool 'read_notes': empty capability` at `nomorals/tools/registry.py:3140` | None — tool-registry capability validation; `api/server.py` diff is only the five `DEFAULT_MAX_*` constants. |
| `test_memory_manager_failures.py` (4 tests) | `fs.Store("memory").save(_entries(250), 250)` then load returns 250 entries, expected 200 | None — the failure disk store is untouched; `memory/manager.py` diff is only `recall()` / `_recent()` 0-translation. |

Open question for a later slice: the failure-ledger 200-cap
(`NM_CORE_FAILURES_MAX_ENTRIES`?) is not enforced on the disk
store in either the storage or the memory failure tests — both
record 250 and return 250 where the tests expect 200. Whether
the cap is meant to apply there, or the tests' expectation is
stale, needs a verdict before anyone "fixes" it.

## Boot probe

Isolated `NM_HOME` (`~/workspace/cap-sweep-scratch/s30/nm_home`):

- `python3 -m nomorals core caps --json`: exit 0, count 887,
  unlimited 223, protective 262, unavailable `[]`.
- `python3 -m nomorals --help`: exit 0, usage printed.

No full boot-to-ready probe was run, so "Devon: ready" is **not**
claimed — the CLI loads and the registry resolves; the live boot
banner was not observed in this slice.

## Leftovers for later slices

- **Second-tier areas, not converted**: anime, archives, audio,
  hub, partner, stream, vision, characters, documents, health,
  maps, memory, and the rest of the union scan's remaining 239
  enforced constants (after: storage 1, immune 1, llm 4, api 0,
  workspace 0 — the remainders live elsewhere).
- **Inline literals left untouched**: `router_telemetry.py`
  `goal[:200]`, `rooms.py` `title[:200]` — non-scan leftovers.
- **The 18 pre-existing focused failures above**, including the
  failure-ledger 200-cap question and the `PUBLIC_COMMANDS`
  count pin (321 → 335).
- **Autoscale tick** itself is not unit-tested (only the
  resolvers); a light Workspace harness would be needed.
- **Parity streaming variant** not covered by the slice-30
  test (the non-streaming path is); its fake-cursor surface is
  larger.
- **Judge 0 semantics** are documented as "no judge-specific
  budget" (provider default 1024), not provider-unlimited —
  keep that wording in any user-facing text.
- The `test_caps_slice19.py` `+885 more` fix was a missed stale
  count from the earlier totals update; future totals updates
  should grep for `more` counts too, not just the `862`/`887`
  totals.
