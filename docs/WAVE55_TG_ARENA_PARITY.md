# Wave 55 — TG arena surface parity (builder)

Live report: Telegram arena showed nothing carnival etc.
Root audit (TG vs WA, fake legs) found the departments
existed but were disjoint from the surface a member
actually opens. No commit/push (builder slice, shared
tree). Proper domain naming throughout; legacy
forbes/monopoly verbs stay hidden aliases.

## Root causes

1. **Home was the wave-26 core menu.** `/arena menu` /
   `/arena_home` rendered 9 core actions (checkin, wallet,
   work, night, markets, season, gov, board, passport) on
   both TG and WA — no carnival, guild, saga, land, Rich
   List, casino, championship, empire or life door. The
   departments were reachable only by knowing the verb.
2. **Saga was never integrated.** Wave 46 built it, wave 47
   shipped a routing bundle, nobody plugged it in:
   `classify_arena_verb("saga")` was None (fell through to
   the content arena), `/arena_saga` did not parse, scope
   was personal, taps claimed nothing.
3. **Native taps gated out.** Binding claimed
   `carnival:`/`guild:` payloads, but the runtime menu
   hook's prefix list and `callback_may_run` judged them
   dead — the TG adapter gate killed the tap first.
4. **Board dead-ended.** `arena_board*` replies (incl.
   refusals) carried no menu/buttons while every
   department reply opened one.
5. **No way home / doubled text.** Carnival/guild dynamic
   menus and the land menu dropped the `dept_home` back
   door their static fallbacks had; land numbered text
   rendered twice (reply was already the numbered menu,
   fed back as menu body).
6. **WA route render lied.** `ARENA_WA_MENU_COMMANDS`
   missed carnival/guild/motion (and Rich List/news/
   kingmakers), so their WA route rendered as plain text.

## What shipped

- **Home is the department directory** (`arena/menus.py`,
  one model TG+WA): 10 doors (WA list cap) — Play and
  World submenus carry carnival, board, casino, dice,
  championship, guild hall, saga, heist, fun / land, Rich
  List, guild hall, saga, empire, life, quests, world,
  carnival. Every department ≤2 taps from home, numbered
  fallback identical. Core menu doors delegate to the
  department primary (`commands.dispatch_menu_reply`
  delegate marker → `binding.handle_arena_command`).
- **Saga integrated end to end** (5 primaries, arena total
  182 → 187): binding kinds/verbs/classify/dispatch
  (incl. `/arena saga choose|rep|npc|history`), menu-text
  claimant with recency arbitration vs core/hub/design
  sessions, distinctive `arena:saga_*` / `saga:` / ix:
  taps claim without a session (stale stance answers with
  the current chapter, chooses nothing), departments
  catalog + hub delegate + static saga menu/actions,
  control registry (public, menu, arity, list group,
  one-liners, non-stackable), runtime literal dispatch
  set, parity kinds/tags/required cells, WA routes.
  Saga results normalized to the hub menu shape
  (`menu="saga"` + `menu_actions`) so runtime binds saga
  buttons, not home actions under saga labels. Tick was
  already wired (`<base_op>:saga`).
- **Native payload gates opened**: runtime hook prefixes
  + `callback_may_run` native-leaf map
  (carnival/guild/saga/cup/land/casino/mkt/world/justice/
  vault/life/empire/design), public-first, session law
  still enforces at dispatch; unknown ids fail closed.
- **Board menu**: every `arena_board*` reply opens
  `board_menu` (TG keyboard / WA list / numbered),
  refusals included; board + Rich List/news/kingmakers
  are menu kinds in binding/control/parity/WA routes.
- **Back doors + dedupe**: carnival/guild dynamic menus
  and land menus append `dept_home` (≤10 actions); land
  menu body strips its own numbered block.
- Count pins 182 → 187 updated (wave30/33/49/51/54
  tests, census arena row). SUITE_RUNTIME/README counts
  are the integrator's (shared tree).

## Verification (fake legs, isolated venv, TMPDIR on disk)

- `test_wave55_tg_arena_parity.py`: **13 passed** — home
  doors TG+WA, two-tap home→Play→carnival, numbered
  home→World→land (once, with home door), dept_home tap,
  saga catalog pinned everywhere (187), saga menu TG+WA,
  nested verb + stance/native taps, saga number recency,
  callback gate native payloads, native dispatch, board
  refusal menu TG+WA + legacy monopoly verb, WA route
  render, parity cells.
- Neighbours: wave55+54+53 carnival/guilds+47+46+51
  tournament+49+30+33+28 arena/buttons/home+help-sync+
  public-menu+telegram-menu: **293 passed**.
- Parity gate: **passed**, 998 commands × 13 surfaces,
  missing 0; saga/board/home telegram-public = works,
  saga whatsapp-group = degraded (numbered rides).
- Pre-existing, not this slice: `test_wave28_integrator`
  literal-set pin expects 53 core kinds, binding has
  asserted 61 since wave 37; `test_wave51_card_wiring`
  total pin still 163.

## Owed (named, not claimed)

- **Live proof with Stephanie**: TG `/arena menu` →
  Play → Carnival/Guild/Saga taps, World → Land/Rich
  List taps, board refusal buttons, WA same walk.
  Buttons are code-rendered; parity marks WA degraded.
- Integrator: README/SUITE_RUNTIME arena count 182→187,
  full-suite green at suite scale.
- No real-money leg; sparks are group-economy currency,
  fake legs stay labelled where unbound.
