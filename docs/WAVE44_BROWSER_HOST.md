# Wave 44 — Browser Host: a real headed browser on any host

Stephanie's question: Devon runs on a headless server now — what if
there were a real browser? **There is one. Headless stops being the
identity and becomes the fallback.**

Today the browser department is headless-first (Playwright
`headless=True` in `browser/agent.py`, `dom_driver.py`,
`service.py`), with stealth patches hiding the headless tells and a
takeover live view (`browser/takeover.py`) streaming that headless
session to the owner. This wave adds the missing department layer —
`nomorals/device_takeover/browser_host.py` — that hosts a **real,
headed browser on the machine Devon lives on**, whatever that
machine is.

## The answer, per host

| Host | What Devon does |
|---|---|
| Laptop / workstation / RDP with a screen | Headed browser opens on the real screen, in Devon's own session/profile. Owner sees the actual window. |
| **Headless server / VPS / VM** | Devon **synthesises a display** (headless Wayland compositor, Xvfb, cage, Xorg dummy) and launches the browser headed on it — real window, real compositor, extensions that refuse headless load, no headless tells to patch. Owner watches via framebuffer stream / takeover. |
| Windows service (session 0, no desktop) | Synthesises an interactive/RDP session or virtual-display driver; headed there. |
| macOS without a display | CG virtual display / screen-sharing session; headed there. |
| Phone / tablet / TV / console / watch | Headed on the device screen or streamed framebuffer. Capability invariant: same set, narrower widths. |
| Display synthesis fails | **Same profile** relaunches new-headless, degradation recorded on the session and in `doctor()` — never a fresh anonymous profile, never silent. Logins/tabs/downloads survive. |
| Owner explicitly chooses headless | Headless, same profile, still watchable (screenshot stream + takeover). |

`plan_display(probe)` is pure planning: probe in (OS, physical
display?, display server, interactive session?, can synthesise?),
`DisplayPlan` out (mode, backend, env like `DISPLAY=:99` /
`WAYLAND_DISPLAY=wayland-devon`, where a human sees it, fallback
chain, honest `degraded` + reason). `build_launch_plan` turns that
into exact per-engine launch args (Chromium family / Firefox /
WebKit): persistent `--user-data-dir`, `--restore-last-session`,
`--load-extension`, window size, locale, `TZ` — and **no**
`--headless` flag when headed. Args/env are asserted secret-free.

## Profiles: the unit of identity

Per **tenant + owner + profile** (`HostedProfile`, `ProfileRegistry`
with optional atomic JSON persistence):

- persistent user-data dir + download dir (refs, resolved by the
  real leg under the owner's browser home; ephemeral profiles are
  an owner choice and journal nothing);
- **extensions** — store ids and unpacked path refs, enabled per
  profile; changing one on a live session is journaled as
  pending-until-relaunch, reported not faked;
- **logins by owner vault reference only** — `vault://<owner>/<item>`
  (+ optional TOTP ref). Raw secrets are refused at every boundary:
  bind, profile persist/load, launch plan, snapshot, audit
  (`assert_no_secret`). The driver leg resolves the ref inside the
  owner's boundary and reports only login *state*
  (`logged_in` / `needs_owner` for 2FA-challenge → owner takeover /
  `vault_ref_unresolved` / `expired`). A profile can never borrow
  another owner's vault items; journals never cross profiles/tenants;
- **one live browser per profile** — lease + heartbeat lock (two
  processes on one user-data dir corrupt it), owner-only
  force-unlock. Each profile gets its own driver leg
  (`driver_factory`); a single shared leg honestly refuses a second
  live profile instead of desyncing.

## Human-visible, takeover, sovereignty

- `visibility()` answers "where does a human see this browser right
  now" — local screen, stream, takeover, screenshot-stream — with
  frame metadata and profile-aware fps/width. Watching is
  observe-scope: it keeps working during takeover.
- `request_takeover` (profile/host owner only): hashed, expiring,
  superseding token; Devon pauses **on that session only** — other
  profiles keep driving (browser takeover deliberately does not
  yield the whole device floor; real device-level owner activity
  still yields everything through the `OwnerGate`). Owner input
  lands in the same tabs/logins; typed text is never recorded
  (kind + length only); hand-back or expiry resumes Devon.
- Every op passes the device `OwnerGate`: launch=apps,
  drive=control, watch=observe, downloads/uploads=files
  (`file://` navigation needs files scope too — no side-door).
  Owner stop preempts, including mid parallel-batch (stop
  generation checked per job). Hash-chained audit, URLs masked
  (query strings can carry tokens), takeover tokens never logged.

## Tabs, transfers, persistence, recovery

- **Parallel tabs**: `parallel_navigate` fans out to the
  profile-aware width (`devices.sizing_for` — lanes/workers/tab
  cap/frame size move, capability doesn't), per-tab order preserved,
  results in job order, owner-lane tabs first, per-job failures
  reported not swallowed.
- **Downloads/uploads**: profile download dir, filename sanitised
  (no path escape), sha256 + size records, source URL masked at
  rest; uploads named by ref + fingerprint, content never in state.
- **Session journal**: every mutating op snapshots tabs/order/
  pinned/history, active tab, login states + vault refs, extension
  states, download records — secret-scanned, JSON save/load.
  `close()` returns it; `launch(restore=…)` resurrects it.
- **Crash recovery**: `recover()` relaunches the same profile
  (headed again if the display is back, headless fallback if not),
  restores the journal, reports restored tabs/logins and anything
  lost — honestly, by name.
- `doctor()` / `status()` / `browser_capabilities()`: headed or
  degraded, leg bound or unbound, grant present or missing — never
  claims a real browser it does not have.

## What ships this wave, what is owed

Ships: the complete department over `FakeBrowserHostDriver`
(deterministic, failure injection: display failure, headless
failure, crash, offline) + `UnboundBrowserHostDriver` refusing by
name. `python -m nomorals.device_takeover.browser_host` runs the
standalone self-proof (headless server → xvfb-headed profile →
extensions + vault login → parallel tabs → download/upload →
takeover/hand-back → crash/recovery → headless fallback, same
profile). 38 tests in `tests/test_wave44_browser_host.py`.

Owed (named, not claimed):

1. **Real leg binding** — Playwright `launch_persistent_context(
   headless=False)` under a synthesised display (Xvfb/Weston/Xorg
   dummy; Windows interactive session; macOS virtual display), CDP
   attach to an already-running owner Chrome, or WebDriver BiDi;
   display-probe from the real OS; vault resolver inside the owner
   boundary; framebuffer stream into the existing takeover/liveview
   surfaces.
2. **Wiring** — this builder's files are disjoint by design:
   `device_takeover/__init__.py`, `department.py`, and the browser
   department (`browser/department.py`, `tools/browser.py`) are not
   touched. Integration (export, capability matrix, command
   surface) is a follow-up merge step.
3. **Live proof with Stephanie** — real headed browser on a real
   headless host, owner watching the stream, taking the mouse,
   real profile/extensions/login surviving a display-failure
   fallback and a crash. Fixed-in-tests is not fixed.

## Files

- `nomorals/device_takeover/browser_host.py` — the department.
- `tests/test_wave44_browser_host.py` — 38 tests, fake drivers only.
- `docs/WAVE44_BROWSER_HOST.md` — this file.
