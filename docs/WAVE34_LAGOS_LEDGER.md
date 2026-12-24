# Wave 34 — Lagos Life canonical-ledger binding (builder B)

Base main `8931a8bd` (wave 33). No push. Arena/Lagos files only:
`nomorals/arena/lagos_life.py`, `nomorals/arena/tick_hooks.py`,
`nomorals/arena/departments.py`, `tests/test_wave34_lagos_ledger.py`,
one wave-33 snapshot assertion updated to bound semantics, this doc.
Isolated fakes only: `GroupEconomy`/`Arena` in tmp dirs, injected
clocks, no network/credentials/live transport.

## Gap found

Wave 32 shipped Lagos Life with a conserved *internal* purse
(`accounts`/`minted` in tenant state, 24M world float); wave 33
wired commands/tick/snapshot but left the purse standalone — Lagos
cash was a second money supply beside the arena `GroupEconomy`
canonical ledger, invisible to wallet/bank/treasury surfaces.

## Binding

Bound to the arena's `GroupEconomy` — the only production
construction (`tick_hooks._build_life`, department-hub standalone
path; an unbound hub override is bound before use) — Lagos Life
keeps **no standalone purse**: tenant state/snapshot carries no
`accounts`/`minted` balances.

Account mapping (`lagos_canonical_account`):

| Lagos logical account | Canonical ledger member |
|---|---|
| `member:<m>:cash` | `<m>` (the wallet itself) |
| `member:<m>:savings` | `bank:<m>` (the bank vault) |
| `treasury`, `central_bank`, `employer`, `market_float`, `npc_customers`, `landlord`, `university` | `lagos:<name>` |
| `business:<id>`, `transport:<id>`, `escrow:<id>` tills/escrows | `lagos:business:<id>` etc. |

Arena earnings are Lagos cash and Lagos wages are arena sparks —
one purse. Citizens are verified in the canonical economy on
join; pseudo keys (`lagos:`/`bank:`/`jackpot:`/`system`) can never
alias a system account or collect a grant.

## Exactly-once + conserved

- Every Lagos movement is a **paired debit/credit** in the
  canonical ledger (`kind="lagos"`, reason `lagos: …`), so a Lagos
  operation never changes the group's total supply.
- Legs are **staged** during the operation against a ledger
  balance view and committed only on success: refusals commit
  nothing, state rollback and ledger never disagree. Commit
  preflights fresh balances + the bank-vault blacklist, so an
  explicit deposit into a blacklisted vault refuses by name
  (`bank_blacklisted`) with nothing moved; tick savings interest
  to a blacklisted vault lands in the wallet instead of refusing
  the whole settlement.
- Leg op ids are deterministic: caller `op_id`-derived for member
  operations, **settled-day-derived** for tick settlement (a retry
  under a new tick slot, or after a lost snapshot, re-derives the
  same ids), and fixed ids for seed/migration/starting-grant. A
  leg already in the ledger is never re-applied, so a crash
  between ledger commit and snapshot persist replays safely —
  money moves exactly once even when the receipt was lost
  (till-collect heals its result/state from the applied legs).
- A mid-commit failure returns `ledger_commit_failed`,
  `retryable=True`, and stores **no receipt**: the same `op_id`
  retry finishes exactly the remaining legs.
- Bound money movement without an `op_id` is refused
  (`op_id_required`, tick_hooks discipline); the department hub
  synthesizes a unique id for surfaces with no message id, so
  legitimate commands are never false-deduped or refused.
- System payments on the tick are capped at what the paying
  account holds (interest, business/transport revenue, wages):
  a drained float caps revenue, never refuses the day or mints.
- `conservation(tenant)` proves it from the canonical ledger:
  seed/migration issued exactly the recorded total, every Lagos
  transfer op paired net-zero, no negative `lagos:*` account, no
  purse in state. `binding_report()` gains `life_economy_shared`
  and `life_no_standalone_purse`.

## Seed + legacy migration

- The world float seeds **exactly once per tenant**, lazily on the
  first citizen (an unused room mints nothing), across the
  `lagos:*` system accounts under deterministic seed op ids.
  Tenant policy `lagos_life.world_float` sizes it — bound groups
  should set it to group scale; the 24M default preserves the
  standalone economics and is journaled issuance, not hidden mint.
- A pre-binding snapshot's purse migrates account-by-account into
  the ledger on restore/bind (cash → wallets, savings → vaults,
  tills/escrows/system → `lagos:*`), exactly once under migration
  op ids, then the purse is dropped. Restoring the same legacy
  snapshot again mints nothing twice. A negative legacy account
  is named in `money.migration_shortfall`, never invented.

Unbound construction keeps the internal conserved mirror purely so
the department stands alone in tests (quests/careers precedent);
no arena surface constructs it unbound.

## Proof

`tests/test_wave34_lagos_ledger.py` — 16 tests: cash=wallet /
savings=vault / no purse in snapshot, seed exactly once across
instances, grant not re-paid after lost snapshot, tenant
isolation, duplicate/conflict/`op_id_required`, refusal commits
no legs, crash replay after lost receipt, mid-commit failure
retry finishing legs, day-keyed tick exactly-once (new slot +
lost snapshot), rich-sequence conservation (career/gig/escrow/
market/home/business/ride/bond/tick, supply == float), bank
blacklist deposit refusal + interest-to-cash, legacy migration
exactly once, arena `binding_report` proof, hub no-message-id
service + id dedupe, collect crash-replay healing, unbound
mirror standalone.

Also green: `test_wave32_lagos_life` (17), `test_wave33_wiring`
(20, snapshot assertion updated to bound semantics).
Wave30/31 + economy-claim-tick batch: 76 tests, 1 pre-existing
environment error (`test_wave30_tick_hooks` imports pytest, absent
in this VM). Full-suite and live proof remain the integrator's
campaign; not claimed here.
