# Gallery audit-watch (stacked on #538)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Audit-watch + verify over PR538 gallery
delivery-audit receipts. No sender is called. PR538 is
duplicate-chain; this is a successor only, canonical PR162 chain
and PR159 untouched, no close/reconcile.

- Sealed thresholds (label, finding severities, ack-rate floor/drop,
  dead-letter growth); caps refuse named, never clamp.
- Previous receipt hash-verified strict before diff; tampered
  previous refused named. Closed events baseline/no_change/
  new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/
  fixture_as_live/recovered/rung_down; fixture_as_live alarms
  every poll.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Receipt-only; no external send claimed.
- Plain-word parity and GET pure-read rung-down without payload;
  previous/watch-receipt payloads POST-only; delivery POST-only.
  Deployed/published always false. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
