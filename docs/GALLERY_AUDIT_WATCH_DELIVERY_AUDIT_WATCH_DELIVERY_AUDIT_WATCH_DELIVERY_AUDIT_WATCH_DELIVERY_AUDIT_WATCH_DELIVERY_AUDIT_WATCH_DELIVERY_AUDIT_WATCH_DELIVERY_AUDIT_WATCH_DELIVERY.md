# Gallery audit-watch delivery (stacked on #645)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Delivery + verify over PR645 gallery
audit-watch receipts. PR645 is duplicate-chain; successor only,
canonical PR162 chain and PR159 untouched, no close/reconcile.

- Hash-verified PR645 audit-watch events encoded for allowlisted
  channels (masked/hashed targets, sealed policy spec), attempted
  only through an injected sender seam; tool/endpoint surface is
  plan-only named with no sender, strict-bool authorize exactly
  True, tampered watch receipt refused before any sender call.
- Dedupe/cooldown over caller-owned prior delivery (forged prior
  chain refused, never exempted into a resend), bounded
  retry/dead-letter, partial named, hash-chained
  ack/nack/partial/dead-letter receipts; proof encoded !=
  handed_off != received != acked.
- Delivery POST-only, verify GET pure read with report POST-only,
  fixture never live, ack/watch never fixed, deployed/published
  always false, secret refusal by code only never echoed, caps
  refuse named. Unkeyed sha256 is consistency, not authenticity.
  Receipt-only surface, no external send claimed.
- Counts delta-derived (+10 tests), CI-unproven.
