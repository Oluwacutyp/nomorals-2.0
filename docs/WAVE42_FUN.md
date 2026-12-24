# Wave 42 — Arena/design: world history page + portable bundle

Base `18921f32` (wave 41). Wave 41 made the world remember
(first-write-wins snapshots). This wave makes that memory
*readable and portable*: the chronicle page carries its own
history, drift is reported by name, and the whole history
exports as a hash-verified bundle that imports
first-write-wins into another store. No new command; census
unchanged (61 primaries, 943 commands).

## The department

`nomorals/arena/snapshots.py:SnapshotStore` gains:

- **`drift_report(tenant)`** — every generator-drift note
  named: kind/tenant/key, original hash vs seen hash, when
  seen. Drift is history about the generator, surfaced —
  never hidden behind a clean-looking page.
- **`export_bundle(tenant)`** — portable
  `arena.snapshot-bundle/v1`: every record re-verified
  against its own hash before export; a tampered record
  refuses the whole bundle by name instead of travelling.
  Bundle carries its own `bundle_hash`.
- **`import_bundle(bundle)`** — first-write-wins import:
  identical records replay, conflicting records drift
  (original kept), hash-failing records and bundle-hash
  mismatches refuse by name. Tenant seals are preserved
  exactly — a bundle never re-tenants history. Original
  drift notes travel with a fresh import.
- **`render_history(tenant, limit)`** — designed history
  page: newest snapshots first, short hash per row, drift
  named inline (`⚠️ drift×N`), plain-text twin for surfaces
  that cannot wear the design, honest empty state.

## Command wiring

`arena_chronicle` now returns `history` + `drift` beside
`snapshot`, and its reply carries the world-history page
under the chronicle entries (plus a drift warning line when
drift exists). An unbound arena still says so (`history`
is `None`, snapshot `unbound`) — never a fake page.
Recording/rendering failures are named, never fatal to the
command.

## Tests

`tests/test_wave42_arena_history.py` — bundle round-trip
(import/replay/tenant seal), tamper + bundle-hash refusal,
import-conflict drift keeps original, drift report +
history render (incl. empty state), chronicle command
carries history, unbound honesty. Tmp dirs only.

## Owed

Live proof with Stephanie in a real group (probe
`arena-history` — history page under the chronicle on her
phone, bundle export/re-import replay-clean, tamper
refused).
