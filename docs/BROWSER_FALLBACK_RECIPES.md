# Browser Fallback Recipes

> **Learner corpus (slice D, 2026-12-15).** This document is the webnav
> learner's first corpus: its recipes are now executable skills in
> `nomorals/browser/learn.py` (`corpus_recipe(...)`), verified by
> `verify_webnav_skill` — scripted against these recorded surfaces, live
> where the cell allows. Status of each recipe under the learner:
>
> | Recipe | Learner status |
> |---|---|
> | `threads_home` (§1.1) | **LEARNED, live** (re-proven 2026-12-15) |
> | `threads_inbox_redirect` (§1.2) | **LEARNED, live probe** (re-proven 2026-12-15) |
> | `threads_dm_read` (§1.5) | **LEARNED, scripted** — live leg needs the owner's session |
> | `threads_dm_send` (§1.6) | **LEARNED, scripted** — live leg needs the owner's session |
> | `jiji_publish_listing` (§2.2) | **LEARNED, scripted** — live leg needs the owner's session |
> | `jiji_home_challenge` (§2.1) | **REJECTED, cell-blocked** — egress 403 to jiji.ng in this cell |
> | `konga_publish_listing` (§3.5) | **LEARNED, scripted** — live leg needs the owner's session |
> | `konga_home_sell_entry` (§3.1) | **REJECTED, cell-blocked** — egress 403 to konga.com in this cell |
> | `konga_seller_hq` (§3.3) | **REJECTED, cell-blocked** — egress 403 to shq.konga.com in this cell |
> | `konga_seller_center_404` (§3.2) | **REJECTED, cell-blocked** — egress 403 to konga.com in this cell |
>
> Two things the learner's research added since this doc was written:
> Threads web DMs rolled out in May 2026 (Messages via the paper-plane icon,
> Compose at the top, Requests section — see `examples/learned-webnav/`),
> and Konga's product form is Products > Add Product (title, category,
> images, description, price, quantity, SKU, variations, fulfillment
> KOS/FBK/self, save for review). The doc below is otherwise unchanged.

How Devon drives a website with the DOM driver (`nomorals/browser/dom_driver.py`)
when no public API exists, and how the browser rung in
`nomorals/core/endpoint_backends.py` reaches it.

**Scope:** capabilities with no API route — `threads_dm`, `jiji_publish`,
`konga_publish`, and one-off `web_action` tasks. The browser is the **last**
rung: auto routing is native → external → browser → unavailable. A working
API is never bypassed for the browser.

**Status labels used in this document**

- **PROVEN LIVE** — observed with the real `DomDriver` on this VM
  (Playwright + Chromium, via the sandbox MITM relay at
  `127.0.0.1:18080`, `ignore_https_errors=True`). Logged-out surfaces only.
- **DOCUMENTED-ONLY (login-gated)** — the steps are mapped from the public
  surface and the driver's own controls, but they need a signed-in session.
  No credentials exist on this VM, so they are **not** proven. They are
  written so the owner can run them on their own box.

**Driver conventions (from slice A, `docs/BROWSER_NAV_DRIVER.md`)**

- Controls are found by accessibility **role + accessible name** only
  (`driver.find(role=..., name=...)` / `driver.click(...)` /
  `driver.fill(...)`). Never by CSS selector or XPath.
- AX refs (`ax:<nodeId>`) are stable per snapshot only — re-snapshot
  (`observe()`) after every navigation.
- `detect_challenge` / `wall` is heuristic. See the Arkose and Cloudflare
  notes below — a reported wall is not always a block.
- `DomDriverError.code` values the recipes rely on: `page_load_failed`,
  `login_wall`, `challenge_wall`, `timeout`, `stale_ref`, `selector_moved`,
  `action_failed`.

---

## 0. The gate: sessions

Browser attempts are gated on `browser_session_ready(site, ...)` in
`nomorals/browser/fallback.py`. An attempt runs only when one of these is
true:

1. The caller injected a driver (`driver=`) or a driver factory
   (`driver_factory=`) — the caller vouches for its own session.
2. A fallback state file exists: `$NM_HOME/browser-fallback/<site>-session.json`,
   or `$NM_BROWSER_<SITE>_STATE`.
3. The BrowserService rendered state exists at
   `~/.nomorals/browser-service/cookies/<session>/playwright-storage.json`
   (`jiji`, `konga`, `threads` sessions) — the fallback **copies** it into
   its own file; it never writes back to the service copy.

No session → no Chromium launch → the caller keeps its honest fallback
(owner checkpoint / "DMs not supported" refusal). This is deliberate: a
login-wall failure is the only outcome a sessionless attempt can produce.

**Session establishment is a manual step (gap).** There is no in-slice
login flow. The owner signs in once:

- **Threads:** sign in in the browser once; save the storage state to
  `$NM_HOME/browser-fallback/threads-session.json`
  (or `NM_BROWSER_THREADS_STATE=<path>`).
- **Jiji / Konga:** use the existing login checkpoints in
  `nomorals/connectors/jiji.py` / `konga.py` — the BrowserService login
  flow renders the session; the fallback picks it up automatically.

Environment knobs (see `nomorals/browser/fallback.py`):

| Knob | Meaning |
|---|---|
| `NM_BROWSER_<SITE>_MANUAL_ONLY=1` | Never attempt the browser for this site; keep the owner checkpoint. |
| `NM_BROWSER_PUBLISH_MANUAL_ONLY=1` | Same, for both marketplaces at once. |
| `NM_BROWSER_<SITE>_STATE=<path>` | Explicit storage-state file for the site. |
| `NM_BACKENDS_<CAP>_MODE=browser\|auto\|native\|external` | Force the routing mode for a capability. Default `auto`. |

Per-site circuit breakers (`nomorals/browser/fallback.py`, via
`core/retry.py` `BreakerRegistry`, threshold 3 failures, 300 s reset):
`browser:threads`, `browser:jiji`, `browser:konga`, `browser:web`.
`breaker_snapshot()` reports their state.

---

## 1. Threads — direct messages

**PROVEN LIVE (logged-out)**

### 1.1 Home — `https://www.threads.com/` (redirect target of `threads.net`)

- Title: `Threads`. 67 nodes, 10 actionable, source `ax`.
- Left nav (all in the accessibility tree):
  - link `Home`, button `Create`, link `Search`,
    **button `Messages`** (refs ax217/ax218), `Notifications`, `Profile`,
    `Insights`, `More`.
- A **"Say more with Threads"** dialog is shown logged-out, with button
  **"Continue with Instagram / Log in"** (ax1385) →
  `https://www.threads.com/login?show_choice_screen=false`.
- The public feed **is** visible logged-out: post links of the form
  `/@<user>/post/<id>` (observed e.g. `@exec_coachlani`, `@aprilajoy`).

### 1.2 Inbox — `https://www.threads.com/inbox`

- Logged out it **redirects** to
  `https://www.threads.com/login/?next=https%3A%2F%2Fwww.threads.com%2Finbox%2F`,
  title `Threads • Log in`.
- So the recipe goes **directly** to `/inbox` — never click the Messages
  nav while logged out (see 1.4).

### 1.3 Login page — `https://www.threads.com/login`

- 63 nodes settled, 11 actionable.
- Form: `action=https://www.threads.com/login`, `method=post`.
- textbox **"Username, phone or email"**
- textbox **"Password"**
- button **"Log in"** (ax318)
- link **"Forgot password?"** → `https://www.threads.com/reset_password`
- button **"Continue with Instagram"**

### 1.4 Traps — read before driving

1. **Messages-nav click fails logged-out (PROVEN).** The login dialog
   overlay (`div.__fb-light-mode …`) intercepts pointer events; a
   Playwright click on the Messages button times out after 30 s.
   **Recipe: go direct to `/inbox`, never click nav while logged out.**
2. **`wall=challenge_wall` on threads.com is a FALSE POSITIVE (PROVEN).**
   `detect_challenge` returns `'arkose'` on the plain login page — Arkose
   strings live in its JS bundles. Markers present: `challenge`, `captcha`,
   `cloudflare`; absent: `turnstile`, `"just a moment"`,
   `"verify you are human"`. The recipe's `_require_logged_in` therefore
   treats **only** `/login` in the URL or `wall == "login_wall"` as a
   block; `challenge_wall` is deliberately **not** treated as one.
3. **Timing:** threads.com home needed a 90 s goto timeout (the first
   30 s attempt timed out); `wait_for_network_idle` never settles there
   (20 s timeout). Use `domcontentloaded` + `observe()` settling, not
   network idle.

### 1.5 Recipe — `threads_dm_read` (DOCUMENTED-ONLY, login-gated)

Implemented in `nomorals/browser/fallback.py`.

1. `driver.goto("https://www.threads.com/inbox")`.
2. `_require_logged_in(driver)` — fail honest `login_wall` if the URL
   contains `/login` or the wall is `login_wall`.
3. `driver.observe(scroll_reveal=True)`, then `driver.extract("links")`.
4. Conversations are the links matching `/inbox/<conversation_id>`.
5. One item per conversation:
   `{item_id: "<conv_id>:<sha1(text)[:12]>", author, text, kind: "dm",
   created_at: 0, dm_conversation_id: <conv_id>}`.
6. **Per-message splitting is DOCUMENTED-ONLY** — the logged-out surface
   cannot show whether the inbox list exposes message previews or only
   conversation rows; the recipe returns one item per conversation and
   does not invent per-message rows.

### 1.6 Recipe — `threads_dm_send` (DOCUMENTED-ONLY, login-gated)

1. `driver.goto("https://www.threads.com/inbox")`, login check as above.
2. Open the conversation: find the link whose URL is
   `/inbox/<conversation_id>` and click it; if no list link matches,
   direct-navigate to `https://www.threads.com/inbox/<conversation_id>`
   (DOCUMENTED-ONLY fallback — the list lookup is the primary path).
3. Find the compose textbox by accessible name, in order:
   `"Message"`, `"Message..."`, `"Type a message"`, `"Send a message"`.
4. `driver.fill(textbox, text)`.
5. Click button `"Send"`; if there is no Send button, `driver.press("Enter")`.
6. **Verify:** the sent text must appear in `driver.extract("text")`
   afterwards; the result carries `verified: true` only then.
   Returns `{ok, conversation_id, url, verified, path: "browser",
   provider: "browser/threads.com"}`.

### 1.7 Wiring

`nomorals/social/adapters/threads.py` — `ThreadsAdapter` overrides
`read_direct_messages` (raises `SocialError` on failure, per the read
contract) and `send_direct_message` (failed → `PostResult` with
`error_code=ERROR_BROWSER`, `retryable=False`; success → live URL +
`metrics {"path": "browser", "provider", "verified", "receipt"}`).
Both go through `threads_dm_via_browser`, which routes via
`endpoint_backends.call("threads_dm", ...)` and returns
`(result, receipt.to_dict())`.

`nomorals/social/drafts.py` `_execute_dm_reply` — after an adapter's
"DMs not supported" refusal, it retries once via the browser DM rung
(`BROWSER_DM_CAPABILITIES = {"threads": "threads_dm"}`); platforms with
no rung (e.g. mastodon) keep the honest refusal. A browser failure is a
failed `PostResult` with `error_code=ERROR_BROWSER` — never retried,
never silently successful.

---

## 2. Jiji — publish a listing

**PROVEN LIVE: Cloudflare challenge blocks a fresh driver (see 2.1).
Homepage / post-ad form: NOT proven — gated behind the challenge.
Entry names and form steps below are DOCUMENTED-ONLY.**

### 2.1 The Cloudflare wall (PROVEN)

- Fresh Chromium on this VM: `https://jiji.ng/` loads the Cloudflare
  managed challenge, not the homepage.
  - Title: `Just a moment...`; `wall=challenge_wall`; 69 nodes,
    2 actionable (only the `Cloudflare` and `Privacy` links).
  - Tree text: heading `jiji.ng`, heading
    `Performing security verification`, paragraph
    *"This website uses a security service to protect against malicious
    bots. This page is displayed while the website verifies you are not
    a bot."*, `Ray ID: a69d04a85898e075` (one observed run).
  - The challenge URL carries a `__cf_chl_rt_tk=...` token.
- **The challenge does NOT clear on its own within 60 s** on a fresh
  driver (observed: title stayed `Just a moment...`, wall stayed
  `challenge_wall`, nodes 69 → 78 over 60 s of waiting).
- `https://jiji.ng/post-ad` behaves the same way (challenge page, same
  69 nodes) — the path exists, it just cannot be reached past the wall
  from a fresh session.
- **Consequence for the recipe:** a Jiji publish must run on a session
  that already cleared the challenge — i.e. the BrowserService rendered
  state (populated by the existing Jiji login checkpoints), which the
  fallback seeds from — or via the existing challenge solver
  (`nomorals/browser/challenge.py`). A fresh driver with no session is
  gated out by `browser_session_ready` before Chromium even launches.

### 2.2 Recipe — `jiji_publish_listing` (DOCUMENTED-ONLY, login-gated)

Implemented in `nomorals/browser/fallback.py`.

1. `driver.goto("https://jiji.ng/")`.
2. `_require_logged_in(driver)` — `/login` in the URL or
   `wall == "login_wall"` fails honest. (`challenge_wall` here is a
   **real** challenge, unlike threads.com — but it is handled by the
   session/challenge-solver precondition in 2.1, not by treating the
   wall as a login block.)
3. Open the entry: find a link/button by accessible name, in order
   `"Post ad"`, `"Sell"`. **No hardcoded entry URL is used** — the
   entry is found by name from the live page. (`/post-ad` is known to
   exist from the probe, but the recipe does not navigate to it
   directly.)
4. Fill the form from the listing pack (`_fill_pack_fields`):
   textbox `Title` ← pack title; textbox `Price` ← price as a
   major-unit string (`price_minor` 1234500 → `"12345.00"`);
   textbox `Description` ← pack description. Category is best-effort
   via combobox/textbox and reported in the result.
5. Submit: click button `"Publish"`, else `"Post ad"`, else `"Submit"`.
6. Read the live URL from the post-submit page; return
   `{ok: True, url: <live ad URL>, receipt, photos_attached: 0, ...}`.

**Photos:** listing packs carry no photos, so `photos_attached: 0` is
reported honestly. Photo upload is out of scope for this slice — the
driver has no upload verb; do not invent one here.

### 2.3 Wiring

`nomorals/commerce/marketplaces.py` `try_browser_publish("jiji", pack,
...)` → `publish_listing_via_browser("jiji_publish", "publish", pack)`.
`publish_product` tries the browser first (unless `manual_only`), and
on success calls `prepare_listing` + `mark_listing_published` with the
live URL, result `status: "published"` with the receipt. On browser
failure or no session, it returns honest `draft_ready` with the browser
error appended to the message when an attempt ran.
`nomorals/connectors/jiji.py` `publish_listing` mirrors this; with a
`db` it keeps the existing `MANUAL_STEP` checkpoint (plus a
"Browser attempt failed: …" line when applicable), and `resume_checkpoint`
stage `publish_listing` is unchanged.

---

## 3. Konga — publish a product

**PROVEN LIVE (logged-out): homepage, Seller HQ root, register page.
The logged-in product form is DOCUMENTED-ONLY.**

### 3.1 Homepage — `https://www.konga.com/`

- Title: `Konga Nigeria | Online Shopping for Genuine Electronics,
  Phones, Fashion & More`. 201 nodes, 42 actionable, no wall.
- Banner link **"Sell on Konga"** [ref=ax189] →
  `https://shq.konga.com/register`.
- Forms on the page: an email subscribe form (`email`, placeholder
  `Email address`) and the search form (`search`, placeholder
  `Search for products, brands and categories...`).

### 3.2 Seller centre is NOT `konga.com/seller-center` (PROVEN)

- `https://www.konga.com/seller-center` returns a **404**:
  title `Page Not Found | Konga Online`, 293 nodes, 61 actionable.
- The real seller centre is the separate subdomain
  **`https://shq.konga.com/`** ("Seller HQ"). Do not use the
  `/seller-center` path.

### 3.3 Seller HQ root — `https://shq.konga.com/`

- Title: `Seller HQ`. 237 nodes, 18 actionable, no wall.
- Nav links: `Konga Seller Handbook`, `How it Works`,
  `Fulfillment By Konga`, `KOS Shipment`,
  **link `Login`** → `https://shq.konga.com/account/login`,
  **link `SIGN UP`** → `https://shq.konga.com/register`.
- CTA link **"START SELLING ON KONGA"** → `/register`.
- Copy on the page: *"Join thousands of merchants. Sell to over
  50 million buyers on Konga."*; the three steps are
  `CREATE YOUR STORE` → `LIST YOUR PRODUCTS` →
  `SELL TO MILLIONS OF BUYERS`.

### 3.4 Register page — `https://shq.konga.com/register`

- Title: `Seller HQ - Register`. 310 nodes, 94 actionable,
  `wall=login_wall` (heuristic — the page carries a password field;
  it is a **registration** form, not a login block).
- Form: `action=https://shq.konga.com/register`, `method=get`. Fields
  (name / type / placeholder):
  - `shop_name` / text / `Your online store name`
  - `shop_url` / text / `Enter your store url here`
  - `shop_description` / textarea / `Enter store description here`
  - `email` / email / `Email Address`
  - `password` / password / `Choose a Password` (+ a `SHOW` button)
  - `title` / select-one
  - `firstname` / text / `First Name`
  - `lastname` / text / `Last Name`
  - `mobile_number` / tel / `We’ll send a verification code to your number`
  - `street` / text / `Enter your address`
  - `state` / select-one, `lga_id` / select-one
  - `city` / text / `Enter your city/town`
  - `landmark` / text / `Closest landmark to your location`
  - `referrer` / select-one
  - submit `CONTINUE`
- Links: `Login` (javascript → `https://shq.konga.com/account/login`),
  `Sign in here!` (→ `/account/login`), `SIGN UP` (→ `/register`).
- **Registration is owner-only.** The recipe never registers a store;
  the seller account must already exist and be signed in (session
  gate, §0). The register form is mapped here so the owner can see
  what the seller account needs, and so a future slice can tell a
  not-yet-registered seller exactly what to fill in.

### 3.5 Recipe — `konga_publish_listing` (DOCUMENTED-ONLY, login-gated)

Implemented in `nomorals/browser/fallback.py`.

1. `driver.goto("https://www.konga.com/")`.
2. `_require_logged_in(driver)` as in §2.2.
3. Open the entry: find a link/button by accessible name, in order
   `"Sell on Konga"` (PROVEN on the homepage, §3.1),
   `"Seller Centre"`, `"Seller Center"`, `"Become a seller"`.
   This lands on Seller HQ (`shq.konga.com`), where the signed-in
   seller reaches the product form.
4. Fill the form from the listing pack exactly as in §2.2 step 4
   (Title / Price as major units / Description; category best-effort).
5. Submit: click button `"Publish"`, else `"Create product"`, else
   `"Submit"`, else `"Save"`.
6. Read the live URL from the post-submit page; return the same shape
   as §2.2 step 6.

### 3.6 Wiring

Same shape as Jiji (§2.3), via `try_browser_publish("konga", pack, ...)`
and `publish_listing_via_browser("konga_publish", "publish", pack)`,
`nomorals/connectors/konga.py` `publish_listing`, and
`nomorals/commerce/commands.py` `_sell` (passes the injected
`browser_driver` / `browser_driver_factory` / `browser_manual_only`
through and renders the live URL line when a result carries one).

---

## 4. Generic one-off tasks — `web_action`

`web_action_run(driver, action, *args, **kwargs)` in
`nomorals/browser/fallback.py` exposes the driver's verbs as a generic
capability (`WEB_ACTIONS`: `observe`, `goto`, `click`, `fill`, `select`,
`check`, `uncheck`, `submit`, `press`, `hover`, `scroll`, `wait_for`,
`evaluate`, `back`, `forward`, `reload`, `extract`, `box_for_ref`).
Routed through `endpoint_backends.call("web_action", ...)` with
provider `browser/web`. This is the escape hatch for one-off browser
tasks that have no dedicated recipe — it is not a substitute for one.

---

## 5. Posts via browser — the seam (not built in this slice)

`nomorals/social/manager.py` `SocialManager._publish_one` consults
`_try_browser_post` after a failed `adapter.post`, **before** marking
the row `FAILED` (so a retry does not double-record). In this slice
`BROWSER_POST_CAPABILITIES` is empty by design — there is no browser
post rung, so `_try_browser_post` always returns `None` and the
original failed result stands. The seam exists for a later slice
(e.g. Instagram text-only / local-file posting). The drafts DM
fallback (§1.7) is the only live browser hook in the social paths.

---

## 6. Failure contract

- A browser failure never raises into the caller and never pretends
  success. Callers get a structured failed result:
  - DM send: `PostResult(ok=False, error_code=ERROR_BROWSER,
    retryable=False)`.
  - Publish: `draft_ready` (marketplace) or a failed `PostResult`
    (social), with the browser error in the message.
  - `endpoint_backends.call` attaches `exc.receipt` (a `CallReceipt`
    dict: `path="browser"`, `provider="browser/<site>"`,
    `reason`, `latency_ms`, `degraded`, `detail`) to
    `BrowserUnavailable`, so callers can record the receipt.
- `ERROR_BROWSER` (`nomorals/social/base.py`) is **not** in
  `RETRYABLE_ERRORS`: re-driving a site that just failed can re-send a
  DM or re-publish a listing that already went out.
- Per-site breakers open after 3 consecutive failures (300 s reset);
  while open, `run_browser_capability` raises `BrowserUnavailable`
  ("circuit open") without launching a driver.

---

## 7. Live-test evidence

Probe dumps (ephemeral, `/tmp` on the sandbox VM):

- `/tmp/probe-threads_inbox.json`, `/tmp/probe2-threads_home.json`,
  `/tmp/probe3-threads_login.json` — threads.com home / login /
  inbox-redirect mapping, Arkose false positive, Messages-click
  overlay block.
- `/tmp/probe5-jiji_home.json`, `/tmp/probe5-jiji_postad.json`,
  `/tmp/probe5-konga_home.json`, `/tmp/probe5-konga_seller.json` —
  jiji.ng Cloudflare challenge; konga.com homepage with the
  "Sell on Konga" link; `konga.com/seller-center` 404.
- `/tmp/probe6-shq_root.json`, `/tmp/probe6-shq_register.json`,
  `/tmp/probe6-jiji_wait.json` — Seller HQ root + register form map;
  jiji.ng challenge not clearing in 60 s.

Live tests in `tests/test_browser_fallback.py` (gated on
`NM_BROWSER_FALLBACK_LIVE=1`, skipped otherwise) re-prove the
logged-out surfaces: threads home + login mapping, threads public
feed, jiji home, konga home, and a `web_action` observe example.
