# Alert delivery hardening delivery-audit-watch (stacked on #573)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. Receipt-only audit-watch + verify over
PR573 hardening delivery-audit receipts, closing the cycle
delivery-audit -> audit-watch -> delivery. No sender is called.

- One audit poll vs caller-owned previous receipt, hash-verified
  strict before diff; tampered previous refused named, never
  compared unverified.
- Sealed thresholds (label, finding severities, finding growth);
  caps refuse named, never clamp. Closed events
  baseline/no_change/new_finding/finding_resolved/finding_growth/
  fixture_as_live/ack_counted_as_fixed/recovered/rung_down, with
  fixture/ack alarms on every poll.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Receipt-only; no external send claimed.
- Plain-word parity and GET pure-read; plan/deliver POST-only,
  prior/now POST-only. Verify re-derives and refuses forged
  authority. Secret/path findings by code only, never echoed.
- Counts delta-derived (+10 tests), CI-unproven. Parallel proof
  chain and PR159/PR162 untouched.
