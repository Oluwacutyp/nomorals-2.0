# Wave 36 — suite campaign slice (builder A, 2026-12-23)

Base `734b7d26`. Campaign on a snapshot (`git archive 734b7d26`
→ `~/workspace/suite-runs-w36/snapshot`), isolated (sandbox venv,
`env -i`, isolated HOME/NM_HOME/TMPDIR per shard via the runner),
`--shards 6 --parallel 3 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 720`.

Advance, not replay: `--files-from` = wave-35 todo minus the 112
files wave 35 executed, plus the 3 new wave-35 test files.
Plan 2,543 files / 174 chunks. Result: **11/174 chunks done,
154/2,543 files, executed 3,393, passed 3,233, failed 46,
errors 0, skipped 114, wall 839 s, exit 2 INCOMPLETE — suite
NOT GREEN, not claimed green.** (More files/executed than wave
35's 112 / 2,382: smaller chunks lose less to the deadline.)
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w36/campaign --files-from
~/workspace/suite-runs-w36/files-todo.txt --shards 6 --parallel 3
--chunk-files 15 --chunk-timeout 600 --resume`.

## Queue 46 — all root-fixed (17 files)

Product fixes:

- **Gateway dropped authored buttons for `**kwargs` adapters
  (motivation buttons 1 + siblings).** `_send_one_chunk`'s
  declared-only signature check meant `send(chat, text, **kw)`
  adapters never received buttons — nor fresh / output_kind /
  output_meta / origin_command / mentions / buttons_form. One
  `_send_accepts` helper now treats `**kwargs` as accepting.
- **Broadcast abort contract (social 1).** Pace-0 parallel
  fan-out sent everything before the first failure landed, so
  `stop_on` could never abort. Pace-0 with `stop_on` set runs
  the sequential abort path; fan-out remains for `stop_on=0`.
- **Room community root split (sibling 2).** `/cgroup` roots in
  `community_dir/themed_groups`; `/room` checked a bare
  `GroupStore()` under `~/.devon`, so a deployment community was
  "no such community". `_control_room` now roots both the room
  store and the group store in `community_dir` when set.
- **Scheduler lane starvation crashed catch-up (scheduler 2).**
  `PriorityLaneExecutor` creation raising `can't start new
  thread` propagated out of `_dispatch_pool`. Lanes are an
  optimisation, not a gate: dispatch falls back inline so each
  job reaches the payload start gate (defer + backoff + recorded
  run). `core/lanes` partial-start now shuts down and joins the
  workers that did start instead of leaking them.
- **Benchmark read-your-writes (llm 1 + 1 sibling).** Async
  `record` raced reads: `cost_per_task` saw 3 of 4 successes,
  `leaderboard` lost a model. `samples`/`samples_many`/`models`
  drain the DB write agent first (idle = immediate).
- **Global `--json` clobbered (startup 1).** `nm --json doctor`
  printed prose: every subparser re-declares `--json` default
  False, overwriting the global. `parse_cli_args` now honours a
  pre-command `--json` for every command.

Harness doubles / stale pins (product correct, assertions kept
or strengthened):

- `test_lookup_deep_fix` (4): `file://` photo fixture now lands
  via the `_download_photo` seam (HttpClient SSRF guard rightly
  refuses file://); send_media assertions unchanged.
- `test_gapfix_playfix` (3): download double returns a landed
  local file named for the chosen source — the identity verifier
  rightly rejected URL-as-path (`watch?v=…` tags).
- `test_gapfix_session_backup_wiring` (6): sealing needs the
  optional `cryptography` extra, absent in this venv — named
  skip (apkforge precedent); skip-path tests still run.
- `test_adaptive_budget` (3) / `test_llm_sweep` (2): mock
  declares `zero_cost`; budget-block pin uses a spendable
  provider (zero-cost routes serve past the cap by design);
  key-rotation router carries a budget (`budget_mode=required`).
- `test_sibling_grant_wiring` (1): member reaches the handler;
  scheduling to the whole group is admins-only by design (B6).
- `test_scheduler_oom` (1): abandoned cap is opt-in since
  2026-12-13; pin passes `max_abandoned_workers=2` explicitly.
  Starved-payload flaky is name-based (lane/farm start order
  varies); thread-local classification asserted via outcome.
- `test_startup_pass43` (5): boot env file is `NM_HOME/.env`
  (config status + wizard seed/read home file, cwd untouched);
  doctor providers check pinned after key removal post-boot
  (settings load fail-fasts provider-without-key).
- `test_echelon_effects_port` (2): structural effects
  freeze_frame/remove_video_background join velocity_ramp in
  the registry-total pin; studio tool called with fs.read grant;
  unknown effect is a typed registry Err.
- `test_social_sweep` (2): leads honesty rule — a real
  `dm_sender` double, no sender means not dmed.
- `test_motivation_m1` (1): themed SYSTEM banner pinned.
- `test_re_missions` (1): dynamic rung availability mocked
  (sibling test already mocks unavailable; this box has no
  gdb/frida/sandbox rung).
- `test_unirig` (1) / `test_gapfix_train_distill` (1): doubles
  accept the new kwargs; ensure-job status created→unchanged
  pinned instead of dict equality.
- Load-only, passed isolated fresh-home: `test_wave15_vcpu_farm`
  (1) and `test_wave7_marketing_hardware` (3, timing/health
  under parallel load) — no code change, named here.

## Verification (isolated, snapshot + fixed files copied in)

17 queue files (411 collected), fresh isolated HOME on disk
(not the 512 MB /tmp tmpfs — a disk-full there poisoned one
combined run, named not hidden): **402 passed, 6 skipped
(cryptography extra absent), 3 failed — all
test_wave7_marketing_hardware wall-clock timing bounds under
parallel-builder load; that file passes 21/21 alone fresh-home,
as it did before any fix.**
No push, no commit, no census/shared wiring files. Parallel
builders' files untouched. Adjacent check: test_wave5_cli_boot
3 failures are pre-existing at base 734b7d26 (command-index /
ladder help drift, reproduced with the pristine parser) —
integrator/census surface, not this queue. Integrator: SUITE_RUNTIME entry
appended by builder A per task; template/clock baselines may
drift with parallel builders — repin at merge.
