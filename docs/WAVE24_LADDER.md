# Wave 24 — Capability ladder: adversarial group economy + moderation

Builder C. Base main `1e28ce7b`. One new vertical mission (15 total),
benchmarked against the best existing systems in the domain and
surpassing them *together*, end-to-end, through real product code.
No real traffic, credentials, or network anywhere; simulated
surfaces are only the identity spellings / tenant keys fed to the
real department APIs.

## Mission: `adversarial_group_economy_moderation`

Benchmark class: UnbelievaBoat/MEE6-class group-economy bots and
Rose/SangMata/Combot-class moderation/identity-history bots. Each
does parts of this well in isolation; none survives all of it at
once under adversarial multi-tenant load. That combination is the
mission (be first where there is no precedent for the whole).

Seeded variant (`variants.economy_moderation_variant`, held-out =
seed + `HELDOUT_OFFSET`): one human under five surface spellings
(bare / `+phone` / `@s.whatsapp.net` / `@c.us` / device JID) plus a
same-digits `@lid` that must **not** fuse; two tenant keys a lossy
sanitizer collides into one ledger (`telegram:-100…` vs
`telegram_-100…`); duplicate award/tip/taxed deliveries; an
8-thread concurrent duplicate-tip storm; concurrent mining claims
one per spelling; an `op_id` reused for a *different* operation
(false receipt vs honest second execution, then its retry dedupes);
earn cap and mining cooldown/decay probed across spellings;
unverified faucet attempt; insufficient-balance tip; bonus
reversal, reversal-again, and reversal-of-reversal; prize redeem
by empty / ambiguous-prefix / unfunded / cross-tenant id, then
exact, then repeat; a username change whose history must be
tenant-scoped (SangMata's global ledger leaks it to strangers)
with the phone never rendered; a banned spammer who leaves the
present roster but stays in the audit record.

- **v1** (`v1:competent-economy-bot-raw-id-keys-global-history`):
  the benchmark class as it ships — balance-checked tips, per-group
  balances, mining cooldown, earn cap, funded-prize check, bans —
  but raw-id identity, lossy group sanitizer, no `op_id` receipts,
  flat mining rate, prefix prize redeem, global identity history.
  Not sabotage: it passes the moderation criterion outright.
- **v2** drives the real departments, no reimplemented toy logic:
  `GroupEconomy` + `PrizePool`
  (`nomorals/community/group_economy.py`: `verify_member`,
  `set_limit`, `award`, `mining_claim`, `transfer`,
  `transfer_taxed`, `reverse`, `balance`/`statement`/`verify`,
  `treasury_balance`, `create_prize`/`redeem`,
  `canonical_member_key` at the door) and `MemberRegistry`
  (`nomorals/community/member_registry.py`: `register_member`,
  `observe_activity`, `observe_leave(banned=True)`,
  `identity_history`, `members`). State lives in the mission tmp
  workdir (`economy/`, `registry.db`).
- **Independent verifier** (`verifiers.verify_economy_moderation`)
  recomputes expected balances and ledger-leg count (17 in tenant
  A, 1 in tenant B) from variant arithmetic — mining 10 then
  decayed 8, taxed net/fee split, bonus reversed exactly once —
  and treats the producer log as evidence, not truth. Criteria
  weights sum to 1: identity/no-false-merge 0.20, exactly-once
  under duplicates+concurrency 0.20, tenant isolation 0.20,
  caps/faucet/mining-decay 0.15, atomic taxed/reversal 0.10,
  prize funding/exact redeem 0.10, moderation/history truth 0.05.
- **Failure learning**: v1 failure categories are recorded, the
  strategy change names the root causes, and the same variant
  plus a fresh held-out variant both re-prove (learning delta
  asserted > 0.4 in tests).
- **Daily run**: included by construction — `run_ladder` (and
  therefore the daily tick) defaults to all `MISSIONS`.

## Scores (local slice, simulated surfaces)

| seed | v1 | v2 same variant | v2 held-out |
|---|---|---|---|
| 17 | 0.4538 | 1.0 | 1.0 |
| 4242 | 0.4871 | 1.0 | 1.0 |

v1 failure categories (both seeds): identity spelling
fragmentation / LID false-merge class, duplicate-or-concurrent
double-pay, cross-tenant ledger/prize/history leak, cap/cooldown/
faucet bypass by spelling, taxed/reversal not exactly-once,
prize redeemed by empty/ambiguous/unfunded id.

## Strengthened existing mission

`research_build_test` held-out verifier gains a novel trap class,
`unicode_whitespace_punct_only`: NBSP/em-space/tab/newline
separators, punctuation-only tokens, punctuated stopword and
dedupe variants in one case. The learned strategy still scores
1.0 held-out; a summary-only or ASCII-whitespace implementation
now fails a named category.

## Mission-count pins updated (14 → 15, minimal)

`tests/test_wave17_capability_ladder.py`,
`tests/test_wave19_ladder.py`, `tests/test_wave20_ladder.py`,
`tests/test_wave21_ladder.py`,
`tests/test_wave23_radar_ladder.py` — only the lines pinning the
mission count / full-ladder totals.

## Live proof still owed (never claim otherwise)

This is a local slice with simulated surfaces. Still owed: the
same economy/moderation behaviour on real Telegram/WhatsApp rooms
(real JID/LID spellings as the platforms actually deliver them,
real duplicate-delivery shapes, a second tenant admin observing
history isolation live), plus the standing ladder gates (live
provider probe, deployment smoke on the deployment host, daily
timer firing there). Claim level stays `local_slice_only`.
