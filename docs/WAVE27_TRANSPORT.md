# Wave 27 — Production transport injection seams (builder B)

Wave 26 left the adapter layer taking an injected
`transport(envelope)` that nothing production-shaped built, and the
platform-gap departments on a `request(method, payload)` seam wired
into no adapter. This wave is that wiring:
`nomorals/social/chat/transport_seams.py`. **Fake transports by
default, no real traffic, no credential values anywhere** — the
live leg of every route is a caller-injected callable bound to the
real adapter, and asking for live mode without it refuses by name.

## Factories (one per route)

| Route | Factory | Injected live leg | Probe |
|---|---|---|---|
| `wa-baileys` | `make_baileys_transport` | bridge `send_cmd(cmd)` (e.g. `WhatsAppAdapter._send_cmd`) | `{"cmd": "status"}` |
| `wa-whatsmeow` | `make_whatsmeow_transport` | bridge `send_cmd(cmd)` | `{"cmd": "status"}` |
| `wa-cloud` | `make_wa_cloud_transport` | requester | — (not provisioned: live refuses by name) |
| `tg-bot` | `make_telegram_bot_transport` | `api_call(method, params)` | `getMe` |
| `tg-userbot` | `make_telegram_userbot_transport` | `adapter_call(method, chat_id, args)` | none (send-evidence health) |
| `discord-bot` | `make_discord_transport` | `rest_call(path, payload)` and/or `adapter_call` | `GET /users/@me` |

`build_transport_pool(config | env=..., injections={route: callable},
scripts={route: ...})` assembles the pool. Default (nothing passed):
all five default routes fake. Injections are honored in fake mode
too — that is how tests drive the production translation code with
recording callables. In `mode="live"` every configured route must
have an injection; the refusal lists each missing seam and states
that no socket was opened and no credential read. This module never
opens a socket and never holds a token/session value: production
binds credentials inside its own callables.

Envelope translation on the injected legs: WhatsApp envelopes are
validated (`validate_bridge_cmd`) and handed to `send_cmd` step by
step; Telegram `react` → `setMessageReaction`, `send_media` →
`sendSticker`/`sendVoice`/...; Discord `send`/`react` translate
onto REST when only `rest_call` is injected, and `send_media`
refuses as route-unsupported (multipart needs the adapter leg —
never faked as text). `set_chat_wallpaper` on tg-bot likewise
refuses route-unsupported.

## Config / env

`TransportConfig.from_env(env)` takes an **injected mapping** (it
never reads `os.environ` itself, so tests/dry-runs cannot inherit
live settings): `NM_TRANSPORT_MODE` (`fake` default | `live`),
`NM_TRANSPORT_ROUTES`, `NM_TRANSPORT_PREFER`,
`NM_TRANSPORT_TIMEOUT_S`, `NM_TRANSPORT_FAILOVER`,
`NM_TRANSPORT_CIRCUIT_FAILURES`, `NM_TRANSPORT_CIRCUIT_COOLDOWN_S`,
`NM_TRANSPORT_DEDUPE_PATH` (sqlite ledger; empty = in-memory),
`NM_WA_BAILEYS_HOST/PORT`, `NM_WA_WHATSMEOW_HOST/PORT`,
`NM_TG_BOT_USERNAME`, `NM_DISCORD_APPLICATION_ID`, and secret
**references** `NM_TG_BOT_TOKEN_REF` / `NM_DISCORD_BOT_TOKEN_REF` /
`NM_TG_USERBOT_SESSION_REF` / `NM_WA_CLOUD_TOKEN_REF`
(`secret://name`, `vault:path`, `env:VAR`). A raw token in
`NM_TG_BOT_TOKEN` is converted to an `env:` reference without the
value being copied into config; a raw credential where a reference
is expected is refused. `config.snapshot()` / `pool.describe()`
carry references and endpoints only.

## Health, failover, dedupe, redaction

- **Health/circuit**: `HealthTracker` records per-route
  success/failure, EWMA latency, consecutive failures; N
  consecutive failures opens the circuit (`DOWN`) for the cooldown,
  then the route is `DEGRADED` until a success proves recovery.
  `pool.execute(intent)` folds `health_map()` + configured
  preference into the wave-26 plan, so a DOWN route is excluded
  from ranking, not retried harder. `pool.probe_all()` runs each
  route's probe (fake = ok/no-traffic; no-prober = honest
  `no-probe`).
- **Failover laws** (route_router/wave26, unchanged): only a
  retryable actual failure moves to the next route; definitive
  refusal stops; delivery-unknown stops and parks the dedupe key
  uncertain; `RouteUnsupported` (route cannot express the verb,
  e.g. Bot-API checklist on the userbot) skips to the next route
  and only surfaces when no route can express it.
  `classify_reply`/`classify_exception`: explicit flags win, bare
  `{"ok": false}` is definitive (bridges refuse in words),
  timeout/connection/flood shapes are retryable.
- **Dedupe**: envelope sends ride the wave-26 executor ledger
  (tenant-scoped keys, exactly-once, sqlite when
  `dedupe_path` set). Gap `request` calls dedupe only on an
  explicit payload `dedupe_key` — done returns the stored reply,
  uncertain/in-flight refuses, delivery-unknown parks. A keyless
  repeat is a legit second send and is never suppressed.
- **Redaction**: every recorded call, error string, health
  snapshot and describe() passes `redact_secrets` — secret-shaped
  keys, Telegram bot-token shapes, bearer/bot headers, Discord
  webhook URLs, `token=` query params, basic-auth URLs.

## Platform gaps: partial → wired code-side (still partial)

`build_gap_services(pool | config/env/injections)` constructs the
wave-26 departments over `pool.gap_transport(platform)`:

- **WhatsApp** gap verbs translate onto real bridge verbs:
  `wa.send_text` → `send` (quick replies, away/greeting);
  live-location / group-event / order verbs → the wave-26
  proto-gated `richmsg` verb (`liveLocationMessage` /
  `eventMessage` / `orderMessage`, action carried) — a bridge
  whose pinned proto lacks the field refuses in words, honestly.
  Unknown `wa.*` verbs raise `RouteUnsupported` (named seam, never
  a text lookalike).
- **Telegram** gap verbs (`sendChecklist`, `sendMessage` with
  effects/link-preview/protect-content, `approveSuggestedPost`…)
  ride the Bot API `api_call`; the userbot route declares them
  unsupported so failover lands on tg-bot.
- **Discord** gap verbs are REST-shaped and ride `rest_call`
  (slash sync, AutoMod, audit, roles, pins, webhooks, invites,
  events, forum/media channels); the application id and bot-token
  *reference* come from config.

`GAP_WIRING` names all 24 wired rows with routes, methods, and the
live proof still owed per row. The parity catalog remedies for
those 24 rows now read "wave27 wired code-side via transport_seams
pool (fake default, injected live legs, still partial);
live-proof owed" — **status stays `partial` for every row**
(voice-speed, a pure re-encode plan, is untouched). Nothing is
promoted to `implemented`: live proof per feature, Discord
bot-account provisioning + gateway leg, WA app-state
quickReplies/automation sync proof, and real Telegram effect-id
registration remain owed and named.

## Tests

`tests/test_wave27_transport.py` — 33 isolated tests (fake/injected
callables only, explicit env dicts): config/env/refs/raw-token
refusal, redaction shapes, live-mode missing-seam refusals per
factory, WA/TG/Discord translation, classification laws, circuit
open/recover, retryable-vs-definitive failover, dedupe
(explicit-key, delivery-unknown parking, tenant isolation, sqlite
durability), circuit-excluded planning, gap services over fake and
injected pools, wiring coverage. Adjacent wave-26 adapter +
platform-gap suites re-run green; parity `--verify-root .`
drift-free (181 features).

## Owed (named, not claimed)

Binding the injections in the production boot path (adapter
construction site), live proof per gap row, Discord bot-account
provisioning, WA bridge proto proof for richmsg live-location/
event/order on both rungs, persistence leg for gap-department
state. Until then: wired code-side, partial, fake by default.
