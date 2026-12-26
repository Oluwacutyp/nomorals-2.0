# Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #511)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Read-only delivery audit + verify over a
PR511 gallery audit-watch delivery report. No sender is called.

- Hash-chain recomputation; expected envelopes re-derived from the
  sealed policy spec and the hash-verified watch.
- Ack/nack/partial/dead-letter completeness; dedupe/cooldown and
  forged-prior findings are critical.
- Fixture-as-live, ack-as-fixed, and forged deployed/published are
  critical even if the report is rehashed.
- Secret/path findings by code only, never echoed; raw targets named.
  Closed findings vocabulary.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is consistency,
  not authenticity. Receipt-only; no external send claimed.
- Plain-word parity and GET pure-read; report/audit-receipt payloads
  POST-only; delivery stays POST-only. Deployed/published always
  false. Verify re-derives and refuses forged authority.
- Counts delta-derived (+10 tests), CI-unproven. Canonical PR162
  chain and PR159 untouched.
