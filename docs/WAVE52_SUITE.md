# Wave 52 — Suite queue 45 root-fixed + campaign resume

Base `64e92846` (wave 51). Queue reproduced isolated first
(env -i, sandbox venv `~/workspace/nomorals-sandbox/venv`,
separate HOME/NM_HOME/TMPDIR): 44 of the 45 recorded failures
reproduced whole-file; `test_fresh_timeout_bisects_in_same_
invocation` passed unloaded and failed in the campaign under
parallel load (startup race, below). Snapshot isolated from
concurrent builders (`git archive HEAD` to
`~/workspace/suite-runs-w52/snapshot` + this builder's files
overlaid), frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`), `--shards 6
--parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 480 --resume`, sandbox venv.
**VERDICT INCOMPLETE — NOT GREEN: 72/156 chunks, 1,047/2,279
files, 22,095 executed, 21,526 passed, 367 failed, 28 errors,
174 skipped, 628s wall** (was 68/156, 991 files, 20,913
executed, 374 failed, 15 errors). Full-suite green remains
owed and is not claimed. shard0-chunk021's bisected leaves
re-ran with the parity/games fixes: 295 executed, 295 passed,
0 failed (chunk still records timeout from its hung leaf).
New chunks: shard2-chunk019 (5 failed), shard0-chunk024
(4 failed + 13 errors, staged_set), shard0-chunk025
(1 failed), shard2-chunk020 (3 failed). Post-plan test files
belong to the next campaign.

## Queue 45 root-fixed (not quarantined)

- **browser_solved 2** (takeover returned `stop`, no audit):
  the H-28 public-base gate now refuses to issue a loopback
  takeover link when no public base is configured, so grant
  creation raised and the handler stopped honestly. Fixtures
  configure a public `base_url`; the fail-loud gate stands.
- **wave21_suite_b 1** (passed=1 of 3 in campaign): the 2s
  chunk budget is below interpreter+pytest startup on a loaded
  box, so passing leaves timed out before collection. Budget
  raised to 10s (the 30s sleeper still times out at every
  bisection level); bisection logic unchanged.
- **smallmodels_phase2 13**: 11 training legs need the real
  sklearn estimators, absent in the sandbox venv — named skip
  carrying the backend's own unavailable reason (they run in
  full where sklearn exists). The backends pin now reports
  each backend's real state on this box instead of assuming
  sklearn/lightgbm present and xgboost/catboost absent. The
  XTTS pin accepts the earlier honest wall (voice not in the
  catalogue — clone it first) alongside the TTS-backend wall.
- **wave8_community 4**: `member_registry`, `companion_sync`
  and `tenancy` landed on disk without org-chart ownership, so
  modules-covered QA/health/self-test failed. Registered in
  `MODULES`, a new `member-roster` specialist owns the roster
  pair, `policy-registry` owns tenancy, two capabilities added
  (`roster_sync_identity`, `tenancy_principals`), package
  `__all__` completed, count pin 44.
- **contentops_edit 2**: `caption_pop`/`drop_flash` joined
  EFFECTS needing `words=`/`beats=`; the parametrized leg now
  supplies them (mirroring test_edit_engine).
- **registry_failures 1**: new batch code swallowed exceptions
  the error scanner rightly flagged — invalid batch-width env
  now warns by name, sizing fallbacks log debug with
  `exc_info`, and `call_many` catches `Exception` (isolation)
  instead of `BaseException` (KeyboardInterrupt/SystemExit
  propagate). No new scanner exclusions.
- **parity_g2 14**: personal commands typed in a contact DM
  or group are private-laned with a pointer — the rig's
  default WhatsApp chat was a contact DM, so direct-reply pins
  read pointers. Rig defaults to the owner's self-chat
  (direct-reply law); group-origin `/leave` legs pin pointer
  in the room + real answer in the private lane (fake TG send
  leg added); bare `/joinlink` pins the arity usage +
  next-message capture instead of the retired /help pointer.
- **games_spine 6**: bare actor labels mint no grant
  (deny-closed, wave-51 family) — owner leg carries
  `CapabilitySet.all()`, outsider leg exactly the public
  `social.play` grant. Unknown-game now pins the typed Err
  the registry lifts from `{"ok": False}`.
- **gapfix_mission_render 1**: `ensure_job` returns a status
  dict copy, never the stored row (slice 59/66 contract);
  pin asserts created/unchanged/updated + same id, not `is`.
- **caps_slice30 1**: `env_var_path` returned the `direct:`
  marker for direct-read keys, so `NM_MASTODON_TOKEN` read as
  a mapped setting. Direct keys have no Settings field:
  `env_var_path` is None, `direct_env_consumer` names the
  module. The .env.example guard now uses the mapped-or-direct
  law.

## Tests

`tests/test_suite_queue_laws.py` (5 tests, domain-named) —
direct env key both sides, games bare-actor denial vs public
grant, invalid batch-width env logged, call_many isolation/
alignment, community org-chart ownership. Queue files whole +
pins + config neighbours (config_env, config_mapping,
wave44_suite, deadthings_jobs), isolated: **all passed, 11
named sklearn skips** (248s). Note: recorded campaign totals
still carry pre-fix failures inside frozen chunk summaries
(shard2-chunk016/018, shard0-chunk022/023) until those chunks
re-run in a future campaign; shard0-chunk021 already re-ran
clean. The isolated whole-file runs are the proof for this
wave.

## Owed (named, not claimed)

84 chunks remain in the frozen record. New queue from this
resume (recorded, not fixed this wave): shard2-chunk019
bot_menu_session 4 + wave32_platform catalog counts 1;
shard0-chunk024 d18p5_cancel_receipts 1, research_loop 2,
staged_set 1 failed + 13 errors; shard0-chunk025
batchc_recoverability 1; shard2-chunk020 ws3p6_content_cell
3. The recorded 367-failure + 28-error queue beyond that
(most earlier classes root-fixed in waves 41–52, recorded
until their chunks re-run); next campaign must include the
post-plan test files; sklearn training legs owed a run on a
box with sklearn; full-suite green. Nothing here is green at
suite scale and nothing is claimed green.
