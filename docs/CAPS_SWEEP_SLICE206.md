# Caps sweep — slice 206: triage the 46 pre-existing social-organ failures; re-pin the 16 next-step-footer pins

## What this slice did

Triaged all 46 pre-existing social-organ failures + 1 error (unchanged
since slice 165, verified identical through slices 201–202) on pristine
base — every failing test with its exact assertion/error, classified by
root cause — and fixed the largest single-cause cluster: the 16 tests
whose exact payload/row pins predate the runtime's next-step footer row
(related commands' help pages + Home, appended to every actionable
control reply). The pins are re-pinned at the same strength to the
current deliberate contract; no production code is touched. The other
30 failures + 1 error are recorded below as classified leftovers,
cluster by cluster, for the next slices. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s206`, base `cdce8353`
(slice 205 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s206/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## Triage method

1. Full social organ set (slice 201's exact 49-file list,
   `social_files.txt`) on pristine base, plain: **1037 tests,
   989 passed / 46 failed / 1 skipped / 1 error**. Failure set
   identical to slice 202's before set (`FAILSET-IDENTICAL-TO-S202`,
   47 lines), and every failure text identical modulo generated
   ids/salts/timings (`FAILDETAIL-IDENTICAL-MODULO-IDS`).
2. The 16 files holding failures re-run alone (358 tests):
   **47 failed / 1 error / 1 skipped** — all 46 + 1 error reproduce
   alone, so none is order-dependent in the fail-in-set/pass-alone
   direction (all standalone). One extra failure appears alone-only
   (see the flake note below) — it passes in the full set.
3. Each failure diagnosed from its exact assertion/error (the
   slice-186 a/b/c/d way), then grouped by root cause.

## Clusters (by root cause, largest first)

| # | Cluster | Size | Root cause | Verdict |
|---|---|---|---|---|
| A | Next-step footer row on boards | 16 | Pins predate `PartnerRuntime._help_next_step` (see below) | **FIXED here** |
| B | `/draft:<action>:<id>` stamps answer UNKNOWN COMMAND | 10 | Production defect: `handle_control` wrapper overwrites the inner dispatch's answer (see below) | Leftover |
| C | Stale fake `publish()` signatures (no `identity`) | 2 | Test doubles predate the `identity` parameter | Leftover |
| D | `schedule_post` durable-scheduler shim | 2 | Pins predate the `add`-scheduler shape | Leftover |
| E | Adaptive `_with_home` Home row | 2 | Pins predate the Home row on kind strips | Leftover |
| F | Mediaorgans tool calls lack a capability grant | 3 | Test rig calls `registry.call` with no capabilities | Leftover |
| G | `cryptography` missing in this cell | 2 | Environment gap (package absent; no install per scope) | Leftover |
| H | LinkedIn unwired test | 1 | Isolation-order: leaked global `_BUILDER` | Leftover |
| — | Singles (census drift, resume identity, ensure dict, drafts header, group-command silence, WhatsApp caption placement) | 8 | See triage table | Leftover |
| — | `NM_TEST_TMPDIR` unset (the 1 error) | 1 | Environment gap (var unset in this cell) | Leftover |

## Cluster A — the fix (16 failures, one mechanism)

Every actionable control reply now carries a trailing next-step row:
up to three related commands' help pages (`help <kind>`) + Home
(`menu`), appended as ONE row by `PartnerRuntime._help_next_step`
(`nomorals/agents/partner/runtime.py:12563+`, via
`related_button_row`, `nomorals/social/chat/helpdesk.py:684`,
from the registry's related graph; default mode `related`,
deterministic). It is the deliberate buttons-everywhere contract
(owner rule 2026-12-07; slice 48 already re-pinned stale
button/help-menu expectations to a current deliberate design the
same way). The 16 pins assert the pre-footer exact shape:

- 13 board harvest/tap tests assert an exact payload list and get
  exactly 4 extra trailing payloads (3 `help …` + `menu`); the
  engage count pin reads 36, not 32, for the same 4.
- 2 drafts-board tests assert `all(len(row) <= 2)` and get a
  trailing 4-wide footer row (board rows stay 2-wide).

Diagnosis (slice-186 way) for all 16: **(a) the test pins a wrong /
incomplete expectation** — production is the right side. The
footer is navigation, not board buttons, and removing it would
contradict the owner rule.

Reproduction (probe, `probe_cluster.py` + `probe_cal_series.py`):

```
CAREERS: ['careers stages', 'careers move …' ×4,
          'help goals', 'help artifact', 'help status', 'menu']
ENGAGE count: 36, last 4: ['help drafts', 'help content',
          'help decode', 'menu']
IDEAS-SHOW-TAP: ['ideas develop 1', 'help goals', 'help careers',
          'help drafts', 'menu']
DRAFTS-BOARD row lens: [2, 2, 4], last row:
          ['help goals', 'help careers', 'help decode', 'menu']
DRAFTS-SHOW row lens: [2, 2, 1, 4], last row: same footer
CALENDAR / CALENDAR-SERIES: both carry
          ['help drafts', 'help day', 'help shorts', 'menu']
```

## Fix

Test-only, two files, 77 insertions / 17 deletions. Each re-pin
asserts the whole keyboard exactly, footer included, at the same
strength as the old pin:

- `tests/test_board_button_taps.py` (14 tests): the 13 exact-list
  pins append the board's 4 footer payloads (each board's related
  graph differs — careers `help goals/artifact/status`, ideas
  `help goals/careers/drafts`, day `help drafts/goals/artifact`,
  calendar `help drafts/day/shorts`, repurpose `help drafts/day/
  calendar`, cases `help notify/mission/decode`, worldmodel `help
  runs/craft/delegate`, glossary board `help craft/decode/
  translate`, glossary list `help translate/craft/decode`, notify
  `help cases/proactive/decode`, explore `help download/video/
  steal`); the engage count pin goes 32 → 36 with an added
  assertion pinning the trailing four as the footer, so four stray
  engage buttons could never satisfy it. The calendar test's
  second assertion (`/calendar series`) gets the same footer.
- `tests/test_ws3p2_draft_review.py` (2 tests): the row-width pin
  now covers the board's own rows (`rows[:-1]`, still ≤ 2) and
  pins the trailing row as the footer
  (`['help goals', 'help careers', 'help decode', 'menu']`).

No assertion loosened: every pin still asserts the exact list /
exact row shape; the expected value grew to the current contract.
No production code touched, no test deleted.

Negative control (`neg_control.py`): with the footer suppressed in
production (`PartnerRuntime._help_next_step` patched to the
identity), all 16 re-pinned tests fail — on exactly the missing
footer (`32 != 36` for engage, missing footer payloads elsewhere).
The pins test the footer, not the board alone.

## Before / after

### Cluster tests alone (16 tests)

| | before | after | negative control (footer suppressed) |
|---|---|---|---|
| passed / failed | 0 / 16 | **16 / 16** | **0 / 16** |

The before failures are the base run's own assertions (the old
pins failing on current production).

### Touched files in full — `test_board_button_taps.py` + `test_ws3p2_draft_review.py` (55 tests)

| | after |
|---|---|
| passed / failed / skipped | 50 / 5 / 0 |

The 5 are the ws3p2 cluster-B leftovers (4 callback-route +
text-path); the board file is 41/41 green. At base the two files
were 34 / 21 (board file 27 / 14, ws3p2 file 7 / 7).

### Social organ tests (49 files, slice-165 definition)

| | before plain | after plain | after plain (2nd, retry) | after isolated |
|---|---|---|---|---|
| collected | 1037 | 1037 | 1037 | 1037 |
| passed / failed / skipped | 989 / 46 / 1 (+1 error) | **1005 / 30 / 1 (+1 error)** | **1004 / 31 / 1 (+1 error)** | **1005 / 30 / 1 (+1 error)** |
| failure set | 46 + 1 error | **before minus exactly the 16 cluster tests** | after + 1 timing flake (see below) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

Service-restart note: the first attempt of the second plain
after-run was killed by a runtime restart ~8m42s in (546-byte
partial log, no junitxml). Per the guard it was retried once from
scratch; the retry completed cleanly and is the run reported
above. Both attempts are reported here honestly; no partial run is
reported as complete.

Isolated-attempt note: the first isolated attempt died instantly
(EXIT=127, no tests ran) because `~/.venv-s10/bin/python` was
expanded against the redirected `HOME` (`iso_home/.venv-s10/...`
does not exist) — the same `~` trap slice 202 recorded for
junitxml paths. It ran no tests, so it is not a partial run; the
retry with the absolute venv path is the isolated run reported
above.

Timing-flake note (observed, NOT one of the 46, NOT fixed here):
the second plain after-run carries one extra failure,
`tests.test_presentation_phase3b.RunsTests::test_show_frames_the_ticket_or_says_so_plainly`
— the same live-clock mechanism slice 201 fixed on another test:
`render_ticket` reads `age_s: 319034.9` while `_control_runs`
reads `319035.0`, a 0.1 s rounding boundary between the two
renders. It fired in the failing-files-alone run and in after #2,
passed in before, after #1 and isolated. Alone, 8 runs: 6 pass /
2 fail (~25%). It is outside this slice's cluster, so it is
recorded here, not fixed.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | 250 / 0 / 1 | **250 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

## Ruff on the touched files

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply; a first `/tmp` attempt
tripped a spurious I001 because the file was not under `tests/` —
discarded, not a finding):

| file | base | after |
|---|---|---|
| `tests/test_board_button_taps.py` | clean | **clean** |
| `tests/test_ws3p2_draft_review.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the re-pins assert payloads and
row shapes only — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-run as a gate; the full social runs above
are the regression cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s206/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s206/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s206/tmp`.

- Exit code: **0**, single attempt, ~295 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 61.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–205. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s206/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 18 test files into the real home — the usual 12 (failure
telemetry `~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` and ten generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`) plus
`~/.nomorals/failures/agents.partner.json` and five more voice
intros (more full runs than prior slices). Per the slice-57
lesson, all 18 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s206/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (The `claims.db-shm` / `claims.db-wal` sidecars flicker with
SQLite checkpointing; they are transient, not deletions.)

## Census

No regen: this slice adds/removes no `.py` file and no test —
16 tests re-pinned in place — so no count moved.
`tests/test_stale_numbers.py` was not re-run (nothing to go
stale).

## Full triage table — all 46 failures + 1 error

Line numbers are the failing assertion lines at base (from the
base junitxml tracebacks). "Cluster" is the grouping in the table
above; "Status" is FIXED (this slice) or LEFTOVER (classified for
a later slice). Exact errors are quoted verbatim where short;
long ones are cut at the decisive fragment.

### Cluster A — next-step footer row (16, FIXED)

| # | Test | File:line | Exact error (decisive fragment) | Classification |
|---|---|---|---|---|
| A1 | `CalendarTapTests::test_board_and_series_list_harvest` | `tests/test_board_button_taps.py:324` | `Lists differ: […, 'help drafts', 'help day', 'help shorts', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A2 | `CareersTapTests::test_board_harvest` | `tests/test_board_button_taps.py:169` | `Lists differ: […, 'help goals', 'help artifact', 'help status', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A3 | `CasesTapTests::test_board_harvest` | `tests/test_board_button_taps.py:496` | `Lists differ: […, 'help notify', 'help mission', 'help decode', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A4 | `DayTapTests::test_board_harvest` | `tests/test_board_button_taps.py:265` | `Lists differ: […, 'help drafts', 'help goals', 'help artifact', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A5 | `EngageTapTests::test_board_harvest` | `tests/test_board_button_taps.py:434` | `AssertionError: 36 != 32` | Stale pin (a) — FIXED |
| A6 | `ExploreTapTests::test_adopt_and_dismiss_taps_land_typed_states` | `tests/test_board_button_taps.py:796` | `Lists differ: […, 'help download', 'help video', 'help steal', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A7 | `ExploreTapTests::test_board_harvest` | `tests/test_board_button_taps.py:770` | `Lists differ: […, 'help download', 'help video', 'help steal', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A8 | `GlossaryTapTests::test_board_harvest` | `tests/test_board_button_taps.py:684` | `Lists differ: […, 'help craft', 'help decode', 'help translate', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A9 | `GlossaryTapTests::test_list_tap_matches_typed_and_carries_del` | `tests/test_board_button_taps.py:691` | `Lists differ: […, 'help translate', 'help craft', 'help decode', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A10 | `IdeasTapTests::test_board_harvest` | `tests/test_board_button_taps.py:215` | `Lists differ: […, 'help goals', 'help careers', 'help drafts', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A11 | `IdeasTapTests::test_show_tap_matches_typed` | `tests/test_board_button_taps.py:224` | `Lists differ: ['ideas develop 1', 'help goals', 'help careers', 'help drafts', 'menu']` | Stale pin (a) — FIXED |
| A12 | `NotifyDecisionsTapTests::test_why_tap_matches_typed` | `tests/test_board_button_taps.py:724` | `Lists differ: […, 'help cases', 'help proactive', 'help decode', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A13 | `RepurposeTapTests::test_board_harvest` | `tests/test_board_button_taps.py:378` | `Lists differ: […, 'help drafts', 'help day', 'help calendar', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A14 | `WorldmodelTapTests::test_area_tap_matches_typed` | `tests/test_board_button_taps.py:640` | `Lists differ: […, 'help runs', 'help craft', 'help delegate', 'menu']` — 4 extra | Stale pin (a) — FIXED |
| A15 | `BoardTests::test_board_is_one_paged_message_with_approve_discard` | `tests/test_ws3p2_draft_review.py:257` | `AssertionError: False is not true` on `all(len(row) <= 2)` — rows are `[2, 2, 4]`, the 4-wide row is the footer | Stale pin (a) — FIXED |
| A16 | `BoardTests::test_show_card_carries_named_draft_buttons` | `tests/test_ws3p2_draft_review.py:278` | Same: rows are `[2, 2, 1, 4]`, the 4-wide row is the footer | Stale pin (a) — FIXED |

### Cluster B — `/draft:<action>:<id>` stamps answer UNKNOWN COMMAND (10, LEFTOVER)

One root cause, diagnosed: `handle_control`
(`nomorals/agents/partner/runtime.py:12626`) parses the text
first; `parse_control` returns `None` for a colon stamp (the
whole stamp is one "word", not a catalog kind), and the wrapper's
`command is None` branch returns `_help_unknown_reply`
unconditionally — discarding the answer `_handle_control_inner`
already produced by routing the stamp to `_draft_callback`
(the interception at `:13053`, same shape as cardtap). So every
`/draft:…` through `handle_control` is overwritten with UNKNOWN
COMMAND, and the review cards' buttons are dead taps. Fix shape:
the wrapper's unknown-slash branch must not overwrite a reply
the inner dispatch already produced (or the stamp must parse).
All 10 fail standalone.

| # | Test | File:line | Exact error (decisive fragment) | Classification |
|---|---|---|---|---|
| B1 | `BotApiTapTests::test_discard_tap_discards_like_the_typed_command` | `tests/test_draft_button_taps.py:311` | `'discarded' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:DISCARD:…</b>…"` | Production bug — LEFTOVER |
| B2 | `EditFlowTests::test_tap_prompts_then_the_answer_replaces_content` | `tests/test_draft_button_taps.py:576` | `'send me the revised text' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:EDIT:…</b>…"` | Production bug — LEFTOVER |
| B3 | `MtprotoTapTests::test_discard_tap_discards` | `tests/test_draft_button_taps.py:383` | `'discarded' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:DISCARD:…</b>…"` | Production bug — LEFTOVER |
| B4 | `ScheduleFlowTests::test_tap_asks_then_the_answer_is_stored` | `tests/test_draft_button_taps.py:482` | `'when should I post it' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:SCHEDULE:…</b>…"` | Production bug — LEFTOVER |
| B5 | `test_approve_live_edits_the_board` | `tests/test_drafts_list_next.py:224` | `assert 2 == 1` — the tap produced a second board render (the unknown card) instead of live-editing the first | Production bug — LEFTOVER |
| B6 | `test_discard_live_edits_the_board` | `tests/test_drafts_list_next.py:246` | Same: `assert 2 == 1` | Production bug — LEFTOVER |
| B7 | `CallbackRouteTests::test_scheduled_draft_tap_posts_it` | `tests/test_ws3p2_draft_review.py:234` | `'posted to 1' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:POST:…</b>…"` | Production bug — LEFTOVER |
| B8 | `CallbackRouteTests::test_tap_discard_and_unknown` | `tests/test_ws3p2_draft_review.py:217` | `'discarded' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:DISCARD:…</b>…"` | Production bug — LEFTOVER |
| B9 | `CallbackRouteTests::test_tap_from_non_owner_refused` | `tests/test_ws3p2_draft_review.py:225` | Expected `"that one's just for the owner."`, got the UNKNOWN COMMAND card (the owner gate in `_draft_callback` is never reached) | Production bug — LEFTOVER |
| B10 | `CallbackRouteTests::test_tap_posts_the_named_draft_not_the_other` | `tests/test_ws3p2_draft_review.py:206` | `'posted to 1' not found in "🤔 <b>UNKNOWN COMMAND /DRAFT:POST:…</b>…"` | Production bug — LEFTOVER |

### Cluster C — stale fake `publish()` signatures (2, LEFTOVER)

Production's `SocialManager.publish` accepts `identity`
(`nomorals/social/manager.py:205-217`) and `drafts.py:978`
passes it; the two test doubles predate the parameter. Fix shape:
add `identity=None` (and pass it through) to the fakes.

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| C1 | `BoardTests::test_text_path_posts_and_discards_by_number` | `tests/test_ws3p2_draft_review.py:285` | `"draft action failed: _FakeSocialManager.publish() got an unexpected keyword argument 'identity'"` | Stale test double — LEFTOVER |
| C2 | `test_scheduled_fire_posts_through_the_wired_poster` | `tests/test_ws3p6_content_cell.py:424` | `TypeError: _FakeManager.publish() got an unexpected keyword argument 'identity'` (`nomorals/social/drafts.py:976`) | Stale test double — LEFTOVER |

### Cluster D — `schedule_post` durable-scheduler shim (2, LEFTOVER)

Production added the durable-scheduler shape (`add`/`list_jobs`/
`remove`, `nomorals/social/drafts.py:1179-1257`, docstring:
"Before this shim every live draft schedule was refused…").
Both pins assert the pre-shim contract.

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| D1 | `test_518_schedule_post_failure_keeps_queue_schedule` | `tests/test_social_content_pipeline_failures.py:240` | `assert len(calls) == n` — `assert 0 == 6`: with a scheduler that has neither `schedule_once` nor `add`, the shim now raises before `queue.schedule` ever runs (arm-before-state, by design) | Stale pin — LEFTOVER |
| D2 | `test_schedule_post_refuses_a_scheduler_without_schedule_once` | `tests/test_ws3p6_content_cell.py:439` | `scheduler.add` was called (the durable branch) instead of `RuntimeError("schedule_once")` | Stale pin — LEFTOVER |

### Cluster E — adaptive `_with_home` Home row (2, LEFTOVER)

Same stale-pin shape as cluster A but a different mechanism:
`adaptive_buttons_for` kind handlers append the Home row via
`_with_home` (`nomorals/social/chat/adaptive_buttons.py:119`,
"every pushed screen gets a way back"). Fix shape: re-pin the
row counts with the Home row, as cluster A was re-pinned.

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| E1 | `TestPulseButtons::test_each_listed_proposal_gets_its_decision_row` | `tests/test_gapfix_dynamic_buttons.py:112` | `assert len(kb) == 2` — `assert 3 == 2` (2 proposal rows + Home) | Stale pin — LEFTOVER |
| E2 | `TestGridPacking::test_failed_scheduled_strip_packs_two_per_row` | `tests/test_gapfix_dynamic_buttons.py:530` | `assert [2, 1, 1] == [2, 1]` (extra 1-wide Home row) | Stale pin — LEFTOVER |

### Cluster F — mediaorgans tool calls lack a capability grant (3, LEFTOVER)

`ToolRegistry.call` defaults to `actor="system"` with no
capabilities (`nomorals/tools/registry.py:5282-5294`); production
callers pass `capabilities=self.grant_for_tool(tool)`
(`nomorals/agents/scheduler.py:5701`). The test rig
(`tests/test_mediaorgans_wiring.py::_registry`) passes none, so
the policy denies the write/net effects. Fix shape: grant the
capabilities in the rig the way production does (or call with the
scheduler's grant). Not a production bug: the policy is doing its
job on an ungranted actor.

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| F1 | `TestMediaToolLoader::test_global_rhythm_tool_generates_drums` | `tests/test_mediaorgans_wiring.py:80` | `Err(policy.denied: actor 'system' lacks 'fs.write')` | Test-rig setup gap — LEFTOVER |
| F2 | `TestMediaToolLoader::test_musicgen_chain_tool_runs_the_chain` | `tests/test_mediaorgans_wiring.py:95` | `Err(policy.denied: actor 'system' lacks 'fs.write')` | Test-rig setup gap — LEFTOVER |
| F3 | `TestWeeklyContentJob::test_tool_direct_call` | `tests/test_mediaorgans_wiring.py:199` | `Err(policy.denied: actor 'system' lacks 'net.out')` | Test-rig setup gap — LEFTOVER |

### Cluster G — `cryptography` missing in this cell (2, LEFTOVER)

Environment gap, evidenced by the failure text naming the missing
package; not fixed by installing (out of scope — do not install).

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| G1 | `test_crypto_rung_generates_cert_without_openssl` | `tests/test_small_fixes_pass4.py:224` | `RuntimeError: could not generate a self-signed certificate: neither the 'cryptography' package nor the 'openssl' binary is usable (no openssl)` — the test mocks `subprocess.run` to raise `FileNotFoundError("no openssl")` and expects the `cryptography` rung to carry it; `cryptography` is not installed in this cell's venv (`import cryptography` → `ModuleNotFoundError`) | Environment gap — LEFTOVER |
| G2 | `TestBaileysGuard::test_encrypted_backup_roundtrip` | `tests/test_step9_bots.py:293` | `ModuleNotFoundError: No module named 'cryptography'` (`nomorals/social/chat/baileys_guard.py:211`, `from cryptography.fernet import Fernet`) | Environment gap — LEFTOVER |

### Cluster H — LinkedIn unwired test (1, LEFTOVER)

Isolation-order dependence, proven: the test passes alone in a
fresh process. `build_context` installs the process-global
`_BUILDER` (`nomorals/social/adapters/linkedin.py:57-60`,
`nomorals/agents/context.py:579`) and nothing clears it, so by
the time this test runs in the set, `LinkedInAdapter` takes the
"builder exists" path and its call raises "database is closed"
(a stale builder from another test's closed context) instead of
the unwired refusal. Fix shape: clear the builder in the test
(`set_connector_builder(None)`) or scope the builder per context.

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| H1 | `test_linkedin_unwired_refuses_in_words` | `tests/test_ws3p3_platform_truth.py:132` | `'not wired in this process' not found in 'linkedin connector could not be opened: database is closed'` — passes alone | Isolation-order dependence — LEFTOVER |

### Singles (8, LEFTOVER)

| # | Test | File:line | Exact error (decisive fragment) | Classification |
|---|---|---|---|---|
| S1 | `ProducerCensusTests::test_census_validates_clean_and_unmoved` | `tests/test_d15_delivery_records.py:622` | `Lists differ: ['unregistered publish site: nomorals/agents/arena_researcher/loop.py ArenaResearcher.tick #0 .publish', …] != []` — 44 unregistered sites | Census drift — production added 44 `.publish` call sites with no inventory row in `nomorals/agents/notify_producers.py` (`PRODUCER_SITES`/`EXCLUDED_SITES`); the fix is registering/classifying each — LEFTOVER |
| S2 | `SpawnIdentityTests::test_resume_mints_a_fresh_identity` | `tests/test_gapfix_task_identities.py:147` | `assertIsNotNone(store.get(resumed.identity_id))` — `unexpectedly None`, while `resumed.identity_id.startswith("ident_")` passes: resume mints an id the identity store cannot resolve | Production bug (candidate) — `resume` (`nomorals/agents/delegation_manager.py:972`) mints via `_mint_identity` (`:581`, `store.create`) but the minted id does not resolve via the test's store; needs diagnosis whether the mint lands in a different store instance — LEFTOVER |
| S3 | `TestWeeklyContentJob::test_ensure_registers_the_job_idempotently` | `tests/test_mediaorgans_wiring.py:146` | `{'name': 'weekly content', 'scheduled': True, 'already_scheduled': False, 'status': 'created', 'job_id': …} != {'name': 'weekly content', 'scheduled': True, 'job_id': …}` — the result dict gained `already_scheduled`/`status` | Stale pin (exact-dict shape) — LEFTOVER |
| S4 | `DraftsTests::test_list_frames_the_batch_verbatim` | `tests/test_presentation_phase3b.py:191` | `'📋 <b>1 DRAFT NEED REVIEW</b>' not found in '🏆 **Drafts**\n\n📋 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>…'` — the board header changed; the raw render still carries the old header | Stale pin (superseded header contract) — LEFTOVER |
| S5 | `test_group_command_answered_once_across_surfaces` | `tests/test_telegram_dm_loop.py:492` | `assert len(_texts(ad_b["telegram"])) == 1` — `assert 0 == 1`: the bot surface answers nothing for a group `/ping` seen by both surfaces; fails alone too, so standalone, not order-dependent | Production bug (candidate) — duplicate-suppression/claim path answers zero times where one is expected; needs diagnosis — LEFTOVER |
| S6 | `MediaFormTests::test_menu_on_its_banner_rides_a_followup_list` | `tests/test_whatsapp_button_forms.py:313` | `media_cmd.get("caption")` is the full 1462-char menu text, expected `''` (media bare, caption on the follow-up) | Production defect (candidate) — see note below — LEFTOVER |
| S7 | `MediaFormTests::test_video_note_keyboard_rides_a_native_followup` | `tests/test_whatsapp_button_forms.py:433` | `'Poll' not found in '👇'` — the follow-up carries the bare pointer, not the caption | Production defect (candidate) — see note below — LEFTOVER |
| S8 | `MediaFormTests::test_voice_note_keyboard_rides_a_native_followup` | `tests/test_whatsapp_button_forms.py:395` | `'your voice note' not found in '👇'` | Production defect (candidate) — see note below — LEFTOVER |

WhatsApp caption-placement note (S6–S8, one root cause):
`send_media`'s docstring says the ride-along form sends the media
bare with the caption on the follow-up text, but the implementation
computes `dressed = bool(caption)` for EVERY kind
(`nomorals/social/chat/whatsapp.py`, "Music-engine v2,
generalised"), so any captioned send rides its caption on the
media and the follow-up is the bare pointer `_MEDIA_KEYBOARD_BODY`
(`'👇'`). The dressed concept's own comment limits it to audio
cards ("an audio send WITH a caption"), and the media-command
comment says "In the ride-along form the media goes out bare".
Either `dressed` over-applies (production bug: it should only
fire for audio/document cards) or caption-on-media is the intended
new contract and the tests + docstring are stale — that design
call belongs to the slice that takes this cluster.

### The 1 error (LEFTOVER)

| # | Test | File:line | Exact error | Classification |
|---|---|---|---|---|
| E-err | `test_group_bot_post_observation_resolves_deferral` | `tests/test_telegram_dm_loop.py:254` | `TypeError: expected str, bytes or os.PathLike object, not NoneType` at `os.path.join(_TEST_TMPDIR, "claims-blocker")` — `_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None` (`:49`) and `NM_TEST_TMPDIR` is unset in this cell (verified empty in the shell) | Environment gap — the fixture assumes the harness sets `NM_TEST_TMPDIR`; a test-side default (`tempfile.gettempdir()`) would also fix it — LEFTOVER |

## Observed, not one of the 46 (not fixed — outside the cluster)

`tests/test_presentation_phase3b.py::RunsTests::test_show_frames_the_ticket_or_says_so_plainly`
(`:403`): a timing flake of the slice-201 family — `render_ticket`
reads `age_s: 319034.9` while `_control_runs` reads `319035.0`
across a 0.1 s rounding boundary. Fired in the failing-files-alone
run and in after #2; passed in before, after #1 and isolated.
Alone, 8 runs: 6 pass / 2 fail. Same fix shape as slice 201
(freeze the clock around the two renders) for its own slice.

## Leftovers

- The 30 remaining social-organ failures + 1 error above, cluster
  by cluster (B largest at 10, then F at 3, then C/D/E/G at 2).
  Cluster B is the natural next slice: a production defect with
  the mechanism already diagnosed (the `handle_control` wrapper
  overwrites the inner dispatch's stamp answer).
- The presentation ticket-render timing flake (above) is its own
  small follow-up, same shape as slice 201.
- Known pre-existing failures elsewhere, untouched and unclaimed:
  the 15-failure commerce set,
  `test_commitments_household_honest_when_unmerged`,
  `test_gapfix_camel.py` ×3. Note: the "14 pre-existing board
  failures" named in slices 165/201/202 are the
  `test_board_button_taps.py` own-file set — exactly the cluster-A
  tests fixed here; that file is now 41/41 green and the label no
  longer applies.

## Files changed

- `tests/test_board_button_taps.py` — 14 harvest/tap pins re-pinned
  to the current contract (footer payloads appended; engage count
  32 → 36 + footer identity pin).
- `tests/test_ws3p2_draft_review.py` — 2 board row-width pins
  re-pinned (board's own rows ≤ 2; trailing row pinned as the
  footer).
- `docs/CAPS_SWEEP_SLICE206.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s206/` —
  `probe_cluster.py` + `probe_cal_series.py` (cluster
  reproduction, exact current payloads), `neg_control.py`
  (footer-suppressed negative control),
  `failset.py` / `faildetail.py` (junitxml extractors),
  `social_files.txt` (organ file list), `cluster_tests.txt`
  (the 16 node ids), `s202_faildetail.txt` /
  `s206_faildetail.txt` + normalised diffs (failure-text
  identity check), `runs/` (`social_before/after/after2/
  after_iso` `.txt/.xml`, `failing_files_alone` `.txt/.xml`,
  `cluster_after` / `cluster_negctrl` `.txt/.xml`,
  `touched_files` `.txt/.xml`, `neighbours9_after/after_iso`
  `.txt/.xml`, `flake_8x.txt`, `*_failset.txt` files),
  `ruff/` (base blobs + `ruff_compare.txt`), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 18 moved files), `tmp/` (pytest TMPDIR).
