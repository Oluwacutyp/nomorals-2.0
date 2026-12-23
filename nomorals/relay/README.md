# Relay department

Complete corporation around the Discord-ticket ↔ GitHub-issue relay
(content, store, engine, surface, cli, config, jobs, github seam).

- **Pipeline**: `sync_all`/`department.sync_many` on parallel lanes
  (per-ticket + per-origin-chat FIFO, owner lane, aging,
  backpressure); issue+comments fetch concurrently; `open_many`,
  `post_many`, `close_many`, `deliver_pending_many`, `refile_failed`.
- **State**: ticket store schema v1 + legacy migration, ref/issue
  indexes, thread-safe atomic writes, copy-on-read, corrupt-file
  quarantine with named degradation.
- **Learning**: every outcome records into
  `core.department_learning` under its true label.
- **Owner override**: `NM_RELAY_WORKERS` (`0` = a lane per ticket);
  every cap env-configurable, `0` = unlimited.
- **Standalone**: `python -m nomorals.relay [demo|doctor|health|json|tool-spec]`
  (fake GitHub seam; no network/credentials).
- **Wave 11B**: store cross-instance freshness (a second store
  object on one file no longer overwrites the first's tickets),
  one lock per file even through symlinked paths, corrupt entries
  skipped instead of killing the store, duplicate refs deduped,
  case-insensitive ref prefix lookup.
- **Wave 12E**: `/ticket refile` + `/ticket pending [ref]` verbs;
  every surface verb learns under its true label (not-connected =
  denied). Docs: `docs/RELAY_DEPARTMENT.md`.
