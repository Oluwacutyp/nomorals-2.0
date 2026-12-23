"""Recruitment tool: ``recruit`` — the brain's handle on the
recruitment module.

One tool, action-dispatched, over :mod:`nomorals.recruitment`; the
organ owns the vacancies, the queues, the tiering rules and the
scraper — this module is only the surface.

``action=status`` boards every vacancy (``vacancy=<ref>`` for one
vacancy's detail); ``action=list`` lists vacancies compactly;
``action=add`` opens a vacancy (``title=``, ``employer=``,
``source_url=``, ``skills=`` comma list, ``min_years=``,
``deadline=`` YYYY-MM-DD); ``action=scrape`` runs one vacancy's
scrape now (``vacancy=<ref>``); ``action=candidate`` intakes one
candidate (``vacancy=<ref>``, ``name=``, ``email=``, ``phone=``,
``years=``, ``skills=``, ``cv=``); ``action=tier`` shows one
candidate's tier, score and reasons (``candidate=<ref>``).  An
unknown vacancy or candidate is answered honestly as nothing on
record, never invented; a scrape that cannot fetch says so with
the reason, never a faked intake.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..recruitment import operations as _ops
from ..recruitment import surface as _surface_mod
from ..recruitment.learning import department_learning_stats
from ..recruitment.scraper import scrape_all, scrape_vacancy
from ..recruitment.tiering import explain_candidate
from ..core.policy import Capability
from ..recruitment.store import (
    RecruitmentError,
    RecruitmentStore,
    recruitment_path,
)

__all__ = ["register"]


def _store(context: Any) -> RecruitmentStore:
    settings = getattr(context, "settings", None)
    return RecruitmentStore(recruitment_path(settings))


def _parse_deadline(value: str) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(
            hour=12, tzinfo=UTC).timestamp()
    except ValueError:
        return None


def register(registry: Any) -> None:
    """Attach the ``recruit`` tool."""
    context = registry.context

    @registry.register(
        "recruit",
        description=(
            "Recruitment module: per-vacancy independent jobs, each "
            "with its own candidate queue, scraper, stats and CV flow. "
            "action=status boards every vacancy with queue depth, tier "
            "counts and scrape state (vacancy=<ref> for one vacancy). "
            "action=list lists vacancies. action=add opens a vacancy "
            "(title=, employer=, source_url=, skills=, min_years=, "
            "deadline= YYYY-MM-DD). action=scrape runs one vacancy's "
            "scrape now (vacancy=<ref>). action=candidate intakes one "
            "candidate (vacancy=<ref>, name=, email=, phone=, years=, "
            "skills=, cv=). action=tier shows one candidate's tier, "
            "score and reasons (candidate=<ref>); action=scrape-all "
            "scrapes every open sourced vacancy in parallel lanes; "
            "action=stage moves a candidate (candidate=, stage=, "
            "note=); action=note appends a history note; "
            "action=search filters candidates (query=, vacancy=, "
            "stage=); action=shortlist ranks a vacancy's live queue; "
            "action=funnel boards the pipeline; action=health/"
            "doctor/integrity run the operations floor; "
            "action=retier re-scores a queue (vacancy=, or all); "
            "action=explain explains one tiering decision; "
            "action=remove-candidate deletes one; action=audit/"
            "learning/export/backup/duplicates expose the ledger, "
            "learning stats, whole-department export and duplicate "
            "people. Unknown vacancies or "
            "candidates are answered as nothing on record, never "
            "invented; a scrape that cannot fetch says so with the "
            "reason, never a faked intake."
        ),
        capability=Capability.DB_WRITE,
    )
    def recruit_tool(
        action: str = "status",
        vacancy: str = "",
        candidate: str = "",
        title: str = "",
        employer: str = "",
        source_url: str = "",
        skills: str = "",
        min_years: str = "",
        deadline: str = "",
        name: str = "",
        email: str = "",
        phone: str = "",
        years: str = "",
        cv: str = "",
        stage: str = "",
        note: str = "",
        query: str = "",
        path: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        store = _store(context)
        action = str(action or "status").strip().lower()
        if action not in ("status", "list", "add", "scrape",
                          "candidate", "tier", "scrape-all", "stage",
                          "note", "search", "shortlist", "funnel",
                          "health", "doctor", "integrity", "retier",
                          "explain", "remove-candidate", "audit",
                          "learning", "export", "backup",
                          "duplicates"):
            return {"ok": False,
                    "error": f"unknown action {action!r}"}
        try:
            if action == "status":
                if (vacancy or "").strip():
                    found, cands = _surface_mod.resolve_vacancy(
                        store, vacancy)
                    if found is None:
                        return {"ok": False, "error":
                                _surface_mod.unknown_vacancy_text(
                                    vacancy, cands)}
                    return {"ok": True, "text":
                            _surface_mod.render_vacancy(store, found)}
                return {"ok": True, "text":
                        _surface_mod.render_status_board(store)}
            if action == "list":
                vacs = store.list_vacancies()
                all_stats = store.all_stats()
                return {"ok": True, "vacancies": [
                    {"id": v.id, "title": v.title,
                     "employer": v.employer, "status": v.status,
                     "queue_depth": all_stats.get(v.id, {}).get(
                         "queue_depth", 0)}
                    for v in vacs]}
            if action == "add":
                if not (title or "").strip() \
                        or not (employer or "").strip():
                    return {"ok": False,
                            "error": "add needs title= and employer="}
                try:
                    min_y = float(min_years) if str(min_years).strip() \
                        else 0.0
                except (TypeError, ValueError):
                    min_y = 0.0
                vac = store.add_vacancy(
                    title, employer,
                    source_url=source_url,
                    required_skills=skills,
                    min_years=min_y,
                    deadline=_parse_deadline(deadline))
                return {"ok": True, "vacancy_id": vac.id,
                        "text": f"opened {vac.employer} — {vac.title}"}
            if action == "scrape":
                found, cands = _surface_mod.resolve_vacancy(
                    store, vacancy)
                if found is None:
                    return {"ok": False, "error":
                            _surface_mod.unknown_vacancy_text(
                                vacancy, cands)}
                out = scrape_vacancy(store, found)
                return {"ok": bool(out["ok"]), **out}
            if action == "candidate":
                found, cands = _surface_mod.resolve_vacancy(
                    store, vacancy)
                if found is None:
                    return {"ok": False, "error":
                            _surface_mod.unknown_vacancy_text(
                                vacancy, cands)}
                if not (name or "").strip():
                    return {"ok": False,
                            "error": "candidate needs name="}
                try:
                    yrs = float(years) if str(years).strip() else 0.0
                except (TypeError, ValueError):
                    yrs = 0.0
                cand, is_new = store.add_candidate(
                    found.id, name=name, email=email, phone=phone,
                    years=yrs, skills=skills, cv_text=cv,
                    source="tool")
                return {"ok": True, "candidate_id": cand.id,
                        "is_new": is_new, "tier": cand.tier,
                        "score": cand.score,
                        "reasons": cand.tier_reasons}
            if action == "scrape-all":
                results = scrape_all(store)
                return {"ok": all(r["ok"] for r in results.values())
                        if results else True,
                        "results": results,
                        "text": f"scraped {len(results)} vacancy(ies): "
                                + ", ".join(
                                    f"{vid} new={r['new']}"
                                    + ("" if r["ok"] else
                                       f" FAILED {r['error']}")
                                    for vid, r in results.items())}
            if action in ("stage", "note", "explain",
                          "remove-candidate"):
                found_c, cands = _surface_mod.resolve_candidate(
                    store, candidate)
                if found_c is None:
                    return {"ok": False, "error":
                            _surface_mod.unknown_candidate_text(
                                candidate, cands)}
                if action == "stage":
                    if not (stage or "").strip():
                        return {"ok": False, "error":
                                "stage needs stage=<intake|screening|"
                                "shortlisted|interview|offer|hired|"
                                "rejected|withdrawn>"}
                    moved = store.move_stage(
                        found_c.id, stage, note=note)
                    return {"ok": True, "candidate_id": moved.id,
                            "stage": moved.stage,
                            "text": f"{moved.name} → {moved.stage}"}
                if action == "note":
                    noted = store.add_note(found_c.id, note)
                    return {"ok": True, "candidate_id": noted.id,
                            "text": f"noted on {noted.name}"}
                if action == "remove-candidate":
                    removed = store.remove_candidate(found_c.id)
                    return {"ok": removed,
                            "candidate_id": found_c.id,
                            "removed": removed}
                vac = store.get_vacancy(found_c.vacancy_id)
                return {"ok": True, "candidate_id": found_c.id,
                        "explain": explain_candidate(found_c, vac)}
            if action == "search":
                vacancy_id = ""
                if (vacancy or "").strip():
                    found, cands = _surface_mod.resolve_vacancy(
                        store, vacancy)
                    if found is None:
                        return {"ok": False, "error":
                                _surface_mod.unknown_vacancy_text(
                                    vacancy, cands)}
                    vacancy_id = found.id
                rows = store.search_candidates(
                    query, vacancy_id=vacancy_id,
                    stage=(stage or "").strip().lower(),
                    limit=max(1, int(limit or 20)))
                return {"ok": True, "candidates": [
                    {"id": c.id, "name": c.name, "tier": c.tier,
                     "score": c.score, "stage": c.stage,
                     "vacancy_id": c.vacancy_id} for c in rows]}
            if action == "shortlist":
                found, cands = _surface_mod.resolve_vacancy(
                    store, vacancy)
                if found is None:
                    return {"ok": False, "error":
                            _surface_mod.unknown_vacancy_text(
                                vacancy, cands)}
                rows = store.shortlist(
                    found.id, limit=max(1, int(limit or 10)))
                return {"ok": True, "vacancy_id": found.id,
                        "text": _surface_mod.render_shortlist(
                            store, found,
                            limit=max(1, int(limit or 10))),
                        "candidates": [
                            {"id": c.id, "name": c.name,
                             "tier": c.tier, "score": c.score,
                             "stage": c.stage} for c in rows]}
            if action == "funnel":
                vacancy_id = ""
                if (vacancy or "").strip():
                    found, cands = _surface_mod.resolve_vacancy(
                        store, vacancy)
                    if found is None:
                        return {"ok": False, "error":
                                _surface_mod.unknown_vacancy_text(
                                    vacancy, cands)}
                    vacancy_id = found.id
                return {"ok": True,
                        "funnel": store.funnel(vacancy_id),
                        "text": _surface_mod.render_funnel(
                            store, vacancy_id)}
            if action in ("health", "doctor", "integrity"):
                fn = {"health": _ops.health, "doctor": _ops.doctor,
                      "integrity": _ops.integrity_report}[action]
                return {"ok": True, action: fn(store),
                        "text": _ops.render_health(store)
                        if action == "health" else ""}
            if action == "retier":
                if (vacancy or "").strip():
                    found, cands = _surface_mod.resolve_vacancy(
                        store, vacancy)
                    if found is None:
                        return {"ok": False, "error":
                                _surface_mod.unknown_vacancy_text(
                                    vacancy, cands)}
                    count = store.retier_vacancy(found.id)
                    return {"ok": True, "vacancy_id": found.id,
                            "retiered": count}
                result = _ops.repair(store, retier_all=True)
                return {"ok": True, **result}
            if action == "audit":
                return {"ok": True,
                        "audit": store.audit(max(1, int(limit or 50)))}
            if action == "learning":
                return {"ok": True,
                        "learning": department_learning_stats()}
            if action == "export":
                return {"ok": True, "export": store.export_all()}
            if action == "backup":
                if not (path or "").strip():
                    return {"ok": False,
                            "error": "backup needs path=<file>"}
                written = store.backup(path.strip())
                return {"ok": True, "backup": str(written)}
            if action == "duplicates":
                return {"ok": True,
                        "duplicates": store.duplicate_people()}
            # action == "tier"
            found_c, cands = _surface_mod.resolve_candidate(
                store, candidate)
            if found_c is None:
                return {"ok": False, "error":
                        _surface_mod.unknown_candidate_text(
                            candidate, cands)}
            return {"ok": True, "candidate_id": found_c.id,
                    "name": found_c.name, "tier": found_c.tier,
                    "score": found_c.score,
                    "reasons": found_c.tier_reasons}
        except RecruitmentError as exc:
            return {"ok": False, "error": str(exc)}
