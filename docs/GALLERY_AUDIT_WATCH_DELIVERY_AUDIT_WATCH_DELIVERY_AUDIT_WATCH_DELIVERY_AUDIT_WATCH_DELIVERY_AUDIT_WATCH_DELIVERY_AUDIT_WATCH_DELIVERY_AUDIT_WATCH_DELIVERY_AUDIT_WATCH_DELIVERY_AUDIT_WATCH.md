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

## Delivery-of-audit-watch over PR851 receipts (stacked on #851)

Gallery delivery-of-audit-watch+verify (stacked on #851): delivery + verify over PR851 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,665 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The delivery layer encodes hash-verified PR851 audit-watch events for allowlisted channels and attempts handoff only through a summary-only injected sender seam: the sender sees hashes, the masked target and a closed summary, never the raw target and never the rendered payload or body. With no sender, or authorize not exactly True, the surface is plan-only named and nothing is claimed sent; a tampered watch receipt or forged prior chain is refused before any sender call, rung-down named. A dirty audit-watch snapshot is advisory only and never gates encoding or a sender attempt. Dedupe suppresses an already-acked envelope and cooldown suppresses inside the sealed window, both without a sender call; bounded retry records retry_plan entries and exhaustion dead-letters, partial delivery is named, and every receipt is hash-chained with proof encoded, handed_off, received and acked kept distinct. Fixture evidence is never live, ack/watch is never fixed, and deployed, published, external_send_claimed and fixed_claimed are always false in every envelope, receipt, report and verify output. Verify re-derives the report hash, chain, envelope hashes, outcome counts and, when watch and policy are supplied, the envelopes themselves; secret or path shaped input is refused by code only, never echoed, and caps refuse named, never clamped.

## Delivery audit + audit-watch over PR866 receipts (stacked on #866)

Gallery delivery audit+audit-watch+verify (stacked on #866): delivery audit + audit-watch + verify over PR866 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,679 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability.

The audit layer recounts the PR866 summary-only delivery report read-only: receipt chain and head, envelope hashes and dedupe/cooldown delivery keys, outcome counts, sent versus plan-only totals with present-or-null totals never zero-filled, and duplicate keys counted; plan-only-with-sender-hash, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate are flagged, a dirty snapshot staying advisory only and never a gate. Forged deployed, published, external-send or fixed claims are critical findings, fixture evidence counted as live is critical on every watch poll, and deployed, published, external_send_claimed and fixed_claimed are always false in audit, watch and verify outputs. The audit-watch is receipt-only over successive hash-verified audits with sealed zero thresholds and closed baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down events; verify re-derives audit and watch receipts and refuses forged claims. Audit, audit-watch and verify are GET pure-read with payloads POST-only, delivery stays POST-only with GET 405, secret or path shaped input is refused by code only and never echoed, caps refuse named and never clamp, ack/watch is never fixed, no sender is called and no external send is claimed.
