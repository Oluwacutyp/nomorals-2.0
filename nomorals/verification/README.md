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
  [demo|doctor|health|json|metrics|learning|specialists|gaps|ledger]`;
  `nm verify-matrix
  [summary|list|domain|record|gaps]`.

## Specialists
One module per sub-department: `records.py` (rows/charter),
`domains.py` (registry incl. built-in replacement, weights),
`intake.py` (seeding specialists), `ledger.py` (durable store,
export/import), `qa.py` (evidence QA), `direction.py`
(summary/gaps/query/diff), `report.py` (human/markdown/csv),
`matrix.py` (pipeline assembly + overlay), `department.py`
(corporation).

## Pipeline / lanes
Intake specialists (llm, voice, media, bridge, tools, plus
owner-registered domains) run on parallel lanes, order preserved,
one specialist's crash becomes an honest `unknown` row, and a lane
failure reruns only the missing domains. Seeds cache on
source-file signatures with deep-copy isolation. Lane width is
profile-aware with an unlimited owner override
(`NM_VERIFICATION_WORKERS`, 0 = sized to the work); capability is
invariant across profiles.

## State / recovery
The ledger (`$NM_HOME/verification/ledger.json`, schema v2) is
locked (per-path thread lock + flock), atomic and fsynced; a
corrupt or future-schema ledger blocks appends instead of being
emptied. `compact_ledger` keeps the latest entry per capability
(by `recorded_at`) after writing a full backup; export/import
moves the ledger with dedupe. The overlay refuses hand-edited
verified marks without a passed check + evidence, and the latest
`recorded_at` wins over file order. Verified marks go stale after
`NM_VERIFICATION_STALE_DAYS` (default 90, 0 = never) and re-enter
the gap ranking; future/unparseable verification dates are
demoted by Evidence QA.

## Learning
Recorded checks (passed = success, failed = errored), matrix builds,
seeder failures and domain registrations record into
`core.department_learning.record_outcome("verification", ...)` under
true labels; `learning_stats()` consumes stats + evolution targets.
Nothing is auto-marked verified; the owner records what was run.
