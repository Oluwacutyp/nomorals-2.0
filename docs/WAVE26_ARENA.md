# Wave 26 — Arena: living-world economy & governance (builder F)

Benchmarked against the Septorch-class WhatsApp arena bot from
Stephanie's screenshots (button menus, Season 3, daily check-in
streak, office hours 06:00–23:00 WAT, nightlife club/bottles/
party/spray/hustle/heist/monopoly, wallet/deposit; amendment:
dirty/clean money, EFCC heat %, launder, snitch/raid odds/tip
fee, daily caps, real-time active windows, 24/7 crypto/forex/
stocks/rent/monopoly, daytime passport/visa, president/
governors, referendum laws, tax holiday, citizens vote with
council barred) — and built to surpass it, globally. No phone
numbers recorded anywhere; member ids in tests are synthetic.

**Vision applied:** Devon takes over everything that exists,
home and away, not limited to Nigeria. Presets are seeds, not
law. The world actually lives: daily + seasonal events are
*generated* (seeded randomness + injectable LLM/anticipation
generator), never a preset list saved in code. Existing systems
were treated as void-or-improve: where they were shallow
(UTC-day daily claim, windowless work, weekly preset season
events) the arena rebuilds them properly; where they were
canonical (group-economy ledger, canonical member key, tenancy
principals, notification ledger) the arena builds on them.

## Benchmark: Devon before → after

| System | Septorch (screenshot) | Devon before (inspected) | Devon after (this wave) |
|---|---|---|---|
| Button menus | WA interactive menus | TG inline buttons + WA format helpers, no unified menu model/session | One declared menu model → WA buttons/list, TG inline keyboard, numbered fallback always; per-member menu session, bare-number replies (`menus.py`) |
| Seasons | "Season 3" | Quarterly economy reset + badges; weekly preset game events | Tenant season lifecycle: admin start, live score leaderboard, close → archive + rewards + badges + auto-next season; seasonal generated event per season |
| Daily check-in | Streak | `/daily` keyed to **UTC** day, no freeze/grace | Tenant-local day, streak + milestones, freeze tokens (earned/bought) consume missed days, exactly-once per local day, canonical member identity |
| Clock / windows | Office 06:00–23:00 WAT | No day/night gating | Per-tenant IANA timezone + configurable day/night windows (wrap/overlap/gap), real-time phase + next transition; WAT one preset among 10 global presets |
| Jobs / work | Work shift, office hours | `/work` 1h cooldown, pay by hashrate, no window/ladder | 7-job ladder, unlocks, promotions, per-job cooldowns, day-window gate, tax withheld, daily caps |
| Nightlife | Club, bottles, party, spray, hustle | Parties existed; no club/bottles/spray/hustle economy | Club entry pass, bottle prestige + spray bonus, host/join party, spray with per-recipient anti-farm cap, hustle dirty earnings + bust risk |
| Heist | Co-op heist | Bank heist in group_conflict (gear/cases/blacklist) | Nightlife co-op heist: 4 target tiers, 5 crew roles (odds/share/heat weighted), dirty loot split, bust fine + jail. Bank heist remains its own system |
| Monopoly | Board game | None | Full 40-tile board: lobby/entry-fee prize pool, dice/doubles, buy/rent (sets/stations/utilities), houses, chance, jail, tax, bankruptcy, winner prize; tenant street names |
| Wallet / bank | Wallet, deposit | Wallet + bank vault deposit/withdraw, rob-safe bank; no interest/shield | + daily interest (once/local day), robbery shield, clean-only deposits, display currency/locale formatting |
| Dirty/clean + heat | Dirty money, EFCC heat %, launder | None (single balance) | Dirty subset of wallet, heat 0–100 with decay, launder fee/heat/cap/cooldown, raid odds formula, snitch tip fee + boosted raid + reward cut, raids seize/fine/jail |
| Daily caps | Caps | Opt-in group earn caps | Per-category daily caps (work/hustle/heist/launder/spray/market gain/rent/checkin), tenant-configurable, `None`=unlimited default, presets may set finite |
| Markets 24/7 | Crypto/forex/stocks/rent | Token economy + games coins | 6 assets across crypto/forex/stocks, hourly seeded deterministic prices (all surfaces agree), buy/sell fees, profit tax, portfolio P&L, rent property tiers + daily rent/upkeep |
| Passport/visa | Daytime office | None | Day-window passport + visas, destinations per tenant, optional forex passport gate |
| Government | President/governors, referendum, tax holiday, citizens vote, council barred | Tenancy principals only | Citizens + regions, president + per-region governors, nomination/voting/terms/term limits, recall, referendum laws (tax rate/holiday, club hours, caps, launder fee, interest, work pay) with quorum/threshold, council barred from referendum votes, governor regional tax band, pardons |
| Living events | Seasonal/daily events | Weekly preset rotation in `games/seasons.py` | **Generative**: seeded combinatorial generation from tenant culture + real-world calendar anchors + learned weights; injectable LLM/anticipation generator with validation/clamping/novelty rejection; lifecycle announce→active→resolve→learn; effects bend work/check-in/club/hustle/launder/interest/tax/heat/raid/markets |
| Global / locales | Nigeria/WAT | Tenant timezone existed, unused by economy | 10 presets (Nigeria/GTA, London, New York, Tokyo, Dubai, São Paulo, Mumbai, fantasy realm, cyberpunk…), currency symbol/code/position + locale number formatting, theme labels for every institution |
| Home + away parity | Phone chat bot | Home control + chat surfaces separate | Arena state is surface-agnostic: same engine/menus/notifications at home (TG/WA/web) and away (mobile); menu model renders per platform with numbered fallback so no route is second-class; notification intents deliver exactly-once on whichever surface wins the ledger claim. Home automation and away/mobile are equal citizens of the same tenant world — a season, election, or raid is one state, seen identically everywhere |

## Architecture

`nomorals/arena/` (new department; no existing files edited):

- `clock.py` — tenant timezone, day/night windows, phase,
  next transition, local-date buckets.
- `config.py` — defaults, 10 global presets, job/bottle/heist/
  asset/property tables, admin patch validation, currency/
  locale display formatting. Caps default `None` (unlimited,
  standing user rule); presets may set finite caps.
- `menus.py` — declared menus + 43 command intents, WA/TG/
  numbered renders, reply parsing.
- `monopoly.py` — board data + pure rent/set helpers.
- `events.py` — generative living-world events (see below).
- `engine.py` — `Arena`: all systems over the canonical
  `GroupEconomy` ledger.

Money: sparks stay in the group-economy ledger (append-only,
op_id receipts). Arena state (one JSON per tenant under the
collision-proof `safe_group_stem`) tracks only the dirty subset,
heat, streaks, offices, games, events, culture, receipts, audit.
Every arena op is receipt-idempotent; money legs carry derived
op_ids into the ledger, so crash/retry cannot double-pay.
Members fold through `canonical_member_key`; config requires a
tenant principal via tenancy `can()` (system owner refused —
tenant settings belong to the group's own admins). Every
mutation appends to a bounded per-tenant audit log. User-facing
events return `notify` intents; `Arena.deliver_notifications`
claims through the shared notification ledger (exactly-once,
fake transport in tests).

## Generative living world

- **Seeded generator** composes kind/effects/magnitudes/title/
  body from tenant culture (world, club, enforcement, regions,
  locale), calendar anchors, season, and learned weights.
  Deterministic per (tenant, local date, scope, culture,
  history) — every surface agrees; different tenant/day/culture
  lives a different world.
- **Injectable generator** (`generator(context) -> candidate`):
  the LLM/anticipation hook. Context carries culture, anchor,
  season, recent titles, allowed effect ranges, and novelty
  feedback. Output is validated and effect-clamped
  (`EFFECT_RANGES` is the law); repeats/malformed output fall
  back to the seeded generator.
- **Novelty eval**: fingerprint + title/effect similarity vs
  history; below threshold = regenerate, never re-announce.
  Tested: 14 consecutive daily events, zero repeats.
- **Lifecycle**: generated/announced → active (effects bend the
  economy via `_effective_cfg`, composing with referendum laws)
  → resolved on tick → **learn**: culture weights shift toward
  event kinds that coincided with a lively world, shaping
  future generation.
- **Calendar**: real-world anchors (new year, solstices,
  equinoxes, locale days like NG Independence Day) amplify
  generation; fictional seasonal events generate per season.
  Anchors are seeds, not the event.

## Integrator wiring (not done here, by design)

Owned elsewhere this wave; this department declares the contract:

1. Wire `menus.COMMAND_INTENTS` (43) into the command catalog;
   dispatch menu actions to `Arena` methods; render
   `open_menu` output per platform; route bare-number/button
   replies through `handle_menu_reply`.
2. Schedule `Arena.tick(tenant, generator=<brain hook>)` per
   tenant (e.g. hourly + on first message of the local day);
   deliver returned `notify` intents via the notification
   ledger. Pass the LLM/anticipation generator here.
3. Route legacy `/daily`, `/work`, rob/heist surfaces to the
   arena equivalents (or keep both deliberately): arena
   check-in fixes the UTC-day bug; arena work adds windows/
   ladder/tax. Do not run both faucets for the same action.
4. Seed tenant config from onboarding: preset by group locale/
   timezone when admins choose one; default stays UTC/neutral.

## Honest gaps

- Commands/buttons are declared, not yet wired into
  control/wa_routes/parity (integrator-owned this wave).
- The LLM generator hook is an interface + fake in tests;
  production brain wiring is the integrator's.
- Tick scheduling (cron/heartbeat) is not installed here.
- Monopoly has no trading/auction/mortgage; houses/hotel, rent,
  jail, chance, bankruptcy are in.
- Prices are a seeded game walk, not a real market feed
  (24/7 game markets; real feeds belong to finance/markets).

## Tests

`tests/test_wave26_arena.py` — 31 tests, fake transport only,
isolated tmp dirs, deterministic clocks/RNG:

```
~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  tests/test_wave26_arena.py -q        # 31 passed
```

Neighbouring suites also run green with it:
`test_group_economy_system.py`, `test_games_seasons.py`.
