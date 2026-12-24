# Dice table — `arena_dice` leaf

The Rich List card declared `arena_dice` and its Dice button
opened the casino floor labelled `declared_new_intent`. That
owed item is now a real game; arena total 162 → **163**.
Fake legs only in tests; no commit/push from this slice.
Domain naming only.

## What shipped

- **`nomorals/arena/dice.py`** (new) — the declared intent,
  catalog/control/parity entries + `dice_integrator_bundle()`,
  exact prices from the 36 outcomes (high/low/seven/doubles/
  exact total 2-12; disclosed 3% house edge, payout multiple
  floored to cents, per-pick RTP printed in rules), argv
  parsing (unknown words named → usage), stake-button action
  model, and `DiceTable` composing the casino department.
- **Conserved exactly-once multi-tenant economy** — same
  house bankroll (max payout capped against it), same
  member-set daily caps/self-exclusion/stats, same canonical
  group ledger via the casino seam; stake/payout under derived
  op ids, per-tenant receipts replay on redelivery, failed
  credit legs queue as pending payouts. Member delta + house
  delta = 0 per settled roll (queue included when pending).
  Refusals happen before debit and never reveal the dice.
- **Fair RNG audit** — casino commit-reveal epoch law: seed
  hash publishable before play (`/arena dice audit`), monotone
  nonce, dice = blocks 0/1 of the HMAC roll, seed reveal after
  the day (`/arena dice reveal <epoch>`), `verify_dice`
  recomputes any roll; revealed-epoch play refused. Secret
  win window adds its disclosed +10% payout bonus.
- **Buttons that land** — rich-list Dice (card actions,
  rich-list specs, delivered-button resolution) now routes to
  `arena_dice`, not the casino floor; casino floor menu +
  `/arena casino dice` land on the same leaf. Dice replies
  carry stake buttons (High/Low/Seven/Doubles) + rules/audit/
  floor/Rich List as WA buttons/list + TG keyboard + numbered
  text, tenant+member-bound session. Stake taps are
  session-bound money taps: after expiry the button id lands
  on the dice leaf with fresh buttons and moves no money.
- **Registries, pinned everywhere** — departments
  (`DICE_INTENTS`, `dice_catalog_entries`, `all_catalog_entries`
  163, dice menu, quest casino feeding on rolls only,
  `_cmd_dice` leaf), binding (`DICE_KINDS`, `/arena dice` +
  `dice_table`, hub dispatch, menu kinds), control
  (`ARENA_DICE_COMMANDS`, public/non-stackable/menu, arity,
  details, list group + oneliner, `dice_*` callback authority),
  parity (`ARENA_DICE_KINDS`, `arena_dice` tag, WA group
  degraded until live tap, required cells), WA routes
  (`ARENA_WA_DICE_COMMANDS`, menu render, route cells),
  runtime literal dispatch set, arena exports. Bare `dice`
  resolves only in the `/arena` namespace.
- Totals pins moved 162 → 163 in wave-30/33/49/51 wiring
  tests; wave-47 rich-list `declared_new_intent` assertions
  updated to `existing`.

## Proof

- `tests/test_arena_dice.py` — 17 tests: catalog pinned across
  departments/binding/control/parity/WA/runtime, public scope
  + callback authority, parity matrix missing=0, rich-list
  Dice lands on the leaf, exact prices by enumeration, parse
  unknowns, conservation across 30 rolls, exactly-once +
  multi-tenant, failed credit leg → pending → paid once,
  refusals before debit, shared limits/exclusion,
  commit-reveal verification, hub home/numbered stake pick
  with economy+house deltas, card Dice tap, duplicate message
  stand-down, expired stake tap moves no money, usage/rules/
  audit in words.
- Adjacent: wave-51 card wiring, wave-30/33/49 wiring,
  wave-51 tournament wiring, public menu re-run green;
  wave-47 rich-list button/catalog functions green (pytest
  absent in this env; run with a stub for the three touched
  functions — full file needs the suite runner).

## Owed (named, not claimed)

- **Live proof with Stephanie**: dice button taps + a real
  roll on WhatsApp/Telegram in a real group. Parity marks
  WA/TG dice cells degraded until probed.
- Full-suite green remains owed at suite scale.
