# Exactly-once claim-delivery audit (wave 56, builders D+F)

Simulated proof, fake legs only. Test file:
`tests/test_wave56_exactly_once_audit.py` — **61 tests, all
passing**. The audit (builder D) found six bugs, D1–D6 in §4,
each first pinned `xfail(strict=True)` and verified to fail as an
assertion on the documented shape via `--runxfail`, not as an
error; builder F root-fixed all six in product code in the same
wave and flipped the markers to plain regression tests (§4
records each resolution).

Verify:

```sh
env -i HOME=/tmp/w56d NM_HOME=/tmp/w56d/nm PYTHONDONTWRITEBYTECODE=1 \
  ~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  tests/test_wave56_exactly_once_audit.py -q
```

## 1. Routes audited

| Route | Surface name | Personal copy? | Group copy? | Audited via |
|---|---|---|---|---|
| Telegram personal bot | `telegram-personal` | preferred winner | aggregate only | ledger `deliver_once`, gateway, route-router (`tg-bot-api-personal`) |
| Telegram public bot | `telegram-bot` | yes, if started; else pending queue | aggregate + Start-bot door | ledger, gateway, economy tick, pending queue |
| Telegram userbot (own account) | `telegram` | last-resort DM surface; **never bulk-DM** | aggregate only | ledger, gateway inbound echo, economy tick |
| Telegram group | `telegram-bot:-100…` etc. | **never** | one aggregate summary, claimed per group | `claim_group_summary`, economy tick |
| WhatsApp self / DM | `whatsapp` (`…@s.whatsapp.net`) | yes (own-account surface) | — | ledger, gateway inbound echo |
| WhatsApp group | `whatsapp:…@g.us` | **never** (D1, resolved) | one aggregate + Start link; **never bulk-DM members** | economy tick, gateway redaction |
| Discord | `discord` | yes | aggregate (D4, resolved) | ledger, gateway, route-router (`discord-gateway`) |
| Web | `web` | yes | — | ledger, gateway, route-router (`web-console`) |

Discord and web are present in `DEFAULT_SURFACE_PREFERENCE` and in
`route_router.default_routes()`, so they are inside the contract,
not hypothetical. Route-router layer also audited per platform
(telegram / whatsapp / discord / web): mandatory `dedupe_key`, one
send per key, distinct keys deliver, failover only on retryable
actual failure, definitive refusal and delivery-unknown never fail
over, uncertain keys refuse a second send until reconciled.

## 2. Machinery (where the guarantee lives)

- `nomorals/social/chat/notification_ledger.py` — the choke point.
  Canonical identity `(person_key, event_key)`; `event_key` is
  `id:<producer event_id>` or `fp:<content fingerprint>` inside a
  600s window. Atomic `INSERT … ON CONFLICT DO NOTHING` claim;
  CAS transitions for failover (`failed → claimed`, once), lease
  takeover (120s default; economy claims use 900s), exhausted
  backoff (60s), fingerprint-window expiry. `deliver_once` ranks
  surfaces by owner preference, refuses group personal copies
  (Telegram negative ids and WhatsApp `@g.us`/`@newsletter`/
  `@broadcast` JIDs — D1), one failover on real failure,
  delivery-unknown withholds failover. Destination scopes are
  platform-scoped (`destination_scope`: telegram-family views
  fold, other platforms keep their namespace — D3/D4).
  Pending queue (`notification_pending`) for Start-bot delivery,
  with per-event lines stored for partial-suppression rendering
  (D6) and expired-card revival on re-queue (D5).
  `is_own_system_notification` + `redact_phones`.
- `nomorals/agents/notifier.py` `_deliver` — ranks targets, refuses
  group personal copies, claims before sending, skipped/unavailable
  surfaces consume neither claim nor failover.
- `nomorals/community/economy_jobs.py` — per-event claims under
  `economy:<group_scope>:<person>`, tick election, own-account
  surfaces never bulk-DM (pending + aggregate + Start deep link),
  bot-not-started queues pending **without** a failover mark,
  phone-shaped labels never ride cards.
- `nomorals/social/chat/gateway.py` — inbound own-notification
  filter (all surfaces, owner-command slash exemption), outbound
  guard claiming on `notification_event_id` when present, else
  content fingerprint (D2), at a platform-scoped destination
  (D3), + phone redaction at the system-send boundary.
- `nomorals/social/chat/route_router.py` — route-level dedupe
  ledger (SQLite, cross-process) under the surfaces.

## 3. Proven (passing tests)

- **One copy total.** All six DM surfaces + TG group offered one
  claim event → exactly one delivery, on `telegram-personal`;
  group skipped, rest `already-delivered`. Parametrized: whichever
  surface wins first, replay passes (fresh ledger instance on the
  same file = another process) on every surface send nothing, ×3
  retries.
- **Concurrent election.** 16 threads / separate ledger instances
  on one file → 1 winner, 15 `in_flight`. 6 real OS processes
  (fork, barrier-synchronized) → 1 winner. Slow in-flight winner +
  retry pass → retry suppressed, zero sends. Failover race after a
  real failure → exactly one failover claimant, marked `failover`.
- **Distinct events not dropped.** Different person / different
  event id (identical text) / different time bucket all deliver.
  Fingerprint identity: different content, different person, and
  same content after the 600s window all deliver; identical content
  inside the window is one event. Distinct group summaries deliver.
  Distinct pending cards queue; re-queue of the same event set is
  one card.
- **Failover once, only on actual failure.** Preferred failure →
  exactly one failover success, remaining surfaces untouched. Two
  failures → no third surface; immediate retry exhausted; after
  backoff a fresh pass delivers once, then replays suppress.
  Skipped group candidate does not consume the failover.
  Delivery-unknown (timeout) withholds failover; retry inside the
  lease suppressed; one takeover after lease expiry. Exceptions
  count as actual failure, failover still exactly once.
- **Own/system notifications never answered.** Meta stamps, system
  origins, rendered sparks-card shapes (incl. styled stamp),
  failure/pulse banners, Devon-replying-to-own-card quoted echo,
  and unstamped ledger-fingerprint echoes are all recognised;
  human words about sparks, human quoting the card with a question,
  and owner slash commands stay conversation. Gateway-level: echoes
  on telegram userbot, WhatsApp self-chat, both TG bots, Discord
  bot and web never reach the brain (6/6 ignored); a human turn on
  the same gateway still dispatches.
- **No phone numbers in a group.** `redact_phones` covers
  `+234 802…`, `+234 (802)…`, `0802.222…`, `…@s.whatsapp.net`,
  `…@lid` while leaving amounts/streaks intact. Gateway system
  sends to a TG group and a WA group arrive redacted. Pending
  cards are redacted at rest. Economy group summaries carry no
  phone, including phone-shaped member labels.
- **No userbot bulk DM.** WA group and TG userbot group ticks:
  zero member DMs, one aggregate summary with Start-bot door,
  every personal card queued pending, repeat tick re-sends nothing.
  Public-bot-not-started: cards queue with **no failover mark**
  (the mark is how the userbot used to get copies); Start delivers
  each card exactly once; second Start and a post-Start tick send
  nothing; the other member's card still waits for their Start.
  Start-delivery send failure keeps the card queued and releases
  event claims; next Start delivers once.

## 4. Bugs found — all resolved (builder F, same wave)

Each bug below was pinned `xfail(strict=True)` by the audit and
is now a passing regression test in §10 of the test file. The
original finding is kept as history; **Resolved** records the
root fix that landed.

### D1 — WhatsApp group can receive the personal copy (high) — resolved

`is_group_chat_id` (`notification_ledger.py`) only recognises
negative Telegram ids (or an explicit `kind`, which neither
`deliver_once` nor `Notifier._deliver` passes). A WA group JID
`120363…@g.us` (and `@newsletter`) reads as a DM, so when it is the
only/winning candidate the **personal** copy lands in the group —
the exact 2026-12-23 leak shape, on the WA surface. Proven:
`deliver_once` with only `[("whatsapp", "whatsapp:…@g.us", …)]`
delivers. **Resolved:** `is_group_chat_id` recognises the WA
room/feed JID suffixes (`@g.us`, `@newsletter`, `@broadcast`) —
shape wins over a mislabelled `kind="dm"`, and a full
`platform:id` chat key is accepted — so `deliver_once` and
`Notifier._deliver` (same predicate) refuse the personal copy.
Ambiguous positive ids (Discord channel vs DM) still need the
caller's explicit `kind`, which the predicate honours.

### D2 — Gateway guard drops distinct events with identical text (high) — resolved

`ChatGateway.send` claims outbound system sends by content
fingerprint scoped to chat id and **ignores
`notification_event_id`**. Two distinct events with identical
rendered text to the same chat inside the window (900s for
sparks/economy/mining) collapse: the second returns
`ok=True, message_id="deduped:…"`, and the notifier marks that
distinct event delivered. A real claim is silently dropped while
recorded as delivered. **Resolved:** `ChatGateway.send` passes
`notification_event_id` to `claim_outbound`, which claims on
that event identity (`id:…`, or a producer `fp:…` key as-is)
instead of the text fingerprint; the fingerprint is still
stored for inbound-echo recognition and remains the guard for
unstamped sends and quoted re-sends. Same event re-sent still
dedupes; distinct events with identical text both deliver.

### D3 — Gateway outbound scope collides across platforms (medium) — resolved

The scope is the bare `chat_id` with the surface stripped for
**all** platforms, so `discord:111` and `telegram-personal:111`
(and `web:111`) are the same destination: a distinct delivery to a
different platform namespace is suppressed as a duplicate. Surface
stripping is only correct inside the Telegram family
(personal/public/userbot views of one chat). **Resolved:** the
shared `destination_scope(platform, chat_id)` helper folds only
telegram-family surfaces into `telegram:<id>` (WhatsApp aliases
fold to `whatsapp:`, DM JIDs canonicalise to phone digits,
group JIDs keep their suffix); discord/web/whatsapp keep their
platform in the scope. The gateway scopes by it, and
`claim_outbound` scopes a bare scope by its surface, so the
ledger API itself cannot collide across platforms.

### D4 — Group-summary scope collides across platforms (medium) — resolved

`claim_group_summary` strips the surface to the bare group id, so
Telegram group `999` and Discord channel `999` share one summary
scope; the second distinct group's summary is suppressed as
`already_delivered`. `economy_jobs` mitigates by embedding the
platform in its event id, but the ledger API itself does not.
**Resolved:** `claim_group_summary` scopes by
`destination_scope` (platform from the group key, else the
surface) — telegram-family views of one group still elect one
summary; a Discord channel `999` is a distinct group.

### D5 — Expired pending card can never be re-queued (medium) — resolved

`queue_pending` upserts with `… ON CONFLICT DO UPDATE … WHERE
state='pending'`. Re-queueing the same (person, group, event set)
after the card **expired** returns the pending id but leaves the
row expired: `pending_count` stays 0, the card is silently lost
although it was never delivered. (Re-queue after *delivery*
correctly stays delivered.) **Resolved:** the upsert revives
`pending` **and** `expired` rows (`state='pending'`, fresh
expiry/created, updated text/buttons/dm_id/event lines);
delivered rows still never revive.

### D6 — Pending aggregate card re-delivers already-delivered lines (low) — resolved

`deliver_pending_sparks` sends the whole queued card when *some*
of its events were already delivered elsewhere; only the
all-suppressed case retires the card. The already-delivered
event's line rides again inside the aggregate text (the card is
stored opaque; per-event lines are not kept). **Resolved:**
`queue_pending` stores per-event lines (`event_lines`: line,
section, buttons per event, plus header/footer furniture;
`economy_jobs` wires its auto/nudge lines and buttons through),
and `deliver_pending_sparks` renders **only the undelivered
lines** with only their buttons on partial suppression. A
legacy opaque card with no per-event lines is held (claims
released, counted `held`) rather than re-sent whole, until a
producer re-queue supplies lines or its events become claimable
together; all-delivered retires the card, all-in-flight holds
it for the next Start.

## 5. Named bounds (by design — pinned so they stay named)

- **Ledger unavailable = fail-open.** If dedupe storage breaks,
  `claim()` returns `claimed=True, reason="ledger_unavailable"`,
  token `""`: an alert is never lost to broken dedupe, and
  exactly-once is explicitly not promised in that state. Any
  surface that must never duplicate should check the reason.
- **Lease takeover can duplicate an uncertain send.** A claim whose
  sender died (or whose delivery was unknown) may be taken over
  after the lease (120s default, 900s economy). If the first send
  actually landed, the takeover is a second copy — this is the
  reconciliation bound, mitigated by delivery-unknown withholding
  failover until lease expiry and by token-checked
  `mark_delivered` (a stale claimant cannot overwrite the winner;
  proven).
- **Fingerprint identity is content identity.** Without a producer
  `event_id`, identical rendered content for one person inside
  600s is one event by definition — producers of repeatable
  identical notifications must supply event ids (the gateway now
  honours them, D2 resolved).
- **Route-router failover is per-route, notification failover is
  once.** The router may walk several routes of one platform on
  retryable failure under one dedupe key; the notification ledger
  above it allows preferred + one failover surface per pass. The
  layers compose because the router key makes route retries
  idempotent, but a sender that bypasses the dedupe key bypasses
  the guarantee — the key is mandatory for that reason.

## 6. Integrator checklist

1. ~~Fix D1–D6 in product code; remove each `xfail` marker as its
   fix lands.~~ Done by builder F (wave 56): D2+D3 landed as one
   gateway/ledger change (event-id claim key + platform-scoped
   destination), D1+D4 share the `destination_scope` /
   `platform_family` family-folding helper, D5 revives expired
   pending rows, D6 stores per-event lines and renders only
   undelivered lines. All 61 audit tests pass, markers removed.
2. Live proof still owed with Stephanie (unchanged by this audit):
   WA/TG taps, sparks exactly-once on real surfaces, Start-bot
   pending delivery on a real unstarted member. This audit is
   simulated proof over fake legs only.
