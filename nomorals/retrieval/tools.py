"""Retrieval tool + CLI surface — complete, coordinator-registerable.

Two registry tools (coordinator wires ``register`` into
``register_builtins``; nothing here edits the shared registry):

* ``retrieval`` (``db.write``) — the domain verbs: hybrid/keyword/
  semantic search over caller docs or the durable index, index
  upsert/remove/list/stats/doctor, batch search on parallel lanes,
  qrels evaluation (recall@k/MRR/nDCG), tokenize/embed/fuse/rerank.
* ``retrieval_department`` (``fs.read``) — corporation verbs ONLY:
  health/qa/speed/parallel/demo/learning/status/capabilities/
  backends/metrics. Domain/index verbs are refused here — an
  ``fs.read`` grant must never reach index write/clear/export.

Audience (claim #16 layer-3 shape): the durable index is a
private store and ``path`` is model-supplied, so every
index-touching verb requires a private audience (owner DM,
``context_scope.allow_cross_chat``); restricted/absent scope is
refused ``audience_restricted`` before the index is constructed.
Pure caller-data verbs (search over supplied docs, chunk,
tokenize, embed, fuse, rerank) and corporation verbs stay
available restricted. CLI is the local operator: explicit
private. Direct callers must opt in explicitly.

Every dispatch returns a plain dict, records true-label department
learning (success / ``errored``; unknown action is an honest error
naming the action list, never a silent success), and never raises
into the registry.  CLI: ``python -m nomorals.retrieval <action>
[--query ...] [--json '{...}']``.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Sequence

__all__ = ["register", "run_retrieval_tool", "main", "ACTIONS",
           "TOOL_SPECS"]

ACTIONS = (
    "search", "batch_search", "evaluate", "index_upsert",
    "index_upsert_many", "index_get", "index_remove", "index_list",
    "index_stats", "index_doctor", "index_export", "index_import",
    "index_clear", "tokenize", "embed", "fuse", "rerank", "chunk",
    "health", "qa", "speed", "parallel", "demo", "learning",
    "status", "capabilities", "backends", "metrics",
)

TOOL_SPECS = (
    {"name": "retrieval", "capability": "db.write",
     "description": "Retrieval spine: hybrid keyword+semantic search "
                    "with RRF fusion/MMR over caller docs or the "
                    "durable index; index upsert/remove/list/doctor, "
                    "parallel batch search, qrels evaluation "
                    "(recall@k/MRR/nDCG), tokenize/embed/fuse/rerank. "
                    "action=<verb> plus verb fields (query, docs, "
                    "doc, top, mode, path, qrels). Durable-index verbs "
                    "are private-audience only (owner DM); "
                    "restricted audiences are refused "
                    "audience_restricted."},
    {"name": "retrieval_department", "capability": "fs.read",
     "description": "Retrieval department: health, QA, speed, "
                    "parallel lanes, demo, learning, status, "
                    "capabilities, backends, metrics. Complete "
                    "corporation, standalone-proven, true-label "
                    "learning."},
)


CORPORATION_ACTIONS = (
    "health", "qa", "speed", "parallel", "demo", "learning",
    "status", "capabilities", "backends", "metrics",
)

#: Verbs that touch the durable index (private store, model-chosen
#: path). ``search`` joins them only when no caller docs are given.
_INDEX_ACTIONS = frozenset({
    "batch_search", "evaluate", "index_upsert", "index_upsert_many",
    "index_get", "index_remove", "index_list", "index_stats",
    "index_doctor", "index_export", "index_import", "index_clear",
})


def _tool_audience(registry: Any) -> str:
    """Private only when the turn scope allows cross-chat reads
    (owner DM); absent/malformed scope restricted, fail closed.
    Reads ``registry.context`` per call so the per-call loop_ctx
    copy is seen, never a register-time capture."""
    context = getattr(registry, "context", None)
    loop_ctx = getattr(context, "loop_ctx", None) or {}
    if not isinstance(loop_ctx, dict):
        return "restricted"
    scope = loop_ctx.get("context_scope")
    if isinstance(scope, dict) and scope.get("allow_cross_chat"):
        return "private"
    return "restricted"


def _audience_refused(action: str) -> dict[str, Any]:
    return {"ok": False, "department": "retrieval",
            "action": action, "restricted": True,
            "audience": "private_index_only",
            "code": "audience_restricted",
            "error": "audience_restricted: the durable retrieval "
                     "index is not reachable from this audience",
            "hits": [], "documents": []}


def _index(path: str = "") -> Any:
    from .index import RetrievalIndex

    return RetrievalIndex(path or None)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    from . import department as dept

    if action in ("health", "qa", "speed", "parallel", "demo",
                  "learning", "status", "capabilities", "backends",
                  "metrics"):
        return dept.run_retrieval_department(action)
    path = str(kw.get("path") or "")
    if action == "search":
        query = str(kw.get("query") or "")
        top = int(kw["top"]) if kw.get("top") is not None else 5
        mode = str(kw.get("mode") or "hybrid")
        docs = kw.get("docs")
        if docs is not None:
            from .spine import RetrievalSpine

            hits = RetrievalSpine().search(
                query, docs, top=top, mode=mode,
                min_score=kw.get("min_score"),
                diversify=bool(kw.get("diversify")))
            return {"ok": True, "query": query, "mode": mode,
                    "hits": [h.to_dict() for h in hits]}
        hits = _index(path).search(
            query, top=top, mode=mode, min_score=kw.get("min_score"),
            diversify=bool(kw.get("diversify")))
        return {"ok": True, "query": query, "mode": mode, "hits": hits}
    if action == "batch_search":
        results = _index(path).batch_search(
            [str(q) for q in kw.get("queries") or []],
            top=int(kw["top"]) if kw.get("top") is not None else 5,
            mode=str(kw.get("mode") or "hybrid"),
            workers=kw.get("workers"))
        return {"ok": all(r["ok"] for r in results), "results": results}
    if action == "evaluate":
        return _index(path).evaluate(
            dict(kw.get("qrels") or {}), k=int(kw["k"]) if kw.get("k") is not None else 5,
            mode=str(kw.get("mode") or "hybrid"),
            workers=kw.get("workers"))
    if action == "index_upsert":
        doc = kw.get("doc") or {"id": kw.get("id", ""),
                                "text": kw.get("text", "")}
        return {"ok": True, "document": _index(path).upsert(doc)}
    if action == "index_upsert_many":
        return _index(path).upsert_many(
            kw.get("docs") or [], workers=kw.get("workers"),
            chunk=bool(kw.get("chunk")),
            chunk_chars=int(kw["chunk_chars"]) if kw.get("chunk_chars") is not None else 1200,
            chunk_overlap=int(kw["chunk_overlap"]) if kw.get("chunk_overlap") is not None else 150)
    if action == "index_get":
        doc = _index(path).get(str(kw.get("id") or ""))
        return {"ok": doc is not None, "document": doc}
    if action == "index_remove":
        removed = _index(path).remove(str(kw.get("id") or ""))
        return {"ok": removed, "removed": removed}
    if action == "index_list":
        docs = _index(path).list(limit=int(kw.get("limit") or 0))
        return {"ok": True, "documents": docs, "count": len(docs)}
    if action == "index_stats":
        return {"ok": True, "stats": _index(path).stats()}
    if action == "index_doctor":
        return _index(path).doctor()
    if action == "index_export":
        return {"ok": True, "export": _index(path).export()}
    if action == "index_import":
        return _index(path).import_(
            kw.get("payload"), replace=bool(kw.get("replace")),
            workers=kw.get("workers"))
    if action == "index_clear":
        return {"ok": True, "removed": _index(path).clear()}
    if action == "chunk":
        from .chunking import chunk_documents, chunk_text

        if kw.get("docs") is not None:
            return chunk_documents(
                kw.get("docs") or [],
                max_chars=int(kw["chunk_chars"]) if kw.get("chunk_chars") is not None else 1200,
                overlap_chars=int(kw["chunk_overlap"]) if kw.get("chunk_overlap") is not None else 150,
                workers=kw.get("workers"))
        chunks = chunk_text(
            str(kw.get("text") or ""),
            max_chars=int(kw["chunk_chars"]) if kw.get("chunk_chars") is not None else 1200,
            overlap_chars=int(kw["chunk_overlap"]) if kw.get("chunk_overlap") is not None else 150,
            parent_id=str(kw.get("id") or ""))
        return {"ok": True, "chunks": [c.to_dict() for c in chunks],
                "count": len(chunks)}
    if action == "tokenize":
        from .spine import tokenize

        return {"ok": True, "tokens": tokenize(str(kw.get("text") or ""))}
    if action == "embed":
        from .spine import RetrievalSpine

        texts = kw.get("texts") or [str(kw.get("text") or "")]
        vecs = RetrievalSpine().embed_docs([str(t) for t in texts])
        return {"ok": True, "dimensions": len(vecs[0]) if vecs else 0,
                "vectors": vecs}
    if action == "fuse":
        from .spine import rrf_fuse

        fused = rrf_fuse(kw.get("rankings") or [],
                         k=int(kw["k"]) if kw.get("k") is not None else 60,
                         weights=kw.get("weights"))
        ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))
        return {"ok": True,
                "fused": [{"key": k, "score": round(v, 6)}
                          for k, v in ranked]}
    if action == "rerank":
        from .spine import Hit, mmr_rerank

        items = [Hit(key=str(d.get("key") or d.get("id") or ""),
                     text=str(d.get("text") or ""),
                     score=float(d.get("score") or 0.0))
                 for d in kw.get("items") or []]
        out = mmr_rerank(items, top=int(kw["top"]) if kw.get("top") is not None else 5,
                         lambda_=float(kw["lambda"]) if kw.get("lambda") is not None else 0.6)
        return {"ok": True, "hits": [h.to_dict() for h in out]}
    return {"ok": False, "department": "retrieval",
            "error": f"unknown action {action!r}",
            "actions": list(ACTIONS)}


def run_retrieval_tool(action: str = "health",
                       audience: str = "restricted",
                       **kwargs: Any) -> dict[str, Any]:
    """Dispatch one retrieval verb; true-label learning, never raises."""
    if not isinstance(action, str) or not action.strip():
        return {"ok": False, "department": "retrieval",
                "error_kind": "bad_input",
                "error": "action must be a non-empty string"}
    verb = action.strip().lower().replace("-", "_")
    kwargs.pop("audience", None)
    if audience != "private" and (
            verb in _INDEX_ACTIONS
            or (verb == "search" and kwargs.get("docs") is None)):
        return _audience_refused(verb)
    # Wave 275 sibling strictness: garbage types named before any
    # store touch; a bare string is never char-split, "false" is
    # never a boolean verdict, bool is never a count.
    for _key in ("diversify", "replace", "chunk", "success"):
        if kwargs.get(_key) is not None and not isinstance(
                kwargs[_key], bool):
            return {"ok": False, "department": "retrieval",
                    "action": verb, "error_kind": "bad_input",
                    "error": f"{_key} must be a boolean"}
    for _key in ("queries", "texts", "docs", "rankings", "items"):
        if isinstance(kwargs.get(_key), str):
            return {"ok": False, "department": "retrieval",
                    "action": verb, "error_kind": "bad_input",
                    "error": f"{_key} must be a list, never a "
                             "bare string"}
    for _key in ("top", "k", "chunk_chars", "chunk_overlap",
                 "workers", "limit"):
        if kwargs.get(_key) is not None and (
                isinstance(kwargs[_key], bool)
                or not isinstance(kwargs[_key], int)):
            return {"ok": False, "department": "retrieval",
                    "action": verb, "error_kind": "bad_input",
                    "error": f"{_key} must be an integer"}
    # Wave 275 parity verbs delegate to the one query; legacy
    # verb shapes below are preserved exactly.
    if verb in ("home", "actions", "help", "specialists",
                "catalog", "store", "documents", "document",
                "caps", "command", "dispatch", "outcome_record",
                "proof", "department"):
        from .query import retrieval_query

        fields = {k: v for k, v in kwargs.items()
                  if k not in ("path",)}
        fields.setdefault("tenant_id", "local-tool")
        fields.setdefault("owner_id", "owner")
        return retrieval_query(verb, **fields)
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure, not a raise
        result = {"ok": False, "department": "retrieval",
                  "action": verb,
                  "error": f"{type(exc).__name__}: {exc}"}
    if verb not in ("health", "qa", "speed", "parallel", "demo",
                    "learning", "status", "capabilities", "backends",
                    "metrics"):
        # Corporation verbs record inside the department; domain
        # verbs record here (index ops also record their own detail).
        try:
            from .department import record_outcome

            record_outcome(
                f"tool:{verb}", bool(result.get("ok")),
                detail=str(result.get("error") or "")[:200],
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if result.get("ok") else "errored")
        except Exception:  # noqa: BLE001 — fail-open
            pass
    result.setdefault("department", "retrieval")
    result.setdefault("action", verb)
    return result


def register(registry: Any) -> dict[str, Any]:
    """Attach both tools. Coordinator calls this from register_builtins."""
    tools: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        name = spec["name"]

        @registry.register(
            name, description=spec["description"],
            capability=spec["capability"],
            parameters={"action": "str — " + "|".join(ACTIONS)})
        def _tool(action: str = "health", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            verb = (action or "health").strip().lower()
            if _name == "retrieval_department" \
                    and verb not in CORPORATION_ACTIONS:
                # fs.read must not reach domain/index verbs.
                return {"ok": False, "department": "retrieval",
                        "action": verb,
                        "code": "capability_restricted",
                        "error": "capability_restricted: "
                                 "retrieval_department serves "
                                 "corporation verbs only",
                        "actions": list(CORPORATION_ACTIONS)}
            return run_retrieval_tool(
                verb, audience=_tool_audience(registry), **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.retrieval <action> [--json '{...}']``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.retrieval",
        description="Retrieval department: search, durable index, "
                    "evaluation, corporation proof.")
    parser.add_argument("action", nargs="?", default="demo",
                        help="|".join(ACTIONS) + "|doctor|json")
    parser.add_argument("--query", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--id", default="")
    parser.add_argument("--path", default="")
    parser.add_argument("--top", type=int, default=0)
    parser.add_argument("--mode", default="")
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False,
                              "error": f"bad --json: {exc}"}))
            return 2
    for field in ("query", "text", "id", "path", "mode"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    if args.top:
        payload["top"] = args.top
    action = args.action
    if action in ("doctor", "json"):
        action = "qa" if action == "doctor" else "demo"
    result = run_retrieval_tool(action, audience="private",
                                **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
