"""Wiki links: ``[[Page]]`` extraction, resolution, backlinks,
orphans, and the broken-link report.

craft-wiki links pages with absolute ``/apps/<app>/<page>/`` paths;
Devon's wiki links with ``[[Title]]`` (and ``[[Title|label]]``) plus
``/wiki/<slug>`` markdown links. A link that names no page is
BROKEN and is reported by name — never silently dropped, never
auto-fixed into a different page.

The link-graph department builds the whole graph in ONE pass over
the corpus with O(1) slug/title resolution and caches it keyed by
store version.  The old shape resolved every link with a title scan
and computed orphans by re-running backlinks per page — O(n²) work
that queued every report behind every other.  Now backlinks,
orphans, broken links and graph metrics all read the same cached
graph; extraction shards run in parallel lanes on large corpora.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from .pages import slugify

__all__ = [
    "backlinks_for",
    "broken_links",
    "build_graph",
    "extract_links",
    "extract_wikilinks",
    "graph_stats",
    "orphan_pages",
    "resolve_link",
]

_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]")
_MDLINK_RE = re.compile(r"\[[^\]]*\]\(/wiki/([a-z0-9-]+)[^)]*\)")

_GRAPH_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}
_GRAPH_LOCK = threading.Lock()


def extract_wikilinks(body: str) -> list[str]:
    """Every ``[[target]]`` in a body, in order, deduplicated."""
    found: list[str] = []
    seen: set[str] = set()
    for target in _WIKILINK_RE.findall(body or ""):
        target = target.strip()
        if target and target not in seen:
            seen.add(target)
            found.append(target)
    return found


def extract_links(body: str) -> list[str]:
    """Every link target in a body: ``[[...]]`` plus ``/wiki/<slug>``."""
    found = extract_wikilinks(body)
    seen = set(found)
    for slug in _MDLINK_RE.findall(body or ""):
        if slug not in seen:
            seen.add(slug)
            found.append(slug)
    return found


def _resolver(pages: list[Any]):
    """O(1) target→slug resolution over a page snapshot."""
    by_slug = {p.slug for p in pages}
    by_title = {p.title.lower(): p.slug for p in pages}

    def resolve(target: str) -> str | None:
        target = str(target or "").strip()
        if not target:
            return None
        try:
            slug = slugify(target)
        except ValueError:
            return None
        if slug in by_slug:
            return slug
        return by_title.get(target.lower())

    return resolve


def resolve_link(store: Any, target: str) -> str | None:
    """A link target → a page slug, by slug first, then by title.

    ``[[goldenswing]]`` and ``[[GoldenSwing]]`` resolve to the same
    page; a target naming no page resolves to ``None`` (broken).
    """
    target = str(target or "").strip()
    if not target:
        return None
    try:
        slug = slugify(target)
    except ValueError:
        return None
    if store.get(slug) is not None:
        return slug
    page = store.get_by_title(target)
    return page.slug if page is not None else None


def build_graph(store: Any) -> dict[str, Any]:
    """The whole link graph in one pass, cached by store version.

    Returns outgoing/backlinks/broken/orphans plus the page map.
    Extraction parallelises across lanes on large corpora (per-page
    key); resolution and assembly are linear.  A lane failure falls
    back to inline extraction — the report never dies with a lane.
    """
    path = str(getattr(store, "path", id(store)))
    version = getattr(store, "version", None)
    pages = store.list_pages()
    if version is None:
        version = (len(pages),
                   max((p.updated_at for p in pages), default=""))
    with _GRAPH_LOCK:
        cached = _GRAPH_CACHE.get(path)
    if cached is not None and cached[0] == version:
        return cached[1]

    def _extract(page: Any) -> tuple[str, list[str]]:
        return page.slug, extract_links(page.body)

    extracted: dict[str, list[str]] = {}
    if len(pages) >= 64:
        try:
            from ..core.lanes import STANDARD, PriorityLaneExecutor
            from .index import workers

            with PriorityLaneExecutor(
                    workers=workers(),
                    thread_name_prefix="nm-wiki-links", work_kind="unknown") as lanes:
                futures = [lanes.submit(_extract, page, priority=STANDARD,
                                        key=f"wiki-links-{page.slug}")
                           for page in pages]
                for future in futures:
                    slug, targets = future.result()
                    extracted[slug] = targets
        except Exception:  # noqa: BLE001 - inline fallback
            extracted = dict(_extract(page) for page in pages)
    else:
        extracted = dict(_extract(page) for page in pages)

    resolve = _resolver(pages)
    outgoing: dict[str, list[dict[str, Any]]] = {}
    backlinks: dict[str, list[str]] = {p.slug: [] for p in pages}
    broken: list[dict[str, str]] = []
    for page in pages:
        rows = []
        for target in extracted.get(page.slug, []):
            resolved = resolve(target)
            rows.append({"target": target, "slug": resolved,
                         "broken": resolved is None})
            if resolved is None:
                broken.append({"from": page.slug, "target": target})
            elif resolved != page.slug:
                backlinks[resolved].append(page.slug)
        outgoing[page.slug] = rows
    titles = {p.slug: p.title.lower() for p in pages}
    for slug in backlinks:
        backlinks[slug] = sorted(set(backlinks[slug]),
                                 key=lambda s: titles.get(s, s))
    orphans = [p for p in pages
               if p.type != "overview" and not backlinks.get(p.slug)]
    graph = {
        "pages": {p.slug: p for p in pages},
        "outgoing": outgoing,
        "backlinks": backlinks,
        "broken": broken,
        "orphans": orphans,
        "version": version,
    }
    with _GRAPH_LOCK:
        _GRAPH_CACHE[path] = (version, graph)
    return graph


def backlinks_for(store: Any, slug: str) -> list[str]:
    """Slugs of the pages that link to ``slug``, sorted by title."""
    graph = build_graph(store)
    slug = str(slug or "").strip().lower()
    if slug not in graph["pages"]:
        return []
    return list(graph["backlinks"].get(slug, []))


def orphan_pages(store: Any) -> list[Any]:
    """Pages nothing links to — except overviews, which are roots.

    An overview page is an entry point by design (craft-wiki's
    per-app overview is the landing page); calling it an orphan
    would be wrong. Everything else with no backlinks is listed.
    """
    return list(build_graph(store)["orphans"])


def broken_links(store: Any) -> list[dict[str, str]]:
    """Every link whose target names no page, with its source.

    ``{"from": <source slug>, "target": <the text that was linked>}``
    — the report names the broken link, never a count alone.
    """
    return [dict(row) for row in build_graph(store)["broken"]]


def graph_stats(store: Any) -> dict[str, Any]:
    """Link-graph metrics for health/status: density, hubs, damage."""
    graph = build_graph(store)
    backlinks = graph["backlinks"]
    hubs = sorted(backlinks.items(), key=lambda kv: -len(kv[1]))[:5]
    total_links = sum(len(rows) for rows in graph["outgoing"].values())
    return {
        "pages": len(graph["pages"]),
        "links": total_links,
        "broken": len(graph["broken"]),
        "orphans": len(graph["orphans"]),
        "hubs": [{"slug": slug, "backlinks": len(sources)}
                 for slug, sources in hubs if sources],
        "isolated": sum(1 for slug, rows in graph["outgoing"].items()
                        if not rows and not backlinks.get(slug)),
    }
