# Recruitment department

The hiring side: per-vacancy independent jobs, each with its own
candidate queue, scraper, stats and CV flow — run as a complete
corporation of specialists composing into one system.

## Departments (modules)

| Module | Department | Contract |
|---|---|---|
| `store.py` | State / pipeline | Atomic JSON store, thread + cross-process lock, signature-cached reads, batch intake (dedupe index + parallel tiering + one save), pipeline stages (intake→screening→shortlisted→interview→offer→hired / rejected / withdrawn), notes, funnel, audit, backup/restore, `.bak` corruption recovery |
| `tiering.py` | Scoring | Pure rules (CV/skills/experience/contact/location), skill-alias canonicalisation (JS=JavaScript…), explainable breakdowns, hard rules stated in reasons |
| `scraper.py` | Sourcing | JSON/HTML extraction, retry with exponential backoff, `scrape_all` parallel lanes per vacancy, failure isolation, honest failure stamping |
| `surface.py` | Presentation | Status board (one-pass stats), vacancy views, shortlist, funnel/health renders, ref resolution |
| `operations.py` | QA / metrics / recovery | Parallel integrity checks (orphans, duplicates, stale scrapes, deadline risk), health/doctor, named repairs, standalone self-test |
| `learning.py` | Learning / evolution | Success AND failure outcomes into `core.department_learning` (lazy/optional, fail-open, owner off-switch) |

## Surfaces

- Brain tool: `recruit` (`nomorals/tools/recruitment.py`) — status/
  list/add/scrape/candidate/tier plus scrape-all, pipeline stage
  moves, notes, update/remove, search/shortlist/funnel, health/
  doctor/integrity, retier, export/backup, audit, learning.
- Standalone: `python -m nomorals.recruitment self-test|health|
  doctor|integrity|metrics|funnel [--home DIR]`.

## Speed / starvation

Vacancy scrapes, batch tiering, re-tiering and QA checks run in
parallel priority lanes (per-key FIFO, owner-interactive reserve,
aging, backpressure) sized by the runtime tune /
`NM_RECRUITMENT_WORKERS`. Reads are signature-cached; stats/funnel
are one pass for all vacancies. Profile sizing adapts scheduling
width only — every stage and check always runs (capability
invariant).

## Owner sovereignty

No moral filtering, no artificial gates: any candidate can move to
any stage (including back from hired/rejected), audit cap is
owner-tunable (`NM_RECRUITMENT_AUDIT_MAX`, 0 = unlimited), learning
recording can be switched off (`NM_DEPARTMENT_LEARNING=0`), repairs
only run when explicitly requested and are named + audited.
