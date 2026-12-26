# Gallery audit-watch delivery (stacked on #688)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Delivery + verify over PR688 gallery
audit-watch receipts, closing the cycle audit-watch -> delivery.
PR688 is duplicate-chain via PR645/PR662/PR669; successor only,
canonical PR162 chain and PR159 untouched, no close/reconcile.
Branch is the PR688 branch plus `-delivery` (242 bytes; ref
253 bytes, within the 255-byte limit, no abbreviation needed).
Internal identifiers are abbreviated (`_g688_*`) to stay readable;
public action/parameter names follow the chain.

- Actions `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` and `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`.
- Hash-verified PR688 watch events encoded for allowlisted
  channels (masked/hashed targets, sealed policy spec), attempted
  only through an injected sender seam; tool/endpoint surface is
  encode-only named with no sender, strict-bool authorize exactly
  True, tampered watch rung-down with sender not called.
- Dedupe/cooldown over caller-owned prior delivery, forged prior
  chain refused never exempted into a resend; bounded
  retry/dead-letter, partial named, hash-chained
  ack/nack/partial/dead-letter receipts, proof
  encoded != handed_off != received != acked.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is
  consistency, not authenticity. Deployed/published always false.
  Receipt-only, no external send claimed.
- Plain-word encode-only (authorize/sender never ride plain
  words); delivery POST-only (GET 405), verify GET pure-read with
  report POST-only. Verify re-derives and refuses forged
  authority.
- Counts delta-derived (+10 tests), CI-unproven.
