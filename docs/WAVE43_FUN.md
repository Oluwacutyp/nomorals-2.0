# Wave 43 — Arena/design: world almanac

Base `8eb91c2f` (wave 42). Wave 42 made history readable
and portable. This wave makes it *queryable*: the almanac
answers what changed, what was said, what happened on this
day in world history, and how completely the world is
remembered — gaps named, never papered over with
regenerated packets. No new command (census unchanged:
61 primaries, 943 commands); `arena_chronicle` gains
subverbs.

## The department

`nomorals/arena/snapshots.py:SnapshotStore` gains:

- **`diff(tenant, kind, key_a, key_b)`** — field-level
  changed/added/removed between two snapshots; identical
  hashes are an honest empty diff; a missing side refuses
  by name; tenant-sealed.
- **`search(tenant, query)`** — full-text over remembered
  packets, newest first, matched snippet per hit; empty
  query refuses; no match is an honest empty.
- **`on_this_day(tenant, "MM-DD")`** — anniversaries across
  every year (poster keys included), date validated.
- **`coverage(tenant)`** — recorded days, first→last, every
  gap day named, longest + current consecutive streaks.
- **`render_almanac(tenant, month_day)`** — designed page:
  coverage, streaks, drift warning, anniversaries, plain
  twin, honest empty state.

## Command wiring

`arena_chronicle almanac | search <words> | diff <kind>
<a> <b> | onthisday [MM-DD]`. An unbound arena refuses by
name (`snapshots_unbound`) — never a fake page. Bare
`arena_chronicle` behaviour unchanged.

## Tests

`tests/test_wave43_arena_almanac.py` — diff
identical/changed/missing/tenant-seal, search seal +
snippet, anniversaries across years, coverage gaps +
streaks, almanac render + all four subverbs + unbound
honesty. Tmp dirs only.

## Owed

Live proof with Stephanie in a real group (probe
`arena-almanac` — almanac page on her phone, search/diff/
anniversaries acked).
