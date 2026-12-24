# Wave 40 — Arena claim payout binding

Base `b85541fc`. Wave 39 made the living-day claim a
capped, exactly-once payout *spec* and named what was owed:
*economy-ledger payout of claim specs*. This wave binds it.

## The binding

`tick_hooks.EconomyBinding.pay_claim` +
`tick_hooks.claim_and_pay`, wired into the `arena_claim`
command (`commands._claim`); no new command, census
unchanged (61 primaries, 943 commands).

Exactly-once across the two ledgers, by construction:

1. `ClaimLedger.claim` reserves the spec first, persisted
   atomically with `payout_status="pending"` and
   `payout_op_id="arena:claim:<key>"`.
2. The economy award rides that op id — `GroupEconomy`
   dedupes on it and returns the original receipt on retry,
   before any cap re-judgment.
3. Only on a receipt does `ClaimLedger.mark_payout` write
   `paid` (+ balance_after, paid_at).

Crash before the award: replay pays. Crash after the award,
before the mark: replay gets the same receipt, balance
moves once. Earn-cap refusal: `pending`, claim reserved
and retryable with the same op id — never lost, never a
silent mint around the group's own cap. Pseudo members
refuse. An arena without an economy keeps spec-only
behaviour and says `payout_status="unbound"`.

`member_history` now splits paid/pending coins;
`pending_payouts(tenant)` is the retry surface. The reply
names the paid balance (`Paid into your wallet (balance
N)`); a replay says already claimed and paid.

## Tests

`tests/test_wave40_arena_payout.py` — pay exactly once +
redelivery, crash-between-ledgers replay on reopened
ledgers, earn-cap pending then paid on retry, dispatch
end-to-end, unbound honesty. Fake/tmp economies only.

## Owed

Live proof with Stephanie in a real group (probe
`arena-claim-payout` — balance delta == coins, replay
delta 0), festival/chronicle snapshot persistence beyond
deterministic regeneration + claim ledger.
