# Wave 29 — Septorch complete-surface audit + world department (builder G)

Base: main `b99ad77f` (wave 28). Owned files only:
`nomorals/arena/world.py`, `tests/test_wave29_world.py`, this doc.
No shared edits, no commit/push. Evidence below is `git grep` at
base HEAD (sibling wave-29 builders are concurrently adding
land/justice/markets/quests/careers/combat modules; those may
close some "behind" rows — not claimed here).

## What the frames actually show (v1–v7)

- **Registration/season**: "Season 3 fresh restart — registration
  required", `.register` claims ₦2,500 welcome bonus, "placed into
  one of the **6 Nigerian States**" (e.g. Enugu State, Coal City
  Highlands), Level 1, daily rent ₦1,000/day, elections tonight
  (`.gov` Enugu State Governor, `.pres` President, one political
  position per citizen). Leaving the group deletes data.
  **"Council of Six Flames Elders are exempt & already active."**
- **Council**: "COUNCIL OF SIX FLAMES — EXECUTIVE JAIL DECREE",
  issued by The Warden of Eko (+4 Pass Overlord), 60-minute
  sentence, **bail 100,000 Flames** (`.bail`, ally may pay),
  "Executive Decree (no explanation required)", **"Council Quota:
  Ascended Sovereign (Unlimited)"**, recorded in the public
  **Council Ledger** (`.council ledger`), governor may issue a
  State Pardon (`.gov pardon @user`). Cyber-jail freezes gaming/
  working/heists.
- **Pass economy**: "Level capped at 10 (free tier) — get
  `.pass buy` to unlock Level 11", daily shifts 1/35, "DAILY WORK
  LIMIT REACHED (35/35)… Upgrade with `.pass buy` for **700 daily
  shifts (+50 per extra Pass)**… Tier 5–6 executive jobs",
  promotion to Conglomerate CEO.
- **Kingmakers/Forbes**: "SEPTORCH KINGMAKERS LIST — 56+
  GRADUATES ($USD)", elite who crossed **$3,578,128.63** and
  graduated off Forbes (Live Fx + Cash + Bank + Live
  Trades/Stocks + Biz + Real Estate); singular titles **THE
  WARDEN OF EKO, THE HERALD, THE BROKER, THE ARCHITECT (SYSTEM
  OVERSIGHT)**; Forbes global wealth ranking.
- **Land (other builders' lane)**: global districts (mainland, vi,
  eko, abuja, benin, togo, gambia, rwanda, ghana, kenya, egypt,
  morocco, southafrica, dubai, canada, uk, usa, russia, japan,
  hongkong, singapore, monaco) with buy/rent/sold-out, builds
  (bungalow…hotel/oilrig/gemmine), citizen tax 10% → Council Pool,
  `.paytax`.
- **Also visible**: clash/bodyguards/militia/PMC, bunker/safe/
  offshore wire, boss fights, starter quest, scamhunt, `.odds`/
  slots/crash windows, `.support` tickets, stocks cycle
  (TORCH/BTCX/GOLD/NGFX), monopoly, heists, club bottles/spray,
  WA quick-action buttons on every card.

## Infrastructure gap audit (existing vs behind vs rebuilt)

Verdicts: **existing** = at/above Septorch already;
**behind** = present but shallower than the frame surface;
**elsewhere-not-composed** = real system exists outside arena but
isn't one composed world; **missing→rebuilt / behind→rebuilt** =
this wave's `world.py` builds it. Machine-readable copy:
`world.INFRA_AUDIT`.

| System | Septorch (frames) | Devon at base (evidence) | Verdict |
|---|---|---|---|
| Buttons/menus | WA quick actions everywhere | `menus.py` WA buttons/list + TG keyboard + numbered, bound `ix:` taps, 43 primaries routed (wave 28) | existing |
| Wallet/bank | pocket + vault, deposit all | canonical `GroupEconomy` ledger (2403 lines) + arena clean/dirty/heat | existing |
| Work/jobs/shifts | 35 free / 700 pass shifts, job tiers | 7-job ladder + cooldowns + daily caps (`engine.py:821 work`); `git grep 'shift.*limit' arena` = 0 | behind→rebuilt (gate) |
| Pass tiers | `.pass buy`, free lvl cap 10, executive | only club `pass_until` (`engine.py:102`); `git grep 'pass buy'` = 0 files repo-wide | missing→rebuilt |
| States/assignment | 6 Nigerian states on register | flat 4-name `regions=[...]` lists (`config.py:199` etc.), self-chosen citizen region | behind→rebuilt |
| Passport/visa/travel | papers implied by forex/land | daytime stamps only (`engine.py:1983 apply_passport`, `:2010 apply_visa`); no travel/residence/overstay anywhere | behind→rebuilt |
| Council/Flames/Elders | Six Flames, quotas, ledger, decrees | president/governors/referendum; "council" = office holders barred from referendum (`engine.py:2381 _is_council`); `git grep 'six flames'\|decree arena` = 0 | behind→rebuilt |
| Kingmakers/Forbes/titles | 56+ graduates, singular titles | season leaderboard scores only; `git grep kingmaker\|forbes` = 0 repo-wide | missing→rebuilt |
| Season restart | fresh restart, elders exempt | season archive/rewards/auto-next; no re-registration or exemption | behind→rebuilt |
| Land/plots/build | global districts, build types | `community/group_real_estate.py` (1724 lines: districts, auctions, mortgages, managers) — not composed into arena | elsewhere-not-composed |
| Clash/guards/militia | citizen clash, bodyguards, PMC | `community/group_conflict.py` (3524 lines: gear, gangs, wars, bunker); `git grep militia` = 0, `clash arena` = 1 (living-world flavour text) | elsewhere-not-composed |
| Bunker/safe/offshore | fallout bunker, safe, offshore wire | bunker in conflict+runtime (`git grep bunker` = 8 files, 0 in arena); `git grep offshore` = 0 | behind |
| Boss/quest/scamhunt | boss HP, starter quest, scamhunt | generative living events/NPCs (wave 27); `git grep scamhunt` = 0 | behind |
| Casino odds/slots/crash | `.odds`, slots, 100%-win windows | games exist elsewhere, arena has markets only | elsewhere-not-composed |
| Support tickets | `.support`, ticket IDs, AI queue | `commerce/support.py` business tickets, not arena | elsewhere-not-composed |
| Elections/gov | `.gov` governor, `.pres` president | elections/terms/term-limits/recall/referendum laws/pardon/regional tax | existing |
| Markets | TORCH/BTCX/GOLD/NGFX cycles | 6 assets, seeded prices, passport forex gate | existing |
| Monopoly/heist/club | roll, heists, bottles, spray | full arena implementations (waves 26–28) | existing |
| Living world | traffic/boss/news events | generative events + NPC factions, culture learning | existing |
| Tick/notify/parity | always-on bot | tick jobs + fairness, ledger notify, WA/TG parity gate | existing |

Honest read: waves 26–28 built the economy/governance *core* to
or past Septorch, but the *world layer* the frames revolve around
— where you live, whether you may travel, what your pass allows,
who the Flames are and what they may decree, who graduated to
Kingmaker — was named in themes and never built. That is this
wave's department. Land/clash/casino/support are real systems
elsewhere in the repo; composing them into one world (shared
identity, place, pass perks, council authority) is integrator
work, not a rebuild.

## Built: `nomorals/arena/world.py` (standalone department)

- **Geography**: countries → states/regions → districts with
  epithets, capitals, aliases, fares, work/rent/tax/danger
  modifiers, visa rules. Presets: `septorch_six` (the 6 states:
  Lagos/Eko + districts, Abuja FCT, Enugu Coal City Highlands,
  Kano, Rivers, Oyo), `global` (six + every frame land country:
  Ghana…Monaco), `generic`; tenants may replace places wholesale
  (validated). Nigeria is a preset, never law.
- **Register/assign**: balanced least-populated state assignment
  (deterministic tiebreak), chosen home, ₦-style welcome bonus
  (2500 default) credited exactly once, citizenship from home.
- **Passport/visa/travel**: passport issue/renew/expedite; visas
  tourist/work/residence, single/multiple entry, rule-stated
  denials (jailed/banned/heat≥80); domestic free movement vs
  international passport+visa+fare; capital landing ("travel uk"
  → London); overstay fines on departure; relocation with
  cooldown/fee, residence-visa gate abroad; travel history;
  place modifiers returned for work/rent engines to consume.
- **Pass tiers**: free (35 shifts, lvl cap 10) / plus (120, 25) /
  executive (350, 50, club free) / overlord (700, 100, visa free)
  / ascended_sovereign (unlimited shifts+level). Perks: pay/rent
  bonus, market/visa/travel discounts, decree-quota bonus, job
  tier max, queue priority. Stacking extra pass = +50 shifts and
  extended duration (frame); upgrade keeps stacks; downgrade
  refused; gift passes; expiry falls back to free. Pure gates
  `shift_gate()` / `level_cap()` / `pass_perks()` for the work
  engine.
- **Council of Six Flames**: elder pool → 6 seats (configurable)
  → ascended sovereign; hierarchy citizen<titled<elder<flame<
  sovereign; singular scoped titles (The Warden of Eko ≠ of
  Maitama), herald/broker/architect/kingmaker/overlord.
  **Decree quotas**: elder 1/day, flame 3/day (+pass bonus),
  sovereign unlimited. Decrees jail (bail 100,000 flames /
  10,000 sparks), fine, travel_ban, visa_revoke, exile, pardon,
  amnesty, title — real member-state effects, higher ranks
  protected from jail/exile/ban, every decree + bail in the
  **public council ledger**. Bail by self or ally, flames or
  sparks. Flames are prestige points, not a second money supply.
- **Kingmakers/Forbes**: net-worth feed, graduation at
  configurable threshold (default 3,578,129, frame anchor)
  exactly once + title, Forbes ranking.
- **Season reset**: fresh-restart re-registration for everyone
  except elders/flames/kingmakers, who stay active (frame rule).
- **Buttons, multi-tenant exactly-once**: menu sessions bound to
  (tenant, member, 15-min expiry) with pre-bound params; WA
  buttons/list + TG keyboard + numbered fallback from one model.
  A payload minted in one room/member is refused in another
  (`menu_not_bound`), each action fires once per session
  (`already_used` on a second tap), and a redelivered tap (same
  `op_id`) replays claim+leaf receipts — no double charge/stack.
- **Money canonical**: injected debit/credit; `economy_hooks()`
  adapts `GroupEconomy` (treasury contribution / wager credit,
  op_id-deduped). Standalone purse only when no hooks wired.
- **Text surface**: `dispatch_text` (`.register`, `.pass buy
  executive`, `.travel london`, `.visa uk work`, `.council
  ledger`, `.kingmakers`, `.bail @ally`, `.decree jail @x 60`)
  + `WORLD_COMMANDS` catalog (12 `arena_*` intents) for the
  integrator. Per-tenant `world.json` beside `arena.json`,
  flock + receipts, tenant-admin config (system owner refused).

## Integrator seams (not done here — shared files)

1. Route `WORLD_COMMANDS` + `dispatch_text`/tap payloads
   (`world:<token>:<action>`) in control/WA/parity like wave 28.
2. Construct `World(debit/credit/balance=economy_hooks(economy))`
   sharing the arena data dir; consult `shift_gate`/`level_cap`
   in `engine.work`, place modifiers in work/rent, pass perks in
   club/markets; feed `record_net_worth` from wallet+bank+trades+
   property; map decree jail onto engine `jail_until`.
3. Export from `arena/__init__.py`.

## Tests

`tests/test_wave29_world.py` — 27 tests (presets/custom places,
balanced assignment, welcome-once, domestic/international travel,
visa denials/single-entry/overstay, relocate gates, pass
stack/upgrade/gift/expiry/discounts/funds, council seats/elders,
singular titles, decree jail/bail/ledger/quota/hierarchy/
sovereign-unlimited/pardon/exile, kingmaker graduation/Forbes,
season exemption, button renders/tap-once/binding/expiry, tenant
isolation, economy hooks, text surface, audit rows):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_world.py -q
# 27 passed
```

Live proof owed: real WA/TG button tap through the integrator
route; economy-hooks path against live GroupEconomy (fake here).
