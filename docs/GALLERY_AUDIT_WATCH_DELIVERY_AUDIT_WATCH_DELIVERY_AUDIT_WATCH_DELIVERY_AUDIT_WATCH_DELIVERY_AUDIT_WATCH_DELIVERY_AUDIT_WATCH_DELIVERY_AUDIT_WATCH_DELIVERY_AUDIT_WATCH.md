# Gallery delivery audit + audit-watch (stacked on #715)

Successor slice on the existing `world_render` tool. No new tool;
census unchanged 1188/83. Read-only delivery audit, receipt-only
audit-watch and verify over PR715 gallery delivery receipts,
closing delivery -> delivery-audit -> audit-watch. PR715 is
duplicate-chain; successor only, canonical PR162 chain and PR159
untouched, no close/reconcile.

- Audit recounts report/policy-seal/chain/head/envelope hashes and
  outcome/live/fixture counts; closed findings, dead-letter and
  partial named, duplicate acked critical.
- Audit-watch diffs successive audits under sealed thresholds
  (label, finding severities, ack-rate floor/drop, dead-letter
  growth); closed events baseline/no_change/new_finding/
  finding_resolved/dead_letter_growth/ack_rate_drop/
  fixture_as_live/recovered/rung_down; fixture-as-live alarms
  every poll.
- Fixture != live, ack/watch != fixed. Unkeyed sha256 is
  consistency, not authenticity. Deployed/published always false.
- Receipt-only, no external send, no sender called; secret/path
  refusal by code only never echoed, caps refuse named never
  clamp; plain-word + GET pure-read, payloads POST-only,
  delivery POST-only GET 405. Verify re-derives and refuses
  forged authority.
- Counts delta-derived (+14 tests), CI-unproven.

## Audit semantics in detail

The audit is a pure read over a caller-held PR715 delivery report.
It never calls a sender, never schedules, never persists and never
publishes. It recounts, from the report bytes alone: the report
hash over the core fields, the sealed policy-spec hash, the
hash-chained receipt chain and its head, every envelope hash and
rendered hash, the envelopes total, prior/new receipt counts, the
outcome counts by final status, live versus fixture ack counts,
partial-delivery consistency, encode-only and sender-called
consistency against attempted receipts in the new chain segment,
and authorize-claim consistency. When the PR688 watch receipt and
policy ride along, envelopes are re-derived through the PR715
delivery verify and any invalidity is named as a finding rather
than silently trusted. Masked targets must be present, raw targets
must be absent, and channels must stay inside the allowlist.
Duplicate acked envelopes and duplicate envelope hashes are named.
Every envelope must have an outcome and every outcome must bind a
receipt in the chain. Proof levels must be one of encoded,
handed_off, received or acked, and an acked receipt must carry the
acked proof level: encoded is not handed off, handed off is not
received, and received is not acked. Ack is not fixed.

Closed finding vocabulary, with severities: secret_or_path_present
(critical), report_hash_mismatch (critical), deployed_claim_forged
(critical), published_claim_forged (critical),
external_send_claim_forged (critical), live_delivery_claim_forged
(critical), scheduler_claim_forged (critical),
persistence_claim_forged (critical), publish_status_claim_forged
(high), ack_counted_as_fixed (critical), policy_spec_seal_mismatch
(high), fixture_as_live (critical), receipt_chain_broken
(critical), chain_head_mismatch (critical), receipt_count_mismatch
(high), envelopes_total_mismatch (high), envelope_hash_mismatch
(high), channel_outside_allowlist (high), raw_target_in_report
(critical), masked_target_missing (high), outcome_counts_mismatch
(high), outcome_status_outside_vocabulary (high),
partial_delivery_mismatch (medium), live_acks_mismatch (high),
fixture_acks_mismatch (high), encode_only_mismatch (high),
authorize_claim_mismatch (high), sender_called_mismatch (high),
duplicate_acked_delivery (critical), duplicate_envelope (high),
receipt_without_envelope (high), envelope_without_outcome (high),
outcome_without_receipt (high), proof_level_mismatch (high),
delivery_verify_invalid (high), dead_letter_present (high),
partial_delivery_present (medium), suppressed_present (low),
nacked_present (medium) and failed_present (medium). No other
finding code can be issued by this slice, and the audit receipt
binds the findings, severity counts, recounts, ack rate, dead
letter count and report/watch/chain hashes under its own hash.

## Audit-watch semantics in detail

The audit-watch diffs one current delivery audit (supplied directly
or derived from a delivery report) against a caller-owned previous
audit-watch receipt or audit receipt. Previous state is
hash-verified strict: an unverifiable previous receipt, an
unverifiable current audit, or no audit/report at all produces a
named rung_down event instead of a fabricated baseline, and a later
valid poll after rung_down produces recovered. Thresholds are
sealed into the watch receipt under a spec hash: label (at most 80
chars, secret/path refused never echoed), finding severities (a
non-empty subset of critical/high/medium/low), ack-rate floor and
ack-rate drop (numbers in 0..1, booleans refused), and dead-letter
growth (an integer in 0..512). Caps refuse named and are never
clamped, coerced or truncated.

Closed event vocabulary, with severities: baseline (low),
no_change (low), new_finding (high), finding_resolved (low),
dead_letter_growth (high), ack_rate_drop (high), fixture_as_live
(critical), recovered (low) and rung_down (medium). A fixture
counted as live alarms on every poll and is never deduped away by
no_change, dedupe or cooldown. The watch receipt binds the sealed
spec, the audit snapshot (finding codes, severity counts, acked,
outcomes total, ack rate, dead-letter count, fixture-as-live flag),
the previous receipt hash and the event list under its own hash.
Watch is not fixed, and a watch receipt is not a delivery.

## Verify semantics

Audit verify and audit-watch verify are pure reads. They refuse
secret/path-bearing receipts without echoing the value, recount the
receipt hash and spec seal, check deployed/published/external-send/
live-delivery claims are exactly false, publish status is
not_published, ack_is_not_fixed is exactly true, and every finding
or event stays inside the closed vocabulary with its sealed
severity. Audit verify additionally re-derives the audit from the
delivery report when one rides along and refuses a receipt that
does not re-derive. Forged authority is refused even when the
forgery is rehashed, because the semantic claims are checked
independently of the hash. Unkeyed sha256 is consistency, never
authenticity: these receipts prove internal agreement, not who
issued them.

## Surface parity

The four actions live on the existing world_render tool and the
existing POST /v1/devon/world-render endpoint; no new tool and no
new route, so the census is unchanged at 1188/83. Audit,
audit-watch and both verifies are GET pure-read in the sense that
GET never delivers, encodes, sends or publishes, while every
payload (delivery report, audit receipt, previous receipt, watch
receipt) is POST-only and never rides a query string. Delivery
itself remains POST-only with GET refused 405, plain-word deliver
included. Plain words select the audit with "audit" plus the full
gallery delivery phrase, the audit-watch with "watch" plus that
phrase plus "audit", and either verify with a leading verify or
recompute; authorize and sender never ride plain words. Parameter
slots reuse the PR688/PR715 cycle names and internal identifiers
abbreviate to _g715_*, following the PR715 deviation, while public
action names extend the chain by _audit, _audit_verify,
_audit_watch and _audit_watch_verify. The branch name is likewise
abbreviated so the full git ref stays within 255 bytes.

## Honesty bounds

Fixture is never live. Ack and watch are never fixed. Deployed and
published are always false, publish status is always
not_published, and no external send, scheduler or persistence is
claimed by this organ. Counts in README, SUITE_RUNTIME and
ARCHITECTURE are delta-derived and CI-unproven until exact-head
measurement lands; a queued measurement run is not green. Lint
ceilings are never raised and counts are never blindly
re-recorded. The canonical PR162 chain and PR159 are untouched;
this successor continues the duplicate gallery chain only and does
not reconcile or close anything.

## Testing and evidence

Fourteen new tests cover this slice. The audit tests cover an
encode-only delivery recount with verify re-derivation, a live
acked delivery auditing clean while ack stays not fixed, tampered
report hash and forged deployed/published/outcome-count claims, a
fixture delivery auditing as fixture acks with zero live acks and
a forged fixture-as-live report raising the critical finding and
the every-poll watch event, secret refusal by code with no echo
plus receipt-cap refusal named and never clamped, dead-letter and
partial-delivery findings from a mixed sender, and audit-verify
refusing a rehashed clean forgery and a secret-bearing receipt.
The audit-watch tests cover baseline, no_change and verify, a
report-only poll, new_finding with dead_letter_growth and
ack_rate_drop followed by finding_resolved, rung_down with no
input, recovered after rung_down, a forged previous receipt
runging down instead of being trusted, and every sealed-spec cap
refusing named. Surface tests cover plain-word audit, audit-watch
and both verifies, describe listing all four actions, endpoint
POST audit and audit-watch, GET payload refusal as POST-only 400
for all four actions, GET delivery refusal 405, and register
capabilities mapping all four actions to MEM_READ with the stacked
description present. Predecessor audit, audit-watch and delivery
classes are re-run alongside the new class in a partial tree with
local version and registry stubs outside the PR tree, named
honestly; the full test file result and the exact-head measurement
run are reported in the PR packet, with queued never reported as
green. Striker Breaker and Merlin seam clears are owed on the
exact head, and rebase plus recount are owed as the stack below
lands. No merge, delete, close or cancel is performed by this
slice, and no external send is claimed anywhere in its receipts.

Evidence discipline for this slice mirrors the chain: exact heads
only, hash recount before any claim, closed vocabularies instead
of free text, refusal by code instead of echo, and every number
either measured on the exact head or labelled delta-derived and
CI-unproven until measurement proves it.

## Delivery over PR729 audit-watch (stacked on #729)

Gallery delivery-audit-watch delivery (stacked on #729): delivery+verify over PR729 audit-watch receipts on world_render closing audit-watch -> delivery, hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint encode-only named, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, plain-word + delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR729 duplicate-chain successor only, do not close/reconcile.

The delivery layer encodes hash-verified PR729 audit-watch events (baseline, no_change quiet, new_finding, finding_resolved, dead_letter_growth, ack_rate_drop, fixture_as_live, recovered, rung_down) for allowlisted channels with masked and hashed targets under a sealed policy spec. Attempts happen only through an injected sender seam with strict-bool authorize exactly True; the tool and endpoint surfaces are encode-only named, delivery is POST-only with GET refused 405 in any casing including plain words, and verify is a GET pure read with the report POST-only. Tampered watch receipts rung down before any sender call, dedupe and cooldown run over caller-owned prior delivery with forged prior chains refused rather than exempted into a resend, bounded retry dead-letters and names partial delivery, and receipts are hash-chained across planned, attempted, handed_off, received, acked, nacked, failed, dead_letter and suppressed with proof levels encoded, handed_off, received and acked kept distinct. Fixture is never live, ack and watch are never fixed, deployed and published are always false, no external send is claimed, secret and path refusal is by code only and never echoed, and caps refuse named and are never clamped. The receipt hash is unkeyed sha256 consistency, not authenticity. Tests cover encode-only masked planned and suppressed receipts with verify, no_change quiet, tampered watch rung-down with the sender untouched, strict authorize, injected-sender ack with dedupe and forged-prior refusal, cooldown, retry dead-letter with partial named, fixture ack never live and fixture-as-live refused, verify refusing forged deployed, published and ack claims, re-derive mismatch and secret no-echo, policy caps and invalid sender results, rung_down and new_finding events delivered, plain words with neighbouring actions preserved, endpoint POST parity with GET 405 and verify pure-read, and register capabilities MEDIA for delivery and MEM_READ for verify. Census is unchanged at 1188/83, counts are delta-derived and CI-unproven until exact-head measurement, and Striker Breaker plus Merlin seam clears are owed on the exact head. Canonical PR162 chain and PR159 are untouched; PR729 is duplicate-chain, successor only, with no close or reconcile and no merge, delete, close or cancel performed by this slice.

## Delivery audit + audit-watch over PR762 delivery (stacked on #762)

Gallery delivery audit+audit-watch+verify (stacked on #762): delivery audit + audit-watch + verify over PR762 delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, forged deployed/published/external/fixed claims critical, sealed zero thresholds, fixed_claimed=false, deployed/published always false, hash recount of report/policy seal/receipt chain/envelopes/outcome counts, closed findings and closed events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

The audit layer recounts PR762 delivery outcomes as sent
(acked/received/handed_off) vs plan-only (planned/suppressed),
keeps absent envelopes/outcomes/receipts totals present-or-null
(never zero-filled, dead-letter delta unknown when either side
is null), re-derives every envelope dedupe/cooldown delivery
key from watch/event/channel/target hash (mismatch critical),
counts duplicate delivery keys, flags a plan-only report or
planned/suppressed receipt carrying a sender hash or provider
ref, and treats forged deployed/published/external-send/fixed
claims as critical while its own receipts always carry
fixed_claimed=false and deployed/published=false. The
audit-watch layer is receipt-only over successive audits with
sealed thresholds (zero ack-rate floor/drop and zero
dead-letter growth are valid and sealed by the spec hash),
closed events baseline/no_change/new_finding/finding_resolved/
dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/
rung_down, fixture-as-live alarming every poll, and tampered
previous state rung-down named with comparison not claimed.
Verify re-derives audit and watch receipts and refuses forged
authority. Audit/audit-watch/verify are GET pure-read with
payloads POST-only; delivery stays POST-only GET 405.
Fixture is never live, ack/watch is never fixed, receipt-only,
no sender called, no external send claimed. Counts
delta-derived (+14 tests), CI-unproven.

## Delivery of audit-watch over PR775 receipts (stacked on #775)

Gallery delivery-of-audit-watch+verify (stacked on #775): delivery-of-audit-watch + verify over PR775 audit-watch receipts on world_render closing audit-watch -> delivery, summary-only injected sender (hashes/masked target/closed summary only, never raw target or rendered payload), strict-bool authorize exactly True, plan-only named with no sender or unauthorized, dirty audit-watch snapshot advisory only never a gate, tampered watch rung-down sender not called, dedupe/cooldown over hash-verified prior, bounded retry/dead-letter, partial named, hash-chained receipts, deployed/published/external_send_claimed/fixed_claimed always false, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code only never echoed, caps refuse named never clamp, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

The delivery layer encodes hash-verified PR775 audit-watch
events for allowlisted channels with masked/hashed targets
and a sealed policy spec. A sender attempt happens only
through a summary-only injected sender seam: the sender
receives hashes, the masked target and the closed summary
only, never the raw target and never the rendered
payload/body, and only when authorize is exactly True
(strict bool; truthy values refused, sender not called).
With no sender injected or without authorization the
surface is plan-only named (plan_only_no_sender /
plan_only_unauthorized), nothing sent and nothing claimed
sent. A dirty audit-watch snapshot (clean=false, findings
present) is advisory only and never gates encoding or a
sender attempt. Tampered watch receipts rung down named
before any sender call; dedupe/cooldown run over the
caller-owned hash-verified prior chain (forged prior
refused, never exempted into a resend); bounded
retry/dead-letter and partial delivery are named;
receipts are hash-chained with proof encoded != handed_off
!= received != acked. Every envelope, receipt, report and
verify output carries deployed=false, published=false,
external_send_claimed=false and fixed_claimed=false.
Delivery is POST-only (GET 405 any casing, plain-word
deliver GET 405); verify is a GET pure read with the
report POST-only and re-derives envelopes from the watch
receipt and policy. Fixture is never live, ack/watch is
never fixed, receipt-only, no external send claimed.
Counts delta-derived (+14 tests), CI-unproven.

## Delivery audit + audit-watch over PR792 receipts (stacked on #792)

Gallery delivery audit+audit-watch+verify (stacked on #792): delivery audit + audit-watch + verify over PR792 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

The audit layer recounts sent vs plan-only outcomes from
PR792 summary-only delivery reports, re-derives envelope
dedupe/cooldown delivery keys, counts duplicate keys, and
keeps present-or-null totals null when envelopes, outcomes
or receipts are absent (never zero-filled; dead-letter
delta unknown when either side is null). Summary-only,
plan-only and delivery-claim mismatches are flagged, a
forged dirty-advisory gate is critical (a dirty snapshot
is advisory only and never gates), and forged deployed,
published, external-send or fixed claims are critical;
every audit/watch/verify output carries deployed=false,
published=false, external_send_claimed=false and
fixed_claimed=false. Audit-watch is receipt-only with
sealed thresholds (zero thresholds valid, sealed by spec
hash), closed events, and verify re-derives. Audit,
audit-watch and verify are GET pure-read with payloads
POST-only; delivery stays POST-only GET 405. Fixture is
never live, ack/watch is never fixed, receipt-only, no
external send claimed. Counts delta-derived (+14 tests),
CI-unproven, ceilings never raised.

## Delivery-of-audit-watch over PR818 receipts (stacked on #818)

Gallery delivery-of-audit-watch+verify (stacked on #818): delivery + verify over PR818 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile. Counts delta-derived (+14 tests, 61,637 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The delivery layer encodes hash-verified PR818 audit-watch events for allowlisted channels and attempts handoff only through a summary-only injected sender seam: the sender sees hashes, the masked target and a closed summary, never the raw target and never the rendered payload or body. With no sender, or authorize not exactly True, the surface is plan-only named and nothing is claimed sent; a tampered watch receipt or forged prior chain is refused before any sender call, rung-down named. A dirty audit-watch snapshot is advisory only and never gates encoding or a sender attempt. Dedupe suppresses an already-acked envelope and cooldown suppresses inside the sealed window, both without a sender call; bounded retry records retry_plan entries and exhaustion dead-letters, partial delivery is named, and every receipt is hash-chained with proof encoded, handed_off, received and acked kept distinct. Fixture evidence is never live, ack/watch is never fixed, and deployed, published, external_send_claimed and fixed_claimed are always false in every envelope, receipt, report and verify output. Verify re-derives the report hash, chain, envelope hashes, outcome counts and, when watch and policy are supplied, the envelopes themselves; secret or path shaped input is refused by code only, never echoed, and caps refuse named, never clamped.

## Delivery audit + audit-watch over PR840 receipts (stacked on #840)

Gallery delivery audit+audit-watch+verify (stacked on #840): delivery audit + audit-watch + verify over PR840 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,651 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile.

The audit layer is read-only over a caller-held PR840 delivery report: it recounts sent versus plan-only outcomes, keeps present-or-null totals null rather than zero-filling them, re-derives envelope dedupe and cooldown delivery keys (a mismatch is critical), counts duplicate delivery keys, flags a plan-only report carrying a sender hash, and flags summary-only, plan-only, delivery-claim and forged dirty-advisory-gate mismatches, because a dirty snapshot is advisory only and never a gate. Forged deployed, published, external-send or fixed claims are critical even when rehashed, fixture evidence counted as live is critical on every watch poll, and ack or watch is never fixed. The audit-watch layer polls one hash-verified audit receipt against a caller-owned previous receipt under sealed thresholds, where zero thresholds are valid and sealed by spec hash, emitting only closed events: baseline, no_change, new_finding, finding_resolved, dead_letter_growth, ack_rate_drop, fixture_as_live, recovered and rung_down. Verify re-derives the audit and watch receipts from their inputs and refuses forged authority. Audit, audit-watch and verify are GET pure-read with payloads POST-only; the underlying delivery stays POST-only with GET 405. Secret or path shaped input is refused by code only, never echoed, caps refuse named and never clamp, no sender is called, no external send is claimed, and deployed, published, external_send_claimed and fixed_claimed are always false in every audit, watch and verify output. The receipt hash is unkeyed sha256 consistency, not authenticity. Duplicate gallery chain: PR159 is the duplicate and PR162 is canonical; the team call is preserved, PR159 and PR162 are untouched, both must not land, and neither is closed or reconciled here.

## Delivery-of-audit-watch over PR876 receipts (stacked on #876)

Gallery delivery-of-audit-watch+verify (stacked on #876): delivery + verify over PR876 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,693 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The delivery layer encodes hash-verified PR876 audit-watch events for allowlisted channels and attempts handoff only through a summary-only injected sender seam: the sender sees hashes, the masked target and a closed summary, never the raw target and never the rendered payload or body. With no sender, or authorize not exactly True, the surface is plan-only named and nothing is claimed sent; a tampered watch receipt or forged prior chain is refused before any sender call, rung-down named. A dirty audit-watch snapshot is advisory only and never gates encoding or a sender attempt. Dedupe suppresses an already-acked envelope and cooldown suppresses inside the sealed window, both without a sender call; bounded retry records retry_plan entries and exhaustion dead-letters, partial delivery is named, and every receipt is hash-chained with proof encoded, handed_off, received and acked kept distinct. Fixture evidence is never live, ack/watch is never fixed, and deployed, published, external_send_claimed and fixed_claimed are always false in every envelope, receipt, report and verify output. Verify re-derives the report hash, chain, envelope hashes, outcome counts and, when watch and policy are supplied, the envelopes themselves; secret or path shaped input is refused by code only, never echoed, and caps refuse named, never clamped.

## Delivery audit + audit-watch over PR883 receipts (stacked on #883)

Gallery delivery audit+audit-watch+verify (stacked on #883): read-only delivery audit, receipt-only audit-watch and verify over PR883 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,707 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The audit layer recounts a caller-held PR883 delivery report without calling any sender: sent and plan-only outcomes are recounted separately, totals that are absent stay null and are never zero-filled, and each envelope dedupe/cooldown delivery key is re-derived from its sealed inputs so a mismatch is critical and duplicate keys are counted rather than silently merged. A plan-only outcome carrying a sender hash, summary-only or delivery-claim mismatches, and any claim that a dirty audit-watch snapshot gated delivery are flagged, because a dirty snapshot is advisory only and never a gate. Forged deployed, published, external-send or fixed claims are critical findings, never facts: deployed, published, external_send_claimed and fixed_claimed are always false in every audit receipt, watch receipt and verify output. The audit-watch diffs hash-verified audit receipts under sealed zero thresholds with closed events, verify re-derives the audit and watch hashes, findings, events and precedence and refuses forged claims, secret or path shaped input is refused by code only and never echoed, and caps refuse named, never clamped. Fixture evidence is never live, ack/watch is never fixed, and no external send is claimed.

## Delivery-of-audit-watch over PR903 receipts (stacked on #903)

Gallery delivery-of-audit-watch+verify (stacked on #903): delivery + verify over PR903 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,721 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The delivery layer encodes hash-verified PR903 audit-watch events for allowlisted channels and attempts handoff only through a summary-only injected sender seam: the sender sees hashes, the masked target and a closed summary, never the raw target and never the rendered payload or body. With no sender, or authorize not exactly True, the surface is plan-only named and nothing is claimed sent; a tampered watch receipt or forged prior chain is refused before any sender call, rung-down named. A dirty audit-watch snapshot is advisory only and never gates encoding or a sender attempt. Dedupe suppresses an already-acked envelope and cooldown suppresses inside the sealed window, both without a sender call; bounded retry records retry_plan entries and exhaustion dead-letters, partial delivery is named, and every receipt is hash-chained with proof encoded, handed_off, received and acked kept distinct. Fixture evidence is never live, ack/watch is never fixed, and deployed, published, external_send_claimed and fixed_claimed are always false in every envelope, receipt, report and verify output. Verify re-derives the report hash, chain, envelope hashes, outcome counts and, when watch and policy are supplied, the envelopes themselves; secret or path shaped input is refused by code only, never echoed, and caps refuse named, never clamped.

## Delivery audit + audit-watch over PR916 receipts (stacked on #916)

Gallery delivery audit+audit-watch+verify (stacked on #916): read-only delivery audit, receipt-only audit-watch and verify over PR916 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,735 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The audit layer recounts a caller-held PR916 delivery report without calling any sender: sent and plan-only outcomes are recounted separately, totals that are absent stay null and are never zero-filled, and each envelope dedupe/cooldown delivery key is re-derived from its sealed inputs so a mismatch is critical and duplicate keys are counted rather than silently merged. A plan-only outcome carrying a sender hash, summary-only or delivery-claim mismatches, and any claim that a dirty audit-watch snapshot gated delivery are flagged, because a dirty snapshot is advisory only and never a gate. Forged deployed, published, external-send or fixed claims are critical findings, never facts: deployed, published, external_send_claimed and fixed_claimed are always false in every audit receipt, watch receipt and verify output. The audit-watch diffs hash-verified audit receipts under sealed zero thresholds with closed events, verify re-derives the audit and watch hashes, findings, events and precedence and refuses forged claims, secret or path shaped input is refused by code only and never echoed, and caps refuse named, never clamped. Fixture evidence is never live, ack/watch is never fixed, and no external send is claimed.

## Delivery-of-audit-watch over PR928 receipts (stacked on #928)

Gallery delivery-of-audit-watch+verify (stacked on #928): delivery + verify over PR928 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,749 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The delivery layer encodes hash-verified PR928 audit-watch events for allowlisted channels and attempts handoff only through a summary-only injected sender seam: the sender sees hashes, the masked target and a closed summary, never the raw target and never the rendered payload or body. With no sender, or authorize not exactly True, the surface is plan-only named and nothing is claimed sent; a tampered watch receipt or forged prior chain is refused before any sender call, rung-down named. A dirty audit-watch snapshot is advisory only and never gates encoding or a sender attempt. Dedupe suppresses an already-acked envelope and cooldown suppresses inside the sealed window, both without a sender call; bounded retry records retry_plan entries and exhaustion dead-letters, partial delivery is named, and every receipt is hash-chained with proof encoded, handed_off, received and acked kept distinct. Fixture evidence is never live, ack/watch is never fixed, and deployed, published, external_send_claimed and fixed_claimed are always false in every envelope, receipt, report and verify output. Verify re-derives the report hash, chain, envelope hashes, outcome counts and, when watch and policy are supplied, the envelopes themselves; secret or path shaped input is refused by code only, never echoed, and caps refuse named, never clamped.

## Delivery audit + audit-watch over PR947 receipts (stacked on #947)

Gallery delivery audit+audit-watch+verify (stacked on #947): read-only delivery audit, receipt-only audit-watch and verify over PR947 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,763 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

The audit layer recounts a caller-held PR947 delivery report without calling any sender: sent and plan-only outcomes are recounted separately, totals that are absent stay null and are never zero-filled, and each envelope dedupe/cooldown delivery key is re-derived from its sealed inputs so a mismatch is critical and duplicate keys are counted rather than silently merged. A plan-only outcome carrying a sender hash, summary-only or delivery-claim mismatches, and any claim that a dirty audit-watch snapshot gated delivery are flagged, because a dirty snapshot is advisory only and never a gate. Forged deployed, published, external-send or fixed claims are critical findings, never facts: deployed, published, external_send_claimed and fixed_claimed are always false in every audit receipt, watch receipt and verify output. The audit-watch diffs hash-verified audit receipts under sealed zero thresholds with closed events, verify re-derives the audit and watch hashes, findings, events and precedence and refuses forged claims, secret or path shaped input is refused by code only and never echoed, and caps refuse named, never clamped. Fixture evidence is never live, ack/watch is never fixed, and no external send is claimed.
