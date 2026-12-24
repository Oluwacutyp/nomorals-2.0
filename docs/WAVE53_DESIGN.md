# Wave 53 design deeper: Motion Cards — generated storyboards

Stephanie: beyond in every aspect — architecture, fun,
attractiveness, creativity, fonts/typography. Themes Neon Empire /
Royal Ledger / Lagos Pop rotate (her pick, all three). Builder C,
parallel-disjoint: **new files only**, no shared edits, no
commit/push from here.

## The gap this closes

Wave 46 animated *one* card (preset + particles + ticker). Wave 50
generated *static* card art (land/rich-list/tournament SVG→PNG).
Nothing composed a card as a timed sequence: no multi-scene
storyboard, no kinetic typography with a reading budget, no
festival composition at all, choreography was chosen from presets,
flash safety was asserted (`flash_hz: 0`) rather than measured, and
the A/B fun eval had no sample-size maths — an under-powered
experiment is a coin flip wearing a lab coat.

## What landed

`nomorals/designux/motion_cards.py` (domain naming: Motion Cards;
imports only sibling designux modules, stands alone):

- **Generated choreography, not presets.** Beat (420–780ms), stagger
  pattern (cascade/wave/radial/spiral/column/mirror), entrance, a
  seeded cubic-bezier easing inside safe bounds (sampled honestly,
  exact endpoints), travel/rotation/scale budgets, particle field,
  motif run, composition-zone proportions, type-scale ratio and
  theme-voiced decorative copy are all derived deterministically
  from (tenant, day, kind, subject, theme). Same inputs replay
  identically; `generation_diversity()` measures the spread across
  tenants (24/24 distinct fingerprints in tests) so "generated" is
  a number. Decorative copy is labelled fact-free; every fact comes
  from the caller's data.
- **Festival + arena compositions** from plain dicts:
  `festival_card` (opening → lineup → detail → finale) and
  `arena_card` (opening → tale of the tape → verdict → finale;
  moments versus/champion/comeback/streak/result). A winner, score,
  lineup or venue appears only if the data said it — absence renders
  "to be announced" / "still to play". Names privacy-scrubbed
  (wave-29 sparks lesson).
- **Kinetic typography with a dwell budget.** Headlines reveal word
  by word in the wave-46 pairing's header font (plain twin always,
  protected tokens unstyled, numbers plain in rows); scene duration
  is generated from beat + reveal + a labelled glance-dwell model
  (650ms + 80ms/word + 220ms/row for big card type), and the audit
  fails any scene that flashes past its own words. Typical
  storyboard ≈ 9s over 4 scenes.
- **WCAG measured on the artefact.** Every composition zone records
  its ground; ink is contrast-repaired before entering the scene
  and re-measured after (min ratio ≥ 3.0 graphic / 4.5 text across
  all kinds × themes in tests). Flash safety is *sampled*:
  `luminance_series` + `analyse_flash` count opposing ≥0.10
  luminance changes in the worst 1s window (WCAG 2.3.1, simplified
  and labelled) — the test suite feeds it a strobe and watches it
  fail. Vestibular load (travel/rotation/scale/parallax) is scored
  from the actual parameters and budget-clamped by construction
  (deterministic, labelled) instead of shipping audit errors.
- **Reduced motion is a first-class storyboard**: zero
  travel/rotation/particles, same scenes/facts/order, static alt
  wording, poster leg on WhatsApp — and the A/B assignment never
  routes a reduced-motion person into a kinetic variant.
- **Preview packets, honest legs.** `build_preview_packet` ships
  timestamped text storyboard + plain/accessible twins,
  contact-sheet SVG (all scenes, `role=img`, reduced-motion media
  query), poster SVG, alt text and a timed narration script with an
  honest fit check. Telegram leg: live-edit schedule spaced ≥1s
  for the edit budget, complete final frame, callback ids over the
  64-byte budget omitted-and-listed (never truncated — a test caught
  silent truncation in button scrubbing; fixed in the module).
  WhatsApp leg: animated-sticker *spec* (512px, 12fps, labelled
  "spec only — no sticker bytes rendered") + poster, or
  poster+caption with the reason named (reduced motion / over the
  house 10s sticker cap); >3 buttons become list rows. Numbered
  text always works. `FakeMotionTransport` dedupes on
  (fingerprint, channel, recipient); no transport = `pending`,
  raising leg = `failed`, other legs still go. Nothing faked sent.
- **Powered A/B fun eval.** `motion_variants` (kinetic_full /
  kinetic_gentle / static_poster) carry measured a11y scores
  (audit minus vestibular penalty). `required_sample_size` does the
  two-proportion power maths (baseline 20%, MDE 3pts → 2,944 per
  variant). `FunExperiment` reuses the wave-32 experiment rules:
  deterministic assignment, powered sample + statistical separation
  + accessibility floor + complaint brake before any winner, fun
  scored from return/completion/delight/complaint evidence.
  `plan_fun_experiment` prices the answer before anyone is exposed.

## Proof

- `tests/test_wave53_design_motion.py` — 30 tests, isolated venv
  (`/tmp/w53-design-venv`, pytest 9.2.0), fake legs only: every
  kind × every theme audits clean, determinism + diversity,
  vestibular budget across 40 seeds at full magnitude, reduced
  motion same-facts, kinetic reveal/dwell, strobe detection,
  facts-never-invented, all five arena moments, packet legs/caps/
  overflow/callback budget, pending/dedupe/failed, privacy
  scrubbing, rotation, critique gate, narration timing, sample-size
  maths, A/B guardrails + winner + complaint brake, bundle.
- Adjacent design suites re-run green with it: wave-46 + wave-47 +
  wave-50 design (107 passed, 3 skipped across the four files;
  skips are Pillow-absent PNG tests in the isolated venv).
- Two real flaws found by running it and fixed in the module, not
  the tests: storyboards initially ran 20–25s (prose reading pace
  applied to glanceable card type; WA sticker leg unreachable) and
  vestibular draws could exceed budget / variant a11y scores sat
  under the experiment floor so no winner could ever ship.

## Integrator seams (not done here, by design)

- Export from `nomorals/designux/__init__.py` and declare
  `festival_card` / `arena_moment_card` in control/catalog
  (`motion_integrator_bundle()` lists them, `wired: False`).
- Wire packets into the card photo lane (poster PNG via the wave-50
  atelier) and the Telegram live-edit lane; render real animated
  sticker bytes for the WhatsApp leg or keep it spec+poster,
  labelled either way.
- **Live proof with Stephanie owed**: storyboard taps on
  WhatsApp/Telegram in a real group, reduced-motion rendering on a
  real phone, festival card from a real event. Fake legs only here.

## Benchmark credit (docs only)

Animated announcement/celebration cards benchmarked against the
living-world bots Stephanie fed in (Septorch / Lagos Life class
surfaces) and festival-lineup poster conventions; Devon domain
naming throughout the code.
