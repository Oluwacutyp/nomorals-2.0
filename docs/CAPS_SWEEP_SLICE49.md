# CAPS sweep — slice 49: cognition order-dependence

Branch: `feat/games-classes-improve-slice49`, base `5e584a9` (slice 48 head).
Worktree: `~/workspace/nomorals-2.0-gc-s49`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s49/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | Cognition trajectory reads race the async `record()` | Fixed (test-side, documented contract) — 5 tests flipped pass/fail with run order alone; the same race caused 13 deterministic-looking failures. Helpers now pass `sync=True`. Two new contract-pin tests added. |
| 2 | `NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK` never reaches settings | Fixed (production) — a slice-33 `direct:` `_ENV_MAP` entry shadowed the generic `NM_AUTONOMY_<FIELD>` mapping, so `load_settings` silently dropped the var. Now maps to `autonomy.max_project_steps_per_tick`. `test_env_knobs_map` is the failing-first regression test. |
| 3 | `RepresentationLedger.import_json` returns a third key | Fixed (production docstring + test) — the audit trail is restored on import and the return carries `audit`, but the docstring and the test still promised only `{actions, counterfactuals}`. |
| 4 | Failure-store cap-200 tests (×3 files, 4 each) | Fixed (test-side) — the caps round made the store unlimited by default with `NM_CORE_FAILURES_MAX_ENTRIES` as the knob; the tests still assumed a hardcoded 200. Fixtures pin the knob at 200; the concurrent-saves assertion now expects the merged 200, not last-writer-wins 50. |
| 5 | `test_cognition_pass52` ×5 (CR-7 capability rejection) | Fixed (test-side) — the boom tool registered with `capability=""`, now rejected by strict CR-7 validation; it now declares `capability="none"` + `read_only=True`. |
| 6 | `test_reasoning_g3` visible-degradation ×2 | Fixed (test-side) — the router's H-15 budget gate blocked the failing providers before they were tried, so the plan error named the budget, not `hf_serverless`/`groq`. The failing router now sets a daily budget. |
| 7 | `test_group_roster_diff` idempotence | Fixed (test-side) — `assertIs(first, second)` can never hold: the create path returns an `add()` receipt copy, the unchanged path returns the stored job object. Now compares identity fields, mirroring the sibling backup test which documents the two shapes. |
| 8 | Pre-existing base failures in the blast radius | Fixed (test-side/template) — `test_registry_totals_after_slice33` (999 → 1001) and `test_template_keys_all_mapped` (`NM_MASTODON_TOKEN`). Both verified failing on the pristine base. |
| 9 | Cognition production-code leak shapes | Census clean — no `id()`-keyed caches, no module-level mutable singletons/registries, no forever-caches, no import-time env reads, no repo-tree writes in `nomorals/cognition/`, `agents/cognition.py`, `agents/coremind.py`, `agents/agent_loop.py`. The `_rules_cache` in `TrajectoryStore` is instance-level and invalidated on add/remove. |

## 1. The async-record race (the order-dependence headline)

### Census

Core set (18 files): `test_agents_cognition_failures`,
`test_agents_cognition_round`, `test_agents_coremind_failures`,
`test_agents_reasoning_failures`, `test_cognition_failure_kb`,
`test_cognition_pass52`, `test_cognition_surfaces_round`,
`test_cognition_sweep`, `test_cognition_training_notice`,
`test_cognition_trajectories`, `test_coremind_fastpath`,
`test_d18p4_coremind_queue`, `test_group_roster_diff`,
`test_llm_reasoning_split`, `test_reasoning_f2`, `test_reasoning_g3`,
`test_six_cognition`, `test_subagents_coremind_lifecycle`.

Alone baseline (pristine base): **35 failures** across the set.
Combined alphabetical: **34 failed**; combined reverse: **35 failed** —
but a different 34/35. The five tests whose outcome depended on the
run alone:

| test | alone | combo alpha | combo reverse |
|---|---|---|---|
| `test_six_cognition::test_failure_loop_cluster_fix_sandbox_proposal` | FAIL | pass | pass |
| `test_cognition_sweep::test_trajectory_export_import_roundtrip` | FAIL | pass | FAIL |
| `test_cognition_sweep::test_recommend_mean_picks_best` | FAIL | FAIL | pass |
| `test_cognition_sweep::test_recommend_wilson_not_fooled_by_luck` | pass | FAIL | FAIL |
| `test_cognition_sweep::test_rank_efficiency_and_speed_objectives` | pass | pass | FAIL |

Reproduce (pre-fix, from the worktree root):
`TMPDIR=~/workspace/cap-sweep-scratch/s49/tmp ~/.venv-s10/bin/python -m pytest tests/test_cognition_sweep.py tests/test_six_cognition.py -q -p no:cacheprovider`
then the same files in the two combo orders (see
`~/workspace/cap-sweep-scratch/s49/run_combo.sh`).

### Root cause (traced live)

`TrajectoryStore.record()` defaults to `sync=False` — fire-and-forget
to the DB agent (`nomorals/cognition/trajectories.py`, docstring:
"Default is async … `sync=True` keeps the old wait-for-the-row
behaviour for callers that read the row back immediately (tests)").
Probe (`~/workspace/cap-sweep-scratch/s49/probe_async.py`): one
`record()` then an immediate read sees **0 rows**; the row lands after
~0.2s. With zero rows every slice rate is the 0.5 prior, so
`recommend("mean")` tie-breaks alphabetically and returns `"bad"`
over `"good"`, `failure_clusters()` returns `[]`, and `slice_stats`
reports `n: 0` — exactly the observed failures. Which rows have
landed by read time depends on wall-clock load, so the same test
passes or fails with run order and machine load. The file was born
async (`e6a9545` created `trajectories.py` with the async default),
so these tests never had a synchronous contract to rely on — and
`tests/test_cognition_trajectories.py` already pins the correct
contract in its header ("record() defaults async … these tests assert
the row right after recording, so they pin the sync contract with
sync=True").

### Fix (test-side — the tests encoded the stale synchronous assumption)

- `tests/test_cognition_sweep.py`: `win`/`lose`/`fail` helpers pass
  `sync=True`; file docstring records the contract.
- `tests/test_cognition_failure_kb.py`: `record_failures` passes
  `sync=True`.
- `tests/test_six_cognition.py`: `_clustered_loop` passes `sync=True`.
- New regression pins in `tests/test_cognition_sweep.py`:
  `test_record_sync_is_immediately_visible` (sync row visible the
  moment `record()` returns) and `test_record_async_lands_eventually`
  (the async default lands within a 10s poll — fire-and-forget, not a
  black hole). These pin existing behaviour; they are not
  failing-first — the failing-first regression test for this slice is
  `test_env_knobs_map` (§2).

This one root cause accounts for 9 of the 10 `test_cognition_sweep`
failures, all 3 `test_cognition_failure_kb` failures, and the 1
`test_six_cognition` failure (13 alone-failures plus the 5
order-flippers above). The tenth sweep failure is §3.

After: **375/375 pass** in the 18-file set, alphabetical **and**
reverse order.

## 2. `NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK` dropped by `load_settings`

Baseline (pristine base, alone): `test_env_knobs_map` FAILS —
`assert s.autonomy.max_project_steps_per_tick == 2` gets `0`.
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s49/tmp ~/.venv-s10/bin/python -m pytest tests/test_agents_cognition_round.py::test_env_knobs_map -q -p no:cacheprovider`
(also verified failing in the pristine `base-check` worktree at
`5e584a9`, and passing after the fix).

Root cause: the key is in `_ENV_MAP`
(`nomorals/core/config.py`) as
`"direct:nomorals/agents/cognition.py"` (added by slice 33), and
`load_settings` skips `direct:` entries entirely (`if
dotted.startswith("direct:"): continue`). The field exists on
`AutonomySettings` (`config.py:1027`) with the docstring "Env:
NM_AUTONOMY_<FIELD> (generic section mapping)", and the sibling knobs
in the same test (`NM_AGENTS_SWARM_MAX_WORKERS`,
`NM_PARTNER_TOOL_LOOP_MAX_ITERATIONS`, `NM_AGENCY_CORE_SHIFT_TURNS`)
resolve generically because they have no `direct:` entry. The
`direct:` entry shadowed the generic path, so the env var was
silently dropped while the runtime consumer (`cognition.py`, via
`knob_int` with its own env fallback) kept working — settings and
runtime disagreed.

Production fix: the `_ENV_MAP` entry is now the dotted path
`"autonomy.max_project_steps_per_tick"`. The `register_cap` in
`nomorals/agents/cognition.py` is untouched (separate caps registry),
and `knob_int` still reads settings-first with env fallback, so the
tick behaviour is unchanged. Test fix: `test_caps_slice33.py::
test_slice33_keys_in_env_map` now exempts this key from the `direct:`
assertion (same pattern as the two plugin keys) and pins the dotted
mapping. `test_config_mapping.py::test_dotted_entries_resolve_to_real_fields`
passes (the field is real).

## 3. `RepresentationLedger.import_json` audit key

`test_representation_export_import` failed alone:
`import_json` returned `{"actions": 1, "counterfactuals": 1,
"audit": 3}` against an expected exact `{"actions": 1,
"counterfactuals": 1}`. The audit import is a deliberate feature —
`export_json` carries the audit trail and `import_json` restores it
(`nomorals/cognition/representation.py:747-764`) — but the method's
docstring still promised only two keys. Probe
(`~/workspace/cap-sweep-scratch/s49/probe_rep.py`) confirmed the
audit count is deterministic for the test's sequence (log_action +
record_outcome + record_counterfactual each write one audit row = 3).

Fix: production docstring now documents
`{"actions": n, "counterfactuals": m, "audit": k}`; the test asserts
`{"actions": 1, "counterfactuals": 1, "audit": 3}`.

## 4. Failure-store cap-200 tests (×3 files)

Baseline (pristine base, alone): 4 failed in each of
`test_agents_cognition_failures.py`, `test_agents_coremind_failures.py`,
`test_agents_reasoning_failures.py` — `test_store_cap_enforced_on_disk`,
`test_store_concurrent_saves_never_raise_and_never_tear`,
`test_ledger_concurrent_records_no_loss_beyond_cap`,
`test_restart_total_preserved_and_cap_holds` (250 entries kept instead
of 200). Root cause: the tests assume a hardcoded cap of 200, but the
caps round made `nomorals/core/failure_store.py` unlimited by default
(`MAX_ENTRIES = 0`) with `NM_CORE_FAILURES_MAX_ENTRIES` as the
user-configurable knob — the production behaviour is the user's rule
(unlimited default, configurable limit), so the tests are stale, not
the store.

Fix (test-side): each file's autouse `_isolated_home` fixture pins
`NM_CORE_FAILURES_MAX_ENTRIES=200` (the knob the limits module
documents as monkeypatch-flippable). With the knob at 200, 3 of 4
pass immediately; the fourth, `test_store_concurrent_saves_*`, then
fails 200 != 50 — it encoded the pre-merge last-writer-wins contract.
`Store.save` now merges concurrent writes (the multi-process
lost-update guard), so 8 workers × 50 distinct entries merge to 400
and the cap keeps the newest 200. The assertion is now 200 with a
comment recording the merge semantics. Verified: with
`NM_CORE_FAILURES_MAX_ENTRIES=200` in the environment, the file goes
from 4 failed to 1 failed, and the fixture fix clears the last one.

## 5. `test_cognition_pass52` ×5 — CR-7 capability rejection

Baseline: 5 failed, all inside `_registry_with_boom`, which registers
the tool with `capability=""`. Strict CR-7 validation in
`nomorals/tools/registry.py` now raises `ValidationError: tool
'boom_tool': empty capability`. Fix (test-side): the boom tool now
declares `capability="none"` with `annotations={"read_only": True}`
(the error message's own guidance for a genuinely public tool). The
failure-ledger behaviour under test does not depend on the capability
value. After: 13 passed.

## 6. `test_reasoning_g3` visible-degradation ×2

Baseline: `test_plan_error_names_failed_providers` and
`test_provider_failure_surfaces_to_chat_summary` failed alone. The
summary showed "no daily LLM budget configured
(budget_mode='required')" instead of naming `hf_serverless`/`groq`:
the router's H-15 budget gate blocks spendable dispatches until a
daily budget is set, so the failing providers were never tried. Fix
(test-side): `_failing_router()` now calls
`router.set_daily_budget(10.0)` so dispatch reaches the failing
providers — which is what the tests exercise. After: 12 passed.

## 7. `test_group_roster_diff` idempotence

Baseline: `TickTests::test_ensure_job_idempotent` failed alone on
`assertIs(first, second)`. Root cause: `ensure_job`
(`nomorals/scheduler/ensure.py`) returns `dict(job)` — a copy — on
the create path, and the stored job object on the unchanged path, so
identity can never hold across the two calls. The sibling
`tests/test_group_backup.py::test_ensure_group_backup_job_is_idempotent`
documents exactly this ("same job, two shapes, so compare the
identity fields"). Fix (test-side): compare `first["id"] ==
second["id"]` and `second["name"] == ROSTER_DIFF_JOB`. After: 50 passed.
No tree pollution: `git status` stayed clean through all cognition
test runs (no ghost-run JSON or other files written under the repo).

## 8. Pre-existing base failures in the blast radius (verified on pristine base)

Both verified failing in the `base-check` worktree at `5e584a9`
before any fix, and passing after:

- `test_caps_slice33.py::test_registry_totals_after_slice33` — the
  snapshot said 999 caps / 257 unlimited; the true values are **1001
  / 260 / 283**, fully accounted for: `NM_CHAT_JOB_MAX_ELAPSED_S`
  (slice 36, chat-jobs, default 0) and `NM_DOCUMENTS_READ_MAX_CHARS`
  (slice 45, documents, default 0) add 2 caps and 2 unlimited, and
  slice 44 flipped `NM_SKILL_MAX_DESCRIPTION` finite → 0 (align skill
  enforcement defaults), adding the third unlimited. Areas updated:
  documents 10 → 11, chat-jobs 0 → 1. The docstring records the
  re-pin.
- `test_config_mapping.py::test_template_keys_all_mapped` —
  `NM_MASTODON_TOKEN` is documented in
  `scripts/devon_ec2_env.template` but is deliberately **not** a config
  var: slice 30 removed it (its only code mention is a docstring
  example of the generic `env:NAME` credential reference), pinned by
  `test_caps_slice30.py::test_mastodon_token_not_in_env_map` and
  `test_config_env.py`. The template line was the stale leftover, so
  it was removed (with its preceding comment line restored for the
  following key — the template pairs comment-then-key).

## Test numbers

Core 18-file set (alphabetical and reverse orders):

| Run | Before (pristine base) | After |
|---|---|---|
| alone, per file | 35 failed total | 0 failed |
| combined alphabetical | 34 failed | **375 passed, 0 failed** |
| combined reverse | 35 failed | **375 passed, 0 failed** |

Touched-file run (12 files: the 10 fixed test files +
`test_caps_slice33.py` + `test_config_mapping.py`): **303 passed**.
Neighbour files re-run green: `test_cognition_trajectories`,
`test_cognition_surfaces_round`, `test_cognition_training_notice`,
`test_coremind_fastpath`, `test_d18p4_coremind_queue`,
`test_subagents_coremind_lifecycle`, `test_llm_reasoning_split`,
`test_reasoning_f2`, `test_config_env`.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s49/boot-home`):
**exit 0**. The line "Devon: ready" does **not** appear anywhere in
the output (doctor does not print it — not claimed). Doctor reports
"NoMorals Core 0.1.0 profile=workstation", database integrity ok,
disk ok. 8 ✗ rungs, all environmental provision-on-demand gaps on
this VM, none related to this slice: `php-web` (no PHP runtime),
`temurin-jdk`, `ghidra-headless`, `unblob`, `binwalk` (probe-only, no
binary channel), `tshark` (probe-only), `frida`, `gdb`. Full log:
`~/workspace/cap-sweep-scratch/s49/logs/doctor.log`.

## Leftovers (pre-existing on the base, not touched — out of scope)

- `tests/test_caps_slice30.py::test_registry_totals_after_slice30` —
  same stale-snapshot class as §8 (snapshot predates slices 31–49);
  fails identically on the pristine base.
- `tests/test_group_backup.py::TestGroupBackupHandleControl::test_restore_preview_then_yes_applies`
  — fails identically on the pristine base.
- `tests/test_db_lock_handoff.py::HolderErrorTests::test_statement_watchdog_interrupts_long_statement`
  — fails identically on the pristine base (45s slow-query watchdog
  path on this VM).

## Files changed

- `nomorals/core/config.py` — `_ENV_MAP`: `NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK` → `autonomy.max_project_steps_per_tick`.
- `nomorals/cognition/representation.py` — `import_json` docstring documents the `audit` return key.
- `scripts/devon_ec2_env.template` — stale `NM_MASTODON_TOKEN` line removed.
- `tests/test_cognition_sweep.py` — `sync=True` helpers, representation assertion, 2 contract-pin tests.
- `tests/test_cognition_failure_kb.py`, `tests/test_six_cognition.py` — `sync=True` record helpers.
- `tests/test_cognition_pass52.py` — boom tool declares `capability="none"` + `read_only=True`.
- `tests/test_agents_cognition_failures.py`, `tests/test_agents_coremind_failures.py`, `tests/test_agents_reasoning_failures.py` — fixture pins `NM_CORE_FAILURES_MAX_ENTRIES=200`; concurrent-saves expects merged 200.
- `tests/test_reasoning_g3.py` — failing router sets a daily budget.
- `tests/test_group_roster_diff.py` — identity-field comparison instead of `assertIs`.
- `tests/test_caps_slice33.py` — totals re-pin (1001/260/283), `direct:` exemption for the autonomy knob.
