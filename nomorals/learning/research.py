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

from collections.abc import Callable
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


def default_research(area: str, *, max_sources: int = 0,
                     fetch_text: bool = True) -> list[Source]:
    """Research ``area`` via the federated spine + web fetch.

    Discovery first (spine, all three queries, deduped by URL),
    then fetch each hit's page for its article text.  A fetch that
    fails is skipped with a debug log — one dead page never kills
    the pass.  ``max_sources`` 0 = unlimited: no truncation is
    applied by this layer (the spine's own result window is the
    only bound, and it is the search layer's, not a learning cap).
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
    seen: dict[str, Source] = {}
    for query in research_queries(area):
        try:
            response = spine.search(query)
        except Exception as exc:  # noqa: BLE001 - one bad query never fatal
            _log.debug("learn research query %r failed: %s", query, exc)
            continue
        for hit in getattr(response, "hits", []) or []:
            url = str((hit.provenance or {}).get("url") or "").strip()
            if not url or url in seen:
                continue
            seen[url] = Source(url=url, title=str(hit.title or ""),
                               snippet=str(hit.snippet or ""))
            if max_sources and len(seen) >= int(max_sources):
                break
        if max_sources and len(seen) >= int(max_sources):
            break
    sources = list(seen.values())
    if not fetch_text:
        return sources
    try:
        from ..tools.web import web_extract
    except Exception as exc:  # noqa: BLE001 - fetch is a bonus, not a need
        _log.debug("learn research: no web_extract: %s", exc)
        return sources
    fetched: list[Source] = []
    for src in sources:
        try:
            page = web_extract(src.url, max_chars=40000)
            text = str(page.get("text") or "")
            fetched.append(Source(
                url=src.url,
                title=str(page.get("title") or src.title),
                text=text, snippet=src.snippet or text[:500]))
        except Exception as exc:  # noqa: BLE001 - one dead page skipped
            _log.debug("learn research fetch %s failed: %s", src.url, exc)
            continue
    return fetched


#: Backwards-friendly alias for the protocol type.
ResearcherFn = Callable[..., list[Source]]
