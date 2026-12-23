# learning — the universal always-learning department

The system teaching itself, as a complete corporation: RESEARCH →
EXTRACT → IMPLEMENT → VERIFY → RECORD. A skill that cannot run is
NOT learned — the learner refuses to claim it and records the
refusal. No fixed topic list, no caps by default (0 = unlimited).

## Composition (one system, no parallel truth)

- `nomorals.learn` is human tutoring (teaching the owner) — a
  different department. This department is system self-learning.
- Learned skills feed the cognition living-learning spine
  (`learner.feed_to_spine`: journal + strategy promotion), so the
  brain consumes them live via `digest_for_brain`.
- Department outcomes feed `core.department_learning` (success and
  failure, true labels); `learning_stats()` consumes stats +
  evolution targets back.

## Surface

- Python API: `from nomorals.learning import register_module,
  UniversalLearner, get_learner, run_learning_tick` plus lazy
  department names `teach, teach_many, LearningPipeline,
  department_status, doctor, health, learning_stats, metrics,
  qa_self_check, self_test, speed_proof, capability_matrix`.
- Chat: `/learn system status|skills|teach|tick|modules|reverify`
  (owner-only, `surface.control_system`).
- Tool: `learning_department` (`health|metrics|learning|qa`);
  wider actions in `department.TOOL_SPEC` dispatch via
  `run_learning_department`.
- CLI / standalone: `python -m nomorals.learning
  [doctor|capabilities|teach AREA|batch|stats|self-test|demo|
  speed-proof|status|qa]` — synthetic sources unless `--live`.

## Specialists

Config, research (parallel discovery + fetch), extraction,
learner (implement/verify/record + spine feeding), skill registry
(atomic upserts, counts, frontier rotation, reverify demotion),
tick/frontier picker, surface, demo plug-in, pipeline,
learning/QA. The registry in `department.py` covers every module;
QA verifies capability ownership and module coverage.

## Speed / lanes

Teach passes fan out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent areas in
parallel, per-key FIFO, reserved owner-interactive lane, aging,
backpressure. Inside a pass, research queries/fetches and
technique verify/record also run in parallel.
`NM_LEARNING_WORKERS` / `NM_LEARNING_OWNER_RESERVE` /
`NM_LEARN_WORKERS` / `NM_LEARN_RESEARCH_WORKERS` are unlimited
owner overrides. Capability is invariant across profiles — only
lane width adapts.

## Learning

Every outcome records into
`core.department_learning.record_outcome("learning", ...)` under
its true label (errored=failure, denied=access-path, stale=
failure, permission never success), fail-open. Owner can disable
with `NM_LEARNING_DEPT_LEARNING=off`.

Truly free: nothing filters what the owner teaches the system;
controls are owner sovereignty, reliability and proof-before-claim.
