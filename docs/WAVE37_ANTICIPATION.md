# Wave 37 — Anticipation / self-evolution wiring

Base `703f4f92`. Wave 36 built the organs and named the seams:
*runtime feeding real ladder entries + foresight scores into
velocity, and routing self-proposed changes through the gate
before apply.* `nomorals/anticipation/evolution_loop.py` is
that wiring, one standalone department (`EvolutionLoop`,
`bind_evolution_loop`, facade `AnticipationDepartment.
evolution_loop(...)`).

Layering: anticipation and tech_radar share layer 5, so the
velocity reporter is an injected port — production binds
`tech_radar.velocity_from_ladder_entries`, tests bind the real
function through the port and prove the composition. Unbound
velocity refuses by name; it is never faked locally.

## Gate before apply — the only door

`apply_change` evaluates the six-check gate, journals the
verdict **before** any effect, and:

- `hold` applies nothing, state byte-identical, remediation
  named per failure (Devon iterates, not caged);
- approve journals exact prior values, then applies — rollback
  is restoration (created keys deleted, prior values restored),
  proven exact in tests;
- post-apply invariant probes run for real; a failing (or
  crashing) probe rolls back and journals why;
- owner override applies with failures recorded as failures;
- canary staging executes over the tenant list by fraction
  with a health probe per stage; an abort rolls back every
  already-flipped tenant and names them — partial rollout
  never reads as success.

## Velocity is fed, and acted on

`feed_velocity(ladder_entries)` merges the loop's own dated
foresight samples (recorded every curriculum cycle) into the
reporter; `static_regression` / `regressing` /
`evolving_but_decaying` / `no_improvement_yet` verdicts return
a named `schedule_curriculum_cycle` action — standing still is
regressing, so the verdict schedules work instead of decorating
a report. Claim level passes through; velocity never raises
the claim ceiling.

## Weaknesses propose; the gate decides

`run_cycle` runs the generated curriculum (weakness-targeted),
records the held-out foresight sample, derives
`next_weaknesses`, and turns them into a concrete
`SelfProposedChange` via `propose_teaching_change` —
discriminative by construction (only missed mechanisms, boost
capped at 0.12 per wave-36's measured discrimination law),
carrying held-out evidence, guards and probes. With
`apply_teaching=True` it routes through the same gate as any
self-proposal; with ladder entries riding along, velocity is
re-fed in the same call. The loop loops.

## Tests

`tests/test_wave37_anticipation.py` — 12 tests: hold/approve/
exact rollback, probe-failure rollback, owner override honesty,
canary abort + healthy canary, velocity unbound refusal, real
ladder feeding, static-verdict scheduling, discriminative
proposal, full cycle, department facade. Wave-36 anticipation
suite re-run alongside.

## Owed

Production binding at the runtime call site (live state mapping
+ ladder ledger reader + scheduler registration for the
velocity-triggered cycle), journal persistence across restarts
(in-memory today, named), live foresight samples from real
deployments. Local slices only — not live proof.
