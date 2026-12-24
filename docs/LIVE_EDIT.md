# Live-edit streaming, per route (wave 18)

A streaming reply is shown the way its **route** allows — never by
platform guess. The same Telegram chat reached via the Bot API, an
MTProto bot session, and the userbot account has three different
edit contracts; WhatsApp's edit dies 15 minutes after the send;
web/CLI/SMS cannot edit at all. `nomorals/social/chat/live_edit.py`
owns the capability matrix (`ROUTE_CAPABILITIES`), the coalescing
`LiveEditQueue`, and `LiveEditSession`.

## Capability matrix

Evidence labels: **verified-in-code** (a seam in this repo does
it), **verified-docs** (the platform's own documentation),
**unverified-live** (no live account proved it this wave),
**not-wired-in-code** (documented, but no seam here — not claimed).

| Route | Mode | Own only | Window | Buttons on final | Evidence | Seam |
|---|---|---|---|---|---|---|
| telegram-bot | edit (+draft opt-in, DM only) | yes | — | inline markup | in-code, docs, unverified-live | `editMessageText` via queue; `send_message_draft` |
| telegram-personal | edit (+draft opt-in, DM only) | yes | — | inline markup | in-code, docs, unverified-live | same adapter class, owner-only |
| telegram (MTProto userbot) | edit | yes | unknown* | action lines in text | in-code, docs, unverified-live | Telethon `edit_message` + queue (wave 18) |
| telegram-mtproto-bot | buffer → one send | yes | — | markup (when wired) | docs, **not-wired**, unverified-live | none — bot-token session is lookup-only |
| whatsapp | edit | yes | **15 min** | interactive keyboard | in-code, docs, unverified-live | bridge edit (whatsmeow `BuildEdit` / Baileys `MESSAGE_EDIT`) |
| discord | edit | yes | — | view | in-code, docs, unverified-live | fetch + `message.edit` + queue (wave 18) |
| web | buffer → one send | — | — | none | in-code | none (append-only reply parts) |
| local (CLI) | buffer → one send | — | — | none | in-code | none (stdout, no message identity) |
| sms | buffer → one send | — | — | none | in-code, docs | none (delivered SMS cannot edit) |
| webhook | buffer → one send | — | — | none | in-code | none (append-only reply parts) |
| unknown | buffer → one send | — | — | none | unverified-live | none known; nothing assumed |

\* MTProto `messages.editMessage` is documented for **both users
and bots**, with `MESSAGE_AUTHOR_REQUIRED` (someone else's
message) and `MESSAGE_EDIT_TIME_EXPIRED` refusals — so yes, a
userbot account can edit its own messages (the doubt, answered);
Telegram publishes no window duration, so a refusal falls back.
No inline keyboard renders for a user account, so final buttons
ride as tappable action lines, exactly like userbot sends.

Bot API `sendMessageDraft` streams an ephemeral draft in
**private chats only** and must be finalized with `sendMessage`;
it is wired as an opt-in (`prefer_draft=True`), not the default,
until a live bot proves it on this account. Groups/channels use
placeholder + edits. WhatsApp's 15-minute own-message window is
from the WhatsApp Help Center; the session checks expiry before
editing and falls back instead of attempting a doomed edit.

## Session contract (`LiveEditSession` / `open_live_edit`)

1. `start()` — placeholder send (buttonless), draft, or buffer,
   per route. A refused placeholder/draft never retries in a
   loop; the final send carries the complete text.
2. `update(cumulative)` / `append(delta)` — **monotonic**: offers
   that shrink or revise the accepted text are dropped (display
   never goes backwards); `finish` text is authoritative.
   Updates **coalesce** at the route's min interval (1s on edit
   routes): only the latest text is ever edited in. A flood wait
   (`LiveEditRateLimited` with the surface's `retry_after` /
   FloodWait seconds) backs off and keeps the pending text — it
   is not a failure and never kills the stream.
3. Exactly one terminal — `finish` / `cancel` / `error`,
   idempotent. The terminal render is the **complete** text with
   buttons (**buttons only on the final**; interim ticks are
   buttonless and never derive a keyboard), landed by final edit
   or by **exactly one fallback send**. No half-edit is left as
   the answer; no duplicate final is ever sent (a WhatsApp
   revoke+resend verdict id and Telegram "message is not
   modified" both count as landed). A failed fallback is
   reported in the result, not retried into a possible duplicate.
4. A refused interim edit (deleted, window, not-own) stops the
   edit path and buffers — no hammering; the final falls back
   once.

`LiveEditQueue` gained a `final=True` submit: the terminal render
is never superseded by a stale tick, never skipped as
"identical text" (its buttons may differ), and is due
immediately (flood backoff still applies).

## Generalization (sibling hunt)

Every department already funnels through `queue_live_edit` /
`edit_progress` (runtime progress funnel, countdown, living
cards, games, proxy-lab/system and group reporters, media).
Wave 18 gave the two edit-capable routes that lacked the queue —
**Telegram userbot** and **Discord** — the same verbs, so all of
those departments stream there with no call-site change; and
`ChatAdapter` now answers both verbs with an honest no-op, so a
reporter bound on web/CLI/SMS degrades to silence until the
complete final instead of raising `AttributeError` per tick.
The matrix is test-asserted to cover the gateway
`PLATFORM_CATALOGUE` and every `platform_limits` row, aliases
included (`tgbot`/`tg`/`wa`/`twilio`/`webapp`/`console`/`cli`).

Not adopted yet (named, not hidden): the runtime's streaming
producer does not yet open `LiveEditSession` (it uses the queue
verbs directly, which now exist on every edit route).

## Live proof owed

- Telegram bot: placeholder→edits→final+buttons in DM and group;
  `sendMessageDraft` in DM (does this bot/account accept it?);
  a real 429 `retry_after` honoured.
- Telegram userbot: edit cadence on the owner's account, group
  edit of own message, FloodWait behaviour, action-line buttons
  on the final.
- WhatsApp: bridge edit inside the window with keyboard on the
  final; behaviour at/after 15 minutes (fallback send).
- Discord: own-message edit cadence + view on final under the
  user client.
- MTProto bot route: wire a send/edit seam on the bot-token
  session and prove `messages.editMessage` as the bot before
  claiming EDIT in the matrix.

## Wave 55 — old-slow regression root fix

Re-audit found the queue had regained the old shape in pieces:
one sender thread (a slow/flood-sleeping edit froze every
display), a failed/429 in-flight tick requeueing OVER a newer
pending/final item (finals eaten), tick submits resetting the
failure count (dead messages retried forever), WhatsApp's
`queue_live_edit` dropping `final=True` (the gap named above —
now forwarded), Bot API queued finals sleeping inside `_api`'s
429 retry, WhatsApp/Discord flood verdicts counted as failures,
confirm-countdown ticks dropping their buttons, slots and
command-progress finals never passing `final=True`, session +
queue throttles in series, a synchronous session final that a
queued tick could overwrite afterwards, and Discord paying
fetch+fetch+edit per tick.

Now: bounded-parallel per-message lanes (single-flight +
interval + latest-only per message, finals first), caller
sequence guard against out-of-order stale ticks, `supersede`
barrier before synchronous finals (queue the final behind an
in-flight tick if the lane will not clear), `flood_guard` so no
leg sleeps in-lane on a flood wait (queue/session own bounded
backoff), buttons carried on ticks, one spacing gate (the
queue; reporters/sessions submit immediately to a coalescing
transport), Discord message-object cache. Fake-leg proof in
`tests/test_wave55_live_edit_streaming.py`; measured: 208
submits in 0.004s, 7 displays landed at ~0.003s while a 0.8s
slow leg was still in flight, 200-tick burst coalesced to 2
sends. Live proof still owed per route above.
