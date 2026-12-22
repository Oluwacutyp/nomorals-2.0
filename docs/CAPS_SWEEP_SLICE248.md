# Caps sweep — slice 248: fix cluster G, the living-chat-p2 ×2

## What this slice did

Fixes cluster G from slice 242's triage — the last fixable
cluster of the 51 picklist-file failures, the 2 failures in
`tests/test_living_chat_p2.py` (TestCardHost ×1,
TestRenderForms ×1) — both green, the file fully green (33/33),
the 20-file picklist batch now 450:449/1/0 in after1 and
**450:450/0/0 in after2 and after3** (was 450:447/3/0 on the
base blob). The failset diff vs before is exactly the 2 fixed.
No CardStore flake fired in any of this slice's 3 after batches.

**Re-triage — slice 242's characterisation of the TestCardHost
half needs one correction.** Slice 242 recorded it as "the
async fire-and-forget `CardStore.save` race slice 239
documented". It is not the race. Both G failures reproduce
alone, plain AND isolated, 3/3 each — deterministic, not
timing — and share ONE root cause: discord stopped being a
supersede platform when its interaction path landed
(2026-12-07), but both tests still pin it as one. The race is
real, but it lives in a different test
(`test_failed_edit_falls_back_to_a_fresh_send`, cluster H) with
a different symptom (`back.message_id 'm1' != 'm2'`), and it
fired in none of this slice's batches.

- **G-form** (`TestRenderForms::test_update_form_matches_platform_limit_evidence`,
  `test_living_chat_p2.py:187` on base): `'edit' !=
  'supersede'` — the explicit `update_form("discord") ==
  "supersede"` pin. `update_form` derives from
  `platform_limits`, and discord's row now reads
  `supports_text_edit=True` (`platform_limits.py:194`):
  "Text edit is real too (edit_message verb: fetch + edit,
  view-carrying), so the reader's page-turns edit in place."
  The adapter implements it (`discord.py:773`
  `edit_message` — "Edit one of our own messages in place,
  carrying the keyboard"). The loop above the pin (which
  derives the expectation from the same limits table) passes;
  only the explicit discord pin is stale.
- **G-host** (`TestCardHost::test_supersede_platform_never_edits`,
  `test_living_chat_p2.py:322` on base): `Lists differ:
  [{'message_id': 'm1', …}] != []` — an edit landed where none
  was expected. Same cause, one layer down:
  `CardHost._deliver_now` (`living_cards.py:900`) takes the
  edit branch whenever `update_form(card.platform) == "edit"`,
  and for discord that is now `"edit"`, so the revise edits m1
  in place instead of superseding. Probe P3 proves the
  mechanism directly: publish + revise on discord gives
  sends=1, edits=1, revised m1.

Both are stale pins / a stale platform choice, all test-side —
the same family as slice 247's F1 (discord stopped being a
no-button platform when the same interaction path landed; it
stopped being a no-edit platform in the same landing).

No guard, cap, or policy line was weakened: the supersede/edit
law is platform-conditional and unchanged (edit iff the
platform supports text edit — the law the form test itself
derives from the limits table); the picklist floor is
untouched (`picklist.py:825` contradicting-artist floor is
deliberate owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain a behaviour decision
for the owner). No test deleted; no assertion weakened — the
form test pins the exact `update_form` value per platform, and
the host test drives the same supersede law on a platform the
law actually applies to (sms), asserting the identical shape
(no edits, 2 sends, record moves to m2).

Worktree `~/workspace/nomorals-2.0-gc-s248`, base `cc6bbee2`
(slice 247 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s248/tmp`.
All probes ran with isolated `HOME`/`NM_HOME`; plain runs used
the real home (leaks moved, not deleted — see Real-home note),
isolated runs used scratch `HOME`/`NM_HOME`.

## Triage — cluster G on pristine base

The batch on pristine base (the negative-control batch below)
is 450:447/3/0 with a failset of G ×2 + the digest flake —
i.e. this slice's base already contains slices 242–247, and
the 2 cluster-G tests are the only `test_living_chat_p2`
members of the 3.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| G1 | **living-chat-p2 form pin ×1** | `test_living_chat_p2.TestRenderForms::test_update_form_matches_platform_limit_evidence` | `AssertionError: 'edit' != 'supersede'` at `test_living_chat_p2.py:187` | `update_form("discord")` returns `"edit"` — discord's limits row reads `supports_text_edit=True` since the 2026-12-07 interaction path (`platform_limits.py:180-195`), and the adapter implements `edit_message` (`discord.py:773`). The test's `"supersede"` pin predates the landing | **YES — fixed (test pin)** |
| G2 | **living-chat-p2 supersede host ×1** | `test_living_chat_p2.TestCardHost::test_supersede_platform_never_edits` | `AssertionError: Lists differ: [{'message_id': 'm1', …}] != []` at `test_living_chat_p2.py:322` (`assertEqual(self.transport.edits, [])`) | `CardHost._deliver_now` (`living_cards.py:900`) edits in place on any platform whose `update_form` is `"edit"` — discord now qualifies, so the revise edits m1 instead of superseding. Same stale platform choice as G1, not the CardStore.save race | **YES — fixed (test platform)** |

### Why the fix is test-side, not production-side

- **Discord edit is real by design.** The limits row says so
  with evidence (edit_message verb, fetch + edit,
  view-carrying; the reader's page-turns edit in place), and
  the adapter implements `edit_message` (`discord.py:773`,
  carrying the keyboard, failing honestly on refusal). An
  in-place edit on discord IS the law under register #27's
  platform-conditional form — the host test's premise
  (discord = supersede) predates the interaction path.
- **SMS is the genuinely send-only platform.** Its limits row
  carries no `supports_text_edit` (defaults False), so
  `update_form("sms") == "supersede"` — and probe P2 proves
  the host drives the exact asserted shape there (sends=2,
  edits=[], revised m2, durable record m2). Driving the
  supersede law there exercises the same law on a platform it
  applies to, exactly as slice 247 re-pointed the
  ButtonHonesty tests at the genuinely no-button platform.
- **Deliberately NOT done:** no change to `platform_limits`'
  discord row, no change to `update_form` / `CARD_UPDATE_FORMS`,
  no change to `CardHost._deliver_now` or the edit-vs-supersede
  decision, no change to `CardStore.save` or its
  fire-and-forget write (the cluster-H race is a different
  test's problem), no picklist-floor change, no change to the
  failure ledger or the dead-link guard, no test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_g.py` P1 (update_form vs limits, all 9 platforms) | telegram / telegram-bot / telegram-personal / whatsapp / discord → `edit`; sms / web / local / webhook → `supersede` — the table is the evidence |
| `probe_g.py` P2 (CardHost on sms) | publish + revise: `sends=2 edits=[] revised.message_id=m2 revision=2 back.message_id=m2` — exactly the supersede-law shape the host test asserts |
| `probe_g.py` P3 (CardHost on discord, contrast) | publish + revise: `sends=1 edits=1 revised.message_id=m1 revision=2` — the edit branch, deterministically, is the host test's failure mechanism |
| `discord.py:773` (code evidence) | `edit_message` implemented: fetch + edit, view-carrying, "the reader's page-turns and the funnel's edit paths land here" |
| alone reproductions (plain) | both fail alone plain 3/3 with the batch symptom |
| alone reproductions (isolated) | both fail alone isolated 3/3 with the batch symptom — ledger-independent, deterministic, not a race |

## Fix

One file (`tests/test_living_chat_p2.py`, 20 insertions /
6 deletions). No production file touched. No limit, cap, or
behaviour changed. No test deleted.

- **Discord pin re-pointed supersede → edit (test pin).**
  `update_form("discord")` now asserts `"edit"`, with a
  comment citing the 2026-12-07 interaction path, the limits
  row (`platform_limits.py:180-195`) and the adapter's
  `edit_message` (`discord.py:773`). The loop above it (which
  derives each platform's expected form from the limits table)
  is unchanged and still passes.
- **Supersede host test re-pointed discord → sms (test
  platform).** The test now drives an `_SmsChat`
  (`platform="sms"`, `key="sms:42"`) with
  `_card(platform="sms", chat_key="sms:42")`, with a comment
  naming sms as the platform with no text-edit seam and
  discord's edit seam as the reason for the move. The
  assertions are unchanged: no edits, 2 sends, record moves to
  m2. The now-unused `_DiscordChat` helper is replaced by
  `_SmsChat` (no other use in the file).

Not done: no production change, no `platform_limits` change,
no `update_form` / `CardHost` change, no `CardStore.save`
change, no picklist-floor change, no change to the failure
ledger or the dead-link guard.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 2 fixed tests pass alone in all 3 after-runs in both modes
(12/12; `runs/alone_g_host_after_plain_r1..3_*` /
`runs/alone_g_form_after_plain_r1..3_*` /
`runs/alone_g_host_after_iso_r1..3_*` /
`runs/alone_g_form_after_iso_r1..3_*`). Before, each failed
alone plain and isolated 3/3 with the batch symptom.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 2 | 0 / 2 | **2 / 2, 2 / 2, 2 / 2** | **2 / 2, 2 / 2, 2 / 2** |
| full file (33 tests) | 31 / 33 (2 fail) | 31 / 33 (2 fail, negctrl file run was plain; isolated alone runs prove the same 2) | **33 / 33 (exit 0)** plain | **33 / 33 (exit 0)** isolated |

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_living_chat_p2.py`), the base blob
restored over the worktree copy via
`git show cc6bbee2:tests/test_living_chat_p2.py` (no stash),
and the file re-run — **both fail again with the identical
failset** (`runs/alone_p2_negctrl.*`, 33:31/2) **and identical
failure texts** (modulo tmp paths). The full picklist batch was
also re-run on the base blob — **450:447/3/0, both G tests fail
again** (`runs/picklist_before.*`). The fixed file was then
restored from the scratch copy; `diff` of the restored file vs
its saved copy empty and `git diff --stat` back to exactly the
fix (1 file, 20 insertions / 6 deletions). The pin and the
platform choice are what flip the tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_living_chat_p2.py` (33 tests, none added/removed) | 31 / 33 plain (2 fail) | **33 / 33 (exit 0)** plain and isolated |

### Picklist-exercising files in full (20 files)

| | before (negctrl batch) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 447 / 3 / 0 | **449 / 1 / 0** | **450 / 0 / 0** | **450 / 0 / 0** |
| failure-set diff vs before | — | exactly the 2 fixed | exactly the 2 fixed + the flake clearing | exactly the 2 fixed + the flake clearing |

The after1 failset is G ×2 fixed, digest flake only. After2
and after3 are fully green — the 20-file batch has no
remaining failures at all once the digest flake's hour passes
(see below). No CardStore flake fired in any of the 3 after
batches (contrast slices 242/244/247, where it fired once in
an after2 each).

**The digest time-of-day flake (not one of the 51).**
`tests.test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
fails in the before batch and in after1, and passes in after2
and after3 — and passes alone at 06:16 UTC
(`runs/alone_digest_alone_now.*`, exit 0). It is the
pre-existing flake slices 244–247 documented: the test pins
`now` to noon today while the tick requires ≥5 posts in the
last 6h before `now` (`groups.py:1786-1788`, `window_s = 6 *
3600`); the posts are timestamped at the real clock. The
before batch started 05:53 UTC and after1 05:59 UTC, so the
digest test ran before 06:00 UTC in both; after2 (06:05 UTC)
and after3 (06:11 UTC) started after the hour, so it passes.
It is in the before failset too, so the before→after diff is
unaffected. No file in this slice touches it.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs). Note: the before run here used the fixed tree, which
is equivalent to base for this set — the touched file is not in
the commerce list and no production code changed.

### Social organ tests (49 files, slice-165 definition)

| | slice 247 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 247's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 247's isolated after set |

Plain run: ~16m36s (996.478 s), single attempt, completed
cleanly. Isolated run: ~18m59s (1138.591 s), single attempt,
completed cleanly. No test flips in either direction —
expected: the touched file is not in the social 49 and no
production code changed. The 2 failures are the same G ×2
`cryptography`-missing pair:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

Plain + isolated ~6m07s combined, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_living_chat_p2.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix re-points a test
pin and a test platform and adds comments — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (run together
with `test_stale_numbers.py`: 9/9, exit 0).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s248/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s248/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s248/tmp`.

- Exit code: **0**, single attempt, ~3m43s (223.410 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–247. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s248/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s248/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 607,
slice 247 left it at 605) grew by the suite's own recordings
from the required plain runs (synthetic `*.test` URLs from the
picklist batch, the YouTube fixture URL, archive.org, Boomplay
entries), left in place.

## Census

No regen was required: the fix adds only comment lines and
replaces code lines 1:1, so the counts are unchanged —
`tests/test_stale_numbers.py` **7/7** after (it was 7/7 at base
too). Direct measurement confirms: total lines **2,264,239**,
test functions **53,335**, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,370, `nomorals/` files 3,280 — all
identical to slice 247's documented numbers. README.md and
`docs/SUITE_RUNTIME.md` were not re-pinned (nothing moved).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- **The whole 51 is now fixed — closing tally.** Slice 242's
  triage clusters, and the slice that fixed each:
  - A ×15 deadthings store-dir drift — **slice 242**
  - A2 ×1 deadthings fake-signature drift — **slice 242**
  - B ×11 shared-ledger `_silent()` pin — **slice 243**
  - C ×9 download-scenarios delivery stall — **slice 244**
  - D ×5 preview-never-deliverable — **slice 245**
  - E ×4 styled-header pins — **slice 246**
  - F ×4 surface-laws — **slice 247**
  - G ×2 living-chat-p2 — **slice 248 (this slice)**
  - Total: 16 + 11 + 9 + 5 + 4 + 4 + 2 = **51/51**. The
    20-file picklist batch is fully green (450:450/0/0 in
    after2 and after3, modulo the time-of-day digest flake,
    which is not one of the 51). The picklist floor's ambiguous
    shapes (bare-title reposts, covers by a different artist)
    remain a behaviour decision for the owner — untouched by
    this slice or any slice in the 242–248 run.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — fired in slices 239/242/244/247, but in **none** of this
  slice's 3 after batches. Still unfixed: a synchronous-flush
  or retrying assertion in that test would be the fix, not a
  production change that alters live card behaviour; not this
  slice's scope.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope — this slice confirms
  it clears after 06:00 UTC (after2/after3 fully green).
- **The demonstrator header pin** (from slice 247's
  leftovers):
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only): cluster E styled-header drift, same
  family as slices 245/246's pins, but NOT one of the batch's
  cluster-E failures — the demonstrator file is not among the 20
  picklist files. Left deliberately; fixing it belongs with
  cluster E (or its own slice), not silently folded into this
  one.
- **Observed in earlier slices, not this slice's scope**
  (carried from slice 247): the delivery-celebration
  lambda-arity DEBUG line (`_celebrate_delivery` lambda missing
  `media_ref`) and the `play_download_jobs` schema drift
  (`no column named requester` / `no such table`). Neither was
  re-observed here; recorded for a later slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_living_chat_p2.py` — discord `update_form` pin
  supersede → edit + comment; supersede host test re-pointed
  discord → sms (`_DiscordChat` replaced by `_SmsChat`) +
  comment (20 insertions / 6 deletions).
- `docs/CAPS_SWEEP_SLICE248.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s248/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (picklist negctrl-before + after ×3 + p2 negctrl +
  p2 after plain/iso + targets alone before plain/iso ×3 +
  targets alone after plain/iso ×3 + digest alone now +
  commerce before/after + stale/clock after + social plain +
  isolated + neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files),
  `ruff/` (base + after outputs), `doctor.log`,
  `iso_home_*` / `iso_nmhome_*` (isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_living_chat_p2.py`
  (negative-control restore source),
  `probe_g.py` (pristine-base probes P1–P3),
  `tmp/` (pytest TMPDIR).
