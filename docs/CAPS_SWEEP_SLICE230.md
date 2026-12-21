# Caps sweep — slice 230: re-pin the `/game` no-room failover test to the current game-list render

## What this slice did

Closes slice 213's adjacent defect:
`tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`.
The diagnosis (done on pristine base before any edit) refutes the
"production bug" reading: the failover DOES answer with the game
list, from the bot only, exactly once. The test pins a literal
substring no current render contains — the list header gained a
computed total ("games — 51 total, start one with /game
<name>:"), and the delivered reply rides the reader (the 7k-char
list paginates to a 4-page document, the same long-reply
treatment the /help test in the same file documents), so the
pinned text is HTML-escaped inside `<code>` tags. The test is
re-pinned at the same strength to the markers the current render
actually carries, plus a new negative-control test pinning the
raw list header. No production code is touched. No other queue
item touched.

Worktree `~/workspace/nomorals-2.0-gc-s230`, base `c9677bf8`
(slice 229 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s230/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The failure (at base, reproduced)

Target alone at base (`runs/target_before.xml`): **0 / 1**.

```
>       assert "games — start one with /game" in " ".join(bot_texts), \
            bot_texts
E       AssertionError: ['⏳ game…', '📖 <a href="tg://user?id=111222333">member</a> 𝔾𝔸𝕄𝔼
E         ...
E         ▸ next part of this document: read go 8d4f0507a7de n
E         📑 contents: read go 8d4f0507a7de c']
tests/test_gapfix192_double_reply.py:588: AssertionError
```

Full file at base: **19 passed / 1 failed** (20 tests) — this
test only.

## Diagnosis (traced on pristine base, probe `probe_game.py`)

The mechanism, step by step (probe, worktree `nomorals.__file__`
asserted):

1. **Intake is exactly as the test expects.** After both
   runtimes process `/game` ("g1"): bot sends 0, userbot sends
   0, bot deferral `pending_count() == 1`, userbot `== 0` —
   the userbot verdict is "down", the bot defers.
2. **The +4s sweep answers with the game list.** Bot sends 1
   (the probe's fast sweep posts no `⏳`; the slower pytest run
   additionally posts the `⏳ game…` working message — a
   progress indicator, not a second answer — before the same
   document), userbot sends 0. The single send IS the game
   list: page 1 of a 4-page reader document headed
   `games — 51 total, start one with <code>/game &lt;name&gt;</code>:`
   followed by the `— easy —` / `— medium —` groups
   (`/game wordchain`, `/game hangman`, …). The raw handler
   agrees: `_control_game("", TG_GROUP_KEY_BOT, kind="group")`
   returns an `ActionableMessage` (7,033 chars) whose first
   line is literally
   `games — 51 total, start one with /game <name>:`.
3. **The pinned substring exists nowhere in current production.**
   `engine.list_games()` (`nomorals/games/engine.py:5089`)
   heads the list `games — {total} total, start one with
   /game <name>:` — the `{total} total, ` insertion breaks the
   pinned substring, and the delivered reader render
   HTML-escapes `/game <name>` to
   `<code>/game &lt;name&gt;</code>`. Probe: the pin is False
   in the joined bot texts AND False in the raw list text.
4. **The +9s sweep adds nothing** (already asserted by the
   test, and true on base too — the failure is only the content
   assertion).

So the `read go …` document is not a wrong answer: it is the
game list, paginated as a reader document — the same deliberate
long-reply treatment the /help sibling test in this file
documents ("long buttoned/markup control replies now ride the
reader") and pins content inside of. The failover routes to
the right answer; the pin is stale on two counts (total header,
reader render).

Evidence for production being right:

1. **The total header is the current deliberate contract**,
   pinned by sibling suites: `tests/test_games_slice1.py:494`
   (`"51 total"` in `list_games()`),
   `tests/test_games_slice39.py:102` (same),
   `tests/test_deadthings_games.py:716`
   (`test_list_games_shows_pvp_raid_and_the_computed_total`).
2. **The reader delivery is deliberate for long control
   replies** — the /help test in this file passes by asserting
   `"what I do here"` inside the joined reader text, and its
   comment records the helpdouble reader introduction.
3. **No other /game pin contradicts it**: the live-room sibling
   (`test_bot_present_game_live_room_one_reply_bot_only`)
   asserts only count stability, never the old substring; the
   verdict-level sibling
   (`test_bot_present_game_no_room_userbot_down`) asserts
   "down"/"defer" and passes unchanged.
4. **History cannot arbitrate** (test and list header both
   arrive in the squashed `e6a9545e`), so the call rests on the
   surrounding code — and the surrounding code (the total
   pins, the reader treatment, the live-room test) supports
   the current render.

Classification (slice-186 way): **(b) the test pins a wrong /
superseded expectation** — production is the right side.
A production change to make the old pin pass (dropping the
total from the header, or exempting the game list from the
reader) would break the sibling total pins and the
long-reply treatment the /help test pins. The single-sender
rule is untouched: exactly one reply, bot only, userbot
silent — proven by the probe and by the test's own
assertions, which are all kept.

## Fix

Test-only, `tests/test_gapfix192_double_reply.py`
(44 insertions / 3 deletions):

- **`test_bot_present_game_no_room_one_reply_bot_only`**: the
  content assertion is re-aimed at the markers the current
  render actually carries, at the same strength — `"total,
  start one with"`, `"/game wordchain"`, and `"— easy —"` in
  the joined bot texts (all on page 1 of the document). Every
  other assertion is unchanged (userbot silent at intake and
  after both sweeps, bot silent at intake, deferral counts
  0/1, `len(bot_texts) >= 1`, +9s sweep adds nothing). The
  docstring records the re-pin and why.
- **New negative control**
  `test_bot_present_game_no_room_list_header_raw`: the list
  the failover serves, at the unit level — `_control_game("")`
  on the bot runtime returns the list headed, literally,
  `"games — 51 total, start one with /game <name>:"`, with
  `/game wordchain` and `/game mafia` rows. If production
  ever stopped serving a list (or dropped the total header),
  this fails — the re-pin is not vacuous. It adds no clock
  read, so the clock ratchet needs no re-pin.

No production file touched. No limit, cap, or behaviour
changed. No test deleted, no assertion loosened — the
re-pinned test asserts more (3 content markers) than the
original (1).

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_bot_present_game_no_room_one_reply_bot_only` | **0 / 1** (`'games — start one with /game' in …`, `:588`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new negative control `test_bot_present_game_no_room_list_header_raw` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

(Two tests per after-run; all three runs 2/2.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show c9677bf8:tests/test_gapfix192_double_reply.py` (no
stash), the original target re-run — **fails again with the
identical assertion** (`:588`, the same `read go …` document
text). The fixed file was then restored from the scratch copy;
`git diff --stat` back to exactly the fix (1 file, 44
insertions / 3 deletions). The re-pin is what flips the test.

### Exactly-one-reply proof

The probe on pristine base (before the fix, so the proof is
independent of the re-pin): after intake bot 0 sends / userbot
0 sends, bot deferral 1 / userbot 0; after the +4s sweep bot
1 send (the game-list document), userbot 0 sends; the
re-pinned test keeps the assertions that pin this shape
(userbot `== []` at intake, after +4s, and after +9s; bot
deferral 1 at intake; +9s sweep leaves the bot texts
unchanged). The `⏳ game…` line seen in the slower pytest run
is the command-progress working message
(`runtime.py:_begin_command_progress`, timer-posted, quoted
against the command), not a second answer — the same shape
the /help sibling tolerates with `len(bot_texts) >= 1`.

### Arbitration pins — `tests/test_arbitration_rule3_unknown_presence.py` (9 tests)

The arbitration/failover path is untouched (test-only change),
but the pins were run before → after anyway:

| | before | after |
|---|---|---|
| passed / failed | **9 / 0** | **9 / 0** |

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix192_double_reply.py` (20 → 21 tests, +1 negative control) | 19 / 1 | **21 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 229 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 229's after set** (`SOCIAL-PLAIN-FAILSET-IDENTICAL-TO-S229-AFTER`) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and to slice 229's isolated after set |

Plain run: 1,010 s (~16m50s), single attempt, completed cleanly.
Isolated run: 1,151 s (~19m11s), single attempt, completed cleanly.
No test flips in either direction — expected: this slice touches no
production code and no social-set file.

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

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix192_double_reply.py` | clean | **clean** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pin changes a content
assertion and the new control calls `_control_game` directly —
so `tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (slice 229
closed the drift; pinned total 1,496/469, live total 1,496/469).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s230/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s230/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s230/tmp`.

- Exit code: **0**, single attempt, ~231 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–229. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s230/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s230/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +36 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,326`,
docs still said `53,325`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,825 → **2,263,861** (+36), test
functions 53,325 → **53,326** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361, `nomorals/`
files 3,280 — all unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice230`, same date
2026-12-20) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).

## Leftovers

- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Slice 213's gapfix192 `/game` failover note is now closed by
  this slice.

## Files changed

- `tests/test_gapfix192_double_reply.py` — /game no-room test
  re-pinned to the current list render (total header + reader
  document markers) + new raw-list-header negative control
  (44 insertions / 3 deletions).
- `README.md` — census re-pin, 3 spots (2,263,861 lines;
  53,326 test functions; branch slice230).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice230).
- `docs/CAPS_SWEEP_SLICE230.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s230/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (target before/after
  ×3 + negctl + file before/after + rule3 before/after +
  stale before + ratchet before + social plain + isolated +
  neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log`, `iso_home_after_iso/` +
  `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_gapfix192_double_reply.py` (fixed-file
  copy for the negative-control restore),
  `probe_game.py` / `probe_game.log` (mechanism probe:
  deferral counts, the reader document IS the list, raw
  `_control_game` header, pin absent in both),
  `tmp/` (pytest TMPDIR).
