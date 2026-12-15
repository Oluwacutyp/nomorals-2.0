# Caps sweep — slice 13

Branch: `feat/games-classes-improve-slice13` (base `b0ed40b`, slice 12).
Registry before: **198 caps** (34 unlimited, 109 protective).
Registry after: **331 caps** (96 unlimited, 142 protective) — **+133**.

## How the live count was done

The census counted 466 cap constants; slice 6 registered 178, slices
11–12 added more. A live re-count on this branch (not the census
number) found the problem is bigger than 466, in three populations:

1. **Cap-like `NM_*` env knobs already in the code but unregistered.**
   `grep -rhoE '"NM_[A-Z][A-Z0-9_]+"'` over `nomorals/` finds 1,283
   distinct keys; 1,085 were unregistered. Filtering those by
   cap-like tokens (`MAX|LIMIT|CAP|RETR|TIMEOUT|_COUNT|_DEPTH|_CHARS|
   _BYTES|_ROWS|_ITEMS|_ENTRIES|_PAGES|_DAYS|_WINDOW|_TTL|_BUDGET|
   _HISTORY|_KEPT|_LEDGER|_WORKERS|_ATTEMPTS|_INTERVAL|_DURATION|
   _SIZE|_LENGTH|_PER_|_RATE|_THRESHOLD`) gives **450**. That filter
   is a heuristic — it misses keys like `*_ROUNDS`, `*_MIN`,
   `*_TOP_N`, `*_CHAPTERS` (36 such keys were registered in this
   slice anyway), so the true population is larger than 450.
2. **Hardcoded cap-named constants.** A regex scan for module-level
   `MAX_*` / `*_LIMIT` / `*_CAP` / `*_TIMEOUT` / … assignments with
   numeric values finds **673**. An AST scan (Name uses in code —
   comments, docstrings, `__all__` strings and re-exports excluded)
   splits them into **538 enforced in code** and **135 legacy /
   unused-in-code** (mostly constants left behind by earlier
   conversions, e.g. `MAX_APPS` in `studio/manifest.py`,
   `MAX_EASE_POINTS` in `media/animation/easing.py` — the live path
   is the `limits.py` resolver).
3. **Inline literals** (`[:N]`, `len(x) > N`, `range(N)` …) were not
   exhaustively scanned this slice; spot checks found them mostly
   covered by the constants above.

## What this slice converted

### Part A — 115 already-env-configurable caps, now registered (+115)

Eight per-package `limits.py` modules had full env-knob tables but
never called `register_cap`, so `/core caps` did not list them. Each
gained an import-time registration loop (the `hub/server.py`
pattern) and was added to `CAP_OWNER_MODULES` in
`nomorals/tools/core_surfaces.py`. Behaviour is unchanged; the knobs
were already env-driven with 0 = unlimited.

| area | + | notes |
|---|---|---|
| books | 33 | `ALL_CAPS`; only `passage_bytes` (15 MB) protective |
| browser | 28 | `LIMITS`; `attempt`/`protective` kinds register protective |
| commerce | 12 | `DUNNING_SCHEDULE_DAYS` excluded (CSV, not a cap) |
| connectors | 10 | `NM_LEONARDO_MAX_DIMENSION` is a provider ceiling |
| finance | 13 | 9 `CAP_KNOBS` + 4 `WINDOW_KNOBS` |
| health | 7 | `KNOBS`; `SQUAD_MIN` not protective (domain rule) |
| legal | 4 | job toggles / cron specs excluded |
| marketing | 8 | `SEND_BATCH` excluded (no single numeric default) |

### Part B — 18 enforced hard caps converted to resolvers (+18)

Each got a resolver in the package `limits.py` (new
`nomorals/maps/limits.py` for maps), a call-site rewire with an
explicit `0 = unlimited` guard, registration, and a `_ENV_MAP`
entry. All 141 keys in the slice-13 areas (133 new + the 8
pre-existing games keys) are in `_ENV_MAP`.

| knob | default | 0 means |
|---|---|---|
| `NM_AUDD_MIN_FILE_BYTES` | 4096 | no minimum |
| `NM_LEONARDO_MIN_DIMENSION` | 32 | no client-side floor (API still rejects) |
| `NM_SLACK_MAX_MESSAGE_CHARS` | 40000 | no client-side ceiling (Slack still rejects) |
| `NM_TWILIO_MAX_SMS_CHARS` | 1600 | unlimited (send regardless of segments) |
| `NM_X_MAX_TWEET_CHARS` | 280 | no client-side ceiling (X still rejects) |
| `NM_WEBHOOKS_REPLAY_WINDOW_S` | 300.0 | no age limit on replays |
| `NM_GAMES_IDLE_ROOM_TTL_S` | 3600.0 | rooms never reaped for idleness |
| `NM_GAMES_STALE_RECLAIM_SECONDS` | 900.0 | rooms never reclaimed |
| `NM_GAMES_OPEN_DUEL_TTL_S` | 3600.0 | open duel never expires (`expires_at=0.0`, the code's existing no-expiry sentinel; `join_open_duel` now guards the read) |
| `NM_GAMES_MATH_QUEUE_TTL_S` | 600.0 | queue entries never expire |
| `NM_GAMES_MATH_QUEUE_WIDEN_S` | 120.0 | never widen |
| `NM_GAMES_ALT_FLAG_THRESHOLD` | 3 | never flag on holders |
| `NM_FINANCE_FX_CACHE_TTL_S` | 86400.0 | cache forever |
| `NM_FINANCE_GUARD_MIN_HISTORY` | 3 | baseline on any sample |
| `NM_HEALTH_DRIFT_MIN_DAYS` | 3 | no minimum count (default 3-day lookback, claim on whatever it holds; decline branch now needs ≥2 points) |
| `NM_HEALTH_PATTERNS_MIN_EVIDENCE` | 3 | claim on a single point (helper floors at 1 — a correlation on zero points would divide by zero) |
| `NM_BROWSER_PROXY_STALE_AFTER_S` | 1800.0 | never stale |
| `NM_MAPS_MAX_LABEL_CHARS` | 80 | unlimited |

Side fixes found while converting (all covered by the new tests):
- `proxy_picker._row` returned `0.0` instead of `False` for `stale`
  when the knob was 0 (falsy float leaked through the `or`); now `bool(...)`.
- `leonardo.generate_image` treated a 0 ceiling as "reject everything"
  (`value <= 0` can never hold); the range check is now guarded so
  0 = no client-side bound, matching the registered contract.

## Exclusion list (verified, with evidence)

These were examined and deliberately NOT registered / NOT converted:

**Not numeric caps (no single numeric value for the registry):**
- `NM_COMMERCE_DUNNING_SCHEDULE_DAYS` — CSV schedule `1,3,7`.
- `NM_COMMERCE_SLA_<PRIORITY>_S`, `NM_COMMERCE_TAX_<CODE>_BPS` —
  per-priority/per-code lookup tables, no single knob.
- `NM_LEGAL_PORTFOLIO_JOB` / `NM_LEGAL_REGWATCH_JOB` — on/off job
  toggles; `NM_LEGAL_PORTFOLIO_SPEC` / `NM_LEGAL_REGWATCH_SPEC` —
  cron strings.
- `NM_MARKETING_SEND_BATCH` — default is a profile-dependent envelope
  (termux 10 … workstation 1000), not one number.
- `NM_MARKETING_AEO_BRAND`, `NM_MARKETING_AEO_PROMPTS`, the three
  `NM_MARKETING_*_SPEC` cron strings — content/schedules, not caps.
- `NM_HEALTH_DB` (path), `NM_HEALTH_FORM_VISION` (mode),
  `NM_BOOKS_READER_PROFILE_CAPS` (on/off toggle).

**`0` does not mean unlimited for them (registry contract would lie):**
- `NM_FINANCE_STAGED_TTL_SECONDS` — 0 keeps the 15-minute safety
  default (`finance/send.py:51-55` docstring says so explicitly).
- `NM_FINANCE_BALANCE_CACHE_TTL_SECONDS` — 0 disables caching
  (`finance/overview.py:372-376`); still env-configurable, just not
  registrable under 0 = unlimited.

**Already converted — legacy constants, enforcement is the resolver
(AST-proven: no Name use in code outside the definition):**
`documents/indd/model.py` `MAX_ITEM_DEPTH`/`MAX_GROUP_DEPTH`,
`documents/word/ooxml.py` `MAX_PACKAGE_BYTES`/`MAX_PART_BYTES`/
`MAX_XML_DEPTH`/`MAX_XML_ELEMENTS`, `craftlibs/codec.py` `MAX_*`,
`craftlibs/ai/spec/limits.py` `MAX_*`, `craftlibs/ai/draft.py`
`MAX_LABEL_CHARS`, `craftlibs/ai/history.py` `MAX_PROMPT_CHARS`,
`craftlibs/ai/shared.py` `DEFAULT_MAX_BYTES`, `craftlibs/pdf.py`
`MAX_INPUT_BYTES`, `connectors/audd.py` `MAX_FILE_BYTES`,
`connectors/leonardo.py` `MAX_DIMENSION`, `browser/navigator.py`
`DEFAULT_MAX_CHARS`, `studio/paths.py` `MAX_PATH_BYTES`/`MAX_DEPTH`,
`games/npc.py` `MAX_MEMORIES`, `health/challenges.py` `SQUAD_MAX`,
`browser/click_solver.py` `MAX_GRID_ROUNDS`, `llm/prompt_compiler.py`
`MAX_PROMPT_CHARS` (already env-driven via `NM_PROMPT_MAX_CHARS`),
`voice/cache.py` `DEFAULT_MAX_BYTES`/`DEFAULT_MAX_ENTRIES` (already
env-driven, defaults 0), `social/chat/media_convert.py`
`MAX_INPUT_BYTES` (unused in code).

**Not caps at all (domain/format constants, 0 = unlimited meaningless):**
- Game-design parameters: `games/laser/constants.py` `MAX_X`/`MIN_X`/
  `MAX_Y`/`MIN_Y`, `MAX_NUM_ENEMIES`, `MAX_NUM_BULLETS`,
  `SHIP_HEALTH_MAX`, `ASTEROID_HEALTH_MAX`, `PARTICLE_SPAWN_MAX`,
  `PARTICLE_LIFE_MAX`, `ASTEROID_VEL_MAG_MAX` (already documented in
  `games/limits.py`); `games/games/case_bank/constants.py`
  `HISTORY_VERSION` (a version, not a limit).
- Format-mandated values: `documents/indd/container.py` `PAGE_SIZE`
  (4096), `documents/indd/database.py` `SEGMENT_MAX` (`0xF70`,
  InDesign segment length).
- Classifier/confidence cutoffs (0 has no meaning): `browser/
  ocr_solver.py` `MIN_OCR_CONFIDENCE`, `browser/slider_solver.py`
  `MIN_GAP_CONFIDENCE`, `browser/recipes.py` `MATCH_THRESHOLD`,
  `documents/requirements.py` `SIMILARITY_THRESHOLD`,
  `finance/budgets.py` `WARN_THRESHOLD`/`OVER_THRESHOLD` (alert
  fractions — domain rules, per `finance/limits.py` docstring).
- Versions: `craftlibs/ai/history.py` `HISTORY_SCHEMA = 1`.

## What is left for later slices

- **364 cap-like env knobs** still unregistered (heuristic list;
  true count is higher — see §1). Biggest clusters: CORE 40,
  TRIGGER 22, SECURITY 16, AUDIO 13, MEDIA 13, VISUALS 12, VOICE 10,
  CONTEXT 9, RETRIEVAL 8, ARENA/CAPTCHA/NOVEL/PROPERTY/SCHEDULER/
  SEARCH/SKILL 7 each. These live at call sites, not in limits
  modules — each cluster is a slice-sized registration + `_ENV_MAP`
  job. Regenerate the list with: `grep -rhoE '"NM_[A-Z][A-Z0-9_]+"'
  nomorals --include='*.py' | sort -u`, minus registered keys from
  `caps_data()`, filtered by the cap-like tokens above (widen the
  token list with `_ROUNDS`, `_MIN`, `_TOP_N`, …).
- **520 enforced hardcoded constants** still unconverted (538 − 18).
  Biggest clusters: agents 108, social 62, media 54, tools 35,
  research 20, audio 14, community 13, games 13, autonomy/core/
  voice 11 each, llm 10. Regenerate with an AST Name-use scan over
  module-level cap-named numeric assignments (see §1); each item
  needs the probe this slice did (enforced? already resolver-backed?
  domain constant?) before converting.
- **135 legacy constants** (definition only, no code use) — harmless
  documentation, but a later slice may delete them or leave them;
  they are not live caps.
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- **CLI display**: `nm core caps` renders only the first 20 caps
  (header is honest: "caps: 331"); the view should page or say
  "showing 20 of 331". Pre-existing renderer truncation, not
  introduced here.
- **3 pre-existing test failures** (fail identically on pristine
  `b0ed40b`): `test_connector_wiring.py::
  TestPaidBackendDispatch::test_vault_locked_is_clear_not_bare`,
  `...::test_backend_status_never_raises_and_lists_paid` (vault
  migration refusal in this environment, not a caps issue),
  `test_gapfix_health_drift.py::test_ensure_is_idempotent`
  (scheduler double-registration). Not touched by this slice.

## Tests

New: `tests/test_caps_slice13.py` — 25 tests (registry totals,
per-table registration, exclusions, `_ENV_MAP` coverage, every
Part B resolver default/override/0, and enforcement for each
converted cap including the 0-lifts-it case).

Affected suites, branch vs pristine-`b0ed40b` baseline
(`nomorals-2.0-gc-s12` worktree, same 22 files):
baseline 827 tests — 823 passed, 3 failed (the pre-existing three
above), 1 skipped; branch 852 tests — 848 passed, same 3 failed,
1 skipped. Zero regressions.

## Boot probe

`NM_HOME=<fresh dir> python3 -m nomorals core caps` → exit 0 in
~4s, header `caps: 331 · unlimited: 96 · protective: 142`. The only
stderr is the pre-existing "no llm.provider configured — SCRIPTED
MOCK provider" warning (isolated home, no provider configured).
"Devon: ready" was **not** observed and is not claimed — the caps
command does not print it.
