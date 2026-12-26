# Gallery delivery audit (stacked on #620)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Read-only delivery audit + verify over
PR620 gallery audit-watch delivery receipts, closing the cycle
audit-watch -> delivery -> delivery-audit. PR620 is duplicate-chain
via PR574; this is a successor only, canonical PR162 chain and
PR159 untouched, no close/reconcile.

- Hash-chain recomputation (report, envelope, rendered, chain
  head); expected envelopes re-derived from the sealed policy spec
  plus the hash-verified watch receipt.
- Completeness: planned/first and final receipt and outcome per
  envelope, ack/nack/partial/dead-letter; dedupe/cooldown/retry
  re-derived, forged prior critical.
- Fixture-as-live, ack-as-fixed and forged deployed/published are
  critical even if rehashed. Secret/path findings by code only,
  never echoed. Closed findings.
- Injected-sender/authorize/masked-target claims audited against
  the sealed spec (encode-only mismatch, authorize claim mismatch,
  masked target missing, sender-called mismatch named); the audit
  itself calls no sender and claims no external send/publish.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is
  consistency, not authenticity. Deployed/published always false.
- Plain-word parity and GET pure-read; delivery POST-only, report
  POST-only. Verify re-derives and refuses forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
