# Wave 47 — Arena Saga Routing (builder A)

Wave 46 built the saga and named the seam: route `arena_saga*`
to `dispatch_saga`, surface its `notify` exactly once. Wave 47
builds the complete saga-owned routing surface behind that seam
— command, control, parity, buttons, tick — without touching
the shared registries (control / wa_routes / binding / commands
/ runtime stay the integrator's, per ownership).

## What shipped

- `nomorals/arena/wave47_saga_routing.py` — the routing
  department.
- `nomorals/arena/wave46_saga.py` — two surgical additions:
  `choose_stance(..., expected_chapter=)` (atomic stale-tap
  guard, threaded through `dispatch_saga`) and the
  `menu_sessions` key declared in `ensure_saga_slice`.
- `tests/test_wave47_arena.py` — 17 tests, tmp dirs + fake
  ledger/transport/credit legs only.
- No shared-registry edits, no push (builder slice).

## The routing surface

- **Command.** `catalog_entries()` — the 5 primaries
  (`arena_saga`, `arena_saga_choose`, `arena_saga_rep`,
  `arena_saga_npc`, `arena_saga_history`) in the
  `commands.catalog_entries` shape plus control/help/parity
  fields. `parse_saga_text` / `resolve_saga_command` /
  `classify_saga_verb` resolve `/arena_saga_choose 1`,
  `/arena saga choose 1`, `/arena saga_choose 1`,
  `/arena_saga_choose@Bot 1`, quoted NPC names; preserved
  PvP/content verbs and core verbs return `None`.
  `dispatch_saga_command` returns the `commands.dispatch`
  shape `{ok, command, verb, result, reply, notify}` with
  button renders flattened into `result`
  (`whatsapp`/`telegram`/`numbered`/`actions`, where
  `binding._menu_render` already looks) and the numbered
  fallback inside `reply`.
- **Control.** `control_entries()` — primaries, control arity
  `(0, None)` (dispatch owns usage, the arena law) beside the
  precise arity, help `what/usage/example/related`, list-group
  and short-title rows, ready for the control catalog tables.
  No admin gate: public-first, any member, group owners are
  principals in their own rooms.
- **Parity.** `saga_parity_cells()` — 5 kinds × 6 surfaces in
  the `wa_routes` cell shape. Buttons are `degraded`
  (code-rendered, live tap not probed — no live-proof claims),
  Cloud/official `platform-limited` with remedies, numbered
  text `works` everywhere. `saga_wa_route()` mirrors
  `arena_wa_route` (whatsmeow first, buttons/list + numbered).
- **Buttons.** Every saga reply (read verbs too) carries the
  one menu model rendered for WhatsApp, Telegram (64-byte
  callback budget) and numbered text. Opening it records a
  tenant+member session in `state["saga"]["menu_sessions"]`
  (1800s TTL, capped, expired pruned) bound to the
  saga/chapter it was minted for; if the chapter moved between
  render and record, no session is recorded.
  `handle_saga_menu_text` resolves `arena:saga_choose_1`,
  bound `ix:<token>:saga_choose_1`, bare numbers and exact
  labels against that session; `None` = not ours (ordinary
  chat and other systems' picks are never eaten).
  `saga_menu_session()` peeks `opened_at` for the binding's
  core/hub/saga recency arbitration. `arena:home` returns a
  delegate marker for the core menu and clears the session.
- **Stale taps never land.** A stance tap with no live session
  is answered with the current chapter (`stale_menu`) and
  chooses nothing. A tap whose chapter has resolved is
  refused `stale_chapter` inside the same state transition
  that advances the saga (`expected_chapter`), so tick/command
  races cannot slip it into the new chapter.
- **Tick.** `saga_tick_hook(arena, tenant, base_op=, now=,
  credit=)` — receipt-idempotent under `<base_op>:saga`, the
  identical op the wave-46 department hook already uses, so
  both firing (or an integrator swap) advances/mints/notifies
  nothing twice; a duplicate returns empty events/notify.
  Pending payouts settle through the injected/canonical
  credit leg.
- **Exactly-once.** Message ids scope to op ids the binding
  way (tenant|member|command|message-id hash; no message id =
  no dedupe). Receipt replay → `duplicate=True`, empty reply,
  no notify. A fresh re-choose is a *state* duplicate
  (`result["state_duplicate"]`) and still answers "you
  already stood here" — never conflated, never re-paid.
  Read-leaf taps write a marker receipt so redelivery is
  suppressed. Notify intents are tenant-stamped and deduped
  by event key (deterministic key synthesized if missing);
  `handle_saga_command` / `handle_saga_menu_reply` are
  `binding`-shaped ctx adapters that deliver through the
  shared ledger when ledger+transport are supplied, else
  return `notify_pending` labelled, never faked sent. Money
  never moves here: wave 46's deterministic ledger ops stand.
- **Tenant isolation** is structural: sessions/receipts/
  reputation in the tenant's own slice, tenant-scoped op ids
  (same message id in two rooms is two commands), a session
  minted in one room claims nothing in another.

`saga_integrator_bundle()` returns everything to wire in one
object; `audit_saga_routing()` checks kinds/verbs against the
live core catalog, department/life primaries and preserved
verbs.

## Integrator seams (shared registries — not in this slice)

1. `arena/binding.py`: add `SAGA_KINDS` to `ALL_ARENA_KINDS`
   (+ `SAGA_MENU_KINDS` to `ARENA_MENU_KINDS`), `SAGA_VERBS`
   into `classify_arena_verb`, route saga kinds to
   `handle_saga_command` and menu text to
   `handle_saga_menu_reply` (recency-arbitrated via
   `saga_menu_session`), delegate `arena_home` back to core.
   Optionally add `saga_home_action()` to the home menu.
2. `social/chat/control.py`: add the 5 primaries to
   `ARENA_COMMANDS`, arity rows, help entries, list group and
   short titles from `control_entries()`. Bare `/saga` /
   `/renown` aliases only if the catalog collision check
   passes (declared, not registered here).
3. `social/chat/wa_routes.py`: add the 5 kinds to
   `ARENA_WA_COMMANDS` + `ARENA_WA_MENU_COMMANDS` (then
   `arena_wa_route` serves them; `saga_wa_route` is the
   stand-in until then) and fold `saga_parity_cells()` into
   the parity export.
4. `agents/partner/runtime.py`: add the 5 primaries beside
   the wave-38 festival primaries.
5. Tick: nothing required — the wave-46 department hook
   already advances the saga; `saga_tick_hook` is the
   same-op swap/standalone form.

## Proof

- `python -m pytest tests/test_wave47_arena.py
  tests/test_wave46_arena.py -q` (isolated venv
  `~/workspace/nomorals-sandbox/venv`) → **32 passed**
  (17 wave-47 + 15 wave-46): catalog/control/parity shapes,
  no collisions with live registries, parse forms, dispatch
  shape + buttons + session, choose exactly-once vs state
  duplicate, usage/bad-member/unknown, read-verb buttons,
  tap/number/label/ix routing + redelivery suppression,
  ordinary chat never eaten, stale-menu and stale-chapter
  taps choose nothing, home delegate, ctx adapters + fake
  ledger/transport notify exactly once, tick same-op replay
  vs the department hook, pending-payout settle via fake
  credit leg, tenant isolation.
- Regression: `tests/test_wave30_tick_hooks.py` +
  `tests/test_wave27_arena.py` → all passed;
  `tests/test_wave28_arena.py` + `tests/test_wave28_buttons.py`
  → all passed.
- Pre-existing failure, not this slice:
  `tests/test_wave30_arena_commands.py` catalog pinning
  (2 tests) expects 114 WA kinds; the live registry has 132
  (114 + 13 life + 5 design-era drift) — stale pin, untouched
  by saga routing.
- Not claimed: live proof with Stephanie (buttons/taps on
  WA/TG), shared-registry wiring above, full-suite green.
