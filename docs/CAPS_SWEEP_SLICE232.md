# Caps sweep — slice 232: grant the commerce rigs the capabilities production passes

## What this slice did

Fixes cluster B from slice 231's triage — the registry capability
gate ×2, the next largest fixable commerce cluster after slice 231
fixed cluster A (music-card stale pins ×4). Both tests called
`ToolRegistry.call` with no capabilities, so the policy denied the
tools' `network` effect (`actor 'system' lacks 'network'`). The rigs
now call each tool with the scheduler's own grant —
`Scheduler(ctx).grant_for_tool(tool)` — exactly the way production
scheduled calls do (slice-208/223 shape). No production code touched,
no test deleted, no assertion loosened, no capability granted beyond
what each tool declares. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s232`, base `a73abeba`
(slice 231 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s232/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defects (verified on pristine base before fixing)

`ToolRegistry.call` defaults to `actor="system"` with no
capabilities (`nomorals/tools/registry.py:5282-5294`); with
`capabilities=None` the registry's default-grant mode `"context"`
looks for a grant on the context and the rigs' contexts carry none,
so the grant is `CapabilitySet.none()` and the policy denies the
effects. Production scheduled callers pass
`capabilities=self.grant_for_tool(tool)`
(`nomorals/agents/scheduler.py:5701`); `grant_for_tool`
(`scheduler.py:1603-1640`, minimal mode, the default) looks the
tool's declared capability up live in the registry and returns
exactly `CapabilitySet.of(cap)` — never `all()`. The policy was
doing its job on ungranted actors; this is not a production bug.

Probe (`probe_grant.py`, before the fix) confirmed the mechanism
and the exact grants, building a real `Scheduler` on each rig's
own context:

```
price_sources spec.capability = network
tool_grant_mode = minimal
grant_for_tool('price_sources') = CapabilitySet(patterns=frozenset({'network'}))
commerce spec.capability = network
grant_for_tool('commerce') = CapabilitySet(patterns=frozenset({'network'}))
```

Declared capabilities verified at their registrations:
`commerce` `capability="network"`
(`nomorals/tools/commerce.py:257`), `price_sources`
`capability="network"` (`nomorals/tools/finance.py`).
Both tests fail for exactly this reason — no stale pin, missing
seam, or live source underneath; the gate fires before either tool
closure ever runs (slice 231's triage note). The two tests live in
different files with separate call sites, so each file gets the
same helper shape; there is no shared rig helper to fix once.

Reproduced alone on base, both with the identical symptom:

- `test_gapfix_commerce::test_tool_tax_and_products`:
  `AssertionError: CapabilityDenied(code='policy.denied', message="actor 'system' lacks 'network'")`
- `test_pass91_price_sources_open::test_price_sources_tool_surface`:
  `AssertionError: CapabilityDenied(code='policy.denied', message="actor 'system' lacks 'network'")`

## Fix

Test-only, two files, 53 insertions / 3 deletions.

`tests/test_gapfix_commerce.py` (+30/−1):

- New helper `_call_with_scheduler_grant(registry, tool, tmp_path,
  **kwargs)`: calls `registry.call` with
  `capabilities=Scheduler(ctx).grant_for_tool(tool)` — the
  scheduler itself, on a minimal context pointing at the rig's own
  registry (`db=None`, settings with the rig's `tmp_path`,
  `tools=registry`), so the grant is production's minimal grant by
  construction, looked up live per tool. This rig had no context at
  all (bare `ToolRegistry()`), so the helper builds the minimal one
  the scheduler needs — the probe proved that shape constructs and
  grants exactly `{'network'}`. No capability is granted that the
  tool did not declare; the policy still gates the call (a tool
  needing more than its declared capability would still be denied).
- The one call site, `_tool_call`, goes through it; the tool call
  itself is otherwise unchanged (same registry, same home
  redirection, same assertions).

`tests/test_pass91_price_sources_open.py` (+26/−2):

- New helper `_call_with_scheduler_grant(ctx, registry, tool,
  **kwargs)` — the slice-208/223 shape verbatim, on the rig's own
  `_sched_ctx` context (which already carries `tools=registry`).
- The one call site, `test_price_sources_tool_surface`, goes
  through it; the `_ctx` binding becomes `ctx` so the context is
  passed to the helper. No other `registry.call` exists in the
  file — the helper is used by exactly this one test, so no other
  test's behaviour can change through it. The sibling test in the
  same file, `test_existing_health_job_covers_price_sources`,
  already runs through `Scheduler.run_now` (the production path
  with its own grant) and is untouched.

Not granted: `CapabilitySet.all()`, no policy disable, no
registry bypass.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_tool_tax_and_products` | **0 / 1** (`actor 'system' lacks 'network'`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_price_sources_tool_surface` | **0 / 1** (`actor 'system' lacks 'network'`) | **1 / 1** | **1 / 1** | **1 / 1** |

Negative control: both fixed files were copied to scratch, the
base blobs restored over the worktree copies via
`git show a73abeba:tests/test_gapfix_commerce.py` and
`git show a73abeba:tests/test_pass91_price_sources_open.py` (no
stash), the two targets re-run — **both fail again with the
identical policy-denied symptom** (5 occurrences of `actor
'system' lacks 'network'` in the log). The fixed files were then
restored from the scratch copies; `git diff --stat` back to
exactly the fix (2 files, 53 insertions / 3 deletions). The rig
change is what flips the two tests.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 292 | **292** |
| passed / failed / skipped | 281 / 11 / 0 (+0 errors) | **283 / 9 / 0 (+0 errors)** |
| failure-set diff | — | **exactly the 2 cluster-B tests, fail → pass; no other flip** |

The before run reproduces slice 231's after-set exactly
(292:281/11/0, failure set identical apart from the failset
header path) — the base is what slice 231 left. The 9 remaining
failures are the triage leftovers, unchanged: camel ×3, SSRF ×2,
matplotlib ×1, pass91 ×3 (pandas ×2, health-loop drift ×1).

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_commerce.py` (17 tests) | 16 / 1 | **17 / 0** |
| `tests/test_pass91_price_sources_open.py` (24 tests) | 20 / 4 | **21 / 3** |

The 3 remaining in the pass91 file are the triage leftovers
(health-loop verifier drift ×1, pandas env gap ×2) — untouched
by design, still failing exactly as at base.

### Social organ tests (49 files, slice-165 definition)

| | slice 231 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 231's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 231's isolated after set |

Plain run: ~17m31s, single attempt, completed cleanly.
Isolated run: first attempt killed by a runtime restart at ~13%
through (partial `social_after_iso_attempt1_partial.txt` kept);
the set was re-run whole from scratch once, per the guard —
~19m21s, completed cleanly. The numbers above are from that
complete re-run. No test flips in either direction — expected:
this slice touches no production code and no social-set file.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

## Ruff on the touched files

Base blobs vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_commerce.py` | clean | **clean** |
| `tests/test_pass91_price_sources_open.py` | 5 pre-existing findings (SIM117 ×2, UP017 ×2, I001 ×1) | **same 5, identical** (the I001 line shifts 653 → 675 past the added helper; nothing new) |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix passes a capability
grant, not a clock — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-pinned. Its state: **2/2 at base and
after** (slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s232/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s232/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s232/tmp`.

- Exit code: **0**, single attempt, ~229 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–231. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s232/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,702 files) and after all plain runs.
The plain pytest runs leaked 6 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s232/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +42 non-blank,
non-comment lines (the two helpers plus docstrings), so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `2,263,910`,
docs still said `2,263,868`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,868 → **2,263,910** (+42), test
functions 53,327, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,361, `nomorals/` files 3,280 — all
unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice232`, date 2026-12-21) in the
same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).

## Leftovers (reconciled from this slice's own runs)

Slice 231's leftover summary ("camel ×3, registry gate ×1,
SSRF ×2, matplotlib ×1, pass91 ×4") reconciles exactly with
this slice's commerce-before failset (11 failures, same
breakdown). After this slice the registry gate is closed, so
the remaining commerce-organ failures are **9 failures,
0 errors**:

| Cluster | Size | Tests |
|---|---|---|
| C — env gap, matplotlib missing (no installs) | 2 | `test_gapfix_camel::test_chart_deterministic`, `test_gapfix_music_engine.TestChartFonts::test_matplotlib_rung_registers_stocked_font` |
| C — env gap, pandas missing (no installs) | 2 | `test_pass91_price_sources_open::test_ohlcv_outcomes_record_per_attempt`, `test_stale_ohlcv_bars_are_recorded_stale` |
| D — PIL flat-series `ZeroDivisionError` production bug | 1 | `test_gapfix_camel::test_chart_true_start_date_not_watch_date` |
| E — ensure_job stale pin | 1 | `test_gapfix_camel::test_ensure_job_idempotent` |
| F — health-loop verifier drift | 1 | `test_pass91_price_sources_open::test_health_loop_probes_keyless_with_real_fetches_only` |
| G — SSRF loopback seam ×2 | 2 | `test_gapfix_music_engine.TestSharedProgressSink::test_music_bytes_already_flow_on_base`, `test_music_download_reports_through_shared_sink` |

The largest remaining fixable cluster is now the SSRF seam ×2
(a seam decision) — or the camel stale pin / PIL bug at ×1 each.
The remaining social-organ failures, unchanged by this slice:
**2 failures, 0 errors** — G ×2, `cryptography` missing in
this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
(No installs — do not install `cryptography`.)

Adjacent, outside both organs:
`tests/test_play_delivery_contract.py` fails **6 of 19 alone**
(re-run this slice; the failure set is identical to slice 231's
triage run — slice 231's doc prose said "4", which was a
miscount; the triage xml itself lists 6). 2 of the 6 are the
same cluster-A stale plain-header pin (`_LIFESTYLE_LINE`
expects `💥 Devon music engine 💥` where production renders
`💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`, plus script title/artist
pins: `test_namesake_skipped_real_match_sent`,
`test_template_filename_replaced_by_real_identity`) — the same
cluster A root cause in another file, left for a later slice;
the other 4 are unrelated (namesake picklist wording,
blocked-on-c-report `send_file` expectation, picklist-token
regex, e2e namesake chain).

## Files changed

- `tests/test_gapfix_commerce.py` — the new
  `_call_with_scheduler_grant` helper (Scheduler's own
  `grant_for_tool`, minimal mode, on a minimal context pointing
  at the rig's registry) and the one `_tool_call` call site
  routed through it (30 insertions / 1 deletion).
- `tests/test_pass91_price_sources_open.py` — the same helper
  (slice-208/223 shape, on the rig's own `_sched_ctx`) and the
  one `test_price_sources_tool_surface` call site routed through
  it (26 insertions / 2 deletions).
- `README.md` — census re-pin, 3 spots (2,263,910 lines;
  branch slice232, date 2026-12-21).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice232).
- `docs/CAPS_SWEEP_SLICE232.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s232/` —
  `probe_grant.py` / `probe_grant.txt` (grant-mechanism probe),
  `negctrl_fixed_test_gapfix_commerce.py` /
  `negctrl_fixed_test_pass91_price_sources_open.py`
  (negative-control restore sources), `failset.py` (junitxml
  extractor), `social_files.txt` (organ file list),
  `run_commerce.sh` / `run_social.sh` / `run_n9.sh` (repeat
  runners), `runs/` (base checks + commerce before/after +
  target before/after ×3 + negctrl + files before/after +
  stale before-regen / after-regen + social plain + isolated
  (incl. the runtime-restart-killed first isolated attempt,
  kept as `social_after_iso_attempt1_partial.txt`) +
  neighbours plain + isolated + play-delivery-contract
  `.txt/.xml`, `*_failset.txt` files), `ruff/` (base blobs +
  base/after outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` (social
  isolated homes) + `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (neighbours isolated
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `regen_after.txt` (live census numbers), `tmp/` (pytest
  TMPDIR).
