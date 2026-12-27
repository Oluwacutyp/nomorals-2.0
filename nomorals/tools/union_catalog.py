"""Union-catalogue tool: the Anna's Archive rung for the brain.

"Find me <title>, any format" over the union catalogue — not a
standalone search. The organ (:mod:`nomorals.books.union_catalog`)
owns the merge/reconciliation pass, the provenance, the store and the
live legs; this module is only the surface between the brain and the
organ.

The answer names which sources hold the work and which are alive
right now. A dead source's holding is still listed — degraded in
ranking, labelled unavailable — never silently dropped. The catalogue
indexes metadata and lawful holdings only: the owner's own library
first, then Open Library, Internet Archive and Project Gutenberg.

Wave 196 composes the organ into one validated query surface —
``union_catalog_query`` + ``format_union_catalog_query`` — for
endpoint / brain / plain-words parity. No second catalogue or store:
status/home/actions page the action catalogue, sources pages the
organ's own source table with its recorded health, works/work/
holdings/merges page the stored records exactly, and find/refresh/
export/unmerge/add_source run the organ's own operations. Reads
create nothing; find/refresh/export/unmerge/add_source are
POST-only (a title, an export path and a source row never ride a
query string, and find ingests what the live legs answer). All
validation runs before the store, the network or any file is
touched; a missing work/merge is not_found, a duplicate source or
an export path escaping the home is refused, an unwritable store
is unavailable, and an organ failure is upstream — never an
invented holding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..books.union_catalog import (
    LAWFUL_SOURCES,
    UnionCatalog,
    format_catalog_reply,
    format_work,
    parse_catalog_request,
    register_source,
)
from ..core.paths import nm_home
from ..core.policy import Capability

__all__ = ["register", "UNION_CATALOG_QUERY_ACTIONS",
           "union_catalog_is_write", "union_catalog_query",
           "format_union_catalog_query", "parse_request"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _catalog_of(context: Any) -> UnionCatalog:
    home = _home_of(context)
    library = None
    if context is not None:
        try:
            from ..books.library import Library

            library = Library(context)
        except Exception:  # noqa: BLE001 — a broken library leg degrades
            library = None
    return UnionCatalog(home, library=library)


def _work_payload(work: Any) -> dict[str, Any]:
    return work.to_dict()


# ── union_catalog_query: parity composition (Wave 196) ───────────
# Composes the union-catalogue organ exactly — the same store,
# merge pass, live legs and source table the brain tool and the
# plain-words hook drive. Validation (unknown action, bool/non-int
# paging, garbage-typed or irrelevant fields, missing ids, a
# non-boolean live) runs before the store is opened, any live leg
# is called, or any file is written.

UNION_CATALOG_QUERY_ACTIONS = (
    "status", "home", "actions", "sources", "works", "work",
    "holdings", "merges", "find", "refresh", "export", "unmerge",
    "add_source")
_UNION_ALIASES = {"catalogue": "actions", "catalog": "actions",
                  "list": "works", "show": "work", "get": "work",
                  "search": "find", "health": "refresh",
                  "sources_health": "refresh"}
_UNION_WRITE_ACTIONS = frozenset(
    ("find", "refresh", "export", "unmerge", "add_source"))
_UNION_SOURCE = (
    "Devon union catalogue organ (nomorals.books.union_catalog — "
    "one merged record per work over the owner's library first, "
    "then Open Library, Internet Archive and Project Gutenberg; "
    "every holding carries its source and health, dead holdings "
    "degrade in ranking and are never silently dropped)")
_LIVE_WORDS = {"true": True, "yes": True, "on": True, "1": True,
               "false": False, "no": False, "off": False,
               "0": False}


def union_catalog_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    find ingests live answers, refresh records health, export
    writes a file, unmerge rewrites the store, add_source registers
    a source row."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _UNION_ALIASES.get(act, act) in _UNION_WRITE_ACTIONS


def _uc_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _UNION_SOURCE}


def _uc_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def union_catalog_query(action: str = "status", *, query: str = "",
                        work_id: str = "", merged_id: str = "",
                        source_id: str = "", label: str = "",
                        licence: str = "", legal_basis: str = "",
                        health_url: str = "", path: str = "",
                        live: Any = None, limit: Any = 20,
                        offset: Any = 0, home: Any = None,
                        context: Any = None,
                        fetcher: Any = None) -> dict[str, Any]:
    """Compose the union catalogue exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip (find pages the organ's ranked answer with a probe row,
    so ``total_is_floor`` names when more may exist beyond the
    probe). ``live`` (find only) is a boolean or a plain word
    (true/false/yes/no/on/off); anything else is refused before
    any leg is called, so ``live="false"`` can never fan out."""
    if action is not None and not isinstance(action, str):
        return _uc_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _UNION_ALIASES.get(raw, raw)
    if action not in UNION_CATALOG_QUERY_ACTIONS:
        return _uc_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(UNION_CATALOG_QUERY_ACTIONS)}",
            action=action)
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _uc_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _uc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    text_fields = {"query": query, "work_id": work_id,
                   "merged_id": merged_id, "source_id": source_id,
                   "label": label, "licence": licence,
                   "legal_basis": legal_basis,
                   "health_url": health_url, "path": path}
    for name, value in text_fields.items():
        if value is not None and not isinstance(value, str):
            return _uc_err(f"{name} must be a string", action=action)
        text_fields[name] = (value or "").strip()
    query = text_fields["query"]
    work_id = text_fields["work_id"]
    merged_id = text_fields["merged_id"]
    source_id = text_fields["source_id"].lower()
    path = text_fields["path"]
    if home is not None and not isinstance(home, (str, Path)):
        return _uc_err("home must be a string", action=action)
    if fetcher is not None and not callable(fetcher):
        return _uc_err("fetcher must be callable", action=action)
    if live is None:
        live_flag = True
    elif isinstance(live, bool):
        live_flag = live
    elif isinstance(live, str) and live.strip().lower() in _LIVE_WORDS:
        live_flag = _LIVE_WORDS[live.strip().lower()]
    else:
        return _uc_err(
            "live must be a boolean (true/false)", action=action)

    # Field relevance: a field the action cannot use is refused by
    # name, never silently dropped.
    relevance = {
        "query": ("actions", "sources", "works", "find"),
        "work_id": ("work", "holdings", "merges", "unmerge"),
        "merged_id": ("unmerge",),
        "source_id": ("add_source",),
        "label": ("add_source",),
        "licence": ("add_source",),
        "legal_basis": ("add_source",),
        "health_url": ("add_source",),
        "path": ("export",),
    }
    given = {**text_fields, "source_id": source_id, "path": path}
    for name, actions in relevance.items():
        if given[name] and action not in actions:
            return _uc_err(
                f"{name} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if live is not None and action != "find":
        return _uc_err(
            f"live belongs to find; {action} does not take it",
            action=action)
    if fetcher is not None and action not in ("find", "refresh"):
        return _uc_err(
            f"fetcher belongs to find/refresh; {action} does not "
            "take it", action=action)
    if action == "find" and not query:
        return _uc_err("find needs query= a title", action=action)
    if action in ("work", "holdings") and not work_id:
        return _uc_err(f"{action} needs work_id= a canonical id",
                       action=action)
    if action == "unmerge" and (not work_id or not merged_id):
        return _uc_err(
            "unmerge needs work_id= and merged_id=", action=action)
    if action == "add_source" and not source_id:
        return _uc_err("add_source needs source_id=", action=action)
    if action == "add_source" and not text_fields["legal_basis"]:
        # The organ's own refusal, kept exactly — named before the
        # store is touched, never a silent registration.
        return _uc_err(
            f"refusing source {source_id!r}: no legal basis — "
            "no source without a legal basis gets a row",
            kind="refused", action=action)

    home_path = (Path(home).expanduser() if home
                 else Path(_home_of(context)).expanduser()
                 if _home_of(context) else nm_home())
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(UNION_CATALOG_QUERY_ACTIONS),
        "post_only": [a for a in UNION_CATALOG_QUERY_ACTIONS
                      if union_catalog_is_write(a)],
        "home": str(home_path), "source": _UNION_SOURCE}

    if action in ("status", "home", "actions") and not (
            home_path / "data" / "union_catalog.json").exists():
        # Catalogue + counts on a fresh home, creating nothing:
        # the organ's status over an absent store is zeroes, and
        # opening it would still create nothing — but the counts
        # are answered without touching the disk at all.
        rows = [{"name": a, "write": union_catalog_is_write(a)}
                for a in UNION_CATALOG_QUERY_ACTIONS
                if not query or query.lower() in a]
        page, meta = _uc_page(rows, limit, offset)
        return {**base, "catalogue": page, **meta, "works": 0,
                "holdings": 0, "merges": 0,
                "sources": sorted(LAWFUL_SOURCES),
                "source_health": {
                    sid: {"label": row.get("label", sid),
                          "licence": row.get("licence", ""),
                          "health": "unknown"}
                    for sid, row in LAWFUL_SOURCES.items()
                    if isinstance(row, dict)},
                "store": str(home_path / "data"
                             / "union_catalog.json"),
                "note": ("reads create nothing; find searches your "
                         "library first, then the open collections, "
                         "and ingests what answers; a dead "
                         "source's holding stays listed, labelled "
                         "unavailable"),
                "reply": format_union_catalog_query(
                    {**base, "catalogue": page, **meta, "works": 0,
                     "holdings": 0, "merges": 0})}

    # Export path confinement is decided before the store opens.
    export_target: Path | None = None
    if action == "export":
        export_target = (Path(path).expanduser() if path else
                         home_path / "data" / "union_catalog.jsonl")
        if not export_target.is_absolute():
            export_target = home_path / export_target
        root = home_path.resolve()
        resolved = export_target.resolve()
        if resolved != root and root not in resolved.parents:
            return _uc_err(
                "export path escapes the home — give a path "
                "under the home", kind="refused", action=action)
        export_target = resolved

    store_file = home_path / "data" / "union_catalog.json"
    corrupt_before = (len(list(store_file.parent.glob(
        "union_catalog.json.corrupt-*")))
        if store_file.parent.is_dir() else 0)
    library = None
    if action == "find" and context is not None:
        # The owner's library leg, built only for find so reads
        # never create library state.
        try:
            from ..books.library import Library

            library = Library(context)
        except Exception:  # noqa: BLE001 — broken leg degrades
            library = None
    try:
        catalog = UnionCatalog(str(home_path), library=library,
                               fetcher=fetcher)
    except (OSError, ValueError) as exc:
        return _uc_err(f"catalogue store unavailable: {exc}",
                       kind="unavailable", action=action)
    quarantined = (
        len(list(store_file.parent.glob(
            "union_catalog.json.corrupt-*"))) > corrupt_before
        if store_file.parent.is_dir() else False)
    if quarantined:
        base["store_quarantined"] = True
        base["note"] = ("the stored catalogue was corrupt; the "
                        "organ quarantined it aside and re-seeded "
                        "empty — nothing was silently emptied")

    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": union_catalog_is_write(a)}
                    for a in UNION_CATALOG_QUERY_ACTIONS
                    if not query or query.lower() in a]
            page, meta = _uc_page(rows, limit, offset)
            status = catalog.status()
            out = {**base, "catalogue": page, **meta,
                   "works": status["works"],
                   "holdings": status["holdings"],
                   "merges": status["merges"],
                   "sources": sorted(LAWFUL_SOURCES),
                   "source_health": status["sources"],
                   "store": str(store_file)}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "sources":
            status = catalog.status()
            rows = []
            for sid in sorted(LAWFUL_SOURCES):
                row = LAWFUL_SOURCES[sid]
                if not isinstance(row, dict):
                    row = {}
                entry = {
                    "id": sid,
                    "label": row.get("label", sid),
                    "licence": row.get("licence", ""),
                    "legal_basis": row.get("legal_basis", ""),
                    "health_url": row.get("health_url", ""),
                    "health": status["sources"].get(sid, {}).get(
                        "health", "unknown"),
                    "live_leg": sid in ("openlibrary", "archiveorg",
                                        "gutenberg"),
                }
                if query and query.lower() not in (
                        f"{sid} {entry['label']} "
                        f"{entry['licence']}").lower():
                    continue
                rows.append(entry)
            page, meta = _uc_page(rows, limit, offset)
            out = {**base, "sources": page, **meta}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "works":
            total = catalog.status()["works"]
            if query:
                needle = query.lower()
                works = [w for w in catalog.list_works(limit=total)
                         if needle in w.title.lower()
                         or needle in w.canonical_id.lower()
                         or any(needle in a.lower()
                                for a in w.authors)]
                page, meta = _uc_page(
                    [_work_payload(w) for w in works], limit, offset)
            else:
                ranked = catalog.list_works(limit=offset + limit)
                page = [_work_payload(w)
                        for w in ranked[offset:offset + limit]]
                meta = {"count": len(page), "total": total,
                        "has_more": offset + len(page) < total}
            out = {**base, "works": page, **meta}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action in ("work", "holdings"):
            work = catalog.get(work_id)
            if work is None:
                return _uc_err(
                    f"no catalogued work matches {work_id!r}",
                    kind="not_found", action=action)
            if action == "work":
                out = {**base, "work": _work_payload(work),
                       "reply": format_work(work)}
                return out
            page, meta = _uc_page(
                [h.to_dict() for h in work.holdings], limit, offset)
            out = {**base, "work_id": work_id,
                   "title": work.title, "holdings": page, **meta}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "merges":
            merges = (catalog.store.merges_for(work_id)
                      if work_id else catalog.store.merges())
            page, meta = _uc_page(
                [{"canonical_id": m.canonical_id,
                  "merged_id": m.merged_id, "reason": m.reason,
                  "at": m.at,
                  "snapshot_title": (m.snapshot.get("title", "")
                                     if isinstance(m.snapshot, dict)
                                     else "")}
                 for m in merges], limit, offset)
            out = {**base, "merges": page, **meta}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "find":
            # Probe one past the page so has_more is measured,
            # and total_is_floor names that the organ's ranked
            # answer may hold more beyond the probe.
            ranked = catalog.find(query, live=live_flag,
                                  limit=offset + limit + 1)
            page_works = ranked[offset:offset + limit]
            has_more = len(ranked) > offset + limit
            out = {**base, "query": query, "live": live_flag,
                   "works": [_work_payload(w) for w in page_works],
                   "count": len(page_works),
                   "total": offset + len(page_works)
                   + (1 if has_more else 0),
                   "total_is_floor": has_more,
                   "has_more": has_more,
                   "reply": format_catalog_reply(query, page_works)
                   + (f"\n(showing {len(page_works)} from offset "
                      f"{offset}; more ranked works exist)"
                      if has_more or offset else "")}
            return out
        if action == "refresh":
            results = catalog.refresh_health()
            rows = [{"id": sid, **results[sid]}
                    for sid in sorted(results)]
            page, meta = _uc_page(rows, limit, offset)
            out = {**base, "sources": page, **meta}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "export":
            assert export_target is not None
            receipt = catalog.export_aac(export_target)
            out = {**base, **receipt}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "unmerge":
            if not catalog.unmerge(work_id, merged_id):
                return _uc_err(
                    "no such merge — check both ids",
                    kind="not_found", action=action)
            out = {**base, "unmerged": merged_id,
                   "canonical": work_id}
            out["reply"] = format_union_catalog_query(out)
            return out
        if action == "add_source":
            try:
                row = register_source(
                    source_id, label=text_fields["label"],
                    licence=text_fields["licence"],
                    legal_basis=text_fields["legal_basis"],
                    health_url=text_fields["health_url"])
            except ValueError as exc:
                return _uc_err(str(exc), kind="refused",
                               action=action)
            rows = [{"id": sid} for sid in sorted(LAWFUL_SOURCES)]
            page, meta = _uc_page(rows, limit, offset)
            out = {**base, "source_id": source_id, "row": row,
                   "sources": page, **meta,
                   "note": ("registered in this process; a source "
                            "with no live leg answers health "
                            "unknown until a leg exists")}
            out["reply"] = format_union_catalog_query(out)
            return out
    except OSError as exc:
        return _uc_err(f"catalogue store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _uc_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — named, never invented
        return _uc_err(f"union catalogue failed: {exc}",
                       kind="upstream", action=action)
    return _uc_err(f"unknown action {action!r}", action=action)


def format_union_catalog_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else None
        return f"Union catalogue: {error or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        lines.append(
            f"Union catalogue: {out.get('works')} work(s), "
            f"{out.get('holdings')} holding(s), "
            f"{out.get('merges')} merge(s).")
        lines.append("Actions:")
        lines += [f"• {r['name']}"
                  + (" (write)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            "Say “find me <title>, any format” and I check your "
            "library first, then Open Library, Internet Archive "
            "and Project Gutenberg.")
    elif action == "sources":
        lines.append(f"Sources ({out.get('total')}):")
        lines += [f"• {r['label']} ({r['id']}) — "
                  f"{r.get('health')}; {r.get('licence')}"
                  for r in out.get("sources") or []]
    elif action == "works":
        lines.append(f"Catalogued works ({out.get('total')}):")
        lines += [f"• {r['title']} — "
                  f"{', '.join(r.get('authors') or []) or 'unknown'}"
                  f" ({len(r.get('holdings') or [])} holding(s)) "
                  f"[{r['canonical_id']}]"
                  for r in out.get("works") or []]
    elif action == "work":
        lines.append(str(out.get("reply") or ""))
    elif action == "holdings":
        lines.append(
            f"{out.get('title')} — holdings ({out.get('total')}):")
        lines += [f"• {r['source_id']} — {r.get('format') or ''} "
                  f"[{r.get('health')}] {r.get('source_ref') or ''}"
                  for r in out.get("holdings") or []]
    elif action == "merges":
        lines.append(f"Merges ({out.get('total')}):")
        lines += [f"• {r['merged_id']} → {r['canonical_id']} "
                  f"({r.get('reason')})"
                  for r in out.get("merges") or []]
    elif action == "find":
        lines.append(str(out.get("reply") or ""))
    elif action == "refresh":
        lines.append("Source health:")
        lines += [f"• {r['id']} — {r.get('status')}"
                  + (f" ({r['last_error']})"
                     if r.get("last_error") else "")
                  for r in out.get("sources") or []]
    elif action == "export":
        lines.append(
            f"Exported {out.get('works')} work(s) to "
            f"{out.get('path')}"
            + (f" (+ {out['compressed']})"
               if out.get("compressed") else "")
            + (f". {out['note']}" if out.get("note") else ""))
    elif action == "unmerge":
        lines.append(
            f"Unmerged {out.get('unmerged')} from "
            f"{out.get('canonical')} — it stands alone again.")
    elif action == "add_source":
        lines.append(
            f"Registered source {out.get('source_id')} "
            f"({(out.get('row') or {}).get('label')}).")
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    if out.get("note") and action not in ("export",):
        lines.append(str(out["note"]))
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(line for line in lines if line)


def register(registry: Any) -> None:
    """Attach the ``union_catalog`` tool."""
    context = registry.context

    @registry.register(
        "union_catalog",
        description=(
            "Union catalogue over many libraries: one record per work, "
            "merged from many sources with provenance. action=find takes "
            "query=<title> and searches your library first, then the "
            "catalogue, then the live open collections (Open Library, "
            "Internet Archive, Project Gutenberg), answering which "
            "sources hold it and which are alive right now. action=show "
            "takes id=<canonical id> and returns one work with its "
            "holdings. action=list lists catalogued works. "
            "action=refresh re-checks every lawful live source. "
            "action=export takes path=<file.jsonl> and writes the bulk "
            "export (one WorkRecord per line, line-delimited JSON). "
            "action=unmerge takes id=<canonical id> and "
            "merged=<merged id> and reverses one merge, restoring the "
            "folded-away record whole. action=status reports catalogue "
            "size and per-source health. action=add_source takes "
            "id=<source id>, label=<label>, licence=<licence> and "
            "legal_basis=<basis> and registers a new lawful source — "
            "a source without a legal basis is refused."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — find|show|list|refresh|export|unmerge|status|add_source",
            "query": "str — title search (find)",
            "id": "str — canonical/source id",
            "limit": "int — page size",
            "offset": "int — page offset",
            "path": "str — export file path",
            "merged": "str — merged id (unmerge)",
            "label": "str — source label (add_source)",
            "licence": "str — source licence (add_source)",
            "legal_basis": "str — lawful basis (add_source)",
            "health_url": "str — source health URL",
            "live": "bool — live-source check",
        },
        result_protocol="dict_ok",
    )
    def _union_catalog_tool(**kwargs: Any) -> dict[str, Any]:
        # The brain tool drives the same composed query as the
        # endpoint and plain words — one surface, no second path.
        # Its historical shapes are preserved below.
        action_raw = kwargs.get("action", "find")
        if action_raw is not None and not isinstance(action_raw, str):
            return {"ok": False, "error": "action must be a string"}
        action = str(action_raw or "find").strip().lower() \
            .replace("-", "_")
        limit = kwargs.get("limit")
        if limit is None:
            limit = 8 if action in ("find", "search") else 20
        out = union_catalog_query(
            action,
            query=kwargs.get("query", "") or "",
            work_id=(kwargs.get("id", "")
                     if action not in ("add_source",) else "") or "",
            merged_id=kwargs.get("merged", "") or "",
            source_id=(kwargs.get("id", "")
                       if action == "add_source" else "") or "",
            label=kwargs.get("label", "") or "",
            licence=kwargs.get("licence", "") or "",
            legal_basis=kwargs.get("legal_basis", "") or "",
            health_url=kwargs.get("health_url", "") or "",
            path=kwargs.get("path", "") or "",
            live=kwargs.get("live") if "live" in kwargs else None,
            limit=limit,
            offset=kwargs.get("offset", 0),
            context=context)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error"),
                    "error_kind": out.get("error_kind")}
        resolved = out["action"]
        if resolved == "find":
            return {"ok": True, "query": out["query"],
                    "works": out["works"], "reply": out["reply"]}
        if resolved == "work":
            return {"ok": True, "work": out["work"],
                    "reply": out["reply"]}
        if resolved == "works":
            return {"ok": True, "works": out["works"]}
        if resolved == "refresh":
            return {"ok": True,
                    "sources": {r["id"]: {k: v for k, v in r.items()
                                          if k != "id"}
                                for r in out["sources"]}}
        if resolved == "export":
            return {"ok": True,
                    **{k: out[k] for k in
                       ("path", "compressed", "works", "zstd", "note")
                       if k in out}}
        if resolved == "unmerge":
            return {"ok": True, "unmerged": out["unmerged"],
                    "canonical": out["canonical"]}
        if resolved in ("status", "home", "actions"):
            return {"ok": True, "works": out["works"],
                    "holdings": out["holdings"],
                    "merges": out["merges"],
                    "sources": out["source_health"]}
        if resolved == "add_source":
            return {"ok": True, "source": out["source_id"],
                    "row": out["row"],
                    "sources": sorted(LAWFUL_SOURCES)}
        return out


def parse_request(text: str) -> dict[str, str] | None:
    """Re-export for the runtime hook (same parser, one home)."""
    return parse_catalog_request(text)
