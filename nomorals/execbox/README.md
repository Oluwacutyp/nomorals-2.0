# execbox — the execution department

Run code in many languages, safely, with real output — as a complete
corporation, not one flat module.

## Surface

- Python API: `from nomorals.execbox import CodeRunner` —
  `run(code, lang=, timeout=, stdin=, args=, env=)`, `run_many(jobs, workers=)`
  (parallel batch lanes, per-key ordered, error-isolated),
  `run_until_green(...)` (CI repair loop), `run_project_until_green(path)`
  (whole-project test-suite green criteria: pytest/unittest/npm/
  go/cargo/make/mvn/gradle), `languages()`,
  `detect_language()`, `execbox_health()`, `metrics()`,
  `learning_stats()`, `qa_self_check()`, `self_proof()`.
- Tool: `run_code` with actions `run | until_green | languages | detect |
  batch | report | health | metrics`.
- CLI / standalone: `python -m nomorals.execbox
  [demo|doctor|health|json|languages]`.

## Specialists

Language registry + detection (33 languages, cached probing),
sandboxed runner pipeline (bwrap → unshare → rlimit, network off by
default, L2 only through an egress token, stdin via pipe never
interpolated), repair loop, project green criteria, batch lanes,
metrics/learning, tool surface, corporation organ
(`department.py`: specialists registry, lane sizing, QA, proof),
and the evidence department (`evidence/`: durable run journal
with replay specs, pytest/unittest/JUnit/go/cargo/coverage report
parsers, content-addressed compile cache with LRU/TTL).

## Speed / lanes

Single owner runs execute immediately on the caller's lane — never
queued behind a batch. Batches fan out on parallel lanes sized by
the profile-aware runtime tune; `NM_EXECBOX_WORKERS` / `workers=`
is an unlimited owner override (`0` = sized to the work). Capability
is invariant across profiles: same languages, sandbox and repair
loop everywhere; only lane width adapts.

## Learning

Every run, batch, repair loop and project verdict records success
AND failure under its true label into
`core.department_learning.record_outcome("execbox", ...)`;
`learning_stats()` consumes stats + evolution targets back.
Fail-open: learning never breaks execution.

## State

Run workdirs are durable sandbox session dirs with harvested output
files; the learning ledger is the shared `$NM_HOME/department_learning`
journal+snapshot store (recovery on corrupt lines). No parallel store.

Truly free: nothing filters or moralises the owner's code; isolation,
timeouts and egress tokens are reliability/owner control, and every
limit is owner-overridable.


Owner caps (0 = unlimited on each): `NM_EXECBOX_WORKERS` lane width,
`NM_EXECBOX_MAX_TIMEOUT`, `NM_EXECBOX_MAX_OUTPUT` (resolved live),
`NM_EXECBOX_MAX_ROUNDS`, `NM_EXECBOX_MAX_FILES` harvest scan bound.
Explicit `env=` passes deny-only (PATH/HOME/TMPDIR and LD_/DYLD_/
PYTHON* injection keys stay scrubbed); ambient env is never inherited.
