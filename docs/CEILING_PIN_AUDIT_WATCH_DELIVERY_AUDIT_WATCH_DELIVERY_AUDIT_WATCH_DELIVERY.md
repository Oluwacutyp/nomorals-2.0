# Ceiling-pin audit watch delivery audit watch delivery audit watch delivery

Stacked on PR #201 (`anu/schema-ceiling-pin-audit-watch-delivery-audit-watch-delivery-audit-watch` @ dce74eb0c8610e8217ff6cbb645a9ee4f6b9029e). PR #201 watches the PR #187 delivery audit and is receipt-only; this successor is its delivery seam.

## Semantics
- Injected sender only: no built-in send, no `--send` flag. Attempting requires a caller-injected sender and strict authorize (`authorize is True`; truthy refuses).
- Sealed spec: closed channel allowlist (chat/email/webhook/sms/pager), hashed recipient allowlist, deliverable outcomes, cooldown, bounded retry plan (max attempts + backoff caps).
- Masked recipients: recipient refs hashed immediately, shown only as sha256 + masked form, never echoed; secret-shaped input refuses un-echoed.
- Payload: closed-vocab digest of the hash-verified PR #201 watch receipt only, naming `recipient_breach_named`, `underlying_fixture_as_live_named` + count, and `payload_dead_letters_named`; an ack never launders these.
- Dedupe/cooldown: suppression recorded as receipts without calling the sender.
- Bounded retry/dead-letter: caller-supplied clock, retry schedule from sealed backoff, terminal dead-letter on exhaustion or non-retryable error.
- Proof encoded < handed_off < received; sender claims recorded as claims. Fixture labelled, never live. Ack != fixed.
- Hash-chained planned/attempted/acked/failed/dead-letter/suppressed receipts; `verify_delivery_chain` re-derives. Unkeyed sha256 = consistency, not authenticity.
- CLI plan/verify only (`--spec-json`, `--watch-receipt-json`, `--verify-chain-json`); no `--make-spec`/`--send`/`--write`/`--out`.

## Census / counts
Census 1187 unchanged, ceiling None, baseline 16/171. Recount delta-derived, CI-unproven (see PR body). README/SUITE_RUNTIME/ARCHITECTURE asserted >10KB.

## Merge condition
Exact-head measurement green (or recorded pre-existing exceptions) + Striker Breaker + Merlin seam clear on exact head. Queued != green.
