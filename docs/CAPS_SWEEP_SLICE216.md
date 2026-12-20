# Caps sweep — slice 216: register the 44 unregistered producer publish sites

## What this slice did

Closes single S1, the largest remaining single from slice 206's
triage — the producer-census drift: 44 inventory problems (41
unregistered `.publish` call sites + 3 stale rows) in
`nomorals/agents/notify_producers.py`. Every site was read at its
call site and classified honestly from its receiver: 30 are genuine
`Notifier.publish` call sites and go in `PRODUCER_SITES` with their
AST-derived posture and a producer class; 11 are not Notifier
publishes and go in `EXCLUDED_SITES` with a reason — including a
new `local-store` reason for the three publish-shaped calls that
persist a record to a local store instead of reaching the Notifier.
The 3 stale `Scheduler._execute` rows went stale when the method
was renamed `_execute_claimed`; they are replaced by rows for the
renamed method with the same class/posture — no live entry moved
or was renamed. `validate_inventory` is now `[]` and the census
stands at 104 producers + 84 excluded = 191 sites.

Worktree `~/workspace/nomorals-2.0-gc-s216`, base `a93ef29d`
(slice 215 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s216/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

`ProducerCensusTests::test_census_validates_clean_and_unmoved`
(`tests/test_d15_delivery_records.py:622`) failed with
`AssertionError: Lists differ: ['unregistered publish site:
nomorals/agents/arena_researcher/loop.py ArenaResearcher.tick #0
.publish', …] != []` — "First list contains 44 additional
elements." A direct probe of `validate_inventory` on base broke
the 44 down: **41 unregistered sites + 3 stale rows**. Slice 206
reported "44 unregistered sites" from the same failure text; the
44 is the problem count, of which 3 are stale rows, not new sites:

- The 3 stale rows are `Scheduler._execute` #0/#1/#2 — the method
  was renamed `_execute_claimed` (which holds the same three
  publish calls, now unregistered #0/#1/#2). The rename happened
  between the d15 pin and this slice; the old rows no longer
  match any scanned site.
- The 41 unregistered sites are the drift: production added 41
  publish-shaped call sites since the d15 pin with no inventory
  row. Full list captured in
  `~/workspace/cap-sweep-scratch/s216/unregistered_base.txt`.

### The count pins had to move with the census — read this first

The test also pins the census totals (`producers == 77`,
`excluded == 73`), and `tests/test_d15p1_report_candidates.py`
pins the same totals plus the full `by_posture` dict. Registering
rows alone cannot keep those pins: the inventory's own rules
force the classification — a call whose receiver IS the Notifier
cannot be excluded (every exclusion reason names a non-Notifier
receiver), and 30 of the 41 sites are direct `Notifier.publish`
calls. The only classification that preserves 77/73 would put
only the 3 `_execute_claimed` sites in producers and bulk-exclude
27 genuine Notifier publishes — exactly the bulk-exclusion the
slice brief forbids, and a lie about what the code does. So the
two count pins are re-pinned to the new honest totals at the same
strength (exact equality, 104/84), with the `by_posture` pin in
`test_d15p1_report_candidates.py` re-pinned the same way
(34/63/7); the `validate_inventory == []` assertion — the pin
with the teeth — is untouched, no existing row was moved or
renamed (the 3 stale rows are deleted only because their call
sites no longer exist), and no assertion was loosened. This is the
census update the module docstring prescribes ("add the new call
site, then add one row … in the same change") and the same
re-pin-at-the-same-strength practice slice 206 used for stale
pins. The alternative — leaving S1 failing to preserve a d15
total that production has outgrown — would defeat the slice.

## Classification — all 41 sites + 3 stale rows

Each site was read at its call site. For the 15 `run_*_tick_once`
jobs the `notifier` parameter is wired `notifier=Notifier(context)`
at the tool layer (`nomorals/tools/autonomy.py`, 34 such wirings
in the repo, e.g. the learn-due and price-history tick tools;
identity via `tools/identity_standalone.py`, distill via its
`_distill_tick_tool`); `Scheduler.notifier` is built as
`Notifier(context, gateway=gateway)` (`scheduler.py:1066`).
Posture is the AST-derived one (an explicit `alert_hints=`
keyword ⇒ hinted, else unhinted; no `**kwargs` forwarder among
the 41). One correction during the work: `_finish_detached` was
first written unhinted from a truncated read — the call carries
`alert_hints=` at `scheduler.py:5230`, past the first window —
and `validate_inventory` caught it as posture drift; the row was
fixed to hinted and the inventory re-validated to `[]`.

### Producers (30) — `PRODUCER_SITES`

| # | Site (file:line) | Publishes | Class / posture |
|---|---|---|---|
| P1 | `agents/arena_researcher/loop.py:418` `ArenaResearcher.tick` | `Notifier(ctx).publish("arena_researcher", …)` — ranked proposals filed | research / hinted |
| P2 | `agents/marketdesk/signals.py:215` `SignalEngine.publish` | `self.notifier.publish("marketdesk", …)` — market-desk signal | trading / unhinted |
| P3 | `agents/partner/runtime.py:5338` `PartnerRuntime.start._notify_owner` | `Notifier(ctx, gateway).publish(kind, …)` — boot autonomy owner note | partner / unhinted |
| P4 | `agents/partner/runtime_games.py:6727` `RuntimeGamesMixin._game_send_failed` | `Notifier(ctx, gateway).publish("game", …)` — game reply send-blocked | partner / unhinted |
| P5 | `agents/scheduler.py:1811` `Scheduler._note_tick_query_failure` | `self.notifier.publish("schedule", …)` — tick query failing | job / unhinted |
| P6 | `agents/scheduler.py:3214` `Scheduler._dependency_ok` | `self.notifier.publish("schedule", …)` — job blocked by deleted dependency | job / hinted |
| P7 | `agents/scheduler.py:5221` `Scheduler._finish_detached` | `self.notifier.publish("schedule", …)` — detached job completion | job / hinted |
| P8 | `agents/scheduler.py:5562` `Scheduler._execute_claimed` #0 | `self.notifier.publish("schedule", …, doc=report_doc)` — claimed job report | job / unhinted |
| P9 | `agents/scheduler.py:5582` `Scheduler._execute_claimed` #1 | `self.notifier.publish("schedule", …, alert_hints=…)` — failed job | job / hinted |
| P10 | `agents/scheduler.py:5595` `Scheduler._execute_claimed` #2 | `self.notifier.publish("schedule", …, body)` — job summary | job / unhinted |
| P11 | `autonomy/presence.py:957` `deliver_pending_surfaces.notify_fn` | `Notifier(ctx).publish("presence", …)` — pending presence surfaces | system / hinted |
| P12 | `commerce/price_history.py:1335` `run_price_history_tick_once` | `notifier.publish("price_history", …)` — price alert | finance / unhinted |
| P13 | `identity/service.py:623` `run_identity_expiry_tick_once` | `notifier.publish("identity-expiry", …)` — expiring identity documents | system / unhinted |
| P14 | `learn/jobs.py:91` `run_learn_due_tick_once` | `notifier.publish("learn_due", …)` — flashcards due | system / unhinted |
| P15 | `legacy/jobs.py:136` `run_legacy_watch_tick_once` | `notifier.publish("legacy_watch", …)` — dead-man's-watch check-in | system / unhinted |
| P16 | `legal/jobs.py:209` `run_portfolio_tick_once` | `notifier.publish("legal", …)` — contract obligations | system / unhinted |
| P17 | `legal/jobs.py:234` `run_regulatory_tick_once` | `notifier.publish("legal", …)` — regulatory change | system / unhinted |
| P18 | `media/film_sources.py:1585` `run_offer_reconcile_tick_once` | `notifier.publish("offer_change", …)` — title newly listed | media / unhinted |
| P19 | `research/paper_records.py:639` `run_paper_feed_tick_once` | `notifier.publish("paper_feed", …)` — new papers on a topic | research / unhinted |
| P20 | `reviews/jobs.py:172` `run_weekly_review_tick_once` | `notifier.publish("weekly_review", …)` — weekly review digest | briefing / unhinted |
| P21 | `security/av_sweep.py:225` `run_av_sweep_tick_once` | `notifier.publish("av_sweep", …)` — antivirus sweep result | system / unhinted |
| P22 | `security/breach.py:410` `run_breach_watch_tick_once` | `notifier.publish("breach_watch", …)` — new breach on a watched address | system / unhinted |
| P23 | `sources/watchtower.py:899` `run_watchtower_tick_once` | `notifier.publish("watchtower", …)` — watched target down | system / unhinted |
| P24 | `tools/autonomy.py:2467` `_route_brain_event` | `Notifier(ctx).publish("immune", …)` — immune event | system / unhinted |
| P25 | `tools/scheduling.py:301` `register._tick._run._go` | `_scheduler(registry).notifier.publish(…)` — tick alerts via the canonical scheduler | job / unhinted |
| P26 | `training/distill_driver.py:612` `_run_once` | `notifier.publish("training", …)` — distilled adapter promoted | system / unhinted |
| P27 | `travel/refresh.py:514` `run_airport_refresh_tick_once` | `notifier.publish("airports_refresh", …)` — airport dataset refresh failed | system / unhinted |
| P28 | `travel/tracking.py:1269` `run_flight_track_tick_once` | `notifier.publish("flight_track", …)` — flight alert | system / unhinted |
| P29 | `travel/watchers.py:986` `run_price_watch_tick_once` | `notifier.publish("price_watch", …)` — fare drop | system / unhinted |
| P30 | `visuals/idle.py:221` `run_visual_idle_tick_once` | `notifier.publish("visual_idle", …)` — idle nudge for an open item | system / unhinted |

Class notes: no module claims two classes (checked by
`validate_inventory`'s own rule). `reviews` is briefing — a
weekly digest delivered to the owner, the same shape as the
morning-briefing producers. `price_history` is finance — a
money alert, alongside the finance alert/digest producers.
`runtime_games` is partner — the partner runtime notifying the
owner. Everything else unclassified is system, the generic
system-domain producer class.

### Excluded (11) — `EXCLUDED_SITES`

| # | Site (file:line) | Why it is not a Notifier publish | Reason |
|---|---|---|---|
| X1 | `agents/marketdesk/desk.py:165` `MarketsDesk.run_signals` | `self.signals.publish(…)` — `SignalEngine.publish` (P2 above); the engine hop forwards to the Notifier site inventoried at P2 | engine-hop |
| X2 | `agents/partner/runtime_expression.py:2611` `RuntimeExpressionMixin._plugin_card` | `host.publish(card, chat)` — living-card host publish, cards not alerts | card-host |
| X3 | `agents/watcher.py:527` `WatchLoop._emit_tick_event` | `global_bus.publish(Event("watch.tick.completed", …))` — internal bus | event-bus |
| X4 | `games/table.py:268` `sync_table_card_queued` | `host.publish(card, chat)` — living-card host, same shape as the already-excluded `sync_table_card` | card-host |
| X5 | `media/contentops/studio.py:828` `StudioRunner.publish_video` | `publisher.publish(video_path, …)` — the injected YouTube publisher posts a video | platform-publisher |
| X6 | `media/mocap/kinect_bridge.py:213` `BvhPlaybackProducer.load_take` | `self.publish()` — the class's own `publish` writes the take as a `skeleton` snapshot to its store (`_store.write`, `:232-248`), never the Notifier | local-store (new) |
| X7 | `media/mocap/kinect_bridge.py:230` `BvhPlaybackProducer.add_frame` | Same own-`publish` → snapshot-store write | local-store (new) |
| X8 | `organs.py:181` `emit` #0 | `bus.publish(…)` — the persisted organ bus | event-bus |
| X9 | `organs.py:186` `emit` #1 | `bus.publish(…)` — same bus, sqlite-mirrored emit | event-bus |
| X10 | `sync/producers.py:223` `publish_from_context` | `producer.publish(context, ns)` — dispatches each registered organ sync producer, whose `publish` writes organ state into its namespace store (change-only); no Notifier hop | local-store (new) |
| X11 | `voice/livekit_call.py:2056` `LiveKitVideoSession._journal` | `bus.publish(Event(…))` — journal onto the event bus; the fourth `_journal` event-bus exclusion alongside guardrails, prompt_compiler, livekit_call | event-bus |

`local-store` is a new `EXCLUSION_REASONS` entry: "publish-shaped
call that persists a record to a local store (snapshot/namespace),
never reaching the Notifier". None of the seven existing reasons
fits X6/X7/X10 — they are not the event bus, not a card host, not
a platform publisher, and not an engine hop (nothing forwards to
a Notifier site). The `sync/producers.py` dispatch is classified
at the site itself: if a registered producer's own callable ever
called `Notifier.publish`, the scanner would flag that call at
its own site.

### Stale rows removed (3)

| Row | Why stale |
|---|---|
| `Scheduler._execute` #0 (job / unhinted) | Method renamed `_execute_claimed`; replaced by P8, same class/posture |
| `Scheduler._execute` #1 (job / hinted) | Same; replaced by P9 |
| `Scheduler._execute` #2 (job / unhinted) | Same; replaced by P10 |

## Fix (file:lines)

- `nomorals/agents/notify_producers.py` — `EXCLUSION_REASONS`
  gains `local-store`; `PRODUCER_SITES` gains the 30 rows above
  (path-ordered, in place) and loses the 3 stale `_execute` rows;
  `EXCLUDED_SITES` gains the 11 rows above (path-ordered, in
  place); the tables comment records the slice-216 re-census and
  the new totals. 49 insertions / 3 deletions in this file
  (65 insertions / 16 deletions across the three code/test files;
  see Files changed).
- `tests/test_d15_delivery_records.py:622-633` — the S1 test's
  count pins re-pinned 77 → 104 / 73 → 84 with the comment
  rewritten to the slice-216 census; the
  `validate_inventory(REPO_ROOT) == []` assertion is untouched.
- `tests/test_d15p1_report_candidates.py:112-120` — the same
  totals re-pinned (104/84) and `by_posture` re-pinned to
  `{"hinted": 34, "unhinted": 63, "forwarding": 7}`; the
  `test_inventory_is_exact_over_the_repo` assertion and the
  `by_class` mission/internal pins (7/3, unchanged) are untouched.
- `README.md` + `docs/SUITE_RUNTIME.md` — census re-pin (see
  Census).

New census: producers 104, excluded 84, total sites 191.
`by_posture`: hinted 34, unhinted 63, forwarding 7. `by_class`:
system 42, partner 16, briefing 11, job 8, mission 7, research 6,
trading 5, finance 4, internal 3, media 2.

## Before / after

### Target test

| | alone (before) | alone (after) | d15p1 inventory tests (after) |
|---|---|---|---|
| result | **fail** — `Lists differ: […] != []`, "First list contains 44 additional elements" | **pass** (1/1) | **pass** (3/3: exact, counts, planted-producer) |

Negative control: the fixed `notify_producers.py` was saved to
scratch, the base blob was written over it with
`git show a93ef29d:nomorals/agents/notify_producers.py` (never
`git stash`), and S1 was re-run — **it fails again with the
identical failure text** ("First list contains 44 additional
elements", first extra element the arena_researcher site; the
before and negctrl failure texts are byte-identical). The fixed
file was then copied back and the diff re-verified as exactly the
three-file change. The inventory rows are what flip the test, not
the re-pinned totals: with the base inventory restored the test
fails on the `validate_inventory` assert before ever reaching the
count pins.

### Touched files in full — `test_d15_delivery_records.py` + `test_d15p1_report_candidates.py` (33 tests)

| | before (base blobs) | after |
|---|---|---|
| passed / failed | 31 / 2 | **33 / 0** |

The 2 before-failures are S1 and
`TestProducerInventory::test_inventory_is_exact_over_the_repo`
(the same 44 problems); `test_census_counts` passed at base on
the d15 totals. Before counts were taken by restoring all three
files to their base blobs via `git show`, running, and copying
the fixed files back — no stash.

### Social organ tests (49 files, slice-165 definition)

| | slice 215 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1030 / 6 / 1 (+1 error) | **1031 / 5 / 1 (+1 error)** | **1031 / 5 / 1 (+1 error)** |
| failure set | 6 + 1 error | **s215-after minus exactly S1** (the diff is the one S1 line; the s216 failset extractor prefixes a header line, so the diff shows that header too) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and s215-after minus exactly S1 |

Plain run: 1196 s (~19m56s), single attempt. Isolated run:
1172 s (~19m32s), single attempt. Counts are from the junitxml
(the plain `.txt` ends on the short FAILED summary with no
trailing totals line; the xml is authoritative). No test flips in
either direction; the remaining failure set is exactly slice
215's 5 + 1 error (G ×2, S2–S4, + the `NM_TEST_TMPDIR` error).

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

## Ruff on the touched files

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply; production file checked
directly from inside the worktree):

| file | base | after |
|---|---|---|
| `nomorals/agents/notify_producers.py` | clean | **clean** |
| `tests/test_d15_delivery_records.py` | clean | **clean** |
| `tests/test_d15p1_report_candidates.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix registers inventory
rows and re-pins census totals — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state after the fix is
exactly its base state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads, above
baseline 9` — slice 212's note, out of scope for this slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s216/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s216/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s216/tmp`.

- Exit code: **0**, single attempt, ~229 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (Devon runs on the scripted mock
  provider) and the native-libs-not-built INFO lines
  (pure-Python fallbacks).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–215. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s216/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 6 test files into the real home — the failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s216/realhome_leaked/`. Final diff
vs the before snapshot: nothing but the transient
`claims.db-shm` / `claims.db-wal` sidecars, which flicker with
SQLite checkpointing — the real home is otherwise exactly as it
was.

## Census

Regen was required: the fix adds non-blank lines, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs`
(`'2,263,714 non-blank' not found`, README still pinned
2,263,675). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,675 → **2,263,714** (+39), lines in `nomorals/` 1,472,322 →
**1,472,361** (+39). Test functions 53,322, test files 2,561,
total files 5,868, `nomorals/` files 3,280 — all unchanged.
README.md updated in 3 spots and `docs/SUITE_RUNTIME.md` updated
(branch `feat/games-classes-improve-slice216`, same date
2026-12-20) in the same commit; no `.py` file was added or
removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

S1 is now closed. The remaining social-organ failures, by slice
215's leftover table minus S1: **5 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| Singles | 3 | S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`) |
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

Slice 212's ratchet-drift note, unchanged:
`tests/test_no_direct_clock.py` fails at base on
`tests/test_games_economy_branch.py` (11 direct clock reads vs
baseline 9) — a later slice owns that drift.

Adjacent defect found by slice 213, not fixed here:

- `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base: the /game failover answers with a
  `read go 8d4f0507a7de` document instead of the game list
  (`'games — start one with /game' not found`). Not in the
  social organ set; a different mechanism from S5.

## Files changed

- `nomorals/agents/notify_producers.py` — 30 producer rows, 11
  excluded rows, 3 stale rows removed, `local-store` reason
  added, tables comment updated (49 insertions / 3 deletions
  in this file).
- `tests/test_d15_delivery_records.py` — S1 count pins re-pinned
  77 → 104 / 73 → 84.
- `tests/test_d15p1_report_candidates.py` — census counts and
  `by_posture` re-pinned to the slice-216 totals.
- `README.md` — census re-pin, 3 spots (2,263,714 /
  1,472,361 lines; branch slice216).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice216).
- `docs/CAPS_SWEEP_SLICE216.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s216/` —
  `unregistered_base.txt` (the 41-site scan at base),
  `validate_base.txt` / `validate_after.txt` (44 problems → `[]`),
  `sites.py` + `sites_context.txt` (call-site contexts for all
  41), `s1_before/after/negctrl` `.txt/.xml`,
  `touched_before/after` `.txt/.xml`, `fixed/` (fixed files saved
  for the before-run restore) + `fixed_notify_producers.py`
  (negative-control restore), `stale_after` /
  `stale_after_regen` `.txt/.xml`, `regen_after.txt`,
  `run_social.sh` / `run_n9.sh` (repeat runners), `failset.py`
  (junitxml extractor), `social_files.txt` (organ file list),
  `runs/` (social + neighbours runs + failsets),
  `ruff/` (base blobs + `ruff_compare.txt`),
  `doctor.log` (exit code, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `tmp/` (pytest TMPDIR).
