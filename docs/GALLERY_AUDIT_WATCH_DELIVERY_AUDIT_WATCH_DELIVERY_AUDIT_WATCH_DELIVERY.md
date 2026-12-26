# Gallery delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #235
(`76629e7ef723ff3badcbe098d566a32c7b149853`, itself stacked on
PR #221; the canonical PR #162 -> #174 -> #179 chain and PR #159
are untouched). This slice adds the injected-sender delivery of
delivery-audit-watch receipts, plus its verify, inside the
existing `world_render` organ. The registry census is unchanged
(1188 tools / 83 departments, delta-derived and CI-unproven until
exact-head measurement lands): no new tool is registered, only
actions inside `world_render`.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` | POST-only delivery | only via injected sender |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` | pure read | nothing |

Delivery consumes a hash-verified delivery-audit-watch receipt as
`gallery_delivery_audit_watch_delivery_audit_watch_receipt` and a
sealed channel policy as `gallery_watch_delivery_policy`, and
emits a delivery report in format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
with hash-chained receipts in format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1`.
Verify consumes the report as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_report`
and, with the watch receipt and policy, re-derives the envelope
set exactly.

## Hash-verified watch receipt; tamper rung-downs

The watch receipt must re-derive under the PR #235 verify before
anything is encoded: format, watch hash, sealed spec, snapshot
consistency, event re-derivation, and the deployed/published/
ack claims. A tampered watch receipt — a snapshot count edited, a
claim forged, an event rewritten — refuses as a named rung-down
(`rung_down: true`, `sender_called: false`) before any envelope
is built, and the injected sender is never called. Delivery is
never encoded from unverified watch state. The same rung-down
shape covers a forged prior delivery chain and an out-of-contract
policy: refusal first, sender untouched, deployed/published
False.

## Channels, masked/hashed targets, sealed spec

Channels are allowlisted (`webhook`, `email`, `chat`, `log`,
`pager`) with per-channel renderers, validated targets, optional
per-channel minimum severity, and an enabled flag. Targets ride
the report only masked (`op***@example.com`) and hashed
(`target_hash`); the raw target exists solely in the envelope
handed to the injected sender and never in the report, receipts,
rendered payloads, or refusals. Secret-shaped or path-shaped
targets and policy evidence refuse without echo. The policy is
sealed into the report as `policy_spec_hash` over the masked
policy spec (channels with masked/hashed targets, minimum
severity, cooldown, attempt bound, backoff, fixture flag), and
verify recomputes the seal: a report whose policy was edited
after minting, even with the report hash recomputed, fails
verify with `policy_spec_seal_mismatch`. Caps refuse by name and
are never clamped: at most 8 channels, 64 envelopes, 512 chain
receipts, 5 attempts, cooldown at most 86400s, backoff at most
3600s.

## Authorization and the sender seam

Sending requires `gallery_watch_delivery_authorize` exactly True
(strict bool: `1`, `"true"`, `"yes"`, and `[True]` all refuse with
the sender untouched) and an injected sender callable. The
tool/endpoint surface injects no sender, so on that surface
delivery is plan-only named: envelopes are encoded, planned and
suppressed receipts are chained with detail
`rung_down_no_sender_encode_only`, `encode_only` is True, and no
external send is claimed. Plain words (`deliver gallery delivery
audit watch delivery audit watch`) likewise encode only:
authorize and sender never ride plain words. With an injected
sender and exact authorization, each envelope is attempted
through the seam and the sender's reported status is recorded —
the organ records sender-reported outcomes, it does not upgrade
them.

## Dedupe, cooldown, forged-exempt

Dedupe and cooldown run over caller-owned prior delivery
(`gallery_watch_delivery_prior`, a prior report or receipt list).
The prior chain is verified first — format, sequence,
previous-hash linkage, status vocabulary, proof ordering, live
flag, deployed/published/ack claims — and a forged prior chain
refuses as a rung-down with the sender not called: forged history
is never exempted into a resend, and a tampered ack cannot be
edited into a failure to manufacture a second send. An envelope
already acked in verified prior history is suppressed as
`duplicate_already_acked`; an envelope whose cooldown key was
attempted inside the sealed cooldown window is suppressed as
cooldown. Both suppressions are chained receipts with named
detail, not silent skips.

## Receipts, retry, partial, proof ladder

Every envelope gets a `planned` receipt and a final receipt in a
hash chain (`seq`, `prev_receipt_hash`, `receipt_hash`), so
ack/nack/partial/dead-letter outcomes are all chain-bound:

| Status | Meaning |
| `planned` | Envelope encoded for an allowlisted channel; encoded is not handed_off, received, or acked. |
| `attempted` | Envelope handed to the injected sender; attempted is not received or acked. |
| `handed_off` | Sender reported hand-off; proof level handed_off, not received. |
| `received` | Sender reported receipt; proof level received, not acked. |
| `acked` | Sender reported acknowledgement; ack is receipt evidence, never a fix. |
| `nacked` | Sender reported negative acknowledgement; retryable within the sealed attempt bound. |
| `failed` | Sender reported failure, raised, or returned an out-of-contract result; retryable within bounds. |
| `dead_letter` | Bounded attempts exhausted; dead-lettered, nothing claimed delivered. |
| `suppressed` | Not attempted: duplicate already acked, inside cooldown, unauthorized, or no sender injected (encode-only), each named in the receipt detail. |

Retry is bounded by the sealed `max_attempts` with exponential
backoff recorded in a retry plan (`retry_at_epoch` from the
injected clock when present); exhausted nacked/failed envelopes
dead-letter. Partial delivery — some envelopes delivered, some
not — is named (`partial_delivery: true`), never rounded up.
Proof levels are distinct and ordered: encoded != handed_off !=
received != acked, and only an acked, live-labelled,
non-fixture outcome counts as a live ack. A fixture policy whose
sender claims live is refused per envelope as
`fixture_as_live_refused` and dead-letters: fixture is never
live. Sender detail carrying secret/path shape is withheld, and
an out-of-contract sender result is recorded as failed with
nothing claimed sent. `no_change` watch events are quiet: they
produce a named decision and no envelope.


## Event severity and routing decisions

Watch events route by severity. `fixture_as_live` is critical;
`dead_letter_growth` and `ack_rate_drop` are high; `rung_down` is
medium; `baseline`, `no_change`, `finding_resolved`, and
`recovered` are low; `new_finding` takes the highest severity
among its gated findings, defaulting to high. The policy
`min_severity` and each channel's `min_severity` gate routing,
and every routing outcome is a named decision in the report:
`deliver` with the routed channels, `quiet_no_change_no_delivery`
for no_change, `below_min_severity`,
`below_channel_min_severity`, or `channel_disabled`. A quiet or
below-severity poll is therefore distinguishable from a delivery
that was attempted and failed, and a disabled channel is named
rather than silently skipped. Decisions are part of the hashed
report core, so editing a decision after minting breaks the
report hash, and verify re-derives envelopes from watch plus
policy to catch a report that quietly dropped an envelope.

## Envelope shape

Each envelope binds the watch hash, event index and name, event
hash, severity, channel and renderer, masked target and target
hash, rendered hash, dedupe key (watch, event, channel, target
hash), cooldown key (event, channel, target hash), fixture flag,
`ack_is_not_fixed: true`, and `deployed: false` /
`published: false`, all under `envelope_hash`. Verify recomputes
the envelope hash over the body without the rendered payload and
the rendered hash over the payload, refuses channels outside the
allowlist, refuses any raw `target` or `_target` key in the
report, and requires a masked target carrying the masking
marker. The sender envelope is the only place the raw target
appears, together with the attempt number, and it exists only
for the duration of the injected-sender call.

## Surfaces

Delivery is POST-only on the endpoint: GET refuses 405 in any
casing, including the plain-word deliver phrase, and the watch
receipt, policy, authorize, prior, now, and report payloads are
POST-only and never ride a query string. Verify is a GET pure
read in the same shape as its predecessors: the action itself is
a read, and the report payload stays POST-only (named 400 on
GET, never a delivery 405). Neighbouring plain words keep their
actions: `watch gallery delivery audit watch delivery audit` is
still the watch, `deliver gallery delivery audit watch` is still
the earlier delivery, and `audit gallery delivery audit watch
delivery` is still the delivery audit. Describe names both
actions, the event-severity map, statuses, and proof levels;
register capabilities are MEDIA for delivery and MEM_READ for
verify, with the report parameter named.

## Honesty bounds

Deployed and published are always False, publish status is
`not_published`, and external-send, live-delivery, scheduler, and
persistence claims are always False — verify treats any forged
True as a finding even when the report hash is recomputed. Ack
is never fixed. The receipt and report hashes are unkeyed sha256
consistency hashes over caller-held evidence: they prove the
report recomputes, not authenticity, not that a sender told the
truth, and not host deployment, which requires a host receipt
this organ cannot issue.

## Tests

Ten new tests cover encode-only masked planned/suppressed with
verify re-derivation, no_change quiet and tampered-watch
rung-down with sender not called, strict-bool authorize with
sender untouched, injected-sender ack with dedupe and
forged-prior refusal, cooldown suppression, retry/backoff/
dead-letter/partial with secret detail withheld, fixture never
live and proof levels, verify forgery refusal including the
sealed policy spec, plain-word/describe/inapplicable/register,
and endpoint POST-only GET 405 with verify pure-read. Local
partial-tree results are reported in the PR packet; exact-head
measurement is queued, not green, until CI proves it, and
Striker Breaker plus Merlin seam review are owed on the exact
head.
