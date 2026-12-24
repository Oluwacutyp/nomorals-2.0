# Wave 33 — LagosLife + DesignUX command/boot wiring (builder C)

Base: main `1ec9855d` (wave 32). No push. Census/shared counts
are the integrator's (see "Integrator re-pins" below). Fake
surfaces only: no network, no credentials, design compose rides
a fake sender that records and sends nothing.

## Gap found

Wave 32 shipped both departments standalone with declared
intents and named integrator seams: Lagos Life's 13
`LAGOS_LIFE_INTENTS` were in no catalog/control/parity/WA/runtime
surface, `advance()` was called by no tick, `snapshot()` was
persisted nowhere; DesignUX's five `design.*` actions +
`.design` parser were unreachable and `compose()` fed no sender.

## Wired: 13 Lagos Life + 6 Design primaries

- **Lagos Life (13):** `arena_life`, `arena_life_needs/career/
  study/gigs/market/home/business/transport/bank/missions/gems/
  politics` — imported from `LAGOS_LIFE_INTENTS` into
  `departments.LIFE_INTENTS`/`life_catalog_entries()`
  (`all_catalog_entries()` = core 43 + department 58 + life 13).
  The wave-29 `DEPARTMENT_KINDS` 58 stay their own pinned tuple.
  `/arena life|needs|lagoslife|gemhunt|…` aliases resolve in the
  arena namespace only (bare `/life`, `/market` are not stolen);
  `/arena life needs eat` routes the sub-verb to its primary.
  Preserved PvP/content `/arena` verbs untouched.
- **Design (6):** `design` + `design_identity/card/audit/
  benchmark/preview`, derived from `designux.DECLARED_ACTIONS`
  in new `social/chat/design_wiring.py`
  (`DESIGN_INTENTS`/`design_catalog_entries()`). `/design
  <verb> …` routes through the department's own `parse_command`,
  so `.design` and `/design` never drift; unknown
  verbs/seasons/platforms answer usage in words.

Both families are in `control` (`ARENA_LIFE_COMMANDS`,
`DESIGN_COMMANDS`, `CONTROL_COMMANDS`, `COMMAND_DETAILS`,
`LIST_GROUPS`, `LIST_ONELINERS`, `PUBLIC_COMMANDS` public-first,
`NON_STACKABLE_COMMANDS`), `parity` (`ARENA_LIFE_KINDS`,
`DESIGN_KINDS`/`DESIGN_MENU_KINDS`, `design`/`design_menu` tags
with degraded-with-remedy cells on button-less/WhatsApp
surfaces, matrix missing = 0), `wa_routes`
(`ARENA_WA_LIFE_COMMANDS`, `DESIGN_WA_COMMANDS`,
`arena_wa_life_cells()`, `design_wa_cells()`,
`design_wa_route()`), `arena.binding` (`LIFE_KINDS`,
`DESIGN_KINDS`, verb classification, dispatch), and the runtime
literal dispatch set + menu hook (`life:`/`design:` prefixes,
design action ids/labels). Arena total is now 114 primaries.

## Dispatch, buttons, exactly-once

- Life dispatch goes through `DepartmentHub.dispatch` →
  `LagosLife.dispatch(tenant, member, intent, args, now=,
  op_id=message-id)` with the tenant's own arena config applied
  first (preset/regions/timezone/theme + `lagos_life` policy —
  new `DEFAULT_CONFIG["lagos_life"]` key, validated in
  `validate_patch`, key set pinned against
  `DEFAULT_LIFE_POLICY`). Hub exactly-once receipts + Lagos
  op receipts: a redelivered message stands down empty.
- Every life reply opens the life menu (the department's own 10
  action ids; study/politics ride their primaries, WA list cap
  is 10) as WA buttons/list + TG keyboard + numbered text in a
  tenant+member-bound expiring hub session. Numbers, labels,
  `arena:life_*` taps and `life:life_*` payloads dispatch the
  same leaf; another member's number is never claimed.
- Life verbs feed quests like other departments: explore on
  visit, `work_shift` on `arena_life_career work`, `deposit`
  (real amount) on `arena_life_bank deposit`.
- Design dispatch (`DesignWiring`) is tenant/member/platform/
  message-id exactly-once with its own bound menu session
  (6 actions, WA/TG/numbered). `binding.handle_arena_menu_text`
  treats the design session as a third claimant beside core/hub
  sessions — most recently opened menu wins the bare number —
  and routes `design:<action>` / `arena:design_*` taps to it.

## Arena tick advance() + snapshot persist seam

- `tick_hooks.build_departments` now constructs `LagosLife`
  (one shared instance for hub + tick, `binding_report` gains
  `life_bound`/`life_snapshot_seam`) and restores its snapshot.
- Snapshot seam: `life_snapshot_path` / `load_life_snapshot` /
  `save_life_snapshot` — `_departments/lagos_life.json` beside
  arena state, atomic tmp+replace, written after every life
  dispatch (hub `persist_life`) and every life tick advance.
  A corrupt snapshot is moved aside timestamped and named on
  `life.snapshot_recovery`, never silently overwritten.
- `run_department_ticks` gains a `life` hook:
  `LagosLife.advance(tenant, now=, op_id="<base_op>:life")`
  with tenant config applied, settled days reported as a
  `life_settled` event, snapshot persisted after. Only tenants
  that ever entered the life world advance (`has_tenant`) — the
  tick mints no life state/world float for unused rooms.
  Day-bucketed + receipt-idempotent: duplicate firings settle
  nothing twice. Boot needs no new registration: the existing
  arena tick jobs drive it.

## Design compose into senders (fake)

`design_wiring.compose_into_sender(department, sender, tenant,
card, …)` runs `DesignUXDepartment.compose()` and hands the
sender one envelope carrying every fidelity (platform text +
chunks, plain + accessible twins, toned buttons, card
text/HTML/SVG, alt text, fake media hooks, audit, gaps,
identity, benchmark). `FakeDesignSender.send(envelope, op_id=)`
records it, dedupes on `op_id`, and sends nothing —
`design_card`/`design_preview` replies name the fake receipt
(`recorded-not-sent; live send owed`). A live sender binds the
same shape only after live proof.

## Tests

`tests/test_wave33_wiring.py` — 20 tests, isolated tmp arena +
fresh fake design wiring: catalog pinned across
departments/binding/control/parity/WA/runtime for both
families, control registry completeness, alias/collision law,
parity missing=0 + WA cells complete, every life/design primary
answers with WA/TG/menu_actions, `/arena` namespace forms,
exactly-once + tenant isolation, menu number/tap/payload +
session binding + design/life recency, snapshot persist/
restore + corrupt-aside, tick advance exactly-once + unused
tenant skip, `lagos_life` config validation, design verb forms/
usage, compose→fake-sender envelope + dedupe, preview gaps.

```text
pytest tests/test_wave33_wiring.py -q          # 20 passed
pytest tests/test_wave32_lagos_life.py tests/test_wave32_designux.py
       tests/test_wave30_tick_hooks.py
       tests/test_command_registry_coverage.py -q   # passed
pytest tests/test_wave30_arena_commands.py
       tests/test_wave31_quest_feeding.py -q
  # 2 failed, both shared-count pins (below); rest passed
pytest tests/test_wave28_arena.py tests/test_public_menu.py -q
  # test_public_menu 6 failed — same 6 documented pre-existing
  # on clean HEAD in WAVE30_ARENA_COMMANDS.md
pytest tests/test_layering.py -k layer -q      # passed
```

## Integrator re-pins (shared counts, not done here)

- `tests/test_wave30_arena_commands.py`: arena totals
  101 → 114 (`ALL_ARENA_KINDS`, `ARENA_ALL_COMMANDS`,
  `ARENA_WA_ALL_COMMANDS`, parity `ARENA_ALL_KINDS`, WA cells
  `101 * routes` → `114 * routes`).
- Command census totals move by +19 kinds (13 life + 6 design)
  wherever README/ARCHITECTURE/ROADMAP/suite docs pin them;
  parity matrix at time of writing: 925 commands × 13 surfaces,
  missing 0 (other wave-33 builders move this further).

## Honest gaps / owed

- Live WA/TG button render+tap proof owed (fake/menu-model
  proof only), same as waves 26–32; design live send owed —
  the fake sender is the wired default until Stephanie proves a
  real route.
- Lagos Life money is still its conserved internal accounts
  (the provable mirror); binding transfers to the canonical
  group-economy ledger (tick_hooks pattern) remains a deliberate
  follow-up, not a silent swap — no second mint is claimed
  canonical.
- Design identity season defaults to temperate/north when no
  season arg is given; tenant climate/hemisphere from arena
  config is not yet threaded into `DesignWiring`.
- Full-suite and live proof remain the integrator's campaign;
  not claimed here.
