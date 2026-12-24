# Wave 31 — Capability ladder: arena full-season living world

Builder (capability ladder arena mission). Base main `e0c026c6`
(wave 30). One new mission (18 total):
`arena_full_season_living_world` — the end-to-end living-world
season simulation composing every arena department built since
wave 26, multi-tenant, through real product code. No real
traffic, credentials, or network anywhere; simulated surfaces
are only the tenant/member ids and injected clocks/rng. Ladder
files only (`nomorals/capability_ladder/`), tests, and this
doc; no arena product edits, no push.

## Mission: `arena_full_season_living_world`

Benchmark class: Septorch-class arena bots with every
department verb present but shallow — one global
world/season/board/cast for every group, departments over
separate purses with no receipt law, flat prices and rotating
preset news, and a tick that advances however many times the
scheduler fires.

Seeded variant (`variants.arena_full_season_variant`, held-out
= seed + `HELDOUT_OFFSET`): two tenants on different presets
(day-phase London/Lagos/New York vs night-phase Tokyo at the
same 12:00 UTC instant, January so no DST edge), distinct
season names, 9–12 season days, seeded fund/fine/sentence/
asset/units/boss seed/rent day/market day, referendum tax
rates (one passes, one must not land).

- **v1** (`v1:septorch-class-full-season-single-global-world-shallow-departments`):
  the benchmark as it ships — season, quests, land, boss,
  jail, markets, referendum all exist and single-group amounts
  are broadly right — but the season/board/cast/law/jail/land/
  portfolio are shared across groups, redelivered claims, buys,
  sells and bails pay again, boss bounty goes to the killing
  blow only, bail is a flat fee with no escrow/audit, prices
  are flat with rotating preset headlines, and every duplicate
  tick firing advances the world, re-notifies, and re-pays
  season rewards.
- **v2** drives the real departments, no reimplemented toy
  logic: `Arena` (configure admin-only, citizens, season
  start/board/close-by-tick, check-in/work/deposit, referendum
  propose/vote/close, living world/news, tick) +
  `build_departments` (quests/land/combat/justice/markets bound
  to the one canonical economy) + `run_tick_batch` daily for
  both tenants with a duplicate batch firing every day +
  `DepartmentHub` command dispatch (`arena_quest/land/combat/
  jail/news`, redelivered op ids stand down empty). One seeded
  season end to end: starter quest completed from real
  register/check-in/work/deposit/explore actions and claimed
  exactly once (+ daily quest), cheapest residential plot
  bought with stamp duty, bungalow built, rent collected
  mid-season; team boss raid (early strike refused, contracts
  bought, damage-split bounty with MVP share, replay/zombie
  strikes pay nothing); justice sentence with fine, bail
  escrow, surrender refund, hash-chained audit; market buy,
  referendum-passed governance shock, generated news, sell
  mid-season; referendum law bends tenant A's next shift tax
  only, tenant B's failed referendum bends nothing; generated
  NPCs/factions/headlines per tenant; season closed by tick
  past day 30 with rewards/archive/reset per tenant and a
  duplicate close firing that re-pays/re-notifies nothing.
  State lives in the mission tmp workdir.
- **Independent verifier** (`verifiers.verify_arena_season`)
  recomputes from the variant: season reward table
  (1000/600) and archive/reset, quest claim arithmetic, land
  stamp duty (2% floor) and rent net/upkeep/tax arithmetic,
  boss shares summing to bounty with balance deltas, bail
  formula (50 + 2/min, 10% surrender fee), market
  cost/fee/proceeds/PnL arithmetic (PnL reconciles within 2 —
  it is rounded from unrounded prices), referendum tax floor
  arithmetic, living novelty (unique headlines/fingerprints,
  disjoint generated casts), and tick slot-claim counts.
  Criteria weights sum to 1: season lifecycle 0.15, quests
  0.12, land 0.13, combat 0.13, justice 0.13, markets 0.12,
  governance/events/living 0.12, tick/isolation/hub 0.10.

## Failure learning + daily inclusion

The mission follows the ladder contract: v1 failure categories
(8, one per criterion) are recorded, the strategy change names
the root causes, and the same variant plus a fresh held-out
variant both re-prove (learning delta asserted > 0.4 in
tests). Included in the daily run by construction —
`run_ladder` (and therefore the daily tick) defaults to all
`MISSIONS`, now 18.

## Scores (local slice, simulated surfaces)

| seed | v1 | v2 same variant | v2 held-out |
|---|---|---|---|
| 17 | 0.3773 | 1.0 | 1.0 |
| 4242 | 0.3773 | 1.0 | 1.0 |

A 30-seed sweep (each seed also runs its held-out variant)
scored v2 = 1.0 same + held-out throughout; v1 fails every
named category at every seed. Full-ladder totals are the
integrator's suite campaign, not claimed here.

## Mission-count pins updated (17 → 18, minimal)

`tests/test_wave17_capability_ladder.py`,
`tests/test_wave19_ladder.py`, `tests/test_wave20_ladder.py`,
`tests/test_wave21_ladder.py`,
`tests/test_wave23_radar_ladder.py`,
`tests/test_wave24_ladder.py`, `tests/test_wave28_ladder.py`
— only the lines pinning the mission count / full-ladder
totals.

## Product observations (not bugs; verifier encodes reality)

- Generated market news is regime copy, not novelty-checked
  like living headlines: the same headline can repeat inside
  one feed (observed at seed 17). The verifier therefore
  requires real variety (≥70% distinct headlines; a rotating
  4-headline preset list scores 50%), not uniqueness the
  product never promised.
- A direct season-close `Arena.tick` carries an op id, not a
  scheduler slot, so `tick_status.claimed` counts only the
  daily batch slots; the duplicate close firing is suppressed
  by receipt replay (empty events/notify, zero reward delta),
  which the season criterion checks directly. Exactly-once
  holds; the accounting splits across the two mechanisms, as
  in wave 28.
- Market `realized_pnl` is rounded from unrounded prices and
  cost basis, so it reconciles to gross proceeds minus cost
  within 2, not exactly.

## Live proof still owed (never claim otherwise)

This is a local slice with simulated surfaces. Still owed:
the full season on real Telegram/WhatsApp rooms (real
scheduler firing the tick tool across a real season, real
duplicate-delivery shapes, department commands from real
members, a second tenant admin observing isolation live),
plus the standing ladder gates (live provider probe,
deployment smoke on the deployment host, daily timer firing
there). Claim level stays `local_slice_only`.
