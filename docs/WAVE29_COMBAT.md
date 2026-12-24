# Wave 29 — Arena combat department (builder C)

Base: main `b99ad77f` (wave 28). No commit/push. Owned files
only: `nomorals/arena/combat.py`, `tests/test_wave29_combat.py`,
this doc. No shared edits: engine/menus/commands/binding/control
untouched; the integrator seams are spelled out at the end.

One composed department over the existing `Arena`, not a second
system: state lives in `state["combat"]` of each tenant's own
arena record, money moves only through arena ledger legs
(clean bounty / dirty loot, heat, score, audit, notify intents),
and every mutation runs through `Arena._run`.

## What shipped

### Boss raids (`spawn_boss` / `join_boss` / `strike_boss`)
- Generated boss per tenant: composed name + epithet, kind,
  affixes, weakness (standard/heavy/precise/support), region
  from the tenant's own config. HP and bounty scale with tier
  (1–5) and the room's real member count.
- One active boss per room; expiry = escape (tick), with a
  group notify. Team join (admin-tunable cap), strikes consume
  ammo (standard/AP/incendiary multipliers), styles trade
  damage/crit/heal, team synergy and weakness hits multiply.
- Boss counterattacks through vest charges → bodyguard HP →
  member HP; downed members sit out 30 min, HP regenerates
  10/hour. Phases enrage at 60%/30% HP (counter odds/damage up).
- Killing strike settles exactly once (status transition +
  receipt): 85% of bounty damage-weighted, 15% MVP bonus
  (ties: earliest joiner), integer remainder to the MVP,
  killing blow named, per-member notify intents.

### Contracts (`buy_contract` / `recruit_troops` / `catalog`)
- Bodyguards and mercenaries are generated named people
  (skill, HP, morale, contract days); PMC is a generated firm
  (power multiplier + firm troops); safecracker is a named
  hire with level/XP. Vest = absorb-% charges; ammo packs by
  type. Attack/defence troops recruit permanently and are
  lost in battle.
- Daily seeded contract market per tenant: price drift
  0.85–1.25× and the firms on offer; same tenant+day replays
  the same market. Clean-money payment, funds gate named.
- Expiry is lazy-pruned on touch; morale moves with battle
  outcomes; a 5-round welcome kit means the first strike tap
  is never a dead end.

### Citizen clash (`clash`)
- Night verb; both sides must be registered citizens of the
  tenant. Attack troops + mercenaries + PMC vs defence troops
  + bodyguards + PMC + armed stance; odds from real power.
- Win: wallet loot (rob-shield and stance cut it) lands dirty;
  a hired safecracker may crack the bank vault (defender PMC
  halves the odds). Losses both sides, in full: troops,
  vest charges, bodyguard HP, member HP/downed. Attacker
  heat, defender notify, protection window against farming,
  revenge bypass, attacker cooldown.

### Scammer ring (`spawn_ring` / `join_ring` / `bust_ring`)
- Generated ring: name, kind, named aliases, hideout region,
  stash, defence, heat. Raid team power vs ring defence;
  every raider burns a round and takes losses.
- Bust: stash seized and split clean by contribution, all
  aliases arrested. Near miss: partial seizure. Failure or
  partial: the ring relocates to another region, stash grows,
  defence hardens, team must re-form — it lives, it does not
  reset. Expiry = gone to ground (tick).

### Heist defence (`arm_defense` / `spawn_heist_threat` /
`resolve_defense` / `attack_defense`)
- Stances balanced/fortress/vault/ambush bend defence power,
  loot cut and counter-bounty. Defence power is only what the
  member actually fields (defence troops, bodyguards, PMC,
  vest) — nothing conjured.
- Generated crews case a member (tier, power, own
  safecracker); resolve for a counter-bounty on a hold, or
  wallet loot + possible bank crack on a breach, with losses.
  Unresolved threats strike unopposed at reduced loot via
  the tick. Member-led heists run the same settlement with
  the attacker's real power/safecracker; loot lands dirty.
- `defense_profile(state, member, now)` is the read the
  integrator calls from rob/heist resolution so armed defence
  bends those verbs too.

### Cross-cutting laws
- **Multi-tenant**: per-tenant state, tenant in every seed,
  same `op_id` in two rooms is two operations; teams,
  contracts and settlements never cross rooms (tested).
- **Exactly-once**: arena receipts on `op_id` (replay returns
  `duplicate=True`, moves nothing) *and* status-transition
  guards, so a different op id cannot re-settle a dead boss,
  busted ring or resolved threat. Money legs carry derived
  op ids into the ledger.
- **Seeded living names**: phoneme-bank composition by locale,
  novelty against the tenant's name history; replaying a seed
  in a fresh tenant reproduces the world, a different tenant
  or counter lives a different one. No cast lists.
- **Buttons**: declared `COMBAT_MENUS` (home/boss/contracts/
  clash/ring/defence) rendered through the arena menu
  machinery — WhatsApp buttons/list, Telegram inline keyboard
  (callback budget checked), numbered fallback always.
  `combat_menu_reply` resolves `arena:combat_*` payloads,
  bound `ix:` tails, bare numbers, ids and labels;
  `dispatch_combat` runs leaves for real and returns the
  follow-up menu. `COMBAT_COMMAND_INTENTS` declares the 11
  command intents in the menus.py shape.
- **Admin**: `configure` is tenant-principal only (system
  owner refused, same law as arena config): enable/disable,
  team cap, boss/ring/threat hours, HP/bounty/price scales,
  clash cooldown/protection.
- **Tick**: `advance(tenant, op_id=...)` expires bosses,
  rings and threats with notify intents; `spawn_pressure`
  reports day-seeded boss/ring pressure for the living tick
  to act on (it does not stack spawns on replay).

## Integrator call sites (not landed here — shared files)

1. Construct once beside the arena:
   `combat = CombatDepartment(arena)` (alias `ArenaCombat`).
2. Route the 11 `COMBAT_COMMAND_INTENTS` names in control /
   WA routes / parity like the 43 primaries, and dispatch
   `arena:combat_*` button payloads + bare numbers against a
   live combat menu to `dispatch_combat(combat, tenant,
   member, action, args, op_id=<scoped message id>)`.
   Duplicate result = send nothing (first surface answered).
3. In the arena tick, call `combat.advance(tenant,
   op_id=<tick slot>)` and deliver its notify intents through
   the shared ledger; optionally act on `pressure:*` events
   by spawning as a system actor.
4. In engine `rob`/`heist_go`, consult
   `combat.defense_profile(state, target, now)` for the
   stance loot cut / bodyguard presence (read-only; combat
   settlement stays in combat).
5. Export from `nomorals/arena/__init__.py` if desired:
   `CombatDepartment`, `dispatch_combat`,
   `COMBAT_COMMAND_INTENTS`, `COMBAT_MENUS`.

## Honest gaps

- Not wired into control/WA/parity/binding or engine
  rob/heist yet (owned-files boundary above); live WA/TG
  button render + tap proof owed after wiring.
- `spawn_pressure` reports pressure; auto-spawning as a
  system actor is the tick integrator's call.
- Balance numbers are first-pass economics (HP/bounty/odds),
  admin-tunable per tenant; live-room tuning owed.

## Tests

`tests/test_wave29_combat.py` — 23 tests (seeded/novel/
tenant-scoped names, boss generation, team strike + MVP +
bounty split + exactly-once both ways, counterattack
vest/bodyguard absorb, escape tick, contracts/market/expiry/
funds, troops, clash win+loot+safecracker+losses, citizen/
phase/protection gates, PMC both sides, ring bust/partial
relocation, defence hold/breach/member-led/unopposed expiry,
tenant isolation, admin sovereignty, menus on all surfaces,
dispatch exactly-once, command intents, status/profile):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_combat.py tests/test_wave28_arena.py -q
# 44 passed
```
