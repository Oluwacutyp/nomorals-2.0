# Wave 31 — Deployment probe endpoints (sparks / buttons / start-bot)

Base: main `e0c026c6` (wave 30). Code-side only: **no real traffic
was sent building this**, no push from this builder, and
registering these endpoints mints **no live claim** — the claim
ceiling stays wherever the ladder's fresh probe records put it.
This is the deployment side of the wave-30 contract
(`docs/WAVE30_LIVE_PROOF.md`): the three endpoints
`scripts/probe_live_proof.py --live` calls, implemented in
`nomorals/api/probe_routes.py` so the live run stops failing
truthfully with 404 once an integrator registers them and the
deployment runtime wires real runners (both still owed, below).

## Endpoints

All three are `POST`, never public, counts only in every ack —
never member identities, never card bodies, never phone numbers,
whatever a runner returns (extra runner fields are dropped).

| endpoint | request | ack must carry |
|---|---|---|
| `POST /probe/sparks` | `{probe: "sparks-exactly-once", probe_event_id}` ×2 identical | 1st: `triggered, aggregate_summaries, duplicates, own_account_bulk_dm, phone_exposed, pending_queued, start_bot_button` (+ optional `personal_cards_sent`); 2nd: `deduped=true, new_sends=0` |
| `POST /probe/buttons` | `{probe: "whatsapp-buttons", kinds: ["quick_reply", "list"]}` (+ optional `idempotency_key`) | `sent, render, route, tap_received, dispatched_once, duplicate_dispatches` (+ optional `kind_tapped`) |
| `POST /probe/start-bot` | `{probe: "sparks-start-bot", phase: "await_start"}` then `"await_start_again"` | `bypass_attempted, start_received, deep_link_valid, pending_delivered, menu_dispatched` |

Optional `timeout_s` on any of them (default 25 — under the probe
script's 30s transport timeout, so a slow tap fails honestly and
the probe is re-run — max 120). Unknown fields, a wrong `probe`
name, bad kinds/phase/event-id are 400 before any runner is
touched: this surface runs exactly the three named probes and can
never become a general send-anything endpoint.

## Auth — dedicated bearer env per probe

The owner bearer works, but the probe script never needs it: each
endpoint also accepts a dedicated bearer from deployment env,
using the same env names the script reads — set the same value in
the deployment env and in the probe runner's env:

| env | opens | scoped principal |
|---|---|---|
| `LIVE_PROOF_SPARKS_BEARER` | `POST /probe/sparks` only | `probe-sparks` (`social.post` + `social.dm`) |
| `LIVE_PROOF_BUTTONS_BEARER` | `POST /probe/buttons` only | `probe-buttons` (`social.dm`) |
| `LIVE_PROOF_START_BOT_BEARER` | `POST /probe/start-bot` only | `probe-start-bot` (`social.dm`) |

At registration each configured bearer is installed as that scoped
principal; the handler checks the principal *name* as well as the
capability, so one probe's bearer cannot trigger another probe and
a general `social.dm` principal cannot trigger any of them. The
bounded tokenless-local principal is refused. Reusing one value
for several probes merges them into a single principal whose name
lists every probe it opens (`probe-buttons+probe-sparks+...`) —
explicit, never a silent widening. A bearer equal to the owner
token simply resolves as the owner. Bearer values are never stored
in acks, records, or wiring state (`server.probe_wiring` carries
booleans and env names only). No bearer env set = owner-only.

## Exactly-once

- **Sparks** dedupes on `probe_event_id` (bounded cache, 1h TTL):
  the identical re-trigger acks `deduped=true, new_sends=0` by
  construction, runner untouched. The notification ledger below
  the runner is the durable exactly-once; this cache is the
  replay guard, including replaying a 502 verdict instead of
  resending into delivery-unknown.
- **Buttons** dedupes on a caller-supplied `idempotency_key` when
  present; without one each POST is a deliberate new card.
- **Start-bot** is a phase state machine: `await_start_again`
  requires a successful `await_start` in this process (a lone
  `pending_delivered=0` proves nothing and is 409), a completed
  second phase replays its ack instead of waiting for another
  `/start`, and a second phase that never observed a `/start`
  (not received / deep link invalid / menu not dispatched) is
  non-200 and retryable — it can never ride
  `pending_delivered=0` into a minted record. A runner reporting
  `bypass_attempted=true` fails loudly and aborts the cycle; there
  is no bypass leg, per wave 30's research.
- One in-flight run per probe (concurrent call = 409, never raced).
  A minimum interval between executed sparks/buttons runs
  (default 5s, `NM_PROBE_MIN_INTERVAL_S`, 0 disables) keeps a
  retry loop from spamming the group / Stephanie; deduped replays
  bypass it, so the contract's immediate identical re-trigger is
  never throttled. Start-bot has no interval — the state machine
  plus the human tap is the guard.

## Honest failures

Not-executed outcomes are non-200, secret-free: 400 invalid
request, 403 wrong principal, 409 in flight / phase out of order /
second start not observed, 429 minimum interval (with
`retry_after_s`), 503 `runner_not_wired`. A runner exception or a
malformed/incoherent runner ack (missing field, bool/float/string
count, tap without send, delivery without a `/start`, …) is 502
with the exception *type* / field *name* only and **no counts
invented** — delivery is unknown and a same-key retry replays the
verdict. An executed probe whose outcome failed (duplicates > 0,
bulk DM > 0, `phone_exposed`, numbered render, unknown route,
nothing delivered, redelivery) is 200 with `ok=false` and a named
`error_code`; the campaign script checks every field itself and
mints nothing on any of these. A numbered-text fallback acks
`render="numbered", ok=false` on purpose: the fallback working is
not buttons working, and an unrecognised route is relayed as
`route=""` so it promotes no cell.

## Runner seams (fake transports in tests, real runtime live)

Runners are injected, resolved per request (async adapter pairing
may attach after the API starts): explicit
`sparks_runner=` / `buttons_runner=` / `start_bot_runner=` kwargs
to `register_probe_routes`, else `sparks_probe` / `buttons_probe`
/ `start_bot_probe` (or the `deployment_*_probe` spellings) on the
context or its `partner_runtime` / `runtime`. Contracts:

```python
sparks_runner(probe_event_id, timeout_s) -> mapping | object
    triggered, aggregate_summaries, duplicates,
    own_account_bulk_dm, phone_exposed, pending_queued,
    start_bot_button [, personal_cards_sent]
buttons_runner(kinds: tuple[str, ...], timeout_s)
    sent, render, route, tap_received, dispatched_once,
    duplicate_dispatches [, kind_tapped]
start_bot_runner(phase, timeout_s)
    bypass_attempted, start_received, deep_link_valid,
    pending_delivered, menu_dispatched
```

Counts must be real ints and flags real bools — nothing is coerced
into a claim. The runner must do the real thing (real sparks pass
for the one test group under the probe event id, real bound
interactive card + tap wait, real `/start` wait over the
claim-before-deliver ledger): an endpoint that acks without doing
it would be a false claim, and the phone corroboration in wave
30's steps exists to catch exactly that. Until a runner is wired
the endpoint answers 503 `runner_not_wired` and claims nothing.

## Integrator wiring (owed — this builder owned api/probe files only)

`nomorals/api/server.py` is integrator-owned in this wave, so
registration is one guarded block beside the deployment routes in
`_register_defaults`:

```python
try:
    from .probe_routes import register_probe_routes

    register_probe_routes(self, context)
except Exception:  # noqa: BLE001 - probe routes additive
    _log.warning("probe routes not registered", exc_info=True)
```

Until that lands the deployment still 404s these paths, honestly.
The deployment runtime must then attach the three real runners
(context attributes above) and the operator sets the bearer envs
plus the wave-30 test-group config (`public_bot_username`, shared
`NM_NOTIFICATION_LEDGER_PATH`, `allow_userbot_dm` false).

## Tests

`tests/test_wave31_probes.py` — fake runners only, socket-guarded:
sparks happy + identical-retrigger dedupe, every wave-29 failure
shape acking `ok=false`, malformed/incoherent acks 502 with no
counts and deduped replay, runner-exception secret-freedom,
counts-only (leaky runner extras never ride the ack or records),
buttons native/numbered/unknown-route, idempotency-key dedupe,
start-bot phase machine (out-of-order 409, unobserved second
start non-200 + retryable, redelivery, bypass abort, completed
phase replay), validation before runner, 503 unwired, bearer-env
scoping (own endpoint only, shared-value merge, owner, local and
general-social refusal, routes not public), in-flight 409,
minimum-interval 429 with dedupe bypass, context/partner-runtime
runner discovery and late attach, and end-to-end runs of
`scripts/probe_live_proof.py`'s live probes against an in-process
fake transport dispatching into a real `APIServer`.

## Still owed

1. Integrator registration in `server.py` (snippet above).
2. Real runners wired in the deployment runtime + bearer envs +
   test-group config; until then 503/404, no claim.
3. The live run itself, with Stephanie, wave-30 steps 1–3 in
   order; promote sparks/buttons/start-bot claims only on that
   evidence. Endpoint existence is not live proof.
