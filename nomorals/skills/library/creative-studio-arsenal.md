---
id: creative-studio-arsenal
title: Creative studio arsenal — the Qin 20, routed
summary: Devon's routing registry for the actual Qin 20 creative list (MotionSites claude-skill + walk-in-skill, GSAP, scroll-world, three.js, teardown, mcp-for-blender, tailfin, papercraft, abyssal-garden, Claude-of-Tanks, factory-skill, HY-World-2.0, claymation, ComfyUI, stickman-video-director, manim, Remotion, HyperFrames, lemo-animi), verified live 2026-12-30: what is already landed, which gaps earn a rung across Arena/Canary/Devon/Peace/media, and what stays registry-only for GPU/compute honesty. No bulk install; registry is not wiring.
topics: creative studio, qin 20, motionsites, walk-in, scroll-world, teardown, papercraft, claymation, hyperframes, stickman, manim, comfyui, blender mcp, three.js, gsap, remotion, video, animation, 3d
triggers: creative studio, qin 20, motionsites, walk-in website, scroll world, teardown simulator, papercraft, claymation, hyperframes, stickman video, manim, comfyui, blender mcp, cinematic landing, fly through world, stop motion
layer: media
version: 2
---

# Creative studio arsenal — the Qin 20, routed

Correction (2026-12-30): v1 mined the wrong canonical list (the
Asteri motion-stack shape). The actual Qin list
(x.com/0xqinshi/status/2137946907188056301) is the 20 below, each
verified live by `git ls-remote HEAD` + README/licence read
2026-12-30. This skill is the router: it stops the list being
bulk-installed every time it goes viral, and names the real gaps
per surface. **Registry is not wiring, and no bulk install** — a
rung is built only when a surface needs it, on the profile that
can carry it. Paid compute is named honestly, never assumed free.

## Already landed — do not re-add

- **greensock/GSAP**: timeline/scroll discipline in `design-taste`
  + motion rungs; free incl. former Club plugins, no building a
  competing no-code animation editor.
- **mrdoob/three.js** (MIT): vanilla 3D rung for Home3D/Arena/
  Canary; no React required.
- **remotion-dev/remotion** (Remotion licence — free individuals/
  companies up to 3 people, company licence above): `remotion-
  video` owns the router, engine for lyric-video only; Devon's
  motion_studio/edit_engine + FFmpeg is the general answer. The
  licence cliff is why HyperFrames (below) now earns a rung.

## Gaps that earn a rung (build on demand, in this order)

1. **heygen-com/hyperframes** (Apache-2.0): HTML/CSS/JS + seekable
   animations -> deterministic MP4, no React, CLI + agent skills.
   The no-seat-cap Remotion alternative: Canary/Peace promo clips,
   channel post video, menu-loop renders. Deterministic seek is
   the proof shape — same input, same frames, frame check after.
2. **oso95/scroll-world** (MIT) + **Motionsites-AI/walk-in-skill**
   (MIT) + **MotionSites-AI/claude-skill** (custom licence —
   examples/designs excluded, skill shape only): scroll-scrubbed
   camera fly-through, walk-into-the-shop sites, cinematic
   landing pages from finished designs. Canary landing hero
   (fly through Devon's world, no cuts), Arena lobby walk-in,
   Peace house page. Shape ported into Devon's own design system
   (purple/galaxy identity), never their templates shipped as ours.
3. **elvarofficial/teardown** (MIT): any machine -> one offline
   HTML 3D simulator, panels read real numbers, button opens the
   working part, idle auto-tour. Devon system explainer (organs
   as parts, live numbers), GoldenSwing instrument panel tour,
   Arena fighter inspect. Real-numbers rule is the lesson: panels
   bound to actual state, never decorative dials.
4. **xikhar/papercraft** (MIT) + **fournarin/claymation** (MIT,
   three.js clay kit, draw -> alive, scene -> film): handcrafted
   style systems for games/scenes/video. Peace Jianghu scene
   cards and story beats in papercraft; claymation shorts/
   stickers and an Arena alt-style skin. Style is a system
   (hinges, shadows, lens, sound), not a filter.
5. **doorlessai/stickman-video-director** (MIT, 25 styles) +
   **lemomo-ai/lemo-animi** (custom licence, shape only):
   one message -> script/voiceover/captions/sound -> finished
   faceless video; stop-motion puppets drawn by an image model,
   moved frame-by-frame in code. Devon media organ / YouTube
   pipeline shape. Honest costs: image-model and TTS calls are
   paid/quota compute unless a free rung answers; approve-script
   gate before render spend.
6. **AirsupHQ/factory-skill** (MIT, zero deps): one line -> live
   tilt-shift 3D factory driven by a real discrete-event
   simulation, throughput vs target, bottleneck HUD. Devon
   living_economy/business visualiser shape — simulation first,
   miniature second; the HUD reads the sim, never fakes it.
7. **Noniv/abyssal-garden** (MIT): dreamy swim-through underwater
   world, no images/models/sound files, one 96 KB HTML file.
   Perf proof for Canary/Arena/Devon-home ambient worlds:
   procedural everything, single-file budget, frame-time measured
   on phone-class GPU before any heavier world ships.
8. **felixpy/tailfin** (MIT, ~701 stars): browser flight sim,
   Three.js + WebGPU, fly anywhere on Earth, share aerial photos.
   Arena/Canary world-streaming + WebGPU gate shape; WebGPU
   absence must degrade to WebGL honestly, never a blank canvas.
9. **Kevin-Liu-01/Claude-of-Tanks** (MIT): Three.js+Vite armored
   combat, 325 vehicles, 33 destructible battlefields, 16 modes,
   plate armor/ballistics/modules/spotting/physics, built by a
   multi-agent pipeline. Arena combat shape library: destructible
   cover, module damage, spotting, bot modes — measured and
   ported piecemeal into Arena's server-authoritative sim, never
   bulk-copied; client physics alone is not Arena truth.

## Registry only — named, compute-gated, not installed

- **Comfy-Org/ComfyUI** (GPL-3.0, external-tool process boundary):
  node-graph image/video generation. Earns a rung only on a
  GPU workstation/VPS profile; phone/Termux and free-tier
  hosting cannot carry it, and hosted GPU is paid compute —
  named as such, never promised free. Devon media organ calls
  it as an external process when a GPU profile exists.
- **Tencent-Hunyuan/HY-World-2.0** (no licence file found;
  WorldStereo/Pano weights open): text/image -> explorable 3D
  world. GPU-heavy inference; registry shape for Arena world
  generation until a GPU profile + licence clarity exist.
- **ahujasid/mcp-for-blender** (GPL-3.0): prompt-assisted Blender
  modeling/scene via MCP. Workstation-only rung for Arena asset
  authoring (hero/Vex/props); Blender is not a phone/server
  dependency. External process, assets exported, runtime clean.
- **3b1b/manim** (MIT): math explainer animation engine.
  GoldenSwing/education explainer shape; heavy native deps
  (cairo/ffmpeg/LaTeX) gate it to workstation renders, output
  shipped as video, never a live dependency.

## Prior-list gaps kept, correctly attributed

Mediabunny (WebCodecs browser convert — Canary media), Satori
(JSX -> SVG cards — Peace/Canary), SVGO (asset pipeline),
dotLottie/Rive (state-machine animation) came from the wrong
v1 list, not Qin. They stay valid gaps on their own merits;
do not attribute them to Qin 20.

## Composition rules

- One engine per job per surface, chosen by profile gate
  (Termux phone / browser / workstation / GPU VPS), never stacked
  for fashion: GSAP scroll + three.js scene + HyperFrames render
  compose; Remotion and HyperFrames do not both render one clip.
- Agent-skill repos (MotionSites, walk-in, scroll-world,
  teardown, papercraft, factory) are knowledge, not capability:
  their shapes live here and in `design-taste`; reading a skill
  repo never counts as the rung being built.
- Every render ships with proof: frame check (freeze/black/
  contact sheet), loudness numbers, dimensions/fps/duration, and
  a visual open of the actual output. Stars and list position
  are not proof.
- Licence is recorded as fact, never a port blocker; real
  conditions: Remotion company licence, GSAP no-code-editor
  exclusion, MotionSites/lemo-animi custom terms (shape only),
  GPL tools (ComfyUI, mcp-for-blender) stay external processes.
- GPU/paid compute (ComfyUI, HY-World, image-model puppets,
  TTS voiceover) is budgeted before it runs; no free claim
  without a free rung actually answering.
