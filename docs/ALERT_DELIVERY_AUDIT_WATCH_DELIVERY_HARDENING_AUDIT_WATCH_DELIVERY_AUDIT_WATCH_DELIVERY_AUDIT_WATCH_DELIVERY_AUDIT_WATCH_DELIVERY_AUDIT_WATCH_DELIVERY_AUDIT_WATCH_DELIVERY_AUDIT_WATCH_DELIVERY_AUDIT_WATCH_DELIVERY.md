# Alert delivery hardening audit-watch delivery (stacked on #618)

Successor slice on the existing `verify_fabric` tool. No new tool;
census unchanged 1188/83/13. Delivery + verify over PR618
hardening audit-watch receipts, closing the cycle audit-watch ->
delivery -> delivery-audit. Parallel proof chain and PR159/PR162
untouched.

- Hash-verified watch receipt before any envelope is planned;
  tampered watch refused before any sender call.
- Injected sender only; tool/endpoint surface is encode-only
  named rung-down, no external send claimed. Strict-bool
  authorize and external_authorized exactly `True`; plain words
  never authorize and plan only.
- Allowlisted channels, masked/hashed targets, sealed watch spec
  and policy, secret/path refusal without echo. `no_change` is
  quiet.
- Dedupe/cooldown over caller-owned prior without sender call,
  bounded retry/dead-letter, partial named, hash-chained
  ack/nack/partial receipts.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is
  consistency, not authenticity. Receipt-only.
- Plain-word parity (exact closed phrases, plan-only; repetitive
  phrase substring would otherwise steal predecessor neighbours),
  plan/deliver POST-only, prior/now POST-only, verify GET
  pure-read. Verify re-derives and refuses forged authority.
- Counts delta-derived (+10 tests), CI-unproven.
