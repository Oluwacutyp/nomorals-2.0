# Storage department

Complete corporation: SQLite substrate + write agents, migrations,
durable work queue (fenced leases, batch enqueue/lease/complete/fail,
parallel `run_workers` consumer), KV, document store + sidecar
federation, blobs/S3, FTS, vectors, analytics, integrity-verified
backups, replication, parity/carry, health + parallel-leg
housekeeping.

- Department surface: `nomorals.storage.department`
  (`health|metrics|learning|qa|doctor|demo|speed-proof|self-test`
  via `python -m nomorals.storage.department <action>`).
- Organ-owned SQLite files open through
  `nomorals.storage.db.organ_connection` (thread-local, WAL,
  busy_timeout, synchronous=NORMAL; owner pins
  `NM_ORGAN_SQLITE_BUSY_TIMEOUT_MS` / `NM_ORGAN_SQLITE_SYNCHRONOUS`).
- Learning: outcomes recorded via `record_storage_outcome` into
  `nomorals.core.department_learning` under true labels.
- Sizing: `NM_STORAGE_WORKERS` / `NM_STORAGE_OWNER_RESERVE`
  (unlimited owner pins; capabilities invariant across profiles).
- Tool surface spec for the coordinator: `TOOL_SPEC` in
  `department.py` (`storage_department`, handler
  `run_storage_department`). Not registered here by design.
