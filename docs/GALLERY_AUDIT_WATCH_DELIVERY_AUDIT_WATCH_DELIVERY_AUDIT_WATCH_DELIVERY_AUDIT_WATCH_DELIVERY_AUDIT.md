# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #290
(`b9d94a5d77703838c9e6260960701900260c3ad0`). This slice adds
the read-only delivery audit over the gallery delivery
audit-watch delivery audit-watch delivery audit-watch
delivery reports PR #290 produces. The canonical
PR162 -> PR174 -> PR179 chain and PR159 are untouched, no
existing action changes meaning, and the registry census is
unchanged (1188 tools / 83 departments at the base,
delta-derived and CI-unproven until exact-head measurement
lands): this slice adds actions inside the existing
`world_render` organ, not a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` | GET pure read | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` | GET pure read | nothing |

The audit consumes the PR #290 delivery report
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`).
When the hash-verified watch receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`)
and the allowlist policy ride along, expected envelopes are
re-derived from the sealed policy spec plus the
hash-verified watch classification and compared with the
report. Verify consumes the audit receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`)
and re-audits when the report rides along. The audit sends
nothing, appends nothing, and publishes nothing:
deployed and published are always false.

## Hash-chain recomputation

The report hash is recomputed over the report core, every
receipt hash is recomputed over its body, and the chain
head must match the last receipt. A broken chain, a wrong
chain head, or a report hash mismatch is a named finding,
never a rounded-to-valid audit. The audit receipt itself
is hash-bound: verify recomputes its hash, its severity
counts, and its clean claim, and refuses findings outside
the closed vocabulary or with forged severities. The hash
is unkeyed sha256 — consistency and tamper-evidence
against an anchored head, not authenticity.

## Completeness

Every planned envelope must have a final receipt and a
matching outcome; ack, nack, partial, and dead-letter
outcomes must be complete and consistent with the receipt
chain. Missing receipts, receipts without envelopes,
outcomes without receipts, wrong outcome counts, and a
partial flag that disagrees with the outcomes are named
findings. Encode-only reports (no sender injected on the
surface) must say so consistently: a forged encode-only,
authorize, sender-called, or masked-target claim is a
named finding, and the sealed policy spec hash must match
the policy in the report.

## Dedupe, cooldown, retry bounds

Dedupe and cooldown are re-derived from the chain: a
duplicate acked delivery, a second attempt inside the
cooldown window, or attempts beyond the policy retry bound
are named findings. A forged prior chain is critical and
never exempted: prior receipts are verified as part of the
chain, so a caller cannot launder a resend through a
fabricated history. Dead-letter receipts must follow
exhausted bounded attempts; a dead-letter without the
attempts, or exhausted attempts without a dead-letter, is
incomplete by name.

## Critical semantics

Fixture-as-live is critical: a fixture envelope or receipt
claiming live delivery, on any row, is named at critical
severity. Ack-as-fixed is critical: an ack counted as a
fix, or `ack_is_not_fixed` not exactly true, is named.
Forged deployed or published claims are critical, as are
forged external-send, live-delivery, scheduler, and
persistence claims and a publish status other than
not_published. Raw targets are critical: only masked and
hashed targets may appear in a report. These findings fire
from a raw receipt scan first, so the critical semantics
are named even when the chain verifier also refuses.

## Secret and path refusal

Secret-shaped or filesystem-path evidence anywhere in the
report or audit receipt is a finding by code only
(`secret_or_path_present`); the offending value is never
echoed into findings, digests, errors, or receipts. Verify
refuses a secret-carrying audit receipt without echo for
the same reason. Findings carry only a code, a severity
from the closed map, an envelope hash when it is a
well-formed hash, and a channel when it is allowlisted —
nothing else from the evidence rides into the audit.

## Closed findings

The finding vocabulary is closed and severity-mapped,
extending the earlier delivery-audit findings with
encode-only, authorize-claim, masked-target, policy-spec
seal, and sender-called mismatches. A finding outside the
vocabulary, or with a severity other than the mapped one,
fails verify by name. Clean means exactly zero findings;
severity counts are recomputed, never trusted.

## Surfaces

Plain words name the audit: "audit gallery delivery audit
watch delivery audit watch delivery audit watch delivery"
resolves to the audit action and the verify-prefixed form
to audit verify; plain words never send, schedule, or
publish. Endpoint GET is a pure read: the audit action
itself rides GET, while report and audit-receipt payloads
are POST-only and never ride a query string. Delivery
stays POST-only (GET 405 any casing, plain-word deliver
included), preserved exactly as PR #290 left it.

## Honesty boundaries

- Deployed and published are always false; auditing a
  delivery report deploys and publishes nothing.
- Fixture is never live and ack is never fixed, in the
  report, the audit, and the verify receipt alike.
- The audit is read-only: it sends nothing, appends
  nothing, and holds no server-side state.
- Unkeyed sha256 receipts are consistency, not
  authenticity, and not a host deployment receipt.
- Counts in README and SUITE_RUNTIME are delta-derived
  (+10 tests, +1,039 Python lines) and CI-unproven until
  the exact-head measurement result lands; queued is not
  green. Striker Breaker and Merlin seam review on the
  exact head are owed before any merge decision.
- No merge, delete, close, or CI cancel is part of this
  slice, and the canonical PR162 -> PR174 -> PR179 chain
  and PR159 remain untouched.

## Tests

Ten new tests cover a clean audit receipt with verify,
envelope re-derivation from watch plus policy (including
tampered-watch refusal), encode-only report cleanliness
with forged encode-only/sender/policy-seal findings,
fixture-as-live critical, forged deployed/published and
authority claims critical, partial and incomplete naming,
missing-receipt completeness, dedupe/cooldown/retry
bounds, secret/path refusal without echo and raw-target
critical, and plain-word, describe, and endpoint GET
pure-read parity with payloads POST-only and delivery
GET 405 preserved.

## Report shape under audit

The audited report carries its kind and format, the watch
hash it encoded from, the sealed policy and its spec hash,
the envelopes with masked and hashed targets, the
hash-chained receipts including any caller-owned prior
chain, per-envelope outcomes, outcome counts, the partial
flag, encode-only and sender-called flags, and the honesty
flags: ack is not fixed, deployed and published false,
publish status not_published, and no external-send,
live-delivery, scheduler, or persistence claim. The audit
checks each of those fields against recomputation rather
than trusting the header: counts from outcomes, partial
from outcomes, chain head from receipts, envelopes from
watch plus policy, and flags from the closed claim rules.

## Re-derivation inputs

Re-derivation needs both the watch receipt and the policy;
either alone is refused as re-derive inputs, named as a
finding rather than silently skipped, because half an
input set would let a report claim envelopes it never
derived. The watch receipt is hash-verified strict before
its classification is used, so a tampered watch cannot
launder forged envelopes into a clean audit. When neither
input rides along, the audit still recomputes the chain,
completeness, bounds, and critical semantics from the
report alone, and records that envelopes were not
re-derived.

## What a clean audit does not prove

A clean audit proves internal consistency: the chain
recomputes, the envelopes re-derive, the outcomes are
complete, and no critical claim is forged. It does not
prove a human received anything, that a finding is fixed,
that fixture evidence became live, or that anything was
deployed or published — deployed and published remain
false in the audit receipt itself. Operators who need
stronger proof anchor the audit hash externally and treat
the unkeyed hash as tamper-evidence against that anchor,
which is the strongest claim this organ makes anywhere.

## Findings a reviewer should expect

A healthy encode-only report audits clean with zero
findings. The findings that matter operationally are the
critical ones — fixture-as-live, ack-as-fixed, forged
deployed or published, raw target, secret or path present
— because each means the report claims something this
organ can never honestly claim. High findings such as a
broken chain, envelopes that do not re-derive, duplicate
acked delivery, or a cooldown violation mean the delivery
history itself cannot be trusted as recorded. Lower
findings name completeness and consistency gaps that a
re-audit with the report, watch, and policy riding along
can usually localize to a single envelope or receipt.
Every finding is reproducible from the evidence alone:
same report, same watch, same policy, same findings, in
the same order, with the same audit hash. That
determinism is what makes the audit receipt worth
anchoring, comparing across polls, and feeding to the
next audit-watch in the chain.

The next slice in this chain watches these audit receipts over time; this audit is the poll it will compare, which is why clean, findings, severity counts, and the audit hash are all recomputed here rather than trusted.
