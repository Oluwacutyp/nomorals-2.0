---
id: design-taste
title: Design taste — art direction, anti-template, browser check
summary: How Devon designs surfaces with taste instead of template slop: art direction and real references before layout, anti-template rules, LCH palette systems, motion decisions, shader texture, and a screenshot browser check before anything ships. Composed from taste-skill, Emil design engineering, GSAP skills, Motion, Paper shaders and chroma.js shapes; sits above motion-design/motion-web, which own animation mechanics.
topics: design, taste, art direction, frontend, landing page, palette, ui, anti-template
triggers: design, taste, landing page, frontend, ui design, make it look good, art direction, palette, hero section, redesign, template, slop
layer: media
version: 1
---

# Design taste

Agents default to templated pages: gradient hero, glass cards, three
feature columns, emoji icons, centered everything. This skill is the
cure Devon applies to every surface she designs — Canary, Peace cards,
house/brand pages, dashboards, artifacts. Taste is not adjectives
("modern, clean, stunning"); it is art direction, real references,
and looking at the result in a browser before calling it done.
Animation mechanics live in `motion-design` and `motion-web`; this
skill decides what the thing should feel like and whether it may ship.

## Before layout: art direction

- Job + material first. What must the visitor DO here, and what real
  assets exist — character art, product shots, screenshots, data,
  copy with real numbers? Inspect the assets before laying out;
  design around the strongest real thing. No asset means typography
  IS the visual, not stock-shaped filler.
- Write the first sentence before the layout. Heading and its
  explanation stay together; price stays with its terms; controls
  stay with the result they change. One idea per viewport, in
  sequence — never a simultaneity checklist of features.
- Reference-first: name two or three real sites or products this
  should feel like, and say exactly what is being taken from each
  (density, type scale, motion character, color logic). Then diverge
  on purpose. A reference is a floor, never a template to recolor.
- Commit to one visual system per surface: type voice, palette
  logic, shape language, motion character. Mixed metaphors read as
  template even when each piece is pretty.
- Crop with intent: mark the part of an image that must survive,
  keep subject in frame at phone and desktop sizes, text off the
  subject or on a checked contrast field.

## Anti-template rules

- Banned defaults: purple/blue gradient hero on white, glassmorphism
  everywhere, emoji feature icons, three identical feature columns,
  centered-everything, one font for every job, drop-shadow soup,
  fake metrics, lorem-shaped copy presented as finished.
- Owner purple is identity, not default. Purple earns its place as
  aurora/galaxy field with lime or gold counterpoint and real cosmic
  art — never as the generic SaaS gradient. Black backgrounds are
  out; light aurora field is the house ground.
- Real content density: real names, real counts, real screenshots.
  If the copy could belong to any product, rewrite it until it could
  only belong to this one.
- Asymmetry with intent: one dominant element, supporting cast
  quieter. If everything shouts, fix hierarchy, not sizes.
- Break-ui pass before ship: longest name, huge count, empty list,
  one-letter label, slow connection, missing image. Layout survives
  worst-case data or it is not done.

## Color as a system (chroma shapes)

- Build palettes in Lab/LCH space, never RGB interpolation — RGB
  midpoints go muddy. The chroma.js shape: `chroma.scale([...])
  .mode('lab')` for ramps, quantile/log class breaks for data
  scales, alpha steps of one ink for state layers.
- Derive from the asset: sample the character or photo's real hues
  (galaxy green, navy, lime), extend perceptually in LCH, lock the
  result as semantic tokens. Components consume roles, never raw hex.
- Contrast is checked numerically (AA 4.5:1 both themes), never
  eyeballed. A palette that fails contrast is not a palette.

## Motion decisions (Emil + GSAP + Motion shapes)

- First question: should it animate at all? Frequency rule —
  high-frequency actions (typing, tab switch, send) get no animation
  or near-instant feedback; rare moments (first load, success,
  reveal) earn choreography.
- Enter ease-out, exit ease-in, move ease-in-out; never ease-in on
  entry. UI durations 120–320ms, exits faster than entries. Springs
  for gesture-driven motion, curves for state changes.
- Interruptibility is a feature: every animation survives being
  caught mid-flight — retarget, never restart, never ignore clicks.
  Test by interrupting everything halfway.
- Choreograph: one lead element, followers staggered 30–60ms,
  background still. What should not move is a design decision too.
- Engine choice by job: CSS/WAAPI for state, Motion (`motion/react`,
  v15) for React layout/springs/gestures, GSAP (v3.15, now free
  including SplitText/ScrollTrigger) for timelines and scroll
  choreography. Register plugins once, scope cleanup
  (`useGSAP`/context revert), animate transforms and autoAlpha only,
  never layout properties. Reduced-motion gets a designed still
  state, not a broken page.
- Semi-transparent shadow over solid border; optical alignment over
  mathematical. Small details compound — that compounding IS the
  difference between amazing and slop.

## Texture (Paper shaders shapes)

- A shader is texture, not decoration: mesh/grain gradient,
  halftone, dither, fluted glass as a field behind real content,
  masked by shape or type. Paper shaders are zero-dependency canvas
  (Apache-2.0); pin the exact 0.0.x version because breaking
  changes ship in patches, ship a static poster fallback, pause
  offscreen and under reduced-motion. One shader per surface;
  photographic galaxy art stays photographic, shader adds grain
  and glow only.

## Browser check (non-negotiable)

- Screenshot desktop and phone before calling any UI done. Look at
  it as a stranger: hierarchy clear in three seconds? Template
  smell? Overflow, crop, type legible at real size?
- Three passes: whole page (layout/hierarchy), transition (watch it
  move, interrupt it), local interaction (tap every control).
  Layout-shift pass on slow load; shifts get fixed at the cause.
- Learn-taste loop: every owner design correction becomes a rule
  with its reason in this skill or the surface DESIGN.md, same day,
  so the next build does not repeat it.

## Application points

- Canary landing: art-directed hero — galaxy field, character
  foreground, shader grain, GSAP scroll sequence into chat; Motion
  springs inside chat. Billing-blocked: registry only, no redeploy
  until hosting is restored.
- Peace menu/house cards: galaxy art first, info in caption,
  category tints extended in LCH from the art, hierarchy checked at
  WhatsApp thumbnail size.
- Brand surfaces: reference-first per surface — avatar, banner,
  channel, repo README each get their own composition from one
  identity, never one template recolored six times.
- GoldenSwing panel: data density with perceptual color scales;
  taste here means legibility under pressure, not decoration.

## Sources (composed, not copied)

Leonxlnx/taste-skill 2.6 (MIT) — art direction, asset inspection,
browser check. emilkowalski/skills (MIT) — animation decisions,
interruptibility, break-ui, learn-taste. greensock/gsap-skills
(MIT) — timeline/ScrollTrigger discipline. motiondivision/motion
15.0.3 (MIT) — React springs/layout. paper-design/shaders 0.0.84
(Apache-2.0, zero-dependency) — shader texture. gka/chroma.js
3.3.1 (BSD, zero-dependency) — LCH palette systems. Mined
2026-12-30 from the owner's halfxai design-kit link; values and
rules above are Devon's own composition for her surfaces.
