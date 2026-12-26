# Anticipatory Cognition (wave 17, builder L)

Stephanie's standard: autonomous means a super-genius rehearsing every
scenario, *even unlikely ones*, before acting — not defined-step rules.
And: "an error intelligence that's not intelligent is the worst."
This department is that rehearsal, plus the causal error intelligence
and predictive self-heal it feeds.

Public-first multi-tenant is assumed throughout: Stephanie is not in
every group; group owners/admins are principals *per group*; strangers
exist; tenant isolation is an invariant scenarios can break.

## Anticipation (`nomorals/anticipation/`, imports core only)

- `world.py` — world/causal model: entities, causal edges (learned,
  reinforced by evidence), core invariants (exactly-once visible,
  tenant isolation, privacy, identity attribution, no silent loss,
  liveness-by-progress, reversibility, owner sovereignty...).
  `predict_effects` propagates causes and shows the causal path.
  `ActionSpec` derives traits generatively from description +
  structure (fan-out, multi-tenant, assumes-artifact, ...).
- `scenarios.py` — generative combinators, not a checklist:
  27 failure mechanisms × 12 perturbation dimensions (actor, surface,
  state, timing, identity, privacy, duplication, partial failure,
  ordering, resource, trust, tenant) × counterfactual flips ×
  pairwise mechanism compositions. Budgeted, deterministic-seeded,
  risk-ranked, mechanism-diverse ordering, dimension-value coverage
  guaranteed, and an *unlikely tail* (low likelihood, high impact)
  deliberately retained. Every scenario carries its causal story,
  broken invariants, detection probe, and prepared mitigation.
- `engine.py` — `AnticipationEngine.pre_mortem(action)` /
  `deploy_pre_mortem(...)`: verdict `proceed` /
  `proceed_with_guards` / `hold` (hold only for an unmitigated
  catastrophic scenario, named specifically — nothing cages Devon).
  `simulate_idle(...)` is a cooperative generator labelled
  `speculative`/`evals` for the farm's `submit_idle`;
  `submit_simulation(farm, action)` duck-types the farm idle API.
  Incidents learned adjust mechanism priors.
- `curriculum.py` — red-team curriculum: lived incidents generalised
  to classes (double-send ×4 surfaces → duplication/fan-out; silent
  members → silent audience; journal missing → assumed artifact;
  wedged terminal → alive-but-unresponsive). Held-out foresight eval
  scores recall / top-10 recall / mean rank before vs after teaching.

Measured (held-out, tight 40-scenario real-time budget, 10 cases):
recall 1.00 before and after; top-10 recall 1.00/1.00; mean rank of
the true mechanism 3.1 → 3.0 after curriculum. At large budgets recall
saturates — learning's proof is at tight budgets. A representative
multi-tenant fan-out pre-mortem rehearses ~193 scenarios across 20
mechanisms × 14 dimensions, incl. 13 unlikely-but-severe, 10
counterfactuals, 20 compositions.

## Error intelligence (`nomorals/core/error_intelligence.py`)

Observe/cluster → causal hypotheses → safe discriminating probes →
root-fix proposal/apply seam → verify → learn the case.

- `extract_remedy(message)`: a remedy stated in the error ("run X",
  "set VAR=...", "pip install...", "recalibrate...") is extracted and
  repeated verbatim — never buried under a generic suggestion.
- `build_investigation(exc)`: ranked causal hypotheses (shapes of how
  systems fail, priors moved by message/chain/recurrence evidence) +
  probes ordered by information gain; each hypothesis predicts probe
  outcomes, `record_probe_result` updates posteriors.
- `ErrorIntelligence.investigate / run_probes / propose_fix /
  apply_fix / cluster`; `analyze()` attaches `investigation` +
  `remedy` to every unknown analysis. **Unknown never gets "check the
  logs" or a bare escalation** — it gets a plan with evidence.
- Facade completed: `related_errors` populated from clustering,
  `heal(subsystem)` returns a wired executor, `system_health()`.

## Self-heal

- `nomorals/core/selfheal.py` — `PredictiveHealer`:
  `predict_drift` (slope + fit-confidence + ETA) → `simulate`
  interventions (expected capability gain, learned success rates) →
  choose → act within the autonomy seam (`max_autonomy` / approver)
  → verify by capability probe → **roll back if worse** → learn.
  `restart_loop` / `quarantine` / `suppress` are refused as heals,
  with the reason named: containment is not healing, fix the root.
- `nomorals/core/self_heal.py` — source repair now snapshots before
  surgery and rolls back when re-probe verification fails
  (`rolled_back` on the result); no-safe-fix failures return a causal
  investigation instead of a dead end
  (`investigate_command_failure`).

## Wiring for the integrator

1. Add `anticipation` to LAYERS (imports `nomorals.core` only —
   `core.lanes.IDLE_CATEGORIES` for the idle label contract).
2. Call `AnticipationDepartment().pre_mortem(action)` before
   user-visible fan-outs, deploys, and irreversible actions; pass
   `guards_in_place=[...]` for mechanisms already mitigated.
3. Feed idle slices: `engine.submit_simulation(farm, action)` on the
   VirtualCPUFarm / department pool (`speculative` category).
4. On any live incident: `engine.learn_incident(mechanism, detail=...)`
   and persist `engine.priors()` / `import_priors(...)`.
5. Error surfaces: render `analysis.investigation` / `analysis.remedy`
   (already in `to_dict`, `to_user_message`, `escalation_message`).
6. Drift watchers: hand `PredictiveHealer` signal samples +
   interventions + a capability probe; it will not restart-loop.

Proof: `tests/test_wave17_anticipation.py` (16 tests, seeded novel
faults not in any rule) + adjacent error/self-heal suites green.

## Wave 19: idle scheduling entrypoints

`anticipation/idle.py` + `AnticipationDepartment.idle_schedule() /
submit_idle_cycle(farm) / register_idle(scheduler, farm)` (also on
the engine): labelled, cooperative, preemptible specs — speculative
simulation of likely actions (900s), evals foresight scoring
(3600s), cache-warming pre-mortems (1800s), learning curriculum
refresh (86400s). Scheduler callbacks only submit to the farm idle
lane; abandoning a generator mid-cycle is a clean preemption.
Detail: `git history`.

## Parity surface (wave 265)

`GET/POST /v1/devon/anticipation`,
`python -m nomorals.anticipation <action>` and plain
`anticipation <verb>` delegate to `nomorals.anticipation.query` —
catalog reads paged and create-nothing (counts only), scoped
reads/writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named (budget 0 =
owner-unlimited rehearsal, weight 0 honoured), guard-claim status
derived at read time and `proven` never minted without the wiring
leg + live proof, symlinked/corrupt proof store
refused/unavailable and never emptied or quarantined (scoped
`store` names the damage). No brain-tool surface exists for this
organ; none was invented.

Tests: `tests/test_anticipation_query.py` (wave 265) plus the
wave-17/36/37/38/60 anticipation suites.

## Autonomy parity surface (wave 271)

`GET/POST /v1/devon/autonomy`, `python -m nomorals.autonomy
<action>`, new `nm autonomy` verbs (legacy status/tick/report/
on/off/budget/ledger shapes preserved) and the existing
`autonomy_department` brain tool (reads only; writes named, never
faked) delegate to `nomorals.autonomy.query` — catalog reads
paged and create-nothing (counts only), why/preemption/usage
content, rhythm/budget/interruption evaluations and writes
POST-only behind tenant+owner, garbage/`"false"`/bare-string/
falsy-zero types named (ceiling 0 = unlimited, now/ts/urgency 0
honoured, unknown priorities named never laundered to
scheduled), absolute path/tenant/filter identity stripped,
symlinked/corrupt why/preemption/usage stores
refused/unavailable for writes and never emptied, quarantined or
overwritten (scoped `store` names the damage; corrupt lines are
counted in the organ itself). Evaluations are labelled
owner-supplied-parameter verdicts, never live-state claims.

Tests: `tests/test_autonomy_query.py` (wave 271) plus the
autonomy department/rhythm/usage/why suites.
