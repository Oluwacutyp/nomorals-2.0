# Caps sweep — slice 225: default NM_TEST_TMPDIR to tempfile.gettempdir() in the telegram-dm-loop rig

## What this slice did

Closes the one `NM_TEST_TMPDIR` error slice 206 triaged
(`tests/test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`).
The rig read the env var with no default
(`_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None`),
and the one site that joins a path onto it
(`os.path.join(_TEST_TMPDIR, "claims-blocker")`) raised
`TypeError` whenever the var was unset. The rig now defaults
to `tempfile.gettempdir()` when the var is unset — one line,
test-only, at cause. No production code touched, no test
deleted, no assertion loosened, no env var set anywhere as
the fix. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s225`, base `02a021b0`
(slice 224 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s225/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

`tests/test_telegram_dm_loop.py:49`:

```python
_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None
```

`NM_TEST_TMPDIR` is unset in this cell (verified empty in the
shell), so `_TEST_TMPDIR` is `None`. Nine of the ten uses in the
file pass it as `dir=` to `tempfile.TemporaryDirectory` /
`tempfile.mkdtemp`, where `None` is a legal default — those never
break. The one use that breaks is the `split_homes_broken_store`
fixture at `:254`, which builds the claims-store blocker path:

```python
blocker = os.path.join(_TEST_TMPDIR, "claims-blocker")
```

Reproduced alone on base, exact traceback:

```
tests/test_telegram_dm_loop.py:254:
>       blocker = os.path.join(_TEST_TMPDIR, "claims-blocker")
E   TypeError: expected str, bytes or os.PathLike object, not NoneType
<frozen posixpath>:76: TypeError
ERROR tests/test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral
```

The fixture's purpose is unchanged: a path under a REGULAR FILE
can never open, so the shared claims store is genuinely
unreachable and arbitration must fail to defer, never to
double-handle — and a deferral must resolve by observation in
the room. Only the directory the blocker file lands in changes:
with the var unset it is now the system tempdir (which honors
`TMPDIR`, so under the slice harness it lands in the scratch
tmp, never in the shared `/tmp`).

## Fix

Test-only, `tests/test_telegram_dm_loop.py` (1 insertion /
1 deletion):

```python
_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or tempfile.gettempdir()
```

`tempfile` was already imported (`:24`). One site fixed,
because one site breaks: the other nine uses in this file are
`dir=_TEST_TMPDIR` calls where `None` was already legal, and
they now receive the same defaulted directory instead — no
behaviour change for them beyond the directory choice. A
repo-wide grep shows the same `or None` pattern in many other
test files, but those are not part of this error (their uses
are `dir=`-only, or the var is set by their harness) — the
slice is not widened to other env-var defaults.

## Before / after

### Target test alone

| | before | after (3×) | negative control (base blob restored) |
|---|---|---|---|
| result | **ERROR** — `TypeError` at `:254` | **pass in all 3 runs** | **ERROR** — identical `TypeError` at `:254` |

Negative control: the fixed test file was copied to scratch,
the base blob restored over the worktree copy via
`git show 02a021b0:tests/test_telegram_dm_loop.py` (no stash),
the test re-run (errors again with the identical traceback),
then the fixed file restored from the scratch copy
(`diff -q` clean, `git diff` back to the one intended line).
The default is what flips the test.

### Touched file in full — `tests/test_telegram_dm_loop.py` (15 tests)

| | before (base) | after |
|---|---|---|
| collected | 15 | 15 |
| passed / failed / skipped / errors | 14 / 0 / 0 / **1** | **15 / 0 / 0 / 0** |

The 1 before-error that moves is the slice's test; no neighbour
in the file moves. (Slice 206's S5 in this file,
`test_group_command_answered_once_across_surfaces`, already
passes at this base — it was fixed by an intervening slice —
so the file's before state is 14/0/1-error, not 14/1/1-error.)

### Social organ tests (49 files, slice-165 definition)

| | slice 224 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1034 / 2 / 1 (+1 error) | **1035 / 2 / 1 (no error)** | **1035 / 2 / 1 (no error)** |
| failure set | 2 + 1 error | **before minus exactly the error** | **identical to plain after** |

Plain: 1082 s (~18m02s), single attempt. Isolated: 1272 s
(~21m12s), single attempt. No run was killed by a restart.

The failure-set diff against slice 224's plain and isolated
after-sets shows exactly the error gone and nothing else
(modulo the extractor's header line carrying the xml path):
the two G failures are byte-identical in both sets, and the
isolated after-set is identical to this slice's plain
after-set. Nothing flips in either direction.

Remaining failures in the set (2, no error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).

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
| skip | `test_9_boomplay_search_live` (http_403) | same test (`site_error` — same skip, transient reason) |

Plain: 252 s (~4m12s), single attempt — overlapped the
social plain run. Isolated: 227 s (~3m47s), single attempt —
overlapped the social isolated run.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_telegram_dm_loop.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix defaults a tempdir,
not a clock — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-pinned. Its state is exactly its base
state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice. (Verified after the fix: 1 failed, 1 passed.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s225/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s225/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s225/tmp`.

- Exit code: **0**, single attempt, ~304 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks);
  `NoMorals Core 0.1.0 profile=workstation`, database at the
  fresh home (`schema v0`, latest v96, 96 pending, read-only,
  0 tables, integrity ok), `disk: 53.4GB free`.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–224. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s225/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after all plain runs. The plain
pytest runs leaked 6 test files into the real home — the failure
telemetry `~/.nomorals/failures/museum.json` and five generated
voice intros `~/.nomorals/social/voice_intros/prof_*.wav` (same
shape as slices 218–224). Per the slice-57 lesson, all 6 were
moved (not deleted) to
`~/workspace/cap-sweep-scratch/s225/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as
it was. (No `claims.db-shm` / `claims.db-wal` sidecars appeared
in the file diff this time.)

## Census

No regen: the fix changes one line in place (1 insertion /
1 deletion), so no count moves — no `.py` file added or
removed, no test added or removed. `tests/test_stale_numbers.py`
**7/7** after the fix (run on the fixed file before the doc was
written; the doc is `.md` and moves no count).

## Leftovers

The `NM_TEST_TMPDIR` error is now closed. The remaining
social-organ failures: **2 failures, no error** (G ×2 — see the
social table above).

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 211's Baileys burst-guard shared durable state
  (`data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes;
  burst guard is 5 sends in a 60 s window).
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock reads vs
  baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).
- The same `or None` `NM_TEST_TMPDIR` pattern exists in many
  other test files repo-wide; none of them errors on it (their
  uses are `dir=`-only, where `None` is legal) — if one ever
  joins a path onto it the same way, the same one-line default
  is the fix.

## Files changed

- `tests/test_telegram_dm_loop.py` — `_TEST_TMPDIR` defaults to
  `tempfile.gettempdir()` when `NM_TEST_TMPDIR` is unset
  (1 insertion / 1 deletion).
- `docs/CAPS_SWEEP_SLICE225.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s225/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (target before / after
  ×3 / negctrl + file before/after + social plain + isolated +
  neighbours plain + isolated + stale after-fix + ratchet after
  `.txt/.xml`, `*_failset.txt` files),
  `test_telegram_dm_loop_fixed.py` (negative-control restore
  source), `ruff/` (base blob + base/after outputs),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files), `tmp/` (pytest TMPDIR).
