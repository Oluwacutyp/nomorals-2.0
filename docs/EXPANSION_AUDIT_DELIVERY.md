# Expansion audit delivery: sealed packet to delivered receipt

This document describes the delivery layer stacked on the expansion
audit layer (PR #919, itself stacked on the expansion planner
PR #902). The audit layer could audit a plan receipt, seal the
findings into a masked packet, dispatch that packet through an
injected sender, and record an acknowledgement. What it could not
do is answer the next question in the chain with the same rigour:
was the sealed packet actually delivered, to the party it was
sealed for, exactly once within a sane window, and can that claim
be re-verified later from the receipt alone? Delivery is that
layer. It adds three actions to the existing `expansion_planner`
organ — `deliver_audit`, `verify_delivery`, and `ack_delivery` —
on the existing registry tool and the existing
`GET`/`POST /v1/devon/expansion-planner` route. No new tool and no
new route are registered, so the registry census (1189 tools, 83
needs_brain) and every lint ceiling are unchanged by construction,
exactly as the audit layer left them.

The honesty posture is inherited and extended, never relaxed. A
plan is not bytes. A fixture is not live. An acknowledgement is
not a fix. And now, stated as a first-class flag on every delivery
and ack receipt: delivery is not a fix either. `delivered: true`
is transport evidence — a sender strictly accepted a sealed
envelope for a masked recipient. It says nothing about whether
the findings inside the packet were remediated, whether the
departments in the plan were built, or whether anything is live.
Every delivery receipt therefore carries `fixed: false`,
`ack_is_fix: false`, `delivery_is_fix: false`, `live: false`,
`built: false`, `plan_is_bytes: false`, and `silent_skips: 0`,
and carries the packet's `remediation_owed` list forward verbatim
with `remediation_still_owed` computed from it. A delivered packet
with critical findings is a delivered packet with critical
findings; the delivery layer's job is to make that sentence
provable, not to soften it.

## Why delivery is a separate layer from dispatch

Dispatch and delivery answer different questions and fail in
different ways. Dispatch (the audit layer) starts from a plan
receipt, audits it, seals the findings, and optionally hands the
packet to an injected sender in the same call. Delivery starts
from an already-sealed packet — possibly sealed in an earlier
process, by a different caller, at an earlier time — and must
re-establish trust in that packet before sending anything: the
seal is recomputed, the honesty flags are re-checked, the
recipient the caller names now must mask to the recipient the
packet was sealed for then, and if a dispatch receipt is supplied
its hash, packet hash, dedupe key, and strict `sent` flag must
all line up with the packet being delivered. Collapsing the two
would let a caller skip the audit and hand delivery an arbitrary
packet, or skip the seal check because "dispatch already checked
it". Neither shortcut is available: delivery trusts nothing it
cannot recompute. That separation is also what makes the chain
auditable end to end — plan receipt, audit receipt, sealed
packet, dispatch receipt, delivery receipt, ack receipt — with
each link hash-bound to the previous one and each link stating
its claims at their true proof level.

## Action: deliver_audit

`deliver_audit` takes a sealed `packet`, an optional `recipient`,
an injected `sender` (Python surface only), `prior_deliveries`
for dedupe, `cooldown_seconds`, `now`, a strict-boolean `fixture`
flag, and an optional `dispatch_receipt`. The checks run in an
order chosen so that nothing is sent on the strength of an
unverified claim:

1. `fixture` must be a strict boolean. `1`, `"true"`, and `"yes"`
   are refused as bad input, never coerced. Booleans in this
   organ are exactly `bool`, on every flag, in both directions.
2. The packet seal is recomputed with `verify_audit_packet`. A
   tampered packet — any field changed after sealing, including
   flipping `fixed` to true — fails the hash and delivery is
   refused with the critical codes named. There is no
   deliver-anyway path.
3. A fixture packet presented without `fixture: true` is refused:
   a packet sealed in a fixture run cannot be laundered into a
   live delivery by omitting the flag at delivery time. A packet
   whose `fixture` flag is not a strict boolean is refused too.
4. The packet must carry a masked recipient. If the caller also
   names a `recipient`, it is masked with the same masking rule
   as dispatch and must equal the packet's `recipient_masked`;
   delivering a packet to a different party than it was sealed
   for is refused. The raw recipient never enters the envelope,
   the packet, or the receipt — the injected sender sees only
   the masked label and owns routing, so this organ cannot leak
   an address even if a caller passes one. Secret-bearing
   recipient input is refused without echo, as everywhere in the
   organ.
5. If a `dispatch_receipt` is supplied, its `receipt_hash` is
   recomputed, its embedded packet hash must equal this packet's
   hash, its `dedupe_key` must equal the packet's, and its `sent`
   flag must be a strict boolean. A forged dispatch receipt —
   for example one edited to claim `sent: true` after a
   receipt-only dispatch — fails the hash and delivery is
   refused. The verified `dispatch_sent` value is recorded on
   the delivery receipt, so the chain shows whether dispatch
   already sent, without delivery having to trust the claim.
6. Dedupe runs against caller-owned `prior_deliveries`, the same
   ownership model as `prior_dispatches`: the organ stores no
   history. The `delivery_key` is a hash of the packet hash, the
   masked recipient, and the delivery kind, so the same packet
   to the same masked party always keys identically and a
   different packet or party never collides. A prior entry with
   the same key counts only if its `delivered` flag is strictly
   `True`; a non-strict prior flag (`"yes"`, `1`) is refused as
   unusable dedupe evidence rather than guessed at. A delivered
   prior inside the cooldown window suppresses the delivery with
   `duplicate_within_cooldown` and the sender is not called. A
   delivered prior without usable clock evidence — no `now`, or
   a missing/non-numeric/boolean `delivered_at` — suppresses
   with `duplicate_without_clock_evidence`: when the organ
   cannot prove the cooldown has elapsed, it does not send.
   After the cooldown the same packet may be delivered again,
   because a reminder after an hour is coordination while the
   same packet every minute is spam. `cooldown_seconds` is
   capped at 86400 and a boolean cooldown is refused.
7. Only then, and only through the injected sender, is anything
   sent. No sender means `sealed_not_delivered_no_sender` and
   `delivered: false` — which is the only possible outcome on
   the registry and HTTP surfaces, where no callable can be
   injected, so those surfaces are receipt-only by construction.
   A non-callable sender is bad input. A fixture delivery (or a
   fixture packet delivered as fixture) exercises seal, mask,
   and dedupe checks but never calls the sender, returning
   `fixture_sealed_not_delivered`; fixture therefore cannot pose
   as a live delivery in any log or receipt. That is the
   delivery-side half of fixture≠live, mirroring dispatch.

Sender acceptance is strict, identical in spirit to dispatch:
the sender must return exactly `True`, or a dict whose
`accepted` is exactly `True`, or a dict whose `delivered` is
exactly `True`. Truthy strings, `1`, and `{"accepted": "yes"}`
are not acceptance and produce `sender_did_not_accept` with
`delivered: false`. A sender that raises is named by exception
type in `sender_error` and is not delivered; the exception
message is not echoed, because sender errors can carry addresses
or credentials and this organ does not relay them. The envelope
handed to the sender contains the delivery kind, the masked
recipient, the `delivery_key`, and the sealed packet — nothing
raw, nothing secret, and nothing the sender needs to trust
without being able to recompute the packet seal itself.

The delivery receipt records `status`, `delivered` (and `sent`
mirroring it, so dispatch-shaped consumers read the same truth),
`sender_error`, `suppressed_reason`, `recipient_masked`,
`packet_hash`, `dedupe_key`, `delivery_key`, `dispatch_sent`,
`delivered_at` (only when actually delivered; a suppressed,
fixture, or no-sender receipt never fabricates a timestamp),
`cooldown_seconds`, `remediation_owed`,
`remediation_still_owed`, `fixture`, and the honesty flags
above, all sealed under `receipt_hash` like every receipt in the
organ. Statuses are a closed vocabulary:
`delivered_sender_accepted`, `sender_did_not_accept`,
`sealed_not_delivered_no_sender`, `fixture_sealed_not_delivered`,
and `suppressed_duplicate`. A consumer never has to guess whether
some novel status string means delivered; only
`delivered_sender_accepted` pairs with `delivered: true`, and
`verify_delivery` enforces that pairing.

## Action: verify_delivery

`verify_delivery` re-verifies a delivery receipt from the receipt
alone, trusting nothing in it except what the hash covers. It
recomputes `receipt_hash` over the receipt body, checks the
`kind` is actually a delivery receipt, and requires every
honesty and outcome flag — `delivered`, `sent`, `fixture`,
`fixed`, `ack_is_fix`, `delivery_is_fix`, `live`, `built`,
`plan_is_bytes` — to be a strict boolean, naming each non-strict
flag as its own critical code (`delivered_not_strict_bool`, and
so on). Claim inflation is critical even if the hash were
re-sealed by a forger who knows the format: `fixed: true` is
`delivery_claims_fixed`, `ack_is_fix: true` is
`ack_claimed_as_fix`, `delivery_is_fix: true` is
`delivery_claimed_as_fix`, any `live`/`built` claim is critical,
a fixture receipt claiming `delivered: true` is
`fixture_claimed_delivered_live`, `delivered: true` without the
`delivered_sender_accepted` status is
`delivered_without_sender_acceptance`, `delivered` and `sent`
disagreeing is critical, non-zero `silent_skips` is critical,
and a missing or malformed `packet_hash` is critical because a
delivery receipt that cannot name its packet proves nothing. The
verdict returns `valid`, the critical list, the packet hash, and
the delivered claim as a strict boolean, with `fixed: false` and
friends restated. Verification is pure and local; it is the
function a later remediation, audit, or breaker pass calls before
believing any delivery claim, and it is the gate `ack_delivery`
runs before recording an acknowledgement.

## Action: ack_delivery

`ack_delivery` records that a named party acknowledged a verified
delivery receipt. It requires `acknowledged` as a strict
boolean, runs `verify_delivery` first, and refuses to ack an
invalid or tampered delivery receipt with the critical codes
named — an ack cannot be used to launder a forged delivery into
a believed one. The acknowledger is masked exactly like a
recipient, and the raw name never enters the receipt. The ack
receipt carries the packet hash, delivery key, the verified
`delivered` value, `acknowledged` as given, the masked
acknowledger, `fixed: false`, `ack_is_fix: false`,
`delivery_is_fix: false`, the delivery receipt's
`remediation_owed` verbatim, `remediation_still_owed`, and a
`next` field that says the quiet part out loud: remediation
receipts are owed and delivery plus ack close nothing. This is
the ack≠fixed rule at the end of the longest chain the organ can
currently prove: plan, audit, seal, dispatch, delivery, ack —
and still nothing is fixed until a new plan or remediation
receipt audits clean. Attention is evidence about attention;
transport is evidence about transport; neither is evidence about
the state of the system, and the receipts keep those categories
separate on purpose.

## Surfaces

- Python: `expansion_planner(action="deliver_audit" |
  "verify_delivery" | "ack_delivery", ...)`, plus the direct
  functions `deliver_audit`, `verify_delivery`, and
  `ack_delivery`. Only the Python surface can inject a sender,
  because a callable is not serializable and should not be.
- Registry tool: the existing `expansion_planner` tool gains the
  three actions and the `prior_deliveries`, `delivery_receipt`,
  and `dispatch_receipt` parameters. No sender parameter exists
  there, so registry delivery is receipt-only by construction,
  exactly like registry dispatch.
- HTTP: `GET`/`POST /v1/devon/expansion-planner` passes the same
  parameters through on the existing route. Caps, secret
  refusals, mask matching, and strict-boolean checks live in the
  organ, never clamped or coerced in the handler. A string
  `"true"` arriving over JSON for `fixture` or `acknowledged` is
  refused by the organ, which is the correct outcome: transports
  that cannot carry booleans faithfully should fail loudly
  rather than guess.
- Plain words: queries containing "audit" and "deliver" route to
  `deliver_audit`, with "verify" selecting `verify_delivery` and
  an ack/acknowledge word selecting `ack_delivery`, ahead of the
  older audit routing. The ack match requires a word boundary
  (" ack" or "acknowledg"), because "packet" contains "ack" and
  "deliver the expansion audit packet" must not be misread as an
  acknowledgement — a routing collision the delivery tests pin.

## What this layer does not do

It does not build departments, birth tools, run live tasks, send
messages on its own, store delivery history (callers own
`prior_deliveries`, the same way they own prior dispatches and
prior receipts), retry a failed sender, or mark anything fixed.
It does not raise the census, add routes, or touch lint
ceilings. Its entire output is receipts about transport — which
is exactly the layer a sealed audit packet needs before its
findings can be treated as communicated: proof that the packet
delivered is the packet that was sealed, that it went to the
masked party it was sealed for, once within the cooldown, through
a sender that strictly accepted it, with fixture runs never
counting as live, and with the acknowledgement recorded as
attention rather than repair. The next honest layers remain what
they were: remediation receipts that audit clean, tool-births
graduating on live proof, and departments actually built — each
of which will need its own receipts, at its own proof level,
instead of borrowing credibility from delivery.
