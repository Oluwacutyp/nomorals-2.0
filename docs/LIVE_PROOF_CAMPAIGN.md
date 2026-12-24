# Live-proof campaign — ordered checklist (wave 20 preparation)

The capability ladder caps every claim at `local_slice_only` until three
fresh, live, secret-free probe records exist (wave 19,
`docs/WAVE19_LADDER.md`): **provider** (fresh 1h), **deployment**
(24h), **surface** (6h). This doc is the campaign that produces them,
using `scripts/probe_live_proof.py`.

Ground rules, by design:

- **Dry-run first, always.** Every probe without `--live` prints its
  exact plan and sends nothing, reads no credentials. `--live` is the
  only traffic gate, per probe, per run — nothing here runs itself.
- **Secrets stay in the deployment.** Keys/tokens are read from the
  deployment environment at live time only, travel only in request
  headers, and are never printed, logged, or stored. Records carry a
  SHA-256 of the evidence, never the evidence. Nobody pastes a secret
  into chat to make this work.
- **Partial proof mints nothing.** A probe that cannot verify
  everything it claims exits non-zero and says what was missing. The
  claim ceiling only moves on verified records.
- **Counts, not people.** The Telegram roster probe records coverage
  counts only — no member identities are printed or stored.
- **Stephanie's part is small and phone-shaped.** The probes run where
  Devon is deployed; Stephanie gives the go, watches the WhatsApp
  round-trip land on her phone, and (only if needed) promotes the bot
  in one group. MT5/GoldenSwing stays on the RDP in its own repo.
  Run this when it suits — it is a checklist, not a nag; until it runs,
  claims honestly stay at `local_slice_only`.

## Order matters: freshness windows

Deployment proof lasts 24h, surface 6h, provider only 1h — so run the
provider probe **last** and validate immediately, while all three are
fresh together.

### Step 0 — Review the plans (anywhere, sends nothing)

Where: any checkout. Who: whoever is about to run the campaign.

```bash
for p in provider deployment surface telegram-roster whatsapp-selfchat sparks-exactly-once whatsapp-buttons sparks-start-bot arena-living-day whatsapp-poll-hd arena-claim-payout platform-implemented arena-snapshot platform-implemented-2 arena-history platform-implemented-3 arena-almanac platform-implemented-4 goldenswing-doctor; do
  python scripts/probe_live_proof.py $p
done
```

Expected: nineteen `DRY-RUN plan:` blocks naming where each runs, its steps,
traffic, required env var *names*, claim tier unlocked, and remedy.
No network, no credential reads. If a plan surprises you, stop here —
that is what this step is for.

### Step 1 — Deployment proof (deployment host)

Where: the Devon deployment host (or anywhere that can reach its
version endpoint). Unlocks: half of `deployment_verified`.

```bash
export LIVE_PROOF_DEPLOYMENT_URL=https://<deployment>/version
export LIVE_PROOF_EXPECTED_VERSION=<build sha that should be live>
python scripts/probe_live_proof.py deployment --live --out records.json
```

Expected: `LIVE deployment: VERIFIED -- deployment production reports
version <sha>`, then the secret-free record JSON, merged into
`records.json`.

Failure remedy: no version field → the endpoint isn't a version
endpoint; point at the real one or add one in the deployment (the probe
refuses to invent a version). Version mismatch → the deployment isn't
running the expected build; deploy first, re-run. Auth error → set
`LIVE_PROOF_DEPLOYMENT_BEARER` in the deployment env.

### Step 2 — Telegram roster surface proof (deployment host)

Where: deployment host (bot token + MTProto session live there).
Stephanie's only possible part: if Devon isn't admin in the chosen
group, promote her from the phone — or pick a group where she already
is. Unlocks: telegram surface proof (6h).

```bash
export LIVE_PROOF_TELEGRAM_CHAT_ID=<group id>
# TELEGRAM_BOT_TOKEN, TELEGRAM_API_ID, TELEGRAM_API_HASH,
# LIVE_PROOF_TELEGRAM_SESSION already in deployment env
python scripts/probe_live_proof.py telegram-roster --live --out records.json
```

Expected: `LIVE telegram-roster: VERIFIED -- telegram bot is
administrator; getParticipants coverage N/M (P%), count only, no member
data stored`.

Failure remedy: not admin → promote the bot or choose another group.
Telethon/session missing → configure the MTProto route on the
deployment; until then the probe reports partial and mints nothing
(bot-admin alone is not roster proof). Coverage under 100% can be
legitimate (hidden members) and is recorded as-is, never padded.

### Step 3 — WhatsApp self-chat /help round-trip (deployment + phone)

Where: triggered from the deployment; Stephanie watches WhatsApp
self-chat on her phone. This is the exact surface that silently failed
in wave 18, so it is proven by round-trip, not a status flag.
Unlocks: whatsapp surface proof (6h).

```bash
export LIVE_PROOF_WHATSAPP_PROBE_URL=https://<deployment>/probe/whatsapp-selfchat
python scripts/probe_live_proof.py whatsapp-selfchat --live --out records.json
```

Expected: one `/help` appears in self-chat and Devon's reply follows
(on the phone, and in the verdict): `LIVE whatsapp-selfchat: VERIFIED
-- whatsapp self-chat /help round-trip replied`. The record is minted
from the deployment ack (sent + replied, reply hashed deployment-side),
not from a screenshot.

Failure remedy: sent but no reply → the wave-18 failure class; fix
self-chat routing/parity dispatch root cause in the deployment, re-run.
Endpoint 404 → the probe endpoint isn't deployed yet; deploying it is
the remedy, not a manual workaround. Nothing on the phone → WhatsApp
route/session down in the deployment.

### Steps 3b–3d — Sparks exactly-once, WhatsApp buttons, start-bot (wave 30)

The sparks/buttons live test Stephanie runs from her phone, in
order: `sparks-exactly-once` (one summary, identical re-trigger
deduped, zero bulk DM), `whatsapp-buttons` (native card, her tap
dispatches once — numbered fallback fails), `sparks-start-bot`
(queued card delivered exactly once via the Start deep link; there
is no start-bot bypass and none is probed). Full checklist,
endpoint contracts owed deployment-side, and the honest bypass
research: `docs/WAVE30_LIVE_PROOF.md`.

### Steps 3e–3f — Arena living day, WhatsApp poll/HD (wave 39)

`arena-living-day` (today renders design-ok in the test group,
claim pays exactly once across redelivery, journey shortest,
poster contrast ok) and `whatsapp-poll-hd` (multi-select poll
tallies a two-option vote, HD photo arrives at recipient long
edge ≥ 2048, sticker-reaction shape accepted or refused by
name). Full contracts: `docs/WAVE39_LIVE_PROOF.md`. Deployment
probe endpoints owed before either can run live.

### Steps 3g–3h — Arena claim payout, platform implemented (wave 40)

`arena-claim-payout` (claim pays into the canonical wallet
exactly once: balance delta == coins, replay delta 0,
payout_status paid) and `platform-implemented` (Discord bot
lifecycle legs + Telegram Stars/fiat invoice legs acked per
leg). Full contracts: `docs/WAVE40_LIVE_PROOF.md`. Deployment
probe endpoints owed before either can run live; preparation
is not proof and no claim ceiling moves until Stephanie
corroborates on her phone.

### Steps 3i–3j — Arena snapshot, platform implemented 2 (wave 41)

`arena-snapshot` (festival/chronicle/living-day/poster
recorded first-write-wins, replayed with identical hashes,
audit clean — drift/tamper named, never overwritten) and
`platform-implemented-2` (the 19 wave-41 Discord/Telegram
lifecycle legs acked per leg; spend legs only on real
owner-approved sends). Full contracts:
`docs/WAVE41_LIVE_PROOF.md`. Deployment probe endpoints
owed before either can run live; preparation is not proof.

### Steps 3k–3l — Arena history, platform implemented 3 (wave 42)

`arena-history` (chronicle history page rendered, bundle
export/re-import replay-clean, tamper refused by name) and
`platform-implemented-3` (the 16 wave-42 Discord/Telegram/
WhatsApp lifecycle legs acked per leg; premium-gift spend
only on a real owner-approved send). Full contracts:
`docs/WAVE42_LIVE_PROOF.md`. Deployment probe endpoints
owed before either can run live; preparation is not proof.

### Steps 3m–3n — Arena almanac, platform implemented 4 (wave 43)

`arena-almanac` (coverage/streaks/gaps named, search hits,
anniversaries, identical vs changed diff) and
`platform-implemented-4` (the 16 wave-43 WhatsApp/Telegram
lifecycle legs acked per leg; gift spend only on a real
owner-approved send, flows only on a provisioned Cloud
route). Full contracts: `docs/WAVE43_LIVE_PROOF.md`.
Deployment probe endpoints owed before either can run
live; preparation is not proof.

### Step 4 — Provider proof, last (deployment host)

Where: deployment host, where the provider key lives. Unlocks:
`provider_verified` on its own; with steps 1–3 fresh, the full
`live_capability`.

```bash
# LIVE_PROOF_PROVIDER_API_KEY (+ optional _NAME/_MODEL/_BASE_URL)
# already in deployment env
python scripts/probe_live_proof.py provider --live --out records.json
```

Expected: `LIVE provider: VERIFIED -- provider <name>/<model> answered
in <ms>ms`. Traffic: exactly one minimal completion (`max_tokens=1`).

Failure remedy: 401/403 → key wrong/expired in deployment env; fix it
there. 404 → model/base-URL mismatch. Timeout/5xx → provider-side;
retry later. Never widen the claim because a probe is inconvenient.

### Step 5 — Validate the ceiling (anywhere)

```bash
python -m nomorals.capability_ladder live-proof --json-file records.json
# exit 0 only if ceiling is live_capability, else 2 and it names what's owed
python -m nomorals.capability_ladder run --seed 17 \
    --live-proof-json records.json --out baseline.json
```

Expected: `claim_ceiling: live_capability` with all three kinds
verified and fresh. Anything less names the missing/stale kind — re-run
that probe (provider first to expire) rather than arguing with the cap.

### Parallel, separate: GoldenSwing doctor (RDP, its own repo)

Where: the RDP, inside the `Oluwacutyp/goldenswing` checkout next to
MT5 — not this repo, not the phone. `probe_live_proof.py
goldenswing-doctor` prints this checklist and refuses `--live`: a
nomorals record for GoldenSwing would be a false claim.

```bash
# on the RDP, in the goldenswing checkout, after pulling main:
python run_mt5.py --doctor
```

Expected: doctor verdict green per that repo's docs (terminal
reachable, attach-first connect, symbol resolves, chart/journal ok);
report verdict + commit SHA. Unlocks: the GoldenSwing live-MT5 gate in
its own repo — no ladder tier here. Failure remedy: fix root cause in
goldenswing, push main, pull on RDP, re-run; wedged terminal → restart
MT5 on the RDP, then doctor again.

## What this campaign does not prove

- Ladder missions run by Devon herself on a live provider (local
  producers are deterministic slices proving the instrument).
- Long-horizon behaviour over real elapsed time / real process kill.
- Any surface not probed: telegram proof says nothing about WhatsApp
  and vice versa — parity is per-surface, which is why both round-trips
  are in the campaign.

## Gates / still owed after preparation

1. Deployment-side endpoints this campaign calls (`/version`,
   `/probe/whatsapp-selfchat`, optional surface-status) must exist in
   the deployment; probes fail truthfully until they do.
2. The campaign itself, run live with Stephanie's go-ahead, records
   validated within freshness windows. Until then: `local_slice_only`.
3. GoldenSwing doctor green on the RDP, reported from its own repo.
