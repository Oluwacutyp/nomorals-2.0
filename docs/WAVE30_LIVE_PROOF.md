# Wave 30 — Sparks / buttons live test prep (builder C)

Base: main `09762e46` (wave 29). Preparation only: **no live traffic
was sent building this**, no push from this builder. This doc is the
phone-shaped live test Stephanie runs when she chooses, plus the
honest start-bot research. Probe script:
`scripts/probe_live_proof.py` (dry-run by default; `--live` is the
only traffic gate, per probe, per run).

What it proves, in order:

1. **Sparks exactly-once** — the wave-29 bug (same card ×9 in a
   minute, userbot texting every member, phone in a quote) is fixed
   on the real surfaces, not just in tests.
2. **WhatsApp native buttons** — a real tappable card renders on
   Stephanie's WhatsApp and her tap dispatches exactly once
   (wave-28 cells are partial/unverified until this lands).
3. **Start-bot pending delivery** — a queued sparks card arrives
   exactly once when the member starts the bot via the deep link.

## Ground rules (same as wave 20)

- Dry-run first: `python scripts/probe_live_proof.py <probe>` prints
  the exact plan, sends nothing, reads no credentials.
- Secrets stay in the deployment env; records are secret-free
  (evidence SHA-256 only). Nobody pastes a token into chat.
- Partial proof mints nothing. A probe that cannot verify everything
  exits non-zero and names what failed.
- One designated test group + Stephanie herself. No member is
  experimented on; no unsolicited DM is sent to anyone, ever, as
  part of this test.
- Run it when it suits — a checklist, not a nag. Until it runs,
  sparks/buttons claims honestly stay at test-proven, not live-proven.

## Step 0 — Review the plans (anywhere, sends nothing)

```bash
for p in sparks-exactly-once whatsapp-buttons sparks-start-bot; do
  python scripts/probe_live_proof.py $p
done
```

Expected: three `DRY-RUN plan:` blocks. If a plan surprises you, stop
here — that is what this step is for.

## Step 1 — Sparks exactly-once (deployment + phone)

Where: triggered from the deployment against the test group;
Stephanie watches the group + her DM. Preconditions: test group
`economy_claims.allow_userbot_dm` is **false** (the default),
`public_bot_username` set (or `NM_PUBLIC_BOT_USERNAME`), and every
surface sharing one ledger (`NM_NOTIFICATION_LEDGER_PATH`).

```bash
export LIVE_PROOF_SPARKS_PROBE_URL=https://<deployment>/probe/sparks
python scripts/probe_live_proof.py sparks-exactly-once --live \
    --out records.json
```

What happens: the deployment runs one sparks pass for a probe event,
then the **identical** probe event again (the retry / second-surface
/ saturation-replay shape). Expected verdict:
`LIVE sparks-exactly-once: VERIFIED -- sparks pass sent exactly one
aggregate summary (N pending, 0 duplicates, 0 bulk DM) and the
identical re-trigger deduped with 0 new sends`.

Stephanie's check on the phone: **one** summary in the group with a
Start bot button, at most one personal card, no raw phone number
anywhere, Devon does not answer her own card.

Failure remedy: second pass sent again → ledger not shared across
surfaces/processes (one `NM_NOTIFICATION_LEDGER_PATH` for all).
Bulk DM > 0 → `allow_userbot_dm` on, or fanout regressed; stop.
`phone_exposed` → stop, redaction regressed. Endpoint 404 → probe
endpoint not deployed yet (owed, below).

## Step 2 — WhatsApp buttons (deployment + phone tap)

Where: triggered from the deployment; Stephanie taps in WhatsApp
(self-chat or the test group).

```bash
export LIVE_PROOF_BUTTONS_PROBE_URL=https://<deployment>/probe/buttons
python scripts/probe_live_proof.py whatsapp-buttons --live \
    --out records.json
```

What happens: one bound interactive card (quick-reply/list, `ix:`
token, member-scoped, single-use) is sent; Stephanie taps a button.
Expected: `LIVE whatsapp-buttons: VERIFIED -- native WhatsApp
buttons rendered via <route>, tap received and dispatched exactly
once`.

A numbered-text fallback **fails** this probe on purpose: the
fallback working is not buttons working. The ack names the route
(baileys / whatsmeow / cloud); only that kind × route cell promotes
from partial/unverified, on this evidence.

Failure remedy: `render='numbered'` → route degraded (unacked-
interactive learning, or bridge `interactive` verb missing); the ack
must name why. Card as plain text / no tap returns → bridge verb or
tap-parsing gap on that route. Double dispatch → binding/dedupe
regression; stop before menus rely on it.

## Step 3 — Start-bot pending delivery (phone tap + deployment)

Precondition: a personal sparks card is queued pending for Stephanie
(step 1 with `pending_queued > 0`, or a real pass).

```bash
export LIVE_PROOF_START_BOT_PROBE_URL=https://<deployment>/probe/start-bot
python scripts/probe_live_proof.py sparks-start-bot --live \
    --out records.json
```

What happens: Stephanie taps the **Start bot** button in the group
(deep link `https://t.me/<bot>?start=sparks`), the queued card
delivers in bot DM, the menu follows; then she sends `/start sparks`
once more and nothing re-delivers. Expected:
`LIVE sparks-start-bot: VERIFIED -- Start deep link delivered N
queued sparks card(s) exactly once; second /start delivered 0; no
bypass attempted`.

Failure remedy: 0 delivered on first `/start` → identity match
(dm_id/token) failed or nothing was queued; an unlinked identity
staying queued is correct behaviour, it just proves nothing here.
Delivered twice → claim-before-deliver regressed. No Start button →
bot username config missing.

## Start-bot bypass research — honest answer: there is no bypass

Question (again, wave 30): can Devon DM group members who never
started the public bot — e.g. a bot-token MTProto session using
access hashes from `channels.getParticipants`, the way some
Septorch-style bots appear to message members first?

**No.** Re-verified 2026-12-23 against current sources; wave 29's
conclusion stands:

- Telegram's rule is flat: bots can't start conversations with
  users; a user must add the bot to a group or send it a message
  first. The send is rejected **server-side**: Bot API
  `403 Forbidden: bot can't initiate conversation with a user`, or
  `400 Bad Request: chat not found` for ids the bot never received.
  Knowing a member's id from a group, or their phone number, grants
  nothing; every library surfaces the same rejection because it is
  a platform rule, not a permission to request.
- A bot-token MTProto session is real and useful for *reading*
  (roster counts, participants, access hashes), but the hash is
  addressing proof, not initiation permission:
  `messages.sendMessage` to a non-starter is rejected the same way,
  and user-only methods answer `BOT_METHOD_INVALID`. A route that
  "worked" would be circumvention of the anti-spam rule and would
  risk the bot account — not a legit route, and this system does
  not build it. No live probe was run against a real member:
  sending an unsolicited DM to test a bypass is the thing being
  refused.
- What looks like initiation in other bots is one of the legitimate
  routes, all of which Devon has or can use:
  1. **Ephemeral in-group messages** (Bot API 10.2+): an admin bot
     sends a message visible only to one member inside the group —
     wired in wave 29 (`send_ephemeral`, ephemeral-first on bot
     surfaces, capped, opt-out-able, exactly-once).
  2. **Start deep-link button** on the one aggregate group summary
     (`?start=sparks`), pending card delivered on `/start` —
     wired in wave 29, proven by step 3 above.
  3. **Write-access grants**: attachment menu, opening a Web App
     from a link, or accepting a Web App's write-access request.
  4. **Owner bot-invite** (Bot API 10.5, Nov 2026 per secondary
     sources): the bot's owner can invite up to 10 people at once
     to a private chat with the bot (`t.me/botinvite/<bot>`),
     after which the bot may write to them. Stephanie-as-owner
     route for seeding a group; verify in-client before relying
     on it — not yet exercised by Devon.
  5. **In-group claim**: the member claims where they already are;
     no DM needed.
  6. A **userbot** messaging members is the owner's own account
     texting people — that was the wave-29 bug, not a bot route,
     and stays off by default (`allow_userbot_dm: false`).

Sources: Telegram Bots introduction + Bot API reference
(core.telegram.org); current error references for the 403/400
rejections and the Bot API 10.5 owner-invite (livops.dev,
conferbot.com, easycoexistence.com — secondary, checked
2026-12-23); wave-29 evidence in `docs/WAVE29_SPARKS.md`.

## Deployment-side endpoints owed (the honest gate)

The probes call deployment probe endpoints that must exist in the
deployment; until they do, `--live` fails truthfully (404) and mints
nothing. Contract (acks are counts/flags only — never member
identities, never card bodies):

| endpoint env | request | ack must carry |
|---|---|---|
| `LIVE_PROOF_SPARKS_PROBE_URL` | `{probe, probe_event_id}` ×2 identical | 1st: `triggered, aggregate_summaries=1, duplicates=0, own_account_bulk_dm=0, phone_exposed=false, pending_queued, start_bot_button`; 2nd: `deduped=true, new_sends=0` |
| `LIVE_PROOF_BUTTONS_PROBE_URL` | `{probe, kinds:[quick_reply, list]}` | `sent, render='native', route, tap_received, dispatched_once, duplicate_dispatches=0` |
| `LIVE_PROOF_START_BOT_PROBE_URL` | `{probe, phase:await_start}` then `await_start_again` | 1st: `bypass_attempted=false, start_received, deep_link_valid, pending_delivered>=1, menu_dispatched`; 2nd: `pending_delivered=0` |

Optional bearer per endpoint (`LIVE_PROOF_*_BEARER`) from deployment
env only. The endpoints themselves are deployment/integrator work:
they must run the real pass / real card / real `/start` wait — an
endpoint that acks without doing it would be a false claim, and the
phone corroboration in each step exists to catch exactly that.

## Tests

`tests/test_wave30_live_proof_sparks_buttons.py` — fake transports
only, socket-guarded: dry-run plans (incl. no-bypass honesty),
sparks success with identical probe event id + every wave-29 failure
shape minting nothing, buttons native-only (numbered fails), start-
bot exactly-once + bypass-attempted failure, record merge keeping
sibling surface proofs (whatsapp-selfchat vs whatsapp-buttons no
longer clobber), live failure minting no record file, docs pins.

## Still owed after preparation

1. Deployment probe endpoints (above) + test-group config
   (`public_bot_username`, shared ledger path).
2. The live run itself, with Stephanie, steps 1–3 in order; records
   merged into `records.json` and validated while fresh (6h).
3. Promote WA button route cells / sparks claims only on that
   evidence; owner bot-invite verified in-client before use.
