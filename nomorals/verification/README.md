# verification — the capability verification matrix department

What is proven, what is not, honestly. Seeded only from real repo
sources; upgraded only by recorded checks with evidence; Evidence QA
demotes any verified mark that cannot show its evidence.

## Surface
- `from nomorals.verification import build_matrix, seed_rows, gaps,
  record_verification, query_rows, diff_matrices, ledger_history,
  ledger_stats, compact_ledger, register_domain, health,
  qa_self_check, self_proof`
- CLI / standalone: `python -m nomorals.verification
  [demo|doctor|health|json]`; `nm verify-matrix
  [summary|list|domain|record|gaps]`.

## Pipeline / lanes
Intake specialists (llm, voice, media, bridge, tools, plus
owner-registered domains) run on parallel lanes, order preserved,
one specialist's crash becomes an honest `unknown` row. Seeds cache
on source-file signatures. Lane width is profile-aware with an
unlimited owner override (`NM_VERIFICATION_WORKERS`, 0 = sized to
the work); capability is invariant across profiles.

## State / recovery
The ledger (`$NM_HOME/verification/ledger.json`, schema v2) is
locked (thread + flock), atomic and fsynced; a corrupt ledger blocks
appends instead of being emptied. `compact_ledger` keeps the latest
entry per capability after writing a full backup. Verified marks go
stale after `NM_VERIFICATION_STALE_DAYS` (default 90, 0 = never) and
re-enter the gap ranking; future/unparseable verification dates are
demoted by Evidence QA.

## Learning
Recorded checks (passed = success, failed = errored), matrix builds,
seeder failures and domain registrations record into
`core.department_learning.record_outcome("verification", ...)` under
true labels; `learning_stats()` consumes stats + evolution targets.
Nothing is auto-marked verified; the owner records what was run.
