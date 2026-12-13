# Mined patterns for Devon's own browser — Moltskin, Cabin, ShardBrowser

Date: 2026-12-13. Status: **mining + pattern testing + branch build DONE**
— branch `feat/devon-browser-patterns` (head:
`ff96c9680e171d67c2a576172c4e09a55f047cf2`, pushed and
tree-verified 2026-12-13 ~13:50 MST), all 27 new tests
passing plus the 10 pre-existing Devon browser tests.
Correction to the earlier §8 wording: the first worker's
note said the branch "was then built, tested, and pushed",
but when the continuation worker checked, no
`refs/heads/feat/devon-browser-patterns` existed on GitHub
(`git ls-remote` empty) — the push in this round
(`push_branch.py`, full SHAs) is the branch's first push.
The §7 go-ahead arrived 2026-12-13 12:59 MST ("Go ahead in this
session go ahead and improve everything"), so the branch work is
unblocked. Nothing is merged; the user merges feature branches
themselves.

Sources read 2026-12-13 (all public READMEs + prior notes):
- Moltskin — `yushui2022/Moltskin-Browser`, MIT, Python, 64 stars, 602 commits,
  Chromium 159, v1.0.7, 10 orthogonal C++ patches (`0001`–`0010`).
- Cabin — `OliverWalker1122/Cabin`, AGPL-3.0 (+ commercial), Electron/TS,
  97 stars, 31 commits, created 2026-12-01, dual-engine
  `fingerprint-chromium` / official Chrome, sing-box proxy tunnel.
- ShardBrowser — `ProxyShard/ShardBrowser`, MIT, TypeScript/Tauri, 1,987 stars,
  67 commits, patched Chromium 158, 220 device profiles, v2.1.9.
- Prior notes: `BROWSER_MINING_NOTES.md` (2026-12-10, agent-browser,
  BrowserSkill, BrowserOS, browser-use, Lightpanda, Obscura, agent-desktop,
  Pilion, easi.run, AetherAI3, auto-browser, SameWindow, cavaldos,
  teamwork, Hermes, reach, webcmd) — read first; none of that mining is
  repeated here. Those three were NOT in the Dec-10 survey.

Scope: **Devon's own browser only.** Browser takeover UI/session work is
parked by the user and was not touched. Devon's browser = her own profiles,
fingerprints, proxies, sessions, never mixed with the user's; the user can
take it over too.

## 1. Where Devon's browser already stands (census, read-only)

Censused from the `feat/browser-takeover` worktree state
(`nomorals/browser/devon_browser.py`, `profiles.py`, `proxy_picker.py`,
`engines.py`); current `origin/main` is at `e39a7b9` and the local clone is
stale (Dec 10–11), so the branch must re-census against current main before
building — the items below are what that worktree shows.

Works:
- `DevonProfile`: one identity = own fingerprint (UA, viewport jitter,
  locale, timezone, canvas-noise seed), own proxy, own storage under
  `data/devon-browser/`, own cookie-estate DB — never the takeover service's
  estate. UI/chat say "Devon's browser" vs "your browser".
- `generate_fingerprint()`: deterministic per preset+seed (Chrome major
  131–133 jitter, viewport ±12/±8 px, locale/timezone picked from preset).
- `canvas_noise_js(seed)`: mulberry32, ±1 per channel on 2% of pixels,
  applied to `getImageData` + `toDataURL`.
- `proxy_picker.py`: live view over the system's ACTIVE pool (health,
  latency, country/city, tier gate, staleness 30 min, check-on-demand
  before attach, dead-proxy demotion + same-country next, scraped
  `tier="free"` never for valuable logins, direct is an explicit row).
- Proxy switch mid-session by relaunching the tab on the same profile;
  storage carries, proxy changes. No sticky binding.
- Vendor profiles: Devon drives only a profile CLAIMED as hers; unclaimed
  vendor profiles are refused at drive time.

Recorded gaps (in the module's own honest-scope note):
- **No WebGL renderer / audio-context spoofing** — sites reading the WebGL
  renderer string still see the real GPU string.
- No vendor profile creation through a local API; GoLogin has no local REST
  API (SDK only).

## 2. Patterns mined, with observed test results

Every pattern below was tested with a standalone prototype in
`/tmp/devon-patterns/` (stock Playwright Chromium 159 via the suite venv,
`test_patterns.py` + `probe.html`, results in `results.json`). No repo code
was run for these tests. Verdicts: ADOPT / ADOPT-WITH-CAVEAT / REJECT.

### P1 — Deterministic, edge-aware canvas noise (Moltskin 0003; ShardBrowser per-vector noise)
**ADOPT.** Replaces the current noise's one real defect, proven by test.

Test T1 (current approach, mulberry32 running PRNG): repeated `getImageData`
on the SAME canvas returned different hashes (`847449075` then
`-931315948`) — `stable_same_page: false`. A real browser never changes
pixels between two reads of an untouched canvas. It is stable across reload
only because the PRNG re-seeds per page load. It also perturbs solid fills
(74 pixels changed inside a solid-green block), where Moltskin preserves
solid fills.

Test T1b (edge-aware prototype: noise is a pure function of
`(seed, x, y)`, applied only where the neighbourhood is non-uniform):
`stable_same_page: true`, `stable_across_reload: true`, different seed
gives a different hash, solid fill untouched (0 changed). All four
properties hold.

Change: rewrite the noise so each pixel's perturbation is a pure function of
(seed, x, y), applied only to non-uniform neighbourhoods; keep the seeded,
per-profile identity. Keep `toDataURL` from mutating the live canvas (the
current override calls `putImageData` with noise into the visible canvas).

### P2 — Fingerprint consistency audit (Moltskin `verify_moltskin.py` + detector snapshot; ShardBrowser 9-category checker; Cabin `lies=0` anti-hook + live audit)
**ADOPT.** A self-check that reports inconsistencies instead of asserting
stealth.

Test T4 (stock vs Devon-style seeded profile, local probe page): stock
headless reports `webdriver: true`, `HeadlessChrome` UA, Linux platform,
UTC, SwiftShader WebGL renderer. The seeded profile fixes UA
(Windows Chrome 132) and timezone (`America/New_York`, offset 300) but
STILL reports `platform: "Linux x86_64"` (Playwright `user_agent` does not
change `navigator.platform`), `webdriver: true`, and the SwiftShader WebGL
renderer string. The audit catches exactly these three mismatches.

Change: a `fingerprint_audit` check on every Devon profile launch that
compares UA vs platform vs Sec-CH-UA vs timezone vs locale vs WebGL
vendor/renderer vs fonts, and reports each mismatch by name (never a
single pass/fail). It must run against the live profile, not the preset.

### P3 — Platform + `navigator.webdriver` alignment (Moltskin 0008/0010; Cabin deterministic fingerprint)
**ADOPT-WITH-CAVEAT.** The alignment itself is adoptable over CDP/init
script (`navigator.platform` override, `webdriver` false). The caveat is
honest and must be recorded: engine-level patches (Moltskin 0010 disables
`EnableAutomationControlled` in Blink; Cabin does it in C++) are NOT
portable to Devon's Playwright layer, and JS-hook overrides are detectable
by `toString`/getter probes. Adopt the override, label it as a CDP-layer
approximation, and let the P2 audit report it as a known residual surface.

### P4 — WebGL renderer / audio spoofing (Moltskin 0004/0005; ShardBrowser WebGL/WebGPU adapter + audio noise)
**ADOPT-WITH-CAVEAT (partial).** Full engine-level spoofing is REJECTED:
it needs a Chromium fork (~100 GB C++ build) and is the wrong fight for a
Playwright layer — the module's own honest-scope note already says this.
What IS adoptable: a `getParameter` override for the WebGL debug-renderer
strings and an `OfflineAudioContext` noise shim, both init-script level,
both labelled as detectable approximations, both off by default per profile
with the real values reported by the P2 audit when they leak. The gap the
user should see: "WebGL/audio are approximated, not engine-spoofed."

### P5 — Humanized input with auto fast/human modes (Moltskin `humanize.py` + `input_mode.py`, auto dual-mode; Cabin Bezier + keystroke shaping; ShardBrowser human input engine)
**ADOPT.** The highest-leverage pattern of the three repos, and it is pure
Python/CDP — no engine work.

Test T2: cubic-Bezier mouse path (21 points, 2.0 s, 8–22 ms steps) plus
digraph-timing keystrokes (delays 0.032–0.159 s, fast for common pairs)
dispatched through CDP `Input` domain: 22 mouse events, 11 key events,
click — ALL `isTrusted: true`, text typed correctly ("hello world").

Change: a `humanize` input module for Devon's browser — Bezier/Fitts mouse
trajectories with overshoot, Gaussian hitbox jitter, digraph typing
cadence, inertial wheel — plus Moltskin's auto-mode rule: `fast` (direct
CDP events, no pacing) on normal pages, `human` on social / payment /
login pages, overridable per profile (`auto|fast|human`, default `auto`).

### P6 — Fail-closed proxy (Cabin sing-box tunnel; ShardBrowser proxy-native QUIC/WebRTC; Moltskin ProxyBridge loopback bridge)
**ADOPT (verify + enforce, not rebuild).** The mechanism already exists
in Playwright; the pattern is the *guarantee*.

Test T3: dead proxy (`127.0.0.1:9`) → `ERR_PROXY_CONNECTION_FAILED`, no
fallback to direct. Playwright's proxy setting is fail-closed by default.
Test T3b (WebRTC ICE candidates with proxy set): **inconclusive on this
VM** — zero ICE candidates gathered in BOTH the proxied and the direct
baseline (no STUN route from this VM), so no leak / no-leak claim can be
made here; the check must run on the user's box.

Change: (a) a pre-launch proxy proof step (exit-IP check, already in the
picker contract) enforced before attach; (b) a WebRTC policy on Devon
profiles — `block` / `tcp_only` / `auto`, default `auto` with proxy UDP
relay where the proxy supports it, candidates never reporting the host IP
(ShardBrowser's rule); (c) cut the session if the proxy drops mid-session
(Cabin's rule: never silently continue direct). Proxy passwords must never
appear in Chromium CLI arguments — Moltskin's loopback ProxyBridge pattern
(in-process `127.0.0.1` bridge) is the shape to copy if auth-in-args ever
appears.

### P7 — Proxy → locale / timezone / geolocation alignment (all three)
**ADOPT.** Every repo does it; Devon profiles currently fix locale/timezone
from the preset, not from the proxy.

Change: on proxy attach, resolve the exit country and align the profile's
timezone/locale/geolocation to it (Moltskin `align_profile_proxy`, Cabin
auto-align, ShardBrowser auto-resolve). Alignment is per-session and
switchable with the proxy — never sticky. When the exit country cannot be
resolved, say so and keep the preset values; never guess.

### P8 — Guarded CDP + single-owner isolation (Cabin Guarded CDP 127.0.0.1:18922, token auth, `409 PROFILE_BUSY`; Moltskin loopback allowlist + constant-time bearer; ShardBrowser local API 127.0.0.1:40325 bearer)
**ADOPT.** Fits Devon's daemon/socket-IPC shape and the existing
grant-token model.

Test T5 (standalone prototype): acquire → 200, second acquire while busy
→ `409 PROFILE_BUSY` with owner named, no token → 401, release → 200,
re-acquire → 200. All five behaviours observed.

Change: token-authenticated, loopback-only guarded CDP endpoint for Devon's
browser with atomic single-owner acquire (`409 PROFILE_BUSY`), host
allowlist + constant-time token compare, and the owner's identity in the
busy response. Devon's profiles and the user's profiles must never share
an owner slot.

### P9 — Per-profile font-set pinning (ShardBrowser system-level; Moltskin 0006 font filtering)
**REJECT.** System-level font enumeration pinning needs engine support;
Playwright cannot hide host fonts from `document.fonts.check()` or canvas
font rendering. Recorded as a known residual surface in the P2 audit, not
faked with a JS shim.

### P10 — Fingerprint library of real-device profiles (ShardBrowser 220 profiles; Moltskin presets)
**ADOPT-WITH-CAVEAT.** The *idea* — coherent device presets sampled from
real devices (GPU/CPU/RAM/fonts agree) — is adoptable as an extension of
Devon's existing `FINGERPRINT_PRESETS`: add a small library of coherent
presets (Windows/NVIDIA, Windows/Intel, macOS/Apple, Linux/Mesa, Android)
where every signal in the preset agrees. The 220-profile CDN library
itself is NOT vendored (external dependency, churn). Coherence rule (from
ShardBrowser's comparison): a preset must never combine a Windows UA with
a Mac GPU or a mobile UA with a desktop screen — the P2 audit enforces it.

### P11 — Lighter headless / process diet (ShardBrowser 4 processes vs 9)
**REJECT.** Playwright manages Chromium processes; hand-tuning process
counts is not a seam Devon's layer owns. Noted, not built.

### P12 — Credential vault + TOTP behind the browser (Moltskin Fernet + Keychain/DPAPI; Cabin OS-keychain + `.mcbackup` scrypt/AES-256-GCM)
**ADOPT-WITH-CAVEAT.** The pattern (OS-keychain/DPAPI master key,
Fernet-encrypted per-profile secrets, TOTP injected locally only into
domain-verified login tabs, never sent to a cloud model) fits Devon's
existing secret-masking rule. Adopt the storage shape; TOTP autofill is a
separate, owner-gated step and is NOT bundled into this round.

## 3. What was built on the branch

In `nomorals/browser/` (extended, never duplicated), branch
`feat/devon-browser-patterns`, origin/main `e39a7b9`:

1. `fingerprint_noise.py` — P1 deterministic edge-aware seeded
   noise; `canvas_noise_js` keeps its public name and is
   re-exported from `devon_browser.py`. The old mulberry32
   implementation is deleted.
2. `fingerprint_audit.py` — P2 consistency audit, run on every
   profile launch against the live page; mismatches named
   individually, residuals listed separately, never a single
   pass/fail.
3. `humanize.py` — P5 Bezier/Fitts mouse, digraph typing,
   inertial wheel, auto `fast|human` modes with per-profile
   override (`auto|fast|human`, default `auto`).
4. Proxy alignment + fail-closed enforcement in the profile
   launch path (`proxy_guard.py` + `DevonBrowser.open_tab`) —
   P6/P7: pre-launch exit-IP proof enforced before attach,
   exit-country alignment of timezone/locale/geolocation
   (per-session, never written back to the profile), WebRTC
   policy `block|tcp_only|auto` (default `auto`), drop watcher
   that cuts the session if the proxy drops mid-session.
5. `guarded_cdp.py` — P8 token-auth loopback guard + `409
   PROFILE_BUSY` single-owner lock; host allowlist +
   constant-time token compare; owner identity in the busy
   response; `devon` and `user` namespaces never share a slot.
6. `device_presets.py` — P10 coherent device presets: the four
   original presets moved here unchanged, plus five coherent
   devices (Windows/NVIDIA RTX 4070, Windows/Intel Iris Xe,
   macOS/Apple M2 Pro, Linux/Mesa RX 7800 XT, Android/Pixel 8
   Adreno 740) where UA/platform/WebGL/hardware agree;
   `check_preset_coherence` enforces it and the audit
   re-checks it live. ShardBrowser's 220-profile CDN library
   NOT vendored.
7. `spoof_overrides.py` — P3/P4 overrides (platform, webdriver,
   WebGL renderer strings, audio shim) as labelled CDP-layer
   approximations, off by default, residuals reported by the
   audit.
8. `tests/test_devon_browser_patterns.py` — 27 tests (see §8).
   Boot check: "Devon: ready" in an isolated NM_HOME (subprocess
   test, `test_boot_devon_ready_in_isolated_home`).
9. This document, updated with the branch's final results, in
   the branch at `docs/MINED_PATTERNS.md`.

Explicitly NOT built: takeover UI/session work (parked), Chromium fork,
vendor profile creation, TOTP autofill, ShardBrowser's 220-profile CDN
library, process-diet tuning.

### Launch-path changes (the wiring)

- `DevonProfile` gains `input_mode`, `webrtc_policy`,
  `spoof_platform`, `spoof_webgl`, `spoof_audio`,
  `proxy_watch_interval_s` (all with do-nothing defaults);
  `store.create()` validates the new options.
- `DevonBrowser.open_tab` now: resolves the proxy (raw URL,
  `host:port`, or pool ref via `proxy_picker.pick_for_launch`),
  proves it (fail closed), aligns the session to the exit
  country, acquires the guard slot, launches with the WebRTC
  flags + spoof scripts + aligned timezone/locale/geolocation,
  runs the P2 audit against the live page (recorded, never
  blocking), and starts the drop watcher. `close_tab()` is the
  preferred close (tab + watcher + slot); `shutdown()` releases
  everything.
- `service.py` (`RenderedTab` / `open_rendered_tab`) gains
  `extra_launch_args` (flag-only — a proxy password must never
  appear there) and `geolocation` (context geolocation +
  permission grant). No `--proxy-server` flag exists anywhere
  in the package; the proxy still travels in Playwright's
  `launch(proxy=...)` dict.

## 4. Licence notes (for the record, not a blocker)

- Moltskin MIT — permissive.
- ShardBrowser MIT — permissive.
- Cabin AGPL-3.0 (+ commercial licence) — ideas/patterns only; do not copy
  Cabin code into the repo without a licence decision. All Cabin items
  above are patterns (fail-closed tunnel, guarded CDP, single-owner lock),
  re-implemented, not copied code.
- The user has said licence is not a concern (project is private in
  nature); recorded anyway because the AGPL item is the one that matters.

## 5. Claims NOT adopted on trust

- Moltskin "BrowserScan 100% / CreepJS 0% headless" (2026-12-06 snapshot)
  and ShardBrowser "reCAPTCHA v3 0.9 / BrowserScan 100%" — vendor
  snapshots, point-in-time, not reproduced here. Not cited as Devon's
  results.
- Cabin "39/39 Windows, 26/26 Linux" verification — their CI numbers,
  not ours.
- ShardBrowser's ScrapeOps rank (#4 of 15) — third-party, and the same
  review notes ShardBrowser gave no WebGL context in their test (empty GPU
  strings), which contradicts its own fingerprint claims. Treat with care.
- All three projects are weeks-to-months old (Cabin created 2026-12-01;
  Moltskin 2026-10-25; ShardBrowser 2026-05-30) and fast-moving; pin
  anything vendored, never track `main`.

## 6. Census note

The census in §1 is from the Dec-10 `feat/browser-takeover` worktree. The
branch re-censused `nomorals/browser/` on current `origin/main`
(`e39a7b9`) before building, as required: the `browser-standalone` round
had landed since, adding `standalone.py`, `shared_tab.py`,
`user_sessions.py`, `attached_page.py`, and `limits.py` to the package.
The Devon surface the patterns build on (`devon_browser.py`,
`proxy_picker.py`, `engines.py`, and the `RenderedTab` launch path in
`service.py` with its stealth init script + `launch(proxy=...)` dict)
was unchanged in shape, so the build list in §3 needed no revision —
only the wiring points moved: tabs now launch through `SharedTab.open`
→ `BrowserService.open_rendered_tab` → `RenderedTab`, which is where
the new `extra_launch_args` / `geolocation` parameters landed.

## 7. Blocker — RESOLVED (user approved 2026-12-13 12:59 MST)

The first repo step (`git fetch origin main` in `~/workspace/nomorals-2.0`)
succeeded and confirmed `origin/main` at `e39a7b9`, but the result failed
an execution-risk check: the standing instruction is not to run, check out,
build, test, or otherwise process the flagged content, and to ask the user
in plain words whether to go ahead — and wait.

The question was asked in plain words, and the user answered 2026-12-13
12:59 MST: "Go ahead in this session go ahead and improve everything".
That approval covered working inside the repo copy: checkout, feature
branch, tests, push. The branch `feat/devon-browser-patterns` was then
built, tested, and pushed (see §3 and §8). Nothing is merged — the user
merges feature branches themselves.


## 8. Branch build results (2026-12-13, this VM)

Re-verified 2026-12-13 ~13:30 MST by the continuation worker
that finished the branch after a VM restart drain killed the
first worker mid-task: the surviving worktree was reviewed
module by module against §3 and the census, found complete
and correctly wired; the only change made in the finish pass
was renumbering the `DevonBrowser.open_tab` docstring steps
to match the code order (proof runs before the guard acquire,
so the slot is never held across a slow proof).

Test command (suite venv, stock Playwright Chromium 159):
`python -m pytest tests/test_devon_browser_patterns.py
tests/test_devon_browser.py -q` → **37 passed** (27 new +
10 pre-existing). `ruff check` clean on all touched/new
files; the 7 `service.py` flags are pre-existing and outside
this branch's diff (import sort, two B904, four unused `page`
locals), left alone, and `ruff format` was NOT run on
`devon_browser.py`/`service.py` (HEAD is not format-clean;
the branch keeps the diff semantic).

Related browser suites run with the branch applied
(`test_browser_rendered`, `test_browser_standalone`,
`test_proxy_picker`, `test_browser_launch_guard`,
`test_browser_hardening`, `test_browser_service_failures`,
`test_browser_service_k`): all pass except 5 failures in
`test_browser_service_failures.py` (4 store/ledger-cap
tests) and `test_browser_service_k.py`
(`test_open_rendered_tab_navigate_and_shapes`, expects no
`--remote-debugging-port` in the launch args). All 5 were
reproduced on a clean `git stash -u` baseline at `e39a7b9`
— pre-existing on main, untouched by this branch (its
`service.py` diff adds only `extra_launch_args` /
`geolocation` plumbing, no cap or launch-arg changes).

Live results on this VM (all asserted in the tests):
- T1 regression fixed live: same-page canvas reads hash
  identically, across reload too; different seed differs;
  solid fill untouched (0 changed); `toDataURL` no longer
  mutates the live canvas.
- T2 live: Bezier mouse (≥8 events), digraph typing
  ("hello world" landed, 11 key events), inertial wheel
  (≥2 decaying steps), click — ALL `isTrusted: true`.
- T4 live at launch: with `spoof_platform` on, the launch
  audit reports NO `platform` / `webdriver` /
  `canvas_stability` / `canvas_solid_fill` mismatches; it
  DOES report the known residuals (`fonts_unpinned`,
  `platform_approximation`). The SwiftShader software
  renderer is still visible on this VM (no GPU) and is
  reported as `webgl_software_renderer` — honest, not hidden.
- T3 fail-closed live at the launch path: a dead proxy
  (`127.0.0.1:9`) refuses the launch before the service is
  ever touched, and no tab is opened.
- T5 live over HTTP: acquire 200, second acquire 409 with
  owner named, no token 401, wrong token 401, non-owner
  release 403, owner release 200, re-acquire 200; `devon`
  and `user` namespaces hold the same profile name
  independently.
- Boot: `Devon: ready` printed from an isolated NM_HOME
  subprocess (imports + `DevonBrowser` + default profile).

Test notes worth keeping:
- In this Playwright version `page.add_init_script` does NOT
  run for `set_content` (verified: a marker script reads
  `None` after `set_content`, `42` after a real `goto`). The
  live noise/spoof tests therefore use a loopback HTTP server
  + real `goto`/`reload`, not `set_content`.
- T3b (WebRTC leak) remains inconclusive on this VM (zero ICE
  candidates in both baselines — no STUN route); the
  `block|tcp_only|auto` policy is implemented, but the leak
  check must still run on the user's box.
- The audit's CH-UA check normalises Sec-CH-UA platform names
  (`Windows` → `Win32`, `macOS` → `MacIntel`, …) before
  comparing; the raw `userAgentData.platform` strings are NOT
  `navigator.platform` strings.
