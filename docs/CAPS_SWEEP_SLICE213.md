# Caps sweep — slice 213: re-pin the group-command single-answer test to the bot

## What this slice did

Closes S5, the last single from slice 206's triage —
`tests/test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`.
The diagnosis (done on pristine base before any edit) refutes slice
206's "production bug (candidate)" classification: the group command
was never unanswered. It is answered exactly once, by the bot, and
the userbot's deferral resolves on the bot's proven answer. The
failing pin asserted the pre-gapfix192 claim-race outcome — the
userbot answering — which arbitration rule (3) deliberately ended
(Dec 8, `e6a9545e`). The test is re-pinned at greater strength to
the current deliberate contract: bot answers once, userbot defers
then stands down, sweep adds nothing. No production code is touched.
No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s213`, base `215433c5`
(slice 212 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s213/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The failure (at base, reproduced)

`tests/test_telegram_dm_loop.py` alone at base: **15 tests, 13 passed
/ 1 failed / 1 error**. The failure:

```
def test_group_command_answered_once_across_surfaces(split_homes):
    rt_b._process_inner(_group_msg("telegram", "/ping", "810"))
    rt_a._process_inner(_group_msg("telegram-personal", "/ping", "810"))
>   assert len(_texts(ad_b["telegram"])) == 1, _texts(ad_b["telegram"])
E   AssertionError: []
E   assert 0 == 1
tests/test_telegram_dm_loop.py:492: AssertionError
```

The 1 error is the known `NM_TEST_TMPDIR` leftover
(`test_group_bot_post_observation_resolves_deferral`, fixture env
gap — out of scope, untouched).

## Diagnosis (traced on pristine base, probe `probe_s5.py`)

The test's two runtimes: rt_a is the bot (`telegram-personal`,
`_bot_id` 888, `_operates_public_bot` True); rt_b is the bare
userbot (`telegram`, `_me_id` 4242, `_operates_public_bot` False).
One shared claims file, claims shared on both sides. The group
`/ping` (message id `810`, sender the owner) goes through
`PartnerRuntime._process_inner`
(`nomorals/agents/partner/runtime.py:1525`), whose command path
arbitrates via `_command_stands_down` → `_command_arbitration`
(`:7674`, `:8097`). What actually happens, step by step:

1. **rt_b (userbot) defers.** Rule (3) (`:8240+`): the group bot
   presence is unproven — rt_b's group-surface claim state is
   `{'bot_present': None, 'bot_admin': None, ...}` — and rt_b is
   provably not the bot, so arbitration returns `"defer"` before
   the claim race in rule (4) is ever reached. No claim is taken,
   nothing is sent, one peer deferral is registered
   (`pending_count() == 1`). The claim key both sides would use
   is the same (`telegram:-100123456789:810`), but the race never
   runs for rt_b.
2. **rt_a (bot) claims and answers.** Bot surfaces skip rule (3)
   (`_bot_skip`), rule (4) claims the key, handles `/ping`, and
   sends exactly one `pong` on `ad_a["telegram-personal"]`.
3. **rt_b's sweep stands down on the proven answer.** At +60 s
   the sweep finds the answer claim (`answer_stamp=dupfix6-p2`,
   log: `deferred /ping in telegram:-100123456789 already
   answered — standing down`), resolves the deferral
   (`pending_count() == 0`), and sends nothing.

So the room sees **exactly one answer, on the bot** — the
duplicate-replies principle (only the Telegram bot replies where
both exist) holds. None of the three shapes slice 206's task
hypothesised is what happens: the surfaces do not defer to each
other (the bot handles), no claim is taken-but-never-answered
(rt_b takes no claim; rt_a's claim is answered), and the
suppression (rt_b's defer) has a winner (rt_a's answer).

## Why the old pin is stale, and why no production fix is correct here

The old pin asserts the dupfix3-era race outcome: first surface
to process claims and answers. Rule (3) deliberately ended that
outcome for group commands on unknown presence
(`e6a9545e`, 2026-12-08, "Arbitration rule (3): admin=False is
not verified absence"): "the userbot answered group commands
while a member-but-not-admin bot was in the room — the
double-send shape". Unknown presence defers; only a verified
`bot_present is False` falls through to the race. That defer is
pinned, in the exact S5 state, by
`tests/test_arbitration_rule3_unknown_presence.py` (9 tests,
all passing at this base):

- `test_rule3_fully_unknown_still_defers` — no stamps at all
  (`bot_present` None, `bot_admin` None, the S5 state) —
  arbitration must be `"defer"`;
- `test_rule3_durable_admin_false_without_presence_intake_defers`
  — through intake, the userbot sends nothing and registers a
  deferral (`pending_count() == 1`);
- `test_rule3_durable_admin_false_without_presence_defers` and
  `test_rule3_bare_admin_stamp_without_presence_defers` — the
  same defer for the admin-only stamp shapes.

A production change that made the old pin pass — letting the
userbot race on unknown presence whenever claims are shared —
would flip those four pins and reintroduce the exact double-send
shape `e6a9545e` fixed. The task's own guard ("any neighbouring
double-reply test must still pass") forbids it, and the
duplicate-replies principle forbids the outcome (the userbot
answering a group command while the bot is in the room).

Two probes prove the pin/mechanism correspondence
(`probe_bcd.py`):

- **Race restored** (bot stamped verified absent,
  `bot_present: False`): the claim race decides, the userbot
  answers once, the bot stands down — **the old pin passes
  exactly**. The old pin is the race outcome, and it passes only
  when rule (3)'s guard is off.
- **Bot-less** (userbot alone, bot never processes): the userbot
  defers, and the sweep fails over at +60 s — the userbot
  answers once, deferral resolved. There is no silence hole
  even with no bot copy coming; the deferral is a wait, not a
  drop.

The file's own neighbour agrees on the surface:
`test_group_plain_text_answered_once_across_surfaces` (passing)
is answered by the **bot** (`ad_a` 1, `ad_b` 0, total 1) — the
conversational claim lets the first surface answer plain text,
while commands go through rule (3) to the bot. S5's expectation
that the userbot answers the command was the odd one out.

Classification (slice-186 way): **(a) the test pins a wrong /
incomplete expectation** — production is the right side. The
re-pin below is the fix, at the same strength as the old pin
and stronger (it also pins the deferral lifecycle).

## Fix

Test-only, one test (`tests/test_telegram_dm_loop.py`, 22 insertions /
4 deletions). The re-pinned test asserts the current deliberate
contract in full:

```python
rt_b._process_inner(_group_msg("telegram", "/ping", "810"))
assert _texts(ad_b["telegram"]) == []
assert rt_b._peer_deferral().pending_count() == 1
rt_a._process_inner(_group_msg("telegram-personal", "/ping", "810"))
assert len(_texts(ad_a["telegram-personal"])) == 1
assert "pong" in _texts(ad_a["telegram-personal"])[0]
assert _texts(ad_b["telegram"]) == []
rt_b._sweep_peer_deferrals(now=time.time() + 60)
assert _texts(ad_b["telegram"]) == []
assert len(_texts(ad_a["telegram-personal"])) == 1
assert rt_b._peer_deferral().pending_count() == 0
```

No assertion loosened: exactly one reply total is still
asserted, now with the answering surface pinned (the bot), the
userbot's deferral pinned at intake, and the sweep pinned to
add nothing. The docstring records why the old pin was wrong
and where the defer is pinned.

Negative controls (`neg_control.py`, replaying the new
assertions under two broken mechanisms — both fail, as required):

- **Bot suppressed** (rt_a's arbitration forced `"down"`):
  fails on `bot answers once, got []` — the pin tests the bot's
  answer, not a vacuous condition.
- **Race restored** (bot stamped verified absent): fails on
  `userbot silent at intake` — the pin tests the rule-(3)
  deferral, not just the final count.

## Before / after

### Target test alone

| | before | after |
|---|---|---|
| alone runs | fail (`assert 0 == 1` on the userbot) | **5/5 pass** |

### Own test file — `tests/test_telegram_dm_loop.py` (15 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped / error | 13 / 1 / 0 / 1 | **14 / 0 / 0 / 1** |

The 1 error is the pre-existing `NM_TEST_TMPDIR` leftover,
unchanged.

### Neighbouring single-sender pins — `tests/test_arbitration_rule3_unknown_presence.py` + `tests/test_gapfix192_double_reply.py` (29 tests)

| | before | after |
|---|---|---|
| passed / failed | 28 / 1 | **28 / 1 — identical** |

The 1 failure is the pre-existing
`test_bot_present_game_no_room_one_reply_bot_only` (fails alone
at base too, on a different mechanism — the /game failover
answers with a `read go …` document instead of the game list;
outside the social set, outside this slice's scope, recorded
below as an adjacent defect). The rule-3 file is 9/9 on both
sides.

### Social organ tests (49 files, slice-165 definition)

| | slice 212 after (isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1027 / 9 / 1 (+1 error) | **1028 / 8 / 1 (+1 error)** | **1028 / 8 / 1 (+1 error)** |
| failure set | 9 + 1 error | **s212-after minus exactly S5** (diff is the one S5 line) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and s212-after minus exactly S5 |

Plain run: 959 s (~16m), single attempt, completed cleanly.
Isolated run: first attempt killed by a runtime restart ~133 s in
(SIGTERM, no junitxml, 54-byte partial log of progress dots only —
per the guard it is not reported as a run). Retried once from
scratch with freshly wiped homes; the retry completed cleanly in
1181 s (~19m41s) and is the run reported above. Both attempts are
reported here honestly; no partial run is reported as complete.

No test flips in either direction; the failure set is exactly slice
212's 8 + 1 error in both runs (C2, G ×2, H, S1–S4, + the
`NM_TEST_TMPDIR` error).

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
| skip | `test_9_boomplay_search_live` | same |

## Ruff on the touched file

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_telegram_dm_loop.py` | clean | **clean** |
| `tests/test_no_direct_clock.py` | 2 errors (F401 unused `pytest` import, SIM114) | **2 errors, identical** — the diff is only a line-number shift on the SIM114 (864 → 870) below the re-pin |

No new ruff finding from this slice.

## Clock ratchet

The re-pin adds one `time.time()` call — the +60 s sweep in the
re-pinned S5, the same injected-time shape as the DM test's sweep
(`:466`) and the error test's (`:533`) — so the baseline for
`tests/test_telegram_dm_loop.py` is re-pinned 4 → 5
(`tests/test_no_direct_clock.py`, 7 insertions / 1 deletion,
comment stating the reason). After the re-pin,
`tests/test_no_direct_clock.py` fails only on the pre-existing
drift — `tests/test_games_economy_branch.py: 11 direct clock
reads, above baseline 9` — exactly its base state; that drift is
NOT re-pinned here (slice 212's note, out of scope for this
slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s213/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s213/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s213/tmp`.

- Exit code: **0**, single attempt, ~229 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`, `disk: 56.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–212. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s213/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s213/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was needed: no `.py` file and no test was added or removed
(test count 53,322, test files 2,561, unchanged), but the re-pin
adds 18 non-blank, non-comment lines (docstring + assertions),
moving `total_lines` 2,263,628 → 2,263,646 — and
`tests/test_stale_numbers.py` failed after the fix until the
regen. Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: README
(3 spots) + `docs/SUITE_RUNTIME.md` updated to 2,263,646
non-blank lines, measured 2026-12-20 on
`feat/games-classes-improve-slice213`, in the same commit; no
`.py` file added/removed between regen and commit. The later
ratchet re-pin is comment-only, so no count moved again.
`tests/test_stale_numbers.py` **7/7** after (also 7/7 at base).

## Leftovers

The remaining social-organ failures, by slice 212's leftover
table minus S5 (fixed here): **8 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 4 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`) |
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

Adjacent defect found by this slice, not fixed here:

- `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base: the /game failover answers with a
  `read go 8d4f0507a7de` document instead of the game list
  (`'games — start one with /game' not found`). Not in the
  social organ set; a different mechanism from S5.

Slice 212's ratchet-drift note, unchanged:
`tests/test_no_direct_clock.py` fails at base on
`tests/test_games_economy_branch.py` (11 direct clock reads vs
baseline 9) — a later slice owns that drift.

## Files changed

- `tests/test_telegram_dm_loop.py` — S5 re-pinned to the current
  deliberate contract (bot answers once; userbot defers, then
  stands down; sweep adds nothing; 22 insertions / 4 deletions).
- `tests/test_no_direct_clock.py` — ratchet baseline for
  `test_telegram_dm_loop.py` re-pinned 4 → 5 for the one added
  sweep clock read (7 insertions / 1 deletion, comment only
  besides the count).
- `README.md` + `docs/SUITE_RUNTIME.md` — census regen
  (total_lines 2,263,628 → 2,263,646, measured 2026-12-20 on
  slice213).
- `docs/CAPS_SWEEP_SLICE213.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s213/` —
  `probe_s5.py` + `probe_s5.log` (base trace: userbot defers,
  bot answers once, sweep stands down) + `probe_bcd.py` /
  `probe_bcd.log` (race-restored old pin passes; bot-less
  failover; plain-text group answered by the bot) +
  `neg_control.py` / `neg_control.log` (bot-suppressed and
  race-restored controls both fail the new pin),
  `run_social.sh` / `run_n9.sh` (repeat runners), `failset.py`
  (junitxml extractor), `social_files.txt` (organ file list),
  `s212_failset.txt` (slice 212's after-set), `runs/`
  (`file_before/after` `.txt/.xml`, `rule3_before/after` +
  `gapfix192_alone_before` `.txt/.xml`, `social_after_plain/
  after_iso` + `*_failset.txt`, `neighbours9_after_plain/
  after_iso` `.txt/.xml`), `ruff/` (base blobs + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 7 moved files), `tmp/` (pytest TMPDIR).
