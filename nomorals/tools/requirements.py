"""Brain tool: requirements analysis (dynavio REA core, 52-websites #51).

"pull every requirement out of this spec" / "where does this document
contradict itself?" — feed it a specification (pasted text, a file
path, or several files as one corpus) and get every requirement
statement extracted, categorized, and scored against the classic
requirement smells, the relations between them as a graph, and the
brain rung's contradiction judgments — each labelled as a judgment
with its reason, open to owner override.

The tool is a thin shell over :mod:`nomorals.documents.requirements`:
the organ owns extraction, similarity, and the store. The code rung
is fully offline and never invents anything — every requirement names
its exact span in the source document. The brain rung (the context
router's complete()) only ever judges what the code rung extracted,
and anything it claims without a real id or a verbatim span is
dropped.

Wave 218 parity composition: ``requirements_query`` composes the
same organ exactly — no second extractor, graph or store — behind
status/home/actions/kinds/flags/link_kinds/analyses/analysis/
requirements/requirement/graph/clusters/orphans/contradictions/
flagged reads (paged, creating nothing) and analyze/corpus/report
(POST-only, so spec text and file paths never ride a query string).
The brain tool delegates to the same query, legacy shapes kept.
Validation runs before any store or file is touched; a missing
analysis/requirement is not_found, a corrupt store/row or symlinked
spec is refused by name, and no path or spec text is ever echoed in
an error.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from .paper_reader import _llm_from_context

__all__ = [
    "REQUIREMENTS_QUERY_ACTIONS",
    "format_requirements_query",
    "register",
    "requirements_is_write",
    "requirements_query",
]

REQUIREMENTS_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "flags", "link_kinds",
    "analyses", "analysis", "requirements", "requirement",
    "graph", "clusters", "orphans", "contradictions", "flagged",
    "analyze", "corpus", "report")
_RQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "analyses", "show": "analysis",
               "smells": "flags", "summary": "graph",
               "links": "link_kinds"}
_RQ_WRITE_ACTIONS = frozenset(("analyze", "corpus", "report"))
_RQ_SOURCE = (
    "Devon requirements organ (nomorals.documents.requirements — "
    "modal-pattern extraction with verbatim spans, smell lexicon, "
    "TF-IDF/LSA similarity + keyword dependency graph, brain-rung "
    "contradiction judgments citation-validated, durable analysis "
    "store; provenance the owner's own specification, nothing "
    "invented, code rung never emits contradicts)")
_RQ_RELEVANCE = {
    "query": ("actions", "kinds", "flags", "link_kinds",
              "analyses", "requirements", "flagged"),
    "analysis_id": ("analysis", "requirements", "requirement",
                    "graph", "clusters", "orphans",
                    "contradictions", "flagged", "report"),
    "requirement_id": ("requirement",),
    "kind": ("requirements", "flagged"),
    "flag": ("requirements", "flagged"),
    "text": ("analyze",),
    "path": ("analyze",),
    "paths": ("corpus",),
    "doc_ref": ("analyze",),
    "use_lsa": ("analyze", "corpus"),
    "min_score": ("clusters",),
}
_KIND_ROWS = (
    ("functional", "what the system does"),
    ("quality", "how well: performance, security, usability cues"),
    ("constraint", "never/compliance/licence/platform limits"),
    ("unknown", "explicit id with no modal or imperative cue"),
)


def requirements_is_write(action: Any) -> bool:
    """True when the action writes or carries spec content
    (POST-only): analyze, corpus, report."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _RQ_ALIASES.get(act, act) in _RQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    for attr in ("home_path", "home"):
        home = getattr(settings, attr, None)
        if isinstance(home, (str, os.PathLike)) and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals (wave 218 blank-NM_HOME fix)."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _rq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _RQ_SOURCE, **extra}
    out["reply"] = format_requirements_query(out)
    return out


def _rq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub_ref(ref: Any) -> str:
    """A stored doc_ref may be the owner's file path; replies name
    the document, never the path that reached it."""
    text = str(ref or "")
    if text.startswith("corpus:"):
        return "corpus"
    if "/" in text or "\\" in text:
        return Path(text).name or "document"
    return text


def _analysis_rows(analysis: Any, limit: int, offset: int,
                   rows: list[dict[str, Any]] | None = None
                   ) -> dict[str, Any]:
    req_rows = rows if rows is not None else [
        r.to_dict() for r in analysis.requirements]
    page, paging = _rq_page(req_rows, limit, offset)
    return {
        "analysis_id": analysis.analysis_id,
        "doc_ref": _scrub_ref(analysis.doc_ref),
        "doc_title": analysis.doc_title,
        "doc_revision": analysis.doc_revision,
        "created_at": analysis.created_at,
        "rung": analysis.rung,
        "brain_rung": analysis.brain_rung,
        "summary": analysis.summary,
        "requirements": page,
        **paging,
    }


def requirements_query(action: str = "status", *, query: str = "",
                       analysis_id: str = "",
                       requirement_id: str = "",
                       kind: str = "", flag: str = "",
                       text: Any = None, path: Any = None,
                       paths: Any = None, doc_ref: str = "",
                       use_lsa: Any = None, min_score: Any = None,
                       limit: Any = 20, offset: Any = 0,
                       home: Any = None, context: Any = None,
                       llm_fn: Any = None) -> dict[str, Any]:
    """Compose the requirements organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. Validation runs before any store or file is touched;
    reads create nothing."""
    from ..documents.requirements import (
        AMBIGUOUS_TERMS, FLAG_KINDS, LINK_KINDS, LINK_METHODS,
        REQUIREMENT_KINDS, SIMILARITY_THRESHOLD, UNVERIFIABLE_CUES,
        WEAK_VERBS, RequirementGraph, analyze_corpus,
        analyze_document, format_requirements_reply,
        open_requirements_store, render_report_markdown,
        write_report)

    if action is not None and not isinstance(action, str):
        return _rq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _RQ_ALIASES.get(raw, raw)
    if action not in REQUIREMENTS_QUERY_ACTIONS:
        return _rq_err(
            "unknown requirements action — one of "
            f"{', '.join(REQUIREMENTS_QUERY_ACTIONS)}")
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _rq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _rq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _rq_err("home must be a non-blank path", action=action)
    fields: dict[str, Any] = {
        "query": query, "analysis_id": analysis_id,
        "requirement_id": requirement_id, "kind": kind,
        "flag": flag, "text": text, "path": path, "paths": paths,
        "doc_ref": doc_ref, "use_lsa": use_lsa,
        "min_score": min_score}
    for fname in ("query", "analysis_id", "requirement_id",
                  "kind", "flag", "doc_ref"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _rq_err(f"{fname} must be a string", action=action)
        fields[fname] = (value or "").strip()
    if text is not None and not isinstance(text, str):
        return _rq_err("text must be a string", action=action)
    if path is not None and not isinstance(path, (str, os.PathLike)):
        return _rq_err("path must be a file path", action=action)
    if paths is not None:
        # A bare string is never char-split (or comma-split) here:
        # corpus takes a list of paths, named as such.
        if not isinstance(paths, (list, tuple)) or not all(
                isinstance(p, (str, os.PathLike)) and str(p).strip()
                for p in paths):
            return _rq_err(
                "paths must be a list of non-blank file paths",
                action=action)
        fields["paths"] = [os.fspath(p).strip() for p in paths]
    if use_lsa is not None and not isinstance(use_lsa, bool):
        return _rq_err("use_lsa must be a boolean", action=action)
    if min_score is not None and (
            isinstance(min_score, bool)
            or not isinstance(min_score, (int, float))
            or min_score != min_score
            or min_score in (float("inf"), float("-inf"))
            or not 0.0 <= float(min_score) <= 1.0):
        return _rq_err("min_score must be a number between 0 and 1",
                       action=action)
    if llm_fn is not None and not callable(llm_fn):
        return _rq_err("llm_fn must be callable", action=action)
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped.
    for fname, actions in _RQ_RELEVANCE.items():
        value = fields[fname]
        present = value not in (None, "", [])
        if present and action not in actions:
            return _rq_err(
                f"{fname} does not belong to requirements {action}",
                action=action)
    if fields["kind"] and fields["kind"] not in REQUIREMENT_KINDS:
        return _rq_err(
            "unknown requirement kind — one of "
            f"{', '.join(sorted(REQUIREMENT_KINDS))}", action=action)
    if fields["flag"] and fields["flag"] not in FLAG_KINDS:
        return _rq_err(
            "unknown quality flag — one of "
            f"{', '.join(sorted(FLAG_KINDS))}", action=action)
    needs_analysis = action in (
        "analysis", "requirements", "requirement", "graph",
        "clusters", "orphans", "contradictions", "flagged",
        "report")
    if needs_analysis and not fields["analysis_id"]:
        return _rq_err(f"{action} needs an analysis_id",
                       action=action)
    if action == "requirement" and not fields["requirement_id"]:
        return _rq_err("requirement needs a requirement_id",
                       action=action)
    if action == "analyze" and (text is None) == (path is None):
        return _rq_err(
            "analyze needs exactly one of text or path",
            action=action)
    if action == "analyze" and text is not None and not text.strip():
        return _rq_err("text must be a non-blank spec", action=action)
    if action == "analyze" and path is not None \
            and not str(path).strip():
        return _rq_err("path must be a non-blank file path",
                       action=action)
    if action == "corpus" and not fields["paths"]:
        return _rq_err("corpus needs paths (a list of file paths)",
                       action=action)

    resolved_home = _resolve_home(context, home)
    needle = fields["query"].lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _RQ_SOURCE, **extra}
        out["reply"] = format_requirements_query(out)
        return out

    try:
        if action == "home":
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _RQ_WRITE_ACTIONS}
                    for act in REQUIREMENTS_QUERY_ACTIONS
                    if needle in act]
            page, paging = _rq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _RQ_WRITE_ACTIONS), **paging)
        if action == "kinds":
            rows = [{"kind": name, "meaning": meaning}
                    for name, meaning in _KIND_ROWS
                    if needle in name or needle in meaning]
            page, paging = _rq_page(rows, limit, offset)
            return base(kinds=page, **paging)
        if action == "flags":
            lexicon = {
                "ambiguous": list(AMBIGUOUS_TERMS),
                "weak_verb": list(WEAK_VERBS),
                "unverifiable": list(UNVERIFIABLE_CUES),
                "incomplete": ["TBD/TODO, to-be-determined, "
                               "dangling reference, trailing ?/…"],
                "compound": ["two or more modal verbs in one "
                             "statement"],
            }
            rows = [{"flag": name, "evidence_terms": lexicon[name],
                     "terms": len(lexicon[name])}
                    for name in sorted(FLAG_KINDS)
                    if needle in name or any(
                        needle in term.lower()
                        for term in lexicon[name])]
            page, paging = _rq_page(rows, limit, offset)
            return base(flags=page, **paging)
        if action == "link_kinds":
            rows = [
                {"kind": "similar", "methods": ["tfidf_cosine",
                                                "lsa_cosine"],
                 "threshold": SIMILARITY_THRESHOLD,
                 "judgment": False},
                {"kind": "depends", "methods": ["keyword"],
                 "threshold": None, "judgment": False},
                {"kind": "contradicts", "methods": ["brain"],
                 "threshold": None, "judgment": True},
            ]
            rows = [r for r in rows if needle in r["kind"]]
            page, paging = _rq_page(rows, limit, offset)
            return base(link_kinds=page,
                        methods=sorted(LINK_METHODS), **paging)

        store = open_requirements_store(resolved_home)
        store_note: dict[str, Any] = {}
        if store.corrupt:
            store_note["store_corrupt"] = True
        if store.corrupt_ids:
            store_note["corrupt_analyses"] = len(store.corrupt_ids)
        if store.quarantined:
            store_note["store_quarantined"] = store.quarantined

        if action == "status":
            rows = store.list()
            brain = llm_fn if llm_fn is not None else (
                _llm_from_context(context) if context else None)
            return base(
                home=resolved_home,
                analyses=len(rows),
                requirements=sum(r["requirements"] for r in rows),
                latest=rows[-1]["analysis_id"] if rows else "",
                brain_rung=("available" if brain is not None
                            else "skipped: no brain available"),
                kinds=sorted(REQUIREMENT_KINDS),
                flags=sorted(FLAG_KINDS),
                link_kinds=sorted(LINK_KINDS),
                **store_note)
        if action == "analyses":
            rows = [{**r, "doc_ref": _scrub_ref(r["doc_ref"])}
                    for r in store.list()
                    if needle in r["analysis_id"].lower()
                    or needle in _scrub_ref(r["doc_ref"]).lower()
                    or needle in r["doc_title"].lower()]
            page, paging = _rq_page(rows, limit, offset)
            return base(analyses=page, **store_note, **paging)

        if action in ("analyze", "corpus"):
            brain = llm_fn if llm_fn is not None else (
                _llm_from_context(context) if context else None)
            if action == "analyze":
                analysis = analyze_document(
                    text=text, path=path,
                    doc_ref=fields["doc_ref"] or None,
                    use_lsa=True if use_lsa is None else use_lsa,
                    llm_fn=brain, store=store)
            else:
                # Validate every file before parsing any: a corpus
                # that fails part-way stores nothing.
                from ..documents.parsers import parse_path
                docs = []
                for wanted in fields["paths"]:
                    candidate = Path(wanted)
                    if candidate.is_symlink():
                        return _rq_err(
                            "a corpus path is a symlink; pass the "
                            "real file", kind="refused",
                            action=action)
                    if not candidate.is_file():
                        return _rq_err(
                            "a corpus file does not exist",
                            kind="not_found", action=action)
                for wanted in fields["paths"]:
                    try:
                        docs.append(parse_path(wanted))
                    except Exception:  # noqa: BLE001 — named
                        return _rq_err(
                            "a corpus file could not be parsed",
                            kind="refused", action=action)
                analysis = analyze_corpus(
                    docs, llm_fn=brain,
                    use_lsa=True if use_lsa is None else use_lsa,
                    store=store)
            if not analysis.ok:
                kind_name = ("not_found" if "no such file"
                             in analysis.error else
                             "refused" if "symlink" in analysis.error
                             else "bad_input")
                return _rq_err(analysis.error or "analysis failed",
                               kind=kind_name, action=action)
            out = _analysis_rows(analysis, limit, offset)
            out["reply_text"] = format_requirements_reply(analysis)
            return base(**out, **store_note)

        # Everything left reads one stored analysis.
        try:
            analysis = store.get(fields["analysis_id"])
        except ValueError:
            return _rq_err(
                "that stored analysis is damaged",
                kind="refused", action=action)
        if analysis is None:
            return _rq_err("no such analysis", kind="not_found",
                           action=action)
        graph = RequirementGraph(analysis.requirements)
        if action == "analysis":
            out = _analysis_rows(analysis, limit, offset)
            out["reply_text"] = format_requirements_reply(analysis)
            return base(**out, **store_note)
        if action in ("requirements", "flagged"):
            rows = []
            for req in analysis.requirements:
                if action == "flagged" and not req.quality_flags:
                    continue
                if fields["kind"] and req.kind != fields["kind"]:
                    continue
                if fields["flag"] and not any(
                        f.kind == fields["flag"]
                        for f in req.quality_flags):
                    continue
                if needle and needle not in req.id.lower() \
                        and needle not in req.text.lower():
                    continue
                rows.append(req.to_dict())
            page, paging = _rq_page(rows, limit, offset)
            key = "flagged" if action == "flagged" else "requirements"
            return base(analysis_id=analysis.analysis_id,
                        **{key: page}, **store_note, **paging)
        if action == "requirement":
            for req in analysis.requirements:
                if req.id == fields["requirement_id"]:
                    return base(
                        analysis_id=analysis.analysis_id,
                        requirement=req.to_dict(),
                        neighbors=graph.neighbors(req.id),
                        **store_note)
            return _rq_err("no such requirement", kind="not_found",
                           action=action)
        if action == "graph":
            summary = graph.summary()
            rows = [{"measure": key, "value": value}
                    for key, value in summary.items()]
            page, paging = _rq_page(rows, limit, offset)
            return base(analysis_id=analysis.analysis_id,
                        graph=summary, measures=page,
                        **store_note, **paging)
        if action == "clusters":
            threshold = (SIMILARITY_THRESHOLD if min_score is None
                         else float(min_score))
            rows = [{"cluster": members, "size": len(members)}
                    for members in graph.clusters(threshold)]
            page, paging = _rq_page(rows, limit, offset)
            return base(analysis_id=analysis.analysis_id,
                        clusters=page, min_score=threshold,
                        **store_note, **paging)
        if action == "orphans":
            rows = [{"requirement_id": rid}
                    for rid in graph.orphans()]
            page, paging = _rq_page(rows, limit, offset)
            return base(analysis_id=analysis.analysis_id,
                        orphans=page, **store_note, **paging)
        if action == "contradictions":
            rows = graph.contradictions()
            page, paging = _rq_page(rows, limit, offset)
            return base(analysis_id=analysis.analysis_id,
                        contradictions=page,
                        judgment=True, **store_note, **paging)
        if action == "report":
            try:
                report_path = write_report(analysis, resolved_home)
            except ValueError:
                return _rq_err(
                    "report write refused (unsafe name or symlink)",
                    kind="refused", action=action)
            except OSError:
                return _rq_err(
                    "report could not be written",
                    kind="unavailable", action=action)
            return base(analysis_id=analysis.analysis_id,
                        report_file=report_path.name,
                        report=render_report_markdown(analysis),
                        **store_note)
    except FileNotFoundError:
        return _rq_err("a requirements organ file is missing",
                       kind="not_found", action=action)
    except PermissionError:
        return _rq_err("requirements store is not accessible",
                       kind="unavailable", action=action)
    except ValueError:
        return _rq_err("requirements request refused",
                       kind="refused", action=action)
    except Exception as exc:  # noqa: BLE001 — honest report
        return _rq_err(
            f"requirements failed: {type(exc).__name__}",
            kind="upstream", action=action)
    return _rq_err("unknown requirements action", action=action)


def format_requirements_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI surfaces."""
    if not isinstance(out, dict):
        return "requirements: no result"
    if not out.get("ok"):
        return f"requirements: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action == "status":
        return (f"requirements: {out.get('analyses', 0)} stored "
                f"analysis(es), {out.get('requirements', 0)} "
                f"requirements; brain rung "
                f"{out.get('brain_rung', '')}"
                + ("; store corrupt — bytes preserved for "
                   "quarantine on next save"
                   if out.get("store_corrupt") else ""))
    if action == "home":
        return f"requirements home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"] for r in out.get("catalogue", []))
        return (f"requirements actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action in ("kinds", "flags", "link_kinds"):
        rows = out.get(action, [])
        key = "kind" if action != "flags" else "flag"
        return (f"requirements {action}: "
                + ", ".join(str(r.get(key, "")) for r in rows))
    if action == "analyses":
        if not out.get("analyses"):
            return "requirements: no stored analyses yet"
        lines = [f"  {r['analysis_id']}: {r['requirements']} "
                 f"requirements from {r['doc_ref'] or r['doc_title']}"
                 for r in out["analyses"]]
        return "requirements analyses:\n" + "\n".join(lines)
    if action in ("analysis", "analyze", "corpus"):
        return str(out.get("reply_text")
                   or f"requirements: {out.get('total', 0)} found")
    if action in ("requirements", "flagged"):
        rows = out.get(action, [])
        lines = [f"  {r['id']} [{r['kind']}] {r['text']}"
                 for r in rows]
        return (f"requirements {action} ({out.get('count', 0)} of "
                f"{out.get('total', 0)}):\n" + "\n".join(lines)
                if lines else f"requirements: no {action} match")
    if action == "requirement":
        req = out.get("requirement") or {}
        return f"{req.get('id')} [{req.get('kind')}] {req.get('text')}"
    if action == "graph":
        graph = out.get("graph") or {}
        return (f"requirements graph: {graph.get('requirements', 0)} "
                f"requirements, {graph.get('similar_links', 0)} "
                f"similar, {graph.get('depends_links', 0)} depends, "
                f"{graph.get('contradictions', 0)} contradictions, "
                f"{graph.get('clusters', 0)} clusters, "
                f"{graph.get('orphans', 0)} unlinked")
    if action == "clusters":
        rows = out.get("clusters", [])
        return ("requirements clusters: "
                + ("; ".join(", ".join(r["cluster"]) for r in rows)
                   or "none"))
    if action == "orphans":
        rows = out.get("orphans", [])
        return ("requirements unlinked: "
                + (", ".join(r["requirement_id"] for r in rows)
                   or "none"))
    if action == "contradictions":
        rows = out.get("contradictions", [])
        if not rows:
            return "requirements: no contradictions found"
        return ("requirements contradictions (brain judgments, "
                "open to override):\n" + "\n".join(
                    f"  {r['a']} vs {r['b']}: {r['reason']}"
                    for r in rows))
    if action == "report":
        return (f"requirements report written: "
                f"{out.get('report_file')}")
    return "requirements: ok"


def register(registry: Any) -> None:
    """Attach the ``analyze_requirements`` tool to a registry."""
    context = registry.context

    @registry.register(
        "analyze_requirements",
        description=(
            "Requirements analysis (dynavio REA core) — pull every "
            "requirement out of a spec, flag the ambiguous ones, and "
            "find where a document contradicts itself. Give it a "
            "specification as pasted text, a file path, or several "
            "file paths as one corpus, and get each requirement "
            "statement extracted with its exact span in the source, "
            "categorized (functional / quality / constraint), scored "
            "against the requirement smells (ambiguous, weak verb, "
            "unverifiable, incomplete, compound — each with its "
            "evidence word), and linked into a graph (similar, "
            "depends). The brain rung adds contradiction judgments — "
            "labelled as judgments with reasons, open to override. "
            "Ask 'pull every requirement out of this spec' or 'where "
            "does this document contradict itself?'. action=<analyze|"
            "corpus|list|show|report|status|requirements|graph|"
            "clusters|orphans|contradictions|flagged>; analyze takes "
            "text=<pasted spec> or path=<file path>; corpus takes "
            "paths=<comma-separated file paths> to analyze several "
            "documents as one pooled graph; list shows past analyses; "
            "show/report/graph take analysis_id=<id>. A missing file, "
            "an unknown action, or an analysis with no input is "
            "refused honestly — no requirement, span, or link is ever "
            "invented. Returns ok, analysis_id, requirements, "
            "summary, reply, or error."
        ),
        capability=Capability.MEM_WRITE,
    )
    def analyze_requirements_tool(
        text: str = "",
        path: str = "",
        paths: str = "",
        action: str = "analyze",
        analysis_id: str = "",
        requirement_id: str = "",
        query: str = "",
        kind: str = "",
        flag: str = "",
        use_lsa: bool = True,
        limit: int = 100000,
        offset: int = 0,
    ) -> dict[str, Any]:
        # Legacy shapes over the same query: analyze/corpus/show
        # return the full analysis dict + reply, list the analyses,
        # report the markdown + its file path. An unknown action
        # refuses — it no longer falls through to analyze.
        if not isinstance(action, str) or not action.strip():
            return {"ok": False,
                    "error": "action must be a non-blank string"}
        act = action.strip().lower().replace("-", "_")
        legacy = {"list": "analyses", "show": "analysis"}
        query_action = legacy.get(act, act)
        wanted_paths = None
        if act == "corpus":
            if isinstance(paths, (list, tuple)):
                wanted_paths = list(paths)
            elif isinstance(paths, str):
                wanted_paths = [p.strip() for p in paths.split(",")
                                if p.strip()]
            else:
                return {"ok": False,
                        "error": "paths must be a comma-separated "
                                 "string or a list of file paths"}
        out = requirements_query(
            query_action, query=query, analysis_id=analysis_id,
            requirement_id=requirement_id, kind=kind, flag=flag,
            text=text if act == "analyze" and text else None,
            path=path if act == "analyze" and path else None,
            paths=wanted_paths,
            use_lsa=use_lsa if act in ("analyze", "corpus") else None,
            limit=limit, offset=offset, context=context)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error"),
                    "error_kind": out.get("error_kind"),
                    "reply": out.get("reply")}
        if act == "list":
            return {"ok": True, "analyses": out["analyses"]}
        if act == "report":
            home = _resolve_home(context)
            report_path = (Path(home) / "data"
                           / "requirements_reports"
                           / out["report_file"])
            return {"ok": True,
                    "analysis_id": out["analysis_id"],
                    "report_path": str(report_path),
                    "report": out["report"]}
        if act in ("analyze", "corpus", "show"):
            legacy_out = {key: out[key] for key in (
                "analysis_id", "doc_ref", "doc_title",
                "doc_revision", "created_at", "rung",
                "brain_rung", "summary", "requirements")}
            legacy_out["ok"] = True
            legacy_out["reply"] = out.get("reply_text") \
                or out.get("reply")
            return legacy_out
        return out
