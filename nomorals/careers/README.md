# careers department

Complete corporation: specialists registry, parallel lanes
(owner-unlimited override, profile-aware sizing, capability never
designs down), durable state with atomic saves + backup recovery,
metrics/health, true-label department learning (success / errored /
denied — permission never success), QA gate and standalone proof.

- Standalone: `python -m nomorals.careers demo|doctor|health|json`
  plus the full verb surface (see `nomorals/careers/tools.py` ACTIONS).
- Tools (coordinator registers `nomorals.careers.tools.register`):
  `careers` domain verbs + `careers_department` corporation verbs.
- Hermetic proof: no network, no credentials, isolated NM_HOME.

## Wave-14 completion

- Round-trip fidelity: export → import preserves id, stage history,
  notes, CV reference, next action and timestamps; `import_csv`
  pairs with `export_csv`.
- `merge_duplicates(keep, merge)` — histories interleave, notes
  union, furthest stage wins, merge noted; owner names both rows.
- `reopen(ref)` — a closed application retries as a NEW row linked
  to its predecessor; the closed outcome stays a fact.
- Analytics: shard-parallel results are exact (time-in-stage
  medians from merged duration samples, identical to serial);
  `cohort_analytics` monthly trend view.
- Store reads are fingerprint-cached (mtime+size): board/funnel/
  doctor no longer re-parse the whole file per call; external
  writes invalidate. Lanes are real PriorityLaneExecutor lanes
  (per-key FIFO, reserved owner lane, aging, backpressure;
  `NM_CAREERS_WORKERS`, `0` = unlimited).
