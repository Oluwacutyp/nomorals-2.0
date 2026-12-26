# Gallery audit-watch (stacked on #626)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Receipt-only audit-watch + verify over
PR626 gallery delivery-audit receipts, closing the cycle
delivery -> delivery-audit -> audit-watch. PR626 is duplicate-chain
via PR574/PR620; successor only, canonical PR162 chain and PR159
untouched, no close/reconcile.

- One PR626 delivery-audit poll vs caller-owned previous receipt,
  hash-verified strict under sealed thresholds (label, finding
  severities, ack-rate floor/drop, dead-letter growth).
- Closed events baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/
  rung_down; fixture-as-live alarms every poll.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is
  consistency, not authenticity. Deployed/published always false.
- Receipt-only, no external send, no sender called; plain-word +
  GET pure-read rung-down without payload, previous/watch-receipt
  POST-only, delivery POST-only. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
