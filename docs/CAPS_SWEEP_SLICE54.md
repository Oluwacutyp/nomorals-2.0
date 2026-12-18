# CAPS sweep — slice 54: last stale migration snapshots + the shared constant

Branch: `feat/games-classes-improve-slice54`, base `f1ab025` (slice 53
head). Worktree: `~/workspace/nomorals-2.0-gc-s54`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s54/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_context_pass56.py::test_migration_87_registered` — stale pin 88 | Fixed (test-side, pin → shared constant) — live latest is 96; v87 intact |
| 2 | `test_gapfix_notif_dedupe.py::TestMigrationV90` — stale pin 90 | Fixed (test-side, pin → shared constant) — v90's own index verified live after a full migrate |
| 3 | Shared constant so the next migration doesn't stale three files at once | Done (production, `nomorals/storage/migrations.py`): `LATEST_MIGRATION_VERSION`, derived from `MIGRATIONS` itself; all five "latest == N" pins now assert against it; new test proves the constant tracks the list by construction |
| 4 | Sweep for any other stale version pins | Done — one more stale pin found in the same family (`test_storage_persistence_d.py`, 91, both `latest_version()` and `summary.version`), fixed the same way; the slice-53 v89 pin (96) and the v95-renumber pin (96) converted to the constant too. No other stale migration-version pins exist in the test tree |

One production file changed (`nomorals/storage/migrations.py`: the
constant + `latest_version()` returning it — the migration list is
untouched, no migration's SQL/fn/checksum changed). Everything else
is test-side or doc numbers. Correction to the task brief: the
migration list lives in `nomorals/storage/migrations.py`, not
`schema.py` — `schema.py` holds the `Migration` class and the
`MigrationRunner`; the constant went where the list lives.

## 0. Live facts (probe `probe_latest.py`, log `probe_latest.log`, pristine base)

- `latest_version() == 96`; `len(MIGRATIONS) == 96`; versions
  contiguous 1..96, unique.
- v87 `conversation_scope_rekey`, v88
  `notifications_doc_and_digest_fold`, v89
  `news_items_delivery_index`, v90 `notifications_dedupe_index`,
  v91 `hashchain_columns`, v92 `scheduler_detached_progress`, v93
  `memory_governance_tombstones_weight_audit`, v94
  `total_recall_message_index`, v95 `media_queue_chat_id`, v96
  `scheduler_engine_root` — one row each.
- Full `migrate()` on a fresh db: `summary.version == 96`, 96
  applied, second migrate applies nothing (`applied == []`),
  `MAX(version)` in `schema_migrations` is 96.
- v87 recorded once under its name; v89 `idx_news_items_delivery`
  present + `delivery_state` column present; v90
  `idx_notifications_dedupe` present + `kind`/`title`/`created_at`
  columns present; v95 `chat_id` on `media_queue`; v96
  `firing_claim` on `schedule_jobs`.

## 1. `test_migration_87_registered` — pin 88 → constant

Baseline (pristine base, file alone): 14 passed, 2 failed — the
migration pin (`96 != 88`, reproduced before any edit) and the
pre-existing unrelated history test (see §6).

The 88 pin was set 2026-11-06 when v88 shipped. Since then eight
migrations shipped (v89–v96, names in §0). The pin now asserts
`latest_version() == LATEST_MIGRATION_VERSION` with that accounting
in the comment. The test's subject is unchanged: v87 stays
registered, exactly once, under `conversation_scope_rekey`.

## 2. `test_v90_applies_and_indexes_dedupe` — pin 90 → constant

Baseline (pristine base, file alone): 7 passed, 1 failed — the pin
(`96 != 90`, reproduced before any edit).

The 90 pin was set when v90 was latest. Since then six migrations
shipped (v91–v96). The pin now asserts against the constant with
that accounting. The test's real content is intact and was verified
independently of the version number: `_mem_db()` runs a FULL
`db.migrate()` (`Database(":memory:")` + `migrate()`), so the
`idx_notifications_dedupe` assertion below the pin is v90's own
index present after the whole chain applies — confirmed live by the
probe (§0), not just by the version number. The companion
`TestDedupePlan` tests (query plan SEARCH on the index / SCAN without
it) pass before and after.

## 3. The shared constant

`nomorals/storage/migrations.py`, directly after the `MIGRATIONS`
tuple:

```python
LATEST_MIGRATION_VERSION = max(m.version for m in MIGRATIONS)

def latest_version() -> int:
    return LATEST_MIGRATION_VERSION
```

Added to `__all__`. One derivation, from the list itself — not a
second hand-maintained number. The next migration moves the constant
automatically; the tests below never need another re-pin.

Deliberately NOT folded into the existing ratchet:
`tests/registry_census.py` already has `SCHEMA_VERSION = 96` /
`MIGRATION_CENSUS = 96`, checked by `test_audit_fix_docs.py`
(`TestSchemaPin`) and `test_stale_numbers.py`. That ratchet is
hand-pinned on purpose — it is the tripwire that catches a migration
added without its accounting. It stays the ratchet; the new constant
is the derived source of truth the migration tests assert against.
The two agree today (`latest_version() == SCHEMA_VERSION == 96`,
proven by `TestSchemaPin`, which passes).

Converted pins (all "latest == N" literals, none of them a
per-migration content assertion):

| File | Was | Now |
|---|---|---|
| `tests/test_context_pass56.py:323` | `== 88` | `== LATEST_MIGRATION_VERSION` |
| `tests/test_gapfix_notif_dedupe.py:106` | `== 90` | same |
| `tests/test_storage_persistence_d.py:320,324` | `== 91` (both `latest_version()` and `summary.version`) | same; test renamed `test_migrate_reaches_88` → `test_migrate_reaches_latest` (the name had gone stale twice over; no other reference to the old name exists in tree or docs) |
| `tests/test_gapfix_db_stall.py:128` (slice-53 v89 pin) | `== 96` | same |
| `tests/test_migration_v95_renumber.py:74` | `== 96` | same |

Per-migration lookups by version number (`m.version == 87/95/96`
in the content assertions, `_V95`/`_V96` in the renumber test) are
content assertions, not "latest" pins — left as literals.

New test class `TestLatestMigrationConstant` in
`tests/test_migration_verification.py` (3 tests) proves the constant
tracks the list by construction, not by comparing it against another
literal:

- `test_constant_equals_latest_version`
- `test_constant_is_max_of_the_migration_list` (recomputed from
  `MIGRATIONS` inline)
- `test_versions_are_contiguous_1_to_latest` (versions ==
  `list(range(1, LATEST + 1))`, and therefore
  `len(MIGRATIONS) == LATEST_MIGRATION_VERSION`; no repeatable
  migrations exist in the list, verified live)

## 4. Sweep for other stale version pins

Grep of the test tree for `latest_version()`, `SCHEMA_VERSION`,
`len(MIGRATIONS)`, `Migration(` counts and `== 8x/9x` literals
pinning a migration/schema version. Complete inventory of literal
"latest == N" pins: the five above — no others. Everything else in
the family is dynamic and current:

- `test_migration_verification.py`, `test_storage.py` (×4),
  `test_migration_v11_repair.py` (×2) — assert against
  `latest_version()` itself.
- `test_ten_packages_expose.py:254` —
  `int(m.group(1)) == latest_version() == len(MIGRATIONS)`
  (ROADMAP `schema version:` line; passes).
- `test_audit_fix_docs.py:95-98` — assert against the
  `registry_census` ratchet (`SCHEMA_VERSION`/`MIGRATION_CENSUS` =
  96, current).
- `test_research_loop.py:336` (`>= 64`), `test_wave71_decoder.py:636`
  (`>= 23`) — lower bounds, current.
- `test_migrations_frozen.py` — no version pins (checks no
  `record_failure` calls / no failures-ledger import).
- `test_stale_numbers.py` — the doc-numbers gate; see §5.

## 5. Doc numbers (consequence of this slice, per the gate's own rule)

This slice adds 3 test functions and ~14 non-blank non-comment lines
to `nomorals/`, which moves the counts `test_stale_numbers.py`
re-derives. That gate was already red on the pristine base — the
README quoted 52,996 test functions while the base tree already held
53,010 (14 of drift from slices 48–53, plus line-count drift). Live
re-measurement after this slice (`_tree_counts`, log
`live_counts.log`): 53,013 test functions, 2,549 test files,
2,251,745 non-blank non-comment lines across 5,851 files
(1,470,350 lines in `nomorals/` across 3,276 files). README.md (3
lines) and `docs/SUITE_RUNTIME.md` (date/branch + counts) updated to
those values, attribution re-measured 2026-12-16 on
`feat/games-classes-improve-slice54`. `test_stale_numbers.py` now
passes 7/7. It was failing on the after-change run before the doc
update (the counts test); it necessarily fails on the pristine base
too — the base tree already holds 53,010 test defs (measured by
extracting base `tests/` via `git archive f1ab025`, log
`live_counts.log` has the method) against the README's 52,996, so
the counts assertion cannot pass there either. No base test run of
the file was done; the failure on the base follows from the counts
themselves.

## 6. Test numbers

Runner (all runs): `TMPDIR=~/workspace/cap-sweep-scratch/s54/tmp
~/.venv-s10/bin/python -m pytest <files> -p no:cacheprovider`.
(An early `-q` + file-redirect combination swallowed pytest's
summary line; counts below are from the summary lines of the
`--tb=no` / `--tb=short` runs, logs in the scratch dir.)

Baselines (pristine base `f1ab025`, each file alone):

| File | Total | Passed | Failed |
|---|---|---|---|
| `test_context_pass56.py` | 16 | 14 | 2 (migration_87 pin + history, see below) |
| `test_gapfix_notif_dedupe.py` | 8 | 7 | 1 (v90 pin) |
| `test_storage_persistence_d.py` | 23 | 22 | 1 (91 pin) |
| `test_migration_v95_renumber.py` | 4 | 4 | 0 |
| `test_gapfix_db_stall.py` | 14 | 14 | 0 |
| `test_audit_fix_docs.py` | 15 | 14 | 1 (clock inventory, see below) |
| `test_stale_numbers.py` | 7 | 6 | 1 (counts test — derived, not run on base: base tree holds 53,010 test defs vs README's 52,996; see §5) |

After:

| File | Total | Passed | Failed |
|---|---|---|---|
| `test_context_pass56.py` | 16 | 15 | 1 (history only) |
| `test_gapfix_notif_dedupe.py` | 8 | 8 | 0 |
| `test_storage_persistence_d.py` | 23 | 23 | 0 |
| `test_migration_v95_renumber.py` | 4 | 4 | 0 |
| `test_gapfix_db_stall.py` | 14 | 14 | 0 |
| `test_audit_fix_docs.py` | 15 | 14 | 1 (clock inventory only) |
| `test_migration_verification.py` | 12 | 12 | 0 (9 before + 3 new) |
| `test_migrations_frozen.py` | 2 | 2 | 0 |
| `test_stale_numbers.py` | 7 | 7 | 0 |
| **Affected files together (9 files)** | **101** | **99** | **2 (the two pre-existing, below)** |

Neighbours `test_storage.py` + `test_stale_numbers.py` +
`test_ten_packages_expose.py`: **132 passed, 2 failed** — the two
failures are the pre-existing expose-backend ones (below). An
earlier neighbour run (`test_storage.py` +
`test_migration_verification.py` + `test_stale_numbers.py` +
`test_ten_packages_expose.py`) showed the same 2 expose failures
plus the counts test, which §5 has since fixed.

Pre-existing failures, reproduced on the pristine base, NOT touched
(out of scope — different queues):

- `test_context_pass56.py::ScopeAttachTests::test_history_survives_session_end_and_restart`
  — fails alone on the base: history list differs (the restarted
  session returns one fewer message than expected). A
  memory/summary behaviour difference, not a migration issue.
- `test_audit_fix_docs.py::TestInjectableClockInventory::test_no_direct_time_calls_in_wired_files`
  — fails alone on the base: `nomorals/core/policy.py` contains
  `time.time(` (in source text the gate forbids). Unrelated to
  migrations.
- `test_ten_packages_expose.py::TestIntegrationsExpose::test_email_backends_honest`
  and `test_calendar_backends_honest` — fail alone on the current
  tree (and neither file is in this slice's diff):
  `describe_email_backends()` by default does NOT advertise the
  `browser` row (M-20 removal default in
  `nomorals/integrations/expose.py:92-131` — opt in with
  `include_unimplemented=True`), but the tests call it with no args
  and index `by_name["browser"]` / `by_name["caldav"]`
  (`KeyError`). Test-vs-production disagreement in the integrations
  expose layer; `expose.py` does not import migrations at all, so
  this slice cannot be the cause.

Flake noted, not chased: the first combined 6-file baseline run
failed
`test_migration_v95_renumber.py::test_scheduler_v95_row_renumbers_and_media_v95_applies`
with `StorageError: duplicate column name: chat_id`; the file passes
alone (4/4), passes in every pair and in the 4-file combination, and
passed on the re-run of the exact 6-file set and in the final
9-file combined run. Timing-dependent (the rewind helper's DDL
through the write-agents pool), not a deterministic order
interaction — recorded here, not fixed; a later slice may look at
the rewind helper if it recurs.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s54/boot-home`): **exit 0**
(took ~4.3 min wall, mostly startup; log `logs-doctor.log`). The
line "Devon: ready" does **not** appear anywhere in the output
(doctor does not print it — not claimed). Doctor reports "NoMorals
Core 0.1.0 profile=workstation", database integrity ok. The fresh
home reports "schema v0 (latest v96, 96 pending, read-only)" — the
empty fresh home, consistent with the v96 latest, not a regression.
8 ✗ rungs, the same environmental provision-on-demand set as slices
51–53, none related to this slice: `php-web` (no PHP runtime),
`temurin-jdk`, `ghidra-headless`, `unblob`, `binwalk` (probe-only, no
binary channel), `tshark` (probe-only), `frida`, `gdb`.

## Leftovers (pre-existing on the base, not touched — out of scope)

- The three pre-existing failures in §6 (history-survives,
  clock-inventory, expose email/calendar backends) — different
  queues, each needs its own slice.
- The renumber-test flake (§6) — timing-dependent, single occurrence
  across many runs; needs a recurrence before it is worth chasing.
- `test_writer_actor.py`'s four death tests still mirror
  `test_write_agents.py`'s `AgentsDeathTests` (slice 53 leftover) —
  de-duplication via a shared helper, without dropping coverage.
- Sibling preview lines with the split-`cmd()` shape from slice 51
  §2 (`runtime_group.py:12331-12333`, `12451`) — untouched, still
  slice 51's leftover.

## Files changed

- `nomorals/storage/migrations.py` — `LATEST_MIGRATION_VERSION`
  (derived from `MIGRATIONS`), `latest_version()` returns it,
  added to `__all__`. No migration touched.
- `tests/test_context_pass56.py` — 88 pin → constant, accounting.
- `tests/test_gapfix_notif_dedupe.py` — 90 pin → constant, accounting.
- `tests/test_storage_persistence_d.py` — 91 pins → constant,
  accounting; test renamed `test_migrate_reaches_88` →
  `test_migrate_reaches_latest`.
- `tests/test_gapfix_db_stall.py` — slice-53 96 pin → constant.
- `tests/test_migration_v95_renumber.py` — 96 pin → constant.
- `tests/test_migration_verification.py` — new
  `TestLatestMigrationConstant` (3 tests).
- `README.md`, `docs/SUITE_RUNTIME.md` — re-measured counts (§5).
