# Browser takeover — Devon Browser

Devon drives a real Chromium tab; the owner can take it over — and
now the owner can start one too. This is the standalone doc for the
takeover system: the session model, the live view, the control
handoff, and what is (and is not) verified.

## The two directions

| | Agent-initiated | User-initiated |
|---|---|---|
| Starts with | a wall (Cloudflare/login/CAPTCHA) during a run, or `/browser takeover <url>` / `/browser run <url>` | `/browser start [url]` — the owner opens the agent's browser |
| Who drives first | Devon, until she is stuck | The owner, from the first second |
| Hand-over | owner taps Done (or the link expires) | owner taps 🤖 Hand to Devon in the page, or `/browser give <session> [goal]` |
| Take-over | `/browser takeover <session>` | `/browser takeover <session>` (same verb) |

Both directions ride the same machinery: one `TakeoverManager`
(`nomorals/browser/takeover.py`), one Node frame server
(`nomorals/browser/takeover-node/server.js`), one grant model.

## Session model

A session is a live rendered (Playwright Chromium) tab plus a
record of who holds it. The record lives in
`nomorals/browser/user_sessions.py` (`UserSessionStore`, JSON in
`data/browser-sessions/`):

- `started_by`: `"owner"` (`/browser start`) — `"agent"` reserved.
- `control`: `"owner"` (you are driving) / `"agent"` (Devon is
  driving as a `/browser run` job) / `"idle"` (tab open, nobody
  driving — it waits, it is never reaped by a timer).
- `status`: `"live"` / `"closed"`. Closing is explicit
  (`/browser close`); there is **no cap** on the number of
  sessions.

Every control transition is audited
(`data/browser-sessions/sessions-audit.jsonl`).

## Chat commands (all owner-only)

```
/browser start [url]          open the browser for YOU to drive
                              (no URL = blank tab; navigate from
                              the page's address bar)
/browser start [url] proxy <ref> browser <name> [profile <id>]
                              with a pool proxy / engine
/browser sessions             your sessions + live tabs, who
                              holds control now
/browser proxies              the active proxy pool
/browser proxies refresh      re-scrape + re-test the pool
/browser proxy <session> <proxy|direct>
                              switch proxy mid-session
/browser browser <session> <name> [profile <id>]
                              switch engine mid-session
/browser give <session> [goal] hand a session to Devon
/browser close <session>      close the session's tab + record
/browser takeover [url]       takeover sessions — status / open
/browser takeover <session>   take over a live session yourself
/browser run <url> [goal]     Devon drives a live tab (job)
/browser run status [job]     job progress
/browser watch [session]      attach a live view (screenshots)
/browser unwatch              detach the live view
/browser devon                          Devon's browser status
/browser devon start [url]              open Devon's browser
/browser devon profiles                 her profiles (incl. claimed vendor ones)
/browser devon profile create <name> [preset <p>] [proxy <url>] [browser <engine>]
                                        new Devon profile (or claim a vendor one)
/browser devon profile delete <name>    delete one of her profiles
/browser devon profile claim <engine> <vendor-profile-id> [name <name>]
                                        claim an existing vendor profile as hers
/browser devon profile list             same as /browser devon profiles
/takeover [url|<session>]     same as /browser takeover
```

## Proxy + browser, per session

Proxy selection comes from the system's active proxy pool — the
pool the proxy lab feeds with scraped-and-proven proxies
(`nomorals/connectors/proxypool.py`, `nomorals/tools/proxylab.py`).
`/browser proxies` lists them (masked endpoints + health + tier);
`/browser start <url> proxy <ref>` and `/browser proxy <session>
<ref>` pick one by id, endpoint substring, or full URL
(`direct` = no proxy). The choice is per-session and switchable
at any time, including mid-session — never a constant/sticky
binding. Many sessions may share one proxy, or each have their
own; there is no cap on concurrent sessions.

Switching relaunches the tab: Playwright sets proxy (and engine)
at browser launch, so a running Chromium cannot change them.
The new tab opens first (same per-session service name, so
cookies/storage carry; same URL, so the owner lands back where
they were), the old tab closes only once the new one loads, and
a fresh takeover grant (new link) is issued. A failed switch
never loses the session — the old tab stays put.

The same one-tap switch lives in the viewer itself: a switcher
row under the address bar (browser select, proxy select, profile
id for external engines, 🔀 Switch). It asks Python for its
options (`GET /options`: engines with live availability, healthy
pool proxies, the last-used suggestion) and applies the switch
(`POST /switch`, 60 s timeout — a profile relaunch takes
seconds), then redirects to the new grant link. Run/wall grants
have no switchable session behind them, so the row hides itself
there. The page also polls `/state` every 5 s so the address bar
and control badge stay live when the page moves without the
owner touching it (Devon driving, or a navigation inside the
vendor browser itself).

Engines (`nomorals/browser/engines.py`): `chromium` is what Devon
drives herself (Playwright, stealth on). The anti-detect apps
are real drivers now, not probes: `adspower` (local API
`local.adspower.net:50325`, Bearer API key, `data.ws.puppeteer`),
`dolphin` (`localhost:3001`, login-with-token once, then
`automation.port` + `wsEndpoint`), `octo` (`localhost:58888`,
`ws_endpoint`, `/api` → `/api/v1` path fallback), `kameleo`
(`localhost:5050`, per-profile `ws://…/playwright/{id}`),
`multilogin` (launcher, `data.port`). `gologin` is SDK-only by
design — no local REST API exists to drive it, so start goes
through the first-party `pygologin` SDK (`GoLogin.start()` →
debugger address → `/json/version` for the CDP endpoint); if the
SDK is not installed or the app is not running it refuses
honestly. Each external engine is probed live against its local
API and refused honestly when the app is not running on this
box; a switch to one needs `profile <id>` (the vendor profile
to start — profiles are started, never created here, except
AdsPower: profile *creation* is wired and verified there, see
Devon's browser below).

Proxy re-point matrix (stop → re-point the stored proxy → start;
no vendor moves a proxy on a live profile):

| engine | re-point | notes |
|---|---|---|
| adspower | API (`POST /api/v1/user/update`) | port is a STRING; direct = `proxy_soft: "noproxy"` |
| octo | API (cloud: `POST /proxies` → `PATCH /profiles/{uuid}`) | each switch saves one Proxy Manager entry |
| kameleo | API (`PUT /profiles/{id}`) | shape from the official SDK; verify live |
| dolphin | manual | app: tick profile → Change Proxy (paid plans) |
| multilogin | manual | Profile Partial Update API not verified well enough to code |
| gologin | SDK | not wired |

Where re-point is manual, a named proxy is refused honestly
with the manual steps (start) or the switch still happens on
the new profile's stored proxy with a warning (browser switch);
a last-used proxy that cannot be applied is dropped with a note
instead of refusing a start the user asked for with no proxy
arg. The session record carries `current_browser` /
`current_proxy` as mutable values plus `last_used_*` as a
suggestion only — nothing here is a sticky binding.

What the user must provide on their box, per vendor: an account
+ paid plan + the desktop app installed and logged in + an API
key/token + profiles + a proxy list. The proxy provider account
is separate — AdsPower, Dolphin and Kameleo sell no proxies.
Octo's API gate is €79/mo (no free plan); AdsPower's is $9/mo;
Dolphin's $10/mo; Kameleo's free tier includes the Local API
(2 concurrent browsers, 300 min/mo pooled) — the zero-cost dev
backend. GoLogin's gate ($9 vs $39/mo) is still unresolved.

`/browser give` hands Devon the **same live tab** — no second tab,
no lost state or cookies. One tab, one control holder at a time:
the owner's tab runs on a dedicated owner thread
(`nomorals/browser/shared_tab.py`, `SharedTab`); the owner drives
it through the viewer, Devon drives it through a marshalled proxy
when she holds the lease, and a handover record logs every
owner → agent → owner pass. When Devon finishes, the tab parks
idle; the owner takes it back with `/browser takeover <session>`
and finds it exactly where she left it. The same-tab give works
for the owner's Chromium tabs and for Devon's own browser; for an
external (vendor) tab, give re-attaches over CDP to the same
profile's live page instead of starting a new one.

## Devon's browser — the headline piece

Devon has her OWN browser, built into this system on the
Playwright/Chromium base with an anti-detect profile layer —
not Octo itself, and not a profile inside the user's Octo,
GoLogin or Multilogin. It is named everywhere as "Devon's
browser" (🤖 Devon's browser badge in the viewer, `browser:
devon` in session records) and is never mixed with the user's
browsers: her own profiles, fingerprints, proxies, sessions,
storage state, downloads, and cookie estate
(`data/devon-browser/`, own `cookies.sqlite3`), separate from
the user's (`data/browser-service/`, the home estate).

- **Profiles** (`nomorals/browser/devon_browser.py`,
  `DevonBrowserStore`, JSON + audit jsonl, no cap):
  `devon-main` exists by default; `/browser devon profile
  create <name> [preset <p>] [proxy <url>]` adds more.
  Presets: `windows-chrome`, `macos-chrome`, `linux-chrome`,
  `android-chrome`.
- **Fingerprint management**: deterministic per preset + seed
  (Chrome majors 131–133, viewport jitter, locale/timezone)
  plus a seeded canvas-noise init script (mulberry32, ±1 per
  channel on ~2% of pixels). What is NOT built: WebGL renderer
  and audio fingerprint spoofing — recorded as a gap below.
- **Proxy support**: a profile carries its own proxy URL
  (masked in every reply and in `store.describe()` — secrets
  are never shown in chat or logs); per-session switching works
  the same as the user's browsers.
- **Session handling**: Devon opens tabs on her own service
  (`mission_id="devon-browser"`), the user can see them
  (`/browser devon`, `/browser sessions`) and take them over
  (`/browser takeover <session>` — same-tab, same lease rules).
  Her sessions are listed distinctly from the user's.
- **Vendor profiles inside her browser**: where an engine only
  supports profiles inside one app, Devon's separation there
  is a separate CLAIMED profile set, never the user's
  profiles. `/browser devon profile claim <engine>
  <vendor-profile-id>` marks an existing vendor profile as
  hers; only claimed profiles are drivable as Devon
  (`is_devon_vendor_profile` is checked at drive time).
  Creation is wired only where verified: **AdsPower**
  (`POST /api/v1/user/create`, verified against two
  independent sources) — create there also claims the new
  profile as hers. Dolphin creation is a cloud-API flow and
  was not verified well enough to code; Octo, Kameleo and
  Multilogin creation refuse honestly with manual steps +
  the claim path; GoLogin creation needs the cloud SDK and is
  a gap. Attaching to a claimed vendor profile re-uses the
  same CDP attach path as the user's engines and never stops
  the vendor profile on disconnect.

A full Chromium fork is out of scope for this round: Devon's
browser is Playwright/Chromium + the anti-detect profile
layer, which is the real working browser — no part of it is
faked. Where a vendor app is not running, everything refuses
honestly; nothing pretends to drive.

## The live view (takeover page)

The Node server streams the tab over CDP screencast (a real video
stream — no polling, no per-second screenshots) and serves a real
browser viewer, phone-first:

- **Session bar**: session name, who holds control (👤 you /
  🤖 Devon / 💤 idle), link-expiry countdown, and the route
  (engine + proxy, e.g. `chromium via direct`).
- **"Needs you" banner**: when Devon hit a wall, the reason
  (Cloudflare challenge, login, 2FA, …) and the time she asked.
- **Address bar**: back / forward / reload / Go. Type a bare
  host and it gains `https://`.
- **Stream**: tap to click, scroll with the wheel. Zoom − / 100% / +.
- **Switcher row**: browser + proxy selects, profile id for
  external engines, 🔀 Switch — one tap, mid-session, new link.
  Unavailable engines are shown disabled with the reason.
- **Toolbar**: 📸 Screenshot (downloads a PNG), 📝 Page text,
  🔍 Find (opens the page's own find bar, Ctrl+F).
- **Type row**: Send text / Enter / Tab into the focused field.
- **🤖 Hand to Devon**: optional goal, then the page closes and
  Devon takes the SAME tab. **✅ Done — park it**: the tab stays
  open, idle, until you come back.
- **Multi-tab strip**: every page target in the browser, switch /
  open / close from the viewer (the screencast follows the active
  tab; a static page — e.g. `about:blank` — sends no frames until
  something repaints, which is Chrome's damage-based screencast,
  not a broken stream).
- **⬇ Downloads**: the session's download list plus one-tap
  file serve (basename-confined to the session's downloads dir).
- **🛠 DevTools dock**: Console + Network (buffered, ~200 each),
  Evaluate (runs JS in the live tab, errors reported honestly),
  Elements (compact DOM outline).
- **⏺ Record / ▶ Replay**: record the owner's clicks, typing,
  keys and navigations once, save as a named flow, replay it on
  any live session (shared tab or attached vendor page). Flows
  live in `data/browser-flows/<name>.json`; a replay never
  silently skips a step it cannot drive.

What you type goes to the page only — via CDP `Input.insertText`
straight into the browser. It is never sent to Devon's chat, the
model, or the logs.

## Grants, tokens, and the public-base rule

- Every takeover link is a one-time expiring token
  (`link_ttl_s`, default 900s). Tokens never appear in logs or
  audit rows — only the first 8 chars of the SHA-256 hash.
- The Node server never mints or stores grants: every request is
  validated fresh against Python's loopback control endpoint
  (shared secret, `POST /validate`, `/done`, `/handover`).
- A superseded grant serves nothing; an expired grant serves
  nothing; a grant with no CDP endpoint 502s honestly instead of
  faking a frame.
- **Public base (H-28)**: a takeover link is
  `http://127.0.0.1:<port>/takeover/<token>` unless
  `NM_TAKEOVER_BASE_URL` is set — and a loopback link cannot open
  from the owner's phone. So by default (`no_public_base=fail`)
  the manager **refuses to issue the grant** and says so loudly,
  instead of handing out a dead link. Set one of:
  - `NM_TAKEOVER_BASE_URL=https://<your-tunnel-or-host>` — the
    real fix (tunnel / port-forward to this box), or
  - `NM_TAKEOVER_NO_PUBLIC_BASE=warn` — legacy host-network-only
    link, issued with a loud warning. Also settable as
    `takeover.no_public_base: "warn"` in settings.
- The Node server binds `takeover.bind_host` (default loopback);
  the public base is only ever a prefix for the link, never a
  second listener.

## Python vs Node — what changed in the switch

The Python takeover (what the owner tested once) served the live
view itself: a Python HTTP server polling one JPEG per second and
a page with Send/Enter/Tab/Done. The Node takeover (since
2026-12-01, never tested live until this work) moved the
transport to Node: CDP screencast over a WebSocket, MJPEG stream,
same grant/token/expiry/supersede/hand-back rules, same Python
ownership of grants. What changed:

- Frame delivery: poll-a-JPEG → live screencast (sub-second
  updates, no fake frames — a tab with no CDP 502s).
- Input: Python-side click/type/key/scroll via the adapter →
  Node-side CDP `Input.*` on the same screencast session.
- The page stayed bare through the switch — that is what this
  round fixes (the viewer above).

What was **unverified before this round**: the Node path had a
live test (`tests/test_takeover_node.py::test_live_session_round_trip`)
but it was skipped wherever Playwright was missing, and the
grant-issuing tests were failing at `origin/main` `7b4649f`
because the H-28 `no_public_base=fail` default landed without
updating them (25 failures across the takeover test files). Both
are fixed here: the tests run under `warn` (the policy they were
written for), and the live round-trip passes against a real
Chromium.

## Files

| Piece | File |
|---|---|
| Grants, control endpoint, watcher | `nomorals/browser/takeover.py` |
| Node frame server + viewer page | `nomorals/browser/takeover-node/server.js` |
| User sessions (record + control) | `nomorals/browser/user_sessions.py` |
| Same-tab hand-off (owner thread + lease) | `nomorals/browser/shared_tab.py` |
| Attached vendor page (CDP drive) | `nomorals/browser/attached_page.py` |
| Devon's browser (profiles/fingerprints/estate) | `nomorals/browser/devon_browser.py` |
| Session flows (record → replay) | `nomorals/browser/flows.py` |
| Engines (chromium / adspower / dolphin / octo / kameleo / multilogin / gologin) | `nomorals/browser/engines.py` |
| Proxy picker (freshness/country/health rows) | `nomorals/browser/proxy_picker.py` |
| Proxy pool (active proxies) | `nomorals/connectors/proxypool.py` |
| Live-session registry (all tabs) | `nomorals/browser/sessions.py` |
| Handoff state machine | `nomorals/browser/handoff.py` |
| Challenge ladder (self-solve → takeover) | `nomorals/browser/challenge.py` |
| Chat verbs | `nomorals/agents/partner/runtime_reach.py` (`_control_browser*`) |
| Command catalog / help | `nomorals/social/chat/control.py` |
| Settings | `nomorals/core/config.py` (`TakeoverSettings`) |

```
/browser start [url] [proxy <ref>] [browser <name>] [profile <id>]
```
is the picker entry: the chosen proxy is check-on-demand right
before the tab opens (a pool hit is re-probed now; on failure
the next fresh proxy is tried automatically, same country
first, and the label says so) and the last-used browser/proxy
is offered as the default when either is omitted. `/browser
proxies` lists the picker's rows (healthy first, freshest
first, country / latency / score, passwords never shown);
`/browser proxies refresh` runs the lab's full re-scrape +
re-test cycle (`proxy_refresh` job) and reports the fresh
counts. The picker reads the system's ACTIVE pool — the
proxylab scraper's proven working pool bridged into the pool
connector — never a free-form list.

## No cap on concurrent sessions

There is no hard cap on live browser sessions anywhere in the
takeover path: user sessions are unbounded records, the service's
rendered-tab table is unbounded, and the webnav slot bound is
unlimited by default (`max_nav_sessions()` returns 0; only a
positive `NM_WEBNAV_MAX_SESSIONS=N` opts into a bound). The only
real limits are the box's RAM/CPU — each headless Chromium costs
roughly a few hundred MB — plus each vendor's plan profile count
and API rate limits as the spawn throttle (Octo/Multilogin
50 RPM vs Dolphin 1,500 RPM).

Concurrency is real, not assumed: agents (and the owner) can
spawn sessions from several threads at once, and the runtime's
cached singletons (session store, takeover manager, browser
service, proxy pool) are built under one init lock
(double-checked locking), because two threads building two
stores used to lose sessions — each instance only saved its
own dict. The store's own mutations were already lock-held;
`record_last_used` now is too (shared tmp file). Proven by
`test_spawn_many_sessions_concurrently`: 8 sessions started
from 8 threads, each on its own proxy, all live at once; then
one handed to Devon and one closed, the rest untouched.

## Tests

```
pytest tests/test_takeover_node.py tests/test_browser_takeover.py \
  tests/test_browser_takeover_failures.py \
  tests/test_browser_takeover_wiring.py tests/test_takeover_command.py \
  tests/test_webnav_takeover.py tests/test_liveview.py \
  tests/test_browse_owner_handoff.py \
  tests/test_browser_user_sessions.py tests/test_takeover_viewer.py \
  tests/test_takeover_node_live.py tests/test_proxy_picker.py \
  tests/test_browser_engines.py tests/test_browser_proxy_live.py
```

`test_takeover_node.py::test_live_session_round_trip` is the
acceptance proof (real browser, real stream, input round-trips by
page-state read-back). `test_takeover_viewer.py` proves the viewer
routes (navigate/back/forward/reload/shot/text/give) the same way.
The live tests need Playwright + Chromium
(`pip install playwright && playwright install chromium`).
`test_browser_engines.py` drives every vendor driver against
fake local API servers (start/stop/re-point happy + error
paths) plus a live `connect_over_cdp` attach to a real Chromium.
`test_browser_proxy_live.py` proves a proxy switch moves real
traffic (two in-process forward proxies logging requests).
`test_browser_user_sessions.py` covers the picker wiring
(dead-proxy auto-next), the external start/switch/close flows
with monkeypatched drivers, last-used-as-suggestion, and the
8-thread spawn-many test — plus the same-tab give/takeover
round-trip (one tab, lease owner → agent → owner, state
preserved), the external CDP-attach give, Devon's browser
(start/give, profile create/list/claim/delete, masked proxy
secret, vendor AdsPower create), flow save/list/replay, and the
`browser_owner: "devon"` verdict. `tests/test_shared_tab.py`
(7 tests) proves the lease rules and the live-Chromium
hand-off; `tests/test_attached_page.py` (4) proves CDP attach
drive + disconnect-leaves-browser-alive; `tests/test_devon_browser.py`
proves fingerprint determinism, store CRUD, separation, and a
30-profile no-cap run plus a live tab; `tests/test_takeover_viewer_pieces.py`
(7) proves the multi-tab strip, downloads serve + traversal
guard, DevTools dock, and record → save → replay against a
real Chromium.

Full browser set (230 tests, this round): `test_browser_user_sessions`,
`test_takeover_viewer`, `test_takeover_node`, `test_takeover_node_live`,
`test_proxy_picker`, `test_browser_takeover`,
`test_browser_takeover_failures`, `test_browser_takeover_wiring`,
`test_takeover_command`, `test_webnav_takeover`, `test_liveview`,
`test_browse_owner_handoff`, `test_shared_tab`, `test_attached_page`,
`test_devon_browser`, `test_browser_engines`,
`test_takeover_viewer_pieces` — all green in
`~/workspace/suite-runs/venv`, and the branch boots to
"Devon: ready" here. Not verified here: no real Telegram/
WhatsApp session, no live proxy in the pool, no vendor desktop
app on this box, GoLogin SDK not installed here.

## Known limits (honest)

- GoLogin start is wired through the `pygologin` SDK, but the
  SDK is not installed on this box, so it is tested mocked
  only — the user must try it live with the app running.
  Kameleo's proxy re-point shape comes from the official
  SDK (`UpdateProfileRequest`) and is not yet verified against
  a running Engine; AdsPower's `proxy_soft: "noproxy"` direct
  value is the documented value, also not yet verified live.
  Tab restore across a proxy-switch relaunch and cross-vendor
  cookie portability are assumed absent, not verified.
- Devon's browser: WebGL renderer and audio fingerprint
  spoofing are NOT built. Dolphin profile creation is
  unverified (cloud API) and refuses honestly; Octo/Kameleo/
  Multilogin creation refuse honestly with manual steps +
  claim; GoLogin creation needs the cloud SDK. A full Chromium
  fork is out of scope — Devon's browser is Playwright/
  Chromium + the anti-detect profile layer. Two tabs sharing
  one Devon profile session name share one storage-state file
  (pre-existing service behaviour, edge case, not fixed here).
- Proxy switching is verified for mechanics (relaunch, new grant,
  record, stale-watcher guard) with a fake service, and at the
  traffic layer with real Chromium + in-process forward proxies;
  end-to-end through a real proxy provider still needs a live
  proxy on the user's box.
- The viewer link needs `NM_TAKEOVER_BASE_URL` (or the warn
  opt-out) to open from a phone at all — see the public-base rule.
- Never verified live on the owner's Windows box: no real
  Telegram/WhatsApp tap has proven the link opens, renders, and
  drives from a phone; no real vendor app (Octo/AdsPower/
  Dolphin/Kameleo/Multilogin) has been started from here. That is
  the remaining acceptance step.
