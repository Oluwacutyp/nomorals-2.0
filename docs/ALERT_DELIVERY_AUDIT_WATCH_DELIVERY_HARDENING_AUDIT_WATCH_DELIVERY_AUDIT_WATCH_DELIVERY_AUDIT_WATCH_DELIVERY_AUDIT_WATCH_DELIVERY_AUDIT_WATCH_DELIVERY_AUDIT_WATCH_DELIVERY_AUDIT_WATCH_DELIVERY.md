# Alert delivery audit-watch delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #510)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. Delivery layer over PR510 hardening
audit-watch receipts.

- Watch receipt hash-verified and re-derived before any envelope is
  planned; tampered watch is refused and the sender is not called.
- Sealed spec/policy, allowlisted channels, severity routing, masked
  targets, secret/path refusal without echo.
- `no_change` is quiet. Injected sender only; this surface injects no
  sender, so deliver is a named rung-down and no external send is
  claimed. Receipt-only.
- Strict-bool authorize (exactly `True`); plain words never authorize.
- Dedupe/cooldown without sender call, bounded retry/dead-letter,
  hash-chained ack/nack/partial receipts.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity.
- Plain-word parity (plan-only), POST plan/deliver, GET verify
  pure-read, prior/now POST-only. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+10 tests), CI-unproven. Parallel proof
  chain and PR159/PR162 untouched.
