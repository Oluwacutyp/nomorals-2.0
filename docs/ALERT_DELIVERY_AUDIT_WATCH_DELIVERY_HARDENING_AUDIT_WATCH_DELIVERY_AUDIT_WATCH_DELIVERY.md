# Proof alert delivery hardening audit-watch delivery audit-watch delivery

Stacked successor on PR #242
(`e12ea8abbac26914a518f6d6c5280a6cf154bb46`, itself stacked on
PR #233). This slice adds delivery of the hardening
audit-watch delivery audit-watch receipt: the watch events
PR #242 seals are encoded for allowlisted channels and
attempted only through a caller-injected sender, with a
hash-chained receipt per outcome and a verify that
recomputes the whole report. Action names are distinct
from the parallel proof chain (PR #173/#178/#185/#200/
#206/#218/#223/#238) and from the earlier hardening
audit-watch delivery: nothing here reuses those actions,
formats, or parameter names, no existing action changes
meaning, and the proof chain is untouched. The registry
census is unchanged (1188 tools / 83 departments / 13
surfaces at the base, delta-derived and CI-unproven until
exact-head measurement lands): this slice adds actions
inside the existing `verify_fabric` organ, not a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_plan` | POST-only plan | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_deliver` | POST-only execute | only via injected sender |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_verify` | GET pure read | nothing |

Plan and deliver consume a
`hardening_watch_delivery_audit_watch_receipt` in format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch/1`
plus an explicit allowlist `delivery_policy`. The watch
receipt is hash-verified and its events are re-derived
from the sealed spec and the two snapshots embedded in
it before any envelope is encoded: a tampered watch
receipt, a forged delivery/ack/fixed claim, or events
that do not re-derive refuse delivery by name, and no
envelope is ever encoded from unverified watch state.
Verify consumes the delivery report in format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
and recomputes it; given the watch receipt and policy
again it also re-derives the expected envelopes and
refuses any that do not match. A missing report on
verify is a named refusal; nothing is trusted without
the evidence the caller holds, and no poll, channel, or
target is invented.

## Events, severity, and quiet no_change

The closed watch event vocabulary is `baseline`,
`no_change`, `new_finding`, `finding_resolved`,
`finding_growth`, `fixture_as_live`,
`ack_counted_as_fixed`, `recovered`, and `rung_down`.
Severity is derived, never caller-supplied:
`fixture_as_live` and `ack_counted_as_fixed` are
critical, `finding_growth` and `rung_down` are high,
`new_finding` takes the highest gated finding severity
inside the event, and `baseline`, `finding_resolved`,
and `recovered` are low. `no_change` is quiet: it
produces a named `quiet_no_change_no_delivery` decision
and no envelope, so a steady audit never pages anyone.
Events below the policy `min_severity` are named
`below_min_severity` in the plan decisions rather than
silently dropped, and every decision is carried in the
plan and the delivery report so a reviewer can see why
each event did or did not produce envelopes.

## Channels, masked targets, sealed policy

Channels come only from the caller's allowlist policy:
each channel names an allowlisted kind, a target
reference, the severities it accepts, and whether it is
enabled. Unknown kinds, duplicate channel ids, empty
allowlists, and out-of-vocabulary bounds refuse by name
and are never clamped or repaired. Targets are masked
everywhere outside the sender envelope: plans, reports,
receipts, outcomes, and rendered text carry only the
masked form plus `target_ref_sha256`, and verify refuses
a report that smuggles a raw `target_ref` back in
(`raw_target_in_report`). The raw target exists only
inside the envelope handed to the injected sender.
Secret-shaped policy, receipt, prior-history, provider
reference, or sender-detail input is refused or withheld
without echo: the secret value never appears in a
refusal, a receipt, or a rendered message.

## Authorization and the injected sender

Delivery is attempted only through a caller-injected
sender callable. The tool and endpoint surface injects
no sender, so surface deliver is a named
`rung_down_no_sender_injected` outcome per envelope: the
rung is down, nothing was sent, and no external send is
claimed (`external_send_claimed` stays false in every
report). Authorization is strict-bool: `authorized` and
`external_authorized` must each be exactly `True`;
truthy stand-ins such as `1`, `"yes"`, or `None` raise
before the sender is touched, and `False` produces named
`blocked_unauthorized` /
`blocked_external_authorization_required` receipts with
the sender never called. A sender that raises, returns
an invalid shape, or labels fixture evidence as live is
a named rung-down or refusal per envelope, never a
claimed send. Proof levels stay ordered and distinct:
encoded is not handed_off, handed_off is not received,
received is not acked, and only an acked sender result
acks. Ack is never a fix (`ack_is_not_fixed` is true in
every envelope, receipt, and report; `fixed_claimed`
stays false), and fixture delivery is never live: a
fixture policy with a live sender label is refused by
name (`fixture_as_live_refused`), fixture outcomes are
counted separately, and `live` is true only for a
`delivered_live` outcome on a non-fixture policy.

## Dedupe, cooldown, retry, dead-letter

Prior delivery history is caller-owned and hash-verified
before it is trusted: prior receipts must form an intact
hash chain in the delivery receipt format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-receipt/1`,
or delivery refuses rather than deduping against
tampered history. An envelope already delivered in the
prior history is `duplicate_skipped` and the sender is
not called again. An envelope whose cooldown key was
attempted inside the policy cooldown window is
`suppressed_cooldown` with the `cooldown_until` instant
named, again without a sender call. Failed, nacked, and
rung-down attempts retry up to the policy `max_attempts`
bound with exponential nominal backoff from the injected
clock (no sleep, no scheduler claimed; retry times are
recorded in the retry plan), and exhausted failed or
nacked envelopes dead-letter by name. Partial delivery
is computed from the outcomes and named
(`partial_delivery`), never rounded up to success.
Envelope and receipt caps refuse by name; history is
never truncated into a quieter delivery.

## Receipts and verify

Every outcome appends a hash-chained receipt carrying
the masked target only, the envelope and event hashes,
the proof level, the evidence label, and the previous
receipt hash, so the chain head anchors the whole
history. The hashes are unkeyed sha256: they prove
internal consistency and tamper-evidence against an
anchored head, not authenticity, and no authority is
minted (`authority` always begins `none:`). Verify
recomputes the chain, the outcome counts, the partial
flag, the live/fixture counts, every envelope hash and
rendered hash, the channel allowlist, and the masked
targets, and refuses forged fixed/external/scheduler/
persistence claims, ack-as-fixed, fixture-as-live,
broken chains, and envelopes that do not re-derive from
the watch receipt plus policy. Refusals are named
`ValueError`s, never rounded to valid.

## Surfaces

Plain words plan only: "proof alert delivery hardening
audit watch delivery audit watch delivery plan" and
"deliver proof alert delivery hardening audit watch
delivery audit watch" resolve to the plan action, and
the verify phrasing resolves to verify; plain words
never send, authorize, or schedule. On the endpoint,
plan and deliver are POST-only, prior/now evidence is
POST-only and never rides a query string, and verify is
a GET pure read whose evidence rides JSON-encoded in
the query under the existing evidence cap. Neighbouring
phrasings keep their actions: the audit-watch words
still watch, and the earlier hardening delivery words
still plan the earlier delivery.

## Honesty

Fixture is not live, ack is not fixed, receipt-only
planning sends nothing, no sender means a named
rung-down with no external send claimed, and unkeyed
sha256 is consistency, not authenticity. A clean verify
proves the report recomputes from the evidence the
caller holds; it does not prove a sender told the truth
about the outside world. Recount delta-derived (+10
tests, +1,453 Python lines), exact-head measurement
owed, CI-unproven; census unchanged 1188/83/13.

## Parameters

| Parameter | Surface | Meaning |
|---|---|---|
| `hardening_watch_delivery_audit_watch_receipt` | plan/deliver/verify | hash-verified watch receipt (object or its JSON); events re-derived before encoding |
| `delivery_policy` | plan/deliver/verify | explicit allowlist channels, `min_severity`, `cooldown_s`, `max_attempts`, `retry_backoff_s`, `fixture` |
| `hardening_watch_delivery_audit_watch_delivery_prior` | POST-only | caller-owned prior delivery report or receipts list, hash-chain verified before dedupe/cooldown |
| `hardening_watch_delivery_audit_watch_delivery_now` | POST-only | injected clock instant for cooldown/retry arithmetic |
| `hardening_watch_delivery_audit_watch_delivery_report` | verify | the delivery report to recompute |
| `authorized` / `external_authorized` | deliver | strict bool, exactly `True` or the sender is never called |

Caps refuse by name and are never clamped: too many
envelopes, a receipt chain that would exceed its cap, a
prior history longer than the cap, an out-of-vocabulary
channel kind or severity, a duplicated channel, and
bounds outside the policy vocabulary all refuse the whole
operation rather than truncating it into a quieter
delivery. The plan names every decision
(`deliver`, `below_min_severity`,
`quiet_no_change_no_delivery`) with its event index and
derived severity, so an operator can audit why a given
poll produced exactly the envelopes it produced, and the
report carries the same decisions forward next to the
outcomes they caused.

## Outcome vocabulary

Every envelope ends in exactly one named outcome:
`delivered_live`, `delivered_fixture`, `handed_off`,
`received`, `nacked`, `failed`, `dead_letter`,
`duplicate_skipped`, `suppressed_cooldown`,
`blocked_unauthorized`,
`blocked_external_authorization_required`,
`rung_down_no_sender_injected`,
`rung_down_sender_exception`, and
`rung_down_sender_result_invalid`. Blocked, suppressed,
duplicate, and rung-down outcomes are receipts, not
silence: they enter the hash chain with their reason, so
a later audit can distinguish "never attempted because
the rung was down" from "attempted and failed" and from
"already delivered, deliberately not re-sent". Outcome
counts in the report are recomputed from the outcomes by
verify; a report whose counts, partial flag, or
live/fixture tallies disagree with its own outcomes is
refused, as is a report whose chain head does not match
its receipts or whose report hash does not recompute
over plan, outcomes, retry plan, partial flag, and chain
head.

## Failure modes this slice refuses

- A watch receipt whose hash, sealed spec, snapshots, or
  events do not re-derive: delivery refused, nothing
  encoded from unverified state.
- A watch receipt carrying a forged delivery, ack, fixed,
  external-send, scheduler, or persistence claim: refused
  before encoding; verify likewise refuses forged
  authority in a delivery report.
- Secret-shaped or raw-target material in policy, prior
  history, provider references, sender detail, or the
  report itself: refused or withheld, never echoed.
- Fixture evidence labelled live, by policy or by sender:
  refused by name; fixture is never live.
- Ack counted as fixed anywhere in the chain: refused;
  ack is never a fix.
- Tampered prior history offered for dedupe/cooldown:
  chain verification refuses it rather than suppressing
  or re-sending against forged state.
- Truthy non-bool authorization: raises before any sender
  call; only exactly `True` authorizes.
