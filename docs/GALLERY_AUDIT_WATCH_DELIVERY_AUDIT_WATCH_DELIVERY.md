# Gallery delivery audit watch delivery

`world_render` actions
`gallery_audit_watch_delivery_audit_watch_delivery` and
`gallery_audit_watch_delivery_audit_watch_delivery_verify`,
stacked on the gallery delivery audit-watch slice (PR #197,
itself stacked on PR #183). This successor delivers the
delivery-audit-watch events: hash-verified audit-watch events
are encoded for allowlisted channels and attempted only through
an injected sender seam. No new tool is registered, the census
is unchanged (1188 tools, 83 needs-brain), deployed and
published are always false, and nothing is sent, published or
deployed by the tool or endpoint surface.

## Why this slice exists

The delivery audit-watch answers "what changed in the delivery
audit since the last poll?" — baseline, no_change, new_finding,
finding_resolved, dead_letter_growth, ack_rate_drop,
fixture_as_live, recovered, rung_down. A watch receipt nobody
is notified about is only half a loop. This slice closes it the
same way the earlier gallery audit-watch delivery closed the
first watch: events are rendered per channel kind, encoded into
hash-bound envelopes, and attempted only when a caller injects
a sender and authorizes exactly. The canonical gallery chain
and the earlier watch-delivery chain are untouched; distinct
action names and receipt formats keep the two delivery loops
from ever being confused, and either can merge first.

## Input: hash-verified audit-watch receipt only

Delivery starts from a `gallery_delivery_audit_watch_receipt`
in the `world-gallery-audit-watch-delivery-audit-watch/1`
format. The receipt is re-derived with the audit-watch verify
before anything is encoded: hash, sealed spec, snapshot
consistency, deployed/published/delivery claims and the event
list itself must all recompute. A tampered or forged watch
receipt is refused by name and no envelope is encoded from
unverified audit-watch state. There is no path that invents an
event, a watch receipt or a channel.

## Policy, channels and masked targets

The allowlist policy is the established delivery policy shape:
1..8 channels from webhook/email/chat/log/pager, each with a
validated target, an enabled flag and a per-channel minimum
severity, plus a policy minimum severity, cooldown seconds
(0..86400), max attempts (1..5), retry backoff seconds
(0..3600) and a strict fixture bool. Unknown fields, duplicate
channel+target pairs, invalid targets and out-of-bound numbers
are refused by name, never clamped. Targets are masked
everywhere except the single envelope handed to the injected
sender: plans, receipts, outcomes, the report and the digest
carry only the masked form and the target hash, and verify
refuses a report carrying a raw target or an unmasked target
field. Renderers follow the per-kind map — webhook renders
JSON, email and chat plain text, log a plain line, pager a
short plain string — and every rendering names
deployed=false, published=false and ack-is-not-a-fix.

Event severities are sealed in the organ: fixture_as_live is
critical; dead_letter_growth and ack_rate_drop are high;
rung_down is medium; baseline, finding_resolved and recovered
are low; new_finding takes the highest severity among its
findings. A `no_change` event is quiet by name
(`quiet_no_change_no_delivery`) and encodes no envelope.
Events below the policy or channel minimum severity, and
disabled channels, are named decisions in the report, never
silent drops.

## Strict authorize and the injected sender seam

There is no built-in sender. The tool and endpoint surfaces
inject none, so delivery there is encode-only by name:
envelopes are planned, then suppressed with a named
`rung_down_no_sender_encode_only` receipt, and no external send
is claimed. Attempting delivery requires both an injected
sender callable (Python surface only) and `authorize` exactly
True as a bool: truthy strings, integers and lists are refused
before the sender is touched, and authorize false suppresses
every envelope as `unauthorized_encode_only` with the sender
idle. Plain words never authorize and never inject a sender.

Sender results are validated against the contract: status in
acked/nacked/failed/received/handed_off, evidence label live
or fixture, and a bounded secret-free provider reference.
Invalid results, sender exceptions and fixture-policy live
claims become named failures; secret-shaped sender detail is
withheld from receipts, never echoed. A fixture policy can
never produce a live ack: fixture evidence stays fixture in
every receipt, outcome and count.

## Dedupe, cooldown, bounded retry, dead-letter

Caller-owned prior delivery receipts (a previous report or its
receipt list) are hash-chain-verified before use. An envelope
already acked in the prior chain is duplicate-suppressed and
never re-sent; duplicate wins over cooldown. An envelope whose
cooldown key (event + channel + target hash) was attempted
inside the sealed cooldown window is cooldown-suppressed with
the sender idle. Retries are bounded by max_attempts with
exponential nominal backoff `retry_backoff_s * 2**(attempt-1)`
stamped from the injected clock and recorded in a retry plan;
nothing sleeps and no scheduler is claimed. Exhausted
nacked/failed attempts dead-letter by name. Partial delivery —
some envelopes delivered, some not — is a named state on the
report, not rounded up to success.

## Proof levels and honesty boundaries

Every step is a hash-chained receipt: planned, attempted,
handed_off, received, acked, nacked, failed, dead_letter or
suppressed, each bound to the envelope hash, dedupe and
cooldown keys, masked target, attempt, instant and proof
flags. Proof is a ladder and stays distinct: encoded is not
handed_off, handed_off is not received, received is not acked,
and only an acked receipt with handed_off and received proof
and a live evidence label under a non-fixture policy counts as
a live ack. Ack is never fixed: `ack_is_not_fixed` is pinned
true on every envelope, receipt and report. Deployed and
published are always false and publish status is
`not_published`; external-send, live-delivery, scheduler and
persistence claims are pinned false. Receipt and report hashes
are unkeyed sha256 consistency, not signatures and not
authenticity: they detect tampering against an anchored hash,
they do not prove a sender told the truth or that any external
system received anything beyond the sender's own label.

## Verify re-derives

`gallery_audit_watch_delivery_audit_watch_delivery_verify`
recomputes the report hash, refuses forged deployed/published/
external/live/scheduler/persistence claims and ack-as-fixed,
recomputes the receipt chain with proof-level and live-flag
consistency per receipt, re-derives envelope and rendered
hashes, refuses raw or unmasked targets, and recomputes
outcome counts, partial delivery and live/fixture ack counts.
When the audit-watch receipt and policy ride along, envelopes
are re-derived from them and must match hash for hash; a wrong
policy does not re-derive. Verify is a pure read.

## Plain words and endpoint parity

Plain words "deliver gallery delivery audit watch" name the
delivery (encode-only, as plain words never authorize) and
"verify gallery delivery audit watch delivery" names its
verify. The delivery-audit phrase is checked before the
generic watch and delivery branches so neighbouring phrases —
"watch gallery delivery audit", "deliver gallery audit watch",
"audit gallery audit watch delivery" — keep resolving exactly
as before.

On the endpoint, delivery is POST-only encode-only: GET
delivery is 405 in any casing, plain-word deliver on GET is
405, and policy/authorize/prior/report/watch-receipt payloads
are POST-only and never ride a query string. Verify is a pure
read on GET with the report payload POST-only, matching the
neighbouring delivery-verify surface. Authorize must be a
strict JSON bool on POST; a truthy string is refused 400.

## Recount and census

Recount is delta-derived and CI-unproven: +10 tests, +1,419
counted Python lines (+911 in `nomorals/`), exact-head
measurement dispatched and queued is not green. Census 1188/83
unchanged, no new tool. Local tests: the new class passes
10/10 in a stub-package harness alongside the neighbouring
gallery watch/delivery/audit classes; the full file result is
reported honestly in the packet. Owed: Striker Breaker and
Merlin seam clear on the exact head.

## Worked delivery sequence

A typical caller loop polls the delivery audit-watch, stores
each watch receipt, and hands a receipt with deliverable
events to this slice with an allowlist policy. A `baseline`
event encodes one envelope per routed channel at low severity;
a `no_change` event encodes none and is quiet by name. When a
later poll returns `new_finding` at high severity plus
`dead_letter_growth`, both events encode for channels whose
minimum severity admits them, and the decisions list names any
channel skipped for severity or disabled state. With no sender
injected — the tool and endpoint case — every envelope is
planned then suppressed as rung-down encode-only, and the
report claims no send. With an injected sender and exact
authorization, each envelope is attempted, the sender alone
sees the raw target, and receipts record handed_off, received
or acked proof exactly as reported. Re-delivering the same
watch receipt with the prior report riding along
duplicate-suppresses acked envelopes; re-delivering a new
watch receipt with the same event inside the cooldown window
cooldown-suppresses it. A sender that nacks twice then acks
inside the attempt bound leaves a retry plan with exponential
backoff instants; a sender that always fails dead-letters.
At no point does an ack become a fix, a fixture ack become
live, or an encode-only report become a delivery claim.

## Failure modes refused by name

Tampered audit-watch receipt: refused, does not re-derive, no
envelope encoded. Unknown channel, invalid target, duplicate
channel+target, unknown policy field, out-of-bound cooldown,
attempts or backoff, non-bool fixture: refused, never
clamped. Truthy non-bool authorize: refused before the sender
is touched. Non-callable sender: refused. Sender result
outside the status/evidence contract, secret-shaped provider
reference or detail: named failure or withheld detail, never
echoed. Fixture policy with a live sender label: refused as
fixture-as-live and dead-lettered at the bound. Prior delivery
chain with a broken hash link, forged proof or inconsistent
live flag: refused before dedupe or cooldown is computed.
Report with a raw target, unmasked target, forged
deployed/published/external/live/scheduler/persistence claim,
or counts that do not recompute: verify invalid. GET delivery
in any casing and plain-word deliver on GET: 405. Every
refusal names the field or claim; no refusal echoes a secret,
a raw target or a filesystem path.

## Relationship to neighbouring slices

The gallery audit-watch delivery slice delivers first-watch
events; the delivery audit audits that delivery; the delivery
audit-watch trends the audit; this slice delivers the trend.
Each layer only trusts evidence the previous layer can
re-derive, and each receipt format is distinct so evidence
from one loop cannot be replayed into another. A future audit
slice can audit this delivery report exactly as the earlier
delivery report is audited, and a future watch can trend that
audit; this slice deliberately stops at delivery plus verify.
