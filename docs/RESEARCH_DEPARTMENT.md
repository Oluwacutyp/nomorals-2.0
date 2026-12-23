# Research department (wave 9)

The evidence corporation: `nomorals/research/department.py` composes
pipeline/deep-research, scheduler, citations, consensus, extraction,
screening, paper graph/reader/records, grounded answers, dev
answers, autonomy, costs (specialist registry, priority lanes with
reserved owner lane, department learning with true labels,
health/doctor/QA, standalone proof). Standalone:
`python -m nomorals.research.department
health|qa|self-test|speed-proof|fairness|learning|metrics|doctor`.

## Real gaps fixed

- Scheduler `run_due` runs due jobs in parallel lanes (order
  preserved; `NM_RESEARCH_WORKERS` owner pin, `workers=1` serial) —
  one slow watch no longer starves every other job.
- Budgets: NaN budget refused (it was an infinite budget wearing a
  cap; `inf` remains the owner's explicit unlimited), negative/NaN
  charges and refunds refused, true-up refunds un-latch exhaustion
  when spend drops back under budget (deadline latch stays).
- Domain normalisation strips exactly one `www.` label:
  wikipedia.org no longer files source-quality evidence under
  "ikipedia.org"; per-URL and rerank lookups share one function.
- Screening keywords match on word boundaries ("cat" does not
  exclude education papers), empty keywords match nothing (they
  excluded the whole corpus), inverted year windows raise, large
  sets screen in parallel lanes.
- Stores are `NM_HOME`-aware (dev answers, extraction, paper
  reader/records) instead of hardcoding `~/.nomorals`.
- Scheduled job outcomes record department learning (true labels).

## Surface spec (for registry/cmdline wiring — not edited here)

- Tool: `research_department` (`nomorals.research.RESEARCH_TOOL_SPEC`),
  entrypoint `run_research_department(action)`; actions: status,
  health, doctor, metrics, learning, qa, self-test, demo,
  speed-proof, fairness, specialists, capabilities.
- Env: `NM_RESEARCH_WORKERS`, `NM_RESEARCH_WORKERS_OWNER_RESERVE`,
  `NM_RESEARCH_LEARNING=off` (owner only).
- Learning department name: `research`.
