---
id: creative-studio-arsenal
title: Creative studio arsenal — the 20-repo motion stack, routed
summary: Devon's routing registry for the viral 20-repo creative/motion studio list (three.js, anime.js, FFmpeg, Remotion, Motion, R3F, GSAP, Howler, SVGO, Motion Canvas, GSAP/Remotion skills, Satori, drei, Mediabunny, Rapier, postprocessing, Rive, dotLottie, Motion AI kit): what is already landed, which gaps earn a rung (Mediabunny browser media, Satori cards, SVGO pipeline, dotLottie/Rive state machines), and what stays registry-only. No bulk install; registry is not wiring.
topics: creative studio, motion studio, mediabunny, satori, svgo, dotlottie, rive, video, animation, 3d
triggers: creative studio, motion studio, mediabunny, satori, svgo, dotlottie, rive, motion canvas, anime.js, howler, rapier, postprocessing, convert video in browser, og image card, state machine animation
layer: media
version: 1
---

# Creative studio arsenal

The "20 repos = a full motion studio" lists (Qin/Asteri shape, mined
2026-12-30) name one pick per layer: brief -> typography -> motion ->
scene -> sound -> render -> review -> ship. Devon already owns most
layers. This skill is the router: it stops the same list being
re-installed every time it goes viral, and names the few real gaps.
**Registry is not wiring, and no bulk install** — a rung is built
only when a surface needs it, on the profile that can carry it.

## Already landed — do not re-add

- **GSAP + gsap-skills** (greensock/GSAP ~32k stars, no-charge
  licence, free incl. former Club plugins; gsap-skills MIT ~20k):
  timeline/scroll discipline lives in `design-taste` + motion rungs.
  Licence fact: no building a no-code animation editor that competes
  with Webflow.
- **Motion + Motion AI kit** (motiondivision/motion ~36k, MIT;
  ai-kit small, no licence file): `motion-web` owns springs/CSS
  `linear()` easings; Motion+ paid parts are never promised.
- **Remotion + remotion skills** (~79k, Remotion licence — free for
  individuals and companies up to 3 people, company licence above;
  skills repo has no licence file, pattern only, nothing copied):
  `remotion-video` owns the router; engine installed for the
  lyric-video renderer only, Devon's own motion_studio/edit_engine
  + FFmpeg is the general working answer. The
  Remotion licence cliff is why Motion Canvas/HyperFrames shapes
  stay in the registry as the no-seat-cap alternative.
- **three.js** (mrdoob, ~123k, MIT): landed rung for Home3D/Arena;
  vanilla, no React required.
- **FFmpeg** (~71k mirror, LGPL-2.1+ core, GPL with GPL parts —
  licence follows the build): already the render/mux/loudness spine.
  Frame check = freezedetect/blackdetect + contact sheet; loudness
  = loudnorm EBU R128. Never claim a render shipped without both.

## Gaps that earn a rung (build on demand, in this order)

1. **Mediabunny** (Vanilagy/mediabunny ~7.7k, MPL-2.0, active Dec
   2026): pure-TypeScript media read/write/convert on WebCodecs —
   probe, trim, remux, transcode MP4/MOV/WebM/MKV/MP3 in the
   browser, no server FFmpeg. This is the Canary media-organ rung
   (user drops a clip, Devon converts/trims client-side, honest
   fallback to server FFmpeg when WebCodecs/codec is missing) and
   the Peace menu-loop/clip rung. Profile gate: browser/workstation
   only; Termux keeps FFmpeg. Pin exact version, MPL files stay
   unmodified or their changes are shared.
2. **Satori** (vercel/satori ~14k, MPL-2.0): JSX/HTML+CSS -> SVG
   title/OG/share cards without a browser. Peace house/menu cards,
   Canary share cards, channel post art: one card template system
   instead of per-surface image scripts. Caveats: subset of CSS
   (flexbox only), fonts must be embedded as buffers, emoji needs a
   grapheme/image provider — design cards inside those limits, then
   rasterise via resvg/sharp or browser screenshot check.
3. **SVGO** (svg/svgo ~22.9k, MIT, v4.1.0 Aug 2026): asset pipeline
   step for every icon/logo/diagram Devon ships. Safe preset only:
   keep viewBox, keep ids that CSS/JS reference, never strip
   `<title>`/desc on meaningful icons. Measure bytes before/after;
   an optimised SVG that breaks a referenced id is a defect.
4. **dotLottie Web** (LottieFiles/dotlottie-web ~1k, MIT, Rust/WASM
   ThorVG, active): the maintained Lottie player — state machines,
   theming, slots, worker off-main-thread. Devon avatar/emotion,
   Canary empty/loading states, Peace sticker-adjacent motion.
   Prefer over legacy lottie-web for new work.
5. **Rive Web** (rive-app/rive-wasm ~1.1k, MIT runtime; editor is a
   separate product): designer-authored interactive state machine
   artboards. Earns a rung only when a `.riv` asset exists or is
   being authored; runtime MIT does not make the authoring pipeline
   free. dotLottie first unless the asset is already Rive.

## Registry only — named, not installed

- **Motion Canvas** (motion-canvas ~21k, MIT): generator-function
  procedural explainer scenes, no Remotion licence cliff — but last
  stable release Dec 2024, commits sparse. Shape only: scene-as-
  generator timing for explainers; build on Devon's engine.
- **anime.js** (juliangarnier/anime ~76k, MIT, v5 Dec 2026):
  excellent vanilla timeline engine, duplicate of GSAP's job in
  Devon. Registry alternative if a surface forbids GSAP's licence
  shape; never both engines on one page.
- **Howler.js** (goldfire/howler.js ~25.5k, MIT): audio sprites/
  fades, but last release Sep 2023. Shape only — native WebAudio
  (or Tone.js where synthesis is needed) is the living rung.
  Unlock-on-gesture and sprite maps are the portable lessons.
- **React Three Fiber + drei** (pmndrs, ~34.8k/~10.4k, MIT):
  React renderer + helpers for three.js. Devon/Canary/Arena are
  vanilla; adopting R3F means adopting React for that surface — a
  product decision, not a library add. drei's helper catalogue is
  a checklist of three.js shapes to port vanilla (environment,
  contact shadows, bounds, instancing).
- **React Three Rapier** (pmndrs ~2.6k, MIT): Rapier WASM physics
  in R3F. Physics shape earns Arena consideration (rigid bodies,
  colliders, joints) but server-authoritative sim stays Devon's
  rule, and the wrapper's maintenance is thin — wrap Rapier
  directly if physics lands, measure determinism first.
- **React Postprocessing** (pmndrs ~2.0k, MIT): bloom/DOF/vignette
  for R3F. The film-look checklist ports to vanilla three.js
  postprocessing; budget rule: one composer, effects counted,
  mobile frame-time measured, reduced-motion/perf fallback still.

## Composition rules

- One engine per job per surface: GSAP *or* anime.js, Motion for
  React gestures, three.js vanilla *or* R3F, Mediabunny in browser
  *or* FFmpeg on server — chosen by profile gate (Termux phone /
  browser / workstation / VPS), never stacked for fashion.
- Agent-skill repos (gsap-skills, remotion skills, Motion AI kit)
  are knowledge, not capability: their shapes already live in
  `design-taste`, `motion-web`, `remotion-video`. Reading a skill
  repo never counts as the rung being built.
- Every render ships with proof: frame check (freeze/black/contact
  sheet), loudness numbers, dimensions/fps/duration, and a visual
  open of the actual output. Stars and list position are not proof.
- Licence is recorded as fact, never a port blocker; the two real
  conditions are Remotion's company licence and GSAP's no-code-
  editor exclusion. MPL-2.0 (Mediabunny, Satori) = share changes
  to their files, own code stays own.
