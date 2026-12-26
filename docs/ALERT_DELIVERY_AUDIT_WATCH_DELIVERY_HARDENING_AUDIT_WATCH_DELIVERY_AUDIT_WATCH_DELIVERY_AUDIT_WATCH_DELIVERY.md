# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #289
(`b1f063bf4b3e2c1f81689eef7ca174f67216f6e1`). This slice adds
the delivery organ over the hardening audit-watch delivery
audit-watch delivery audit-watch receipts PR #289 produces:
hash-verified watch events are encoded for allowlisted
channels and attempted only through an injected sender seam.
Action names are distinct from the parallel proof chain and
from every earlier hardening delivery: nothing here reuses
those actions, formats, or parameter names, no existing
action changes meaning, and the parallel proof chain is
untouched. The registry census is unchanged (1188 tools /
83 departments / 13 surfaces at the base, delta-derived and
CI-unproven until exact-head measurement lands): this slice
adds actions inside the existing `verify_fabric` organ, not
a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` | POST only | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_deliver` | POST only | injected sender only |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` | GET pure read | nothing |

Plan and deliver consume the PR #289 watch receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_receipt`)
plus an explicit allowlist `delivery_policy`. The watch
receipt is re-derived before any envelope is encoded: its
sealed spec, snapshots, and closed events must recompute
exactly, so a tampered or forged watch receipt is refused
by name and never encoded from unverified state. Verify
consumes the delivery report
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`)
and, when the watch receipt and policy ride along,
re-derives the expected envelopes from them.

## Watch events and severity routing

The closed PR #289 event vocabulary is `baseline`,
`no_change`, `new_finding`, `finding_resolved`,
`finding_growth`, `fixture_as_live`,
`ack_counted_as_fixed`, `recovered`, and `rung_down`.
Severity routing is a closed map: `fixture_as_live` and
`ack_counted_as_fixed` are critical, `finding_growth` and
`rung_down` are high, `new_finding` takes the highest
severity among its findings (high when none is named), and
`baseline`, `finding_resolved`, and `recovered` are low.
A `no_change` poll is quiet: it produces a named
quiet decision and zero envelopes, so a steady state never
pages anyone. Every other event is encoded once per
allowlisted channel whose minimum severity admits it;
channels below the event severity get a named suppressed
decision, never a silent drop.

## Allowlisted envelopes

Envelopes exist only for channels named in the caller's
allowlist policy. Channel kinds are the closed renderer
set (webhook digest, email, incident queue, and the other
allowlisted kinds the policy parser accepts); unknown
kinds, duplicate channel ids, over-cap channel lists, and
secret-shaped targets are refused by name, never clamped
into a smaller policy. Targets are masked in every public
surface — plan, report, receipts, and verify output carry
the masked target and its hash only. The raw target rides
only inside the envelope handed to the injected sender,
which is the one place delivery actually needs it. Each
envelope hash binds the watch receipt hash, the event, the
channel, the masked target, the rendered payload hash, and
the dedupe and cooldown keys, so an envelope cannot be
re-pointed at another channel or event after planning.

## Authorization and the injected sender

Delivery attempts happen only through a sender callable
injected by the operator. There is no built-in sender: on
the tool and endpoint surface no sender is injected, so a
surface deliver is a named rung-down per envelope
(`rung_down_no_sender_injected`) and no external send is
claimed. Authorization is strict-bool: `authorized` and
`external_authorized` must each be exactly `True`; truthy
values such as `1` or `"yes"` raise by name before any
sender call, and `False` records a named blocked outcome
with the sender untouched. A sender that raises, or that
returns a result outside the closed status and evidence
vocabulary, is a named rung-down, never a claimed send. A
fixture policy whose sender claims live evidence is
refused by name: fixture is never live.

## Dedupe, cooldown, retry, dead-letter

Caller-owned prior delivery
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior`,
a prior report or its receipt chain) is hash-verified
before it can suppress anything; a forged prior chain is
refused, never exempted into a resend. An envelope already
delivered in the prior chain is `duplicate_skipped`
without a sender call. An envelope attempted inside the
policy cooldown window is `suppressed_cooldown`, also
without a sender call, naming when the cooldown ends.
Failed, nacked, and rung-down attempts retry up to the
policy `max_attempts` bound with exponential nominal
backoff computed from the injected clock — no sleep, no
scheduler claimed — and exhausted failed or nacked
envelopes dead-letter with a named receipt. Partial
delivery (some envelopes delivered, some not) is named
`partial_delivery` in the report, never rounded up to
delivered or down to failed.

## Receipts and proof levels

Every outcome appends a hash-chained receipt: sequence,
envelope hash, dedupe and cooldown keys, watch receipt
hash, event, severity, channel, masked target, rendered
hash, status, attempt, retry time, evidence label, fixture
and live flags, proof level, and the previous receipt
hash, sealed by its own unkeyed sha256. Proof levels are
ordered and never conflated: encoded is not handed_off,
handed_off is not received, received is not acked, and
only an acked sender result acks. An ack is never a fix:
`ack_is_not_fixed` is true on every receipt and report,
`fixed_claimed` is always false, and no outcome closes,
resolves, or deletes the underlying finding. Live delivery
is claimed only for a sender result labelled live on a
non-fixture policy; fixture deliveries stay fixture.

## Verify

Verify recomputes the report receipt hash, the receipt
chain, envelope hashes, rendered hashes, outcome counts,
partial flag, and proof levels, and re-derives the
envelopes from the hash-verified watch receipt plus policy
when they ride along. Forged fixed, external-send,
scheduler, or persistence claims, ack-as-fixed,
fixture-as-live, broken chains, wrong counts, and
envelopes that do not re-derive are refused by name, never
rounded to valid. The receipt hash is unkeyed sha256:
consistency and tamper-evidence against an anchored chain
head, not authenticity and not a signature.

## Surfaces

Plain words plan only: "plan proof alert delivery
hardening audit watch delivery audit watch delivery audit
watch delivery" resolves to the plan action and "verify
proof alert delivery hardening audit watch delivery audit
watch delivery audit watch delivery" to verify; plain
words never authorize and never send. Plan and deliver are
POST-only because the allowlist policy and prior delivery
evidence never ride a query string; prior and now are
POST-only for the same reason. Verify is a GET pure read
with capped strict-JSON evidence. Secret-shaped input
anywhere — policy, target, provider reference, sender
detail, watch receipt — is refused or withheld without
echo, so a secret never appears in a plan, report, error,
or receipt.

## Honesty boundaries

- Fixture is never live, on any surface, under any label.
- Ack is never fixed; delivery is not remediation.
- The organ sends nothing itself; only an operator-injected
  sender can attempt delivery, and the tool/endpoint
  surface injects none, so surface deliver rung-downs named.
- No scheduler, persistence, or server-side delivery state
  is claimed; prior delivery is caller-owned evidence.
- Unkeyed sha256 receipts are consistency, not authenticity.
- Counts in README and SUITE_RUNTIME are delta-derived
  (+10 tests, +1,522 Python lines) and CI-unproven until
  the exact-head measurement result lands; queued is not
  green. Striker Breaker and Merlin seam review on the
  exact head are owed before any merge decision.
- No merge, delete, close, or CI cancel is part of this
  slice.

## Tests

Ten new tests cover masked planning with no_change quiet,
tampered watch and secret refusal without echo, strict-bool
authorization and no-sender rung-down, injected-sender ack
with dedupe over prior delivery, cooldown suppression
without a sender call, bounded retry with backoff,
dead-letter and partial naming, fixture never live, verify
re-derivation and forgery refusal, plain-word and status
neighbours, and endpoint POST deliver with GET verify
pure-read parity plus prior/now POST-only refusal.

## Policy shape

The allowlist policy is explicit and sealed by the plan:
channels with ids, kinds, masked-target references, and
minimum severities; a fixture flag that can only ever
lower the evidence label; cooldown seconds; a maximum
attempt bound; and retry backoff seconds. Bounds refuse
named and are never clamped: a policy asking for more
attempts, more channels, or a longer cooldown than the
caps allow is refused whole, so the plan a caller reviews
is exactly the policy that deliver executes. The policy
is echoed in the plan and report in its parsed, bounded
form, and verify re-parses it before re-deriving
envelopes, so a report cannot smuggle a wider policy past
verify than the one that produced it.

## Decisions, not just envelopes

The plan records a decision for every event and channel
pair: encoded, quiet no_change, below minimum severity,
duplicate of delivered, or suppressed by cooldown. That
makes the absence of an envelope auditable — a reviewer
can distinguish "nothing happened" from "something
happened and was deliberately not sent, for this named
reason". Decisions are part of the plan receipt hash, so
editing a decision after the fact breaks verify. The
report carries the same decisions forward, and outcome
counts are recomputed from receipts rather than trusted
from the report header.

## What delivery does not prove

A delivered envelope proves only that the injected sender
reported the named status with the named evidence label.
It does not prove a human read anything, that the finding
is fixed, that the fixture became live, or that any
external system persisted the message. The receipt
authority line says so in the report itself. Operators who
need stronger proof anchor the chain head externally and
treat the unkeyed hash chain as tamper-evidence against
that anchor, which is the strongest claim this organ
makes anywhere.
