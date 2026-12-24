# Wave 44 — Device takeover / host embodiment

Base `1df486ef` (wave 43). New department:
`nomorals/device_takeover/` (12 specialists), tests
`tests/test_wave44_device_takeover.py` (23 tests, all passing
over fake drivers/host legs; run via direct runner in this
environment — no pytest installed). **No real device is
controlled by this code; live proof is owed, named below.**
No census/README/shared wiring touched (integrator's).

## Stephanie's corrections, as built

- **Not remote-control framing, spec is not a ceiling.** Devon
  is a *native citizen* of the host, not a hand wiggling its
  mouse from outside. Using what she runs on is the floor.
- **Example:** Devon takes over **Stephanie's system — e.g. her
  current RDP** — deploys herself through it, then browses,
  checks/edits files, plays games, provisions novel tools:
  everything a human there could do, beyond-human
  (`deployment.stephanie_system_example`, proven end-to-end
  over fake legs).

## The department

- **devices** — laptop / workstation / server / phone / tablet /
  desktop / VM / console / TV / embedded / watch; transports
  (local/LAN agent, mesh, USB, ADB, SSH, RDP, VNC, WebRTC,
  cloud relay) with preference + failover; owner-only
  enrollment. **Capability invariant:** 28 capabilities on every
  kind and profile — missing native routes are synthesised
  (headless server grows a virtual display, phone mouse is touch
  emulation, …), never dropped. Profile-aware sizing scales
  lanes/fps/frame width/batch/sessions + owner-reserve lane;
  widths move, capability doesn't.
- **sovereignty** — owner-only grants (Devon never self-grants
  or self-enrolls), scoped + expiring (observe/control/apps/
  games/files/shell/clipboard/power; sensitive scopes need the
  owner's explicit confirmation), **instant stop** (synchronous
  latch, generation bump aborting in-flight batches between
  actions, queued actions drained), owner take-back yields the
  floor, resume is owner-only, hash-chained audit ledger.
- **vision** — semantic tree + OCR + detector legs fused;
  grounding ladder exact → partial → OCR → detector, ambiguity
  named with candidates; coordinate mapping through
  multi-monitor offset, DPI scale, rotation; frame diffing +
  wait-for-stable; secure fields redacted in every description.
- **inputs** — mouse/keyboard/touch/gamepad vocabulary with
  cross-hardware translation (click⇄tap, swipe⇄drag,
  pinch→ctrl-scroll, gamepad→touch zones/WASD), chord parsing,
  smooth paths, typing plans, gate-checked batch execution.
- **apps** — use other apps like a native. Ladder: IPC/intent →
  semantic accessibility (**UIA** Windows, **AX** macOS,
  **AT-SPI** Linux, **UIAutomator** Android, VoiceOver AX iOS
  with named limits, ChromeVox ChromeOS) → keyboard → pixel;
  every attempt recorded, postconditions verified on fresh
  capture.
- **host** — embodiment: processes, filesystem, network,
  peripherals, drivers, packages, services, sessions, hardware
  sense, OS internals, IPC, presence (own account/daemon/
  autostart, owner-visible, never impersonating the owner).
  Per-OS native route map for every subsystem.
- **provision** — self-provisioning beyond any catalogue: need →
  present → package → portable → container → build →
  **write her own tool** → synthesise; probe-verified, failures
  recorded with causes, ledger kept.
- **deployment** — deploy residence *through* a host
  (sense → presence → provision → mesh → residence → verify,
  rollback named), parallel fan-out to many hosts (ungranted
  host fails by name, rest land), **many hands** (parallel
  virtual sessions), **perfect recall** (indexed searchable
  action/frame/episode memory), beyond-human profile.
- **loop** — perceive → decide → act → verify with injected
  planner, stuck detection + checkpoint/resume, per-device
  serialisation, cross-device parallel lanes, owner-interactive
  lane first, stop preemption between steps.
- **games** — plays games *on the system*: genre action spaces,
  abstract intents → host-native input (keys/touch zones/
  gamepad), perception-action loop with frame-deadline latency
  accounting, owner stop/take-back pauses play, per-game skill
  memory that persists. Deterministic fake collector world
  proves it on workstation/phone/console/server.
- **drivers** — driver protocol + deterministic fake hosts per
  kind + unbound legs refusing by name. Source-scanned in tests:
  no subprocess/socket/ctypes/automation imports — this wave
  touches nothing real.
- **benchmark** — computer-use field catalogue (OSWorld,
  AndroidWorld, Claude computer use, OpenAI CUA/Operator,
  UI-TARS, SeeAct/CogAgent) as dimensions with Devon's surpass
  target each; no third-party scores fabricated. Runnable suite
  (9 tasks: editor save, phone message, server console, game
  episode, stop latency, multi-device parallel, embodiment,
  novel-tool provision, capability invariant) — 9/9 over fakes.
- **department** — specialist registry, capability matrix,
  sizing, metrics/learning/evolution targets, QA self-check,
  standalone self-proof: `python -m nomorals.device_takeover`
  (`--action health|status|doctor|matrix|sizing|benchmark|
  example|self_proof`).

## Owed (named, not claimed)

- **Live proof with Stephanie** per surface: bind real legs
  (on-host agent on her RDP first, ADB phone, UIA/AX/AT-SPI),
  enroll, grant, stop/take-back with her watching.
- Owner enrollment UX on each host kind; agent packaging/signing
  per OS; mesh key exchange.
- Real-game perception leg (vision/OCR) + a real title played.
- Integrator: shared wiring (tool/chat surfaces), census/README.
