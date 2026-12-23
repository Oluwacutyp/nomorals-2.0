# Wave 19 — parity dispatch guard, pending-input runtime, durable dedupe

Wave 18 shipped the parity matrix, the silent-no-reply detector, and
the multi-route router, and named the follow-up: wiring the guard
into dispatch. Wave 19 (builder B) ships that machinery in the two
owned modules; runtime/adapter wiring is the integrator's seam
below — no runtime files were edited here, no live traffic touched.

Code: `nomorals/social/chat/parity.py`,
`nomorals/social/chat/route_router.py`.
Tests: `tests/test_wave19_parity_dispatch.py` (+ wave-18 suite).

## 1. Dispatch guard — a command never returns silence

`ParityDispatcher(handler, ...)` wraps any
`handler(text, ctx) -> reply` dispatch seam:

- Empty/`None`/whitespace reply, a handler **exception**, and an
  unknown slash command all become an honest, named answer
  (`was_silent=True`, journaled via `on_silence`). Exception text
  is never leaked; only the error class reaches the journal.
- Attested side delivery still counts as answered:
  `delivered_probe(ctx) -> int` (delta during dispatch),
  `media_probe` / `ack_probe(ctx) -> bool`. Probe failures never
  eat a reply.
- Ordinary chat passes through untouched (the runtime `""`
  contract). A command addressed to a different bot
  (`/help@OtherBot` vs `ctx.addressee`) **stands down** silently on
  purpose — the addressed surface owns it; answering would
  double-handle. That is the one deliberate silence.
- A handler may return text, an actionable object (`.text`), a
  structured `control.UsageError`, or an object carrying
  `.usage_error`. Structured usage errors keep their declared
  choices, so numbered picks work; a plain-text usage reply is
  recognised (`usage_error_from_text`) and still arms a capture.

## 2. Pending-input capture

A command missing its argument (or rejecting a choice) prompts and
arms a capture; the next plain message completes it:

- Key is **(surface, tenant, chat, user)** — public multi-tenant:
  another user in the room, the same user in another tenant/chat/
  surface, can never answer someone else's prompt. If any identity
  part is unknown the capture refuses to arm (prompt still sent;
  retype whole) rather than risk a cross-tenant leak.
- Personal-scope captures arm only for the owner (group scopes:
  owner/group-admin; `can_run` overrides). The grant is re-checked
  at completion; a revoked grant answers honestly, runs nothing.
  A synthesized fallback for a stranger never renders the owner's
  usage/example.
- Cancel words (`cancel`, `stop`, `never mind`, …) and any fresh
  slash command cancel the capture and answer/run in words. Blank
  re-prompts. Expiry (default 300 s, injectable clock) answers
  "that /x prompt expired" and never runs the stale command; a
  fresh command after expiry just runs.
- Declared choices render as **numbered picks**; replying `2` or
  the choice word completes it, an invalid answer re-prompts with
  the list, and exhausted attempts (default 3) cancel honestly.
- On button-less surfaces, declared actions with no capture prompt
  (e.g. too-many-args) arm a pick card: a bare number executes
  exactly what a tap would, an out-of-range number keeps the card,
  ordinary chat cancels it unhijacked, and a stale number after
  expiry gets the honest replaced/expired answer.
- Tenant-fair eviction: one tenant flooding prompts evicts only
  its own oldest (`max_per_tenant`), then global oldest.

This wires the wave-17 `control.PendingInput`/`UsageError` seam
that had no dispatcher: `/search` → prompt → `backup tips` →
dispatches `/search backup tips` through the same guarded handler
(chained usage errors re-arm).

## 3. Degraded gaps — named by remedy, remedies as code

Matrix unchanged in verdicts (honest shapes stay `degraded` until
live wiring proves them): 786 × 11 = 8646 cells, works 4846,
degraded 2921, platform-limited 879, missing 0; `parity_gate()`
passes. `gap_report()` groups every non-works cell by remedy
mechanism instead of 3800 individual rows:

| remedy_kind | verdict | cells | status |
|---|---|---:|---|
| private_lane_pointer | degraded | 2113 | machinery-shipped-wiring-owed |
| status_redirect | platform-limited | 780 | platform-truth-redirect |
| spoken_summary_plus_card | degraded | 497 | machinery-shipped-wiring-owed |
| numbered_picks | degraded | 210 | machinery-shipped-wiring-owed |
| platform_redirect | platform-limited | 99 | platform-truth-redirect |
| name_the_group | degraded | 94 | machinery-shipped-wiring-owed |
| lossless_chunking | degraded | 4 | machinery-shipped-wiring-owed |
| status_redirect | degraded | 3 | machinery-shipped-wiring-owed |

Remedy helpers shipped as running code, not prose:
`render_numbered_picks` / `resolve_numbered_pick`,
`chunk_reply` (lossless numbered parts under the surface cap —
concatenation returns the original), `spoken_short_form`
(head sentences + attested full-card pointer, never
describe-and-drop), `private_lane_pointer`. Verdicts were **not**
reclassified to shrink the degraded count: the machinery is
shipped, runtime wiring + live probes are still owed, and
`remedy_status` says so per cell.

## 4. Durable dedupe ledger (route router)

`SqliteDedupeLedger(path)` / `durable_ledger(path)` /
`RouteRouter(dedupe_db_path=path)` — same claim/complete/release/
park verbs as the in-memory ledger, over stdlib SQLite (WAL,
`BEGIN IMMEDIATE` claims, safe across processes):

- A completed key still dedupes after a restart and returns its
  stored `RouteResult` (attempts included) without sending.
- An `uncertain` key still refuses a resend; it never auto-expires
  — reconciliation (`router.reconcile`) is owed, not a timer.
- An `in_flight` key past its lease (sender crashed mid-send,
  delivery unknown) parks `uncertain` on next claim — never
  silently reclaimed for a duplicate.
- `done` keys expire after `ttl_s`; `release` frees a
  definitively-failed key. `snapshot()` counts by state without
  exposing keys. Passing both `ledger=` and `dedupe_db_path=`
  is a `ValueError`.

## Integrator seam (runtime — not edited by builder B)

Wrap the funnel that calls `PartnerRuntime.handle_control`
(`nomorals/agents/partner/runtime.py`, no-empty wrapper ~line
14293; `_control_deliveries` is the send-during-dispatch counter):

```python
from nomorals.social.chat.parity import (
    DispatchContext, ParityDispatcher, PendingCaptureStore)

dispatcher = ParityDispatcher(
    lambda text, ctx: runtime.handle_control(text, chat_key, message),
    pending_store=PendingCaptureStore(),          # one per process
    delivered_probe=lambda ctx: _control_deliveries.get(),
    on_silence=lambda ctx, kind, reason: record_failure(
        f"parity.dispatch:{kind}", ValueError(reason)),
)
ctx = DispatchContext(
    surface=surface_id,            # parity.SURFACES id for this chat
    tenant_id=tenant_id,           # group owner / account namespace
    chat_id=chat_key,
    user_id=str(message.sender_id),
    is_owner=runtime._is_operator(message),
    is_group_admin=bool(group and runtime._group_admin_ok(message)),
    addressee=bot_username,        # cross-surface claim stand-down
)
outcome = dispatcher.handle(message.text, ctx)
reply = outcome.reply              # send via the existing funnel
```

Notes for the integrator:

- Completed pending text re-enters `handle_control` whole, so
  progress/brain post-processing and auth all re-run; plain text
  with no armed capture reaches the handler unchanged.
- Media-as-reply kinds (`expression.MEDIA_DELIVERED_KINDS`) still
  rely on the runtime wrapper today; pass `media_probe` closing
  over the parsed kind if the wrap moves inside `handle_control`.
- Route sends: `RouteRouter(dedupe_db_path=<NM_HOME state>/route_dedupe.db)`
  and a dedupe key that includes tenant + chat + platform message
  id (tenant in the key prevents cross-tenant collisions).
- Live proof still owed (unchanged from wave 18): per-surface
  probes against real adapters fed into `build_matrix(probes=…)`,
  WhatsApp self-chat `/help` on the paired account, private-lane
  delivery in a public group, voice short-form + host card.

## Gates

```bash
D=$(mktemp -d)
env -i PATH=$PATH HOME=$D NM_HOME=$D python3 -m pytest \
  tests/test_wave19_parity_dispatch.py \
  tests/test_wave18_surface_parity.py -q -p no:cacheprovider
```

Isolated (`env -i`, temp `NM_HOME`), no network, no real traffic.
