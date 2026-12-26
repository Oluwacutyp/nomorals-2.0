# Gallery audit watch delivery audit

`world_render` actions `gallery_audit_watch_delivery_audit`
and `gallery_audit_watch_delivery_audit_verify`, stacked on
the gallery audit watch delivery slice (PR #171). Read-only
audit over a delivery report; no new tool, census unchanged.
The audit sends nothing, appends nothing and mints no
authority. Deployed/published are always false.

## What it checks

- **Chain audit.** The hash-chained receipt chain is
  recomputed instead of trusted (seq, prev-hash, receipt
  hash, proof/live consistency per receipt), the report hash
  and chain head are recomputed, and envelope/rendered hashes
  are re-derived. Channels outside the allowlist
  (webhook/email/chat/log/pager) are findings.
- **Completeness.** Every reported envelope must carry a
  planned receipt, a final receipt matching its outcome, and
  an outcome; outcomes/receipts without an envelope, count
  mismatches, live/fixture ack mismatches and partial-flag
  mismatches are named. Partial and incomplete delivery are
  named findings, not hidden.
- **Dedupe / cooldown / retry bounds.** An envelope acked
  twice anywhere in the chain is a critical
  `duplicate_acked_delivery`; a fresh envelope attempted
  inside the policy cooldown window after a prior attempt for
  the same cooldown key is a `cooldown_violation` (retries of
  the same envelope are bounded retry, not a violation);
  attempts beyond the policy `max_attempts` bound and a
  missing dead-letter after exhaustion are findings.
- **Fixture-as-live critical.** Fixture receipts/outcomes
  claiming live, forged deployed/published/publish-status,
  ack-counted-as-fixed, and external/live/scheduler/
  persistence claims are critical findings.
- **Secret/path no echo.** Secret- or filesystem-path-shaped
  evidence is a `secret_or_path_present` finding by code
  only — the value never appears in audit output. A raw
  (unmasked) target in the report is critical.
- **Closed findings.** Every finding code/severity comes
  from the closed
  `GALLERY_WATCH_DELIVERY_AUDIT_FINDINGS` vocabulary; verify
  refuses findings outside it or with a forged severity.
- **Receipt + verify.** The audit receipt is an unkeyed hash
  over findings, counts, report/chain hashes and claim
  fields. `gallery_audit_watch_delivery_audit_verify`
  recomputes it and, when the delivery report (plus watch
  receipt/policy) rides along, re-audits and compares
  findings. With watch receipt + policy, the audit also
  re-derives the envelopes themselves.

## Surfaces

- Tool: `world_render`
  `gallery_audit_watch_delivery_audit` (MEM_READ) /
  `gallery_audit_watch_delivery_audit_verify` (MEM_READ),
  graph output
  `render.gallery_audit_watch_delivery_audit_receipt`.
  Report, audit receipt, watch receipt and policy are
  POST-only payloads; inapplicable params refused named.
- Endpoint `/v1/devon/world-render`: report/audit-receipt
  fields POST-only, never query strings; delivery itself
  stays POST-only encode-only (GET 405 any casing).
- Plain words: "audit gallery audit watch delivery" and
  "verify gallery audit watch delivery audit" (payloads ride
  POST; plain words send and publish nothing).
- Counts recount delta-derived (+10 tests, +858 counted
  Python lines, +574 in `nomorals/`), CI-unproven,
  exact-head measurement owed. No live delivery, deployment
  or publication claimed.
