# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-24, wave-69 working tree
- **Test files:** 2,947 (`tests/test_*.py`)
- **Test functions:** 59,849 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,796,302 non-blank, non-comment lines across 7,032 files (1,877,887 lines in `nomorals/` across 4,042 files)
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


## Campaign — current state (2026-12-24, wave 69)

Status: **NOT GREEN — campaign INCOMPLETE.** Per-wave reports are no
longer kept in the repo (git history holds them; docs budget gate
`tests/test_docs_budget.py` bans report-class docs). This section is
the living record; update it in place, never append wave spam.

Frozen-plan campaign (2,279 planned files; post-plan test files not
yet in plan): **147/156 chunks, 2,147/2,279 files, executed 44,941,
passed 43,800, failed 710, errors 44, skipped 387** at wave-69 slice
(base `320b05ea`, clean snapshot, parallel 3, deadline 1500s x2
resume runs, walls 1795s + 1771s, exit 2 INCOMPLETE; one run was
killed by a runtime restart and resumed from chunk state). New
chunks (+9): shard4-024 (4 fails), shard4-025 (7), shard5-013 (9),
shard5-014 (15), shard5-015 (6), shard5-016 (4), shard5-017 (26,
bonus past the slice); both old timeouts completed:
shard0-021 failed (297 executed, 2 fails — the infrastructure
meta-suite and a stale bridge-binary path) and shard4-012 failed
(296, 1 fail). shard5-012 timed out again (281 executed recorded,
0 fails; bisect leaves still unnamed past 3 files). Failure nodes
697 -> 754 (73 new, 16 gone). Recorded totals carry pre-fix
classes until chunks re-run: 71 of the 73 new nodes were
root-fixed in the wave-69 tree and verified targeted isolated
(70 passed, 1 skipped — crypto cert rung needs `cryptography`,
absent in the sandbox venv; not yet re-run in-campaign):
capability-grant rigs (figcraft/3d/goalclass/download-sources),
typed-Err refusal assertions + `error=` on GPU refusals, accounts
sweep crash-by-identity (parallel race), figcraft attribution
fake-clone leg, command-stack rigs (status tail, self-chat stop,
unknown-command reply), parity-g3 self-chat rig + poll
`selectable_count`, hub unauth-minimal/auth-rich probes + mesh
progress receipt kept on complete, verdict AV-unknown honesty,
context gated-owner-DM matrix, windows cp1252 help arrows,
channel-archive async wait, storage buttons, presentation
token-suffixed button data, notifier framed format, osint
parallel-probe rig, pulse scope-threaded pin, dotenv NM_HOME
rig, and the cancer cap live env read with legacy alias. The 2
remaining new nodes are in other builders' claimed files
(infrastructure meta-suite, codevideo git-history) and are not
claimed fixed here. Flagged high-radius: channel-sighting
archive rides a coalescing background beat — intermediate posts
in a burst can coalesce away; archive should split from the
network drive (dispatch change, branch+review). 9 chunks remain
(shard5-012 timeout, shard5-018..025); next campaign must
include post-plan files (663) and re-run fixed chunks to clear
recorded failures.

Drill guards: 27 mechanisms, **26 proven / 1 proven-with-gap /
0 failed** fake legs (deploy handshake closed wave 64; clock:
duration-shaped time.time() sites tree-wide 420 -> 182 (wave 65)
-> **0 (wave 66)**, wall-unshaped 1,063 -> 530 ratcheted — mostly
SQL tuple params with no provable column; remaining gap is those
530 unshaped sites, not proven).

Docs compaction wave 62: `docs/*.md` 536 files/6.80 MB -> 111/1.049 MB;
`docs/` 50.96 MB -> 1.354 MB (benchmark videos deleted, history keeps).
Disk resilience: whole-update preflight (pack+checkout+snapshot+
headroom), own-consumer quotas/cleanup, partial-pull recovery,
low-disk watcher, sparse/shallow route — `/storage disk`. Repo audit:
tracked 384.7 MB, `.git` pack 742 MB (bridge binary churn in history;
history rewrite is an owner decision, not done).

Census 59,849 test functions / 2,947 test files; commands 1015
(566 public), parity missing 0. Full-suite green still owed, not
claimed; live proof with Stephanie still owed (RDP disk verdict/
cleanup/sparse, drill tick, WA/TG surfaces).
