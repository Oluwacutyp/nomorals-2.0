# Wave 50 naming: domain names for wave-numbered modules, Rich List, Devon Board

Stephanie (wave 49, continued wave 50): naming sense matters —
wave-numbered and benchmark/feature-brand names are not Devon
names. Wave 49 renamed the benchmark systems (Empire / Life Sim /
Rich Cards; docs/WAVE49_NAMING.md, credit in docs only). Wave 50
finishes the named leftovers: the wave-numbered modules and the
Forbes/Monopoly feature vocabulary wave 49 flagged as a product
call.

## Mapping

| Before | After (canonical) |
|---|---|
| `nomorals/arena/wave47_forbes.py` | `nomorals/arena/rich_list.py` (Devon Rich List) |
| `ForbesError`, `FORBES_ACTIONS`, `*_forbes_*` / `forbes_*` | `RichListError`, `RICH_LIST_ACTIONS`, `*_rich_list_*` / `rich_list_*` |
| `arena_forbes`, `/arena forbes`, menu/action `forbes`, `forbes_*` buttons | `arena_rich_list`, `/arena rich_list` (alias `richlist`), `rich_list`, `rich_list_*` |
| card headline/caption/labels "Forbes", `arena_forbes_card`, `forbes-*.svg` | "RICH LIST" / "Rich List", `arena_rich_list_card`, `rich_list-*.svg` |
| markets/world published list key `forbes`, menu view `view:forbes` | `rich_list`, `view:rich_list` |
| `nomorals/arena/wave47_land_card.py` | `nomorals/arena/land_card.py` (identifiers were already domain) |
| `nomorals/core/wave48_latency.py`, department `wave48_latency` | `nomorals/core/latency.py`, department `latency` |
| `nomorals/arena/monopoly.py` | `nomorals/arena/board.py` (Devon Board) |
| `arena_monopoly{,_join,_roll,_buy}`, `/arena monopoly*` | `arena_board{,_join,_roll,_buy}`, `/arena board*` (catalog alias `board_game`; bare `/board` stays the whiteboard) |
| engine `monopoly_*` methods, `monopoly_menu`, `mono_*` actions | `board_*` methods, `board_menu`, `board_*` actions |
| config key `monopoly`, state bucket `monopoly_games` | config key `board`, state bucket `board_games` |
| quest event/source `monopoly` | `board` |
| empire rentinfo `monopoly`/`monopoly_bonus` (district-hold bonus) | `district_hold`/`district_hold_bonus`, reply "+district hold" |
| user-facing "Wave 2" mini-apps help, "designux emission (wave 47)" | domain wording, no wave numbers |

Generic English stays generic: *anti-monopoly* stamp duty /
briefing caps and the curriculum's economics vocabulary
("perfect competition monopoly oligopoly") are concepts, not the
board game's brand, and were not renamed.

## Compatibility (hidden aliases, never catalogued)

Old spellings resolve to the same leaf so stored state, delivered
buttons, live sessions, and muscle memory keep working; none
appear in catalogs, help, menus, or BotFather/public lists
(pinned by `tests/test_wave50_naming.py`):

- Commands/verbs: `arena_forbes`, `arena_monopoly*` in
  `control.LEGACY_COMMAND_ALIASES` (parse + scope),
  `binding.LEGACY_ARENA_KINDS` / `_LEGACY_VERBS`,
  `commands._BY_TOKEN`, `departments._BY_TOKEN`; `/arena forbes`
  and `/arena monopoly*` route to the new primaries.
- Buttons/sessions: `forbes` department action, `forbes_*` card
  buttons, `mono_*` board actions, `monopoly_menu` menu id, and
  session actions naming `arena_forbes` resolve in the hub /
  menu model; markets `view:forbes` delivered buttons still open
  the Rich List view.
- Imports/names: legacy module aliases
  (`nomorals.arena.wave47_forbes`, `.wave47_land_card`,
  `.monopoly`, `nomorals.core.wave48_latency`) are registered by
  the package `__init__`s so direct old-path imports resolve to
  the canonical modules (wave 49's tail-only registration did not
  survive a direct import; this one does), plus PEP 562 name
  aliases in `rich_list.py` (`ForbesError`, `build_forbes_packet`,
  …) and engine method aliases (`Arena.monopoly_roll`, …).
- State/config: arena state `monopoly_games` migrates to
  `board_games` on load (next save persists only the new key);
  markets stored `lists.forbes` migrates on `import_state`;
  tenant config `monopoly` normalizes to `board` in
  `resolve_config`/`validate_patch`, and `board_for` still reads
  a raw legacy config dict; rich-list payloads keyed `forbes`
  still rank; quest events from old command names / the old
  `monopoly` event still bank.

The only Forbes/Monopoly literals left in code are inside those
legacy-compat seams, the generic-English uses above, and the
persisted-data exception below.

## Persisted-data exceptions (deliberate, byte-identical)

- Ledger namespace `arena:monopoly` (prize-pool payout source)
  and ledger op suffixes (`:mono_entry`, `:mono_prize`), game ids
  `mono-*`, and notification event keys `arena:mono*` — renaming
  these would orphan receipts / dedupe claims / live game ids.
  They are data namespaces, not identifiers or user strings.
- Historical docs keep the old names as the record, as in wave 49.

## Audited, not renamed

Other wave-numbered modules remain, by name, outside this wave's
named scope: `arena/wave46_saga.py`, `arena/wave47_saga_routing.py`,
`designux/wave46_design.py`, `designux/wave47_emission.py`,
`platform_gaps/wave44_partial.py`, `wave45_partial.py`,
`social/chat/wave26_adapters.py`, `wave26_commands.py` (with
`Wave44/45/26*` class names). Their wave strings in code are
internal identifiers, parity notes, and generation seed tags
(`wave46-evolve` — renaming reshuffles generated output), not
user-facing vocabulary; the one user-facing instance found
(designux emission department label) was fixed. Renaming these
modules is a follow-up wave: saga/design/platform/chat owners
plus seed-tag migration. Benchmark names in comments
(Rose/Combot build history) remain as in wave 49.

## Verification

Isolated venv (`~/workspace/nomorals-sandbox/venv`, `env -i`):
`test_wave50_naming` (new: canonical modules + direct legacy
imports, old commands resolve / absent from catalogs, legacy
buttons/menus/payloads, legacy config + quest events),
`test_wave47_forbes`, `test_wave47_land`, `test_wave48_latency`,
`test_wave48_arena`, `test_wave26_arena`, `test_wave27_arena`,
`test_wave29_markets`, `test_wave29_world`,
`test_wave48_wa_buttons`, `test_wave49_arena_wiring`,
`test_wave30_arena_commands`, `test_public_menu`,
`test_wave47_design` — green except the pre-existing
`test_wave31_quest_feeding` `arena_fun` derivation failure
already recorded in docs/WAVE49_NAMING.md. Live proof (button
taps on WA/TG under the new names) remains owed with Stephanie,
as with wave 49.
