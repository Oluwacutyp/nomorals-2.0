# Museum department — complete corporation

The museum department (`nomorals/museum/`, plus the failure ledger
in `nomorals/museum_failures.py`) is the one browsable census over
every system, as a complete corporation: every sub-department a
big-team operation has around its specialists, composed into the
one system. The old single module became a package; every exported
name (`Museum`, `museum_card`, the exhibitors, the renders) is
re-exported unchanged from `nomorals.museum`.

## Specialists (`core.py`)

- **census** — aggregate every exhibitor on parallel lanes:
  shelves keep registration order, the card set is exactly the
  serial census's, a raising exhibitor contributes a named error
  and a failure-ledger entry and never kills the other shelves.
  No shelf waits behind another system's serial queue.
- **exhibitors** — apkforge, library, knowledge, characters,
  downloads (small-file hashing on parallel lanes), vault,
  museum-store, trendops; each reads real state on every census.
  New systems join by registering an exhibitor.
- **card-identity** — the shared card shape; `sendable` only for a
  real file, exhibit-only cards never ship their store file.
- **search** — by human name, kind, or date; id-prefix resolution.
  `find`/`search`/`zip_card`/`unzip_card` accept a census snapshot
  so a batch pays for one census, not one per card.
- **pack-unpack** — zip/unzip a card under the Archivist safety
  contract (skip-and-report unsafe members, bomb caps checked
  before writing, atomic publish); unzip member writes run on
  parallel lanes, duplicate names keep exact serial semantics.
- **companions** — book ↔ artifact link store, atomic save,
  corrupt store quarantined before any overwrite, `cite` resolves
  live off one census and names vanished artifacts as missing.
- **renders** — hall, shelf page, card detail.
- **failure-ledger** — `museum_failures`: every degraded shelf
  persisted and readable; health surfaces the recent entries.

## Corporation (`department.py`)

- **pipeline** — batch lanes: `hash_cards` (deep identity),
  `dedupe_cards`, `zip_many`, `unzip_many` (one census snapshot
  per batch). Per-key ordering, per-item error isolation, each
  batch owns its lanes; `owner=True` is the owner-interactive
  lane (a lane per item immediately).
- **index/store** — `MuseumIndex`: schema-versioned census
  snapshot store, atomic write, v0 migration, corrupt-index
  quarantine + rebuild, inverted token/kind/shelf/date indexes
  with exact `Museum.search` semantics. The live census contract
  (real state every time, no cached showcase) is untouched: the
  snapshot states its age and staleness on every answer.
- **metrics/observability** — per-action counters/latencies,
  `museum_health()` (specialists, exhibitors, roots, companions,
  failure ledger, index, lanes, learning).
- **recovery/supervision** — exhibitor isolation, corrupt
  companions/index quarantine, batch error isolation, retry with
  backoff on index persistence, fail-open learning/metrics.
- **learning/evolution** — every public surface records success
  AND failure into `core.department_learning.record_outcome`
  under its true label (a census with a dead shelf is a failure
  slice, an exhibit-only pack refusal is a denied access-path,
  missing companions are a failure); `learning_stats()` consumes
  `department_learning_stats` + `evolution_targets`.
- **QA + standalone** — `qa_self_check()` and
  `python -m nomorals.museum [demo|doctor|health|json]`: an
  isolated proof (parallel census with slow shelves → search →
  index snapshot → zip/unzip many → companions cite → dedupe →
  QA) with serial-vs-parallel census timing and indexed-vs-linear
  search timing on the same cards.

## Speed and sovereignty

Lane width: explicit `workers=` > `NM_MUSEUM_WORKERS` owner
override > profile-aware runtime tune > CPU count. `0` means
unlimited lanes sized to the work. Capability is invariant across
profiles — only width adapts; speed never designs down. Museum
caps remain the registered owner knobs (`NM_MUSEUM_ZIP_MAX_FILES`,
`NM_MUSEUM_ZIP_MAX_BYTES`, `NM_MUSEUM_UNPACKED_CAP`; `0` removes a
guard by owner choice).

Tests: `tests/test_wave5_museum.py` (plus the pre-existing museum
suites, unchanged).
