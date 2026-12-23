# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-23, wave-17 working tree (counts re-derived; tool census unchanged)
- **Test files:** 2,760 (`tests/test_*.py`)
- **Test functions:** 56,681 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo:** 2,557,513 non-blank, non-comment lines across 6,625 files (1,704,318 lines in `nomorals/` across 3,826 files)
- **Tool census:** 1178 tools (measured live 2026-12-22 wave-14M final reconciler
  with numpy/Pillow installed): 1178 names, 1178 schemas, 0 failed
  modules, 0 aliases, 0 deprecated, 83 needs-brain; 253 `nm` CLI
  commands / 131 aliases; 786 chat commands (338 public) — pinned in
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

Definition: sorted `tests/test_*.py` (2,760 files), every file with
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
