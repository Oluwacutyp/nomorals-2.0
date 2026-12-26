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

Parity surface (wave 295): `python -m nomorals.storage actions`
counts the surface, `python -m nomorals.storage status` reports
catalog counts and store state, and scoped verbs compute over
caller-supplied values. The same composition answers at
`GET/POST /v1/devon/storage` (catalog reads on GET; caller
content, filters and writes POST-only, tenant+owner
fail-closed) and through the brain `storage_department` tool.
Legacy department verbs are preserved. A missing store reads
empty labelled missing; a corrupt ledger is named and never
emptied or overwritten by this surface.
