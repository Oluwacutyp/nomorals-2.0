# Gallery delivery audit-watch delivery audit

Successor slice stacked on PR #202 (`anu/world-gallery-delivery-audit-watch-delivery`,
head `306a4f2c4af4cac2c81688571b2b3d5a05c2a862`). PR #202 added the delivery seam
over a hash-verified delivery-audit-watch receipt: allowlisted channels, masked
hashed targets, a sealed spec, strict-bool authorize, caller-owned
dedupe/cooldown with the standing `fixture_as_live` forged claim exempt, and
hash-chained ack/nack/partial/dead-letter attempt receipts, attempted only
through a caller-injected sender. This slice is the read-only audit over those
delivery receipts — the same audit posture the chain already applies one level
down (`gallery_audit_watch_delivery_audit` over watch-delivery receipts), now
applied to the audit-watch delivery receipts themselves.

Two actions on the existing `world_render` tool. No new tool; the registry
census is unchanged at 1188 tools / 83 needs-brain.

- `gallery_audit_watch_delivery_audit_watch_delivery_audit` — audit a
  caller-owned sequence of audit-watch delivery receipts.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_verify` — re-derive
  an audit receipt pure-read (re-auditing when the receipts ride along).

Plain words: "audit gallery delivery audit watch delivery receipts" (and the
"verify …" form for the verify action). Receipts ride POST-only; plain words
name the action and never call a sender. Existing plain phrases keep their
actions: "deliver gallery delivery audit watch" still delivers, "verify
gallery delivery audit watch delivery" still verifies a delivery, "audit
gallery delivery receipts" still audits the earlier delivery level, and "watch
delivery audit receipts" still watches.

## Inputs

- `delivery_audit_watch_delivery_receipts` — one audit-watch delivery receipt,
  a list of them (at most 50; over-cap refuses named, never truncated), a
  deliver-result wrapper, or JSON text of any of those. An empty sequence is a
  named `rung_down` verdict, never a clean claim.
- `prior_delivery` (optional) — a caller-owned prior audit-watch delivery
  receipt anchoring the sequence. It is hash-verified before it is trusted; a
  tampered prior refuses named, never anchors.
- `delivery_audit_watch_receipt` (optional) — the delivery-audit-watch receipt
  the deliveries claim to bind. When supplied it is hash-verified first; the
  expected classification and expected envelopes are then re-derived from that
  verified watch receipt plus each receipt's sealed spec, and every receipt's
  `watch_hash` must bind it.
- `delivery_audit_watch_delivery_audit_receipt` (verify only) — the audit
  receipt to re-derive, optionally with the audited receipts, prior anchor, and
  watch receipt for a full re-audit hash comparison.

Inapplicable parameters refuse named on every other action, never silently
ignored. Secret or filesystem-path material anywhere in the inputs refuses with
no echo: the error names the field path only, never the value.

## What the audit recomputes

For every receipt in the sequence, in order:

1. **Forged-claim criticals first.** `deployed`/`published` not exactly
   `False`, `publish_status` not `not_published`, a live claim (with
   `fixture_as_live` named when the sealed spec is a fixture), any
   fixed/resolved-by-ack claim (`ack_as_fixed_claim`), and any
   signed/authenticated/live-proven authority claim are critical findings. No
   hash recomputation can launder them: unkeyed sha256 is consistency, never
   authenticity, and no receipt in this chain is a signature.
2. **Hash-chain recomputation.** The delivery hash
   (`delivery_audit_watch_delivery_hash`) recomputes from the receipt core; the
   sealed spec hash recomputes from the sealed spec; every attempt row's
   `attempt_hash` recomputes from its core and `prev_attempt_hash` chains from
   the seed binding `dedupe_key` + `prior_delivery_hash` through every row to
   `attempt_chain_hash`. The `dedupe_key` itself re-derives from `watch_hash` +
   `spec_hash`.
3. **Sealed spec shape.** Targets 1..8 on the channel allowlist
   (webhook/email/chat/log/pager) with sha256 `target_hash` values only (raw
   target refs must never ride a receipt), `max_attempts` 1..5 with
   `retry_delays_s` re-derived from it, `cooldown_seconds` 0..86400,
   `min_severity` in the closed severity vocabulary, fixture flag matching the
   receipt.
4. **Classification re-derivation.** Events are the closed
   delivery-audit-watch vocabulary (`baseline`, `no_change`, `new_finding`,
   `finding_resolved`, `dead_letter_growth`, `ack_rate_drop`,
   `fixture_as_live`, `recovered`, `rung_down`) in fixed primary precedence
   with no repeats; `primary_event` is the first event; `alert` re-derives from
   the events; `fixture_as_live`/`forged_claim` and the receipt's
   `forged_dedupe_exempt` all match the standing forged claim; severity
   re-derives from the fixed event severities (a `new_finding` event may raise
   it, never lower it below the fixed events). An unverifiable-watch
   `rung_down` must carry no classification and no dedupe key — it could not
   have derived either.
5. **Expected envelopes.** For every attempt row the expected envelope is
   re-derived from the sealed spec plus the classification — the hash-verified
   watch receipt's re-derived classification when one rides along, otherwise
   the receipt's own — binding channel, sealed `target_hash`, label, fixture,
   watch hash, primary event, events, severity, alert, fixture-as-live flag,
   verdict, dead-letter count, ack rate, digest, attempt number, target index,
   and dedupe key, with `deployed`/`published` false and
   `ack_is_not_fixed` true. Attempt rows must match the sealed target's
   channel/target hash/fixture (`envelope_mismatch` otherwise). Envelope hashes
   are bound into the audit receipt; raw target refs and raw ack refs never
   appear (ack refs ride as `ack_ref_hash` digests only, shape-checked).
6. **Ack/nack/partial/dead-letter completeness.** Attempt outcomes are the
   closed set acked/partial/nacked/failed with strict-boolean `retryable`;
   per-target attempt numbers are 1..n within the sealed bound; no attempt
   follows a terminal ack/partial or a non-retryable nack/fail; a retryable
   nack/fail ending before the bound with no retry row is `retry_missing` and
   `dead_letter_without_exhaustion`; every sealed target has attempt rows on an
   attempted receipt; unattempted statuses (planned/suppressed/rung_down) carry
   no attempt rows and attempted statuses carry some. The overall status and
   `target_statuses` re-derive from the per-target outcomes under exactly the
   seam's status algebra: all acked → `acked`, any acked/partial → `partial`,
   all dead-letter → `dead_letter`, otherwise `failed`.
7. **Reason/authorize/gate algebra.** Status must match the closed
   reason/status map; planned means not authorized; attempt rows and
   attempted/no-sender reasons require strict authorization;
   `fixture_sender_ack_not_live` requires a fixture receipt; delivery below
   the sealed `min_severity` gate is a `severity_gate_violation`; a suppressed
   receipt must name a real cause (`below_min_severity` only when actually
   below the gate, `dedupe_cooldown` only when the prior establishes the same
   dedupe key inside cooldown).
8. **Sequence checks.** Duplicate delivery hashes, prior-chain breaks (each
   receipt's `prior_delivery_hash` must bind its predecessor, starting from the
   optional anchor), unmarked spec changes, `delivery_now` regressions,
   carried-prior mismatches on `rung_down`, and dedupe/cooldown violations: the
   same `dedupe_key` delivered again inside the sealed cooldown after an
   acked/partial/planned prior must have been suppressed — unless the standing
   `fixture_as_live` forged claim is present, which is dedupe-exempt and alarms
   every poll. Suppressing that forged claim by dedupe/cooldown is itself a
   critical finding (`forged_claim_suppressed`).
9. **Watch cross-binding.** A supplied watch receipt that fails hash
   verification while a delivery was not `rung_down` is
   `watch_receipt_unverifiable`; a verified watch must be bound by every
   receipt's `watch_hash` and reproduce every receipt's classification exactly.

## Findings, verdict, receipt

Findings are a closed vocabulary with pinned severities
(`DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY`, exposed in `describe`
caps as `delivery_audit_watch_delivery_audit_finding_codes` alongside the
50-receipt cap). Critical findings are the forged claims above; high findings
are hash-chain, completeness, classification, gate, and dedupe breaks; medium
findings are drift that forges nothing (unknown fields, unmarked spec change,
clock regression, retry-delay or carried-prior mismatch); a malformed
`ack_ref_hash` shape is low. The verdict is `critical` if any critical finding
exists, else `failed` on any high, else `warnings` on medium/low, else
`clean`; `valid` is true only for clean/warnings.

The audit receipt (`world-gallery-audit-watch-delivery-audit-watch-delivery-audit/1`)
binds receipts checked, delivery hashes, status counts, attempts checked,
expected envelope hashes per receipt, the anchor and watch hashes, findings,
severity counts, verdict, a plain digest line, and
`live`/`deployed`/`published` false with `publish_status` `not_published`,
under `delivery_audit_watch_delivery_audit_hash`. The verify action re-derives
that hash, the closed finding vocabulary and severities, severity counts,
verdict/valid consistency, and the forged-claim fields; with the audited
receipts riding along it re-runs the audit and compares hashes
(`reaudit_hash_mismatch` on drift). A missing audit receipt is a named
`rung_down`, never valid.

## Surfaces

- Tool: both actions are `MEM_READ` on `world_render`; the register surface
  carries the two new parameters, the graph output
  `render.gallery_audit_watch_delivery_audit_watch_delivery_audit_receipt`, and
  the plain-word example. Delivery itself remains plan-only on the
  tool/endpoint surface (no sender is injected there).
- Endpoint: `POST /v1/devon/world-render` carries the receipts; `GET` with
  either audit action is a pure-read `rung_down` (payloads never ride a query
  string), GET delivery remains refused POST-only, and receipt payloads on GET
  refuse POST-only named. This is the same GET pure-read parity as every prior
  audit/watch/verify action in the chain, with delivery POST-only preserved.

## Honesty boundaries

- Fixture is not live: a fixture sender ack is `fixture_sender_ack_not_live`,
  and claiming live on a fixture receipt is critical.
- Ack is not fixed: an ack is the sender's claim that a message landed, never
  that a finding is resolved; any fixed-by-ack claim is critical.
- Unkeyed sha256 is consistency, not authenticity: hashes catch drift and
  un-rehashed tampering, and re-derivation catches rehashed forgeries where the
  algebra disagrees, but nothing here is signed and a fully self-consistent
  forgery is indistinguishable by construction. Signed/authenticated claims are
  critical findings, not features.
- Auditing sends nothing: no sender is called, no socket is opened, nothing is
  fixed, deployed, or published. `deployed`/`published` are always false;
  deployment requires a host receipt this organ cannot issue.
- Caller-owned state only: receipts, prior anchor, and watch receipt are
  presented by the caller; there is no server-side persistence, scheduler, or
  dedupe store to trust or to leak.

## Counts

No new tool, census unchanged (1188/83). Test-function and line counts in
`README.md` and `docs/SUITE_RUNTIME.md` are delta-derived from this slice
(+7 test functions) and labelled CI-unproven until exact-head measurement and
the Striker Breaker + Merlin seam gates run on the exact head. `README.md`,
`docs/SUITE_RUNTIME.md`, and `ARCHITECTURE.md` each remain over 10 KB.
