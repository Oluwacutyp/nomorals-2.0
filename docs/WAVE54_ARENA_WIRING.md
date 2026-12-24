# Wave 54 — Carnival + Guilds wiring (builder A)

Wave 53 built `CarnivalGrounds` and `GuildHall` and named
the integrator debt. This slice pays the arena-owned half:
both departments are routed, persisted, ticked,
hook-published, quest-fed and ledger-bound. Domain naming
only; fake legs labelled unbound; no phone numbers in
replies or surfaced legs; no commit/push (builder slice,
shared tree). Control/parity/census/README/SUITE_RUNTIME
are the integrator's — arena total 163 → 180 with this
slice's +17, and the neighbour catalog-pin tests fail on
exactly that until the integrator lands their half.

## What shipped

- **Routing (departments/binding).** The 8
  `arena_carnival*` + 9 `arena_guild*` primaries are pinned
  across `departments.CARNIVAL_KINDS`/`GUILD_KINDS`,
  `binding.CARNIVAL_KINDS`/`GUILD_KINDS`, catalog entries
  and the wave-53 integrator bundles (blurbs imported, so
  the catalog cannot drift). `/arena carnival|fair*` and
  `/arena guild|guilds|guild_*` verbs classify through
  binding; bare aliases are never stolen as bare kinds.
  Public-first: strangers may view, buy a pass, play,
  found and join; carnival force/cancel is the room's
  owner/admin only, guild office is guild law inside the
  hall (system-owner identity grants nothing).
- **Buttons everywhere.** Every reply (incl.
  refusals/usage) opens the department's dynamic menu —
  pass, named stalls, game → approach picks, cheer/tip
  named acts; found, join a named guild, contribute,
  claim a named quest, rally, pay dues — as WA
  buttons/list + Telegram inline keyboard (64-byte
  budget) + numbered fallback, tenant+member-bound hub
  session. `arena:carnival_*` / `arena:guild_*` taps
  (incl. dynamic stall/game/play/cheer/tip and
  join/contribute/claim/rally ids), native `carnival:` /
  `guild:` payloads, numbered picks and labels all
  dispatch the same leaf, with or without a live session.
  Display names are phone/JID-redacted; guild legs are
  redacted to roles before they leave the hub.
- **Persistence.** One `CarnivalGrounds` + one `GuildHall`
  per arena store (`_departments/carnival.json`,
  `_departments/guilds.json`, atomic tmp+replace, receipt
  renders stripped, corrupt snapshot moved aside and
  named), shared by command dispatch and the tick through
  `tick_hooks.build_departments` — state/receipts never
  fork. Tenant policy rides `cfg["carnival"]` /
  `cfg["guilds"]` (new config keys, clamped by the
  departments' policy resolvers).
- **Tick.** `run_department_ticks` advances the carnival
  (due slots, finale, rest, next generated edition) and
  the guild hall (dues, expiry, war settlement, NPC
  living world) beside the other departments —
  receipt-idempotent under `<base_op>:carnival` /
  `<base_op>:guilds`, late ticks catch up on schedule.
  Tenants that never entered are skipped (`no_state`);
  the tick mints no edition, NPC guilds or seed legs for
  a room that never played.
- **Hooks news/saga.** Every transition hook publishes
  into the living news feed exactly once per hook id
  (inside the arena's receipt-idempotent `_run`); major
  transitions (carnival open/finale/cancel; guild
  founded/disbanded, war declared/settled, quest done)
  also emit group notify intents, detail stays news-only.
  The open saga chapter's brief bends a fresh carnival
  edition's genesis on command and tick paths;
  `department_brief` remains the read seam back. Guild
  results now carry their `hooks` (wave-53 hooks were
  recorded but never returned).
- **Canonical economy, exactly-once.** Carnival rides its
  wave-53 bound mode. Guilds gained the same discipline
  wave 54 (`GuildHall.bind_economy`): founding/contribute/
  dues/withdraw/gift/war/quest legs are ledger moves
  member ↔ `guild:<id>:treasury` / `guild:escrow` ↔
  tenant treasury under deterministic `arena:guild:` op
  ids, so a crash between ledger and snapshot replays the
  receipt and moves nothing twice. NPC/tenant genesis
  seeding is treasury-funded only bound (a poor treasury
  seeds lean guilds; no mint into the canonical supply);
  grants ride `EconomyBinding.credit_earn`. Unbound halls
  keep the labelled fake book. `audit_conservation` bound
  proves canonical guild/escrow accounts hold exactly the
  book's treasuries and open escrow obligations. A
  wave-53 `pay_dues` insufficient-funds NameError
  (`legs` referenced before assignment) is root-fixed.
- **Quest feed.** Carnival/guild primaries and taps bank
  explore like the championship. Proven arena events
  (core verbs via binding, department verbs via the hub)
  feed a claimed guild quest through `record_event`
  exactly once per feed op id — only when a matching
  quest is claimed, explore deduped per source per
  tenant-local day — and completion pays contributors on
  the ledger, publishes hooks and surfaces in the reply.

## Counts

| surface | count |
|---|---|
| carnival primaries | 8 (all public-first, menu-opening) |
| guild primaries | 9 (all public-first, menu-opening) |
| arena total | 163 → 180 this slice |
| tests | 20 new (`test_wave54_arena_wiring.py`) |

## Verification

Isolated venv (`~/workspace/nomorals-sandbox/venv`,
`env -i`, separate `HOME`/`NM_HOME`):

- `test_wave54_arena_wiring.py`: **20 passed** (catalog
  pinning + totals, config keys, every primary answers
  with menu, verb namespace, numbered/button/native/
  dynamic taps both departments, Telegram keyboards,
  quest-feed explore, carnival pass + guild
  founding/contribute exactly-once on the ledger, sponsor
  and NPC seeding treasury-funded with conservation,
  guild quest claim + event feed paying once, admin
  gates + cancel refunds, tenant isolation, persistence
  per store + binding report, tick advance + hook publish
  + duplicate tick, unused-tenant skip, no phone numbers
  in replies/legs).
- Neighbours: wave-53 carnival + guilds **49 passed**
  with the new file (69 total). Wave-51 tournament and
  the wave-30/33/49/dice/card catalog-pin tests fail only
  on the 163 → 180 totals and the missing
  control/parity/WA/runtime entries for the 17 new kinds
  — the integrator's named half.

## Owed (named, not claimed)

- **Integrator:** control/parity/WA/runtime/census/README/
  SUITE_RUNTIME for the 17 kinds (public, menu-opening,
  dynamic `arena:carnival_*` / `arena:guild_*` tap gate),
  neighbour count pins 163 → 180.
- **Live proof with Stephanie:** WA/TG taps on pass/play/
  cheer and found/join/contribute/claim buttons and
  numbered picks in a real group; buttons are
  code-rendered, parity should mark them degraded.
- Full-suite green remains owed at suite scale.
- No real-money leg exists or is implied; sparks are the
  group-economy game currency.
