"""Evidence tool: ``evidence`` — the brain's research assistant.

Devon asks a research question and gets an answer built from real
papers: each paper named with the claim it makes, the method behind
it and the result it found, plus a synthesis that names what agrees,
what disagrees and what is still unanswered. The tool is a thin
surface over :mod:`nomorals.research.extraction` and
:mod:`nomorals.research.screening`; the organs own retrieval,
screening, the cited cell matrix and the honest refusal when no
papers exist. Nothing is ever invented: a question with no papers
is answered "no papers found".

Wave 192 composes the organ into one validated query surface —
``evidence_query`` + ``format_evidence_query`` — for endpoint /
brain / plain-words parity. No second store or retrieval:
status/home/actions/sources/columns/criteria page the organ's own
catalogues (its source table, its default extraction schema, its
screening criteria defaults), reviews/review/latest/papers/cells/
decisions/synthesis read the durable review store exactly, and
ask/table/ris write through it (ask retrieves from the open
scholarly sources and records the review, table/ris export the
stored table). ask/table/ris are POST-only so the research
question never rides a query string; every read rides GET.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "EVIDENCE_QUERY_ACTIONS", "evidence_is_write",
           "evidence_query", "format_evidence_query"]

EVIDENCE_QUERY_ACTIONS = (
    "status", "home", "actions", "sources", "columns", "criteria",
    "reviews", "review", "latest", "papers", "cells", "decisions",
    "synthesis", "table", "ris", "ask")
_EVIDENCE_ALIASES = {"catalogue": "actions", "catalog": "actions",
                     "list": "reviews", "show": "review",
                     "schema": "columns", "screening": "criteria",
                     "export": "table", "csv": "table"}
_EVIDENCE_WRITE_ACTIONS = frozenset(("ask", "table", "ris"))
_EVIDENCE_REVIEW_ACTIONS = frozenset(
    ("review", "papers", "cells", "decisions", "synthesis",
     "table", "ris"))
_EVIDENCE_QUERY_ACTIONS = frozenset(
    ("status", "home", "actions", "sources", "columns", "criteria",
     "reviews", "papers", "cells", "decisions"))
_EVIDENCE_SOURCE = (
    "Devon evidence organ (nomorals.research.extraction + "
    "screening — open scholarly sources only: OpenAlex, Semantic "
    "Scholar, arXiv, all keyless; every extraction cell quotes "
    "its paper verbatim, a question with no papers is refused "
    "honestly and never invented)")


def evidence_is_write(action: Any) -> bool:
    """True when the action writes (POST-only): ask retrieves and
    records a review, table/ris export files under the home."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _EVIDENCE_ALIASES.get(act, act) \
        in _EVIDENCE_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    for name in ("home_path", "home"):
        home = getattr(settings, name, None)
        if isinstance(home, (str, Path)) and str(home).strip():
            return str(home).strip()
    return None


def _eq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _EVIDENCE_SOURCE, **extra}


def _eq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _eq_filter(rows: list[dict[str, Any]], query: str,
               keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not query:
        return rows
    needle = query.lower()
    return [row for row in rows
            if needle in " ".join(
                str(row.get(key) or "") for key in keys).lower()]


def _safe_export_stem(review_id: str) -> str:
    """A stored review id as a filename stem — never a path.
    A crafted id (``../../etc/x``) exports inside the evidence
    directory or not at all."""
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", review_id).strip(".")
    return stem or "review"


def evidence_query(action: str = "status", *, question: str = "",
                   review_id: str = "", query: str = "",
                   max_papers: Any = None, limit: Any = 20,
                   offset: Any = 0, home: Any = None,
                   context: Any = None, store: Any = None,
                   fetch_json: Any = None,
                   fetch_text: Any = None) -> dict[str, Any]:
    """Compose the evidence organ exactly. All validation
    (unknown action, bool/non-int paging or max_papers, missing
    question/review_id, fields that do not belong to the action)
    runs before any store or network touch; an unknown review or
    a question with no papers is not_found, every scholarly
    source down or a corrupt review store is unavailable, and a
    failed export is upstream — never an invented paper.
    ``max_papers`` (ask only) caps the retrieved set, 0 =
    unlimited, default the organ's registered cap; ``limit``/
    ``offset`` page every list with count/total/has_more and no
    repeat or skip."""
    if action is not None and not isinstance(action, str):
        return _eq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _EVIDENCE_ALIASES.get(raw, raw)
    if action not in EVIDENCE_QUERY_ACTIONS:
        return _eq_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(EVIDENCE_QUERY_ACTIONS)}; I can ask a "
            "research question of the open scholarly corpus, or "
            "re-read a stored evidence review",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _eq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _eq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if max_papers is not None:
        if isinstance(max_papers, bool) \
                or not isinstance(max_papers, int):
            return _eq_err("max_papers must be an integer "
                           "(0 = unlimited)", action=action)
        if max_papers < 0:
            return _eq_err("max_papers must be >= 0 "
                           "(0 = unlimited)", action=action)
    for label, value in (("question", question),
                         ("review_id", review_id),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _eq_err(f"{label} must be a string",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _eq_err("home must be a string", action=action)
    for label, leg in (("fetch_json", fetch_json),
                       ("fetch_text", fetch_text)):
        if leg is not None and not callable(leg):
            return _eq_err(f"{label} must be callable",
                           action=action)
    question = (question or "").strip()
    review_id = (review_id or "").strip()
    query = (query or "").strip()

    # Field relevance: a field the action cannot use is refused
    # by name, never silently dropped.
    if question and action != "ask":
        return _eq_err(
            "question is the ask action's research question; "
            f"{action} does not take it", action=action)
    if review_id and action not in _EVIDENCE_REVIEW_ACTIONS:
        return _eq_err(
            f"{action} takes no review_id — review actions are "
            f"{', '.join(sorted(_EVIDENCE_REVIEW_ACTIONS))}",
            action=action)
    if query and action not in _EVIDENCE_QUERY_ACTIONS:
        return _eq_err(
            "query filters the catalogue/review lists; "
            f"{action} does not take it", action=action)
    if max_papers is not None and action != "ask":
        return _eq_err(
            "max_papers caps the ask retrieval; "
            f"{action} does not take it", action=action)
    if action == "ask" and not question:
        return _eq_err(
            "ask needs question=<the research question>",
            action=action)
    if action in _EVIDENCE_REVIEW_ACTIONS and not review_id:
        return _eq_err(
            f"{action} needs review_id=<id from a previous ask>",
            action=action)

    from ..research.extraction import (
        DEFAULT_LIMIT,
        MAX_PER_SOURCE,
        REVIEWS_FILENAME,
        SOURCE_NAMES,
        SOURCES,
        TABLE_DIRNAME,
        EvidenceTable,
        Paper,
        _default_home,
        answer_question,
        default_schema,
        export_csv,
        export_ris,
        format_evidence_reply,
        open_review_store,
        synthesize,
    )
    from ..research.screening import InclusionCriteria, ScreenDecision

    home_value = home if home is not None and str(home).strip() \
        else _home_from_context(context)
    home_path = _default_home(home_value)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(EVIDENCE_QUERY_ACTIONS),
        "post_only": [a for a in EVIDENCE_QUERY_ACTIONS
                      if evidence_is_write(a)],
        "source": _EVIDENCE_SOURCE}

    # Catalogue reads compose the organ's own tables and touch
    # neither the store nor the network.
    if action in ("status", "home", "actions", "sources",
                  "columns", "criteria"):
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": evidence_is_write(a),
                     "review": a in _EVIDENCE_REVIEW_ACTIONS}
                    for a in EVIDENCE_QUERY_ACTIONS]
            rows = _eq_filter(rows, query, ("name",))
            page, meta = _eq_page(rows, limit, offset)
            return {**base, "catalogue": page, **meta,
                    "sources": [SOURCE_NAMES[name]
                                for name in SOURCES],
                    "columns": [c.name for c in default_schema(
                        "the research question").columns],
                    "home": str(home_path),
                    "store_path": str(home_path / "data"
                                      / REVIEWS_FILENAME),
                    "table_dir": str(home_path / TABLE_DIRNAME),
                    "default_max_papers": DEFAULT_LIMIT,
                    "max_per_source": MAX_PER_SOURCE,
                    "note": ("ask takes question=<research "
                             "question> and max_papers (0 = "
                             "unlimited); reviews/review/latest/"
                             "papers/cells/decisions/synthesis "
                             "re-read stored reviews; table/ris "
                             "export them; ask/table/ris are "
                             "POST-only so the question never "
                             "rides a query string; no papers is "
                             "an honest refusal, never invented")}
        if action == "sources":
            rows = [{"name": name,
                     "display_name": SOURCE_NAMES[name],
                     "access": "open scholarly source, keyless"}
                    for name in SOURCES]
            rows = _eq_filter(rows, query,
                              ("name", "display_name"))
            page, meta = _eq_page(rows, limit, offset)
            return {**base, "sources": page, **meta}
        if action == "columns":
            rows = [c.to_dict() for c in default_schema(
                "the research question").columns]
            rows = _eq_filter(rows, query,
                              ("name", "question", "value_type"))
            page, meta = _eq_page(rows, limit, offset)
            return {**base, "columns": page, **meta}
        criteria = InclusionCriteria().to_dict()
        rows = [{"field": name, "value": value}
                for name, value in criteria.items()]
        rows = _eq_filter(rows, query, ("field",))
        page, meta = _eq_page(rows, limit, offset)
        return {**base, "criteria": page, **meta,
                "note": ("screening defaults; a paper with no "
                         "abstract is excluded, an unknown year "
                         "under a year bound is borderline, "
                         "never silently dropped or kept")}

    # Everything below reads or writes the durable review store
    # exactly as the brain tool does.
    if store is None:
        try:
            store = open_review_store(home_path)
        except Exception as exc:  # noqa: BLE001 — named, not faked
            return _eq_err(f"evidence store unavailable: {exc}",
                           kind="unavailable", action=action)
    load_error = str(getattr(store, "load_error", "") or "")
    if load_error:
        return _eq_err(
            f"{load_error} at {getattr(store, 'path', '')} — "
            "refusing to read or overwrite it; move it aside "
            "to start fresh",
            kind="unavailable", action=action)

    try:
        if action == "reviews":
            rows = _eq_filter(store.list(), query,
                              ("id", "question"))
            page, meta = _eq_page(rows, limit, offset)
            return {**base, "reviews": page, **meta}
        if action == "ask":
            effective = DEFAULT_LIMIT if max_papers is None \
                else max_papers
            answer = answer_question(
                home_path, question, store=store,
                limit=effective, fetch_json=fetch_json,
                fetch_text=fetch_text)
            if not answer.get("ok"):
                notes = answer.get("sources") or []
                # Every source down is unavailable; sources that
                # answered with no papers is an honest not_found.
                kind = "unavailable" if notes and all(
                    "unavailable" in str(note).lower()
                    for note in notes) else "not_found"
                return _eq_err(
                    str(answer.get("error") or "no papers found"),
                    kind=kind, action=action,
                    question=question,
                    review_id=answer.get("review_id", ""),
                    papers_screened=answer.get(
                        "papers_screened", 0),
                    papers_included=answer.get(
                        "papers_included", 0),
                    table=answer.get("table"),
                    synthesis=answer.get("synthesis"),
                    sources=notes,
                    csv_path=answer.get("csv_path", ""),
                    reply=answer.get("reply")
                    or answer.get("error") or "no papers found",
                    max_papers=effective)
            table = EvidenceTable.from_dict(
                answer.get("table") or {})
            paper_rows = [p.to_dict()
                          for p in table.paper_set.papers]
            page, meta = _eq_page(paper_rows, limit, offset)
            return {**base, **answer, "ok": True,
                    "action": action,
                    "actions": base["actions"],
                    "post_only": base["post_only"],
                    "papers": page, **meta,
                    "max_papers": effective,
                    "source": _EVIDENCE_SOURCE}

        # Review-scoped actions share one stored-record read.
        if action == "latest":
            review = store.latest()
            if review is None:
                return _eq_err(
                    "no evidence reviews yet — ask a research "
                    "question first",
                    kind="not_found", action=action)
            review_id = str(review.get("id") or "")
        else:
            review = store.get(review_id)
            if review is None:
                return _eq_err(
                    f"no evidence review “{review_id}”",
                    kind="not_found", action=action,
                    review_id=review_id)
        if not isinstance(review, dict):
            return _eq_err(
                f"evidence review “{review_id}” is unreadable",
                kind="unavailable", action=action,
                review_id=review_id)
        review_base = {**base, "review_id": review_id,
                       "question": review.get("question", "")}
        if action in ("review", "latest"):
            return {**base, **review, "ok": True,
                    "action": action,
                    "actions": base["actions"],
                    "post_only": base["post_only"],
                    "review_id": review_id,
                    "reply": format_evidence_reply(
                        {**review, "ok": True}),
                    "source": _EVIDENCE_SOURCE}
        if action == "papers":
            raw = review.get("papers")
            rows = [Paper.from_dict(p).to_dict() for p in raw
                    if isinstance(p, dict)] \
                if isinstance(raw, list) else []
            rows = _eq_filter(
                rows, query,
                ("id", "title", "doi", "source", "abstract"))
            page, meta = _eq_page(rows, limit, offset)
            return {**review_base, "papers": page, **meta,
                    "note": "included papers only; decisions "
                            "names every screened paper"}
        if action == "cells":
            table = EvidenceTable.from_dict(
                review.get("table") or {})
            rows = [c.to_dict() for c in table.cells]
            rows = _eq_filter(rows, query,
                              ("paper_id", "column", "value",
                               "quote"))
            page, meta = _eq_page(rows, limit, offset)
            return {**review_base, "cells": page, **meta,
                    "dropped_unverified":
                        table.dropped_unverified}
        if action == "decisions":
            raw = review.get("decisions")
            rows = [ScreenDecision.from_dict(d).to_dict()
                    for d in raw if isinstance(d, dict)] \
                if isinstance(raw, list) else []
            rows = _eq_filter(rows, query,
                              ("paper_id", "decision",
                               "criterion", "reason"))
            page, meta = _eq_page(rows, limit, offset)
            counts: dict[str, int] = {}
            for row in rows:
                counts[row["decision"]] = \
                    counts.get(row["decision"], 0) + 1
            return {**review_base, "decisions": page, **meta,
                    "counts": counts}
        if action == "synthesis":
            synthesis = review.get("synthesis")
            if isinstance(synthesis, dict) and synthesis:
                return {**review_base, "synthesis": synthesis,
                        "synthesis_source": "stored"}
            table = EvidenceTable.from_dict(
                review.get("table") or {})
            return {**review_base,
                    "synthesis": synthesize(
                        table,
                        str(review.get("question") or "")),
                    "synthesis_source": "computed"}
        if action == "table":
            table = EvidenceTable.from_dict(
                review.get("table") or {})
            path = review.get("csv_path")
            if not isinstance(path, str) or not path.strip() \
                    or not Path(path).is_file():
                # A recorded path whose file is gone is
                # re-exported under the home, never reported
                # as if it still existed.
                path = export_csv(
                    table,
                    home_path / TABLE_DIRNAME
                    / f"{_safe_export_stem(review_id)}.csv")
                review["csv_path"] = path
                store.save(review)
            return {**review_base, "csv_path": path,
                    "cells": len(table.cells),
                    "papers": len(table.paper_set.papers)}
        if action == "ris":
            raw = review.get("papers")
            papers = [Paper.from_dict(p) for p in raw
                      if isinstance(p, dict)] \
                if isinstance(raw, list) else []
            path = export_ris(
                papers,
                home_path / TABLE_DIRNAME
                / f"{_safe_export_stem(review_id)}.ris")
            return {**review_base, "ris_path": path,
                    "papers": len(papers)}
    except OSError as exc:
        return _eq_err(f"evidence store unavailable: {exc}",
                       kind="unavailable", action=action,
                       review_id=review_id)
    except RuntimeError as exc:
        return _eq_err(str(exc), kind="unavailable",
                       action=action, review_id=review_id)
    except Exception as exc:  # noqa: BLE001 — named, not faked
        return _eq_err(f"evidence {action} failed: {exc}",
                       kind="upstream", action=action,
                       review_id=review_id)
    return _eq_err(f"unknown action {action!r}", action=action)


def format_evidence_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        reply = out.get("reply")
        if out.get("action") == "ask" and reply \
                and reply != out.get("error"):
            return (f"{reply}\n"
                    f"Provenance: {out.get('source')}")
        return f"Evidence: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        lines.append("Evidence actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Sources: {', '.join(out.get('sources') or [])}")
        lines.append(
            f"Columns: {', '.join(out.get('columns') or [])}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "sources":
        lines.append(f"Sources ({out.get('total')}):")
        lines += [f"• {r['display_name']} ({r['name']}) — "
                  f"{r['access']}"
                  for r in out.get("sources") or []]
    elif action == "columns":
        lines.append(f"Extraction columns ({out.get('total')}):")
        lines += [f"• {r['name']} ({r['value_type']}) — "
                  f"{r['question']}"
                  for r in out.get("columns") or []]
    elif action == "criteria":
        lines.append("Screening criteria defaults:")
        lines += [f"• {r['field']}: {r['value']}"
                  for r in out.get("criteria") or []]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "reviews":
        lines.append(f"Evidence reviews ({out.get('total')}):")
        lines += [f"• {r['id']} — {r['question']} "
                  f"({r['papers_included']} papers)"
                  for r in out.get("reviews") or []]
        if not out.get("reviews"):
            lines.append("No evidence reviews yet — ask a "
                         "research question.")
    elif action in ("ask", "review", "latest"):
        lines.append(str(out.get("reply") or ""))
    elif action == "papers":
        lines.append(f"Papers ({out.get('total')}):")
        for r in out.get("papers") or []:
            year = r.get("year") if r.get("year") is not None \
                else "n.d."
            lines.append(
                f"• {r['title']} ({year}, {r['source']}"
                + (f", {r['citations']} citations"
                   if r.get("citations") is not None else "")
                + (f", {r['url']}" if r.get("url") else "")
                + ")")
    elif action == "cells":
        lines.append(f"Extraction cells ({out.get('total')}):")
        lines += [f"• {r['column']}: {r['value']} — "
                  f"“{r['quote']}” [{r['paper_id']}]"
                  for r in out.get("cells") or []]
        if out.get("dropped_unverified"):
            lines.append(
                f"{out['dropped_unverified']} unverified "
                "cell(s) dropped — no quote, no cell.")
    elif action == "decisions":
        lines.append(f"Screening decisions ({out.get('total')}):")
        lines += [f"• {r['paper_id']}: {r['decision']} "
                  f"({r['criterion']}) — {r['reason']}"
                  for r in out.get("decisions") or []]
    elif action == "synthesis":
        synthesis = out.get("synthesis") or {}
        lines.append("Synthesis — "
                     + str(synthesis.get("summary", "")) + ".")
        for item in synthesis.get("disagreements") or []:
            if isinstance(item, dict) and item.get("column"):
                lines.append(
                    f"Disagrees on {item['column']}: "
                    + " vs ".join(
                        str(v) for v in item.get("values") or [])
                    + ".")
        for name in synthesis.get("unanswered") or []:
            lines.append(f"Still unanswered: {name}.")
    elif action == "table":
        lines.append(
            f"Extraction table for “{out.get('question')}”: "
            f"{out.get('cells')} cells over {out.get('papers')} "
            f"papers — {out.get('csv_path')}")
    elif action == "ris":
        lines.append(
            f"RIS export for “{out.get('question')}”: "
            f"{out.get('papers')} papers — {out.get('ris_path')}")
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the ``evidence`` tool to a registry."""
    context = registry.context

    @registry.register(
        "evidence",
        description=(
            "Research answers from real papers — the Elicit core. Ask "
            "a research question and get a paper set from open scholarly "
            "sources (OpenAlex, Semantic Scholar, arXiv), screened "
            "against inclusion criteria, with a cited extraction table "
            "per paper (claim, method, result, stance — every cell "
            "quotes its paper verbatim) and a synthesis naming what "
            "agrees, what disagrees and what is still unanswered. "
            "action=<ask|list|show|table|status|home|actions|sources|"
            "columns|criteria|reviews|review|latest|papers|cells|"
            "decisions|synthesis|ris>; ask takes question=<the "
            "research question> and limit=<max papers, default 10, "
            "0 = unlimited>; show/table/papers/cells/decisions/"
            "synthesis/ris take review_id=<id from a previous ask>; "
            "lists page with limit/offset and query filters them. A "
            "question with no papers is refused honestly, never "
            "invented. Returns ok, review_id, papers_screened, "
            "papers_included, table, synthesis, sources, csv_path, "
            "or error."
        ),
        capability=Capability.NET_OUT,
    )
    def evidence_tool(
        question: str = "",
        action: str = "ask",
        review_id: str = "",
        limit: Any = 10,
        offset: Any = 0,
        query: str = "",
        max_papers: Any = None,
    ) -> dict[str, Any]:
        # One composition (wave 192): the tool delegates to
        # evidence_query exactly — validation runs before any
        # store/network touch and garbage types are refused
        # instead of silently coerced (limit=0 is unlimited,
        # not clamped to 1). The brain surface keeps its legacy
        # shapes for ask/list/show/table: bad input raises
        # ValueError as before, a missing review and a
        # no-papers ask return their honest error dicts.
        raw = str(action or "ask").strip().lower() \
            .replace("-", "_") if isinstance(action, str) \
            else ""
        act = _EVIDENCE_ALIASES.get(raw, raw)
        paging = limit
        if act == "reviews" and limit == 10 and offset == 0:
            # Legacy list returned every review; the brain
            # default keeps that full-list shape.
            paging = 100000
        out = evidence_query(
            action, question=question, review_id=review_id,
            query=query,
            max_papers=(max_papers if max_papers is not None
                        else limit if act == "ask" else None),
            limit=paging if act != "ask" else 20,
            offset=offset, context=context)
        if not out.get("ok"):
            if out.get("error_kind") == "bad_input":
                raise ValueError(str(out.get("error")))
            if act == "ask":
                return {key: out.get(key) for key in (
                    "ok", "question", "review_id",
                    "papers_screened", "papers_included", "error",
                    "reply", "table", "synthesis", "sources",
                    "csv_path")}
            if act in ("review", "table"):
                shaped = {"ok": False,
                          "review_id": review_id.strip()
                          if isinstance(review_id, str) else "",
                          "error": out.get("error")}
                if out.get("error_kind") != "not_found":
                    shaped["error_kind"] = out.get("error_kind")
                return shaped
            return out
        if act == "ask":
            return {key: out.get(key) for key in (
                "ok", "question", "review_id", "papers_screened",
                "papers_included", "table", "synthesis", "sources",
                "csv_path", "reply")}
        if act == "reviews":
            return {"ok": True, "reviews": out["reviews"]}
        if act == "review":
            shown = {key: value for key, value in out.items()
                     if key not in ("action", "actions",
                                    "post_only", "source",
                                    "review_id")}
            shown["ok"] = True
            return shown
        if act == "table":
            return {"ok": True, "review_id": out["review_id"],
                    "csv_path": out["csv_path"],
                    "cells": out["cells"],
                    "papers": out["papers"]}
        return out
