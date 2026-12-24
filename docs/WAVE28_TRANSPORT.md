# Wave 28 — Transport injections bound at production boot (builder B)

Wave 27 built the injection seams and named the owed item: *binding
the injections in the production boot path (adapter construction
site)*. This wave is that binding. **Fake transports by default, no
credential values, no traffic from construction or health** — live
legs bind only when the operator sets `NM_TRANSPORT_MODE=live`, and
then only from the adapters that actually exist.

## Boot site

`PartnerRuntime` (`nomorals/agents/partner/runtime.py`) calls
`_bind_transport_boot()`:

- in `__init__`, right after the gateway/adapters are final (the
  adapter construction site, injected-gateway boots included);
- in `start()`, after gateway start + WhatsApp/Telegram cold-start
  sync (hot-added adapters get bound);
- after `start_platform` / `stop_platform` (hot start/stop rebinds).

A fingerprint (adapter identities + transport env knobs, never
credential values) makes repeat calls no-ops, so
`transport_health()` / `console_snapshot()` can safely re-check and
never describe a stale pool after a housekeeping hot start. A
rebind carries health evidence + the dedupe ledger across
(`TransportPool.adopt_state_from`) — exactly-once state does not
reset because an adapter restarted.

Published at boot: `runtime.transport_boot / transport_pool /
gap_services`, mirrored into `context.extras` (`transport_boot`,
`transport_pool`, `gap_services`) for tools/departments. A live
refusal publishes `transport_boot_error` instead and leaves the
pool absent — **never a silent fake** — while the main chat path,
which talks through the adapters directly, stays up.

## Binding (`transport_seams.build_boot_transport`)

`build_boot_transport(adapters, env=..., settings=..., dry_run=...)`
in `nomorals/social/chat/transport_seams.py`; the env is an injected
mapping (runtime passes a filtered `os.environ`: transport knobs,
bridge endpoints, username/app-id, and `*_REF` only — raw `*_TOKEN`
values never enter the mapping, fingerprint, or config).

| Route | Bound from | Seam |
|---|---|---|
| `wa-whatsmeow` / `wa-baileys` | `whatsapp` adapter | `_send_cmd`; rung from bridge program (`gobridge`/whatsmeow vs baileys/node), else configured port, else whatsmeow default |
| `tg-bot` | `telegram-bot` (fallback `telegram-personal`) | `_api` wrapped as `api_call(method, params)`; Bot API refusals return as reply dicts so words classify definitive vs flood/429 |
| `tg-userbot` | `telegram` adapter | `adapter_call` over send/react/send_media/edit; health prober |
| `discord-bot` | `discord` adapter | `adapter_call` over send/react/send_media/edit, plus `rest_call`/`_rest_call` when the adapter exposes one; health prober |
| `wa-cloud` | — | not provisioned; explicit live demand refuses by name |

Unknown adapter verbs raise `RouteUnsupported` (named seam, never a
text lookalike), including `set_chat_wallpaper`. The stock
discord.py adapter exposes no REST leg, so Discord gap REST verbs
stay route-unsupported and are named in `boot.notes` until a bot
REST leg exists — not faked through `adapter_call`.

## Modes and refusals

- **Fake (default, and always under `dry_run`)**: pool is all-fake,
  adapter live legs are *available* (listed) but **not bound**;
  construction, health, and probe call no adapter leg.
- **Live, no explicit routes**: routes derive from present
  adapters (one WhatsApp adapter fills exactly one bridge rung —
  demanding both would make live boot impossible). Live with no
  bindable adapter refuses naming every seam.
- **Live, explicit `NM_TRANSPORT_ROUTES`**: every demanded route
  must bind from a present adapter; missing seams refuse by name
  (`TransportConfigError`: route, seam, adapters present, "no
  socket opened, no credential read"). An adapter present without
  its seam (e.g. WhatsApp without `_send_cmd`) is named unusable.

Secret references only: config refs default to
`secret://adapter/telegram-bot`, `secret://adapter/telegram-session`,
`secret://adapter/discord` (env `*_REF` wins); endpoints come from
the WhatsApp adapter host/port, bot username from the bot adapter.
No credential value is read anywhere in the binding.

## Gap services + health/probe at boot

Gap services are constructed at boot over the pool
(`build_gap_services(pool, partial=True)`): a platform with no
route gets `None` + a named `missing_platforms` entry instead of
blocking boot or faking a department. With all adapters present
(or fake default) all three departments construct; WhatsApp gap
verbs ride `_send_cmd`, Telegram gap verbs ride `api_call`,
Discord gap verbs ride `rest_call` when present.

- `runtime.transport_health()` / `BootTransport.health()`:
  no-traffic snapshot (mode, bound/available/missing routes,
  sources, notes, gap-missing platforms, pool describe + health);
  also `console_snapshot()["transport"]`.
- `runtime.transport_probe()` / `BootTransport.probe()`: explicit
  probe run only — never implicit at boot, since live probing is
  traffic. Fake = ok/no-traffic; WA = bridge `{"cmd": "status"}`;
  tg-bot = `getMe`; userbot/Discord = adapter `health()` (no
  socket of our own). Results fold into the health tracker.

Sibling root fix while binding: bridge replies marked `ambiguous`
(ack lost / mid-write failure) now classify as delivery-unknown in
`classify_reply`, so failover parks instead of double-sending on
the next rung.

## Tests

`tests/test_wave28_transport_boot.py` — 16 isolated tests in a
fresh venv (`/tmp/w28venv`, pytest+ruff+pillow), recording fake
adapters only, explicit env dicts / monkeypatched environ: fake
default binds/calls nothing with adapters present, dry-run forces
fake, live derivation binds every leg + sources/refs/endpoints,
gap services ride bound legs, Discord REST-unsupported naming,
probe wiring per route, userbot/Discord adapter-call translation,
Baileys rung detection, Discord rest leg when exposed, personal-bot
fallback, explicit-route missing refusal by name, no-adapter
refusal, unusable-adapter naming, ambiguous→delivery-unknown, and
the runtime boot site (extras published, fingerprint no-op,
hot-stop rebind preserving health, live refusal named not faked).
Adjacent wave-27 transport (33) + wave-26 adapter/platform-gap
suites re-run green in the same venv.

## Owed (named, not claimed)

Live proof per gap row (unchanged from wave 27), Discord bot
REST leg / bot-account provisioning, WA bridge proto proof for
richmsg forms, gap-department state persistence, and an operator
live boot with `NM_TRANSPORT_MODE=live` against real adapters.
Until then: bound at boot code-side, partial, fake by default.
