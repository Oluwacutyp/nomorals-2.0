# Caps sweep — slice 211: fix the WhatsApp caption placement (`dressed` over-applies)

## What this slice did

Fixed singles S6–S8 from slice 206's triage (the 3 WhatsApp
caption-placement failures — one root cause, a production defect,
with a design call slice 206 deferred). `send_media` computed
`dressed = bool(caption)` for EVERY media kind, so any captioned
ride-along send rode its caption on the media and the follow-up
carried only the bare pointer `'👇'` — contradicting the
docstring, the media-command comment, and the dressed concept's
own comment, all of which limit the dressed card to audio. The
fix scopes `dressed` to audio; the audio/document dressed card
is unchanged and still covered by its own tests. No test
re-pinned, no test deleted, no other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s211`, base `6bd2d9c0`
(slice 210 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s211/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

`WhatsAppAdapter.send_media`
(`nomorals/social/chat/whatsapp.py:3349`, "Music-engine v2,
generalised"):

- `dressed = bool((caption or "").strip())` — computed for every
  kind, before the offline enqueue.
- The media command then sends `"caption": caption if (dressed
  or not ride_along) else ""`, and the follow-up sends
  `"" if dressed else caption` — so for any captioned ride-along
  send the caption rides the media and the follow-up is the bare
  pointer `_MEDIA_KEYBOARD_BODY` (`'👇'`).
- The `send_kind` conversion next to it is already audio-gated
  (`"document" if (kind == "audio" and dressed) else kind`), so
  the only effect of `dressed` on a non-audio kind is the caption
  placement — the part that contradicts the contract.

The three base failures, each with the caption-placement symptom:

- S6 `MediaFormTests::test_menu_on_its_banner_rides_a_followup_list`
  (`tests/test_whatsapp_button_forms.py:313`): `media_cmd.get("caption")`
  is the full 1462-char menu text, expected `''`.
- S7 `MediaFormTests::test_video_note_keyboard_rides_a_native_followup`
  (`:433`): `'Poll' not found in '👇'`.
- S8 `MediaFormTests::test_voice_note_keyboard_rides_a_native_followup`
  (`:395`): `'your voice note' not found in '👇'`.

## The design call — (a), production bug, decided from evidence

Slice 206 deferred the call: either (a) `dressed` over-applies
and should only fire for audio/document cards, or (b)
caption-on-media is the intended new contract and the tests +
docstring are stale. The evidence, gathered before the fix:

**For (a) — the docstring and the comments all state the
bare-media contract, and the dressed concept is defined for
audio only:**

1. `send_media`'s docstring (`whatsapp.py:3355-3372`): "Every
   other keyboard rides a follow-up text message instead
   (:meth:`_send_media_buttons_followup`): the media goes out
   bare, and the text door carries the caption + the full
   keyboard under the same policy". No exception for captioned
   non-audio sends.
2. The media-command comment (`:3506-3510`): "In the ride-along
   form the media goes out bare: the caption is the follow-up
   text's body". The dressed exception it names is the card:
   "A dressed card is the exception: its caption rides the
   document itself — the card is complete in message 1".
3. The dressed comment itself (`:3438-3450`): "a dressed audio
   (it carries a caption) goes out as a DOCUMENT, not an audio
   message… `dressed` is the one-message-card signal — an audio
   send WITH a caption; every other audio send is untouched."
   The concept is defined for audio; the code computed it for
   every kind.
4. `_send_media_buttons_followup`'s docstring (`:3585-3597`):
   "the producer's caption — or the bare pointer
   :data:`_MEDIA_KEYBOARD_BODY` when there is none".
5. `send_kind` is already audio-gated — the document conversion
   never applied to non-audio kinds, so scoping `dressed` the
   same way changes no kind routing, only caption placement.

**Against (b) — nothing pins caption-on-media for a non-audio
ride-along send:**

6. The only caption-on-media pins anywhere are: the on-media
   form (`test_three_buttons_on_a_photo_stay_on_the_media` —
   ride-along is False there, so caption-on-media holds under
   either reading and the fix does not touch it); the dressed
   audio card (`test_dressed_audio_with_buttons_keeps_caption_on_document`
   and `test_dressed_audio_sends_as_document_with_caption` in
   `tests/test_gapfix_music_engine_v2.py` — audio kind, kept by
   the fix); and the Telegram adapter (`test_gapfix_music_engine_v2.py:276`,
   `test_formatting_f7_sweep.py:958/970` — a different adapter,
   no buttons / no ride-along). No test in the repo pins
   caption-on-media for an image/video/voice/video-note/document
   ride-along send; no `kind="document"` WhatsApp `send_media`
   test exists at all.
7. Production callers pass captions with image/video/document
   kinds (`nomorals/agents/coremind.py` video/image/document
   sends, the `.srt` sidecar, the gateway's media path) — but
   none of them depends on the caption riding the media message
   itself: under the fix the caption still arrives, as the
   follow-up text, which is exactly the documented contract.
   The menu-home caller is the strongest evidence the other way:
   its own test (S6) expects the media bare.

**Decision: (a).** `dressed` over-applies. The "audio/document
card" in slice 206's framing is the audio card that goes out
AS a document (`send_kind` line) — a caller-sent document is
not that card, no test pins it, and the docstring's ride-along
contract covers documents, so `dressed` is scoped to audio
only. The fix is one line plus a comment stating the scope
where the concept is defined, so the contract is stated once,
in one place (the docstring), and the code now matches it.

## Fix

Production, one line (`nomorals/social/chat/whatsapp.py:3449-3455`):

```python
dressed = kind == "audio" and bool((caption or "").strip())
```

with the comment extended to state the scope ("Audio only: for
every other kind the caption is the follow-up's body … so
`dressed` must not fire there — a captioned
image/video/voice/video-note otherwise rides its caption on the
media and the follow-up degrades to the bare pointer"). `kind`
is already normalised above (`(media.kind or "").lower()`,
`"ptv"` → `"video_note"`), so the audio check is exact. The
`send_kind` line is untouched (already audio-gated); the
on-media branch is untouched (`not ride_along` still carries the
caption on the media there); the follow-up call is untouched
(`"" if dressed else caption` now passes the caption for every
non-audio ride-along send).

No test changed: the 3 cluster tests already pin the documented
contract, and the dressed-audio tests already pin the card.

## Before / after

### Cluster tests alone (3 tests)

| | before | after | negative control (production reverted to base) |
|---|---|---|---|
| passed / failed | 0 / 3 | **3 / 3** | **0 / 3** |

The before failures are the base run's own assertions, each with
the exact caption-placement symptom quoted above.

Negative control: the fixed `whatsapp.py` was copied to scratch,
the base blob restored over the worktree copy via
`git show 6bd2d9c0:nomorals/social/chat/whatsapp.py` (no stash),
the 3 tests re-run (all 3 fail again, same symptoms), then the
fixed file restored from the scratch copy (`diff -q` clean,
`git diff --stat` back to the one intended file). The production
change is what flips the 3.

### Touched file in full — `tests/test_whatsapp_button_forms.py` (22 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 19 / 3 / 0 | **22 / 0 / 0** |

The whole file was run before/after and diffed: exactly the 3
cluster tests flip, no neighbour in the file moves — including
`test_three_buttons_on_a_photo_stay_on_the_media` (on-media
caption pin, still passing) and
`test_draft_card_on_a_photo_rides_a_followup_list`,
`test_view_once_keyboard_rides_a_followup_list`,
`test_list_preference_moves_even_a_small_media_keyboard` and
`test_queued_media_flushes_with_a_tappable_keyboard` (ride-along
tests whose follow-up now carries the caption instead of the
pointer — none of them pinned the pointer, all still pass).

### Dressed audio card — preserved (adjacent file, not the cluster)

`tests/test_gapfix_music_engine_v2.py::TestWhatsAppDressedAudio`
(4 tests: document + caption, plain audio stays audio,
7-button card keeps caption on document with a `'👇'`
follow-up, queued card replays as document):

| | base (clean guard state) | after (clean guard state) |
|---|---|---|
| passed / failed | 4 / 0 | **4 / 0** |

See "The burst-guard flake" below for why the first runs of this
class looked different: with a fresh guard state the class is
4/4 on base and 4/4 after the fix — the card is byte-identical
in behaviour.

The same file's `TestOneMessageDelivery` (2 tests) fails at base
AND after, identically, on a different mechanism — recorded as
an adjacent defect below, not fixed here (not in the social set,
not this slice's scope).

### Social organ tests (49 files, slice-165 definition)

| | slice 210 after (isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1024 / 12 / 1 (+1 error) | **1027 / 9 / 1 (+1 error)** | **1027 / 9 / 1 (+1 error)** |
| failure set | 12 + 1 error | **s210-after minus exactly the 3 cluster tests** | **identical to plain after** |

Plain run: 1160 s (~19m20s), single attempt, completed cleanly.
Isolated run: first attempt killed by a runtime restart ~14m in
(no junitxml, partial progress only — the killed attempt's log
is empty and its `.txt` holds progress dots to ~69% with no
summary; per the guard it is not reported as a run). Retried
once from scratch with freshly wiped homes; the retry completed
cleanly in 1125 s (~18m45s) and is the run reported above. Both
attempts are reported here honestly; no partial run is reported
as complete.

The presentation ticket-render timing flake slice 206 recorded
did NOT fire in either run. The failure-set diff against slice
210's isolated after-set is exactly the 3 S6–S8 lines (plus a
`# runs/social_after_iso.xml: 13` header line in s210's file
that the extractor emits, not a failure).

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
| skip | `test_9_boomplay_search_live` (http_403) | same |

## The burst-guard flake (diagnosed, not fixed — adjacent defect)

While checking the dressed-audio neighbours, the dressed class
failed in ways that moved between runs — at base (full file):
`test_plain_audio_stays_an_audio_message` and
`test_dressed_audio_with_buttons_keeps_caption_on_document`
failed; after the fix (full file + `test_buttons_completion.py`):
all 4 passed; alone: 2 failed; isolated `HOME`: 1–2 failed.
Every failure was the same text: `Baileys safety guard held
this send — burst guard: 5 s…; slow down, try again shortly`.

Root cause, found by reading the guard: `BaileysPacer`
(`nomorals/social/chat/baileys_guard.py:59-70`, `BURST_MAX = 5`
sends in `BURST_WINDOW_S = 60.0`) persists its `recent` send
timestamps durably beside the outbox
(`whatsapp.py:_guard_store_path`, `data/chat/outbox/
whatsapp_baileys_guard.json`) — and the default outbox is the
RELATIVE path `data/chat/outbox` (`whatsapp.py:695`), so every
pytest process run from the worktree shares one guard file,
regardless of `HOME`/`NM_HOME` isolation. My own earlier runs
had left 5 timestamps inside the 60 s window in that file (read
directly: 5 entries, `warning.stopped: false`), so every quick
successive run tripped the guard. The file is git-ignored
test-generated state.

Proof it is the guard, not the fix: with the guard file moved
aside to scratch (fresh state), the dressed class is 4/4 at base
AND 4/4 after the fix, in separate processes. The guard file was
left in place afterwards (it is regenerated by runs); the
leftover for a later slice is to give the WhatsApp test rig an
isolated outbox (or reset the guard in the fixture) so rapid
runs stop flaking on it. Not fixed here — out of scope, and
touching the guard's durability would change production
behaviour.

## Ruff on the touched file

Base blob vs after (`nomorals/social/chat/whatsapp.py`, base read
via `--stdin-filename`; the test file was not touched, so no
test-file comparison applies):

| file | base | after |
|---|---|---|
| `nomorals/social/chat/whatsapp.py` | 5 errors (I001 import sort, SIM105, F841 unused `started`, SIM108 ×2) | **5 errors, identical rule sets** — the diff is only line-number shifts (+5 on the two SIM108s below the edit) |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix gates an existing
boolean on the already-normalised kind — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-run as a gate; the full social runs above are the regression
cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s211/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s211/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s211/tmp`.

- Exit code: **0**, single attempt, ~228 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 57.1GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–210. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s211/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s211/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

No regen: this slice adds/removes no `.py` file and no test, and
the fix adds 5 net lines that are all comment lines — the
non-blank, non-comment line count does not move.
`tests/test_stale_numbers.py` was 7/7 at base and is **7/7**
after the fix (run after the production change), so no count
went stale.

## Leftovers

The remaining social-organ failures, by slice 210's leftover
table minus S6–S8 (fixed here): **9 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 5 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Cluster C is now the largest remaining cluster at 1 — the next
natural slice is C/G/H and the singles, largest first; the
presentation ticket-render timing flake slice 206 recorded did
not fire in this slice's runs and is still its own small
follow-up.

Adjacent defects found by this slice, recorded not fixed:

- `tests/test_gapfix_music_engine_v2.py::TestOneMessageDelivery::test_version_send_is_one_message_card`
  and `::test_text_card_never_blocks_audio` — fail at base and
  after, identically, standalone: the pin asserts
  `'Devon music engine' in line` but the card renders in fancy
  glyphs (`𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼`), so the plain-ASCII
  substring never matches. Stale pin on the fancy-glyph render.
  Not in the social organ set.
- The Baileys burst-guard durable state (above): the default
  relative outbox `data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes, so rapid
  successive runs flake WhatsAppAdapter tests on the 5-in-60s
  guard. The test rig needs an isolated outbox or a guard reset
  in the fixture.

## Files changed

- `nomorals/social/chat/whatsapp.py` — `dressed` scoped to
  audio (`:3449-3455`, 7 insertions / 2 deletions, +5 net lines,
  all comment except the one-line gate).
- `docs/CAPS_SWEEP_SLICE211.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s211/` —
  `social_files.txt` (organ file list), `neighbours9.txt`,
  `failset.py` (junitxml extractor), `whatsapp_fixed*.py`
  (negative-control restore sources),
  `guard_state_after_run.json` / `guard_state_base_run.json`
  (moved-aside burst-guard state files from the clean dressed
  runs), `runs/` (`cluster_before/after/negctrl` `.txt/.xml`,
  `adjacent_audio` + `musicv2_base` + `onemsg_alone` +
  `dressed_alone` + `dressed_iso_after/base` +
  `dressed_clean_after/base` `.txt/.xml`, `social_after/
  after_iso` + `*_failset.txt`, `neighbours9_after/after_iso`
  `.txt/.xml`, `stale_base` / `stale_after_fix` `.txt/.xml`),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` + `iso_home_dressed[/2]` +
  `iso_nmhome_dressed[/2]` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 7 moved files), `tmp/` (pytest TMPDIR).
