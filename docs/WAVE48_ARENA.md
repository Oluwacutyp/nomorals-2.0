# Wave 48 — Arena Septorch Surpass Batch (builder A)

Septorch Season 3 is the benchmark; this batch meets it surface
for surface in one tenant-isolated, exactly-once, conserved-money
world, extending the departments that already own pieces (careers
promotion, justice council/jail/bail/pardon/decree, vaults
bunker/safe, land rent, lagos_life transport, monopoly, quests)
rather than duplicating them. No shared registries edited, no
push (builder slice).

## What shipped

- `nomorals/arena/wave48_septorch.py` — `SeptorchWorld` plus
  `bulk_quote`, `format_big`, catalog/control/parity/integrator/
  audit surface (19 commands).
- `tests/test_wave48_arena.py` — 12 tests, fake legs only.
- This doc.

## Surfaces

- **Work / tax / transport / garage / promotion / quest buttons**
  — every reply renders WhatsApp buttons/list, Telegram inline
  keyboard (64-byte callback budget) and numbered fallback from
  the one `menus` model; taps execute. Work is a generated shift
  (seeded job/wage/XP, tax withheld into `tax_due`), transport
  fares accrue to vehicle owners' pending till, garage buys
  okada/keke/bus/truck, promotion is an XP-gated generated exam,
  quests are generated with progress + claim. Daytime gates:
  work/transport/garage by day, robbery by night.
- **Global land: sold-out / restock / auction** — one global pool
  across tenants (finite district plots, ownership tenant-scoped),
  honest `SOLD OUT` with a generated restock-wave timer, auctions
  with escrow, exact outbid refunds, exactly-once settlement.
- **Bulk buy/build shortfall math** — `bulk_quote`: tiered
  discounts, effective unit, total, affordable qty across money
  *and* materials, exact money/material shortfalls;
  all-or-nothing or partial execution, never overdraws.
- **Collect / paytax / deposit** — pending fares + rent collect
  to wallet; tax pays partial-or-full with exact remainder;
  deposits to bank/safe with shortfall math.
- **Hidden objective, world-first** — generated secret objective
  per tenant-season, silent progress, first completer claims the
  world-first prize exactly once; only then revealed.
- **Pass + Paystack checkout, numbered fallback** — silver/gold/
  diamond tiers, checkout rendered as buttons + numbered options
  (`1` pay, `2` cancel). The provider leg is **fake/sandbox by
  construction**: no network, no real payment, labelled `fake`
  in every payload; confirmation replays are idempotent.
- **Bunker / rob / gun / diamonds** — bunker diamonds are
  untouchable, loose diamonds + wallet are exposed, guns shift
  attack/defence, fines/loot move money — violence mints nothing.
- **Council / jail / decree / bail / pardon** — Council of Six,
  majority decrees (tax rate, rent cap, amnesty, restock), jail
  blocks work, bail pays treasury, pardon wipes jail + tax.
- **Safe, billions** — exact big-int balances (no floats), tiered
  capacity to 10^15, compact+exact formatting (`2.50B
  (2,500,000,000)`).
- **Rentinfo / monopoly / pass / daytime** — per-plot breakdown:
  base + district-monopoly bonus (≥⅓ of district) + pass boost
  − tax − upkeep = net; collect by day.

## Invariants (tested)

- Multi-tenant isolation; global land is the one shared pool.
- Exactly-once by `op_id` receipts on every mutation, including
  auction settle and fake-checkout confirm replays.
- Conserved money: `minted − burned` = wallets + banks + safes +
  pending + treasury + escrow (`audit_conservation`).
- Generated, not preset: jobs, quests, hidden objective, restock
  waves and exam flavour are seeded per tenant/day/member.
- No phone numbers/JIDs in names or replies (redacted).
- Buttons + numbered fallback on every surface; parity cells
  mark buttons `degraded` (code-rendered, live tap not probed —
  no live-proof claims) and numbered `works`.

## Integrator

`septorch_integrator_bundle()` carries catalog/control/parity and
the world factory. Wiring `arena_septorch*` into shared
registries, and any real Paystack provider behind explicit owner
setup, stay with the integrator/owner.
