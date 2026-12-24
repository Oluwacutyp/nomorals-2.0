# Wave 31 — suite campaign slice + queue root fixes (builder, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `e0c026c6`
(wave 30). Parallel builders edited the main tree (arena/
downloader/api/ladder), so the campaign ran on a snapshot
(`~/workspace/suite-runs-w31/snapshot` = `git archive e0c026c6`),
isolated env throughout (sandbox venv, `env -i`, isolated HOME).
No push, no real traffic from this builder. Owned files only —
arena/downloader/api/ladder untouched.

## Campaign slice

`scripts/suite_shards.py --root ~/workspace/suite-runs-w31/snapshot
--python ~/workspace/nomorals-sandbox/venv/bin/python
--out ~/workspace/suite-runs-w31/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 600`

**4/116 chunks, 88/2,816 files, executed 2,380, passed 1,849,
failed 7, errors 0, skipped 524, wall 761 s, exit INCOMPLETE**
(deadline stopped new chunks; in-flight finished; sibling builders
shared the box, so chunks ran slower than wave 30).
Resume: same command with `--resume` against the snapshot (or a
fresh snapshot of the integrated wave-31 tree — plan will mismatch
once fixes land, as in waves 23–30).

## Queue: 7 failed → 4 root-fixed, 3 classified (downloader sibling)

Reproduced standalone first: 6/7 deterministic, wave3 timing
passed standalone. After fixes, addressed + adjacent files
(hang_fix, gapfix_unified_scheduler, wave3_adoption,
idempotency_wiring_pass44, group_runtime_lanes, group_actors):
**84 passed, 0 failed**. No assertion weakened, nothing
quarantined.

### Product root fix: group-actor watchdog

- **hang_fix PumpWatchdogTest ×2** — two stacked roots.
  (1) `_process` now calls `_process_inner(message,
  _coalesce_hold=…)`; the test double took no kwargs, so every
  group turn TypeErrored before its body. Double now carries the
  contract (`**kw` pass-through); sibling lambdas in
  test_idempotency_wiring_pass44 fixed the same way, plus
  `_owner_chats` reads in partner/runtime.py are now
  getattr-guarded like `_owner_sender_ids` already was (bare
  runtime instances in that test).
  (2) The real product gap the signature fix exposed: group turns
  ride group lanes, bypassing the pump watchdog entirely — a
  wedged group actor silenced its group forever, unjournaled.
  `GroupTurnRuntime` now carries its own actor watchdog
  (`nomorals/agents/partner/group_runtime.py`): generation-tracked
  drainers, running-turn/queued-age stall detection (defaults
  mirror the pump watchdog, 600 s/10 s, `NM_GROUP_STALL_S` /
  `NM_GROUP_WATCHDOG_INTERVAL_S`, ≤0 disables), stack capture,
  `on_stuck` journal callback, replacement drainer on a dedicated
  thread (the wedged drainer holds its per-key lane slot, so a
  same-key executor job would queue behind the wedge), superseded
  drainer exits when its turn returns, `rescued` stat + actor
  gen/running-age in `stats()`. Partner runtime wires it with the
  pump stall threshold and journals rescues to the same
  `runtime.PartnerRuntime.pump_watchdog` failure-ledger site.
  New direct pin: `GroupActorWatchdogTest` in test_hang_fix
  (wedged turn → second turn served, stack journaled, rescued=1).

### Hermetic / contract test fixes (equal or stronger)

- **gapfix_unified_scheduler ×1**: ambient organ tick was
  rhythm-deferred in quiet hours (`failed == 0`, status
  `deferred`) — the pin passed or failed by time of day. Test now
  injects an always-fire rhythm; rhythm deferral itself stays
  pinned by `test_rhythm_deferral_applies`.
- **wave3_adoption ×1**: wall-clock bound
  (`elapsed < serial × 0.75`) measured host load under parallel
  builders (2.98 s, gate correct), not the gate. Repinned to the
  direct proof: provider peak == 2 exactly (2 public slots, owner
  reserve intact, not serial), queued_peak ≥ 10, plus a loose
  no-pathological-stall sanity bound. Standalone peak was 2/2/2
  across three trials, elapsed ~0.81 s.

### Queue remaining: 3, classified, not edited (downloader sibling)

- **ws4p5_download_artifacts ×3** — first downloads in the file
  land; later ones fail at the guard: "this link failed recently
  (site_error) — not re-fetched" for the shared fixture URL
  `https://cdn.test/song.mp3`. An earlier intentional-failure test
  in the same file poisons the guard's failure memory for that
  URL and the memory outlives the test (order-dependent within
  the file, deterministic standalone). Root is in downloader
  guard/failure-memory scoping or the file's fixture isolation —
  downloader sibling's surface (`nomorals/media/downloader.py`
  was being edited in parallel); left classified, not skipped,
  not blind-edited. Same family as wave-30's gapfix_cobalt ×4
  queue item for that owner.

## Files changed (suite slice)

Product: `nomorals/agents/partner/group_runtime.py`,
`nomorals/agents/partner/runtime.py` (watchdog wiring +
`_owner_chats` getattr guards).
Tests: test_hang_fix (+1 test), test_gapfix_unified_scheduler,
test_wave3_adoption, test_idempotency_wiring_pass44.
Docs: this file + `docs/SUITE_RUNTIME.md` wave-31 section.
Integrator note: +1 test function, no new test files from this
builder; counts need re-deriving after all wave-31 builders land.
No commit/push (integrator).
