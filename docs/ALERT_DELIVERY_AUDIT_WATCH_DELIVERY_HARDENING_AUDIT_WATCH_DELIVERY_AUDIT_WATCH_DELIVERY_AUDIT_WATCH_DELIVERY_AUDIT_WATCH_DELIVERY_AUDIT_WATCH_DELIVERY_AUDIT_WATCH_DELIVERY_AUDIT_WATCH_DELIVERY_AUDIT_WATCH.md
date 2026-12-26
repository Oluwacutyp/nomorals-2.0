# Alert delivery hardening delivery-audit-watch (stacked on #638)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. One PR638 delivery-audit poll versus
caller-owned previous receipt, hash-verified strict under sealed
thresholds. Parallel proof chain and PR159/PR162 untouched.

- Closed events baseline/no_change/new_finding/finding_resolved/
  finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/
  rung_down; fixture/ack alarms every poll, ack never fixed,
  fixture never live.
- Sealed thresholds (label, finding severities, finding growth)
  strict, never clamped; caps refuse named; secret refusal no echo.
- Receipt-only: the watch sends nothing and calls no sender, no
  external send claimed. Plain-word + endpoint GET pure-read,
  plan/deliver POST-only, prior/now POST-only.
- Verify re-derives and refuses forged authority; hash receipt
  verify re-derives. Unkeyed sha256 is consistency, not authenticity.
- Counts delta-derived (+10 tests), CI-unproven.
