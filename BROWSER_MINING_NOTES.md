# Browser Takeover — Deep-Dive Mining Notes

Date: 2026-12-10. Branch: `feat/browser-takeover`. Read-only research; no repo
code changed, nothing pushed. Sources: GitHub READMEs / docs read via web
search + page fetch on 2026-12-10, plus a read of NoMorals' own
`nomorals/browser/` code in this worktree. Star counts are as reported by
those pages on that date and will drift.

## 0. Where NoMorals already stands (ground truth, this worktree)

- `nomorals/browser/takeover.py` (1,053 lines) — `TakeoverManager`: ONE session,
  owner takes the mouse. One-time expiring token link; new grant supersedes
  old; grant dies on hand-back / expiry / supersede; audit log stores only a
  token-hash prefix; while takeover is active Devon's own actions pause
  (`HandoffSession` HANDED state) so agent and owner never fight for the mouse.
  Config via `TakeoverConfig` / `NM_TAKEOVER_*` env; if no public base URL is
  configured and bind is loopback, the grant is flagged `needs_public_base`.
- `nomorals/browser/takeover-node/server.js` — Node transport: live view is a
  real CDP screencast stream (not per-second screenshots); owner inputs go
  back through the same CDP session. Node validates every request against a
  loopback control endpoint owned by Python and never mints/stores grants.
  If Node is missing, takeover fails loudly instead of issuing a dead link.
- `nomorals/browser/liveview.py` (379 lines) — "Hark-style trust UX": one chat
  message whose screenshot updates per major action, throttled (termux 30s,
  laptop/workstation 8s), hard cap 25 shots/task, finish frame always allowed,
  `edit_media` in place preferred. Opt-in via `live_view=True`.
- `nomorals/browser/handoff.py` (238), `profiles.py` (285), `sessions.py`
  (251), `recorder.py` (351), `snapshot.py` (762), `vision_marks.py` (158),
  `service.py` (3,020, Playwright tabs), `daemon.py` (919, socket IPC),
  `recipe_replay.py` — record/replay already exists in-tree.
- `tests/test_browser_takeover*.py`, `test_takeover_command.py`,
  `test_takeover_node.py`, `test_webnav_takeover.py` exist.
- **Current takeover page look (server.js ~line 393):** bare dark page —
  `background:#111; color:#eee`, image `border:1px solid #444`, amber status
  `#ffb454`, buttons 16px/10px 16px, one green button
  (`background:#2a7`) labelled "✅ Done, take over". Buttons present: Send
  text, Enter, Tab, Done. No address bar, no tabs, no back/forward/reload,
  no zoom, no agent-status, no step log, no "take over / hand back" toggle
  visible in the page itself. This is the single biggest UI gap vs the field:
  every mined project ships a *browser chrome* around the stream; ours ships
  just the stream.

## 1. Per-repo notes

### 1.1 vercel-labs/agent-browser — ~56k stars, Rust, Apache-2.0
- **What:** CLI that gives an AI agent a browser one shell command at a time.
  `snapshot` returns the page as a compact accessibility tree with refs
  (`@e1`); agent acts on a ref, re-snapshots to verify, repeats. Browser stays
  open between commands; each `--session` gets its own daemon + browser.
- **Arch:** native Rust CLI → background daemon → Chrome DevTools Protocol.
  Default Chrome for Testing; can attach to a running Chrome (`--cdp` /
  `--auto-connect`), select Lightpanda or Obscura engine (`--engine`), drive
  Mobile Safari in iOS Simulator, or use cloud providers (Browserbase,
  Browserless, Browser Use, Kernel, AgentCore). `agent-browser mcp` serves MCP
  over stdio. Ships version-matched skills (`agent-browser skills get core`).
  Daemon closes a headless browser after 1h idle, saving state first when
  session persistence is configured. Binaries for macOS/Linux/Windows.
- **Human takeover / live view:** NONE built in. This is the deliberate gap:
  it is a headless agent CLI, not a shared browser. Takeover would have to be
  added on top (attach to its CDP, or stream its screencast).
- **Sessions/profiles:** per-`--session` daemon+browser; persistence is
  opt-in config, saved on idle shutdown.
- **Design/look:** no UI at all — it is a terminal tool. The *idea* to steal
  is the interaction model, not pixels: refs + snapshot-verify loop, loud
  failures (a click fails instead of claiming success when the target is
  hidden/disabled/off-viewport/covered, e.g. by a consent banner).
- **Worth adopting:** (a) the a11y-tree + stable-ref grounding as the agent's
  primary perception (cheap tokens, text-brain friendly — matches the
  decision already recorded in `BROWSER_MINING.md`); (b) the
  snapshot→act→re-snapshot verify loop as the canonical agent loop;
  (c) fail-loud clicks with a `coveredBy`-style reason; (d) a `--help`-grade
  CLI + `doctor` command for setup diagnostics; (e) session-scoped daemons
  with idle shutdown + state save. Note its own docs admit security controls
  (allowlist, action policy, content boundaries) are opt-in and off by
  default — do NOT copy that; NoMorals is fail-closed by design.
- **Trust check:** claims are README/docs claims, not tested here (see §3).

### 1.2 Tencent/BrowserSkill (`bsk`) — ~11k stars (3.6k in first 3 months), MIT
- **What:** "Your agent. Your browser. One connection." Lets any
  shell-capable agent use your *real, already-logged-in* Chrome/Edge without
  interrupting your work. Supports Cursor, Claude Code, Codex, OpenClaw,
  CodeBuddy, WorkBuddy, Pi, Hermes Agent, DeepSeek Harness, Qoder.
- **Arch:** `bsk` CLI → local daemon (tracks sessions/tabs/permissions) →
  browser extension (Chromium 125+, Chrome/Edge; Firefox planned). Agent
  never talks to the browser directly. No MCP server required; `bsk mcp`
  exists for MCP clients. Skill (`bsk install-skill --harness …`) teaches
  the agent the CLI.
- **Human takeover / live view:** the best-designed handoff model in the
  field. (1) Agent works in a separate, visible **Agent Window**, so the
  owner's own browsing is untouched. (2) Existing tabs are only touched via
  an explicit **borrow**: agent asks, owner approves, tab is returned when
  the task ends. (3) First-class **request-help**: on captcha/login/
  confirmation the agent pauses, the owner takes over *in the Agent Window*,
  clears the human-only step, agent resumes from where it stopped — session
  is not lost. (4) Permission toggles live in the **extension's settings**,
  not in CLI flags/env the agent (or a prompt injection) could disable;
  both default ON: "confirm before borrowing tabs" and "allow requests for
  human help". Unattended overrides (`--unattended`, `--no-confirm`,
  `BSK_REQUEST_HELP=off`) are deprecated and cannot override the switches.
- **Sessions/profiles:** reuses the owner's real profile/logins directly —
  no separate profile, no re-login. That is the whole point.
- **Design/look:** no custom browser UI; the Agent Window is a normal
  Chrome window. The UX is in the *protocol* (borrow/return, help request),
  not in chrome. Demo video 81s.
- **Worth adopting:** (a) the **Agent Window** concept — agent tabs live in
  their own window/group, never mixed into the owner's tabs (cf. BrowserOS
  tab groups, §1.3); (b) **borrow/return** as an explicit, approved,
  time-boxed operation (`tab borrow --timeout 60s` bounds the wait, not the
  need for approval); (c) **request-help as a first-class state**, not an
  error — agent pauses, owner acts, agent reconciles the owner's changes
  before continuing; (d) **permissions enforced on the human side**
  (extension/settings UI), not in flags the agent controls; (e) agent
  re-observes after any human intervention instead of assuming state.
- **Caution (documented, not hidden):** because it drives a real
  authenticated session, a prompt-injection on a visited page could trigger
  real actions. Same risk applies to NoMorals' takeover — the pause-while-
  human-acts rule and the approval gate are the mitigations, keep them.

### 1.3 browseros-ai/BrowserOS (neo) — ~14.7k stars, AGPL-3.0
- **What:** a Chromium fork that is "the browser built for your agents".
  Two products from one repo: **neo** (browser your agents drive) and
  **BrowserOS** (browser you drive, with an AI agent built into every new
  tab). Formerly BrowserClaw / Nxtscape. YC S24.
- **Arch:** Chromium fork (C++/Python, ~100 GB to build) + agent platform
  (TypeScript/Rust/Go). One MCP server at `http://127.0.0.1:9200/mcp`
  (`claw-server-rust`); agents (Claude Code, Codex, Cursor, OpenCode,
  Antigravity, VS Code, Zed) connect in one click; auto-discovers installed
  agents. 31-tool MCP server (v0.42.0); Skills/Memory/SOUL.md primitives
  (v0.43.0). One-click import of logins/bookmarks/extensions from Chrome.
- **Human takeover / live view:** agents work signed-in-as-you, each in its
  own **tab group**, while you watch in the same browser — you are literally
  looking at the same window. Hand-off to the human when a login is stuck.
  No separate viewer/tunnel: the browser IS the viewer.
- **Sessions/profiles:** persistent profile, your real logins; per-agent tab
  groups run in parallel.
- **Design/look:** a full browser, so it looks like Chrome with an agent
  layer. README banner ships light + dark SVG variants (theme-aware
  branding). The product decision to steal is "a second browser, just for
  your agents, sitting next to Chrome" — not a replacement, a companion.
- **Worth adopting:** (a) per-agent **tab groups** as the isolation unit
  (cheaper than per-agent profiles, clearer than one shared tab strip);
  (b) **one-click agent connect** (auto-detect installed CLIs, one MCP URL)
  as the onboarding bar to beat; (c) "reads a page as short text, not
  screenshots" as the token-saving default; (d) light/dark-aware UI assets.
  **Do NOT adopt:** forking Chromium. Build cost (~100 GB, C++) is absurd
  for NoMorals; everything neo does at the UI layer can be done with CDP +
  a viewer over the user's own Chrome (BrowserSkill's shape, not neo's).
- **Trust check:** benchmark claims ("63% faster, 40% fewer tokens, ~96%
  tasks finished") are self-reported with "full benchmark write-up not
  published yet" — treat as marketing, not evidence. Do not cite.

### 1.4 browser-use/browser-use — ~123k stars, MIT
- **What:** "Stealth browser infrastructure for AI agents." The biggest
  project in this survey. Three paths: hosted cloud ($0.06/browser-hour,
  stealth + CAPTCHA solving + residential proxies), CLI, Python library.
  v1.0 (Dec 2026): the model writes Python against raw CDP in a persistent
  REPL — "the model, a REPL and CDP, that's the whole agent" (Pydantic AI).
  Claims 97.6% on Stealth Bench V2 (Dec 8, 2026), #1 BrowserArena (91%).
- **Arch:** Python; agent loop over CDP; `browser-use --mcp` serves the same
  Python as one `browser_exec` tool; `browser-use skill install` registers
  a skill; `browser-use --doctor` diagnoses setup. CLI keeps the browser
  running between commands (`open/state/click/type/screenshot/close`).
  Cloud browsers, profiles, recordings, data policies on the hosted side.
- **Human takeover / live view:** not a first-class feature of the OSS
  library — the cloud product has recordings/profiles; the local agent is
  headless-first. The companion **browser-use/web-ui** (§1.5) is where the
  human watches.
- **Sessions/profiles:** cloud profiles; locally, persistent browser
  contexts via Playwright storage state.
- **Design/look:** no UI in the core; the value is the loop + stealth.
- **Worth adopting:** (a) the **REPL-over-CDP** agent loop as an alternative
  grounding to refs (model writes small Python cells, output returns — very
  expressive, but more tokens and more rope; keep refs as default, REPL as
  an advanced mode); (b) `doctor` diagnostics command; (c) **stealth as a
  measured property** — they publish a bench (Stealth Bench V2) instead of
  asserting it; if NoMorals claims stealth anywhere, it should measure it
  the same way; (d) pin-exact versions (`browser-use==1.0.12`, never `>=`)
  — releases move fast and break APIs; same discipline for our Playwright/
  Node deps. **Do NOT adopt:** the cloud dependency, the CAPTCHA-solving
  service, or residential proxies — NoMorals is self-hosted and the human
  IS the CAPTCHA solver (that is what takeover is for).
- **Trust check:** bench numbers are vendor-published; the direction
  (headless gets blocked more) is corroborated by the independent 2026
  measurement study cited by Agent Desktop (§1.8): headless Chromium 15%
  soft-block vs 7% for other configs, 82% of blocks bot-detection
  (arXiv:2606.14525). The exact 97.6% is unverified here.

### 1.5 browser-use/web-ui — ~16.7k stars, Gradio, Python
- **What:** the human-facing UI for browser-use: "Run AI Agent in your
  browser." Gradio app on `http://localhost:7788`; VNC viewer on
  `http://localhost:6080/vnc.html` to watch the agent's browser.
- **Arch:** Gradio + browser-use library + Playwright Chromium; Docker
  Compose or local (`python webui.py --ip 127.0.0.1 --port 7788`).
  `CHROME_PERSISTENT_SESSION=true` keeps the browser open between tasks.
  Multi-LLM (Gemini, OpenAI, Azure, Anthropic, DeepSeek, Ollama…).
- **Human takeover / live view:** VNC viewer is watch-only in the basic
  setup; persistence is the feature — "keep the browser window open
  between AI tasks, allowing you to see the complete history and state."
  Custom-browser support: point `BROWSER_PATH` / `BROWSER_USER_DATA` (or
  `CHROME_PATH` / `CHROME_USER_DATA`) at your own Chrome to reuse logins;
  you must close all Chrome instances first and open the WebUI in a
  *different* browser (Firefox/Edge) because the agent owns the Chrome
  instance. HD screen recording; generates Playwright scripts + history
  GIFs of agent runs; DeepResearchAgent can resume a task by `task_id`.
- **Sessions/profiles:** persistent sessions; own-browser reuse.
- **Design/look:** Gradio default chrome (functional, not beautiful) + a
  VNC tab. The lesson is negative: a generic Gradio form + raw VNC feels
  like a dev tool, not a product. NoMorals' takeover page should not look
  like this.
- **Worth adopting:** (a) **history GIF / session replay** of an agent run
  (NoMorals has `recorder.py` — surface it as a replay, not just a log);
  (b) **resume by task id** (already the shape of Pilion's session/resume,
  §1.9); (c) the "use your own browser" env-var pattern as a documented
  escape hatch; (d) configurable max-steps + generated Playwright script
  export (pairs with NoMorals' `recipe_replay.py`).

### 1.6 lightpanda-io/browser — ~43k stars, Zig, beta
- **What:** "The headless browser built from scratch for AI agents."
  Not a Chromium fork, not WebKit — a new browser in Zig. Claims 16×
  lighter / 9× faster than Chromium on 933 real pages (123 MB vs 2 GB peak
  for 100 pages; 5s vs 46s). JS via V8; partial Web APIs (WIP); CDP-compatible
  with Playwright/Puppeteer/chromedp. No native Windows binary (WSL only).
- **Arch:** single binary / Docker (`lightpanda/browser:nightly`, CDP on
  9222); `lightpanda agent` REPL drives the browser in plain English or
  slash commands (Anthropic/OpenAI/Gemini/Vertex/Mistral/HF/Vercel AI
  Gateway/OpenRouter/Ollama/llama.cpp/Codex); `lightpanda fetch/serve/run`.
  **PandaScript:** an agent session's output is vanilla JS + small native
  browser primitives; `/save` exports it, `lightpanda run script.js`
  replays it — deterministic, token-free, no model at runtime.
- **Human takeover / live view:** none — headless by design ("opinionated:
  without graphical rendering"). A fork adds experimental `--headed`.
- **Sessions/profiles:** none meaningful for takeover; it is a fetch/render
  engine.
- **Worth adopting:** (a) **PandaScript as a pattern, not the binary**:
  "prototype with the LLM, ship the deterministic script" is exactly
  NoMorals' `recipe_replay.py` idea — record a successful agent run as a
  replayable script and re-run it with zero tokens; (b) the lightweight
  engine as a *future* fast path for read-only fetch/extract work where a
  full Chromium is overkill — but only after testing, because Web API
  coverage is partial and Playwright compat is explicitly not guaranteed
  across versions. **Do NOT adopt as the takeover engine:** no headed mode,
  no rendering a human can take over, no Windows binary (NoMorals' user
  is on a Windows box).
- **Trust check:** the 16×/9× numbers are the project's own benchmark on
  its own corpus; plausible for a no-rendering engine, but "faster at
  fetching" is not "better at browsing". Untested here.

### 1.7 h4ckf0r0day/obscura — ~39.6k stars, Rust, Apache-2.0
- **What:** "The open-source headless browser for AI agents and web
  scraping." Rust engine, real JS via V8, CDP endpoint, drop-in replacement
  for headless Chrome with Puppeteer/Playwright. Now with **native
  rendering**: screenshots, live screencast, PDF export without Chromium.
  Claims ~30 MB/instance vs 200+ MB headless Chrome, ~70 MB binary.
  Inspired Cloudflare Kitesurf's first prototype. MCP server built in
  (`obscura mcp`, stdio or `--http` on 8080). `OBSCURA_CDP_TOKEN` for the
  CDP endpoint. Docker: `h4ckf0r0day/obscura`.
- **Human takeover / live view:** screencast exists (native rendering), but
  no takeover UX / human-in-the-loop flow is documented — it is an engine,
  not a shared browser.
- **Worth adopting:** (a) as a *pluggable engine* behind NoMorals' CDP
  abstraction — agent-browser already lists `--engine obscura`
  (experimental); NoMorals' `BrowserService` could one day speak CDP to
  Obscura for cheap parallel sessions; (b) the **token on the CDP endpoint**
  (`OBSCURA_CDP_TOKEN`) as a pattern — CDP with no auth is the hole in
  several of these projects (see §1.8/§1.13 notes). **Do NOT adopt** as the
  takeover engine yet: rendering is new/evolving (long-tail CSS incomplete),
  and an independent review (ScrapeOps, Dec 2026) found detectable CDP
  automation flags in every session and ranked it #9 of 15 on success rate
  — i.e. the stealth claims are contested. Test before judging, don't ship
  on the README.
- **Trust check:** contested stealth; treat "stealthy" as unproven.

### 1.8 sevenseven-tech/agent-desktop — ~0 stars (Oct 2026, new), Python
- **What:** "Agent Desktop" — an open-source containerized Linux desktop
  where a human and an AI agent work the *same browser session* at the same
  time. Blog: "AI Agents Need a Real Browser".
- **Arch:** three composable layers: `base/` (Debian slim, XFCE, TigerVNC,
  noVNC 1.7 HTTPS auto-resize, Firefox ESR + Chromium) → `cdp/` (Chromium
  autostart with `--remote-debugging-port`, stdlib CDP forwarder
  0.0.0.0:9223 → 127.0.0.1:9222) → `mcp/` (playwright-mcp 0.0.83 pinned,
  exactly 25 `browser_*` tools, + desktop-actions server with 8 tools over
  xdotool: screenshot/click/type_text/key/scroll/list_windows/
  activate_window/open_url). One auth proxy (port 8931, bearer token +
  Origin allowlist), one audit stream, path-routed `/mcp` + `/desktop`.
  Only noVNC (6080) is published; CDP/MCP stay cluster-internal or
  loopback-bound. Self-signed noVNC cert generated at first start.
- **Human takeover / live view:** human connects over noVNC in the browser
  over HTTPS and logs in like a normal person (password/2FA/CAPTCHA); agent
  connects over CDP+MCP and drives the *same* browser — same tabs, cookies,
  logged-in state. "Human-grade login, machine-grade driving."
- **Sessions/profiles:** profile on a volume; session survives restart.
  Chromium refuses `--remote-debugging-port` on the default profile, so the
  profile lives in a dedicated `--user-data-dir` pinned to a stable
  container hostname.
- **Design/look:** a full XFCE desktop in the browser (noVNC) — the human
  gets a *desktop*, not just a browser tab. Heavyweight but complete.
- **Worth adopting:** (a) the **layered composability** (base → cdp → mcp,
  each optional) as a packaging lesson; (b) the **port/auth table** as a
  security pattern — exactly one published port, everything else loopback,
  one token, one audit stream; (c) the **pinned-tool-count honesty**
  ("the 25 is not marketing — `tools/list` returns exactly 25") as a
  testing standard for our own MCP surface; (d) the dedicated
  `--user-data-dir` workaround for the CDP/default-profile conflict —
  directly relevant if NoMorals ever attaches CDP to the user's real
  Chrome. **Do NOT adopt** the full-desktop container for NoMorals' main
  path: the user is on a Windows box, and a Linux container desktop is the
  wrong shape there; keep it as the VPS/headless-host option.
- **Trust check:** tiny/new (0 stars, 1 contributor, Oct 2026). Ideas are
  sound and the write-up is unusually honest about its own limits; the
  code itself is unvetted here.

### 1.9 echoVic/pilion-browser — MIT, Electron 43/44, 8 agents out of the box
- **What:** "Desktop browser for ACP agents: connect Claude Code, Codex,
  Gemini CLI, OpenCode, Pi or Grok Build, locally or over SSH, and let them
  drive the browser through MCP with approvals, takeover and session
  resume." Also Orca, Blade. Closest in spirit to what NoMorals wants.
- **Arch:** Electron desktop app (Node 22.13+, pnpm 10). Agent Client
  Protocol (ACP) adapters auto-detected, installed on demand into Pilion's
  data dir without touching the global CLI (pinned versions, e.g.
  `@agentclientprotocol/claude-agent-acp@0.89.1`). Browser exposes tabs
  over MCP: `browser_snapshot` / `browser_screenshot`, navigate/click/type,
  `browser_skills_list` / `browser_skills_play`. External CLI/MCP over a
  Unix domain socket (19 tools; no `browser_request_human`, no skill
  replay, no scheduled tasks externally); `cli.token` file credential,
  revocable per client. Tab ACL per principal: an agent only operates tabs
  it opened. Pages run in an isolated Electron `WebContentsView` sandbox;
  no arbitrary JS execution.
- **Human takeover / live view:** the most complete UX in the survey.
  Layout is **three panes: left = tabs + history, middle = the web page,
  right = agent chat**. Modes: default **full-access** (still fully
  audited) vs **approve-before-action** — every navigation/click/keystroke
  waits for your Allow; one click takes the wheel back. **Take over**
  pauses the current turn but keeps conversation, space, tabs, history;
  **Continue task / Hand back** resumes the agent on the same tab.
  Keyboard: `⌘/Ctrl+Shift+O` lists all agent tasks. Remote agent over SSH
  drives the browser on *this* machine, login state stays local.
  Scheduled tasks (interval/daily/weekly/cron) with 60s auto-deny on
  approvals when unattended; agent creating/deleting scheduled tasks always
  needs human confirmation. Max 4 ACP sessions, one personal workspace.
- **Sessions/profiles:** chats keep the ACP session id and reconnect via
  `session/resume` / `session/load` — a restart never means starting over.
  Agent-opened tabs stay in the background, woken only when rendering or
  input is needed.
- **Design/look:** a real desktop browser with an agent sidebar — the
  reference layout to copy: tabs/history left, page centre, agent right.
  Buttons that matter: Take over / Continue task / Hand back / Allow (per
  action) / Allow whole task. Permission switch in the input box (flip to
  approve-before-action for payment/publish/delete).
- **Worth adopting:** (a) the **three-pane layout** as the takeover UI
  target; (b) **approve-before-action as a per-task mode switch**, not a
  global setting — with "Allow whole task" as the escape valve; (c)
  **takeover that preserves everything** (conversation, tabs, history) and
  resumes on the same tab; (d) **record once, replay as a skill**
  (`browser_skills_play`) — same idea as PandaScript (§1.6) and NoMorals'
  `recipe_replay.py`, but surfaced as a user-facing feature with a name;
  (e) **tab ACL per principal** — an agent only touches tabs it opened;
  (f) **remote agent over SSH, browser local** — the exact shape for
  "agent on a VPS, browser on the user's Windows box". **Do NOT adopt:**
  Electron as the shell (NoMorals already has Telegram/WhatsApp/web chat
  surfaces; a browser-based viewer fits better than a new desktop app), or
  the unsigned-installer distribution (SmartScreen/`xattr -cr` friction).
- **Trust check:** README claims are detailed and internally consistent;
  live behaviour untested here.

### 1.10 julianosig/easi.run — ~184 stars (Nov 2026), AGPL-3.0, Rust
- **What:** "Self-hosted Chrome sessions for you and your AI agents. MCP,
  live human takeover, saved profiles, drag-and-drop files, downloads and
  audio." One command on your own Linux server; every agent gets its own
  real Google Chrome.
- **Arch:** Docker; per-session isolated Chrome in its own sandbox
  (own containers, no private-network access, public web over HTTPS only);
  built-in MCP server + REST API; custom **Rust streaming engine** (still
  content as lossless tiles, motion as AV1 over UDP, with sound) instead
  of VNC; npm/PyPI-style clients via MCP/REST; Playwright/Puppeteer/
  Selenium compatible.
- **Human takeover / live view:** one click to take over from the session
  bar; agent waits; hand back and it continues. **"Needs you" state:**
  when the agent hits login/CAPTCHA/2FA it asks for you and says why —
  session shows *Needs you* with the time it asked; a signed webhook can
  notify Slack/Discord/your tool. **Credential redaction:** user-typed
  credentials / inputs of 4+ chars are masked as `[redacted]` so the agent
  cannot read private passwords. Agent reads a11y tree + screenshots,
  clicks/types with a real pointer/keyboard, batches actions, reads page
  structure by CSS selector, uploads/downloads with approval by default.
- **Sessions/profiles:** persistent sessions bring back logins, site data
  (caches aside), history, preferences on resume; **encrypted with a key
  only your password unlocks**; per-agent tokens choose which saved
  sessions each agent may resume. Updating easi.run saves running sessions
  first and reports a failed save.
- **Design/look:** a session bar over a live window; per-session watch
  link; session recording (server-side, high quality, optional camera/mic);
  **action timeline** per session (who did what, how it went; typing kept
  as a character count); chat-with-your-agent beside the page (terminal
  sidebar, resizable, partly see-through). Files/sound/clipboard "just
  work": drag a file onto the page, page's own upload button, downloads
  straight to Downloads, hear the page, copy/paste both ways.
- **Worth adopting:** (a) the **"Needs you" state with reason + timestamp**
  + webhook notify — NoMorals should surface this in chat, not just a bare
  link; (b) **credential redaction during takeover** (mask what the owner
  types from the agent's view) — NoMorals' audit log already avoids tokens;
  extend the principle to keystrokes; (c) **encrypted saved profiles**
  unlocked by the owner's password, with per-agent resume tokens; (d) the
  **action timeline** (who/what/outcome) as the audit surface — NoMorals
  has `recorder.py` + audit log; make it visible per session; (e) the
  **session bar** as the control strip (take over / hand back / record /
  status) — the concrete UI pattern for fixing §0's bare page; (f) file
  drag-drop + downloads + audio + two-way clipboard as the "normal browser"
  checklist. **Do NOT adopt:** the custom Rust AV1 streaming engine (big
  build, marginal gain over CDP screencast for one user), or Docker-only
  Linux-server deployment as the only path.
- **Trust check:** small/new (184 stars); "clean on BrowserScan, sannysoft,
  rebrowser's bot detector" is a self-tested claim, unverified here.

### 1.11 AetherAI3/agent-browser — ~14 stars, Apache-2.0, Python
- **What:** "See what your agent sees. Self-hosted Chrome for AI agents
  with bounded API control, live noVNC takeover, npm/PyPI clients, and MCP
  servers." The smallest, most focused project in the survey — and the
  closest architectural cousin to NoMorals' current takeover.
- **Arch:** `docker compose up --build` starts Xvfb + x11vnc + noVNC + API;
  **one headed Chrome session**; agent drives it through a small JSON API
  (4 calls: `session/create`, `navigate`, `snapshot`, `session/end`);
  clients: `aether-browser` on npm and PyPI; MCP server (official registry
  `io.github.AetherAI3/agent-browser`, v0.2.2). Patchright installs Chrome
  Stable. Both user-facing listeners bind to numeric loopback. Local
  loopback needs no bearer token by design; controller vs observer tokens
  (`AGENT_BROWSER_CONTROLLER_TOKEN` / `AGENT_BROWSER_OBSERVER_TOKEN`)
  when authenticated.
- **Human takeover / live view:** live view at `127.0.0.1:6080/vnc.html`;
  agent hits a 2FA prompt it cannot answer and stops; human types the code
  into **the displayed session**; agent continues. That is the whole flow,
  demonstrated in an 18-second recording. "Bounded API control" is the
  design claim: a small API surface, documented limits, capture
  provenance/checksums.
- **Sessions/profiles:** one session, one headed Chrome; profile persistence
  is via the Chrome profile in the container.
- **Worth adopting:** (a) the **four-call API** as a discipline — NoMorals'
  takeover control surface should stay small and enumerated, not grow into
  a second browser automation API; (b) **controller vs observer tokens**
  (write vs read-only health/snapshot) — NoMorals has the one-time grant
  token; adding a read-only observer token for the watch-only live view
  would let the owner *watch* without holding a takeover grant; (c) the
  **"agent stops, human types, agent continues" demo** as the acceptance
  test for NoMorals' takeover — record the same 18-second flow on the
  Windows box. **Do NOT adopt:** noVNC + Xvfb + Docker as the transport
  (NoMorals already has the lighter CDP-screencast Node transport); the
  loopback-no-token default (fine for them, but NoMorals' grant-token model
  is stronger — keep it).
- **Trust check:** very small (14 stars, last push Oct 27, 2026); claims
  are modest and match the architecture, so they are credible but
  thinly-evidenced.

### 1.12 LvcidPsyche/auto-browser — v1.19.1 (Dec 6, 2026), MCP-native
- **What:** "Give your AI agent a real browser, with a human in the loop."
  Self-hosted, MCP-native browser control plane for authorized workflows.
- **Arch:** three parts — browser-node (Chromium + Xvfb + x11vnc + noVNC),
  FastAPI controller (REST, MCP over HTTP, stdio bridge, policy rails:
  approvals + audit), data dir (runtime artifacts, auth state, audit logs).
  Docker Compose, all published ports bound to 127.0.0.1 by default.
  Clients: `pip install auto-browser-client`, `uvx auto-browser-mcp`.
  Playwright versions CI-enforced to match exactly between pip controller
  and npm browser-node (a one-sided bump can crash-loop a deployment).
  MCP tool profile `curated`: 20 tools (21 with a vision model) — sessions,
  observe/screenshot, `execute_action`, page/download reading, tabs, auth
  profiles. Dashboard at `:8000/dashboard`, API docs at `:8000/docs`,
  noVNC at `:6080/vnc.html?autoconnect=true&resize=scale`.
- **Human takeover / live view:** noVNC takeover of the same live session
  any time a site flow gets brittle; named auth profiles = login once,
  reuse later. **Approvals + audit trails + PII scrubbing + "Witness
  receipts" + protection profiles** as policy rails. Publicly self-audited
  (`docs/audits/2026-08-execution-audit.md` documents safety controls
  that *reported success while doing nothing*, with reproductions + fixes).
- **Sessions/profiles:** named auth profiles; per-session isolation option.
- **Worth adopting:** (a) the **curated 20-tool MCP profile** as the size
  to aim for (small enough to audit, big enough to browse); (b) **PII
  scrubbing + Witness receipts** in the audit trail — NoMorals' audit log
  should scrub secrets the same way; (c) the **exact-version pinning
  enforced in CI** for Playwright/controller/browser-node — adopt the
  discipline, it prevents the exact class of breakage NoMorals has hit
  before; (d) the **operator dashboard** (`/dashboard`) as the model for a
  NoMorals takeover/sessions page: sessions, observe, auth profiles, audit.
  (e) The self-audit doc as a practice: write down where our own controls
  could report success while doing nothing, and test them.
- **Trust check:** the public self-audit *increases* trust (they found and
  fixed their own fail-open controls). Version-pinning story is credible
  because it is stated as a failure mode, not a feature.

### 1.13 Yinglianchun/SameWindow — 48 stars, NC-SA 1.0, Python+MCP
- **What:** "One browser. Two sets of hands." A persistent, dedicated
  Chrome shared by a person and an AI agent — the window can live on a
  Linux VPS (viewed through noVNC) or run natively beside the person in
  split mode. Public shared-browser core only (no chat client, no assistant
  prompts, no accounts).
- **Arch:** Xvfb → Openbox → Chrome → x11vnc → noVNC; Playwright/CDP
  control service (tab, snapshot, click, type, key, automatic visible
  cursor feedback); Python MCP façade (14 core tools by default); read-only
  X/Xiaohongshu feed tools; small start/stop dashboard so the heavy browser
  stack can **sleep** until needed. Split deployment: agent on the server,
  visible browser beside the person; frames stay on localhost, small control
  calls cross an SSH reverse tunnel. Windows native mode: real Chrome +
  transparent cursor layer, no Docker/WSL/VNC.
- **Human takeover / live view:** both sides share the same tabs, history,
  focus, authenticated profile — there is no handoff ceremony at all, which
  is the point ("browse together"). **Two visible cursors** in Windows
  native mode (human + agent cursors on screen at once). Optional
  "Browse together" semantic events (deliberate clicks, dwell, stable page
  text, near-pointer moments) — consent-controlled by the person from the
  viewer; the agent cannot enable it. Snapshot refs are snapshot-scoped
  (`s42:e1`); a new snapshot invalidates previous refs for that tab; stale
  tab refs are rejected, never silently re-targeted. Clicks fail fast with
  an `obstructed` error + compact `coveredBy` summary. Login/password/OTP/
  identity/checkout/payment pages are **blocked from snapshots and actions
  by default**. Agent cannot access cookies, browser storage, arbitrary JS,
  arbitrary CSS selectors, or screenshots through the public tools.
- **Sessions/profiles:** persistent dedicated Chrome profile; dashboard
  start/stop without deleting the profile; sleep mode.
- **Design/look:** muted badge palette in the README (mauve/grey/teal);
  screenshots show the dual-cursor window, a sleeping-browser lifecycle
  dashboard, and a browse-together chat integration. The product idea is
  ambient: browsing *together*, not handing a baton back and forth.
- **Worth adopting:** (a) the **dual-cursor** idea — show the agent's cursor
  distinctly from the owner's in the live view, so the owner can see what
  Devon is *about to* do (cavaldos does this too, §1.14); (b)
  **snapshot-scoped refs** (stale refs rejected, never silently re-targeted)
  — a correctness rule NoMorals' snapshot code should check itself against;
  (c) **fail-fast `obstructed` + `coveredBy`** (same as agent-browser §1.1 —
  convergent, adopt it); (d) **sensitive-page blocklist for agent actions**
  (login/payment pages agent-read-only by default — the owner acts there);
  (e) **sleep mode** for the heavy browser stack (start/stop dashboard
  without losing the profile) — directly relevant to the Windows box, where
  a resident Chromium costs RAM; (f) **browse-together events as a
  consent-gated, human-enabled channel** — the agent never turns on
  observation of the human. **Do NOT adopt:** the NC-SA 1.0 licence for
  code reuse (non-commercial + share-alike; read ideas, don't copy code),
  or the "no handoff ceremony" model wholesale — NoMorals' owner is often
  *not* watching, so the explicit grant/hand-back ceremony is still needed.
- **Trust check:** small (48 stars, 23 commits, Jul 2026). The README is
  unusually precise about failure modes (stale refs, obstructed clicks,
  sensitive pages), which reads as built-from-experience, not marketing.

### 1.14 cavaldos/agent-browser-use — 15 stars, AGPL-3.0, Rust
- **What:** "Let AI coding agents drive a real browser over MCP while you
  watch every step live and take over at any time." Single native binary
  (Rust), one headless Chrome, Playwright-MCP-style tools, web viewer on
  `:3000`, MCP on `:3000/mcp`.
- **Arch:** no Docker, no X server, no video encoder. Engines: chromium /
  chrome / edge / brave / vivaldi / headless-shell (lightest) / obscura
  (experimental, never auto-chosen). `-cdp-url` attaches to an already
  running browser. Everything in one folder `~/.config/agent-browser-use/`
  (chrome-profile/, downloads/, …). `-agent-speed` paces cursor/typing;
  `-agent-idle 15s` hands control back after agent idle; `-tunnel` opens a
  built-in Cloudflare tunnel public link (with password; switch off and the
  link dies); `-pw` password for UI + `/mcp`.
- **Human takeover / live view:** the best *viewer UI* in the survey.
  Viewer shows the agent's cursor, the element it is acting on, and a log
  of every step, with one-click **Take over** or **Block agent**. **Pick an
  element**: pick button → short code (`el-1d2a`); agent looks it up via
  `browser_get_element`. **Shared browser room**: you and the agent share
  one Chrome; take control or block anytime. **Inspect (DevTools)**:
  `</>` button docks Chrome DevTools under the screen. **Assets tab**:
  screenshots, copied text, picked elements, downloads kept in a sidebar;
  survive restart. **Record a flow** → flow id (`flow-3fa9c1`); replay via
  `browser_run_flow` (repeat N×, override inputs); Flows tab to view/edit/
  rename/export; passwords never stored. **Share with a public link**:
  one switch, copy link + password, no router setup.
- **Sessions/profiles:** cookies in a profile folder; sign in once, agent
  reuses. Each MCP connection keeps its own current tab (up to shared tab
  limit, default max 4 tabs); disconnecting releases tabs without closing
  them; tabs share the profile/logins.
- **Design/look:** the screenshot captions are the spec: "The agent is in
  control: cursor, captions and step log." Viewer = stream + caption per
  step + chat log + Take over / Block agent buttons + Assets sidebar +
  Flows tab + DevTools dock. This is the UI to beat.
- **Worth adopting:** (a) the **viewer layout** (stream + step captions +
  step log + Take over / Block agent + Assets sidebar) as the direct
  template for rebuilding NoMorals' bare takeover page; (b) **Block agent**
  as a distinct button from Take over (stop the agent without taking the
  mouse yourself); (c) **Pick an element** — owner points at something and
  the agent acts on it (`el-…` code), i.e. human-to-agent pointing, the
  reverse of takeover; (d) **Record a flow → replay with inputs** as the
  user-facing name for `recipe_replay.py`; (e) **agent-idle auto-hand-back**
  (15s default) — if Devon goes quiet, control returns without the owner
  having to click; (f) **one-switch public link with password, off = dead**
  — same shape as NoMorals' grant, but as a visible toggle; (g) multi-
  engine support including Brave/Edge/Vivaldi (the user's real browser,
  not just Chromium). **Do NOT adopt:** AGPL-3.0 code reuse without a
  licence decision; the "single binary, no Docker" packaging is nice but
  NoMorals is Python-first — copy the UI, not the binary.
- **Trust check:** tiny (15 stars, Nov 2026). The feature list is long for
  the project's age — verify each claimed feature in a trial run before
  treating it as proven, especially flow replay and the element picker.

### 1.15 praxagent/teamwork — display shell (Slack-like UI for agent teams)
- **What:** agent-agnostic collaboration shell — chat, channels, task
  board, file browser, embedded terminal, **live browser screencast** —
  while you bring your own agent framework via REST + WebSocket.
- **Arch:** pure display shell since v0.2.0 (built-in agent logic removed);
  external agent (e.g. Prax) provides the intelligence. Embedded terminal
  via xterm.js + Docker exec; live browser screencast streams the Chrome in
  the agent's sandbox; **"Take Over"** button gives the human mouse +
  keyboard, then hands it back. Agent-first CLI (`teamwork-agent <cmd>
  '<json>'`, JSON in/out, named errors).
- **Worth adopting:** (a) the **chat-left / browser-right split** ("chat
  with your agent on the left while watching it browse on the right") as
  an alternative layout to Pilion's three panes — for NoMorals this maps
  to Devon chat beside the live view; (b) the **Take Over button as a
  labelled, always-visible control** in the screencast pane, not buried in
  a menu; (c) the dumb-terminal separation: the viewer is display-only,
  the agent is elsewhere — a healthy boundary that matches NoMorals'
  Python-owns-grants / Node-owns-stream split.
- **Trust check:** read-only (README-level); the interesting claim is the
  layout, which is cheap to copy and easy to verify by looking.

### 1.16 Hermes family — browser-viewer plugin + Bot Screen + Dots
- **browser-viewer plugin** (`vittoriocompagno/hermes-browser-viewer`,
  v0.3.5, MIT; Hermes ≥0.23.1): "See the browser your Hermes agent is
  driving, live, from your phone or laptop, and take the keyboard when it
  needs you." Agent → CDP → managed Chromium (persistent profile); JPEG
  screencast streamed to a web page; owner clicks/types/scrolls/pastes;
  agent carries on in the same logged-in browser. Streaming server is a
  detached process (outlives the chat session; shuts down after 60 min
  with no open window). **Follow mode**: page follows the tab the agent
  works on, pins to the tab you are using while you type. Several windows /
  several browsers at once, each with its own persistent profile (e.g. one
  per account). Setup: `hermes plugins install …; hermes plugins enable
  browser-viewer; hermes browser-viewer start` prints a login link.
- **Hermes Bot Screen** (hermes-agent docs): on a headless Linux gateway,
  each bot gets its **own desktop** (Xfce, TigerVNC) streamed into Hermes
  Desktop; watch, take over at login/2FA/CAPTCHA/payment, hand back. The
  docs are unusually honest about the threat model: the control "lease" is
  a tool-level fence, not an OS boundary; any process as the same OS user
  can reach the RFB socket, X display, profile, and lease file; the CDP
  port on loopback is reachable by *any* local user. Lease decisions are
  cached up to 250 ms; the viewer's single-use 30-second `display_ticket`
  travels as a URL query param (noVNC can't negotiate subprotocols), so a
  reverse proxy's access log may record an already-spent ticket.
- **Dots-hermes** (Android messenger for Hermes Agent): live browser screen
  at ~3 fps while watched; takeover via `browser_request_takeover` tool
  (agent must call it — not guaranteed); what you type goes to the page
  only, never to the chat/model. GitHub-style activity heatmap; per-browser
  tokens revocable from the phone; `DOTS_TOKEN` never leaves the phone.
- **captcha-takeover skill** (`beyahcuruk-del/captcha-takeover`, MIT):
  framework-agnostic human-takeover infra over CDP (Hermes/Playwright/
  Puppeteer/Selenium): headed Chrome on Xvfb, noVNC on :6080, tunnel
  options compared (Cloudflared quick tunnel = public, anyone with the URL
  can connect, VNC password is the only auth; Tailscale = private VPN;
  SSH local-forward = localhost). Agent sends the user **a single URL**;
  user solves the CAPTCHA from their phone in seconds.
- **Worth adopting:** (a) **follow mode** (view follows the agent's active
  tab, pins to the owner's tab while typing) — fixes the "which tab am I
  looking at?" confusion; (b) **phone-first takeover** — the owner is often
  on Telegram/WhatsApp on their phone, so the takeover page must work on a
  phone screen (touch, no hover, big buttons) — NoMorals' current page is
  at least touch-capable (`touch-action:none`), keep that; (c) **what you
  type goes to the page only, never to the chat/model** — state this
  explicitly in NoMorals' takeover UI (it is a privacy promise the owner
  should see); (d) **per-account browser profiles** (one profile per
  account, several windows at once); (e) the **threat-model honesty** of
  the Bot Screen docs — NoMorals should document the same way that the
  grant token is a tool-level fence and loopback CDP is reachable by local
  processes; (f) the **single-URL handoff** (one link, phone-solvable) as
  the delivery shape — already NoMorals' model, keep it; (g) the detached
  streaming server with idle shutdown (60 min, no open window) as a
  resource rule.
- **Trust check:** plugin version numbers and requirements are specific
  and checkable; the 3 fps figure for Dots is stated as a limit, not a
  feature — credible.

### 1.17 sorcerai/reach — containerized desktop sandbox, Rust CLI + MCP
- **What:** "AI-drivable containerized desktop sandbox." Ubuntu 24.04 +
  Xvfb + openbox + x11vnc + noVNC + Chrome + Playwright + Scrapling;
  Rust CLI manages sandbox containers; MCP server (`reach serve`, SSE
  :4200) exposes 11 tools: screenshot, click, type, …,
  **`auth_handoff`** (pause at login, return noVNC URL),
  **`live_view`** (noVNC URL + display info).
- **Worth adopting:** (a) **`auth_handoff` as a named tool** — the agent
  explicitly pauses at a login and returns the noVNC URL; NoMorals has
  this flow but not as a named, callable tool with that name; (b) the
  supervisor health/metrics API (:8400) as a pattern for takeover
  observability; (c) per-sandbox resolution control (`reach create
  --resolution 1280x720`). **Do NOT adopt** as the main path: container
  desktop, same caveat as §1.8.
- **Trust check:** README-level only; Phase 1 complete, Phase 2 in
  progress — young.

### 1.18 agentrhq/webcmd — ~2.8k stars, Apache-2.0, TypeScript
- **What:** "Self-learning browser infra for AI agents." The distinctive
  idea: the browser *learns* — first visit is live browser control; usage
  accumulates into a **sitemap memory** (pages, states, actions, workflows,
  APIs, pitfalls, fallback paths); eventually a workflow compiles into a
  deterministic `webcmd <site> <command>` adapter that later runs with
  **zero model tokens**. Four layers: 0 live browser → 1 sitemap memory →
  2 CLI authoring → 3 deterministic CLI execution. Claims BU Bench V1
  best accuracy (67%), lowest cost/task ($0.255), fewest turns (9.8);
  README claims up to 90% lower token spend.
- **Arch:** `webcmd` CLI → local daemon (127.0.0.1:9777) → CloakBrowser
  (patched Chromium, `~/.cloakbrowser/`, fingerprint patches compiled in)
  via `playwright-core`. Profiles are cookie jars; sessions are independent
  browser windows within a profile; session IDs immutable, profile-scoped,
  safe to reuse; parallel agents use separate sessions. `browser run`
  executes one Playwright-style program in a fresh QuickJS sandbox.
  Seven skills ship (`webcmd-usage`, `smart-search`, `webcmd-browser`,
  `webcmd-browser-sitemap`, `webcmd-sitemap-author`, `webcmd-adapter-author`,
  `webcmd-autofix`). Learning is quiet/selective: live browser is always
  truth, never explores just to learn, memory failure never blocks the task.
- **Human takeover / live view:** not a feature — this is the memory layer,
  not a shared browser. Its relevance is adjacent: it makes repeat visits
  cheap so the takeover is needed less often.
- **Worth adopting:** (a) the **sitemap memory** concept — NoMorals
  already has recall/memory machinery; a per-site navigation memory
  (pages/states/actions/pitfalls/fallbacks, learned from real runs, served
  back to the next run) is the highest-leverage idea in this whole survey
  for *reducing* takeover frequency; (b) **profiles = cookie jars,
  sessions = windows within a profile** as the cleanest statement of the
  model — adopt the vocabulary; (c) **"explore once, learn the workflow,
  reuse the command"** as the stated rule, with deterministic replay
  (`recipe_replay.py` / PandaScript, §§1.5–1.6, are the same idea in
  different clothes — three independent projects converging is strong
  evidence); (d) **memory failure never blocks the task** as a design rule
  for any learning layer. **Do NOT adopt:** CloakBrowser (patched Chromium
  with compiled-in fingerprint patches) — fingerprint patching is a
  maintenance treadmill and the wrong fight for a single-user system whose
  human solves challenges; the BU Bench numbers are vendor-published and
  unverified here.
- **Trust check:** the memory model is well-specified and the "live browser
  is always truth" rule is the right hedge against stale memory. The 90%
  token claim is marketing-shaped; the mechanism is what matters.

### 1.19 agent-browser landscape note (engines, not takeover)
- Lightpanda (§1.6) and Obscura (§1.7) are *engines*. agent-browser
  (§1.1) already treats them as pluggable `--engine` values. NoMorals
  should keep the same seam: `BrowserService` speaks CDP; the engine
  behind CDP (Chromium / Lightpanda / Obscura / headless-shell) is a
  config choice, not a rewrite. That seam is what makes the "test before
  judging" rule cheap: swap the engine, run the same takeover acceptance
  flow, compare.

## 2. What the takeover UI must offer (synthesis — normal browser + more)

Normal-browser checklist (every mined viewer has most of these; NoMorals'
current page has almost none — see §0):
address bar + navigation (back / forward / reload / home), tab strip
(new / close / switch tab), zoom, find-in-page, downloads list, file
upload / drag-drop, copy/paste both ways, audio, DevTools dock, extensions
entry point, bookmarks/history.

Beyond-a-normal-browser (the differentiator, all mined from above):
- **Take over / Hand back** toggle + **Block agent** (separate buttons,
  always visible) — cavaldos §1.14, Pilion §1.9.
- **"Needs you" banner with reason + timestamp** + notify (webhook/chat)
  when the agent asks for help — easi.run §1.10.
- **Agent status**: whose turn it is (agent / owner), what the agent is
  doing now, step captions + step log — cavaldos §1.14, Pilion §1.9.
- **Agent cursor shown distinctly** from the owner's cursor; element the
  agent is acting on highlighted — SameWindow §1.13, cavaldos §1.14.
- **Pick an element** for the agent (owner points, agent acts) — cavaldos.
- **Follow mode** (view follows agent's tab; pins to owner's tab while
  typing) — Hermes §1.16.
- **Approve-before-action mode switch** (per task, in the input box) +
  "Allow whole task" — Pilion §1.9.
- **Session bar**: take over / hand back / record / status / public-link
  toggle — easi.run §1.10.
- **Assets sidebar**: screenshots, copied text, picked elements, downloads
  — cavaldos §1.14.
- **Flows tab**: record once → replay with inputs, rename/export — cavaldos
  §1.14, Pilion §1.9, webcmd §1.18, Lightpanda §1.6.
- **Action timeline**: who did what, outcome, typing as character counts —
  easi.run §1.10.
- **Credential redaction**: what the owner types is masked from the agent
  ("goes to the page only, never to the chat/model") — easi.run §1.10,
  Hermes Dots §1.16.
- **Borrow/return** for the owner's own tabs, with approval — BrowserSkill
  §1.2.
- **Sleep / wake** the heavy browser stack without losing the profile —
  SameWindow §1.13.
- **Agent-idle auto-hand-back** (e.g. 15s) — cavaldos §1.14.
- **One-switch public link** (password, off = dead) for phone access —
  cavaldos §1.14, captcha-takeover §1.16.
- **Per-account profiles** + per-agent tab groups — Hermes §1.16,
  BrowserOS §1.3.
- **Chat beside the page** (Devon chat left, browser right — or Pilion's
  three panes: tabs left, page centre, agent right) — teamwork §1.15,
  Pilion §1.9.
- **Phone-first**: big buttons, touch, no hover dependency — Hermes §1.16.
- **Design language**: dark viewer is the norm (NoMorals' `#111` page
  already matches the field); what is missing is *structure*, not theme.
  Use varied fonts/emphasis per the inline-buttons style rule — but keep
  the stream area clean and the controls in a bar/sidebar, never overlaid
  on the page.

## 3. What was tested vs only read

Tested (this session, read-only, no installs, no downloads):
- Read NoMorals' own takeover code in this worktree (`takeover.py`
  docstring + structure, `liveview.py`, `takeover-node/server.js` HTML/CSS
  — §0). Verified the current takeover page really is a bare dark page
  with only Send text / Enter / Tab / Done buttons.
- Checked the local environment: Node v24.22.1 present; Python 3 present;
  **no** Playwright Python module, **no** `pytest` module, **no** Chrome /
  Chromium binary, **no** `agent-browser` / `bsk` / `webcmd` /
  `lightpanda` / `obscura` binaries installed, global npm list empty.
  Consequence: no live browser exists on this VM to run any of these
  tools against, and no `--help` / demo run was performed.
- Read (not ran) the READMEs/docs of every repo in §1 via web search and
  page fetch on 2026-12-10, including full README reads of SameWindow and
  cavaldos/agent-browser-use.

NOT tested (stated plainly, per the user's rule — don't trust blindly,
don't dismiss without evidence):
- No CLI was installed or run (`npx agent-browser --help`, `bsk --help`,
  `webcmd`, `lightpanda agent`, `obscura mcp`, etc. were NOT executed —
  installing/downloading third-party binaries was out of scope for this
  read-only mining pass; the parent agent should run these on a machine
  with a browser, or the user should try them on the Windows box).
- No demo video was watched end-to-end (only descriptions/transcripts in
  READMEs); no live noVNC/CDP session was opened; no benchmark was
  reproduced (BrowserOS 63%/96%, browser-use 97.6% Stealth Bench,
  Lightpanda 16×/9×, Obscura ~30 MB, webcmd 90% token saving / BU Bench
  67% — all vendor-published, none independently verified here).
- No licence-compatibility check beyond noting licences (AGPL-3.0 on
  BrowserOS / easi.run / cavaldos; NC-SA 1.0 on SameWindow — read ideas,
  don't copy code from those two without a licence decision).

## 4. Ranked list — adopt / test / reject

### ADOPT (build into NoMorals' takeover; highest value first)
1. **Rebuild the takeover page as a real browser viewer** (cavaldos
   §1.14 + Pilion §1.9 + easi.run §1.10): session bar (Take over / Hand
   back / Block agent / record / status), address bar + back/forward/
   reload, tab strip, step captions + step log, agent cursor distinct
   from owner's, Assets sidebar, Flows tab, DevTools dock. This closes
   the §0 gap and is the single biggest UX win. Sources: cavaldos,
   Pilion, easi.run.
2. **"Needs you" state with reason + timestamp + chat notification**
   (easi.run §1.10): when Devon hits login/2FA/CAPTCHA she posts *why*
   she needs the owner, not just a bare link. Cheap; high trust value.
3. **Request-help as a first-class paused state + agent reconciles after
   the human acts** (BrowserSkill §1.2): pause, owner acts, agent
   re-observes before continuing. NoMorals has the HANDED pause — add the
   re-observe step and the named state.
4. **Per-task approve-before-action mode + "Allow whole task"**
   (Pilion §1.9): a mode switch in the task input, not a global setting.
5. **A11y-tree + stable refs as the agent's primary perception, with
   snapshot→act→re-snapshot verification and fail-loud obstructed clicks
   (`coveredBy`)** (agent-browser §1.1 + SameWindow §1.13). Convergent
   across the field; matches `BROWSER_MINING.md`'s existing decision.
6. **Record once → replay as a named flow/skill, zero tokens on replay**
   (Pilion `browser_skills_play` + Lightpanda PandaScript + webcmd
   adapters + NoMorals' own `recipe_replay.py` — four-way convergence).
   Surface it in the UI as Flows, not a hidden module.
7. **Per-site sitemap memory** (webcmd §1.18): pages/states/actions/
   pitfalls/fallbacks learned from real runs, served to the next run;
   live browser is always truth; memory failure never blocks the task.
8. **Credential redaction during takeover** (easi.run §1.10 + Hermes
   §1.16): what the owner types goes to the page only, never to the
   chat/model/logs; say so on the page.
9. **Agent Window / per-agent tab groups + tab ACL per principal**
   (BrowserSkill §1.2 + BrowserOS §1.3 + Pilion §1.9): agent tabs live
   apart from the owner's tabs; an agent only touches tabs it opened.
10. **Borrow/return for the owner's own tabs, approved + time-boxed**
    (BrowserSkill §1.2). The missing piece for "start a session myself
    and take it over" — the user starts in their own browser, Devon
    borrows that tab with approval, returns it after.
11. **Follow mode + phone-first takeover page** (Hermes §1.16): view
    follows Devon's tab; pins to the owner's tab while typing; big touch
    buttons; the link must work from Telegram/WhatsApp on a phone.
12. **Encrypted saved profiles, per-agent resume tokens; sleep/wake
    without losing the profile** (easi.run §1.10 + SameWindow §1.13).
13. **Small, enumerated control surface + controller vs observer tokens**
    (AetherAI3 §1.11): keep the takeover API to a few named calls; add a
    read-only observer token for watch-only live view.
14. **Curated small MCP tool profile + exact-version pinning enforced in
    CI + PII-scrubbed audit trail with Witness-style receipts**
    (auto-browser §1.12). Process hygiene that prevents repeat breakage.
15. **Session replay / history GIF + resume-by-task-id** (web-ui §1.5):
    surface `recorder.py` as a replay the owner can watch.

### TEST (promising, needs evidence before adopting)
1. **Obscura as a pluggable CDP engine** for cheap parallel sessions
   (§1.7): test rendering fidelity + stealth on real sites first; the
   independent review contests the stealth claims.
2. **Lightpanda as a fast read-only fetch engine** (§1.6): test on the
   sites Devon actually visits; partial Web APIs + no Windows binary are
   real limits. Never as the takeover engine (no headed mode).
3. **browser-use REPL-over-CDP loop as an advanced agent mode** (§1.4):
   test token cost + safety vs the refs loop; keep refs as default.
4. **cavaldos flow replay + element picker** (§1.14): feature list is
   long for a 15-star project — trial each claim before copying.
5. **easi.run's Rust AV1 streaming engine** (§1.10): only if CDP
   screencast proves too laggy/heavy in practice; measure first.
6. **Agent Desktop / reach container-desktop shape** (§§1.8, 1.17): test
   as the VPS/headless-host deployment option, not the Windows path.
7. **BrowserOS benchmark claims** (§1.3): do not cite or design around
   the 63%/96% numbers until the write-up is published.

### REJECT (for NoMorals' takeover; reasons recorded, not dismissed blindly)
1. **Forking Chromium** (BrowserOS §1.3): ~100 GB build, C++ maintenance,
   for benefits achievable over CDP on the user's own Chrome.
2. **Headless-only agent CLIs as the takeover** (agent-browser §1.1,
   Lightpanda §1.6, Obscura §1.7 on their own): no human path by design.
   Adopt their *loops/engines*, not their *product shape*.
3. **Cloud browser rental / CAPTCHA-solving services / residential
   proxies** (browser-use cloud §1.4): contradicts self-hosted; the human
   is the CAPTCHA solver — that is the point of takeover.
4. **Loopback CDP with no token as a default** (AetherAI3 §1.11,
   SameWindow §1.13, Agent Desktop §1.8 note): fine behind SSH on a VPS,
   wrong as a default. NoMorals' one-time grant token is stronger — keep it.
5. **Security controls off by default** (agent-browser §1.1): NoMorals is
   fail-closed; do not copy opt-in allowlists.
6. **Copying code from NC-SA 1.0 (SameWindow) or AGPL-3.0 projects
   without a licence decision** (§§1.13, 1.3, 1.10, 1.14): ideas are free
   to adopt; code is not.
7. **Full XFCE desktop in the browser as the main UI** (§§1.8, 1.17):
   right for a Linux VPS, wrong for the user's Windows box and for a
   phone-first takeover link.
8. **Gradio-form + raw VNC as the UI bar** (web-ui §1.5): the negative
   example — functional but not a product. NoMorals' bar is higher.

## 5. Open questions for the parent / user
- Which layout: Pilion three-pane (tabs left / page centre / agent right)
  or teamwork chat-left / browser-right? Both are defensible; pick one
  before building the viewer.
- Should takeover be phone-first (Telegram/WhatsApp link, big buttons)
  with desktop as secondary, or the reverse? Hermes and the user's own
  usage suggest phone-first.
- Licence decision needed before reusing any AGPL/NC-SA code (viewers,
  streaming engines). Ideas above are licence-clean; code is not.
- Live verification still owed: run `agent-browser --help`, `bsk --help`,
  and the AetherAI3 18-second 2FA flow on a machine with a real browser
  (ideally the user's Windows box), and record the same 2FA-takeover demo
  for NoMorals' own takeover as the acceptance test.

## 6. Anti-detect drivers + one-tap switching (built 2026-12-10)

This round wired the mining note's anti-detect + picker + spawn-many
sections into working code (`nomorals/browser/engines.py`,
`runtime_reach.py`, `takeover-node/server.js`). What was built, what
was verified, and what is still owed — no claims without a test
behind them.

### 6.1 Drivers: never launch the browser yourself

Every vendor follows the same shape (confirmed in the mining note
§anti-detect and again in the drivers): ask the vendor's desktop
app to start a profile, it hands back a CDP endpoint, attach.
Detach-then-stop (`disconnect()`, not `close()`; Playwright
`close()` after `connect_over_cdp` only disconnects). The takeover
only ever needs the CDP endpoint, so one adapter
(`ExternalTabAdapter`: live URL + CDP base from `/json/list`,
input methods refuse — the Node live view drives) serves all
vendors. Registry (`ENGINE_NAMES`): chromium (builtin), adspower,
dolphin, octo, kameleo, multilogin (external), gologin (sdk —
no local REST API exists, refuses honestly).

Verified against the vendors' docs (2026-12-10, web):
- AdsPower: `Authorization: Bearer <API_KEY>`; start
  `GET /api/v1/browser/start?user_id=` → `data.ws.puppeteer`;
  stop `GET /api/v1/browser/stop?user_id=`; proxy
  `POST /api/v1/user/update` with `user_proxy_config`
  (`proxy_soft: "other"`, port as a STRING).
- Octo: local start `POST /api/profiles/start {uuid, debug_port:
  true}` → `ws_endpoint` (fallback `/api/v1/profiles/start` on
  404 — the path drifted between doc versions); proxy via the
  public API `app.octobrowser.net/api/v2/automation`
  (`X-Octo-Api-Token`): `POST /proxies` → `PATCH
  /profiles/{uuid}`; rate limits Base 50/min, 500/hr.
- Dolphin: `POST /v1.0/auth/login-with-token` once, then
  `GET /v1.0/browser_profiles/{id}/start?automation=1` →
  `automation.port` + `wsEndpoint`; 401 → drop cached login,
  retry once; 402 = Free plan has no API.
- Kameleo: `POST /profiles/{id}/start`; attach at
  `ws://localhost:5050/playwright/{id}`.
- Multilogin: `GET /api/v2/profile/f/{folder}/p/{profile}/start`
  → `data.port`.

### 6.2 One-tap switching is a fast relaunch, never a live re-point

No vendor changes a proxy on a live profile — Chromium binds the
proxy at process start and no CDP method moves it. So:
- **Proxy switch**: stop profile → re-point the STORED proxy via
  the vendor API → start → re-attach → fresh grant (~1–2 s blink;
  cookies survive, tab restore unverified). Only genuinely live
  switch is gateway-side (rotating endpoint / Change-IP URL).
- **Browser switch**: start the new profile FIRST, stop the old
  tab/profile only after the new one is live, fresh grant. A
  failed switch never loses the session. Cookies do NOT carry
  across browsers (cross-vendor portability unverified — assume
  absent); the reply says the owner will likely log in again.
- **Re-point matrix**: adspower/oct o/kameleo = API; dolphin/
  multilogin = manual (refuse honestly with the exact steps, or
  switch on the stored proxy with a warning); gologin = SDK.
- **Non-sticky, by design**: the session record stores
  `current_browser`/`current_proxy` as mutable values plus
  `last_used_*` as a suggestion only (`last-used.json`, a
  default, never a binding). Switching is one tap in chat
  (`/browser proxy`, `/browser browser`) and one tap in the
  viewer (switcher row: browser + proxy selects, profile id,
  🔀 Switch → redirect to the new grant link). A last-used proxy
  that cannot be applied to a manual engine is dropped with a
  note — never silently, never refusing a start the user asked
  for with no proxy arg. The suggestion survives the drop for
  the next chromium start.
- **Page switcher plumbing**: Python control endpoint gains
  `POST /options` (engines with live availability + healthy pool
  rows, no passwords) and `POST /switch` (same rules as the chat
  commands, returns the NEW grant URL); Node gains `GET
  /options` + `POST /switch` (60 s timeout) and the switcher row;
  `stateFor` carries `profile_id`; the address bar polls `/state`
  every 5 s so it stays live when the page moves on its own.

### 6.3 Proxy picker: the system's ACTIVE pool

The picker (`nomorals/browser/proxy_picker.py`) reads the pool
the proxylab scraper maintains (`nomorals/tools/proxylab.py` →
`bridge_to_pool()` → `nomorals/connectors/proxypool.py`) —
freshness timestamps, latency, country on every row; the pool
contract was verified against the code (see the picker's module
docstring), not assumed. Check-on-demand before attach; dead
proxy auto-next (same country first) with the label saying so;
TLS-intercepting/transparent entries dropped; assignment
resolved fresh per launch. `/browser proxies` lists the rows;
`/browser proxies refresh` runs the lab's full cycle
(`proxy_refresh` tool reply: re-scrape, re-test, store, bridge).

### 6.4 Spawn many: no cap, and the race that proved it matters

One open profile = one full Chromium (~300–600 MB RAM; ~620–890
ms cold launch; 16 GB ≈ 25 warm profiles). No vendor software
cap on concurrency; real limits are plan profile counts, the
Kameleo free concurrency cap, and API rate limits as the spawn
throttle (Octo/Multilogin 50 RPM vs Dolphin 1,500 RPM). Design:
no cap in NoMorals code, session registry (vendor/profile/proxy/
CDP port/owner/state), one CDP port + frame stream per session,
graceful spawn failure (429 queue/back-off, dead-proxy auto-next).
A live resource meter + idle-session parking instead of refusal
was mined, not built.

The spawn-many test caught a real bug: 8 concurrent starts
landed only 3 sessions. The store's own mutations were already
lock-held, but the runtime's lazy-init accessors (`_user_session_
store`, `_takeover_manager`, `_browser_service_for_takeover`,
`_proxy_pool`) raced — two threads built two stores and the
loser's sessions vanished (each instance only saved its own
dict). Fixed with one init lock (double-checked locking) in
`runtime_reach.py` plus the store lock around `record_last_used`
(shared tmp file). The test now passes: 8 threads, 8 live
sessions, each on its own proxy; give one, close one, rest live.
This is the shape agents spawning browsers will hit in
production — the fix is load-bearing, not cosmetic.

### 6.5 Credentials the user must provide (per vendor)

Account + paid plan + desktop app installed/logged in + API key/
token + profiles + proxy list. Proxy provider account is
separate (AdsPower, Dolphin, Kameleo sell no proxies). Gates:
Octo Base €79/mo (no free plan), AdsPower Professional $9/mo,
Dolphin Starter $10/mo, Multilogin Pro 10 $11/mo, Kameleo free
tier includes the Local API (best zero-cost dev backend).
GoLogin's gate ($9 vs $39/mo) is unresolved — verify in the app.

### 6.6 Live verification still owed (user's Windows box)

- A real vendor app started from here: profile start, attach,
  drive, proxy re-point, stop — for each of adspower/dolphin/
  octo/kameleo/multilogin. Fake-API tests prove the drivers'
  shapes, not the apps.
- Kameleo's re-point `PUT /profiles/{id}` shape is inferred from
  the official SDK (`UpdateProfileRequest`) — verify live.
- AdsPower's direct value `proxy_soft: "noproxy"` is the
  documented value — verify live.
- Tab restore across a proxy-switch relaunch; cross-vendor
  cookie portability (assumed absent).
- A real proxy provider end-to-end (the pool here is scraped
  free proxies + raw URLs).
- The phone tap: grant link opens, renders, drives, switches.
- Caveat found while testing here: this sandbox's network
  answers TCP connects to any host, so the default-base probes
  for AdsPower (`local.adspower.net:50325`) and Multilogin
  (`launcher.mlx.yt:45001`) read "reachable" here when nothing
  is really there. The probe tests point those two at closed
  loopback ports instead; on the user's box the default bases
  probe for real. Do not "fix" the probe because of this sandbox.
