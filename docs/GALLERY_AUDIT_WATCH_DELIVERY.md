# Gallery audit watch delivery

`world_render` actions `gallery_audit_watch_delivery` and
`gallery_audit_watch_delivery_verify`, stacked on the gallery
audit watch (`gallery_audit_watch`, PR #159). No new tool;
census unchanged (1188/83). The watch slice is receipt-only;
this slice encodes its hash-verified events for delivery and
attempts them only through an injected sender seam.

## Discipline

- **Injected sender only.** There is no built-in sender. The
  tool and endpoint surfaces inject none, so they are
  **encode-only by name**: envelopes are planned, a
  `suppressed` receipt names `rung_down_no_sender_encode_only`,
  and nothing is sent or claimed sent. A host that wants real
  delivery calls `world_render(..., delivery_sender=callable,
  delivery_clock=callable)` programmatically.
- **Strict authorize.** `gallery_watch_delivery_authorize`
  must be exactly `True` (bool). Truthy values (`1`, `"true"`,
  `"yes"`) refuse named and the sender is never called;
  `False`/absent suppresses with
  `unauthorized_encode_only`. Plain words never authorize:
  "deliver gallery audit watch" encodes only, negation
  included.
- **Hash-verified watch receipt.** The watch receipt must
  re-derive through `gallery_audit_watch_verify` before any
  envelope is encoded; tampered watch state refuses.
- **Channel allowlist + renderers.** `webhook` (JSON),
  `email` (plain-text subject/body), `chat` (plain text),
  `log` (plain line), `pager` (plain short). Targets are
  validated per channel (https webhook without credentials/
  query, email shape, `#room`/`@handle`, log/pager slugs or
  phone) and **masked** everywhere except the envelope handed
  to the sender; receipts bind `target_hash` only.
- **Events.** `no_change` is quiet (named decision, no
  envelope). Severities: baseline/finding_resolved/recovered
  low, provision_regression/rung_down high, forged_claim
  critical, new_finding at its findings' highest severity.
  Policy `min_severity` and per-channel `min_severity`/
  `enabled` gate routing; below-minimum and disabled are
  named decisions, never silent drops.
- **Dedupe/cooldown, caller-owned.** `gallery_watch_delivery_prior`
  carries the previous delivery report/receipts; the chain is
  hash-verified strict. An already-acked envelope is
  `suppressed` (`duplicate_already_acked`, sender not called);
  a delivery inside `cooldown_s` for the same
  event+channel+target is `suppressed` (`cooldown`).
- **Hash-chained receipts.** `planned`, `attempted`,
  `handed_off`, `received`, `acked`, `nacked`, `failed`,
  `dead_letter`, `suppressed` — each receipt binds envelope,
  dedupe/cooldown keys, masked target, attempt, epoch,
  evidence label and the previous receipt hash.
- **Bounded retry via injected clock.** `max_attempts`
  (1..5) with exponential `retry_backoff_s`; the retry plan
  names `retry_at_epoch` from the injected clock (no
  sleeping, no scheduler claim). Exhaustion dead-letters.
- **Partial delivery named.** `partial_delivery` is true when
  some envelopes reached handed_off/received/acked and others
  did not; outcome counts are exact.
- **Proof levels distinct.** encoded != handed_off !=
  received != acked, recorded per receipt. Sender results
  must name `acked|nacked|failed|received|handed_off` plus
  `evidence_label` `live|fixture`; exceptions and invalid
  results are named failures with no secret echo.
- **Fixture never live.** A fixture policy or fixture
  evidence keeps `live=false`; a sender claiming live under a
  fixture policy is refused (`fixture_as_live_refused`).
- **Ack is not fixed; deployed/published always false.**
  `external_send_claimed`, `live_delivery_claimed`,
  `scheduler_claimed` and `persistence_claimed` are all
  false; delivery of a watch event deploys and publishes
  nothing, and only a host receipt outside this organ can
  change publish status.

## Surfaces

- Tool: `world_render` `gallery_audit_watch_delivery`
  (MEDIA) / `gallery_audit_watch_delivery_verify`
  (MEM_READ); graph output
  `render.gallery_audit_watch_delivery_receipt`. Policy,
  prior, report and watch receipt ride as JSON strings;
  authorize is the exact string `"true"`/`"false"` on the
  tool surface (anything else refuses in the kernel).
- Endpoint: `POST /v1/devon/world-render` only. GET delivery
  is **405 in any casing**, plain-word deliver on GET
  included; policy/authorize/prior/report/now payloads are
  POST-only and never ride a query string. The publish
  packet stays POST-only exactly as before.
- Plain words: "deliver gallery audit watch" (encode-only),
  "verify gallery audit watch delivery".
- Verify re-derives the report hash, receipt chain, envelope
  hashes, outcome counts, partial flag and claim fields, and
  re-derives the envelope set when watch receipt + policy
  ride along. Forged deployed/published/external/live/
  scheduler/persistence claims are findings; verify never
  certifies deployment.

## Recount

Delta-derived, CI-unproven: +10 tests (61,253), +1,643
counted Python lines (+1,127 in `nomorals/`; 2,894,832 /
1,942,704), census 1188/83 unchanged, exact-head measurement
owed. Local: 10/10 new, 7/7 gallery audit watch regression,
96/96 `tests/test_world_render.py` with real ffmpeg present
in-cell (webm/mp4 provision paths exercised; where ffmpeg is
absent those entries stay `provision_required`, never faked).
