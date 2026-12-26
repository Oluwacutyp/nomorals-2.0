"""Consensus tool: ``consensus`` — the brain's stance meter.

Devon asks what the literature agrees on and gets a meter: each
paper's finding classified as yes / no / possibly / mixed, weighed
by quality (citations, recency, study design — never count alone),
with the dissent named by name and what would change it computed
from the meter's own weights. The tool is a thin surface over
:mod:`nomorals.research.consensus`, which itself builds on the
evidence organ (:mod:`nomorals.research.extraction`) — one
retrieval path, no second corpus. A question that is not yes/no
gets prose instead of a meter; a question with no papers is
refused honestly, never invented.

Wave 201 composes the organ into one validated query surface —
``consensus_query`` + ``format_consensus_query`` — for endpoint /
brain / plain-words parity: status/home/actions/stances/depths/
list/latest/show/meter/verdicts/papers/dissent reads paged, and
ask POST-only so a research question never rides a query string.
Validation runs before the store or any scholarly source is
touched; no review or no papers is not_found, an unwritable store
is unavailable, a dead scholarly source is upstream.
"""

from __future__ import annotations

import math
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "CONSENSUS_QUERY_ACTIONS",
           "consensus_is_write", "consensus_query",
           "format_consensus_query"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if isinstance(home, str) and home.strip() else None


def register(registry: Any) -> None:
    """Attach the ``consensus`` tool to a registry."""
    context = registry.context

    @registry.register(
        "consensus",
        description=(
            "Research consensus — what the literature agrees on. Ask "
            "a yes/no research question and get a meter over real "
            "papers from open scholarly sources (OpenAlex, Semantic "
            "Scholar, arXiv): each paper's finding classified yes / "
            "no / possibly / mixed, weighed by quality (citations, "
            "recency, study design — never count alone), with the "
            "dissent named by name and what would change it computed "
            "from the meter's own weights. A question that is not "
            "yes/no gets prose instead of a meter; a question with no "
            "papers is refused honestly, never invented. "
            "action=<ask|list|show|meter>; ask takes question=<the "
            "research question> and depth=<quick|deep, default "
            "quick>; show/meter take review_id=<id from a previous "
            "ask>. Returns ok, review_id, evidence_review_id, meter, "
            "verdicts, synthesis, sources, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def consensus_tool(
        question: str = "",
        action: str = "ask",
        review_id: str = "",
        depth: str = "quick",
    ) -> dict[str, Any]:
        # Brain parity: the same validated query the endpoint
        # drives, in the tool's long-standing shape.
        home = _home_from_context(context)
        act = action.strip().lower().replace("-", "_") \
            if isinstance(action, str) and action.strip() else action
        if act == "list":
            result = consensus_query("list", home=home,
                                     limit=1000000)
            return {"ok": True,
                    "reviews": result.get("reviews", [])} \
                if result.get("ok") else result
        if act in {"show", "meter"}:
            if not isinstance(review_id, str) \
                    or not review_id.strip():
                raise ValueError(
                    "consensus show/meter needs review_id=<id>")
            result = consensus_query(act, home=home,
                                     review_id=review_id,
                                     limit=1000000)
            if not result.get("ok"):
                return {"ok": False,
                        "review_id": review_id.strip(),
                        "error": result.get("error", ""),
                        "error_kind": result.get("error_kind", "")}
            shown = dict(result.get("review") or {})
            shown["ok"] = True
            shown["reply"] = result.get("reply", "")
            return shown
        if act != "ask":
            raise ValueError(
                f"unknown consensus action “{act}” — ask|list|show|meter")
        if not isinstance(question, str) or not question.strip():
            raise ValueError(
                "consensus ask needs question=<research question>")
        if depth is not None and not isinstance(depth, str):
            raise ValueError(
                f"unknown consensus depth “{depth}” — quick|deep")
        result = consensus_query(
            "ask", home=home, question=question,
            depth=(depth or "quick").strip().lower(),
            limit=1000000)
        if not result.get("ok") \
                and result.get("error_kind") == "bad_input":
            raise ValueError(result.get("error", "bad consensus ask"))
        return result


# ── consensus_query: parity composition (Wave 201) ───────────────
# Composes the consensus organ exactly — the same durable review
# store, evidence retrieval, stance classification and meter the
# brain tool drives. No second store or parser. Validation
# (unknown action, enum, bool/non-int paging, garbage-typed or
# irrelevant fields, a missing required field) runs before the
# store or any scholarly source is touched. ask is POST-only (a
# research question never rides a query string) and is the only
# write; catalogue reads touch nothing. No review and no papers
# are not_found, an unwritable store is unavailable, and a dead
# scholarly source is upstream — never an invented meter.

CONSENSUS_QUERY_ACTIONS = (
    "status", "home", "actions", "stances", "depths", "list",
    "latest", "show", "meter", "verdicts", "papers", "dissent",
    "ask")
_CS_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "reviews": "list", "history": "list",
               "newest": "latest", "question": "ask"}
_CS_WRITE_ACTIONS = frozenset(("ask",))
_CS_SOURCE = (
    "Devon consensus organ (nomorals.research.consensus over the "
    "evidence organ — papers retrieved per question from open "
    "scholarly sources OpenAlex, Semantic Scholar and arXiv, all "
    "keyless; each verdict quotes its paper verbatim and is "
    "weighed by citations, recency and study design, never count "
    "alone; reviews stored durably under the Devon home)")
_CS_RELEVANCE = {
    "query": ("actions", "stances", "depths", "list", "verdicts",
              "papers", "dissent"),
    "question": ("ask",),
    "review_id": ("show", "meter", "verdicts", "papers",
                  "dissent"),
    "depth": ("ask",),
    "stance": ("verdicts", "dissent"),
}
_CS_REQUIRED = {
    "ask": ("question",), "show": ("review_id",),
    "meter": ("review_id",), "verdicts": ("review_id",),
    "papers": ("review_id",), "dissent": ("review_id",),
}
_CS_STANCE_NOTES = {
    "yes": "the paper's finding supports the proposition",
    "no": "the paper's finding opposes the proposition",
    "possibly": "the paper speaks to it but decides nothing",
    "mixed": "the paper itself finds both ways; both quotes kept",
}


def consensus_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    ask carries a research question, retrieves papers and stores
    the review."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _CS_ALIASES.get(act, act) in _CS_WRITE_ACTIONS


def _cs_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _CS_SOURCE, **extra}
    if not out.get("reply"):
        out["reply"] = format_consensus_query(out)
    return out


def _cs_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _cs_scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _cs_scrub(v) for k, v in value.items()
                if not any(t in str(k).lower() for t in
                           ("api_key", "apikey", "password",
                            "secret", "token", "authorization"))}
    if isinstance(value, (list, tuple)):
        return [_cs_scrub(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _cs_rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [_cs_scrub(r) for r in value if isinstance(r, dict)]


def _cs_review_rows(review: dict[str, Any]):
    """Sanitized (verdicts, papers) from a stored review: corrupt
    rows dropped, a string never char-split into rows."""
    from ..research.consensus import STANCES, StanceVerdict
    verdicts = []
    for row in _cs_rows(review.get("verdicts")):
        verdict = StanceVerdict.from_dict(row)
        if verdict.stance in STANCES:
            verdicts.append(verdict.to_dict())
    papers = _cs_rows(review.get("papers"))
    return verdicts, papers


def consensus_query(action: str = "status", *, query: str = "",
                    question: str = "", review_id: str = "",
                    depth: str = "", stance: str = "",
                    limit: Any = 20, offset: Any = 0,
                    home: Any = None, store: Any = None,
                    fetch_json: Any = None,
                    fetch_text: Any = None,
                    now: Any = None) -> dict[str, Any]:
    """Compose the consensus organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip."""
    from ..research.consensus import (
        DEPTH_LIMITS, MIN_CLASSIFIED_FOR_CONSENSUS, STANCES)
    if action is not None and not isinstance(action, str):
        return _cs_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _CS_ALIASES.get(raw, raw)
    if action not in CONSENSUS_QUERY_ACTIONS:
        return _cs_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(CONSENSUS_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _cs_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _cs_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and not isinstance(home, str):
        from pathlib import Path
        if not isinstance(home, Path):
            return _cs_err("home must be a string path",
                           action=action)
    fields = {"query": query, "question": question,
              "review_id": review_id, "depth": depth,
              "stance": stance}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _cs_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    fields["depth"] = fields["depth"].lower()
    fields["stance"] = fields["stance"].lower()
    for fname, actions in _CS_RELEVANCE.items():
        if fields[fname] and action not in actions:
            return _cs_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _CS_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _cs_err(f"{action} needs {fname}=", action=action)
    if fields["depth"] and fields["depth"] not in DEPTH_LIMITS:
        return _cs_err("depth must be quick|deep", action=action)
    if fields["stance"] and fields["stance"] not in STANCES:
        return _cs_err("stance must be one of "
                       + "|".join(STANCES), action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(CONSENSUS_QUERY_ACTIONS),
        "post_only": [a for a in CONSENSUS_QUERY_ACTIONS
                      if consensus_is_write(a)],
        "source": _CS_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _cs_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_consensus_query(out)
        return out

    # Catalogue reads touch no store or scholarly source.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": consensus_is_write(a)}
             for a in CONSENSUS_QUERY_ACTIONS], "catalogue")
    if action == "stances":
        return _catalogue(
            [{"name": s, "note": _CS_STANCE_NOTES[s]}
             for s in STANCES], "stances")
    if action == "depths":
        return _catalogue(
            [{"name": d, "papers": n,
              "note": f"retrieve up to {n} papers"}
             for d, n in sorted(DEPTH_LIMITS.items())], "depths")
    if action == "home":
        from ..research.consensus import CONSENSUS_FILENAME
        from ..research.extraction import _default_home
        try:
            root = _default_home(home)
        except TypeError as exc:
            return _cs_err(str(exc), action=action)
        out = {**base, "home": str(root),
               "store_path": str(root / "data" / CONSENSUS_FILENAME),
               "min_classified": MIN_CLASSIFIED_FOR_CONSENSUS,
               "note": "reviews live under the Devon home; ask "
                       "retrieves from OpenAlex, Semantic "
                       "Scholar and arXiv (keyless)"}
        out["reply"] = format_consensus_query(out)
        return out

    if store is None:
        from ..research.consensus import open_consensus_store
        try:
            store = open_consensus_store(home)
        except TypeError as exc:
            return _cs_err(str(exc), action=action)
        except OSError as exc:
            return _cs_err(f"consensus store unavailable: {exc}",
                           kind="unavailable", action=action)

    try:
        if action == "status":
            reviews = store.list()
            out = {**base, "reviews": len(reviews),
                   "latest_id": reviews[0]["id"] if reviews else "",
                   "store_path": str(getattr(store, "path", "")),
                   "stances": list(STANCES),
                   "depths": dict(DEPTH_LIMITS),
                   "min_classified": MIN_CLASSIFIED_FOR_CONSENSUS}
            out["reply"] = format_consensus_query(out)
            return out
        if action == "list":
            rows = [r for r in store.list() if isinstance(r, dict)
                    and (not q or q in " ".join(
                        str(r.get(k, "")) for k in
                        ("id", "question", "strength")).lower())]
            page, meta = _cs_page(_cs_scrub(rows), limit, offset)
            out = {**base, "reviews": page, **meta}
            out["reply"] = format_consensus_query(out)
            return out
        if action == "ask":
            from ..research.consensus import answer_consensus
            answer = answer_consensus(
                home, fields["question"],
                depth=fields["depth"] or "quick", store=store,
                fetch_json=fetch_json, fetch_text=fetch_text,
                now=now)
            if not isinstance(answer, dict):
                return _cs_err("consensus organ returned an "
                               "unexpected shape",
                               kind="upstream", action=action)
            answer = _cs_scrub(answer)
            if not answer.get("ok"):
                return _cs_err(
                    str(answer.get("error") or "no papers found"),
                    kind="not_found", action=action,
                    review_id=answer.get("review_id", ""),
                    question=fields["question"], meter=None,
                    reply=str(answer.get("reply") or ""))
            verdicts, papers = _cs_review_rows(answer)
            page, meta = _cs_page(verdicts, limit, offset)
            out = {**base, **answer, "ok": True, "action": action,
                   "verdicts": page, "papers": papers, **meta}
            out["reply"] = str(answer.get("reply") or
                               format_consensus_query(out))
            return out

        # Review reads: latest / show / meter / verdicts / papers
        # / dissent — stored rows only, no source is checked.
        if action == "latest":
            review = store.latest()
            if not isinstance(review, dict):
                return _cs_err("no consensus reviews yet — ask a "
                               "yes/no research question first",
                               kind="not_found", action=action)
        else:
            review = store.get(fields["review_id"])
            if not isinstance(review, dict):
                return _cs_err(
                    f"no consensus review “{fields['review_id']}”",
                    kind="not_found", action=action,
                    review_id=fields["review_id"])
        review = _cs_scrub(review)
        verdicts, papers = _cs_review_rows(review)
        by_id = {str(p.get("id", "")): p for p in papers}
        meter = review.get("meter") if isinstance(
            review.get("meter"), dict) else None
        head = {**base,
                "review_id": str(review.get("id", "")),
                "question": str(review.get("question", "")),
                "binary": bool(review.get("binary")),
                "depth": str(review.get("depth", "")),
                "meter": meter,
                "papers_total": len(papers),
                "verdicts_total": len(verdicts)}

        def _verdict_rows(rows):
            out_rows = []
            for v in rows:
                paper = by_id.get(str(v.get("paper_id", "")), {})
                out_rows.append({**v,
                                 "paper_title": str(
                                     paper.get("title", "")),
                                 "paper_source": str(
                                     paper.get("source", ""))})
            return out_rows

        if action in ("latest", "show"):
            from ..research.consensus import format_consensus_reply
            page, meta = _cs_page(_verdict_rows(verdicts),
                                  limit, offset)
            out = {**head, "review": review, "verdicts": page,
                   "papers": papers, **meta}
            out["reply"] = format_consensus_reply(
                {**review, "ok": True})
            return out
        if action == "meter":
            if meter is None:
                return _cs_err(
                    "no meter for this review — it was not a "
                    "yes/no question, so there is no stance to "
                    "tally; show it for the prose synthesis",
                    kind="refused", action=action,
                    review_id=head["review_id"])
            counts = meter.get("counts") if isinstance(
                meter.get("counts"), dict) else {}
            weights = meter.get("weights") if isinstance(
                meter.get("weights"), dict) else {}
            shares = meter.get("shares") if isinstance(
                meter.get("shares"), dict) else {}
            rows = [{"stance": s,
                     "count": counts.get(s, 0),
                     "weight": weights.get(s, 0.0),
                     "share": shares.get(s, 0.0)}
                    for s in STANCES]
            page, meta = _cs_page(rows, limit, offset)
            out = {**head, "stance_rows": page, **meta}
            out["reply"] = format_consensus_query(out)
            return out
        if action in ("verdicts", "dissent"):
            rows = verdicts
            if action == "dissent":
                dissent = meter.get("dissent") if meter else []
                keep = {d for d in dissent if d in STANCES} \
                    if isinstance(dissent, (list, tuple)) else set()
                rows = [v for v in rows if v["stance"] in keep]
            if fields["stance"]:
                rows = [v for v in rows
                        if v["stance"] == fields["stance"]]
            rows = _verdict_rows(rows)
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("stance", "finding_quote", "paper_title",
                     "study_design")).lower()]
            page, meta = _cs_page(rows, limit, offset)
            out = {**head, "verdicts": page, **meta}
            out["reply"] = format_consensus_query(out)
            return out
        if action == "papers":
            rows = papers
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("title", "source", "doi")).lower()]
            page, meta = _cs_page(rows, limit, offset)
            out = {**head, "papers": page, **meta}
            out["reply"] = format_consensus_query(out)
            return out
    except OSError as exc:
        return _cs_err(f"consensus store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _cs_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _cs_err(f"consensus {action} failed: {exc}",
                       kind="upstream", action=action)
    return _cs_err(f"unhandled action {action!r}", action=action)


def format_consensus_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Consensus: no result."
    if not out.get("ok"):
        return f"Consensus: {out.get('error') or 'failed'}"
    action = out.get("action", "status")
    if action == "home":
        return (f"Consensus home: {out.get('home')}"
                f"\nReviews: {out.get('store_path')}"
                f"\n{out.get('note', '')}")
    if action == "status":
        return (f"Consensus: {out.get('reviews', 0)} stored "
                f"review(s)"
                + (f", latest {out['latest_id']}"
                   if out.get("latest_id") else "")
                + f"\nStances: {', '.join(out.get('stances') or [])}"
                + "\nAsk a yes/no research question (does / is / "
                  "can …) for a meter of what the field agrees on.")
    for key, label in (("catalogue", "actions"),
                       ("stances", "stances"),
                       ("depths", "depths"),
                       ("reviews", "reviews"),
                       ("stance_rows", "meter"),
                       ("verdicts", "verdicts"),
                       ("papers", "papers")):
        if key in out:
            rows = out[key] or []
            lines = [f"Consensus {label}: {out.get('count', 0)}"
                     f" of {out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            if key == "stance_rows" and out.get("question"):
                meter = out.get("meter") or {}
                lines.insert(0, f"Consensus on "
                                f"“{out['question']}” — "
                                f"{str(meter.get('strength', '')).upper()}"
                                f" over {meter.get('n', 0)} papers")
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "reviews":
                    lines.append(
                        f"• {row.get('id')} — {row.get('question')} "
                        f"({row.get('strength') or 'no meter'}, "
                        f"{row.get('papers_classified', 0)} papers)")
                elif key == "stance_rows":
                    lines.append(
                        f"• {str(row.get('stance', '')).upper()}: "
                        f"{row.get('count', 0)} papers, "
                        f"{float(row.get('share') or 0) * 100:.0f}% "
                        f"weighted")
                elif key == "verdicts":
                    lines.append(
                        f"• {str(row.get('stance', '')).upper()} — "
                        f"{row.get('paper_title') or row.get('paper_id')}: "
                        f"“{row.get('finding_quote', '')}”")
                elif key == "papers":
                    lines.append(
                        f"• {row.get('title')} "
                        f"({row.get('year') or 'n.d.'}, "
                        f"{row.get('source') or 'source unknown'})")
                elif key == "depths":
                    lines.append(f"• {row.get('name')}: up to "
                                 f"{row.get('papers')} papers")
                elif key == "stances":
                    lines.append(f"• {row.get('name')} — "
                                 f"{row.get('note', '')}")
                else:
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    if action == "ask":
        return str(out.get("reply") or "Consensus: done.")
    return f"Consensus {action}: done."
