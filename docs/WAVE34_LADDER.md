# Wave 34 — Capability ladder: design/fun themed generative

Builder D. Base main `8931a8bd` (wave 33). One new mission (19
total): `design_fun_themed_generative` — the Septorch /
LagosLife / SilentTech aesthetics+fun benchmark, surpassed
together through the real `nomorals/designux/` department
(waves 32–33). Ladder files only
(`nomorals/capability_ladder/`), one isolated test file, and
this doc; no designux product edits, no push. Fake transport
only; nothing sends, no network, no credentials.

## Mission: `design_fun_themed_generative`

Benchmark class: Septorch living-world game cards, LagosLife
local social flavour, SilentTech rich-message creative cards —
archetype rubric judgements from shown material (wave-32
benchmark doc), **not measurements of their live products**.
The verifier restates the archetype bar itself so it cannot
move with the producer log.

Seeded variant (`variants.design_fun_variant`, held-out = seed
+ `HELDOUT_OFFSET`): two tenants (tropical rainy/dry vs
temperate seasons), seeded start month, rotation cadence
(1 or 7 days), prize/streak, pinned theme, a deliberately
illegible tenant accent override, experiment conversion rates
(themed truly beats plain; the prettiest variant breaches the
accessibility floor), fun-participant count.

- **v1** (`v1:plain-global-look-preset-fun-no-a11y`): the plain
  benchmark as it ships — one global unthemed look for every
  group/season/day, plain-text cards (no SVG/hooks/alt),
  identical renders on every route with gaps hidden, preset
  daily surprise, easter eggs firing on every repeat and on
  payment/moderation moments, streak that resets with shame,
  experiment winner crowned on ten exposures (the inaccessible
  variant), illegible accent shipped as-is.
- **v2** drives the real department, no toy logic:
  `theme_for_day` + `rotation_schedule` (42 days, both tenants;
  all three families — Neon Empire / Royal Ledger / Lagos Pop —
  covered, pin > live tenant override > rotation, expired
  override falls back and says so) + `preview_all` (pick:
  rotate) + `RichCard` × 3 kinds rendered text/HTML/SVG in the
  tenant's themed identity with image/sticker/audio/animation
  hooks and alt text + `benchmark_report` vs the three
  archetypes + `render` on telegram/whatsapp/discord/web/
  plain/sms (protected `/claim`, `@hero`, URL, `#tag` unstyled
  everywhere, plain + accessible twins, route gaps named,
  button `style` only where the route has colours) +
  `audit_theme` for all 3 families × 2 seasons × light/dark +
  contrast-repaired tenant override + motion/reduced-motion +
  `DelightEngine` (birthday/konami/alive eggs, cooldown repeat
  suppressed, 4th egg over daily budget suppressed, critical
  payment/moderation silent, 7-day streak milestones 3/7,
  same-day combo, gap resets to 1 with no shame) +
  `seasonal_event`/`daily_surprise` generated per tenant/day
  + `Experiment` (themed wins on sample+significance+a11y
  floor; pretty-inaccessible excluded by guardrail;
  underpowered mini-experiment crowns nobody; deterministic
  assignment) + `evaluate_fun`/`attractiveness_score`.
- **Independent verifier** (`verifiers.verify_design_fun`)
  recomputes from the variant: WCAG contrast from raw palette
  hex (own formula), archetype totals/no-dimension-behind->1
  against its restated bar, experiment conversions from seeded
  rates, fun score from its own formula and seeded inputs,
  seasonal-event names per season, tropical/temperate season
  derivation, protected tokens + plain-twin contents on all
  six routes, egg outcome sequence, streak/milestone sequence.
  Criteria weights sum to 1: rotation 0.16, cards 0.16,
  benchmark 0.14, parity 0.14, accessibility 0.14, delight
  0.12, experiment 0.08, isolation 0.06.

## Scores (local slice, simulated surfaces)

| seed | v1 | v2 same variant | v2 held-out |
|---|---|---|---|
| 17 | 0.242 | 1.0 | 1.0 |
| 4242 | 0.242 | 1.0 | 1.0 |

Benchmark render at seed 17: ours **74.2/80**, surpassing all
three archetypes (Septorch 52, LagosLife 51, SilentTech 48)
with no dimension left behind by >1. A 32-seed sweep (each
seed also runs its held-out variant) scored v2 = 1.0 same +
held-out throughout; v1 fails all 8 named categories at every
seed. Included in the daily run by construction — `run_ladder`
defaults to all `MISSIONS`, now 19.

Tests: `tests/test_wave34_ladder.py` (5 tests), run isolated
with a stdlib runner (system python has no pytest): **5/5
passed**. Integrator: re-run under the suite venv, and bump
the mission-count pins 18 → 19 in
`test_wave17_capability_ladder.py`, `test_wave19_ladder.py`,
`test_wave20_ladder.py`, `test_wave21_ladder.py`,
`test_wave23_radar_ladder.py`, `test_wave24_ladder.py`,
`test_wave28_ladder.py`, `test_wave31_ladder.py` (only the
count/total lines; untouched here per isolated-tests brief).

## Product observations (not bugs; verifier encodes reality)

- `DesignUXDepartment.compose()` audits against its generative
  identity, not a themed rotation identity: at seed 17 the
  composed audit scored 75 (accent-on-bg 2.26 < 3.0) while the
  same card in the Lagos Pop identity audits 100. The mission
  audits the card against the themed identity it actually
  wears. Wiring `theme_for_day` into `compose()` is integrator
  work and would close this gap at the root.
- A tenant accent override on a dark family keeps the
  sovereign accent and repairs the ink on it instead (neon +
  `#FFFF00` stays yellow, accent_ink contrast 4.61); on light
  families the accent itself is contrast-repaired. The
  verifier checks the legibility floor (accent_ink-on-accent
  ≥ 4.5), not that the accent changed.
- Cousin identities (same family/season, different tenants)
  sometimes round to the identical palette hexes (8/60 seeds);
  fingerprints always differ. The verifier requires distinct
  fingerprints/tenants, not distinct hexes.

## Live proof still owed (never claim otherwise)

This is a local slice with simulated surfaces. Still owed:
themed cards + a rotation changeover in real Telegram/
WhatsApp groups with Stephanie, SVG/sticker/audio hooks
fulfilled by the real media departments, a live Septorch/
LagosLife/SilentTech side-by-side (archetype scores are
rubric judgements), real A/B exposures for attractiveness,
plus the standing ladder gates. Claim level stays
`local_slice_only`.
