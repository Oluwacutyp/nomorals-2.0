# Wave 33 — Identity Themes: Neon Empire / Royal Ledger / Lagos Pop

Builder E. Three named theme families built in full inside the
design/UX identity department (`nomorals/designux/identity.py` +
new `themes.py` preview cards). **Stephanie's pick: build all
three, rotating by season/tenant** — the rotation is the house
identity; no single family is the default. Tests: `tests/test_wave33_themes.py`
(16 tests; Wave 32's 22 still green). **No push, no census, no
registry/command wiring from this builder** — integrator's.
Fake/stdlib only; nothing sends or persists.

Standalone proof:

```
python3 -m nomorals.designux themes lagos-group
```

prints all three preview cards (text), alt text, SVG sizes, and the
next 21 days of rotation with `status: picked-rotate-all-three`,
`pick: "rotate"`.

## The three families

Each is a complete look — light **and** dark palette, font trio,
motif/divider/pattern, season affinities, plain-language
description — not a colour swap. `VisualIdentity` gained a `theme`
field (generative Wave 32 identities keep `theme=""` and identical
fingerprints).

### ⚡ Neon Empire — electric night-city empire (dark-first)
Deep midnight ground, electric cyan signal, magenta + lime sparks.
Fonts `sans_bold_italic / sans / monospace`, divider `≋≋ ⚡ ≋≋`,
pattern `circuit-grid`, motifs ⚡ ◆ ≋ ✦. Seasons: festival, winter,
summer.

### ♛ Royal Ledger — velvet, gold leaf, ceremony on record (light-first)
Deep violet velvet and warm ivory, antique gold accent (dark),
serif ceremony with a script flourish. Fonts `serif_bold /
serif_italic / script`, divider `❖ ───── ❖`, pattern
`damask-diamond`, motifs ♛ ❖ ✦ ⚜. Seasons: autumn, winter, festival.

### 🌴 Lagos Pop — sun, street colour, celebration (light-first)
Warm sunlit ground, danfo-amber signal, palm green, hibiscus
coral; geometric pop energy rooted in Lagos street colour. Fonts
`sans_bold / sans / smallcaps`, divider `◆ ☀ ◆ ☀ ◆`, pattern
`ankara-geometry`, motifs 🌴 ☀ ❀ ◆. Seasons: dry, summer,
festival, rainy.

| Family | Variant | Background | Ink | Accent | Secondary | Tertiary | Muted |
|---|---|---|---|---|---|---|---|
| Neon Empire | dark | `#070B14` | `#F2F7FF` | `#00E5FF` | `#FF3EC8` | `#B6FF2E` | `#A8B8CC` |
| Neon Empire | light | `#F4FBFF` | `#0A1628` | `#007A8C` | `#C2188B` | `#4A7A00` | `#3D526B` |
| Royal Ledger | light | `#FBF7EE` | `#241538` | `#6D28A8` | `#8A6D00` | `#7A1F3D` | `#5A4A6B` |
| Royal Ledger | dark | `#140E24` | `#F7F0DC` | `#D4AF37` | `#B388FF` | `#E8B4D8` | `#C9BCDD` |
| Lagos Pop | light | `#FFF8EC` | `#1E2A0E` | `#B34700` | `#14632E` | `#C2185B` | `#4A5A3A` |
| Lagos Pop | dark | `#101408` | `#FFF6E0` | `#FFB800` | `#3DDC84` | `#FF6FA5` | `#CBD8B0` |

Season bends, never rebrands: the accent hue is pulled at most 10°
toward the season anchor and nudged ±6° per tenant (groups are
cousins, not clones; total bend capped at 14° so Lagos Pop amber
stays amber in winter), then contrast-repaired over its floor.

## WCAG / accessibility

`audit_theme(name, season, dark, tenant)` checks every pair:
ink-on-background/surface and muted-on-background at AA 4.5 with
AAA 7 reported, accent-ink-on-accent 4.5, accent/secondary/
tertiary and success/warning/danger at graphic 3:1 (status colours
always ship with a text label — never colour alone), plus a body
font readability floor (≥0.85, never a display alphabet).

Measured: **all three families, both variants, all 8 seasons pass,
ink and muted at AAA** (ink 14.3–18.3:1, muted 7.1–12.4:1 in the
neutral season). Preview cards carry a plain twin of the styled
sample and full alt text (tagline, description, motif, pattern,
fonts, contrast, status), so the pick can be made without seeing
colour at all. Tenant overrides are contrast-repaired against
*both* grounds text sits on (background and surface) — a Wave 33
test caught accent/ink overrides that repaired on one ground and
stranded on the other; fixed at the root in `_apply_overrides`,
which now also repairs accent/muted when the background is pinned.

## Rotation: per tenant, per season, per day

`theme_for_day(tenant, day, ...)` → `ThemeDecision` (theme, source,
season, identity, next change, human reasons, picked status).
`rotation_schedule(tenant, start, days)` → one slot per day.

- **Cadence**: `RotationPolicy(cadence_days=7)` default weekly;
  1 = daily, 30 = monthly. Every family in the order appears
  exactly once per cycle — rotation is a promise, not a lottery,
  and no family repeats across a cycle/season boundary (opening
  pair swaps; a rotation there would collapse tenant offsets).
- **Season**: derived from date + hemisphere + climate (tropical
  tenants get rainy/dry, not imported snow). Within a cycle,
  season-affinity families lead; the season bends the order and
  the palette, never breaks coverage.
- **Tenant**: a hash offset spreads groups across families on the
  same day (`tenant_offset=False` syncs deliberately). Verified:
  90 tenants on one day cover all three; 2 years × cadences
  1/7/30 × temperate/tropical have zero adjacent repeats and
  near-equal coverage.
- **Precedence**: explicit pin > live tenant override > rotation.
  Tenant override is plain data an integrator can store:
  `{"theme": "neon", "pinned_until": "2026-12-31", "dark": true,
  "slots": {"accent": "#...", "divider": "..."}}` — flat slot keys
  also accepted. Expired overrides fall back to rotation and say
  so in the decision reasons. A tenant pin outranks any future
  house pick for that tenant.

## Preview cards + the pick

`preview_theme(name, tenant, day)` → text card (styled head, plain
twin, labelled swatches with hex, fonts, motifs, seasons, WCAG
ratios, picked status), SVG card (900×560, labelled swatch chips,
pattern row, `role='img'` + `<title>`/`<desc>` alt, tenant
escaped), alt text, audit, identity dict.
`preview_all(...)` is the preview packet: three previews + 21-day
rotation + `pick: "rotate"`, `status: picked-rotate-all-three`
(Stephanie's recorded pick). `record_pick(choice)` shapes the
decision record (rotate-all-three with cadence, or a family pin)
as pure data for the integrator to persist.

## Still owed (never claim complete)

- Integrator wiring: registry/census/command surface, persisting
  tenant overrides + the rotate-all-three pick, routing `theme_for_day` into real senders
  and card/media departments. Untouched here per instructions.
- Live proof with Stephanie: preview cards in a real group, a
  rotation changeover, SVG on Telegram + WhatsApp.
- Motion/sticker/audio expressions of each family (pattern and
  motif specs exist; department fulfilment is integrator/media
  work), and per-family A/B attractiveness once live exposures
  exist (Wave 32 experiment machinery is ready for it).
