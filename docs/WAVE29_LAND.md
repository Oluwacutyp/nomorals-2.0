# Wave 29 — Land department (builder B)

Owned files only: `nomorals/arena/land.py`,
`tests/test_wave29_land.py`, this doc. No shared edits, no push.
Isolated tests: `env -i` venv, tmp stores, money only through the
real `GroupEconomy` ledger in tmp, no network. **29 tests green,
ruff clean** on both owned code files.

## What landed

A standalone land department (`LandOffice`) that operates without
any shared-file wiring, and plugs into the arena through three
read-only hooks when the integrator binds it.

### Districts, plots, scarcity, sold out

- District seeds for **every arena preset** (global default,
  septorch_wat, nigeria_gta, london, new_york, tokyo, dubai,
  sao_paulo, mumbai, fantasy_realm, cyberpunk) — Nigeria is one
  preset among many, never a hardcoded assumption. Currency,
  locale, timezone and governance tax come from the tenant's arena
  config; money is canonical sparks, display is tenant currency.
- A tenant admin can replace districts outright, rename regions
  (districts generate from them), or tune every rate. Config is
  group-principal-only (`can(tenant.economy_admin)`); the system
  owner and bare `member` role are refused, same law as arena.
- Each district has a **finite plot supply** (prime 12 …
  frontier 40 by default) with zoning. Plots are **seeded**:
  size, quality, trait, price/rent multipliers are a pure function
  of tenant+district+index, identical on every surface and replay,
  different per tenant.
- **Scarcity pricing**: price = base × plot quality ×
  (1 + slope × sold_fraction²) × seeded daily market index
  (bounded 0.65–1.6, 14-day decaying seeded shocks). Bulk buys
  reprice **sequentially** as each pick consumes supply.
- **Sold out** is a first-class state: district rows report
  `sold_out`, `available`, `price_from=None`; buying refuses with
  alternatives. Admins can `release_plots` a new phase to reopen
  a district; the blackmarket sells capped off-books access.

### Money: stamp duty, tax, exactly once

- Purchases pay **stamp duty** (default 2%, tenant-tunable) to the
  group treasury on top of price; gift stamp duty (1% of
  valuation, giver pays); listed sales withhold **transfer tax**
  from the seller (default: tenant governance tax) plus buyer
  stamp duty, settled as one taxed-transfer ledger operation;
  rent withholds upkeep + **rent tax**. Every rate is config;
  `None` tax follows governance, `None` cap means unlimited.
- Every mutation is **receipt-idempotent** per `op_id` (platform
  message id), serialized per tenant under a file lock, validated
  fully before any money leg, and money legs carry derived op_ids
  into the canonical ledger — crash/retry replays the transition
  while the ledger dedupes legs. State is `land.json` beside
  `arena.json` under the same collision-proof tenant stem, tenant
  stamped inside.
- Clean money: `clean_balance_hook(tenant, member)` wires the
  arena wallet's clean subset; land buys/builds/gifts/register
  refuse `dirty_money` when it cannot cover. Blackmarket deals
  deliberately accept any money. Results carry `effects`
  (`dirty`, `dirty_spent`, `heat`) for the arena to apply under
  the same op_id — land invents no second dirty ledger.

### Buildings

All eight: **gemmine, oilrig, bungalow, duplex, mansion,
safehouse, nightclub, hotel** — cost, rent/day, upkeep, prestige,
zone, build hours, dirty share of rent, heat/day, seeded yield
volatility (occupancy/extraction variance), per-district caps
(hotel 4, nightclub 5, mansion/oilrig 6, gemmine 8 by default).
Zoning is enforced (oilrig needs industrial, nightclub nightlife,
hotel commercial, safehouse anywhere); a blackmarket permit
bypasses one build. Upgrades to level 3 (rent ×1.6/×2.2),
demolish for 25% salvage. Tenant `building_overrides` can retune
any field, validated.

### Bulk buy / build all, gift / sell, myplots, rent

- `buy_plot(target, count)` — specific plot, district count
  (atomic, cheapest first), `"all"` remaining (atomic), or
  `"all_affordable"` (deterministic best-effort subset).
- `build_all(building)` — every eligible empty plot, best-effort
  in plot order within balance, one debit leg, every skip named
  (`zoning`/`district_cap`/`funds`/`occupied`/`max_level`).
- `gift_plot` (stamp duty, recipient notify intent, self-gift and
  off-books refused), `sell_plot` (list at a price, or instant
  house buyback at 70% of valuation), `listings`, `buy_listed`,
  `unlist_plot`.
- `myplots` — plots, buildings, valuation, rent/day estimate,
  rent due, prestige, permits, wallet.
- `collect_rent` — accrual per tenant-local day per plot
  (ground rent vacant; building rent once built), seeded daily
  yield + district market index, upkeep + tax withheld, dirty
  share + heat as effects, exactly once per plot-day via
  `rent_through`, catch-up bounded at 30 days with forfeited days
  stated, never silent.

### Blackmarket

Seeded daily board, identical all day on every surface: two
**off-books subdivision deeds** (discounted, premium when the
district is sold out, no stamp duty, disclosed contested-title
risk that resolves deterministically per member+offer, heat on
purchase, subdivision supply capped at 25% of district supply so
scarcity survives), a **zoning permit**, and a **fence rate**
(88–115% of valuation). Off-books plots rent mostly dirty and
cannot gift/list until `register_plot` pays stamp duty + penalty;
`blackmarket_sell` fences any plot at today's rate, proceeds
mostly dirty, heat applies, plot returns to the pool.

### Buttons, menus, commands

- 14 declared command intents (`LAND_COMMANDS` /
  `catalog_entries()`): `arena_land`, `arena_districts`,
  `arena_plots`, `arena_buyland`, `arena_build`,
  `arena_buildall`, `arena_giftland`, `arena_sellland`,
  `arena_buylisted`, `arena_myplots`, `arena_collectrent`,
  `arena_blackmarket`, `arena_landbarons`, `arena_landconfig`,
  with bare aliases (`land`, `myplots`, `collectrent`,
  `blackmarket`, …) for the integrator to check against the live
  catalog before registering bare.
- `dispatch_land(office, tenant, member, command, args, role=,
  op_id=, now=)` parses every verb (multiword district names,
  counts, `all`, permit flag, `@member`) and returns
  `{ok, command, result, reply, menu, notify, effects}`.
- Dynamic menus (home, districts, per-district buy/bulk/buy-all,
  buildings, build-all, my plots, blackmarket, listings) render
  through the arena menu model: WhatsApp buttons/list, Telegram
  inline keyboard, numbered text always. Action ids are
  dot-form (`land_buy.outskirts`) inside the interactive id
  charset/length law; `parse_land_reply` resolves button payload,
  bare number, id or label; `dispatch_land_action` runs leaf
  actions and returns the next menu for menu-to-menu taps.

## Integrator wiring (not done here — shared files)

1. Construct once beside the arena, same dirs:
   `LandOffice(arena.economy, data_dir=arena.data_dir,
   config_provider=lambda t: arena.config(t),
   clean_balance_hook=lambda t, m: arena.wallet(t, m)["clean"],
   tax_rate_provider=...)` (tax provider optional; governance
   config is the default).
2. Register the 14 `catalog_entries()` in control/WA-routes/
   parity like the wave-28 43, route to `dispatch_land` with
   `op_id=<scoped message id>`, `role=<tenant role>`; send
   `reply`, attach `menu` renders, deliver `notify` intents
   through the notification ledger, apply `effects`
   (dirty/heat, clamp dirty to wallet) under the same op_id.
3. Menu taps: claim `land_*` action ids / bare numbers against a
   live land menu session and call `dispatch_land_action`.
4. Optional tick: rent-due / sold-out notifications are reads
   (`myplots`, `districts`) — no land tick is required for
   correctness; accrual is computed from dates, not firings.

## Honest gaps

- Not wired into shared command registries, boot, or the arena
  dirty/heat state — integrator step above; standalone operation
  and tests do not depend on it.
- Live WA/TG button render + tap proof owed with the rest of the
  arena surface; fake-transport/menu-model proof only here.
- No auctions, mortgages, plot splitting/merging, or tenant
  between members (rent is system-paid yield, as in the
  competitor loop); listings + fence + buyback are the liquidity.
- Building construction is time-to-ready only (no builder crew /
  materials economy); upgrades keep operating during renovation.
