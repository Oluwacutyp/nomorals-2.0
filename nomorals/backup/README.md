# Backup department

Encrypted offsite backups, 3-2-1 — run as a complete corporation. The
repo holds manifests/checksums/schema/restore recipe ONLY; encrypted
blobs go to GitHub Releases (split parts), never into commit history.
Encryption is mandatory (the backup contains live session cookies); the
key lives in the vault, never in the repo, never in `.env`, never in the
department ledger. Lose the key, lose the backup — keep an offline copy.
See `RESTORE.md` for the from-zero restore recipe.

## Pipeline departments

| Stage | Sub-department | Module | Responsibility |
|---|---|---|---|
| 1 | plan | `plan.py` | include/exclude resolution, honest missing entries |
| 2 | snapshot | `snapshot.py` | SQLite online-backup + file staging, verified; label sanitised, staging ids unique |
| 3 | protect | `protect.py` | gzip → AES-256 → SHA-256 → split; entries protect in parallel lanes |
| 4 | manifest | `manifest.py` | git-native manifest (checksums/schema/recipe only) |
| 5 | ship | `ship.py` | GitHub Releases upload + durable outbox (lock-guarded, deduplicated) |
| 6 | policy | `policy.py` | retention keepers; queued/in-flight generations never pruned |
| 7 | verify | `verify.py` | restore drill naming the exact failing step |
| 8 | report | `report.py` | owner notification, failure streak (disk-full included) |
| 9 | jobs | `jobs.py` | daily backup + monthly drill |
| 10 | coordinator | `coordinator.py` | one generation: key-first → snapshot → protect → manifest → ship-or-queue → prune → report |
| 11 | corporation | `department.py` | pipeline registry, durable ledger, metrics/health/audit, learning, QA, standalone proof, parallel drain |

## Durable state

Generation truth lives in manifests + the outbox under the work dir. The
department ledger (`$NM_HOME/backup/department_state.json`, schema
`nomorals.backup.department/v1`, atomic write, corrupt-file quarantine +
recovery) carries per-action metrics and the audit trail —
observability, never a parallel truth, never key material.
`NM_BACKUP_DEPT_STATE` relocates it, `NM_BACKUP_AUDIT_MAX` bounds the
audit (`0` = unlimited).

## Recovery

Network down queues in the outbox with backoff — never a silent skip. A
generation cancelled after sealing queues for recovery ship on the next
run and is spared by retention until it ships. The S3/blob-store 4th
copy is attempted even when GitHub queueing happens. A corrupt outbox
fails loud rather than reading as empty.

## Speed (never design-down)

Queued generations drain **in parallel** on priority lanes
(per-generation FIFO, aging, backpressure, owner-interactive reserve;
repo ensured once per drain, per-generation failure isolation).
Snapshot entries encrypt in parallel. `NM_BACKUP_WORKERS` overrides lane
width without limit (`0` = sized to the work); every profile backs up
everything, encrypted — only width adapts.

## Learning

Every run/drill records into `core.department_learning` under its true
label: shipped = success, queued/cancelled = pending (owed, not done —
never success), errored = failure, token refusal = denied.
`learning_stats()` consumes `department_learning_stats` +
`evolution_targets`. Brain tool `backup_department`
(`health|metrics|learning|inventory|qa|demo|specialists|audit`) exposes
the corporation; `backup_now/list/verify` remain the generation surface.

## Standalone proof

```bash
python -m nomorals.backup demo     # offline snapshot→encrypt→manifest→drill, lanes, recovery
python -m nomorals.backup doctor   # QA gate + health
python -m nomorals.backup plan     # generation verbs unchanged: plan|snapshot|drill|prune|ship
```
