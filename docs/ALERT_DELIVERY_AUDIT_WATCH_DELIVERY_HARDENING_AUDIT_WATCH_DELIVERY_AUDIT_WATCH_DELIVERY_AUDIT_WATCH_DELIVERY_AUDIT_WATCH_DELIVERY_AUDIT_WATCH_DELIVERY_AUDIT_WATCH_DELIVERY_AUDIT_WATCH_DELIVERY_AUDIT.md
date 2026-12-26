# Alert delivery hardening audit-watch delivery audit (stacked on #625)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. Read-only delivery audit + verify over
PR625 hardening audit-watch delivery receipts, closing the cycle
delivery -> delivery-audit -> audit-watch. Parallel proof chain and
PR159/PR162 untouched.

- Hash recomputation (report, envelope, rendered, chain head);
  expected envelopes re-derived from the hash-verified watch receipt
  plus the sealed policy spec.
- Completeness: planned/first and final receipt and outcome per
  envelope, ack/nack/partial/dead-letter; dedupe/cooldown/retry
  re-derived, forged prior critical.
- Fixture-as-live, ack-as-fixed and no_change-delivered are critical
  even if rehashed. Secret/path findings by code only, never echoed.
  Closed findings.
- The audit itself calls no sender and claims no external send.
  Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Receipt-only.
- Plain-word parity, GET pure-read audit/verify, plan/deliver
  POST-only, prior/now POST-only. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
