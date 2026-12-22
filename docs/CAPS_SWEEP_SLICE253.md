# Caps sweep — slice 253: fix the two delivery-path warnings from slice 247

## What this slice did

Fixes the two delivery-path warnings slice 247 observed and left for a
later slice — both real production defects, both in
`nomorals/agents/partner/runtime_media.py`, both fixed in production
(no test-side workaround, no log-level lowering, no exception
swallowing, no guard/cap/policy touched):

1. **The celebration lambda arity slip.** Every delivery logged
   `expression fire(celebration) failed: …lambda() missing 1
   required positional argument: 'media_ref'` and no celebration
   ever fired. `_celebrate_delivery` passed `fire()` a two-argument
   lambda; `fire()` calls `send(ref)` with one MediaRef. One-line
   fix to a single-argument lambda; the celebration GIF now lands
   on every delivery (the flow sends 2 files, not 1).
2. **The download-ledger write race.** The `play_download_jobs`
   CREATE / ALTER / INSERT / UPDATE all rode fire-and-forget
   submits that the DB's 4 write agents claim in any order — the
   `_play_dl_db` docstring's "the actor applies it in FIFO order"
   was false — so on a fresh store the INSERT could land before the
   CREATE (`no such table: play_download_jobs`) or before the ALTER
   (`no column named requester`) and the row was lost; the DDL is
   submitted once per runtime, so a lost ALTER never retried and
   every later INSERT failed the same way. All five writes to the
   table now ride one hash chain (`chain_table=
   "play_download_jobs"`, the DB's own ordering mechanism), so they
   apply in submit order; the row lands with its requester on
   every fresh store.

Worktree `~/workspace/nomorals-2.0-gc-s253`, base `9010ae39`
(slice 252 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s253/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note).

## Triage — both warnings on pristine base

The probe (`probe_253.py flow`, the real `_control_play` drive
slice 247's PresentationFlow probe used — telegram, job finishes
delivered, log capture on the expression and storage loggers,
`db.drain()` + ledger inspection after) reproduces both warnings
on the pristine base:

| # | Warning | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|
| W1 | DEBUG `expression fire(celebration) failed: RuntimeMediaMixin._celebrate_delivery.<locals>.<lambda>() missing 1 required positional argument: 'media_ref'` | 3/3 probe runs; the flow sends exactly 1 file (the .mp3) — no celebration media ever lands | `_celebrate_delivery` (`runtime_media.py:4144` at base) passes `send=lambda _moment_chat, media_ref: …`; `ExpressionService.fire` (`social/chat/expression.py:2466-2471`) declares `send: Callable[[Any], Any]` — one MediaRef — and `_fire` calls `result = send(ref)` (`expression.py:2636`), so the lambda dies with the missing-`media_ref` TypeError on every delivery. The sibling caller in `runtime_expression.py:362-365` passes the correct shape, `send=lambda ref: …` | **YES — fixed (production, one line)** |
| W2 | WARNING `fire-and-forget write failed (stmt): INSERT OR REPLACE INTO play_download_jobs … — no such table: play_download_jobs` / `… table play_download_jobs has no column named requester` | 1/3 probe runs (run 2: DELETE + ALTER + INSERT all three failed with `no such table`; the table then existed WITHOUT the `requester` column and the row was lost) | `_play_dl_db` submits the CREATE, then reads `table_info` synchronously, then submits the ALTER, and `_play_dl_record_start` submits the INSERT — all fire-and-forget. `_WriteSpace` (`storage/db.py:2252`) is explicitly NOT a FIFO queue ("no FIFO ordering, no single-thread funnel … the arranging sub-agents claim any unclaimed write"), there are 4 agents (`_WRITE_AGENT_COUNT = 4`, `db.py:2249`), and applying order is write-lock acquisition order, not submit order — so the CREATE can apply last. The `_play_dl_db` docstring's "the actor applies it in FIFO order, so a record write submitted after it lands after it" is false. A lost ALTER never retries (DDL submitted once per runtime via `_play_dl_table_submitted`), so the column stays missing and every later INSERT fails the same way. The failure is logged by the agents (`db.py:3162`, `submit_errors`) and counted, never raised — which is why the delivery still completes | **YES — fixed (production, hash chain)** |

Neither warning is benign-by-design: the celebration is an owner
expression law (2026-11-05 — "a delivery is a moment that earns
one") whose send was dead on arrival, and the ledger row is the
restart-honesty record whose loss is exactly what the harvester
exists to report. The in-memory registry being unaffected is why
nothing failed loudly — not a reason to leave either one.

### Why the fix is production-side, not test-side

- **W1 is a wrong-arity call in production.** The `fire()`
  contract is one argument; the lambda took two. No test or rig
  is involved — the probe drives the real delivery path.
- **W2 is a missing ordering guarantee in production.** The
  writes are all fire-and-forget by design (a synchronous write
  would burn the full write-lock timeout on the reply path) and
  stay fire-and-forget; what was missing is the ordering the DDL
  comment already assumed. The DB ships the mechanism for exactly
  this — `submit(..., chain_table=...)` ("the ordering lives in
  the space, not in the caller waiting for the apply") — used in
  production by `db_agent.py:957`. Chaining the five
  `play_download_jobs` writes is the designed fix, not a new
  mechanism.
- **Deliberately NOT done:** no log-level change, no exception
  swallowing, no synchronous DDL (the once-per-boot blocking risk
  the async DDL was introduced to avoid stays avoided), no change
  to the picklist floor (`picklist.py:825` contradicting-artist
  floor untouched; bare-title-repost / cover-by-different-artist
  shapes remain an owner behaviour decision), no change to the
  expression organ, the card design, `_control_play` /
  `_play_download_bg`, or the failure ledger.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_253.py flow` ×3 (isolated) | JOB `{'ok': True, 'delivered': True, 'sent': True, …}`; FILES 1 (.mp3 only); EDITS 4; CELEB_WARNING 3/3 (the lambda TypeError, verbatim); DB_WARNING 1/3 (run 2: DELETE + ALTER + INSERT all `no such table`; TABLE_COLS after drain without `requester`; ROWS query raises `no such column: requester`; SUBMIT_ERRORS 3); FAILURES `[]` |
| `probe_253.py flow` ×5 after the fix (isolated, fresh homes) | JOB identical; FILES 2 — the .mp3 plus the celebration GIF (`…/expression_media/gif_*.gif`, empty caption); EDITS 4; CELEB_WARNING 0/5; DB_WARNING 0/5; TABLE_COLS with `requester`; ROWS `[{…'status': 'done', 'requester': ''}]`; SUBMIT_ERRORS none |
| Celebration file identity (after) | Second file is `…/workspace/data/social/expression_media/gif_3505cee05a2e6757.gif` — the expression organ's own media, sent through the gateway fallback. The celebration genuinely fires, not just silently not-failing |
| Alone reproductions (base blob, negctrl) | Both new tests fail on the base blob (see Before / after); the probe on the base blob re-emits both warnings (celebration 3/3, DB 1/3, FILES back to 1) |

## Fix

Two files (`nomorals/agents/partner/runtime_media.py`, 67 insertions
/ 21 deletions; `tests/test_surface_laws.py`, 103 insertions /
0 deletions). No guard, cap, or policy line weakened. No test
deleted.

- **W1 — celebration lambda arity (production, one line).**
  `runtime_media.py:4151`: `send=lambda _moment_chat, media_ref:
  self._expression_send(shim, media_ref)` →
  `send=lambda media_ref: self._expression_send(shim, media_ref)`,
  with a comment citing the `fire()` contract and the sibling
  caller. The shim (chat/platform/chat_id) is unchanged — it was
  never the problem; only the arity was.
- **W2 — chained ledger writes (production).** New
  `RuntimeMediaMixin._play_dl_write(db, sql, params)` static
  helper (`runtime_media.py:4226`): on a real `Database` it calls
  `submit(sql, params, chain_table="play_download_jobs")`; on a
  DB-like with a plain `submit` it hands off unchained; on an
  execute-only store (the `_SqliteDb` rig in
  `test_downloads_pass53`, which has no `submit` at all) it calls
  `db.execute` synchronously, where order is trivially submit
  order. All five writes to the table go through it: the CREATE
  and ALTER in `_play_dl_db`, the INSERT and the prune-DELETE in
  `_play_dl_record_start`, the `done` UPDATE in
  `_play_dl_record_finish`, and the `lost-reported` UPDATE in the
  harvester. Chaining the `done` UPDATE also closes a latent
  second manifestation of the same race: an overtaking UPDATE
  would touch zero rows and leave the job `"running"` forever, to
  be misreported as lost after a restart. The `_play_dl_db`
  docstring's false FIFO claim is corrected to describe the
  chain. The harvester's pre-existing fallback for a harvest that
  runs before the ALTER lands (read the old column list) is kept
  as-is — still valid defence for a read that races the chain's
  drain.
- **Regression tests (2 new, in `PresentationFlowTests`).**
  `test_delivery_fires_celebration_expression` drives the real
  flow and asserts exactly one non-mp3 file lands (an
  `expression_media` `.gif`, empty caption) and no
  `expression fire(celebration) failed` record is logged.
  `test_download_ledger_row_persists_with_requester` records six
  fresh-store jobs with `requester="424242"`, finishes each,
  drains, and asserts the row lands with `status='done'` and
  `requester='424242'` on every store, with no
  `fire-and-forget write failed … play_download_jobs` record —
  six fresh stores so the old race has nowhere to hide.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 2 | 0 / 2 (plain negctrl; isolated negctrl not run — both defects are home-independent: the lambda arity is unconditional and the race fires on any fresh store) | **2 / 2, 2 / 2, 2 / 2** | **2 / 2, 2 / 2, 2 / 2** |
| full file (39 tests) | 37 / 37 on the base file (see below) | — | **39 / 39 (exit 0)** plain | **39 / 39 (exit 0)** isolated |

Negative control: the fixed files were saved to scratch
(`negctrl_fixed_runtime_media.py`,
`negctrl_fixed_test_surface_laws.py`), the base blob of
`runtime_media.py` restored via `git show
9010ae39:nomorals/agents/partner/runtime_media.py` (no stash),
and both new tests re-run — **both fail** (`runs/alone_tgt_negctrl_plain.*`):
the celebration test with `0 != 1` (only the .mp3 lands) and
the ledger test with `0 != 1 : []` (row lost), the captured log
carrying all three fire-and-forget warnings (DELETE + ALTER +
INSERT, `no such table`). The same probe on the base blob
re-emits both warnings (celebration 3/3, DB 1/3, FILES 1;
`runs/probe_negctrl.txt`). The fixed files were then restored
from the scratch copies; `diff` of each restored file vs its
saved copy empty and `git diff --stat` back to exactly the fix
(2 files, 170 insertions / 21 deletions).

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_surface_laws.py` (37 tests at base, 39 after) | 37 / 37 plain (exit 0, base blob of both files) | **39 / 39 (exit 0)** plain and isolated |
| `nomorals/agents/partner/runtime_media.py` (production) | warnings reproduced by probe (see Triage) | **no warnings in 5/5 probe runs; celebration GIF lands; row persists** (see Triage) |

### Picklist-exercising files in full (20 files)

| | before | after run 1 | after run 2 | after run 3 | after isolated |
|---|---|---|---|---|---|
| collected | 451 | 453 | 453 | 453 | 453 |
| passed / failed / skipped | 451 / 0 / 0 | **453 / 0 / 0** | **453 / 0 / 0** | **453 / 0 / 0** | **453 / 0 / 0** |
| failure-set diff vs before | — | empty (0 failures both sides; +2 collected are the new tests) | empty | empty | empty |

The digest time-of-day flake did not fire in any run: these
batches ran after 06:00 UTC, and slice 252's frozen-clock fix
holds. No CardStore flake fired in any after run.

**Runtime-restart incident (reported, not hidden):** the first
after-chain attempt was killed by a runtime restart during
picklist after2 (~95% through, no xml — kept as
`runs/picklist_after2_attempt1_partial.txt`); after1 had already
completed cleanly in that attempt (453:453/0/0, kept as
`runs/picklist_after1_attempt1.*`). Per the slice guard the
whole set was re-run from scratch once — after1/2/3 plain +
isolated + commerce after, all completed cleanly (the numbers
above are the re-run's). No partial run is presented as
complete.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (identical apart from the failset header path) |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 252 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 252's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 252's isolated after set |

The 2 failures are the same G ×2 `cryptography`-missing pair:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
No installs — do not install `cryptography`.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **248 / 1 / 1** | **248 / 1 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

**Flake investigated, not silently accepted:** the 1 failure is
`test_fix17_weaknesses.py::test_8_archiveorg_film_search_live`
in both runs — the live archive.org search returned `[]`
(no exception, so no skip) inside the full batch. It is not a
regression from this slice: the file is untouched, the test is a
live external dependency, and it passed in slice 252's batch
runs (250:249/0/1 both modes). Re-run alone it **passes plain
and isolated** (`runs/alone_arch_alone_plain.*`,
`runs/alone_arch_alone_iso.*`, exit 0 both) — a batch-only live
flake (archive.org returning empty under batch load), left
as-is.

## Ruff on the touched files

Base blobs vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`; concise format, line numbers normalised
out, finding sets diffed):

| file | base | after |
|---|---|---|
| `nomorals/agents/partner/runtime_media.py` | 28 findings (pre-existing: SIM103, F401 ×2, I001, E702, …) | **28 findings — identical set, no new finding** |
| `tests/test_surface_laws.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix changes a lambda's
arity, adds a chain-table argument to existing submits, and
adds comments/tests; the one `time.time()` in the diff is a
pre-existing line shown as context. `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (run together with `test_stale_numbers.py`: 9/9,
exit 0 after the census re-pin).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s253/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s253/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s253/tmp`.

- Exit code: **0**, single attempt, ~3m56s (235.644 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–252. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s253/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,704 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s253/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`) grows by
the suite's own recordings from the required plain runs
(synthetic `*.test` URLs from the picklist batch, the YouTube
fixture URL, archive.org, Boomplay entries), left in place.

## Census

Regen was required: the fix adds 2 test functions and the
production change moves the line counts, so test functions moved
53,336 → **53,338** and total lines moved 2,264,298 →
**2,264,421** (`nomorals/` 1,472,370 → **1,472,398**). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`tests/test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,421**, test functions
**53,338**, test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,398, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The cluster-G living-chat-p2 pair and the digest flake did
  not fail in any run this slice** (picklist before 451:451/0/0
  plus after1/2/3 + isolated, all 453:453/0/0). The digest flake
  is time-of-day dependent and these batches ran after 06:00 UTC,
  with slice 252's frozen-clock fix in the tree. The picklist
  floor's ambiguous shapes (bare-title reposts, covers by a
  different artist) remain a behaviour decision for the owner —
  untouched by this slice.
- **The demonstrator header pin**
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only): cluster E styled-header drift, same
  family as slices 245/246's pins, but NOT one of the batch's
  cluster-E failures — the demonstrator file is not among the 20
  picklist files. Left deliberately; fixing it belongs with
  cluster E (or its own slice), not silently folded into this
  one.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — did not fire in any run this slice (after1/2/3 + isolated
  all green). The one-off async-save race slices 239/242/247
  saw is still unaddressed; a synchronous-flush or retrying
  assertion in that test would be the fix; not this slice's
  scope.
- **The archive.org live flake**
  (`test_fix17_weaknesses.py::test_8_archiveorg_film_search_live`):
  fails in the full neighbours batch (live search returns `[]`
  under batch load) and passes alone in both modes. A live-test
  tolerance (skip on empty results, as it already skips on
  exception) would be the fix; not this slice's scope.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `nomorals/agents/partner/runtime_media.py` — celebration
  lambda arity fixed (one line + comment); new
  `_play_dl_write` chained-write helper; CREATE/ALTER/INSERT/
  DELETE/`done`-UPDATE/`lost-reported`-UPDATE all routed through
  it; `_play_dl_db` docstring's false FIFO claim corrected
  (67 insertions / 21 deletions).
- `tests/test_surface_laws.py` — 2 regression tests in
  `PresentationFlowTests`: celebration fires, ledger row persists
  with requester (103 insertions / 0 deletions).
- `README.md` — census re-pin (test functions 53,336 → 53,338;
  total lines 2,264,298 → 2,264,421; `nomorals/` lines 1,472,370
  → 1,472,398; measured branch slice252 → slice253), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE253.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s253/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (surface-laws before + after plain/iso + targets alone
  before-negctrl + targets alone after plain r1..3 + iso r1..3 +
  surf negctrl + probe negctrl + picklist before + after ×3 +
  after iso + attempt1 partials + commerce before/after +
  stale/clock after + social plain + isolated + neighbours plain
  + isolated + archive.org alone plain/iso + census regen
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`,
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_added.txt` + `realhome_removed.txt` +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_runtime_media.py` /
  `negctrl_fixed_test_surface_laws.py`
  (negative-control restore sources),
  `probe_253.py` / `probe_negctrl.txt` (pristine-base probes),
  `tmp/` (pytest TMPDIR, emptied at the end). The isolated-home
  dirs (`iso_home_*`, `iso_nmhome_*`, `iso_probe_*`,
  `doctor_home/`, `nm_home_doctor/`) were deleted at the end of
  the slice per the hygiene rule; only the logs listed above
  were kept.
