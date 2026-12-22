# Caps sweep — slice 254: fix the archive.org live flake

## What this slice did

Fixes the batch-only live flake slice 253 observed and left for a
later slice — `tests/test_fix17_weaknesses.py::test_8_archiveorg_film_search_live`
failing inside the neighbours batch because the live archive.org
search returned `[]` (no exception, so no skip). The fix is
test-side only, in `tests/test_fix17_weaknesses.py` (38 insertions /
2 deletions): the test now skips — never passes, never fails —
**only** when the live service actually answered with a well-formed
empty result (HTTP 200, valid JSON, `docs: []`), and still fails on
every genuine failure shape (transport failure, HTTP error,
malformed body). No production code touched, no guard, cap, or
policy weakened, no test deleted, no test added.

Worktree `~/workspace/nomorals-2.0-gc-s254`, base `c7213a4d`
(slice 253 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — the skip-shape probe proves it both ways: it sees the helper
on the fixed tree and its absence on the base blob).
`TMPDIR=~/workspace/cap-sweep-scratch/s254/tmp`. All probes ran
with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note).

## Triage — the flake on pristine base

### What the test asserts, and why its skip could never fire

The test asserts the live search returns real candidates for
`"Avatar"` (`assert results`, then title + url on each). Its
docstring promises "skip (not fail) when the network is
unavailable" — but the `try/except` around `search()` is dead
code:

- `FilmSource` (`nomorals/media/film_sources.py:134`) declares
  "Never raises": `_get` (`film_sources.py:161-208`) swallows
  **every** exception (transport failure → status 0, HTTP error
  → `http_<code>`) and returns `""`, and `ArchiveOrgFilmSource.search`
  (`film_sources.py:405-428`) returns `[]` on empty raw, on
  malformed JSON, and on genuinely zero docs alike. `search`
  never raises, so the except branch never runs and an empty
  result always hits the assert.
- The same class ships the evidence seam that tells the shapes
  apart (Pass #93): every fetch records `_last_status` (0 =
  transport failure before any response), `_last_error`, and
  `_last_body` on the instance. The test never looked at it.

### Reproduction on the pristine base

| Run | Result |
|---|---|
| Probe alone, isolated (`probe_254.py`) | 3 results, status 200, `_last_error ''`, body 33,009 bytes, 50 parsed docs, `numFound` 1401, QTime 895 ms; a raw second fetch of the same URL agrees (200, 50 docs) |
| Target alone plain | exit 0 |
| Target alone isolated | exit 0 |
| Neighbours before plain | 250 tests, **249/0/1** (boomplay skip) — flake did NOT fire |
| Neighbours before plain, 2nd run, with a concurrent 16-iteration load probe hammering the same search | 250 tests, **249/0/1** — flake did NOT fire; load probe **0/16 empties**, every iteration 200 with 50 docs (body length alternates 17,613 / 33,009 — two backends answering — both 50 docs) |

The flake did not fire in this window: the live service answered
non-empty in every run this slice (all alone runs, all 5 batch
runs, 16/16 load probes). The before-rate evidence is the two
prior slices: slice 227's first plain run 248/1/1 (archive.org
`[]`), retry 249/0/1, isolated 249/0/1; slice 253's neighbours
plain **and** isolated both 248/1/1 (archive.org `[]` in both).
That is 3 failures in 5 batch runs before this slice, 0 in 5
this slice — a genuinely intermittent batch-only live flake,
not a regression (the file is untouched since, the test passes
alone in both modes, and it passed in slice 252's batch runs).

### Why an empty result is a live-service artifact, not a real failure

For the query `"Avatar"` with `mediatype:(movies)`,
archive.org holds 1,401 matches (measured live in triage).
A well-formed 200 answer with `docs: []` for that query cannot
be a true catalogue miss — it is the transient empty answer
the service gives under batch/concurrent load (its search
backend answering empty rather than erroring). The other two
`[]` shapes are real failures and must stay failures: a
transport failure (nothing answered), an HTTP error (the
service refused, e.g. 429/503), and a malformed body (the
service answered garbage). The fix distinguishes them with the
fetch evidence, which is exactly what the Pass #93 seam exists
for.

### Why the fix is test-side, not a production retry

- **Production already handles `[]` correctly.** The
  `search` contract is "`[]` on any failure", and production
  callers treat `[]` as "no candidates" and move to the next
  source in the film chain. Nothing in production fails when
  archive.org answers empty once.
- **A production retry would blur the registry seam.**
  Retrying on empty would add latency to every genuine miss
  in the production film chain and confuse the
  catalogue-miss vs dead-host distinction the fetch evidence
  exists to make.
- **The defect is in the test.** Its stated tolerance
  (skip when unavailable) was unreachable because the code
  path it guarded never raises. The fix makes the test's own
  promise real, scoped to exactly the transient shape.

## Fix

One file, `tests/test_fix17_weaknesses.py`. New module helper
`_archiveorg_answered_empty(src)` returns True **only** when
`_last_status == 200` and `_last_error` is empty and
`_last_body` parses as JSON whose `response.docs` is an empty
list. Status 0, any HTTP error, an unparseable body, or a body
whose docs are missing / not a list all return False. The test
keeps its source instance, and when `search` returns `[]` it
skips with the reason recorded ("archive.org answered empty
under load: HTTP 200, valid JSON, docs []") only if the helper
says the service answered empty; otherwise it falls through to
the unchanged asserts. A skip is never a pass: when the service
answers empty, the test proves nothing that run — it just
refuses to fail on a transient live answer.

Deliberately NOT done: no production retry, no change to
`film_sources.py` or the `_get` evidence seam, no change to
the picklist floor (`picklist.py:825` contradicting-artist
floor untouched; bare-title-repost / cover-by-different-artist
shapes remain an owner behaviour decision), no weakening of
any guard, cap, or policy.

### Skip-shape proof (stubbed `_get`, scratch pytest file)

`probe_skip_shape.py` stubs `ArchiveOrgFilmSource._get` with
canned answers that set the same fetch evidence the real
`_get` would set, then calls the real test function:

| Stubbed answer | After the fix | On the base blob |
|---|---|---|
| 200 + valid JSON + `docs: []` | **skips** (not pass, not fail) | **fails** (`AssertionError: archive.org film search must return real candidates`, `assert []`) |
| 200 + valid JSON + 1 doc | passes — the test still proves live search | passes |
| transport failure (status 0, `URLError`) | **fails** | fails |
| HTTP 429 rate-limit | **fails** | fails |
| HTTP 503 | **fails** | fails |
| 200 + unparseable body | **fails** | fails |

After: **7/7** (the 6 shape tests plus the real live test,
collected as a 7th item from the probe module, passing live).
Base: **1 failed / 6 passed** — exactly the empty-shape test
fails, everything else identical. The fix is what turns the
empty-live-answer shape from fail into skip, and nothing else
changes behaviour.

## Before / after

### Target test (alone, 3 runs each, plain and isolated)

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| `test_8_archiveorg_film_search_live` alone | 1 / 1 | 1 / 1 | **1 / 1, 1 / 1, 1 / 1** | **1 / 1, 1 / 1, 1 / 1** |

The skip did not fire in any alone run (the live service
answered non-empty every time).

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_fix17_weaknesses.py` (50 tests) | 49 / 0 / 1 plain (base blob) | **49 / 0 / 1** plain — identical (the fix adds no tests; the 1 skip is boomplay) |

Negative control: the fixed file was saved to scratch
(`negctrl_fixed_test_fix17_weaknesses.py`), the base blob
restored via `git show c7213a4d:tests/test_fix17_weaknesses.py`
(no stash), and the full file + the skip-shape probe + the
neighbours batch re-run on it — full file 50:49/0/1, probe
1 failed / 6 passed (the empty shape fails, see above), and
the neighbours batch 250:**249/0/1** with the archive.org
test **passing live in 0.92 s**. The batch negative control
did not reproduce the failure live: the service answered
non-empty in that control window too, honestly reported here
— the before-rate evidence (3 failures in 5 batch runs
across slices 227/253) is what establishes the flake, and the
deterministic probe control is what establishes the fix as
its cause. The fixed file was then restored from the scratch
copy; `diff` of the restored file vs its saved copy empty
and `git diff --stat` back to exactly the fix (1 file,
38 insertions / 2 deletions).

### Picklist-exercising files in full (20 files)

| | before | after run 1 | after run 2 | after run 3 | after isolated |
|---|---|---|---|---|---|
| collected | 453 | 453 | 453 | 453 | 453 |
| passed / failed / skipped | 453 / 0 / 0 | **453 / 0 / 0** | **453 / 0 / 0** | **453 / 0 / 0** | **453 / 0 / 0** |
| failure-set diff vs before | — | empty | empty | empty | empty |

Collected-count note: the task brief said 451, but the base
for this slice is slice 253's head, which carries its 2 new
tests — **453 on base**, confirmed. The touched file is not
in the picklist set, so the before run on the fixed tree is
the base result for this set by construction. The digest
time-of-day flake did not fire in any run.

**Runtime-restart incident (reported, not hidden):** the
picklist after-isolated first attempt was killed by a runtime
restart mid-run (19 progress dots, no xml — kept as
`runs/picklist_after_iso_attempt1_partial.txt`); after1/2/3
had already completed cleanly. Per the slice guard the killed
run was re-run from scratch once — 453:453/0/0, the number
reported above. No partial run is presented as complete.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (identical) |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 253 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 253's after set** (diff empty) | **identical to plain after** and to slice 253's isolated after set |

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

| | before plain | before plain 2 (concurrent load probe) | negctrl plain (base blob) | after plain | after isolated |
|---|---|---|---|---|---|
| collected | 250 | 250 | 250 | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | 249 / 0 / 1 | 249 / 0 / 1 | **249 / 0 / 1** | **249 / 0 / 1** |
| skip | `test_9_boomplay_search_live` | same | same | same (`http_403`) | same (`site_error`) |
| archive.org test | passed | passed | passed (0.92 s) | **passed — skip did not fire** | **passed — skip did not fire** |

The archive.org test passes in the batch in both after modes;
the new skip did not fire in any batch run this slice because
the live service answered non-empty every time. The skip is
proven by the stubbed probe above, not by a live empty answer
in this window — the flake is intermittent, and the before-rate
(3 failures in 5 batch runs across slices 227/253) is the
evidence it fires at all.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`; concise format, line numbers normalised
out, finding sets diffed):

| file | base | after |
|---|---|---|
| `tests/test_fix17_weaknesses.py` | 12 findings (pre-existing: E741 ×4, F401 ×1, I001 ×7) | **12 findings — identical set, no new finding** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix adds a helper that
reads fetch evidence and a skip branch; no `time` call in the
diff. `tests/test_no_direct_clock.py` needs no re-pin and was
not re-pinned. Its state: **2/2 at base and after** (run
together with `tests/test_stale_numbers.py`: 9/9, exit 0 after
the census re-pin; before the re-pin the stale-numbers test
failed exactly as designed, on the moved counts).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s254/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s254/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s254/tmp`.

- Exit code: **0**, single attempt, ~3m48s (228.417 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–253. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s254/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree. The probes assert `nomorals.__file__` is the
worktree copy, and the skip-shape probe proves the pytest runs
resolved the worktree copy both ways (helper present on the
fixed tree, absent on the base blob). No run resolved to the
wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,704 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s254/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`) grows by
the suite's own recordings from the required plain runs
(synthetic `*.test` URLs from the picklist batch, the YouTube
fixture URL, archive.org, Boomplay entries), left in place.

## Census

Regen was required: the fix adds no test functions but moves
the line counts, so test functions stayed **53,338** and total
lines moved 2,264,421 → **2,264,451** (`nomorals/` lines
unchanged at 1,472,398 — production untouched). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`tests/test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,451**, test functions
**53,338**, test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,398, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The flake's live trigger is still service-side.** The skip
  now covers exactly the transient empty-answer shape, proven
  by stub; a live empty answer did not occur in this slice's
  window, so the skip firing live is still unobserved in the
  wild. If it ever fires, the skip reason is recorded in the
  junitxml (`archive.org answered empty under load: HTTP 200,
  valid JSON, docs []`) — a future slice can count those.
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
- **The cluster-G living-chat-p2 pair and the digest flake did
  not fail in any run this slice** (picklist before 453:453/0/0
  plus after1/2/3 + isolated, all 453:453/0/0). The digest flake
  is time-of-day dependent and these batches ran after 06:00 UTC,
  with slice 252's frozen-clock fix in the tree. The picklist
  floor's ambiguous shapes (bare-title reposts, covers by a
  different artist) remain a behaviour decision for the owner —
  untouched by this slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_fix17_weaknesses.py` — new
  `_archiveorg_answered_empty` helper (skip only on HTTP 200 +
  valid JSON + empty docs) and the test reworked to skip on
  that shape only; the exception skip kept, asserts unchanged
  (38 insertions / 2 deletions).
- `README.md` — census re-pin (total lines 2,264,421 →
  2,264,451; measured branch slice253 → slice254), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE254.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s254/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (target alone before plain/iso + after plain ×3 +
  iso ×3 + full file before/after + clock before/after +
  stale after + neighbours before plain + before plain2 +
  negctrl + after plain + after iso + picklist before + after
  ×3 + after iso (+ killed attempt1 partial) + commerce
  before/after + social plain + isolated + probe alone +
  probe load concurrent + skip-shape after + skip-shape base
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base + after outputs), `doctor.log`,
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_added.txt` + `realhome_removed.txt` +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_fix17_weaknesses.py`
  (negative-control restore source),
  `probe_254.py` / `probe_load.py` / `probe_skip_shape.py`
  (triage, load, and skip-shape probes),
  `tmp/` (pytest TMPDIR, emptied at the end). The isolated-home
  dirs (`iso_home_*`, `iso_nmhome_*`, `doctor_home/`,
  `nm_home_doctor/`) were deleted at the end of the slice per
  the hygiene rule; only the logs listed above were kept.
