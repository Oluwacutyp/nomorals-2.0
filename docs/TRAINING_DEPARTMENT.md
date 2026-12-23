# Training department (wave 9)

The self-improvement spine as a complete corporation:
`nomorals/training/department.py` composes every training module
(specialist registry, priority lanes with reserved owner lane,
department learning with true labels, health/doctor/QA, standalone
proof). Standalone: `python -m nomorals.training.department
health|qa|self-test|speed-proof|fairness|learning|metrics|doctor`.

## Promotion honesty (the spine)

- Held-out evidence only: `build_gate_scores` marks train-loss-only
  scores `verified: False`; `TrainingRegistry.evaluate` refuses to
  pass them. Non-finite/negative/out-of-range/bool signals are
  dropped with recorded reasons, never blended.
- Empty batteries score `None`/unverified (golden, multiturn, judge,
  pairwise). Judge means divide by the WHOLE battery — crashes score
  0, they no longer inflate the mean. Pairwise verdict parsing is
  strict ("Both are good" is a tie, not a B win); judge errors are
  unscored rows, excluded from win rates and reported.
- Multiturn criteria judge the follow-up answer alone (echoing the
  needle in turn one no longer passes the memory check).
- Wilson intervals + eval fingerprints travel with gate scores, so a
  promotion record proves which battery judged it and how wide the
  uncertainty is. `contamination_report` flags eval prompts present
  in training text (feedback-loop guard; reports, never filters).
- Registry: self-challenge (challenger == live champion) refused
  without overwriting champion scores; settled runs cannot be
  re-completed/retro-failed/promoted; demote of a full promotion
  with nothing displaced deactivates the model (no phantom
  rollback); shadow/canary demote never reactivates a stale model;
  approval is recorded as `permission`, never success.
- Preference gate rejects train/held-out contamination (shared pair
  ids or prompts); held-out split groups by prompt chronologically.
- Distillation `periodic_distill` splits prompt-grouped held-out,
  trains on train only, gates on eval loss via `build_gate_scores`;
  `provenance_report` audits teacher/source mix and self-taught
  share. Pair identity includes context.
- Continual: shrink applies to the whole adapter vector; fixed
  harness scorer errors make the candidate unverified and rejected.

## Speed (no slow queues, fast never design-down)

- Eval batteries grade in parallel lanes (order preserved;
  `workers=1` serial, `NM_TRAINING_EVAL_WORKERS` owner pin unlimited).
  `grade_battery` runs golden+Yoruba+multiturn(+judge) concurrently.
- Dedupe/leakage are banded-LSH exact (same kept/leaked sets as the
  old O(n²) scans, near-linear); simhash is SWAR-counter based with
  a token cache (~6x on 4k rows, identical fingerprints).
- `group_split` keeps near-duplicate clusters on one side, so
  `prepare` output is leakage-clean by construction. `prepare` no
  longer mutates the caller's examples.

## Surface spec (for registry/cmdline wiring — not edited here)

- Tool: `training_department` (`nomorals.training.TRAINING_TOOL_SPEC`),
  entrypoint `run_training_department(action)`; actions: status,
  health, doctor, metrics, learning, qa, self-test, demo,
  speed-proof, fairness, specialists, capabilities.
- Env: `NM_TRAINING_WORKERS`, `NM_TRAINING_WORKERS_OWNER_RESERVE`,
  `NM_TRAINING_EVAL_WORKERS`, `NM_TRAINING_LEARNING=off` (owner only).
- Learning department name: `training`.
