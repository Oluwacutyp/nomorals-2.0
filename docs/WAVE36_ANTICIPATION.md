# Wave 36 — Anticipation / self-evolution (builder D)

Devon teaches herself, proposes her own changes, and proves she can
undo them. Three coupled mechanisms; new files preferred, existing
wave-17 organs extended, not rewritten. No push, no census.

## 1. Scenario curriculum generation
`nomorals/anticipation/self_evolution.py`

The wave-17 curriculum was four lived incidents generalised by hand.
Now curricula are **generated**: every one of the 27 mechanisms has a
generative profile (phrasing templates × objects/places, plus the
action structure — surfaces, tenants, actors, assumptions — that
makes that mechanism the live risk for the scenario engine's affinity
ranking; a profile/mechanism mismatch fails at import, not in
production). Cases progress through tiers as a mechanism's allocation
grows: **foundational → compositional** (second mechanism compounded)
→ **adversarial** (stranger/removed-member actor, trust dimension) →
**unlikely_tail** (happy-path counterfactual flipped). Allocation is
adaptive: a coverage floor rehearses every mechanism (a blind spot
is a mechanism never generated), the remainder goes by
weakness × impact, so the next curriculum attacks what the last
evaluation missed. `focus=` narrows the floor; a too-small count
names its missing mechanisms in `coverage()` instead of dropping
them silently.

Train/eval split is stratified per mechanism and disjoint by
signature; eval cases are **never taught**. Same seed ⇒ same plan
(reproducible evals); new seed ⇒ new phrasings and tenant identities,
so memorising one plan does not pass the next. No generated phrasing
appears in the wave-17 held-out set (asserted in tests).

`curriculum_cycle()` is the self-teaching loop: generate → score a
fresh engine on the eval split → teach → re-score the same eval
split → derive `next_weaknesses` for the next generation.

**Measured finding, root-caused:** teaching *every* mechanism
saturates all priors, pulls every mechanism into every pre-mortem,
and destroys discrimination — held-out top-10 recall fell
0.86 → 0.55. Learning must be discriminative, so the cycle teaches
only mechanisms the eval split showed missed/buried, with the total
prior boost per mechanism capped (0.12) below the engine's pull-in
threshold. Result over 4 seeds, 108 cases each (29 held-out eval):

| seed | top-10 before | top-10 after | recall before → after | mean rank before → after |
|---|---|---|---|---|
| 36 | 0.862 | **0.931** | 0.931 → 0.931 | 4.5 → 3.5 |
| 7 | 0.931 | 0.931 | 0.966 → 0.931 | 3.7 → 3.5 |
| 17 | 0.862 | **0.966** | 0.897 → 0.966 | 3.5 → 3.7 |
| 99 | 0.828 | **0.897** | 0.931 → 0.897 | 5.3 → 3.2 |

Top-10 improves or holds at every seed; recall wobbles ±0.03 (one
case) — reported, not hidden. Local slice, not live proof.

## 2. Self-proposed change eval gate + rollback simulation
`nomorals/anticipation/self_evolution.py`

A change Devon proposes for herself (`SelfProposedChange`: declarative
`state_patch`, guards, blast radius, evidence, touched invariants)
must clear six named checks in `evaluate_change()`:

1. **premortem** — the change itself rehearsed as an action; a hold
   names the catastrophic scenario (an unguarded multi-tenant change
   is held for `cross_tenant_leak`, as it should be);
2. **heldout_evidence** — `heldout_delta` required; train-only
   improvement is held by name as overfitting;
3. **metric_regressions** — baseline vs candidate within tolerance,
   direction-aware; widening tolerance is not a fix;
4. **rollback_simulated** — see below; irreversible changes instead
   require the journal-before-effect guard;
5. **blast_radius_canary** — wide changes stage 1% → 5% → 25% →
   100% with per-stage abort triggers (`canary_plan`); explicitly
   flipping every tenant at once is held;
6. **invariant_probes** — every touched invariant has a named probe.

Verdicts: `approve` / `approve_canary` / `hold` (each failure named
with its remediation — Devon iterates, she is not caged) /
`approve_owner_override` (sovereignty preserved, failures still
recorded as failures, never faked into passes).

**Rollback is rehearsed, not asserted** (`simulate_rollback`): the
patch is applied step by step to a copy of a state snapshot, failure
is injected before every step boundary (including after full apply),
rollback restores captured prior values in reverse (deleting keys
the patch created), one rollback step is failed transiently and
retried, rollback is run twice to prove idempotence, and restoration
is verified by exact deep equality. Permanently failing restores
report residual diffs key by key. Tests caught and fixed a real bug
here: the absent-key sentinel was being `deepcopy`d, losing identity
and leaving created keys behind.

## 3. Evolution velocity as a vector
`nomorals/tech_radar/evolution_velocity.py` (wave-17 `velocity.py`
kept; its verdict is included as `legacy_velocity` for cross-check)

Endpoint deltas are gameable and blind. The report now measures:
difficulty-adjusted capability slope (least-squares over all samples;
harder instrument at flat mean = growth, eased instrument flagged
`instrument_eased` and discounted), acceleration (second-half minus
first-half slope), foresight slope, decay signals (stale-assumption
trend, adoption-lag level/trend, rollback success < 1.0, foresight
falling), gate pass rate, per-department verdicts (the whole can
evolve while a department rots — named), and forecasts (days to
target at current slope, required slope for a deadline, the date
`static_regression` trips). Verdicts: `evolving`,
`evolving_but_decaying` (capability up, assumptions rotting — named,
with actions), `static_regression`, `regressing`,
`no_improvement_yet`, `insufficient_history`. Every verdict carries
reasons and next actions.

`velocity_from_ladder_entries()` adapts capability-ladder ledger
entries duck-typed (no upward import), using mission count as the
difficulty proxy; claim level passes through — velocity never raises
the claim ceiling.

## Wiring
Exports + facade methods on `AnticipationDepartment`
(`generate_curriculum`, `curriculum_cycle`, `evaluate_change`,
`simulate_rollback`) and `TechRadarDepartment`
(`evolution_velocity`, `velocity_from_ladder`). Layering unchanged:
anticipation imports only its own package; tech_radar's new module
imports only `.velocity`. Integrator seams left open, by design:
runtime feeding real ladder entries + foresight scores into velocity,
and routing self-proposed changes through the gate before apply.

## Tests
`tests/test_wave36_anticipation.py` — 24 tests: curriculum coverage/
tiers/determinism/novelty/allocation/split discipline, cycle delta,
rollback exactness at every failure point + permanent-failure
residuals, all six gate checks incl. canary/override/irreversible,
velocity verdicts/eased-vs-hardened/decaying/acceleration/
departments/ladder adapter. Wave-17 anticipation + tech-radar suites
still green alongside (53 passed total in the combined run).
