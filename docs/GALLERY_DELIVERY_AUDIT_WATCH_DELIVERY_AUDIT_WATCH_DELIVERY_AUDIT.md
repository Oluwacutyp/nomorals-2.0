# Gallery delivery audit-watch delivery audit-watch delivery audit

Successor slice stacked on PR #229 (gallery delivery audit-watch
delivery audit-watch delivery, head
`3f89d516c7d5e38c4715c32cd24f6834c266017e`, itself stacked on
PR #222). PR #229 added the delivery seam over a hash-verified
audit-watch delivery-audit-watch receipt: allowlisted channels with
masked hashed targets, a sealed spec, strict-bool authorize,
caller-owned dedupe/cooldown with the standing `fixture_as_live`
forged claim exempt, hash-chained ack/nack/partial/dead-letter
attempt receipts, attempted only through a caller-injected sender
(the tool and endpoint surfaces plan only, named planned/rung_down),
and a verify action that re-derives the delivery receipt pure-read.
This slice is the read-only delivery audit over a caller-owned
sequence of those delivery receipts: it recomputes every hash chain,
re-derives the expected envelopes, checks ack/nack/partial/
dead-letter completeness and dedupe/cooldown honesty, and issues a
hash-bound audit receipt that its own verify action re-derives
(re-auditing when the receipts ride along). No sender is called, no
socket is opened, and nothing is sent, fixed, deployed, or published
by auditing a delivery.

Two actions on the existing `world_render` tool (no new tool, census
1188 tools / 83 needs-brain unchanged):

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify`

Receipt kind:
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`.
Envelope kind re-derived:
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-envelope/1`.

## What one audit does

The caller supplies a sequence of PR #229 delivery receipts as
`delivery_audit_watch_delivery_audit_watch_delivery_receipts` — a
list, a single receipt, a deliver-result wrapper, or JSON text of any
of those, at most 50 receipts; an over-cap sequence refuses named,
never truncated. Two optional cross-bindings ride along: a prior
anchor in the shared `prior_delivery` parameter (the caller's
previous delivery receipt of this slice, hash-verified before it is
trusted as the chain anchor) and the delivery-audit-watch
delivery-audit-watch receipt the deliveries claim to deliver, in
`delivery_audit_watch_delivery_audit_watch_receipt`. An empty
sequence is a named `rung_down` with `valid: false`, never a clean
audit of nothing.

The audit is pure-read. It never calls a sender, never retries a
delivery, never fixes a finding, and never deploys or publishes
anything. Its output is a verdict (`clean`, `warnings`, `failed`, or
`critical`), a closed-vocabulary findings list with severities,
status and severity counts, attempts checked, the expected envelope
hashes per receipt, and a hash-bound audit receipt under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
with its hash in
`delivery_audit_watch_delivery_audit_watch_delivery_audit_hash`.
`live`, `deployed`, and `published` are always false and
`publish_status` is always `not_published`, on the audit result, on
the audit receipt, and on every verify result.

## Hash-chain recomputation

Every hash in every receipt is recomputed from its core, not trusted
as recorded:

- The delivery hash
  (`delivery_audit_watch_delivery_audit_watch_delivery_hash`)
  recomputes from the receipt core; a mismatch is
  `delivery_hash_mismatch`.
- The sealed spec hash recomputes from the spec core
  (`spec_seal_mismatch`), and the spec shape itself is checked:
  allowlisted channels only (`webhook`, `email`, `chat`, `log`,
  `pager`), target hashes in sha256 shape, bounded label,
  `min_severity` in the severity vocabulary, `max_attempts` and
  `cooldown_seconds` inside their sealed bounds, retry delays
  matching the sealed plan, and the fixture flag a strict boolean
  that matches the receipt-level fixture flag.
- Each attempt row's hash recomputes from its row core, the rows
  chain through `prev_attempt_hash` from the seed binding the dedupe
  key and the prior delivery hash, and the receipt-level
  `attempt_chain_hash` must equal the final row hash. Sequence gaps,
  attempts after a terminal outcome, missing retries, and retry
  bound violations are each named findings.
- The dedupe key re-derives from the watch hash plus the spec hash,
  and the watch hash itself must be a sha256 digest binding the
  audit-watch receipt.

Unkeyed sha256 hashes prove consistency, never authenticity: a
rehashed forgery is caught only where re-derivation disagrees with
the forged claim, and no hash in this slice is a signature. The
audit says so in its proof string, and a receipt claiming signed,
authenticated, live-proven, or external-send authority is a critical
`forged_authority_claim` finding.

## Expected envelopes, re-derived

For every attempt row the audit re-derives the expected envelope
from the sealed spec and the classification — from the hash-verified
watch receipt's re-derived classification when that receipt rides
along, otherwise from the receipt's own classification, which is
itself checked against the closed event vocabulary, fixed primary
precedence, alert derivation, severity derivation (a `new_finding`
event carries its gated finding severity), and the
`fixture_as_live` / forged-claim / rung-down flags. The expected
envelope binds the channel, the sealed target hash (raw target
references never ride a receipt, so envelopes bind hashes only and
nothing raw is ever echoed), the label, the fixture flag, the watch
hash, the primary event and event list, the severity, the alert and
`fixture_as_live` flags, the snapshot verdict, dead-letter count,
and ack rate, the watch digest, the attempt number and target index,
and the dedupe key, and it carries `deployed: false`,
`published: false`, and `ack_is_not_fixed: true`. Only the envelope
hashes are recorded in the audit receipt, per receipt index, so a
later verify re-auditing the same sequence must reproduce them
exactly.

When the watch receipt rides along it is hash-verified first. A
verified watch cross-binds every receipt: the receipt watch hash
must bind that watch receipt (`watch_binding_mismatch`) and the
receipt classification must re-derive from it
(`classification_mismatch`). An unverifiable supplied watch is
itself a finding on any receipt that was not `rung_down`, because a
delivery that proceeded against an unverifiable watch claimed more
than the seam allows.

## Ack/nack/partial/dead-letter completeness

The audit checks each receipt against the seam's status algebra, not
just its hashes. Status and reason must both be inside their closed
vocabularies and consistent with each other. Attempted statuses must
carry attempts; unattempted statuses (planned, suppressed,
rung_down) must carry none. Per-target attempt sequences must be
complete: a target that acked or partially delivered stops there, a
retryable nack or failure retries up to the sealed bound, a
permanent nack or exhausted retry is `dead_letter` and a dead-letter
without exhaustion is named. The recorded per-target statuses must
re-derive from the attempt rows, and the overall status must
re-derive from the target statuses: `acked` only when every target
acked, `partial` when some target acked or partially delivered and
another did not, `dead_letter` when every target dead-lettered,
`failed` otherwise. The severity gate is checked too: a delivery
attempted below the sealed `min_severity` gate, or suppressed
without a cause the prior receipt establishes, is a finding, as is
an authorized flag inconsistent with the recorded status. Ack
reference hashes must be in sha256 shape; the raw ack reference
never appears.

## Dedupe, cooldown, and the forged-claim exemption

Across the audited sequence the audit checks the caller-owned
dedupe/cooldown contract the seam claims to enforce. Each receipt
must bind its predecessor through `prior_delivery_hash` (the prior
anchor, when supplied, anchors the first receipt), a spec change
against the prior must be marked in `spec_changed`, `delivery_now`
must not regress, and the same delivery hash appearing twice is a
duplicate finding. A repeat of the same dedupe key inside the sealed
cooldown after an acked, partial, planned, or attempted prior must
have been suppressed; delivering again anyway is a
`dedupe_cooldown_violation`.

One claim is exempt, exactly as in the seam: the standing
`fixture_as_live` forged claim alarms on every poll and is never
deduped away, so a forged-exempt repeat inside cooldown is not a
violation, and the receipt's `forged_dedupe_exempt` flag must match
the classification. The converse is critical: suppressing a
fixture-as-live forged claim, or claiming the exemption where no
forged claim stands, is named — `forged_claim_suppressed` is a
critical finding, because silencing a forged live claim is the one
dedupe outcome this organ must never bless. A `rung_down` receipt
must carry its prior delivery hash forward honestly; a carried hash
that does not match the bound prior is named.

## Critical honesty findings

The findings vocabulary is closed, with severities assigned in the
kernel and re-checked by verify. Critical findings are claims this
organ can never make true:

- `deployed_claim_forged`, `published_claim_forged`, and
  `publish_status_claim_forged` — a receipt claiming deployment or
  publication; an ack is not a host receipt.
- `live_claim_forged` and `fixture_as_live` — a receipt claiming
  live delivery, above all a fixture delivery claimed live; a
  fixture sender's ack is never live delivery, and a fixture receipt
  whose reason claims a non-fixture outcome is named the same way.
- `ack_as_fixed_claim` — any fixed/resolved claim riding the receipt
  or an envelope asserting `ack_is_not_fixed: false`; ack is the
  sender's claim that a message landed, never that a finding is
  fixed.
- `forged_claim_suppressed` and `forged_authority_claim`, as above.

High findings cover the hash-chain, completeness, dedupe, envelope,
classification, and watch-binding breaks; medium and low findings
cover drift that does not forge a claim, such as unknown fields
(named, never ignored), an unmarked spec change, a `delivery_now`
regression, retry-delay drift, a carried-prior mismatch, and an
ack-reference hash shape problem. The verdict derives from the
severity counts alone: any critical is `critical`, else any high is
`failed`, else any medium or low is `warnings`, else `clean`;
`valid` holds exactly for `clean` and `warnings`.

## Secret and path refusal, no echo

Secret- or path-shaped input — anywhere in the receipts sequence,
the prior anchor, the watch receipt, or the audit receipt under
verify — refuses before any finding can quote caller text back, and
the refusal names the field without echoing the offending value.
Tests poison a receipt with an API-key-shaped field and a
filesystem-path label and assert neither value appears anywhere in
the refusal. Raw target references and ack references likewise never
appear in audit output; only their sealed hashes do.

## Verify re-derives, pure-read

`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify`
re-derives an audit receipt of this slice without calling any
sender: the audit hash recomputes from the receipt core, every
finding code must be inside the closed vocabulary with its assigned
severity, the severity counts must recount from the findings, the
verdict and valid flag must re-derive from those counts, and the
honesty fields must be exactly false / `not_published`. When the
audited receipts ride along (with the same optional prior anchor and
watch cross-binding), verify re-runs the whole audit and compares
hashes; a re-audit over different receipts is a
`reaudit_hash_mismatch`. Rehashing a forged audit receipt does not
save it: a forged verdict, a forged deployed/live flag, or a finding
outside the vocabulary each fail re-derivation by name. A missing
audit receipt is a named `rung_down` with `valid: false`, never a
clean verify, and a receipt of the wrong kind refuses named with the
action that issues it.

## Surfaces

Plain words: "audit gallery delivery audit watch delivery audit
watch delivery receipts" names the audit and "verify gallery
delivery audit watch delivery audit watch delivery audit receipts"
names the verify; receipts and watch ride POST-only and no sender is
called by plain words. Earlier phrases keep their actions: "deliver
gallery delivery audit watch delivery audit watch" still delivers
the audit-watch delivery-audit-watch receipt, "verify gallery
delivery audit watch delivery audit watch delivery" still verifies
that delivery, and "audit gallery delivery audit watch delivery
receipts" still audits the previous slice's receipts. Describe lists
both actions, the contract, and the receipts/finding-code caps.
Register parity: both actions are `MEM_READ`, the two new parameters
and the graph output are declared, and the tool function audits from
JSON strings. Endpoint parity: POST audit and verify re-derive over
HTTP; GET audit and verify are pure-read and return the named
`rung_down` rung with no payload; GET delivery and every payload
parameter on GET refuse as POST-only and never ride a query string,
so delivery itself stays POST-only and plans only on that surface —
no sender is injected, ack is not fixed, and a fixture is never
live. Inapplicable parameters refuse named on every other action,
never silently ignored: the receipts parameter applies only to this
slice's audit and verify, the audit-receipt parameter only to its
verify, and the watch-receipt and shared prior-delivery parameters
gained exactly these two actions.

## Tests and counts

Seven tests cover clean acked/partial/dead-letter audit and verify
(including wrapped and JSON-text receipt forms, planned, rung-down,
and suppressed receipts, and the empty-sequence rung), hash-chain
and envelope tamper findings, dedupe/cooldown with the forged-claim
exemption, fixture-as-live / ack-as-fixed / forged deployed-published
criticals, secret/path refusal with no echo plus inapplicable
parameters, verify forgery re-derivation and re-audit mismatch, and
plain-words/describe/register/endpoint parity (POST audit and
verify, GET pure-read audit and verify, GET deliver and payload
refusal). Counts are delta-derived and CI-unproven until exact-head
measurement: 61,296 test functions (+7 over PR #229's 61,289),
census unchanged at 1188 tools / 83 needs-brain, no new tool. Owed
gates on the exact head: registry measurement, Striker Breaker, and
Merlin seam. No merge, delete, close, or cancel is performed by this
slice; PR #159 and PR #162 are untouched.
