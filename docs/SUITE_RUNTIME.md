# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-24, wave-65 working tree
- **Test files:** 2,942 (`tests/test_*.py`)
- **Test functions:** 59,795 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,793,308 non-blank, non-comment lines across 7,026 files (1,876,791 lines in `nomorals/` across 4,041 files)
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


## Campaign — current state (2026-12-24, wave 65)

Status: **NOT GREEN — campaign INCOMPLETE.** Per-wave reports are no
longer kept in the repo (git history holds them; docs budget gate
`tests/test_docs_budget.py` bans report-class docs). This section is
the living record; update it in place, never append wave spam.

Frozen-plan campaign (2,279 planned files; post-plan test files not
yet in plan): **114/156 chunks, 1,664/2,279 files, executed 34,883,
passed 34,035, failed 550, errors 44, skipped 254** at wave-65 slice
(base `2a6dca5e`, clean snapshot, parallel 3, deadline 800 s, wall
1,394 s, exit 2 INCOMPLETE). New chunks (+5): shard3-020 (291
executed, 1 fail), shard3-021 (298, 1 fail, 11 skipped), shard4-010
(299, 7 fails; bisected on its wave-64 timeout), shard4-011 (296,
1 fail, 9 errors), shard5-002 (299, 3 fails); shard4-012 timed out
at 0 executed and shard0-021 timed out again (295 executed, 1 fail)
— both still incomplete. Failure nodes 572 -> 594 (22 new, 0 gone).
Recorded totals carry pre-fix classes until chunks re-run: the
wave-64 leftovers and all 22 new nodes were root-fixed in the
wave-65 tree and verified targeted isolated (not yet re-run
in-campaign): owner proposal approve/deny taps in a DM bypass the
parity name-the-group remedy when the id exists in an owner queue
(dual-scope verb; treasury motions from a DM still name the group),
treasury card pin carries its standing Slots door, WhatsApp /menu
groups row pin follows the help name font and the plain-words /
groups-&-communities section keys no longer collide (`list
plainwords` vs `list groups`), surface manifest lists the
living-world arena menu group, proxy_rotate test calls carry
SYS_CONFIG capabilities, abstention-gate rig runs as the owner DM
(owner-private memories), command-matrix pins assert the parity
private lane (DM + room pointer) instead of the ephemeral stamp,
sudoku unlock announcement asserted in the move-return channel,
music-ask pin carries the adaptive Home door, WhatsApp outbox
flush stub accepts `reprobe`, renderer ladder pin carries the
software3d rung and probes a fake rust binary (no rustup download
in tests), apkforge A5 skips honestly by name when its toolchain
cannot provision on an isolated host (9 errors -> 9 skips). 42
chunks remain (shard3-022..025, shard4-012..025, shard5-003..025,
shard0-021 timeout); next campaign must include post-plan files
(663) and re-run fixed chunks to clear recorded failures.

Drill guards: 27 mechanisms, **26 proven / 1 proven-with-gap /
0 failed** fake legs (deploy handshake closed wave 64; remaining gap:
182 duration-shaped + 1,063 unshaped time.time() sites outside
scheduling departments, ratcheted; wave 65 migrated 299 wall
reads to monotonic, duration 420 -> 182).

Docs compaction wave 62: `docs/*.md` 536 files/6.80 MB -> 111/1.049 MB;
`docs/` 50.96 MB -> 1.354 MB (benchmark videos deleted, history keeps).
Disk resilience: whole-update preflight (pack+checkout+snapshot+
headroom), own-consumer quotas/cleanup, partial-pull recovery,
low-disk watcher, sparse/shallow route — `/storage disk`. Repo audit:
tracked 384.7 MB, `.git` pack 742 MB (bridge binary churn in history;
history rewrite is an owner decision, not done).

Census 59,795 test functions / 2,942 test files; commands 1015
(566 public), parity missing 0. Full-suite green still owed, not
claimed; live proof with Stephanie still owed (RDP disk verdict/
cleanup/sparse, drill tick, WA/TG surfaces).
