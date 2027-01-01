# Devon web — Vercel frontend

Devon's web interface, served from Vercel. Plain HTML/CSS/JS, no build step,
no framework, no dependency. It talks to Devon's HTTP API, which stays on
her own server — this page is the front, Devon is the back.

## What it is

Four views, all real, all against Devon's actual API
(`nomorals/api/server.py`):

- **Chat** — sends messages to real Devon through her web console
  (`POST /console/message`, replies drained per browser session from
  `GET /console/parts?session_id=...`, typing from
  `GET /console/typing?session_id=...`): the same partner runtime, memory,
  settings and slash commands as Telegram/WhatsApp chat, owner token
  required. The API server bridges to the bot process's console adapter;
  the console credential stays server-side and never reaches the browser.
  The transcript syncs across devices from Devon's server-side
  record; the browser session id stays per-tab in this browser.
- **Status** — `GET /health` (version, schema, uptime, providers, runtime
  beacon), `GET /ready` (database), `GET /events` (recent activity,
  auto-refreshes every 15s), `GET /tools` (what the saved token may call),
  plus links to her public pages (`/devon`, `/rules`) on the API address.
- **Browser** — `GET /browser/sessions` (owner token): Devon's live
  browser tabs in her API process as cards (session, kind, title, URL;
  only http(s) URLs become links). Runtime-process tabs stay on chat
  `/browser watch`; the card says so instead of inventing them.
- **Pairing** — `GET /pair/state` and `POST /pair/action`: every account as a
  card with its status, live toggle verdicts, WhatsApp pairing code,
  Telegram login flow (code + 2FA password), the nine personal toggles as
  switches, lifecycle buttons (start / stop / restart / remove / use), and a
  form to pair a new WhatsApp or Telegram account. Every action returns the
  fresh state, so the view re-renders from the truth in one round trip.

## What it is not

- It does **not** run Devon. She stays on her own server (EC2) with her
  database, scheduler, and bridges. Vercel is serverless and cannot host a
  persistent agent.
- Chat needs the bot process running with the web surface enabled
  (`chat.web_console_enabled`, on by default) so the API bridge can reach
  her console; if it is down or unconfigured the page says exactly that
  (`console_unreachable` / `console_not_configured`) instead of falling
  back to the raw model router. `POST /chat` still exists on the API as
  the model-router endpoint for tooling — this page no longer uses it.
- It does not use the live event stream (`GET /stream`, SSE). A browser
  `EventSource` cannot send the Bearer token the stream requires, so the
  status view polls `GET /events` instead.

## Deploy on Vercel

1. In Vercel, import this repo (`Oluwacutyp/nomorals-2.0`), branch `main`.
2. Leave **Root Directory** at the repo root (`./`). The `vercel.json` at the
   repo root points Vercel at this folder (`outputDirectory: web/vercel`) and
   sets the framework to none — no build step, the files are served as-is.
3. Deploy. The site is static; there is nothing to build.
4. Open the site, open **Settings**, and enter:
   - **Devon API address** — her API on the server she runs on, with the
     port. Example: `https://203.0.113.10:8731`. No trailing slash. The port
     is `api.port` in her settings (8731 by default).
   - **API token** — her API token (`NM_API_TOKEN`). The owner token gives
     full control of Devon.
   - **How this page reaches her API** — Direct or Vercel proxy (below).
5. Press **Test connection**. It calls `GET /live` (no token needed) and then
   `GET /health` (needs the token) and reports what it finds.

The address and token are stored in **your browser's localStorage only** and
never written into the repo. Where the token travels depends on the mode:
Direct sends it browser -> Devon's API; Vercel proxy sends it browser ->
this site's Vercel edge -> Devon's API (the rewrite forwards the
Authorization header), so the token transits Vercel infrastructure --
only use proxy mode on a deployment you trust and control. Anyone holding
the token runs Devon, so do not
share the browser profile you save it in. If the site itself must not be
public, add Vercel's password protection to the project.

## How the page reaches her API — two modes

**Direct (default).** The browser calls her API address straight. This is the
clean architecture. It needs her API to allow this site's origin — see
**CORS** below. Until CORS is set, the browser blocks the calls and the page
says so (it names CORS as the likely cause).

**Vercel proxy.** The browser calls this same site under `/api/…` and the
shipped edge middleware (`middleware.js` at the repo root) rewrites it to her
API, server to server. The browser never talks to her API directly, so no
CORS is needed and nothing on her server has to change. The site operator
sets one environment variable on the Vercel project and redeploys:

```
DEVON_API_ORIGIN=https://her-real-api-host:8731
```

Then pick **Vercel proxy** in Settings — no API address is needed there (the
middleware decides where the calls go), and the mode can be saved before a
token is entered; the token still comes from Settings, is needed for
health/chat/pairing, and transits the Vercel edge (token-transit note
above). If `DEVON_API_ORIGIN` is unset or invalid, `/api/...` answers
`503` JSON (`proxy_not_configured`) naming the missing setting instead of
a silent 404, and the page surfaces that verdict in the connection bar
and in Settings' Test-connection result -- an operator setup gap, not
Devon being down.

## CORS — what her API needs (Direct mode)

Direct mode needs her API to send `Access-Control-Allow-Origin` for this
site's address. Her API server supports it — but read this carefully,
because the setting is **not wired up yet**:

- The server has the switch: `cors_origins` on `APIServer`
  (`nomorals/api/server.py:396`, echoed at `:1194-1225`, preflight handled
  at `:1596-1617`). When set, it echoes a matching origin and answers
  `OPTIONS` preflights with `Access-Control-Allow-Methods` and
  `Access-Control-Allow-Headers: Authorization, Content-Type, X-Request-ID`.
- The config field exists: `api.cors_origins` (`nomorals/core/config.py:709`,
  default `"*"`).
- **But nothing passes it through.** `serve()` (`nomorals/api/server.py:1642`)
  does not pass `cors_origins` to `APIServer`, `nm serve`
  (`nomorals/cmdline/commands/serve.py`) does not pass it either, and there
  is no `NM_API_CORS_*` environment variable. On a stock `nm serve` run,
  CORS is **off** and the config field is dead. Setting `api.cors_origins`
  alone changes nothing today.

The fix is one small wiring change on her server (a follow-up, not part of
this frontend — this lane may not modify the API server): pass the config
through in `serve()`, e.g.

```python
api = APIServer(
    context,
    token=token or context.settings.api.token,
    principals=principals,
    max_body_bytes=max_body_bytes,
    cors_origins=[o.strip() for o in
                  (context.settings.api.cors_origins or "").split(",")
                  if o.strip()],
)
```

Then set `api.cors_origins` to this site's address — e.g.
`https://devon-web.vercel.app` (strict, recommended) — or leave the default
`"*"` (any origin may call; the Bearer token is still required for every
route except `/live`, so an unknown site still cannot act without it).
Restart her API after the change.

Until that wiring lands, **use Vercel proxy mode** — it works with no change
on her server, once `DEVON_API_ORIGIN` is set on the Vercel project.

## Her server must be reachable

Whichever mode you use, her API has to be reachable from the internet: the
API port (`api.port`, 8731 by default) must be open in the server's firewall
/ security group, and the address you enter must be one the browser (Direct)
or Vercel's edge (proxy) can reach. If the API only listens on loopback
(`127.0.0.1`), neither mode can reach it — it must listen on `0.0.0.0` (her
settings default) with the port open.

## Files

- `index.html` — the page: Chat / Status / Browser / Pairing views + Settings.
- `app.js` — the API client and all view logic. No dependency.
- `styles.css` — vanilla CSS, no build step.
- `README.md` — this file.
- `../vercel.json` (repo root) — `outputDirectory: web/vercel`,
  `framework: null`, `cleanUrls: true`.
- `../middleware.js` (repo root) — the proxy rewrite: `/api/…` →
  `DEVON_API_ORIGIN`, or an honest `503` when that env var is unset.

## Endpoints used (all real — read from `nomorals/api/server.py`)

| Call | Route | Auth | What for |
|---|---|---|---|
| `GET /live` | server.py:568 | none (public) | Is anything answering? |
| `GET /health` | server.py:622 | token | Version, schema, uptime, providers, runtime beacon |
| `GET /ready` | server.py:607 | token | Database answers? |
| `POST /console/message` | server.py (web-real-entry) | owner only | Message real Devon via the console runtime |
| `GET /console/parts?session_id=` | server.py (web-session-parts) | owner only | Drain this browser session's Devon reply parts (own cursor) |
| `GET /console/typing?session_id=` | server.py (web-session-parts) | owner only | Devon typing state |
| `GET /console/transcript?after=&limit=` | server.py (web-transcript-sync) | owner only | Synced transcript past a seq cursor |
| `POST /console/transcript/import` | server.py (web-transcript-sync) | owner only | Merge pre-sync local history, deduped by entry id |
| `POST /console/transcript/clear` | server.py (web-transcript-sync) | owner only | Clear the synced transcript everywhere |
| `GET /events` | server.py:823 | `DB_READ` | Recent activity (polled) |
| `GET /tools` | server.py:685 | token (filtered to grant) | Tools the token may call |
| `GET /browser/sessions` | server.py (ux-session1) | `SYS_CONFIG` (owner) | Live browser session cards |
| `GET /pair/state` | server.py:1145 | `SYS_CONFIG` (owner) | Pairing pool state |
| `POST /pair/action` | server.py:1157 | `SYS_CONFIG` (owner) | Pairing actions |

Pairing actions (`nomorals/social/pairing_web.py:238`): `pair_whatsapp`
`{number, label}`, `pair_telegram` `{number, label}`, `tgcode` `{id, code}`,
`tgpass` `{id, password}`, `start` / `stop` / `restart` / `remove` / `use`
`{id}`, `toggle` `{id, name, on}`. Every action returns the fresh state.

Chat flow: `POST /console/message {text, session_id, attachments?,
reply_to?}` returns `{ok, chat: "web:console", entry_id, seq, media?,
attachments?, reply_to?, quote?}` once the runtime has the turn.
Every synced entry carries a Reply button: replying quotes that
entry (pending-reply bar above the composer, cancellable) and sends
only its id as `reply_to` — the server resolves the quote snapshot
from its synced transcript, stamps Devon's runtime message with it,
and records it on the synced entry so other devices render the
quote; an id that no longer resolves (cleared/aged out) refuses the
send in words instead of fabricating quoted words. The composer attaches
up to ten photos/files/voice notes per message (Attach button,
clipboard paste, or drag-and-drop onto the composer — all three
feed the same picks, every file attached or refused in words
naming it, text paste untouched; multi-pick with per-file remove; audio can be flagged as a voice
note per file; Record voice captures one in-browser with
MediaRecorder -- preview/cancel/re-record before send, 5:00 and the
20 MB cap enforced while recording, unsupported browser / denied
microphone said in words -- and rides alongside picks) as
`attachments: [{name, mime, data_b64, voice?}]` with `text` as the
caption — text may be empty. Uploads are capped at 20 MB decoded
each / 50 MB total and the batch is atomic: one bad file refuses
the whole message naming it, picks stay for removal, nothing is
silently dropped.
type-validated server-side (HTML/SVG downgrade to opaque
documents), stored under an opaque id in the same media registry
as media replies, and recorded in the synced transcript so other
devices render the same attachments; a refused upload stays
labelled undelivered here and records nothing server-side; replies are
captured parts drained by polling
`GET /console/parts?session_id=...` — capture is a bounded log and each
browser session drains from its own cursor, so concurrent tabs each
receive the complete reply stream exactly once instead of splitting
parts; parts that expire before a tab reads them come back as
`dropped` and the UI says so. `GET /console/typing?session_id=...`
drives the typing line. The session id is per-tab (`sessionStorage`).
The transcript syncs: the console adapter records every owner message
and reply part server-side, and this page merges
`GET /console/transcript?after=&limit=` by stable entry id (live parts
carry the same tags, so nothing renders twice; parts still drain per
tab). Pre-sync local history imports once via
`POST /console/transcript/import`, deduped server-side; undelivered
sends never import and stay local, labelled. Clear is explicit:
"Clear this browser" hides synced history here only (a local floor
sync respects), "Clear everywhere"
(`POST /console/transcript/clear`) removes the synced copy for all
devices; Devon's memory and session are untouched either way. Bridge failures are
distinct honest codes — `console_not_configured`, `console_misconfigured`,
`console_unreachable`, `console_auth_failed`, `console_upstream_error` —
and a failed send stays visible in the transcript labelled undelivered.
The console adapter also serves its own page at `GET /` / `GET /console`
on the console port for same-host use (token entered into the page, sent
as a header, never in the URL). Auth is header-only on every console,
webhook and bridge surface: a legacy `?token=` in the URL is refused
with code `token_in_query` and a migration hint, even next to a valid
header — move the credential into `Authorization: Bearer` (bridge),
`X-Console-Token` (console) or `X-Webhook-Token` (webhook).
The chat view also searches the transcript kept in this browser (synced entries included) over text, captions and file names, with highlighted matches and Prev/Next jump; the status line states the retained-window limit plainly.

## Honest limits

- The page cannot reach her API at all until either CORS is wired (Direct)
  or `DEVON_API_ORIGIN` is set (proxy). Both are documented above; neither
  is faked — if the connection is not set up, the page says so and names the
  cause instead of showing a spinner forever.
- Chat is the full runtime on the `web:console` operator seat: slash
  commands, memory and settings apply. Reply capture is per-session:
  concurrent tabs each drain their own cursor over the bounded parts
  log (500 parts retained, sessions capped and idle-expired), so no
  tab steals another's reply; a tab opened after a reply landed gets
  no replay, and expired parts are reported as dropped, not lost
  silently. Media replies render for real: images inline, audio and
  video playable, other files as download links. The part carries an
  opaque id only (server paths are never leaked); in proxy mode a
  service worker (`media-sw.js`, token in worker memory only) adds
  the owner Authorization header to the media element's own range
  requests so audio/video stream progressively and seek natively,
  and in direct mode bytes are fetched from `GET /console/media`
  as a blob with the header — never a token in a URL either way. Media is bounded (25 MB, 128 items,
  1 h TTL by default); expired or oversized media renders an honest
  unavailable note, and view-once media is refused on web.
- The status view polls; it is not a live stream (see "What it is not").
- The token is stored in the browser. That is the standard approach for a
  personal dashboard, but it means anyone with access to that browser
  profile holds the owner token. Use a private profile and do not share it.

Tapping a transcript image opens a full-screen lightbox over every
image in the retained transcript (caption, counter, prev/next,
download, Esc/backdrop close, arrow keys). Bytes are re-fetched with
the owner header into a blob URL — no credential in any URL — and an
expired image says so in the viewer instead of showing a broken frame.
