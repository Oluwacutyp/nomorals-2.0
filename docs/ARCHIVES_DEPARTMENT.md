# Archives department — complete corporation

The archives department (`nomorals/archives/`) is the universal
archive system as a complete corporation: every sub-department a
big-team operation has around its specialists, composed into the
one system. The old single module became a package; every exported
name (`Archivist`, the bundle seam, `detect_format`, `register`,
the private names other organs reach for) is re-exported unchanged
from `nomorals.archives`.

## Specialists (`core.py`)

- **identify** — magic-byte format identification (a renamed
  tarball is still a tarball), zip filename-encoding surfacing.
- **engines** — zip, tar, tar.gz, tar.bz2, tar.xz, single-file
  gzip/bzip2/xz (stdlib, always); 7z and rar via external tools
  when installed, named refusal when not.
- **extract-safety** — traversal-safe extraction (absolute/`..`
  members skipped and reported), cumulative bomb budgets, nested
  archives to a depth cap, password archives (never logged or
  persisted), honest partials (good entries land, bad ones named).
- **member-surgery** — create, append, remove members, compress.
- **digest** — archive/directory text into the knowledge graph and
  memory; text reads run on parallel lanes in cap-sized chunks.
- **bundle-seam** — one manifest bundle format for every family
  (artifacts, backup, snapshots, packs): create/open/list/verify/
  extract/read. Member hashing on create and verify, and member
  writes on extract, run on parallel lanes with per-lane container
  handles; duplicate member names keep exact serial semantics.
- **tool-surface** — the registered `archive` brain tool.

## Corporation (`department.py`)

- **pipeline** — batch lanes: `detect_many`, `info_many`,
  `list_many`, `sha256_many`, `verify_many`, `extract_many`,
  `create_many`, `scan_archives` (magic-byte scan of a tree).
  Per-key ordering (result *i* answers item *i*), per-item error
  isolation, each batch owns its lanes so nothing queues behind a
  serial queue; `owner=True` is the owner-interactive lane (a lane
  per item immediately).
- **index/store** — `ArchiveIndex`: schema-versioned durable JSON
  store, atomic write, v0 migration, corrupt-index quarantine +
  rebuild, stat-keyed cache (path + mtime_ns + size; unchanged
  bytes are a stat-only cache hit, changed bytes always
  re-inspect), inverted member-token search, duplicate detection,
  prune.
- **metrics/observability** — per-action counters/latencies,
  `archives_health()` (specialists, engines, caps, lanes, index,
  learning).
- **recovery/supervision** — corrupt quarantine, batch error
  isolation, retry with backoff on index persistence, fail-open
  learning/metrics.
- **learning/evolution** — every public surface records success
  AND failure into `core.department_learning.record_outcome`
  under its true label (errored = failure, partial extraction =
  failure slice, verify mismatch = failure, unreadable info =
  failure); `learning_stats()` consumes
  `department_learning_stats` + `evolution_targets`.
- **QA + standalone** — `qa_self_check()` and
  `python -m nomorals.archives [demo|doctor|health|json]`: an
  isolated proof (parallel create → identify → cold index →
  cached re-scan → member search → parallel bundle verify →
  parallel extract → corrupt-archive honest failure → QA) with
  serial-vs-parallel SHA-256 timing on the same bytes.

## Speed and sovereignty

Lane width: explicit `workers=` > `NM_ARCHIVES_WORKERS` owner
override > profile-aware runtime tune > CPU count. `0` means
unlimited lanes sized to the work. Capability is invariant across
profiles — only width adapts; speed never designs down. Archive
caps remain the registered owner knobs (`NM_ARCHIVE_MAX_LIST`,
`NM_ARCHIVE_MAX_EXTRACT_FILES`, `NM_ARCHIVE_MAX_EXTRACT_MB`,
`NM_ARCHIVE_MAX_NEST_DEPTH`; `0` removes a guard by owner choice).

Tests: `tests/test_wave5_archives.py` (plus the pre-existing
archive suites, unchanged).
