# museum department

The complete museum corporation: one browsable census over every
system, human-name search, zip/unzip a card, companions and cite —
plus the corporation around the specialists.

- `core.py` — the specialist bench: `Museum` census (exhibitors on
  parallel lanes, registration order preserved, named shelf
  errors), one exhibitor per system (apkforge, library, knowledge,
  characters, downloads, vault, museum-store, trendops), card
  identity with the sendable/exhibit-only guard, pack/unpack under
  the Archivist safety contract (parallel member unpack),
  companions link store with corrupt-store quarantine, hall/shelf/
  item renders. One census snapshot serves find/search/zip/unzip
  batches.
- `department.py` — the corporation: `SPECIALISTS` registry,
  parallel batch pipeline (`hash_cards` / `dedupe_cards` /
  `zip_many` / `unzip_many`), the `MuseumIndex` census snapshot
  store (schema, migration, inverted token/kind/shelf/date
  indexes, stated age/staleness, corrupt quarantine),
  metrics/health, recovery (retry/backoff, error isolation),
  department learning (success and failure, true labels), QA
  (`qa_self_check`) and the standalone proof.
- `../museum_failures.py` — the persisted failure ledger every
  degraded shelf records into; health reads it back.

The live census always reads real state (no cached showcase); the
index is an explicit snapshot whose age is stated on every answer.

Standalone: `python -m nomorals.museum [demo|doctor|health|json]`
— isolated temp home, no credentials or network, with
serial-vs-parallel census and indexed-vs-linear search timing.

Owner sovereignty: `NM_MUSEUM_WORKERS` overrides lane width without
limit (`0` = unlimited, sized to the work); profile-aware
runtime-tune sizing adapts width only — capability is invariant on
every profile.

Full write-up: `docs/MUSEUM_DEPARTMENT.md`.
