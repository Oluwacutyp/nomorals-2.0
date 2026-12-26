# Surface parity + multi-route routing (wave 18)

Stephanie's parity release gate: **every command/capability × every
surface is tested, gaps are named and remedied, and no surface ever
answers a command with silence.** The live case that named the law:
`/help` in the WhatsApp self-chat got no reply while Telegram
answered fine. Working on one system means looking at the other —
Telegram work must not leave WhatsApp behind, and Devon is not bound
to one connection route per platform.

Code: `nomorals/social/chat/parity.py` (matrix, detector, gate),
`nomorals/social/chat/route_router.py` (route registry, pick,
failover, dedupe). Tests: `tests/test_wave18_surface_parity.py`.

## The matrix

Generated live from the control registry
(`control.CONTROL_COMMANDS` + `command_scope`), so a command enters
the matrix the moment it is registered — a catalog kind with no
parity verdict is structurally impossible.

Live matrix size (wave-224 census): the matrix is generated
from the live catalog, so it is **1016 commands x 13 surfaces =
13,208 cells** (`CONTROL_COMMAND_CENSUS` in
`tests/registry_census.py`); the verdict breakdown is whatever
`parity.build_matrix()` reports at runtime, not a number pinned
in this doc.

Historical snapshot (wave-26 tree, superseded — kept only as a
record of that tree; the gap analysis below describes this
snapshot, not the live matrix):

```
805 commands x 13 surfaces = 10465 cells:
works 5360, degraded 3402, platform-limited 1703, missing 0
```

Surfaces: `telegram-personal`, `telegram-public`,
`telegram-userbot`, `whatsapp-self`, `whatsapp-dm`,
`whatsapp-group`, `whatsapp-status`, `discord`, `web`, `cli`,
`voice`, `sms`, `webhook`. Each declares platform, chat kind, audience, routes, and
capabilities (`text_in/out`, `buttons`, `edit`, `media_in/out`,
`voice_in/out`, `private_reply`, `group_admin`, `status_post`,
`long_text`), grounded in the shipped adapters and
`platform_limits`.

Verdicts judge an **authorized** caller's outcome plus an honest,
non-silent refusal for everyone else:

| Verdict | Meaning | Gate |
|---|---|---|
| `works` | dispatches, non-empty reply or attested side delivery | pass |
| `degraded` | works, but the shape differs (reply leaves the room, numbered picks instead of buttons, spoken summary + host-chat artifact) | pass only with named remedy |
| `platform-limited` | the platform has no such verb/shape; dispatch answers the platform truth in words and redirects | pass only with named remedy |
| `missing` | no handler, or a probe came back silent — a gap Devon owns | **fail** |

`degraded` is not broken. Most of the 2921 are one honest shape
repeated: personal-scope commands (428 kinds) run for the owner on
every surface, but off the owner's own DM the reply is routed
private, the menu hides them, and a stranger's whole surface is an
honest denial. That is named per cell so the private-lane delivery
and pointer fallback stay load-bearing, never assumed.

### Top gaps (named, with remedies in the matrix)

1. **WhatsApp status tray — 780 platform-limited.** The tray is a
   publish surface with no command intake; a reply to a status
   arrives as a DM. Only `poststatus`/`gstatus`/`chanstory` work
   there; status management (`statusaud` etc.) is degraded to the
   self-chat. Remedy is the redirect itself — never pretend a
   command ran inside the tray.
2. **Personal scope off owner surfaces — ~2532 degraded cells**
   (telegram-public 421, whatsapp-dm 426, whatsapp-group 426,
   telegram-userbot + discord 840, voice 419). Remedy: private-lane
   reply + pointer line; if the private route is down, say so in
   the room. Identity proof on Discord/userbot groups must stay
   proven — a stranger's personal command gets an honest denial,
   never silence, never execution.
3. **Voice modality — 497 degraded.** Catalogs, game boards, and
   visual answers cannot be heard whole. Remedy: spoken short form
   + full card/artifact to the host chat; TTS failure falls back to
   text (voice_transport discipline), never to nothing.
4. **Button-less surfaces — 202 degraded** (telegram-userbot,
   web, cli interactive kinds). A user account's keyboards render
   as nothing in official Telegram clients, so actions ride as
   numbered/action lines. Remedy: numbered picks execute exactly
   what a tap would.
5. **WhatsApp-unsupported kinds — 12 kinds × 3 WA surfaces
   platform-limited** (`mute`, `cleanup`, `tag`, `slowmode`, …):
   WhatsApp has no per-person mute / member-cleanup / member tags.
   Remedy: route the act through Telegram, or ship a WhatsApp-native
   equivalent — never fake the verb. Mirror image: 7 WhatsApp-only
   kinds (`catalog`, `labels`, `gstatus`, …) and 2 MTProto-only
   kinds (`pollvote`, `massreact`) are platform-limited elsewhere.
6. **Group-context kinds in DMs — 79 degraded** (moderation verbs
   with no room in scope). Remedy: run in the group or name the
   target group; never act on a guessed room.
7. **Official WhatsApp Cloud route — not provisioned.** Recorded in
   the route table as `available=False` with its fit named
   (stranger/business DMs: templates, 24h window; cannot do groups,
   status, or self-chat). It appears in router explanations and is
   never picked until a Cloud number is registered.

## Silent-no-reply detector

`assess_reply(command, surface, reply, delivered=…, media_delivered=…,
ack_sent=…)` judges one handler outcome. An ack is non-empty reply
text, attested side deliveries (send-during-dispatch), attested
media-as-the-reply, or an explicit ack already sent. Everything else
— `None`, `""`, whitespace, `False`, empty parts, a text-less result
— is **silence, and silence is failure** even when the handler
"succeeded". `guard_reply` returns the honest fallback text (the
runtime #32 no-empty wrapper, reusable at any dispatch seam);
`probe_handler` runs a handler as a probe and records an exception
with no ack as the silent failure it would have been.

Live evidence is injected, never assumed: `build_matrix(
handler_kinds=…, probes={…})` downgrades a handler-less catalog kind
to `missing` on every surface and a silent probe to `missing` on its
cell, however good the declared model looked.

## The wave gate

`parity_gate(matrix)` fails a wave on:

- an incomplete matrix (any command × surface cell absent/duplicated),
- any `missing` cell (budget default **zero**),
- any non-`works` cell without a remedy,
- any required regression cell below its floor — pinned:
  `help × whatsapp-self = works`, `help × telegram-personal/public
  = works`, `help × whatsapp-group ≥ degraded`.

Run it: `python3 -m pytest tests/test_wave18_surface_parity.py -q`
(44 tests, isolated; no adapter/runtime imports).

**Live proof still owed** (declared model ≠ live surface): per-surface
probe runs against the real adapters — WhatsApp self-chat `/help`
on the paired account (the original bug), public-bot group personal
command private-lane delivery, Discord owner-identity mapping, voice
catalog short-form + host-chat card. Feed results in as `probes`;
the gate does the rest. Wiring `guard_reply`/`parity_gate` into the
runtime dispatch and adapter send seams is the follow-up wave —
this wave owns the machinery and the verdicts, no adapter/runtime
edits.

## Multi-route router

One route per platform is a single point of failure and a capability
ceiling. `route_router.default_routes()` is the declared table —
one descriptor row per route:

| Route | Transport | Distinct powers |
|---|---|---|
| `tg-bot-api-personal` / `tg-bot-api-public` | Bot API | buttons, edit, ephemeral answers, callbacks |
| `tg-mtproto-bot` | MTProto (bot token) | Bot API powers + participant/history reads, stories |
| `tg-mtproto-userbot` | MTProto (own account) | full participant lists, poll votes, posts as owner; **no** native buttons |
| `wa-whatsmeow` | Go bridge | buttons/list, edit-in-window, status + group status |
| `wa-baileys` | Node bridge | same + Business catalog writes (pacing guard) |
| `wa-cloud` | Official Cloud API | templates/24h window for business DMs; no groups/status/self-chat; **not provisioned** |
| `discord-gateway`, `web-console`, `cli-local` | — | their surfaces' shapes |

Laws:

- **Capability-best pick.** A route missing a required capability
  (or the chat kind, or provisioned, or up) is not a candidate.
  Among capable routes: **owner preference first** (sovereignty —
  used while up, never forced when down), then health, cost,
  latency (EWMA from real attempts). `explain(request)` names why
  every other route lost.
- **Failover only on actual failure.** Success is final — no
  speculative second send. A definitive refusal (chat gone,
  permission) is final — another route would fail the same way or
  succeed where the refusal was protecting something. Only a
  retryable failure (transport/5xx/rate-limit) moves to the next
  route. Repeated retryable failures trip a per-route cooldown
  (circuit breaker) with half-open probation.
- **Ambiguity never duplicates.** Delivery-unknown failures
  (timeout after the bytes may have landed) stop the chain and park
  the dedupe key as *uncertain* until `reconcile()` proves delivery
  or non-delivery. Exactly once beats at-least-once for a message a
  human would read twice.
- **Exactly-once dedupe seam.** `send(request, sender,
  dedupe_key=…)` — the key is mandatory. Claimed before the first
  attempt; a completed key returns its stored result without
  touching a route; in-flight/uncertain keys refuse a second
  sender; definitively-failed keys are released for a corrected
  retry. `InMemoryDedupeLedger` ships; a durable ledger implements
  the same claim/complete/release/park verbs.

Adapters register routes and execute the chosen one; the router
owns the decision, never the socket. Wiring gateway sends through
`RouteRouter.send` (with per-message dedupe keys from platform
message ids) is the follow-up wave.
