# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-24, wave-61 working tree
- **Test files:** 2,934 (`tests/test_*.py`)
- **Test functions:** 59,689 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,786,192 non-blank, non-comment lines across 7,012 files (1,871,870 lines in `nomorals/` across 4,035 files)
- **Tool census:** 1180 tools (measured live 2026-12-23 wave-29
  integrator, isolated venv): 1180 names, 0 failed
  modules, 83 needs-brain; 254 `nm` CLI
  commands / 131 aliases; 1015 chat commands (566 public) — pinned in
  `tests/registry_census.py`, proven live by
  `tests/test_audit_fix_policy.py`, and every count on this page is
  re-derived by `tests/test_stale_numbers.py`. (History: 814 on
  2026-11-29, 820 on 2026-12-10 at `e6a9545`; a bare venv without
  numpy/Pillow reads low — 789 names with 19 failed modules measured
  2026-12-09.)
- **How counted:** `scripts/count_lines.py` for lines and
  `grep -rhE '^\s*(async )?def test_' tests | wc -l` for test
  functions — same method `scripts/count_claims.py` uses for the
  README numbers, and `tests/test_stale_numbers.py` asserts the docs
  equal the derived counts, so they cannot drift silently.

## Retired measurement — do not carry forward

The 2026-10-14 run below is retired. It measured the unittest era
(13,279 tests in ~59 minutes, 70 failures/errors) on a tree two months
older than this one. It is kept here as history, not as the current
state:

- **Date:** 2026-10-14
- **Command:** `python3 -u -m unittest discover -s tests -t .`
- **Result:** `Ran 13279 tests in 3524.894s` — **~59 minutes**,
  `FAILED (failures=56, errors=14, skipped=153)`
- **Tree:** T0.1–T0.3 + T0.4's `test_finance_commands` fixes, on the
  `main` branch of this clone. Full log:
  `~/workspace/suite-runs-t04/suite_t04b.log` (kept outside the repo).

The suite was **not green** then: 70 failures/errors were pre-existing
on that tree and unrelated to T0.4 (scattered across routing,
presence/typing, decoder, exporter, and other areas; the two layering
failures are the 226 known violations T1.5/T1.6 will remove, and the two
docs failures were fixed by the T0.3-gap commit). T0.4 records the
runtime honestly rather than claiming green.

## Owed — full sharded pytest run (CR-14)

A full sharded pytest run of the current suite has still never been
recorded green. It is owed, with the exact command below. Do NOT claim
the suite is "tested" (in README, ARCHITECTURE.md, or anywhere else)
until this run lands here with executed/collected/passed/failed/skipped
+ wall time. Until then, do not quote the 59-minute figure or the
70-failure count as the current state; both belong to the retired
measurement above.

Exact command (from the repo root; the suite needs a large TMPDIR —
see "Temp-disk requirement" below — and the optional deps numpy/Pillow
for the full tool census):

```bash
mkdir -p ~/workspace/suite-runs/tmpdir
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests -q \
  --junitxml=/tmp/junit-full.xml > ~/workspace/suite-runs/full-run.log 2>&1
echo "exit=$?"
# Sharded form (the CI shape, 2 shards):
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests --collect-only -q \
  | grep -oE '^tests/[^:]+\.py' | sort -u > /tmp/all_files.txt
awk 'NR % 2 == 0' /tmp/all_files.txt > /tmp/shard0.txt
awk 'NR % 2 == 1' /tmp/all_files.txt > /tmp/shard1.txt
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard0.txt) -q --junitxml=/tmp/junit-s0.xml
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard1.txt) -q --junitxml=/tmp/junit-s1.xml
```

Record here when it lands: date, HEAD, executed, collected, passed,
failed, errors, skipped, wall time per shard, and the log path. The
duplicate-definition gate and the tool-census pin added 2026-12-09
(`tests/test_audit_fix_docs.py`, `tests/test_audit_fix_policy.py`) are
part of the suite that run must execute.

## Migration repair — blessing an edited migration (CR-12 follow-up)

The runner refuses to boot when an already-applied migration was edited.
The CR-12 fix itself rewrote migration 0011 in place, so every database
that applied the old v11 (stored legacy hash `5e780202d4110b9e`) refused
to migrate at all. Two repair paths exist; both record reason + operator
in `schema_migrations_audit` and neither weakens the guard generally:

- **Automatic, v11 only:** `MigrationRunner.apply_all` blesses exactly
  the known CR-12 edit (verified old-v11 hash, repaired copy-across fn,
  `achievements` / `game_stats` already in the new schema) via the
  audited `repair()` path. Any other mismatch still refuses loudly.
  The old v11 already dropped those rows when it first ran, so this
  un-bricks boot — it does not recover the dropped rows.
- **Explicit, any migration:** `scripts/migrate_repair.py --db <path>
  --reason <why> [--operator <who>]` calls
  `MigrationRunner.repair(MIGRATIONS, reason=..., operator=...)` and then
  runs the pending migrations. `--db` defaults to `NM_DB_PATH`, else
  `~/.nomorals/data/nomorals.db`, else `<repo>/data/nomorals.db`.
  On Windows, for the default database:

  ```powershell
  .\venv\Scripts\python.exe scripts\migrate_repair.py --reason "CR-12 v11 rewrite"
  ```

  Stop the bot first, and back the `.db` file up (plus `-wal`/`-shm`
  sidecars) before running it.

## Stated budget

**90 minutes.** Enforced by `timeout-minutes: 90` on the CI suite step
(`.github/workflows/ci.yml`). A run exceeding 90 minutes fails the
budget — it is not merely slow. Measured 59 minutes on 2026-10-14
leaves ~50% headroom — against the retired population, not the current
one.

## Temp-disk requirement

The suite writes a lot of temp files (~175 MB during the measured run).
On machines where `/tmp` is a small tmpfs (this dev box: 512 MB), the
first full-suite attempt died from `/tmp` exhaustion with no summary
line (`database or disk is full`, log ending mid-line). Run with
`TMPDIR` pointed at a large disk:

```bash
mkdir -p ~/workspace/suite-runs-t04/tmpdir
TMPDIR=~/workspace/suite-runs-t04/tmpdir python3 -m pytest tests
```

## What T0.4 actually found

The brief's assumed cause — "minutes-long ML training" in the finance
tests — did **not** reproduce in this tree: `tests/test_finance_commands.py`
runs in ~7 s. What was actually stale was the strategy registry: the
strategy zoo grew 9 → 16, so two tests asserting the old count failed.
T0.4 fixed the tests to derive from `list_strategies()` (set-based),
added the 7 missing strategy blurbs, and recorded this measured
runtime instead of inventing a "minutes" claim.

## Wave-15 full-suite-green campaign — start (2026-12-22, worker D)

Status: **NOT GREEN — campaign started, failure queue below.**
No green claim is made or implied anywhere until a full sharded
run lands here executed==collected with zero failures/errors.

### CI shard shape (read from `.github/workflows/ci.yml`)

The caller is thin: python 3.11+3.12, `shards: [0, 1]`,
suite timeout 90 minutes. The shared workflow
(`shared-ci.yml`) derives shards deterministically from the
collect output: sorted unique `tests/*.py` paths from
`pytest tests --collect-only -q`, shard 0 = even lines
(`NR % 2 == 0`), shard 1 = odd lines, then runs
`pytest $(cat shard_files) --junitxml=...` with
`NM_RUN_INTEGRATION` unset, and fails the step if
executed-vs-collected drifts beyond max(5, 1%).

### Collect-only (2026-12-22 22:54 MST, HEAD 60e0ce67, clean tree)

Command: `env -i HOME=/tmp/w15d NM_HOME=/tmp/w15d/nm
venv/bin/python -m pytest --collect-only -q` (venv =
`~/workspace/nomorals-sandbox/venv`, Python 3.12.3,
pytest 9.2.0), timeout-bounded at 900 s.

- Wall time: **4m26s**, exit **2** (collection interrupted).
- **57,908 tests collected** across **2,719 files** with
  per-file counts, before the interrupt.
- **2 collection errors** (root causes below) — the CI
  collection gate would fail on this HEAD before any shard runs.
- Shard map derived exactly as CI derives it (the two error
  files enter the map via their traceback lines):
  shard 0 = 1,360 files / 29,988 collected;
  shard 1 = 1,361 files / 27,920 collected.
  Both error files land in **shard 1**, so shard 1 cannot even
  collect until they are fixed; shard 0 collects clean.
- 12 test files on disk appear in neither shard (they collect
  zero items / skip at module level, so CI never executes them):
  test_attached_page, test_carry, test_devon_browser,
  test_devon_browser_live_extra, test_devon_browser_patterns,
  test_docstore, test_gapfix_facemesh_video,
  test_mongo_p3_conformance, test_mongo_p6, test_shared_tab,
  test_webnav_live, test_webrec_fixtures.

### Collection failure queue (fix outside worker D's files)

1. `tests/test_expf1_buttons.py:29` — ImportError:
   `_control_output_kind` is no longer a module-level name in
   `nomorals/agents/partner/runtime.py` (it became a method,
   runtime.py:594); the test still imports it at module level.
   Category: stale test import after refactor. Fix: export a
   module-level alias or update the test import.
2. `tests/test_storage_docstore_failures.py:24` —
   ModuleNotFoundError: `pymongo` imported unconditionally at
   module level; it is an optional extra (`mongo` in
   pyproject.toml) absent from this venv. Category: optional
   dependency not guarded. Fix: `pytest.importorskip("pymongo")`
   or install the extra in CI/dev venvs — decide which is the
   contract; today CI collection depends on the runner having it.

### Shard execution attempt (same night, shared tree)

Shard 0 was launched exactly in CI shape (1,360 files,
`--junitxml`, `NM_RUN_INTEGRATION` unset, large `TMPDIR`) on
the shared wave-15 tree — other workers' scheduler/autonomy/
triggers edits were in flight, so this was never a clean-HEAD
measurement. It was stopped after **11m17s still in
collection** (no collected line yet, ~80% CPU, 64 MB RSS):
on this throttled shared cell (1.5 CPU) collection alone is
far slower than the 4m26s clean-tree collect above. Chunked
collect-only probes of shard 0 (170 files each, 180 s bound)
confirm the cost shape, not a hang: chunks 0 and 3 collected
in 2m11s / 2m27s, chunks 1 and 2 hit the 180 s bound, each
chunk burning ~1m50s user — a large per-process import cost
that a single shard process pays once but that makes local
full-shard execution a multi-hour proposition here, versus
the 90-minute CI budget on GitHub runners. A representative
slice (every 8th shard-0 file, 170 files spread across the
alphabet) was run instead; results below.

### Representative shard-0 slice (2026-12-22 23:24 MST, shared tree)

Every 8th shard-0 file: **170 files, 3,604 collected**.
Run in CI shape (`--junitxml`, `NM_RUN_INTEGRATION` unset,
large `TMPDIR`, isolated `HOME`/`NM_HOME`), timeout-bounded
at 1,800 s. The bound hit at 70% executed; pytest's own
summary line is the record:

- **2,467 passed, 59 failed, 0 errors, 0 skipped** of
  2,526 executed (3,604 collected; 1,078 not reached),
  wall 30m12s (user 18m10s, sys 8m03s), exit 124 (timeout).
- Extrapolation is not a green claim: at this failure rate
  (~2.3% of executed) and speed (~84 tests/min wall on this
  cell), a full local shard is hours and hundreds of failures
  deep. CI on GitHub runners remains the only realistic
  full-shard venue; this slice is the triage queue seed.
- Caveat: shared tree — scheduler/autonomy/triggers edits
  from other wave-15 workers were in flight during the run,
  so scheduler-adjacent failures below may be in-flight
  breakage rather than HEAD breakage. Re-verify on a clean
  tree before assigning.

Failure queue by root-cause category (59 failures, 23 files):

1. **Capability/policy contract drift (21)** — tool tests
   denied at the gate: `actor 'system' lacks 'fs.write'`
   (actorspawn 3, mocap_state 5, storyteller_bevy 6,
   vtuber_rig 2), `lacks 'sys.config'` (proxy_rotation 1),
   and `empty capability` ValidationError on tool
   registration (acp, d16p4_output_router, fedban_slice3,
   braindispatch — 1 each). One contract change, many
   un-updated callers/tests; fix at the contract, not per test.
2. **Census/registry drift (10)** — caps_slice31 (7:
   registry totals 1019 vs pinned 1015, spec defaults, env
   constants, archive/museum caps incl. missing
   `nomorals.museum._UNPACKED_CAP`), email_triage count
   49 vs 48, `fedauto` missing from the command set,
   layering known-violations set changed (updategate).
3. **Scheduler/pulse conversion (9)** — morning_pulse_
   failures (8: failure-recording names absent, `KeyError:
   'job'`) and morning_briefing scheduler-list (1). Possibly
   in-flight wave-15 scheduler work; re-verify clean.
4. **Missing optional browser stack (4)** —
   browser_user_sessions: playwright not installed /
   Chromium not drivable in this venv; tests fail instead
   of skipping on the absent optional dependency.
5. **Renamed internals, stale tests (3)** — mesh
   `_KeepAlivePool._conns` (2), gateway
   `ChatGateway._outbox_lane_local` (1).
6. **Environment/binary assumptions (2)** — models_broker
   CLI smoke: no llama.cpp binary on this box.
7. **Misc assertions (10)** — gridcraft tool surface
   `NoneType` subscript (4 of its 5; the 5th is category 1),
   codews_timeline build/run, d16p4 routing, groupctx2
   (also category 5), partner error-scan E103 findings
   (17 new), train_continual job idempotence, attribution
   clone check. Each needs its own root-cause pass.

### Campaign next steps (in order)

1. Fix the 2 collection errors — nothing else matters while
   shard 1 cannot collect and the CI collection gate is red.
2. Decide the capability-contract question (category 1)
   once, at the contract.
3. Re-derive census pins (category 2) from the live registry.
4. Run both shards in CI (or a clean, unthrottled box) and
   record executed/collected/passed/failed/skipped + wall
   time here. Until then: **not green, not claimed green.**

## Wave-17C — wave-15 queue verification + new slice (2026-12-23, worker C)

Status: **NOT GREEN — full sharded run still owed (CR-14 above).**
Base `92cd2dcd`. Runner: `env -i HOME=/tmp/w17c NM_HOME=/tmp/w17c/nm
TMPDIR=~/workspace/suite-runs-w17c/tmpdir PATH=/usr/bin:/bin
~/workspace/nomorals-sandbox/venv/bin/python -m pytest … -q
-p no:cacheprovider --junitxml=…` (Python 3.12.3, pytest 9.2.0).
Logs/junit/file-lists: `~/workspace/suite-runs-w17c/`.

### Wave-15 failing categories re-verified (clean start, shared finish)

27 previously-failing files (both collection errors; capability,
census, scheduler/pulse, browser, mesh/gateway, models_broker,
gridcraft/codews/d16p4/error-scan/train/attribution misc):
**862 collected = 862 executed, 859 passed, 2 failed, 0 errors,
1 skipped, wall 612 s**, exit 1. Wave 16 fixed the collection
errors and categories 1–3, 5–7 as sampled here. The 2 remaining
failures are both partner/runtime surface (worker B):
`test_browser_user_sessions::test_browser_proxy_switch_relaunches_and_relinks`
(stale watcher parks relaunched session: control `idle` != `owner`)
and `test_d16p4_send_long_routing::TestSeam::test_long_output_arrives_as_intro_and_recovers`
(intro lost the "nothing is cut" reassurance). Caveat: the tree was
clean at launch; other wave-17 builders' edits landed during the run.

### New representative slice (different files)

Definition: sorted `tests/test_*.py` (2,765 files), every file with
1-based index `NR % 24 == 7` → **114 files**, all odd-indexed
(shard-1 side), zero overlap with the wave-15 every-8th-shard-0
slice and with the verification list above. Bounded at 1,500 s;
finished inside the bound: **2,122 collected = 2,122 executed,
2,037 passed, 57 failed, 0 errors, 28 skipped, wall 1,087 s**,
exit 1. Shared-tree caveat: 189 dirty paths (workers A/B/D in
flight) at slice start, so the 57 failing nodes were re-run on a
clean `git archive HEAD` export: **57 executed, 45 failed,
12 passed, wall 162 s**. The 12 that passed there
(`test_gapfix_analytics_export` CLI class) are order-dependent:
their `setUp` assumed `~/workspace/analyticsexport-verify` already
existed (a sibling class creates it); under an isolated HOME they
fail whenever they run first. All 57 are therefore base failures,
not in-flight breakage.

### Root-cause fixes landed by worker C (22 of the 57)

- **Isolated-HOME scratch (12)** — analytics-export tests now create
  their scratch root via one `_scratch_dir()` helper. Same
  `Path.home() / "workspace"` assumption exists in ~19 other test
  files (queue below).
- **Optional browser stack (2)** — htmlcapture real-browser tests
  gate on `provision.playwright_usable()` (the
  `test_videogen_html_commands` precedent): skip where
  playwright/chromium is absent, run where present.
- **Silent excepts (2)** — `os/resources_failures` learning hand-off
  logs instead of `pass`; edit_engine's 8 untagged silent sites
  (audio/beat_cut/qa_measure) now `record_failure(...)` to the
  department ledger, the OCR optional-engine probe is noqa-tagged
  deliberate, and the remainder test scans this checkout (it pinned
  a hardcoded `/home/hatch/workspace/nm113-tree` path and silently
  scanned nothing in CI) asserting the exact 8 deliberate probes.
- **Python floor (1)** — 4 PEP 701 multiline f-strings
  (`cmdline/commands/webgame.py` ×2, `music/download.py`,
  `webgames/chat.py`) rewritten 3.11-compatible.
- **Stale-contract tests (5)** — commerce tool test sets `NM_HOME`
  (slice-194 home seam) instead of patching `expanduser` (it was
  writing to the ambient home); setup promote-local pins the
  wave-16 home-`.env`-first boot contract (cwd `.env` untouched
  without `NM_LOAD_CWD_ENV`); trellis provision fake accepts the
  wired `force/repair/context/progress/cancel` kwargs; hash_crack
  test pins deny-closed (`exec.code`) then calls with the minimal
  grant; source-health asserts `health_plus` gone while
  `nomorals/sources/` is a live department again.

Fixed-set rerun (fresh `HOME=/tmp/w17c2`): 50 executed,
46 passed, 3 skipped, 1 failed (a `str()` assertion bug in the new
hash_crack pin, corrected; node re-run green), wall 105 s.
Adjacent full files (`test_edit_engine_failures`,
`test_resources_analysis_failures`, `test_gapfix_commerce`,
`test_setup_pass49`): **60 executed, 60 passed, wall 12 s**.

### Remaining queue from this slice (35) + verification (2)

- **Worker B, partner/runtime + browser (24 + 2):**
  viewbrowser takeover (7, `_user_session_store` seam +
  `NM_TAKEOVER_BASE_URL`), browser_engines builtin (1),
  novel_reading pager (2, `_ref_from_key`), partner_style hard
  cap (1), truthbuild vv per-chat (4), musicsweep fallthrough (4,
  `verify(expected_title=…)` drift), books list/status
  ActionableMessage (1), games gifting copy (1), wp_economy
  `_control_top/_control_treasury` ActionableMessage-vs-str (3);
  plus the 2 verification failures above.
- **Worker D, social/chat + site (4):** delivery_fallback
  Telegram 429/403 (3, `_api_conn_lock` absent on the adapter
  double), wp_economy bundle page count 11 vs 10
  (`groups/index.html` materialised).
- **Worker A, context/missions (2):** skillbook ContextSeam —
  engine builds no `skills` section, long skills not loaded whole.
- **Census/registry — report only, no edits by C (5):**
  duplicate class names (2; allowlist drift incl. new
  `Backend`/`DepartmentStateStore`/`LaneFull` homes), skillbook
  layer groups vs layering-test map (1), CLI command index census
  pin 244 vs live 253 (1; index itself in sync, 253 matches the
  census above), `nomorals.__main__.__all__` entry-shim surface (1).
- **Pattern queue:** ~19 test files assume
  `Path.home() / "workspace" / …` scratch exists, and several pin
  hardcoded `/home/hatch/workspace/…` dev paths
  (beat_producer, gapfix_speedtest, gapfix_watchtower,
  osint_telegramdb, security_breach, …) — each is a latent
  isolated-HOME/CI failure of the analytics kind.

Next: B/D/A queues above, census re-derivation by the integrator,
then the owed full sharded run. Until it lands here executed ==
collected with zero failures/errors: **not green, not claimed green.**

## Wave-20 — sharded runner + partial campaign (2026-12-23, builder B)

Status: **NOT GREEN — campaign INCOMPLETE, 81 failures in the executed
slice.** No green claim. The full sharded run (CR-14) is still owed;
what wave-20 adds is the resumable runner that makes it a campaign
instead of a single fragile process, plus the first recorded slice
through it on a clean snapshot.

### Runner: `scripts/suite_shards.py`

Deterministic weighted file sharding (weight = `def test_` count,
LPT assignment, path tie-break), chunked resumable execution
(per-chunk junit + log + summary JSON written as each chunk finishes;
`--resume` never re-runs a finished chunk and refuses a changed
plan), scrubbed per-shard env (`env -i` shape: HOME/NM_HOME/TMPDIR/
XDG under the campaign dir, venv-first PATH, `PYTHONHASHSEED=0`,
single-thread BLAS, no credentials, no `NM_RUN_INTEGRATION`),
faulthandler stack dumps at half the chunk timeout so a hung test
names itself, `--recompute-summaries` to re-derive counts from
recorded junit/log artifacts after a parser fix, and a verdict that
is `GREEN` only when complete with zero failures/errors
(`COMPLETE-NOT-GREEN` / `INCOMPLETE` otherwise; exit 0/1/2).
Counts count junit testcase *elements*, not testsuite attributes —
pytest folds unittest subtests into the attributes (measured:
`tests="573"` for 527 testcases = 527 collected), which would
inflate executed past collected. Repo `addopts=-q` is neutralized
(`-o addopts=`) so the runner's own `-q` does not stack into `-qq`
and suppress the terminal summary. Contract pinned by
`tests/test_wave20_suite_shards.py` (9 tests).

Plan at base `5e3771cd`: 2,765 files, total weight 56,775, shard
weights 14,194 / 14,194 / 14,194 / 14,193 (691/691/692/691 files),
112 chunks at `--chunk-files 25` (28 per shard, ~508 weight each,
weight-balanced within the shard so early chunks sample the whole
alphabet, files sorted inside a chunk).

### Campaign record

Clean snapshot: `git worktree add --detach ~/workspace/nomorals-suite-w20
5e3771cd`; artifacts in `~/workspace/suite-runs-w20/campaign/`
(`plan.json`, `campaign.json`, `failures.json`, per-chunk
`*.log`/`*.junit.xml`/`*.summary.json`), runner logs
`~/workspace/suite-runs-w20/campaign-run.log` and
`campaign-resume.log`. Python 3.12.3, venv
`~/workspace/nomorals-sandbox/venv`, 4 shard processes in parallel
on this 1.5-CPU cell.

- Run 1: 2026-12-23 13:20:40 UTC, `--chunk-timeout 1200
  --deadline-seconds 2700`. **Killed at ~13:56 UTC by a service
  restart** (SIGTERM, 2,104 s in) — in-flight chunks lost, finished
  chunks preserved exactly as designed.
- Run 2 (resume): `--resume --chunk-timeout 700
  --deadline-seconds 600`, wall 700 s, exit 2. Finished chunks
  reused verbatim; timeout chunks retried with faulthandler dumps.
- Recorded totals (7 of 112 chunks done, 166 of 2,765 files,
  weight 3,555 of 56,775): **collected 3,642 = executed 3,642,
  passed 3,503, failed 81, errors 0, skipped 58** (2.2% failure
  rate in the slice). Per chunk: shard0-chunk000 527/499/6/22
  (695 s), shard0-chunk001 512/484/23/5 (464 s),
  shard1-chunk001 516/511/4/1 (570 s), shard3-chunk000
  537/501/20/16 (1,017 s), shard3-chunk001 514/502/5/7 (342 s),
  shard3-chunk002 515/498/14/3 (514 s), shard3-chunk003
  521/508/9/4 (697 s) — executed/passed/failed/skipped.
- **Timeout chunks (no counts, never counted as executed):**
  shard1-chunk000 and shard2-chunk000 timed out at 1,200 s in run 1
  and again at 700 s on resume; shard0-chunk002 timed out at 700 s
  on resume. Shard2's faulthandler dump shows ~100 threads parked
  in `nomorals/storage/db.py` `_agent_run`/`_stmt_watchdog` waits —
  very slow DB-agent tests early in that chunk (agency_sourcehealth
  / aws_connector / braindispatch_census / decoder_rework area),
  not a proven deadlock. These chunks need either a longer chunk
  timeout on an unthrottled box or per-file bisection; on this cell
  a full campaign is multi-hour (the 7 done chunks alone sum
  4,298 chunk-seconds for 6.3% of total weight, before timeout
  waste). CI remains the realistic full-run venue; locally, resume
  the same campaign dir:

```bash
python3 scripts/suite_shards.py \
  --root <clean-worktree> --python <venv>/bin/python \
  --out ~/workspace/suite-runs-w20/campaign \
  --shards 4 --parallel 4 --chunk-files 25 \
  --chunk-timeout 1800 --resume
```

### Failure triage (81) and fixes landed by builder B (22)

Fixed and re-run green in the main tree under isolated env
(batch 1: 82 passed; batch 2: 121 passed, 6 skipped; reachability
alone after its second shape: 3 passed):

- **Source candidates (9)** — `mp3.pm` graduated into the seed
  registry, so candidate-intake tests now use an unregistered host
  and pin `mp3.pm` as already-registered.
- **Cutyp legacy (2)** — arena text renders through the chat design
  system's styled unicode; assertions fold NFKC/curly apostrophes
  instead of asserting plain substrings.
- **Reachability (2)** — `library.json` with `library: false` is an
  explicit wired declaration (commitments/decisions/focus/planning
  `wired`, scam `reason`): it earns no library exemption and the
  orphan check still requires real callers; `media/directed/
  kaggle_kernel` (kernel template data for `kaggle_gpu`) got a
  truthful library marker with reason.
- **Archives bundle (1)** — real bug: `bundle.py` raised undefined
  `_BombError` on budget trips. The class now lives in `bundle.py`
  (lower layer) and `core.py` imports it; one class, no cycle.
- **Groq capabilities (1)** — exact-set pin updated for `tools` +
  `stream`; `embed` still asserted absent.
- **Core env-file (1)** — test opts into `NM_LOAD_CWD_ENV=1` per the
  home-`.env`-first boot contract instead of assuming cwd loading.
- **Optional sklearn (6)** — gradboost training tests
  (failure_classifier ×4, narration_specialist ×2) skip when the
  optional `ta` extra (scikit-learn) is absent from the venv and
  run where present; the product correctly reports `unavailable`.

Remaining queue (59) by owner — reported, not edited by B:
capability/policy contract (`actor 'system'`/`'alice'` lacks
net.out/fs.write/finance/model.call/db.read — pass92 ×2,
video_defects ×2, d1921t2 ×2, pass85, core_infra_pass40 ×3,
marketdesk; tools/policy), missions_f2 notifier/stall pushes ×11
(agents), deckcraft ×4 + pdfcraft ×6 + craftlauncher (tools,
`NoneType` subscript / attribution), w85c gating ×3 + partner_style
+ group_p5 + d15 producer census (agents/partner), reply_keyboard
×3 + skill_learn_buttons ×2 (social/chat — Home row / fallback
buttons vs pinned expectations), pass7 alert discipline ×3
(publish tiers), slice42 lease_needs `games_stat_points` ×3
(tools), research_loop scheduler ×1, leads chat ×1, and
unassigned singles: stat_points deferred-XP (449 != 59),
groups_tier3 scavenger, voice error-scan E103/E104 ×13 sites,
videogen_html_real detection ×2 (Chromium under the real HOME is
invisible to the isolated HOME; detection tests fail by design),
wave5 parallel-probe timing (flaky under 4-process contention:
parallel 1.15 s vs serial 1.02 s).

Until a campaign lands here complete with executed == collected
and zero failures/errors: **not green, not claimed green.**

## Wave-21 — 59-queue root-fix + timeout bisection (2026-12-23)

Status: **NOT GREEN — full campaign still owed.** The wave-20
remaining queue (59) was root-fixed by owner clusters:
cluster A 34/34 (capability/policy stale grants, missions_f2
notifier kwarg-strip product bug, deck/pdf/craft, finance
dispatch defects) — owned files 219 passed/34 failed →
253 passed/0 failed; cluster B 25/25 + voice E103/E104 13
sites (stale pins vs owner corrections repinned at equal
strength, real bugs in d15 census/pass7/slice42/research/
leads/stat race/videogen Chromium detection/wave5 timing).
Details: `docs/WAVE21_SUITE_A.md`, `docs/WAVE21_SUITE_B.md`.
Adjacent stale-contract failure found by integrator
(`test_api_principals_h3` empty-capability registration,
`test_partner_social_f2` owner-in-group mode) fixed same wave.

Timeout chunks: `scripts/suite_shards.py` now bisects
timed-out chunks weight-balanced/recursive in-invocation and
on `--resume` (shard1/2-chunk000, shard0-chunk002 class),
names single-file leaves in `slow_files`, records per-file
durations to `slow_files.json`; completeness/green still
require every chunk done. Resume the wave-20 campaign dir
with the command above; until a campaign lands complete
executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-22 — next campaign chunks + crash bisection (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Clean snapshot of
`d3138726`, 6 chunks attempted (143/2,775 files): collected 3,497 =
executed 3,497, passed 2,796, failed 106, errors 0, skipped 595,
wall 1,730 s, exit 2. One chunk (shard0-chunk000) segfaulted at
603 s in the braindispatch census derivation and produced no
counts; `scripts/suite_shards.py` now bisects fresh crashes in the
same invocation like fresh timeouts, naming the crashing leaf.
Builder A root-fixed 35/106 (services-bridge context seam, web
capability grants, pulse journal naming, games-engine silent-except
ledger, NIE allow-list, Go-toolchain honesty, braineval zero-cost,
styled-name folds); 71 queued by owner, dominated by the parity
room-lane `handle_control` contract (48). Details + resume
command: `docs/WAVE22_SUITE.md`, artifacts
`~/workspace/suite-runs-w22/campaign/`. Until a campaign lands
complete executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-23 — parity contract + 71-queue + campaign slice (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-22 queue (71)
root-fixed: parity room-lane contract 48+3 (runtime no longer wires
room_sender; handle_control return-the-reply restored, reply never
lost on non-delivering gateway, buttons preserved; dispatcher room
lane opt-in only and cannot eat a reply) + math outsider-DM sibling,
media/economy/sidecars/endpoints/singles 20. Details:
`docs/WAVE23_PARITY.md`, `docs/WAVE23_SUITE.md`,
`docs/WAVE23_RADAR.md`.

Campaign: `--resume` of the wave-22 campaign refused (plan mismatch:
tree changed), so a fresh campaign ran on a snapshot of the wave-23
tree (`~/workspace/suite-runs-w23/`): 7/112 chunks, 166/2,781 files,
executed 4,183, passed 3,501, failed 65, errors 0, skipped 617,
wall 1,578 s, exit 2 INCOMPLETE. The wave-22 crashed chunk
(shard0-chunk000) completed this time: 510 executed, 474 passed,
11 failed, no segfault. shard1-chunk002 timed out and bisected
(254 executed in leaves). New queue 65 by file: llm_ladderfix2 14,
truthbuild_wire 6, characters_failures 5, ci_config 5,
gapfix_craftai 4, wp_economy_pages 4, pass74_vault 3,
gapfix_show_web 3, nav_audit_devon 3, vv_multi_account 2,
web_security_headers 2, infra_vertical_slice 2, music_label 2,
fetch_resilience 2, singles 8. Resume:
`scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w23/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 900 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-24 — 65-queue root-fix + campaign slice (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-23 queue (65)
root-fixed 65/65: builder A 32 (llm embed/vision capability honesty,
view-once cross-chat dedupe product bug, characters corrupt-file +
E103, CI delegation contract, vv ActionableMessage) + builder B 31
(capability per-action narrowing show/trendops + scheduler grant,
finance context dispatch bug, doctor census regex dispatch, API
security-header helper, download attempts, music-label hermetic
double, config env-map repoint, singles) + integrator 2 (craftai
scan: llm streaming direct urlopen rewired onto the one core
transport `core.http.stream_post_lines` — shared TLS + loopback-
never-proxied proxy rule, craftlibs delegates; layering clean).
Details: `docs/WAVE24_SUITE_A.md`, `docs/WAVE24_SUITE_B.md`.
Combined queue+wave24 verification: 491 passed, 2 skipped;
stale-numbers 7 passed; layering upward-imports clean.

Campaign: fresh snapshot of the wave-24 tree
(`~/workspace/suite-runs-w24/`): 6/112 chunks, 142/2,783 files,
executed 3,412, passed 2,777, failed 13, errors 15, skipped 607,
wall 1,166 s, exit 2 INCOMPLETE (shard0-chunk001 timed out at
900 s; `--resume` bisects it). New queue 28 by file: apkforge_a1
15 errors (optional `cryptography` absent in venv — env honesty),
play_download_fallthrough 3, partner_failures_144 2,
ollama_loopback 2, singles 6 (api_validation_r7, wave14_reconciler
CLI count 254≠253, audit_fix_docs layer map, codebeast_local,
more_gaps710 mesh registry, label_slice5 DiffSinger bank absent).
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w24/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 900 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-26 — wave-25 queue verified + campaign slice + 21/24 queue (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-25 queue verified
done at base `18d34300` (10 queue files + parity10 + learning:
173 passed, 19 skipped, 0 failed — parity10's 7 and both integrator
items closed by the wave-25 integrator). `LearningAttachment`
detach/flush root-fixed: the writer dropped its queued backlog on
detach/shutdown (probe 1/20 landed); drain-on-stop + gated note +
truthful flush (20/20).

Campaign: fresh snapshot of the wave-26 base
(`~/workspace/suite-runs-w26/`, parallel builders on the main tree):
5/112 chunks, 116/2,796 files, executed 2,892, passed 2,255,
failed 24, errors 0, skipped 613, wall 910 s, exit INCOMPLETE.
Queue root-fixed 21/24 (missions parallel-wave batch bound +
step-timeout precedence, PDF page-count marker bug, six wave-25
sidecar classifications, craftfonts/burndown owner-grant +
confirmation contracts, farm-executor/consolidation/embed/scheduler/
core-libraries repins); queued: caps census 1,021 vs pin 1,019
(integrator), image_audience_tails ×2 (social/chat makers owner).
Details: `docs/WAVE26_SUITE.md`. Resume:
`scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w26/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-27 — wave-26 queue root-fixed + campaign slice (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-26 queue 3/3
root-fixed at base `cbb6ab22`: caps census re-pinned 1,019 -> 1,021
(social 61 -> 63, wave-17 pending-input caps; unlimited/protective
unchanged; all 18 registry-totals tests pass) and
image_audience_tails ×2 (one root: `load_image` rejected the
BytesIO of photo bytes removebg hands it — loader now accepts
path/bytes/stream with the owner size cap binding all three).
Sibling sweep of every caps slice found 5 more pre-existing
failures, also root-fixed (slice21 env-map entries for wave-16
context caps + pin 13, slice29 `_MAX_LABEL` name collision renamed
`_MAX_BUTTON_LABEL`, slice32 museum zip-cap patch target moved to
`museum.core`).

Campaign: fresh snapshot (`git archive HEAD` + suite fixes;
parallel builders on the main tree) at `~/workspace/suite-runs-w27/`:
6/112 chunks, 141/2,796 files, executed 3,412, passed 2,748,
failed 26, errors 9, skipped 629, wall 842 s, exit INCOMPLETE.
Queue 35 by file: apkforge_a3 9 errors (SSRF private-resolution in
this env), gapfix_av_wiring 5 (no clamscan — `unknown` honest,
tests not hermetic), telegram_bot_public_gate 5, wisdom_read_buttons
4 (`⚪ ` label prefix), gapfix_owner_priority 3, singles 9 (incl.
wave3_adoption owner-memory-in-DM-snapshot, leakage-shaped).
Details: `docs/WAVE27_SUITE.md`. Resume:
`scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w27/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-28 — wave-27 queue35 root-fixed + campaign slice (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-27 queue 35/35
addressed at base `56aef927` (26 failed + 9 errors reproduced first;
14 queue files after fixes: 241 passed, 11 skipped — 9 apkforge_a3
env skips by name + 2 webnav live-gated — 0 failed). Headlines:
identity+audience rule pinned both sides (wave3/telegram gate/owner
priority), parity dedupe ledger per-runtime-home (double_send),
guard-timeout diagnostic instance-level (dbstal), lane thread names
restored on farm threads, apkforge provision errors structured +
named env skip, hermetic fake clamscan (av_wiring), owner-grant
harness (mask/ws4p4), extract section context (learn_webnav).

Campaign: fresh snapshot (`git archive 56aef927` + suite fixes;
parallel builders on the main tree) at `~/workspace/suite-runs-w28/`:
5/112 chunks, 116/2,799 files, executed 2,925, passed 2,280,
failed 32, errors 0, skipped 613, wall 742 s, exit INCOMPLETE.
Queue 32 by file: parity13_status_depth 10 (private-lane routing),
braindispatch4 4, core_config_failures 3, av_archive 3 (hermetic
scanner class), reachability_ws2 3, statusfix 2, singles 7.
Details: `docs/WAVE28_SUITE.md`. Resume:
`scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w28/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-30 — campaign slice + 40/44 queue root-fixed (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `09762e46`
(wave 29; its queue edits landed in that commit). Campaign on a
fresh snapshot (`git archive 09762e46`; parallel builders on the
main tree) at `~/workspace/suite-runs-w30/`: 6/116 chunks,
140/2,813 files, executed 3,439, passed 2,771, failed 44,
errors 0, skipped 624, wall 698 s, exit INCOMPLETE.

Queue 44: root-fixed 40 (vision strict error-response product
fix, updater layering tracked-only scope, owner-grant harness
doc20p2/k4a/vectorcraft, attribution-clone + render3d-binary
named env skips, media_f2 zero-cost stub, ollama caps/error-
response repins, passport WAL scan, platform dispatch pin,
scheduler termux floor-2 pin); 10 addressed files after fixes:
294 passed, 19 skipped. Remaining queue: gapfix_cobalt ×4
(yt_dlp absent in venv + kit stage never engages after direct
failure for direct-media URLs — downloader chain fallthrough,
classified in `docs/WAVE30_SUITE.md`, not skipped).
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w30/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-31 — campaign slice + 4/7 queue root-fixed (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `e0c026c6`
(wave 30). Campaign on a fresh snapshot (`git archive e0c026c6`;
parallel builders on arena/downloader/api/ladder) at
`~/workspace/suite-runs-w31/`: 4/116 chunks, 88/2,820 files,
executed 2,380, passed 1,849, failed 7, errors 0, skipped 524,
wall 761 s, exit INCOMPLETE.

Queue 7: root-fixed 4 — group-actor watchdog product fix
(group-lane turns bypassed the pump watchdog; wedged group actor
now stack-dumped, journaled to the pump_watchdog ledger site, and
replaced; hang_fix ×2 incl. stale `_process_inner` test double),
scheduler rhythm time-of-day hermetic pin, wave3 provider-gate
peak==2 direct proof replacing the load-sensitive wall-clock
bound; addressed + adjacent files after fixes: 84 passed.
Remaining queue: ws4p5_download_artifacts ×3 (guard failure
memory poisoned by an earlier intentional-failure test for the
shared fixture URL — downloader sibling's surface, classified in
`docs/WAVE31_SUITE.md`, not skipped).
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w31/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-32 — ws4p5 guard poison root-fixed + campaign slice (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `0c864881`
(wave 31). Campaign on a snapshot (`git archive 0c864881` +
builder A's suite files; parallel builders on the main tree) at
`~/workspace/suite-runs-w32/`: 5/116 chunks, 111/2,820 files,
executed 2,881, passed 2,299, failed 52, errors 0, skipped 530,
wall 699 s, exit 2 INCOMPLETE.

Wave-31 queue closed: ws4p5_download_artifacts ×3 root-fixed —
per-test NM_HOME isolation fixture (the test_downloader pattern)
plus product exoneration (`download_failures.forget_url_failure`,
called by `MediaDownloader._succeed` for the asked + resolved
URL; a landed download no longer leaves a stale failure record
condemning it). Adjacent pre-existing test_downloader
ToolWiring ×3 (registry double missing `action_capabilities`
kwarg) fixed the same way. Addressed + adjacent files after
fixes: 71 passed. New queue 52 by root: parity private-lane
routing 21 (parity17_commerce 16, parity11_search 5),
capability grants 10, novel_sources_expand pool 6,
presentation_phase3 frames 4, announcement-once cards 5,
shopping FX 2, whatsapp_cost 2, singles 2. Details:
`docs/WAVE32_SUITE.md`. Resume:
`scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w32/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.
Until a campaign lands complete executed == collected with zero
failures/errors: **not green, not claimed green.**

## Wave-34 — campaign slice + queue 18 root-fixed (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Snapshot 8931a8bd, 3/112 chunks, executed 1,544, passed 1,525, failed 18, skipped 1. Queue 18/18 root-fixed incl parity media-delivered false-bug product fix. Details docs/WAVE34_SUITE_A.md. Census 58,218 test functions / 2,835 test files.

Wave35: NOT GREEN incomplete. 6/138 chunks, executed 2,382 passed 2,323 failed 46 queue 46/46 root-fixed. Census 58,218 test functions / 2,835 test files. docs/WAVE35_SUITE.md

## Wave-36 — campaign slice + queue 46 root-fixed (2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `734b7d26`
(wave 35). Advance-not-replay todo (wave-35 todo − 112 executed
+ 3 new wave-35 files = 2,543 files) on a snapshot at
`~/workspace/suite-runs-w36/`: 11/174 chunks, 154/2,543 files,
executed 3,393, passed 3,233, failed 46, errors 0, skipped 114,
wall 839 s, exit 2 INCOMPLETE (`--shards 6 --parallel 3
--chunk-files 15 --chunk-timeout 600 --deadline-seconds 720`).

Queue 46/46 addressed: product fixes — gateway `**kwargs`
adapters receive authored buttons/kwargs again, broadcast
`stop_on` abort honoured at pace 0, `/room` community root
aligned with `/cgroup`, scheduler lane-starvation inline
fallback (+ lanes partial-start cleanup), benchmark
read-your-writes drain, global `nm --json <command>` honoured;
harness/stale-pin root fixes for the rest, 6 named
cryptography-extra skips, marketing/vcpu load-only named.
Verification: 17 queue files, 411 collected, 402 passed,
6 skipped, 3 marketing wall-clock timing failures under load
(file passes 21/21 alone). Details: `docs/WAVE36_SUITE.md`.
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w36/campaign --files-from
~/workspace/suite-runs-w36/files-todo.txt --shards 6 --parallel 3
--chunk-files 15 --chunk-timeout 600 --resume`. Until a campaign
lands complete executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-37 — campaign slice + queue 69 root-fixed (2026-12-23/24)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `703f4f92`
(wave 36). Advance-not-replay todo (wave-36 todo 2,543 − 154
executed + 3 new wave-36 files = 2,392 files) on a snapshot at
`~/workspace/suite-runs-w37/`: 8/162 chunks, 117/2,392 files,
executed 2,513, passed 2,437, failed 69, errors 0, skipped 7,
wall 1,052 s, exit 2 INCOMPLETE (`--shards 6 --parallel 3
--chunk-files 15 --chunk-timeout 600 --deadline-seconds 660`).
`shard0-chunk002` timed out at 600 s with 0 executed — bisect
first on resume.

Queue 69/69 addressed: product fixes — group lobby carries the
how-to-play blurb, justice base store `_empty` implemented
(no NotImplementedError on a live path), shared agency turn
allowance remainder is zero-turns (negative), never unlimited;
harness/stale-pin root fixes for the rest (skills capability
declarations + env caps, wa identity self-chat stamp/plain
twin/live-edit fallback/MTProto edit truth, seed owner grant,
artist env cap + media.gen, entry surface, triggers warmup),
llm_learning load-only named. Details: `docs/WAVE37_SUITE.md`.
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w37/campaign --files-from
~/workspace/suite-runs-w37/files-todo.txt --shards 6 --parallel 3
--chunk-files 15 --chunk-timeout 600 --resume`. Until a campaign
lands complete executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-45 — campaign resume + queue 9 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `07b10bf8`
(wave 44). Frozen-plan campaign (`~/workspace/suite-runs-w38/
campaign`, snapshot refreshed from HEAD) resumed
`--shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 600 --resume`: **45/156 chunks, 655/2,279
files, executed 13,535, passed 13,197, failed 210, errors 15,
skipped 113, wall 613 s**, exit 2 INCOMPLETE (was 41/156,
12,522 executed, 204 failed). `shard1-chunk015` passed inside
the campaign (285 passed, 1 skipped) — the wave-44 unbounded
callable-unwrap OOM fix proven at campaign scale.
`shard0-chunk018` timed out with 341 passed / 0 failed;
`tests/test_braindispatch_census.py` ate 504 s (cold
derivation cache under isolated NM_HOME) and bisects on next
resume. 594 post-plan test files belong to the next campaign.

Queue 9/9 addressed: listing-grammar paren defaults render
bare, Kaggle corrupt-summary fallback named, vits attribution
hashes re-measured, cryptography named skip, evening-pulse
live payload/timezone pins, finetrainers clone-absent honest
skips, publicface probe pinned, commandbuttons deterministic
timer. Details: `docs/WAVE45_SUITE.md`. Until a campaign lands
complete executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-46 — campaign resume + queue 14 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `baafb432`
(wave 45). Snapshot refreshed from HEAD (was stale wave-44
code), frozen-plan campaign (`~/workspace/suite-runs-w38/
campaign`) resumed `--shards 6 --parallel 2 --chunk-files 15
--chunk-timeout 600 --deadline-seconds 600 --resume`:
**49/156 chunks, 713/2,279 files, executed 14,767, passed
14,405, failed 224, errors 15, skipped 123, wall 708 s**,
exit 2 INCOMPLETE (was 45/156, 13,535 executed, 210 failed).
shard1-chunk022 passed (316); shard0-chunk018 bisected but
closed `not-run` at the deadline (braindispatch census
cold-cache still the named slow root). 599 post-plan test
files belong to the next campaign.

Queue 14/14 addressed: Telegram injected session is the
authoritative leg (keep-alive never bypasses a fake/custom
transport; connection lock lazy-builds for revived adapters),
rob take clamped to the 10-25% law vs misbehaving rng,
skill-evolution schedule failures ledger-recorded, wave-33
platform pins flipped to 169/8 with wiring-vs-catalog
agreement, decorative-heading NFKC content pins, persona
digest re-pinned after verified sanctioned moves, bundle
11-page + URL-button primary-style pins, coremind
deterministic event-blocked dispatch proof, userbot
exactly-once-aware second send. Details:
`docs/WAVE46_SUITE.md`. Until a campaign lands complete
executed == collected with zero failures/errors: **not
green, not claimed green.**

## Wave-48 — campaign resume + queue 59 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 59/156 chunks,
859/2,279 files, executed 17,863, passed 17,389, failed 299,
errors 15, skipped 160. Queue 59 new failures root-fixed
(secprobe/songrecon caps, /arena verb-judged public scope,
ACP principal, mission kill shape). shard0-chunk021 timed
out 600s, bisects next resume. Details: `docs/WAVE48_SUITE.md`.

## Wave-49 — campaign resume + queue 20 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 62/156 chunks, 903/2,279 files, executed 18,941, passed 18,438, failed 319, errors 15, skipped 169. Details: `docs/WAVE49_SUITE.md`.

## Wave-50 — named owed root-fixed + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 63/156 chunks, 918/2,279 files, executed 19,319, passed 18,806, failed 329, errors 15, skipped 169. Named owed closed: calib uncertainty pin (evidence-shrunk scale), voice fish `[curious]` (performable beats), personal_bot arena doc drift (regenerated). New queue 12 (braindispatch3/lookup_rebuild/trial_failures). Details: `docs/WAVE50_SUITE.md`.

## Wave-51 — queue 12 root-fixed + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 68/156 chunks,
991/2,279 files, executed 20,913, passed 20,350, failed 374,
errors 15, skipped 174, wall 612s. Queue 12 root-fixed:
run-command bridge fixture now mirrors the owner context
grant (bare contexts deny-closed by design), `build` live
slash twin, needs-brain honest-note pin, lookup decorative
names NFKC-folded (wave-49 class), trial fixture NM_HOME
namespace separated from tests' own `home`. New queue 45
(browser_solved/wave21, smallmodels sklearn/wave8/contentops/
registry, parity_g2/games_spine, mission_render, caps_slice30).
Details: `docs/WAVE51_SUITE.md`.

## Wave-52 — queue 45 root-fixed + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 72/156 chunks,
1,047/2,279 files, executed 22,095, passed 21,526, failed 367,
errors 28, skipped 174. Queue 45 root-fixed. Details:
`docs/WAVE52_SUITE.md`.

## Wave-53 — queue root-fixed + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** 76/156 chunks,
1,106/2,279 files, executed 23,297, passed 22,702, failed 386,
errors 28, skipped 181, wall 551s (was 72/156, 1,047 files,
22,095 executed, 367 failed, 28 errors). Snapshot isolated from
concurrent builders (`git archive HEAD` 2a4339d5 to
`~/workspace/suite-runs-w53/snapshot` + this builder's files
overlaid), frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`), `--shards 6
--parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 480 --resume`, sandbox venv, env -i.
New chunks: shard2-chunk021 (7 failed), shard2-chunk022
(1 failed), shard2-chunk023 (4 failed), shard3-chunk000
(7 failed); shard0-chunk021 bisected leaves re-ran clean
(295/295, chunk still records its prior timeout). Recorded
totals still carry pre-fix failures inside frozen chunk
summaries until those chunks re-run; isolated whole-file runs
below are this wave's proof. Full-suite green remains owed
and is not claimed.

Queue from wave 52 reproduced isolated first: 11 failed +
13 errors across bot_menu_session/d18p5/staged_set/batchc/
ws3p6 (research_loop's 2 passed isolated — chunk pollution,
below). Root-fixed, not quarantined:

- **bot_menu_session 4**: menu paging measured raw lines, so
  card framing + HTML-escape expansion rendered pages past
  the 3,200 budget (3,772/4,032 chars) — paging now measures
  escaped lines and reserves framing. Home pin now expects
  the designed surface name/number forms. Gated-bot pin now
  follows the audience law: stranger on the bot is
  public-only, owner's DM on the same bot keeps Power.
- **d18p5_cancel_receipts 1**: queued-cancel leg needs a
  genuinely queued job; fixture pins `workers=1` (parallel
  default finished the job before the cancel landed).
- **research_loop 2**: `pick_topics` harvests the
  process-global failure ledger, so a sibling test's recorded
  failures leaked in as topics in-chunk; Topics/Tick classes
  clear the ledger in setUp.
- **staged_set 1 + 13 errors**: master still was a hardcoded
  `~/.cache` path on one machine; fixture now paints a real
  deterministic 1280x720 master (bottle in its measured box)
  in tmp.
- **batchc_recoverability 1**: parallel mission wave settled
  outcomes only when the whole wave drained, so a finished
  sibling's checkpoint was held hostage by a blocked one
  (completed_steps read [s1, s2] with s3's effect done) —
  OK outcomes now settle/checkpoint as they land, failures
  still settle after the wave in plan order. Drill waits for
  the durable checkpoint, not just effects.
- **ws3p6_content_cell 3**: fake scheduler still spoke the
  retired schedule_once shape; it now arms canonical
  `add()` one-shot `__draft_post__` jobs and fires through
  `fire_draft_post`; neither-shape pin names the
  non-canonical refusal.
- **wave21_workkind 1** (new queue, fixed same wave):
  `submit_entrypoint` passed idempotency/owner/verify
  kwargs it never declared (NameError on every call) —
  signature now declares and forwards them.
- **wave32_platform 1 NOT fixed here**: catalog counts moved
  (implemented 169/partial 8 vs pinned 159/18) — census
  counts are the integrator's lane this wave, left named.

Proof (isolated venv, env -i, separate HOME/NM_HOME/TMPDIR):
bot_menu + d18p5 + research_loop + ws3p6 + caps_slice25
neighbour = 108 passed; staged_set = 15 passed; batchc
killed-mission drill = 1 passed (305s, stale-claim window);
wave21 kind leg = 1 passed.

Owed (named, not claimed): 80 chunks remain in the frozen
record; new queue 18 (gapfix_bughunter 5, github_public_read
3, wave5_cli_boot 3, source_retry_bound 2, member_lookup 1,
pvp 1, wisdom_corpus 1, learn_tutor 1, mcp_server 1) plus
wave32 catalog counts (integrator); recorded 386-failure +
28-error totals include pre-fix classes until chunks re-run;
next campaign must include post-plan test files; full-suite
green.

## Wave-54 — carnival/guild/motion wiring parity + queue 18 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Wave-53 queue 18
(gapfix_bughunter 5, github_public_read 3, wave5_cli_boot 3,
source_retry_bound 2, member_lookup 1, pvp 1, wisdom_corpus 1,
learn_tutor 1, mcp_server 1) root-fixed; wave32 catalog already
169/8 at wave-53 HEAD. Queue proof isolated: 253 passed,
2 skipped. Census 59,325 test functions / 2,916 test files;
993 registered commands (545 public); arena 182 primaries
(+8 carnival +9 guilds +2 motion cards), parity missing 0,
WA/TG cells degraded until live tap/photo proof with Stephanie.
Full-suite green still owed, not claimed.

## Wave-55 — campaign resume + queue 50 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `93b62378`
(wave 54). Snapshot isolated from concurrent builders
(`git archive HEAD` to `~/workspace/suite-runs-w55/snapshot`),
frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`), `--shards 6
--parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 540 --resume`, sandbox venv, env -i:
**81/156 chunks, 1,180/2,279 files, executed 24,936, passed
24,290, failed 436, errors 28, skipped 182, wall 1,093 s**,
exit 2 INCOMPLETE (was 76/156, 1,106 files, 23,297 executed,
386 failed, 28 errors). New chunks: shard2-chunk024 (2 failed),
shard2-chunk025 (passed), shard3-chunk001 (6), shard3-chunk002
(12), shard4-chunk000 (30, 596 s); shard0-chunk021 bisected
leaves re-ran 295/295 clean. Recorded totals still carry pre-fix
failures inside frozen chunk summaries until those chunks re-run.

Queue 50/50 root-fixed: double_send_sweep counted the
private-lane pointer as a second answer (wave-28 false-double
class, never carried into the sweep) — pointer excluded from
answer counting and a pointer/chat law now proves exactly one
pointer in the group and the personal answer never in the group;
edit_loop/trendclip fixtures mirror the owner context grant
(bare contexts deny-closed, wave-51 law) and the trendclip
unknown-job pin follows the CR-10 dict_ok Err protocol;
faster-whisper pin asserts the >=1.1 floor, not the old exact
string; redteam S8 allowlists api/mcp_server.py (mints only
after human elicitation/MRTR accept, verified) and the register
test declares capability="none", read_only=True; skills arena
pins NFKC-fold decorative glyphs; reply_keyboard fixture
carries gateway observer state. Proof isolated: 264 collected
across the 5 queue files + 2 trendclip tests, exit 0.
Details: `docs/WAVE55_SUITE.md`. Until a campaign lands
complete executed == collected with zero failures/errors:
**not green, not claimed green.**

## Wave-57 — fleet command + deep seasonal wiring + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Frozen-plan campaign
resumed from the wave-56 base snapshot: **87/156 chunks,
1,269/2,279 files, executed 26,737, passed 26,055, failed 469,
errors 28, skipped 185, wall 577 s** (was 84/156, 25,836
executed). Recorded totals still carry pre-fix failures inside
frozen chunk summaries until those chunks re-run; details in
`docs/WAVE57_SUITE.md`. Census 59,562 test functions / 2,927
test files; 1015 registered commands (566 public; +1 owner-only
`/fleet`, +7 deep seasonal primaries
`arena_seasonal_{arc,combo,personal,economy,countdown,chain,traditions}`);
arena 203 primaries, parity missing 0, WA/TG cells degraded
until live tap proof with Stephanie. Full-suite green still
owed, not claimed.

## Wave-58 — accounts strip + family owner-config + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Frozen-plan campaign
resumed from the wave-57 base snapshot (`c270225f`): **89/156 chunks,
1,298/2,279 files, executed 27,257, passed 26,576, failed 468,
errors 28, skipped 185, wall 686 s** (was 87/156, 26,737 executed).
Wave-57 queue of 15 root-fixed in the live tree; new queue of 4
classified in `docs/WAVE58_SUITE.md`. Census 59,601 test functions /
2,929 test files; commands unchanged 1015 (566 public), parity
missing 0. Accounts identity-bank moral/artificial strip and
family-safety owner-config audit: `docs/WAVE58_ACCOUNTS_STRIP.md`,
`docs/WAVE58_FAMILY_SAFETY.md`. Full-suite green still owed, not
claimed; live proof with Stephanie still owed.

## Wave-59 — multi-account strips + owner-config chat words + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Frozen-plan campaign
resumed from the wave-58 base snapshot (`7be87464`): **92/156 chunks,
1,341/2,279 files, executed 28,223, passed 27,525, failed 475,
errors 28, skipped 195, wall 895 s** (was 89/156, 27,257 executed).
Wave-58 queue of 4 root-fixed in the live tree; new queue of 7
classified in `docs/WAVE59_SUITE.md`. Census 59,638 test functions /
2,931 test files; commands unchanged 1015 (566 public), parity
missing 0. Connector second-account + TrialVault one-per strips:
`docs/WAVE59_MULTI_ACCOUNT.md`. Full-suite green still owed, not
claimed; live proof with Stephanie still owed.

## Wave-60 — masquerade ball + anticipation drills + campaign resume (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Frozen-plan campaign
resumed from the wave-59 base snapshot (`9a88b88b`): **96/156 chunks,
1,398/2,279 files, executed 29,458, passed 28,712, failed 522,
errors 28, skipped 196, wall 684 s** (was 92/156, 28,223 executed).
Wave-59 queue of 7 root-fixed in the live tree; new queue of 47
classified in `docs/WAVE60_SUITE.md`. Census 59,675 test functions /
2,933 test files; commands unchanged 1015 (566 public), parity
missing 0. Arena Masquerade Ball behind the carnival door (zero new
primaries); anticipation pre-mortem rehearsal drills proving all 27
guard mechanisms by execution on fake legs. Full-suite green still
owed, not claimed; live proof with Stephanie still owed.

## Wave-61 — queue-47 root-fixes + drill guards live wiring + campaign (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Frozen-plan campaign
resumed from the wave-60 base snapshot (`1cfa45fc`): **99/156 chunks,
1,443/2,279 files, executed 30,417, passed 29,641, failed 544,
errors 28, skipped 204, wall 626 s** (was 96/156, 29,458 executed).
Wave-60 queue of 47 root-fixed in the live tree; new queue of 22
classified in `docs/WAVE61_SUITE.md`. Census 59,689 test functions /
2,934 test files; commands unchanged 1015 (566 public), parity
missing 0. Anticipation drill guards wired live: 27 mechanisms mapped
to real guards, 15 proven / 12 proven-with-gap on fake legs, hourly
idle-lane caller (`docs/WAVE61_DRILLS.md`). Full-suite green still
owed, not claimed; live proof with Stephanie still owed.
