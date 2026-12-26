# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #479 (head `641145e207964e1464c0bd36e327eff104c2307f`).
This slice is the delivery layer over the PR479 hardening
audit-watch receipts, following the hardening pattern
delivery -> audit -> audit-watch -> delivery.  It extends the
existing `verify_fabric` tool; there is no new tool and the
registry census is unchanged at 1188 tools / 83 declared /
13 declared-False, delta-derived and CI-unproven until the
exact-head measurement run completes.  Lint ceilings are
never raised and counts are never blindly re-recorded.

## Actions

- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` -- plan/encode only.
- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` -- attempt delivery through an injected sender.
- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` -- re-derive a delivery report and refuse forgery.

The plan and deliver actions are POST-only on the endpoint
surface.  The verify action is a GET pure read when its
evidence rides as JSON in the query, and a POST read with the
report in the body.  Plain words plan only: a plain-word
request can resolve to the plan action or, with an explicit
verify/recompute verb, to the verify action; plain words
never send, never authorize and never inject a sender.

## Input: the PR479 audit-watch receipt

Delivery starts from the PR479 audit-watch receipt, passed
as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt` (object or its JSON).  The receipt is
hash-verified by re-deriving it through the PR479 verify
action before anything is encoded: the sealed thresholds,
the previous-receipt hash chain, the closed event vocabulary
and the snapshot comparison are all recomputed, never
trusted from the caller.  A tampered watch receipt is
refused by name before any envelope is rendered and before
any sender is called; the refusal names the re-derivation
findings and echoes no secret-shaped input.  Events are
therefore the verified events of the watch poll, not
caller-asserted events.

The closed watch events are `baseline`, `no_change`,
`new_finding`, `finding_resolved`, `finding_growth`,
`fixture_as_live`, `ack_counted_as_fixed`, `recovered` and
`rung_down`.  The `fixture_as_live` and
`ack_counted_as_fixed` alarms fire on every poll in which
the underlying audit carries them; delivery does not
suppress a repeated alarm into silence, it routes it at
critical severity subject to the dedupe/cooldown rules
below.

## Envelopes and severity routing

Each verified event except `no_change` is encoded into one
envelope per allowlisted channel in the delivery policy.
`no_change` is quiet: the plan reports
`quiet_no_change_no_delivery` and produces zero envelopes,
so a steady state does not page anyone.  Envelope severity
is derived, never caller-supplied: `baseline`,
`finding_resolved` and `recovered` route at low severity,
`finding_growth` and `rung_down` at high severity,
`fixture_as_live` and `ack_counted_as_fixed` at critical
severity, and `new_finding` takes the highest severity
among its findings (high when a finding carries no usable
severity).  Channels are allowlisted by the policy spec;
targets are masked in every rendered envelope and receipt,
and a raw target reference never appears in plan, report or
error output.  Secret-shaped policy or receipt input is
refused without echo: the error names the field, never the
value.

## Authorization and the injected sender

Delivery is attempted only through an injected sender seam.
The tool and endpoint surface injects no sender, so on that
surface deliver is a named rung-down
(`rung_down_no_sender_injected`) per envelope and no
external send is claimed: `external_send_claimed` is always
False there, and the plan action reports
`planned_only_no_external_send`.  Where a sender is
injected by a host, authorization is strict-bool:
`authorized` must be exactly `True` and
`external_authorized` must be exactly `True`; `1`, `"yes"`
and `None` are refused as type errors, and `False` produces
`blocked_unauthorized` outcomes with zero sender calls.
Authorization never rides plain words and never rides a
query string.

## Dedupe, cooldown, retry and dead-letter

Caller-owned prior delivery rides in as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior` (a prior
report, a receipts list, or their JSON) and the caller clock
reading as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now`; both are POST-only evidence and never
ride a query string.  The prior receipt chain is
hash-verified before it is believed: a forged or broken
prior chain is refused, never exempted into a resend.  An
envelope already delivered inside the policy cooldown
window is suppressed without a sender call, and the
suppression is recorded as a decision, not silently
dropped.  Bounded retry uses the injected clock for
backoff arithmetic; attempts are capped by the sealed
policy, caps refuse by name and are never clamped, and an
envelope that exhausts its attempts is dead-lettered by
name.  A mixed outcome set is named partial delivery;
partial is never rounded up to delivered.

## Receipts and proof levels

Every attempt appends a hash-chained receipt: sequence,
previous receipt hash, envelope hash, status, proof level
and the honesty flags.  Proof levels are ordered and
distinct -- encoded != handed_off != received != acked --
and a receipt claiming a higher level than its evidence is
inconsistent by construction.  Fixture evidence is capped
below live: a fixture ack counts as a fixture delivery,
never a live delivery, and a sender claiming live evidence
for a fixture envelope is refused
(`fixture_as_live_refused`).  Acknowledgement is never a
fix: `ack_is_not_fixed` is True on every receipt and report,
`fixed_claimed` is always False, and watch/cleared states
are never presented as fixed.  The receipt hash is unkeyed
sha256: it proves internal consistency and tamper evidence
against an anchored chain head, not authenticity and not
authority.

## Verify

`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` takes the delivery report as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report` plus,
optionally, the watch receipt and policy.  It recomputes
the report hash, the receipt chain, outcome counts,
partial-delivery naming and proof levels, and re-derives
the expected envelopes from the hash-verified watch receipt
and the sealed policy when they ride along.  Forged
authority is refused: a report claiming `fixed_claimed`,
`external_send_claimed`, a cleared ack flag, a partial flag
that disagrees with its outcomes, or outcome counts that do
not recompute is not valid, however it is rehashed, because
the semantic checks run on the re-derived values, not only
on the hash.  Verify is a pure read: it sends nothing,
appends nothing and mints no authority.

## Endpoint and plain-word parity

On `/v1/devon/verify-fabric`, plan and deliver are POST-only
in every casing; a GET plan or deliver is 405, and prior/now
evidence on a GET is 405 because delivery evidence never
rides a query string.  Verify is a GET pure read with the
report, watch receipt and policy JSON-encoded in the query
under the evidence cap, or a POST read with the same fields
in the body.  Unknown fields refuse by name; prior must be
a report object or receipts list and now must be an ISO
timestamp string, both refused by name when mistyped.
Plain words resolve to plan (or verify with an explicit
verify/recompute verb) and keep every neighbouring action's
plain phrase resolving to that neighbour: the watch, audit
and earlier delivery phrases are unchanged.

## Bounds, census and owed gates

Status bounds expose the derived event-severity map and the
proof levels for this slice.  Recount is delta-derived
(+10 tests, +1,541 counted Python lines across the
tool, endpoint and test files), exact-head measurement is
owed and a queued measurement run is not green.  Census is
unchanged at 1188/83/13 delta-derived, CI-unproven; no new
tool is registered, ceilings never raise, and the parallel
proof chain is untouched -- these action names are distinct
from every parallel-chain action and no existing action
changes meaning.  Owed before any merge: measurement green
on the exact head, Striker Breaker and Merlin seam review
on the exact head, and rebase/recount as the stack below
lands.  No merge, delete, close or CI cancel is part of
this slice, and PR159/PR162 are untouched.

## Test inventory

The ten new tests in
`AlertDeliveryAuditWatchDeliveryHardeningAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests`
cover, by name: plan masking with no_change quiet
(`test_plan_masked_no_change_quiet`), tampered watch and
secret refusal without echo
(`test_tampered_watch_and_secret_refused`), strict-bool
authorize and the no-sender rung-down
(`test_strict_authorize_and_no_sender_rung_down`), injected
sender ack with dedupe over prior delivery
(`test_injected_sender_ack_dedupe_prior`), cooldown
suppression over prior delivery
(`test_cooldown_suppression_prior`), retry backoff with
dead-letter and partial naming
(`test_retry_backoff_dead_letter_partial`), fixture never
live (`test_fixture_never_live`), verify re-deriving and
refusing forgery (`test_verify_rederives_and_refuses_forgery`),
plain words, status bounds and neighbour actions
(`test_plain_status_and_neighbours`), and endpoint POST
deliver with GET verify plus prior/now GET refusal
(`test_endpoint_post_deliver_get_verify_prior_now`).  The
neighbouring PR479 watch, PR460 audit and PR449 delivery
classes run alongside the new class so a plain-phrase or
dispatch collision with any neighbour fails loudly in the
same run.  Local partial-tree results and the exact
pre-existing failure set are recorded in the PR packet;
the partial tree stubs the registry shape and lacks
`nomorals.core`, which accounts for the named pre-existing
failure and errors, and this slice adds zero new failures
against that base.
