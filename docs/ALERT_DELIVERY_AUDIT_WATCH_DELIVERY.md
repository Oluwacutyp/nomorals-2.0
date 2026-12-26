# Proof alert delivery audit watch delivery (hardening)

`verify_fabric` actions
`alert_delivery_audit_watch_delivery_plan`,
`alert_delivery_audit_watch_deliver` and
`alert_delivery_audit_watch_delivery_verify`, stacked on the
audit-watch delivery slice (PR #164). This successor closes the
noted gaps in that slice; no new tool, census unchanged.

## What changed

- **Cooldown / prior-delivery suppression.** The policy may
  carry `cooldown_s` (0..86400); caller-owned prior delivery
  rides as `prior_receipts` or `prior_delivery` (a prior report
  or its receipts; disagreeing histories refused). An envelope
  whose event/channel/target was attempted inside the cooldown
  window is marked `suppressed_cooldown` in the plan and
  receipted suppressed on deliver — the sender is not called.
  Already-delivered envelopes stay `duplicate_skipped` and win
  over cooldown.
- **Bounded retry / injected clock.** The policy may carry
  `max_attempts` (1..5, default 1) and `retry_backoff_s`
  (0..3600). Failed/nacked/rung-down attempts retry up to the
  bound with exponential nominal backoff stamped from an
  injected clock (`clock` callable returning epoch/ISO/datetime,
  or `now`); exhausted failed/nacked envelopes dead-letter.
  Retry times are nominal: no sleep, no scheduler claimed.
- **Masked-target renderers.** Per-kind renderers
  (team_chat/email plain_text, webhook_digest json,
  incident_queue plain_short) render with the masked target
  only. The raw `target_ref` rides solely in the envelope
  handed to the injected sender; plans, channels, rendered
  bodies and receipts carry `target_masked` + hash.
- **Proof levels distinct.** Sender statuses
  `handed_off`/`received`/`acked`/`nacked` join legacy
  `delivered` (= received, not acked). Receipts and outcomes
  carry proof `{encoded, handed_off, received, acked, level}`;
  encoded != handed_off != received != acked, and only an
  `acked`/`delivered` live-labelled result on a non-fixture
  policy counts as a live delivery.
- **Fixture never live, ack never fixed.** A fixture policy
  (`fixture: true`, strict bool) with a live sender label is
  refused by name (`fixture_as_live_refused`); reports carry
  `ack_is_not_fixed: true`, `fixed_claimed: false`, and
  external/scheduler/persistence claims all false. Sender
  detail/provider refs are secret-screened, exception messages
  are never echoed.
- **Strict authorize, injected sender only.** `authorized` and
  `external_authorized` must be exactly `True` (bool); the
  tool/endpoint surface injects no sender, so surface deliver
  is a named rung-down and no external send is claimed.
- **Hash-chained receipts, verify re-derives.** Every outcome
  appends a hash-chained receipt (masked target, proof,
  attempt, retry time). Verify recomputes the chain, envelope
  hashes (hardened and legacy #164 bodies), counts, partial
  flag and report receipt, refuses fixture-as-live /
  ack-as-fixed / forged authority, and — when the watch
  receipt and policy ride along — re-derives the envelopes
  and decisions from them.

## Surfaces

- Plain words plan only ("proof alert delivery audit watch
  delivery cooldown retry"); explicit tool wins; plain words
  never send or authorize.
- Endpoint `/v1/devon/verify-fabric`: plan/deliver POST-only,
  `watch_delivery_prior`/`watch_delivery_now` POST-only and
  never query evidence (GET 405), delivery-verify GET
  pure-read with capped strict-JSON evidence, POST parity;
  GET deliver/plan/text 405 in every casing.
- Counts recount delta-derived (+10 tests, +958 counted
  Python lines, +652 in `nomorals/`), CI-unproven, exact-head
  measurement owed. No live delivery claimed on the surface.
