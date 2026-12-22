# Caps sweep — slice 247: fix cluster F, the surface-laws ×4

## What this slice did

Fixes cluster F from slice 242's triage — the 4 failures in
`tests/test_surface_laws.py` (ButtonHonesty ×2,
PresentationFlow ×2) — all 4 green, the file fully green (37/37),
the 20-file picklist batch now 450:447/3/0 in after1 and after3
(was 450:443/7/0), the failset diff exactly the 4 fixed. No
CardStore flake fired in after1 or after3; it fired once in
after2 and cleared on the after3 re-run (see below).

**Re-triage — cluster F is two mechanisms, and slice 242's
characterisation needs two corrections.** The ButtonHonesty half
is exactly as recorded (production no longer rewrites the
button-claim copy / no longer falls back to numbered lists on
the test's platform), but the cause is pinned to a line now: the
platform is discord, and discord stopped being a no-button
platform when its interaction path landed (2026-12-07). The
PresentationFlow half is NOT a stall at all — slice 244's
negative result is confirmed and explained: the flow never
stalled, the job delivers, one .mp3 lands, the ack is edited
four times; the tests only ever saw the dressed ack and died on
the first assertion before the delivery checks ran. All four
are stale pins / a stale platform choice, all test-side.

- **F1 — ButtonHonesty ×2** (`test_no_button_platform_gets_numbered_fallback`,
  `test_buttonless_claim_copy_is_rewritten`): the honesty gate
  in `_send_control_reply` (`runtime.py:11347-11383`) rewrites
  button-claim copy / falls back to a numbered list only when
  the platform cannot take buttons
  (`for_platform(...).supports_buttons` is False). Discord's row
  in `platform_limits.py:180-195` now reads
  `supports_buttons=True` — "Buttons are REAL here since the
  interaction path landed (2026-12-07): the adapter sends a
  `discord.ui.View` … The funnel's honesty path stops stripping
  buttons on this surface." So on discord the card rides with
  its buttons and the claim copy intact (honest: the buttons are
  real), and the plain claim text is sent as-is (the
  adapter-derivation path: a button-capable platform with claim
  copy but no authored buttons keeps the claim, the adapter owns
  the buttons). Probes P4/P5 prove it. The test's premise —
  discord as the no-button platform — predates the interaction
  path; the law (register #27) is platform-conditional and
  unchanged.
- **F2 — PresentationFlow ×2** (`test_play_flow_telegram`,
  `test_play_flow_whatsapp`): the flow drives the real
  `_control_play` and asserts the ack starts with "⏳", the
  delivered caption is `"🎵 FEAR — NF"`, and the ack's final edit
  is `"🎵 FEAR — NF"`. All three are pre-card shapes. Probe P1
  proves the live flow: the job finishes
  `{'ok': True, 'delivered': True, 'sent': True, …}`, exactly
  one `.mp3` is sent, the ack is edited 4 times (trying →
  verifying → uploading → final), zero failures recorded — and
  the ack is `render_music_stage("fear", "nf", "⏳ looking for
  the track…")`, the delivered caption and the final edit are
  `render_music_caption("FEAR", "NF", extra=<the
  Versions/Lyrics/Save hint lines>)`, with the gateway's HTML
  presentation (`<code>` around the three commands) on the
  Telegram caption only. The same designed card slices 245/246
  re-pinned for FEAR/NF and for the background caption. The
  "stall" reading came from the first assertion: the dressed ack
  starts with the card header, not "⏳", so the test died before
  ever checking the file or the edits.

All 4 reproduce alone, plain and isolated — ledger-independent
pure pins (the surface-laws file carries no shared-ledger
dependence for these tests). No guard, cap, or policy line was
weakened: the picklist floor is untouched (`picklist.py:825`
contradicting-artist floor is deliberate owner-reported
protection; bare-title-repost / cover-by-different-artist shapes
remain an owner behaviour decision). No test deleted; no
assertion weakened — the two ButtonHonesty tests drive the same
law on a platform the law actually applies to, and the two flow
tests pin the exact delivered wire copy, byte-for-byte, instead
of the pre-card shapes.

Worktree `~/workspace/nomorals-2.0-gc-s247`, base `08ea8029`
(slice 246 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s247/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — cluster F on pristine base

The batch on pristine base (the negative-control batch below) is
450:443/7/0 with a failset identical to slice 246's after (7) —
i.e. this slice's base already contains slices 242–246, and the 4
cluster-F tests are the only `test_surface_laws` members of the 7.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| F1 | **ButtonHonesty ×2** | `test_surface_laws.ButtonHonestyTests::test_buttonless_claim_copy_is_rewritten`, `::test_no_button_platform_gets_numbered_fallback` | Rewrite: `'tap a tool below' unexpectedly found in 'devon hub — tap a tool below:\n\ntap a button below to run it.\n<i>…Powered by peacethefirst</i>'`. Fallback: `[[('🌐 Proxy', …)]] is not None` | The honesty gate (`runtime.py:11347-11383`) fires only when the platform takes no buttons; discord's `platform_limits` row reads `supports_buttons=True` since the 2026-12-07 interaction path (commit `65da8310` "Buttons everywhere"). The test's no-button platform is stale, not production | **YES — fixed (test platform)** |
| F2 | **PresentationFlow ×2** | `test_surface_laws.PresentationFlowTests::test_play_flow_telegram`, `::test_play_flow_whatsapp` | `False is not true : telegram sent: ['✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n…⏳ looking for the track…']` — the first assertion, `texts[0].startswith("⏳")` | The ack / caption / final edit are the designed music card now (`render_music_stage` / `render_music_caption` + hint lines); the tests pin the pre-card plain shapes. The flow itself never stalls (probe P1: delivered/sent True, 1 file, 4 edits) | **YES — fixed (test pins)** |

### Why the fix is test-side, not production-side

- **F1 is a stale platform, not production.** Discord buttons
  are real by design (the adapter sends a `discord.ui.View`
  with `custom_id` callbacks, taps route as commands) and the
  table comment says so; sending buttons with button-claim copy
  on a button platform IS honest under register #27. The
  Telegram userbot is the genuinely no-button platform — its
  table row says `supports_buttons=False` ON PURPOSE (a user
  account cannot render keyboards) and its comment names the
  funnel's honesty path explicitly. Driving the law there
  exercises the same law on a platform it applies to.
- **F2 is pins, not production.** The designed card is the
  current contract (owner correction 2026-11-30, same card
  slices 245/246 re-pinned); the tests pin the pre-card ack /
  caption / final. Re-pinning to the literal wire copy keeps the
  tests pinning the exact delivered text — the equality
  assertions prove it byte-for-byte, and the banned-string law
  (no `[job `, no `sources tried`, no `to this chat`, no
  `downloading in the background`, no `queued N (queue N)`) is
  asserted unchanged and still passes on the live text.
- **Deliberately NOT done:** no change to `platform_limits`'
  discord row, no change to `_send_control_reply`'s honesty
  gate, no change to `render_music_caption` /
  `render_music_stage` or the card design, no change to
  `_control_play` / `_play_download_bg`, no picklist-floor
  change, no change to the failure ledger or the dead-link
  guard, no test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_f.py flow telegram` — P1 (flow shape, isolated) | `REPLY ''`, 1 snap, job `{'ok': True, 'delivered': True, 'sent': True, 'title': 'fear by nf', …}`, done; SENT 1 ack (dressed stage card); FILES 1 `.mp3` with the live designed caption; EDITS 4 to `m1` (trying → verifying → uploading → final); FAILURES `[]`. The flow never stalls |
| `probe_f.py flow whatsapp` — P1b | Byte-identical to telegram for SENT / EDITS / JOB; FILES caption differs only in the gateway presentation (plain `/play FEAR` vs Telegram's `<code>/play FEAR</code>`) |
| `probe_f.py honesty telegram` — P2 | Card → numbered fallback, `buttons=None`, text `'\n\nno buttons on this surface — reply with a number:\n1 — 🌐 Proxy\n2 — 💳 BIN lookup\n<i>…Powered by peacethefirst</i>'`; plain claim → stripped to `"buttons don't exist on this surface — the same actions run by typing their commands (<code>/help</code> lists them)."`; bare `"1"` pick → non-None reply (resolves, dispatch owner-gates the fake non-owner sender: `"that one's just for the owner."`) |
| `probe_f.py honesty discord` — P3 (contrast) | Card → sent WITH buttons, claim copy intact; plain claim → sent as-is; bare `"1"` pick → `None` (no picks registered — correct, no fallback was rendered). Discord is button-capable by design |
| `gen_literals.py` — live wire strings | Ack / TG caption / WA caption / final edit extracted as repr literals from fresh drives on both platforms |
| `verify_literals.py` — module literals vs fresh drives | All 6 checks byte-identical: `_ACK_STAGE` == live ack (tg + wa), `_CAPTION_TG` == live caption (tg), `_CAPTION_WA` == live caption (wa), `_FINAL_EDIT` == live final edit (tg + wa) |
| render identities | Ack `== render_music_stage("fear", "nf", "⏳ looking for the track…")`; final edit / WA caption `== render_music_caption("FEAR", "NF", extra=<hint lines>)` — both True, computed directly |
| alone reproductions (plain) | all 4 fail alone plain with the batch symptom |
| alone reproductions (isolated) | all 4 fail alone isolated with the batch symptom — ledger-independent |

## Fix

One file (`tests/test_surface_laws.py`, 66 insertions /
10 deletions). No production file touched. No limit, cap, or
behaviour changed. No test deleted.

- **ButtonHonesty platform re-pointed discord → telegram
  (test pin).** Both tests now drive the Telegram userbot DM
  (`self._msg("telegram", …)`, `self.adapters["telegram"]`,
  pick message likewise), with a comment citing the 2026-12-07
  discord interaction path and the `platform_limits` row. The
  assertions are unchanged: fallback text carries `1 — 🌐
  Proxy` / `2 — 💳 BIN lookup` with `buttons is None` and the
  bare `"1"` pick returns a non-empty reply; the plain claim
  copy loses both `tap a tool below` and `Tap a button below`.
- **`_ACK_STAGE` / `_CAPTION_TG` / `_CAPTION_WA` / `_FINAL_EDIT`
  added + the three flow assertions re-pinned (test pins).**
  The literals are the probe-extracted wire copy
  (verified byte-for-byte, see above); `_FINAL_EDIT` is the
  `_CAPTION_WA` text — the edit path applies no `<code>`
  presentation, so the final edit is the plain caption on both
  platforms. The ack assertion becomes `assertEqual(texts[0],
  _ACK_STAGE)` (the ack is the dressed stage card whose stage
  line is the looking-for-the-track step); the caption assertion
  picks `_CAPTION_TG` on telegram and `_CAPTION_WA` on
  WhatsApp; the final-edit assertion becomes
  `assertEqual(adapter.edits[-1][1], _FINAL_EDIT)`. The
  banned-string law and the one-artifact / ack-edited structure
  are asserted exactly as before.

Not done: no production change, no `platform_limits` change, no
honesty-gate change, no card-design change, no picklist-floor
change, no change to the failure ledger or the dead-link guard.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 4 fixed tests pass alone in all 3 after-runs in both modes
(24/24; `runs/alone_tgt_after_plain_r1..3_*` /
`runs/alone_tgt_after_iso_r1..3_*`). Before, each failed alone
plain and isolated with the batch symptom.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 4 | 0 / 4 | **4 / 4, 4 / 4, 4 / 4** | **4 / 4, 4 / 4, 4 / 4** |
| full file (37 tests) | 33 / 37 (4 fail) | 33 / 37 (4 fail, negctrl file run was plain; isolated alone runs prove the same 4) | **37 / 37 (exit 0)** plain | **37 / 37 (exit 0)** isolated |

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_surface_laws.py`), the base blob restored
over the worktree copy via
`git show 08ea8029:tests/test_surface_laws.py` (no stash), and
the file re-run — **all 4 fail again with the identical
failset** (`runs/alone_surf_negctrl.*`, 37:33/4) **and
identical failure texts** (modulo tmp paths). The full picklist
batch was also re-run on the base blob — **450:443/7/0, all 4 F
tests fail again** (`runs/picklist_before.*`). The fixed file
was then restored from the scratch copy; `diff` of the restored
file vs its saved copy empty and `git diff --stat` back to
exactly the fix (1 file, 66 insertions / 10 deletions). The
platform choice and the card pins are what flip the tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_surface_laws.py` (37 tests, none added/removed) | 33 / 37 plain (4 fail) | **37 / 37 (exit 0)** plain and isolated |

### Picklist-exercising files in full (20 files)

| | before (negctrl batch) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 443 / 7 / 0 | **447 / 3 / 0** | 446 / 4 / 0 (+1 flake, see note) | **447 / 3 / 0** |
| failure-set diff vs before | — | exactly the 4 fixed | + the H flake | **exactly the 4 fixed** |

The after1 and after3 failsets are identical to each other
(G ×2 + the digest flake). The 3 remaining failures are G ×2
(living-chat-p2) plus the known time-of-day flake (see below).

**Flake investigated, not silently accepted:** the second after
batch showed one extra failure,
`test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
— the identical one-off slice 239/242 saw, same test, same
async `CardStore.save` race (cluster H). It is not a regression
from this slice — the test is in `test_living_chat_p2.py`,
untouched, and the mechanism is production's own fire-and-forget
save. The third after batch re-run (`runs/picklist_after3.*`)
is **447 / 3 / 0 with the failset diff vs before exactly the 4
fixed** — the test passes on re-run, so the flip is a one-off
timing flake in that async-save window, not a regression. It is
left as-is for a later slice.

**The digest time-of-day flake (not one of the 51).**
`tests.test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
fails in the negctrl batch and in all 3 after batches, and fails
alone at 05:48 UTC (`runs/alone_digest_alone.*`). It is the
pre-existing flake slices 244–246 documented: the test pins `now`
to noon today while the tick requires ≥5 posts in the last 6h
before `now` (`groups.py:1786-1788`, `window_s = 6 * 3600`); the
posts are timestamped at the real clock. These batches ran in the
small hours UTC, so it fails at this hour and passes after 06:00
UTC. It is in the before failset too, so the before→after diff is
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

| | slice 246 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 246's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 246's isolated after set |

Plain run: first attempt killed by a runtime restart at ~6m23s,
~20% through, with no summary and no junitxml — a partial run,
never reported as complete (kept as
`runs/social_after_plain_attempt1_partial.txt`); re-run from
scratch once per the guard, ~19m32s (1172.180 s), completed
cleanly. Isolated run: ~19m40s (1180.442 s), single attempt,
completed cleanly. No test flips in either direction — expected:
the touched file is not in the social 49 and no production code
changed. The 2 failures are the same G ×2 `cryptography`-missing
pair:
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

Plain + isolated ~6m08s combined, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_surface_laws.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix re-points a test
platform, re-pins three card literals and adds comments — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (run together
with `test_stale_numbers.py`: 9/9, exit 0 after the census
re-pin).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s247/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s247/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s247/tmp`.

- Exit code: **0**, single attempt, ~3m43s (223.101 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–246. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s247/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s247/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 605,
slice 246 left it at 603) grew by the suite's own recordings
from the required plain runs (synthetic `*.test` URLs from the
picklist batch, the YouTube fixture URL, archive.org, Boomplay
entries), left in place.

## Census

Regen was required: the fix adds 24 non-blank, non-comment
lines, so total lines moved 2,264,215 → **2,264,239**
(`nomorals/` 1,472,370 unchanged). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`tests/test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,239**, test functions **53,335**
(unchanged), test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,370, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The remaining 3 picklist-file failures** (cluster G from
  slice 242's triage, plus the digest flake): G ×2
  (living-chat-p2 — TestCardHost supersede-never-edits +
  TestRenderForms update-form pin). Cluster G is the
  next-largest fixable cluster. The picklist floor's ambiguous
  shapes (bare-title reposts, covers by a different artist)
  remain a behaviour decision for the owner — untouched by this
  slice.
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
  — fired once in this slice's after2 batch, cleared on the
  after3 re-run, same one-off async-save race as slices 239/242
  saw. A synchronous-flush or retrying assertion in that test
  would be the fix; not this slice's scope.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope.
- **Observed, not a failure:** the flow probe logs one DEBUG
  line, `expression fire(celebration) failed:
  RuntimeMediaMixin._celebrate_delivery.<locals>.<lambda>()
  missing 1 required positional argument: 'media_ref'` — a
  lambda-arity slip in the delivery celebration path. The
  delivery still completes (job delivered/sent True, file sent);
  no test asserts on it. Not this slice's scope; recorded here
  for a later slice.
- **Observed, not a failure:** the alone runs log a
  fire-and-forget DB warning, `INSERT OR REPLACE INTO
  play_download_jobs … table play_download_jobs has no column
  named requester` (in the negctrl run: `no such table:
  play_download_jobs`) — a schema drift in the job-persistence
  write. The in-memory job registry is unaffected (jobs collect
  and deliver); no test fails on it. Not this slice's scope.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_surface_laws.py` — ButtonHonesty tests re-pointed
  discord → telegram (the genuinely no-button platform) +
  comment; PresentationFlow `_ACK_STAGE` / `_CAPTION_TG` /
  `_CAPTION_WA` / `_FINAL_EDIT` literals added + the three flow
  assertions re-pinned to the designed card (66 insertions /
  10 deletions).
- `README.md` — census re-pin (total lines 2,264,215 →
  2,264,239; measured branch slice246 → slice247), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE247.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s247/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (picklist negctrl-before + after ×3 + surf negctrl +
  surf after plain/iso + targets alone before plain/iso + targets
  alone after plain/iso ×3 + digest alone + commerce before/after
  + stale/clock after + social plain (first attempt killed by a
  runtime restart at ~20%, partial kept) + social plain re-run +
  social isolated + neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`,
  `iso_home_*` / `iso_nmhome_*` (isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_added.txt` + `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_surface_laws.py`
  (negative-control restore source),
  `probe_f.py` / `probe_flow_tg.txt` / `probe_flow_wa.txt` /
  `probe_hon_tg.txt` / `probe_hon_dc.txt` (pristine-base probes),
  `gen_literals.py` / `literals.txt` / `verify_literals.py`
  (wire-string extraction + byte-identity check),
  `f_targets.txt` (the 4 target node ids),
  `tmp/` (pytest TMPDIR).
