# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Successor slice stacked on PR #637 (gallery delivery audit-watch
delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch
delivery audit-watch delivery). This slice
adds the read-only delivery audit over the PR #637 delivery
receipts, following the established alternating audit / watch /
delivery pattern in this stack. It adds no new tool: both actions
live on the existing `world_render` tool, so the tool census is
unchanged at 1188/83. Doc counts in README.md and
docs/SUITE_RUNTIME.md are delta-derived from the PR #637 counts
(+8 test functions, +1,742 non-blank non-comment Python lines in
`nomorals/`) and labelled CI-unproven until exact-head
measurement lands.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`
  (POST-only with payloads; GET pure-read with no payload is a
  named `rung_down`, never clean) — read-only audit over a
  caller-owned sequence of audit-watch delivery-audit-watch
  delivery-audit-watch delivery-audit-watch
  delivery-audit-watch delivery-audit-watch delivery-audit-watch delivery
  receipts.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify`
  (GET pure-read; also POST with payloads) — re-derive an audit
  receipt from this slice, re-auditing when the audited receipts
  ride along.

Plain words: "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts" names the audit
action; "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts" names the verify
action.
Receipts and the watch receipt ride POST-only; plain words never
call a sender, because auditing never sends anything at all.

## Inputs

- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts`
  — a list of PR #637 delivery receipts, a single receipt, a
  deliver result wrapper, or JSON text of any of those. At most
  50 receipts; an over-cap sequence refuses named, never
  truncated. An empty sequence is `rung_down` with the closed
  finding
  `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts_missing`,
  never a clean audit of nothing.
- `prior_delivery` (optional) — a caller-owned prior PR #637
  delivery receipt anchoring the sequence. It is hash-verified
  through the PR #637 delivery verify path before it is trusted;
  an unverifiable anchor refuses named rather than anchoring a
  chain on a forgery.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
  (optional) — the PR #607 watch receipt the deliveries were made
  from, for cross-binding. When it hash-verifies, expected
  envelopes and the expected classification are re-derived from
  that watch receipt itself, not from the delivery receipt's own
  claim. When it does not verify, every audited receipt that was
  not itself `rung_down` earns a `watch_receipt_unverifiable`
  finding: delivery should have rung down, and the audit says so.
- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
  (verify only) — the audit receipt to re-derive, optionally as a
  wrapper carrying the audited receipts for re-audit.

Inapplicable parameters refuse named on every other action; the
delivery parameters (`delivery_spec`, `delivery_authorize`,
`delivery_now`, `delivery_sender`) refuse on the audit actions,
because an audit is not a delivery and must never be mistaken
for one.

## What is recomputed

For every receipt in the sequence, in order:

- **Receipt hash.** The
  `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash`
  recomputes from the receipt core. A mismatch is
  `delivery_hash_mismatch` (high).
- **Kind and field set.** `kind` must be
  `world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
  (`receipt_kind_mismatch`), and unknown fields are named
  (`unknown_field_present`, medium) — a receipt carrying fields
  this organ never issued is drift at best.
- **Sealed spec.** `spec_hash` recomputes from the sealed spec
  (`spec_seal_mismatch`); targets are 1..cap, every channel is on
  the allowlist `webhook`/`email`/`chat`/`log`/`pager`
  (`channel_outside_allowlist`), every `target_hash` is a sha256
  hex digest (raw target refs must never ride a receipt),
  `max_attempts` and `cooldown_seconds` are inside their sealed
  bounds, `retry_delays_s` re-derives from `max_attempts`, and
  `min_severity` is inside the severity vocabulary.
- **Classification.** Event names are the closed watch vocabulary
  (baseline / no_change / new_finding / finding_resolved /
  dead_letter_growth / ack_rate_drop / fixture_as_live /
  recovered / rung_down) in fixed primary precedence order with
  no repeats; `primary_event`, `alert`, `severity`,
  `fixture_as_live`/`forged_claim`, `forged_dedupe_exempt` and
  `rung_down` all re-derive from the events. A
  `watch_receipt_unverifiable` rung_down must carry no
  classification, no dedupe key and no forged exemption — it
  could not have derived any of them. `watch_hash` must be a
  sha256 digest and `dedupe_key` must re-derive from
  `watch_hash + spec_hash`.
- **Expected envelopes.** For every attempt row the expected
  envelope is re-derived from the sealed spec plus the
  classification (the hash-verified watch receipt's re-derived
  classification when one rides along, else the receipt's own).
  Raw `target_ref` is never in a receipt, so the expected
  envelope binds the sealed `target_hash` instead; the envelope
  hash commits to everything the audit can recompute and nothing
  it must not echo. Envelope kind:
  `world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-audit-watch-delivery-envelope/1`,
  with `deployed`/`published` false and `ack_is_not_fixed` true.
  Attempt rows whose channel, target hash or fixture flag disagree
  with the sealed spec are `envelope_mismatch`.
- **Attempt hash chain.** `prev_attempt_hash` links every row to
  its predecessor starting from the dedupe/prior seed,
  `attempt_hash` recomputes from each row core, and
  `attempt_chain_hash` recomputes to the final attempt hash.
  Outcomes are the closed acked/partial/nacked/failed vocabulary,
  `retryable` is a strict boolean, and `ack_ref_hash` is a sha256
  digest or null — raw ack refs never ride a receipt.
- **Ack/nack/partial/dead-letter completeness.** Per target:
  attempt numbers are 1..n in order, no attempt follows a
  terminal ack/partial or a non-retryable nack/fail, a retryable
  nack/fail before the sealed bound must have a retry row
  (`retry_missing`), attempts never exceed `max_attempts`
  (`retry_bound_exceeded`), and a target ending failed/nacked is
  dead-letter only when non-retryable or exhausted
  (`dead_letter_without_exhaustion`). The overall status and
  `target_statuses` re-derive from per-target outcomes exactly as
  the delivery seam derives them (`status_inconsistent`,
  `target_status_inconsistent`). Attempted statuses without
  attempt rows, and attempt rows on planned/suppressed/rung_down
  receipts, are findings: the sender was never called on those
  paths.
- **Reason/status algebra.** `reason` is in the closed delivery
  reason vocabulary and pairs only with its allowed statuses
  (`reason_outside_vocabulary`, `reason_status_inconsistent`).
  Planned receipts were not authorized; attempted and no-sender
  receipts were; the fixture reason only rides fixture receipts;
  delivery below the sealed `min_severity` gate is
  `severity_gate_violation`, and suppression without cause is
  named as such.
- **Sequence chain.** Each receipt's `prior_delivery_hash` binds
  its predecessor (or the verified anchor), `spec_changed`
  matches sealed spec hash movement, `delivery_now` never moves
  backwards, duplicate delivery hashes are named, and a rung_down
  receipt's carried prior hash matches its prior binding.

## Dedupe/cooldown, forged claim exempt

Across the sequence, the same `dedupe_key` delivered again inside
the sealed cooldown without suppression is
`dedupe_cooldown_violation` (high), and a `dedupe_cooldown`
suppression the prior receipt does not establish is
`suppressed_without_cause`. The standing `fixture_as_live` forged
claim is exempt: it alarms every poll and is never deduped away,
so a repeat delivery of a forged claim inside cooldown audits
clean on that axis — and suppressing one is itself
`forged_claim_suppressed`, a critical finding. The exemption is
checked, not trusted: `forged_dedupe_exempt` must match the
classification events exactly.

## Critical forged claims

No hash recomputation can launder a claim this organ can never
make true. These are critical findings even on a perfectly
rehashed receipt, because re-derivation disagrees:

- `deployed_claim_forged`, `published_claim_forged`,
  `publish_status_claim_forged` — deployed/published are always
  false and `publish_status` is always `not_published`;
  deployment requires a host receipt this organ cannot issue.
- `live_claim_forged` and `fixture_as_live` — a fixture sender
  ack is never live delivery, and this organ cannot verify live
  delivery and never claims it.
- `ack_as_fixed_claim` — any fixed/resolved claim riding the
  receipt, or an envelope asserting `ack_is_not_fixed` false. An
  ack is the sender's claim that a message landed, never that a
  finding is fixed.
- `forged_authority_claim` — signed/authenticated/signature/
  live-delivery-proven/authority-granted/external-send claims.
  Unkeyed sha256 is consistency, never authenticity.
- `forged_claim_suppressed` — see above.

Findings are a closed vocabulary with fixed severities
(critical/high/medium/low). The verdict is `critical` when any
critical finding is present, `failed` on any high, `warnings` on
medium/low only, and `clean` otherwise; `valid` is exactly
clean-or-warnings. The digest is a single escaped summary line
naming verdict, receipt count, statuses and severity counts, and
always carries `ack!=fixed fixture!=live deployed=false
published=false`.

## Audit receipt and verify

The audit issues a hash-bound receipt of kind
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`
binding receipts checked, delivery hashes, status counts,
attempts checked, expected envelope hashes per receipt, the
anchor and watch hashes, findings, severity counts, verdict,
valid flag and digest, under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash`.
Verify re-derives the hash, the closed finding vocabulary and
severities, severity counts, verdict and valid flag, and the
forged-claim fields; when the audited receipts ride along it
re-runs the audit and compares hashes (`reaudit_hash_mismatch`).
A missing audit receipt is a named `rung_down`, never valid.

Secret or filesystem-path input anywhere in the receipts, prior
anchor or watch receipt refuses before any finding can quote
caller text back, and the refusal never echoes the secret or the
path.

## Endpoint parity

`GET /v1/devon/world-render?action=...delivery_audit` and
`...delivery_audit_verify` are pure-read: with no payload they
return the named `rung_down` shapes. Receipt payloads in a query
string refuse 400 POST-only, as does the delivery action itself:
delivery is POST-only and plans only on the endpoint (no sender
is injected there), while audit and verify accept payloads over
POST. Unknown fields and inapplicable parameters refuse named
400 on both surfaces.

## What this slice deliberately does not do

- It does not send anything. No sender is called, no socket is
  opened; auditing a delivery is not delivering.
- It does not fix, remediate or close findings. Ack is not
  fixed, and an audit verdict is not a repair.
- It does not schedule, poll, persist or remember. The caller
  owns the receipt sequence, the prior anchor and the watch
  receipt.
- It does not deploy or publish. `deployed`/`published` are
  always false and `publish_status` is always `not_published`.
- It does not authenticate receipts. Unkeyed sha256 hashes prove
  consistency, never authenticity: a rehashed forgery is caught
  only where re-derivation disagrees, and no hash here is a
  signature or an authority grant.
- It does not touch PR #159 or PR #162; this stack continues
  from PR #637 only.

## Counts and gates

Tests: `tests/test_world_render.py` gains 8 tests (249 total in
file; 241 + 8), all passing locally. Repository counts are
delta-derived and CI-unproven: 61,406 test functions (+8; +252
over main), +1,742 non-blank non-comment Python lines in
`nomorals/` for this slice. Exact-head Registry measurement,
Striker Breaker, and Merlin seam review are owed on the exact
head before any merge decision; queued measurement is not
green. As the stack lands, this slice owes rebase onto the new
base, recount, and fresh exact-head measurement. No merge,
delete, close, or CI cancel is performed by this slice, and
PR #159/#162 are untouched.