# Caps sweep, slice 27 — tools (15) + social bytes (3) + decoder (1) + agents remainder (61)

Branch: `feat/games-classes-improve-slice27` (base `a5a5ead`, slices 1–26).
Worktree: `~/workspace/nomorals-2.0-gc-s27`.

## Worktree incident

The slice-27 worktree initially appeared to contain 7,733 deleted
files: the original `git worktree add` was still running its
`reset --hard` and the index was mid-write. The fix was to wait for
that process to finish instead of fighting `index.lock`; the
worktree then verified clean at
`a5a5ead6d667d6833d8e81ce1f95c3d7db375769` before any edit. No
`git stash` was used anywhere in this slice (concurrent-agent
stash interleaving has lost work before); baselines use the clean
checkout worktree `~/workspace/nomorals-2.0-gc-s26` at `a5a5ead`.
`/tmp` is a 512 MB tmpfs (291 MB free at slice start); all large
logs live in `~/workspace/cap-sweep-scratch/s27/`, not `/tmp`.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 719 | **799** |
| Unlimited (default 0) | 209 | **213** |
| Protective | 203 | **230** |
| Union scan total / enforced / legacy | 603 / 368 / 235 | **533 / 298 / 235** |
| Union enforced: agents / tools / social | 77 / 37 / 22 | **19 / 25 / 22** |
| Slice-19-shape scan total / enforced / legacy | 293 / 145 / 148 | **286 / 138 / 148** |
| Slice-19-shape enforced: agents / tools | 20 / 12 | **13 / 12** |

Area changes: tools 17 → 32, social 40 → 43, decoder 1 → 2,
agents 58 → 118, research 12 → 13. No registry key was removed.
The union scan is heuristic and misses BinOp-valued constants
(`repo_map._MAX_FILE_BYTES`, `reverse.dynamic._MAX_DYNAMIC_BYTES`,
`reverse.traffic._STREAM_CAP` were all missed by the scan and
converted anyway), so the registry diff (exactly 80 new keys, 0
removed) is the authoritative count; the scan numbers are trend.

## Conversions (80 new registry keys)

### Tools (15)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `tools.browser._MAX_BODY` | `NM_TOOLS_BROWSER_MAX_BODY_BYTES` | 5,000,000 | yes |
| `tools.captcha._MAX_POLLS` | `NM_TOOLS_CAPTCHA_MAX_POLLS` | 24 | yes |
| `tools.code_graph._MAX_PARSE_BYTES` | `NM_TOOLS_CODE_GRAPH_MAX_PARSE_BYTES` | 2,000,000 | yes |
| `tools.web._DISCOVERY_MAX_CANDIDATES` | `NM_TOOLS_WEB_DISCOVERY_MAX_CANDIDATES` | 48 | no |
| `tools.a2a_client.DEFAULT_MAX_PAYLOAD_BYTES` | `NM_TOOLS_A2A_MAX_PAYLOAD_BYTES` | 1,000,000 | yes |
| `tools.a2a_client.DEFAULT_MAX_AGENTS` | `NM_TOOLS_A2A_MAX_AGENTS` | 8 | no |
| `tools.archive.DEFAULT_MAX_SEND_FILES` | `NM_TOOLS_ARCHIVE_MAX_SEND_FILES` | 10 | no |
| `tools.mcp_client.DEFAULT_MAX_PAYLOAD_BYTES` | `NM_TOOLS_MCP_MAX_PAYLOAD_BYTES` | 0 | yes |
| `tools.trace_view.DEFAULT_MAX_SPANS` | `NM_TOOLS_TRACE_VIEW_MAX_SPANS` | 50 | yes |
| `tools.vision.DEFAULT_MAX_DIMENSION` | `NM_TOOLS_VISION_MAX_DIMENSION` | 1568 | yes |
| `tools.vision.DEFAULT_MAX_IMAGE_BYTES` | `NM_TOOLS_VISION_MAX_IMAGE_BYTES` | 26,214,400 | yes |
| `tools.speedtest.DESKTOP_MAX_BYTES` | `NM_TOOLS_SPEEDTEST_DESKTOP_MAX_BYTES` | 33,554,432 | yes |
| `tools.speedtest.PHONE_MAX_BYTES` | `NM_TOOLS_SPEEDTEST_PHONE_MAX_BYTES` | 8,388,608 | yes |
| `tools.speedtest.HISTORY_MAX_DAYS` | `NM_TOOLS_SPEEDTEST_HISTORY_MAX_DAYS` | 90 | no |
| `tools.speedtest.HISTORY_MAX_ROWS` | `NM_TOOLS_SPEEDTEST_HISTORY_MAX_ROWS` | 500 | no |

### Social (3) + decoder (1)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `social.personal.SAVED_MAX_BYTES` | `NM_SOCIAL_PERSONAL_SAVED_MAX_BYTES` | 536,870,912 | yes |
| `social.personal.ORIGINALS_MAX_BYTES` | `NM_SOCIAL_PERSONAL_ORIGINALS_MAX_BYTES` | 536,870,912 | yes |
| `social.personal.MEDIA_CACHE_MAX_BYTES` | `NM_SOCIAL_PERSONAL_MEDIA_CACHE_MAX_BYTES` | 536,870,912 | yes |
| `core.decoder._OWNER_CEILING_BYTES` | `NM_DECODER_MAX_DECOMPRESSED_BYTES` | 0 | yes |

The decoder key already existed in `_ENV_MAP` but was never
registered; `owner_ceiling_bytes()` now resolves via `cap_value`
at call time (unset/unparsable/non-positive → `None`, no ceiling).
The now-unused private `_positive_env()` was removed.

### Agents (61)

`alert_policy` journals ×2 (500/500); `apkforge.bisect`
`_MAX_PROBES` (128); `autonomy` DM/group daily caps (10/5,
protective); `benchmark` tasks-per-dimension (3); `bisect`
`_MAX_STEPS` (128); `build_swarm` `MAX_WORKERS` (0);
`coremind` dispatch attempts (2, protective); `craftanything`
`MAX_STEPS` (12); `db_agent` dead letters / inbox receipts /
restart events (200/500/200); `devon` default steps (6);
`execution` consecutive losses / open positions (6/3,
protective); `monitor` fetch bytes / stored content
(1,000,000 protective / 100,000); `morning_pulse` inline
segments (10); `news` catch-up / push cap / score-per-poll
(10 / 6 protective / 80); `notifier` delivery attempts (8,
protective); `orchestration.tools` parallel calls (8);
`osint_graph` nodes / edges (5,000 / 20,000); `partner.chat_links`
links-per-message (5); `partner.runtime_reach` body chars (2000);
`plan.render` display steps (8); `plan.survey` files / keywords /
symbols (12/8/8); `plan_mode` auto files / modules / new files
(4/2/2); `pumpdesk.dossier` holder wallets (40); `reasoning`
branches / critique rounds / hypotheses (3 / 2 protective / 4);
`repo_map` default chars / files / file bytes / purpose chars
(2000 / 120 / 262,144 protective / 120); `research_loop`
proposals (5, area `research` — key already in `_ENV_MAP`) and
topics-per-tick (2); `reverse.dynamic` fold events / stops /
bytes (200 / 20 / 268,435,456 protective); `reverse.frida_driver`
events (5000); `reverse.missions` replan rounds (2);
`reverse.traffic` packets / stream cap (2,000,000 protective /
262,144 protective); `reverse.verify` call / carved /
conversation / HTTP / string-ref / TLS claims (8/8/6/6/8/4);
`roles` mission-coding iterations (5); `subagents` plan files
(0); `swarm_board` verifier workers (4).

## 0-semantics traps found and fixed

- **`evict_cache_dir(cap_bytes=0)` evicted everything.**
  `nomorals/core/diskspace.py` swept until `total <= 0`. 0 is now
  unlimited (nothing evicted, `bytes_remaining` reports the
  current total). This protects both callers
  (`social/personal.py`, `media/typography/cache.py` — the latter
  already had its own 0 guard). Probed in the test.
- **`take()` / `tail()` / `trim_inplace()`**: every first-N slice
  (`items[:N]` returns nothing at 0), every `[-N:]` retention,
  and every list trim goes through the `core.limits` helpers.
- **SQL has no unlimited `LIMIT 0` / `retry_count < 0`**: the
  notifier omits the `retry_count < ?` clause and parameter at 0
  and guards the dead-letter branch.
- **`read(0)` returns `b""`**: browser/a2a response reads use
  `read()` at cap 0.
- **`range(0, n, 0)` raises `ValueError`**: swarm-board grouping
  uses `step = MAX_VERIFIER_WORKERS or max(len(workers), 1)`.
- **`thumbnail((0, 0))`**: vision `_downscale` returns the
  original at `max_dim=0`.
- **`for ... else` at 0**: bisect gained a `_step_iter()`
  generator so 0 does not immediately trigger the failure branch;
  captcha gained `_poll_rounds()` for the same reason; the
  reasoning critique loop became an explicit counter/`while`.
- **Default-arg bindings are import-time** (prior-slice
  convention): `BrowserSession.text()` slices `[:max_chars]`,
  so `runtime_reach` passes `10**18` at 0 (the sentinel
  `memory/manager.py` already uses); the coding loop uses a
  `1 << 30` round sentinel at `max_iterations=0` (the loop still
  exits on green/error/cap-stop).
- **`or DEFAULT` traps**: a2a/mcp settings resolvers, the
  research-loop action handler (`max_topics or ...`), and the
  roles payload reader (`merged.get("max_iterations") or ...`)
  now use `is not None` / absent-only fallback so an explicit 0
  survives. `research_max_proposals()` no longer clamps 0 to 1;
  `ResearchLoop.__init__` and `TopicEngine.suggest` (whose
  `[:max(1, limit)]` forced 0 to one topic) were fixed the same
  way. `reasoning.plan_tools` had `cleaned[:max(1, limit)]`.
- **News push at 0**: restructured so cap 0 means
  `remaining=None`, not "budget spent"; `catchup_max()` went
  from `max(1, ...)` to `max(0, ...)`.
- **Archive skipped list**: `skipped` is computed from
  `files[len(to_send):]`, not `files[max_files:]`, so 0 does not
  list everything as skipped.
- **Coremind dispatch at 0**: unknown-kind dispatches retry
  until success — but backoff grows exponentially without bound,
  so 0 is a real footgun there; the readonly (3) and write (2)
  per-kind budgets are fixed policy, not this cap.
- **Plan-mode auto-approval at 0**: a plan is never complex on
  that axis alone.

## Exclusions (with evidence)

Timeouts/durations/TTLs — 0 would hang or refuse everything:
`apkforge/srcbuild.GRADLE_TIMEOUT` (1800),
`arena_researcher/loop.MAX_HOURS` (168.0),
`bg_tests.DEFAULT_CAP_SECONDS` (900.0), `devon._STEP_TIMEOUT`
(90.0), `evolution._TEST_TIMEOUT` (1500),
`speedtest.DESKTOP_MAX_SECONDS` / `PHONE_MAX_SECONDS`,
`social.personal.SAVED_MAX_AGE_DAYS` (7, retention TTL).

Thresholds/ratios/floors — 0 flips a classification or zeroes a
target: `execution.FRICTION_LIMIT` (0.10),
`execution.MAX_DRAWDOWN_PCT` (15.0), `judgment.MAX_TARGET_R`
(3.0), `mission._EV_BASE_MIN` (0.45),
(Golden Swing focus 3 later converted the three trading
thresholds above into registered caps — 0 disables the gate
/ unclips the payoff — so they are no longer excluded.)
`partner/reply_guard._DELIBERATION_MEDIUM_MIN` (3),
`pumpdesk/attention.COMMENT_FLOOD_MIN` (50),
`pumpdesk/learn.MAX_THRESHOLD_STEP` (0.02) /
`MAX_WEIGHT_STEP` (0.03).

No unlimited representation: `coremind.MAX_INFLIGHT_DEFAULT`
(8) and `trial/flow._ASSIST_MAX_INFLIGHT` (2) feed
`threading.Semaphore(...)` — 0 deadlocks, and removing the
admission gate is out of scope; `braineval/runner.
DEFAULT_MAX_TOKENS` (640) is forced to `max(1, ...)` by
`SamplingParams.clamped()`, so 0 collapses to a 1-token reply.

Already registered (not duplicated): the three failures-module
defaults (`identities_failures`, `morning_briefing_failures`,
`proactive_failures`, each `_MAX_FAILURES = 0`) resolve through
`env_limit("NM_CORE_FAILURES_MAX_ENTRIES", ...)` and that key is
already registered in `CORE_CAPS`.

Slice 23's exclusion list had six entries this slice converted
(execution positions + consecutive losses, benchmark tasks,
craftanything steps, build-swarm workers, subagents plan files);
they were removed from `tests/test_caps_slice23.py` with a note,
following slice 26's precedent. Its swarm-verifier and
coremind-inflight entries stay — different would-be keys, still
unregistered.

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`): +40
  entries — 7 tools, 1 social, 32 agents. Note:
  `nomorals.agents.roles` registers under that name, but the
  slice-19 guard test derives module names from file paths, so
  `nomorals.agents.roles.__init__` is listed too (the first
  `__init__` entry in the tuple).
- `_ENV_MAP` (`nomorals/core/config.py`): +78 `direct:` entries
  (all 80 keys minus the two already present).
- `nomorals/agents/coding.py` and `nomorals/agents/topic_engine.py`
  carry 0-semantics fixes but no new registration, so they are
  not owner modules.

## Tests

New `tests/test_caps_slice27.py` (25 tests): all 80 specs
registered with right defaults/areas/protective flags; every key
in `_ENV_MAP` with a `direct:` value; every owner module in
`CAP_OWNER_MODULES`; `cap_value` default / env / 0 for every key;
fresh-interpreter env probes at `default + 1` and at `0` for
every module constant; behavioural 0 probes for the eviction
guard, personal originals prune, archive send-all, trace replay,
vision size/downscale, speedtest history, captcha poll rounds,
decoder ceiling, research-loop budgets, swarm-board grouping,
plan-mode complexity, repo-map build, traffic stream/packet caps,
bisect step iteration, and reasoning `plan_tools`; exclusion
lists asserted both ways.

Prior cap tests updated to the new totals (719 → 799, 209 → 213,
203 → 230) and areas (agents 58 → 118, tools 17 → 32, social 40 →
43, research 12 → 13, decoder 1 → 2) in slices
13/19/20/21/22/23/24/25/26, plus the slice-19 caps-view counts
(799 header, `+759 more`, 799 shown at 0, `+797 more` at 2).
Historical docstring narratives were left as written.

Cap suites: **353 passed** (baseline 328 passed in 35.22s for
the 10 prior files; +25 new slice-27 tests, 0 failures).
Full run: 11 files, 353 passed in 28.65s.

One pre-existing test outside the cap suites was updated for the
new 0 semantics (see Wide-suite comparison): the news-streaming
"seeded pile" test used `push_cap=0` to mean "pushes off" and
now expresses that with no notifier instead.

## Wide-suite comparison

Method: the 52 touched source modules were grepped against the
test tree (557 files mention one — far too broad to run whole),
then narrowed by test-file name to the 108 files that directly
exercise the touched areas. The 108 were run on the branch in
chunks (a single 108-file run and a 28-file run both OOM-killed
on this 6 GB cell, so the run was split into 25–28-file chunks,
then 7-file groups, then single files where a group OOM'd).
Branch wide total: **2,475 tests — 2,338 passed, 101 failed,
33 errors, 3 skipped** (before the two fixes below; see the
per-batch diff). The 32 files that failed on the branch were
then run on the clean baseline worktree (`a5a5ead`) in 5-file
batches, and the failure *sets* were diffed per batch — not just
the totals.

| Batch | Branch | Baseline | Diff |
| --- | --- | --- | --- |
| B1 (a2a, coding/coremind failures, browser launch, apkforge a3) | 20 | 20 | identical |
| B2 (apkforge a5, browser sessions, captcha, config env, core surfaces) | 28 | 28 | identical |
| B3 (decoder rework, news translation, craftanything, news streaming, speedtest) | 41 | 40 | 1 branch-only — see below |
| B4 (viewbrowser, nav audit, news pass8, notifier, brain gate) | 18 | 19 | 1 base-only — see below |
| B5 (parity h3, partner runtime, pass61, pass85, planning) | 8 | 5 | 3 branch-only — flaky, see below |
| B6 (provisioning, pumpdesk failures, rhythm, swarm, trace view) | 11 | 11 | identical |
| B7 (wave71 decoder; morning_pulse) | 8 | 8 | identical; morning_pulse OOMs both sides |

Diffs, all resolved:

- **B3, news streaming (real, fixed):**
  `test_gapfix_news_streaming.py::NoDigestTests::
  test_seeded_pile_never_produces_a_full_digest` failed only on
  the branch: it set `push_cap=0` to mean "pushes off", and slice
  27 changed 0 to unlimited, so all 60 seeded stories pushed
  (`pushed == 60`, expected 0). That is the intended new
  semantics — 0 is the unlimited opt-in for this protective cap
  (default 6/day) — and the test was pinning the old arithmetic
  accident. The test was updated to express "pushes off" the way
  the poll itself does: no notifier, so every candidate is held
  (`push_held_no_notifier`) and the pile stays undelivered. After
  the fix the whole file passes (12/12). The other B3 failures
  (decoder rework, news translation, craftanything, speedtest)
  are byte-identical to baseline.
- **B4, nav audit (fixed by the slice):**
  `test_nav_audit_devon.py::ConversationalStampTests::
  test_plain_conversation_carries_no_stamp` fails on baseline
  and passes on the branch (verified 4×). No cause attributed;
  reported as observed.
- **B5, partner runtime (flaky, not a regression):** the three
  `RuntimeEndToEndTest` failures failed once in the g02b2
  grouping on the branch, then passed on a re-run of the
  identical grouping, passed in isolation on the branch, and
  passed on baseline in the B5 grouping. Not caused by the
  slice.
- **`test_morning_pulse.py` OOMs on both sides** (exit 137,
  alone, on branch and on baseline): environmental, not a
  regression — the file cannot run on this cell at all.

Net: after the news-test update, the branch failure set equals
the baseline failure set minus the one nav-audit test the slice
fixed. No regression from slice 27 remains in the wide set.

## Boot probe

`NM_HOME`-isolated `python -m nomorals core caps` exits 0 and
prints `caps: 799 · unlimited: 213 · protective: 230`. Stderr
carries only the pre-existing mock-provider warning
(`NM_LLM_PROVIDER` unset — Devon on the scripted mock provider),
same as the baseline probe. This was a caps probe, not a full
boot: **"Devon: ready" was not observed and is not claimed**.

## Leftovers for later slices

- Other tools enforced constants from the union scan beyond the
  named 15 (union tools enforced 37 → 25).
- Other social enforced constants beyond the three personal byte
  caps (union social enforced still 22).
- 148 legacy constants from the slice-19-shape scan (unchanged).
- Inline literals and class attributes: `AlertPolicy.
  RELEASE_RECORDS_MAX = 10` (class-level, missed by the
  module-level scan), the `osint_graph.py` events trim hardcoded
  to 2000, `reverse/frida_driver._MAX_INTERCEPT` (200).
- BinOp-valued caps in files not otherwise touched:
  `agents/checkpoints.py: MAX_UNTRACKED_BYTES = 5 * 1024 * 1024`,
  `agents/osint_telegramdb.py: NEED_BYTES = 3 * 1024 ** 3`,
  `agents/reverse/android_graph.py: MAX_FILE_BYTES = 2 * 1024 * 1024`,
  `agents/reverse/engine.py: _MAX_INSPECT_BYTES = 256 * 1024 * 1024`,
  `agents/reverse/firmware.py: MAX_TEXT_SCAN_BYTES = 256 * 1024`,
  `agents/reverse/firmware.py: MAX_GZIP_PEEK = 4 * 1024 * 1024`.
- The coremind 0-attempts footgun (unbounded exponential
  backoff) and the coding-loop `1 << 30` sentinel are documented
  above; a cleaner unbounded-retry contract is a later-slice
  design question, not a silent default.
- `test_morning_pulse.py` cannot run on this cell at all (OOM,
  exit 137, on branch and baseline alike); its failures, if any,
  are unmeasurable here.
