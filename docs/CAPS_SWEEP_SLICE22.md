# Caps sweep — slice 22 (round 4)

Branch: `feat/games-classes-improve-slice22` (base `cdad69d`, slice 21).
Registry before: **484 caps** (187 unlimited, 163 protective).
Registry after: **525 caps** (203 unlimited, 170 protective) — **+41**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s22` worktree arrived mid-checkout again:
the first `git status` showed the familiar thousands of deleted
files (7,591). Restored with `git restore .` and verified
`git status` clean at `cdad69d` before touching anything.

## Census (before building)

Per the census skill: every candidate knob was probed at its
enforcement point first — no limits-table existed in most of the
ten packages, so each key's 0 semantics were read off its call
site. Registration only everywhere; call sites keep their own
resolution, behaviour unchanged. Pre-existing tables were extended
rather than duplicated: `nomorals/property/limits.py` (`KNOBS`)
and `nomorals/training/caps.py` (`CAPS`) gained registration
loops; `nomorals/voice/standalone.py` (slice 21) was the pattern
for those. New `caps.py` modules follow the `nomorals/context/caps.py`
pattern (table + import-time registration loop).

## What this slice converted

### Part A — 2 RETRIEVAL caps

New `RETRIEVAL_CAPS` table + loop in `nomorals/retrieval/caps.py`
(new module), area `"retrieval"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_RETRIEVAL_OVERFETCH` | 3 | `spine.py:67` (`mult <= 0` → `max(top, 1_000_000)`, 0 = all) |
| `NM_RETRIEVAL_EMBED_CACHE` | 0 | `spine.py:397` (`cap > 0` guard, 0 = unlimited) |

### Part B — 1 ARENA cap

New `ARENA_CAPS` table + loop in `nomorals/agents/arena/caps.py`
(new module), area `"arena"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_ARENA_ANTI_REPEAT_WINDOW` | 10 | `topics.py:517` ("0 disables"), `:562` (`window <= 0` skips recording), `core.py:506` (`max(0, int(raw))`) — 0 disables the anti-repeat constraint |

### Part C — 3 MEMORY caps

New `MEMORY_CAPS` table + loop in `nomorals/memory/caps.py`
(new module), area `"memory"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_MEMORY_WEIGHT_MAX_STEP` | 0.10 | `manager.py:2206` (`max_step > 0` guards the clamp, 0 = unlimited step) |
| `NM_MEMORY_TOMBSTONE_RETENTION_DAYS` | 0 | `manager.py:1283` ("0 = forever, default") |
| `NM_MEMORY_TOTAL_RECALL_RETENTION_DAYS` | 0 | `total_recall.py:474` (`days <= 0` returns without purging) |

### Part D — 7 PROPERTY caps

Registration loop over the existing `KNOBS` table in
`nomorals/property/limits.py` (already an owner module), area
`"property"`. A `None` default in `KNOBS` means unlimited and is
registered as 0; the ledger is 0 and the address window is 80.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_PROPERTY_MAX_FIELD_CHARS` | 0 | `limits.py:50` (`cap()` → `None` = unlimited) |
| `NM_PROPERTY_MAX_COMPS_SHOWN` | 0 | `value.py:181` via `take()` |
| `NM_PROPERTY_HISTORY_LIMIT` | 0 | `value.py:427` via `_env_cap` |
| `NM_PROPERTY_MAX_HISTORY_IMPORT` | 0 | `passport.py:361` |
| `NM_PROPERTY_MAX_SIGNAL_REASONS` | 0 | `scam.py:811` |
| `NM_PROPERTY_FAILURE_LEDGER_MAX` | 0 | `failures.py:34` (0 = unlimited) |
| `NM_PROPERTY_ADDRESS_WINDOW_CHARS` | 80 | `scam.py:638` (0 = line-bounded unlimited) |

### Part E — 7 SEARCH caps

New `SEARCH_CAPS` table + loop in `nomorals/search/caps.py`
(new module), area `"search"`.

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_SEARCH_BACKEND_MAX_RESULTS` | 0 | | `web.py:139` (`cap > 0` guard) |
| `NM_SEARCH_PARALLEL_WORKERS` | 8 | | `federated.py:506` (`_workers <= 0` → all searchable) |
| `NM_SEARCH_PROBE_BUDGET_S` | 30.0 | ✓ | `federated.py:461` (`_budget > 0` else infinite phase deadline; the 2026-11-11 900 s wall-kill guard) |
| `NM_SEARCH_PROBE_TIMEOUT_S` | −1.0 | | `federated.py:411` (`_env_probe >= 0` overrides; 0 = no per-probe deadline, `:472`); −1 = caller's default |
| `NM_SEARCH_PER_SOURCE_MULT` | 2.0 | | `federated.py:445` (`_mult <= 0` → `max(limit, 1_000_000)`, 0 = fetch all) |
| `NM_SEARCH_SNIPPET_CHARS` | 1200 | | `web.py:540` (`> 0` guard) |
| `NM_SEARCH_TITLE_CHARS` | 300 | | `web.py:540` (`> 0` guard) |

### Part F — 8 SKILL caps

New `SKILL_CAPS` table + loop in `nomorals/skills/caps.py`
(new module), area `"skill"`. Note the defaults are the
**enforcement-point** defaults: they differ from the
`SkillsSettings` dataclass defaults in `nomorals/core/config.py`
(e.g. settings `max_retries` is 2, the manifest fallback is 10;
settings `bench_window` is 20, the bench fallback is 500) — the
call sites, not the settings object, enforce, so the call-site
values are registered.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_SKILL_BENCH_WINDOW` | 500 | `bench.py:117` (0 → SQLite no-limit `−1`) |
| `NM_SKILL_BUNDLE_FILES` | 200 | `filebook.py:156` (0 = all) |
| `NM_SKILL_MAX_DESCRIPTION` | 200 | `manifest.py:77` `env_cap` (0 → `None` = unlimited) |
| `NM_SKILL_MAX_LICENSE` | 64 | `manifest.py:77` `env_cap` |
| `NM_SKILL_MAX_OWNER` | 128 | `manifest.py:77` `env_cap` |
| `NM_SKILL_MAX_RETRIES` | 10 | `manifest.py:77` `env_cap` |
| `NM_SKILL_MAX_TAGS` | 16 | `manifest.py:77` `env_cap` |
| `NM_SKILL_ROUTE_LIMIT` | 3 | `filebook.py:74` (0 = unlimited → `None`) |

### Part G — 3 STORAGE caps

New `STORAGE_CAPS` table + loop in `nomorals/storage/caps.py`
(new module), area `"storage"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_STORAGE_HOUSEKEEPING_QUEUE_RETENTION_SECONDS` | 604800.0 | `health.py:561` (`retention == 0` skips the purge — keep forever) |
| `NM_STORAGE_HOUSEKEEPING_BLOB_TRASH_RETENTION_SECONDS` | 0.0 | `health.py:580` (only empties when `> 0` — never empty) |
| `NM_STORAGE_HOUSEKEEPING_ANALYTICS_EXPORTS_RETENTION_SECONDS` | 0.0 | `health.py:618` (only purges when `> 0` — never purge) |

### Part H — 2 ADAPTIVE + 1 LLM caps

`LLM_CAPS` + `ADAPTIVE_CAPS` tables + loops in
`nomorals/llm/caps.py` (new module), areas `"llm"` / `"adaptive"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_LLM_MAX_TOKENS_CAP` | 0 | `base.py:429` (`cap > 0` guards `min(cap, max_tokens)`) |
| `NM_ADAPTIVE_BUDGET_TOKENS` | 0 | `adaptive_budget.py:134` (`has_budget` false when both budgets are 0 — pure allow) |
| `NM_ADAPTIVE_BUDGET_COST_USD` | 0.0 | same gate |

### Part I — 1 POWER cap

`POWER_CAPS` table + loop in `nomorals/power/config.py`
(new owner module), area `"power"`.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_POWER_MAX_DEFERRALS` | 10 | `scheduler.py:152` (`max_deferrals > 0` guards escalation — 0 = never escalate on count) |

### Part J — 6 TRAIN caps

Registration loop over the existing `CAPS` table in
`nomorals/training/caps.py` (new owner module), area `"train"`.
All six keep protective finite defaults — the module docstring
says "a bound that protects against a runaway cost keeps a
protective default" — but every one is overridable to 0.

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_TRAIN_MAX_STEPS` | 6000 | `caps.py` docstring (0 writes `None` — whole epoch) |
| `NM_TRAIN_MAX_ROW_CHARS` | 1600 | `caps.py` docstring (0 writes `None` — no trim) |
| `NM_TRAIN_MAX_ROWS` | 50000 | `free_datasets.py:118` (0 = unlimited) |
| `NM_TRAIN_BUFFER_CAPACITY` | 2000 | `caps.py` docstring (0 keeps every pair) |
| `NM_TRAIN_MAX_RUNS` | 50 | `caps.py` docstring (0 keeps all history) |
| `NM_TRAIN_MAX_PENDING` | 500 | `caps.py` docstring (0 keeps all pending turns) |

### Part K — wiring

- `CAP_OWNER_MODULES` gains `nomorals.retrieval.caps`,
  `nomorals.agents.arena.caps`, `nomorals.memory.caps`,
  `nomorals.property.limits`, `nomorals.search.caps`,
  `nomorals.skills.caps`, `nomorals.storage.caps`,
  `nomorals.llm.caps`, `nomorals.power.config`,
  `nomorals.training.caps`. Slice 19's guard test (every
  `register_cap` call site must be an owner module) stays green.
- `_ENV_MAP` gains 14 entries: the 4 missing `NM_SKILL_*`
  keys (`direct:nomorals/skills/filebook.py` /
  `manifest.py`), `NM_LLM_MAX_TOKENS_CAP`
  (`direct:nomorals/llm/base.py`), the 3 `NM_POWER_*` keys and
  the 6 `NM_TRAIN_*` keys (`direct:…/config.py` / `caps.py`).
  The two power backoff caps are in `_ENV_MAP` too (it maps
  env knobs generally, not only registered caps) even though
  they are excluded from the registry — see below.

## The two corrections found while probing

**Power backoff caps — the docstring was wrong.**
`nomorals/power/config.py` claimed "``0`` means unlimited
wherever a cap is involved (backoff caps, max deferrals)" and
"``0`` = no cap" for both backoff caps. The enforcement says
otherwise: `BackoffPolicy._expo` (`backoff.py:64`) takes
`min(self.cap, base * 2**attempt)` with no `> 0` guard, so a 0
cap makes *every* delay 0 — immediate requeue, the strictest
setting, not "no cap". Both caps are therefore excluded from
the registry (slice-13 precedent: registering them would lie),
and the docstring is corrected to state the truth. Proved live
in `tests/test_caps_slice22.py`:
`BackoffPolicy(base=30, cap=0).next_delay(3) == 0.0`.

**Skill settings defaults ≠ enforcement defaults.**
`SkillsSettings` in `nomorals/core/config.py` says
`max_retries=2`, `max_description=0`, `bench_window=20`,
`route_limit=5`; the call sites enforce 10 / 200 / 500 / 3.
The registry records the call-site values (the slice-19 rule:
each entry's default is read off the call site it names). No
behaviour changed; the discrepancy is noted here for a later
slice to reconcile if the settings object is ever wired through.

## Exclusion list (verified, with evidence)

93 keys probed and deliberately not registered — the registry
contract is "0 = unlimited", and registering any of these would lie.

**`0` does not mean unlimited (slice-13 precedent):**
- `NM_ARENA_RESEARCHER_MAX` / `NM_ARENA_RESEARCHER_DEDUPE_DAYS` /
  `NM_ARENA_TICK_BUDGET_S` / `NM_ARENA_SURVEY_BUDGET_S` — 0 falls
  back to the default (`loop.py:53-116`).
- `NM_ARENA_RESEARCH_PAGES` — `max(1, min(…, 8))`
  (`core.py:160`); 0 means one page.
- `NM_CAPTCHA_PER_MINUTE` / `NM_CAPTCHA_PER_DAY` — `len(stamps) >=
  per_day` (`captcha.py:602-608`); 0 allows zero solves.
- `NM_CAPTCHA_DAILY_CAP_USD` / `NM_CAPTCHA_MONTHLY_CAP_USD` —
  `can_spend` returns `(False, "paid solving disabled (spend cap
  is 0)")` (`captcha.py:1233`).
- `NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT` — 0 falls back to the
  default 5 (`brain.py:1681`).
- `NM_ADAPTIVE_BUDGET_MIN_CONTEXT_TOKENS` — `max(256, int(… or
  1024))` (`adaptive_budget.py:118`); 0 falls back to 1024.
- `NM_LLM_TIMEOUT` — settings validation rejects ≤ 0
  (`config.py:3854` "llm.timeout must be > 0").
- `NM_LLM_LOCAL_DRAFT_MAX` / `NM_LLM_LOCAL_DRAFT_MIN` —
  `max(1, int(…))` (`local_server.py:438`); 0 means one token.
- `NM_POWER_DEFERRAL_BACKOFF_CAP` / `NM_POWER_BUDGET_BACKOFF_CAP`
  — 0 means a zero delay (`backoff.py:64`), not "no cap".
- `NM_STORAGE_HOUSEKEEPING_BLOB_TMP_OLDER_THAN_SECONDS` — an age
  threshold: 0 purges *every* tmp file (`health.py:596`).

**Thresholds, not caps (slice-21 NOVEL precedent):**
- `NM_RETRIEVAL_MIN_SCORE` (relevance floor),
  `NM_MEMORY_WEIGHT_FLOOR` / `NM_MEMORY_WEIGHT_CEILING`
  (tuning bounds on a weight in [0, 1]),
  `NM_ADAPTIVE_BUDGET_DOWNGRADE_AT` / `_TRUNCATE_AT` / `_DEFER_AT`
  (adaptation fractions), `NM_LLM_LOCAL_DRAFT_P_MIN`
  (acceptance floor), `NM_POWER_LOW_BATTERY_PCT` (low-battery
  threshold) — 0 loosens or tightens the verdict, never lifts a bound.
- `NM_SKILL_PROMOTE_AFTER` — a threshold (successes needed);
  0 means "promote on the first success", not unlimited.

**Ranking params / multipliers / sizing (slice-20 RETRIEVAL precedent):**
- `NM_RETRIEVAL_MMR_LAMBDA` / `NM_RETRIEVAL_RRF_K` /
  `NM_RETRIEVAL_BM25_K1` / `NM_RETRIEVAL_BM25_B` — ranking params.
- `NM_RETRIEVAL_HASH_DIM` — vector sizing; 0 falls back to 512.

**Cadences / delays (slice-21 SCHEDULER precedent):**
- `NM_ARENA_RESEARCHER_HOURS` / `NM_ARENA_INTERVAL_HOURS`,
  `NM_MEMORY_MAINTENANCE_INTERVAL`,
  `NM_STORAGE_HOUSEKEEPING_INTERVAL_SECONDS`,
  `NM_POWER_DEFERRAL_BACKOFF_S` / `NM_POWER_BUDGET_BACKOFF_S`,
  `NM_CAPTCHA_ERROR_COOLDOWN` (backoff base delay).

**Modes / booleans / names / paths / secrets:**
- `NM_ARENA_ENABLED` / `NM_ARENA_BUILD`,
  `NM_CAPTCHA_API_MODE` (`legacy` / `json`), `NM_CAPTCHA_SOLVER`,
  every `NM_MEMORY_*_MODE` / `NM_MEMORY_TWO_TIER` /
  `NM_MEMORY_TOTAL_RECALL_ENABLED`, `NM_SEARCH_FANOUT` /
  `NM_SEARCH_FUSION`, `NM_SKILL_ALLOW_ENV`,
  `NM_STORAGE_FTS` and the nine housekeeping booleans,
  `NM_POWER_BACKOFF_STRATEGY` / `NM_POWER_TICK_SPEC`,
  `NM_LLM_PROVIDER` / `NM_LLM_ACTIVE_MODEL` /
  `NM_LLM_LOCAL_MODEL` / `NM_LLM_LOCAL_DRAFT_MODEL` /
  `NM_LLM_LOCAL_LORA` / `NM_LLM_LOCAL_HOST` /
  `NM_LLM_FALLBACK_CHAIN` / `NM_LLM_BUDGET_MODE` /
  `NM_LLM_SYSTEM_PROMPT` / `NM_LLM_CACHE_DIR` /
  `NM_LLM_CASSETTE_DIR` / `NM_LLM_API_KEY` / `NM_LLM_LOCAL_PORT` /
  `NM_LLM_ALLOW_MOCK_FALLBACK` / `NM_LLM_REQUIRE_PROVIDER` /
  `NM_LLM_LOCAL_AUTO_START` / `NM_LLM_VERIFY_AT_STARTUP` /
  `NM_LLM_CASSETTE` / `NM_LLM_REPLAY`.

**Not caps at all:**
- `NM_SKILL_TEST_WORD` — no production code reads it; it only
  appears in `tests/test_skills_standalone.py` as a fixture env
  var for `$env.VAR` wiring tests.

## What is left for later slices

- **Cap-like env knobs still unregistered.** The 12 clusters
  scoped by slice 21 are now closed: every key in RETRIEVAL (8),
  ARENA (10), CAPTCHA (7), MEMORY (23), PROPERTY (7), SEARCH (9),
  SKILL (12), STORAGE (15), ADAPTIVE (7), LLM (25), POWER (8)
  and TRAIN (7) is either converted (41) or excluded with
  evidence (93). Raw re-measure on the branch: 1,380 `NM_*`
  keys in the code, 525 registered, 855 unregistered — but that
  raw count includes modes, booleans, names, paths and secrets,
  so it is not the slice-21 token-filter number (364); the
  filter's remaining items are the precise-scan remainder below.
  Next targets: the precise-scan remainder (RESOURCE throttles,
  RETRIEVAL ranking params, SCAM thresholds) and slice 19's 354
  hardcoded constants.
- **91 legacy constants** (definition only, no code use).
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- Pre-existing failures found on the base and **not** fixed here
  (verified identical on pristine `cdad69d` in the
  `nomorals-2.0-gc-s22-base` worktree): the 2
  `test_caps_slice6.py` failures (`_ALREADY_CONVERTED_SPECS`
  unpacks 3-tuples but the specs are now 4-tuples — a stale
  test from a later media change, unrelated to this slice).

## Tests

New: `tests/test_caps_slice22.py` — 31 tests (registry totals,
per-table registration, owner-module coverage, `_ENV_MAP`
coverage for the 41 new keys, the 93-key exclusion list,
enforcement probes for retrieval overfetch/embed-cache, arena
anti-repeat recording, search backend limit/probe timeout,
skill `env_cap`/bench window, property clip/address window,
memory weight-step (live `MemoryManager` probe: step 0 →
lexical 0.8986, default step → 0.3125) and total-recall
retention, storage queue retention, LLM max-tokens cap,
adaptive budget `has_budget`, power max-deferrals escalation
plus the backoff-cap exclusion proof, captcha rate-limit/spend
exclusion proofs, train caps snapshot, and an env-knob-changes-
registry-value check).

Updated: totals + `EXPECTED_AREAS` in
`tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
(also the caps-view counts: `+444 more` → `+485 more`,
`+482 more` → `+523 more`, counts 484 → 525),
`tests/test_caps_slice20.py`, `tests/test_caps_slice21.py`.

Affected suites, branch vs pristine-`cdad69d` baseline (same files;
pytest under `~/.venv-s10/bin/python`):
- Cap suites (`test_caps_slice22/21/13/19/20/6`,
  `test_core_caps_round`, `test_media_caps`,
  `test_config_mapping`, `test_media_pipeline_g3`):
  baseline 251 test cases — 249 passed, **2 failed** (both the
  pre-existing slice-6 stale-unpack failures); branch **282
  test cases (+31 new slice-22 tests), 280 passed, 2 failed** —
  the same 2 pre-existing failures, nothing new.
- Wide suites (retrieval spine, search federated/web, skills
  manifest/bench/filebook, property limits/scam/value, storage
  health, memory manager/governance, llm base/adaptive-budget,
  power config/scheduler/backoff, training caps, arena
  topics/sampling, captcha): branch **521 tests — 509 passed,
  12 failed**, every failure pre-existing on the pristine base:
  batch 1 (273 tests) — 8 failed, all in `test_captcha.py`
  (the same file alone on base has **10** failures);
  batch 2 (248 tests) — 3 failed in `test_storage.py`
  `TestLockRetry` (base has **5** in the storage+llm pair —
  timing-sensitive lock-retry tests, flaky under load) and 1
  failed in `test_gapfix_train_quick.py`
  (`test_quick_completes_in_bounded_time`, wall-clock bound;
  the single test on base took 863.73 s against the 600 s
  bound, so it fails there too). The non-captcha batch-1
  files (198 tests) pass clean on branch.
- Flakes observed while testing (not failures of this slice):
  one `SizeCapTests` sendfile error in the first branch cap run
  (passed in isolation and on rerun), and several pytest runs
  dying in seconds with exit 120 and empty output while the
  8 GB box sat at ~150 MB free — retries of the identical
  command succeed, so this is memory-pressure flakiness from
  concurrent agents' test work, not a code problem.

## Boot probe

`NM_HOME=<fresh dir> python -m nomorals core caps` → exit 0 in
~37 s, header `caps: 525 · unlimited: 203 · protective: 170`.
`--json` agrees (525/203/170) and the new keys
(`NM_SEARCH_TITLE_CHARS`, `NM_TRAIN_MAX_ROWS`,
`NM_RETRIEVAL_EMBED_CACHE`, `NM_ARENA_ANTI_REPEAT_WINDOW`,
`NM_PROPERTY_FAILURE_LEDGER_MAX`, `NM_MEMORY_WEIGHT_MAX_STEP`,
`NM_SKILL_MAX_TAGS`,
`NM_STORAGE_HOUSEKEEPING_QUEUE_RETENTION_SECONDS`,
`NM_ADAPTIVE_BUDGET_TOKENS`, `NM_LLM_MAX_TOKENS_CAP`,
`NM_POWER_MAX_DEFERRALS`) are all present. The only stderr is
the pre-existing "no llm.provider configured — SCRIPTED MOCK
provider" warning (isolated home, no provider configured).
"Devon: ready" was **not** observed and is not claimed — the caps
command does not print it.
