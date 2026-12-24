# Wave 31 — core-verb quest feeding (builder)

Base: main `e0c026c6` (wave 30). No push. Owned files only:

- `nomorals/arena/engine.py` — quest-event derivation + menu
  session `opened_at`
- `nomorals/arena/binding.py` — core/menu dispatch feeding,
  menu-session precedence, menu-reply exactly-once
- `nomorals/arena/departments.py` — hub feeding, dynamic quest
  menu, claim sweep, department-verb derivation
- `tests/test_wave31_quest_feeding.py` (21 tests)
- this doc

Sibling wave-31 builders are editing other areas in the same
tree; nothing outside the files above was touched.

## The gap

Wave 29 built quests (`record_event`, starter/daily, claim
buttons) and wave 30 wired the quest/quickstart commands, but
named the hole plainly: core-command quest event feeding was
not wired. A member could quickstart, check in, work and
deposit all day and their starter quest never moved. Daily
pool steps like `paycheck_claimed` could never progress at
all, `arena_register` alone banked nothing, and daily-quest
rewards were stranded (claim only ever claimed the starter).

## Feeding architecture

One derivation per surface, one feeding point, one quest store:

- **Engine owns core semantics.** `engine.quest_events_for(
  command, member, result, args)` is a pure derivation over
  `CORE_QUEST_EVENTS`: every one of the 43 core primaries
  except `arena_config` (tenant administration never farms
  progress) proves canonical events — checkin/daily →
  `checkin`, work → `work_shift`, deposit → `deposit` with
  the real moved amount, heist start/join/go → `heist` for
  **every crew member**, club/bottle/party/spray/hustle/rob/
  snitch → their event + nightlife/club explore, markets
  buy/sell → `trade` + explore, citizen → `registered` + gov,
  passport/visa, monopoly, season/gov/wallet/jobs reads →
  explore visits. Subverb reads inside mutating primaries
  (bare property/referendum/monopoly-state/passport-menu)
  stay reads. Amounts ride only deposit-style events: spraying
  500 never completes "explore 2 places" in one tap.
  Refusals prove nothing — except proven-daily refusals
  (`already_checked_in`, interest/rent `already_claimed`),
  which bank that day's event under a per-day dedupe key, so
  checking in before the quest existed never dead-ends
  onboarding until tomorrow.
- **Departments own department semantics.**
  `departments.department_quest_events(name, argv, result)`
  mirrors it for the 58 department primaries: register/return
  → `registered`, paycheck **claim** (not status) →
  `paycheck_claimed`, promotion exam pass / cap pass →
  `promotion`, safe/offshore deposit → `deposit` with amount,
  building a gem mine → `mine` (the arena's mine verb),
  land/combat/casino/world actions → their event + explore,
  menu/read primaries → explore visits. `arena_quest` feeds
  nothing (it is the quest surface), `arena_quickstart`
  ensures starter+daily (careers already banks `registered`),
  landconfig/depart never farm progress. Native button taps
  (`mkt:`/`casino:`/`world:`/`land:`/combat actions) bank
  explore too.
- **The hub owns feeding.** `DepartmentHub.feed_quest_events`
  is the single point into `quests.record_event` over the
  persisted QuestBook (shared with tick via `build_departments`
  — one department set, no forked quest state):
  - a **mutating** event auto-starts the starter + today's
    daily quest first, so progress banks out of order and is
    never lost because quickstart came second; a read/visit
    feeds only an existing quest (lurkers get no quest record);
  - tenant config (timezone, regions, theme) flows into quest
    generation and careers quickstart/register/paycheck/
    promotion — presets, never hardcoded locales;
  - a starter auto-started before registration gets its region
    flavour repaired to the registered region at quickstart;
  - explore dedupes per distinct place per tenant-local day
    (persisted in `books.json` beside the quest snapshot):
    markets twice counts once, markets then gov counts twice;
  - failures come back named in the summary and on the reply —
    the verb that already succeeded is never un-happened.

## Exactly-once, end to end

- Feed op_ids derive from the command op_id (platform message
  id scoped tenant+member+command): `…:quest:<member>:<event>:
  <source>`. A redelivered message replays the quest receipt
  (`duplicate=True` in the feed summary) and the reply stands
  down empty as before. A crash between the core verb and the
  feed **heals on redelivery**: the duplicate result still
  feeds under the same derived op_ids. Department feeding runs
  inside the hub dispatch lock/receipt, before persistence.
- No message id = a legitimately distinct verb: a unique feed
  base is minted so repeats count (deposit 10 + deposit 15
  banks 25) without false dedupe. Proven-daily feeds dedupe
  by tenant+member+day regardless of message id.
- Menu replies: a processed menu-reply message id stands down
  **before** session resolution (hub receipt checked in
  binding), so the quest menu a leaf opened can never
  re-interpret its duplicate number as a claim pick. Core leaf
  feeds derive from the leaf op_id; hub core-command buttons
  (check-in/work/deposit-all/back) dispatch through
  `handle_arena_command`, feeding included.
- Money: claim rewards and `auto_claim` settlements ride the
  existing quest receipts + derived ledger leg op_ids;
  claimed steps are structurally once-ever (wave 29).

## Quickstart progress + buttons

- Quest/career replies carry a **dynamic** quest menu built
  from live progress, not the old static list: claim first
  when money waits (`🎁 Claim +N`), then the current starter
  step's own command (quickstart / daily check-in / work /
  deposit-all / explore), daily quest, quest progress,
  paycheck (claim when pending), promotion, back home — ≤10
  actions, so WhatsApp list + Telegram keyboard + numbered
  text all carry the same menu, tenant+member-bound session.
  The menu is rebuilt after department feeding, so register/
  paycheck replies already show the step they just banked.
  Button-menu bodies are progress lines only (WA interactive
  cap 1024); result text rides the chat reply, and `_open_menu`
  caps any department body instead of sinking the reply.
- Mutating core verbs that advance a quest append progress +
  the quest buttons to their reply. Read/menu verbs keep
  their own menu and session and only note a fresh completion
  with a claim hint — a bare number always means the menu
  just shown. When core and hub sessions both resolve a
  reply, the **most recently opened** wins (`opened_at` on
  both session types, legacy sessions derive it from the TTL).
- `arena_quest claim` now sweeps starter + today's daily
  claimable steps and any bonus riding them (`claim daily|
  starter` narrows); opening the quest surface starts today's
  daily so core verbs feed it from then on. Claiming nothing
  is a named `nothing_to_claim`, never a silent zero.

## Tests

```text
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave31_quest_feeding.py -q
# 21 passed

env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave31_quest_feeding.py \
    tests/test_wave30_arena_commands.py \
    tests/test_wave30_tick_hooks.py \
    tests/test_wave30_live_proof_sparks_buttons.py \
    tests/test_wave29_quests.py tests/test_wave29_combat.py \
    tests/test_wave29_justice.py tests/test_wave29_land.py \
    tests/test_wave29_markets.py tests/test_wave29_world.py \
    tests/test_wave28_arena.py tests/test_wave28_buttons.py \
    tests/test_wave28_integrator.py tests/test_wave27_arena.py \
    tests/test_wave26_arena.py -q
# all passed
```

Coverage: derivation for all 43 core primaries + department
subverbs (paycheck claim vs status, safe-deposit amount, mine
build, quickstart ensure, admin/depart exclusions), deposit
amounts, heist crew-wide feeding + crew auto-start, quickstart
button flow (WA list + TG keyboard + numbered claim pick),
core verbs before quickstart banking out of order then
quickstart + claim sweep + bonus, reads never auto-starting
but banking explore, duplicate message/menu-pick exactly-once,
crash-between-verb-and-feed healing, no-message-id repeats,
explore per-place-per-day dedupe, proven-daily refusal
banking, register-alone, safe-deposit + paycheck-claim daily
feeding, claim sweep starter+daily paid once, menu-session
precedence + member/tenant binding + ordinary chat never
eaten, tenant isolation + preset regions, progress/explore-
seen surviving a new hub, `auto_claim` policy paying on
completion. `tests/test_public_menu.py` failures are the
pre-existing set wave 30 recorded on clean HEAD (untouched
area; sibling builders share this tree).

## Honest gaps / owed

- Live WA/TG button render+tap proof owed (fake/menu-model
  proof only), same as waves 26–30.
- Careers `work_shift` is still not a command surface
  (`arena_work` is the engine shift); paycheck accrual happens
  through the careers department API/tick composition, while
  paycheck **claim** feeding is live. One shift path remains
  the deliberate follow-up wave 29 named.
- A hub menu button into a core command records its menu
  receipt before the core dispatch (pre-existing wave-30
  shape): a crash in that narrow window stands the redelivery
  down instead of re-running the core verb. Core-command and
  core-menu paths heal; this one is named, not hidden.
- Quest claim has no departed-member gate (wave-29 quest
  surface); departure freezes careers perks, quest rewards
  already earned remain claimable — earned pay is never held
  hostage, consistent with paycheck-in-grace law.
