# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #493 (head `7f36b1d558d5591e13cea50ea1b1bc1c4fa7f808`).
This slice is the audit layer over the PR493 hardening-watch
delivery report, following the hardening pattern
delivery -> audit -> audit-watch -> delivery -> audit.  It
extends the existing `verify_fabric` tool; there is no new
tool and the registry census is unchanged at 1188 tools /
83 declared / 13 declared-False, delta-derived and
CI-unproven until the exact-head measurement run completes.
Lint ceilings are never raised and counts are never blindly
re-recorded.  The parallel proof chain is untouched and no
existing action changes meaning.

## Actions

- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` -- read-only audit of a PR493 delivery report.
- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` -- re-derive an audit receipt and refuse forgery.

Both actions are pure reads.  On the endpoint surface they
are GET pure reads when their evidence rides as JSON in the
query, and POST reads with the evidence in the body.  The
plan/deliver actions of PR493 stay POST-only, and the
prior/now evidence stays POST-only, never query.  Plain
words resolve to the audit action, or with an explicit
verify/recompute verb to the verify action; plain words
never send, never authorize and never inject a sender.  The
audit itself sends nothing: no sender is called, no envelope
is encoded, and no external send is claimed anywhere in
this slice.

## Input: the PR493 delivery report

The audit starts from the PR493 delivery report, passed as
`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report` (object or its JSON).  Nothing in the report is
trusted: the report hash, every envelope hash, every
rendered payload hash and the receipt chain head are all
recomputed from the report's own contents and compared
against the values the report claims.  A mismatch is a
finding by code, not a silent correction.  When the PR479
audit-watch receipt (`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`) and the sealed delivery
policy ride along, the expected envelopes are additionally
re-derived from the hash-verified watch classification plus
the sealed policy spec, so a report that quietly dropped,
added or re-routed an envelope is caught even if its
internal hashes were recomputed by the forger.  The watch
receipt is itself hash-verified by re-derivation before it
is used; a tampered watch is a re-derivation refusal, not
an input the audit will reason from.

## What is recomputed

Hash recomputation covers the report receipt hash, each
envelope's hash, each rendered payload's hash and the
hash-chained receipt head, so any post-hoc edit to an
envelope, a rendered body, a target mask or an outcome
breaks at least one recomputed value.  Completeness is
checked per envelope: every planned envelope must have a
planned receipt, a final receipt and exactly one outcome,
and every receipt and outcome must belong to a planned
envelope.  Outcome counts, partial-delivery accounting and
live-versus-fixture delivery counts are re-derived from the
receipts rather than read from the report's summary fields.
Attempt sequences are checked for consistency, retry counts
against the bounded retry limit, and dead-letter entries
must be present exactly where the retry bound was
exhausted.  Proof levels are checked for internal
consistency: encoded is not handed_off, handed_off is not
received, and received is not acked, and no outcome may
claim a stronger proof level than its receipts support.

## Dedupe, cooldown and retry bounds

Dedupe and cooldown are re-derived, not trusted.  An
envelope that was suppressed must carry a suppression
reason that the sealed policy actually justifies at the
report's timestamp; an unjustified suppression is a
finding, and a duplicate that was re-sent inside its
cooldown window is a critical duplicate-resent finding.
The prior delivery evidence used for dedupe is hash-checked
before it can exempt anything: a forged prior chain never
exempts a resend.  Retry backoff is checked against the
bounded schedule, so a report claiming more attempts than
the bound, or attempts at times the injected clock could
not have produced, is named.  A partial delivery must be
named partial; a report that rounds a partial up to a full
delivery is a partial-delivery mismatch.

## Critical honesty findings

Fixture-as-live and ack-as-fixed are critical findings even
if the report is rehashed to be internally consistent: an
outcome whose evidence label is fixture may never count as
a live delivery, and an ack may never be counted as a fix.
A no_change event that was delivered anyway is critical,
because no_change is quiet by construction.  A raw target
appearing in the report, or a masked target that echoes the
raw value, is critical.  Secret-shaped or path-shaped
evidence anywhere in the report is a finding by code only;
the secret is never echoed into the audit receipt, the
findings list, an error message or a log line.  Forged
authority claims -- a report asserting it was authorized,
externally authorized or live-verified in ways its receipts
do not support -- are critical.  The findings vocabulary is
closed: every finding code belongs to the sealed findings
table with a fixed severity, and the status action exposes
that table so callers can see the whole vocabulary without
guessing.

## Findings vocabulary in detail

The closed findings table groups into four families.  Hash
family: report hash mismatch, chain head mismatch, envelope
hash mismatch, renderer mismatch and receipt chain broken,
each naming the envelope or channel it belongs to without
echoing the mismatched payload.  Completeness family:
missing planned receipt, missing final receipt, outcome
without envelope, receipt without envelope, outcome counts
mismatch, envelopes total mismatch, incomplete delivery and
partial delivery, so a report cannot hide a dropped
envelope by adjusting its summary counts.  Bounds family:
channel outside allowlist, masked target mismatch, cooldown
violation, cooldown suppression unjustified, retry bound
exceeded, dead-letter missing, attempt sequence
inconsistent, suppressed without reason and bounds outside
vocabulary, so policy-shaped claims are checked against the
sealed policy vocabulary rather than the report's own
description of it.  Honesty family, all critical:
fixture_as_live, ack_counted_as_fixed, no_change_delivered,
raw_target_in_report, masked_target_raw_echo,
secret_or_path_present, forged_authority_claim and
duplicate_resent.  Re-derivation failures are their own
codes -- envelopes_do_not_rederive and
rederive_inputs_refused -- so a caller can distinguish
"the report is internally consistent but does not match
the watch and policy it claims to come from" from "the
inputs needed to re-derive were themselves refused", and
neither is ever silently downgraded to a pass.  Severities
are fixed by the table: honesty findings are critical,
hash, completeness and bounds findings are high or medium
exactly as sealed, and the audit verdict is clean only when
the findings list is empty.

## The audit receipt and verify

The audit returns a hash-bound receipt naming the verdict,
the closed-vocabulary findings, the recomputed chain head
and the honesty flags: ack is not fixed, fixture is not
live, watch/cleared is not fixed, and no authority is
minted.  The receipt hash is unkeyed sha256: it proves
internal consistency against an anchored copy, not
authenticity, and the receipt says so in plain words.  The
verify action (`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify`, receipt passed as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`)
recomputes the audit receipt and, when the report rides
along, re-audits it and compares verdicts and findings, so
a receipt that was edited to hide a critical finding fails
verification even if its own hash was recomputed.  Verify
refuses forged authority: a receipt claiming clean over a
report that re-audits dirty is invalid, named by finding
code.

## Endpoint and plain-word parity

Plain words, the tool action and the endpoint action are
the same read: `audit proof alert delivery hardening audit
watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
audit watch delivery audit watch delivery` resolves to the
audit action, and the verify/recompute form to the verify
action.  On GET, the report and audit-receipt evidence ride
as JSON-encoded query fields under the same evidence cap as
the neighbouring reads; oversized evidence is refused by
name with a POST-the-body instruction, never truncated.
Prior/now evidence remains POST-only and is refused on GET
by name.  Unknown fields are refused, never silently
ignored, and evidence of the wrong type is refused by field
name.  Route descriptions name both new actions as pure
reads and restate that plan/deliver stay POST-only.

## Bounds, census and owed gates

No new tool is registered; the two actions live inside
`verify_fabric` and the census is unchanged at 1188/83/13,
delta-derived and CI-unproven.  The status bounds expose
the closed audit-findings table under its own key so the
vocabulary is discoverable.  The register description, the
plain-word examples and the graph outputs all name the new
actions and the audit-receipt output.  Recount is
delta-derived: +10 tests, +1,098 counted Python
lines.  Owed before any landing: the exact-head measurement
result (queued is not green), Striker Breaker and Merlin
seam review on the exact head, and rebase/recount as the
stack below lands.  No merge, delete, close or cancel is
part of this slice, and PR159/PR162 are untouched.

## Test inventory

Ten new tests cover: a clean audit receipt and its verify;
re-derivation with watch and policy, including a policy
that no longer re-derives the envelopes; fixture-as-live
and ack-as-fixed as critical findings; no_change delivered
as critical; dedupe/cooldown suppression justification and
duplicate resend; completeness gaps (missing planned/final
receipt, outcome without envelope); secret-shaped evidence
refused by code without echo; forged authority and
rehashed-report detection; plain-word, status-bounds and
endpoint GET parity, including plan/deliver and prior/now
staying POST-only on GET; and neighbour distinctness, so
the PR493 plan/verify plain words and the PR479 watch and
PR460 audit actions keep resolving to themselves.  Locally
the new class passes 10/10 and new plus neighbouring
delivery/watch/audit classes pass 40/40; the full file is
378/383 in a partial tree with the same 1 failure and 4
errors as the base partial tree 368/373 (stub-registry shape and
missing `nomorals.core`, CI-only, named honestly), so zero
new failures are introduced.
