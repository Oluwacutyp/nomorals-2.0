# Wave 51 — Card Atelier wiring (builder B)

Wave 50 built the Card Atelier and named the seam: wire its
packets into land/rich-list delivery, declare
`arena_land_card` / `arena_rich_list_card` /
`arena_tournament_card` in control/catalog/parity, replace the
`needs_rasterize` flags honestly. This slice does that, on the
shared tree beside the Championship wiring (arena total
151 → 159 tournament → **162** with cards). Fake legs only;
no commit/push from here; tournament core and suite-queue
files untouched by this slice. Domain naming only.

## What shipped

- **`nomorals/arena/card_delivery.py`** (new) — the arena-owned
  seam: the three declared intents (read-only, public-first,
  menu-opening), catalog/control/parity entries +
  `card_integrator_bundle()` pinned against the atelier bundle,
  argv parsing (theme pin anywhere, district/count for land,
  unknown words named → usage), the tournament adapter
  (public cup → atelier bracket; round names from the public
  match labels, champion resolved from public entrants,
  registration cup → `None`, a bracket is never invented),
  menu actions per card, and fake-leg delivery
  (pending/failed/deduped labelled, nothing faked sent).
- **Land packet wiring** (`land_card.land_card_quote`) — the
  WA/TG photo leg is now the atelier packet: plot map,
  scarcity, list-vs-you, duty + ownership notes, this card's
  own button ids. Caption stays the land card's own, so the
  duty/bank-split disclosure law rides the photo unchanged.
  `needs_rasterize` is gone from header and image; status is
  `png_ready` with real PNG bytes when Pillow is present,
  `raster_unavailable: …` SVG+text when it is not.
  `audit_land_card` checks the honest-raster law.
- **Rich-list packet wiring**
  (`rich_list.build_rich_list_packet`) — photo leg is the
  atelier podium/badges/wealth-bar card from the same ranked
  public rows (movement = rank delta, NEW never an invented
  arrow), Slots/Dice/Sportsbook button ids preserved.
  `rasterization_required_for_live` is gone; empty board is
  `no_entries_no_card` with the SVG/text surface, labelled.
- **Tournament card** — rendered from the one persisted
  `TournamentHall` public cup (shared with Championship
  wiring; card view persists the season clock). Registration
  phase answers in words + entered names + buttons, no card.
  Seeded bracket renders rounds/winners/champion/prize pool;
  undecided matches say "to play".
- **Registries, pinned everywhere** — departments
  (`CARD_INTENTS`, `card_catalog_entries`,
  `all_catalog_entries` 162, dynamic card menus, quest explore
  feeding, `_run_action` card leaves), binding (`CARD_KINDS`,
  `/arena land_card|rich_list_card|tournament_card` + aliases,
  hub dispatch, menu kinds), control (`ARENA_CARD_COMMANDS`,
  public/non-stackable/menu, arity, details, list groups +
  oneliners, quote-scoped `lc_*` callback authority), parity
  (`ARENA_CARD_KINDS`, `arena_card`+visual tags, WA/TG photo
  cells degraded until live proof, required cells), WA routes
  (`ARENA_WA_CARD_COMMANDS`, menu render, route cells),
  runtime literal dispatch set, arena exports. Bare
  `land`/`rich_list`/`tournament` verbs are never stolen.
- **Buttons that land** — land buy tap is the confirmation the
  caption disclosed and routes to the existing buyland leaf
  with the quoted district+count (sold-out/unaffordable cards
  carry no buy button); rich Slots→casino slots,
  Sportsbook→odds books, Dice→casino floor labelled
  `declared_new_intent` (no dice leaf yet, never a dead tap);
  tournament Enter/Bracket/Refresh on live leaves. Delivered-
  card button ids resolve after session expiry except the
  quote-scoped land buy (session-bound money tap).
- Atelier bundle now declares the three commands `wired: True`.
- Totals pins moved 159 → 162 in wave-30/33/49 wiring tests;
  wave-47 land/rich flag assertions updated to the honest
  raster law.

## Proof

- `tests/test_wave51_card_wiring.py` — 12 tests: catalog pinned
  across departments/binding/control/parity/WA/runtime/atelier
  bundle, public scope + callback authority, parity matrix
  missing=0 with degraded photo cells, land/rich packet PNG +
  flag absence + fake-leg dedupe, tournament adapter +
  pending/sent/deduped/failed legs, dispatch of all three
  primaries (menu, pending delivery, verb namespace), unknown
  district/usage in words, rich empty→published + numbered
  Slots pick, tournament registration→seeded card + Enter tap
  + TG keyboard budget, duplicate message-id stand-down.
- Adjacent: wave-47 land/rich, wave-50 design, wave-30/33/49
  wiring re-run (one wave-47 land assertion updated for the
  atelier image sha, then green — see integrator report).

## Owed (named, not claimed)

- **Live proof with Stephanie**: card photo send + button taps
  on WhatsApp/Telegram in a real group. The packet rides the
  result and delivery legs are `pending` labelled at the hub;
  the surface send lane must carry the PNG photo leg (today
  the reply lane carries caption + buttons + numbered text).
  Parity marks WA/TG photo cells degraded until probed.
- **Card-duty settlement**: land buy tap routes to the
  existing buyland leaf (its duty law); charging the card's
  personalized duty via `settlement_legs` remains the
  integrator seam named in wave 47.
- **Dice leaf**: rich-list Dice button opens the casino floor;
  a real dice game behind `arena_dice` is still declared-only.
- **Pillow in deployment** for `png_ready`; without it packets
  degrade honestly to SVG + text.
- Full-suite green remains owed at suite scale.
