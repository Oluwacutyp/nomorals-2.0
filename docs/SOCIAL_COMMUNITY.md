# Social / community — standalone round (feat/social-community)

## WhatsApp buttons: pagination, never truncation
Native reply buttons cap at 3 and list messages at 10 rows total
(Meta limits). Both bridges (Node `whatsapp-bridge.mjs`, Go
`gobridge/messages.go`) now paginate: lists ship as consecutive
≤10-row messages, native buttons as ≤3-button messages, with
continued-page bodies. The planner is
`nomorals/social/chat/button_pagination.py`.

- `NM_WA_BUTTON_PAGE_SIZE` — rows/buttons per page (clamped to the
  platform cap; unset = platform cap).
- `NM_WA_BUTTON_OVERFLOW=paginate|text` — paginate (default) or the
  old overflow-as-text-lines.
- `NM_WA_LIST_UNVERIFIED_THRESHOLD` (default 10) — unacknowledged
  list sends before the adapter degrades to copyable text lines;
  a tap resets the evidence. The native-buttons evidence loop
  (threshold 3) is unchanged.
- `buttons_style=text` renders the whole keyboard as copyable
  command lines.
- Arg-gated shop items (DJ Request, nickname, custom sticker/emoji,
  party theme vote) ask for their argument; the buyer's plain-text
  reply completes the buy. Nothing is charged before the argument.

Go bridge: source updated, **binary must be rebuilt on the host**
(`bridge/bin/`); Go tests are in `messages_test.go`.

## Moderation: one sanction ledger
`nomorals/social/chat/moderation_store.py` is the facade over
`bans.json` v2 (additive `"sanctions"` ledger). Every ban/mute/kick/
warn — manual, auto-escalation, media-lock, acceptance, flood,
brain tools (`group_warn`, `group_mute`, `group_strikes`,
`group_sanctions`; `telegram_ban`/`tgbot_*` rerouted) — records
intent → platform outcome (`ok|refused|pending`). Bans always land
in the BanList (no platform-only bans); mutes are listable local
records (`muted_until`); legacy warn counters are a derived view of
the strike spine; one ladder config (`/gsettings warns N` moves the
ladder's mute step). Flood/repeat/warned windows persist across
restart; media messages count for flood; one strike per flood
episode by default (`defense.flood_strike=episode|message`).
WhatsApp has no per-member mute: `wa_mute_mode` chooses the group's
equivalent — `delete_on_sight` (default), `admins_only`, `remove`,
`refuse`. `/modsync` shows pending/refused sanctions with retry.
JSON stores save with lock + three-way reload-merge (bot+userbot
no longer clobber each other). `escalation.on_final=clear|keep`
controls the ladder after its final step.

## Downloads: one service, every door
`nomorals/media/download_service.py` is the canonical
DownloadRequest/Result service. `/download`, `/video download`,
`/aio` (generic sites allowed; `NM_AIO_STRICT=1` restores the old
refusal), brain tools, the media pipeline, and the CLI
(`nm download <url>`, `nm video download <url>`) all delegate to it:
one want/quality/size-policy/playlist vocabulary, size caps
configurable with unlimited default (`NM_DOWNLOAD_*`), video result
buttons (720p/480p/Audio/GIF/Re-fetch). Spotify stays identify-only
in the service; the full match flow remains in chat.

## Growth: welcome quests, referrals, directory, MOTW, add-the-bot
Pure organ: `nomorals/community/group_growth.py`; settings under the
group's `growth` block (`/gsettings growth [key value]`, caps take
`unlimited`).

- `/welcomequests [claim <step>]` — six-step new-member chain
  (hello, play, help, attend, invite, regular), ordered, once-ever,
  mirrored into the quest ledger as `welcome_<step>`.
- `/referral [code <code>|top]` — personal code + per-member invite
  link; attribution from adder/invite-link/code-claim signals only;
  reward vests after the configured stay + participation
  (`invite_joined` earn lands at vesting), clawed back if the
  invitee leaves inside the clawback window.
- `/directory [search <words>|tag <tag>]` — only claimed groups that
  opted in (`/gsettings growth visibility public`) are listed;
  default visibility is `unlisted`, never published by surprise.
- `/motw` — member-of-the-week windowed standings; crowned once per
  ISO week on the group rhythm tick (quiet groups included).
- Events pay the earn table (slice 16): `/cgroup event summary` and
  the new `/cgroup event close <id> [summary]` pay the host
  `event_host` (+40) and every yes-RSVP member `event_attend` (+10)
  through the same activity seam parties use — which is what lets
  the welcome chain's "Show Up" step complete via a real event.
  Payout is idempotent per member (a retry after a partial failure
  pays only the members it missed); with no economy wired it says
  so instead of pretending it paid. Unverified members earn nothing
  (the economy's own rule) and are named in the reply.
- `/cgroup league [YYYY-QN]` / `league history` (slice 16) — the
  cross-group liveliness board: one season's standings scored from
  the signals the system already records (messages, active members,
  events/parties held, event attendance, quests, joins), on the
  economy's quarterly seasons, with movement vs the previous
  season. Weights are data (`LEAGUE_POINTS` in
  `nomorals/community/liveliness.py`), overridable per call.
- `/addbot [minimal|recommended|full]` — Telegram startgroup links
  with admin-rights presets (a request, never a grant). WhatsApp:
  add the number to the group.
- Brain parity: economy tool actions `welcome`, `referral`,
  `directory`, `motw`, `addbot`.
- Dead modules revived: `action_footers.infer_output_kind` wired as
  the adaptive-buttons fallback; `discord_qr_login` import-safe and
  callable, deps declared in the `chat` extra (cryptography,
  websocket-client, qrcode, Pillow) and named by `missing_deps()`.
