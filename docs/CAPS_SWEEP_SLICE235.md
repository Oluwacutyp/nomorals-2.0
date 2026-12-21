# Caps sweep — slice 235: re-pin the commerce ensure_job pin to the created-vs-unchanged contract

## What this slice did

Fixes commerce cluster E from slice 231's triage — the
`ensure_job` stale pin, the next fixable commerce item after
slices 232–234 closed clusters B, A/G, and D. The test asserted
`first == second` on two `ensure_price_history_job` calls, but
`ensure_job`'s documented contract returns a status dict, never
the stored job: the first call is `created`, the second
`unchanged`, same id — so the equality can never hold. The fix
is test-only, at the pin: both exact dicts are re-pinned to the
current contract at the same strength, plus a `first != second`
discriminator. No production code is touched. No other queue
item touched.

Worktree `~/workspace/nomorals-2.0-gc-s235`, base `5eb09006`
(slice 234 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s235/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

Target: `tests/test_gapfix_camel.py::test_ensure_job_idempotent`
— reproduced alone on base:

```
    def test_ensure_job_idempotent():
        sched = _FakeScheduler()
        first = ensure_price_history_job(sched)
        second = ensure_price_history_job(sched)
>       assert first == second
E       AssertionError: assert {'already_sch...d': True, ...} == {'already_sch...': False, ...}
E         Omitting 3 identical items, use -vv to show
E         Differing items:
E         {'already_scheduled': False} != {'already_scheduled': True}
E         {'scheduled': True} != {'scheduled': False}
E         {'status': 'created'} != {'status': 'unchanged'}
```

The mechanism, traced from the code read on base and proved by
probe `probe_ensure.py` (worktree `nomorals.__file__` asserted):

- `ensure_price_history_job`
  (`nomorals/commerce/price_history.py:1377-1395`) returns
  `ensure_job(...)`'s return directly.
- `ensure_job` (`nomorals/scheduler/ensure.py:197` docstring)
  specifies `status` as `created | updated | unchanged` and
  notes (slices 59/66) that it returns a status *dict*, not the
  stored job — callers must compare by `id`/`status`, never by
  `is` (and, by the same token, never by whole-dict equality
  across calls).
- The test's `_FakeScheduler`
  (`tests/test_gapfix_camel.py:475-489`) is a duck-typed
  scheduler (`list_jobs` / `add` / `remove`, no native
  `ensure_job`), so the duck path in `ensure_job` runs. Its
  `add` returns `{"name", "spec", "id": "job-0"}`; the create
  branch stamps `status="created", already_scheduled=False,
  scheduled=True` onto a copy, and the unchanged branch stamps
  `status="unchanged", already_scheduled=True, scheduled=False`
  onto a copy of the stored row.

Probe output on base:

```
FIRST : {'name': 'price history tick', 'spec': '0 7 * * *',
         'id': 'job-0', 'status': 'created',
         'already_scheduled': False, 'scheduled': True}
SECOND: {'name': 'price history tick', 'spec': '0 7 * * *',
         'id': 'job-0', 'status': 'unchanged',
         'already_scheduled': True, 'scheduled': False}
first == second: False
same id: True
rows: 1
```

**One correction to the triage's shorthand:** slice 231's table
abbreviated the two dicts to their three differing keys
(`{'scheduled': True, 'already_scheduled': False, 'status':
'created'}` vs the `unchanged` form). The real dicts carry six
keys — `name`/`spec`/`id` plus those three — and, unlike the
slices 218/221 registrars, this producer builds **no 5-key
registrar dict** (`name/scheduled/already_scheduled/status/
job_id`): it returns `ensure_job`'s duck-path dict directly,
so the re-pin shape is the full 6-key dict, not the 5-key
shape. The triage classification itself (stale pin, `first ==
second` impossible under the contract) is correct; only the
abbreviated dict shape needed correcting, and the probe proves
the shape re-pinned here. The probe also confirms the third
(stale-spec) leg of the test: after mutating the stored spec
to `"0 8 * * *"`, the next call returns `status: "updated"`,
`changed: ["spec"]`, same id `job-0`, one row, spec restored
to `"0 7 * * *"` — that leg already passed on base and is
unchanged.

Same-pattern check: `grep "first == second"` over
`tests/test_gapfix_camel.py` finds only line 538 (the target).
The only other `first`/`second` equality in the file (lines
347-348, `first.sha256 == second.sha256` and `first.rung ==
second.rung == "matplotlib"`) compares chart renders, not
ensure dicts — unrelated, and passing. No sibling stale
`first == second` pin exists in this file, so nothing is left
unfixed there.

## Fix

Test-only, one test, `tests/test_gapfix_camel.py`
(`test_ensure_job_idempotent`, 22 insertions / 1 deletion):

- First-call pin: the full 6-key created dict —
  `{"name": "price history tick", "spec": "0 7 * * *",
  "id": "job-0", "status": "created",
  "already_scheduled": False, "scheduled": True}`.
- Second-call pin: the full 6-key unchanged dict —
  `{"name": "price history tick", "spec": "0 7 * * *",
  "id": "job-0", "status": "unchanged",
  "already_scheduled": True, "scheduled": False}` — same id.
- `assert first["id"] == second["id"]` and `assert first !=
  second` — the discriminator: the old equality assertion
  fails against the new pin's world, so the re-pin is not
  vacuous. The existing one-row / spec / stale-spec legs are
  unchanged.
- A comment on the test records the contract source
  (`nomorals/scheduler/ensure.py:197`,
  created|updated|unchanged) and why the shape is 6-key here
  (duck-path dict returned directly, no 5-key registrar dict)
  so the next reader knows the keys are deliberate.

No assertion loosened: the old single equality is replaced by
two exact whole-dict pins plus the id and inequality pins —
strictly stronger than before. No production file touched.

## Before / after

### Target test (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_ensure_job_idempotent` | **0 / 1** (`assert first == second`, created vs unchanged) | **1 / 1** | **1 / 1** | **1 / 1** |

(Three after-runs, all 1/1.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show 5eb09006:tests/test_gapfix_camel.py` (no stash),
the target re-run — **it fails again with the identical
symptom** (`assert first == second`, the same three differing
keys: `already_scheduled`, `scheduled`, `status`). The fixed
file was then restored from the scratch copy; `git diff --stat`
back to exactly the fix (1 file, 22 insertions / 1 deletion).
The re-pin is what flips the test.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_camel.py` (38 tests) | 36 / 2 | **37 / 1** |

The 1 remaining is the triage leftover in this file
(`test_chart_deterministic`, matplotlib env gap — cluster C,
no installs).

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 292 / 6 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **exactly `test_ensure_job_idempotent`, fail → pass; no other flip** |

The before run reproduces slice 234's after-set exactly
(298:292/6/0, failset identical). 293 = 292 + 1 flipped; 5 =
6 − 1. The 5 remaining failures are the triage leftovers,
unchanged: camel ×1, matplotlib ×1, pass91 ×3 (pandas ×2,
health-loop drift ×1).

### Social organ tests (49 files, slice-165 definition)

| | slice 234 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 234's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 234's isolated after set |

Plain run: ~18m, single attempt, completed cleanly.
Isolated run: ~19m28s, single attempt, completed cleanly.
No test flips in either direction — expected: this slice touches
no production code and no social-set file.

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

### Adjacent find, re-recorded

`tests/test_play_delivery_contract.py` alone: **19 collected,
13 passed / 6 failed / 0** — the same 6 failures slices 233–234
recorded, failset identical to slice 234's (verified by a real
diff of the failset-extractor output against slice 234's
`play_delivery_after.xml`, 6 lines each). 2 of the 6 are the
same cluster-A stale plain-header pin
(`test_namesake_skipped_real_match_sent`,
`test_template_filename_replaced_by_real_identity`); the
other 4 are unrelated. Untouched, left for a later slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the
worktree, `/home/hatch/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_camel.py` | clean | **clean** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pin changes dict
assertions only — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-pinned. Its state: **2/2 at base and
after** (slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s235/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s235/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s235/tmp`.

- Exit code: **0**, single attempt, ~230 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–234. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s235/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain runs.
The plain pytest runs leaked 6 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s235/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +11 non-blank,
non-comment lines (the two dict pins plus the id/inequality
pins; the comment lines do not count), so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `2,264,069`,
docs still said `2,264,058`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,058 → **2,264,069** (+11), test
functions 53,333, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,367, `nomorals/` files 3,280 — all
unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice235`, same date
2026-12-21) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1 (chart-deterministic
  env gap — matplotlib missing, no installs), matplotlib ×1
  (env gap), pass91 ×3 (pandas ×2 env gap, health-loop
  verifier drift ×1). Cluster E is now closed. The largest
  remaining fixable item is the health-loop drift, at ×1.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Adjacent, outside both organs:
  `tests/test_play_delivery_contract.py` fails **6 of 19 alone**
  (re-run this slice; failset identical to slice 234's). 2 of
  the 6 are the same cluster-A stale plain-header pin, the
  other 4 are unrelated.
- No sibling `first == second` pin was left unfixed: the grep
  over `tests/test_gapfix_camel.py` finds only the target line;
  the file's other `first`/`second` equality compares chart
  renders, not ensure dicts.

## Files changed

- `tests/test_gapfix_camel.py` — the ensure_job pins
  re-pinned to the full 6-key created/unchanged dicts, same id,
  plus the `first != second` discriminator (22 insertions /
  1 deletion).
- `README.md` — census re-pin, 3 spots (2,264,069 lines;
  53,333 test functions; branch slice235).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice235).
- `docs/CAPS_SWEEP_SLICE235.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s235/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after + target before/after
  ×3 + negctrl + file before/after (camel) + stale
  before/after-regen + ratchet + social plain + isolated +
  neighbours plain + isolated + play-delivery-contract
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_neighbours_after_iso/` +
  `iso_nmhome_n9_neighbours_after_iso/`
  (neighbours isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_gapfix_camel.py` (negative-control
  restore source), `probe_ensure.py` / `probe_ensure.txt`
  (ensure return-shape probe), `regen_after.txt` (live census
  numbers), `tmp/` (pytest TMPDIR).
