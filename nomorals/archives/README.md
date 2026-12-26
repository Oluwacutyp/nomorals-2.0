# archives department

The complete archive corporation: identify, list, create, compress,
append/remove members, safely extract (nested, password-protected,
honest partials), digest into knowledge/memory, and the one bundle
seam every family packs through — plus the corporation around the
specialists.

- `identify.py` — magic-byte identification (content beats
  extension), filename-encoding surfacing.
- `safety.py` — traversal gate, member audit, extraction caps.
- `digest.py` — streaming SHA-256, parallel hashing, manifest
  compare/verify.
- `bundle.py` — the one manifest bundle seam
  (`create_bundle` / `open_bundle` / `verify_bundle` /
  `extract_bundle` / `read_bundle_members`), parallel member
  hashing/writes.
- `core.py` — the `Archivist` engines: list/create/compress,
  append/remove members, nested/password extraction with honest
  partials, digest into knowledge/memory, the registered
  `archive` tool.
- `pipeline.py` — parallel batch lanes (`detect_many` /
  `info_many` / `list_many` / `sha256_many` / `verify_many` /
  `extract_many` / `create_many` / `scan_archives`), retry with
  capped backoff, owner lane.
- `index.py` — durable `ArchiveIndex` store (schema, migration,
  stat cache with honest cached errors, member search, corrupt
  quarantine).
- `learning.py` — metrics + true-label department learning.
- `department.py` — the corporation: `SPECIALISTS` registry,
  health, QA (`qa_self_check`), standalone proof, doctor CLI.

Standalone: `python -m nomorals.archives
[demo|doctor|health|json|metrics|learning|specialists]`
— isolated temp workspace, no credentials or network, with
serial-vs-parallel hash and cold-vs-cached index timing.

Owner sovereignty: `NM_ARCHIVES_WORKERS` overrides lane width
without limit (`0` = unlimited, sized to the work); profile-aware
runtime-tune sizing adapts width only — capability is invariant on
every profile. Archive caps are the registered `NM_ARCHIVE_*` knobs.

Full write-up: `docs/ARCHIVES_DEPARTMENT.md`.

## Parity query (wave 280)

`query.py` is the one validated composition: paged
`archives_query` + `format_archives_query` +
`archives_is_write`, served at `GET/POST /v1/devon/archives`
(catalog reads on GET with content stripped; bundle content,
filters, tenant and writes POST-only), delegated from
`python -m nomorals.archives [action]` (legacy
demo/doctor/health/json/metrics/learning/specialists shapes
preserved), the `archives_department` brain tool (legacy
health/metrics/learning/qa shapes preserved) and plain words
(`archives status`, `/archives bundles`). The parity store
lives under `<home>/data/archives` (bundles by confined name,
extractions, `index.json`); scoped actions fail closed
without tenant+owner; a missing store reads empty labelled
missing and reads create nothing; a corrupt index or
symlinked store is named/refused, never emptied or
overwritten. Tap walk: `python -m nomorals.archives status`,
then `python -m nomorals.archives bundles`, then
`python -m nomorals.archives store --json-out`.
