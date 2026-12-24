# Wave 46 — Arena Saga (builder C)

The living world generated people, factions, news and a seasonal
arc — but the arc was a title and a beat counter nobody could
touch, no NPC remembered a player, and a member who showed up all
season carried nothing out of it. Wave 46 adds the connective
tissue: **the saga**, a generated seasonal story the group steers.

## What shipped

- `nomorals/arena/wave46_saga.py` — the saga department.
- `nomorals/arena/tick_hooks.py` — one new department tick hook,
  `"saga"`, inside `run_department_ticks` (receipt-idempotent
  under `<base_op>:saga`, failure-isolated like every hook).
- `nomorals/arena/__init__.py` — exports.
- `tests/test_wave46_arena.py` — 15 tests, tmp dirs + fake credit
  legs only.

## The saga

- **Generated, never a preset script.** Each season (or, between
  seasons, each era) composes a saga seeded from tenant + season +
  the tenant's own theme/regions + the *actual* living cast —
  NPCs and factions the world already grew star in the story;
  composed names only before living genesis. Titles are
  novelty-checked against saga history; chapter titles don't
  repeat within a saga. A different tenant lives a different
  story; a Lagos tenant's saga is set in Lagos regions, a fantasy
  tenant's in theirs.
- **Chapters cross departments.** Five chapters (policy-tunable
  3–9) sampled across quests / markets / governance / news /
  nightlife / justice / land / careers, no immediate repeat, the
  last chapter always governance or news so the ending is public.
  Each chapter is a composed dilemma (cast × faction × region ×
  object × motive) with three generated stances. Season sagas
  unlock across the season (late genesis compresses into the time
  left — chapters are playable, never insta-closed); era sagas
  tick every `era_chapter_days` (default 2).
- **Stances have consequences.** One member, one stance, one
  chapter — state-enforced, replay returns the recorded choice, a
  later different stance is refused by the record, never swapped.
  The pick moves reputation axes, is remembered by the chapter
  NPC, and joins the tally: at chapter close the majority stance
  bends the world's culture weights (bounded 0.2–3.0, the living
  clamp; a split room bends less) and makes the living news feed.
  The finale outcome (reform / prosperity / shadow ascendancy /
  people's triumph / quiet) is the aggregate of every stance
  taken; it enters saga history (capped 12) with a composed
  epithet. Catch-up after a gap coalesces into one digest
  notification, living-world style; events keep full detail.
- **NPC relationships + memory.** Per-NPC, per-member warmth /
  trust / grudges plus composed memory lines of the deeds the
  player chose in public (capped 8). Each NPC privately favours
  one stance per chapter; siding warms, crossing cools and
  grudges, a real deed repairs a grudge. Greetings are composed
  from memory — stranger, friend and betrayer are greeted
  differently. Warmth decays per tenant-local day (scaled by
  days away); grudges never decay on a timer. Memory persists
  across sagas: relationships outlive seasons.
- **Reputation + titles progression.** Four axes — civic, market,
  shadow, heart — accumulate across sagas. Titles are generated
  from dominant axis × tier × the tenant's own places ("Broker of
  {region}", "Legendary Champion of {world}", infamous variants
  for negative axes), with earned-title history and a visible
  next-title ladder (points still needed). Finale regulars
  (≥ `finale_min_chapters`, default 3) earn a commemorative
  "Saga-touched of {title}". Reputation is standing, not
  currency: it mints nothing.
- **Exactly-once money, no pay-to-win.** Every stance in a
  chapter pays the same generated reward through the canonical
  `EconomyBinding.credit_earn` under the deterministic op id
  `saga:<saga>:<chapter>:<member>`; finale bonuses ride
  `saga:<saga>:finale:<member>`. Crash/retry dedupes in the
  ledger, a post-crash stance switch cannot change the amount,
  and an earn-cap refusal parks the leg in `pending_payouts` for
  the tick to settle — never a mint around the group's cap, never
  a lost reward. No second money supply; state lives in the
  tenant's arena slice (`state["saga"]`), so tenant isolation and
  persistence come from the arena store.

## Surface

Declared intents (`SAGA_COMMAND_INTENTS`): `arena_saga`,
`arena_saga_choose <1|2|3>`, `arena_saga_rep`, `arena_saga_npc
[name]`, `arena_saga_history`. `dispatch_saga(arena, tenant,
member, verb, argv, op_id=, now=)` serves them over the arena
store (mutations receipt-idempotent via `arena._run`; opening the
saga between ticks advances it first, so players never see a
stale chapter) and returns plain text + a button menu
(`saga_menu_payloads`: numbered fallback, WhatsApp and Telegram
renders from the one menu model, ≤10 actions, callback budget
checked). Other departments can read `saga_department_brief(state,
department)` for the current chapter's pressure on their domain
and which way the room is leaning.

Tenant policy: `cfg["saga"]` — `chapters`, `era_chapter_days`,
`reward_base`, `finale_bonus`, `finale_min_chapters`, all clamped
in `resolve_saga_policy`.

## Integrator seams (not in this slice)

1. Route `arena_saga*` command intents / menu actions to
   `dispatch_saga` (one route, same pattern as `today`/`festival`);
   surface its `notify` list through the exactly-once delivery
   path. Tick notifications already flow via `run_department_ticks`.
2. Optionally add a saga entry to the home menu / help catalog.

## Proof

- `python -m pytest tests/test_wave46_arena.py -q` (isolated
  venv) → **15 passed**: seeded generation + department crossing,
  living-cast starring, policy clamps, stance exactly-once +
  equal pay, earn-cap park/retry, NPC warmth/grudge/repair +
  decay, generated titles + progression through play, chapter
  close → news/culture, finale from aggregate + honours paid
  once, quiet finale + catch-up digest, department brief, tick
  hook genesis + duplicate slot, dispatch money/menus, season
  binding + resolution, tenant isolation, menu bounds.
- Regression: `tests/test_wave30_tick_hooks.py` +
  `tests/test_wave27_arena.py` → all passed.
- Not claimed: live proof with Stephanie (buttons/taps on
  WA/TG), full-suite green.
