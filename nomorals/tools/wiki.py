"""Wiki tool: ``wiki`` — the brain's handle on the wiki organ, plus
the natural-language question parser.

One tool, action-dispatched, over :mod:`nomorals.wiki`; the organ
owns the pages, the links, the search and the history — this module
is only the surface.

``action=create`` writes a page (``title=``, ``body=``, ``type=``,
``category=``, ``parent=``, ``order=``, ``summary=``, ``tags=``,
``subcategory=``, ``cover=`` — a cover must be an image under
``/assets/uploads/<folder>/`` — ``prev=``, ``next=``);
``action=read`` shows one (``slug=``); ``action=edit`` replaces a
body (``slug=``, ``body=``, ``note=``); ``action=retitle`` renames
one (``slug=``, ``title=`` — the slug never moves, so links stay
valid); ``action=list`` lists pages (``category=``);
``action=search`` ranks matches (``query=``); ``action=links`` lists
a page's outgoing links; ``action=backlinks`` lists the pages linking
to one; ``action=orphans`` lists unlinked pages; ``action=broken``
names every broken link; ``action=history`` shows revisions
(``slug=``); ``action=revert`` restores one (``slug=``, ``rev=``);
``action=template`` scaffolds a page from a type skeleton
(``type=``, ``title=``); ``action=import`` takes markdown with
frontmatter (``text=``); ``action=from-memory`` builds a page from
memory recall (``query=``, ``title=``); ``action=board`` puts a page
on the board as chained section nodes (``slug=``);
``action=remove`` deletes one (``slug=``); ``action=nav`` shows a
page's previous/next neighbours (``slug=``); ``action=sitemap``
lists every page as ``/wiki/<slug>``; ``action=canonical`` names the
canonical five pages a category still lacks (``category=``);
``action=canonical-new`` scaffolds one of the five
(``slug=``, ``category=``).

The store lives under the process home (``<home>/wiki/wiki.json``),
the same file the ``/wiki`` verb reads — one wiki, two surfaces.
"""

from __future__ import annotations

from typing import Any

from ..wiki import (
    backlinks_for,
    broken_links,
    canonical_missing,
    dangling_parents,
    export_to_board,
    neighbors,
    orphan_pages,
    parse_wiki_question,
    render_broken,
    render_canonical,
    render_chat,
    render_history,
    render_orphans,
    render_page_list,
    render_search_results,
    render_sitemap,
    resolve_link,
    search_pages,
    sitemap,
    template_body,
)
from ..wiki.nav import CANONICAL_PAGES
from ..wiki.pages import PAGE_TYPES
from ..wiki.store import WikiStore, wiki_path
from ..wiki import operations as _ops
from ..wiki.index import duplicate_pages, related_pages
from ..wiki.learning import department_learning_stats
from ..wiki.templates import canonical_body
from ..core.policy import Capability

__all__ = ["format_wiki_query", "parse_wiki_question", "register",
           "wiki_query"]


def _store(context: Any) -> WikiStore:
    settings = getattr(context, "settings", None)
    return WikiStore(wiki_path(settings))


def _memory(context: Any) -> Any:
    return getattr(context, "memory", None)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "error": message}


def _page_dict(page: Any) -> dict[str, Any]:
    return {
        "slug": page.slug,
        "title": page.title,
        "type": page.type,
        "category": page.category,
        "parent": page.parent,
        "order": page.order,
        "summary": page.summary,
        "tags": list(page.tags),
        "subcategory": page.subcategory,
        "cover": page.cover,
        "prev": page.prev,
        "next": page.next,
        "body": page.body,
        "updated_at": page.updated_at,
        "revisions": len(page.revisions),
    }


def _split_tags(raw: str) -> list[str]:
    return [t.strip() for t in str(raw or "").split(",") if t.strip()]


def register(registry: Any) -> None:
    """Attach the ``wiki`` tool."""
    context = registry.context

    @registry.register(
        "wiki",
        description=(
            "Devon's wiki — durable knowledge pages (craft-wiki "
            "patterns, original Devon code): create, read, edit, "
            "search, link, revise and export pages. action=create "
            "writes one (title=, body=, type= overview|guide|reference|"
            "troubleshooting|howto|decision|runbook, category=, "
            "parent=, order=, summary=, tags=, subcategory=, cover=, "
            "prev=, next=); action=read shows one "
            "(slug=); action=edit replaces a body (slug=, body=, "
            "note=); action=retitle renames one (slug=, title=); "
            "action=list lists pages (category=); action=search ranks "
            "matches (query=); action=links / action=backlinks show a "
            "page's links (slug=); action=orphans lists unlinked pages; "
            "action=broken names every broken link; action=history "
            "shows revisions (slug=); action=revert restores one "
            "(slug=, rev=); action=template scaffolds a page (type=, "
            "title=); action=import takes markdown with frontmatter "
            "(text=); action=from-memory builds a page from memory "
            "recall (query=, title=); action=board puts a page on the "
            "board (slug=); action=remove deletes one (slug=); "
            "action=nav shows a page's previous/next neighbours "
            "(slug=); action=sitemap lists every page as /wiki/<slug>; "
            "action=canonical names the canonical five pages a "
            "category still lacks (category=); action=canonical-new "
            "scaffolds one of the five (slug=, category=); "
            "action=health/doctor/integrity/stats run the operations "
            "floor (parallel QA checks, metrics, learning); "
            "action=related/duplicates use the search index "
            "(slug=); action=move renames a slug rewriting every "
            "link (slug=, title=<new slug>); action=metadata "
            "updates frontmatter (slug=, type=, category=, parent=, "
            "summary=, tags=, subcategory=, cover=, prev=, next=); "
            "action=audit/learning show the audit ledger and "
            "department learning stats; action=export returns the "
            "whole wiki; action=backup writes it to path=. "
            "action=search also filters by type=/category=/tags=. "
            "Pages "
            "link with [[Title]]; a link naming no page is reported, "
            "never silently dropped."
        ),
        capability=Capability.FS_WRITE,
    )
    def wiki_tool(
        action: str = "list",
        slug: str = "",
        title: str = "",
        body: str = "",
        query: str = "",
        text: str = "",
        type: str = "",
        category: str = "",
        parent: str = "",
        order: int | None = None,
        summary: str = "",
        tags: str = "",
        note: str = "",
        rev: int = 0,
        subcategory: str = "",
        cover: str = "",
        prev: str = "",
        next: str = "",
        path: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        # Garbage is rejected before the store is even opened: a
        # non-string action/field or bool/non-int limit/rev/order
        # used to crash deep in the organ (or silently mean 1).
        if action is not None and not isinstance(action, str):
            return _err("action must be a string")
        for _name, _val in (("slug", slug), ("title", title),
                            ("body", body), ("query", query),
                            ("text", text), ("type", type),
                            ("category", category), ("parent", parent),
                            ("summary", summary), ("tags", tags),
                            ("note", note), ("subcategory", subcategory),
                            ("cover", cover), ("prev", prev),
                            ("next", next), ("path", path)):
            if _val is not None and not isinstance(_val, str):
                return _err(f"{_name} must be a string")
        slug, title, body, query, text = (slug or "", title or "",
                                          body or "", query or "",
                                          text or "")
        type, category, parent, summary = (type or "", category or "",
                                           parent or "", summary or "")
        tags, note, subcategory, cover = (tags or "", note or "",
                                          subcategory or "", cover or "")
        prev, next, path = prev or "", next or "", path or ""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            return _err("limit must be an integer >= 1")
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
            return _err("rev must be an integer >= 0")
        if order is not None and (isinstance(order, bool)
                                  or not isinstance(order, int)):
            return _err("order must be an integer or null")
        store = _store(context)
        action = (action or "list").strip().lower()

        if action == "create":
            if not (title or "").strip():
                return _err("give a title: action=create title=<title> body=<...>")
            if not (body or "").strip():
                return _err("give a body: action=create title=<title> body=<...>")
            try:
                page = store.create(
                    title.strip(), body,
                    type=(type or "guide").strip().lower(),
                    category=category, parent=parent, order=order,
                    summary=summary, tags=_split_tags(tags),
                    subcategory=subcategory, cover=cover,
                    prev=prev, next=next)
            except ValueError as exc:
                return _err(str(exc))
            return {"ok": True, "slug": page.slug, "page": _page_dict(page)}

        if action == "read":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r} — action=list shows what exists")
            return {"ok": True, "page": _page_dict(page),
                    "render": render_chat(store, page)}

        if action == "edit":
            slug = (slug or "").strip().lower()
            if not store.update(slug, body, note=note):
                return _err(f"no page {slug!r}, or the body was empty")
            page = store.get(slug)
            assert page is not None
            return {"ok": True, "slug": slug, "page": _page_dict(page)}

        if action == "retitle":
            slug = (slug or "").strip().lower()
            if not store.retitle(slug, title):
                return _err(f"no page {slug!r}, or the title was empty")
            page = store.get(slug)
            assert page is not None
            return {"ok": True, "slug": slug, "page": _page_dict(page)}

        if action == "list":
            pages = store.list_pages(category)
            return {"ok": True, "render": render_page_list(store, category),
                    "pages": [_page_dict(p) for p in pages]}

        if action == "search":
            if not (query or "").strip():
                return _err("give a query: action=search query=<words>")
            results = search_pages(
                store, query, limit=limit,
                type=(type or "").strip().lower(), category=category,
                tag=_split_tags(tags)[0] if _split_tags(tags) else "")
            return {"ok": True,
                    "render": render_search_results(results, query),
                    "results": [_page_dict(p) for p in results]}

        if action == "links":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r}")
            from ..wiki.links import extract_links

            out = []
            for target in extract_links(page.body):
                resolved = resolve_link(store, target)
                out.append({"target": target, "slug": resolved,
                            "broken": resolved is None})
            return {"ok": True, "slug": slug, "links": out}

        if action == "backlinks":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r}")
            backs = backlinks_for(store, slug)
            return {"ok": True, "slug": slug, "backlinks": backs}

        if action == "orphans":
            pages = orphan_pages(store)
            return {"ok": True, "render": render_orphans(store),
                    "pages": [_page_dict(p) for p in pages]}

        if action == "broken":
            broken = broken_links(store)
            return {"ok": True, "render": render_broken(store),
                    "broken": broken}

        if action == "history":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r}")
            return {"ok": True, "slug": slug,
                    "render": render_history(page),
                    "revisions": [dict(r) for r in page.revisions]}

        if action == "revert":
            slug = (slug or "").strip().lower()
            if not store.revert(slug, rev):
                return _err(f"no page {slug!r}, or no revision {rev}")
            page = store.get(slug)
            assert page is not None
            return {"ok": True, "slug": slug, "page": _page_dict(page)}

        if action == "template":
            type_ = (type or "").strip().lower()
            if type_ not in PAGE_TYPES:
                return _err("give a type: action=template type=<"
                            + "|".join(sorted(PAGE_TYPES)) + "> title=<...>")
            if not (title or "").strip():
                return _err("give a title: action=template type=<type> title=<...>")
            try:
                page = store.create(title.strip(), template_body(type_, title),
                                    type=type_, category=category)
            except ValueError as exc:
                return _err(str(exc))
            return {"ok": True, "slug": page.slug, "page": _page_dict(page)}

        if action == "import":
            if not (text or "").strip():
                return _err("give markdown: action=import text=<markdown with frontmatter>")
            try:
                page = store.import_markdown(text)
            except ValueError as exc:
                return _err(str(exc))
            return {"ok": True, "slug": page.slug, "page": _page_dict(page)}

        if action == "from-memory":
            memory = _memory(context)
            if memory is None:
                return _err("memory is off in this session")
            if not (query or "").strip():
                return _err("give a query: action=from-memory query=<words> [title=]")
            from ..wiki.surface import build_from_memory

            try:
                page, sources = build_from_memory(store, memory, query, title)
            except ValueError as exc:
                return _err(str(exc))
            except Exception as exc:  # noqa: BLE001 — recall must never kill the tool
                return _err(f"memory recall failed: {exc}")
            return {"ok": True, "slug": page.slug, "page": _page_dict(page),
                    "sources": sources}

        if action == "board":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r}")
            from ..media.edit_engine.board import BoardStore

            doc = export_to_board(store, slug)
            home = getattr(getattr(context, "settings", None),
                           "home_path", None)
            boards = BoardStore(home=home) if home else BoardStore()
            path = boards.save(doc)
            return {"ok": True, "slug": slug, "board_id": doc.id,
                    "board": path}

        if action == "remove":
            slug = (slug or "").strip().lower()
            if not store.delete(slug):
                return _err(f"no page {slug!r}")
            return {"ok": True, "slug": slug, "removed": True}

        if action == "reparent":
            slug = (slug or "").strip().lower()
            try:
                if not store.reparent(slug, parent):
                    return _err(f"no page {slug!r}")
            except ValueError as exc:
                return _err(str(exc))
            page = store.get(slug)
            assert page is not None
            return {"ok": True, "slug": slug, "page": _page_dict(page)}

        if action == "nav":
            slug = (slug or "").strip().lower()
            page = store.get(slug) if slug else None
            if page is None:
                return _err(f"no page {slug!r} — action=list shows what exists")
            prev, nxt = neighbors(store, slug)
            lines = []
            if prev is not None:
                lines.append(f"Previous: {prev.title} — /wiki read {prev.slug}")
            if nxt is not None:
                lines.append(f"Next: {nxt.title} — /wiki read {nxt.slug}")
            return {"ok": True, "slug": slug,
                    "prev": prev.slug if prev is not None else None,
                    "next": nxt.slug if nxt is not None else None,
                    "render": "\n".join(lines) or f"{page.title} is alone in the wiki."}

        if action == "sitemap":
            urls = sitemap(store)
            return {"ok": True, "render": render_sitemap(store),
                    "urls": urls}

        if action == "canonical":
            missing = canonical_missing(store, category)
            return {"ok": True,
                    "render": render_canonical(store, category),
                    "missing": missing,
                    "dangling_parents": dangling_parents(store)}

        if action == "canonical-new":
            slug = (slug or "").strip().lower()
            if slug not in CANONICAL_PAGES:
                return _err("give a canonical slug: action=canonical-new slug=<"
                            + "|".join(CANONICAL_PAGES) + "> [category=]")
            if store.get(slug) is not None:
                return _err(f"page {slug!r} already exists")
            title = slug.replace("-", " ").title()
            type_ = ("overview" if slug == "overview"
                     else "troubleshooting" if slug == "troubleshooting"
                     else "guide")
            try:
                page = store.create(title, canonical_body(slug),
                                    type=type_, category=category)
            except ValueError as exc:
                return _err(str(exc))
            return {"ok": True, "slug": page.slug, "page": _page_dict(page)}

        if action in ("health", "doctor", "integrity", "stats"):
            fn = {"health": _ops.health, "doctor": _ops.doctor,
                  "integrity": _ops.integrity_report,
                  "stats": _ops.metrics}[action]
            payload = fn(store)
            return {"ok": True, action: payload,
                    "render": _ops.render_health(store)
                    if action == "health" else ""}

        if action == "related":
            slug = (slug or "").strip().lower()
            if store.get(slug) is None:
                return _err(f"no page {slug!r}")
            return {"ok": True, "slug": slug,
                    "related": related_pages(
                        store, slug, limit=limit)}

        if action == "duplicates":
            return {"ok": True, "duplicates": duplicate_pages(store)}

        if action == "move":
            slug = (slug or "").strip().lower()
            if not (title or "").strip():
                return _err("give the new slug: action=move slug=<old> "
                            "title=<new-slug>")
            try:
                moved = store.move(slug, title.strip())
            except ValueError as exc:
                return _err(str(exc))
            if not moved:
                return _err(f"no page {slug!r}, or the new slug exists")
            return {"ok": True, "slug": store.get(
                title.strip().lower()).slug if store.get(
                    title.strip().lower()) else title.strip().lower(),
                "moved_from": slug}

        if action == "metadata":
            slug = (slug or "").strip().lower()
            fields: dict[str, Any] = {}
            if type:
                fields["type"] = type.strip().lower()
            if category:
                fields["category"] = category
            if parent:
                fields["parent"] = parent
            if summary:
                fields["summary"] = summary
            if tags:
                fields["tags"] = _split_tags(tags)
            if subcategory:
                fields["subcategory"] = subcategory
            if cover:
                fields["cover"] = cover
            if prev:
                fields["prev"] = prev
            if next:
                fields["next"] = next
            if order is not None:
                fields["order"] = order
            if not fields:
                return _err("give a field to update: action=metadata "
                            "slug=<slug> category=<...> ...")
            try:
                if not store.update_metadata(slug, **fields):
                    return _err(f"no page {slug!r}")
            except ValueError as exc:
                return _err(str(exc))
            page = store.get(slug)
            assert page is not None
            return {"ok": True, "slug": slug, "page": _page_dict(page)}

        if action == "audit":
            return {"ok": True,
                    "audit": store.audit(limit)}

        if action == "learning":
            return {"ok": True,
                    "learning": department_learning_stats()}

        if action == "export":
            return {"ok": True, "export": store.export_all()}

        if action == "backup":
            if not (path or "").strip():
                return _err("give a path: action=backup path=<file>")
            try:
                written = store.backup(path.strip())
            except (OSError, ValueError) as exc:
                return _err(f"backup failed: {exc}")
            return {"ok": True, "backup": str(written)}

        if action == "repair":
            return {"ok": True, **_ops.repair(
                store, fix_dangling_parents=True, rebuild_index=True)}

        return _err(f"unknown action {action!r} — list, read, create, "
                    "edit, search, links, backlinks, orphans, broken, "
                    "history, revert, template, import, from-memory, "
                    "board, remove, reparent, nav, sitemap, canonical, canonical-new, "
                    "health, doctor, integrity, stats, related, "
                    "duplicates, move, metadata, audit, learning, "
                    "export, backup, repair")


# ── Wave 176: composed parity query ───────────────────────────────
# One query surface over the same wiki organ the brain tool drives
# (WikiStore + nomorals.wiki search/links/nav/operations/index —
# no second store/parser). Catalogue/types/actions touch nothing;
# lists page with count/total/has_more; writes are POST-only at the
# endpoint; backup paths confine to the workspace there. Validation
# (unknown action/type/canonical slug, bool/non-int paging/order/
# rev/days, non-finite threshold, missing title/body/query/slug,
# bad cover, garbage tags/payload) runs before any store/file
# touch. Nothing here imposes a moral or artificial limit: ranges
# are the organ's own (threshold is a similarity in 0..1).

WIKI_QUERY_ACTIONS = (
    "status", "home", "actions", "types", "categories", "list",
    "read", "search", "links", "backlinks", "orphans", "broken",
    "history", "nav", "sitemap", "sidebar", "canonical", "related",
    "duplicates", "graph", "stale", "health", "doctor", "integrity",
    "stats", "audit", "learning", "export",
    "create", "edit", "retitle", "revert", "template", "import",
    "from_memory", "board", "remove", "reparent", "move",
    "metadata", "canonical_new", "backup", "repair", "restore",
)
_WQ_READS = WIKI_QUERY_ACTIONS[:28]
_WQ_POST_ONLY = tuple(a for a in WIKI_QUERY_ACTIONS
                      if a not in _WQ_READS)
_WQ_PROVENANCE = ("local wiki organ (nomorals.tools.wiki wiki_query "
                  "over nomorals.wiki WikiStore/search/links/nav/"
                  "operations/index, store <home>/wiki/wiki.json — "
                  "the same file the wiki tool and /wiki verb read)")
_WQ_TEXT = ("slug", "title", "body", "query", "text", "type",
            "category", "parent", "summary", "note", "subcategory",
            "cover", "prev", "next", "path", "new_slug", "tag")
_WQ_SLUG_ACTIONS = ("read", "links", "backlinks", "history", "nav",
                    "related", "edit", "retitle", "revert", "board",
                    "remove", "reparent", "move", "metadata")
_WQ_ALL = 10 ** 9  # organ list cap: paging slices the full ranked list


def _wq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _WQ_PROVENANCE}


def _wq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows),
                  "limit": limit, "offset": offset}


def _wq_catalogue():
    detail = {
        "status": "store stats + counts, nothing created",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "types": "paged page types",
        "categories": "paged categories in use",
        "list": "paged pages (category= filters)",
        "read": "one page + chat render (slug)",
        "search": "ranked matches paged (query; type/category/tag/"
                  "parent/prefix filters)",
        "links": "a page's outgoing links paged (slug)",
        "backlinks": "pages linking to one, paged (slug)",
        "orphans": "unlinked pages paged",
        "broken": "broken links paged, each named",
        "history": "a page's revisions paged (slug)",
        "nav": "previous/next neighbours (slug)",
        "sitemap": "every page as /wiki/<slug>, paged",
        "sidebar": "sidebar tree flattened, paged",
        "canonical": "canonical five a category lacks (category)",
        "related": "related pages paged (slug)",
        "duplicates": "near-duplicate pairs paged (threshold)",
        "graph": "link-graph metrics",
        "stale": "pages untouched for days=, paged",
        "health": "operations health payload",
        "doctor": "health + named next actions",
        "integrity": "full QA integrity report",
        "stats": "store+index+graph+learning metrics",
        "audit": "audit ledger paged, oldest first",
        "learning": "department learning stats",
        "export": "whole-wiki export, pages paged",
        "create": "write a page (title, body) write",
        "edit": "replace a body (slug, body) write",
        "retitle": "rename title, slug stays (slug, title) write",
        "revert": "restore a revision (slug, rev) write",
        "template": "scaffold from a type skeleton write",
        "import": "markdown with frontmatter (text) write",
        "from_memory": "page from memory recall (query) write",
        "board": "export a page to the board (slug) write",
        "remove": "delete a page (slug) write",
        "reparent": "move under a parent (slug, parent) write",
        "move": "rename slug rewriting links (slug, new_slug) write",
        "metadata": "update frontmatter fields (slug) write",
        "canonical_new": "scaffold a canonical page write",
        "backup": "write whole-wiki backup (path) write",
        "repair": "named repairs (dangling parents, index) write",
        "restore": "restore an export payload write",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _WQ_POST_ONLY}
            for n in WIKI_QUERY_ACTIONS]


def _wq_classify(message):
    low = message.lower()
    if "no page" in low or "no revision" in low or "already exists" in low:
        return "not_found"
    if "outside the workspace" in low:
        return "refused"
    if "memory is off" in low or "memory holds nothing" in low:
        return "unavailable"
    if low.startswith(("wiki:", "unknown", "give", "bad ")) \
            or "must be" in low or "needs" in low:
        return "bad_input"
    return "upstream"


def wiki_query(action="status", *, context=None, confine_root=None,
               limit=20, offset=0, order=None, rev=0, days=180,
               threshold=0.8, tags=None, payload=None, replace=False,
               prefix=False, **kw):
    """Composed wiki surface; validation before any store touch."""
    import math
    from pathlib import Path

    if not isinstance(action, str):
        return _wq_err("action must be a string")
    action = (action or "status").strip().lower().replace("-", "_")
    if action not in WIKI_QUERY_ACTIONS:
        return _wq_err(
            f"unknown wiki action {action!r} — one of "
            f"{', '.join(WIKI_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("rev", rev), ("days", days)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _wq_err(f"{nm} must be an integer", action=action)
    if limit < 1:
        return _wq_err("limit must be >= 1", action=action)
    if offset < 0:
        return _wq_err("offset must be >= 0", action=action)
    if rev < 0:
        return _wq_err("rev must be >= 0", action=action)
    if days < 0:
        return _wq_err("days must be >= 0", action=action)
    if order is not None and (isinstance(order, bool)
                              or not isinstance(order, int)):
        return _wq_err("order must be an integer or null", action=action)
    if isinstance(threshold, bool) \
            or not isinstance(threshold, (int, float)) \
            or not math.isfinite(float(threshold)) \
            or not 0.0 <= float(threshold) <= 1.0:
        return _wq_err("threshold must be a number in 0..1",
                       action=action)
    for nm, val in (("replace", replace), ("prefix", prefix)):
        if not isinstance(val, bool):
            return _wq_err(f"{nm} must be a boolean", action=action)
    unknown = set(kw) - set(_WQ_TEXT)
    if unknown:
        return _wq_err(f"unknown wiki field(s): "
                       f"{', '.join(sorted(unknown))}", action=action)
    p: dict[str, Any] = {}
    for nm in _WQ_TEXT:
        val = kw.get(nm, "")
        if val is not None and not isinstance(val, str):
            return _wq_err(f"{nm} must be a string", action=action)
        p[nm] = (val or "").strip()
    p["slug"] = p["slug"].lower()
    p["type"] = p["type"].lower()
    # tags: comma string or list of strings, never char-exploded.
    if tags is None:
        tag_list: list[str] = []
    elif isinstance(tags, str):
        tag_list = _split_tags(tags)
    elif isinstance(tags, (list, tuple)) and all(
            isinstance(t, str) for t in tags):
        tag_list = [t.strip() for t in tags if t.strip()]
    else:
        return _wq_err("tags must be a string or list of strings",
                       action=action)
    if p["tag"]:
        tag_list = tag_list or [p["tag"]]
    # Per-action pure validation, before the store is opened.
    from ..wiki.pages import parse_frontmatter, slugify, validate_cover

    if p["type"] and p["type"] not in PAGE_TYPES:
        return _wq_err(f"unknown page type {p['type']!r} — one of "
                       f"{', '.join(sorted(PAGE_TYPES))}", action=action)
    if p["cover"]:
        try:
            validate_cover(p["cover"])
        except ValueError as exc:
            return _wq_err(str(exc), action=action)
    if action in _WQ_SLUG_ACTIONS and not p["slug"]:
        return _wq_err(f"give a slug: action={action} slug=<slug>",
                       action=action)
    if action == "create":
        if not p["title"] or not p["body"]:
            return _wq_err("give a title and body: action=create "
                           "title=<title> body=<...>", action=action)
        try:
            slugify(p["title"])
        except ValueError as exc:
            return _wq_err(str(exc), action=action)
    if action == "edit" and not p["body"]:
        return _wq_err("give a body: action=edit slug=<slug> body=<...>",
                       action=action)
    if action == "retitle" and not p["title"]:
        return _wq_err("give a title: action=retitle slug=<slug> "
                       "title=<...>", action=action)
    if action == "revert" and rev < 1:
        return _wq_err("give a revision: action=revert slug=<slug> "
                       "rev=<n>", action=action)
    if action == "search" and not p["query"]:
        return _wq_err("give a query: action=search query=<words>",
                       action=action)
    if action == "template":
        if p["type"] not in PAGE_TYPES:
            return _wq_err("give a type: action=template type=<"
                           + "|".join(sorted(PAGE_TYPES)) + "> title=<...>",
                           action=action)
        if not p["title"]:
            return _wq_err("give a title: action=template type=<type> "
                           "title=<...>", action=action)
    if action == "import":
        if not p["text"]:
            return _wq_err("give markdown: action=import text=<markdown "
                           "with frontmatter>", action=action)
        try:
            fields, body = parse_frontmatter(p["text"])
        except ValueError as exc:
            return _wq_err(str(exc), action=action)
        if not str(fields.get("title", "") or "").strip() \
                or not body.strip():
            return _wq_err("wiki: imported markdown needs a frontmatter "
                           "title and a body", action=action)
    if action == "from_memory" and not p["query"]:
        return _wq_err("give a query: action=from_memory query=<words>",
                       action=action)
    if action == "move":
        target = p["new_slug"] or p["title"]
        if not target:
            return _wq_err("give the new slug: action=move slug=<old> "
                           "new_slug=<new>", action=action)
        try:
            p["new_slug"] = slugify(target)
        except ValueError as exc:
            return _wq_err(str(exc), action=action)
        if p["new_slug"] == p["slug"]:
            return _wq_err(f"page {p['slug']!r} already has that slug",
                           action=action)
    if action == "canonical_new" and p["slug"] not in CANONICAL_PAGES:
        return _wq_err("give a canonical slug: action=canonical_new "
                       "slug=<" + "|".join(CANONICAL_PAGES) + ">",
                       action=action)
    if action == "metadata" and not any(
            (p["type"], p["category"], p["parent"], p["summary"],
             tag_list, p["subcategory"], p["cover"], p["prev"],
             p["next"], order is not None)):
        return _wq_err("give a field to update: action=metadata "
                       "slug=<slug> category=<...> ...", action=action)
    if action == "backup":
        if not p["path"]:
            return _wq_err("give a path: action=backup path=<file>",
                           action=action)
        if confine_root:
            root = Path(confine_root).resolve()
            raw = Path(p["path"])
            cand = (raw if raw.is_absolute() else root / raw).resolve()
            if cand == root or root not in cand.parents:
                return _wq_err("path is outside the workspace",
                               kind="refused", action=action)
            p["path"] = str(cand)
    if action == "restore":
        if not isinstance(payload, dict) or not isinstance(
                payload.get("pages"), dict):
            return _wq_err("wiki: restore payload needs a pages mapping",
                           action=action)
        for slug_, data in payload["pages"].items():
            if not isinstance(data, dict) or not str(
                    data.get("slug", "") or "").strip() or not str(
                    data.get("title", "") or "").strip():
                return _wq_err(f"wiki: page {slug_!r} lacks slug/title",
                               action=action)

    base = {"ok": True, "action": action,
            "provenance": _WQ_PROVENANCE,
            "post_only": list(_WQ_POST_ONLY)}
    if action == "actions":
        page, meta = _wq_page(_wq_catalogue(), limit, offset)
        return {**base, "catalogue": page, **meta}
    if action == "types":
        rows = [{"type": t} for t in sorted(PAGE_TYPES)]
        page, meta = _wq_page(rows, limit, offset)
        return {**base, "types": page, **meta}
    if action == "learning":
        return {**base, "learning": department_learning_stats()}

    store = _store(context)
    slug = p["slug"]

    def need_page():
        page = store.get(slug) if slug else None
        if page is None:
            return None, _wq_err(f"no page {slug!r} — action=list shows "
                                 "what exists", kind="not_found",
                                 action=action)
        return page, None

    try:
        if action in ("status", "home"):
            stats = store.stats()
            return {**base, "stats": stats,
                    "counts": {"pages": stats["pages"],
                               "categories": stats["categories"],
                               "tags": stats["tags"],
                               "revisions": stats["revisions"],
                               "types": len(PAGE_TYPES)},
                    "actions": list(WIKI_QUERY_ACTIONS)}
        if action == "categories":
            rows = [{"category": c} for c in store.categories()]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "categories": page, **meta}
        if action == "list":
            rows = [_page_dict(pg)
                    for pg in store.list_pages(p["category"])]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "pages": page,
                    "render": render_page_list(store, p["category"]),
                    **meta}
        if action == "read":
            page, err = need_page()
            if err:
                return err
            return {**base, "page": _page_dict(page),
                    "render": render_chat(store, page)}
        if action == "search":
            results = search_pages(
                store, p["query"], limit=_WQ_ALL, type=p["type"],
                category=p["category"],
                tag=tag_list[0] if tag_list else "",
                parent=p["parent"].lower(), prefix=prefix)
            rows = [_page_dict(pg) for pg in results]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "results": page,
                    "render": render_search_results(results, p["query"]),
                    **meta}
        if action == "links":
            page, err = need_page()
            if err:
                return err
            from ..wiki.links import extract_links

            rows = []
            for target in extract_links(page.body):
                resolved = resolve_link(store, target)
                rows.append({"target": target, "slug": resolved,
                             "broken": resolved is None})
            page_rows, meta = _wq_page(rows, limit, offset)
            return {**base, "slug": slug, "links": page_rows, **meta}
        if action == "backlinks":
            _page, err = need_page()
            if err:
                return err
            rows = [{"slug": s} for s in backlinks_for(store, slug)]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "slug": slug, "backlinks": page, **meta}
        if action == "orphans":
            rows = [_page_dict(pg) for pg in orphan_pages(store)]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "pages": page,
                    "render": render_orphans(store), **meta}
        if action == "broken":
            page, meta = _wq_page(broken_links(store), limit, offset)
            return {**base, "broken": page,
                    "render": render_broken(store), **meta}
        if action == "history":
            page, err = need_page()
            if err:
                return err
            rows = [dict(r) for r in page.revisions]
            page_rows, meta = _wq_page(rows, limit, offset)
            return {**base, "slug": slug, "revisions": page_rows,
                    "render": render_history(page), **meta}
        if action == "nav":
            page, err = need_page()
            if err:
                return err
            prev_pg, next_pg = neighbors(store, slug)
            return {**base, "slug": slug,
                    "prev": prev_pg.slug if prev_pg else None,
                    "next": next_pg.slug if next_pg else None}
        if action == "sitemap":
            rows = [{"url": u} for u in sitemap(store)]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "urls": page,
                    "render": render_sitemap(store), **meta}
        if action == "sidebar":
            from ..wiki import flatten_tree, sidebar_tree

            rows = [{"slug": pg.slug, "title": pg.title,
                     "category": pg.category, "parent": pg.parent}
                    for pg in flatten_tree(sidebar_tree(store))]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "pages": page, **meta}
        if action == "canonical":
            rows = [{"slug": s} for s in canonical_missing(
                store, p["category"])]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "missing": page,
                    "dangling_parents": dangling_parents(store),
                    "render": render_canonical(store, p["category"]),
                    **meta}
        if action == "related":
            _page, err = need_page()
            if err:
                return err
            rows = related_pages(store, slug, limit=_WQ_ALL)
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "slug": slug, "related": page, **meta}
        if action == "duplicates":
            rows = duplicate_pages(store, threshold=float(threshold))
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "duplicates": page, **meta}
        if action == "graph":
            from ..wiki import graph_stats

            return {**base, "graph": graph_stats(store)}
        if action == "stale":
            rows = _ops.stale_pages(store, days=days)
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "stale": page, **meta}
        if action in ("health", "doctor", "integrity", "stats"):
            fn = {"health": _ops.health, "doctor": _ops.doctor,
                  "integrity": _ops.integrity_report,
                  "stats": _ops.metrics}[action]
            return {**base, action: fn(store),
                    "render": _ops.render_health(store)
                    if action == "health" else ""}
        if action == "audit":
            rows = store.audit(_WQ_ALL)
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "audit": page, **meta}
        if action == "export":
            exported = store.export_all()
            rows = [exported["pages"][s]
                    for s in sorted(exported["pages"])]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "schema": exported["schema"],
                    "version": exported["version"],
                    "exported_at": exported["exported_at"],
                    "pages": page, **meta}
        # ── writes (POST-only at the endpoint) ──
        if action == "create":
            page = store.create(
                p["title"], p["body"], type=p["type"] or "guide",
                category=p["category"], parent=p["parent"],
                order=order, summary=p["summary"], tags=tag_list,
                subcategory=p["subcategory"], cover=p["cover"],
                prev=p["prev"].lower(), next=p["next"].lower())
            return {**base, "slug": page.slug, "page": _page_dict(page)}
        if action == "edit":
            _page, err = need_page()
            if err:
                return err
            store.update(slug, p["body"], note=p["note"])
            return {**base, "slug": slug,
                    "page": _page_dict(store.get(slug))}
        if action == "retitle":
            _page, err = need_page()
            if err:
                return err
            store.retitle(slug, p["title"])
            return {**base, "slug": slug,
                    "page": _page_dict(store.get(slug))}
        if action == "revert":
            page, err = need_page()
            if err:
                return err
            if not any(r.get("rev") == rev for r in page.revisions):
                return _wq_err(f"no revision {rev} on page {slug!r}",
                               kind="not_found", action=action)
            store.revert(slug, rev)
            return {**base, "slug": slug,
                    "page": _page_dict(store.get(slug))}
        if action == "template":
            page = store.create(p["title"],
                                template_body(p["type"], p["title"]),
                                type=p["type"], category=p["category"])
            return {**base, "slug": page.slug, "page": _page_dict(page)}
        if action == "import":
            page = store.import_markdown(p["text"])
            return {**base, "slug": page.slug, "page": _page_dict(page)}
        if action == "from_memory":
            memory = _memory(context)
            if memory is None:
                return _wq_err("memory is off in this session",
                               kind="unavailable", action=action)
            from ..wiki.surface import build_from_memory

            page, sources = build_from_memory(
                store, memory, p["query"], p["title"])
            return {**base, "slug": page.slug,
                    "page": _page_dict(page), "sources": sources}
        if action == "board":
            _page, err = need_page()
            if err:
                return err
            from ..media.edit_engine.board import BoardStore

            doc = export_to_board(store, slug)
            home = getattr(getattr(context, "settings", None),
                           "home_path", None)
            boards = BoardStore(home=home) if home else BoardStore()
            return {**base, "slug": slug, "board_id": doc.id,
                    "board": boards.save(doc)}
        if action == "remove":
            _page, err = need_page()
            if err:
                return err
            store.delete(slug)
            return {**base, "slug": slug, "removed": True}
        if action == "reparent":
            _page, err = need_page()
            if err:
                return err
            store.reparent(slug, p["parent"])
            return {**base, "slug": slug,
                    "page": _page_dict(store.get(slug))}
        if action == "move":
            _page, err = need_page()
            if err:
                return err
            if store.get(p["new_slug"]) is not None:
                return _wq_err(f"slug {p['new_slug']!r} already exists",
                               kind="not_found", action=action)
            store.move(slug, p["new_slug"])
            return {**base, "slug": p["new_slug"], "moved_from": slug}
        if action == "metadata":
            _page, err = need_page()
            if err:
                return err
            fields: dict[str, Any] = {}
            if p["type"]:
                fields["type"] = p["type"]
            if p["category"]:
                fields["category"] = p["category"]
            if p["parent"]:
                fields["parent"] = p["parent"]
            if p["summary"]:
                fields["summary"] = p["summary"]
            if tag_list:
                fields["tags"] = tag_list
            if p["subcategory"]:
                fields["subcategory"] = p["subcategory"]
            if p["cover"]:
                fields["cover"] = p["cover"]
            if p["prev"]:
                fields["prev"] = p["prev"]
            if p["next"]:
                fields["next"] = p["next"]
            if order is not None:
                fields["order"] = order
            store.update_metadata(slug, **fields)
            return {**base, "slug": slug,
                    "page": _page_dict(store.get(slug))}
        if action == "canonical_new":
            if store.get(slug) is not None:
                return _wq_err(f"page {slug!r} already exists",
                               kind="not_found", action=action)
            title = slug.replace("-", " ").title()
            type_ = ("overview" if slug == "overview"
                     else "troubleshooting"
                     if slug == "troubleshooting" else "guide")
            page = store.create(title, canonical_body(slug),
                                type=type_, category=p["category"])
            return {**base, "slug": page.slug, "page": _page_dict(page)}
        if action == "backup":
            return {**base, "backup": str(store.backup(p["path"]))}
        if action == "repair":
            return {**base, **_ops.repair(
                store, fix_dangling_parents=True, rebuild_index=True)}
        if action == "restore":
            return {**base, **store.restore(payload, replace=replace)}
    except ValueError as exc:
        message = str(exc)
        return _wq_err(message, kind=_wq_classify(message),
                       action=action)
    except OSError as exc:
        return _wq_err(f"wiki store failed: {exc}", kind="upstream",
                       action=action)
    except Exception as exc:  # noqa: BLE001 — honest kind, named
        message = str(exc) or exc.__class__.__name__
        return _wq_err(message, kind=_wq_classify(message),
                       action=action)
    return _wq_err(f"unknown wiki action {action!r}", action=action)


def format_wiki_query(out):
    """Plain-words wiki reply for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        msg = (out or {}).get("error", "wiki failed")
        return f"wiki: {msg}"
    action = out.get("action", "status")
    lines = [f"wiki {action}:"]
    if "catalogue" in out:
        lines += [f"- {r['name']}: {r['detail']}"
                  for r in out["catalogue"]]
    elif action in ("status", "home"):
        c = out.get("counts", {})
        lines.append(f"pages={c.get('pages')} "
                     f"categories={c.get('categories')} "
                     f"tags={c.get('tags')} "
                     f"revisions={c.get('revisions')}")
    elif "page" in out and isinstance(out["page"], dict):
        pg = out["page"]
        lines.append(f"{pg.get('title')} ({pg.get('slug')}) "
                     f"[{pg.get('type')}]")
        if pg.get("summary"):
            lines.append(pg["summary"])
    elif "results" in out:
        lines.append(f"{out.get('count')} of {out.get('total')} matches")
        lines += [f"- {r['title']} ({r['slug']})"
                  for r in out["results"][:10]]
    elif "pages" in out and isinstance(out["pages"], list):
        lines.append(f"{out.get('count')} of {out.get('total')} pages")
        lines += [f"- {r.get('title', r.get('slug'))} ({r.get('slug')})"
                  for r in out["pages"][:10]]
    elif "types" in out:
        lines.append(", ".join(r["type"] for r in out["types"]))
    elif "categories" in out:
        lines.append(", ".join(r["category"]
                               for r in out["categories"]) or "none yet")
    elif "links" in out:
        lines += [f"- {r['target']}"
                  + (" (broken)" if r["broken"] else f" -> {r['slug']}")
                  for r in out["links"][:10]] or ["no links"]
    elif "backlinks" in out:
        lines.append(", ".join(r["slug"] for r in out["backlinks"])
                     or "no backlinks")
    elif "broken" in out:
        lines += [f"- {r['from']} -> {r['target']}"
                  for r in out["broken"][:10]] or ["no broken links"]
    elif "revisions" in out:
        lines.append(f"{out.get('count')} of {out.get('total')} "
                     "revisions")
    elif "urls" in out:
        lines += [r["url"] for r in out["urls"][:10]]
    elif "missing" in out:
        lines.append("missing: " + (", ".join(
            r["slug"] for r in out["missing"]) or "none"))
    elif "related" in out:
        lines += [f"- {r['title']} ({r['slug']})"
                  for r in out["related"][:10]] or ["none related"]
    elif "duplicates" in out:
        lines += [f"- {r['a']} ~ {r['b']} ({r['similarity']})"
                  for r in out["duplicates"][:10]] or ["no duplicates"]
    elif "audit" in out:
        lines.append(f"{out.get('count')} of {out.get('total')} "
                     "audit events")
    elif "stale" in out:
        lines += [f"- {r['slug']} ({r['age_days']}d)"
                  for r in out["stale"][:10]] or ["nothing stale"]
    else:
        for key in ("slug", "removed", "moved_from", "backup",
                    "board", "added", "updated", "total", "prev",
                    "next", "graph", "learning"):
            if key in out:
                lines.append(f"{key}: {out[key]}")
    if out.get("has_more"):
        lines.append(f"more available (offset "
                     f"{out.get('offset', 0) + out.get('count', 0)})")
    lines.append(f"provenance: {out.get('provenance', '')}")
    return "\n".join(lines)
