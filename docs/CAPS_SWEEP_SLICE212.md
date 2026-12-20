# Caps sweep — slice 212: freeze the clock in the presentation ticket-render flake test

## What this slice did

Closes the one timing flake slice 206 recorded:
`tests/test_presentation_phase3b.py::RunsTests::test_show_frames_the_ticket_or_says_so_plainly`
— the `/runs <n>` show-vs-helper comparison. The test is fixed at the
cause (the board capture and both renders read one frozen instant),
the line-for-line comparison stands at full strength, and no
production code is touched. No other queue item touched; the 9
pre-existing social-organ failures + 1 error are untouched (failure
set identical before/after, see below).

Worktree `~/workspace/nomorals-2.0-gc-s212`, base `dbfe96ba`
(slice 211 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s212/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The failure (at base, reproduced)

Alone at base, 10 runs (`runs/alone_base_*.txt`): **1 failed /
9 passed** (slice 206 saw 2/8 alone). A captured failing run
(`runs/alone_base_FAIL_3.txt`):

```
E   AssertionError: '  liveness — recorded_at: 2026-12-16 11:56; age_s: 340961.3' not found in "🗞️ **Ticket #1**\n\n🎫 1. incident: CircuitOpen in tools/boom_tool\n…\n  liveness — recorded_at: 2026-12-16 11:56; age_s: 340961.4\n…"
tests/test_presentation_phase3b.py:403: AssertionError
```

## Diagnosis (with the captured diff, not the label)

The test compares two renders of the same ticket:

1. `rows = rt._runs_board()["rows"]` — the board build bakes
   `age_s` into `rows[0]["ticket"]` at instant t0.
2. `shown = _text(rt._control_runs(str(ordinal)))` — rebuilds the
   board fresh at t1 and renders the ticket from it.
3. `raw = render_ticket(rows[0])` — re-renders the t0-baked row.
4. `_assert_lines_verbatim` requires every non-empty line of `raw`
   to appear in `shown`.

`age_s` is `round(now - stamp, 1)` (`_age`, `run_ticket.py:286-293`,
`now = time.time()` taken fresh per `ticket_for` call,
`run_ticket.py:1320`). Whenever a 0.1 s rounding boundary falls
between t0 and t1, the `liveness` line's `age_s` flips by 0.1
(340961.3 vs 340961.4 in the captured failure) and the verbatim
check fails. The probe (`probe_row.py`) confirms the shape on this
box: the board carries 29 rows, `rows[0]` is a healing incident
ticket (`incident: CircuitOpen in tools/boom_tool`,
`liveness = {'recorded_at': 1797422189.5922365, 'age_s': 341021.2}`),
and the two renders agree except when the boundary falls between
them.

Deterministic proof of the mechanism (`probe_skew.py`, no waiting
on the stochastic boundary — the recorded stamp drives the frozen
instants, `A = recorded_at + 1000.04`, `B = A + 0.2`):

- **skew** — first board build frozen at A, `_control_runs`
  rebuild frozen at B: raw `age_s: 1000.0`, shown `age_s: 1000.2`,
  verbatim check **fails** — the live failure, forced.
- **same** — one frozen instant for both builds: byte-identical.

Classification (slice-186 way): **(a) the test pins a wrong /
incomplete expectation** — two renders of live data at two
different instants cannot be line-identical. Production is the
right side: a ticket detail *should* show live ages, and the
show-vs-helper parity the test guards is real. The fix is
therefore in the test, and it is not a loosening: the assertion
stays line-for-line, the comparison is just made on one frozen
instant.

Why not a production seam: threading a `now` through `board_rows`
→ `ticket_for` would make each *single* render internally
consistent, but the shown render and the raw render are two
separate board builds — each would still capture its own `now`
and differ. Only a frozen clock makes the two sides read the same
instant (the same reasoning as slice 201, whose seam rejection
is recorded in `docs/CAPS_SWEEP_SLICE201.md`).

One difference from slice 201, and the reason the freeze here is
wider: in slice 201 both compared renders were fresh (tap and
typed each rebuild the board), so freezing the two renders was
enough. Here the raw render re-renders a row baked by an *earlier*
board build (`rows` is captured before the renders), so freezing
only the two renders would leave the raw row on the real clock
while the shown render reads `MIDDAY_TS` — the ages would differ
by months, not 0.1 s. The freeze must cover the board capture
too. Verified by probe: under `MIDDAY_TS` the board still carries
29 rows (same as the real clock), the ticket path is taken, and
the frozen `age_s` is `0.0` on both sides (`max(0.0, ...)` clamps
the Oct-14 instant against the Dec-16 record — consistently).

## Fix

`tests/test_presentation_phase3b.py` only (28 insertions /
11 deletions, +3 non-blank non-comment lines — see Census):

```python
from unittest import mock
from tests.frozen_clock import MIDDAY_TS

def test_show_frames_the_ticket_or_says_so_plainly(self):
    rt, _db, _tmp = _rt(self)
    # …comment: the liveness line's age_s is round(now, 1), so the
    # board build behind the shown render and the board build
    # behind the raw render read the clock at different instants…
    with mock.patch("time.time", return_value=MIDDAY_TS):
        rows = rt._runs_board()["rows"]
        if not rows:
            shown = _text(rt._control_runs("1"))
            self.assertIn("isn't on the board", shown)
            self.assertNotIn("_Powered by peacethefirst_", shown)
            return
        ordinal = rows[0]["ordinal"]
        shown = _text(rt._control_runs(str(ordinal)))
        from nomorals.agents.ticket_board import render_ticket

        raw = render_ticket(rows[0])
    _assert_card(self, shown, f"Ticket #{ordinal}")
    _assert_lines_verbatim(self, raw, shown)
```

`mock.patch("time.time", ...)` freezes the clock for the board
capture and both renders (the `time` module object is shared, so
`ticket_for`'s reads see it); `time.monotonic()` is untouched, so
timeouts/deadlines still work. `MIDDAY_TS` is a constant, not a
clock read. No sleep, no retry, no assertion weakened. The freeze
covers only the compared renders; the `_rt(self)` setup before it
stays on the real clock.

## Determinism proof (on the fixed test)

- **Forced clock skew** (`probe_fixed.py`): a globally ADVANCING
  clock (+0.37 s per `time.time()` call) installed around the
  whole test, 5 iterations — **5/5 PASS**. The outer skew reaches
  setup but cannot reach the comparison: the test's own freeze
  pins the board capture and both renders. The same probe
  verifies the ticket path is still taken under the freeze
  (29 frozen rows, ordinal 1, verbatim OK) — the test does not
  pass trivially through the empty-board branch.
- **Target alone, after:** 20 runs (`runs/alone_after_*.txt`) —
  **20/20 pass, 0 failed** (before: 1/10 failed).

## Before / after

### Target test alone

| | before | after |
|---|---|---|
| alone runs | **1 failed / 9 passed** (10 runs) | **0 failed / 20 passed** (20 runs) |
| forced-skew rig | skew probe fails on unfixed code (deterministic) | **5/5 pass** under advancing outer clock |

### Own test file — `tests/test_presentation_phase3b.py` (38 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 36 / 1 / 1 | **36 / 1 / 1 — identical** |

The 1 failure is the pre-existing S4 leftover
(`DraftsTests::test_list_frames_the_batch_verbatim`, stale drafts
header pin — explicitly out of scope for this slice, not touched);
the flake did not fire in either full-file run, consistent with a
~10–25% stochastic rate.

### Social organ tests (49 files, slice-165 definition)

| | slice 211 after (isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1024 / 12 / 1 (+1 error) | **1027 / 9 / 1 (+1 error)** | **1027 / 9 / 1 (+1 error)** |
| failure set | 12 + 1 error | **identical to slice 211's after set** (`SOCIAL-PLAIN-FAILSET-IDENTICAL-TO-S211-AFTER`) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and to slice 211's isolated after set |

Plain run: 1071 s (~17m51s), single attempt, completed cleanly.
Isolated run: 1126 s (~18m46s), single attempt, completed cleanly.
No test flips in either direction; the failure set is exactly slice
211's 9 + 1 error in both runs.

The presentation ticket-render timing flake slice 206 recorded
did NOT fire in either run. Two clean full runs are evidence, not
proof — it fired in 2 of the last 6 full runs before this slice,
so a flake at this rate (~10–25% per single-test run, lower per
full run) can pass two full runs by chance. The proof is the
deterministic rig above (forced skew fails on unfixed code, 5/5
pass under an advancing clock on fixed code) plus 20/20 alone
after, not the two clean full runs alone.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same test (site_error) |

## Ruff on the touched file

Base blob vs after (`tests/test_presentation_phase3b.py`, base read
via `--stdin-filename` so the test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_presentation_phase3b.py` | clean | **clean** |

One iteration: the first version of the added `tests.frozen_clock`
import sat in its own block after a blank line and tripped **I001**
(import block unsorted — `tests` sorts after `nomorals` in the same
first-party section); fixed by merging it into the block, which is
what ruff's own suggestion prescribes. No finding touches any
changed line.

## Clock ratchet

No clock reads added or removed — `MIDDAY_TS` is a constant and
the `mock.patch("time.time", ...)` string adds no read (the
ratchet AST-counts `time.time()` *calls*), and this file has no
direct clock reads at all (it is not in the ratchet baseline) — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-run as a gate; the full social runs above are the regression
cover.

Note, recorded not fixed: `tests/test_no_direct_clock.py` fails
at this base on a *different* file —
`tests/test_games_economy_branch.py: 11 direct clock reads, above
baseline 9` — verified pre-existing (11 occurrences in the base
blob too, `git show HEAD:...` vs worktree identical; this slice
touches only `test_presentation_phase3b.py`). Out of scope here;
a later slice owns that drift.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s212/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s212/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s212/tmp`.

- Exit code: **0**, single attempt, ~222 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–211. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s212/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 7 test files into the real home — the usual failure
telemetry `~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 7 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s212/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars showed in
this slice's final diff.)

## Census

Regen was needed after all: no `.py` file and no test was added
or removed (test count 53,322, test files 2,561, unchanged), but
the fix adds 3 non-blank, non-comment lines (2 imports + the
`with` line), moving `total_lines` 2,263,625 → 2,263,628 — and
`tests/test_stale_numbers.py` failed after the fix until the
regen. Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: README
(3 spots) + `docs/SUITE_RUNTIME.md` updated to 2,263,628
non-blank lines, measured 2026-12-20 on
`feat/games-classes-improve-slice212`, in the same commit; no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The remaining social-organ failures, by slice 211's leftover
table (unchanged by this slice): **9 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 5 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Adjacent defects recorded by slice 211, not fixed here:

- `tests/test_gapfix_music_engine_v2.py::TestOneMessageDelivery::test_version_send_is_one_message_card`
  and `::test_text_card_never_blocks_audio` — stale fancy-glyph
  pin (the card renders in fancy glyphs, the pin asserts a
  plain-ASCII substring). Not in the social organ set.
- The Baileys burst-guard durable state: the default relative
  outbox `data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes, so rapid
  successive runs flake WhatsAppAdapter tests on the 5-in-60s
  guard. The test rig needs an isolated outbox or a guard reset
  in the fixture.

## Files changed

- `tests/test_presentation_phase3b.py` — the fix (frozen clock
  around the board capture and both compared renders +
  the `MIDDAY_TS` / `mock` imports).
- `README.md` + `docs/SUITE_RUNTIME.md` — census regen
  (total_lines 2,263,625 → 2,263,628, measured 2026-12-20 on
  slice212).
- `docs/CAPS_SWEEP_SLICE212.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s212/` —
  `probe_row.py` (mechanism dump) + `probe_skew.py` (deterministic
  skew/same rig) + `probe_fixed.py` (frozen-board check +
  advancing-clock rig), `run_alone.sh` / `run_social.sh`
  (repeat runners), `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `runs/` (`alone_base_*`
  1/10 fail + `alone_base_FAIL_3.txt`, `alone_after_*` 20/20 pass,
  `file_before/after` `.txt/.xml`, `social_after/after_iso` +
  `*_failset.txt`, `neighbours9_after/after_iso` `.txt/.xml`),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_iso/` + `iso_nmhome_n9_after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `tmp/` (pytest TMPDIR).
