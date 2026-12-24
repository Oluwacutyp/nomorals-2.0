# Caps sweep — slice 23 (round 5: hardcoded constants)

Branch: `feat/games-classes-improve-slice23` (base `0ee7c81`, slice 22).
Registry before: **525 caps** (203 unlimited, 170 protective).
Registry after: **566 caps** (203 unlimited, 172 protective) — **+41**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s23` worktree arrived mid-checkout again:
the first `git status` showed the familiar thousands of deleted
files, staged. The setup `git worktree add` was still running
(`git reset --hard` in flight, `index.lock` held); after it
finished, `git status` was clean at `0ee7c81` with no restore
needed. Verified clean before touching anything.

## Census (before building)

Per the census skill: slice 19's AST scan was re-run live on this
branch (module-level `MAX_*` / `*_LIMIT` / `*_CAP` / `*_TIMEOUT` /
`*_TTL` / `*_MAX` / `*_MIN` numeric assignments with a Name-use
check) — **445 total, 296 enforced, 149 legacy** (slice 19 said
354 enforced / 91 legacy; the enforced count fell because slices
20–22 converted some constants-as-defaults, and the legacy count
differs because this run also counts `AnnAssign` constants).
Biggest enforced clusters, unchanged in rank: agents 73, social
35, media 28, tools 27, research 13, craftlibs 13, games 12.

Every converted constant was probed at its enforcement point
first. The recurring trap: a plain `items[:N]` slice returns
*nothing* when N is 0, and `items[-N:]` returns *everything*
when N is 0 — so 0 = unlimited has to be built at each site,
never assumed from the constant's name. Registration only
everywhere else; behaviour at defaults is unchanged.

## What this slice converted (41)

New shared helper: `core.limits.take(items, limit)` — first N
items, all of them when the limit is unlimited; the `[:0]`
counterpart of the existing `tail()`. Every first-N enforcement
site converted here goes through it.

### Part A — 29 AGENTS caps (display/prose family + lookups)

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_AGENTS_ALERT_POLICY_LINE_REASON_MAX` | 200 | `alert_policy.py:290` (`cap and len > cap` guard; whole reason shown) |
| `NM_AGENTS_ALERT_PROSE_LINE_LIMIT` | 40 | `alert_templates.py:79` (default arg; `take()` + guard in `_prose_sections`) |
| `NM_AGENTS_JOB_REPORT_LIST_LIMIT` | 10 | `job_reports.py:617` (`take()`; the `Field(list_limit=…)` path in `present.py:494` already treats 0 as unlimited) |
| `NM_AGENTS_JOB_REPORT_PROSE_LINE_LIMIT` | 40 | `job_reports.py:285,564` (`take()` + guard) |
| `NM_AGENTS_JOB_REPORT_CHAT_FAILURE_LINE_MAX` | 200 | `job_reports.py:864` (`cap and …` guard) |
| `NM_AGENTS_BRIEFING_MAX_PER_SOURCE` | 3 | `morning_briefing.py:383,612,679` (`take()`) |
| `NM_AGENTS_BRIEFING_MAX_WORDS` | 600 | `morning_briefing.py:76` (slots; 0 → every section at its 15-line ceiling) |
| `NM_AGENTS_COGNITION_THINKING_TEXT_CAP` | 500 | `cognition.py:1047` (guard; whole result copied) |
| `NM_AGENTS_CODING_STEP_LINE_CAP` | 150 | `coding.py:755` (`cap and …` guard) |
| `NM_AGENTS_CODING_STEP_GIST_CAP` | 56 | `coding.py:665` (`_one_line` now returns the text whole when `cap <= 0`) |
| `NM_AGENTS_CODING_STEP_REASON_CAP` | 64 | same `_one_line` guard |
| `NM_AGENTS_CODING_STEP_TEST_ID_CAP` | 48 | same `_one_line` guard |
| `NM_AGENTS_CODING_RUN_LINE_CAP` | 140 | same `_one_line` guard |
| `NM_AGENTS_CODING_STEP_ACCOUNT_FULL_LIMIT` | 8 | `coding.py:793` (`not cap or …` — 0 renders every step) |
| `NM_AGENTS_CODING_DEEP_FILE_CAP` | 6 | `coding.py:3537,3541` (`take()` + guard) |
| `NM_AGENTS_TOOL_LOOP_OBSERVATION_LIMIT` | 4000 | `tool_loop.py:897` (renderer already treats `_limit <= 0` as no truncation) |
| `NM_AGENTS_TOOL_LOOP_REMAINDER_LIMIT` | 64 | `tool_loop.py:65` (`store_remainder` already treats 0 as unlimited) |
| `NM_AGENTS_LOOKUP_MESSAGE_DIG_LIMIT` | 5 | `lookup_deepdig.py:101` (0 → 100: Telegram `SearchGlobal` takes at most 100 per request, and the downstream `max(1, limit)` turns 0 into 1) |
| `NM_AGENTS_LOOKUP_SWEEP_LIMIT` | 8 | `lookup_deepdig.py:192` (0 → 1_000_000: the sweep stops at its last site anyway) |
| `NM_AGENTS_LOOKUP_LOCAL_DETAIL_LIMIT` | 3 | `lookup_deepdig.py:904,917,941,947` (`take()` / `tail()`) |
| `NM_AGENTS_LEXICON_MAX_TERM_LEN` | 80 | `research_lexicon.py:278,352` (`cap and …` guards) |
| `NM_AGENTS_TEACHINGS_SERVED_ITEMS_LIMIT` | 2000 | `teachings.py:644,668` (SQL: 0 → 1_000_000, since `LIMIT 0` returns nothing; in-memory: `tail()`) |
| `NM_AGENTS_TEACHINGS_PASSAGE_LIMIT` | 1200 | `teachings.py:166` (`clean_passage` returns the passage whole when `limit <= 0`) |
| `NM_AGENTS_TOPIC_LEDGER_CAP` | 200 | `topic_engine.py:229,234` (`take()`; `_evict` returns all when 0) |
| `NM_AGENTS_OUTCOME_MAX_EVIDENCE_PER_RUN` | 6 | `outcome_steward.py:1337` (`take()`) |
| `NM_AGENTS_NEWS_TIER_BACKLOG_MAX` | 200 | `news.py:1589,1594` (`take()`; SQL: 0 → 1_000_000) |
| `NM_AGENTS_OPPORTUNITY_SHORTLIST_MAX` | 5 | `opportunity_hunt.py:558` (`cap and …` guard) |
| `NM_AGENTS_OPPORTUNITY_MAX_PAYOUT_DOCS` | 3 | `opportunity_hunt.py:228` (`cap and …` guard) |
| `NM_AGENTS_OPPORTUNITY_MAX_RUNS_KEPT` | 52 | `opportunity_hunt.py:543,619` (`tail()` — the old `[-0:]` already returned everything, undocumented; now explicit) |

### Part B — 8 SOCIAL caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_SOCIAL_CHATOPS_TAG_CAP` | 100 | | `chatops.py:135` (`chunk_mentions`: 0 tags everyone, `capped=False`) |
| `NM_SOCIAL_GROUP_BOARDS_LIMIT` | 25 | | `group_boards.py:300` (`take()`) |
| `NM_SOCIAL_GROUP_HEALTH_SILENT_LIST_CAP` | 10 | | `group_health.py:472` (`take()`) |
| `NM_SOCIAL_GROUP_HEALTH_TOPIC_READ_LIMIT` | 500 | | `group_health.py:99` (0 → 1_000_000: `messages_after` has no unlimited sentinel) |
| `NM_SOCIAL_GROUP_TAG_MAX` | 16 | | `group_p5.py:72` (`cap and …` guard) |
| `NM_SOCIAL_DIGEST_READ_LIMIT` | 500 | | `whatsapp_digest.py:244` (0 → 1_000_000, same reason) |
| `NM_SOCIAL_RELAY_MAX_TARGETS_PER_RUN` | 50 | ✓ | `cross_relay.py:176` (guard; unbounded fan-out in one run is the runaway this bound prevents) |
| `NM_SOCIAL_MASS_ACTIONS_MAX_ACCOUNTS_PER_RUN` | 200 | ✓ | `mass_actions.py:838` (`take()`; one run touching every linked account is the runaway) |

### Part C — 4 TOOLS caps

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_TOOLS_DELIVER_MAX_TOPIC_CHARS` | 200 | `deliver_report.py:268` (`cap and …` guard; no truncation, no warning) |
| `NM_TOOLS_DELIVER_MAX_TITLE_CHARS` | 200 | `deliver_report.py:272` (same) |
| `NM_TOOLS_DELIVER_MAX_SECTION_TITLE_CHARS` | 200 | `deliver_report.py:278` (same) |
| `NM_TOOLS_DELIVER_MAX_SECTION_BODY_CHARS` | 100_000 | `deliver_report.py:284` (same) |

### Part D — wiring

- `CAP_OWNER_MODULES` gains the 22 converted modules (14 agents,
  7 social, 1 tools). The slice-19 guard test (every
  `register_cap` call site must be an owner module) stays green.
- `_ENV_MAP` gains all 41 keys (`direct:<owner module>`).
- Totals + `EXPECTED_AREAS` updated in
  `test_caps_slice13/19/20/21/22.py` (agents 4 → 33, new areas
  social 8 / tools 4; caps-view counts 525 → 566, `+485` → `+526`,
  `+523` → `+564`).

### Part E — the two slice-6 failures, fixed

`tests/test_caps_slice6.py` unpacked
`media_caps._ALREADY_CONVERTED_SPECS` as 3-tuples at lines 60 and
131, but slice 20 added a 4th (protective) element to
`NM_MEDIA_MAX_MB`. Both sites now unpack `* _rest`, and the
table's type annotation in `nomorals/media/caps.py` now admits
the 4-tuple. Verified failing on the pristine base before the
fix, passing after.

## The two corrections found while probing

**`morning_briefing` slots used `weights` before it existed.**
The first cut of the `MAX_WORDS` guard read `15 * len(weights)`
on the line before `weights` is computed (`UnboundLocalError`
at runtime, caught by the new test). Fixed to `15 * n`
(`n = len(priorities)`, defined at the top).

**`_one_line` with cap 0 truncated to `flat[:-1]`.**
`coding.py:_one_line` returned `flat[:cap - 1]` whenever the
text exceeded the cap, so a 0 cap produced a near-whole line
plus "…" instead of the whole line. The guard now lives in
`_one_line` itself (`cap <= 0` → whole text), covering all
four step caps at once.

## Exclusion list (verified, with evidence)

39 constants probed and deliberately not converted, recorded in
`tests/test_caps_slice23.py::EXCLUDED_HARDCODED` (each with the
env key it *would* have had, asserted absent from the registry,
and the definition asserted still live):

- **Timeouts / durations, not caps:** `GRADLE_TIMEOUT` (1800),
  `_STEP_TIMEOUT` (90.0), `_TEST_TIMEOUT` (1500),
  `MAX_HOURS` (168.0).
- **Thresholds / tuning params, not bounds:** `FRICTION_LIMIT`,
  `MAX_DRAWDOWN_PCT`, `MAX_TARGET_R` (judgment — first-target
  payoff cap), `_EV_BASE_MIN`, `MAX_WEIGHT_STEP` /
  (Golden Swing focus 3 later converted the three trading
  thresholds above into registered caps — see
  `tests/test_goldenswing_caps.py` — so they are no longer
  excluded; the rest of this list still is.)
  `MAX_THRESHOLD_STEP`, `COMMENT_FLOOD_MIN`,
  `_DELIBERATION_MEDIUM_MIN`, `MAX_CONSECUTIVE_FAILURES`,
  `TOP_PICK_MIN` / `HIGH_ENERGY_MIN` / `QUICK_HIT_MIN`,
  `_PLANT_DRIFT_LIMIT` / `_STEP_LIMIT` / `_ROOT_V_MAX`.
- **Game / trading design params** (0 changes the game, it does
  not lift a bound): `MAX_OPEN_POSITIONS`,
  `MAX_CONSECUTIVE_LOSSES`, `MAX_TASKS_PER_DIMENSION`,
  `MAX_STEPS` (craftanything — a 0-step agent does nothing),
  `MAX_VERIFIER_WORKERS`, `MAX_INFLIGHT_DEFAULT`,
  `_DEFAULT_SCORE_CAP`, `_RD_CAP`.
- **Already unlimited (default 0):** `MAX_WORKERS`
  (build_swarm), `MAX_PLAN_FILES`, `UNDO_CAP`,
  `MAX_READ_BYTES` / `MAX_WRITE_BYTES`, `MAX_IMAGE_BYTES` /
  `MAX_VIDEO_BYTES`.
- **Already env-backed** (the constant is only the env
  default): `MAX_BEATS_PER_SWEEP` / `MAX_RESULTS_PER_BEAT` /
  `MAX_CANDIDATES_PER_SWEEP` in `media/explore/engine.py`
  (read via `_cap()` / `env_cap`; already registered in
  `_ALREADY_CONVERTED_SPECS`).
- **Protocol / format-mandated:** `MAX_ZOOM` (22, map zoom),
  `CALLBACK_DATA_LIMIT` (64 bytes, Telegram callback data).

## What is left for later slices

- **255 enforced hardcoded constants** remain (re-measured
  after this slice: 404 total, 255 enforced, 149 legacy;
  agents 44, media 28, social 27, tools 23, research 13,
  craftlibs 13, games 6, maps 8). Next targets in rank order:
  agents remainder (partner picks/claims/owner-replies,
  reverse-graph/firmware, skill distillation/evolution/proving,
  apkforge class-names cap, watcher/watchers retention with
  their SQL `LIMIT ?` sites, arena-researcher run retention,
  pumpdesk board limits), then media (explore feed limit,
  lyrics cache, album/track lookup limits, music-card title,
  picklist TTLs are timeouts — excluded), social remainder
  (sticker-pack limit, button pagination page maxima,
  identity-history cap, probe ledger), tools remainder
  (diff cap, cache limit, tree depth/width, sandbox output,
  secret-scan file bytes, quarantine cap), research
  (paper-graph quick/deep limits, dev-answer limits),
  games/maps, and the 91→149 legacy constants (definition
  only, no code use).
- **Inline literals** (`[:N]` etc.) not yet exhaustively scanned.
- **Precise-scan remainder** from slice 22 (RESOURCE throttles,
  RETRIEVAL ranking params, SCAM thresholds) is unchanged by
  this slice.

## Tests

New: `tests/test_caps_slice23.py` — 24 tests (registry totals,
per-spec registration with defaults/area/protective/owner
module, `_ENV_MAP` coverage, owner-module coverage,
`cap_value` resolution for all 41, env→module-constant in a
fresh interpreter for all 41 at probe value and at 0,
`take()`/`tail()` unit tests, 0-lifts-the-limit behavioural
probes for alert policy, prose sections, job-report lists and
failure lines, briefing budgets, coding one-liners and step
accounts, tool-loop observation/remainder, lookup local
detail, teachings passages, topic-ledger eviction, chatops
tagging, group-health silent lists, group tags, cross-relay
planning, deliver-report size caps, and the 39-entry
exclusion list with both halves asserted).

Updated: totals + `EXPECTED_AREAS` in
`tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
(also the caps-view counts), `tests/test_caps_slice20.py`,
`tests/test_caps_slice21.py`, `tests/test_caps_slice22.py`;
`tests/test_caps_slice6.py` (the 2 stale unpacks).

Affected suites, branch vs slice-22 baseline (pytest under
`~/.venv-s10/bin/python`):
- Cap suites (`test_caps_slice23/22/21/13/19/20/6`,
  `test_core_caps_round`, `test_media_caps`,
  `test_config_mapping`, `test_media_pipeline_g3`):
  the 10 pre-existing files collect **282 tests** on the
  pristine `0ee7c81` base (slice 22's doc said 251 — that
  count undercounts; re-measured here with `--collect-only`
  on the base worktree: 25+21+28+21+31+78+15+25+12+26);
  280 passed, **2 failed** (both the pre-existing slice-6
  stale-unpack failures, reproduced on this branch before
  the fix); branch **306 test cases (282 + 24 new slice-23
  tests), 306 passed, 0 failed**.
- Wide suites (job_reports, briefing, cognition, coding,
  tool_loop, lookup_deepdig, lexicon, teachings, topic
  engine, outcome steward, news, opportunity hunt, alert
  templates, ops alerts, chatops, group health, group p5,
  whatsapp digest, cross-relay, mass actions, deliver
  report): branch **570 tests — 554 passed, 16 failed**,
  every failure pre-existing on the pristine `0ee7c81` base
  (all 16 re-run there in the `nomorals-2.0-gc-s23-base`
  worktree: 16 failed in 21.24 s): 1 in
  `test_agents_morning_briefing_failures.py`
  (`test_1553_…_already_scheduled` key now present in the
  `ensure_briefing_job` result — untouched by this slice);
  12 store-cap tests across
  `test_agents_cognition/coding/news_failures.py`
  (`test_store_cap_enforced_on_disk`,
  `test_store_concurrent_saves_never_raise_and_never_tear`,
  `test_ledger_concurrent_records_no_loss_beyond_cap`,
  `test_restart_total_preserved_and_cap_holds` — the
  failures store keeps 250 entries where the test expects
  a 200 cap; no store code was touched here); 2 in
  `test_chatops_wavef.py` (registry membership — extra
  commands in the list group — and TG adapter verb shapes);
  1 in `test_gapfix_whatsapp_digest.py`
  (`test_ensure_digest_job_registers_durable_routine_tool_job`).

## Boot probe

`NM_HOME=<fresh dir> python -m nomorals core caps` → exit 0 in
~24 s, header `caps: 566 · unlimited: 203 · protective: 172`.
`--json` agrees (566/203/172) and the new keys
(`NM_AGENTS_CODING_STEP_LINE_CAP`,
`NM_AGENTS_JOB_REPORT_LIST_LIMIT`,
`NM_AGENTS_BRIEFING_MAX_WORDS`,
`NM_AGENTS_TOOL_LOOP_OBSERVATION_LIMIT`,
`NM_AGENTS_LOOKUP_LOCAL_DETAIL_LIMIT`,
`NM_AGENTS_TEACHINGS_PASSAGE_LIMIT`,
`NM_AGENTS_TOPIC_LEDGER_CAP`,
`NM_AGENTS_OPPORTUNITY_MAX_RUNS_KEPT`,
`NM_SOCIAL_CHATOPS_TAG_CAP`,
`NM_SOCIAL_RELAY_MAX_TARGETS_PER_RUN`,
`NM_TOOLS_DELIVER_MAX_SECTION_BODY_CHARS`) are all present.
The only stderr is the pre-existing "no llm.provider
configured — SCRIPTED MOCK provider" warning (isolated home,
no provider configured). "Devon: ready" was **not** observed
and is not claimed — the caps command does not print it.
