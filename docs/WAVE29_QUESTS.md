# Wave 29 — Arena quests + careers (builder A)

Base: main `b99ad77f` (wave 28). Stephanie's explicit go-ahead
for Septorch Arena features. No commit/push, no shared-file
edits, fake ledger only in tests, isolated venv, `env -i`.
Owned files only:

- `nomorals/arena/quests.py` (new)
- `nomorals/arena/careers.py` (new)
- `tests/test_wave29_quests.py` (new, 37 tests)
- this doc

Both modules are standalone departments: each drives a plain
per-tenant state slice (integrator-owned dict, or the bundled
`QuestBook` / `CareerBook` multi-tenant wrappers with
JSON snapshot/restore), takes the resolved arena config
(`config.resolve_config`) plus tenant policy from
`cfg["quests"]` / `cfg["careers"]` or explicit overrides, and
pays money only through an injected ledger callable
`credit(tenant, member, amount, reason, ref, now, op_id)`
(which must dedupe by `op_id`, as `GroupEconomy` does). With
no callable injected, legs land in an internal per-tenant
ledger mirror so each department stands alone and is provable
by running it.

## Shared contract (quests.py primitives, reused by careers)

- **Exactly-once, engine-style.** Every op is receipt-
  idempotent under `op_id` (replay returns the stored result
  with `duplicate=True`); reusing an op_id for a different
  member/action is `op_id_conflict`, never a wrong replay.
  Money legs carry derived op_ids (`<base>:welcome`,
  `<base>:quest:starter:work`, `<base>:paycheck`, …). A
  refusal or ledger failure restores the pre-op state
  wholesale — no half-applied transitions. Refusals are
  receipted too (engine parity): a new attempt = a new op_id.
- **Multi-tenant.** State slices are tenant-stamped; a slice
  stamped for another tenant is refused (`tenant_mismatch`),
  never merged. Member/tenant ids are opaque strings — no
  platform, country, or phone-number-shaped assumptions.
- **Button menus.** Menus use the existing `arena/menus.py`
  model and renders: `menu_payloads(menu, bound=None)` returns
  numbered text (always), WhatsApp buttons/list, and Telegram
  inline keyboard; a bound interactive spec passes through for
  member-scoped taps. Declared intents for the integrator:
  `QUEST_COMMAND_INTENTS` (`arena_quest`, `arena_quickstart`)
  and `CAREER_COMMAND_INTENTS` (`arena_register`,
  `arena_quickstart`, `arena_paycheck`, `arena_promotion`,
  `arena_depart`, `arena_return`), same shape as
  `menus.COMMAND_INTENTS`.
- **Deterministic seeded generation.** All generated content
  derives from SHA-256 seeds over (tenant, member, …): same
  inputs, same output, forever; no wall-clock randomness, no
  network, no LLM.

## Starter quests + generated variants (quests.py)

- 5 steps: register in a state/region → daily check-in →
  work a shift → deposit a target amount → explore (club /
  markets / season / gov / passport / monopoly aliases count).
  Completion bonus rides the last step claim.
- Each member's variant is generated: guide, quest/step
  titles (region/world/citizen theme filled from tenant
  config), deposit target (50–200), rewards jittered ±~20%
  around base, rounded to 5. Variants differ across members,
  tenants, and reroll epochs; identical inputs reproduce
  byte-identical quests.
- Progress is event-driven (`record_event`) and **banks out of
  order** — working before checking in still counts. Deposit
  steps take an `amount`. Rewards are tap-to-claim by default
  (`auto_claim` tenant policy pays on completion instead).
- Each step/bonus reward is structurally claimable **once
  ever** per tenant+member: reset/reroll/replay cannot
  re-farm a claimed step. Reroll draws a new variant only
  while untouched, bounded by `max_rerolls` (default 3).
- Generated **daily quests**: 3 steps drawn from an event pool,
  seeded by (tenant, member, tenant-local day); regenerating
  is a no-op; history bounded to starter + 14 dailies.

## Registration, region assignment, welcome bonus (careers.py)

- `register_member(tenant, member, region="")`: explicit
  region validated case-insensitively against the tenant's
  configured `cfg["regions"]` (preset regions, never
  hardcoded); omitted region gets **balanced assignment** —
  least-populated active region, seeded deterministic
  tie-break — so a room fills evenly.
- Welcome bonus (default 250, tenant policy) pays **exactly
  once per tenant+member ever**: re-register returns the
  existing record, depart-and-return pays nothing, replayed
  op_ids pay nothing. Citizen view `{region, since}` matches
  the engine governance record shape.
- `change_region` under tenant cooldown (default 7 days);
  citizenship `since`, career, and bonus history are kept.

## Quickstart (careers.quickstart)

One tap: register (region + welcome bonus) → starter quest
started with the register step banked → first-action button
menu (WA/TG/numbered). Idempotent under op_id (derived
sub-op_ids per leg) and structurally (second tap returns the
same member/quest, pays nothing). A departed member tapping
quickstart inside grace is **returned**, not dead-ended.
Without a `QuestBook` the quest is a generated preview,
labelled `quest_persisted=False`.

## Promotion / CEO ladder + level-cap pass

- `CAREER_LADDER` = engine `JOB_LADDER` unchanged (ids, pay,
  cooldowns, shift gates: Errand Runner → CEO) plus a
  required level per rank, extended past CEO: Chair (400
  shifts) → Founder (650) → Tycoon (1000).
- Level from XP (`xp_for_level(L) = 5·L·(L−1)`, tuned so a
  solo worker's level tracks the shift gates; support role
  at 1.5× XP keeps pace). Level is **capped** (default
  starting cap 15); XP past the cap is banked, never lost,
  and counts the moment the cap rises.
- CEO requires level 19 — above the starting cap — so the
  **level-cap pass** is a real rung: `grant_cap_pass`
  (integrator prices/sells/awards passes; this department
  owns inventory) + `use_cap_pass` raises the cap (+10
  default) and immediately applies any promotion it
  unblocks. Alternatively the **promotion exam**: 3 seeded
  questions (tenant+member+attempt, answers server-side
  only), pass mark 2, fail cooldown 12h, one submission per
  started exam. `promotion_status` names the blocker
  (`shifts` / `level` / `level_cap` / `top_of_ladder`).

## Paycheck, roles, shifts, daily limits

- `work_shift(role)`: roles solo / frontline (+15% pay) /
  support (−5% pay, +50% XP) / lead (+35% pay, +25% XP,
  rank-gated). Gates: registered+active, tenant day window
  (when windows enforced), per-job cooldown, **daily limits**
  — shifts per tenant-local day (default 4; tenant may set
  `None` = unlimited) and optional gross cap from
  `cfg["daily_caps"]["work"]` (partial-pay + `capped` flag,
  engine parity).
- Wages accrue to a **pending paycheck** with tax withheld on
  the payslip (tenant governance rate + optional region tax,
  clamped to the tenant band). `claim_paycheck` credits the
  net exactly once (pending zeroes structurally; op_id replay
  on top) and appends a payslip (bounded history of 50).
  Promotion is checked after every shift.

## Departure data handling

Default law is **archive + grace**, never instant wipe:

- `depart_member`: status flips to departed, perks freeze
  (no shifts), **all data retained**, grace deadline set
  (default 30 days). Pending wages remain claimable during
  grace under tenant policy — earned pay is never held
  hostage. Re-registering inside grace is refused in favour
  of return.
- `return_member`: inside grace (or archive-forever)
  everything restores as it was — region, career, pending
  paycheck — with no second welcome bonus.
- `departure_sweep` (tick-safe, idempotent): after grace,
  records purge to a minimal tombstone (welcome-bonus guard
  hash + anonymised aggregate archive: region/shifts/
  promotions/job). Fresh registration then works, but the
  tombstone blocks welcome-bonus farming unless tenant policy
  sets `rewelcome_after_purge`.
- Tenant policy alternatives: `archive_forever` (never
  purges) or explicit `instant_wipe` — only when the
  **tenant's own policy** sets it, plus a `confirm_wipe`
  flag on the call; even then the welcome tombstone survives
  unless the tenant waives it (`keep_welcome_tombstone`).
- Authority: self-departure or the tenant's own group
  principals (`group_owner`/`group_admin`/`moderator`); the
  system owner is refused — tenant sovereignty, engine parity.

## Integrator seams (next wave, shared files — not touched here)

1. Export from `arena/__init__.py`; register the declared
   intents in commands/control/WA-routes/parity like the 43
   primaries (wave 28 pattern).
2. Bind `credit` to the group economy (award/wager_credit
   with derived op_ids), feed `record_event` from checkin /
   work / deposit / club / markets / season / gov / passport
   / monopoly handlers, and reconcile `careers.work_shift`
   with `engine.work` (one shift path; careers is the richer
   superset — roles, paycheck accrual, cap ladder).
3. Persist `QuestBook`/`CareerBook` slices beside arena state
   (or fold into the tenant state record); run
   `departure_sweep` from the arena tick; price cap passes in
   the shop; sync `citizen` view into governance records.
4. Live proof owed: real WA/TG menu render + tap for
   quickstart/quest/career menus, gateway delivery. Fake-
   ledger proof only here.

## Tests

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_quests.py -q
# 37 passed

env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_quests.py tests/test_wave28_arena.py \
            tests/test_wave27_arena.py tests/test_wave26_arena.py -q
# 117 passed
```

Coverage: deterministic variants (member/tenant/epoch),
5-step flow + bonus exactly-once (replay + structural),
out-of-order banking + aliases, deposit target, reset
anti-farm, reroll bounds/lock, auto-claim policy, ledger-
refusal rollback, op_id conflict, tenant isolation +
snapshot, menu payloads all surfaces + reply parsing,
registration/region/bonus-once, balanced assignment spread,
region-change cooldown, shift gates (registration/window/
cooldown/role), daily shift limit + day reset, daily gross
cap, role multipliers, ladder extension past CEO, level-cap
block → pass → CEO promotion, exam determinism/pass/fail
cooldown, departure archive/grace/return, sweep purge +
tombstone, instant-wipe policy gate, archive-forever,
departure authority, quickstart idempotence/return/preview,
career menu states, policy validation.
