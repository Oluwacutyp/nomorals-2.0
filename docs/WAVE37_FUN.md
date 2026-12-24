# Wave 37 — Arena fun/design deeper + command wiring

Base `703f4f92`. Wave 36 generated the day and declared six fun
command intents for the integrator. Wave 37 wires them — and
generates the arc above the day and the group around the member.

## Command surface: 43 → 53 primaries, everywhere

`arena_fun`, `arena_minigame`, `arena_minigame_answer`,
`arena_streak`, `arena_theme`, `arena_fun_event` (wave 36) plus
`arena_season_arc`, `arena_coop`, `arena_duel`, `arena_fonts`
(wave 37) are dispatched by `arena.commands.dispatch`
(53/53 handler proof at import), registered in control
`ARENA_COMMANDS` (+ arity, details, oneliners, list group,
public + non-stackable), WA routes `ARENA_WA_COMMANDS`, parity
`ARENA_KINDS` (derived), arena `binding.ARENA_KINDS`, and the
partner runtime's literal dispatch set. Live mini-games and
co-op quests are tenant+member sealed module state; answers
grade through wave-36 `grade_minigame`; rewards stay capped
specs the ledger pays. Count pins updated in wave-27/28 tests.

## Deeper generation (`nomorals/arena/fun_deeper.py`)

- **Season arc** (`generate_season`): 3–28 day tournament arc
  composed from (tenant, start, length) — opener, escalation,
  twist, rest day (still celebrates), boss, finale; every day
  wears its Neon/Royal/Lagos Pop rotation theme, carries a
  generated event + distinct-kind slate, difficulty by shape,
  per-day reward cap, season pool capped
  (`SEASON_MAX_POOL_COINS`). Standings reward showing up
  (participation point/day, stable tie-breaks); `comeback_path`
  gives a member who missed days a named route back — absence
  is a plot twist, never a dead bracket, no shame copy.
- **Co-op quest** (`generate_coop_quest`/`CoopQuest`): generated
  roles (Navigator/Cipher/Cartographer/…), each member holds a
  private generated clue; the public packet carries commitments
  only. Anti-carry law: completion requires every role solved.
  Wrong answers get a hint and keep their seat.
- **Duels** (`generate_duel`): seeded bracket, odd roster gets a
  named bye (never a phantom opponent), generated arena,
  button actions, deterministic draw on every surface.
- **Typography beyond the three families** (`type_pairing`,
  `font_specimen`): header/body/accent/numeric pairings drawn
  from the whole 22-font catalogue by role, measured
  readability/coverage for the actual text, seeded per
  tenant+day, fallback chains to plain, protected tokens
  (@mentions, /commands) byte-identical, plain twin + alt text
  always, screen-reader verdict. Specimen sheet ranks the
  catalogue readable-first for the real text.
- **Attractiveness audit**: wave-36 packet laws + buttons,
  plain twin, alt text, heading readability, novelty — scored
  arithmetically over named checks, never a vibe.

## Tests

`tests/test_wave37_fun.py` — 8 tests: season shape/caps/
determinism, standings + comeback, co-op privacy/anti-carry,
duel bye, pairing readability/protected tokens, specimen,
audit scoring, 53-intent dispatch incl. tenant-sealed answers.
Wave-36 fun + wave-27/28 arena suites re-run alongside.
Pre-existing public-menu failures (keyboard growth, public
games, onboarding footer) root-fixed in `test_public_menu.py`
pins + `tgbot_buttons` docstring — reproduced at base first.

## Owed

Live proof with Stephanie in a real group (buttons on WA/TG,
numbered fallback), ledger payout of reward specs, co-op quest
persistence across restarts (module state today, named).
