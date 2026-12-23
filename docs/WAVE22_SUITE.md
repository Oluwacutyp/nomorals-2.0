# Wave-22 suite campaign (builder A)

Status: **NOT GREEN — campaign INCOMPLETE.** No green claim. The full
sharded run (CR-14) is still owed; this wave ran the next chunks on a
clean snapshot of base `d3138726`, root-fixed 35 of the 106 failures
found, and queues the other 71 by owner below.

## Campaign record

Clean snapshot: `git archive HEAD` → `~/workspace/suite-runs-w22/tree`
(shared tree had other builders in flight). Artifacts:
`~/workspace/suite-runs-w22/campaign/` (plan/campaign/failures JSON,
per-chunk log+junit+summary), runner log
`~/workspace/suite-runs-w22/campaign-run.log`. Python 3.12.3, venv
`~/workspace/nomorals-sandbox/venv`, scrubbed per-shard env (runner
contract), no integration, no credentials, no network.

```bash
python3 scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w22/tree \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w22/campaign \
  --shards 4 --parallel 2 --chunk-files 25 \
  --chunk-timeout 900 --deadline-seconds 1500
# resume (bisects the crashed chunk first, then continues):
python3 scripts/suite_shards.py \
  --root <clean-snapshot> --python <venv>/bin/python \
  --out ~/workspace/suite-runs-w22/campaign \
  --shards 4 --parallel 2 --chunk-files 25 \
  --chunk-timeout 900 --resume
```

Plan: 2,775 files, weight 56,929, 112 chunks. Run 2026-12-23
14:47–15:15 UTC, wall 1,730 s, exit 2 (INCOMPLETE). 6 chunks
attempted (143 files); 5 produced counts, 1 crashed (below).
Executed slice: **collected 3,497 = executed 3,497, passed 2,796,
failed 106, errors 0, skipped 595** (3.0% failure rate in slice;
595 skips are mostly mongo-rung params without mongod).

| chunk | files | collected=executed | passed | failed | skipped | wall |
|---|---|---|---|---|---|---|
| shard0-chunk000 | 22 | — (crash) | — | — | — | 603 s |
| shard0-chunk001 | 24 | 519 | 500 | 19 | 0 | 361 s |
| shard0-chunk002 | 24 | 578 | 569 | 9 | 0 | 500 s |
| shard0-chunk003 | 25 | 510 | 470 | 39 | 1 | 266 s |
| shard1-chunk000 | 22 | 850 | 358 | 12 | 480 | 797 s |
| shard1-chunk001 | 24 | 531 | 516 | 4 | 11 | 403 s |
| shard1-chunk002 | 24 | 509 | 383 | 23 | 103 | 334 s |

Slow files in slice (junit durations): `test_d15_delivery_records`
418 s/22 tests, `test_videogen_manim_presets` 162 s/39,
`test_memory_deep` 142 s/37, `test_learn_video` 68 s/27,
`test_devon_endpoints` 61 s/22, `test_content_pipeline` 60 s/15.
Runtime construction per test class is the dominant cost shape.

### Crashed chunk: shard0-chunk000 (segfault, no counts)

Exit −11 (SIGSEGV) at 603 s, 6 tests in. Reproduced in isolation:
`test_batchb_initiative_claims` (5) + first braindispatch test pass,
then `test_braindispatch_census::test_kind_census_reproduces` does
not finish within 100 s alone (435-row census over
`derived_needs_brain` AST derivation; faulthandler shows ~52 DB-agent
threads parked in `storage/db.py` waits and the main thread in native
code). Whether it is merely very slow under contention or wedged in
native derivation is not proven; either way it names itself now:
**runner fix** — `scripts/suite_shards.py` bisects a fresh crash
(status `error`, no junit) in the same invocation exactly like a
fresh timeout, single-file crash/timeout leaves are named in
`slow_files`, and the ledger records `error` vs `timeout`. Pinned by
`test_fresh_crash_bisects_in_same_invocation` (os.abort leaf named,
other files counted). On `--resume` this chunk bisects first.

## Root fixes landed by builder A (35 of 106)

All verified under isolated env
(`env -i HOME=…/nomorals-sandbox/home NM_HOME=…/nm-home-test
PYTHONDONTWRITEBYTECODE=1` venv python, `-p no:cacheprovider
-o addopts=`); exact results at the end.

- **Services bridge dead on every call (6)** — `nomorals/tools/
  services.py`: the four tools declared a `context` parameter, but
  `context=` is the registry's per-call override seam, never a tool
  parameter, so every call failed validation ("missing 1 required
  positional argument: 'context'"). Tools now read
  `registry.context` (the house pattern). Product bug, not a test pin.
- **Web tools capability grant (10)** — `tests/test_web_godtier.py`:
  bare registry is deny-closed; calls now grant exactly `net.out`.
- **Pulse missed-fire journal + stale doubles (4)** —
  `nomorals/agents/morning_pulse.py`: the skipped-ledger summary now
  names the slot (`morning pulse: missed: skipped — …`); the
  catchup-decision reason is slot-agnostic and the row no longer
  said which pulse was missed. Test: duck scheduler without native
  `ensure_job` (MagicMock auto-attr hid the add path), `run_slot`
  fake accepts/asserts `scope="owner"`.
- **Games engine failure ledger (7)** — `nomorals/games/engine.py`:
  25 silent `except Exception` sites accumulated since the pass-122
  pin now `record_failure("<fn>:<line>", e)` (fallbacks unchanged);
  `nomorals/tools/error_scan.py`: `record_failure`/`record_outcome`
  count as handling, and a `BaseException` handler that re-raises
  (rollback-then-raise) is not E102 (merely logging still is).
  Test doubles updated for `FencedMove` export, `_persist_stats`,
  room `revision`/`turn`/`last_activity`; score card NFKC-folded.
- **Player identity styled names (3)** — NFKC fold in assertions
  (chat design system renders styled unicode; identity logic was
  correct, rows already proved it).
- **NIE guard allow-list drift (1)** — 3 legitimate abstract seams
  added with live implementers (`GuessSongPartyBridge` ×2 →
  `DefaultGuessSongPartyBridge`; `godtier._Specialist.grade` →
  `DocumentationSpecialist`).
- **Computer provision Go toolchain (2)** — no Go on this host
  (isolated HOME hides the workspace toolchain): tests now pin the
  honest `ProvisionError("no Go toolchain…")` / `find_go() is None`
  contract when absent and the full build when present. Equal
  strength, no skip.
- **BrainEval scripted provider (1)** — `zero_cost = True`: the
  scripted provider spends nothing; without it the router's
  budget-required gate correctly refused dispatch and the case
  scored failed.
- **Claimed-once redirect copy (1)** — repinned at equal strength:
  owner gate named ("just for the owner") + `/help` pointer + real
  `/status` output still absent.

## Remaining queue (71) by owner — reported, not edited by A

- **Social/chat parity room-lane contract (48)** — the wave-21
  parity funnel wires a room sender into `handle_control`, so the
  reply is self-delivered via `gateway.send` and the return is `""`
  (artifact 10, goal_class 5, math_game 5) or, when the gateway
  double cannot deliver, the reply is replaced by "part 1/1 of the
  /… reply couldn't be delivered; the rest is held, not dropped"
  (anime 7, parity9_location_contact 7, gapfix_lookup_pivots 5,
  cross_search 4, travel_tracking/flight 4, d15_delivery_records 1).
  Reproduced alone on a clean snapshot (`test_artifact_command`:
  10 failed/6 passed, fresh env), so it is the base contract, not
  order pollution. Owner decision needed: either `handle_control`
  keeps the return-the-reply contract when no real delivery lane is
  wired (CLI/local/test gateways must not lose the reply), or every
  caller/test migrates to gateway-delivered assertions. Losing the
  reply text on a non-delivering gateway is the part that must not
  ship. Plus expf1 WhatsApp menu dispatch (3, same surface).
- **Media capability specs (7)** — gapfix_music_organs 5×
  `actor 'system' lacks 'fs.write'` (incl. read-shaped check/spec
  actions), run-chain no-backend honesty (1), ws4p2 video_explore
  trends `lacks 'net.out'` (1). Media owner: grant in tests or
  narrow the declared capability per action.
- **Economy/games (2)** — raid_drops: `GameEconomy.store` gone,
  unhashable dict in loot roll.
- **Storage sidecar registry (1)** — 14 modules open durable state
  without classification: agents/partner/group_actors,
  agents/phone_osint, autonomy/department, backup/department,
  community/companion_sync, community/member_registry,
  core/namespaces, goals/department, mesh/shard,
  scheduler/department, scheduler/migration,
  social/chat/notification_ledger, social/chat/route_router,
  vision/store. Classify in `nomorals/storage/sidecars.py` (several
  are other builders' in-flight areas — classify after they land).
- **Deployment endpoints (2)** — devon_endpoints: bad-url download
  503 vs 202; weather route 404 not in (200, 502, 503).
- **Singles (8)** — books_forge ActionableMessage vs str (1),
  proactive_delivery owner-chat set (1), play_progress_demonstrator
  stage honesty (2), d15p2 semantic dedup 1≠2 (1),
  presentation_ack quote chain m1≠q42 (1), rhythm timing under
  contention (owner wait 5.08 s vs <1 s pin — wall-clock pin, needs
  a clock seam, not a wider bound) (1), wave3 keyed-batch timing
  0.55 s vs 0.42 s bound under parallel load (1).

## Verification (exact results, isolated env, shared tree)

- `test_services_bridge + test_computer_provision +
  test_gapfix_missedfire`: **33 passed**.
- `test_web_godtier + test_engine_failures +
  test_player_id_identity`: 71 passed, 1 failed (scan remainder —
  then fixed by the 25-site ledger pass above).
- `test_engine_failures` alone after: **24 passed**.
- `test_wave21_suite_b + test_wave20_suite_shards`: **17 passed**
  (incl. new crash-bisection pin).
- `test_braineval + test_claimed_once_groups + test_nie_guard +
  test_web_godtier + test_player_id_identity`: **80 passed**.
- `test_error_scan + test_services_bridge + test_computer_provision
  + test_gapfix_missedfire + test_engine_failures +
  test_wave20_suite_shards + test_wave21_suite_b`: 94 passed,
  1 failed (`test_except_base_exception_is_error` — E102 exemption
  was too broad; narrowed to re-raise only), then
  `test_error_scan + test_engine_failures`: **45 passed**.

Until a campaign lands complete with executed == collected and zero
failures/errors: **not green, not claimed green.** Resume command
above; CI remains the realistic full-run venue.
