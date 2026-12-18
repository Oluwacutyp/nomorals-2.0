# Slice 88 — sweep the sibling cap tests that still fail where files pin the old 200 default without setting the knob

Base: `960771b` (slice 87 head), branch `feat/games-classes-improve-slice88`.
Worktree: `~/workspace/nomorals-2.0-gc-s88`. Scratch/probes/logs:
`~/workspace/cap-sweep-scratch/s88/`.

## What the tests pin

The failure-store ring cap: every subsystem `failures.py` ledger writes
through the shared `nomorals.core.failure_store.Store`. The cap tests pin
the capped path — record 250 entries, keep the newest 200 on disk / in the
ring, and keep `total` at the ever-recorded count (250, or 400 for the
8×50 concurrent test). The restart test does the same across a real
subprocess (a fresh interpreter is the honest simulated restart).

## Survey method

1. `grep -rn` for the five named tests slice 87 left over
   (`test_store_cap_enforced_on_disk`,
   `test_store_250_to_200_reload_total_preserved`,
   `test_ledger_concurrent_records_no_loss_beyond_cap`,
   `test_ledger_ring_cap_drops_oldest_silently`,
   `test_restart_total_preserved_and_cap_holds`) → 209 definitions
   across 69 files (see `survey.py`, `survey_out.txt`).
2. Wider sweep for other tests pinning the old 200 default: every test
   function in `tests/` whose body contains `== 200` or whose name
   mentions bound/cap/ring with 200/250 in the body (`survey2.py`,
   `survey2_out.txt`) → 357 candidate rows, triaged by hand to the
   failure-store family (see §False positives).
3. Every candidate file was run in full on the pristine base before any
   edit (77 files, 4 parallel batches, `TMPDIR` redirected to scratch —
   `/tmp` is a 512 MB tmpfs). The fix list was driven off the measured
   baseline FAILED list, not off the survey alone: a test was only edited
   if it actually failed at baseline.
4. Every touched file was run again after the fix, plus 33 neighbouring
   store/ledger/cap files (see §Neighbours).

## Diagnosis — the tests were wrong, production is right

One shared cause, verified per family rather than assumed (each family
was run at baseline; all fail the same way — 250 kept where 200 is
asserted, e.g. `AssertionError: assert 250 == 200`):

- `nomorals/core/failure_store.py:61-63`: `MAX_ENTRIES = 0` —
  "Default entries kept per namespace: 0 = unlimited (no silent
  dropping). `NM_CORE_FAILURES_MAX_ENTRIES` (read at call time) sets a
  finite cap; an explicit `max_entries` ctor arg wins."
- `nomorals/core/limits.py:273`: the knob is registered as
  `("NM_CORE_FAILURES_MAX_ENTRIES", 0, "most failure-ledger entries kept
  per subsystem", False)` — default 0.
- `nomorals/core/limits.py:46-59` (`env_limit`): unset → default; a
  parsed value `<= 0` normalizes to `0` = unlimited.
- Every leaf `failures.py` (204 references) calls
  `env_limit("NM_CORE_FAILURES_MAX_ENTRIES", 0)` (or with
  `_MAX_FAILURES = 0`); no leaf module hard-codes 200.
- The unlimited default is the round's convention (slice 49 caps round):
  any limit must be user-configurable with unlimited (0) as the default.
  Production already follows it, so no production code was touched.

The failing tests assert the 200 cap without ever setting the knob, so
they test a default that no longer holds. The fix is on the test side:
each failing test now sets the knob explicitly, pinning the capped
behaviour it means to pin — the expected numbers are unchanged, so no
test was weakened. All restart tests go through helpers that build the
subprocess env from `os.environ` (`env = dict(os.environ)` in every
`_run_subprocess`), so a per-test `monkeypatch.setenv` propagates into
the restart subprocesses; verified by the passing restart tests after
the fix.

## The fix (test side, per-test knob pin — not weakened)

Pattern, following the slice-7 / slice-32 precedent in the files that
already pin correctly (`test_core_error_system_failures.py`,
`test_llm_router_failures.py`, `test_memory_manager_failures.py`):

```python
def test_store_cap_enforced_on_disk(monkeypatch):
    # Slice 88: the 200 cap is opt-in via NM_CORE_FAILURES_MAX_ENTRIES
    # (default 0 = unlimited, failure_store.MAX_ENTRIES = 0); pin the
    # knob so this test exercises the capped path it means to pin.
    monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "200")
```

- 194 test functions in 76 files edited (197 param-case failures at
  baseline; the 3 muselibsites tests are parametrized over
  `[books]`/`[museum]`, so 3 functions cover 6 failing cases).
- `monkeypatch` was added to the signature where absent; where a test
  already took `monkeypatch` (2 tests), only the setenv lines were added.
- No assertion, bound, or expected number changed anywhere. No other
  test in any file touched. No production code touched. No new cap
  introduced.

## Already correct, untouched

- 11 files pin the knob correctly and pass at baseline — 3 via an
  autouse `_isolated_home` fixture (`test_agents_cognition_failures.py`,
  `test_agents_coremind_failures.py`,
  `test_agents_reasoning_failures.py`, each with the slice-49 comment)
  and 8 per-test (`test_core_error_system_failures.py`,
  `test_llm_brain_failures.py`, `test_llm_cost_display_failures.py`,
  `test_llm_router_failures.py`, `test_memory_manager_failures.py`,
  `test_morning_briefing_failures.py`,
  `test_property_passport_failures.py`, `test_trial_failures.py`).
  They were run as neighbours after the fix: all pass except the
  pre-existing converted-site failures listed in §Leftovers.
- `tests/test_core_policy_failures.py` and
  `tests/test_failures_persistence.py` hold only
  `test_ledger_concurrent_records_no_loss_beyond_cap`, already asserting
  400 (the unlimited default); both pass. `test_core_policy_failures.py`
  also holds `test_ledger_ring_unlimited_by_default`, which asserts the
  new behaviour (250 kept).
- `tests/test_marketing_failures.py::test_ledger_bounded_and_counted`
  pins a different, module-level knob (`NM_MARKETING_FAILURE_LEDGER`,
  slice 43) and passes; untouched.
- `test_concurrent_records` in `test_integrations_market_data_failures.py`
  and `test_media_motion_studio_core_failures.py` records exactly 200 and
  asserts `failure_count() == 200` — that holds under unlimited, so it
  passes at baseline and was left alone (it counts what was recorded,
  it does not pin a cap).

## False positives triaged out of the sweep (not the failure-store cap)

The wide `== 200` grep also caught: HTTP `status == 200` pins
(`test_api_server_failures.py`, `test_tools_network_failures.py`),
money amounts (`2000.0`, `20000.0` in finance/naija-deals tests), a
test-number `250` in a KV-bind test, laptop-duration / books-chapter /
webshot / topic-ledger and other per-feature caps in non-failures files,
and `test_core_policy_failures.py::test_ledger_ring_unlimited_by_default`
(which asserts the new unlimited behaviour). None of these is the
`NM_CORE_FAILURES_MAX_ENTRIES` default; none was touched.

## Before / after totals

77 affected files, 2,388 tests each side (no tests added or removed):

| | passed | failed |
|---|---|---|
| Before (pristine base `960771b`) | 2,177 | 211 |
| After | 2,374 | 14 |

The 211 baseline failures split as 197 target cap failures (all fixed)
+ 14 pre-existing non-target failures (still failing identically after;
see §Leftovers). Zero new failures: every failure present after the fix
was either already failing at baseline or verified pre-existing on the
pristine base in a temp worktree at `960771b`.

Per-file before/after (full-file totals; `pass/fail`):

| file | before (pass/fail) | after (pass/fail) |
|---|---|---|
| test_accounts_provisioning_failures.py | 27/3 | 30/0 |
| test_accounts_signup_driver_failures.py | 26/3 | 29/0 |
| test_aeo_failures.py | 44/3 | 47/0 |
| test_agency_failures.py | 41/3 | 44/0 |
| test_agency_proactive_failures.py | 31/3 | 34/0 |
| test_agents_coding_failures.py | 27/3 | 30/0 |
| test_agents_evolution_failures.py | 30/3 | 33/0 |
| test_agents_failure_failures.py | 28/3 | 31/0 |
| test_agents_goals_failures.py | 26/3 | 29/0 |
| test_agents_news_failures.py | 37/3 | 40/0 |
| test_agents_projects_failures.py | 32/3 | 35/0 |
| test_agents_research_loop_failures.py | 25/4 | 28/1 |
| test_agents_scheduler_failures.py | 31/6 | 34/3 |
| test_agents_skill_evolution_failures.py | 29/4 | 32/1 |
| test_agents_skill_proving_failures.py | 30/3 | 33/0 |
| test_agents_skill_synthesis_failures.py | 28/3 | 31/0 |
| test_apkforge_failures.py | 20/1 | 21/0 |
| test_arena_failures.py | 23/3 | 26/0 |
| test_audio_characters_failures.py | 26/3 | 29/0 |
| test_audio_dsp_failures.py | 39/3 | 42/0 |
| test_audio_edit_failures.py | 28/3 | 31/0 |
| test_audio_fingerprint_failures.py | 31/3 | 34/0 |
| test_audio_pipeline_failures.py | 38/3 | 41/0 |
| test_autonomy_presence_failures.py | 31/3 | 34/0 |
| test_autonomy_weakness_failures.py | 32/3 | 35/0 |
| test_betdesk_failures.py | 11/1 | 12/0 |
| test_books_sources_failures.py | 33/3 | 36/0 |
| test_briefs_failures.py | 29/3 | 32/0 |
| test_browser_service_failures.py | 41/3 | 44/0 |
| test_characters_failures.py | 8/2 | 9/1 |
| test_chat_failures.py | 19/3 | 22/0 |
| test_community_audio_rooms_failures.py | 34/3 | 37/0 |
| test_console_failures.py | 10/1 | 11/0 |
| test_contentops_failures.py | 19/1 | 20/0 |
| test_core_decoder_failures.py | 26/3 | 29/0 |
| test_directed_failures.py | 11/2 | 12/1 |
| test_edit_engine_failures.py | 16/2 | 17/1 |
| test_games_achievements_failures.py | 33/3 | 36/0 |
| test_games_games_ambitious_failures.py | 30/3 | 33/0 |
| test_games_players_failures.py | 35/3 | 38/0 |
| test_games_trivia_forge_failures.py | 37/3 | 40/0 |
| test_games_whatsapp_format_failures.py | 27/3 | 30/0 |
| test_health_challenges_failures.py | 32/3 | 35/0 |
| test_health_form_failures.py | 30/3 | 33/0 |
| test_health_training_failures.py | 32/3 | 35/0 |
| test_imggen_failures.py | 9/1 | 10/0 |
| test_integrations_market_data_failures.py | 28/2 | 30/0 |
| test_legal_aid_failures.py | 26/3 | 29/0 |
| test_legal_failures.py | 45/3 | 48/0 |
| test_legal_regulatory_failures.py | 26/3 | 29/0 |
| test_marketing_failures.py | 9/0 | 9/0 |
| test_matching_questionnaire_failures.py | 39/3 | 42/0 |
| test_media_film_sources_failures.py | 29/3 | 32/0 |
| test_media_motion_studio_core_failures.py | 28/2 | 30/0 |
| test_media_resolver_failures.py | 29/3 | 32/0 |
| test_memory_cadence_failures.py | 27/3 | 30/0 |
| test_morning_pulse_failures.py | 39/7 | 42/4 |
| test_muselibsites_failures.py | 35/7 | 41/1 |
| test_notifier_failures.py | 43/3 | 46/0 |
| test_partner_failures.py | 8/2 | 9/1 |
| test_planning_commitment_sync_failures.py | 29/3 | 32/0 |
| test_planning_congestion_failures.py | 36/3 | 39/0 |
| test_planning_graph_failures.py | 40/3 | 43/0 |
| test_planning_route_failures.py | 39/3 | 42/0 |
| test_politefetch_failures.py | 12/1 | 13/0 |
| test_pumpdesk_failures.py | 42/3 | 45/0 |
| test_resources_analysis_failures.py | 15/1 | 16/0 |
| test_resources_budgets_failures.py | 23/1 | 24/0 |
| test_resources_failures.py | 23/1 | 24/0 |
| test_resources_sampling_failures.py | 25/1 | 26/0 |
| test_safety_helpers_failures.py | 18/1 | 19/0 |
| test_scene_intel_failures.py | 13/1 | 14/0 |
| test_scheduler_failures.py | 34/3 | 37/0 |
| test_scripts_run_chat_bot_failures.py | 32/3 | 35/0 |
| test_social_failures.py | 45/3 | 48/0 |
| test_travel_groups_failures.py | 27/3 | 30/0 |
| test_triggers_saved_search_failures.py | 31/3 | 34/0 |

## Full cap-pin table (194 test functions fixed; before FAIL → after PASS)

| file | test | pins | before | after |
|---|---|---|---|---|
| tests/test_accounts_provisioning_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_accounts_provisioning_failures.py | test_ledger_ring_cap_drops_oldest_silently | ring keeps newest 200 of 250 | FAIL | PASS |
| tests/test_accounts_provisioning_failures.py | test_store_250_to_200_reload_total_preserved | reload 250 -> 200 entries, total 250 | FAIL | PASS |
| tests/test_accounts_signup_driver_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_accounts_signup_driver_failures.py | test_ledger_ring_cap_drops_oldest_silently | ring keeps newest 200 of 250 | FAIL | PASS |
| tests/test_accounts_signup_driver_failures.py | test_store_250_to_200_reload_total_preserved | reload 250 -> 200 entries, total 250 | FAIL | PASS |
| tests/test_aeo_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_aeo_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_aeo_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agency_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agency_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agency_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agency_proactive_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agency_proactive_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agency_proactive_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_coding_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_coding_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_coding_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_evolution_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_evolution_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_evolution_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_failure_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_failure_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_failure_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_goals_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_goals_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_goals_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_news_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_news_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_news_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_projects_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_projects_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_projects_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_research_loop_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_research_loop_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_research_loop_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_scheduler_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_scheduler_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_scheduler_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_skill_evolution_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_skill_evolution_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_skill_evolution_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_skill_proving_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_skill_proving_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_skill_proving_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_agents_skill_synthesis_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_agents_skill_synthesis_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_agents_skill_synthesis_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_apkforge_failures.py | test_ledger_bound | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_arena_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_arena_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_arena_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_audio_characters_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_audio_characters_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_audio_characters_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_audio_dsp_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_audio_dsp_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_audio_dsp_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_audio_edit_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_audio_edit_failures.py | test_ledger_ring_cap_drops_oldest_silently | ring keeps newest 200 of 250 | FAIL | PASS |
| tests/test_audio_edit_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_audio_fingerprint_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_audio_fingerprint_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_audio_fingerprint_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_audio_pipeline_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_audio_pipeline_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_audio_pipeline_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_autonomy_presence_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_autonomy_presence_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_autonomy_presence_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_autonomy_weakness_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_autonomy_weakness_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_autonomy_weakness_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_betdesk_failures.py | test_ledger_basics_and_bound | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_books_sources_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_books_sources_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_books_sources_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_briefs_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_briefs_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_briefs_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_browser_service_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_browser_service_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_browser_service_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_characters_failures.py | test_ledger_bounded_but_count_total | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_chat_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_chat_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_chat_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_community_audio_rooms_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_community_audio_rooms_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_community_audio_rooms_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_console_failures.py | test_ledger_bounded | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_contentops_failures.py | test_ledger_bound_and_empty_state | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_core_decoder_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_core_decoder_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_core_decoder_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_directed_failures.py | test_ledger_bounded_ring | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_edit_engine_failures.py | test_ledger_basics_and_bound | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_games_achievements_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_games_achievements_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_games_achievements_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_games_games_ambitious_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_games_games_ambitious_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_games_games_ambitious_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_games_players_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_games_players_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_games_players_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_games_trivia_forge_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_games_trivia_forge_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_games_trivia_forge_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_games_whatsapp_format_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_games_whatsapp_format_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_games_whatsapp_format_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_health_challenges_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_health_challenges_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_health_challenges_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_health_form_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_health_form_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_health_form_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_health_training_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_health_training_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_health_training_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_imggen_failures.py | test_ledger_basics_and_bound | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_integrations_market_data_failures.py | test_ledger_cap_250_200_total_preserved | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_integrations_market_data_failures.py | test_store_cap_250_to_200_total_preserved | Store.save(250) -> 200, total 250 | FAIL | PASS |
| tests/test_legal_aid_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_legal_aid_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_legal_aid_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_legal_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_legal_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_legal_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_legal_regulatory_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_legal_regulatory_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_legal_regulatory_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_matching_questionnaire_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_matching_questionnaire_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_matching_questionnaire_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_media_film_sources_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_media_film_sources_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_media_film_sources_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_media_motion_studio_core_failures.py | test_ledger_cap_250_200_total_preserved | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_media_motion_studio_core_failures.py | test_store_cap_250_to_200_total_preserved | Store.save(250) -> 200, total 250 | FAIL | PASS |
| tests/test_media_resolver_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_media_resolver_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_media_resolver_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_memory_cadence_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_memory_cadence_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_memory_cadence_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_morning_pulse_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_morning_pulse_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_morning_pulse_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_muselibsites_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_muselibsites_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_muselibsites_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_notifier_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_notifier_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_notifier_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_partner_failures.py | test_ledger_bounded | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_planning_commitment_sync_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_planning_commitment_sync_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_planning_commitment_sync_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_planning_congestion_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_planning_congestion_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_planning_congestion_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_planning_graph_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_planning_graph_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_planning_graph_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_planning_route_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_planning_route_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_planning_route_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_politefetch_failures.py | test_ledger_bound_and_unprintable | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_pumpdesk_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_pumpdesk_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_pumpdesk_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_resources_analysis_failures.py | test_ledger_bound_and_unprintable | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_resources_budgets_failures.py | test_ledger_bound_keeps_newest_200 | record 250 -> newest 200 kept, total 250 | FAIL | PASS |
| tests/test_resources_failures.py | test_ledger_bound_keeps_newest | record 250 -> newest 200 kept, total 250 | FAIL | PASS |
| tests/test_resources_sampling_failures.py | test_ledger_bound_and_unprintable | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_safety_helpers_failures.py | test_ledger_bound_and_unprintable | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_scene_intel_failures.py | test_ledger_bounded | record 250 -> 200 kept, total 250 | FAIL | PASS |
| tests/test_scheduler_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_scheduler_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_scheduler_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_scripts_run_chat_bot_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_scripts_run_chat_bot_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_scripts_run_chat_bot_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_social_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_social_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_social_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_travel_groups_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_travel_groups_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_travel_groups_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |
| tests/test_triggers_saved_search_failures.py | test_ledger_concurrent_records_no_loss_beyond_cap | 8x50 records -> newest 200, total 400 | FAIL | PASS |
| tests/test_triggers_saved_search_failures.py | test_restart_total_preserved_and_cap_holds | subprocess restart: 250 recorded -> 200 sites, count 250 | FAIL | PASS |
| tests/test_triggers_saved_search_failures.py | test_store_cap_enforced_on_disk | Store.save(250) -> 200 on disk, total 250 | FAIL | PASS |

## Neighbours (33 files, after only — untouched by this slice)

833 passed / 22 failed after. All 22 failures were verified pre-existing
on the pristine base in a temp worktree at `960771b` (same test IDs fail
there, in single-process runs): 8 caps-registry totals staleness
(`test_caps_slice19/21/27/32.py` — they assert exact registry totals
such as "caps: 999 · +959 more", gone stale as later slices added caps),
8 games-engine/downloader pins (`test_engine_failures.py` ×7 —
`__all__` drift and a `_drain_dm_feed` debug-honesty pin;
`test_downloader_failures.py` ×1 — error-scan remainder), and 6
converted-site recording failures (`test_morning_briefing_failures.py`
×1, `test_trial_failures.py` ×5 — same `'...' in []` family as the
morning-pulse ones below).

| file | after (pass/fail) |
|---|---|
| test_agent_identities_failures.py | 9/0 |
| test_agents_cognition_failures.py | 32/0 |
| test_agents_coremind_failures.py | 35/0 |
| test_agents_reasoning_failures.py | 39/0 |
| test_caps_slice19.py | 16/5 |
| test_caps_slice21.py | 20/1 |
| test_caps_slice27.py | 24/1 |
| test_caps_slice32.py | 31/1 |
| test_core_caps_round.py | 25/0 |
| test_core_error_system_failures.py | 32/0 |
| test_core_policy_failures.py | 31/0 |
| test_download_kit_failures.py | 26/0 |
| test_downloader_failures.py | 29/1 |
| test_engine_failures.py | 17/7 |
| test_failures_persistence.py | 16/0 |
| test_imagedb_failures.py | 26/0 |
| test_llm_brain_failures.py | 34/0 |
| test_llm_cost_display_failures.py | 32/0 |
| test_llm_router_failures.py | 39/0 |
| test_marketing_failures.py | 9/0 |
| test_memory_manager_failures.py | 35/0 |
| test_morning_briefing_failures.py | 29/1 |
| test_proactive_failures.py | 15/0 |
| test_property_passport_failures.py | 41/0 |
| test_proxylab_failures.py | 30/0 |
| test_registry_failures.py | 19/0 |
| test_render_failures.py | 16/0 |
| test_slice7_error_system_unification.py | 21/0 |
| test_source_registry_failures.py | 33/0 |
| test_storage_failures.py | 18/0 |
| test_studio_automation_failures.py | 12/0 |
| test_trial_failures.py | 25/5 |
| test_vocal_lite_failures.py | 17/0 |

## Leftovers (pre-existing, out of scope — not touched, still failing identically)

14 non-target failures inside the 77 affected files, all failing at
baseline and unchanged after:

- `test_partner_failures.py::test_scan_subsystem_zero` — `scan()` on
  `nomorals/agents/partner` returns findings (error-scan pin).
- `test_agents_scheduler_failures.py` ×3 (`test_site_tick_query` —
  `AttributeError: 'Scheduler' object has no attribute '_resources'`;
  `test_site_tick_heartbeat`; `test_excl_ensure_persona_jobs_list`).
- `test_agents_skill_evolution_failures.py::test_pin_skill_evolution_ensure_schedule_query`
  — `'skill_evolution.ensure_schedule_query' in []`.
- `test_characters_failures.py::test_tool_failures_action_renders_ledger`
  — `AttributeError: 'FakeRegistry' object has no attribute 'context'`.
- `test_directed_failures.py::test_error_scan_subsystem_clean` — E103
  swallowed-exception finding in `nomorals/media/directed/kaggle_gpu.py`.
- `test_edit_engine_failures.py::test_subsystem_remainder_is_only_is_still_probe`
  — subsystem remainder probe.
- `test_morning_pulse_failures.py` ×4
  (`test_converted_ensure_pulse_*`, `test_converted_slot_*`) —
  converted sites not recording (`'...' in []`).
- `test_muselibsites_failures.py::test_converted_characters_exhibitor_learn_doc_records_and_skips_character`
  — `AttributeError: 'types.SimpleNamespace' object has no attribute
  'roles'` in `nomorals/museum.py:340`.
- `test_agents_research_loop_failures.py::test_behavior_742_stale_remove_failure_records_and_still_schedules`
  — `assert False is True`.

Plus the 22 neighbour failures above (caps-registry totals staleness,
engine/downloader pins, converted-site recording). None of these is a
200-cap pin; fixing them is a different slice's work.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s88/boot-home`), venv `~/.venv-s10`:
exit code **0** (~4 min wall time). It prints a long rung-by-rung
report (pairing-page rungs, reverse-engineering engines, …) with ✓/✗
provisioning notes for optional engines not present on this VM (no PHP
runtime, no JDK ≥ 25 for Ghidra, unblob/binwalk/tshark/frida/gdb not
provisioned); none of those is a boot failure. `doctor` does NOT print
"Devon: ready" — no ready claim is made here.

## Ruff

`ruff check` on the 77 affected files: **282 errors before, 282 errors
after** — zero new findings (all pre-existing; unrelated findings were
not fixed). Note: this venv's pytest prints no final "N passed" summary
line, so the batch runner derives per-file counts from the `-q`
progress dots; the dots parser over-counts "failed" by 1 per FAILED
line (the line starts with "F"), so the per-file tables above use
passed-from-dots and failed-from-FAILED-line-counts (cross-checked:
passed + failed equals the collected total for every file).

## Method note

Two service restarts interrupted the batch runs mid-flight; the
batches were relaunched for the remaining files only (completed files
were not re-run), and the temp worktrees used for pristine-base checks
were removed afterwards. Baseline logs: `baseline_*.log`;
after logs: `after_*.log`; fix script: `fix_cap_pins.py`;
surveys: `survey.py`, `survey2.py`.
