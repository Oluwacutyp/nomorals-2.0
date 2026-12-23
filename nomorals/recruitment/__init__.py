"""Recruitment — the recruiter's organ (B42).

Devon recruits for vacancies: each vacancy is an independent job
with its own candidate queue, its own scraper, its own stats and
its own CV flow.  The complement of :mod:`nomorals.careers` (the
owner's own job hunt) — this package is the hiring side, the
Jobilate recruiter's domain built as Devon's own module, not a
wrapper around the separate recruiter bot.

The complete corporation, specialist by specialist:

* :mod:`nomorals.recruitment.store` — durable vacancy + candidate
  registry: pipeline stages, batch intake (dedupe index, parallel
  tiering, one save), signature-cached reads, funnel/stats in one
  pass, audit ledger, backup/restore, corruption recovery;
* :mod:`nomorals.recruitment.tiering` — the tiering rules, pure
  functions in code (CV + skills + experience + contact + location,
  skill-alias canonicalisation, explainable breakdowns);
* :mod:`nomorals.recruitment.scraper` — per-vacancy fetcher (JSON
  feeds + applicant pages through the house HttpClient seam) with
  retry/backoff, and ``scrape_all`` fanning vacancies across
  parallel lanes so no source queues behind another;
* :mod:`nomorals.recruitment.surface` — the /status board, vacancy
  views, shortlist and funnel renders over the store;
* :mod:`nomorals.recruitment.operations` — QA/integrity checks in
  parallel lanes, health/doctor, named repairs, metrics, and the
  standalone self-test (``python -m nomorals.recruitment``);
* :mod:`nomorals.recruitment.learning` — success AND failure
  outcomes into the shared department-learning contract
  (lazy/optional, fail-open, owner off-switch).
"""

from __future__ import annotations

from .learning import department_learning_stats
from .operations import doctor, health, integrity_report, metrics, repair
from .scraper import extract_candidates, scrape_all, scrape_vacancy
from .store import (
    PIPELINE_STAGES,
    VACANCY_STATUSES,
    Candidate,
    RecruitmentError,
    RecruitmentStore,
    Vacancy,
    recruitment_path,
)
from .tiering import (
    TierResult,
    explain_candidate,
    score_candidate,
    tier_candidate,
)

__all__ = [
    "PIPELINE_STAGES",
    "VACANCY_STATUSES",
    "Candidate",
    "RecruitmentError",
    "RecruitmentStore",
    "TierResult",
    "Vacancy",
    "department_learning_stats",
    "doctor",
    "explain_candidate",
    "extract_candidates",
    "health",
    "integrity_report",
    "metrics",
    "recruitment_path",
    "repair",
    "score_candidate",
    "scrape_all",
    "scrape_vacancy",
    "tier_candidate",
]
