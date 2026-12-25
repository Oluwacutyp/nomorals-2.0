# WhatsApp tappable buttons — live tap checklist (wave 68)

Code-side audit/migration is done; **live proof is still owed**.
Nothing here is proven until Stephanie taps real buttons on her
phone. Plain text is acceptable ONLY as that one send's fallback
when the bridge actually refuses the tappable form — never as a
learned default, and never with a `wa_page` token in the text.

## Before tapping (bridge currency)

Wave 76: bridge currency is checked, not assumed. The pins live
in exactly two files (`bridge/package.json` for Baileys,
`bridge/gobridge/go.mod` for whatsmeow/sqlite) and Devon compares
pin vs installed vs running vs latest (npm + Go proxy radar).
Saying **"update"** runs the whole leg herself: currency check,
pin update with rollback if newer versions exist, rebuild +
`npm ci`, and a restart verdict in plain words — no commands to
paste. A bridge whose handshake whatsmeow differs from the
`go.mod` pin, an installed Baileys that differs from the
`package.json` pin, or Node below 20 all read STALE, by name.
Scripts can ask the same question with
`python -m nomorals.social.chat.whatsapp_bridge_rebuild --currency`
(exit 1 when stale or a newer pin exists); `--plain-update` is
the script form of the plain word.

1. Say "update" to Devon on the host that runs the WhatsApp
   bridge and read her verdict: "already current", "updated and
   restarted", or "updated — one restart still needed" (a rebuild
   swaps files; the running process must restart to serve them).
   If she reports the bridge is not fully current, that named
   reason is the blocker — fix that before judging buttons.
2. In WhatsApp self-chat send `/pair buttons status` — expect the form
   state to report, and no stale-bridge warning. Then send
   `/pair buttons` itself: a 3-button probe lands in self-chat;
   tap one — that tap is the first render proof. If it reports
   stale / missing capabilities (`biz_node`,
   `interactive_verbs`), the running bridge predates wave 68:
   update + restart again before judging buttons.
3. If a text preference was pinned earlier and you want buttons,
   send `/pair buttons prefer quick` (a pin is honoured on purpose).

## Tap checks (screenshot anything silent/plain/duplicated)

1. **Self-chat help:** send `/help`. Expect tappable category
   buttons (native quick-reply pages with Next/Back, or a
   "Choose" list) — NOT a plain numbered list, no `wa_page`
   text anywhere. Tap a category; expect that category's menu.
   Tap Next, then Back; expect pages to walk both ways.
2. **Group help:** in any group where Devon is present, send
   `/help`. Same expectation; tap one button and confirm Devon
   answers that tap exactly once.
3. **Small keyboard:** send a command with ≤3 actions (e.g.
   `/status` if it offers Refresh). Expect native buttons under
   the message; tap one.
4. **Media keyboard:** trigger a card/photo reply with buttons
   (e.g. an arena card). Expect buttons on the media or in the
   follow-up message — tappable either way; tap one.
5. **Edit keyboard:** trigger a progress/live-edit card that
   settles with buttons. Expect the settled card's buttons to
   tap and answer once.
6. **Exactly-once:** each tap above must produce exactly one
   reply — no duplicates, no reply to Devon's own notification,
   no phone number exposed in a quote.

## Pass / fail

- Pass: every check shows real tappable buttons, taps answer
  once, no `wa_page` token in any visible text.
- Fail: send Stephanie's screenshot + which check number +
  `/pair buttons status` output. That names the rung (stale bridge,
  pinned text, bridge degradation) without guessing.
