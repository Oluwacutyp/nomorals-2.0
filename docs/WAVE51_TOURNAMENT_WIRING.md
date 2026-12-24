# Wave 51 — Championship wiring (builder A)

Wave 50 built `TournamentHall` and named the integrator debt.
This slice pays it: the championship is routed, persisted,
ticked, hook-published and ledger-bound. Domain naming only;
fake legs labelled; no phone numbers in replies; no
commit/push (builder slice, shared tree — the Card Atelier
slice landed +3 kinds concurrently, arena total 151 → 162
with this slice's +8).

## What shipped

- **Routing (binding/control/parity/WA/runtime).** The 8
  `arena_tournament*` primaries are pinned across
  `departments.TOURNAMENT_KINDS`, `binding.TOURNAMENT_KINDS`,
  `control.ARENA_TOURNAMENT_COMMANDS`,
  `parity.ARENA_TOURNAMENT_KINDS`,
  `wa_routes.ARENA_WA_TOURNAMENT_COMMANDS` (+
  `arena_wa_tournament_cells`), the runtime literal dispatch
  set, and the wave-50 integrator bundle. `/arena tournament`
  / `/arena cup*` verbs classify through binding; bare cup
  aliases are never stolen as bare kinds. Public-first:
  strangers may view/enter/back; only the room's owner/admin
  may `advance force|cancel` (enforced in-room, tenant
  sovereignty — system-owner identity grants nothing).
  Control registry: CONTROL_COMMANDS, COMMAND_DETAILS,
  LIST_GROUPS, LIST_ONELINERS, PUBLIC, NON_STACKABLE,
  menu-opening everywhere.
- **Buttons everywhere.** Every reply (incl. refusals/usage)
  opens the hall's dynamic menu — enter/withdraw,
  back-a-named-entrant at the default stake, tactic picks —
  as WA buttons/list + Telegram inline keyboard (64-byte
  budget) + numbered fallback, tenant+member-bound hub
  session. `arena:cup_*` taps (incl. dynamic
  `cup_bet_<entrant>_<stake>` / `cup_tactic_<t>`), native
  `cup:` payloads, numbered picks and labels all dispatch
  the same leaf; `callback_may_run` judges dynamic cup taps
  by the public championship leaf (unknown arena actions
  still fail closed). Display names are phone/JID-redacted.
- **Persistence.** One `TournamentHall` per arena store
  (`_departments/tournament.json`, atomic tmp+replace,
  receipt renders stripped, corrupt snapshot moved aside and
  named), shared by command dispatch and the tick through
  `tick_hooks.build_departments` — state/receipts never fork.
  Tenant policy rides `cfg["tournament"]` (new config key,
  clamped by `resolve_tournament_policy`).
- **Tick.** `run_department_ticks` advances the championship
  beside combat/justice/vaults/life/saga: close registration,
  play due rounds, finish, rest, open next — state-guarded
  exactly-once, late ticks catch up on schedule. Tenants
  that never entered the hall are skipped (`no_state`); the
  tick mints no championship for a room that never played.
- **Hooks news/saga.** Every transition hook publishes into
  the living news feed exactly once per hook id (inside the
  arena's receipt-idempotent `_run`); major transitions
  (open/seeded/champion/cancelled) also emit group notify
  intents (ledger-deduped by event key), match detail stays
  news-only. The open saga chapter's brief
  (`saga_brief_for`) bends a fresh season's genesis twist on
  both command and tick paths; `department_brief` remains
  the read seam back.
- **Canonical EconomyBinding (feasible, done).** Bound halls
  move real ledger sparks: entry/backing member →
  `cup:escrow`, prizes/refunds escrow → member, rake and
  NPC purses escrow → treasury, sponsor seed treasury-funded
  only (no fake mint into the canonical supply; a poor
  treasury seeds less and fees carry the pool, disclosed).
  Every leg carries a deterministic `arena:cup:` op id
  (season+slip/prize/rake identity, or the message op id for
  entry/backing/withdraw), so a crash between ledger and
  snapshot replays the receipt and moves nothing twice.
  Genesis grants ride `EconomyBinding.credit_earn` (verified
  member, group earn caps). Unbound halls keep the wave-50
  labelled fake book. `audit_conservation` in bound mode
  proves the escrow account holds exactly prize pool +
  waitlist fees + open slips per tenant.

## Counts

| surface | count |
|---|---|
| championship primaries | 8 (all public-first, menu-opening) |
| arena total | 151 → 159 this slice (162 shared tree with Card Atelier +3) |
| parity cells | 8 × surfaces, missing = 0 |
| WA cells | 8 × routes, buttons/list + numbered |
| tests | 17 new (`test_wave51_tournament_wiring.py`) |

## Verification

`PYTHONDONTWRITEBYTECODE=1`, system python3 unittest (no
pytest in env; wave-50 file run via a minimal fixture shim):

- `test_wave51_tournament_wiring.py`: **17 passed**
  (catalog pinning everywhere, control public scope +
  dynamic-tap gate, runtime literal set, parity/WA cells,
  every primary answers with menu, verb namespace,
  numbered/button/native/dynamic taps, Telegram keyboard,
  canonical entry/backing exactly-once + duplicate stand-
  down, sponsor treasury-funded conservation, full season
  settles on the ledger to zero escrow, admin gates +
  cancel refunds, tenant isolation, persistence per store,
  tick advance + hook publish + duplicate tick, unused-
  tenant skip, no phone numbers).
- Neighbours: wave-49 wiring + wave-30 commands + wave-33
  wiring **60 passed** (count pins updated 151 → 162 for the
  shared tree); wave-50 tournament **28 passed** (bundle
  fake-legs assertion updated to bound truth).

## Owed (named, not claimed)

- **Live proof with Stephanie:** WA/TG taps on enter/back/
  tactic buttons and numbered picks in a real group; buttons
  are code-rendered, parity marks them degraded.
- Full-suite green remains owed at suite scale; shared-tree
  count reconciliation is the integrator's (Card Atelier
  slice concurrent).
- No real-money leg exists or is implied; sparks are the
  group-economy game currency.
