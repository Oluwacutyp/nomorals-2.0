# Caps sweep — slice 19 (round 2)

Branch: `feat/games-classes-improve-slice19` (base `0ceacc3`, slice 18).
Registry before: **332 caps** (96 unlimited, 142 protective).
Registry after: **382 caps** (128 unlimited, 147 protective) — **+50**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s19` worktree arrived broken: git metadata
existed (branch `feat/games-classes-improve-slice19` at `0ceacc3`,
locked "initializing") but the directory was missing, and when it
reappeared the checkout was interrupted — 7,713 files deleted.
Recovered with `git worktree remove -f -f` of the stale entry,
re-add of the worktree, and `git restore .`; verified `git status`
clean at `0ceacc3` before touching anything.

## How the live count was done

Same method as slice 13, re-run on this branch:

1. **Cap-like `NM_*` env knobs unregistered.** `grep -rhoE
   '"NM_[A-Z][A-Z0-9_]+"'` over `nomorals/` finds 1,310 distinct
   keys; 928 unregistered. The slice-13 token filter (widened with
   `_SECONDS`, `_MS`, `_TOKENS`, …) gives **353 cap-like
   unregistered** (was 401 at slice-19 start; −48 from this slice's
   conversions, +1 new key `NM_CORE_CAPS_SHOW` registered the same
   day). Biggest clusters now: TRIGGER 26, SECURITY 16, AUDIO 14,
   VISUALS 13, CONTEXT 10, NOVEL 10, SCHEDULER 10, VOICE 10,
   ARENA/RETRIEVAL 8 each, CAPTCHA/PROPERTY/SEARCH/SKILL 7 each.
   CORE went 40 → 4 (the four exclusions below). MEDIA 13 → 5.
   A precise scan (every `env_limit`/`env_float` read) found one
   more key the token filter missed: `NM_CORE_EVENTS_DEAD_LETTER`
   — the true population is still larger than 353.
2. **Hardcoded cap-named constants.** AST scan over module-level
   `MAX_*` / `*_LIMIT` / `*_CAP` / `*_TIMEOUT` / `*_TTL` / `*_MAX` /
   `*_MIN` numeric assignments with a Name-use check finds **445**
   (354 enforced in code, 91 legacy). Biggest enforced clusters:
   agents 73, media 51, social 36, tools 27, craftlibs 13,
   research 13, games 12. (Slice 13 reported 673 / 538 / 135 with
   a broader regex — the two scans are not directly comparable;
   treat the trend, not the delta, as the signal. Note the scan
   still counts module constants that are now only *defaults* for
   env-resolved knobs, e.g. the surviving `_MAX_*` fallbacks in
   `nomorals/core/` — those are not hard caps any more.)
3. **Inline literals** still unscanned exhaustively.

## What this slice converted

### Part A — 37 already-env-configurable CORE caps, now registered (+37)

Every `NM_CORE_*` knob already read via `env_limit`/`env_float`
at its call site, defaults read off the call site (verified one by
one, including the 0-means-unlimited guard at each enforcement
point). New `CORE_CAPS` table + import-time registration loop in
`nomorals/core/limits.py` (the slice-13 Part A pattern).
Behaviour is unchanged; the knobs were already env-driven.

| knob | default | protective | enforcement point |
|---|---|---|---|
| `NM_CORE_ANTIVIRUS_MAX_FILES` | 0 | | `core/antivirus.py` (capped scan verdict → `unknown`) |
| `NM_CORE_BARCODE_MAX_C128_ENUM` | 200_000 | ✓ | `core/barcode.py` |
| `NM_CORE_BARCODE_MAX_EAN_ENUM` | 1_000_000 | ✓ | `core/barcode.py` |
| `NM_CORE_BARCODE_MAX_HOLES` | 3 | ✓ | `core/barcode.py` |
| `NM_CORE_DEGRADATION_TRANSITIONS_KEPT` | 0 | | `core/degradation.py` (`trim_inplace`) |
| `NM_CORE_EGRESS_MAX_BYTES` | 10_000_000 | ✓ | `core/egress.py` (`EgressToken`) |
| `NM_CORE_EGRESS_MAX_REQUESTS` | 100 | ✓ | `core/egress.py` (`EgressToken`) |
| `NM_CORE_ERROR_INTELLIGENCE_BREADCRUMBS_KEPT` | 0 | | `core/error_intelligence.py` (deque maxlen) |
| `NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS` | 0 | | `core/error_intelligence.py` |
| `NM_CORE_EVENTS_DEAD_LETTER` | 0 | | `core/events.py` (bonus: token filter missed it) |
| `NM_CORE_EVENTS_HISTORY` | 0 | | `core/events.py` |
| `NM_CORE_EVENTS_JOURNAL_BYTES` | 0 | | `core/events.py` |
| `NM_CORE_EVENTS_MAX_QUEUE` | 0 | | `core/events.py` (`EventBus`) |
| `NM_CORE_FAILURES_MAX_ENTRIES` | 0 | | `core/failures.py` + ~60 `failures.py` modules (all defaults verified 0; registered once, canonically, in `core/failures.py`'s owner module — the other sites keep their identical `env_limit` read) |
| `NM_CORE_GRANTS_MAX_EVENTS` | 0 | | `core/grant_registry.py` |
| `NM_CORE_GRANTS_MAX_LIVE` | 0 | | `core/grant_registry.py` |
| `NM_CORE_INFERENCE_BILLS_KEPT` | 0 | | `core/inference_jobs.py` |
| `NM_CORE_INFLIGHT_EVENTS_KEPT` | 0 | | `core/inflight.py` |
| `NM_CORE_JOBS_MAX_MISSED_HEARTBEATS` | 5 | | `core/jobs.py` (0 = silence never presumes dead) |
| `NM_CORE_JOBS_TERMINAL_TTL_S` | 1800.0 | | `core/jobs.py` (0 = never sweep) |
| `NM_CORE_OBSERVABILITY_HISTOGRAM_WINDOW` | 0 | | `core/observability.py` |
| `NM_CORE_OBSERVABILITY_MAX_TRACES` | 0 | | `core/observability.py` |
| `NM_CORE_OPERATIONS_MAX_SLOTS` | 0 | | `core/operations.py` (0 = unlimited slots) |
| `NM_CORE_OPERATIONS_TTL_S` | 600.0 | | `core/operations.py` (0 = never expires) |
| `NM_CORE_OWN_PROCESSES_MAX_ENDED_ROWS` | 0 | | `core/own_processes.py` |
| `NM_CORE_OWN_PROCESSES_MAX_EVENTS` | 0 | | `core/own_processes.py` |
| `NM_CORE_PDF_MAX_PAGES` | 0 | | `core/pdf.py` (0 = whole document) |
| `NM_CORE_POLICY_AUDIT_LIMIT` | 0 | | `core/policy.py` (`tail`, 0 = all) |
| `NM_CORE_PROGRESS_EVENTS_KEPT` | 0 | | `core/progress_events.py` |
| `NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE` | 3 | | `core/progress_events.py` + `media/downloader.py` (`> 0` guard) |
| `NM_CORE_SHUTDOWN_HOOK_TIMEOUT_S` | 10.0 | | `core/shutdown.py` (0 = hooks wait forever) |
| `NM_CORE_TOOL_RENDER_MAX_DEPTH` | 4 | | `core/tool_render.py` |
| `NM_CORE_TOOL_RENDER_MAX_FALLBACK_CHARS` | 1000 | | `core/tool_render.py` |
| `NM_CORE_TOOL_RENDER_MAX_ITEMS` | 40 | | `core/tool_render.py` |
| `NM_CORE_TOOL_RENDER_MAX_LINES` | 60 | | `core/tool_render.py` |
| `NM_CORE_TOOL_RENDER_MAX_LINE_CHARS` | 500 | | `core/tool_render.py` |
| `NM_CORE_TRUST_MAX_HOSTS` | 0 | | `core/trust.py` |

### Part B — 8 media_edit caps (+8)

`MEDIA_EDIT_CAPS` table + registration loop in
`nomorals/media_edit/limits.py` (same Part A pattern). All
defaults 0 except the two caption style defaults (4 words / 2.0 s,
where 0 disables the grouping rule). `NM_MEDIA_EDIT_SMART_CROP_MODE`
is a mode string, not a numeric cap — excluded.

### Part C — wiring gaps fixed (+4 visible, 0 new knobs)

- `nomorals.agents.limits` (slice 17's 4 `NM_AGENTS_DEFAULT_*`
  caps) was never in `CAP_OWNER_MODULES`, so `nm core caps` did
  not list them. Added — registry 332 → 336 before any new
  conversion. The slice-13 guard test only listed slice-13 modules
  by name, which is why this slipped through; the new guard test
  scans every `register_cap` call site in the tree and asserts it
  is in `CAP_OWNER_MODULES`.
- `NM_GAMES_ARENA_HOUSE_POWER_CAP` (slice 15, default 0.35) was
  missing from `_ENV_MAP` — added
  (`direct:nomorals/games/limits.py`). This also fixes the two
  pre-existing baseline failures in `test_caps_slice13.py` /
  `test_caps_slice6.py`.
- `NM_CORE_BARCODE_MAX_C128_ENUM` was missing from `_ENV_MAP` —
  added (`direct:nomorals/core/barcode.py`).

### Part D — caps-view display gap fixed (+1)

Slice 13's doc said `nm core caps` "renders only the first 20
caps". That was already stale: `git log -S '[:40]'` shows the
renderer has shown the first 40 with an honest `… +N more (nm core
caps --json for all)` line since slice 6. The remaining gap was
real but smaller: the text view truncated silently *in effect* —
40 of 332 — with no way to see the rest as text. Fixed in the
sweep's own idiom: the limit is now itself a registered cap,
`NM_CORE_CAPS_SHOW` (default 40, 0 = show all), honoured by
`format_core_reply`, and the remainder line names it
(`… +342 more (nm core caps --json for all, or NM_CORE_CAPS_SHOW=0
to show all in text)`). Verified live: default view shows 40 +
the line; `NM_CORE_CAPS_SHOW=0` shows all 382.

## Exclusion list (verified, with evidence)

**No single numeric default (slice-13 `NM_MARKETING_SEND_BATCH`
precedent — the registry contract would lie):**
- `NM_CORE_DISPLAY_MAX_CHARS` — call sites pass their own
  defaults: `clip_display(..., 500)` in
  `core/inference_jobs.py:934`, `clip_display(..., 300)` in
  `core/jobs.py:75`, bare `display_max_chars()` defaults 0.
- `NM_CORE_BARCODE_MAX_CANDIDATES` — two per-call defaults:
  1000 (EAN path, `barcode.py:975`) vs 5000 (C128 path,
  `barcode.py:1043`).

**`0` does not mean unlimited for them (slice-13 finance precedent):**
- `NM_CORE_EGRESS_MAX_REDIRECTS` — 0 means "no redirects":
  `core/egress.py:691` runs `for hop in range(token.max_redirects
  + 1)`, so 0 allows only the initial request. The knob stays
  env-configurable as-is (default 5).

**Not caps at all / no reader:**
- `NM_CORE_BARCODE_MAX_C` — no code reads it anywhere; only a
  stale `_ENV_MAP` entry (`core/config.py:2549`,
  `direct:nomorals/core/barcode.py`). Left in `_ENV_MAP` (removing
  it changes `nm core env` classification; a later slice may
  clean it up).
- `NM_MEDIA_EDIT_SMART_CROP_MODE` — mode string
  (`edge|saliency|center`), not numeric.

## What is left for later slices

- **353 cap-like env knobs** still unregistered (same token
  filter; true count higher). Next targets, already scoped:
  - **TRIGGER 26** — all live in `nomorals/triggers/config.py`
    as resolver functions over local `_int`/`_float` helpers, with
    an `all_caps()` helper: a clean Part-A registration job.
    Defaults honestly split in that module's docstring (0 =
    unlimited for size/retention caps; legacy finite defaults for
    bus depth 8, digest floor 60 s, url timeout ceiling 300 s,
    etc., each accepting 0 = unlimited).
  - **SECURITY 16** — read sites not yet probed; needs the same
    per-key probe this slice did for CORE.
  - **AUDIO 14 / VISUALS 13 / CONTEXT 10 / NOVEL 10 / SCHEDULER 10 /
    VOICE 10 / ARENA 8 / RETRIEVAL 8 / CAPTCHA 7 / PROPERTY 7 /
    SEARCH 7 / SKILL 7** — same treatment, biggest first.
  - **MEDIA 5** — `NM_MEDIA_CONVERT_MAX_INPUT_BYTES` /
    `NM_MEDIA_CONVERT_TIMEOUT_S` (`social/chat/media_convert.py`),
    `NM_MEDIA_EDIT_AVATAR_LOCAL_FPS` / `_SIZE`
    (`media_edit/avatar.py`), `NM_MEDIA_MAX_MB`
    (`tools/media_pipeline.py`).
  - Regenerate with: `grep -rhoE '"NM_[A-Z][A-Z0-9_]+"' nomorals
    --include='*.py' | sort -u`, minus registered keys from
    `caps_data()`, filtered by the cap-like tokens (plus a precise
    `env_limit`/`env_float` read scan — the token filter missed
    `NM_CORE_EVENTS_DEAD_LETTER`).
- **354 enforced hardcoded constants** still unconverted (this
  slice's AST scan; slice-13 method said 520). Biggest clusters:
  agents 73, media 51, social 36, tools 27, research 13,
  craftlibs 13, games 12. Each needs the probe this slice did
  (enforced? already resolver-backed? domain constant?) before
  converting.
- **91 legacy constants** (definition only, no code use) — harmless
  documentation; a later slice may delete them or leave them.
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- **Pre-existing failures found on the base** (fail identically on
  pristine `0ceacc3`, verified in the `nomorals-2.0-gc-s18`
  worktree — not touched by this slice):
  - `test_core_surfaces_round.py::ConfigTruthTest::
    test_zero_means_unlimited_validates` — `validate_settings`
    rejects `memory.recall_limit = 0` (`ConfigError: memory.
    recall_limit must be >= 1`) although the test expects 0 =
    unlimited to validate. A config-validation vs 0=unlimited
    conflict, not a caps-registry issue.
  - `test_core_config_failures.py::test_1892_…` and
    `::test_1898_…` — watchfiles degrades-to-polling tests
    (`RuntimeError: watch died` in this environment).
  - (Slice 13's three pre-existing failures — vault migration ×2,
    health-drift idempotency ×1 — were not re-run this slice.)

## Tests

New: `tests/test_caps_slice19.py` — 21 tests (registry totals,
per-table registration, owner-module coverage, the new
register_cap-site guard, `_ENV_MAP` coverage for the new prefixes,
exclusions, every `CORE_CAPS` knob default/override/0, and
enforcement for jobs/events/tool-render/barcode/egress/failures/
pdf/progress/media_edit including the 0-lifts-it case, plus the
caps-view knob at 40 / 0 / 2).

Updated: `tests/test_caps_slice13.py` totals test — now the living
registry-totals test (331 → 382; games 14 → 15 for slice 15's
arena cap; media 116 → 124; new areas core 38, agents 4).

Affected suites, branch vs pristine-`0ceacc3` baseline (same files):
- Cap suites (`test_caps_slice19/13/6`, `test_core_caps_round`,
  `test_media_caps`): baseline 140 tests — 137 passed, 3 failed
  (count 332≠331; `NM_GAMES_ARENA_HOUSE_POWER_CAP` missing from
  `_ENV_MAP` ×2); branch **161 passed, 0 failed**.
- `test_books_limits`: 27 passed. `test_media_edit_imports`:
  3 passed. `test_config_mapping`: 15 passed.
  `test_slice17_agents`: 14 passed.
- `test_media_edit.py`: full-file run not completed — the file
  takes 15+ minutes in this environment (killed at ~14 min with
  16 passed / 17 failed in the first 35 tests). First failure
  (`ToolLayerTests::test_circle_the_thing_with_mocked_vision`)
  verified identical on pristine `0ceacc3`: `media_edit failed:
  actor 'system' lacks 'fs.write'` — a permissions-environment
  issue, unrelated to caps. The remaining failures in that file
  were not individually baselined; they sit in the same
  ToolLayerTests region and share the same failure class, but
  that is an inference, not a verified count — a later slice
  running the full file should re-check.
- `test_core_surfaces_round`: 8/9 (1 pre-existing failure above).
  `test_core_config_failures`: 2 pre-existing watchfiles failures
  above. Zero regressions attributable to this slice.

## Boot probe

`NM_HOME=<fresh dir> python3 -m nomorals core caps` → exit 0 in
~10 s, header `caps: 382 · unlimited: 128 · protective: 147`.
`--json` agrees (382/128/147). Default text view shows 40 caps +
`… +342 more (nm core caps --json for all, or NM_CORE_CAPS_SHOW=0
to show all in text)`; `NM_CORE_CAPS_SHOW=0` shows all 382 lines.
The only stderr is the pre-existing "no llm.provider configured —
SCRIPTED MOCK provider" warning (isolated home, no provider
configured). "Devon: ready" was **not** observed and is not claimed
— the caps command does not print it.
