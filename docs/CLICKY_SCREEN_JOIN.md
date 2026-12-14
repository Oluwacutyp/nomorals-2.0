# Clicky screen-driving: the join point (BUILT — branch `feat/clicky-screen-join`)

> **Built 2026-12-14** on branch `feat/clicky-screen-join`
> (`nomorals/computer/screen_join.py`, `[CLICK:...]` tag family in
> `nomorals/visuals/tags.py`, background compositing in
> `nomorals/visuals/render.py::_overlay_png`, `scene_interact`
> `click`/`screen` actions, tests in
> `tests/test_clicky_screen_join.py`). The loop below is now the
> implemented path, not the design. What is still unproven live:
> the app-launch → window leg on a real GUI app — on this VM
> LibreOffice is the only installed GUI app and its process starts
> but never paints a window on Xvfb in this sandbox (see
> "What still needs the user's Windows box" at the end).
> Everything else in the verification list below is proven live on
> this VM (Xvfb) by that test file plus the standalone proof run.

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

## What the join round built (2026-12-14)

- `nomorals/computer/screen_join.py` — `screenshot_to_overlay()`
  (perceive → overlay spec with the frame as `background`, window
  rects pre-placed, pointer cursor, rendered at frame size),
  `click_point()` (normalized 0..1 → frame pixels, screen 1 = the
  session's display, out-of-bounds/out-of-range refuses, never
  clamps; gates inherited from the organ; verification against a
  fresh perception; audit journaled with the machine summary from
  `core/profile_visible.py`, display, session, coordinates, label,
  verification), `open_app()` (discover → launch → perceive through
  the installed-apps surface — `system_profile/apps.py`, NOT
  `os/host_access.py`, which has no app inventory; the doc's path
  for that surface was wrong), `drive_click()` (the whole loop in
  one call).
- `nomorals/visuals/render.py::_overlay_png` — composites over the
  spec's `background` image (resized to the render size); an
  unreadable background raises `SceneSpecError` instead of drawing
  a blank canvas.
- `nomorals/visuals/tags.py` — `[CLICK:x,y:label]` /
  `[CLICK:x,y:label:screenN]` as a parsed tag kind; `tags_to_annotations`
  skips click tags (no `click` annotation kind exists, by design).
  `scene_interact tag` reports click tags as intents only — it never
  places or executes them.
- `nomorals/tools/visuals.py` — `scene_interact` actions `click`
  (explicit x/y or a `[CLICK:...]` tag in text; `expect` =
  `pixels`/`pointer`/`window:<substr>`/`title:<title>`) and `screen`
  (screenshot → overlay).
- `tests/test_clicky_screen_join.py` — 22 tests: overlay rung
  (background pixels, resize, unreadable background errors),
  `[CLICK]` parsing, refusal unit tests with a fake service
  (bounds, screen, closed gate, bad expectation — driver never
  called), and live Xvfb tests (real Tk app: overlay is the real
  frame, full loop retitles the window to the typed text, takeover
  and degraded-brain refusals with the pointer unmoved,
  out-of-bounds refusal live).

## What still needs the user's Windows box

- The app-launch → window leg on a real GUI app. On this VM the
  only installed GUI app is LibreOffice: `open_app("LibreOffice")`
  returns ok with a real pid and the processes stay alive, but no
  window ever maps on Xvfb here (soffice.bin sleeps at ~3 MB RSS,
  the frame stays all black even after 180 s) — the sandbox, not
  the join. The first live proof on the user's box should be:
  open a real app (e.g. Notepad) through `open_app`, perceive its
  window, point at a real button, click it, verify the change.
- The console desktop target itself (Win32 driver path) — the
  Linux/Xvfb path is proven; the Windows driver (`mouse_click` in
  `driver_windows.go`) is exercised only by its own unit tests.
- One transient, unreproduced: a single `open_app("LibreOffice")`
  call in the standalone proof run returned ok=False; the same
  call succeeded immediately before and after (and twice in a
  dedicated repro). The error text was not captured in that run,
  so the cause is unknown — if it recurs, capture
  `open_app`'s full result dict before anything else.
