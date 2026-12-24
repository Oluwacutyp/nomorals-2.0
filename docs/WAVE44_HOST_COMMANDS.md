# Wave 44 — Take control: one command, natural language, zero-config

Builder F, disjoint: `nomorals/device_takeover/commands.py`,
`tests/test_wave44_host_commands.py` (28 tests), this doc.
**No shared wiring/census/push touched** — integrator wires
`commands` into `__init__`/department/chat surfaces.
**Fake driver/host/browser legs only; live proof owed below.**
Tests via direct runner here (no pytest installed); sibling
`test_wave44_device_takeover.py` still 23/23.

## Stephanie's corrections, as built

Not thousands of commands to memorize, not a codebase amassing
surface, no long configuring, no user running around. Like
Claude computer use, automatic — except Devon handles
*everything* herself, on anything: Windows, Linux, Mac,
servers, Kali, phones, unknown hosts.

**The memorable surface is three commands:**

```
/takecontrol     one command = owner permission to use this
                 host. Devon then zero-config provisions her
                 whole stack for that OS and discovers
                 everything on it herself, and reports ready.
/host <anything> natural language (bare language works too):
                 "open the editor, type hello and save",
                 "browse example.com", "read my notes",
                 "restart the daemon", "scan my network",
                 "what's here?"
/stop            owner stop — preempts, drains the queue.
                 /takecontrol again resumes.
```

Buttons are the same few — **Take control · What's here ·
Browse · Stop** — identical set on Telegram/WhatsApp/web
(parity proven), plus contextual choice buttons only when
Devon asks a clarification. Ambiguous/unknown intent asks,
with candidates from what actually exists; never a silent guess.

## Zero-config: Devon provisions herself per OS

On `/takecontrol` Devon detects the host herself (Windows /
macOS / Linux / **Kali** via tags/os-release / headless server /
Android / iOS / ChromeOS / unknown — never asked of the user)
and self-provisions + probe-verifies her stack via the
provision department's routes (present → package → portable →
container → build → write-own → synthesise), failures named
with causes, never handed back as homework:

- **Everywhere:** devon-agent, screenshot, input synthesis,
  accessibility bridge, headed+headless browser automation,
  OCR, clipboard.
- **Windows:** winget bootstrap, UIA bridge, PowerShell bridge,
  display-driver check, Edge/Chrome profile attach.
- **macOS:** Homebrew bootstrap, AX bridge, screencapture,
  AppleScript, profile attach. One named owner tap (macOS
  Accessibility/Screen Recording approval; Devon opens the
  exact pane) — not a setup marathon.
- **Linux:** package-manager bootstrap, AT-SPI, xdotool/ydotool,
  xdg portals, PipeWire.
- **Kali:** Linux stack + kali-core-tools; heavy tools
  (nmap, wireshark, sqlmap, hydra, john, nikto, aircrack-ng,
  metasploit) are **on-demand**: "scan my network" → Devon
  installs nmap herself, runs it, reports. Same for
  transcribe→whisper, convert video→ffmpeg, crack hash→john,
  scan website→nikto, packet capture→wireshark, etc.
- **Headless server:** Xvfb virtual display, headless browser,
  systemd service leg, WireGuard mesh.
- **Android/iOS/ChromeOS/unknown:** ADB+UIAutomator /
  Shortcuts bridge / Crostini+ChromeVox / probe-and-synthesise.

`user_configuration_steps: 0` on every host (proven across
Windows-RDP/Mac/Linux/Kali/headless-server examples), stack
provisioning is idempotent (second `/takecontrol` = all
"present"), owner stop mid-provision aborts, and a missing
browser leg is bound by Devon via factory when provided.
`do_task(goal)` is the computer-use loop: plan from discovered
tools → provision what's missing → execute → verify →
self-heal once (rediscover + retry), user steps still 0.

## Devon discovers her own tools

Behind the intent router, discovery enumerates apps, windows,
elements, files, services, processes, packages, peripherals,
interfaces, drivers, sessions, all 28 capabilities, browser
profiles/extensions/tabs, plus registered extra sources
(`register_source`: printers, jobs, containers… inherit intent
routing + stop). Discovery mints Devon's **internal** tool
catalogue (~170 tools on the proof host) — hers, never
Stephanie's homework. Install an app, refresh (mutating tasks
auto-refresh), Devon can use it. Per-scope degradation is
named unavailable-with-cause, never silently dropped.
Executions verify postconditions (app foreground, service
state, file read-back, browser URL) and hash-chain into the
audit ledger (argument lengths, never secret values).

## Real browser — Stephanie's RDP example

`stephanie_rdp_example()`: no permission → natural language
refuses naming `/takecontrol`; she says it once → permission +
zero-config stack + discovery; then she just talks ("what's
here?", "open the editor, type hello from the RDP and save",
"read my document", "browse example.com", "restart the
daemon"). Browsing is the host's **real browser, headed and
human-visible on the RDP desktop, on her profile** —
extensions loaded, logins present (account labels only,
credentials never read/exposed). Route ladder, every rung and
fallback reason named: attach running browser → headed launch
→ **headless stays** as fallback on the same profile
(extensions/logins preserved) → profile copy when locked →
fresh only on explicit `--fresh`; unknown profiles fail
listing the real ones. `/stop` drains the queue.

## Sovereignty

`/takecontrol` is the owner's permission act — Devon/strangers
cannot issue it (never self-grant), scopes recorded + audited.
Only owner or Devon trigger anything. Source-scanned: no
subprocess/socket/ctypes/os/webbrowser/playwright/selenium
imports — nothing real is touched by this module.

Standalone: `python -m nomorals.device_takeover.commands`
(self-proof incl. RDP example + zero-config examples).

## Owed (named, not claimed)

- **Live proof with Stephanie** on her actual system (RDP
  first): one `/takecontrol`, Devon provisions/discoveries for
  real, headed browser on her profile with her watching,
  natural-language tasks, `/stop`. Then Mac/Linux/Kali/server.
- Real per-OS legs behind the protocols (agent packaging/
  signing, UIA/AX/AT-SPI, DevTools profile attach, package
  routes, driver installs, macOS TCC pane opening).
- Integrator: shared wiring (`__init__`, department, chat/tool
  surfaces, TG/WA button rendering), census/README.
