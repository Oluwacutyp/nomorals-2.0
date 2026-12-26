# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #368
(`71c8d5fb4c0b232af01860ef93f94fea7c9cf4f3`, itself stacked on
PR #343). This slice adds the delivery of the PR #368
gallery delivery-audit-watch events: hash-verified watch
events are encoded for allowlisted channels with masked
and hashed targets under a sealed policy spec, attempted
only through an injected sender seam, and bound into
hash-chained ack/nack/partial/dead-letter receipts that
the verify action re-derives. The canonical
PR #162 -> PR #174 -> PR #179 chain and PR #159 are
untouched, no existing action changes meaning, and the
registry census is unchanged (1188 tools / 83 departments
at the base, delta-derived and CI-unproven until
exact-head measurement lands): this slice adds actions
inside the existing `world_render` organ, not a new tool.
Deployed and published are always false: encoding or
delivering a watch event is not deploying or publishing a
gallery, and no receipt here can certify a host action.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` | POST-only | injected sender only; tool/endpoint surface plan-only named, no sender |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` | GET pure read, report POST-only | nothing |

Delivery consumes the PR #368 watch receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`,
format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`)
and the allowlist policy (`gallery_watch_delivery_policy`).
The watch receipt is re-derived through the PR #368 verify
before anything is encoded: a tampered watch receipt is a
named rung-down with `sender_called` false, refused before
any sender call, never encoded from unverified state. The
delivery report is returned in format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
with hash-chained receipts in
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1`,
carried under `delivery_report`, and the verify action
consumes it as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`.

## Sealed policy, masked targets

The policy names allowlisted channels
(webhook/email/chat/log/pager renderers), each with a
validated target, a per-channel minimum severity, and an
enabled flag, plus the global minimum severity, cooldown,
maximum attempts, retry backoff, and the fixture flag.
Targets are masked (`op***@example.com`) and hashed in
every envelope, receipt, outcome, and rendered payload:
the raw target reaches only the injected sender envelope,
never the report. The sealed policy spec — channels with
masked/hashed targets, severities, cooldown, attempts,
backoff, fixture — is hashed into `policy_spec_hash`, and
verify refuses a report whose policy does not reseal.
Unknown policy fields, channels outside the allowlist,
secret-shaped targets, and bounds outside their vocabulary
refuse named, never clamp. Event severity is a closed map
(baseline/no_change/finding_resolved/recovered low,
dead_letter_growth/ack_rate_drop high, rung_down medium,
fixture_as_live critical, new_finding at its highest
finding severity); `no_change` is quiet by construction
(`quiet_no_change_no_delivery`, no envelope), and
below-severity or disabled-channel decisions are named in
`decisions`, never silently dropped. Envelope count above
the cap refuses named rather than truncating into a
quieter delivery.

## Authorization and the injected sender

Delivery attempts happen only through an injected sender
callable; there is no built-in sender, and the
tool/endpoint surface is plan-only named: with no sender
injected each envelope is `suppressed` with
`rung_down_no_sender_encode_only`, `encode_only` true, and
no external send claimed. Authorization is strict-bool:
`gallery_watch_delivery_authorize` must be exactly `True`
to attempt delivery — truthy values (`1`, `"true"`,
`"yes"`, `[True]`) refuse named with the sender untouched,
and `False` suppresses as `unauthorized_encode_only`.
Plain words encode only: authorize and sender never ride
plain words, so an ask-surface delivery is encode-only by
construction even when the caller passes authorize.
Sender results are contract-checked (status in
acked/nacked/failed/received/handed_off, evidence label
live or fixture, provider reference bounded and
secret-free); an invalid result is a named failure
claiming nothing sent, a sender exception is a named
failure by exception type only, secret-shaped detail is
withheld, and a fixture delivery reporting live evidence
is refused as `fixture_as_live_refused` — fixture is never
live.

## Dedupe, cooldown, retry, dead-letter

Prior delivery is caller-owned
(`gallery_watch_delivery_prior`, a prior report or receipt
list) and its hash chain is verified before use: a forged
prior chain is refused, never exempted into a resend.
Dedupe is by envelope hash against acked prior receipts
(`duplicate_already_acked`, sender not called); cooldown
is by cooldown key against prior attempts inside the
sealed window (`cooldown`, sender not called). Retry is
bounded by the sealed maximum attempts with
injected-clock exponential backoff named in `retry_plan`;
exhausted attempts dead-letter with the bound named, and
partial delivery (some envelopes delivered, some not) is
named `partial_delivery`, never rounded to success.
Receipts are hash-chained from genesis or the prior chain
head — planned, attempted, then the final
acked/nacked/failed/handed_off/received/dead_letter/
suppressed receipt per envelope — each binding envelope
hash, dedupe and cooldown keys, watch hash, channel,
renderer, masked/hashed target, attempt, epoch, proof,
and the always-false deployed/published claims. Proof
levels are ordered and honest: encoded is not handed_off,
handed_off is not received, received is not acked, and
ack is not a fix. Live acks count only acked, live-labelled,
non-fixture outcomes; fixture acks are counted separately
and never relabelled.

## Verify

Verify recomputes the report hash, refuses forged
deployed/published/external-send/live-delivery/scheduler/
persistence claims and a forged publish status, reseals
the policy spec, recomputes the receipt chain and chain
head, recomputes every envelope and rendered hash, refuses
raw targets and missing masks, recomputes outcome counts,
partial delivery, and live/fixture ack counts, and — when
the watch receipt and policy ride along — re-derives the
expected envelopes from the hash-verified watch and
refuses any envelope set that does not match
(`envelopes_do_not_rederive`, `rederive_inputs_refused`).
Verify is a GET pure read with the report POST-only: on
GET the report payload refuses named 400, and delivery
itself is POST-only with GET 405 in any casing, plain-word
deliver included.

## Surfaces

Plain words name the delivery and its verify
(`deliver gallery delivery audit watch delivery audit
watch delivery audit watch delivery audit watch`,
`verify gallery delivery audit watch delivery audit
watch delivery audit watch delivery audit watch
delivery`) and encode only; neighbouring plain words for
the PR #368 watch, the earlier delivery, and the delivery
audit keep their actions. Describe caps name the closed
event-severity map, delivery statuses, and proof levels;
the contract entry, register description, action
capabilities (delivery MEDIA, verify MEM_READ), graph
output
(`render.gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`),
parameters, and examples carry the two new actions on the
existing `world_render` tool. Inapplicable parameters
refuse named rather than being silently ignored — the
delivery report on any action but its verify included.

## Honesty

Fixture is never live, ack is never fixed, and deployed/
published are always false, in envelopes, receipts,
outcomes, and every claim field. The receipt and report
hashes are unkeyed sha256: consistency, not authenticity —
they prove the report recomputes from its own evidence and
re-derives from the hash-verified watch, not that a sender
told the truth or that anything reached a host. No
external send is claimed on the tool/endpoint surface,
where there is no sender; an attempted delivery claims
only what the injected sender reported, at the proof level
it reported. Scheduler and persistence are never claimed:
prior delivery and the clock are caller-owned.

## Tests and counts

Ten new tests cover encode-only masked planned/suppressed
delivery with verify, no-change quiet and tampered-watch
rung-down with the sender untouched, strict-authorize
truthy refusal, injected-sender ack with dedupe and
forged-prior refusal, cooldown suppression, retry/backoff/
dead-letter/partial, fixture-never-live proof levels,
verify forgery refusal and envelope re-derivation,
plain-word/describe/inapplicable/register parity, and
endpoint POST-only with GET 405 and verify pure-read.
Neighbouring audit-watch/delivery/audit classes stay
green. Recounts are delta-derived and CI-unproven until
exact-head measurement lands: +10 tests, +1,514 Python
lines, census unchanged at 1188/83. Owed gates: exact-head
measurement result (queued is not green), Striker Breaker
and Merlin seam on the exact head. No merge, delete,
close, or cancel in this slice.

## Failure modes, named

Every failure is a named outcome. Tampered watch, forged
prior chain, secret-shaped policy, and out-of-vocabulary
bounds rung down before encoding with the sender not
called. Unauthorized and senderless deliveries suppress
per envelope with the reason in the receipt detail.
Invalid sender results, sender exceptions, and
fixture-as-live sender claims fail named per attempt and
retry or dead-letter under the sealed bound. Verify
findings are a closed list and `valid` is exactly their
absence. No path clamps a cap, truncates envelopes,
exempts a forged chain, echoes a secret or raw target, or
claims deployment, publication, scheduling, persistence,
or an external send it did not attempt through the
injected seam.
