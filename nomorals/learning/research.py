"""Research stage: extensive research into a capability area.

The learner is never limited to prior knowledge and never works
from a fixed topic list — it researches the area on the open web,
through the stacks that already exist:

* the federated search spine (:class:`nomorals.search.spine.SearchSpine`)
  for discovery, and
* :func:`nomorals.tools.web.web_extract` (module-level, readability
  extraction) for fetching pages.

No new fetch client, no new search engine.  GitHub code search is
genuinely absent from the repo (only recon exists) — the researcher
goes through the spine + fetch, never through scraped GitHub HTML.

A ``Researcher`` is any callable ``(area, *, max_sources) ->
list[Source]``; the learner takes one so tests and modules can stub
it.  ``default_research`` is the production one.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Protocol

from ..core.logging_setup import get_logger

__all__ = ["Source", "Researcher", "default_research", "research_queries"]

_log = get_logger(__name__)

#: Queries the researcher asks about an area.  Deliberately open:
#: techniques, how-tos, and current practice — the web decides what
#: is current, not a baked-in list.
_QUERY_TEMPLATES = (
    "{area} techniques",
    "how to {area}",
    "{area} best practices tutorial",
)


def research_queries(area: str) -> list[str]:
    """The open queries asked about ``area`` (no fixed topic list)."""
    area = str(area or "").strip()
    return [t.format(area=area) for t in _QUERY_TEMPLATES] if area else []


@dataclass
class Source:
    """One researched source: named, fetched, citable."""

    url: str
    title: str = ""
    text: str = ""
    snippet: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "title": self.title,
                "text": self.text, "snippet": self.snippet}


class Researcher(Protocol):
    """A researcher: area -> sources.  ``max_sources`` 0 = unlimited."""

    def __call__(self, area: str, *, max_sources: int = 0
                 ) -> list[Source]: ...


def _research_width() -> int:
    """Parallel width for discovery+fetch (owner override, uncapped)."""
    raw = (os.environ.get("NM_LEARN_RESEARCH_WORKERS") or "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return 8


def default_research(area: str, *, max_sources: int = 0,
                     fetch_text: bool = True) -> list[Source]:
    """Research ``area`` via the federated spine + web fetch.

    Discovery queries and page fetches are independent I/O, so they
    fan out in parallel (width ``NM_LEARN_RESEARCH_WORKERS``, owner
    override uncapped) instead of queueing serially behind each
    other; results keep deterministic query/discovery order and are
    deduped by URL. A fetch that fails keeps the discovered source
    with its snippet (labelled by the missing text) — one dead page
    never kills the pass and never silently drops evidence.
    ``max_sources`` 0 = unlimited: no truncation is applied by this
    layer (the spine's own result window is the only bound, and it
    is the search layer's, not a learning cap).
    """
    area = str(area or "").strip()
    if not area:
        return []
    try:
        from ..search.spine import SearchSpine
    except Exception as exc:  # noqa: BLE001 - no spine, no research
        _log.debug("learn research: no search spine: %s", exc)
        return []
    spine = SearchSpine()
    queries = research_queries(area)

    def _discover(query: str) -> list[Source]:
        try:
            response = spine.search(query)
        except Exception as exc:  # noqa: BLE001 - one bad query never fatal
            _log.debug("learn research query %r failed: %s", query, exc)
            return []
        out: list[Source] = []
        for hit in getattr(response, "hits", []) or []:
            url = str((hit.provenance or {}).get("url") or "").strip()
            if url:
                out.append(Source(url=url, title=str(hit.title or ""),
                                  snippet=str(hit.snippet or "")))
        return out

    width = max(1, min(_research_width(), len(queries) or 1))
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-learn-research", work_kind="io") as pool:
        per_query = list(pool.map(_discover, queries))
    seen: dict[str, Source] = {}
    for hits in per_query:  # deterministic order, deduped by URL
        for src in hits:
            if src.url not in seen:
                seen[src.url] = src
            if max_sources and len(seen) >= int(max_sources):
                break
        if max_sources and len(seen) >= int(max_sources):
            break
    sources = list(seen.values())
    if not fetch_text or not sources:
        return sources
    try:
        from ..tools.web import web_extract
    except Exception as exc:  # noqa: BLE001 - fetch is a bonus, not a need
        _log.debug("learn research: no web_extract: %s", exc)
        return sources

    def _fetch(src: Source) -> Source:
        try:
            page = web_extract(src.url, max_chars=40000)
            text = str(page.get("text") or "")
            return Source(url=src.url,
                          title=str(page.get("title") or src.title),
                          text=text,
                          snippet=src.snippet or text[:500])
        except Exception as exc:  # noqa: BLE001 - keep the snippet source
            _log.debug("learn research fetch %s failed: %s", src.url, exc)
            return src

    width = max(1, min(_research_width(), len(sources)))
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-learn-fetch", work_kind="io") as pool:
        return list(pool.map(_fetch, sources))


#: Backwards-friendly alias for the protocol type.
ResearcherFn = Callable[..., list[Source]]
