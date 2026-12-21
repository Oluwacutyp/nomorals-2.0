# Caps sweep — slice 224: re-pin the stale CAPTION constant to the true music card

## What this slice did

Closes the stale-`CAPTION` single slice 222 recorded in
`tests/test_gapfix_music_engine_v2.py` (`:30-38`). The file-level
`CAPTION` constant pinned the plain-ASCII header and fullwidth
title/artist, while the production render is the fancy-glyph card
(`render_music_text_card` → `design.header` / `design.name`:
double-struck header, script title/artist). The constant is now
re-pinned to the true card at the same strength — and, crucially,
the pin can now actually fail: the five existing consumers all
hand `CAPTION` to an adapter and assert it comes back unchanged,
so they pass by construction against ANY constant, stale or not.
A new anchor test asserts the constant equals a freshly rendered
card, so the pin discriminates the true render from the stale
one (negative control below). No production code is touched; no
assertion is loosened.

This file is NOT in the 49-file social organ set, so the social
counts do not move in this slice — the social verification below
is the unchanged-expectation check (1034 / 2 / 1 (+1 error)).

Worktree `~/workspace/nomorals-2.0-gc-s224`, base `c5122369`
(slice 223 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s224/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

The card's current render, probe-printed from the worktree code
(`nomorals/media/music_card.py:render_music_text_card` for
`"Midnight City"`, `"M83"`) — identical to slice 222's probe:

```
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
♪ ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎 ♫
🎤 ℳ83
(^～^;ゞ ♪
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
```

The glyph strings were verified character by character from the
probe print, never typed from memory: header `𝔻` U+1D53B,
`𝔼` U+1D53C, `𝕍` U+1D54D, `𝕆` U+1D546, `ℕ` U+2115,
`𝕄` U+1D544, `𝕌` U+1D54C, `𝕊` U+1D54A, `𝕀` U+1D540,
`ℂ` U+2102, `𝔾` U+1D53E; title `ℳ` U+2133, `ℊ` U+210A;
artist `ℳ83` (`ℳ` U+2133, digits plain ASCII). The edit itself
was applied by a script that derived the new constant lines
from the live render and asserted those codepoints before
writing. The stale constant differed on lines 2, 4 and 5 only —
the dividers and kaomoji were already identical.

Which tests consume `CAPTION`, and how (whole file read, every
use grepped):

- `TestTelegramAudioCaption::test_send_audio_carries_caption_and_no_thumbnail`
  (`:295`): `fields.get("caption") == CAPTION` — round-trip.
- `TestTelethonAudioNoThumb::test_send_file_carries_no_thumb_kwarg`
  (`:367`): `caption == CAPTION` — round-trip.
- `TestWhatsAppDressedAudio::test_dressed_audio_sends_as_document_with_caption`
  (`:400`): `cmd["caption"] == CAPTION` — round-trip.
- `TestWhatsAppDressedAudio::test_dressed_audio_with_buttons_keeps_caption_on_document`
  (`:445`): `media_cmd["caption"] == CAPTION` — round-trip.
- `TestWhatsAppDressedAudio::test_dressed_audio_queues_as_document`
  (`:468`): `pending[0]["caption"] == CAPTION` — round-trip.
- Two further uses only pass it in without asserting on it:
  `test_send_voice_takes_no_caption_field` and
  `test_plain_audio_stays_an_audio_message`.

Every asserting consumer compares the adapter's output against
the constant itself, so all five pass by construction with the
stale constant — confirmed: the file is 9/0 at base. Re-pinning
the constant alone would have changed nothing provable. The
strength gain in this slice comes entirely from the new anchor
test (see Fix).

## Fix

Test-only, `tests/test_gapfix_music_engine_v2.py`
(20 insertions / 4 deletions):

- `CAPTION` re-pinned (`:34-41`): header
  `"💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"`, title
  `"♪ ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎 ♫"`, artist `"🎤 ℳ83"` —
  the exact lines `render_music_text_card("Midnight City",
  "M83")` returns. The comment above it now records that the
  header is double-struck and the title/artist are names in
  script, and that the anchor test below is what can catch the
  constant going stale again.
- New anchor test `test_caption_is_the_rendered_music_card`
  (`:45-55`): `assert render_music_text_card("Midnight City",
  "M83") == CAPTION` — exact equality against a freshly
  rendered card. (Operand order is the render first: ruff
  SIM300 flags the constant-first form as a Yoda condition;
  the comparison is symmetric, so this is style only.)
- The two `TestOneMessageDelivery` pins are untouched (slice
  222's fix). The module docstring's prose quote of the owner's
  2026-11-30 correction ("headed 'Devon music engine 💥'") is
  untouched — historical prose, not a pin.

No assertion loosened: the five consumers still assert the same
round-trip equality against the same constant; the constant's
value grew to the current render, and the new test adds an
exact-equality anchor that did not exist before.

## Before / after

### Touched file in full — `tests/test_gapfix_music_engine_v2.py`

| | before (base) | after |
|---|---|---|
| passed / failed | 9 / 0 | **10 / 0** |

The file was 9/0 at base (the constant's tests pass by
construction) and is 10/0 after — the +1 is the new anchor
test. No neighbour in the file moves. (A final full-file run
on the exact committed content, after the ruff operand flip,
is also 10/0.)

### Target tests (the 5 `CAPTION` consumers + the anchor test)

| | alone (before) | alone (after, 3×) | negative control |
|---|---|---|---|
| result | **pass 5/5** (consumers only; no anchor test existed) | **pass 6/6 in all 3 runs** | **fail 1/6** — anchor only |

Negative control: the fixed file was kept and ONLY the
`CAPTION` block reverted to the stale base blob (via
`git show c5122369:tests/test_gapfix_music_engine_v2.py`,
never `git stash`); the anchor test fails against the stale
constant while all five round-trip consumers still pass —
which is exactly the point: without the anchor, the stale
constant is invisible. The control was run twice (once with
the full 6-test set, once anchor-alone on the final file
after the ruff operand flip); both fail only on the anchor
test. The fixed file was then restored and the diff
re-verified as exactly the fix (20 insertions / 4 deletions).
The pin now genuinely discriminates the true render from the
stale one: with the old constant the anchor fails, with the
new constant it passes, and the probe output above shows the
pinned values are what production actually renders.

Flake note (slice 211, not this slice): the first three
target-alone attempts failed on the WhatsApp consumers with
the Baileys burst guard (`5 sends in 60s` — durable shared
state in git-ignored
`data/chat/outbox/whatsapp_baileys_guard.json`). The guard
window is 60 s, not 5 s, so the 7 s gaps between those
attempts were far too short; re-running with 65 s gaps gave
6/6 in all 3 runs. The same guard held the buttons-test
follow-up in the first negative-control run (media arrived,
follow-up text did not); the repeat control run with a clear
window failed only on the anchor test. Nothing about the
guard was changed here.

### Social organ tests (49 files, slice-165 definition)

| | slice 223 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1034 / 2 / 1 (+1 error) | **1034 / 2 / 1 (+1 error)** | **1034 / 2 / 1 (+1 error)** |
| failure set | 2 + 1 error | **identical to slice 223's after-set** | **identical to plain after** |

Plain: 1254 s (~20m54s), single attempt. Isolated: 1199 s
(~19m59s) on the retry — the first isolated attempt was killed
by a runtime restart at ~48% (last txt write 00:26:52, no
junitxml, pytest process gone; per the guard it is not reported
as a run). Retried once from scratch with fresh isolated homes;
the retry completed cleanly and is the run reported above. Both
attempts are reported here honestly; no partial run is reported
as complete.

The failure-set diff against slice 223's plain and isolated
after-sets is empty — nothing moves in either direction, as
expected: the re-pinned file is not in the organ set, and its
tests already passed. The isolated after-set is also identical
to this slice's plain after-set.

Remaining failures in the set (2 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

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
| skip | `test_9_boomplay_search_live` (site_error) | same test (http_403 — same skip, transient reason) |

Plain: 240 s (~4m00s), single attempt — overlapped the
social plain run. Isolated: 222 s (~3m42s), single attempt —
overlapped the social isolated retry.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_music_engine_v2.py` | clean | **clean** |

First after-check flagged SIM300 (Yoda condition) on the new
anchor assert as first written (`CAPTION == render(...)`);
flipping the operands to `render(...) == CAPTION` cleared it
— comparison is symmetric, no semantics changed, and the
negative control was re-run on the final file.

## Clock ratchet

No clock reads added or removed — the re-pin asserts rendered
strings and the anchor test renders a card — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state is exactly its base state: it fails only
on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice. (Verified at base: 1 failed, 1 passed.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s224/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s224/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s224/tmp`.

- Exit code: **0**, single attempt, ~286 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–223. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s224/doctor.log`.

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
shape as slices 218–223). Per the slice-57 lesson, all 6 were
moved (not deleted) to
`~/workspace/cap-sweep-scratch/s224/realhome_leaked/`. Final diff
vs the before snapshot: only the two transient SQLite sidecars
(`~/.nomorals/shared/claims.db-shm` / `claims.db-wal`) — the
real home is otherwise exactly as it was.

## Census

Regen was required: the fix adds the anchor test (+1 test
function) and net +3 non-blank, non-comment lines, so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs`. Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,754 → **2,263,757** (+3), test functions 53,322 →
**53,323** (+1), lines in `nomorals/` 1,472,361 unchanged. Test
files 2,561, total files 5,868, `nomorals/` files 3,280 — all
unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice224`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after (7/7 at base too).

## Leftovers

The `CAPTION` constant is now closed. The remaining
social-organ failures: **2 failures + 1 error** (G ×2 and the
`NM_TEST_TMPDIR` error — see the social table above).

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 211's Baileys burst-guard shared durable state
  (`data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes;
  burst guard is 5 sends in a 60 s window — this slice's
  target runs tripped it twice when re-run inside the window).
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock reads vs
  baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).
- Slice 221's `TestJobEndToEnd` note is closed by slice 223
  (grant fix, main-side in slice 223's branch).

## Files changed

- `tests/test_gapfix_music_engine_v2.py` — the `CAPTION`
  constant re-pinned to the current render (double-struck
  header, script title/artist) plus the new
  `test_caption_is_the_rendered_music_card` anchor test
  (20 insertions / 4 deletions).
- `README.md` — census re-pin, 3 spots (2,263,757 lines,
  53,323 test functions; branch slice224).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice224).
- `docs/CAPS_SWEEP_SLICE224.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s224/` —
  `probe_render.py` (render probe with per-line codepoints),
  `apply_fix.py` (codepoint-derived edit),
  `make_negctrl.py` (stale-constant negative-control builder),
  `test_gapfix_music_engine_v2_base.py` /
  `test_gapfix_music_engine_v2_fixed.py` /
  `test_gapfix_music_engine_v2_negctrl.py` (negative-control
  copies), `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (file before/after +
  file after-final + target after ×3 / negctrl ×2 + anchor
  negctrl final + social plain + isolated (first attempt
  killed by a restart, kept as
  `social_after_iso_attempt1_killed.txt`) + neighbours plain +
  isolated + stale base / after-fix / after-regen + ratchet
  base `.txt/.xml`, `*_failset.txt` files), `ruff/` (base blob
  + base/after outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
