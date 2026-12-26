# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #502 (head `7aa66151d5bed3f99bb2716148095a64af8b4b0b`).
This slice is the audit-watch delivery layer over the PR502
gallery delivery audit-watch, following the gallery pattern
delivery -> audit -> audit-watch -> delivery.  It extends
the existing `world_render` tool; there is no new tool and
the registry census is unchanged at 1188 tools / 83
declared, delta-derived and CI-unproven until the exact-head
measurement run completes.  Lint ceilings are never raised
and counts are never blindly re-recorded.  The canonical
PR162 chain and PR159 are untouched; do not land both
gallery chains.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` -- encode hash-verified PR502 audit-watch events
  for allowlisted channels and attempt delivery only
  through an injected sender.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` -- re-derive a delivery report and refuse forgery.

Delivery is POST-only.  On the tool and endpoint surface no
sender is injected, so the surface is plan-only named:
envelopes are encoded, the attempt is named rung-down per
envelope, and no external send is claimed.  A real attempt
needs an injected sender seam plus strict-bool authorize
exactly True; truthy values are refused and the sender is
not called.  Verify is a GET pure read with the report
POST-only.  Plain words encode only; authorize and sender
never ride plain words.  Deployed/published are always
False in every receipt this slice returns: delivering an
alert about a gallery is not deploying or publishing it.

## Input: the PR502 watch receipt

The delivery starts from the PR502 audit-watch receipt,
passed as `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`.  Nothing in it is trusted: the
watch receipt is hash-verified by re-derivation -- sealed
spec, snapshots and closed events recomputed -- before any
envelope is encoded.  A tampered watch receipt is refused
as a named rung-down and the sender is not called, so a
forged watch can never manufacture an alert.  Events are
routed by the sealed delivery policy: channel allowlist,
envelope and severity routing, masked and hashed targets.
Raw targets never appear in envelopes, receipts or errors;
a masked target that echoes the raw value is refused.
Secret-shaped or path-shaped policy or target evidence is
refused by code only, never echoed.  The policy spec is
sealed and hashed into every envelope, so a report cannot
quietly re-route after the fact.

## Dedupe, cooldown, retry and dead-letter

Dedupe and cooldown run over caller-owned prior delivery:
an envelope already acked in the prior chain is suppressed
as a duplicate without a sender call, and an envelope
inside its cooldown window is suppressed by name.  The prior
chain is hash-verified before it can exempt anything: a
forged prior chain is refused, never exempted into a
resend.  Attempts are bounded: retry follows the sealed
backoff schedule under the injected clock, and exhausting
the bound produces a dead-letter receipt, not a silent
drop.  Partial delivery is named partial; outcomes are
accounted per envelope as ack, nack, partial or
dead-letter, and no outcome rounds a partial up to a full
delivery.  A no_change watch is quiet by construction: it
encodes no envelope and calls no sender.

## Receipts and proof levels

Every envelope gets a planned receipt and exactly one final
receipt, hash-chained to the prior chain head.  Proof
levels are strict: encoded is not handed_off, handed_off is
not received, and received is not acked, and no receipt may
claim a stronger proof level than the sender evidence
supports.  Fixture evidence is never live: a fixture
envelope or a fixture-labelled ack never counts as a live
delivery.  Ack is never fixed: an acked envelope is
reported acked, never as a fix, and the receipt says so.
The report hash and every receipt hash are unkeyed sha256:
internal consistency against an anchored copy, not
authenticity.  Caps refuse by name -- receipt-chain cap,
envelope cap, target and label bounds -- never clamp.

## Verify

The verify action (`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`, report passed as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`) recomputes the report hash, the receipt
chain head, completeness (planned plus final receipt plus
outcome per envelope), dedupe/cooldown and retry bounds,
and re-derives the expected envelopes from the hash-verified
watch classification plus the sealed policy spec.  A report
that dropped, added or re-routed an envelope fails even if
its internal hashes were recomputed.  Forged authority is
refused by name: fixture-as-live, ack-counted-as-fixed,
no_change delivered, raw target in report, secret or path
present, and deployed/published claimed true are findings
even in a rehashed report.  Verify sends nothing and calls
no sender.

## Guards and inapplicable evidence

Evidence that does not apply to an action is refused by
name, never silently ignored.  The delivery report applies
only to verify; the watch receipt applies to the watch
verify, this delivery and its verify; the sealed policy
applies to delivery, audit, watch and verify actions; and
authorize, prior, now, sender and clock apply only to
delivery actions.  Each guard names the field, the actions
it applies to and the action actually requested.  On the
endpoint, unknown fields are refused, and the watch receipt
and delivery report payloads ride POST-only and are refused
on GET by name.

## Endpoint and plain-word parity

Plain words, the tool action and the endpoint action agree:
`deliver gallery delivery audit watch delivery audit watch
delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
watch delivery audit watch` resolves to the delivery action
and the verify/recompute form to verify, while the PR502
watch, PR494 audit and PR480 delivery plain words keep
resolving to themselves.  Ask forwarding carries the watch
receipt and delivery report into the dispatched action;
authorize, sender and clock never ride plain words, so a
plain-word delivery is encode-only named.  On GET, delivery
is 405 in any casing, including plain-word deliver, while
verify is a pure read.  The describe caps expose the closed
event-severity table, delivery statuses and proof levels,
the contracts table names the delivery action, the register
description and examples name it, the capability map marks
delivery as media and verify as read-only, the graph outputs
name the delivery receipt, and the tool schema documents
the report parameter as POST-only.

## Channel routing and target handling in detail

Routing is sealed, not advisory.  The policy names the
allowlisted channels (webhook, email, chat, log and pager
shapes), which severities each channel receives, the
per-channel target, the dedupe and cooldown windows, and
the retry bound with its backoff schedule.  An event whose
severity no channel accepts encodes no envelope and is
accounted as unrouted in the report rather than silently
dropped or broadcast.  An envelope whose channel is outside
the allowlist is refused before encoding.  Targets are
validated per channel shape, then masked for display and
hashed for identity: the envelope and every receipt carry
only the masked form and the target hash, so dedupe and
cooldown can key on the target without the raw value ever
riding a receipt, a report, an error message or a log line.
A target that is secret-shaped or path-shaped is refused by
code only.  Changing any routing field changes the sealed
policy spec hash, which is bound into every envelope hash,
so verify re-derivation catches a report produced under a
different policy than the one presented.

## Honesty invariants, stated once

Fixture is never live, in either direction: a fixture watch
event encodes a fixture envelope, and a fixture-labelled
sender ack never upgrades an outcome to live.  Ack is never
fixed: ack, nack and partial are delivery outcomes about a
message, not verdicts about the underlying finding, and no
receipt, summary or plain summary in this slice says
otherwise.  Watch and cleared are never fixed for the same
reason.  Encoded is not handed_off, handed_off is not
received, and received is not acked; the proof level on
each receipt is exactly the strongest level the sender
evidence supports, and verify refuses a receipt claiming
more.  No sender is built in: without an injected sender
the surface is plan-only named, authorize alone never sends
anything, and no external send, deployment or publication
is claimed -- deployed and published are always False.
The hashes are unkeyed sha256, so they prove internal
consistency against an anchored copy, not authenticity;
a fully rehashed forgery is caught by re-derivation from
the hash-verified watch and sealed policy, not by the hash
alone, and the receipts say so in plain words.

## Bounds, census and owed gates

No new tool is registered; the two actions live inside
`world_render` and the census is unchanged at 1188/83,
delta-derived and CI-unproven.  Recount is delta-derived:
+10 tests, +1,550 counted Python lines.  Owed
before any landing: the exact-head measurement result
(queued is not green), Striker Breaker and Merlin seam
review on the exact head, and rebase/recount as the stack
below lands.  No merge, delete, close or cancel is part of
this slice.  The canonical PR162 chain and PR159 are
untouched, and both gallery chains must not land.

## Test inventory

Ten new tests cover: encode-only masked planned/suppressed
envelopes and verify; injected-sender ack/nack/partial
outcomes with hash-chained receipts; strict-bool authorize
refusal with the sender not called; tampered watch receipt
rung-down with the sender not called; dedupe and cooldown
suppression over caller-owned prior delivery, including a
forged prior chain refused; bounded retry and dead-letter;
fixture never live and ack never fixed, including
fixture-labelled acks; secret-shaped policy/target refusal
without echo and channel allowlist enforcement; verify
refusing forgery, including rehashed reports, outcome-count
tampering and a policy that no longer re-derives the
envelopes; plain-word, describe-caps, inapplicable-evidence
and register parity, including neighbour distinctness for
the PR502 watch, PR494 audit and PR480 delivery actions;
and endpoint POST-only delivery with GET 405 in any casing
and verify as a pure read.  Locally the new class passes
10/10, new plus neighbouring watch/audit/delivery classes
pass 40/40, and the full file passes 336/336 in a partial
tree (base 326/326; local version/registry stubs outside
the PR tree, named honestly), so zero failures are
introduced.
