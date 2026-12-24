# Wave 53 — Hearth Guilds (`nomorals/arena/guilds.py`)

The arena's social layer: members belong to something that
outlives a session — a generated charter, a common purse,
rivals, allies, quests and a reputation worth defending.
Standalone pure module; no shared registry edits, no network,
no sends. The integrator wires the declared intents, applies
returned legs, feeds arena events, and ticks.

## What landed

- **Generated charters** — `generate_charter(tenant, founder,
  name="", epoch, past_names, cfg)` composes name (founder's
  own honoured), motto, emblem, creed articles, hall district
  from the generated world map, focus, admission rule and
  dues. Novelty-checked against tenant history; reproducible
  per tenant + founder + epoch.
- **Roles** — leader / steward / envoy / warden / member /
  initiate with a declared `PERMISSIONS` matrix. No
  self-promotion, no acting on equal/higher rank, leadership
  transfer, automatic succession, leader-only charter
  amendment and disband (treasury split by tenure-weighted
  largest remainder).
- **Membership** — open / application / invite-only admission,
  single-use expiring invites, one guild per member per
  tenant, join cooldown after leave/kick, capacity by hall
  level.
- **Treasury, conserved, exactly-once legs** — every mutating
  op is receipt-idempotent under `op_id` (duplicates replay
  the original result and legs, moving nothing) and returns
  `legs`: paired moves between member wallets, guild
  treasuries, one escrow and the tenant treasury, each with a
  deterministic `arena:guild:<tenant-fp>:<op>:<n>` op id for
  the canonical ledger. Only mints are labelled genesis
  (grants, tenant seed, NPC seed). `audit_conservation()`
  proves `minted - burned = wallets + guild treasuries +
  escrow + tenant treasury` and escrow equals open war stakes
  + claimed quest escrows + pending payouts.
  - Anti-drain: daily withdrawal cap as a treasury share;
    above the approval threshold money escrows until a
    *second* officer approves (never self-approval); gift and
    war-stake caps as treasury shares; rally cap per member.
  - Dues assessed on tick with auto-pay, debt, standing
    penalty; upgrades (hall/banner/vault) recycle cost to the
    tenant treasury.
- **Diplomacy** — alliance / trade / truce / non-aggression
  pacts with expiry, reputation cost for breaking, tribute
  gifts, relation derivation. Allies cannot be declared on;
  a sealed truce refunds war stakes and rally stakes in full.
- **Wars** — staked challenges with accept window, matched
  stake escrow, member rally stakes into the pot, seeded
  skirmish settlement (strength = level + roster + reputation
  + banner, rally-weighted), disclosed rake to tenant,
  winning-side rally stakes returned to members, surrender,
  decline/expiry refunds, same-pair refight cooldown.
- **Guild quests** — generated daily board
  (`generate_quest_board`), warden claim escrows the reward
  (guild share + capped tenant sponsor share), arena events
  feed progress via `record_event`, per-member contribution
  cap + minimum contributors stop solo farming, completion
  splits escrow among contributors by largest remainder,
  expiry refunds both shares.
- **Reputation** — guild rep with tiers, member standing,
  leaderboard, news/saga hooks, `department_brief`.
- **NPC guilds, living world** — persistent generated NPC
  guilds (charter, leader, personality, treasury) seeded once
  and thereafter recycling through the tenant treasury: daily
  trade income, roster/rep drift, pact answers by personality,
  proposals to rising player guilds, NPC-vs-NPC wars. Players
  may join NPC guilds. Nothing mints on the tick.
- **Learning** — quest-event completion rates, whether rally
  money predicts war wins, NPC aggression adapting to war
  outcomes, per-guild advice (suggested dues, best quest
  focus, churn-risk members) via `learning_brief`.
- **Buttons everywhere** — WhatsApp render, Telegram keyboard
  and numbered fallback from the one menu model on every
  reply, dynamic actions (join a named guild, claim a named
  quest, contribute, pay dues, rally), per-member numbered
  sessions, `dispatch` for verbs / `arena:guild_*` payloads /
  bare numbers. Phone/JID-redacted public surfaces; member
  keys appear only in integrator-only `legs`, never rendered.

## Integrator contract

`guild_integrator_bundle()` returns catalog / control /
parity / intents / `GuildHall` factory. Wire `arena_guild*`
commands + `arena:guild_*` buttons, persist one hall per
arena store (snapshot/restore provided), call `tick` beside
the other department ticks, feed arena events to
`record_event`, publish `hooks` into the living news feed,
and apply each result's `legs` to the canonical ledger
exactly once (skip when `duplicate` is true; leg op ids
dedupe regardless). Policy under `cfg["guilds"]`, clamped by
`resolve_guild_policy`. Call `view`/`tick` (or any founding/
joining op) once per tenant to seed NPC guilds before
targeting them by name.

## Proof

`tests/test_wave53_arena_guilds.py` — 24 isolated fake tests,
all passing: charter generation/novelty, policy clamps,
founding/membership/roles, application + invite flows,
cooldown/kick/succession/transfer, disband split, leg
exactly-once, withdrawal caps + dual approval, dues,
upgrades, pacts/gifts/breaking, full war cycle + decline/
expiry/surrender/truce refunds, quest cycle + solo cap +
expiry refund, NPC living world, tenant isolation, phone
privacy, dispatch/numbered picks, snapshot/restore,
integrator surface, learning brief. Conservation asserted
after every money flow. Live button taps not probed —
parity cells say so honestly.
