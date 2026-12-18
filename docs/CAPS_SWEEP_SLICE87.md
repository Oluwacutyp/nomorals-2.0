# Slice 87 — sweep the stale `== 50` mirrors of `test_store_concurrent_saves_never_raise_and_never_tear`

Base: `ba36a86` (slice 86 head), branch `feat/games-classes-improve-slice87`.
Worktree: `~/workspace/nomorals-2.0-gc-s87`. Scratch/probes/logs:
`~/workspace/cap-sweep-scratch/s87/`.

## What the test pins

`test_store_concurrent_saves_never_raise_and_never_tear` exercises the
durable failure store directly (`nomorals.core.failure_store.Store`): 8
threads each `save()` a distinct 50-entry batch (sites `w{k}-0 … w{k}-49`,
`k = 0..7`), then asserts no save raised and the on-disk document is not
torn. "Never tear" = no lost entries, no duplicated entries, no
partial/interleaved rows.

## Survey method

1. `grep -rn "test_store_concurrent_saves_never_raise_and_never_tear" tests/`
   → 69 definitions.
2. `grep -rln "len(entries) == 50" tests/` → 61 files; 59 of them hold the
   named test (the other 2 hold a different test, see §Variants).
3. Each definition's body was classified mechanically (asserts 50 / asserts
   400 / asserts 200 under a pinned cap / different shape) and the
   differing ones were run individually on the pristine base before any
   decision.
4. Every stale mirror was run on the pristine base (full file) and again
   after the fix; per-file counts below are full-file totals.

## Diagnosis (slice 86's, re-verified here)

`Store.save()` in `nomorals/core/failure_store.py` is reload-merge-write
by design since its first version (slice 7, `ad4a40b`): under a
cross-process lock it unions the caller's entries with what's on disk
(dedup by the full `(ts, site, exc_type, message)` tuple), sorts by `ts`,
prunes to the ring cap (default unlimited, `NM_CORE_FAILURES_MAX_ENTRIES`
opt-in), and writes atomically via temp file + `os.replace`. So 8 workers
× 50 distinct entries correctly land as 400; 50 would mean 350 entries
silently erased — exactly the lost-update the merge guard exists to
prevent. Slice 32 (`bf00034`) already fixed the core copy with the same
reasoning; slice 86 fixed the llm copy. This slice sweeps the remaining
mirrors.

## The fix (test side, strengthened — not weakened)

Same pattern as slice 86, adapted to each file's namespace (and shape,
see §Variants):

- Expectation corrected to the real contract: `len(entries) == 400` and
  `total == 400` (the doc's `total` is
  `max(total_int, disk_total, len(merged))`, so the workers' `total=k`
  arguments still land at 400), with an evidence comment citing the
  merge semantics, the slice-86 llm fix and the slice-32 core fix.
- The "never raise and never tear" pins are **stronger than before**:
  - `errors == []` (unchanged),
  - all 400 entries present and unique (`len({site}) == len(entries)`),
  - the exact expected site set (`{w{k}-{i} for k in 0..7, i in 0..49}`) —
    proves no worker's batch was lost and nothing extra appeared,
  - every row intact: each entry's `message` is `boom{i}` matching its
    site suffix and `exc_type` is `ValueError` — proves no
    partial/interleaved rows.

No production code touched. No cap/limit involved (default is unlimited;
no new cap introduced). No other test in any file touched.

## Variants found (diagnosed on their own merits)

- **Already fixed, untouched (7 tests):**
  - `tests/test_llm_router_failures.py` (slice 86, 400 + total 400),
    `tests/test_core_error_system_failures.py` (slice 32, 400),
    `tests/test_memory_manager_failures.py` (400, slice-32 comment),
    `tests/test_trial_failures.py` (400, merge-guard comment) — all pass
    on the pristine base.
  - `tests/test_agents_cognition_failures.py`,
    `tests/test_agents_coremind_failures.py`,
    `tests/test_agents_reasoning_failures.py` — assert **200**, not 400,
    because their autouse fixture pins `NM_CORE_FAILURES_MAX_ENTRIES=200`
    ("the cap these tests pin (200) is no longer the default ... Pin the
    knob at 200 so the cap paths are exercised"). 8×50 merge to 400,
    pruned to the newest 200 — correct under that pinned cap. All three
    pass on the pristine base; left alone.
- **Different shape, same merge semantics — fixed with adapted numbers
  (3 tests):** `tests/test_agents_skill_synthesis_failures.py`,
  `tests/test_media_resolver_failures.py`,
  `tests/test_planning_commitment_sync_failures.py` — 6 threads × 30
  sequential saves of 3 distinct entries each. Baseline on the pristine
  base: `assert 540 == 3` in all three. Fixed to expect 540 entries,
  `total == 540`, the exact site set
  `{w{k}-{i}-{j} for k in 0..5, i in 0..29, j in 0..2}` and per-row
  `boom{j}` / `ValueError` checks. A direct scratch probe
  (`cap-sweep-scratch/s87/probe_540.py`, fresh `NM_HOME`, direct
  `Store("agents")` use) confirms 540 entries, total 540, 540 unique,
  exact site set, no torn rows.
- **Different test name, same stale shape — fixed (2 tests):**
  `tests/test_accounts_provisioning_failures.py` and
  `tests/test_accounts_signup_driver_failures.py`,
  `test_store_concurrent_saves_no_loss_beyond_cap` — 8 workers × 50
  distinct entries, no cap set anywhere in the file, baseline
  `assert 400 == 50` in both. Same merge semantics, so the same 400-fix
  applies (adapted: their `_entries` uses the constant message `"boom"`,
  so the per-row check is `message == "boom"`).

## Mirror table (full-file counts)

`N` = tests collected in the file. Baseline = pristine base `ba36a86`.
"Target" = the concurrent-saves test (or `no_loss_beyond_cap` for the two
accounts files). "Other failures" = pre-existing failures in other tests,
identical before and after (see §Pre-existing failures).

| File | N | Before failed | After failed | Target | Other failures (pre-existing, unchanged) |
|---|---|---|---|---|---|
| `tests/test_accounts_provisioning_failures.py` | 30 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; ledger_ring_cap_drops_oldest_silently; store_250_to_200_reload_total_preserved |
| `tests/test_accounts_signup_driver_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; ledger_ring_cap_drops_oldest_silently; store_250_to_200_reload_total_preserved |
| `tests/test_aeo_failures.py` | 47 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agency_failures.py` | 44 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agency_proactive_failures.py` | 34 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_coding_failures.py` | 30 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_evolution_failures.py` | 33 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_failure_failures.py` | 31 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_goals_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_news_failures.py` | 40 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_projects_failures.py` | 35 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_research_loop_failures.py` | 29 | 5 | 4 | FAIL -> PASS | behavior_742_stale_remove_failure_records_and_still_schedules; ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_scheduler_failures.py` | 37 | 7 | 6 | FAIL -> PASS | excl_ensure_persona_jobs_list; ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; site_tick_heartbeat; site_tick_query; store_cap_enforced_on_disk |
| `tests/test_agents_skill_evolution_failures.py` | 33 | 5 | 4 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; pin_skill_evolution_ensure_schedule_query; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_skill_proving_failures.py` | 33 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_agents_skill_synthesis_failures.py` | 31 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_arena_failures.py` | 26 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_audio_characters_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_audio_dsp_failures.py` | 42 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_audio_edit_failures.py` | 31 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; ledger_ring_cap_drops_oldest_silently; store_cap_enforced_on_disk |
| `tests/test_audio_fingerprint_failures.py` | 34 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_audio_pipeline_failures.py` | 41 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_autonomy_presence_failures.py` | 34 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_autonomy_weakness_failures.py` | 35 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_books_sources_failures.py` | 36 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_briefs_failures.py` | 32 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_browser_service_failures.py` | 44 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_chat_failures.py` | 22 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_community_audio_rooms_failures.py` | 37 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_core_decoder_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_core_policy_failures.py` | 31 | 1 | 0 | FAIL -> PASS | — |
| `tests/test_failures_persistence.py` | 16 | 1 | 0 | FAIL -> PASS | — |
| `tests/test_games_achievements_failures.py` | 36 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_games_games_ambitious_failures.py` | 33 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_games_players_failures.py` | 38 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_games_trivia_forge_failures.py` | 40 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_games_whatsapp_format_failures.py` | 30 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_health_challenges_failures.py` | 35 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_health_form_failures.py` | 33 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_health_training_failures.py` | 35 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_legal_aid_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_legal_failures.py` | 48 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_legal_regulatory_failures.py` | 29 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_llm_brain_failures.py` | 34 | 1 | 0 | FAIL -> PASS | — |
| `tests/test_llm_cost_display_failures.py` | 32 | 1 | 0 | FAIL -> PASS | — |
| `tests/test_matching_questionnaire_failures.py` | 42 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_media_film_sources_failures.py` | 32 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_media_resolver_failures.py` | 32 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_memory_cadence_failures.py` | 30 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_morning_briefing_failures.py` | 30 | 2 | 1 | FAIL -> PASS | converted_ensure_job_remove_records_and_schedules |
| `tests/test_morning_pulse_failures.py` | 46 | 8 | 7 | FAIL -> PASS | converted_ensure_pulse_list_jobs_records_and_still_schedules; converted_ensure_pulse_remove_records_and_still_schedules; converted_slot_list_jobs_records_and_still_schedules; converted_slot_remove_records_and_still_schedules; ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_muselibsites_failures.py` | 42 | 9 | 7 | FAIL -> PASS | converted_characters_exhibitor_learn_doc_records_and_skips_character; ledger_concurrent_records_no_loss_beyond_cap[books]; ledger_concurrent_records_no_loss_beyond_cap[museum]; restart_total_preserved_and_cap_holds[books]; restart_total_preserved_and_cap_holds[museum]; store_cap_enforced_on_disk[books]; store_cap_enforced_on_disk[museum] |
| `tests/test_notifier_failures.py` | 46 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_planning_commitment_sync_failures.py` | 32 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_planning_congestion_failures.py` | 39 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_planning_graph_failures.py` | 43 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_planning_route_failures.py` | 42 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_property_passport_failures.py` | 41 | 1 | 0 | FAIL -> PASS | — |
| `tests/test_pumpdesk_failures.py` | 45 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_scheduler_failures.py` | 37 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_scripts_run_chat_bot_failures.py` | 35 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_social_failures.py` | 48 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_travel_groups_failures.py` | 30 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |
| `tests/test_triggers_saved_search_failures.py` | 34 | 4 | 3 | FAIL -> PASS | ledger_concurrent_records_no_loss_beyond_cap; restart_total_preserved_and_cap_holds; store_cap_enforced_on_disk |

## Before/after totals

Across the 64 touched files (2,242 tests collected):

| | Failed | Passed |
|---|---|---|
| Baseline (pristine base `ba36a86`) | 253 | 1,989 |
| After fix | 188 | 2,054 |

Delta: **65 target test cases fixed** (59 standard 8x50 mirrors, 3
540-shape mirrors, 2 accounts `no_loss_beyond_cap` mirrors — plus the
muselibsites mirror counts twice, once per `ns` param: 64 files, 65 cases).
**No new failures, and no other test changed state in either direction**
(verified by diffing the before/after FAILED lists per file).

## Pre-existing failures (not touched, not caused by this slice)

Most mirror files also fail sibling cap tests on the pristine base because
they pin the old 200-entry default cap without setting the
`NM_CORE_FAILURES_MAX_ENTRIES` knob (the caps round, slice 49, made the
default unlimited): `test_store_cap_enforced_on_disk`
(`assert 250 == 200`), `test_ledger_concurrent_records_no_loss_beyond_cap`,
and `test_restart_total_preserved_and_cap_holds`. E.g. batch-1 baseline:
each of the 8 files failed exactly those 3 plus the target test. The
accounts files instead fail `test_store_250_to_200_reload_total_preserved`
and `test_ledger_ring_cap_drops_oldest_silently` for the same reason; the
audio_edit file fails `test_ledger_ring_cap_drops_oldest_silently` while
its restart-cap test passes. Those failures are identical before and
after this slice and belong to a cap-pin follow-up, not this one.

A few files carry further unrelated pre-existing failures, also identical
before and after: `test_agents_research_loop_failures.py`
(`test_behavior_742_stale_remove_failure_records_and_still_schedules`),
`test_agents_scheduler_failures.py` (`test_site_tick_query`,
`test_site_tick_heartbeat`, `test_excl_ensure_persona_jobs_list`),
`test_agents_skill_evolution_failures.py`
(`test_pin_skill_evolution_ensure_schedule_query`),
`test_morning_briefing_failures.py`
(`test_converted_ensure_job_remove_records_and_schedules`),
`test_morning_pulse_failures.py` (4 converted-site pins),
`test_muselibsites_failures.py`
(`test_converted_characters_exhibitor_learn_doc_records_and_skips_character`).

Files that are fully green after the fix (their only baseline failure was
the target): `test_core_policy_failures.py`,
`test_failures_persistence.py`, `test_llm_brain_failures.py`,
`test_llm_cost_display_failures.py`, `test_property_passport_failures.py`.

## Verification

- Target test after the fix, 5x repeats in a sample of files — 5/5 passes
  each run (6 cases per run: `test_chat_failures.py`,
  `test_muselibsites_failures.py` [both `ns` params],
  `test_agents_skill_synthesis_failures.py` [540 shape],
  `test_accounts_provisioning_failures.py`,
  `test_arena_failures.py`).
- Neighbouring already-fixed mirrors re-run after the fix — 7/7 pass:
  `test_llm_router_failures.py` (slice 86),
  `test_core_error_system_failures.py` (slice 32),
  `test_memory_manager_failures.py`, `test_trial_failures.py`,
  `test_agents_cognition_failures.py`, `test_agents_coremind_failures.py`,
  `test_agents_reasoning_failures.py` (200-cap pins).
- Heavier-concurrency scratch probe for the 540 shape
  (`cap-sweep-scratch/s87/probe_540.py`, fresh `NM_HOME`, direct
  `Store("agents")` use): 540 entries, total 540, 540 unique, exact site
  set, no torn rows.
- `ruff check` on all 64 touched files: **269 errors before, 269 after —
  identical rule-code distribution** (197 E402, 40 I001, 16 F401, 12 E702,
  2 UP024, 1 UP017, 1 SIM117), all pre-existing import-order findings;
  the fix adds only asserts and comments. No unrelated ruff findings fixed.
- Boot check: `NM_HOME=<fresh temp dir> python -m nomorals doctor` —
  **exit 0** (~4 min wall time; CPU-bound during startup checks, as in
  slice 86). It prints the `NoMorals Core 0.1.0 profile=workstation`
  report (schema v0, 96 pending, read-only; disk ok; native accelerators
  missing with pure-Python fallback; no LLM provider configured → scripted
  mock warning). `doctor` does **not** print "Devon: ready" and none is
  claimed here. (A first nohup run's exit code was not captured, so the
  check was re-run in the foreground to record exit 0; both runs produced
  byte-identical 80-line reports.)

## Leftovers

- The sibling cap tests listed above (`test_store_cap_enforced_on_disk`,
  `test_store_250_to_200_reload_total_preserved`,
  `test_ledger_concurrent_records_no_loss_beyond_cap`,
  `test_ledger_ring_cap_drops_oldest_silently`,
  `test_restart_total_preserved_and_cap_holds`) still fail in the mirror
  files that pin the old 200 default without setting the knob. That is a
  separate cap-pin sweep, not this slice.
- The unrelated pre-existing site/behavior failures listed above
  (research_loop, scheduler, skill_evolution, morning_briefing,
  morning_pulse, muselibsites converted pins) are untouched.
- No live-box proof (Telegram/WhatsApp taps, user's Windows box) — VM
  only, as always.
