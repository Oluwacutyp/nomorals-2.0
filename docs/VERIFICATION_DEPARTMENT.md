# Verification department — complete corporation

The capability verification matrix (`nomorals/verification/`):
what is proven, what is not, honestly. Seeded only from real
repo sources; upgraded only by recorded checks with evidence;
Evidence QA demotes any verified mark that cannot show its
evidence. One module per sub-department:

- **records** (`records.py`) — capability rows, the four charter
  statuses (`verified_live` / `docs_verified` / `unverified` /
  `unknown`), studio org chart.
- **domains** (`domains.py`) — domain registry: built-in five
  plus owner-registered domains without limit, including
  replacing a built-in seeder (the replacement actually runs);
  risk weights and the staleness window.
- **intake** (`intake.py`) — parallel seeding specialists per
  domain (llm STATUS.md x registry agreement, voice/media
  declared tables, bridge binary presence, tools census claim),
  AST-parsed never imported, error isolation, source-signature
  seed cache with deep-copy isolation; lane failures rerun only
  the missing domains.
- **ledger** (`ledger.py`) — durable store under `NM_HOME`:
  locked (per-path thread lock + flock), atomic fsynced
  schema-versioned JSON; verified marks require a passed result
  plus evidence and a non-future date; corrupt/future-schema
  ledgers block appends; history/stats/compaction with backup;
  export/import with dedupe.
- **qa** (`qa.py`) — Evidence QA quality bar: demotes verified
  marks without evidence beyond a source citation, unparseable/
  future dates, off-charter statuses; names duplicate rows and
  unregistered domains; stamps age/stale.
- **direction** (`direction.py`) — summary, gap ranking
  (severity x registered domain weight), query (case-insensitive,
  offset paging), diff (transitions + evidence changes),
  department workload report.
- **report** (`report.py`) — human/markdown/csv rendering,
  missing-key safe.
- **matrix** (`matrix.py`) — pipeline assembly: intake ->
  records overlay -> evidence QA -> direction -> summary. The
  overlay refuses hand-edited verified marks without a passed
  check + evidence, and the latest `recorded_at` wins, not file
  order; ignored entries are counted in the output.
- **department** (`department.py`) — corporation: specialists
  registry, parallel lanes (profile-aware sizing, owner override
  unlimited, capability invariant), metrics/health, department
  learning (true labels), QA, standalone proof.

Standalone: `python -m nomorals.verification
[demo|doctor|health|json|metrics|learning|specialists|gaps|ledger]`.
`nm verify-matrix [summary|list|domain|record|gaps]` is the live
surface. Nothing is auto-marked verified; the owner records what
was run. Tests: `tests/test_verification_matrix.py`,
`tests/test_wave14_verification.py`.
