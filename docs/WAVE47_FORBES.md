# Wave 47 — Septorch Forbes Card (builder F)

The screenshot benchmark is a **generated image card**, not a text
list: ranked tycoons wearing PASS / ARCHITECT / GOV / PRES badges,
land counts, net worth in sparks and converted at a stated FX
rate, rank movement, and Slots / Dice / Sportsbook buttons under
the card. Wave 47 builds that department standalone —
`nomorals/arena/wave47_forbes.py` — without touching shared
registries (control / wa_routes / binding / commands / runtime
stay the integrator's) and without pushing.

## What shipped

- `nomorals/arena/wave47_forbes.py` — the Forbes card department.
- `tests/test_wave47_forbes.py` — 25 tests, fake transport/ledger
  legs only, no network.
- This doc. No shared-registry edits, no push (builder slice).

## The card

`build_forbes_packet(entries, tenant=…, theme=…, fx=…, edition=…,
world_name=…, previous=…, previous_fx=…, now=…)` returns the whole
surface: ranked public `rows`, the generated `svg` plus `image`
fingerprint (sha256, dimensions, data URI), `caption`, `totals`,
and the WhatsApp / Telegram / numbered legs.

- **Generated SVG leaderboard**, 1080 wide, height by rows:
  podium medallions, badge pills, movement arrows, share-of-wealth
  bars, land counts, FX line in header and footer, edition and
  UTC stamp. Deterministic — same edition + same clock = same
  bytes = same sha256.
- **Three identities, rotating**: Neon Empire / Royal Ledger /
  Lagos Pop (`neon` / `royal` / `lagos_pop`, aliases like
  `LagosPop` resolve), using the wave-33 theme families'
  palettes, motifs and patterns. No fourth house look.
- **Inputs are the shapes that already exist**: a bare entry list,
  markets `publish_lists` output (`{"forbes": [...]}`), or a world
  `kingmakers` payload. Duplicate identities (JID vs bare digits)
  merge into one tycoon — richest net worth, max land, union
  badges. Equal net worth shares a competition rank (1, 2, 2, 4).

## Badges — derived, exactly the benchmark four

In card order, each with an evidence detail:

- `PASS` — an active non-free pass tier (`pass_tier` / `pass`
  dict; expired passes earn nothing; detail shows the tier).
- `ARCHITECT` — explicit flag/title/badge, or ≥ 3 buildings
  standing (`ARCHITECT_BUILDINGS`).
- `GOV` — governor / minister / council / mayor / elder office.
- `PRES` — president. A president also carries `GOV`: the
  presidency is a government office and the card says so.

Unknown upstream badges are dropped, never rendered raw.

## Land, FX, movement

- **Land counts** from every arena spelling (`land_count`,
  `plots`, `land.plots`, district maps summed, property lists
  counted), max-merged so a partial feed never shrinks an estate.
  Rendered as `🏝 7 lands` on the card and caption.
- **FX**: net worth is integer sparks; conversion is
  Decimal-exact (cents, half-up) at a stated rate —
  `{"currency": "USD", "symbol": "$", "sparks_per_unit": 1500}`
  renders `1 USD = 1,500 sparks` and `≈ $1,666.67` per row.
  `rate` means sparks-per-unit; the inverse spelling must say
  `units_per_spark`. No rate supplied = the labelled default
  (1 USD = 1,000 sparks, `source: "default"` — never passed off
  as a market quote). Zero/negative/NaN/inf rates raise
  `ForbesError`, never silently default. `previous_fx` adds the
  sparks-strength movement line.
- **Movement**: rank delta (`▲2` / `▼1` / `—` / `NEW`) and
  net-worth delta + % against the previous edition, per-row
  `previous_rank` / `prev_net_worth`, or markets `movement`.
  No previous edition = `NEW`, never an invented arrow.

## Buttons — Slots / Dice / Sportsbook

One menu model, three renders: WhatsApp 3 quick-reply buttons
(exactly the WA cap), Telegram inline keyboard (64-byte callback
budget), numbered text (`1. 🎰 Slots …`). Bare numbers resolve
only when the caller says this menu is live — ordinary chat
numbers are never eaten. `handle_forbes_button` turns a tap into
a declared dispatch spec; this department moves no money:

| Button | Dispatch | Target |
|---|---|---|
| 🎰 Slots | `arena_casino slots` | existing slots floor |
| 🎲 Dice | `arena_dice` | **declared new intent** — no dice command exists yet; `catalog_entries()` declares it for the integrator rather than pretending |
| 🏟 Sportsbook | `arena_odds books` | existing odds books |

## Packets and fake legs

`deliver_forbes_packet(packet, surface=…, transport=…,
ledger=…)`: injected transport only. No transport = `pending`
labelled, a raising transport = `failed` + retryable, an optional
ledger claim makes redelivery exactly-once (`duplicate`). A send
is never faked. The image is labelled
`rasterization_required_for_live: true` — WA/TG photo routes want
raster, and the integrator rasterizes the SVG; claiming the SVG
itself is a live photo would be exposed by the first real tap.
Parity cells say the same: WA/TG `degraded` until probed,
numbered `works`.

## Privacy — display names only

Phone numbers, JIDs and member keys are used internally for
dedupe/movement matching and then dropped: they never reach the
SVG, caption, numbered text, rows or packets. A display name that
*is* a phone/JID — or merely contains one — is redacted
(`Ada +234 …` → `Ada`); a member with no safe name is
`Anonymous Tycoon`, never a digit-derived label. The renderer
re-scrubs hand-built rows, and names are XML-escaped. This is the
wave-29 sparks lesson (a phone number exposed in a quote) applied
at the card layer, and the tests assert the numbers appear
nowhere in the serialized packet.

## Integrator seam

`forbes_integrator_bundle()` — catalog (`arena_forbes` enriched,
`arena_dice` declared), control help, parity cells, button
actions. `audit_forbes()` self-reports against the benchmark,
including the honest gates.

## Owed / not claimed

- Live proof: rasterized card photo + Slots/Dice/Sportsbook taps
  on WhatsApp and Telegram with Stephanie.
- `arena_dice` routing (declared here; casino dice leg is the
  integrator's/other builder's).
- A real FX source: the rate is supplied or labelled default —
  wiring it to a market/treasury quote is integrator work.

## Verification

Isolated venv (`/tmp/w47forbes-venv`, pytest 9.2.0, nothing
installed into the tree):

```
python -m pytest tests/test_wave47_forbes.py -q -p no:cacheprovider
# 25 passed
```
