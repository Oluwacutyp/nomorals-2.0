# Wave 32 — Probe runners wired (sparks / buttons / start-bot)

Base: main `0c864881` (wave 31). Code-side only: **no real traffic
was sent building this**, no push from this builder, and wiring
runners mints **no live claim** — endpoint existence plus runner
existence is still not live proof. This closes wave 31's owed
items 1–2 (registration + real runners + deployment config);
item 3, the live run with Stephanie, is still owed below.

Wave 31 already registered the routes in `api/server`; wave 32
builds the real runners there from deployment env and passes
them to `register_probe_routes`. Implementation:
`nomorals/api/probe_runners.py` over existing machinery only —
the economy-claim tick, the bound interactive registry, the
gateway funnel, and the claim-before-deliver notification
ledger. No parallel send path was invented.

## Deployment config

Set in the deployment env, restart to change (config is read at
build; the gateway/surface/ledger resolve per call, so adapter
pairing may attach after the API starts). A probe whose config
is absent gets **no runner** and answers an honest 503
`runner_not_wired`. Config present but no live gateway at call
time acks executed-failed zeros (nothing sent), never a pass.
Destinations come from env only — a request body can never name
a group, chat, or member. `server.probe_runner_wiring` carries
booleans + env names only, never a configured destination.

| env | runner | meaning |
|---|---|---|
| `NM_PROBE_SPARKS_GROUP` | sparks | the one designated test group key, e.g. `whatsapp:<jid>@g.us` |
| `NM_PROBE_BUTTONS_CHAT` | buttons | WhatsApp chat key or bare JID for the cards (self-chat or test group) |
| `NM_PROBE_BUTTONS_MEMBER` | buttons | sender id allowed to tap (default: chat id part; set it in a group) |
| `NM_PROBE_START_DM_ID` | start-bot | Stephanie's Telegram user id whose `/start` is awaited |
| `NM_PROBE_START_PLATFORM` | start-bot | bot surface (default `telegram-bot`) |
| `NM_PUBLIC_BOT_USERNAME` | sparks/start-bot | public bot username for the Start deep link (wave-29 config) |
| `NM_NOTIFICATION_LEDGER_PATH` | all | one shared ledger across surfaces/processes (wave-29 config) |
| `LIVE_PROOF_*_BEARER` | all | dedicated per-probe bearer tokens (wave 31) |

Test-group preconditions (wave 30, unchanged): the group is
claimed + economy-on, `economy_claims.allow_userbot_dm` is
**false**, `public_bot_username` resolves, at least one member
has sparks ready, and `summary_cooldown_s` has elapsed (or is
`0` on the test group) — a summary inside its cooldown honestly
acks `aggregate_summaries=0, ok=false`, it is never forced.

## How each runner works

- **Sparks** runs one real `run_economy_claim_tick_once` scoped
  by the new `only_groups={test group}` (a probe pass can never
  fan out to every claimed group) through the live gateway,
  wrapping the tick sender to count what actually went out:
  aggregate summaries, personal cards, own-account bulk DMs
  (`is_own_account_surface`), duplicates (extra summaries +
  repeat DMs to one chat), `phone_exposed` (redaction would
  change any sent text), the Start-bot deep-link button, and
  the tick's `dm_pending` as `pending_queued`. `triggered`
  means the tick actually processed the group (not held by
  silent hours / skipped / election-suppressed). The ledger
  below is the durable exactly-once; the endpoint's
  probe-event dedupe is the replay guard.
- **Buttons** registers one bound card per requested kind
  (member-scoped, single-use, `ix:` wire ids, registry in
  `social/chat/interactive.py`), sends each via the gateway
  with its authored form (`buttons_form=quick|list`, new seam
  gateway → WhatsApp adapter; the account form preference
  cannot silently convert one kind into the other, and nav
  paging cannot intercept), `durable=False` so the verdict is
  synchronous, and reads render off each
  `SendResult.buttons_form` (new per-send field):
  `interactive`/`list` = native, `text` = numbered fallback,
  anything else = unknown. Route comes from the adapter's
  bridge program (`wa_route_for_adapter` → `baileys` /
  `whatsmeow`). The tap is claimed + dispatched through
  `dispatch_tap` synchronously inside the gateway's new
  inbound-observer funnel — before the runtime handler, so the
  arena hook replays the receipt as duplicate and answers
  nothing — then the runner deliberately re-dispatches the
  identical tap message id and counts any handler re-run as
  `duplicate_dispatches`. That replay is the exactly-once
  evidence; `dispatched_once` requires a settled dispatched
  receipt (new public `InteractiveRegistry.receipt`).
- **Start-bot** arms the observer funnel for the configured
  member's `/start` on a bot surface, snapshots the pending
  queue before the gateway's claim-before-deliver pass (the
  observer placement guarantees the order), then polls the
  ledger drain + outbound-observer funnel for the menu send,
  all inside `timeout_s`. `deep_link_valid` requires a
  `sparks` / `sparks_*` payload and a configured public bot
  username. `bypass_attempted` is `False` because this runner
  has no bypass leg to attempt (wave-30 research stands).

Gateway seams added (general, fail-open): `add_inbound_observer`
/ `add_outbound_observer` on `ChatGateway`. Inbound observers
run after the system-notification / machine-chatter /
rate-limit filters, just before pending-sparks delivery and the
brain handler — they see exactly what dispatches, must be
fast, and a raising observer is journaled, never eats intake.
Outbound observers run after a direct/durable send verdict
(never dry-run or contained/private sends).

Counts/flags only leave a runner; no identity, card body, or
phone number is returned, logged, or stored by one. Building
or registering sends nothing and reads no credential.

## Tests

`tests/test_wave32_probes.py` — fake transports only,
socket-guarded: unconfigured → no runner + missing env named,
wiring report destination-free, sparks over the real tick +
real surface scoped to the test group (sibling group
untouched; pending queue + Start button + zero bulk DM),
duplicate/bulk/phone counting, no-gateway honest zeros,
buttons native both kinds with authored forms + tap dispatch
exactly once, numbered fallback, unknown form + baileys route,
no-tap timeout, other-member tap refused, start-bot pending
delivery + menu + second-start zero, no-start and bad-payload
honesty, gateway observer order/fail-open + `buttons_form`
forwarding, WhatsApp authored-form override over account
preference, server registration from env end-to-end through
`APIServer.dispatch`, unconfigured server probe stays 503,
docs pins.

## Still owed

1. Operator sets the deployment env above (test group, buttons
   chat/member, start DM id, bot username, shared ledger path,
   per-probe bearers) on the real deployment.
2. The live run itself, with Stephanie, wave-30 steps 1–3 in
   order (`scripts/probe_live_proof.py --live`); promote
   sparks/buttons/start-bot claims only on that evidence.
   Runner existence is not live proof.
