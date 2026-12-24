# Wave 47 — Septorch land card (builder E)

Screenshot benchmark, built as a department:
`nomorals/arena/wave47_land_card.py` + `tests/test_wave47_land.py`.
No shared registry edited, nothing pushed, no money moved, no state
written. The card is the surface; land.py stays the land office.

## What the screenshot had, and where it lives now

| Screenshot element | Here |
|---|---|
| Image header card | `district_header_svg` — deterministic generated SVG (1200×630) per tenant/district/tier/season/theme |
| Unicode font headline | Caption headline in the theme family's header font (designux typography), plain twin always riding |
| Personalized price `You:` | `stamp_duty_quote` — anti-monopoly duty escalating by holdings share, `List:` vs `You:` with the delta named |
| Scarcity `Left x/y`, sold out | `scarcity` — label + unicode bar + band, sold-out stamp in SVG, buy button swapped for alternatives |
| Auto bank fallback | `payment_split` — wallet shortfall covered from bank, split printed everywhere, never silent |
| Buttons | One arena menu model → WhatsApp buttons, Telegram inline keyboard, numbered text, action map back to the quote |

## Generated district imagery

Seeded by (tenant, district, season, theme, tier): skyline height
by tier (prime towers → frontier low-rise), lit windows, the theme
family's pattern (Neon Empire circuit-grid, Royal Ledger
damask-diamond, Lagos Pop ankara-geometry — palettes/fonts from
`designux.identity`, Stephanie's rotating three), a season overlay
(blossom/sun/leaves/snow/rain/harmattan haze/festival
bunting/stars), and a foreground **plot map**: one cell per plot,
sold filled, available outlined (aggregated past 60 cells, and
never painted sold-out while a plot remains). Badge pill and
scarcity bar render live `Left x/y`; sold out gets the rotated
stamp. Same inputs → byte-identical SVG; the sha256 is the cache
key. District names are XML-escaped; alt text carries the whole
card in words. SVG text stays plain (rasterizers mangle unicode
display fonts) — the styled headline lives in the caption.

Packets say `needs_rasterize: true` with a PNG hint: WA/TG photo
routes do not take SVG, and the packet does not pretend otherwise.

## Personalized price: anti-monopoly stamp duty

Plot prices are land.py's. The personal part is duty
(`StampDutyPolicy`, tenant-owned numbers):

- Base rate = the tenant's land stamp duty (2% default). A
  newcomer pays exactly list; the **first plot is always base
  rate**, however small the district (free allowance is at least
  one plot, else 10% share).
- Past the allowance, duty rises quadratically with the buyer's
  share **after** the plot, to an 85% cap at 100% share. Bands:
  newcomer → resident → landlord → baron → magnate → monopolist.
- City-wide holdings count at half weight, so owning half the
  city cannot dodge the escalator in a fresh district.
- Bulk buys price each plot sequentially at its own after-share:
  crossing into baron territory costs more on the later plots
  only. Duty floors per plot, land.py's convention.

The caption always shows both prices and the reason:

```
⚡ 𝙑𝙄𝘾𝙏𝙊𝙍𝙄𝘼 𝙄𝙎𝙇𝘼𝙉𝘿
Victoria Island · prime · Neon Empire · festival
≋≋ ⚡ ≋≋
Left 3/12 ▓▓░░░░░░░░ (25% left, low)
List: ✦10,200 (plot ✦10,000 + 2.0% stamp duty)
You: ✦11,227  (+✦1,027 anti-monopoly duty)
  stamp duty 12.3% = ✦1,227 · you hold 4/12 here (baron)
Pay: ✦3,000 wallet + ✦8,227 bank (auto bank fallback — wallet short ✦8,227)
• Anti-monopoly stamp duty: you hold 4/12 in Victoria Island …
• Auto bank fallback: wallet covers ✦3,000, the remaining ✦8,227
  comes from your bank. Shown here, confirmed by you — never silent.
```

Money and counts are never styled (protected tokens); a full
plain-text twin rides every card for screen readers and search.

## Auto bank fallback — automatic, never silent

Wallet first; shortfall from bank automatically when allowed,
honouring a bank-reserve floor. The split appears in the caption
pay line, a disclosure bullet, the buy button's label/hint
(`✅ Buy wallet+bank`), the structured `payment` block, and the
settlement-leg plan (`bank_withdraw` is its own leg, op id
`<quote_id>:bank`). Any bank leg sets `requires_confirmation`.
Fallback off but bank could cover → status
`wallet_short_bank_available`, withdraw button, no buy button.
Wallet + bank short → exact shortfall printed, no buy button.
Optional `clean_balance` enforces land.py's clean-money rule
(clean wallet + bank leg, banked money being clean).

Statuses: `ok`, `quoted_all_left` (asked for more than is left —
quoted what is left, disclosed, button says "Buy all 3 left"),
`sold_out`, `insufficient_funds`, `wallet_short_bank_available`,
`clean_money_short`. Sold out offers listed plots / blackmarket /
districts instead of buy.

## Packets, buttons, fake legs

`land_card_quote(...)` is the standalone engine (plain inputs);
`quote_from_land_office(office, tenant, member, district, count)`
feeds it live land.py prices **read-only** (`districts` /
`quote_buy` / `myplots` / `bank_balance` / `config` — verified
byte-identical state and balances in tests), defaulting theme to
the tenant's rotation for the tenant-local day and season to that
day. Unknown district/bad member return the office refusal shape
with no card; sold out still returns a full card.

Every card carries `packets.{whatsapp,telegram,numbered}`,
`buttons` (≤3, WA budget; TG callbacks ≤64 bytes), `action_map`
(short `lc_<verb>_<token>` ids → intent + quote id),
`parse_land_card_reply` (tap / bare number / label; ordinary chat
returns `None`, never eaten), `settlement_legs` (the money-leg
plan, executed by nobody here), `audit_land_card` (self-check of
the screenshot laws), and `FakeLandCardTransport` +
`deliver_land_card` recording delivery legs with
(surface, member, quote_id) dedupe — a re-priced quote is a new
leg, a replay is not.

## Integrator seam (not done here, by design)

1. **Charge the card's duty.** land.py `buy_plot` still charges
   flat `stamp_duty_pct`; confirming a card must charge
   `pricing.you_total` (plot price + personalized duty to
   treasury) or the charged price will not match the `You:` price
   shown. Add a duty/total override to the buy path keyed by
   `quote_id`, re-quote at confirm time, and refuse/re-card if
   scarcity or holdings moved since the quote.
2. **Bank leg first.** On confirm with `bank_leg > 0`, run
   `economy.bank_withdraw(..., op_id="<quote_id>:bank")` before
   the buy debit, under the same exactly-once discipline; a
   failed withdraw aborts the buy, never partially charges.
3. **Route + bind.** Serve the card from the districts/buyland
   surfaces; bind buttons through the shared menu machinery
   (`bind_menu`) so taps are tenant/member/expiry-scoped — this
   module's action map is the intent payload, not the binding.
4. **Rasterize** the SVG header to PNG for WA/TG photo sends
   (cache by sha256); numbered text needs no image and always
   rides as fallback.
5. **Preferences/policy storage:** per-member
   `allow_bank_fallback` + `bank_reserve`, per-tenant
   `StampDutyPolicy` overrides beside land config.

## Proof

- `python -m pytest tests/test_wave47_land.py -q` (isolated venv
  `~/workspace/nomorals-sandbox/venv`) → **36 passed**: duty
  newcomer/first-plot/monotonic-to-cap/sequential-bulk/
  city-wide-half-weight/flooring/policy validation; scarcity
  bands/bar/sold-out; payment wallet-only/fallback-split/
  bank-only/reserve/fallback-off/insufficient/clean-money; SVG
  determinism + input sensitivity, XML validity, plot-map cells,
  sold-out stamp, aggregation, name escaping, all 3 themes ×
  8 seasons; caption unicode header + `You:`/`List:` + plain
  twin per theme; packet shapes and button budgets; reply
  parsing (tap/number/label/ordinary chat); sold-out and
  unaffordable cards offer no buy; quoted-all-left disclosure;
  settlement legs sum to the `You:` total; fake-transport dedupe;
  land-office integration priced by land.py with state/balances
  byte-identical after quoting, holdings escalation, real-balance
  bank fallback, sold-out/quoted-all-left, unknown-district
  refusal, rotation/season defaults, tenant isolation.
- Regression: `tests/test_wave29_land.py` +
  `tests/test_wave33_themes.py` + `tests/test_wave32_designux.py`
  → **67 passed**.
- Not proven: live WA/TG photo+button taps, SVG rasterization on
  a real transport, and charging the personalized duty end-to-end
  (integrator seam above). No visual render was available in this
  environment; SVG correctness is XML/geometry-tested, not
  eyeballed.
