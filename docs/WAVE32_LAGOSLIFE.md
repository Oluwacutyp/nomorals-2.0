# Wave 32 — Lagos Life: arena living-world life sim

Builder F. Base main `0c864881` (wave 31). Arena files only:
`nomorals/arena/lagos_life.py` (new department),
`nomorals/arena/__init__.py` (exports), tests, this doc. No push.
Fake/simulated surfaces only — tenant/member ids and injected
clocks; no network, credentials, or live transport anywhere.

## Benchmark and how it is surpassed

"Lagos Life"-class bots ship the verbs shallow and global: one
hardcoded city/catalogue/prices for every group, needs as four
decorative bars, flat wages, money minted from nowhere per tap,
redelivered taps paying twice, staff/prices/till as decoration,
and a governor who is a title with no law behind it.

`LagosLife` is a complete standalone department over the same
verbs, on Devon's terms:

- **Generated per tenant.** Districts come from the tenant's
  configured regions (Lagos Island/Mainland/Abuja/PH City for a
  Nigeria preset, North/South/East/West for London), and goods,
  prices, footfall, home-ladder jitter and NPC transport
  companies are generated deterministically from
  (tenant, preset, regions, theme). Two rooms never share a
  catalogue; the same room always regenerates the same world.
- **Needs as a system.** Energy/hygiene/fun/fitness decay with
  elapsed time (home comfort + generator bend decay, furniture
  bends recovery: bed/shower/TV/gym-kit/fridge/sofa/desk).
  Actions (sleep/eat/shower/party/gym/stroll/clinic) cost money
  and trade needs off against each other. The resulting
  mood/performance multiplier (0.60–1.15) bends wages, gig pay,
  training gain; wrecked needs block work outright.
- **Careers / degrees / skills.** 8 career tracks × 5 ranks
  (wages, tax withheld to treasury, promotion gated on shifts +
  skill level + degree level), 8 trainable skills, and
  diploma→degree→masters with tuition, study sessions and
  prerequisites. Switching tracks restarts rank, keeps skills.
- **Gigs.** A generated 6-gig daily board per tenant-local day
  (skill/energy gates, daily cap, once per gig) plus
  player-posted gigs with escrowed pay another citizen takes.
- **Market buy–resell.** 10 generated goods with demand price
  impact, sell spread, average-cost PnL, storage capped by home
  tier, perishable spoilage and seeded mean-reverting daily
  drift on the tick.
- **Homes.** 7-rung rent ladder (street→mansion) with deposits
  (refunded on move), daily rent, arrears, grace days and
  eviction; furniture with condition/wear; home + furniture
  repair.
- **Businesses.** 6 types; founding cost, staff hiring (wages
  honour the governor's wage law, paid from the till on the
  tick, unpaid staff walk), price level 0.5–2.5 bending demand,
  stock, serve sessions and daily trading into the till,
  collect (wage debt settled first).
- **Transport companies.** 3 generated NPC companies operate
  from day one; citizens found their own (licence, vehicles
  with capacity/condition/upkeep, drivers, fares), ride between
  districts (cheapest operating company or a named one) or walk
  at an energy cost; daily routes earn into the till.
- **Bank + central bank.** Savings with daily interest at
  policy-rate-minus-spread, bonds (yield locked at purchase =
  policy + premium, maturity payout, early-redemption penalty),
  all settled against the central-bank account.
- **Politics with teeth.** Governor and central-bank governor
  are elected (nominate/vote/close, terms, expiry on tick).
  The governor enacts minimum-wage law inside a band —
  immediately flooring career wages, gig pay and staff/driver
  wages; the central-bank governor sets the policy rate pricing
  savings and new bonds. Out-of-band changes and repeals go
  through citizen referendum laws (quorum + majority). Every
  change is law-history + hash-chained audit.
- **Daily hustle missions + streak.** 3 generated missions per
  member per tenant-local day, progress hooked from real actions
  (work/gig/trade/train/study/gym/shower/save/ride/business/
  gem), claim pays rewards; a full clear advances the streak
  (consecutive local days) with a scaling bonus.
- **Gem hunt.** Dig once per district per day (must be there —
  ride/walk first), seeded rarity table
  (quartz→diamond + empty holes), sell to the market, 4-rarity
  set bonus.
- **One conserved money supply.** Every spark sits in a named
  account (member cash/savings, business/transport tills, gig
  escrows, treasury, central bank, market float, employer,
  landlord, university, NPC customers). The only mint is the
  seeded world float; `conservation(tenant)` proves
  accounts == mint with no negative accounts after any sequence.
- **Exactly-once.** Every mutation is receipt-idempotent under
  `op_id` (replay = original result + `duplicate=True`; reuse
  for another member/action/args = `op_id_conflict`); refusals
  roll back wholesale. `advance()` settles each tenant-local
  day once (rent, interest, wages, trading, routes, drift,
  spoilage, wear, term expiry), bounded catch-up, so duplicate
  scheduler firings re-pay nothing.

## Surface: buttons + intents

13 declared intents (`arena_life`, `arena_life_needs/career/
study/gigs/market/home/business/transport/bank/missions/gems/
politics`) with aliases, a 10-action button menu rendered
through the existing WhatsApp/Telegram/numbered model
(`menu_payloads`), and `LagosLife.dispatch(tenant, member,
intent, args, now=, op_id=)` routing every intent/verb to the
same code direct calls use. Member-surface dispatch cannot
force-close an election early.

## Integrator seams (not wired here, by design)

Arena-only builder scope: command/boot wiring is the
integrator's, same as wave-29 departments before wave 30 bound
them. To bind: (1) add `LAGOS_LIFE_INTENTS` to the department
catalog and route to `dispatch` with tenant/member/message-id
as `op_id`; (2) call `advance()` from the arena tick hooks;
(3) optionally bind account transfers to the canonical
group-economy ledger (tick_hooks pattern) — standalone, the
internal conserved accounts are the provable mirror; (4) persist
`snapshot()`/`restore()` with the arena store. Policy is tenant
config: `cfg["lagos_life"]` overrides (starting grant, wage/rate
bands, caps, grace, terms) validated by `resolve_life_policy`.

## Proof

`tests/test_wave32_lagos_life.py` — 17 tests, all passing under
`python3 -m unittest tests.test_wave32_lagos_life` (pytest is
absent in this VM; the tests are unittest-style so the canonical
pytest runner executes them too): generated-world determinism +
tenant isolation, needs decay/actions/furniture/cooldowns,
degree→skill→career→promotion arithmetic, gig board + escrow,
market impact/PnL, home ladder/rent/eviction/repair, business
staff/prices/till/wages, transport founding/rides/routes, bank
rate/savings/bonds, governor wage law + referendum repeal,
missions/streak, gem hunt/set, tick exactly-once +
snapshot/restore, menu payloads + dispatch + op-id conflict.
Conservation is asserted after every scenario. Full-suite and
live proof remain the integrator's campaign; not claimed here.
