# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #335 (`b964309caa7e475ad6f9707f349a232d86045159`, itself stacked on PR #319). This slice adds the read-only delivery audit over the gallery delivery-audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery receipts PR #335 produces: the hash chain is recomputed, expected envelopes are re-derived from the sealed policy spec plus the hash-verified watch, ack/nack/partial/dead-letter completeness is checked per envelope, and the verify action re-derives the audit receipt. The canonical PR #162 -> PR #174 -> PR #179 chain and PR #159 are untouched, no existing action changes meaning, and the registry census is unchanged (1188 tools / 83 departments at the base, delta-derived and CI-unproven until exact-head measurement lands): this slice adds actions inside the existing `world_render` organ, not a new tool. Deployed and published are always false: auditing a delivery report is not deploying or publishing a gallery, and no receipt here can certify a host action. No merge, delete, close, or cancel is part of this slice.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` | GET pure read, report POST-only | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` | GET pure read, report/audit-receipt POST-only | nothing |

## Consumed evidence

The audit consumes the PR #335 delivery report (`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`, format `world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`) and, when they ride along, the hash-verified watch receipt (`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`) and the allowlist policy (`gallery_watch_delivery_policy`) for envelope re-derivation.

The audit receipt is returned in format `world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`, carried under `audit_receipt`, and the verify action consumes it as `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`. The audit sends nothing, appends nothing, and publishes nothing; delivery itself stays POST-only, and the report and audit-receipt payloads ride POST-only at the endpoint (400 on GET, named), while the audit and verify actions themselves are GET pure reads.

## Hash-chain recomputation

The report hash is recomputed from its core, the policy spec is resealed (`policy_spec_hash` against the sealed policy summary), and every receipt in the chain is recomputed in sequence: format, sequence number, previous-receipt hash from genesis or the prior chain head, status vocabulary, envelope hash shape, receipt hash, proof-level ordering (encoded, handed_off, received, acked — each level exactly the proof flags present), ack proof only on acked receipts, the always-false deployed/published claims, ack-is-not-fixed, and the live flag (live only for acked, live-labelled, non-fixture receipts; fixture is never live).

A broken chain is the critical finding `receipt_chain_broken`, a chain-head mismatch is named, and a forged prior chain inside the report is critical, never exempted into a cleaner audit. Envelope hashes and rendered hashes are recomputed, channels must be on the allowlist, targets must be masked (`***` present) with no raw target field anywhere in the report, and secret or filesystem-path evidence anywhere in the report is the critical finding `secret_or_path_present` by code only, never echoed.

## Expected envelopes re-derived

When the watch receipt and policy ride along, the audit re-derives the expected envelopes from the sealed policy spec plus the hash-verified watch classification: the watch receipt must pass the PR #319 watch verify before it classifies anything, the policy must parse inside its vocabulary, and the derived envelope hashes must match the report envelope set exactly, in order, with the watch hash bound. A tampered watch, a policy outside the vocabulary, or an envelope set that does not re-derive is named (`rederive_inputs_refused`, `envelopes_do_not_rederive`, `watch_hash_mismatch`), never rounded to a match.

Without watch and policy the audit still recomputes everything internal to the report and names `rederived_envelopes` false in the receipt, so the strength of the audit is never overstated.

## Completeness: ack, nack, partial, dead-letter

Per envelope, the audit requires a planned receipt and a final receipt whose hash the outcome names, an outcome for every envelope and no outcome without an envelope, and no receipt without an envelope. Outcome counts, live-ack and fixture-ack counts, and partial delivery (some envelopes delivered, some not) are recomputed from the outcomes and must match the report claims; partial delivery itself is a named finding, never rounded to success, and an incomplete non-encode-only delivery is named `incomplete_delivery`.

Retry bounds are re-derived from the sealed policy: attempts per envelope may not exceed the maximum, exhausted failed or nacked envelopes must dead-letter (`dead_letter_missing` otherwise), and suppressed receipts must carry their reason. Encode-only and authorize consistency is checked both ways: an encode-only or unauthorized report attempted nothing, an attempted receipt requires authorize exactly true, and `sender_called` must match the attempted receipts exactly.

## Dedupe and cooldown, forged critical

Duplicate acked delivery of the same envelope anywhere in the chain is the critical finding `duplicate_acked_delivery`, and a cooldown violation — a new attempt inside the sealed cooldown window for a different envelope on the same cooldown key — is critical in this generation closed findings vocabulary, upgraded from the earlier audit generations: dedupe and cooldown are the mechanisms that keep a caller-owned prior history honest, so forging past them is never a medium finding.

Fixture counted as live, ack counted as fixed, and forged deployed, published, publish-status, external-send, live-delivery, scheduler, or persistence claims are all critical findings, in the report core, in raw receipts, in envelopes, and in outcomes — the raw scan names them even when the chain verifier also refuses, so a broken chain never hides a forged claim. Findings are a closed vocabulary with sealed severities, published in the describe caps; a finding code outside the vocabulary, or with a forged severity, does not verify.

## Verify

Verify recomputes the audit receipt hash, refuses forged deployed/published/external-send/live-delivery/scheduler/persistence claims and a forged publish status, checks ack-is-not-fixed, validates every finding against the closed vocabulary and its sealed severity, recomputes severity counts and the clean claim, and — when the report rides along — re-audits it and refuses any findings or report hash that do not match the receipt. Secret or path evidence in the audit receipt itself refuses named without echo.

Verify is a GET pure read with the report and audit-receipt payloads POST-only; delivery itself remains POST-only with GET 405 in any casing, plain-word deliver included, and inapplicable parameters (the audit receipt on any action but its verify, the delivery report outside delivery-verify and this audit pair, authorize/prior/now outside delivery) refuse named rather than being silently ignored.

## Surfaces

Plain words name the audit and its verify (`audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery`, with `verify` for the verify action) and never send, schedule, or publish; neighbouring plain words for the PR #335 delivery, the PR #319 watch, and the earlier audit generations keep their actions. Describe caps name the closed findings vocabulary with severities.

The contract entry, register description, action capabilities (audit and verify MEM_READ), graph output (`render.gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`), parameters, and examples carry the two new actions on the existing `world_render` tool. The endpoint description names the audit pair, their GET pure-read split with report/audit-receipt POST-only payloads, and delivery POST-only preserved.

## Honesty

Fixture is never live, ack is never fixed, and deployed/published are always false, in findings, receipts, outcomes, and every claim field. The audit and report hashes are unkeyed sha256: consistency, not authenticity — they prove the audit recomputes from its own evidence and re-derives from the sealed spec plus hash-verified watch, not that a sender told the truth or that anything reached a host.

The audit claims no external send, no scheduler, and no persistence: prior delivery and the clock were caller-owned at delivery time, and this audit only reads the report the caller holds. A clean audit proves internal consistency of caller-supplied delivery evidence, nothing more, and the receipt says so.

## Tests and counts

Ten new tests cover clean audit receipt with verify, envelope re-derivation with watch and policy (including tampered-watch refusal), encode-only report cleanliness, fixture-as-live critical, forged deployed/published and related claims critical, secret/path no-echo with raw target refusal, completeness over missing planned/final receipts and outcomes, partial and incomplete naming, dedupe/cooldown/retry bounds, and plain-word/describe/endpoint GET pure-read parity with report/audit-receipt POST-only and delivery GET 405. Neighbouring delivery/watch/audit classes stay green.

Recounts are delta-derived and CI-unproven until exact-head measurement lands: +10 tests, +1,114 Python lines, census unchanged at 1188/83, ceilings never raised. Owed gates: exact-head measurement result (queued is not green), Striker Breaker and Merlin seam on the exact head. No merge, delete, close, or cancel in this slice.

## Failure modes, named

Every failure is a named finding rather than a silent default. A report that is not the PR #335 delivery format refuses named and the audit invents no report; a broken receipt chain, a resealed-policy mismatch, an envelope that does not recompute, a missing planned or final receipt, an outcome without an envelope, a retry bound exceeded, a missing dead-letter, a suppressed receipt without its reason, a proof level inconsistent with its flags, and outcome or ack counts that do not recompute are each findings in the closed vocabulary with sealed severities.

Forged claims — deployed, published, publish status, external send, live delivery, scheduler, persistence, ack-as-fixed, fixture-as-live — are critical wherever they appear, and secret or path evidence is a critical finding by code only, never echoed into the receipt, the digest, or an error message. Verify findings are likewise closed and `valid` is exactly their absence, never a score. No path clamps a bound, truncates a chain, exempts a forged prior, echoes a secret, raw target, or path, or claims deployment, publication, scheduling, persistence, or an external send. The next slice in this chain is the receipt-only watch over these audit receipts, with sealed thresholds and verify re-derivation; this slice does not pre-claim it.
