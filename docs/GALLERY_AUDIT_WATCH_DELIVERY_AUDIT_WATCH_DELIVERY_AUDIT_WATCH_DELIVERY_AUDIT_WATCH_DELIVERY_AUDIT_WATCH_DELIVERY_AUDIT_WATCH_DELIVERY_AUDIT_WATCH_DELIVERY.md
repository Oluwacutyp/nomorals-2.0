# Gallery audit-watch delivery (stacked on #574)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Audit-watch delivery + verify over PR574
gallery audit-watch receipts. PR574 is duplicate-chain; this is a
successor only, canonical PR162 chain and PR159 untouched, no
close/reconcile.

- Hash-verified watch receipt before any envelope is planned;
  tampered watch is rung-down named and the sender is not called.
- Injected sender only; tool/endpoint surface is encode-only named,
  no external send claimed. Strict-bool authorize exactly `True`;
  plain words never authorize.
- Allowlisted channels, masked/hashed targets, sealed policy spec,
  secret/path refusal without echo. `no_change` is quiet.
- Dedupe/cooldown over caller-owned prior (forged prior refused,
  never exempted into a resend), bounded retry/dead-letter, partial
  named, hash-chained ack/nack/partial receipts.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Deployed/published always false.
- Plain-word parity (encode-only), delivery POST-only, verify GET
  pure-read with report POST-only. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
