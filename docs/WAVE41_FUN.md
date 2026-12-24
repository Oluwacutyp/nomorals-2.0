# Wave 41 — Arena/design: world snapshot persistence

Base `e1bb75c0` (wave 40). Waves 38–40 generated the living
world deterministically and named the owed leg: *festival/
chronicle snapshot persistence beyond deterministic
regeneration*. Regeneration alone cannot prove what members
actually saw — a generator change would silently rewrite
yesterday. This wave is the memory. No new command; census
unchanged (61 primaries, 943 commands).

## The store

`nomorals/arena/snapshots.py:SnapshotStore` — atomic JSON
(tmp + replace + fsync, the ClaimLedger pattern), schema
`arena.snapshot/v1`, tenant-sealed keys
`<kind>:<tenant>:<key>` for kinds `festival`, `chronicle`,
`living_day`, `poster`. Corrupt or unknown-schema state
raises `SnapshotCorrupt` by name — history is never reset
to amnesia to make a boot pass.

First write wins:

- Identical re-record → `replayed`.
- Different packet under the same key → `drift`: the
  original stays the history of record, a drift note (seen
  hash + time) is appended beside it, never an overwrite.
- Every record carries the sha256 of the canonical packet.
  `audit(regenerate)` verifies the stored body against its
  own hash first (tamper named before regeneration is
  consulted), then regenerates and compares: verified /
  drifted / tampered / unregenerable, by name.
- `history(tenant, kind)` is the index: hashes + drift
  counts, no packet bodies.

`snapshot_world(store, tenant, day)` records the day's
festival month, chronicle, living-day and poster — the exact
packets the commands render. The living-day snapshot stores
the shared memberless packet (member is presentation, not
world state) so audit regeneration is exact; the poster key
is `YYYY-MM-DD|<headline>` so custom poster text is its own
snapshot, not false drift. `regenerate_packet` is the audit
regenerator for all four kinds.

## Command wiring

`arena_festival`, `arena_chronicle`, `arena_today` and
`arena_poster` now include `"snapshot": {...}` in their
result (`recorded|replayed|drift|unbound|refused` + hash),
persisting to `<arena.data_dir>/world_snapshots.json`.
Recording is never fatal to the command; an arena without a
data dir says `unbound` instead of pretending. Exports:
`SnapshotStore`, `SnapshotCorrupt`, `snapshot_world`,
`regenerate_packet` from `nomorals.arena`.

## Tests

`tests/test_wave41_arena_snapshots.py` — record/replay/
audit/restart, drift keeps original, tampered body named by
audit, corrupt/unknown-schema refusal, command wiring for
all four commands, unbound honesty. Tmp dirs only.

## Owed

Live proof with Stephanie in a real group (probe
`arena-snapshot` — record, replay same hash after restart,
audit clean, renders corroborated on her phone).
