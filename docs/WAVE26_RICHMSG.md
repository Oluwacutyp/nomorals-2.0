# Wave 26 — Richmsg occasions + WA parity missing=3 resolution (Builder C)

Base `18d34300` (wave 25). Owned surface only: `nomorals/richmsg/*`,
`nomorals/social/chat/wa_routes.py`, `tests/test_wave26_richmsg.py`,
`tests/test_wave26_wa_parity.py`, this doc (plus one wave-25 assertion
updated where wave 26 implemented the thing it asserted missing).
No control/command catalog, census, platform_parity, or suite edits.
Pure specs + fake transport: **no real traffic, credentials, or payments.**
Proto field claims remain unverified exactly as in wave 25.

## 1. Creative templates expansion (`nomorals/richmsg/`)

Counts before → after:

| dimension | wave 25 | wave 26 |
|---|---|---|
| palettes | 6 | **16** |
| typographies | 4 | **8** |
| layouts | 4 | **12** |
| motifs | 6 | **14** |
| animations | 5 | **11** |
| occasions | 0 | **14** |
| generative combos (palette×type×layout×motif) | 576 | **21,504** |

- `creative.py` — +10 palettes (birthday_candy, ocean_depth, forest_moss,
  crimson_stage, mono_ink, sand_dune, lavender_mist, citrus_pop,
  slate_pro, rose_quartz), +4 typographies, +8 layouts (split_header,
  menu_board, invoice_sheet, poll_bars, sticker_square, banner_strip,
  center_stage, card_stack), +8 motifs, +6 animations (bounce_in,
  typewriter, marquee, pulse_ring, flip_card, gradient_shift) each with
  real keyframes + reduced-motion fallback. Generative variants now also
  derive gradient angle, motif scale, and animation from the seed;
  `generative_variants(seed, n)` returns n distinct deterministic variants.
  Note: expanding the token tables remaps existing seeds to new designs
  (same seed → same card still holds within a version).
- **Contrast**: `palette_contrast_report()` computes text/bg, text/surface,
  muted/bg, accent/bg for every palette; **all 16 pass WCAG AA (≥4.5) on
  all four pairs** (test-enforced). `design_card` now refuses any palette
  failing AA and stamps the full report into the design. `best_text_on()`
  picks black/white foregrounds for accent fills.
- `templates.py` (new) — **occasion engine**: birthday, invite, menu,
  announcement, invoice, event, poll_card, sticker_card, sale,
  payment_card, thank_you, welcome, reminder, congratulations. Each
  occasion carries default design tokens, headline/body copy with
  `{field}` personalization, required fields (validated, named when
  missing), CTA buttons, and the typed core builder it rides.
  `build_occasion_card(occasion, fields, seed=…, …)`: occasion defaults,
  seed-generative wholesale override, explicit design overrides win.
  `occasion_catalog()` feeds pickers. Non-commerce cards stamp
  `not_a_payment_request` so a menu price can never read as a payment ask.
- `core.py` — `build_invoice` (integer-minor line items, computed total,
  caller-total mismatch refused, float money refused) and
  `build_sticker_card` (opaque media_ref, never inline bytes). Catalog:
  invoice + sticker move `planned`/`elsewhere-unverified` →
  `studio-builder` (wire claims still unverified).
- `preview.py` — occasion label, display lines (menu prices, invoice
  lines + total, poll options), CTA row in text preview; HTML preview
  gains gradient (seed angle), `data-occasion/motif/animation`, items
  list, CTA buttons — everything escaped (injection test).
- `parity.py` — invoice → labelled TG `sendInvoice`; sticker →
  `sendSticker` spec with named gaps. Every occasion now has a TG parity
  method (test-enforced); unmapped kinds still raise.
- `studio.py` — `occasion_card(...)` bundle (spec + text/HTML preview +
  TG parity); `invoice` joins commerce kinds that `send_direct` refuses.

### Safety (wave-25 laws, inherited not re-invented)
Commerce occasions (invoice, sale, payment_card) route through
`core.guard_payment`: owner creative **unlimited but always labelled**
in-card + watermark (huge-invoice test), test mode capped, **stranger
fake-payment amounts refused even labelled on every commerce occasion**,
real mode requires consent context and refuses strangers, label
stripping detected by `assert_label_intact` (now covering invoices) at
draft/send time. Commerce still requires the confirmation flow.

## 2. WA parity missing=3 → 1 (`wa_routes.py`)

Wave-25 unverified cells, each re-examined against in-repo evidence:

| cell | wave 25 | wave 26 | basis |
|---|---|---|---|
| `business_catalog` × wa-whatsmeow | unverified/missing | **unsupported / platform-limited** | Code evidence: `whatsapp.py:get_catalog`, `control.py` catalog entry, and `runtime_chatops` catalog handler all record whatsmeow implements **no catalog API** and the Go bridge refuses in words; catalog rides the Baileys business socket. Remedy: route over wa-baileys or product cards; picker never chooses whatsmeow (fake-transport test). |
| `sticker_react` × wa-official | unverified/missing | **partial / degraded** | Sticker reactions rolled out in stages (`platform_parity` wa.sticker_reactions: native, rolling) — the same rollout-dependent evidence class this matrix already grades partial for official voice transcription / channel annotation. Degraded, **not works**; proof owed on Stephanie's client (version + account) named in remedy + PROOF_OWED. Official surface still never auto-picked. |
| `sticker_react` × wa-whatsmeow | unverified/missing | **stays unverified / missing** | No helper, no bridge verb, no live proof — a spec alone never promotes a cell. Wave 26 adds claim-labelled `whatsmeow_sticker_reaction_spec()` so the live probe payload is ready, sharpens the per-cell remedy, and names the exact probe. Picker excludes it by default; opt-in ranks it after Baileys; fake-transport failover test proves no silent fallover. |

Parity counts: **works 30, degraded 21→22, platform-limited 18→19,
missing 3→1** (72 cells, `matrix_errors()==()`,
`parity_matrix().completeness_errors()==()`).

- Per-cell remedy overrides: `_TABLE` entries may carry a third element
  (named remedy) instead of the generic feature fallback.
- `PROOF_OWED` registry + `proof_owed_cells()`: every cell still owing
  live proof (whatsmeow/official/Baileys sticker-react, Baileys channel
  sticker annotation) with probe steps, acceptance criteria, maximum
  promotion a passing probe allows, and fallback until then. Joined
  against live matrix grades so it cannot drift; test asserts every
  unverified cell has a named probe and nothing owed reads `supported`.

## Proof (isolated)
```
env -i HOME=/tmp/w26home NM_HOME=/tmp/w26home /tmp/w26venv/bin/python -m pytest \
  tests/test_wave26_richmsg.py tests/test_wave26_wa_parity.py \
  tests/test_wave25_richmsg.py tests/test_wave25_wa_routes.py -q -p no:cacheprovider
# 62 passed
```
(venv created fresh in /tmp with pytest only; counts in report.)

## Still owed (never claim otherwise)
- Live sticker-react probes per `PROOF_OWED` (whatsmeow cell stays
  missing until then; official cell stays degraded until Stephanie's
  client check; Baileys/channel cells stay partial until render proof).
- Wire-verify richmsg proto claims per route before any real send;
  render design specs to actual card images/animated media (media dept).
- Live proof with Stephanie on a real route — not done here.
