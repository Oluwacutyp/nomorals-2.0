# Wave 20 — legacy scheduler deletion gate

`nomorals/scheduler/scheduler.py` (the retired user scheduler) has zero
production/test imports since wave 16, but it is **not deleted yet**.
The remaining gate is runtime data, not code: a live legacy row on any
owner machine is a job someone is still owed, and deleting the module
before proving those rows are gone would strand it. This document is
the gate tooling that produces that proof, per machine.

Implementation: `nomorals/scheduler/migration.py` (gate section at the
bottom), CLI in `nomorals/cmdline/commands/schedule.py`, proof tests in
`tests/test_wave20_legacy_gate.py`. The legacy module itself is
untouched by this wave.

## Commands

```bash
nm schedule legacy-gate scan    [--home PATH] [--db PATH]... [--json]
nm schedule legacy-gate proof   [--home PATH] [--db PATH]...
                                [--machine-label X] [--out PATH]
                                [--force-owner-override REASON] [--json]
nm schedule legacy-gate verify  [--proof PATH] [--home PATH]
                                [--machine-label X] [--max-age-days N]
                                [--json]
```

Home resolution: `--home` > `settings.home` > `$NM_HOME` >
`~/.nomorals`. Exit codes: `0` ready / proof verifies ready, `1`
blocked or proof does not verify, `2` usage error.

- **scan** — read-only census. Writes nothing, creates nothing (not
  even the home directory). Exit 1 while blocked, so it composes in
  scripts.
- **proof** — runs a scan and writes the proof record (default
  `<home>/legacy-gate-proof.json`, atomic tmp+rename; `--out` to put
  it elsewhere, e.g. to attach to the deletion change). The scan
  itself stays read-only; the proof file is the only write.
- **verify** — re-checks a proof record against the machine as it is
  now (default proof path as above). Use it right before deleting:
  a proof is evidence about one machine at one moment, not a
  permanent licence.

## What the scanner does

Every `*.db` / `*.sqlite` / `*.sqlite3` under `<home>/data` is opened
read-only (`mode=ro` + `PRAGMA query_only`; the internal write adapter
raises, so a planner bug cannot mutate a scanned file). `--db PATH`
(repeatable) scans exactly those files instead — for a store that
lives outside the data directory.

Per database it records: legacy tables present
(`scheduled_tasks`, `cron_jobs`, `reminders`, `event_hooks`,
`task_runs`, `scheduler_migrations`, `scheduler_migration_journal`,
`scheduler_migration_lock`), counts by status/kind, and a
**legacy-content fingerprint** — SHA-256 over the legacy schema plus
every legacy row. The fingerprint is deliberately scoped to legacy
content: the daemon writing canonical jobs does not stale a proof,
but any legacy row appearing, vanishing, or changing status does.
(The whole-file SHA-256 and size are recorded too, for forensics.)

Live rows are classified by the **real migration planner in dry-run**
(`migrate_legacy_jobs(..., dry_run=True)` against a read-only adapter
plus a read-only `schedule_jobs` listing for already/conflict
detection), so the gate shows exactly what `nm schedule migrate`
would move:

- **would_migrate** — task id → canonical name (+ extra nag/catch-up
  jobs, caveats);
- **already_canonical** — canonical twin verified, legacy row just
  not marked yet;
- **unmigratable** — named per row with its taxonomy class
  (`event_hook_no_timed_twin`, `closure_action_no_tool_twin`,
  `unknown_status`, …; see `UNMIGRATABLE_CLASSES`).

Counts reconcile: `live == would_migrate + already_canonical +
unmigratable`, or the database blocks as `counts_unreconciled`.

## Verdict logic (fail-closed)

`ready` only when **every** scanned database is readable, reconciled,
and free of blockers. Anything unknown blocks, by name — unknown is
never read as zero:

| Blocker class | Meaning |
|---|---|
| `live_rows_remain` | Any live row (pending/paused/snoozed/parked/running/quarantined, or an unrecognised status — unknown counts as live). Even a migratable row blocks: migrate first, then re-prove. Unmigratable rows additionally block under their own class, per task id. |
| `db_unreadable` | File cannot be opened read-only or is not SQLite. Other databases still scan; this one is unknown, therefore blocked. |
| `data_dir_unknown` | `<home>/data` does not exist — cannot prove this is the right `NM_HOME`. (An existing empty data directory is a proven zero and is ready.) |
| `orphan_companion_rows` | `cron_jobs`/`reminders`/`event_hooks` rows with no `scheduled_tasks` parent — owed work the task census alone would hide. |
| `migrated_without_ledger` | Rows marked `migrated` with no `scheduler_migrations` ledger entry. Migration writes mark + ledger in one transaction, so a bare status flip has unproven provenance. |
| `duplicate_task_id` | Exactly-once migration cannot be proven over duplicate identities. |
| `schema_unknown` | `scheduled_tasks` missing columns needed to classify rows honestly, or companion tables without `scheduled_tasks`. |
| `dry_run_failed` / `counts_unreconciled` | The planner could not classify live rows, or outcomes don't sum to the census. |
| `no_databases_named` | Explicit `--db` list was empty — nothing was proven. |

Terminal rows (`completed`/`cancelled`/`missed`/`dead`) and
ledger-proven `migrated` rows do **not** block: they are history, and
deleting the module does not delete the tables or their history. A
migration-lock row is reported as a note (fresh vs stale), not a
blocker — the lock creates no legacy rows.

## Proof record

Schema `nomorals.legacy_gate_proof/1`, JSON:

- `machine_label` (`--machine-label` > `$NM_MACHINE_LABEL` >
  hostname), `created_at` (+ ISO), `scanner_version`
  (`LEGACY_GATE_SCANNER_VERSION`; bumped when scanner semantics
  change, drift is flagged on verify);
- `home`, per-db entries (path, tables, counts, fingerprint,
  file SHA-256, would-migrate / already / unmigratable lists),
  `totals`, combined `fingerprint`;
- `verdict` (`ready`/`blocked`), `blockers` (named, with classes),
  `effective_verdict`, `owner_force`, `scope_note`;
- `proof_digest` — SHA-256 over the canonical JSON of every other
  field. Editing any count, verdict, or blocker after creation breaks
  the digest and verification fails by name. (This is tamper
  *evidence*, not a signature — anyone can regenerate a whole proof;
  what they cannot do is quietly edit one.)

## Verification

`verify` checks, and names every failure:

1. schema + **digest** (tamper/corruption);
2. **freshness** — default bound 7 days (`--max-age-days N`;
   `0` = unlimited, labelled as a warning in the result, never
   silent). A future timestamp beyond clock skew also fails;
3. **machine label** when `--machine-label` is given;
4. **currency** — re-scans the proof's home (or `--home`) and
   compares fingerprint, totals, and verdict. A legacy row that
   landed after the proof makes it stale, by name.

A blocked proof never verifies as ready, even when the record itself
is honest and current.

## Owner force (unlimited, never silent)

The owner may override the gate on their own machine:

```bash
nm schedule legacy-gate proof \
  --force-owner-override "event hook reimplemented as canonical trigger; accepting legacy row loss"
```

Rules: the reason is **required** and non-empty (a bare flag is a
usage error); the scan `verdict` and the full `blockers` list stay in
the record untouched; `effective_verdict` becomes
`ready_owner_forced` — never plain `ready` — and `owner_force`
records the reason and how many blockers were overridden. Verification
of a forced proof succeeds on integrity/currency but reports
`forced: true` with a loud warning. Forcing is a labelled decision,
not a way to make blockers disappear from the record.

## Deletion procedure (when the time comes)

1. On **each** owner machine (every `NM_HOME` that ever ran Devon):
   `nm schedule migrate` until `nm schedule legacy-gate scan` is
   `READY`, resolving each unmigratable row by name (reimplement,
   accept, or owner-force with the reason on record).
2. `nm schedule legacy-gate proof --machine-label <machine>` and keep
   the proof with the deletion change.
3. Immediately before deleting: `nm schedule legacy-gate verify` on
   each machine (freshness bound intact), plus the wave-16 import
   census still at zero (`deletion_readiness` with audited counts).
4. Only then delete `nomorals/scheduler/scheduler.py`. Legacy tables
   and migration journal/ledger stay in the databases as history;
   `migration.py` remains able to census/migrate a store that
   reappears (e.g. restored from backup) — and the gate will block
   again, truthfully, if live rows come back.

What a proof does **not** cover: other machines, other `NM_HOME`s,
backups not yet restored, or databases outside `<home>/data` that
were not named with `--db`. The `scope_note` in every proof says so.
