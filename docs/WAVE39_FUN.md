# Wave 39 — Arena living day, claim ledger, journey, poster

Base `07daf479`. Wave 38 generated the world and named what was
owed: *ledger payout of reward specs, persistence across
restarts*. `nomorals/arena/today.py` composes the world into a
day a member opens and makes its reward claimable exactly once.

## Command surface: 57 → 61 primaries, everywhere

`arena_today`, `arena_claim`, `arena_journey`, `arena_poster`
dispatched by `arena.commands.dispatch` (61/61 handler proof at
import), registered in control `ARENA_COMMANDS` (+ arity,
details, oneliners, list group, public), WA routes
`ARENA_WA_COMMANDS`, arena `binding.ARENA_KINDS` (assert 61),
partner runtime literal dispatch set. Census 939 → 943
commands, 492 → 496 public. Count pins updated in
wave-27/28/37/38 tests.

## Generation + ledger

- **Living day** (`living_day_packet`): festival beat, generated
  event, chronicle entry of the day, district spotlight, theme,
  design score, capped claim spec — deterministic per
  (tenant, day), same packet on every surface, comeback door
  celebrated never lectured, plain twin/alt/buttons.
- **Claim ledger** (`ClaimLedger`): exactly-once per
  (tenant, member, day), redelivery replays the original claim,
  month pool cap enforced, atomic JSON persistence under the
  arena `data_dir` (`claim_ledger.json`, tmp+replace+fsync),
  corrupt state refuses by name instead of resetting to amnesia
  and double-paying. A claim is a payout *spec* for the arena
  economy ledger; `moves_money_here=False` in every packet.
- **Journey** (`generate_journey`): home → generated stops →
  home over the world map, every leg Dijkstra-shortest by travel
  minutes with the path proof in the packet, a generated beat
  per stop.
- **Poster** (`poster_packet`): type pairing + theme palette
  with computed WCAG contrast ratios per pair (AA pass/fail
  arithmetic), layout spec, design audit verdict riding along —
  a poster that fails contrast says so.

## Tests

`tests/test_wave39_fun.py` — 6 tests: determinism/tenant
separation, claim exactly-once + restart replay + corrupt
refusal, journey proof, contrast arithmetic (21.0 black/white),
61-intent dispatch incl. bad-stops refusal and claim
persistence under a fake arena data dir.

## Owed

Live proof with Stephanie in a real group (probe:
`arena-living-day` — today renders, claim pays once across
redelivery, journey/poster answer), economy-ledger payout of
claim specs, festival/chronicle snapshot persistence beyond
deterministic regeneration + claim ledger.
