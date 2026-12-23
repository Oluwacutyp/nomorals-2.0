# Wave 20 — degraded parity remedies wired into dispatch/send

Wave 19 shipped the remedy helpers and named the debt
`machinery-shipped-wiring-owed`. Wave 20 (builder F) wires every
degraded remedy into the dispatch/send path itself, inside the
owned modules. No runtime/adapter files edited, no live traffic
touched, no commit/push from this builder.

Code: `nomorals/social/chat/parity.py`,
`nomorals/social/chat/route_router.py`,
`nomorals/social/chat/group_surface.py` (tenant-principal context).
Tests: `tests/test_wave20_parity_remedies.py` (27) + wave-19 (25) +
wave-18 suites, isolated `env -i`, all passing.

## Cell counts — unchanged, deliberately

786 × 11 = 8646 cells before and after: works 4846, degraded 2921,
platform-limited 879, missing 0; `parity_gate()` passes. **No cell
was reclassified.** A degraded shape stays degraded even when its
remedy works perfectly — the reply still leaves the room, numbers
still stand in for buttons, the catalog still arrives in parts,
voice still speaks a summary, a DM group verb still needs its
group named. `works` would lie about the shape. What changed is
`remedy_status` for every degraded cell:
`machinery-shipped-wiring-owed` → **`machinery-wired-live-owed`**
(the mechanism is wired and proven on synthetic surfaces; the
remaining debt is the runtime seam + live probes).
Platform-limited cells keep `platform-truth-redirect`.

| remedy_kind | verdict | cells | status after wave 20 |
|---|---|---:|---|
| private_lane_pointer | degraded | 2113 | machinery-wired-live-owed |
| status_redirect | platform-limited | 780 | platform-truth-redirect |
| spoken_summary_plus_card | degraded | 497 | machinery-wired-live-owed |
| numbered_picks | degraded | 210 | machinery-wired-live-owed |
| platform_redirect | platform-limited | 99 | platform-truth-redirect |
| name_the_group | degraded | 94 | machinery-wired-live-owed |
| lossless_chunking | degraded | 4 | machinery-wired-live-owed |
| status_redirect | degraded | 3 | machinery-wired-live-owed |

## What is wired, per remedy

`ParityDispatcher` now takes injected remedy senders —
`private_sender` / `card_sender` / `room_sender`, each
`(ctx, text, dedupe_key) -> True | message_id | SendOutcome-shaped`
(False = definitive failure; exception / `delivery_unknown` =
ambiguity, parked uncertain, never resent blind) — plus a
`dedupe_ledger` (durable: `SqliteDedupeLedger`).
`DispatchContext` gains `message_id` (exactly-once seed; without
it each dispatch is a fresh send, never a false dedupe) and
`known_groups`. `DispatchOutcome` gains `remedy_kind`,
`remedy_applied`, `private_delivered`, `card_delivered`,
`deduped`, `parts`, `spoken_text`, `card_text`, `target_group`,
`delivered_room`. **Without a sender wired the remedy is computed
and named in `detail` with `remedy_applied=False` and the full
reply preserved — never describe-and-drop.**

- **private_lane_pointer** — an authorized personal reply on a
  public/mixed/group/contact-DM surface is delivered via
  `private_sender` (tenant-scoped dedupe key:
  tenant+surface+chat+user+message_id+command+text hash) and the
  room sees only the pointer. Definitive failure and uncertain
  delivery each get an honest in-room line; the personal text
  never lands in the room and never vanishes. A stranger's denial
  stays in the room (no private send). Redelivery dedupes; the
  same message id in another tenant is a separate delivery.
- **numbered_picks** — end-to-end in the dispatcher: declared
  actions on a button-less surface, and WhatsApp overflow
  (>3 actions, every entry numbered), render as picks and arm the
  capture; a bare number executes exactly what a tap would.
  (Choice captures already worked in wave 19.) Pick captures are
  (surface, tenant, chat, user)-scoped — another user cannot
  answer.
- **lossless_chunking** — the final room text is always chunked
  under the surface cap into `outcome.parts`; with `room_sender`
  wired the dispatcher sends the parts itself, in order,
  exactly-once per part, stopping at a failed/uncertain part
  (later parts held in `outcome.parts`, honest failure line,
  retry resumes after landed parts). Router side:
  `RouteRouter.send_parts(...)` is the same law over multi-route
  failover (`<key>#part<i>/<n>` per part).
- **spoken_summary_plus_card** — on voice, the full card is
  delivered to the host chat via `card_sender` (deduped) FIRST;
  only then does the spoken reply become the short form naming
  the landed card. Card failure / unwired sender keeps the full
  reply as the text fallback and says so in the spoken form.
- **name_the_group** — a group verb in a DM never runs against a
  guessed room. It prompts with numbered picks over the caller's
  own administered groups (`ctx.known_groups`) or free-text
  naming, arms the capture, and on completion re-dispatches the
  original invocation with the named group as tenant/chat
  (`outcome.target_group`). The grant is re-checked against the
  caller's current known groups — a revoked adminship runs
  nothing. A body already naming a known group (incl. zero-arity
  `/locks Alpha Crew`, which parses as a usage error) dispatches
  retargeted. A caller with no grant gets the handler's honest
  denial, no prompt leak.
- **status_redirect** — the status tray intercept is in dispatch:
  status-home kinds (`poststatus`/`gstatus`/`chanstory`) run;
  everything else (780 platform-limited + 3 degraded
  status-managed kinds) gets the honest redirect in words and
  does **not** run in the tray.

Router additions: `send_parts` (above), `update_card`
(live edit where the route supports `edit` and sent the previous
card; fresh send + `edited=False` otherwise; per-version dedupe),
`register_transport` + `sender(request_or_factory)` — builds a
parity sender from the multi-route router, so private/card/room
delivery inherits capability-best routing and failover (proven:
whatsmeow down → baileys delivers the private lane).

Group surface: `GroupSurface.parity_context(group_key, user_id,
surface_id, ...)` builds the `DispatchContext` from tenant
truth — `tenant_id` is the group, `is_group_admin` from THIS
tenant's principals/platform status, `is_owner` is system-owner
identity only and merges into no tenant role — and
`known_groups_for(user_id)` lists only groups where the user is a
recorded group owner/admin principal.

## Integrator seam (runtime — not edited by builder F)

```python
from nomorals.social.chat.parity import ParityDispatcher
from nomorals.social.chat.route_router import (
    RouteRequest, RouteRouter, SqliteDedupeLedger)

router = RouteRouter(dedupe_db_path=<NM_HOME>/route_dedupe.db)
for route_id, transport in adapter_transports.items():
    router.register_transport(route_id, transport)

dispatcher = ParityDispatcher(
    lambda text, ctx: runtime.handle_control(text, chat_key, message),
    pending_store=PendingCaptureStore(),
    delivered_probe=lambda ctx: _control_deliveries.get(),
    private_sender=router.sender(
        lambda ctx: RouteRequest(platform=platform_of(ctx),
                                 chat_kind="dm")),
    card_sender=router.sender(
        lambda ctx: RouteRequest(platform=platform_of(ctx),
                                 chat_kind="dm")),
    room_sender=router.sender(
        lambda ctx: RouteRequest(platform=platform_of(ctx),
                                 chat_kind=chat_kind_of(ctx))),
    dedupe_ledger=SqliteDedupeLedger(<NM_HOME>/parity_dedupe.db),
)
ctx = group_surface.parity_context(
    group_key, str(message.sender_id), surface_id,
    platform_status=member_status,
    system_owner_ids=owner_ids, addressee=bot_username,
    message_id=str(message.id))
outcome = dispatcher.handle(message.text, ctx)
# outcome.reply is "" when delivered_room; send it otherwise.
# Voice: speak outcome.spoken_text (== reply when card landed).
```

Gates still owed (live, unchanged in kind from wave 19): real
adapter transports registered per route, per-surface probes fed
into `build_matrix(probes=…)`, WhatsApp self-chat `/help` on the
paired account, private-lane delivery in a real public group,
voice short-form + host card on a real host chat, name-the-group
against a real stranger-admin group. Until those land, degraded
stays degraded and `machinery-wired-live-owed` is the honest
status.

## Gates

```bash
D=$(mktemp -d)
env -i PATH=$PATH HOME=$D NM_HOME=$D python3 -m pytest \
  tests/test_wave20_parity_remedies.py \
  tests/test_wave19_parity_dispatch.py \
  tests/test_wave18_surface_parity.py -q -p no:cacheprovider
```

Isolated (`env -i`, temp `NM_HOME`), no network, no real traffic.
