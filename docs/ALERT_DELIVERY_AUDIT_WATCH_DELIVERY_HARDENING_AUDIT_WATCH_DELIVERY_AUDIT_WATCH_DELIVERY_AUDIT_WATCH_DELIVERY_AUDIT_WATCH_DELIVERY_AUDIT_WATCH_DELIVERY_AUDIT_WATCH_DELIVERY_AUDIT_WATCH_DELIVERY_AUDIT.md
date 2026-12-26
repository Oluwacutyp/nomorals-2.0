# Alert delivery hardening delivery-audit (stacked on #537)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. Read-only delivery audit + verify over
PR537 hardening audit-watch delivery receipts, closing the cycle
audit-watch -> delivery -> delivery-audit -> audit-watch. No sender
is called.

- Hash recomputation (report, envelope, rendered, chain head);
  completeness for ack/nack/partial/dead-letter outcomes.
- Dedupe/cooldown/retry re-derived; expected envelopes re-derived
  from the hash-verified watch and the sealed policy.
- Fixture-as-live, ack-as-fixed, and no_change-delivered are
  critical even if the report is rehashed. Secret/path findings by
  code only, never echoed; closed findings vocabulary.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Receipt-only; no external send claimed.
- Plain-word parity and GET pure-read; plan/deliver POST-only,
  prior/now POST-only. Verify re-derives and refuses forged
  authority.
- Counts delta-derived (+10 tests), CI-unproven. Parallel proof
  chain and PR159/PR162 untouched.
