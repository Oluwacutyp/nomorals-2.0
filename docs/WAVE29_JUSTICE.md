# Wave 29 — Justice & vaults: cyber jail, council, bunker, safe/offshore, support SLA (builder D)

Base: main `b99ad77f` (wave 28). No commit/push. Owned files
only: `nomorals/arena/justice.py`, `nomorals/arena/vaults.py`,
`tests/test_wave29_justice.py`, this doc. No shared files
touched (`arena/__init__.py`, engine, commands, control,
parity all integrator-owned).

> ⚠️ **Integrator trap:** `.gitignore:85` has `vault*`, so
> `nomorals/arena/vaults.py` is **git-ignored** and will not
> show in `git status`. Force-add it (`git add -f
> nomorals/arena/vaults.py`) or amend the ignore rule when
> landing this wave, or the department silently vanishes.

Two standalone departments beside the arena engine. Each owns
a per-tenant state file under the arena data root
(`<data_dir>/<tenant-stem>/justice.json` / `vaults.json`) and
moves money only through the canonical `GroupEconomy` ledger
(fines, bail escrow, SLA credits, vault deposits/fees/wires
are treasury legs with derived `op_id`s). No second money
supply, no network, notifications are intents in the arena
shape (`{member, kind, text, event_key}`) for the shared
notification ledger.

## Authority law (multi-tenant, both departments)

- Roles are tenant-local: `group_owner` / `group_admin` /
  `moderator` / `member` / `stranger` **in this tenant**.
  `system_owner` alone has no standing in a stranger's group;
  bare `"owner"` is refused as ambiguous (arena rule).
  Member identity folds through `canonical_member_key`
  (JID spellings = one person).
- **Council** is a tenant-local roster: group owner/admins
  appoint/remove seated councillors (title, term, max seats,
  all per-tenant config). Council standing is a live seat,
  never a platform-role claim, and never crosses tenants.
  Vaults read the same roster from `justice.json` in the
  shared data root (fail-closed if unreadable), or an
  injected `council_fn(tenant)`.
- Operational acts (sentence, pardon, freeze, lockdown,
  restock) accept **council or group admin/owner** — dual
  authority, neither cages the other. Moderators charge and
  work tickets but do not sentence. Members act on their own
  record/money only; ledgers/statements/tickets are private
  to the owner plus staff/council.

## Justice (`arena/justice.py`, class `Justice`)

- **Cyber jail:** `file_charge` (staff) → `sentence`
  (council/admin; minutes capped by config **and** any active
  sentence-cap decree — council law binds admins; fine
  assessed in the ledger, collected as far as the wallet
  reaches, remainder outstanding via `pay_fine`; virtual
  cells at per-cell capacity; `stack=True` extends a live
  sentence; self-sentencing and sentencing the group owner
  refused). `jail_status` / `is_jailed` /
  `restrictions_for` (integrator enforces the restriction
  list), `ledger` (sentence ledger with per-sentence event
  history), expiry on `advance`.
- **Bail:** `quote_bail` = base + per-minute × remaining,
  repeat-offender multiplier (1 + 0.25/prior, cap 3×), decree
  discount. `post_bail` (self or another member) holds the
  amount in treasury escrow and freezes remaining time;
  `surrender` resumes custody with a fee-kept refund;
  pardon/amnesty/appeal-release refund in full; a lapsed
  bail window forfeits and resumes custody on tick. A refund
  the treasury cannot cover becomes `refund_owed` +
  `claim_refund` — never a vanished claim.
- **Appeal/pardon:** one appeal per sentence inside the
  appeal window, decided (uphold/reduce/release) by council/
  admin **other than the sentencer**. `request_pardon` /
  `pardon` / `deny_pardon`; nobody pardons themselves;
  pardon returns integrator `effects`
  (`clear_jail`/`clear_heat`) for the arena engine.
- **Council decrees:** `propose_decree` / `vote_decree` /
  `repeal_decree` / `decrees`. Kinds: `amnesty` (release +
  fine waiver + bail refund), `fine_waiver`,
  `bail_discount`, `sentence_cap`, `jail_lockdown` (suspends
  bail), `sla_boost`. With a council seated, enactment and
  repeal need a **council majority** — an admin proposing
  does not enact, and an admin vote counts only with a seat.
  With no council seated, a group admin/owner decree enacts
  immediately (bootstrap). Decrees expire on tick.
- **Support tickets:** `open_ticket` runs AI triage —
  deterministic offline classifier (`ai_triage`: category,
  priority, lane, confidence, suggested reply; safety signals
  always escalate to ≥ high) with an injectable brain
  callable (`Justice(triage_fn=...)`, output clamped to the
  ticket vocabulary, labelled deterministic fallback on any
  failure). Near-duplicates of the member's open ticket merge
  instead of forking. `ticket_queue` orders by priority +
  SLA risk + age. `assign_ticket` / `reply_ticket` (owner or
  staff; staff reply = first response) / `resolve_ticket`
  (**auto-notifies the member** with CSAT buttons, inside the
  exactly-once receipt) / `reopen_ticket` (window, SLA clock
  resets) / `escalate_ticket` (staff anytime, owner once
  overdue) / `rate_ticket` (CSAT closes) / `sla_report`.
  `advance` warns at 75% of first-response/resolution SLA,
  breaches exactly once with auto-escalation + member/staff
  notification + SLA credit from the treasury (owed if the
  treasury cannot cover), and auto-closes resolved tickets
  after the reopen window.
- **Config:** `configure` (group owner/admin, schema-validated,
  unknown keys refused): council seats/term, jail caps/bail
  schedule/fees/windows/restrictions, SLA table per priority
  (partial patches merge per priority), reopen window, SLA
  credit, auto-assign.

## Vaults (`arena/vaults.py`, class `Vaults`)

- **Bunker:** airlock state machine
  `outside → airlock_in → inside → airlock_out → outside`
  (`enter_bunker` / `confirm_airlock` / `exit_bunker`; early
  cycling refused with `wait_s`; tick completes cycles).
  Capacity with bunks, `join_waitlist`/`leave_waitlist`,
  timed reservations on promotion, entry fee, shelter expiry
  (cycles out, never traps), supplies depleting per
  occupant-hour with low/empty warnings, `restock_bunker`,
  admin/council `set_lockdown` (blocks entry, honours
  reservations and exits). `bunker_status`/`is_sheltered`
  return protection effects (`offline_shelter`,
  `raid_immune`, `heat_frozen`) for the integrator.
- **Safe:** `safe_deposit` / `safe_withdraw` with tenant
  flat + % fees (`fee_for`, % rounds up), insured-cap
  reporting, `freeze_account`/`unfreeze_account`
  (council/admin; outbound only — deposits always land),
  `statement` (own/staff).
- **Offshore:** tenant-configured jurisdictions (fictional
  defaults — Aurora Isles / Port Meridian / Solace City,
  matching arena passport destinations; admins replace the
  list, nothing is hardcoded to a real country), each with
  surcharge %, settlement delay, yield bps/day.
  `offshore_deposit` / `offshore_withdraw` (fee + surcharge).
- **Wires:** `quote_wire` (fee breakdown, total debit, ETA,
  sufficiency/frozen flags) and `wire` — `amount` is what the
  recipient receives, fee debited on top; `expected_fee` pins
  a quote (`quote_changed` refusal instead of silently
  charging a new schedule). Safe wires settle instantly to
  wallet or safe. Offshore wires book a **pending** wire
  settled by `advance` after the jurisdiction delay (to
  wallet/safe/offshore), cancellable before settlement with
  amount + fee refunded; daily offshore wire cap (0 =
  unlimited). `wires` lists own/staff scope.
- **Reserve accounting:** safe/offshore balances are
  liabilities backed by the treasury (deposit pays
  amount + fee in, books amount; fee is surplus).
  `reserve_report` (staff) shows liabilities by rail +
  pending wires + yield owed vs treasury, surplus/shortfall,
  reserve ratio, insured safe. `reserve_requirement(tenant)`
  is the number the integrator must gate other treasury
  grants on. A drained reserve refuses withdrawals/wires
  with `treasury_shortfall` and **preserves the claim in
  full**. Offshore yield accrues on tick only from genuine
  surplus; the rest is `yield_owed` + `claim_yield`.

## Exactly-once + audit (inherited by both)

Every mutation takes `op_id`: a retry replays the stored
receipt (`duplicate=True`) moving no money, writing no audit
entry, emitting no notification twice. Reusing an `op_id`
for a different operation is `op_id_conflict`, never a silent
replay. Every executed mutation — success or refusal —
appends **exactly one** hash-chained audit entry (written by
the store itself, so no path can double-audit or forget);
`verify_audit` recomputes the chain from genesis and names
the first bad sequence; `audit_log` is council/admin only.
Tick transitions are status/flag-guarded, so a second
`advance` (any `op_id`) re-notifies/re-settles nothing.
Receipts are bounded (2000/tenant, oldest evicted; economy
legs still dedupe by derived `op_id` after eviction); the
audit ledger is append-only and unbounded by design.

## Buttons

Declared menus (`JUSTICE_MENUS`, `VAULT_MENUS`) and contextual
menus (`sentence_menu`, `decree_menu`, `ticket_menu`,
`bunker_menu`, `account_menu`) render from one model as
WhatsApp buttons (≤3) or list, Telegram inline keyboard
(callback `justice:<action>` / `vault:<action>`, 64-byte
budget), numbered text always, bridge-button rows, and a
JSON-safe interactive summary. `parse_menu_reply` resolves
wire payloads, bound `ix:` tails, bare numbers and labels;
ordinary chat returns `None`. `bind_buttons(menu, tenant=,
room=, member=, registry=)` registers the menu with the
wave-28 bound-button registry (tenant/room/member-scoped,
expiring). Contextual action ids encode their target
(`bail:sen-0001`, `rate:tkt-0001:5`, `decree_yes:dec-0001`).

## Integrator call sites (owed, not in owned files)

1. Construct beside the arena engine with the **same**
   `data_dir`/`economy` (vaults find the council roster
   there): `Justice(economy=arena.economy, data_dir=...)`,
   `Vaults(economy=arena.economy, data_dir=...)`; export from
   `arena/__init__.py`.
2. Tick: call `justice.advance(tenant, op_id=...)` and
   `vaults.advance(...)` from the arena tick; deliver
   `notify` intents through the shared notification ledger.
3. Gate arena activities on `justice.restrictions_for(...)`
   and raid/heat on `vaults.is_sheltered(...)`; apply pardon
   `effects` (clear engine heat/jail) on pardon/amnesty.
4. Gate other treasury grants on
   `treasury - vaults.reserve_requirement(tenant)`.
5. Commands/buttons: add primaries (suggested
   `arena_jail`, `arena_bail`, `arena_appeal`,
   `arena_pardon`, `arena_council`, `arena_decree`,
   `arena_ticket`, `arena_bunker`, `arena_safe`,
   `arena_offshore`, `arena_wire`) + control/WA/parity
   catalog rows, dispatching menu action ids to the methods
   above with the message id as `op_id`; bind menus at send
   via `bind_buttons`.
6. Optionally pass Devon-brain triage as `triage_fn`.

## Honest gaps

- No live proof: WA/TG button render/tap, notification-ledger
  delivery, and tick firing are fake-transport/unit proof
  only, like waves 26–28.
- Engine wiring is integrator-owed (above): restrictions,
  shelter effects and pardon heat-clearing are returned, not
  yet enforced inside `engine.py`; dirty/clean subset is
  arena state, so vault/bail legs move wallet sparks without
  dirty-money distinction until the integrator composes them.
- `vaults.py` is git-ignored by the `vault*` rule — see the
  warning at the top. This is the one landing blocker.
- Brain triage is an injectable seam; the shipped classifier
  is deterministic and offline by design.

## Tests

`tests/test_wave29_justice.py` — 33 tests (authority incl.
system-owner/bare-owner/cross-tenant council, council
appoint/remove/term/config validation, sentence/fine/ledger/
cells/stack, bail quote/surrender/forfeit/repeat multiplier,
pardon/refund-shortfall claim, appeal separation, decree
majority/rejection/repeal/bootstrap cap+lockdown+amnesty,
exactly-once receipts + op conflict + audit hash chain +
tamper detection, AI triage + brain injection/fallback,
ticket lifecycle/duplicate/queue/SLA warn-breach-credit-
autoclose, buttons all surfaces + bound registry, bunker
airlock/capacity/waitlist/lockdown/supplies/expiry, safe/
offshore fees, wire settle/cancel/cap/quote pinning, reserve
shortfall claim preservation, yield surplus/owed):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_justice.py -q
# 33 passed
# + wave26/27/28 arena regression: 113 passed total
```
