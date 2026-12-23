# archives department

The complete archive corporation: identify, list, create, compress,
append/remove members, safely extract (nested, password-protected,
honest partials), digest into knowledge/memory, and the one bundle
seam every family packs through — plus the corporation around the
specialists.

- `core.py` — the specialist bench: `Archivist`, magic-byte
  identification, traversal/bomb safety, bundle seam
  (`create_bundle` / `open_bundle` / `verify_bundle` /
  `extract_bundle` / `read_bundle_members`), the registered
  `archive` tool. Bundle member hashing and extraction run on
  parallel lanes.
- `department.py` — the corporation: `SPECIALISTS` registry,
  parallel batch pipeline (`info_many` / `list_many` /
  `sha256_many` / `verify_many` / `extract_many` / `create_many` /
  `detect_many` / `scan_archives`), the durable `ArchiveIndex`
  store (schema, migration, stat cache, member search, corrupt
  quarantine), metrics/health, recovery (retry/backoff, error
  isolation), department learning (success and failure, true
  labels), QA (`qa_self_check`) and the standalone proof.

Standalone: `python -m nomorals.archives [demo|doctor|health|json]`
— isolated temp workspace, no credentials or network, with
serial-vs-parallel hash and cold-vs-cached index timing.

Owner sovereignty: `NM_ARCHIVES_WORKERS` overrides lane width
without limit (`0` = unlimited, sized to the work); profile-aware
runtime-tune sizing adapts width only — capability is invariant on
every profile. Archive caps are the registered `NM_ARCHIVE_*` knobs.

Full write-up: `docs/ARCHIVES_DEPARTMENT.md`.
