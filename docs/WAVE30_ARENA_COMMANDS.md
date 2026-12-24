# Wave 30 — arena department command/control/parity wiring (builder A)

Base: main `09762e46` (wave 29). No push. Sibling wave-30
builders are editing tick/engine surfaces in the same tree;
this builder composed with their `arena/tick_hooks.py`
`build_departments` rather than forking department state.

## Gap found

Wave 29 declared intents in quests/careers (`QUEST_`/
`CAREER_COMMAND_INTENTS`), land (`LAND_COMMANDS` +
`catalog_entries()`), combat (`COMBAT_COMMAND_INTENTS`) and
world (`WORLD_COMMANDS`), and named suggested primaries for
justice/vaults and markets/casino in their docs — but none of
the 58 were in the control catalog, WA routes, parity tags or
runtime dispatch. Only the wave-28 core 43 were reachable.

## Wired: 58 department primaries (101 total)

- **Quests/careers (7):** `arena_quest`, `arena_quickstart`,
  `arena_register`, `arena_paycheck`, `arena_promotion`,
  `arena_depart`, `arena_return`.
- **Land (14):** `arena_land`, `arena_districts`,
  `arena_plots`, `arena_buyland`, `arena_build`,
  `arena_buildall`, `arena_giftland`, `arena_sellland`,
  `arena_buylisted`, `arena_myplots`, `arena_collectrent`,
  `arena_blackmarket`, `arena_landbarons`, `arena_landconfig`.
- **Combat (11):** `arena_combat`, `arena_boss`,
  `arena_boss_join`, `arena_boss_strike`, `arena_contracts`,
  `arena_troops`, `arena_clash`, `arena_ring`,
  `arena_ring_join`, `arena_ring_bust`, `arena_defense`.
- **Justice/vaults (11):** `arena_jail`, `arena_bail`,
  `arena_appeal`, `arena_pardon`, `arena_council`,
  `arena_decree`, `arena_ticket`, `arena_bunker`,
  `arena_safe`, `arena_offshore`, `arena_wire`.
- **Markets/casino (7):** `arena_casino`, `arena_slots`,
  `arena_odds`, `arena_crash`, `arena_forbes`, `arena_news`,
  `arena_kingmakers` (existing `arena_markets/buy/sell/
  portfolio` core intents unchanged).
- **World (8):** `arena_world`, `arena_register_world`,
  `arena_travel`, `arena_relocate`, `arena_passport2`,
  `arena_visa2`, `arena_pass`, `arena_titles`.

Overlaps are single primaries with composed dispatch, never
two names fighting: `arena_quickstart` (quests+careers),
`arena_bail` (justice bail; `flames` subverb = Six Flames),
`arena_council` (justice roster + Six Flames ledger/seats),
`arena_decree` (Six Flames decree; `propose/vote/repeal/list`
= justice decrees), `arena_kingmakers` (markets lists +
world kingmakers).

## Surfaces

- `arena/departments.py` (new): deduplicated catalog imported
  from department declarations where they exist (no drift),
  `DepartmentHub` dispatch with tenant/member/role/op_id,
  persisted hub menu sessions + op receipts + quest/career/
  markets/casino snapshots beside arena state
  (`_departments/`), land dirty/heat effects applied to arena
  state. Hub instances come from tick_hooks
  `build_departments` when present — one department set shared
  by commands and tick; standalone construction (economy-bound
  credit/ledger, seed files) is the fallback. Uniform hub
  exactly-once: a redelivered message id stands down with an
  empty reply even where a department wrapper drops its
  duplicate flag.
- `arena/binding.py`: `DEPARTMENT_KINDS` (58),
  `ALL_ARENA_KINDS` (101), department verb/alias
  classification (preserved PvP/content verbs untouched),
  department dispatch + menu-text routing (native
  `mkt:`/`casino:`/`world:`/`justice:`/`vault:`/`land:`
  payloads, `arena:<action>`, bound `ix:` tails, numbered/
  label picks against core or hub sessions, back-button into
  core home).
- `social/chat/control.py`: `ARENA_DEPARTMENT_COMMANDS`,
  `ARENA_ALL_COMMANDS`, `ARENA_MENU_COMMANDS`; all 58 in
  `CONTROL_COMMANDS`, `COMMAND_DETAILS`, `LIST_GROUPS`,
  `LIST_ONELINERS`, `PUBLIC_COMMANDS` (public-first,
  in-room role law), `NON_STACKABLE_COMMANDS`. Bare verbs are
  NOT registered (collisions: build/bail/ticket/bunker/slots/
  news/world/appeal…); `/arena <verb|alias>` is the namespace.
- `agents/partner/runtime.py`: literal dispatch set covers
  all 101; department menus bind their own actions at send
  (bound `ix:` buttons, numbered text always); menu hook
  claims department payload prefixes and answers unclaimed
  button payloads honestly instead of silence.
- `social/chat/parity.py`: department kinds tagged `arena`,
  menu kinds from control; matrix completeness clean,
  **missing = 0** (906 commands × 13 surfaces at time of
  writing; arena kinds missing on no surface even with the
  handler set injected).
- `social/chat/wa_routes.py`: department WA commands/routes/
  cells; `arena_wa_all_cells()` = 101 × routes, every cell
  reasoned, every non-works cell remedied.

Buttons: 18 department menu-opening primaries (+ core 4)
return WA buttons/list + TG keyboard + numbered text and open
a tenant+member-bound expiring session; another member's or
tenant's number is never claimed, ordinary chat is never
eaten. Land/combat dynamic menu actions dispatch through
their native `dispatch_land_action`/`dispatch_combat`.

Multi-tenant/no-silent: role comes from the room (system
owner is a member in someone else's group; department admin
law enforces in-room, e.g. `arena_landconfig` refused for a
plain member), unknown subverbs/missing args answer usage,
department exceptions answer a named `department_error`.

## Tests

`tests/test_wave30_arena_commands.py` — 19 tests, isolated
tmp arena, fake tenants/members only: catalog pinned across
departments/binding/control/WA/parity/runtime literal set,
control registry completeness, alias/preserved/collision
law, parity missing=0, WA cells complete, every one of the
58 primaries answers non-silently (menu kinds carry
WA/TG/menu_actions), `/arena` verb+alias forms, preserved
verbs return None, exactly-once duplicate, tenant isolation,
usage/admin refusals, numbered/tap/native-payload buttons,
session binding, back-button, quest persistence across hubs.

```text
pytest tests/test_wave30_arena_commands.py -q        # 19 passed
pytest wave30 + wave28 arena/integrator/buttons
       + wave27 + wave26 arena -q                    # all passed
pytest wave29 quests/land/combat/justice/markets/world -q
                                                     # all passed
pytest tests/test_command_registry_coverage.py -q    # passed
pytest tests/test_public_menu.py -q                  # 6 failed,
  identical 6 on clean HEAD worktree (pre-existing)
```

## Honest gaps / owed

- Live WA/TG button render+tap proof owed (fake/menu-model
  proof only here), same as waves 26–29.
- Core-command quest event feeding (checkin/work/deposit →
  `record_event`) is not wired here; quest claim/status/
  quickstart paths are live, step progress from core verbs
  is integrator/tick composition.
- Shared-instance seeds for markets/casino come from
  tick_hooks construction; the hub's persisted seed files
  only apply on the standalone fallback path.
- `arena_markets/buy/sell/portfolio` still dispatch the core
  engine markets, not `MarketEngine`; new markets surface is
  forbes/news/kingmakers + casino. Composing one trading
  path is a deliberate follow-up, not a silent swap.
