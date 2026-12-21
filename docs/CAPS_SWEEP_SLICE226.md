# Caps sweep — slice 226: isolate the Baileys burst-guard state per test rig

## What this slice did

Closes slice 211's adjacent defect: the Baileys burst-guard
shared-state flake. The guard keeps durable state in the
git-ignored `data/chat/outbox/whatsapp_baileys_guard.json`,
beside the default relative outbox, so every pytest process
run from the worktree shared one 5-in-60s burst window
regardless of HOME/NM_HOME isolation — and the guard tests
flaked back-to-back (slices 211 and 224 both hit it). The
fix is test-side isolation, shape (a): the three rig helpers
that build a live-bridge WhatsAppAdapter without an outbox
now give each adapter its own tmp outbox, so no test reads
or writes the shared guard file through a live send again.
No production code touched, no guard limit touched (still
5 sends in 60 s), no test deleted, no assertion loosened.
The guard still fires when 5 sends really happen inside
60 s, proven by the isolated guard rig below.

Worktree `~/workspace/nomorals-2.0-gc-s226`, base `4498cefa`
(slice 225 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s226/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

The mechanism, read from the code before any edit:

- `BaileysPacer` (`nomorals/social/chat/baileys_guard.py:59-70`):
  `BURST_MAX = 5` sends in `BURST_WINDOW_S = 60.0` — the
  window is 60 s (slice 224's 65 s gaps confirm it).
- The adapter loads the durable state at construction
  (`nomorals/social/chat/whatsapp.py:865`, `_guard_load`
  `:1430-1462`) from `_guard_store_path`
  (`:1426-1428`): `os.path.join(self._outbox_dir,
  "whatsapp_baileys_guard.json")`.
- The default outbox is the RELATIVE path
  `data/chat/outbox` (`whatsapp.py:695`). Production builds
  the adapter through the chat factory, which resolves that
  path home-anchored (`nomorals/social/chat/__init__.py:256-257`,
  `settings.resolve`) — but tests construct the adapter
  directly and bypass that seam, so every test rig that
  sends through the guard shares the one worktree file.
- Every guarded dispatch records and saves
  (`_send_cmd_guarded` `:2018-2033`,
  `_guard_after_response` `:1525-1542`): an ok or ambiguous
  response appends a timestamp and `_guard_save()` persists
  it. A refused send records nothing — but the 5th send
  already went out, so the 6th is refused.

Reproduced on pristine base, dressed class back-to-back:

| | run 1 (fresh guard file) | run 2 (2 s later, no waiting) |
|---|---|---|
| `TestWhatsAppDressedAudio` (4 tests) | **4 / 4** | **2 / 4** |
| guard file after | 4 recent timestamps | 5 recent timestamps |

Run 2 failures, exact symptom both times:

```
Baileys safety guard held this send — burst guard: 5 sends in
60s — pacing, not blasting; slow down, try again shortly
```

- `test_plain_audio_stays_an_audio_message`
- `test_dressed_audio_with_buttons_keeps_caption_on_document`

The class does 4 sends per run (1 + 1 + 2); the 5th
cumulative send goes out, the 6th and 7th are refused —
the file's own timestamps prove it, no inference.

The same flake fires INTRA-file in `tests/test_whatsapp.py`
(full file on base, clear window at start): **37 / 6**.
Five of the six are the guard — the file's own ~20 live
sends fill the window mid-run, and the guard file after
the run holds exactly 5 timestamps inside ~1 s:

- `MediaTests::test_send_media_photo` — `assertTrue(res.ok)`
- `MediaTests::test_send_voice_sets_ptt` — `assertTrue(res.ok)`
- `ResponseRoutingTests::test_timeout_does_not_leak_pending_entry` —
  guard refusal verbatim instead of `"bridge response timeout"`
- `ResponseRoutingTests::test_typed_response_wakes_command` — `assertTrue(result.ok)`
- `ResponseRoutingTests::test_untyped_response_still_wakes_command` — `assertTrue(result.ok)`

All five pass alone on base (clear window). The sixth
(`SelfChatLidTests::test_lid_self_chat_unknown_when_bridge_reports_no_lid`)
fails alone too — independent, recorded as a leftover
below, not fixed here.

### Which rigs write the shared file (enumerated, not guessed)

Every `WhatsAppAdapter(` construction in `tests/` was
scanned for `outbox_dir`, and every live-bridge sender
(`create_connection` + adapter) was checked. The writers
with the default outbox are exactly three rigs:

| Rig | File | Sends per full-file run |
|---|---|---|
| `_make_wa_adapter` | `tests/test_gapfix_music_engine_v2.py:129` | 4 (dressed class) |
| `make_adapter` | `tests/test_whatsapp.py:82` | ~20 |
| `_wa_connected` | `tests/test_adapters_pass41.py:160` | 2 (message-id tests) |

Already isolated (pass an explicit tmp outbox, untouched):
`test_gapfix_baileys_guard.py` (tmp outbox per test),
`test_gapfix_baileys_cap.py` (tmpdir param),
`test_wa_quote_anchor.py`, `test_whatsapp_channels.py`
(explicit `outbox_dir` at its one call site),
`test_whatsapp_button_forms.py`,
`test_draft_button_taps.py`. `test_step9_bots.py::TestBaileysGuard`
uses `BaileysPacer` directly — no adapter, no file.
No social-set file constructs a WhatsAppAdapter except
the two already-isolated ones above, which is why the
social set itself never flaked on this.

### A second touch on the shared file (found while verifying, not a writer)

While proving the after-runs leave the shared file alone,
one rewrite with `recent: []` appeared during the
`test_whatsapp.py` after-run. Bisected to a no-socket
flush: a status-"open" dispatch on a bare adapter
(`_dispatch`, `whatsapp.py:2207`) fires
`_flush_outbox_async()`, which replays the stale queued
rows in the shared `data/chat/outbox/whatsapp.jsonl`
(left there by `test_send_when_disconnected`) through
`_deliver_entry` → `_send_cmd_guarded`. With no socket
the dispatch fails fast as "bridge not connected"
(`ambiguous: False`), so `_guard_after_response` records
nothing — but it still calls `_guard_save()` with the
pruned state. That rewrite can only preserve timestamps
already in the file, never add one: only an ok or
ambiguous response records, and a socket-less dispatch
can produce neither. So after the fix the shared file can
only shrink — the pre-fix timestamps age out 60 s after
the last pre-fix live write, and no test can ever refill
the window. The shared outbox's held rows (`whatsapp.jsonl`,
3 held `"hi"` rows from the repro runs) are test litter
from the same mechanism, left as-is — they change no
guard outcome.

## Fix

Test-only, shape (a) — the guard already has a
configurable outbox path (`outbox_dir` kwarg) that these
rigs simply didn't use; the production home seam
(`settings.resolve`) is bypassed by direct construction,
and home-anchoring the default would still share one
file across back-to-back plain runs, so it cannot fix
this. Each rig now defaults to a fresh per-adapter tmp
outbox when the caller passes none, and keeps the
`TemporaryDirectory` alive on the adapter so it lives
as long as the adapter does. An explicitly passed
`outbox_dir` is respected (outbox rebuild tests share
one on purpose).

- `tests/test_whatsapp.py::make_adapter` (`:82-106`):
  `tmp = tempfile.TemporaryDirectory()` when
  `"outbox_dir" not in kw`, `kw["outbox_dir"] =
  str(Path(tmp.name) / "outbox")`,
  `adapter._test_outbox_tmpdir = tmp`. Plus
  `from pathlib import Path` (`:17`).
- `tests/test_gapfix_music_engine_v2.py::_make_wa_adapter`
  (`:127-156`): same shape. Plus `import tempfile` and
  `from pathlib import Path` (`:25-28`).
- `tests/test_adapters_pass41.py::_wa_connected`
  (`:159-176`): always allocates the tmp outbox (the
  helper takes no kwargs), same keep-alive attribute.
  Plus `from pathlib import Path` (`:43`).

No production file touched. No guard limit, window, or
cap changed. No test changed except the three rigs.

## Before / after

### Guard tests — dressed class back-to-back (the repro)

| | before run 1 | before run 2 | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|---|
| `TestWhatsAppDressedAudio` | 4 / 4 | **2 / 4** | **4 / 4** | **4 / 4** | **4 / 4** |

After the fix the shared guard file is byte-identical
across all three after-runs (mtime unchanged,
`recent` still the 2 pre-fix timestamps) — no test
reads or writes it through a live send anymore.

Negative control: the three fixed files were copied to
scratch, the base blobs restored over the worktree copies
via `git show 4498cefa:<file>` (no stash), the dressed
class re-run twice — run 1: 4/4, run 2: **2/4, the same
two tests with the same burst-guard refusal**. The fixed
files were then restored from the scratch copies
(`git diff --stat` back to exactly the fix: 3 files,
49 insertions / 1 deletion). The isolation is what
flips the runs. (The control re-poisoned the shared
guard file with 5 timestamps of its own, 01:47:03–04;
those aged out within 60 s and the file was left in
place, never deleted — the full social runs after it
still show 1035/2/1.)

### Guard still fires (deliberate rig, not weakened)

`tests/test_gapfix_baileys_guard.py` — the isolated
guard rig that sends 5 times and expects the 6th
refused (`GuardBurstTests::test_burst_of_sends_is_refused_after_five`,
plus the rebuild test that inherits the window):

| | before | after |
|---|---|---|
| passed / failed | 9 / 0 | **9 / 0** |

The burst refusal, the warning latch, and the durable
rebuild all still behave exactly as designed.

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_music_engine_v2.py` (10 tests) | 10 / 0 (clear window) | **10 / 0** |
| `tests/test_whatsapp.py` (43 tests) | 37 / 6 (5 guard + 1 lid) | **42 / 1** (lid only) |
| `tests/test_adapters_pass41.py` (22 tests) | 19 / 3 | **19 / 3** (identical 3) |

The 5 guard-caused failures in `test_whatsapp.py`
are gone; the 1 remaining failure is the independent
lid test (fails alone on base, see Leftovers). The 3
`test_adapters_pass41.py` failures are identical
before/after and fail alone on base (see Leftovers) —
the `_wa_connected` tests they sit next to pass in
both runs.

### Social organ tests (49 files, slice-165 definition)

| | slice 225 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (no error) | **1035 / 2 / 1 (no error)** | **1035 / 2 / 1 (no error)** |
| failure set | 2 | **identical to slice 225's plain AND isolated after-sets** | **identical to plain after** |

Plain: ~21 min, single attempt. Isolated: first attempt
killed by a runtime restart at ~20% (last txt write
02:17, no junitxml, pytest process gone; per the guard
it is not reported as a run — kept as
`social_after_iso_attempt1_killed.txt`). Retried once
from scratch with freshly wiped homes (~20 min); the retry is the
run reported above. Both attempts are reported here
honestly; no partial run is reported as complete.

The failure-set diff against slice 225's plain and
isolated after-sets is empty (modulo the extractor's
header line carrying the xml path): the two G failures
are byte-identical in both sets, and the isolated
after-set is identical to this slice's plain after-set.
Nothing flips in either direction — expected: no
social-set file touches the shared guard file, and this
slice touches no production code.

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
| skip | `test_9_boomplay_search_live` | same |

## Ruff on the touched files

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_whatsapp.py` | 10 errors (I001, SIM105 ×4, F841, UP041 ×4) | **10 errors, identical rule sets** — the diff is only line-number shifts from the added lines |
| `tests/test_gapfix_music_engine_v2.py` | clean | **clean** |
| `tests/test_adapters_pass41.py` | 5 errors (F401 ×2, SIM105, F841, SIM115) | **5 errors, identical rule sets** — line-number shifts only |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix allocates
tmpdirs, not clocks — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state is
exactly its base state: it fails only on the
pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for
this slice. (Verified after the fix: 1 failed, 1 passed.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s226/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s226/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s226/tmp`.

- Exit code: **0**, single attempt, ~376 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks);
  `NoMorals Core 0.1.0 profile=workstation`, database at the
  fresh home (`schema v0`, latest v96, 96 pending, read-only,
  0 tables, integrity ok), `disk: 53.1GB free`.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–225. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s226/doctor.log`.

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
shape as slices 218–225). Per the slice-57 lesson, all 6 were
moved (not deleted) to
`~/workspace/cap-sweep-scratch/s226/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars appeared
in the file diff this time.)

## Census

Regen was required: the fix adds net +19 non-blank,
non-comment lines, so `tests/test_stale_numbers.py` failed
at the first after-check on
`test_test_and_line_counts_in_docs` (expected
`2,263,776`, docs still said `2,263,757`). Regenerated
with `~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,757 → **2,263,776** (+19), test
functions 53,323 unchanged, test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361, `nomorals/`
files 3,280 — all unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice226`, same date
2026-12-20) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen.

## Leftovers

The burst-guard flake is now closed. The remaining
failures found by this slice's runs, all independent of
the guard and none fixed here:

- G ×2 in the social set — `cryptography` missing in
  this cell (see the social table above). No install.
- `tests/test_whatsapp.py::SelfChatLidTests::test_lid_self_chat_unknown_when_bridge_reports_no_lid`
  — fails alone on pristine base: a bridge that reports
  no `lid` still leaves an own_message in the `@lid` chat
  `incoming=True`. The safe-default pin (`_is_self_chat`
  correctly returns False with no LID known) conflicts
  with the command-text branch in `_dispatch`
  (`whatsapp.py:2351`: an own_message whose text is a
  command — the test's text is `/help` — in any DM is
  delivered as an incoming turn regardless of self-chat).
  A later slice owns the pin-vs-branch call.
- `tests/test_adapters_pass41.py` ×3, all failing alone
  on pristine base, none dispatching a guarded command:
  `TestWhatsAppFlushRendering::test_flush_converts_telegram_html_to_whatsapp`
  and `::test_flush_splits_long_text` (`_deliver_entry`
  returns False with the stubbed `_send_text_outcome`),
  and `TestWhatsAppHelpMenuWiring::test_whatsapp_help_gets_whatsapp_menu`
  (asserts `"the text form of the menu"` in the rendered
  menu; the rendered fancy XMD menu no longer carries
  that phrase — stale pin / render drift). Later slices
  own them.
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock
  reads vs baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).

## Files changed

- `tests/test_whatsapp.py` — `make_adapter` defaults to a
  fresh per-adapter tmp outbox when the caller passes
  none; keep-alive attribute on the adapter
  (18 insertions, `from pathlib import Path` included).
- `tests/test_gapfix_music_engine_v2.py` — `_make_wa_adapter`
  defaults to a fresh per-adapter tmp outbox when the
  caller passes none; keep-alive attribute
  (18 insertions, `import tempfile` + `from pathlib import Path`
  included).
- `tests/test_adapters_pass41.py` — `_wa_connected` always
  uses a fresh per-adapter tmp outbox; keep-alive attribute
  (14 insertions / 1 deletion, `from pathlib import Path`
  included).
- `README.md` — census re-pin, 3 spots (2,263,776 lines;
  branch slice226).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice226).
- `docs/CAPS_SWEEP_SLICE226.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s226/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_guard.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners),
  `runs/` (dressed before run1/run2 + reader probe +
  musicv2/whatsapp/adapters/guardfile before + alone ×6
  + adapters-alone + negctrl run1/run2 + dressed after
  ×3 + musicv2/whatsapp/adapters/guardfile after +
  probe_nosock + bisect_A + per-class bisects +
  inb-class/pair + probe_stale + stale before/after-regen + ratchet
  after + social plain + isolated (attempt 1 killed,
  kept as `social_after_iso_attempt1_killed.txt`) +
  neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated
  doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the 6 moved files),
  `regen_after.txt` (census regen output),
  `guard_state_before_after_runs.json` (shared guard file
  snapshot before the after-runs),
  `guard_state_5ts.json` (shared guard file after the
  negative control — the 5 re-poisoning timestamps),
  `negctrl/` (fixed-file copies for the negative-control
  restore), `tmp/` (pytest TMPDIR).
