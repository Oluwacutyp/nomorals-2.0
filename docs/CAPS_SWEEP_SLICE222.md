# Caps sweep — slice 222: re-pin the music-engine one-message-delivery pins to the fancy-glyph render

## What this slice did

Closes the two `TestOneMessageDelivery` singles slice 211 recorded
in `tests/test_gapfix_music_engine_v2.py`
(`test_version_send_is_one_message_card`,
`test_text_card_never_blocks_audio`). Both pin the stale
plain-ASCII / fullwidth render of the music card; the card now
renders its header in the design-system double-struck header and
its title/version as names in script. The pins are re-pinned to
the current render at the same strength — the tests still prove
exactly one message is delivered carrying the engine header, the
audio kind, no thumb, and no buttons. No production code is
touched; no assertion is loosened.

Test 1 needed two more test-side repairs on the way to the pins,
both proven by probe before they were made (see "The defect"):
the version render needs a real source file on disk, and the
mocked landed file's name must name the track it claims to be —
otherwise two deliberate production contracts refuse the send
before the pins are even reached. Slice 211's wording ("fail
identically on the glyph pin") was imprecise for test 1: on this
cell test 1 fails earlier, at `sent is True`, and only reaches a
pin once the send actually happens. A leftover `/tmp/real.mp3`
in slice 211's shared tmpfs would have let it reach the pin
there; no such file exists on this cell, and the failure is real
either way — the probes below prove each layer.

These tests are NOT in the 49-file social organ set, so the
social counts do not move in this slice — the social verification
below is the unchanged-expectation check (1034 / 2 / 1 (+1 error)).

Worktree `~/workspace/nomorals-2.0-gc-s222`, base `cc96eea9`
(slice 221 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s222/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

The card's current render, probe-printed from the worktree code
(`nomorals/media/music_card.py:render_music_text_card` → the
design system `nomorals/social/chat/design.py:header` /
`name`):

```
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
♪ ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎 ♫
🎤 ℳ83
(^～^;ゞ ♪
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
```

The header is the settled double-struck header
(`music_card.py` docstring: "the header is the settled
double-struck header, the title and artist are names in script").
The fancy header's codepoints were verified character by
character from the probe, not typed from memory:
`𝔻` U+1D53B, `𝔼` U+1D53C, `𝕍` U+1D54D, `𝕆` U+1D546,
`ℕ` U+2115, `𝕄` U+1D544, `𝕌` U+1D54C, `𝕊` U+1D54A,
`𝕀` U+1D540, `ℂ` U+2102, `𝔾` U+1D53E. The script title
`ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎` and version
`ℛℯ𝓋ℯ𝓇𝒷 𝓋ℯ𝓇𝓈𝒾ℴ𝓃` were likewise probe-verified
(`ℳ` U+2133, `ℊ` U+210A, `ℛ` U+211B, `ℯ` U+212F,
`ℴ` U+2134 — the slice-219 U+1F4CB/U+1F4DD class of trap).
The render is the deliberate current contract: the same fancy
header is pinned by passing tests in `tests/test_design_system.py`
(`:49`, `:109`, `:123`), `tests/test_music_card_fix.py`
(`:174`, `:212`, …), `tests/test_music_text_card_lyrics.py`
(`:86`, `:108`, …), `tests/test_play_audit_fixes.py` and
`tests/test_play_send.py`.

The two base failures, reproduced alone and as a full file:

- `test_text_card_never_blocks_audio` (`:213`): `assert
  "Devon music engine" in line` — the line carries
  `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`, so the plain-ASCII
  substring never matches. Exactly slice 211's mechanism.
- `test_version_send_is_one_message_card` (`:182`): `assert
  sent is True` — the send never happens, in two layers:
  1. `render_variant("/tmp/real.mp3", "reverb")`
     (`nomorals/music/variants.py:244-246`) refuses a
     nonexistent source file — `{"ok": False, "reason": "no
     such audio file: /tmp/real.mp3"}` — before the test's
     mocked `apply_fx` ever runs. Probed directly:
     without the file the render fails; with a dummy file
     present and `apply_fx` mocked as the test does, it
     returns `{"ok": True, "output": "/tmp/real-reverb.wav"}`.
  2. Once the render succeeds, the send is refused by the
     song-identity verdict:
     `DownloadOrchestrator().verify` →
     `accept_artifact` → `_accept_song` (verdict-first) →
     `full_track_verdict` reads the filename as the file's
     title when no tags exist (`library.read_metadata`
     filename fallback), and `_tag_evidence` counts
     "real-reverb" as two informative words — a different
     track's name. Probed: `full_track_verdict(
     "/tmp/real-reverb.wav", 0.0, expected_title="Midnight
     City (Reverb version)", …)` returns `('rejected', "the
     file's tags name a different track (real-reverb) — not
     Midnight City (Reverb version) by M83")`, and
     `_play_send_rendered` returns that refusal line with
     `sent=False`. The sibling test's `/tmp/real.mp3` passes
     only because "real" is a single informative word —
     absence of evidence, not a different track.
  3. Only after both gates pass do the pins fire — and then
     the caption pin (`"Devon music engine 💥" in caption`),
     the title pin (`"Ｍｉｄｎｉｇｈｔ Ｃｉｔｙ" in caption`,
     fullwidth), and the version pin (`"Ｒｅｖｅｒｂ ｖｅｒｓｉｏｎ"
     in line`, fullwidth) all fail against the script render.

## Fix

Test-only, `tests/test_gapfix_music_engine_v2.py`
(29 insertions / 10 deletions, comments included):

- Header pins (both tests): `"Devon music engine"` →
  `"𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"`; caption pin
  `"Devon music engine 💥"` →
  `"💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"` (header line with
  its 💥 markers). Same strength: the engine header must
  still appear in the one delivered message.
- Title pin (test 1): `"Ｍｉｄｎｉｇｈｔ Ｃｉｔｙ"` →
  `"ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎"` (script). Version pin (test 1):
  `"Ｒｅｖｅｒｂ ｖｅｒｓｉｏｎ"` → `"ℛℯ𝓋ℯ𝓇𝒷 𝓋ℯ𝓇𝓈𝒾ℴ𝓃"`
  (script), comment corrected from "fullwidth title line"
  to "script title line". Same strength: the title and the
  version must still ride in the delivered line.
- Test 1's render input: the test now takes `tmp_path` and
  lands a real source file (`tmp_path / "real.mp3"`, 64 zero
  bytes — content is irrelevant, `apply_fx` is mocked, only
  existence matters) and passes it to
  `_play_send_rendered` instead of the nonexistent
  `"/tmp/real.mp3"`. Self-cleaning; nothing is written to
  the shared `/tmp`.
- Test 1's mocked landed file: the `apply_fx` output and the
  `engine.download` path change from
  `"/tmp/real-reverb.wav"` to
  `"/tmp/Midnight City (Reverb version).wav"` — the landed
  file's name must name the track it claims to be, or the
  identity verdict refuses it. Probed before the edit:
  the new name returns `('unverified', 'no full-track
  duration on record to check against')` and
  `accept_artifact` `ok=True`, exactly as the sibling
  test's `/tmp/real.mp3` does; `title_claims_cover` is
  False on it. The mock stays honest — it now stands in
  for a render whose filename says it IS the version —
  and the full production path (render → verdict → send)
  is still exercised, not bypassed.

No assertion loosened: every pin still asserts the same
substring must be present in the same message; the expected
values grew to the current render. The one-message proofs
are untouched: `sent is True`, exactly 1 `send_file` call,
`kind == "audio"`, no thumb, no buttons.

The glyph strings in the file were written by a script
that derived them from the live worktree code
(`design.header` / `design.name`) and asserted the
codepoints against the probe print; the edited file's pins
were then re-checked codepoint by codepoint and
cross-checked identical to the passing pin in
`tests/test_music_card_fix.py:174`. The only remaining
plain-ASCII "Devon music engine" strings in the file are
the module docstring (prose, `:5`) and the `CAPTION`
constant (`:35`) — see Leftovers.

## Before / after

### Target tests

| | alone (before) | alone (after, 3×) | negative control |
|---|---|---|---|
| result | **fail 2/2** — test 1 `sent is True` (`:182`), test 2 glyph pin (`:213`) | **pass 2/2 in all 3 runs** | **fail 2/2** — base pin re-fails |

Negative control: the base blob of the file (`git show
cc96eea9:tests/test_gapfix_music_engine_v2.py`, copied to a
scratch copy, never `git stash`) was put in place of the fixed
file and the tests re-run — both fail again (test 1 at `sent
is True`, test 2 at the glyph pin). The fixed file was then
restored and the diff re-verified as exactly the fix (29
insertions / 10 deletions). The pins test the current render,
not the test alone: with the old pins the tests fail, with the
new pins they pass, and the probe output above shows the
pinned values are what production actually renders.

### Touched file in full — `tests/test_gapfix_music_engine_v2.py` (9 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 7 / 2 | **9 / 0** |

The 2 before-failures that move are the slice's two tests;
no neighbour in the file moves — including the dressed-audio
card tests (`TestWhatsAppDressedAudio`, 4 tests) and the
Telegram caption tests that compare against the `CAPTION`
constant.

## Social organ tests (49 files, slice-165 definition)

| | slice 221 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1034 / 2 / 1 (+1 error) | **1034 / 2 / 1 (+1 error)** | **1034 / 2 / 1 (+1 error)** |
| failure set | 2 + 1 error | **identical to slice 221's after-set** | **identical to plain after** |

Plain: 1153 s (~19m13s), single attempt. Isolated: 1334 s
(~22m14s), single attempt. No run was killed by a restart.

The failure-set diff against slice 221's plain and isolated
after-sets is empty (modulo the extractor's header line
carrying the xml path) — nothing moves in either direction,
as expected: the two fixed tests are not in the organ set.

Remaining failures in the set (2 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

## Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

Plain: 234 s (~3m54s), single attempt. Isolated: 228 s
(~3m48s) on the retry — the first isolated attempt was
killed at launch by a runtime restart (no junitxml, a 4-byte
empty `.txt`, no pytest process left running; per the guard
it is not reported as a run). Retried once from scratch;
the retry completed cleanly and is the run reported above.
Both attempts are reported here honestly; no partial run is
reported as complete.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_music_engine_v2.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the re-pins assert
rendered strings and the test setup lands a file — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state is exactly its base state: it fails only
on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s222/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s222/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s222/tmp`.

- Exit code: **0**, single attempt, ~260 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 54.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–221. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s222/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 6 test files into the real home — the failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav` (same shape
as slices 218–221). Per the slice-57 lesson, all 6 were moved
(not deleted) to
`~/workspace/cap-sweep-scratch/s222/realhome_leaked/`. Final diff
vs the before snapshot: only the two transient SQLite sidecars
(`~/.nomorals/shared/claims.db-shm` / `claims.db-wal`) that were
present at snapshot time and are gone now — the real home is
otherwise exactly as it was.

## Census

Regen was required: the fix adds net +2 non-blank,
non-comment lines to the test file (`landed = tmp_path /
"real.mp3"`, `landed.write_bytes(...)` — the rest of the
added lines are comments), so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs`
(`'2,263,737 non-blank' not found`, README still pinned
2,263,735). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,735 → **2,263,737** (+2), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice222`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The two `TestOneMessageDelivery` tests are now closed. The
remaining social-organ failures: **2 failures + 1 error** (G ×2
and the `NM_TEST_TMPDIR` error — see the social table above).

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 211's Baileys burst-guard shared durable state
  (`data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes).
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock reads vs
  baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).
- Slice 221's newly observed
  `tests/test_ws3p1_measurement_spine.py::TestJobEndToEnd::test_tool_registered_and_directly_callable`
  — fails alone at base and after: the registry call returns
  `Err(policy.denied: actor 'system' lacks 'net.out')`
  (network policy, not an ensure-dict pin). A later slice owns
  it.

Newly observed this slice, recorded not fixed (see above):

- The file-level `CAPTION` constant
  (`tests/test_gapfix_music_engine_v2.py:30-38`) is stale in
  the same way the pins were — plain-ASCII header, fullwidth
  title, plain artist — against the real render (double-struck
  header, script title/artist). Its tests pass by construction
  (they hand the constant to the adapter and assert it comes
  back unchanged), so it is not a failure; re-pinning it to
  the real render is a later slice's call, since the dressed
  tests would then pin the true card.

## Files changed

- `tests/test_gapfix_music_engine_v2.py` — the two
  `TestOneMessageDelivery` pins re-pinned to the current
  render (double-struck header, script title/version),
  test 1's render given a real landed source file via
  `tmp_path`, and its mocked landed file renamed to name
  the track it claims to be (29 insertions / 10 deletions,
  comments included).
- `README.md` — census re-pin, 3 spots (2,263,737 lines;
  branch slice222).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice222).
- `docs/CAPS_SWEEP_SLICE222.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s222/` —
  `probe_render.py` / `probe_render_fail.py` /
  `probe_send.py` / `probe_verdict.py` / `probe_script.py`
  (render, render-failure, send-chain, verdict, and script
  probes), `apply_fix.py` / `apply_fix2.py` / `apply_fix3.py`
  (the codepoint-derived edits),
  `test_gapfix_music_engine_v2_fixed.py` (negative-control
  restore source), `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (target before ×1 /
  after ×3 / negctrl + file before/after + social plain +
  isolated + neighbours plain + isolated + stale base /
  after-fix / after-regen + ratchet base `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated
  doctor homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
