# Browser nav driver — `DomDriver` (slice A)

Unified non-visual DOM / accessibility-tree browser driver:
one driver class implementing the `browser/agent.py`
`BrowserDriver` protocol (`fetch` / `act`), constructible around an
existing tab **or** a fresh Playwright launch.

- Module: `nomorals/browser/dom_driver.py`
- Tests: `tests/test_dom_driver.py` (30 tests: 26 unit + 4 live,
  1 proxy test live-by-construction)
- Limit row: `nomorals/browser/limits.py` (`dom_scroll_rounds`,
  `NM_BROWSER_DOM_SCROLL_ROUNDS`, default 5)

## Before

The repo read pages as accessibility trees and acted on them by
stable ref, but in three overlapping layers that never formed one
driver (`browser-nav-census/census-browser-machinery.md` §10):

- `browser/agent.py:CdpDriver` launched its own browser, had no
  attach path, no `storage_state`, and only `goto/click/fill/back`.
- `browser/loop_wiring.py:RenderedTabDriver` was an adapter over a
  tab, not a driver that owns a browser lifecycle.
- No structured tree anywhere: every tree came from Playwright's
  `aria_snapshot` *text* (or the JS fallback walker). Nothing
  called `Accessibility.getFullAXTree`, `DOM.getDocument`, or
  `page.accessibility.snapshot()`.
- No tree → coordinates bridge (`RenderedTab.element_box()` and
  Clicky `[POINT]` existed, but nothing mapped a snapshot ref to a
  box). No shadow-DOM / iframe-aware tree on the aria path (only
  the JS fallback walker pierced shadow roots). No scroll-into-view
  in the observe step — off-screen controls were simply absent.

## Now

`DomDriver` wraps a `RenderedTab`, an `AttachedPageTab` (vendor /
CDP-attached tabs), a raw Playwright page, or a fresh launch
(`CdpDriver` stays the fresh-launch fallback for callers that only
need its narrow verbs — it is not duplicated).

Observation, first success wins:

1. **Structured AX tree** — CDP `Accessibility.getFullAXTree` +
   `DOM.getDocument` (depth −1, pierce) through the Playwright CDP
   session. Nodes carry role, accessible name, value, and
   checked / disabled / selected state, with stable refs
   (`ax:<nodeId>`); selectors are computed from the DOM document
   tree (tag + `#id` / `:nth-of-type` path). Ignored AX nodes
   flatten away (they are layout containers — dropping them pruned
   whole subtrees; found live: the tree once read as a single root).
   The doctype node (also named `html`) is excluded from
   `:nth-of-type` sibling counts, or the real `<html>` becomes the
   unmatchable `html:nth-of-type(2)` (also found live).
2. **Aria-snapshot text** — `RenderedTab.snapshot()` (or the page's
   own `aria_snapshot`), parsed by the existing
   `navigator.observe_text` / `render_text_tree` — no second parser.
   Tab-owned refs route through the tab's own `resolve_ref` /
   click / fill, so the tab owns ref resolution.
3. **JS walker** — shadow-root / same-origin iframe piercing,
   merged into the primary tree (deduped by role + name), so a
   control in a shadow root or iframe is visible whichever path
   produced the tree.

Plus, in the same class: scroll-to-reveal + re-snapshot in the
observe step (`RenderedTab.scroll()` reused); the full action set
by ref (click, fill, select, check/uncheck, submit, press, hover,
scroll, wait_for, evaluate, back/forward, reload, extract);
`box_for_ref(ref)` → viewport box + centre point (the Clicky-join
bridge — the join itself is NOT built here); Playwright
`storage_state` round-trip + `accounts.Session` interop +
injected-cookie-estate seeding (Devon's estate only, never the
home browser); proxy dict / CA bundle / `ignore_https_errors`
transport config (fresh launch only — a live tab's proxy is fixed
at its own launch); `Pacing` + `Humanizer` timing, off unless
opted in; `DomDriverError` with stable codes
(`page_load_failed`, `tab_dead`, `stale_ref`, `selector_moved`,
`login_wall`, `challenge_wall`, `timeout`, `no_playwright`,
`not_attached`, `action_failed`, `unsupported`); and a plain sync
`dom_driver_sync(...) -> {"ok": bool, ...}` that never raises.

Policy: the driver operates on the **non-spoofing side** of the
`agent.py` line. Tree-reading is neutral; no fingerprint spoofing,
no stealth mode, no patched binaries, no TLS impersonation — no
spoof/stealth init script is ever injected, and fingerprint
overrides stay off by default.

## Try it

```python
from nomorals.browser.dom_driver import DomDriver, dom_driver_sync

# Around an existing tab (service session, vendor attach):
driver = DomDriver(tab=rendered_tab)
page = driver.fetch("https://example.com")
found = driver.find(name="Learn more")          # scroll-reveals
driver.click(f"ref:{found['ref']}")
print(driver.box_for_ref(f"ref:{found['ref']}"))  # Clicky bridge

# Fresh launch (proxy + storage_state, validation ON by default):
driver = DomDriver(launch=True,
                   proxy={"server": "http://127.0.0.1:18080"},
                   ignore_https_errors=True,   # sandbox/MITM only
                   storage_state_path="data/devon-browser/dom-driver.json")
driver.goto("https://example.com")
print(driver.observe()["source"])               # "ax" | "aria" | "js" ...
print(driver.extract("tables"))

# Plain sync entry point (tool / CLI slices wrap this later):
out = dom_driver_sync("observe", url="https://example.com",
                      proxy={"server": "http://127.0.0.1:18080"},
                      ignore_https_errors=True)
assert out["ok"]  # {"ok": False, "code": ..., "error": ...} on failure

# Agent loop: DomDriver implements BrowserDriver, so it drops into
# AgentLoop / build_wired_agent_loop wherever RenderedTabDriver does.
```

Live tests (real Chromium; public pages via the sandbox relay):

```bash
NM_DOM_DRIVER_LIVE=1 ~/workspace/suite-runs/venv/bin/python \
    -m pytest tests/test_dom_driver.py -q
```

## Live proof (this VM, 2026-12-14 MST)

Sandbox-only scaffolding (NOT product code): egress goes through a
MITM proxy Chromium cannot talk to directly, so proof runs point
Playwright's proxy at the local CONNECT relay `127.0.0.1:18080`
(script `/tmp/relay.py`) with `ignore_https_errors=True`. On the
user's Windows box Chromium uses direct internet.

Proven live (full suite, `NM_DOM_DRIVER_LIVE=1`, 30/30 passed):

- **Navigate + read content** — `example.com` loads; the structured
  AX tree reads 35 nodes (roles, names, values), title
  "Example Domain", source `ax`.
- **Follow a link by ref** — the "Learn more" link found by
  `find(name="Learn more")`, clicked by `ref:ax…`, lands on
  `iana.org`.
- **Fill a form** — `httpbin.org/forms/post`: the "Customer name:"
  textbox found by role + accessible name (the label, not the
  `custname` attribute), filled with "Ada Lovelace",
  `verified: True` by read-back; submit fires the POST and leaves
  the form page.
- **Extract structured data** — `w3schools.com/html/html_tables.asp`:
  `extract("tables")` returns tables with headers
  `Company / Contact / Country` and data rows.
- **Proxy honoured at the traffic layer** — a real Chromium launched
  through a local in-process forward proxy reaches a local target
  and the proxy log proves the traffic went through it (house
  pattern from `tests/test_browser_proxy_live.py`).
- **Structured AX tree on a form page** — httpbin's form reads as a
  73-node AX tree (form, groups, radios, checkboxes, textboxes
  with values).

Bugs found and fixed by the live runs (not by mocks): ignored AX
nodes pruning whole subtrees; the doctype counting as an `html`
sibling (`html:nth-of-type(2)` matches nothing); stale tab-cached
URLs after click-driven navigation; `wait_for_url` needing a
glob-wrapped pattern for `AttachedPageTab`; navigation timeouts
mapping to `page_load_failed` (not a generic `timeout`); `goto`
dropping its `timeout_ms` on the tab path.

## Surfaces — slice C (2026-12-14 MST)

The driver from slice A now has its three user-facing surfaces, all
thin over the same driver — one organ function, three call sites
(the house pattern: `system_profile` / `host` / `installed`).

### Before

- No brain tool named the driver: the only brain surface was the
  `browser` tool (stdlib HTTP engine + rendered tabs), which has no
  structured-AX-tree observe, no `find` by role/name, no
  `box_for_ref` bridge, and no `dom_driver_sync` entry point.
- No CLI verb drove the driver: `nm browse` routed through the
  session/tab service, so a one-shot navigate → read → act flow
  needed a live session and the service's restore churn.
- No chat command drove the driver: `/browser` verbs go through
  the same service; there was no one-command way to ask Devon to
  read a page as a tree and act on it.
- `/models` did not cover the browser engine: Playwright/Chromium
  was absent from the provisioning registry (census §4.2), so
  install-all never pulled the engine the driver needs.

### Now

- **Brain tool `webnav`** (`nomorals/tools/webnav.py`,
  `capability=net.browser`, registered in
  `ToolRegistry.register_builtins`): one `action=` verb family
  over `dom_driver_sync` — observe / navigate / goto / click /
  fill / select / check / uncheck / submit / press / hover /
  scroll / wait_for / evaluate / back / forward / reload / box /
  extract / find / save_state / load_state / seed_estate. One
  call = one fresh browser session; `proxy` takes a URL string or
  a Playwright proxy dict. No `confirm=True`: the verbs mirror the
  existing `browser` tool (same click/fill/submit, no confirm) and
  the owner-only `net.browser` capability is the gate — if the
  owner wants per-call confirmation, it is a one-line flip.
- **CLI `nm browse webnav <url> [steps...]`** (+ `nm browse tree
  <url>`, observe-only) in `nomorals/cmdline/commands/browse.py`:
  one `DomDriver` session for the whole invocation, running a
  small step language (`observe | extract [kind] | find [role]
  <name> | click <target> | fill <target> = <value> | select …
  | check|uncheck | submit | press <key> | wait text|url|… |
  eval <js> | back|forward|reload | box <ref> | scroll …`),
  `--proxy URL` + `--insecure` (sandbox MITM only) + `--json`.
  The shared runner is `tools.webnav.webnav_run`, so the CLI and
  chat run the same steps. Two runner behaviours found live:
  after a click/submit the run settles (`wait_for_network_idle`)
  and re-observes — without it the next page's tree reads as a
  single root (iana.org: 1 node immediately, 199 after idle) and
  a still-committing POST leaves the header on the old URL; and
  `wait url <pattern>` short-circuits when the URL already
  matches, because Playwright's `wait_for_url` only fires on a
  *new* navigation and would otherwise time out on an already-
  landed page.
- **Chat `/webnav <url> [steps...]`** (owner-only): catalogued in
  `CONTROL_COMMANDS` (not `PUBLIC_COMMANDS`), `COMMAND_DETAILS`,
  `LIST_GROUPS` ("tools & automation"), `LIST_ONELINERS`;
  dispatched in `PartnerRuntime._handle_control_inner` to
  `_control_webnav` in `runtime_reach.py`, thin over `webnav_run`,
  plain-text reply, exceptions → `record_failure` + a short
  failure string. (Note, found while copying the template:
  `_control_sysprofile` calls `record_failure(self, exc,
  context="sysprofile")`, but `failures.record_failure` takes
  `(site, exc)` — that call raises `TypeError` on the failure
  path. Not fixed here; flagged for the owner.)
- **Provisioning**: `playwright-chromium` in
  `EXTRA_ENTRIES` (kind `pip`, `pip=playwright`,
  `module=playwright`, 170 MB, **not** opt-in) — so bare
  `/models install` / `nm models install` now pulls the engine.
  The warm step runs the existing self-provisioner
  (`browser/provision.ensure_playwright`, which fetches the
  headless Chromium); no second installer, no new package
  (`playwright>=1.42,<2` was already in the `browser` extra).
  `/models status` still only detects the pip package (all pip
  entries detect by module); `/models verify` runs the warm step,
  which is what proves Chromium is on disk.
- **Census**: tools 1071 → 1072, control commands 774 → 775
  (public 335 unchanged), dispatch branches 546 → 547,
  provisioning entries 110 → 111 (default set 82 → 83);
  `tests/registry_census.py`, `README.md`, `ARCHITECTURE.md`,
  `docs/SUITE_RUNTIME.md`, `docs/SYSTEM_MESSAGE_CENSUS.md`,
  `docs/PROVISIONING.md` updated in the same ship (plus the
  pre-existing "79 needs-brain" drift in `SUITE_RUNTIME.md`,
  corrected to the pinned 82).
- **Limits/config**: no new knob. The driver's only limit row,
  `dom_scroll_rounds`, already exists from slice A; sequence
  steps are finite (they come from the command line / chat tail),
  so there is nothing new to cap.

### Try it

```bash
nm browse tree https://example.com
nm browse webnav https://example.com find link "Learn more" \
    click link "Learn more" observe
nm browse webnav https://httpbin.org/forms/post \
    fill textbox "Customer name:" = "Ada Lovelace" submit
nm browse webnav https://www.w3schools.com/html/html_tables.asp \
    extract tables
nm tools --search webnav
```

```text
/webnav https://example.com extract links
/webnav https://example.com find link "Learn more"
```

```python
from nomorals.tools.registry import ToolRegistry
ToolRegistry().register_builtins().get("webnav")  # net.browser
```

### Surfaces proof (this VM, 2026-12-14 MST)

Same sandbox scaffolding as slice A: relay `127.0.0.1:18080`,
`--proxy http://127.0.0.1:18080 --insecure`. Tests:
`tests/test_webnav_live.py` (6 tests, run with
`NM_DOM_DRIVER_LIVE=1`); unit coverage in
`tests/test_webnav_tool.py`, `tests/test_webnav_cli.py`,
`tests/test_webnav_chat.py`, `tests/test_webnav_provision.py`
(26 tests, fake driver / fake runner).

Proven live through the real CLI:

- **Navigate + read content** — `nm browse tree
  https://example.com`: 35 nodes, source `ax`, title "Example
  Domain".
- **Follow a link by ref** — `find link "Learn more"` →
  `[ax23]`, `click link "Learn more"` lands on
  `https://www.iana.org/help/example-domains`; the settled
  observe reads 199 nodes, 31 actionable.
- **Fill a form** — `httpbin.org/forms/post`: textbox "Customer
  name:" found by role + label, filled with "Ada Lovelace",
  `verified=True` by read-back.
- **Submit** — the same flow + `submit` lands on
  `https://httpbin.org/post` (the sandbox POST block from slice A
  is currently up: direct `curl -X POST` returns 200).
- **Extract structured data** —
  `w3schools.com/html/html_tables.asp`: `extract tables` returns
  2 tables, first with headers `Company / Contact / Country` and
  rows (`Alfreds Futterkiste`, `Maria Anders`, `Germany`, …).
  (One live run skipped this step: the w3schools route was down
  at that moment — the test skips with the reason instead of
  failing the driver, per the slice-A pattern.)

### Honest gaps

- **One call = one browser session (brain tool).** The `webnav`
  tool launches a fresh Chromium per call, so a ref found by
  `find` in one call is dead in the next. Multi-step flows must
  run as one `nm browse webnav` / `/webnav` sequence (one
  session), not as a chain of tool calls. A persistent
  driver session for the brain is not built here.
- **Chat has no proxy / insecure flags.** `/webnav` launches
  with direct internet — right on the user's box, but in this
  sandbox the chat surface cannot reach the web (the MITM relay
  needs `--proxy` + `--insecure`, which only the CLI takes). Chat
  proof here is test-level (fake runner); live chat proof needs
  the user's box.
- **Settle after click/submit is bounded, not certain.** The
  runner waits up to 10 s for network idle and re-observes, but
  a page that never idles (long-polling, streaming) still costs
  the full 10 s per navigation-causing step, and a page whose
  navigation commits after the settle still reads stale. The
  `wait` step exists for explicit waits.
- **`wait url` matches by substring.** The short-circuit (and the
  driver's glob) treat the pattern as a substring/glob, not a
  full URL equality — `wait url iana.org` matches any iana.org
  URL, including the wrong page on that host.
- **`/models status` over-reports the engine.** The pip-kind
  detector only checks the `playwright` module is importable;
  a box with the package but no Chromium binary still reports
  "installed" until `/models verify` runs the warm step.
- **No `confirm=True` on the tool.** Click/submit can act
  destructively (spend/delete) on some pages, and the tool does
  not ask per call — same posture as the existing `browser`
  tool, gated by the owner-only `net.browser` capability. See
  "Now" above; a one-line flip if the owner wants it.
- **`_control_sysprofile` failure path is broken** (see "Now"):
  `record_failure(self, exc, context=...)` raises `TypeError`
  against the `(site, exc)` signature. Pre-existing, not this
  lane's file — flagged, not fixed.

## Honest gaps

- **Submit echo not readable in this sandbox.** The httpbin POST
  is refused by the sandbox egress itself (`curl -X POST
  https://httpbin.org/post` returns 000 while GET returns 200), so
  the submitted value's echo cannot be read here. The fill is
  proven by read-back and the submit is proven to fire; on a box
  with direct internet the same flow lands on `httpbin.org/post`
  echoing the value — verify there.
- **The sandbox egress is host-flaky over time.** During proof,
  `iana.org`, `httpbin.org` and `w3schools.com` all returned 000
  via curl at one point while `example.com` stayed 200; `google.com`
  and `bing.com` homepages stall on `domcontentloaded` in Chromium
  (curl 200); `search.brave.com` gives `ERR_EMPTY_RESPONSE` in
  Chromium. Live tests therefore retry once on egress failures and
  skip (with the reason) if the route is still down, so a dead
  sandbox route never reads as a driver failure. The proof above
  is from the runs where the routes were up.
- **AX refs are stable per snapshot, not across page loads.**
  `Accessibility.getFullAXTree` node ids are assigned per tree
  build, so an `ax:` ref from one observe must not be reused after
  a navigation — take a fresh snapshot (the driver clears
  driver-owned refs on every observe; tab-owned refs are rebuilt
  by the tab's snapshot).
- **Iframe refs need the raw page.** An iframe ref carries its
  frame chain and acts through `frame_locator` when the driver has
  the raw page (both tab types expose it); a tab without a raw page
  raises honest `unsupported` for iframe refs instead of guessing.
- **No raw-CDP transport without Playwright.** The driver uses
  Playwright's CDP session; a host without Playwright (phone /
  Termux profile) has no transport here and keeps the HTTP engine
  — that is the existing profile gate, not a new gap.
- **Login-wall detection is heuristic** (challenge detector +
  sign-in title + password-field + sign-in button). It names the
  wall; it does not log in anywhere and no credentials exist here.
- **Humanized input covers click and fill only** (CDP `Input`
  events via `Humanizer`); the rest of the action set uses plain
  Playwright actions + `Pacing`.
- **Search-submit on JS-overlay search boxes is unverified here.**
  Google's combobox and w3schools' search button open JS
  overlays/suggestion lists rather than navigating in this sandbox;
  the plain-form submit path is proven on httpbin instead. The
  Threads/Jiji/Konga recipes (slice B) will exercise real site
  submits on the user's box.
- **The Clicky join is not built here** — only the bridge
  (`box_for_ref`). A separate round owns screenshot → overlay →
  `[POINT]` → gated click.
