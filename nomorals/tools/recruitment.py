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

from ..core.policy import Capability
from ..recruitment import operations as _ops
from ..recruitment import surface as _surface_mod
from ..recruitment.learning import department_learning_stats
from ..recruitment.scraper import scrape_all, scrape_vacancy
from ..recruitment.store import (
    RecruitmentError,
    RecruitmentStore,
    recruitment_path,
)
from ..recruitment.tiering import explain_candidate

__all__ = ["RECRUITMENT_QUERY_ACTIONS", "format_recruitment_query",
           "recruitment_query", "register"]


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


# ── composed query (wave 148) ────────────────────────────────────
# One composed surface over the recruitment organ exactly: the same
# RecruitmentStore, surface resolvers, tiering, scraper and
# operations floor the recruit brain tool and /recruit chat surface
# use — no second store, parser or tier rule.  Reads never touch
# the network; scrape/scrape-all are the live fetch+intake, so the
# endpoint keeps every write POST-only.

RECRUITMENT_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "vacancy", "candidates",
    "shortlist", "funnel", "tier", "explain", "audit",
    "duplicates", "health", "doctor", "integrity", "learning",
    "add", "candidate", "stage", "note", "scrape", "scrape-all",
    "retier", "remove-candidate")
_RQ_WRITES = ("add", "candidate", "stage", "note", "scrape",
              "scrape-all", "retier", "remove-candidate")
_RQ_SOURCE = ("recruitment organ exactly (nomorals.recruitment "
              "RecruitmentStore + surface resolvers + tiering + "
              "scraper + operations floor); one store every "
              "surface, queues never mix, candidate CV text is "
              "counted never echoed")
_RQ_CATALOGUE = (
    {"name": "list", "action": "list",
     "does": "every vacancy paged with queue depth and tier "
             "counts, filter by vacancy status"},
    {"name": "vacancy", "action": "vacancy",
     "does": "one vacancy whole: requirements, stats, queue paged"},
    {"name": "candidates", "action": "candidates",
     "does": "candidate search paged by text/vacancy/stage/tier, "
             "best score first"},
    {"name": "shortlist", "action": "shortlist",
     "does": "one vacancy's best live candidates, score order, "
             "paged"},
    {"name": "funnel", "action": "funnel",
     "does": "pipeline funnel: stage counts, conversion, tiers, "
             "stale-in-stage paged"},
    {"name": "tier", "action": "tier",
     "does": "one candidate's tier, score, reasons and history"},
    {"name": "explain", "action": "explain",
     "does": "why one candidate tiered as they did, organ-explained"},
    {"name": "audit", "action": "audit",
     "does": "the persisted audit ledger, paged oldest first"},
    {"name": "duplicates", "action": "duplicates",
     "does": "same person present in multiple queues, paged"},
    {"name": "health", "action": "health",
     "does": "department health: metrics, integrity, audit tail"},
    {"name": "doctor", "action": "doctor",
     "does": "diagnosis with named next actions"},
    {"name": "integrity", "action": "integrity",
     "does": "integrity checks over every queue"},
    {"name": "learning", "action": "learning",
     "does": "per-action success/failure learning stats"},
    {"name": "add", "action": "add",
     "does": "open a vacancy (title, employer, skills, deadline) "
             "(POST)"},
    {"name": "candidate", "action": "candidate",
     "does": "intake one candidate into a vacancy, tiered at "
             "intake, duplicates returned not re-queued (POST)"},
    {"name": "stage", "action": "stage",
     "does": "move a candidate to any pipeline stage, owner "
             "override always recorded (POST)"},
    {"name": "note", "action": "note",
     "does": "append a history note to a candidate (POST)"},
    {"name": "scrape", "action": "scrape",
     "does": "run one vacancy's source scrape now, fetch+intake "
             "(POST)"},
    {"name": "scrape-all", "action": "scrape-all",
     "does": "scrape every open sourced vacancy in parallel "
             "lanes, per-vacancy outcomes paged (POST)"},
    {"name": "retier", "action": "retier",
     "does": "re-score one vacancy's queue, or every queue "
             "(POST)"},
    {"name": "remove-candidate", "action": "remove-candidate",
     "does": "delete one candidate from its queue (POST)"},
)


def _rq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _RQ_SOURCE, **extra}


def _rq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _rq_vacancy_row(vac, stats=None):
    row = vac.to_dict()
    if stats is not None:
        row["queue_depth"] = stats.get("queue_depth", 0)
        row["tier_counts"] = stats.get("tier_counts", {})
        row["stage_counts"] = stats.get("stage_counts", {})
    return row


def _rq_candidate_row(cand, *, history=False):
    row = cand.to_dict()
    cv = row.pop("cv_text", "") or ""
    row["has_cv"] = bool(cv)
    row["cv_chars"] = len(cv)
    if not history:
        row["history_len"] = len(row.pop("history", []) or [])
    return row


def recruitment_query(action="status", *, limit=20, offset=0,
                      vacancy="", candidate="", title="",
                      employer="", source_url="", source_kind="",
                      skills="", min_years=None, deadline="",
                      location="", name="", email="", phone="",
                      years=None, cv="", stage="", note="",
                      query="", tier="", vacancy_status="",
                      store=None, client=None, context=None):
    """Composed surface over the recruitment organ exactly;
    validation before any store/network touch, no second store or
    parser.  Reads never touch the network; writes (add, intake,
    stage, note, scrape, retier, remove) are the endpoint's
    POST-only set."""
    from ..recruitment.store import PIPELINE_STAGES, VACANCY_STATUSES

    action = str(action or "status").strip().lower()
    if action not in RECRUITMENT_QUERY_ACTIONS:
        return _rq_err(
            f"unknown recruitment action {action!r} — one of "
            f"{', '.join(RECRUITMENT_QUERY_ACTIONS)}", action=action)
    for field, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _rq_err(f"{field} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _rq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    strings = {"vacancy": vacancy, "candidate": candidate,
               "title": title, "employer": employer,
               "source_url": source_url, "source_kind": source_kind,
               "skills": skills, "deadline": deadline,
               "location": location, "name": name, "email": email,
               "phone": phone, "cv": cv, "stage": stage,
               "note": note, "query": query, "tier": tier,
               "vacancy_status": vacancy_status}
    for field, v in strings.items():
        if not isinstance(v, str):
            return _rq_err(f"{field} must be a string",
                           action=action)
    for field, v in (("min_years", min_years), ("years", years)):
        if v is not None and (isinstance(v, bool)
                              or not isinstance(v, (int, float))
                              or v < 0):
            return _rq_err(f"{field} must be a number >= 0",
                           action=action)
    stage_v = stage.strip().lower()
    if stage_v and stage_v not in PIPELINE_STAGES:
        return _rq_err(
            f"stage must be one of {', '.join(PIPELINE_STAGES)}",
            action=action)
    tier_v = tier.strip().upper()
    if tier_v and tier_v not in ("A", "B", "C", "D"):
        return _rq_err("tier must be one of A, B, C, D",
                       action=action)
    status_v = vacancy_status.strip().lower()
    if status_v and status_v not in VACANCY_STATUSES:
        return _rq_err(
            "vacancy_status must be one of "
            f"{', '.join(VACANCY_STATUSES)}", action=action)
    kind_v = source_kind.strip().lower()
    if kind_v and kind_v not in ("auto", "json", "html"):
        return _rq_err("source_kind must be one of auto, json, html",
                       action=action)
    deadline_ts = None
    if deadline.strip():
        deadline_ts = _parse_deadline(deadline)
        if deadline_ts is None:
            return _rq_err("deadline must be YYYY-MM-DD",
                           action=action)
    if action in ("vacancy", "shortlist", "candidate", "scrape") \
            and not vacancy.strip():
        return _rq_err(f"{action} needs a vacancy (vacancy)",
                       action=action)
    if action in ("tier", "explain", "stage", "note",
                  "remove-candidate") and not candidate.strip():
        return _rq_err(f"{action} needs a candidate (candidate)",
                       action=action)
    if action == "add" and (not title.strip()
                            or not employer.strip()):
        return _rq_err("add needs title and employer",
                       action=action)
    if action == "candidate" and not name.strip():
        return _rq_err("candidate needs a name (name)",
                       action=action)
    if action == "stage" and not stage_v:
        return _rq_err("stage needs a stage (stage)", action=action)
    if action == "note" and not note.strip():
        return _rq_err("note needs text (note)", action=action)
    if store is not None and not isinstance(store, RecruitmentStore):
        return _rq_err("store must be a RecruitmentStore",
                       action=action)
    if client is not None and not hasattr(client, "get"):
        return _rq_err("client must be an HttpClient-like fetcher",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(RECRUITMENT_QUERY_ACTIONS),
            "source": _RQ_SOURCE, "write": action in _RQ_WRITES}
    try:
        if action in ("home", "actions"):
            page, meta = _rq_page(
                [dict(s) for s in _RQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "writes": list(_RQ_WRITES),
                    "stages": list(PIPELINE_STAGES),
                    "vacancy_statuses": list(VACANCY_STATUSES)}
        st = store if store is not None else _store(context)

        def _vac(ref):
            found, cands = _surface_mod.resolve_vacancy(st, ref)
            if found is None:
                return None, _rq_err(
                    _surface_mod.unknown_vacancy_text(ref, cands),
                    kind="not_found", action=action)
            return found, None

        def _cand(ref):
            found, cands = _surface_mod.resolve_candidate(st, ref)
            if found is None:
                return None, _rq_err(
                    _surface_mod.unknown_candidate_text(ref, cands),
                    kind="not_found", action=action)
            return found, None

        if action in ("status", "list"):
            vacs = st.list_vacancies()
            if status_v:
                vacs = [v for v in vacs if v.status == status_v]
            all_stats = st.all_stats()
            rows = [_rq_vacancy_row(v, all_stats.get(v.id))
                    for v in vacs]
            page, meta = _rq_page(rows, limit, offset)
            result = {**base, "vacancies": page, **meta}
            if action == "status":
                result["funnel"] = st.funnel()
                result["catalogue"] = [dict(s)
                                       for s in _RQ_CATALOGUE]
                result["provenance"] = (
                    "recruitment store board, live from the one "
                    "store every surface shares")
            return result
        if action == "vacancy":
            vac, err = _vac(vacancy)
            if err:
                return err
            queue = st.list_candidates(vac.id)
            page, meta = _rq_page(
                [_rq_candidate_row(c) for c in queue], limit, offset)
            return {**base,
                    "vacancy": _rq_vacancy_row(vac, st.stats(vac.id)),
                    "candidates": page, **meta,
                    "text": _surface_mod.render_vacancy(st, vac)}
        if action == "candidates":
            vacancy_id = ""
            if vacancy.strip():
                vac, err = _vac(vacancy)
                if err:
                    return err
                vacancy_id = vac.id
            rows = st.search_candidates(
                query, vacancy_id=vacancy_id, stage=stage_v,
                tier=tier_v, limit=10 ** 9)
            page, meta = _rq_page(
                [_rq_candidate_row(c) for c in rows], limit, offset)
            return {**base, "candidates": page, **meta,
                    "query": query.strip()}
        if action == "shortlist":
            vac, err = _vac(vacancy)
            if err:
                return err
            rows = st.shortlist(vac.id, limit=10 ** 9)
            page, meta = _rq_page(
                [_rq_candidate_row(c) for c in rows], limit, offset)
            return {**base, "vacancy_id": vac.id,
                    "candidates": page, **meta,
                    "text": _surface_mod.render_shortlist(
                        st, vac, limit=max(1, limit))}
        if action == "funnel":
            vacancy_id = ""
            if vacancy.strip():
                vac, err = _vac(vacancy)
                if err:
                    return err
                vacancy_id = vac.id
            funnel = st.funnel(vacancy_id)
            stale = funnel.pop("stale", [])
            page, meta = _rq_page(stale, limit, offset)
            return {**base, "funnel": funnel, "stale": page,
                    **meta,
                    "text": _surface_mod.render_funnel(st, vacancy_id)}
        if action in ("tier", "explain"):
            cand, err = _cand(candidate)
            if err:
                return err
            result = {**base,
                      "candidate": _rq_candidate_row(cand,
                                                     history=True)}
            if action == "explain":
                result["explain"] = explain_candidate(
                    cand, st.get_vacancy(cand.vacancy_id))
            return result
        if action == "audit":
            page, meta = _rq_page(st.audit(10 ** 9), limit, offset)
            return {**base, "audit": page, **meta}
        if action == "duplicates":
            page, meta = _rq_page(st.duplicate_people(),
                                  limit, offset)
            return {**base, "duplicates": page, **meta}
        if action in ("health", "doctor", "integrity"):
            fn = {"health": _ops.health, "doctor": _ops.doctor,
                  "integrity": _ops.integrity_report}[action]
            return {**base, action: fn(st),
                    "text": _ops.render_health(st)
                    if action == "health" else ""}
        if action == "learning":
            return {**base,
                    "learning": department_learning_stats()}
        if action == "add":
            vac = st.add_vacancy(
                title, employer, deadline=deadline_ts,
                source_url=source_url,
                source_kind=kind_v or "auto",
                required_skills=skills,
                min_years=float(min_years or 0),
                location=location)
            return {**base, "vacancy": _rq_vacancy_row(
                        vac, st.stats(vac.id)),
                    "provenance": "opened in the recruitment store"}
        if action == "candidate":
            vac, err = _vac(vacancy)
            if err:
                return err
            cand, is_new = st.add_candidate(
                vac.id, name=name, email=email, phone=phone,
                location=location, years=float(years or 0),
                skills=skills, cv_text=cv, source="tool")
            return {**base, "candidate": _rq_candidate_row(cand),
                    "is_new": is_new, "vacancy_id": vac.id,
                    "provenance": "intake tiered by the organ; a "
                                  "duplicate returns the existing "
                                  "candidate, never re-queued"}
        if action == "stage":
            cand, err = _cand(candidate)
            if err:
                return err
            moved = st.move_stage(cand.id, stage_v, note=note)
            return {**base, "candidate": _rq_candidate_row(moved)}
        if action == "note":
            cand, err = _cand(candidate)
            if err:
                return err
            noted = st.add_note(cand.id, note)
            return {**base,
                    "candidate": _rq_candidate_row(noted,
                                                   history=True)}
        if action == "remove-candidate":
            cand, err = _cand(candidate)
            if err:
                return err
            removed = st.remove_candidate(cand.id)
            if not removed:
                return _rq_err(
                    f"candidate {cand.id} was already gone",
                    kind="not_found", action=action)
            return {**base, "candidate_id": cand.id,
                    "removed": True}
        if action == "retier":
            if vacancy.strip():
                vac, err = _vac(vacancy)
                if err:
                    return err
                return {**base, "vacancy_id": vac.id,
                        "retiered": st.retier_vacancy(vac.id)}
            result = _ops.repair(st, retier_all=True)
            return {**base, **result}
        if action == "scrape":
            vac, err = _vac(vacancy)
            if err:
                return err
            out = scrape_vacancy(st, vac, client=client)
            if not out.get("ok"):
                kind = ("unavailable"
                        if "no source URL" in str(out.get("error"))
                        else "upstream")
                return _rq_err(str(out.get("error")
                                   or "scrape failed"),
                               kind=kind, action=action,
                               vacancy_id=vac.id, scrape=out)
            return {**base, "vacancy_id": vac.id, "scrape": out,
                    "provenance": "live source fetch + organ "
                                  "intake, deduped and tiered"}
        # scrape-all
        results = scrape_all(st, client=client)
        rows = [{"vacancy_id": vid, **r}
                for vid, r in sorted(results.items())]
        page, meta = _rq_page(rows, limit, offset)
        return {**base, "results": page, **meta,
                "failed": sum(1 for r in rows if not r.get("ok")),
                "provenance": "every open sourced vacancy scraped "
                              "in parallel lanes; failures named "
                              "per vacancy, never faked"}
    except RecruitmentError as exc:
        msg = str(exc)
        kind = ("not_found" if "unknown" in msg
                else "refused" if "takes no new" in msg
                else "bad_input")
        return _rq_err(msg, kind=kind, action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        kind = ("unavailable"
                if type(exc).__name__ == "StoreUnreadableError"
                else "upstream")
        return _rq_err(f"{type(exc).__name__}: {exc}", kind=kind,
                       action=action)


def format_recruitment_query(out):
    if not out.get("ok"):
        return f"Recruitment: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a in ("status", "list"):
        lines = []
        if a == "status":
            f = out.get("funnel") or {}
            lines.append(
                f"{out.get('total', 0)} vacancy(ies), "
                f"{f.get('total', 0)} candidate(s) in the pipeline")
        for v in out.get("vacancies") or []:
            lines.append(
                f"• {v['employer']} — {v['title']} ({v['status']})"
                f" · queue {v.get('queue_depth', 0)} · {v['id']}")
        return "\n".join(lines) or "No vacancies yet."
    if a == "vacancy":
        return out.get("text") or ""
    if a in ("candidates", "shortlist"):
        if not out["candidates"]:
            return "No candidates match."
        lines = [f"{out['total']} candidate(s), best score first:"]
        for c in out["candidates"]:
            lines.append(
                f"• {c['name']} · tier {c['tier'] or '?'} · "
                f"score {c['score']:g} · stage {c['stage']} · "
                f"{c['id']}")
        return "\n".join(lines)
    if a == "funnel":
        return out.get("text") or ""
    if a in ("tier", "explain", "candidate", "stage", "note"):
        c = out["candidate"]
        lines = [f"{c['name']} · tier {c['tier'] or '?'} · "
                 f"score {c['score']:g} · stage {c['stage']}"]
        lines.extend(f"  {r}" for r in c.get("tier_reasons") or [])
        if a == "candidate":
            lines.append("new intake" if out.get("is_new")
                         else "already on file — not re-queued")
        return "\n".join(lines)
    if a == "audit":
        return "\n".join(
            f"{e.get('event')} {e.get('subject', '')} "
            f"{e.get('detail', '')}".rstrip()
            for e in out["audit"]) or "No audit events yet."
    if a == "duplicates":
        if not out["duplicates"]:
            return "Nobody is in multiple queues."
        return "\n".join(
            f"{d['candidates'][0]['name']}: "
            f"{len(d['candidates'])} queues"
            for d in out["duplicates"])
    if a in ("health", "doctor", "integrity", "learning"):
        if out.get("text"):
            return out["text"]
        payload = out.get(a) or {}
        return (f"Recruitment {a}: "
                f"{payload.get('status', 'reported')}")
    if a == "add":
        v = out["vacancy"]
        return f"Opened {v['employer']} — {v['title']} ({v['id']})"
    if a == "remove-candidate":
        return f"Removed candidate {out['candidate_id']}"
    if a == "retier":
        if "retiered" in out:
            return f"Re-tiered {out['retiered']} candidate(s)"
        return "; ".join(out.get("actions") or ["re-tiered"])
    if a == "scrape":
        s = out["scrape"]
        return (f"Scraped: {s.get('new', 0)} new, "
                f"{s.get('seen', 0)} already on file")
    if a == "scrape-all":
        lines = [f"Scraped {out['total']} vacancy(ies), "
                 f"{out.get('failed', 0)} failed"]
        for r in out["results"]:
            lines.append(
                f"• {r['vacancy_id']} new={r.get('new', 0)}"
                + ("" if r.get("ok")
                   else f" FAILED {r.get('error', '')}"))
        return "\n".join(lines)
    return "Recruitment: done"
