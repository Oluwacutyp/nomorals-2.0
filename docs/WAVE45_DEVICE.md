# Wave 45 — Device takeover deeper: games + browser, one permission

Base `07b10bf8` (wave 44). Builder C, disjoint files only:
`nomorals/device_takeover/play_browse.py`,
`tests/test_wave45_device.py` (37 cases incl. parametrised,
all passing over fake legs via direct runner — no pytest in
this environment; wave-44 siblings re-run green:
device_takeover 23 + browser_host 38 + host_commands 28),
this doc. **No shared wiring/census/README touched
(integrator's), nothing pushed, no real device/browser/game
touched; live proof owed below.**

Reads as built on: `WAVE44_DEVICE_TAKEOVER.md` (native citizen,
capability invariant, owner sovereignty), `WAVE44_BROWSER_HOST.md`
(headed profile, synthesised display, vault-ref logins),
`WAVE44_HOST_COMMANDS.md` (one `/takecontrol`, natural language,
zero-config). Wave 44 shipped those as three departments; wave 45
fuses and deepens them into the single surface Stephanie talks to,
and adds the two missing loops: page perception-action and fused
game perception-action.

## The surface: one permission, sentences after

```
take control                                   (owner only, once)
play collector in the browser until score 50, carefully
play racer on this device for 40 steps on hard, keep trying
browse example.com in my work profile then click sign in
search for headed browsers
compare example.com and search.example
resume the game for 20 steps
what's here?  ·  stop
```

- Before permission, tasks refuse naming the one act:
  "Say 'take control' once and I'll set everything up myself."
  Devon/strangers can never issue it (never self-grant);
  strangers cannot drive or stop either.
- `parse_say` extracts target, surface (browser/native), profile,
  steps, goal score/level, style (careful/balanced/fast/explore),
  difficulty, restart, explicit headless, and browse clauses
  (`then click …`, `type … into …`, `search …`, `download …`,
  `read …`). Ambiguous/unknown game, profile or page element
  asks a clarification with candidates from what actually exists
  — never a silent guess.
- Buttons are the same few on Telegram/WhatsApp/web
  (Take control · Play · Browse · What's here · Stop, parity
  proven); sentences do the rest. Owner-lane queue first;
  owner stop drains the queue.

## Zero-config, any OS

On `take control` Devon detects the host herself (Windows /
macOS / Linux / Kali via tags / headless server / Android / iOS /
ChromeOS / console / unknown), provisions the wave-44 per-OS
stack plus deeper legs (game-perception, page-perception,
virtual-gamepad) probe-verified through the provision
department, ensures the owner's default browser profile, discovers
native + registered browser games, and reports ready.
`user_configuration_steps: 0` on every host (parametrised proof);
the only named exception is the macOS Accessibility/Screen
Recording owner tap. Idempotent: a second `take control` reuses
the profile and stack, and resumes after stop.

**Profile-aware throughout:** environment profile + device kind
set lanes, frame fps/budget, perception width, tab parallelism
and viewport (`sizing_for`); widths move, the 28-capability set
never does, and an owner-reserve lane always exists. Browser
identity is tenant+owner+profile; game skill and style
preferences are kept per tenant+owner+profile+game and never
leak across profiles (persistence round-trip proven).

## Real headed browser + page perception-action

Browsing and browser games run in the wave-44 `BrowserHost`:
headed on the physical screen (workstation/RDP/phone) or on a
synthesised display on a headless server (`headed_virtual`,
stream/takeover visible), persistent profile with extensions and
vault-ref logins, same-profile headless fallback on display
failure recorded on the session (proven), explicit headless
honoured, mode switch relaunches the same profile. Vault login
applies automatically per origin; a 2FA/challenge state
(`needs_owner`) routes to owner takeover in the same session,
and an active takeover pauses Devon on that profile only.

New this wave, the **page leg** (`PageLeg` protocol,
`FakePageLeg`, `UnboundPageLeg` refusing by name): perceive the
page (semantic elements + text), ground a named target
(exact → partial, role-preferred so "type into search" finds the
field not the button, ambiguity named with candidates),
click/type/search/download/read/scroll, and verify each
postcondition on a fresh perception. `compare` fans URLs across
parallel tabs at profile-aware width, results in order.
Downloads land in the profile download dir with sha256/size.
Typing a raw secret from natural language is refused (vault ref
or owner takeover only); audit records lengths, never values
(proven: typed text and refused secret absent from the ledger).

## Game perception-action loop, deeper

- **Perception fusion** (`fuse_perception`): semantic tree +
  OCR HUD + detector boxes. Semantic positions authoritative,
  detector-only (pixel games) still perceives, OCR/semantic HUD
  disagreements named with the safe value winning, entity-count
  disagreement named, entities tracked across frames for
  velocity, menu/game-over/level-complete phases, confidence
  scored from sources present.
- **Planner** (`choose_intent`): scores *every* intent in the
  genre action space by predicted contact (entities advanced by
  tracked velocity/urgency), risk weighted by owner style,
  progress rewarded, learned skill value added, explore style
  adds deterministic exploration; airborne/jump timing handled.
  Full score table returned — decisions inspectable.
- **Loop** (`DeepTakeover.play`): menu → difficulty → play →
  goal score/level, steps, game-over (restart up to 3× when
  asked "keep trying"), stuck detection with escalating recovery
  (explore intent → pause frame → menu check), per-step reward
  into profile-isolated `SkillMemory`, hash-chained replay,
  profile-aware frame-deadline accounting (perception cost vs
  fps budget; over-budget frames skipped honestly and perception
  width adapts down — capability unchanged).
- **Surfaces:** browser games drive the headed profile's page
  leg (canvas intents); native games drive host-native input by
  device kind (keyboard / touch zones on phone / virtual gamepad
  on console, proven in driver action logs). Same loop either way.
- **Fake worlds** (`FakeDeepGameWorld`): collector, platformer,
  racer — menu/playing/over/complete, HUD, velocity entities,
  semantic elements + OCR lines + jittered detector boxes,
  snapshot/restore checkpoints. All three genres play 90 steps
  careful-style with score and health intact over fakes.

## Owner sovereignty

Owner stop preempts between every game step and every browser
clause (generation-checked), drains the queue, and checkpoints
the episode; owner take-back pauses play; `take control` +
"resume the game" continues from the checkpoint tick (proven
end-to-end). Hash-chained audit verified in self-proof.
Source-scanned: no subprocess/socket/ctypes/os/webbrowser/
playwright/selenium imports — nothing real is touched.

Standalone: `python -m nomorals.device_takeover.play_browse`
(headless server → permission refused first → take control →
headed browse+click → compare tabs → browser collector to
score 50 → native platformer → owner stop mid-episode →
resume; `ok: true`, `live_proof_owed: true`).

## Owed (named, not claimed)

- **Live proof with Stephanie** per surface: real host (her RDP
  first, then headless server/phone/console) — one
  `take control`, zero-config stack for real, headed browser on
  her profile/extensions/logins with her watching, a real
  browser game and a real native title played to a goal,
  owner stop/take-back/resume with her watching.
- **Real legs** behind the protocols: page leg (CDP/Playwright
  accessibility tree + OCR/detector on the headed profile),
  browser leg (wave-44 owed), game perception calibration
  (displacement/velocity per real title), agent packaging/signing
  per OS, macOS TCC pane opening.
- **Integrator:** shared wiring (`device_takeover/__init__.py`,
  department registry/capability matrix, chat/tool surfaces,
  TG/WA button rendering), census/README. This builder's files
  are disjoint by design.
