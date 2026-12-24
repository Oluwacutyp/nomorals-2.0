# Wave 30 builder B — tick hooks + economy binding

Base: main `09762e46` (wave 29). No push. Owned: new
`nomorals/arena/tick_hooks.py`, `tests/test_wave30_tick_hooks.py`,
this doc; surgical edits to `engine.py` (tick composition),
`combat.py` (pressure spawn + clash prune), `justice.py` /
`vaults.py` (advance replay + empty-tick audit), `world.py`
(system season reset), `arena/__init__.py` (exports). Sibling
wave-30 builders are wiring the command surface
(`departments.py` hub) in the same tree; the hub composes with
`build_departments` so command dispatch and the tick share ONE
department set per store.

## The gap at base

Wave-29 departments were exported but never constructed in
production and never advanced: bosses never escaped, sentences
never served, bunker airlocks never cycled, departure grace
never purged, and each department's standalone purse/cash was a
second money supply waiting for a careless constructor.

## Economy binding (`tick_hooks.EconomyBinding`)

- `build_departments(arena)` constructs combat, justice, vaults,
  land, world, markets, casino, quests, careers over the arena's
  own `GroupEconomy` + data dir, cached per (data_dir, economy)
  so in-memory state/receipts never fork. `binding_report()`
  machine-checks shared economy/store and that no department
  kept a standalone purse.
- Injected-callable departments get adapters that namespace
  every leg op id per department (`arena:<dept>:<op>`) — the same
  caller op id in markets and casino is two legs, never one
  aliased receipt — and refuse legs with an empty op id: an
  un-deduped leg is how a retry double-mints, so it never
  reaches the ledger.
- Monetary policy is the engine's own: quest/career rewards ride
  `award` (verified member, group earn caps), house debits ride
  `contribute_treasury`, payouts ride `wager_credit`, world
  debit/credit/balance likewise (superseding
  `world.economy_hooks`, which passed op ids through
  un-namespaced). Land gets live arena config + clean-balance
  read hooks.

## Tick integration (`Arena.tick`)

Composition, in order, each hook its own receipt-idempotent
transaction under `<tick-base>:<hook>` (tick base = caller op id,
else the scheduler slot identity, else a manual id) — never
nested inside the core transaction (combat shares the arena file
lock; nesting deadlocks on flock):

1. **Boss/clash** — `combat.advance(spawn_pressure=True)`:
   boss escape, ring gone-to-ground, unopposed threat strikes,
   expired clash personnel/gear pruned on tick (not only on next
   touch), and day-seeded pressure spawns a real boss/ring as
   system actor (no fake member record), at most one per kind
   per tenant-day via day marker — a boss killed by noon does
   not respawn next tick.
2. **Jail** — `justice.advance`: sentence served, bail forfeit,
   decree expiry, ticket SLA warn/breach/credit, auto-close.
3. **Bunker** — `vaults.advance`: airlock completion, shelter
   expiry, reservation/waitlist, supplies, offshore wire
   settlement, yield from genuine surplus.
4. **Departure** — `careers.departure_sweep` over the
   arena-state careers slice (`state["careers"]`, combat
   precedent; `career_slice`/`quest_slice` accessors exported)
   and the bound CareerBook slice — either wiring, idempotent.
5. **Core** — living world, events, season close + rewards,
   elections/referendums/laws/terms, raids, parties/heists.
6. **Season** — when the core closed a season, world
   fresh-restart reset (`role="system"`, elders/kingmakers
   exempt), exactly once per closed season number.

Exactly-once end to end: a duplicate firing (same slot/op, any
later clock) replays every receipt and advances/mints/notifies
nothing twice (`duplicate_tick=True`, empty events/notify); a
crash between hooks and core completes on retry (hooks replay,
core runs, fresh hook output still reported). Justice/vaults
advance fingerprints no longer include `now` — the op id IS the
tick identity, a later-clock duplicate replays instead of
`op_id_conflict`. Empty advances write no audit entry (a
15-minute tick must not grow the hash-chained ledger forever),
and justice/vaults/world hooks skip tenants with no state file
(the tick mints no `justice.json` for a room that never jailed
anyone). A tenant that disabled the arena disables its
departments too. One department's failure is isolated in
`hook_errors` with `ok=False`; the rest of the world still
ticks, and the failure is never silent.

## Tests

`tests/test_wave30_tick_hooks.py` — 12 tests, isolated tmp
stores: shared economy/store + singleton, earn/ledger/world
exactly-once incl. empty-op refusal and cross-department op-id
namespacing, bound quest/career credits hitting the canonical
wallet, full tick advancing boss/ring/jail/bunker/departure/
season/world-reset with duplicate + next-tick no-refire, slot
batch notify-once, unused-department no-state-minting, corrupt
justice isolation, tenant isolation, pressure spawn once/day
with no fake member, clash personnel prune.

```text
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave30_tick_hooks.py -q
# 12 passed
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave26_arena.py tests/test_wave27_arena.py \
            tests/test_wave28_arena.py tests/test_wave29_combat.py \
            tests/test_wave29_justice.py tests/test_wave29_quests.py \
            tests/test_wave29_world.py -q
# all passed
```

Live proof owed: real scheduler firing + WA/TG notify delivery
of hook intents (fake/unit proof only, waves 26–29 parity);
command-surface composition is the sibling hub builder's lane.
