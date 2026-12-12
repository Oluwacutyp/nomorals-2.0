# Storage — systems map, surfaces, retention, restore

One dashboard core (`nomorals/storage/health.py:storage_health`) backs
every surface, so chat, CLI and brain can never disagree. It is
read-only: **no surface migrates on read** (`nm doctor` included —
`nm doctor --migrate` is the explicit opt-in).

## The backup systems (labelled, never conflated)

| System | What | Where | Retention knob |
|---|---|---|---|
| **local** | `BackupManager` snapshots (`nomorals/storage/backup.py`), optional blob sidecar + git push | `backup.dir` (`manifest.json` list + `nomorals-*` files) | `backup.keep` (≤0 = keep all), `backup.interval_seconds` (0 = off) |
| **coordinator** | Encrypted offsite generations (`nomorals/backup/coordinator.py`): snapshot → encrypt → GitHub Releases (or outbox) → prune | same `backup.dir` (`backup-<stamp>/` dirs), vault key required | `backup.coordinator_keep_last/daily/monthly` (negative = unlimited), cadence `backup.coordinator_cron` / `coordinator_drill_cron` |
| memory | `/memories backup` — whole memory store snapshot | chosen dest | manual |
| group | `/gbackup` — one group's state export | chat file | per-group schedule |

`backup.keep` governs **only** local snapshots; the coordinator has
its own `coordinator_keep_*` ladder. That split is deliberate: the
local window is a count, the offsite policy is last+daily+monthly.

Copy 1 of the 3-2-1 story is the live DB itself. The replicator
(`storage/replication.py`) is an on-demand snapshot tool, not a
continuously running shipper — no copy is claimed for it unless you
schedule it yourself.

## Surfaces

Chat (owner-only, designed output, buttons + copyable commands):

- `/storage [status|check [full]|vacuum [yes]|optimize|migrations|backups|prune [dry-run|run yes]]`
- `/backup [status|list [local|coordinator]|run [local|coordinator]|ship|drill [id]|verify [local|coordinator] [id]|key [show]]`
  — bare `run`/`verify`/`drill` = coordinator; `local` names the
  snapshot system. **Restore is not a chat verb** (it replaces live
  data): local restore is `nm backup --restore <name>` (safety copy
  taken first), coordinator restore is the `RESTORE.md` recipe in
  each generation.
- `/db tables|schema|query|counts` — read-only SQL, limit forced
  (default 25, max 5000).

CLI:

- `nm storage status|check [full]|vacuum|optimize|migrations|backups|prune [--dry-run] [--json]`
- `nm db vacuum|check [full]|migrate-status|optimize` (aliases of the above)
- `nm backup [list|verify|prune] [--create] [--restore NAME] [--push]`
  = local; `nm backup ship|run|drill` = coordinator;
  `nm backup run local` / `verify local` name the local system.
- `nm doctor [--migrate]` — read-only by default; reports schema
  current/latest/pending. `--migrate` applies and is labelled.
- `python -m nomorals.backup plan|snapshot|drill|prune|ship` — offline coordinator CLI.

Brain tools (Devon can act on request, not only on schedule):
`storage_status`, `storage_check` (db.read); `storage_vacuum`,
`storage_prune` (db.admin, prune defaults to dry-run);
`backup_now`, `backup_list`, `backup_verify` (sys.backup, `system`
= coordinator | local | both, labelled in every result).

## Retention housekeeping

One durable beat, `storage-housekeeping`
(`storage.housekeeping_interval_seconds`, default 3600, 0 = off),
payload `__storage_housekeeping_tick__` (routine authority). Each leg
is individually switchable (`storage.housekeeping_*`):

| Leg | Default | Semantics |
|---|---|---|
| KV expired | on | expired-TTL rows purge (designed TTL semantics) |
| docstore expired | on | same, document-store seam |
| queue finished | on, 7d | done/dead rows older than `housekeeping_queue_retention_seconds` (0 = keep forever) |
| blob trash | retention 0 | **never empties by default**; set `housekeeping_blob_trash_retention_seconds` > 0 to empty old trash |
| blob orphans | off | opt-in delete of unindexed blob files |
| blob tmp | on, 1h | stale atomic-write tmps |
| FTS | on | drift report + optimize (no deletes; `storage.fts=false` disables FTS entirely) |
| analytics exports | retention 0 | never deletes by default |
| DB optimize | off | `PRAGMA optimize` per beat |
| local backup-if-due | `backup.interval_seconds` | creates a local snapshot when the newest is older than the interval (0 = off) |

No hard caps: every retention can be set to keep-forever/unlimited,
and deletion-by-age legs default to never where the data wasn't
already designed to expire.

## Restore

- Local: `nm backup verify` (restore-checked), then
  `nm backup --restore <name>` — a safety copy of the live DB is
  taken first.
- Coordinator: follow `RESTORE.md` in the generation (download parts,
  verify SHA-256 **before** decrypting, decrypt with the vault/offline
  key, integrity-check, put files back), then verify the coordinator
  system with `/backup verify` or `nm backup drill`. Note
  `nm backup verify` checks the **local** system, not a coordinator
  generation.
- Drill monthly (default 1st 03:00) proves the latest generation
  decrypts and verifies; `/backup drill` runs one now.

## Design notes (mined, tested before judging)

- **restic** (forget -> prune -> check, dry-run first): adopted the
  order and the dry-run discipline — `/storage prune` defaults to
  dry-run, retention is policy-shaped (keep-last/daily/monthly on the
  coordinator, configurable, negative = unlimited), and the
  housekeeping beat runs a **scrub leg** verifying the newest local
  backup every beat, stamping `storage:last_backup_verified` in kv.
  Rejected: content-defined chunking/dedup packs — blobs are already
  content-addressed and the DB snapshot is one file; chunking would
  duplicate the blob store for no measured gain.
- **Litestream** (WAL-frame shipping, sentinel restore verification,
  last-verified alerting): adopted sentinel-style verification
  (scrub leg + monthly restore drill + last-verified stamp separate
  from backup age). Rejected for now: continuous WAL shipping as a
  second replication engine — `storage/replication.py` snapshots via
  the backup API (committed-frames-only, same correctness property);
  WAL shipping is the recorded next step if RPO needs to go below
  the backup cadence, and it must replace, not duplicate, replication.
- **Health history**: every housekeeping beat records a compact
  health snapshot (`storage:health_history` in kv, keep configurable,
  0 = all) so Devon can reason over storage trends herself —
  observability seam for self-improvement loops.
