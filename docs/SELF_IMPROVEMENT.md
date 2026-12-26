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
| experiments | `nomorals.self_improvement.experiments.registry` | durable experiment/run lineage, champion/challenger, honest unverified |
| search | `nomorals.self_improvement.experiments.search` | hyperparameter grid/random/refine/successive-halving, parallel lanes, explicit budget |
| regression | `nomorals.self_improvement.experiments.regression` | golden-case forgetting guard, canary promote/hold/rollback |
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

## Wave 12 hardening (`self_improvement`)

- Resume legs drive on parallel lanes with per-mission job clones;
  every claim is released even if one mission raises (no leaked
  in-flight starvation), every result is reported (`resumed`), and
  owner force can be supplied fresh on `resume`/`resume_all`
  (per-call, cleared afterwards, never sticky, token never persisted).
- Evaluate reuse still runs deep-eval when its evidence is missing
  (crash between gate persistence and deep-eval can no longer skip
  the blocking leg); deep-eval evidence computes concurrently with
  golden grading. Retraining invalidates stale gate/deep-eval
  verdicts; measured training failures mark the run failed.
- Evolution brief merge keys on (kind, name, shape, department) —
  same-kind targets no longer collapse — with a per-source timeout
  (`NM_SELF_IMPROVEMENT_BRIEF_TIMEOUT_S`, `0` = unlimited) so a hung
  source cannot starve training.
- Metrics are durable (atomic snapshot under
  `$NM_HOME/self_improvement/`, recovered on restart) and
  label-aware: pending/denied/permission count as neither success
  nor failure. Force-promotion records as `permission`, never
  success; refused force records as `denied`.

## Parity surface (wave 264)

`GET/POST /v1/devon/self-improvement`,
`python -m nomorals.self_improvement <action>` and plain
`self improvement <verb>` delegate to
`nomorals.self_improvement.query` — catalog reads paged and
create-nothing (counts only), scoped reads/writes POST-only
behind tenant+owner, garbage/`"false"`/falsy-zero types named
(workers 0 / brief timeout 0 = unlimited), deep-eval without a
responder honest UNVERIFIED, symlinked/corrupt metrics store
refused/unavailable and never emptied (scoped `store` names the
damage). The department brain tool delegates query reads only.

Tests: `tests/test_self_improvement_query.py` (wave 264) plus
the wave-5 / wave-14 self-improvement suites.
