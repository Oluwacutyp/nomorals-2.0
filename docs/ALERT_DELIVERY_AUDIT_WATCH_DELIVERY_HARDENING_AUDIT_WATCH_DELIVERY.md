# Proof alert delivery hardening audit watch delivery

`verify_fabric` actions
`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_plan`,
`alert_delivery_audit_watch_delivery_hardening_audit_watch_deliver` and
`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_verify`,
stacked on the hardening audit-watch slice (PR #204, itself stacked on
PR #196). This successor delivers the hardening audit-watch itself:
hash-verified hardening-audit-watch events are encoded for allowlisted
channels with masked targets and attempted only through an injected
sender seam. No new tool is registered, the census is unchanged (1188
tools, 83 needs-brain, 13 in the pinned classification the base packet
carried), and the organ sends nothing itself, schedules nothing,
persists nothing and mints no authority.

## Why this slice exists

The hardening audit-watch answers "did the hardening audit trend move:
a new gated finding, finding growth past a sealed threshold, fixture
counted as live, an ack counted as fixed, a recovery, a rung-down
poll?" A receipt nobody is notified about is only half an organ.
Operators need those events routed to the same allowlisted channels
the neighbouring watch-delivery chain uses, under the same honesty
rules: strict authorization, an injected sender as the only way out,
dedupe and cooldown over caller-owned prior delivery, bounded retry
with dead-letter, masked targets everywhere except the envelope handed
to the sender, and proof levels that never collapse encoded into
handed_off, received or acked. Distinct action names keep this
delivery from colliding with the audit-watch delivery it sits above
and with the parallel delivery-audit chain, so a caller can never
confuse hardening-watch events with unhardened watch events, and the
chains can merge in either order.

## Inputs: watch receipt and allowlist policy

Delivery starts from a hardening-audit-watch receipt
(`hardening_audit_watch_receipt`, object or JSON, optionally wrapped
as `hardening_audit_watch_receipt` inside its report). The receipt is
re-derived with the hardening audit-watch verify before anything is
encoded: hash, sealed spec, snapshot consistency, closed events and
forged delivery/ack/fixed claims are all recomputed, and a receipt
that does not re-derive is refused by name. Delivery is never encoded
from unverified hardening-watch state, and secret-shaped evidence is
refused without echo.

The policy is the shared watch-delivery allowlist policy: named
channels (`team_chat`, `email`, `webhook_digest`, `incident_queue`)
with opaque `target_ref` values, per-channel severities and enabled
flags, a policy minimum severity, and the delivery bounds
`cooldown_s` (0..86400), `max_attempts` (1..5), `retry_backoff_s`
(0..3600) and a strict-bool `fixture` flag. Every bound is strict and
refused above its cap, never clamped into a quieter delivery; unknown
policy keys are refused so a typo cannot widen delivery. No channel
is invented: a missing policy is a named refusal and nothing is sent.

## Events, severities and renderers

Events are the closed hardening-audit-watch vocabulary. `no_change`
is quiet and delivers nothing, named as a
`quiet_no_change_no_delivery` decision rather than hidden.
`baseline`, `finding_resolved` and `recovered` deliver at low
severity; `finding_growth` and `rung_down` at high; `fixture_as_live`
and `ack_counted_as_fixed` at critical, because fixture counted as
live and ack counted as fixed are never acceptable steady states.
`new_finding` takes the highest severity among its gated findings.
Events below the policy minimum severity are named
`below_min_severity` decisions, and a channel only receives events
whose severity it accepts and only while enabled.

Each envelope is rendered per channel kind: plain text for team chat,
subject/body for email, a JSON digest for webhook, and a 160-character
plain-short line for the incident queue. Every rendering names the
event, its severity and the masked target, and states that ack is not
a fix and fixture is not live. The raw target rides only in the
envelope handed to the injected sender; plans, receipts, outcomes and
renderings carry the mask (`te***`, `op***@example.com`,
`https://host/***`) plus a target-reference hash. An envelope body
binds the watch receipt hash, event index and hash, severity, channel,
renderer, masked target, target hash, rendered hash, dedupe key,
cooldown key, the fixture flag and the ack/fixture honesty pins, and
the envelope hash is taken over that body.

## Plan, deliver and the injected sender

The plan action encodes envelopes and sends nothing: decisions,
duplicates, cooldown suppressions, channel masks, policy bounds and a
plan receipt hash are returned, with `delivery` pinned to
`planned_only_no_external_send`. Plain words plan only (below).

Deliver attempts each envelope only through an injected sender
callable. There is no sender on the tool or endpoint surface, so a
surface deliver is a named `rung_down_no_sender_injected` outcome per
envelope: nothing was sent and nothing is claimed sent. Authorization
is strict: `authorized` and `external_authorized` must each be exactly
the bool `True`; truthy values such as `1` or `"yes"` are refused,
and a false flag records `blocked_unauthorized` or
`blocked_external_authorization_required` without calling the sender.
A non-callable sender is refused by name.

The sender receives the envelope with its raw target and an attempt
number, and must return a status of `delivered`, `handed_off`,
`received`, `acked`, `nacked` or `failed` with an evidence label of
`live` or `fixture`. A raising sender is a named
`rung_down_sender_exception` (the exception message is never echoed,
so a secret in it cannot leak), and an invalid result is
`rung_down_sender_result_invalid`. Sender detail and provider
references are secret-checked; secret-shaped detail is withheld.
Proof levels stay distinct: `handed_off` is not `received`, `received`
is not `acked`, a legacy `delivered` is received-not-acked, and only
`acked` acks. An ack is never a fix: receipts pin `ack_is_not_fixed`
true and `fixed_claimed` false, and acked detail says so.

## Dedupe, cooldown, retry and dead-letter

Prior delivery is caller-owned (`hardening_watch_delivery_prior`, a
previous report or its receipts list, POST-only on the endpoint) and
its hash chain is verified strict before use: format, sequence,
previous-hash links, envelope hashes, proof-level consistency and the
live flag are recomputed per receipt, and tampered history is refused.
An envelope already delivered live or fixture in the prior delivery —
by envelope hash or by watch/event/channel/target key — is
`duplicate_skipped` and the sender is not called again. An envelope
whose cooldown key was attempted inside the policy cooldown window is
`suppressed_cooldown` with the cooldown-until time named; the clock is
injected (`hardening_watch_delivery_now` or a callable clock in
process) and no scheduler is claimed.

Failed, nacked and rung-down attempts retry up to the policy
`max_attempts` bound with exponential nominal backoff
(`retry_backoff_s * 2**(attempt-1)`) recorded in a retry plan with
nominal retry times: the organ never sleeps. Exhausted failed or
nacked envelopes dead-letter with the bound named. Every outcome —
duplicate, suppressed, blocked, rung-down, delivered, handed off,
received, nacked, failed, dead-letter — appends a hash-chained
receipt carrying the masked target only, and the report names outcome
counts, live and fixture deliveries, partial delivery when some but
not all envelopes delivered, and a report receipt hash over the plan,
outcomes, retry plan, partial flag and chain head.

## Honesty boundaries

Fixture is never live: a fixture policy whose sender claims a live
label is refused by name (`fixture_as_live_refused`), fixture
deliveries are counted separately, and a receipt is live only for a
`delivered_live` status on a non-fixture envelope. Ack is never
fixed, as above. External-send, scheduler and persistence claims are
pinned false; the authority string reads `none: ...` because unkeyed
sha256 receipts over sender-reported outcomes prove internal
consistency, not authenticity and not live delivery beyond the
sender's own label. A clean delivery proves the envelopes, chain and
counts recompute; it does not prove a sender told the truth.

## Verify re-derives

`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_verify`
recomputes the report: forged fixed/external/scheduler/persistence
claims and ack-as-fixed are refused, the receipt chain is recomputed
with proof and live-flag consistency, envelope and rendered hashes
are re-derived, raw or unmasked targets are refused, and outcome
counts, partial delivery, live/fixture delivery counts and the report
receipt hash are recomputed. When the hardening-watch receipt and
policy ride along, envelopes are re-derived from them and must match
hash for hash; a wrong policy does not re-derive, and supplying only
one of the pair is refused. Verify is a pure read.

## Plain words and endpoint parity

Plain words "proof alert delivery hardening audit watch delivery
plan" and "deliver proof alert delivery hardening audit watch" name
the plan only: sending needs strict authorization and an injected
sender over POST, never a stray verb in a sentence. "Verify proof
alert delivery hardening audit watch delivery" names the verify. The
hardening-watch-delivery phrase is checked before the hardening
audit-watch branch, with a word-boundary deliver check so the
neighbouring "proof alert delivery hardening audit watch" still
resolves to the watch itself, and the hardening audit and watch
delivery phrases keep resolving exactly as before.

On the endpoint, plan and deliver are POST-only (GET is 405 in any
casing, via the method gate), prior and now are POST-only delivery
evidence and never ride a query string, and verify is a GET pure read
with JSON-encoded capped evidence (report, watch receipt, policy) or
a POST body. Authorize flags must be strict JSON bools. No sender is
injected on the surface, so endpoint deliver rung-downs by name.

## Recount and census

Recount is delta-derived and CI-unproven: +10 tests, +1,378 counted
Python lines (+1,083 in `nomorals/`), exact-head measurement
dispatched and queued is not green. Census 1188/83/13 unchanged, no
new tool. Local tests: the new class passes 10/10 in a stub-package
harness alongside the neighbouring hardening watch/audit classes;
the full file result is reported honestly in the packet. Owed:
Striker Breaker and Merlin seam clear on the exact head.
