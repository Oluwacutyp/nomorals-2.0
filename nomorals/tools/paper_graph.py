"""Paper-graph tool: ``paper_graph`` — the citation neighbourhood.

Devon hands over a paper and gets the web of papers around it:
what it cites, what cites it, the papers close to it by shared
citations — counted from open citation data (OpenAlex), with the
clusters named and a reading order that says what to read next
and why. The tool is a thin surface over
:mod:`nomorals.research.paper_graph`, the Connected Papers core
beside the evidence and consensus organs — one retrieval path,
no second corpus. The diagram comes back as a plain spec (data);
the caller renders it through the scene organ — this tool never
imports visuals. A seed with no paper is refused honestly, never
invented.

Wave 197 composes the organ into one validated query surface —
``paper_graph_query`` + ``format_paper_graph_query`` — for
endpoint / brain / plain-words parity. No second corpus or
store: status/home/actions/depths page the action and depth
catalogues, reviews/review/latest page and read the stored
graphs exactly, nodes/edges/clusters/reading/prior/derivative
page one stored graph's own rows, diagram hands out the organ's
plain spec, and map runs the organ's own build (which records
even a miss, so it is visible). Reads create nothing; map is
POST-only (a seed title or DOI never rides a query string, and
it ingests what OpenAlex answers). All validation runs before
the store or the network is touched; an unknown review is
not_found, a stored miss has no graph to page (refused), an
unwritable store is unavailable, and an organ failure is
upstream — never an invented paper, citation or cluster.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.paths import nm_home
from ..core.policy import Capability
from ..research.paper_graph import (
    DEPTH_LIMITS,
    GRAPH_FILENAME,
    PaperGraph,
    build_graph,
    format_graph_reply,
    graph_diagram,
    open_graph_store,
)

__all__ = ["register", "PAPER_GRAPH_QUERY_ACTIONS",
           "paper_graph_is_write", "paper_graph_query",
           "format_paper_graph_query"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if home else None


# ── paper_graph_query: parity composition (Wave 197) ─────────────
# Composes the paper-graph organ exactly — the same store, seed
# resolution, similarity counting and diagram spec the brain tool
# and the plain-words hook drive. Validation (unknown action,
# bool/non-int paging, garbage-typed or irrelevant fields, a
# missing review_id/seed, a depth that is not quick/deep) runs
# before the store is opened or any leg is called.

PAPER_GRAPH_QUERY_ACTIONS = (
    "status", "home", "actions", "depths", "reviews", "review",
    "latest", "nodes", "edges", "clusters", "reading", "prior",
    "derivative", "diagram", "map")
_PG_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "reviews", "show": "review", "get": "review",
               "graph": "diagram", "search": "map",
               "prior_works": "prior",
               "derivative_works": "derivative",
               "read_next": "reading"}
_PG_WRITE_ACTIONS = frozenset(("map",))
_PG_SOURCE = (
    "Devon paper-graph organ (nomorals.research.paper_graph — "
    "the citation neighbourhood around a seed paper, counted "
    "from open citation data: OpenAlex reference lists, with "
    "Semantic Scholar only to resolve a seed; co-citation + "
    "bibliographic coupling, pure counting, deterministic; a "
    "graph over N papers is a neighbourhood, not the whole field)")
_GRAPH_ACTIONS = ("nodes", "edges", "clusters", "reading",
                  "prior", "derivative", "diagram")


def paper_graph_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    map resolves a seed over the network and records the graph
    (even a miss) in the store."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PG_ALIASES.get(act, act) in _PG_WRITE_ACTIONS


def _pg_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _PG_SOURCE, **extra}


def _pg_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _depth_rows() -> list[dict[str, Any]]:
    return [{"name": name, **limits,
             "note": ("seed references / citing papers / drawn "
                      "nodes fetched at this depth; 0 = unlimited")}
            for name, limits in DEPTH_LIMITS.items()]


def paper_graph_query(action: str = "status", *, query: str = "",
                      review_id: str = "", depth: Any = None,
                      limit: Any = 20, offset: Any = 0,
                      home: Any = None, context: Any = None,
                      fetch_json: Any = None) -> dict[str, Any]:
    """Compose the paper graph exactly. ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip.
    ``depth`` (map only) is quick or deep; anything else is
    refused before any leg is called."""
    if action is not None and not isinstance(action, str):
        return _pg_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PG_ALIASES.get(raw, raw)
    if action not in PAPER_GRAPH_QUERY_ACTIONS:
        return _pg_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(PAPER_GRAPH_QUERY_ACTIONS)}",
            action=action)
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pg_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pg_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for name, value in (("query", query),
                        ("review_id", review_id)):
        if value is not None and not isinstance(value, str):
            return _pg_err(f"{name} must be a string", action=action)
    query = (query or "").strip()
    review_id = (review_id or "").strip()
    if home is not None and not isinstance(home, (str, Path)):
        return _pg_err("home must be a string", action=action)
    if fetch_json is not None and not callable(fetch_json):
        return _pg_err("fetch_json must be callable", action=action)
    if depth is None:
        depth_word = "quick"
    elif isinstance(depth, str) and depth.strip().lower() \
            in DEPTH_LIMITS:
        depth_word = depth.strip().lower()
    else:
        return _pg_err("depth must be quick or deep", action=action)

    # Field relevance: a field the action cannot use is refused by
    # name, never silently dropped.
    relevance = {
        "query": ("actions", "reviews", "nodes", "edges",
                  "clusters", "reading", "prior", "derivative",
                  "map"),
        "review_id": ("review",) + _GRAPH_ACTIONS,
    }
    given = {"query": query, "review_id": review_id}
    for name, actions in relevance.items():
        if given[name] and action not in actions:
            return _pg_err(
                f"{name} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if depth is not None and action != "map":
        return _pg_err(
            f"depth belongs to map; {action} does not take it",
            action=action)
    if fetch_json is not None and action != "map":
        return _pg_err(
            f"fetch_json belongs to map; {action} does not take it",
            action=action)
    if action == "map" and not query:
        return _pg_err("map needs query= a paper title or DOI",
                       action=action)
    if action in ("review",) + _GRAPH_ACTIONS and not review_id:
        return _pg_err(f"{action} needs review_id= a stored graph id",
                       action=action)

    home_path = (Path(home).expanduser() if home
                 else Path(_home_from_context(context)).expanduser()
                 if _home_from_context(context) else nm_home())
    store_file = home_path / "data" / GRAPH_FILENAME
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PAPER_GRAPH_QUERY_ACTIONS),
        "post_only": [a for a in PAPER_GRAPH_QUERY_ACTIONS
                      if paper_graph_is_write(a)],
        "home": str(home_path), "source": _PG_SOURCE}

    if action in ("status", "home", "actions", "depths") \
            and not store_file.exists():
        # Catalogue + counts on a fresh home, creating nothing.
        rows = ([{"name": a, "write": paper_graph_is_write(a)}
                 for a in PAPER_GRAPH_QUERY_ACTIONS
                 if not query or query.lower() in a]
                if action != "depths" else _depth_rows())
        page, meta = _pg_page(rows, limit, offset)
        out = {**base, "catalogue": page, **meta, "reviews": 0,
               "graphs": 0, "misses": 0, "depths": _depth_rows(),
               "store": str(store_file),
               "note": ("reads create nothing; map a paper with "
                        "“papers around <title or DOI>” and I count "
                        "its citation neighbourhood from OpenAlex")}
        out["reply"] = format_paper_graph_query(out)
        return out
    if action in ("reviews", "review", "latest") \
            + _GRAPH_ACTIONS and not store_file.exists():
        if action == "reviews":
            out = {**base, "reviews": [], "count": 0, "total": 0,
                   "has_more": False}
            out["reply"] = format_paper_graph_query(out)
            return out
        return _pg_err(
            "no paper graphs stored yet — map a paper first"
            if action == "latest" else
            f"no paper graph {review_id!r}",
            kind="not_found", action=action)

    corrupt_before = (len(list(store_file.parent.glob(
        f"{GRAPH_FILENAME}.corrupt-*")))
        if store_file.parent.is_dir() else 0)
    try:
        store = open_graph_store(home_path)
    except (OSError, ValueError) as exc:
        return _pg_err(f"paper-graph store unavailable: {exc}",
                       kind="unavailable", action=action)
    quarantined = bool(getattr(store, "quarantined", "")) or (
        len(list(store_file.parent.glob(
            f"{GRAPH_FILENAME}.corrupt-*"))) > corrupt_before
        if store_file.parent.is_dir() else False)
    if quarantined:
        base["store_quarantined"] = True
        base["note"] = ("the stored paper graphs were corrupt; "
                        "the organ quarantined them aside and "
                        "re-seeded empty — nothing was silently "
                        "emptied")

    try:
        if action in ("status", "home", "actions", "depths"):
            rows = ([{"name": a, "write": paper_graph_is_write(a)}
                     for a in PAPER_GRAPH_QUERY_ACTIONS
                     if not query or query.lower() in a]
                    if action != "depths" else _depth_rows())
            page, meta = _pg_page(rows, limit, offset)
            listed = store.list()
            out = {**base, "catalogue": page, **meta,
                   "reviews": len(listed),
                   "graphs": sum(1 for r in listed if r["ok"]),
                   "misses": sum(1 for r in listed if not r["ok"]),
                   "depths": _depth_rows(),
                   "store": str(store_file)}
            out["reply"] = format_paper_graph_query(out)
            return out
        if action == "reviews":
            rows = store.list()
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["seed"].lower()
                        or needle in r["seed_query"].lower()
                        or needle in r["id"].lower()]
            page, meta = _pg_page(rows, limit, offset)
            out = {**base, "reviews": page, **meta}
            out["reply"] = format_paper_graph_query(out)
            return out
        if action == "map":
            answer = build_graph(home_path, query, depth=depth_word,
                                 store=store, fetch_json=fetch_json)
            if not answer.get("ok"):
                reason = str(answer.get("error") or "no paper found")
                kind = ("refused" if "no OpenAlex record" in reason
                        else "not_found")
                return _pg_err(
                    reason, kind=kind, action=action,
                    review_id=answer.get("review_id", ""),
                    seed=query,
                    sources=answer.get("sources") or [],
                    reply=answer.get("reply") or reason)
            graph = PaperGraph.from_dict(answer.get("graph") or {})
            out = {**base, "review_id": answer["review_id"],
                   "seed": query, "depth": depth_word,
                   "graph": answer["graph"],
                   "diagram": answer.get("diagram")
                   or graph_diagram(graph),
                   "sources": answer.get("sources") or [],
                   "nodes": len(graph.nodes),
                   "edges": len(graph.edges),
                   "pool_size": graph.pool_size,
                   "reply": answer.get("reply")
                   or format_graph_reply(answer)}
            return out

        review = (store.latest() if action == "latest"
                  else store.get(review_id))
        if review is None:
            return _pg_err(
                "no paper graphs stored yet — map a paper first"
                if action == "latest" else
                f"no paper graph {review_id!r}",
                kind="not_found", action=action)
        rid = str(review.get("id") or review_id)
        graph_data = review.get("graph")
        if action in ("review", "latest"):
            shown = {k: v for k, v in review.items()
                     if k != "graph"}
            out = {**base, "review_id": rid, "review": shown,
                   "graph": graph_data,
                   "sources": review.get("sources") or []}
            if isinstance(graph_data, dict):
                out["reply"] = format_graph_reply(
                    {**review, "ok": True})
            else:
                out["reply"] = (
                    f"Paper graph {rid}: no graph drawn — "
                    f"{review.get('error') or 'seed not mapped'}. "
                    "The miss is recorded so it is visible; "
                    "nothing was invented.")
            return out
        if not isinstance(graph_data, dict):
            return _pg_err(
                f"paper graph {rid} has no graph to page — "
                f"{review.get('error') or 'seed not mapped'}",
                kind="refused", action=action, review_id=rid)
        graph = PaperGraph.from_dict(graph_data)
        by_id = {n.paper_id: n for n in graph.nodes}
        needle = query.lower()

        def _matches(*texts: Any) -> bool:
            return not needle or any(
                needle in str(t or "").lower() for t in texts)

        if action == "diagram":
            out = {**base, "review_id": rid,
                   "seed": review.get("seed", ""),
                   "seed_title": graph.seed_title,
                   "diagram": graph_diagram(graph),
                   "nodes": len(graph.nodes),
                   "edges": len(graph.edges)}
            out["reply"] = format_paper_graph_query(out)
            return out
        if action == "nodes":
            rows = [n.to_dict() for n in graph.nodes
                    if _matches(n.title, n.paper_id, n.doi)]
            key = "nodes"
        elif action == "edges":
            rows = [{**e.to_dict(), "raw": e.raw,
                     "a_title": by_id[e.a].title if e.a in by_id
                     else "", "b_title": by_id[e.b].title
                     if e.b in by_id else ""}
                    for e in graph.edges
                    if _matches(e.a, e.b,
                                by_id[e.a].title if e.a in by_id
                                else "",
                                by_id[e.b].title if e.b in by_id
                                else "")]
            key = "edges"
        elif action == "clusters":
            rows = [{**c.to_dict(), "size": c.size,
                     "stands_alone": c.stands_alone}
                    for c in graph.clusters
                    if _matches(c.name, c.id, c.top_paper_id)]
            key = "clusters"
        elif action == "reading":
            rows = [{**s.to_dict(),
                     "title": by_id[s.paper_id].title
                     if s.paper_id in by_id else ""}
                    for s in graph.reading
                    if _matches(s.paper_id, s.reason,
                                by_id[s.paper_id].title
                                if s.paper_id in by_id else "")]
            key = "reading"
        elif action == "prior":
            rows = [r for r in graph.prior_works
                    if _matches(r.get("title"), r.get("paper_id"))]
            key = "prior_works"
        else:  # derivative
            rows = [r for r in graph.derivative_works
                    if _matches(r.get("title"), r.get("paper_id"))]
            key = "derivative_works"
        page, meta = _pg_page(rows, limit, offset)
        out = {**base, "review_id": rid,
               "seed_title": graph.seed_title,
               "pool_size": graph.pool_size, key: page, **meta}
        out["reply"] = format_paper_graph_query(out)
        return out
    except OSError as exc:
        return _pg_err(f"paper-graph store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _pg_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — named, never invented
        return _pg_err(f"paper graph failed: {exc}",
                       kind="upstream", action=action)


def format_paper_graph_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else None
        return f"Paper graph: {error or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions", "depths"):
        lines.append(
            f"Paper graph: {out.get('graphs')} graph(s), "
            f"{out.get('misses')} recorded miss(es), "
            f"{out.get('reviews')} review(s) stored.")
        lines.append("Actions:")
        lines += [f"• {r['name']}"
                  + (" (write)" if r.get("write") else "")
                  + (f" — refs {r.get('refs')}, citing "
                     f"{r.get('citing')}, nodes {r.get('nodes')}"
                     if "refs" in r else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            "Say “papers around <title or DOI>” and I count the "
            "citation neighbourhood from OpenAlex — co-citation "
            "plus bibliographic coupling, clusters named, "
            "reading order included.")
    elif action == "reviews":
        lines.append(f"Paper graphs ({out.get('total')}):")
        lines += [f"• {r['seed'] or r['seed_query'] or r['id']} — "
                  f"{r['nodes']} paper(s) [{r['id']}]"
                  + ("" if r.get("ok")
                     else f" (no graph: {r.get('error')})")
                  for r in out.get("reviews") or []]
        if not out.get("reviews"):
            lines.append("None yet — map a paper first.")
    elif action in ("review", "latest", "map"):
        lines.append(str(out.get("reply") or ""))
    elif action == "diagram":
        lines.append(
            f"Graph for “{out.get('seed_title')}” — "
            f"{out.get('nodes')} papers, {out.get('edges')} edges; "
            "the diagram spec is in the diagram field, render it "
            "through the scene organ.")
    elif action == "nodes":
        lines.append(
            f"Papers around “{out.get('seed_title')}” "
            f"({out.get('total')}, pool {out.get('pool_size')}):")
        lines += [f"• {r['title']} ({r.get('year') or 'n.d.'}"
                  + (f", {r['citation_count']} citations"
                     if r.get("citation_count") else "")
                  + f") [{r['paper_id']}]"
                  for r in out.get("nodes") or []]
    elif action == "edges":
        lines.append(f"Similarity edges ({out.get('total')}):")
        lines += [f"• {r.get('a_title') or r['a']} ↔ "
                  f"{r.get('b_title') or r['b']} — co-citation "
                  f"{r['co_citation']}, coupling {r['coupling']}"
                  for r in out.get("edges") or []]
    elif action == "clusters":
        lines.append(f"Clusters ({out.get('total')}):")
        lines += [f"• {r['name']} [{r['id']}]"
                  for r in out.get("clusters") or []]
    elif action == "reading":
        lines.append(f"Read next ({out.get('total')}):")
        lines += [f"• {r.get('title') or r['paper_id']} — "
                  f"{r['reason']}"
                  for r in out.get("reading") or []]
    elif action == "prior":
        lines.append(
            f"Prior works, the foundations ({out.get('total')}):")
        lines += [f"• {r.get('title')} ({r.get('year') or 'n.d.'})"
                  f" — cited by {r.get('in_graph_citations')} "
                  "graph paper(s)"
                  for r in out.get("prior_works") or []]
    elif action == "derivative":
        lines.append(
            f"Derivative works, where the field went "
            f"({out.get('total')}):")
        lines += [f"• {r.get('title')} ({r.get('year') or 'n.d.'})"
                  f" — cites {r.get('graph_out_degree')} "
                  "graph paper(s)"
                  for r in out.get("derivative_works") or []]
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    if out.get("note"):
        lines.append(str(out["note"]))
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(line for line in lines if line)


def register(registry: Any) -> None:
    """Attach the ``paper_graph`` tool to a registry."""
    context = registry.context

    @registry.register(
        "paper_graph",
        description=(
            "Paper graph — the citation neighbourhood around a paper. "
            "Give it a paper (title or DOI) and get the web of papers "
            "around it from open citation data (OpenAlex): what it "
            "cites, what cites it, and the papers close to it by "
            "shared citations (co-citation + bibliographic coupling, "
            "pure counting, deterministic), with the clusters named "
            "(which papers form a school, which stand apart) and a "
            "reading order that says what to read next and why. "
            "action=<map|list|show|graph>; map takes "
            "query=<title or DOI> and depth=<quick|deep, default "
            "quick>; show/graph take review_id=<id from a previous "
            "map>. graph returns the diagram as plain spec data for "
            "the caller to render. A seed with no paper is refused "
            "honestly — no paper, citation or cluster is ever "
            "invented. Returns ok, review_id, graph, diagram, "
            "sources, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def paper_graph_tool(
        query: str = "",
        action: str = "map",
        review_id: str = "",
        depth: str = "quick",
    ) -> dict[str, Any]:
        # The brain tool drives the same composed query as the
        # endpoint and plain words — one surface, no second path.
        # Its historical shapes are preserved below.
        if action is not None and not isinstance(action, str):
            return {"ok": False, "error": "action must be a string"}
        act = str(action or "map").strip().lower().replace("-", "_")
        home = _home_from_context(context)
        if act == "list":
            out = paper_graph_query("reviews", home=home,
                                    limit=1000000)
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error"),
                        "error_kind": out.get("error_kind")}
            return {"ok": True, "reviews": out["reviews"]}
        if act in ("show", "graph"):
            out = paper_graph_query(
                "review" if act == "show" else "diagram",
                review_id=review_id if isinstance(review_id, str)
                else "", home=home)
            if not out.get("ok"):
                if out.get("error_kind") == "bad_input":
                    raise ValueError(
                        "paper_graph show/graph needs "
                        "review_id=<id>")
                return {"ok": False,
                        "review_id": (review_id or "").strip()
                        if isinstance(review_id, str) else "",
                        "error": out.get("error")}
            if act == "show":
                shown = dict(out["review"])
                shown["id"] = out["review_id"]
                shown["graph"] = out["graph"]
                shown["ok"] = True
                shown["reply"] = out["reply"]
                return shown
            return {"ok": True, "review_id": out["review_id"],
                    "seed": out.get("seed", ""),
                    "seed_title": out.get("seed_title", ""),
                    "diagram": out["diagram"],
                    "reply": out["reply"]}
        if act != "map":
            raise ValueError(
                f"unknown paper_graph action “{act}” — "
                "map|list|show|graph")
        if not isinstance(query, str) or not query.strip():
            raise ValueError(
                "paper_graph map needs query=<title or DOI>")
        out = paper_graph_query(
            "map", query=query, depth=depth, home=home)
        if not out.get("ok"):
            return {"ok": False, "seed": query.strip(),
                    "review_id": out.get("review_id", ""),
                    "graph": None, "error": out.get("error"),
                    "reply": out.get("reply") or out.get("error"),
                    "sources": out.get("sources") or []}
        return {"ok": True, "seed": out["seed"],
                "review_id": out["review_id"],
                "graph": out["graph"], "sources": out["sources"],
                "diagram": out["diagram"], "reply": out["reply"]}
