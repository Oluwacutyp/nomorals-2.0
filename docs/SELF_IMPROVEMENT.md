# Self-Improvement Department (`self_improvement`)

The `self_improvement` department is the autonomous training
corporation: it consumes what the system has learned, trains,
evaluates honestly, and promotes only on evidence — with the
owner's force always preserved.

## Specialists (`self_improvement` pipeline)

| Specialist | Module | Responsibility |
|---|---|---|
| pipeline | `nomorals.self_improvement.pipeline` | crash-resumable collect/curate/train/evaluate/promote mission, claim lock, supervision |
| collect | `nomorals.training.collect` | harvest corpus; evolution brief recorded first |
| curate | `nomorals.training.dataset` | train/eval split, dataset registry |
| train | `nomorals.training.backends` | native/external backends, artifact reuse |
| evaluate | `nomorals.training.evaluate` | golden battery, regression gate, deep-eval evidence |
| promote | `nomorals.training.registry` | promotion gate, staged rollout, owner force with audit, demote |
| failure_digest | `nomorals.cognition.failure_digest` | ranked failure-learning targets consumed by every run |
| department_learning | `nomorals.core.department_learning` | shared success+failure outcome ledger into evolution |
| deep_eval | `nomorals.agents.deep_eval` | deeper capability/freedom gate, verified/unverified evidence |
| corporation | `nomorals.self_improvement.department` | specialists, evolution brief, metrics, health, QA, proof |

Pipeline: evolution_brief → collect → curate → train → evaluate →
promote → learning → qa.

## Evolution consumption (`self_improvement`)

Every run records an evolution brief into mission state at collect
time: `failure_digest` targets, `department_learning` weakest
departments/targets and `deep_eval` status, consumed in parallel
lanes and merged on one priority ruler, sources tagged. A missing
source is reported, never invented.

## Honest verified / unverified (`self_improvement`)

- Measured deep-eval regression/below-bar: `verified=True,
  ok=False` — blocks promotion, recorded on the run.
- No responder, mock/machinery, partial run: `verified=False`
  UNVERIFIED — recorded as such, never as verification, never
  blocking.
- Promotion without deep-eval evidence: `promoted_unverified`.
- Policy/in-flight skip: `pending`, never success.
- Owner force: `forced`, audited by the registry, never
  relabelled verified. `run(owner_force_promote=True, approver=…,
  reason=…, confirmation_token=…)`; token in memory only.

## Speed (`self_improvement`)

Evolution sources consume concurrently; lane width is
profile-aware (runtime tune) with unlimited owner override
`NM_SELF_IMPROVEMENT_WORKERS` (`0` = unlimited). Capability is
invariant across profiles. Pipeline stages are dependency-ordered
and stay sequential — speed never means design down.

## Learning (`self_improvement`)

Success AND failure record into `core.department_learning` under
true labels (errored=failure, denied=access, stale=failure,
permission/force never success), feeding living-learning,
failure-digest and evolution targets.

## Standalone proof (`self_improvement`)

```bash
python -m nomorals.self_improvement demo    # full native pipeline proof
python -m nomorals.self_improvement doctor  # QA + health
python -m nomorals.self_improvement health
python -m nomorals.self_improvement json
```

Demo runs QA (verified/unverified discrimination, owner force),
the evolution brief, and a complete native
collect→curate→train→evaluate→promote run in an isolated temp
home — no credentials, no network.
