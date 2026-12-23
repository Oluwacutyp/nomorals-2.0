# Learn department (wave 9)

The teaching corporation: `nomorals/learn/department.py` composes
tutor/mastery, FSRS flashcards, WAEC/JAMB curriculum/exam/plans,
Ekiti dialect, genetics bench, JAMB product, questions, chat, jobs
(specialist registry, priority lanes with reserved owner lane,
department learning with true labels, health/doctor/QA, standalone
proof). Standalone: `python -m nomorals.learn.department
health|qa|self-test|speed-proof|fairness|learning|metrics|doctor`.

## Real gaps fixed

- WAEC grades: fractional marks land in the correct band (74.5 = B2;
  the old integer bands fell through to F9), out-of-range clamps,
  NaN = F9.
- Numeric diagnosis compares numbers, not digit-token sets
  ("4.2" ≠ "42", "-5" ≠ "5"), with unit/word-content check.
- State dirs are `NM_HOME`-aware (sessions, notebooks, courses,
  plans) — isolated homes no longer leak into `~/.nomorals`.
- Course lessons fill in parallel lanes (order preserved;
  `NM_LEARN_WORKERS` owner pin, `workers=1` serial).
- Mistake notebook: same mistake recorded twice is one card;
  saves are atomic; `due_cards(limit<=0)` means all due.
- Mastery: empty skill list is safe, BKT params clamp to [0,1],
  half-life growth caps (~10y, no inf/NaN), persisted state sanitised.
- ExamSim: options beyond D (E, F, …) grade correctly; choosing a
  negated option text earns no substring partial credit.
- Study plans reject past exam dates / non-positive minutes instead
  of returning empty sessions; syllabus coverage matches codes
  segment-exactly ("1.1" does not cover "11.1") and reports
  `pct: None, verified: False` when there is no syllabus to cover.
- FSRS weights/retention validated finite.

## Surface spec (for registry/cmdline wiring — not edited here)

- Tool: `learn_department` (`nomorals.learn.LEARN_TOOL_SPEC`),
  entrypoint `run_learn_department(action)`; actions: status,
  health, doctor, metrics, learning, qa, self-test, demo,
  speed-proof, fairness, specialists, capabilities.
- Env: `NM_LEARN_WORKERS`, `NM_LEARN_WORKERS_OWNER_RESERVE`,
  `NM_LEARN_LEARNING=off` (owner only).
- Learning department name: `learn`. `build_course` records outcomes.
