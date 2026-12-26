# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Successor slice stacked on PR #332 (gallery delivery
audit-watch delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit watch). This slice is
the delivery seam over the PR #332 sealed-threshold watch
receipt, following the established alternating
delivery / audit / watch pattern in this stack. It adds no
new tool: both actions live on the existing `world_render`
tool, so the tool census is unchanged at 1188/83. Doc
counts in README.md and docs/SUITE_RUNTIME.md are
delta-derived from the PR #332 counts (+6 test functions,
+1,009 non-blank non-comment Python lines in `nomorals/`)
and labelled CI-unproven until exact-head measurement
lands. The duplicate gallery chains PR159/PR162 are
untouched by this slice; canonicalisation there is a team
call, not something this delivery seam decides.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`
  (POST-only) — plan or attempt delivery of one
  hash-verified PR #332 watch receipt through a
  caller-injected sender only.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`
  (GET pure-read; also POST with payloads) — re-derive a
  delivery receipt from this slice, cross-binding a watch
  receipt when one rides along.

Plain words: "deliver gallery delivery audit watch
delivery audit watch delivery audit watch delivery audit
watch delivery audit watch" names the deliver action;
"verify gallery delivery audit watch delivery audit watch
delivery audit watch delivery audit watch delivery audit
watch delivery" names the verify action. The plain-word
phrase is matched before the shorter earlier delivery
phrases, so it cannot be captured by a predecessor action,
and the earlier phrases still name their own actions
exactly. Plain words never inject a sender and never
authorize: a plain-word delivery plans only and publishes
nothing. Watch receipt, spec, prior delivery and clock
ride POST-only and never ride a query string.

## Inputs

- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
  — the PR #332 watch receipt, optionally as a wrapper or
  JSON text. It is hash-verified through the PR #332 watch
  verify path before anything is encoded from it. A
  tampered, kind-mismatched or otherwise unverifiable
  watch receipt is a named `rung_down` with reason
  `watch_receipt_unverifiable`: the sender is not called,
  no delivery is claimed, prior delivery state is carried
  forward in the receipt, and the classification is null
  rather than invented from unverified state. A missing
  watch receipt is the same named rung-down, never a
  silent empty delivery.
- `delivery_spec` — the sealed delivery spec: allowlisted
  channel (`webhook`, `email`, `chat`, `log`, `pager`) or
  an explicit target list, target reference, label,
  `min_severity`, bounded `max_attempts`,
  `cooldown_seconds`, and the `fixture` flag. The spec is
  sealed by hash into every receipt; a spec change
  against the caller-owned prior delivery is named
  `spec_changed`, never silently absorbed. Channels
  outside the allowlist refuse named. Raw target
  references are masked in reports and hashed into
  receipts: the raw target never appears in a receipt,
  an envelope proof, or a verify finding.
- `delivery_authorize` — strict boolean. Only exactly
  `True` authorizes an attempt; truthy strings, integers
  and containers refuse named and the sender is untouched.
  Authorize absent or `False` is `planned` with reason
  `not_authorized`: planned is not attempted is not
  received is not acked, and the receipt says so.
- `prior_delivery` — the caller-owned previous delivery
  receipt from this same slice, used for dedupe and
  cooldown. It is hash-verified through this slice's
  verify path before it is trusted; a forged or tampered
  prior refuses named rather than exempting a resend.
  There is no server-side dedupe store: state is
  caller-owned, receipt-only, and carried explicitly
  between calls.
- `delivery_now` — caller-owned integer epoch clock for
  cooldown arithmetic. The organ does not read a wall
  clock for delivery decisions, so replays are
  deterministic from the receipts alone.
- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`
  — for verify, the delivery receipt to re-derive,
  optionally wrapped or as JSON text. Supplying it to any
  other action refuses named; inapplicable inputs are
  refused, never silently ignored.

Secret-shaped or filesystem-path input in the watch
receipt, prior delivery, spec target or label refuses
named with no echo of the offending value. The refusal
names the field, never the secret.

## Classification and gating

A verified watch receipt is classified before encoding:
closed event names in fixed precedence, the primary
event, alert flag, severity re-derived from the event
severities (a `new_finding` carries its gated finding
severity), the snapshot summary (verdict, findings total,
dead-letter count, ack rate) and the watch digest. The
classification is sealed into the delivery receipt and
re-derived by verify; a rehashed receipt whose
classification disagrees with the cross-bound watch
receipt fails verify.

The sealed `min_severity` gate suppresses delivery below
the threshold with status `suppressed` and reason
`below_min_severity`; the sender is not called. The
standing `fixture_as_live` event is a forged claim: it
alarms every poll and is exempt from dedupe/cooldown
suppression, named `forged_dedupe_exempt` in the receipt,
because suppressing a forged live claim would hide
exactly the dishonesty the watch exists to surface. Every
other classification dedupes against the caller-owned
prior delivery: same dedupe key (watch hash + spec hash)
inside the sealed cooldown is `suppressed` with reason
`dedupe_cooldown`, and the same delivery after the
cooldown attempts again.

## Attempt algebra

Attempts happen only through a caller-injected sender
callable. There is no built-in send in the tool or the
endpoint: the tool/endpoint surface plans only, and an
authorized call with no sender injected is `rung_down`
with reason `no_sender_injected`, prior state carried,
never a send claim. Each attempt hands the sender one
envelope per target: kind
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-envelope/1`,
channel, target reference (to the sender only, never
sealed raw into the receipt), label, fixture flag, watch
hash, primary event, classification, and the standing
honesty flags `ack_is_not_fixed`, `deployed` and
`published` false.

Sender replies are ack, nack (retryable or not), fail, or
garbage; garbage is named, never coerced into an ack.
Retryable nacks retry up to the sealed `max_attempts`
bound and no further. Terminal statuses are closed:
`planned`, `suppressed`, `acked`, `partial`,
`dead_letter`, `failed`, `rung_down`. A multi-target
delivery where some targets ack and others exhaust is
`partial`, named as such, never rounded up to acked. A
non-retryable nack or exhausted retries is `dead_letter`.
A fixture sender that acks is `acked` with reason
`fixture_sender_ack_not_live`, `fixture` true and `live`
false: a fixture ack is never live proof.

Every attempt row is hash-chained: attempt hash over the
row, chain hash over the sequence, target statuses
derived from the terminal attempt per target. The receipt
kind is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
and its hash rides under `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash`.

## Verify

Verify is pure-read and re-derives rather than trusts: it
recomputes the receipt hash, the spec seal, the dedupe
key, the attempt chain and target statuses, the status /
reason algebra (a status outside the closed vocabulary,
or a reason inconsistent with the status, fails), the
severity gate, dedupe/cooldown consistency against the
sealed prior hash, and the forged-exempt flag against
the classification. Forged `deployed`, `published`,
`live` or `fixed` claims fail even when the receipt is
rehashed, because re-derivation disagrees with the claim.
An ack counted as fixed, a fixture counted as live, an
attempt outcome flipped after the fact, and a spec
threshold quietly tightened after delivery all fail
verify by name. When a watch receipt rides along, verify
cross-binds it: the watch must itself verify, its hash
must match the receipt's `watch_hash`, and the sealed
classification must equal the classification re-derived
from that watch receipt. A missing receipt is a named
`rung_down` verify, `valid` false, never clean.

Unkeyed sha256 here is consistency, not authenticity: a
hash proves a receipt is internally consistent and
unchanged since it was sealed, not who sealed it. A
rehashed forgery is caught only where re-derivation
disagrees, and no hash in this slice is a signature.

## Endpoint and register surface

Delivery is POST-only at the endpoint, in any casing;
the receipt and watch payloads in a query string refuse
named POST-only. Verify is GET pure-read with no payload
(a named rung-down) and POST with payloads. The endpoint
injects no sender, so an authorized endpoint delivery is
the named `no_sender_injected` rung-down, and a
non-boolean `delivery_authorize` at the endpoint refuses
400 before the kernel is reached. The register surface
names both actions MEM_READ, lists the receipt parameter
and the graph output
`render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`,
and the tool wrapper plans only for the same reason: no
sender crosses that surface either. Describe caps name
the allowlisted channels and closed statuses under this
slice's prefix, and the describe contract states the
honesty bounds in one place.

## Honesty bounds

- `deployed` and `published` are always false. Nothing in
  this slice deploys, publishes, schedules, persists or
  sends by itself.
- Ack is not fixed, not received-by-a-human, and not
  live. Fixture is never live. Encoded is not handed off
  is not received is not acked; each step is named in the
  receipt status rather than implied.
- A tampered watch is rung-down with the sender not
  called; a forged prior never exempts a resend; the
  `fixture_as_live` forged claim is the one standing
  dedupe exemption, and it is named, not silent.
- Secret and path input refuses with no echo. Raw
  targets are masked/hashed; only the injected sender
  sees a target reference, inside its envelope.
- Unkeyed sha256 is consistency, not authenticity.

## Tests

Six new tests in
`TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery`:
planned/acked/verify cross-bound with masked targets and
sealed kind; tampered watch rung-down with prior carried
and sender not called; strict authorize, allowlist and
secret/path refusal with no echo, forged prior refused;
severity gate, dedupe/cooldown and the fixture-as-live
forged exemption; retry, partial, dead-letter and fixture
algebra with verify on each; and verify forgery
(deployed/published/live/fixed, flipped attempt, tightened
spec, tampered cross-bound watch), plain words with
predecessor phrases intact, describe/register/endpoint
parity including POST-only delivery and GET pure-read
verify. Locally the new class passes 6/6, the new class
plus the neighbouring watch/audit/delivery classes pass
28/28, and the full `tests/test_world_render.py` passes
197/197 in the partial tree with endpoint dependencies
fetched. Exact-head measurement, Striker Breaker and
Merlin seam review on the exact head remain owed; queued
measurement is not green.
