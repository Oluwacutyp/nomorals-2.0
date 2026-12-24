# Wave 38 — Arena living world beyond the season + design audit

Base `7356fa76`. Wave 37 generated the arc and the group; wave
38 generates the world they happen in and audits its own design
(`nomorals/arena/festival.py`).

## Command surface: 53 → 57 primaries, everywhere

`arena_festival`, `arena_chronicle`, `arena_world_map`,
`arena_design_audit` dispatched by `arena.commands.dispatch`
(57/57 handler proof at import), registered in control
`ARENA_COMMANDS` (+ arity, details, oneliners, list group,
public), WA routes `ARENA_WA_COMMANDS`, parity `ARENA_KINDS`
(derived), arena `binding.ARENA_KINDS` (assert 57), partner
runtime literal dispatch set. Census 935 → 939 commands,
488 → 492 public. Count pins updated in wave-27/28/37 tests.

## Generation

- **Festival month** (`generate_festival_month`): whole month
  from (tenant, year, month) — opener, finale, rest day every
  week (still celebrates), comeback door every week, boss in
  the final week, no adjacent repeat beats, rotation theme per
  day, generated event per day, per-day + month-pool reward
  caps, plain twin/alt/buttons.
- **World chronicle** (`world_chronicle`): dated generated
  history (foundings, upsets, comebacks, legends, discoveries,
  alliances) seeded by tenant — same history on every surface,
  legends are roles never real members, nobody shamed.
- **World map** (`generate_world_map`): districts + routes as
  a graph with spanning-tree connectivity and the BFS proof in
  the packet (hops from home per district); a map you cannot
  walk is decoration, this one proves reachability.
- **Design audit** (`design_audit`): the design department
  judging today's packet — wave-37 attractiveness laws plus
  month laws (rest/comeback present, caps, no adjacent repeat),
  chronicle law (roles not people), map law (connected),
  novelty. Score is arithmetic over named checks; a stale
  fingerprint fails by name.

## Tests

`tests/test_wave38_fun.py` — 5 tests: month shape/caps/
determinism/tenant difference, chronicle law, map connectivity
proof, audit scoring + novelty failure, 57-intent dispatch incl.
bad-month refusal and tenant isolation. Wave-27/28/36/37 arena
suites re-run alongside.

## Owed

Live proof with Stephanie in a real group (buttons on WA/TG,
numbered fallback), ledger payout of reward specs, festival/
chronicle persistence across restarts (generated deterministically
today, named).
