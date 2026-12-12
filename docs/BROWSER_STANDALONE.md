# Browser standalone

Census queue #13. **Takeover features remain parked** (owner:
"I don't want the browser takeover. Worry about the music") — this
round wired the browser package itself; takeover state is reported,
nothing new was built for it.

## Before

- `DomainConcurrency(max_per_domain=2, global_cap=10)` had **no
  unlimited mode** — and worse, it was **never instantiated in
  production** (tests + a docstring only). The cap contradicted
  "many browsers, no hard cap" on paper while doing nothing live.
- `parallel_reads` was sequential in-process and also dead in prod.
- Snapshot caps hard: 40 assets / 2MB / 20MB; retention default
  90 days silently deleting receipts.
- Failure ledger ring 200 (silent drop), daemon buffers, navigator
  budgets, solver rounds, task-step cap 6/12 — all hard constants.
- No status surface: `/browser status` hit the usage dump.
  `probe_engine` claimed "Playwright + Chromium present" when only
  the package was importable. AdsPower/Multilogin probes read
  ✅ whenever any remote host answered TCP — the local app need
  not exist.
- Devon could drive one tab but not see her estate: no profiles,
  engines, sessions, caps, or parallel reads as brain tools.
- Chat replies: no inline buttons, no surface fonts, help stale
  (recipe/approve/deny/devon missing). 14 engine env keys +
  `NM_TAKEOVER_NODE_BIN` unregistered in the config map.

## Now

- **`browser/limits.py`** — every cap one contract: unset/`0`/
  `unlimited` = unlimited (default); positive = cap, named when it
  bites; garbage flagged in the report, never a silent finite cap.
  Attempt limits (captcha rounds/drags, recipe wait) and
  protective budgets (navigator observation, daemon frame) keep
  finite defaults, still configurable, `0` = unlimited.
- **Concurrency wired**: `shared_limiter()` is the production
  instance; `parallel_reads` is really parallel (one worker per
  URL, input order, failure = honest row) holding shared-limiter
  slots. Probe: 8×0.25s reads in 0.25s. 60 same-domain acquires
  succeed by default; `NM_BROWSER_CONCURRENCY_PER_DOMAIN=2`
  throttles politely.
- **Snapshot**: asset caps unlimited default; retention keep-
  forever default (persisted owner setting still wins).
- **Service caps** (sessions/tabs/downloads/history) enforced
  only when the owner sets them, error names the env knob.
- **`browser/standalone.py`** — one honest report: playwright
  package, Chromium build on disk (checked), rendered readiness,
  every engine probed live (non-loopback resolution = local agent
  absent), concurrency, caps, live sessions, proxy wiring,
  takeover config presence (parked, state only).
- **Surfaces**: chat `/browser status|caps|engines` (owner-only,
  browser-family buttons + Home, surface fonts, copyable
  commands), CLI `nm browse status|caps|engines [--json]`, brain
  tool `browser_status` (`status|caps|engines|sessions|profiles|
  parallel_read`). Help listings fixed.
- **Config map**: all `NM_BROWSER_*` + engine/captcha/pacing keys
  registered `direct:`.

## Try it

```
/browser status
/browser caps
/browser engines
nm browse status
nm browse caps --json
```
Ask Devon: "check your browser status", "read these 5 pages in
parallel". Set `NM_BROWSER_CONCURRENCY_PER_DOMAIN=2` in `.env`
for politeness throttling; unset = unlimited.

## Honest gaps

- Live Telegram/WhatsApp button tap-through and anti-detect apps
  (Octo/GoLogin/Multilogin/AdsPower on the owner's box) unproven
  here — probes report them absent on this box, correctly.
- Brain tool still cannot start user sessions, switch engines
  mid-session, or replay recipes — those stay chat verbs
  (owner-gated by design); profiles are read-only in the tool.
- Chromium provisioning still lazy at first rendered use
  (`ensure_playwright`); status now makes absence visible before
  that instead of after a failure.

## Follow-up census sweep (same round)

Second sweep found more: agent `max_steps=30` was hardcoded at the
only production call site (now `NM_BROWSER_AGENT_MAX_STEPS`, 0 =
unlimited default — goal/cancel/approval still stop a run), gate
rounds, LLM-decider elements/history, live-view shots, console/
network/dialog ring buffers and snapshot chars are all env knobs
now (28 total in `browser/limits.py`, all registered in the config
map). Dead modules revived through the status surface: site
playbooks (`builtin_registry` was never called), the download
registry, and the session-health registry are reported by
`browser_status` / actions `playbooks|downloads|health`;
`parallel_read` results carry `injection_flags` from the previously
unwired prompt-injection filter. Remaining classified-dead pieces
(recorder, receipts, stuck detector, styles, profiles store,
download queue) stay library-only behind the service equivalents
that production actually uses — named here, not silently dropped.
