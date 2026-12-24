# Wave 28 — Arena: boot-path binding, 43 primaries routed (builder A)

Base: main `56aef927` (wave 27). No commit/push. Fake
scheduler/transport/ledger only in tests; isolated venv,
`env -i`. Owned files only: `nomorals/arena/`,
`nomorals/social/chat/control.py`, `wa_routes.py`, `parity.py`,
scheduler dispatch (`nomorals/tools/autonomy.py`), tests, this
doc. Partner-runtime boot (B), smarthome (C), suite queue (D),
ladder (E) untouched.

Wave 27 left two integrator bindings. Both are now built;
what remains is two call sites in the partner runtime (B),
spelled out at the end.

## 1. Tick tool bound (`arena/binding.py` + scheduler dispatch)

- `__arena_tick__` registered in `tools/autonomy.py` beside
  `__economy_claim_tick__` (SOCIAL_POST, `dict_ok`, closure
  over context): args `action=tick|backstop`, `tenant=`
  (per-tenant daily job). Body: `binding.run_arena_tick_tool`.
- **Known tenants**: `Arena.known_tenants()` enumerates the
  arena state directory. Root fix in `engine.py`: state files
  now stamp their tenant inside the record (a tick must never
  guess a tenant back out of a filename); pre-stamp files fall
  back to the reversible stem decode, round-trip verified;
  corrupt/misfiled files are reported in `tenants_skipped`,
  never ticked as a guessed tenant, never blocking the rest.
- **Fairness persistence**: `run_tick_batch` fairness state
  persists to `_tick_fairness.json` beside arena state
  (atomic replace, cross-process flock) — the
  `ceil(N/budget)` starvation bound survives restarts.
  Budget default 128 tenants/firing, `NM_ARENA_TICK_BUDGET`
  (0 = all). One tenant's failure is reported, never blocks.
- **Notify ledger**: batch intents deliver through the shared
  notification ledger. Root fix in `engine.py`:
  `deliver_notifications` claims are now **tenant-scoped**
  (event keys/member ids are only unique inside a tenant; an
  unscoped claim let one room's delivery suppress another's).
  Group intents go to the tenant room; member intents go to
  that member's DM on the tenant's platform (WA digits/LID,
  TG numeric) — never leaked into the room, never guessed:
  an underivable destination is a named ledger failure
  (failover/retry stays possible). No gateway/ledger resolved
  = intents returned `notify_pending`, labelled, not faked.
  Gateway sends are system-notification stamped, composing
  with the gateway's own outbound guard.
- **Boot**: `ensure_arena_tick_jobs_at_boot(context|scheduler)`
  dry-run validates then idempotent-ensures heartbeat +
  backstop (owner disable/edits/history survive). The tick
  tool also self-heals registration when a scheduler is
  resolvable, so a firing installs the backstop even if boot
  wiring lags. Tool never throws; failures are named fields.

## 2. The 43 primaries routed (control / WA / parity / dispatch)

- **Control catalog**: all 43 `arena_*` primaries literal in
  `CONTROL_COMMANDS` (arity 0..n; dispatch owns
  usage/implicit ids), `PUBLIC_COMMANDS` (public-first;
  engine enforces phase/role in-room — `arena_config` is
  group-admin there, never a blanket owner gate),
  `COMMAND_DETAILS`, `LIST_ONELINERS`, one new `LIST_GROUPS`
  section, `NON_STACKABLE_COMMANDS` (stateful money/menu
  moves, one per message). `ARENA_COMMANDS` tuple is the
  registry truth, pinned against the arena catalog by tests.
  Root fix: wave 26's duplicate `"arena"` keys in
  CONTROL/DETAILS/ONELINERS (silent last-wins shadowing)
  merged into one page naming content + PvP + living verbs.
  Root fix: plain-dialect menu render ate paired underscores
  (`/arena_home` → `/arenahome`, a command that does not
  parse); `menu_home_text` shields command-name underscores
  behind a sentinel for the render, restored byte-exact.
- **Dispatch**: `binding.handle_arena_command(kind, tail, ctx)`
  accepts the 43 primaries and `/arena <living-verb>`
  (`menu`/`clock` included), dispatching
  `commands.dispatch(arena, tenant, member, command, args,
  role=ctx.role, op_id=<scoped message id>)`.
  `ArenaCommandContext` derives tenant (room, or sender DM
  workspace), member (sender id), role **in that tenant**
  (group owner/admin/moderator/member; system-owner identity
  alone is not a tenant role — tenant sovereignty; DM sender
  owns their tenant).
- **Preserved verbs**: `challenge|raid|accept` (PvP) and the
  content verbs (`status|run|topics|stream|export|approve|
  deny|promote|ship|apply|reject|scores|sample|schedule|
  topic|builds|stats|interval`), bare `/arena`, and unknown
  verbs (content topic run) all return `None` — the existing
  handler runs untouched. No living verb collides with a
  preserved one (asserted at import).
- **Exactly once**: platform message id → scoped op_id.
  Redelivery/cross-surface copy replays the engine receipt:
  `duplicate=True`, **empty reply**, no notify — the first
  surface already answered. No message id = no op_id (never
  false-dedupe a legit repeat). Notify intents deliver
  through the ledger as in §1; every intent is accounted
  (`notify_delivered` / `notify_pending`).
- **Menu replies**: `handle_arena_menu_text(text, ctx)` —
  button payload (`arena:checkin`), bare number, or label,
  claimed only when the member has a live menu session and
  the text resolves against it (`Arena.menu_session` peek,
  never consumes); ordinary chat and other systems' picks
  return `None`. Leaf actions dispatch for real; menu renders
  carry the platform spec (WA buttons/list + route pick, TG
  keyboard) with numbered text always in `reply`.
- **WA routes**: `wa_routes.ARENA_WA_COMMANDS` (43, pinned),
  `arena_wa_route(command, chat_kind)` ranks routes (menu
  kinds by the `lists_buttons` matrix — partial on both
  bridges, numbered body always; text kinds by programmable
  route serving the chat kind; cloud DM-only/unprovisioned
  and official client rejected with reasons), and
  `arena_wa_cells()` exports 43×4 parity-shaped cells.
- **Parity**: arena kinds tagged (`arena`/`arena_menu`) from
  the control registry; menu kinds degraded-with-numbered-
  remedy on button-less surfaces and WA group/DM (partial
  interactive rendering), degraded on voice, platform-limited
  on SMS/status by the existing laws; required cells pin
  `arena_checkin` telegram-public, `arena_home`
  whatsapp-self/group, `arena_wallet` whatsapp-group. Matrix:
  848×13, missing 0, gate passes (census test updated).

## Integrator call sites (LANDED, wave-28 integrator)

1. Boot, beside the other `ensure_*_jobs` calls:

   ```python
   from ...arena.binding import ensure_arena_tick_jobs_at_boot
   ensure_arena_tick_jobs_at_boot(self._scheduler)
   ```

2. Dispatch in `_handle_control_inner`, **before** the
   existing `kind == "arena"` content branch (which then only
   sees preserved/bare/unknown verbs), plus menu-text routing
   where bare-number/button replies are claimed. Build
   `ArenaCommandContext` from the inbound message
   (platform/chat_key/chat_kind/sender_id/is_group_admin/
   message_id), pass `context=self.context` (ledger + gateway
   resolve from it), return `result.reply` when the result is
   not `None`; when `result.duplicate`, send nothing. For
   menu renders, `result.menu` is the WA/TG spec and
   `result.reply` the numbered fallback. Note the registry-
   coverage extractor only sees literal kind sets: use a
   literal `if kind in {"arena_home", …}:` set (or D teaches
   it `ARENA_KINDS`/`WAVE26_KINDS`) — that test currently
   reports the 43 + wave-26's 19 as unhandled until this
   branch lands.

## Honest gaps

- LANDED: boot ensure beside economy-claim, literal 43-kind
  dispatch set (+ `kind == "arena"` living verbs, preserved
  verbs fall through) before the content-arena branch, wave-26
  19 likewise literal, menu-text/`ix:` tap hook in
  `_process_inner`, bound buttons at send. Registry coverage
  green; see `tests/test_wave28_integrator.py`.
- Live proof owed: real WA/TG menu render + tap, gateway
  notify delivery to a real group/DM, scheduler firing the
  heartbeat on the live stack. Fake-transport proof only here.
- Pre-existing suite reds observed, not ours: public-menu
  keyboard shape/owner-only lists (games census + `/arena`
  public since wave 26), bare-`/start` pack line. D's queue.
- Brain generators (event/living) still not passed into tick;
  seeded generation runs, hooks exist on `run_arena_tick_tool`.

## Tests

`tests/test_wave28_arena.py` — 21 tests (43-everywhere pin,
duplicate-key merge, preserved verbs, parity cells + gate,
WA routes/cells, primary + verb dispatch, clock/menu,
reply exactly-once, tenant isolation + roles, menu leaf +
non-menu, notify exactly-once/pending/destinations/tenant-
scoped claims, known tenants stamp+legacy+corrupt, tick
fairness persistence + exactly-once + rotation, single-
tenant backstop, boot ensure idempotent, tick self-heal,
scheduler tool registered):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave28_arena.py tests/test_wave27_arena.py \
            tests/test_wave26_arena.py -q
# 80 passed
```

Also run: wave18 parity, wave25 WA routes/platform parity,
wave26 commands (pass); scheduler registrars + economy claim
+ wave19/20 parity (pass after census update);
`test_public_menu` text-listing fixed, other failures
pre-existing (above); registry-coverage dispatch-total
green after integrator branch.
