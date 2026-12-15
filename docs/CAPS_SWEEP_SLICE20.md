# Caps sweep — slice 20 (round 3)

Branch: `feat/games-classes-improve-slice20` (base `8ec87fe`, slice 19).
Registry before: **382 caps** (128 unlimited, 147 protective).
Registry after: **449 caps** (173 unlimited, 157 protective) — **+67**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s20` worktree did not exist when the slice
started (the coordinator's `git worktree add` had failed partway:
branch `feat/games-classes-improve-slice20` already existed at
`8ec87fe`, and the first `git status` showed the familiar 7,586
deleted files from an interrupted checkout). Recovered by
re-adding the worktree onto the existing branch and letting the
checkout finish; verified `git status` clean at `8ec87fe` before
touching anything.

## How the live count was done

Same method as slice 19, re-run on this branch (script
`/tmp/s20_measure.py` — same token filter as slice 13/19, widened
with `_SECONDS`, `_MS`, `_TOKENS`, `_FLOOR`, `_CADENCE`, …):

1. **Cap-like `NM_*` env knobs unregistered.** `grep -rhoE
   '"NM_[A-Z][A-Z0-9_]+"'` over `nomorals/` finds 1,308 distinct
   keys; 926 unregistered at slice start. The token filter gives
   **373 cap-like unregistered** (slice 19 reported 353 with a
   slightly narrower filter — the two numbers are not directly
   comparable; the filter here also catches `_CADENCE`, `_FLOOR`,
   `_RETRY`, …). Biggest clusters at slice start: TRIGGER 28,
   SECURITY 16, AUDIO 14, VISUALS 13, CONTEXT 11, NOVEL 11,
   SCHEDULER 11, VOICE 11. After this slice: **306** (−67, exactly
   the conversions below). TRIGGER / SECURITY / VISUALS are gone
   from the top; AUDIO 14 → 4 and MEDIA 6 → 3, and in both cases
   the remainder is exactly this slice's exclusion list.
2. **Precise scan** (every `env_limit`/`env_float` read): 70
   unregistered at slice start → **62** after (−8: the 3 MEDIA
   conversions plus 5 VISUALS keys; TRIGGER/SECURITY/AUDIO keys
   never appear here because those modules use local helpers, not
   `core.limits` readers).
3. **Hardcoded cap-named constants** were not re-measured this
   slice (no hardcoded-constant conversions were attempted);
   slice 19's count (354 enforced) stands.

## What this slice converted

### Part A — 26 TRIGGER caps (+26)

`TRIGGER_CAPS` table + import-time registration loop in
`nomorals/triggers/config.py` (the slice-19 Part A pattern).
Every numeric knob in that module except the one exclusion below.
Defaults read off the resolvers; the 0 semantics were verified
per key at the enforcement point, not assumed from the docstring:

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_TRIGGER_URL_MAX_BYTES` | 0 | | `sources.py:314` (`> 0` guard; else read-all) |
| `NM_TRIGGER_FILE_HASH_MAX_BYTES` | 0 | | `sources.py:69` (same pattern) |
| `NM_TRIGGER_HISTORY_RETENTION_DAYS` | 0.0 | | `store.py:265` via `history_ttl_s()` (0 = keep forever) |
| `NM_TRIGGER_DIGEST_RETENTION_DAYS` | 0.0 | | `store.py:404` (`ttl_s == 0` → keep forever) |
| `NM_TRIGGER_WEBHOOK_EVENT_RETENTION_DAYS` | 0.0 | | `store.py:359` (`> 0` guard) |
| `NM_TRIGGER_EVIDENCE_MAX_CHARS` | 0 | | `actions.py:70-72` via `truncate()` (`limit > 0` else whole) |
| `NM_TRIGGER_DIGEST_MAX_CHARS` | 0 | | `actions.py:178` via `truncate()` |
| `NM_TRIGGER_COMMAND_TAIL_CHARS` | 0 | | `actions.py:207-215` via `truncate_tail()` |
| `NM_TRIGGER_RESULT_MAX_CHARS` | 0 | | `actions.py:166` via `truncate()` |
| `NM_TRIGGER_SNIPPET_MAX_CHARS` | 0 | | `sources.py:348-371` via `truncate()` |
| `NM_TRIGGER_MATCHED_MAX_CHARS` | 0 | | `sources.py:190` via `truncate()` |
| `NM_TRIGGER_BUS_DATA_MAX_KEYS` | 0 | | `sources.py:223` (`> 0` guard) |
| `NM_TRIGGER_HISTORY_DETAIL_MAX_CHARS` | 0 | | `engine.py:1180` via `truncate()` |
| `NM_TRIGGER_FAILURE_LEDGER_MAX` | 0 | | `failures.py:91` (`cap if cap > 0 else None`) |
| `NM_TRIGGER_BUS_MAX_DEPTH` | 8 | ✓ | `engine.py:297` (`> 0` guard; recursion guard) |
| `NM_TRIGGER_DIGEST_MIN_EVERY_S` | 60.0 | | `models.py:506` (`_floor > 0` guard; 0 = no floor) |
| `NM_TRIGGER_DIGEST_DEFAULT_EVERY_S` | 3600.0 | | `engine.py:969` (0 = flush on every sweep) |
| `NM_TRIGGER_DIGEST_DEFAULT_MAX` | 25 | | `engine.py:971` (0 = no minimum batch) |
| `NM_TRIGGER_URL_TIMEOUT_MIN_S` | 1.0 | | `models.py:482` (`_lo > 0` guard; 0 = no floor) |
| `NM_TRIGGER_URL_TIMEOUT_MAX_S` | 300.0 | ✓ | `models.py:482` (`_hi > 0` guard; fetch-block ceiling) |
| `NM_TRIGGER_STALE_AFTER_MIN_S` | 60.0 | | `models.py:716` (`_floor > 0` guard; 0 = no floor) |
| `NM_TRIGGER_POLL_MIN_S` | 1.0 | ✓ | `engine.py:226` (`_floor > 0` guard; busy-loop floor) |
| `NM_TRIGGER_WEBHOOK_EVENT_TTL_S` | 86400.0 | | `store.py:321,345` (`ttl_s <= 0` → dedup forever) |
| `NM_TRIGGER_WATCH_TTL_DAYS` | 14 | | `saved_search.py:342` (`ttl > 0` else `expires_at = 0.0` = never) |
| `NM_TRIGGER_WATCH_MIN_CADENCE_S` | 60 | | `saved_search.py:154` (0 = every sweep) |
| `NM_TRIGGER_WATCH_DIGEST_MAX_LINES` | 0 | | `saved_search.py:1299` (`> 0` else all) |

Behaviour is unchanged; the knobs were already env-driven.

### Part B — 16 SECURITY caps (+16)

Registration loop over the existing `KNOBS` + `_DEFAULTS` tables
in `nomorals/security/limits.py` (same Part A pattern; a
`_SECURITY_CAP_WHAT` dict supplies the descriptions). Defaults and
protective flags come from the tables themselves. 0 semantics
verified per key:

- `cap_seq` / `cap_text` (`limits.py:133-145`): `out[:cap] if cap
  else out` — covers `EVIDENCE_ITEMS_MAX`, `EVIDENCE_TEXT_MAX`,
  `SCAN_TEXT_MAX`, `AUDIT_HISTORY_BYTES`, `AUDIT_DEPS_MAX`.
- `AUDIT_MAX_FILES` (`audit_repo.py:329`): `_max_files and count >=
  _max_files`; `AUDIT_MAX_FILE_BYTES` (`:336`): `_max_bytes and
  size > _max_bytes`.
- `AUDIT_HISTORY_COMMITS` (`audit_repo.py:418`): `if
  self.history_commits: commits = commits[:...]`.
- `AUDIT_WEB_MAX_REQUESTS` (`audit_web.py:128,157`): `if
  self.max_requests and self.requests_made >= ...: raise
  ScanBudgetExceeded`.
- `VERDICT_MAX_CONTENT_BYTES` (`verdict.py:365-378`,
  `_default_fetcher`): `if max_bytes and len(body) > max_bytes:
  raise`.
- `VERDICT_TEXT_SCAN_BYTES` (`verdict.py:518`): `data[:_scan_cap]
  if _scan_cap else data`.
- `HACKERONE_MAX_LIMIT` (`hackerone.py:173`): `max(1, min(n, cap))
  if cap else max(1, n)`; `HACKERONE_MAX_PAGES` (`:145`): `while
  not _pages or _page < _pages` (0 = until exhausted).
- `BUGHUNTER_MEMORY_MAX_BYTES` (`bughunter/memory.py:105`): `if
  not max_bytes: return` (0 = never rotate).
- `SAMPLE_MAX` / `OWN_SAMPLE_MAX` (`audit_web.py:651-652,354-358`):
  `rows[:sample_cap] if sample_cap else rows`.

### Part C — 3 MEDIA caps (+3) + one enforcement fix

Added to `_ALREADY_CONVERTED_SPECS` in `nomorals/media/caps.py`
(the loop now accepts an optional 4th `protective` element):

- `NM_MEDIA_CONVERT_MAX_INPUT_BYTES` (0) and
  `NM_MEDIA_CONVERT_TIMEOUT_S` (0.0) — `social/chat/media_convert.py`:
  `_env_limit` returns 0.0 unset; `if cap and size > cap`
  (`:350`) and `run_ffmpeg(..., timeout=convert_timeout_s() or
  None)` (`:335`).
- `NM_MEDIA_MAX_MB` (200.0, protective) — `tools/media_pipeline.py`.
  **Fix, not just registration:** `run_pipeline` used to raise
  `ToolError("pipeline max_mb must be positive")` for 0, so the
  knob could never opt out of the 200 MiB default. Now 0 (or
  negative) = unlimited: the size gate is lifted, exactly as
  `size_policy=none` lifts it (`test_media_pipeline_g3.py` updated
  accordingly). The `_ENV_MAP` entry for this key was also wrong —
  it mapped to `chat.media_max_mb`, a *different* setting (default
  20.0, the Telegram download gate fed by `NM_CHAT_MEDIA_MAX_MB`)
  — while the live reader is the pipeline (default 200.0). Fixed
  to `direct:nomorals/tools/media_pipeline.py`; `load_settings()`
  really does apply `_ENV_MAP` entries, so the old mapping made
  one env key do double duty with two different defaults.

### Part D — 10 AUDIO caps (+10)

Registration loop over `CAPS` in `nomorals/audio/caps.py`, skipping
the three exclusions below. All ten registered defaults are 0.0 =
unlimited (`soundscape_max_duration_s`, `fingerprint_max_hashes`,
`fingerprint_window_s`, `analysis_window_s`, `edit_max_seconds`,
`constellation_max_peaks`, `lineage_max_hashes`,
`failure_ledger_max`, `echo_max_taps`, `phaser_max_stages`).

### Part E — 12 VISUALS caps (+12)

Registration loop over `LIMIT_SPECS` in
`nomorals/visuals/limits.py`, skipping the three exclusions below.
`NM_VISUALS_CODEGRAPH_DEPTH` (1) is protective (0 = exhaust the
whole call graph). The rest keep their table defaults; 0 meanings
verified: `flight_duration` (`flight.py:80`: `distance / speed if
speed > 0 else 0.0`, `if floor > 0`, `if cap > 0`) — so speed 0 =
instant flight, min-duration 0 = no floor, max-duration 0 = no
ceiling; `rate_limit_window_s` (`bridge.py:164`: `rate_window_s <=
0` → all-time window); `max_body_bytes` / `rate_limit_requests`
default 0 = unlimited.

### Part F — wiring

- `CAP_OWNER_MODULES` gains `nomorals.triggers.config`,
  `nomorals.security.limits`, `nomorals.audio.caps`,
  `nomorals.visuals.limits` (`nomorals.media.caps` was already
  there). Slice 19's guard test (every `register_cap` call site
  must be an owner module) stays green.
- `_ENV_MAP` gains the 26 `NM_TRIGGER_*` entries
  (`direct:nomorals/triggers/config.py`). AUDIO / VISUALS /
  SECURITY / MEDIA entries already existed; the only correction
  was `NM_MEDIA_MAX_MB` (Part C).

## Exclusion list (verified, with evidence)

**`0` does not mean unlimited (slice-13 finance precedent):**
- `NM_TRIGGER_WATCH_SEARCH_LIMIT` — resolver clamps with
  `max(1, _int(...))` (`triggers/config.py`) and the value is a
  search page size passed as `limit=` to the search spine
  (`saved_search.py:831`), not a cap on matches kept. The spine
  takes `limit: int = 10` with no 0-means-unlimited convention, so
  registering it would lie. The knob stays env-configurable as-is.
- `NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB` (-30.0) /
  `NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB` (12.0) — dB range bounds
  that clamp slider values (`audio/soundscapes/render.py:272-281`:
  `max(min_db, min(max_db, ...))`). 0 would raise the floor /
  lower the ceiling, not lift it.
- `NM_VISUALS_IDLE_SECONDS` (3.0) — an idle-detection threshold
  (`visuals/idle.py:65,120-133`: `check()` is `idle >=
  threshold_seconds`). 0 means "idle immediately", not
  unlimited/disabled.
- `NM_AUDIO_VOICE_SILENCE_MS` (800, settings-backed
  `audio.voice_silence_ms`) — a VAD silence threshold. 0 clamps to
  the most sensitive setting (`voice/session.py:132`:
  `max(1, int(silence_ms / chunk_ms))`; `voice/livekit_call.py:1420`:
  `max(0.1, silence_ms / 1000.0)`), not unlimited.
- `NM_MEDIA_EDIT_AVATAR_LOCAL_FPS` (25) / `_SIZE` (512) —
  render dimensions, not bounds (`media_edit/avatar.py:407-409`:
  `env_limit(..., 25) or 25`, `env_limit(..., 512) or 512`). 0
  falls back to the default. (Same for `_ZOOM`, 1.12, which the
  token filter did not flag.)
- `NM_MEDIA_IMAGE_MAX_WIDTH` (1600) — a downscale target width
  (`tools/media_pipeline.py:374`), not a cap; 0 would be passed to
  Pillow as a 0 px width (`min(image_max_width, 800)` in the
  shrink path).

**No single numeric default (slice-13 `NM_MARKETING_SEND_BATCH`
precedent):**
- `NM_AUDIO_SUBPROCESS_TIMEOUT_S` — sentinel default -1.0 in
  `audio/caps.py` ("each call site's own protective default");
  call sites pass 30 / 120 / 300 / 600 s
  (`audio/audiobook.py:331,363,388,400,487`, `audio/edit.py:244,
  317,640,722`, `audio/fingerprint.py:450`).

**Not caps at all:**
- `NM_TRIGGER_WATCH_CADENCE` ("6h") / `NM_TRIGGER_WATCH_CHECK_CRON`
  ("0 * * * *") — cadence / cron strings (slice-19 smart-crop-mode
  precedent).
- `NM_VISUALS_BRIDGE_PORT` (18723) — a listen port on 127.0.0.1.
- `NM_VISUALS_FLIGHT_ARC_FRACTION` (0.2) — an arc-lift ratio; 0 =
  a flat flight, not unlimited.

## What is left for later slices

- **306 cap-like env knobs** still unregistered (same token
  filter; true count higher). Next targets, already scoped:
  - **CONTEXT 11 / NOVEL 11 / SCHEDULER 11 / VOICE 11** — same
    treatment, biggest first. No `limits.py`/`caps.py` table was
    found in any of the four packages (unlike this slice's five),
    so each needs per-key read-site probing first. The precise
    `env_limit`/`env_float` scan already names 12 SCHEDULER and 8
    NOVEL keys (see below).
  - **RETRIEVAL 8 / ARENA 7 / CAPTCHA 7 / MEMORY 7 / PROPERTY 7 /
    SEARCH 7 / SKILL 7 / STORAGE 7 / ADAPTIVE 6 / LLM 6 / POWER 6 /
    TRAIN 6** — same treatment.
  - **AUDIO 4 / MEDIA 3 / CORE 4 remaining** are exactly this
    slice's and slice 19's exclusion lists — no further work
    unless an exclusion's semantics change.
  - Precise-scan remainder (62 keys): RESOURCE 19 (battery/cpu/
    disk/mem/thermal throttles and pressure thresholds — mostly
    thresholds, likely several exclusions), RETRIEVAL 4
    (`BM25_B`, `BM25_K1`, `MIN_SCORE`, `MMR_LAMBDA` — ranking
    parameters, not caps), SCAM 3 (`OVERLAP_AT`, `REVIEW_AT`,
    `SUSPICIOUS_AT` — thresholds), SEARCH 4, PLUGIN 3, NOVEL 8,
    SCHEDULER 12, plus the slice-19 CORE exclusions (3) and
    `NM_FAILURE_STATUS_LIMIT`, `NM_FONT_PREVIEW_QUEUE_TIMEOUT_S`,
    `NM_MEDIA_EDIT_AVATAR_LOCAL_*`, `NM_PEOPLE_RECONNECT_DAYS`,
    `NM_VISUALS_FLIGHT_ARC_FRACTION`, `NM_VISUALS_IDLE_SECONDS`.
  - Regenerate with: `grep -rhoE '"NM_[A-Z][A-Z0-9_]+"' nomorals
    --include='*.py' | sort -u`, minus registered keys from
    `caps_data()`, filtered by the cap-like tokens (plus a precise
    `env_limit`/`env_float` read scan).
- **354 enforced hardcoded constants** (slice 19's AST scan, not
  re-measured this slice). Biggest clusters: agents 73, media 51,
  social 36, tools 27, research 13, craftlibs 13, games 12.
- **91 legacy constants** (definition only, no code use) — harmless
  documentation; a later slice may delete them or leave them.
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- **Found during baselining, NOT fixed here (needs its own slice):
  the archive zip-bomb guard contradicts its own 0 = unlimited
  comment.** `nomorals/tools/archive.py:75`:
  `MAX_EXTRACT_FILES = _env_int("NM_ARCHIVE_MAX_EXTRACT_FILES", 0)
  # 0 = unlimited` — but `:161` runs `if len(infos) >
  MAX_EXTRACT_FILES: raise ToolError(... over the 0 file cap ...)`
  with no `> 0` guard, so the default refuses *every* archive
  with ≥1 entry (same for `MAX_EXTRACT_BYTES` at `:166`). The
  test `test_caps_are_env_overridable` expects the stale old
  defaults (10000 files / 2048 MiB) and fails on the pristine
  base for the same reason. The fix is a real design decision —
  restore protective finite defaults (10000 / 2048 MiB) or add
  the `> 0` guards and update the test — and it touches a
  security guard, so it belongs to an ARCHIVE-focused slice, not
  a drive-by in this one. It is the sole cause of all 3 baseline
  failures + 5 subfailures in `test_media_pipeline_g3.py` (see
  Tests).

## Tests

New: `tests/test_caps_slice20.py` — 28 tests (registry totals,
per-table registration, owner-module coverage, `_ENV_MAP`
coverage for the new prefixes, exclusions, every table knob
default/override/0, and enforcement for trigger truncate/url
ceiling/digest floor/stale-after floor/history TTL, security
cap_seq/cap_text/sample caps/audit-web budget/HackerOne, audio
cap(), visuals flight/bridge, media-convert resolvers, and the
pipeline `max_mb=0` fix).

Updated: `tests/test_caps_slice13.py` totals test + `EXPECTED_AREAS`
(now the living registry-totals test: 382 → 449, media 124 → 127,
new areas trigger 26, security 16, audio 10, visuals 12);
`tests/test_caps_slice19.py` totals + caps-view counts (382 → 449,
`+342 more` → `+409 more`, `+380 more` → `+447 more`);
`tests/test_media_pipeline_g3.py::test_non_positive_max_mb_rejected`
→ `test_zero_max_mb_means_unlimited` +
`test_zero_max_mb_env_means_unlimited` (0 / −1 lift the gate;
`size_policy` reports `none`).

Affected suites, branch vs pristine-`8ec87fe` baseline (same files;
pytest run under `~/.venv-s10/bin/python`, system python3 has no
pytest — note for later slices):
- Cap suites (`test_caps_slice20/13/19`, `test_core_caps_round`,
  `test_media_caps`, `test_config_mapping`): baseline 98 tests
  (25+21+25+12+15) — all passed; branch **126 passed, 0 failed**
  (+28 new slice-20 tests). Per-file collection counts, branch:
  slice13 25, slice19 21, slice20 28, config_mapping 15,
  core_caps_round 25, media_caps 12 = 126.
- `test_media_pipeline_g3` (26 branch, 25 baseline) +
  `test_security_audit` (18): baseline 3 failed + 1 test with 5
  subfailures (all archive 0-cap, pre-existing — see above);
  branch **identical 3 failed + 5 subfailed**, zero regressions;
  the two new `max_mb=0` tests pass.
- `test_triggers_standalone`, `test_security_standalone`,
  `test_audio_standalone`, `test_visuals_standalone`,
  `test_triggers`, `test_triggers_bus`: baseline 148 passed, 0
  failed; branch **148 passed, 0 failed**.
- `test_slice17_agents`, `test_books_limits`,
  `test_media_edit_imports`: branch 44 passed, 0 failed (not
  baselined separately; untouched areas, run as a sanity check).
- Total: 362 tests run on the branch (126 cap suites + 44
  pipeline/security-audit + 148 triggers/security/audio/visuals
  + 44 sanity); the only failures are the 3 pre-existing archive
  ones, identical on the pristine base.
- Pre-existing failures found on the base (fail identically on
  pristine `8ec87fe`, verified in the `nomorals-2.0-gc-s19`
  worktree — not touched by this slice): the 3 archive/zip
  failures in `test_media_pipeline_g3.py` above (plus 5
  subfailures in `test_zip_slip_shapes_rejected`, same cause).
  Slice 19's pre-existing failures (`test_core_surfaces_round`
  zero-means-unlimited validation, watchfiles ×2) were not
  re-run this slice.

## Boot probe

`NM_HOME=<fresh dir> python3 -m nomorals core caps` → exit 0 in
~15 s, header `caps: 449 · unlimited: 173 · protective: 157`.
`--json` agrees (449/173/157). The only stderr is the pre-existing
"no llm.provider configured — SCRIPTED MOCK provider" warning
(isolated home, no provider configured). "Devon: ready" was **not**
observed and is not claimed — the caps command does not print it.
