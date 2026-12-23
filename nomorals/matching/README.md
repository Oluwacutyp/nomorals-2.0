# matching department

The complete matching corporation: curated daily picks (scarcity-as-
ritual, MMR diversity, Thompson explore/exploit), two-sided stable
matching and every sibling mechanism (Hospital–Resident capacities,
Irving roommates, top trading cycles, serial dictatorship, Hungarian
assignment), importance-weighted questionnaires with front-loaded
deal-breakers, like/pass feedback that trains future batches — plus
the corporation around the specialists.

- `batches.py` — curation + `DailyBatchStore` (candidates, batches,
  shown, feedback; SQLite WAL / sidecar seam).
- `stable.py` — the mechanisms + blocking-pair verification.
- `questionnaire.py` — preferences, deal-breakers, rankings,
  capacities, satisfaction.
- `chat.py` — the `/match` control (every verb, never raises, every
  outcome true-labelled into department learning).
- `tools.py` — the registered `matching` brain tool delegating to
  `/match`.
- `failures.py` — the honest failure ledger.
- `department.py` — the corporation: `SPECIALISTS` registry, parallel
  pipeline lanes (`match_many` / `score_many` / `explain_many` /
  `verify_many`, keyed per-store lanes for `curate_many` /
  `add_candidates_many` / `feedback_many` with per-key FIFO and an
  owner lane), the durable `CandidateIndex` store (schema, migration,
  token search, duplicates, corrupt quarantine), the durable
  `MatchRunLedger` audit store, metrics/health, recovery
  (retry/backoff, error isolation), department learning (success and
  failure, true labels), QA (`qa_self_check`) and the standalone
  proof. `run_department_action` + `TOOL_SPEC` are the ready
  department tool surface for coordinator wiring.

Standalone: `python -m nomorals.matching [demo|doctor|health|json]`
— isolated temp workspace, no credentials or network, with
serial-vs-parallel multi-group curation and mechanism timing on
identical inputs (results asserted equal, all stable verified).

Owner sovereignty: `NM_MATCHING_WORKERS` overrides lane width
without limit (`0` = unlimited, sized to the work); profile-aware
runtime-tune sizing adapts width only — capability is invariant on
every profile. Deal-breakers are the owner's own stated boundaries.
