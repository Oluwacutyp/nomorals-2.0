# Wave 21 — deployment endpoints + smoke harness (builder E)

Wave 20 prepared the live-proof campaign
(`scripts/probe_live_proof.py`, `docs/LIVE_PROOF_CAMPAIGN.md`) and
named the debt: the deployment-side endpoints that campaign calls
did not exist, so the deployment and WhatsApp surface probes
failed truthfully with 404. Wave 21 builder E builds that
deployment side **code-side**, plus a smoke harness that proves
the shapes without traffic. **Nothing here is live proof.** The
claim ceiling stays `local_slice_only` until the campaign runs
live with Stephanie and fresh records validate. No real traffic
or credentials were used building or testing this; synthetic
runners/gateways and ephemeral localhost only.

Code: `nomorals/api/deployment_routes.py` (new), route
registration + `(status, payload)` handler support in
`nomorals/api/server.py`, `scripts/deployment_smoke.py` (new).
Tests: `tests/test_wave21_deployment.py`.

## What is wired code-side

### `GET /version` (authenticated)

Registered on every `APIServer` (guarded like the other route
families). Never public — build identity is deployment
information, unlike the tokenless static `/live`. Requires the
`db.read` capability (owner and bounded local principal both
carry it; with a token configured, no/unknown bearer is 401).

```json
{
  "ok": true, "service": "nomorals",
  "schema": "nomorals.deployment/v1",
  "environment": "production",
  "version": "<build sha>", "build": "<build sha>",
  "sha": "<build sha>", "commit": "<build sha>",
  "package_version": "0.1.0",
  "build_source": "env.NM_BUILD_SHA",
  "endpoints": {"version": "GET /version",
                "whatsapp_selfchat_probe": "POST /probe/whatsapp-selfchat"},
  "wiring": {"whatsapp_probe_runner": true,
             "parity_remedy_senders": ["card_sender", "private_sender", "room_sender"]},
  "whatsapp_probe_records": 0,
  "live_claim": "not_attested_here"
}
```

Build identity precedence: `context.build_sha` /
`context.deployment_version` / `context.build_version`, then env
`NM_BUILD_SHA`, then `NM_DEPLOYMENT_VERSION`. Only version/SHA-
shaped tokens are accepted; anything else is ignored, never
echoed. With no deployment identity configured, `version` is the
package version, `build_source` says `"package"`, and
`build`/`sha`/`commit` are **absent** — a package version is
never dressed up as a deployed SHA. This is exactly the field
the campaign's deployment probe exact-matches against
`LIVE_PROOF_EXPECTED_VERSION`, so set `NM_BUILD_SHA` (or the
context attribute) in the deployment to the build that should be
live. Environment label: `context.deployment_env`, else
`NM_DEPLOYMENT_ENV`, else `"unknown"` (never assumed
production). `live_claim: not_attested_here` is deliberate: this
endpoint attests build identity only; live capability is the
ladder's call on fresh probe records.

### `POST /probe/whatsapp-selfchat` (authenticated, `social.dm`)

The WhatsApp self-chat `/help` round-trip endpoint the campaign
posts to. Authenticated bearer **and** the `social.dm`
capability — the bounded tokenless-local grant does not carry
it, so a loopback dev server cannot trigger a send.

Request: exactly `{"command": "/help", "target": "self"}`
(optional `idempotency_key`, `timeout_s` 1–120, default 30).
Anything else is refused before any runner is touched — this
endpoint can never become a general send-anything surface.

Executed probe → HTTP 200 ack (the shape
`probe_live_proof.py whatsapp-selfchat` checks):

```json
{"ok": true, "sent": true, "replied": true, "command": "/help",
 "target": "self", "surface": "whatsapp", "latency_ms": 123.4,
 "deduped": false, "reply_sha256": "<sha256>", "route": "wa-baileys"}
```

The reply body is hashed deployment-side and never returned,
logged, or stored; records (`server.deployment_probe_state.records`,
bounded, in-process) hold only booleans, hashes, latency, route
label, named error code, and the dedupe key's hash.
`replied: true` requires reply evidence (body or hash from the
runner); a runner claiming an unevidenced reply is downgraded to
`replied: false, error_code: reply_evidence_missing` — the
wave-18 silent-failure class must not be papered over by an
unverifiable ack.

Failure shapes (all secret-free, `sent`/`replied` present; the
campaign treats every non-200 as NOT VERIFIED and mints no
record):

| HTTP | error_code | meaning |
|---|---|---|
| 400 | `invalid_probe_request` | not exactly `/help`→`self` (or bad key/timeout); nothing sent |
| 401 | — | missing/unknown bearer (token configured) |
| 403 | `CapabilityDenied` | principal lacks `social.dm` |
| 409 | `probe_in_flight` | a probe is already running; reply attribution would be ambiguous |
| 429 | `probe_too_soon` | minimum interval (default 5s, `NM_WHATSAPP_PROBE_MIN_INTERVAL_S`, 0 disables) not elapsed; `retry_after_s` included |
| 503 | `runner_not_wired` | no WhatsApp runner injected in this deployment yet; nothing sent, nothing claimed |
| 200 | `no_reply` | sent, no reply — the wave-18 class; fix routing root cause, re-run |
| 200 | `send_failed` / `runner_error` | send refused / runner raised (exception type only, delivery unknown) |
| 200 | `reply_evidence_missing` / `reply_without_send` | incoherent runner ack, downgraded honestly |

Exactly-once: a caller `idempotency_key` (or `probe_id`) dedupes
retries — a repeat of a completed key replays the cached ack
with `deduped: true` and sends nothing again (bounded cache,
1h TTL). Without a key each POST is a deliberate new probe. One
probe in flight per process, never raced or queued.

**Runner seam (the remaining runtime wiring).** The endpoint
resolves the round-trip runner per request, in order: explicit
`register_deployment_routes(server, context, whatsapp_runner=…)`,
then `context.whatsapp_selfchat_probe` /
`context.deployment_whatsapp_probe`, then the same attributes on
`context.partner_runtime` / `context.runtime`. Per-request
resolution means the runtime can attach the runner after the API
starts (adapter pairing is async). Runner contract:

```python
def whatsapp_selfchat_probe(command, target, dedupe_key, timeout_s):
    # Send "/help" into Devon's own WhatsApp self-chat via the
    # live route (whatsmeow/baileys — gateway owns route choice),
    # wait up to timeout_s for Devon's own /help reply, return:
    return {"sent": True, "replied": True,
            "reply_text": reply_body,      # hashed here, never stored
            "route": "wa-baileys", "latency_ms": 123.4}
    # or {"sent": True, "replied": False, "error_code": "no_reply"}
```

Until a deployment injects that runner, the endpoint answers
503 `runner_not_wired` and `/version` reports
`wiring.whatsapp_probe_runner: false` — named debt, not a fake.

### Parity remedy senders (runtime seam)

`gateway_remedy_senders(gateway)` in the same module builds the
wave-20 `ParityDispatcher` trio — `private_sender` /
`card_sender` (caller's own lane, `ctx.user_id`) and
`room_sender` (`ctx.chat_id`) — over `gateway.send(platform,
chat, text)`, platform from the parity surface table, dedupe key
riding as `send_id` when the gateway accepts it. Definitive
refusal returns `False`; gateway exceptions propagate so the
dispatcher parks delivery uncertain and never blind-resends.
`register_deployment_routes` builds them automatically when a
gateway is available (argument or `context.gateway`) and stashes
them on `server.deployment_parity_senders`; `/version` reports
which are wired.

Integrator completion (wave 21): the partner runtime
(`nomorals/agents/partner/runtime.py`) now wires a hand-rolled
`room_sender` alongside `private_sender`/`card_sender` into its
`ParityDispatcher`, so lossless-chunked room parts are sent by
the dispatcher exactly once per part. The shared-sender
alternative at that seam remains:

```python
from nomorals.api.deployment_routes import gateway_remedy_senders
_dispatcher = ParityDispatcher(
    handler, pending_store=..., delivered_probe=...,
    dedupe_ledger=..., **gateway_remedy_senders(self.gateway))
```

That replaces the hand-rolled private sender with the shared one
and adds the room sender; multi-route failover stays below the
seam in the gateway/router, per the parity multi-route standard.

### `scripts/deployment_smoke.py`

Dry-run by default; synthetic/localhost checks on request;
honest exit codes (0 ok/dry-run, 1 a check failed, 2 usage).
Never posts a valid probe to a deployment, never prints a token
or reply body, and reports `claim_ceiling: local_slice_only`
always — it proves shapes, never live capability.

```bash
python scripts/deployment_smoke.py              # dry-run plan, sends nothing
python scripts/deployment_smoke.py --synthetic  # ephemeral localhost, fake runner+gateway
python scripts/deployment_smoke.py --synthetic --json
NM_SMOKE_BEARER=<deployment token> \
  python scripts/deployment_smoke.py --base-url http://127.0.0.1:8787
```

`--synthetic` checks over real loopback HTTP: `/version` shape,
401 auth gate, probe ack shape (reply hashed, body absent),
idempotency dedupe (runner called once), invalid-probe 400,
unwired-runner 503, parity sender wiring — plus code-side gates:
parity gate passes with `missing=0` and degraded remedies still
`machinery-wired-live-owed` (never reclassified `works`), ladder
ceiling with no/synthetic-only records stays
`local_slice_only`, and the suite shard runner builds a complete
plan (**plan only — not a green suite**; the full-suite campaign
gate remains owed separately). `--base-url` is localhost-only
(remote URLs refused) and shape-only: `/version`, auth posture,
and an invalid probe body that sends nothing by construction.

## What remains live-owed (with Stephanie)

1. **Deployment env**: `NM_BUILD_SHA` set to the deployed build
   and an API token configured on the Devon deployment, so
   `/version` attests the real build behind auth.
2. **WhatsApp runner injection**: the partner runtime attaches
   `whatsapp_selfchat_probe` (contract above) once the WhatsApp
   route is paired; until then the probe endpoint is an honest
   503. (`room_sender` was wired at the runtime parity seam by
   the wave-21 integrator.)
3. **The live campaign itself** (`docs/LIVE_PROOF_CAMPAIGN.md`,
   unchanged): deployment → telegram-roster →
   whatsapp-selfchat (Stephanie watches self-chat on her phone)
   → provider last → validate within freshness windows. Exact
   commands there; the endpoint URLs are now
   `https://<deployment>/version` and
   `https://<deployment>/probe/whatsapp-selfchat`.
4. Everything the campaign already owed beyond these endpoints:
   provider/surface records, GoldenSwing doctor on the RDP (its
   own repo), full suite green. Degraded parity cells stay
   degraded / `machinery-wired-live-owed` until real per-surface
   probes land.

## Gates (this builder)

```bash
D=$(mktemp -d)
env -i PATH=$PATH HOME=$D NM_HOME=$D python -m pytest \
  tests/test_wave21_deployment.py -q -p no:cacheprovider
env -i PATH=$PATH HOME=$D NM_HOME=$D \
  python scripts/deployment_smoke.py --synthetic
```

Isolated (`env -i`, temp home), localhost ephemeral only, no
real traffic, no credentials. Not edited by this builder:
`docs/SUITE_RUNTIME.md`, README, census, capability ladder,
reply-keyboard/skill-button code, work-kind declarations.
