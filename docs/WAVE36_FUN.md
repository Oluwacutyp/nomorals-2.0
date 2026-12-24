# Wave 36 — Arena Fun / Design Deeper

Builder C. New `nomorals/arena/fun.py`: the integration layer
between the living world and the design/UX department — generated
mini-games and fun events, streak celebrations, and the seasonal
**Neon Empire / Royal Ledger / Lagos Pop** rotation worn by arena
menus and cards, with typography that always ships a plain twin.
Tests: `tests/test_wave36_fun.py` (28 tests). **No push, no census,
no registry/command wiring from this builder** — declared intents
are exported for the integrator. Nothing here sends, persists, or
moves money: rewards are capped specs, media are hooks.

It composes, rather than duplicates: designux `delight`
(easter eggs, `FunState`, surprise budget, seasonal events),
`identity.theme_for_day` (pin > tenant override > rotation),
`typography` (styled headings, protected tokens), `cards`
(text/HTML/SVG + hooks), `motion`/`icons`, and arena `menus`
(one declared model → WA buttons/list + TG inline + numbered
fallback).

## Generated mini-games

Eight mechanics, each composed combinatorially from
(tenant, member, day, slot, theme, season) — parameters, title,
venue, host and twist are seeded draws, so the same inputs
reproduce the same game on every surface while different
tenants/days get different worlds:

`sequence` (arith/geom/squares/alternating) · `quick_math` ·
`scramble` · `odd_one_out` · `memory_flash` · `treasure_map`
(two clues that jointly pin one cell among the choices — verified
in the generator) · `higher_lower` (honest odds in the hint,
smaller reward: chance pays less than skill) · `emoji_rebus`
(two-word phrases composed from emoji tables).

- Difficulty 1–5 scales with streak/level (or explicit override,
  clamped); time limit and reward scale with it; reward coins are
  hard-capped (`MAX_REWARD_COINS = 250`) whatever the seed says.
- Novelty is enforced: `avoid_fingerprints` / `avoid_kinds`
  regenerate with a bumped salt; an explicitly requested kind is
  never silently swapped. `daily_minigames` deals a slate of
  distinct kinds/fingerprints; `ArenaFunEngine` remembers a
  bounded novelty window per (tenant, member).
- The public dict never contains the answer — only an
  `answer_commitment` hash. `to_dict`/`from_dict` is the private
  persistence form for the integrator's store.
- Grading accepts choice number, letter, choice text, free text,
  styled-typography answers (inverted via `plain`), emoji answers,
  and numeric equivalence (`42` = `42.0`). Speed earns a bounded
  bonus; a slow correct answer still counts at half style points
  with the **full** reward. Wrong answers reveal the answer and
  the hint — after grading, never before.

Measured generation diversity (`generation_diversity`, tenant
`group-a`, 30 days): 7 distinct kinds, 29 distinct titles, 29
distinct prompts, 29 distinct event names, all three themes seen.
A preset system scores ~1; this is generated.

## Generated fun events

`generate_fun_event` composes delight's `seasonal_event` +
`daily_surprise` with a generated name/venue/host/twist, a
3-activity mini-game slate, a window, and a capped reward pool
(per-member cap = `MAX_REWARD_COINS`). Example (2026-12-23):

> 🏮 The Ceremonial Crown Hour at the Velvet Hall, hosted by
> Master Quill. Frost Lantern Night: small lights, big dark, we
> win. Today also brings a sticker drop. Play: Word Scramble,
> Quick Ledger, Treasure Map. And a mysterious sponsor doubles
> the applause (not the payout).

## Streak celebrations

Milestones 3/7/14/30/60/100/200/365 (superset of the engine's
paid 3/7/14/30/100 — joy is not gated on payout) with tiers
spark → flame → blaze → inferno → comet → legend → mythic →
eternal. `streak_celebration` returns `None` on ordinary days
unless `daily=True` asks for the small acknowledgement.
Precedence: milestone > freeze-save > comeback > daily.

- **No shame copy exists**: a reset after a long streak is a
  comeback ("Welcome back — the streak restarts, the legend
  doesn't"), a freeze is a save. Absence is never punished.
- Copy is seeded by (tenant, member, streak, day): identical on
  every surface. Progress to the next milestone and a unicode
  streak bar always ship with a plain-text twin.
- `celebration_card` renders the themed card packet plus confetti
  spec (pieces scale by tier, colours from the identity palette,
  kaomoji, audio cue). Reduced motion → zero pieces, static,
  silent-visual equivalent.

## Seasonal theme rotation in menus and cards

`themed_menu(menu_id, tenant, day=…)` resolves the day's family
via `theme_for_day` (pin > tenant override > seasonal rotation of
all three; hemisphere/climate aware, so tropical tenants get
rainy/dry seasons) and decorates **header/divider/body chrome
only**:

```
♛ 𝐓𝐡𝐞 𝐀𝐫𝐞𝐧𝐚
(The Arena) · ♛ Royal Ledger · winter
❖ ───── ❖
1. ✅ Daily check-in
2. 👛 Wallet & bank
...
Reply with a number, or tap a button.
```

Action ids, button labels, Telegram callbacks and numbered
replies are byte-identical to the unthemed menu (asserted in
tests), so WA/TG/numbered parity survives the decoration. The
packet carries the full decision (why this look today, next
change), alt text, and the WCAG `audit_theme` result.

`themed_card` / `minigame_card` / `celebration_card` /
`event_card` do the same for rich cards: text + HTML + SVG,
media/sticker/audio hooks with mandatory alt text, sticker-pack
spec, motion preset, contrast and text audits. Mini-game choice
buttons carry `arena_minigame_answer <id> <n>` actions.

Typography: `styled_heading` styles in the identity's header
font, but measures readability for the actual text and falls back
(sans_bold → serif_bold → plain) below the floor — delight never
outranks legibility. Protected tokens (`/arena_fun`, `@ada`,
URLs) are never styled; the plain twin always rides along.

## Delight integration

`ArenaFunEngine` wraps `DelightEngine`: easter eggs keep their
cooldowns/rarity/surprise budget, and critical kinds
(error/moderation/payment/security/refusal) get **no** delight,
ever. `checkin()` accepts the arena engine's authoritative
streak (money/streak law stays there) or touches the delight
`FunState` streak; either way celebration, game and theme in the
packet agree. `daily_delight_packet` is the whole day in one
pure-data packet: theme decision + 21-day rotation, seasonal
event, daily surprise, fun event + card, 3-game slate, streak
progress/bar, themed home menu, declared commands.

Declared for the integrator (`FUN_COMMAND_INTENTS`, menus.py
shape): `arena_fun`, `arena_minigame`, `arena_minigame_answer`,
`arena_streak`, `arena_theme`, `arena_fun_event`.

## Evaluation

`audit_fun_packet` checks any menu/card/game packet against the
fun laws: WCAG audit ok, alt text present, plain twin present,
no answer leaked into a public game dict, reward within cap.
`generation_diversity` measures generated-ness over a window.

## Verification

28 new tests green; Wave 32 designux (22) and Wave 33 themes
(16) still green. (This VM has no pytest installed; suites were
run under a minimal harness executing the same test functions —
the integrator's canonical pytest run remains the gate.)
Own files only: `nomorals/arena/fun.py`,
`tests/test_wave36_fun.py`, this doc. No `__init__` exports, no
command/catalog wiring, no push, no census — integrator's.
