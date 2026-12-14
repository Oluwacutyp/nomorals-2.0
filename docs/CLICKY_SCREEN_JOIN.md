# Clicky screen-driving: the join point (not built yet)

This doc records the exact seam where the Clicky visual organ
meets the screen-driving organ, so the next round can close it
without re-deriving the design. **Nothing in this doc is built
here** — the headless-3D round (branch `feat/clicky-headless-3d`)
deliberately did not build it. What that round did build is the
other half: headless 3D diagram rendering as Devon's internal
understanding mechanism (see `nomorals/visuals/raster3d.py`,
`nomorals/visuals/chromium3d.py`, `nomorals/visuals/understand.py`).

## The two halves, as they stand

**Clicky visual organ** (`nomorals/visuals/`, `nomorals/tools/visuals.py`):

- Tag protocol: `[POINT:x,y:label]`, `[RECT]`, `[HIGHLIGHT]`,
  `[SCRIBBLE]`, `[SHAPE:arrow|curve]`, `[CAPTION]` → normalized
  0..1 annotations on a persistent board, plus quadratic-Bezier
  cursor flight frames (pure data — no real cursor moves).
- Renderers: diagram/overlay PNG, live HTML, terminal text, and
  now headless 3D PNG (software rasterizer by default,
  headless-Chromium screenshots for fidelity).
- Bridge: authenticated localhost HTTP on 127.0.0.1:18723,
  board/annotation operations only — **no mouse/click route**,
  by design ("annotation is never actuation").

**Screen-driving organ** (`nomorals/computer/`, `nomorals/tools/computer.py`):

- Desktop bridge (Go, `bridge/desktopbridge/`): raw X11/Win32
  driver — `screenshot`, `windows`, `pointer`, `mouse_move`,
  `mouse_click`, `mouse_drag`, `mouse_scroll`, `key`, `type`,
  `focus`, `launch`, `kill`, `close_window`. Works on this VM
  (Xvfb virtual display) and targets the console desktop on
  Windows.
- `ComputerService` (`nomorals/computer/service.py`): sessions,
  `perceive()` (screenshot + window list + pointer), `act()`,
  `run()` (perceive → decide → act → verify loop, step budget
  default 25), owner takeover / sticky stop, brain-health gate
  (degraded brain is observe-only).
- The decider loop (`nomorals/computer/loop.py:273-280`) prompts
  the model for raw JSON `{"kind": "click", "args": {"x","y"}}`
  directly from a screenshot — no Clicky tag is involved at any
  point.

## The join, step by step

```
screenshot → overlay → [POINT] → gated click
```

1. **Screenshot → overlay.** `computer perceive()` returns a
   frame (PNG on disk) + window list + pointer. That frame must
   become an overlay spec: the screenshot as the overlay's
   background, with the window titles/geometry from `perceive()`
   pre-placed as `[RECT]` annotations. The overlay spec already
   carries an optional `background` field (`visuals/spec.py`:
   `_validate_overlay` accepts `background`) — the seam exists,
   but nothing feeds a screenshot into it today. The renderers
   (`visuals/render.py: _overlay_png`) draw on a neutral canvas
   and ignore `background`; feeding a real image means teaching
   the overlay PNG rung to composite over a background image
   (Pillow — already a dependency).
2. **Overlay → [POINT].** Devon looks at the annotated
   screenshot (via the `vision` tool's describe path — the same
   perceive step the headless-3D understand loop uses) and
   answers with `[POINT:x,y:label]` tags, or the brain composes
   a `[POINT]` from the window geometry it already has. The
   existing `scene_interact tag` action already parses tags onto
   the board and flies the cursor — that half needs no new code,
   only a screenshot-fed board.
3. **[POINT] → gated click.** The one line of glue that does not
   exist: a translation from a board annotation (normalized 0..1,
   on a named screen) to a `computer act click` at frame pixels,
   behind the computer organ's existing gates:
   - Owner takeover / sticky stop (`service.py`): a click must
     not fire while the owner has taken over or stopped the
     session.
   - Brain-health gate: degraded/offline brain is observe-only.
   - The `[POINT]`-means-"point" vs "click" decision: the
     visuals organ deliberately chose "point only". The join
     must make the choice explicit per call — e.g. a
     `scene_interact` action `click` (or a `[CLICK:...]` tag
     family) that is a deliberate actuation verb, never an
     accidental side effect of pointing. The tag vocabulary
     should gain the click verb as a separate, greppable token
     so audit can tell pointing apart from clicking.
   - Coordinate translation: normalized 0..1 × frame size, with
     the screen number from the tag (`[POINT:…:screenN]`) mapped
     to the session's display. A click outside the frame bounds
     must refuse, not clamp silently.
   - Verification: after the click, `perceive()` again and
     confirm the expected change (the loop's verify step) — a
     click with no verification is a fire-and-forget the organ
     should not offer.

## What it needs from the system-profile slices

The system-profile runtime (branches `feat/system-profile-core`,
`feat/system-profile-apps`, `feat/system-profile-access`) is the
machine knowledge the join consumes — the Clicky organ never
asks "what machine am I on" today:

- **Host access surface** (`nomorals/os/host_access.py`,
  `nomorals/tools/host_access.py`, branch
  `feat/system-profile-access`): installed-app discovery,
  process listing, host services, clipboard, notifications,
  camera/mic, display control. The join's app-launch step
  ("open the app, then click its button") should go through
  this surface (discover → launch → perceive → point → click)
  instead of raw `computer act launch` with a guessed binary
  name.
- **Profile gate** (`nomorals/core/profile.py`,
  `nomorals/computer/service.py:106`): the computer organ
  already gates on profile kind (Termux/phone/embedded →
  unavailable with a reason). The join inherits that gate —
  a `[POINT]` → click translation must refuse on a profile
  with no desktop facility, in words, not by silently doing
  nothing.
- **Machine facts** (`core/profile_visible.py`): the one-line
  machine summary belongs in the click audit record (which
  machine, which display, which session) so a click can be
  traced to the box it happened on.
- **GPU path**: the headless-3D Chromium rung runs WebGL on
  SwiftShader (software) everywhere, so it needs no GPU. A
  future hardware-accelerated screenshot path (real GPU
  compositing) would consult `core/gpu.py` floors — not needed
  for the join as specified.

## What is explicitly out of the join

- Element detection / OCR / accessibility trees: nothing
  grounds a tag to a real UI element today. The join works from
  window geometry + Devon's vision reading of the screenshot.
  Grounding (a11y tree on Windows, AT-SPI on Linux) is a
  separate build.
- Real-app driving demos: the Xvfb session in the verification
  had 0 windows. The join's first live proof should be: launch
  a real app, perceive it, point at a real button, click it,
  verify the window changed — on the user's Windows box, where
  the console desktop is the target.
- The `[POINT]`-means-click conflation: never inherit ClickyX's
  POINT-executes-a-click. Pointing and clicking stay separate
  verbs.

## Verification the join round must run

1. Screenshot → overlay PNG with the real frame as background
   (real PNG, non-blank, window rects visible).
2. `[POINT]` parsed from Devon's vision description of that
   screenshot lands on the board at the right normalized
   coordinates.
3. Gated click: with the gates open, a `[CLICK]`/click action
   moves the pointer and clicks at the translated frame pixel
   (bridge-level evidence); with takeover active or the brain
   degraded, the same action refuses in words and nothing moves.
4. Full loop on a real app: launch → perceive → point → click →
   perceive again showing the change.
