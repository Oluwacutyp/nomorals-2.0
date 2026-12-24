# Wave 49 naming: Devon domain names, benchmark credit in docs only

Stephanie (wave 49): the "septorch batch" naming was crazy —
benchmark-named modules/functions get Devon domain names, and
benchmarks are credited in docs only, never in code identifiers or
user-facing strings.

## Credit (docs only)

Devon's living-world departments were benchmarked against, and
built to surpass, these existing systems as shown to us by
Stephanie: **Septorch** (Season 3 living-world economy/governance),
**Lagos Life** (WhatsApp/Telegram life-sim bots), **Silent Tech**
(rich-message/creative-card tricks), and the **SangMata** class of
identity-history bots (with Rose/Combot as the moderation-bot
benchmark class). Historical wave docs keep those names as the
record of what was benchmarked when; code and user-facing strings
no longer carry them.

## Mapping

| Before | After (canonical) |
|---|---|
| `nomorals/arena/wave48_septorch.py` | `nomorals/arena/empire.py` (Devon Arena Empire) |
| `SeptorchWorld` / `SeptorchError` | `EmpireWorld` / `EmpireError` |
| `septorch_*` functions/methods, `_septorch*` | `empire_*`, `_empire*` |
| `SEPTORCH_*` / `ARENA_SEPTORCH_*` / `ARENA_WA_SEPTORCH_*` | `EMPIRE_*` / `ARENA_EMPIRE_*` / `ARENA_WA_EMPIRE_*` |
| `arena_septorch*` commands (19) | `arena_empire*` |
| `/arena septorch*` verbs | `/arena empire*` |
| `septorch_home`/`septorch_checkout`/`septorch_pass` menus, `septorch:` payloads | `empire_home`/`empire_checkout`/`empire_pass`, `empire:` |
| `w48_*` menu/action ids | `empire_*` |
| `septorch.json` state file | `empire.json` |
| preset `septorch_wat`, places preset `septorch_six`, "Club Septorch" | `empire_wat`, `empire_six`, "Club Empire" |
| `nomorals/arena/lagos_life.py` | `nomorals/arena/life_sim.py` |
| `LagosLife`, `LAGOS_LIFE_INTENTS`, `lagos_canonical_account` | `LifeSim`, `LIFE_SIM_INTENTS`, `life_canonical_account` |
| config key `lagos_life`, snapshot `lagos_life.json` | `life_sim`, `life_sim.json` |
| `lagos_life_strategy`, strategy `lagos_life`/`lagoslife` | `life_sim_strategy`, strategy `life_sim`/`lifesim` |
| `nomorals/webgames/lagos.py` | `nomorals/webgames/life_sim.py` |
| archetypes `Septorch`/`LagosLife`/`SilentTech` | `Empire`/`LifeSim`/`RichCards` |
| criteria `below_septorch_lagos_silenttech_archetypes` | `below_empire_life_richcards_archetypes` |
| SangMata (comments only; no identifiers existed) | identity-ledger wording |
| `silent_members` etc. | unchanged — generic domain language, not a benchmark name |
| Lagos place/preset/theme names (`Lagos Pop`, `lagos_now`, Africa/Lagos…) | unchanged — Lagos is a place, not the benchmark |

## Compatibility (hidden aliases, never catalogued)

Old spellings resolve to the same leaf so stored state, delivered
buttons, and muscle memory keep working; none of them appear in
catalogs, help, menus, or BotFather lists:

- Commands: `arena_septorch*` → `arena_empire*`
  (`control.LEGACY_COMMAND_ALIASES`, resolved in `parse_control`
  and `command_scope`; `binding.LEGACY_EMPIRE_KINDS`;
  `departments._BY_TOKEN` also maps `septorch*` verbs and
  `lagoslife`).
- Buttons/sessions: `w48_*` action ids, `septorch:` payloads, and
  session actions naming `arena_septorch*` resolve in the hub;
  `EmpireWorld.dispatch` strips legacy prefixes.
- State: hub reads `septorch.json` if `empire.json` is absent and
  persists to `empire.json`; life snapshot reads `lagos_life.json`
  and saves `life_sim.json`.
- Config: `septorch_wat` preset and `lagos_life` policy key
  normalize to `empire_wat` / `life_sim` in `validate_patch` and
  `resolve_config`; `empire_six` places preset likewise.
- Imports/names: legacy module aliases
  (`nomorals.arena.wave48_septorch`, `nomorals.arena.lagos_life`,
  `nomorals.webgames.lagos`) and PEP 562 name aliases
  (`SeptorchWorld`, `LagosLife`, …) point at the same objects.
- Strategy names `lagos_life`/`lagoslife` still register the
  life-sim strategy.

The only benchmark-name literals left in code are inside those
legacy-compat seams (plus the two persisted-data exceptions
below), each commented as pre-rename compatibility.

## Persisted-data exceptions (deliberate, byte-identical)

Renaming these would orphan money or reshuffle live worlds, so
they stay exactly as stored; they are data namespaces, not
identifiers or user-facing strings:

- Life Sim canonical-ledger accounts `lagos:*`, ledger op ids
  `arena:lagos:*`, and the world-generation seed tag — existing
  tenants' balances and generated worlds must not move.
- The webgames target endpoint `https://lagoslife.app` — a real
  external service address, not a Devon name.

## Audited, not renamed (needs Stephanie's call if wanted)

- `arena_forbes` / `wave47_forbes.py` and `arena_monopoly*` /
  `monopoly.py`: feature names echoing Forbes/Monopoly. They are
  user-facing feature vocabulary (rich list, board game), not
  benchmark-system names from the wave-49 instruction, so they
  were left; renaming is a product call.
- Rose/Combot/MEE6/UnbelievaBoat mentions: comment-only build
  history in moderation/ladder code, no identifiers or
  user-facing strings. Left as history; strip on request.
- Historical docs (`docs/WAVE26…48*.md`, mining notes) keep
  benchmark names as the benchmark record — credit in docs is
  exactly where Stephanie put it. `docs/WAVE49_ARENA.md` still
  describes the pre-rename command names and should be refreshed
  by its owner/integrator to `arena_empire*`.

## Verification

Renamed suites + wave-49 arena wiring run in an isolated venv
(pytest + pillow): wave48 arena, wave49 wiring (incl. new
`NamingLegacyAliasTests`: old commands/verbs resolve, old names
absent from catalogs, legacy state/config/snapshot migration,
module/name aliases), wave32 life, wave34 ledger, wave26/27/29/
30/31/33, wave32 designux, wave34 ladder, wave46/47, wave8
webgames, gapfix updategate, chat style, convtexts, group
economy, mood patterns, viewonce, wave25 themes/richmsg,
wave17/22/24. Known unrelated failures in the wave-49 tree:
`test_wave31_quest_feeding` `arena_fun` derivation (pre-existing;
engine diff is one comment line), `test_wave8_webgames_context`
context-department scope-isolation checks (context code untouched
by this rename; the webgames class itself passes), and
`test_remaining_tier3` collection needs numpy in the isolated
venv (its rename diff is one test-data string).
