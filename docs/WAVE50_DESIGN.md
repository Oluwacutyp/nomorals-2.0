# Wave 50 design: Devon Card Atelier — generated card art to PNG

Stephanie: beyond in every aspect — architecture, fun,
attractiveness, creativity, fonts. Themes Neon Empire / Royal
Ledger / Lagos Pop rotate (her pick, all three).

## The gap this closes

Wave-47 land and rich-list cards are real generated SVG, but both
packets honestly carry the missing step: land says
`needs_rasterize`, rich-list says `rasterization_required_for_live`.
WhatsApp/Telegram photo routes want raster, so the screenshot
surface could not actually ship as a photo. There was also no
tournament card at all, and the wave-46 typography pairing engine
scored pairings that no card applied. Wave 50 builds the missing
department instead of patching three cards separately.

## What landed

`nomorals/designux/card_atelier.py` (domain naming: the Card
Atelier; surfaces are land / rich-list / tournament cards —
benchmarks credited here in docs only, per wave-49 naming):

- **One scene spec, two renders.** A card is a deterministic scene
  (gradient ground, seeded family pattern — Neon circuit traces,
  Royal damask diamonds, Lagos Pop ankara geometry — panels, bars,
  plot cells, bracket connectors, role-tagged text). The same
  scene serializes to SVG (`role=img`, title/desc = alt text) and
  rasterizes to PNG through Pillow. The PNG is never produced by
  parsing the SVG back, so the renders cannot drift. Same inputs =
  byte-identical SVG/PNG = same sha256 = cache key + delivery
  dedupe key (bounded LRU render cache, stats exposed).
- **Three arena surfaces** from plain dicts the arena already
  emits (designux imports nothing from arena; no money moves, no
  state writes):
  - `land_card_art` — plot map (filled = sold, outlined =
    available, labelled), scarcity bar with band word
    (open/low/critical/sold out), list-vs-your price rows, duty
    note; sold out drops the buy button.
  - `rich_list_card_art` — podium medallions (1st raised centre),
    badges, share-of-wealth bars, movement in words
    (up/down/steady/NEW — never an invented arrow), competition
    ranking on ties, top-10 cap stated on the card.
  - `tournament_card_art` — bracket columns with connector lines,
    ★ winner marks, champion medallion, prize pool; undecided
    matches say "to play", a winner is never invented.
- **Typography pairing applied.** `best_pairing` (wave 46) picks
  header/body/accent for theme+purpose; the atelier applies it in
  the caption (styled headline, accent subtitle, money/counts/
  scores plain protected digits), in SVG font stacks/weights/
  italics, and in PNG font selection (serif/sans/mono DejaVu
  mapping). Plain-text twin + full alt text ride every card;
  `accessible=True` raises the pairing floors.
- **WCAG by construction, then re-measured.** Every text
  primitive records its ground; ink is contrast-repaired to AA
  (4.5:1, 3:1 large display) before entering the scene.
  `audit_card_art` re-measures the finished scene (all pairs, alt
  coverage of every row, caption twin, button caps, PNG magic).
  Colour never carries meaning alone.
- **Packets + fake legs.** `build_card_packet` renders WhatsApp
  (image header + caption + ≤3 buttons, else list rows), Telegram
  (photo + caption + inline keyboard inside the 64-byte callback
  budget; over-budget buttons omitted, never truncated) and
  numbered text. `FakeCardArtTransport` dedupes on
  (fingerprint, channel, recipient); no transport = `pending`,
  raising leg = `failed`, other legs still go. Nothing faked sent.
- **Honest raster status.** Pillow present (10.2.0 in the sandbox
  venv) → `png_ready` with real PNG bytes (~60–76 KB at 1080px).
  Pillow missing → `raster_unavailable`, SVG + text only, labelled
  — the old `needs_rasterize` flag is replaced by an actual render
  or an explicit absence, never a pretend photo.
- **Privacy.** Names scrubbed of phone/JID/email shapes before any
  surface (wave-29 sparks lesson); identity-only names become
  "Anonymous Tycoon" / neutral labels.
- **Rotation.** `theme=None` (or `card_art_for_day`) lets the
  tenant's rotation for the day decide among the three families;
  a pin remains possible per tenant via explicit `theme=`.

Exports added to `nomorals/designux/__init__.py`.
`atelier_integrator_bundle()` declares the surface as data only —
no shared registry (control/catalog) was edited from here.

## Proof

- `tests/test_wave50_design.py` — 23 tests: every kind × every
  theme audits clean, PNG magic/determinism/packet byte-equality,
  one-scene SVG+PNG fingerprint behaviour, pairing applied
  (caption/stacks/plain money), accessible mode, rotation,
  scarcity bands, ties/cap/movement words, to-play honesty,
  privacy scrubbing across surfaces, WA/TG/numbered caps, fake
  legs dedupe/pending/failed, cache + bundle.
- Adjacent suites re-run green with it: wave-32 designux +
  wave-47 design (72 tests total across the three files).
- Rendered PNGs eyeballed in all three themes (land/Neon,
  rich-list/Royal, tournament/Lagos Pop): pattern art sits behind
  panels at low opacity, text legible, podium/bracket/plot map
  read at a glance. Two render bugs found by looking and fixed:
  Pillow alpha replacement (translucent art now composites via
  overlay) and colour-emoji glyph gaps in PNG (motif falls back
  to ◆ in raster; SVG/caption keep the emoji).

## Integrator seams (not done here, by design)

- Wire packets into the land/rich-list delivery paths so the
  photo legs replace the `needs_rasterize` /
  `rasterization_required_for_live` flags; declare
  `arena_land_card` / `arena_rich_list_card` /
  `arena_tournament_card` in control/catalog (bundle lists them).
- Live proof with Stephanie on WhatsApp/Telegram taps is still
  owed — fake legs only in this wave.
- Pillow must exist in the deployment environment for
  `png_ready`; without it the packet degrades honestly to SVG.

## Benchmark credit (docs only)

Generated leaderboard/land screenshot cards benchmarked against
the living-world bots Stephanie fed in (Septorch / Lagos Life
class surfaces, wave-47 land/Forbes cards); Devon domain naming
throughout the code.
