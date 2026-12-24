# Wave 40 — Live-proof prep: claim payout + platform implemented

Base `b85541fc`. Two new probes in
`scripts/probe_live_proof.py`, dry-run by default like every
probe (plan prints what would run, where, env names only;
`--live` is the only gate to traffic; strict acks mint
nothing on partial proof; evidence hashed, never stored
raw). Nothing here has been run live — preparation is not
proof, and no claim ceiling moves until Stephanie's
deployment acks and she corroborates on her phone.
`docs/LIVE_PROOF_CAMPAIGN.md` steps 3g–3h slot them in
(thirteen dry-run plans at step 0).

## arena-claim-payout

Where: Devon deployment against ONE designated test group;
Stephanie watches the group and her wallet on her phone.
Env: `LIVE_PROOF_ARENA_PROBE_URL` (shared with
arena-living-day).

Proves: balance_before ack; first claim
`payout_status=paid` with balance delta == capped coins;
redelivered claim `replayed=true`, paid, balance unchanged
— exactly-once across the claim ledger and the economy
ledger together, not just within one of them.

Failure remedies are in the plan text: pending means earn
cap or unbound economy; 2x delta means op-id dedupe broken
(`arena:claim:<key>` on both attempts, one shared
claim_ledger.json); paid-but-wallet-disagrees means two
economies.

## platform-implemented

Where: Devon deployment with the provisioned Discord bot
account in ONE test guild + Telegram bot in ONE test chat.
Env: `LIVE_PROOF_PLATFORM_PROBE_URL`.

Proves, leg by leg: Discord slash sync, component
round-trip, pin/unpin, webhook/automod/role/event
lifecycles, audit read, forum post; Telegram Stars
subscription invoice, fiat invoice link, shipping
answered. Any leg false fails the probe by name — that row
stays code-complete, live-owed, never faked.

## Tests

`tests/test_wave40_live.py` — dry-run plans send nothing;
strict ack paths pass on good acks and fail by name on
double-pay delta, pending payout, and a refused Discord
leg. Fake transport only.

## Owed

Deployment probe endpoints for both probes, Discord bot
provisioning in the test guild, then the live runs with
Stephanie. Until then: claim payout and the 14 promoted
rows stay code-side claims, named as such.
