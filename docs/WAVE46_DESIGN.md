# Wave 46 — Design Deeper (`nomorals/designux/wave46_design.py`)

Builder D. Base `baafb432`. New module + minimal `designux/__init__.py`
export + `tests/test_wave46_design.py` (30 tests) + this doc.
**No push/commit from this builder; fake transport legs only** —
nothing sends, no network, no credentials. Boot/arena/suite/census
untouched; arena is consumed only as event *names* and copy, never
imported. Stdlib-only, imports only designux siblings, so the
department still lifts out whole and never slows boot.

## Inspected first (not rebuilt)

- `designux/` (Wave 32/33): deterministic tenant/season identity,
  the three rotating families Stephanie picked — **Neon Empire /
  Royal Ledger / Lagos Pop** — light+dark WCAG palettes with
  contrast repair, rotation schedule with pins/overrides, 22
  Unicode fonts with protected tokens, rich cards (text/HTML/SVG +
  image/sticker/audio hooks), motion presets with the 3/s flash cap
  and reduced-motion rendering, easter-egg delight with cooldowns
  and budgets, A/B attractiveness, accessibility audit + twin,
  per-family theme preview cards.
- `themes/` (chat-theme service) and `richmsg/` (rich-message
  creative/preview): separate departments; this wave composes with
  their *concepts* (preview packets, design metadata) without
  importing or modifying them.

Gaps this wave fills: identity was static within a season, fonts
were three fixed slots per family, animation was a preset with no
storyboard/particles/per-surface legs, delight was chat-triggered
rather than tied to arena moments, and there was no single packet
showing one designed moment honestly on WhatsApp **and** Telegram.

## What was built

### 1. Generative seasonal identity evolution
`season_phase(day, hemisphere, climate)` → season, phase 0..1
through it, next season (temperate quarters incl. winter crossing
New Year; tropical rainy/dry with real lengths; southern flip).
`evolve_identity(tenant, day, theme=None|pinned, …)` defaults to the
standing rotation — all three families turning is still the house
identity — and evolves within the season:

- generated name: family + seeded epithet + season noun
  (e.g. *Neon Empire · Circuit Frost*, *Lagos Pop · Hibiscus
  Harmattan*); the epithet is seeded by **season-instance year**, so
  it never changes mid-winter just because the calendar flipped;
- accent hue drift ±5° across the phase plus tenant-seeded ±3°
  (bounded ≤8°, family stays recognisable), secondary/tertiary
  counter-drift, every colour contrast-repaired back over its floor;
- generated motif ribbon (family motifs + season motif, seeded),
  pattern density swelling mid-season (`0.35 + 0.5·sin(π·phase)`);
- background/ink/muted never drift — legibility is the floor
  evolution stands on. Audit in every packet: ink/muted ≥4.5,
  accent-ink ≥4.5, graphic swatches ≥3.0, AA/AAA reported,
  labelled-not-colour-only, alt text naming everything.
- `evolution_timeline()` samples the look travelling (rotation and
  seasons visibly turn); `continuity(a, b)` scores recognisability
  and names a rotation turn as a costume change, not a stranger.

### 2. Typography pairing engine
`pair_typography(theme, purpose, sample, accessible=False, top=5)`
ranks header/body/accent trios over the 22-font registry for seven
purposes (announcement, arena_result, celebration, ledger, quest,
welcome, profile). Score 0..100 with a per-pairing breakdown:
readability (body weighted heaviest — a styled paragraph is a wall;
display fonts are not eligible as body), contrast-of-style (family
contrast or a weight step), theme affinity (the family's own trio
earns 16 points, it is not handed the win — a celebration purpose
can outrank it), purpose fit (digit legibility for results/ledgers,
playfulness for celebrations, ceremony for quests), coverage of the
actual sample incl. digits, screen-reader load. Super/subscript
(poor screen-reader) fonts are never load-bearing. Accessible mode
raises every floor: header font prior ≥0.85, body plain/sans only.
Each pairing ships a live sample with plain twin, fallback chains,
and `type_scale()` — a modular scale with WCAG floors (body ≥16px,
line-height 1.5, 66ch measure, 44px touch targets).

### 3. Animated card specs
`animated_card_spec(card, evolved, intensity, reduced_motion)`:
an 8-frame sampled storyboard (t_ms, phase enter/hold/settle,
interpolated props, ticker text frame, rotating motif frame),
seeded particle choreography in the evolved palette (≤48, family
motif shapes, single fade — flash rate 0 by construction, cap
3/s WCAG 2.3.1), an animated SVG with
`prefers-reduced-motion` hiding the particles plus a static poster
SVG, and honest per-surface legs: Telegram live-edit ticker
(edit-budget capped, final frame complete, real button `style`),
WhatsApp animated-sticker spec + poster fallback with the live-edit
gap named (no button-colour field faked), web CSS with the
reduced-motion media query, plain static twin. Ambient forever-loops
are capped at 3; reduced motion = one static frame, zero particles.

### 4. Delight moments tied to arena events
14 events (`match_start`, `opening_move`, `comeback`, `upset`,
`photo_finish`, `champion_crowned`, `streak_milestone`,
`personal_best`, `rivalry_rematch`, `quiet_hero`,
`honourable_draw`, `graceful_defeat`, `season_rollover`,
`level_up`), each voiced **per family** — the same comeback is a
voltage surge in Neon Empire, a ledger rewritten in Royal Ledger,
street magic in Lagos Pop — with icon, animation, audio cue,
buttons with tones, alt + accessible twins, and seasonal-event
context. Magnitude scales intensity/particles, capped: a friendly
win does not get a coronation; defeat and draws get honour, never
mockery. Critical contexts (error/moderation/payment/security/
refusal) return `None` — never interrupted.

`ArenaDelightEngine` is the delivery discipline: **exactly-once per
event id** (bounded id memory), per-(tenant, event) cooldowns,
daily budget, critical suppression that does **not** burn the event
id (the moment can land when the context is right), `dry_run`
previews that consume nothing, and stats counters naming every
suppression reason.

### 5. Preview packets (WhatsApp / Telegram parity)
`preview_packet(tenant, day, title/body/rows/buttons, event=…)`
assembles evolved identity + pairing + animated card + delight beat
+ per-platform renders: same content/buttons/meaning everywhere,
Telegram HTML vs WhatsApp markup escaping, button tones (real
`style` only where the route has colours), WhatsApp reply-button
cap of 3 with **overflow actions listed, not dropped**, gaps named,
chunk budgets checked, plain + accessible twins, WCAG audit
(evolved identity + card + text), and a computed `critique_design`
(identity distinctiveness, typography, creativity, coherence,
motion, delight, accessibility, platform parity — accessibility is
a gate, not an average). Legs are recorded through
`FakeDesignTransport` as `spec-recorded-not-sent`. The whole packet
is JSON-serialisable (asserted at build time).
`preview_all_themes()` shows all three families wearing the same
moment plus which one the tenant wears today and when it next turns.

## Verification

30 focused tests in `tests/test_wave46_design.py`, isolated to
`nomorals.designux`: season phase (temperate/tropical/south),
evolution determinism + WCAG sweep (3 themes × 8 seasons × dark/
light × 3 phases), phase drift/density/epithet stability across New
Year, rotation timeline turning through all three families,
continuity, pairing ranking/floors/purpose-voice/accessible mode,
type-scale floors, storyboard + surface legs, animated vs poster
SVG, reduced motion, seeded particles, hostile-title escaping,
all 14 events × 3 themes voiced distinctly, magnitude scaling,
critical silence, exactly-once/cooldown/budget/dry-run engine,
WA/TG parity + gaps + button cap overflow, audit-ok sweep over all
events × themes, escaping per platform, all-themes shop window.

Run in this builder session via a minimal pytest shim (no pytest on
the box): **30 passed**. Neighbouring `test_wave32_designux.py`
still **22 passed** with the new export. Integrator should re-run
under real pytest.

## Integrator notes / still owed

- Wiring is the integrator's: arena event emission → 
  `ArenaDelightEngine.offer(event, tenant, event_id=…)` →
  `preview_packet(...)` → real WA/TG routes; command surface,
  census/registry, and persistence of engine counters/tenant pins
  untouched here.
- **Live proof owed**: no real WhatsApp/Telegram send, sticker, or
  live-edit was performed; packets say so (`live_proof` field).
  Fixed-in-tests is not fixed — Stephanie seeing a comeback card
  land in both surfaces, in the rotating theme of the day, is the
  gate.
- Richmsg/theme-service composition (feeding packet design metadata
  into rich-message creative) is a natural next seam, deliberately
  not crossed here to keep ownership clean.
