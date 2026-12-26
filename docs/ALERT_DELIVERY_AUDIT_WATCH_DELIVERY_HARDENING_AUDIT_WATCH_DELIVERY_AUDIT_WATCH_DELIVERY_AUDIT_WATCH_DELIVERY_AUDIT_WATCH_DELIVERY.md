# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Stacked successor on PR #333 (`290e0cfb9d036e2bc4ade9b8b9c979d37ed20740`, itself stacked on PR #316). This slice adds the delivery layer over the hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch receipts PR #333 produces: hash-verified watch events are encoded for allowlisted channels under the allowlist delivery policy, attempted only through an injected sender seam, and bound into hash-chained receipts that the verify action re-derives. Action names are distinct from the parallel proof chain and from every earlier hardening delivery generation: nothing here reuses those actions, formats, or parameter names, no existing action changes meaning, and the proof chain is untouched. The registry census is unchanged (1188 tools / 83 departments / 13 surfaces at the base, delta-derived and CI-unproven until exact-head measurement lands): this slice adds actions inside the existing `verify_fabric` organ, not a new tool. No merge, delete, close, or cancel is part of this slice, and the duplicate gallery chains are not touched by it.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` | POST-only | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` | POST-only | injected sender only; tool/endpoint surface plan-only rung-down named, no sender |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` | GET pure read | nothing |

## Consumed evidence

Delivery consumes the PR #333 watch receipt (`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`, format `proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`) and the allowlist `delivery_policy`. The watch receipt is re-derived through the PR #333 verify before anything is encoded: a tampered watch receipt, a snapshot edited after the fact, forged events, or a spec outside the sealed vocabulary is refused by name before any envelope exists, never encoded from unverified state and never exempted into a quieter delivery.

The delivery report is returned in format `proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1` with hash-chained receipts, carried under `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`, and the verify action consumes it under that same name. Prior delivery and the clock are caller-owned (`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_prior` and `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_now`, both POST-only at the endpoint): there is no scheduler, no persistence, and no server-side delivery state claimed anywhere in the report.

## Allowlisted envelopes and severity routing

The policy names allowlisted channels with validated targets, per-channel severities, and an enabled flag, plus the global minimum severity, cooldown, maximum attempts, retry backoff, and the fixture flag. Targets are masked in every envelope, receipt, outcome, and rendered payload: the raw target reaches only the injected sender envelope, never the report, and a secret-shaped target is refused by name without echo.

Event severity is a closed map (baseline, finding_resolved, and recovered low; finding_growth and rung_down high; fixture_as_live and ack_counted_as_fixed critical; new_finding at its highest finding severity), published in the status bounds. `no_change` is quiet by construction (`quiet_no_change_no_delivery`, no envelope, no sender call), and below-severity decisions are named in `decisions`, never silently dropped. Envelope count above the cap refuses named rather than truncating into a quieter delivery, and bounds outside their vocabulary refuse named, never clamp.

## Authorization and the injected sender

Delivery attempts happen only through an injected sender callable; there is no built-in sender, and the tool/endpoint surface is plan-only named: with no sender injected each envelope is a named `rung_down_no_sender_injected` outcome and no external send is claimed. Authorization is strict-bool: `authorized` and `external_authorized` must each be exactly `True` to attempt delivery — truthy values (`1`, `"true"`, `"yes"`, `[True]`) refuse named with the sender untouched, and `False` suppresses per envelope with the reason in the receipt detail.

Plain words plan only: authorize and sender never ride plain words, so an ask-surface delivery is a plan by construction even when the caller passes authorize. Sender results are contract-checked (status, evidence label live or fixture, provider reference bounded and secret-free); an invalid result is a named rung-down claiming nothing sent, a sender exception is a named rung-down by exception type only, secret-shaped detail is withheld without echo, and a fixture delivery reporting live evidence is refused as `fixture_as_live_refused` — fixture is never live, and ack is never fixed.

## Dedupe, cooldown, retry, dead-letter

Prior delivery is caller-owned and its hash chain is verified before use: a forged prior chain is refused, never exempted into a resend. Dedupe is by envelope hash and by watch/event/channel/target against delivered prior receipts (`duplicate_skipped`, sender not called); cooldown is by cooldown key against prior attempts inside the sealed window (`suppressed_cooldown`, sender not called, cooldown-until named).

Retry is bounded by the sealed maximum attempts with injected-clock exponential backoff named in `retry_plan` — no sleep, no scheduler claimed; exhausted failed or nacked attempts dead-letter with the bound named, and partial delivery (some envelopes delivered, some not) is named `partial_delivery`, never rounded to success. Receipts are hash-chained from genesis or the prior chain head, each binding envelope hash, dedupe and cooldown keys, watch receipt hash, event, channel, renderer, masked/hashed target, attempt, epoch, and proof level. Proof levels are ordered and honest: encoded is not handed_off, handed_off is not received, received is not acked, and ack is not a fix. Live deliveries count only live-labelled, non-fixture outcomes; fixture deliveries are counted separately and never relabelled.

## Verify

Verify recomputes the report hash, refuses forged fixed/external-send/scheduler/persistence claims and any authority not starting `none:`, recomputes the receipt chain and chain head, recomputes every envelope and rendered hash, refuses raw targets and missing masks, recomputes outcome counts, partial delivery, and live/fixture delivery counts, and — when the watch receipt and policy ride along — re-derives the expected envelopes from the hash-verified watch and refuses any envelope set that does not match. Forged authority, a tampered envelope, or a report edited after the fact — even with the report hash recomputed — does not verify: the findings are named, never rounded to valid.

Verify is a GET pure read over the report the caller holds, with capped strict-JSON evidence in the query; plan and deliver stay POST-only (405 on GET, plain words included) and prior/now evidence never rides a query string.

## Surfaces

Plain words name the plan and its verify (`plan proof alert delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery`, with `verify`/`recompute` for the verify action) and never send, schedule, or authorize; neighbouring plain words for the PR #333 watch, the PR #316 audit, and the earlier delivery generations keep their actions. Status bounds name the closed event-severity map and proof levels.

The register description, graph output (`proof.alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`), and action list carry the three new actions on the existing `verify_fabric` tool, with the deliver action in the execute/Post-only set and plan/verify in the read set (plan still POST-only at the endpoint because its policy rides the body). The endpoint description names the new actions, their POST-only plan/deliver and GET pure-read verify split, and the prior/now/report parameters.

## Honesty

Fixture is never live and ack is never fixed, in envelopes, receipts, outcomes, and every claim field. The receipt and report hashes are unkeyed sha256: consistency, not authenticity — they prove the report recomputes from its own evidence and re-derives from the hash-verified watch, not that a sender told the truth or that anything reached a host, and the report says so.

No external send is claimed on the tool/endpoint surface, where there is no sender; an attempted delivery claims only what the injected sender reported, at the proof level it reported. Scheduler and persistence are never claimed: prior delivery and the clock are caller-owned. A clean verify proves internal consistency of caller-supplied delivery evidence, nothing more.

## Tests and counts

Ten new tests cover masked plan with no-change quiet, tampered-watch and secret refusal without echo, strict-authorize truthy refusal with the no-sender rung-down named, injected-sender ack with dedupe against caller-owned prior delivery, cooldown suppression without a sender call, retry/backoff/dead-letter/partial naming, fixture-never-live proof levels, verify re-derivation with forged-authority refusal, plain-word/status/neighbour parity, and endpoint POST deliver with GET verify pure-read plus plan/deliver and prior/now 405s. Neighbouring watch/delivery/audit classes stay green.

Recounts are delta-derived and CI-unproven until exact-head measurement lands: +10 tests, +1,550 Python lines, census unchanged at 1188/83/13, ceilings never raised. Owed gates: exact-head measurement result (queued is not green), Striker Breaker and Merlin seam on the exact head. No merge, delete, close, or cancel in this slice.

## Failure modes, named

Every failure is a named outcome rather than a silent default. A tampered watch receipt refuses before encoding with the re-derivation findings named; a forged prior chain refuses before any dedupe or cooldown decision, so tampered history can never manufacture a resend or a suppression; a secret-shaped policy, target, sender detail, or previous state is refused or withheld without echo; and out-of-vocabulary bounds refuse before any envelope exists. Unauthorized and senderless deliveries suppress or rung down per envelope with the reason in the receipt detail, and the sender is not called for duplicate, cooldown-suppressed, unauthorized, or no-change envelopes.

Invalid sender results, sender exceptions, and fixture-as-live sender claims fail named per attempt and retry or dead-letter under the sealed bound, with the retry plan naming the injected-clock backoff rather than sleeping or scheduling. Verify findings are a closed list and `valid` is exactly their absence, never a score. No path clamps a cap, truncates envelopes, exempts a forged chain, echoes a secret or raw target, or claims a fix, a live fixture, scheduling, persistence, or an external send it did not attempt through the injected seam. The next slice in this chain is the read-only audit over these delivery receipts, with its own closed findings vocabulary and verify re-derivation; this slice does not pre-claim it.
