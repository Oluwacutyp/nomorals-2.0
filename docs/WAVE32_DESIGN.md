# Wave 32 — Design/UX Department (`nomorals/designux/`)

Builder G. New standalone package + `tests/test_wave32_designux.py`
(22 tests) + this doc. **No push from this builder; fake transport
only** — nothing sends, no credentials, no network. Registry /
census / command-surface wiring is the integrator's, untouched here.
The settled games/music font map in `social/chat/design.py` is not
modified; this department is the general system above it.

Standalone proof: `python3 -m nomorals.designux lagos-group rainy`
prints identity + card + audit + benchmark JSON and the text card.
Stdlib-only; imports nothing from the rest of nomorals, so it lifts
out whole and never slows boot.

## Modules

| Module | Responsibility |
|---|---|
| `typography.py` | 22 Unicode fonts generated from block bases (unicodedata-checked, Letterlike exceptions), coverage/readability scoring, protected tokens (commands/URLs/mentions/code never styled), plain inversion, display width/wrap |
| `identity.py` | Visual identity per tenant + season: deterministic generative palette/fonts/divider/motif, hemisphere- and climate-aware seasons (tropical rainy/dry, not imported snow), WCAG contrast by construction, tenant overrides with contrast repair |
| `formatting.py` | One semantic message → Telegram HTML / WhatsApp markup / Discord markdown / web / plain / SMS; escaping per route, button tones (real `style` only where the route has colours), chunking, gaps named, footer exact, free conversation never styled, plain twin always |
| `cards.py` | Rich cards (10 kinds) rendering as text box, HTML, and a real generated SVG image; image/sticker/audio/animation hooks with mandatory alt text; sticker-pack and audio-cue specs; `FakeMediaTransport` |
| `icons.py` | One semantic emoji/icon registry (48) with labels + ascii fallbacks, density budget, kaomoji by mood |
| `motion.py` | Animation specs: keyframes, 7 easings, sampling, CSS export with `prefers-reduced-motion`, reduced-motion rendering, flash cap 3/s (WCAG 2.3.1), live-edit ticker frames |
| `delight.py` | Easter eggs (declared triggers, cooldowns, seeded rarity, daily surprise budget, never on critical kinds), fun state (streaks/combos, no streak-shame), generated seasonal events + daily surprises per tenant/date |
| `experiment.py` | A/B attractiveness: deterministic assignment, Wilson CIs, two-proportion z, winner only with sample + significance + accessibility floor + complaint brake; fun-mechanics evaluation on return/completion/delight/complaints |
| `accessibility.py` | Audit (contrast, styled load, emoji density, line length, flash, loops, alt text, colour-only meaning) with fixes, and an accessible twin that keeps content and words |
| `benchmark.py` | Septorch / LagosLife / SilentTech archetype rubric + surpass check (below) |
| `department.py` | `DesignUXDepartment.compose()` pipeline: identity → card → platform render + plain/accessible twins + hooks (fake) + audit + motion + seasonal/daily context + benchmark; `.design` declared intents |

## Design rules carried from the house

- Presentation only: anything typed back stays plain ASCII
  (`style_text` protects `/commands`, URLs, `@mentions`, `#tags`,
  code spans, emails, ids).
- Styling never eats a message: unknown font → input unchanged;
  unknown icon/animation/card → loud `ValueError` at build time,
  never a guessed render at send time.
- Public-first multi-tenant: identity is per tenant/season/version,
  deterministic across restarts, cousins not clones between groups;
  tenant overrides are sovereign with a legibility floor (contrast
  repaired, repair reported).
- Surface parity: same content/buttons/meaning on every platform;
  route gaps (WhatsApp button colours, live edit) are named in the
  render dict, never silently dropped.
- Beauty AND accessibility (why choose): a variant that breaches
  the a11y floor cannot win an experiment; alt text is mandatory
  on visual hooks; meaning never rides on emoji/colour alone.
- Delight is engineered: budgets and cooldowns keep wonder from
  becoming spam; moderation/payment/error moments get zero eggs.

## Benchmark: Septorch / LagosLife / SilentTech

Honesty first: archetype profiles distilled from material Stephanie
has shown us (Septorch living-world game cards, LagosLife local
social flavour, Silent Tech rich-message creative cards), scored
0–10 on 8 dimensions as rubric judgements — **not measurements of
their live products**. Our score is computed from the render objects
(contrast, audit, hooks, fonts), not asserted.

Surpass = higher total **and** no dimension left behind by >1.
Current demo render (`lagos-group`, rainy): ours **73.8/80**,
winning all 8 dimensions against each archetype (typography,
identity, rich media, motion, delight, accessibility, platform
parity, personalisation) — the widest gaps are accessibility and
platform parity, where the archetypes are weakest and we are
structural. Live side-by-side proof with Stephanie on real routes
is still owed; the rubric is the bar, not the proof.

## Tests

22 tests: font generation/inversion/coverage, protected tokens,
identity determinism + contrast in all 8 seasons × dark/light,
hemisphere/tropical seasons, override legibility, platform parity
+ escaping + footer, card fidelities (text/HTML/SVG, injection
escaped), hooks/alt, icons, motion/reduced/flash cap, easter-egg
cooldown/budget/critical silence, streaks, generated events,
a11y audit + twin, A/B evidence rules + guardrail, fun eval,
benchmark surpass, department pipeline (fake only).

Run here with an isolated stdlib runner (system python has no
pytest): **22/22 passed**, plus the `__main__` standalone proof.
Integrator: re-run under the suite venv
(`pytest tests/test_wave32_designux.py`).

## Still owed (never claim complete)

- Integrator wiring: registry/census/command surface, routing
  `compose()` into real senders, media/sticker/audio departments
  fulfilling hooks for real.
- Live proof with Stephanie: identity in a real group across a
  season change, card on Telegram + WhatsApp, ticker via live edit.
- Real A/B data: the experiment machinery is proven on synthetic
  events only; attractiveness winners need live exposures.
- Archetype scores are judgements from shown material; a live
  Septorch/LagosLife/SilentTech side-by-side could move them.
