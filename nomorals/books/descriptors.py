"""Universal story-source descriptors — descriptor-as-data adapters.

A source is a :class:`SourceDescriptor`: URL patterns, selectors,
pagination, rate limits, bot-wall behaviour, and a licence/rights label.
:class:`DescriptorAdapter` implements the :class:`SourceAdapter` surface
from a descriptor, so a new archive is a data row, not a new class.

Legal-first registry:

* **Public domain** — Project Gutenberg (Gutenberg + Gutendex API).
* **Author-posted** — Royal Road (dedicated adapter in ``sources.py``),
  Scribble Hub, AO3 (Archive of Our Own). AO3 has no official API;
  its descriptor is honest ``verified=False`` and respects AO3's
  rate limits; locked works report blocked, never bypassed.
* **Licensed official** — Webnovel (official webnovel.com), Wattpad
  (official API, needs a key — without one it reports honestly
  unavailable, never scrapes around the key).
* **Aggregator adapters** (FreeWebNovel, NovelFull, PandaNovel) already
  exist in ``sources.py`` and are NOT in this registry; this module
  records them as ``rights_class="aggregator"`` in
  :data:`KNOWN_AGGREGATORS` for labelling only.

Rules, no exceptions:

* No paywall bypass. No login bypass. No evasion of access controls.
  A chapter the public cannot read is reported blocked.
* Every descriptor carries a ``licence`` label + ``rights_class``.
  Nothing is fetched without recording where it came from.
* ``robots`` / rate limits are honoured: ``Fetcher.polite_wait``
  already spaces requests per domain; descriptors declare their
  minimum delay and the adapter enforces ``max(declared, fetcher)``.
* A descriptor with ``verified=False`` says so on every result.
* Owner-added descriptors PERSIST (AA-63): ``register_descriptor``
  with a context in reach writes the full descriptor rows to the
  KV store the book source registry binds, and the read paths
  restore them on first use — an added source survives restarts.
  Db-less use keeps the in-memory behaviour exactly.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from ..core.logging_setup import get_logger
from . import limits
from .sources import (
    Chapter,
    Fetcher,
    GenericAdapter,
    SearchHit,
    SourceAdapter,
    SourceBlocked,
    SourceError,
    StoryMeta,
    _chapter_number_from_text,
    _clean_paragraphs,
    _hit_extras,
    _links,
    _meta,
    _status_from_dom,
    normalize_status,
    normalize_url,
)

_log = get_logger(__name__)

__all__ = [
    "SourceDescriptor",
    "DescriptorAdapter",
    "GutenbergAdapter",
    "DESCRIPTORS",
    "LEGAL_SOURCES",
    "KNOWN_AGGREGATORS",
    "register_descriptor",
    "descriptor_for_url",
    "descriptor_by_id",
    "list_sources",
    "persist_owner_descriptors",
    "load_owner_descriptors",
]

# ── descriptor ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SourceDescriptor:
    """One archive as data. Selectors are (kind, value) pairs where kind
    is ``id`` | ``class`` | ``tag`` — the same vocabulary
    :class:`GenericAdapter` already uses."""

    id: str
    name: str
    domains: tuple[str, ...]
    url_patterns: tuple[str, ...] = ()
    search_url_template: str = ""  # "{query}" + "{page}" placeholders
    search_link_must_contain: str = ""
    novel_title_selectors: tuple[tuple[str, str], ...] = ()
    chapter_list_selectors: tuple[tuple[str, str], ...] = ()
    chapter_list_must_contain: str = "chapter"
    body_selectors: tuple[tuple[str, str], ...] = ()
    chapter_url_template: str = ""
    novel_url_template: str = ""  # "{slug}" — JSON-search archives
    rate_limit_seconds: float = 1.0
    bot_wall: bool = False
    licence: str = ""
    licence_note: str = ""
    rights_class: str = ""  # public_domain | author_posted | licensed_official | aggregator
    verified: bool = False
    requires_key: bool = False
    api_key_env: str = ""
    notes: str = ""

    def matches(self, url: str) -> bool:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if host in self.domains:
            return True
        return any(re.search(p, url) for p in self.url_patterns)


# ── legal-first registry ─────────────────────────────────────────────────────


def _descriptor_table() -> list[SourceDescriptor]:
    return [
        SourceDescriptor(
            id="gutenberg",
            name="gutenberg",
            domains=("gutenberg.org", "www.gutenberg.org"),
            url_patterns=(r"gutenberg\.org/(ebooks|files|cache)/",),
            search_url_template=(
                "https://gutendex.com/books?search={query}"),
            licence="Public domain (US)",
            licence_note="Gutenberg texts are public domain in the US; "
                         "check your jurisdiction for non-US works.",
            rights_class="public_domain",
            verified=True,
            notes="Served by GutenbergAdapter (Gutendex JSON + plain-text "
                  "ebooks), not by generic HTML scraping. C4 probe "
                  "2026-11-12: Gutendex API down (HTTP 503 + 30s read "
                  "timeouts; gutenberg.org itself HTTP 200) — search not "
                  "verifiable live today. Re-probe 2026-11-17 (52-websites "
                  "#10): Gutendex still unreachable from this box — DNS "
                  "resolves to CGNAT 198.18.76.133 and reads time out even "
                  "at 30s (box-egress-shaped, NOT proven down); "
                  "gutenberg.org itself serves a genuine 'Temporarily "
                  "Down for Maintenance' 503 page. The C4 'Do NOT add "
                  "gutenberg to BOOK_SEARCH_SOURCES' is SUPERSEDED for "
                  "gutenberg only by the #10 build: the adapter joins "
                  "the search pool with the failure cost engineered away "
                  "(8s search timeout, 15-minute cooldown after a failed "
                  "search, last in pool order), so a down Gutendex costs "
                  "at most one short bounded wait per cooldown window "
                  "instead of 30s on every search. Live proof (a real "
                  "search succeeding) is still owed on a host with real "
                  "egress.",
        ),
        SourceDescriptor(
            id="scribblehub",
            name="scribblehub",
            domains=("scribblehub.com", "www.scribblehub.com"),
            url_patterns=(r"scribblehub\.com/(series|read)/",),
            search_url_template=(
                "https://www.scribblehub.com/?s={query}&post_type=series"),
            search_link_must_contain="/series/",
            chapter_url_template=(
                "https://www.scribblehub.com/read/{id}/chapter-{number}"),
            novel_title_selectors=(("class", "fic_title"),),
            chapter_list_selectors=(("class", "toc"), ("id", "chp_contents")),
            chapter_list_must_contain="read",
            body_selectors=(("class", "chp_raw"), ("id", "chp_raw"),
                            ("class", "chapter-content")),
            rate_limit_seconds=1.0,
            licence="Author-posted (Scribble Hub ToS)",
            licence_note="Stories are posted by their authors on "
                         "Scribble Hub; redistribution follows the "
                         "author's terms.",
            rights_class="author_posted",
            verified=False,
            notes="Unverified markup — DescriptorAdapter self-tunes via "
                  "GenericAdapter scoring; verified stays False until a "
                  "real fetch is confirmed. C4 probe 2026-11-12: plain "
                  "fetch Cloudflare 'Just a moment' 403; a browser-like "
                  "fetch returns a near-empty shell; the Fetcher's "
                  "browser-context fallback is untestable on this box "
                  "(BrowserSession SSL failure even on example.com). Do "
                  "NOT add scribblehub to BOOK_SEARCH_SOURCES until a "
                  "live-browser probe passes the wall and pins the "
                  "search-results markup.",
        ),
        SourceDescriptor(
            id="ao3",
            name="ao3",
            domains=("archiveofourown.org", "www.archiveofourown.org"),
            url_patterns=(r"archiveofourown\.org/works/",),
            search_url_template=(
                "https://archiveofourown.org/works/search?"
                "work_search%5Bquery%5D={query}"),
            search_link_must_contain="/works/",
            novel_title_selectors=(("class", "title"),),
            chapter_list_selectors=(("id", "chapter_index"),),
            chapter_list_must_contain="chapters",
            body_selectors=(("id", "workskin"), ("class", "userstuff"),
                            ("id", "chapters")),
            rate_limit_seconds=3.0,
            bot_wall=True,
            licence="Author-posted (AO3 ToS, CC licences per work)",
            licence_note="AO3 has no official API. Fetch respects AO3's "
                         "rate limits; locked works report blocked.",
            rights_class="author_posted",
            verified=False,
            notes="No API; HTML only, 3s minimum delay, locked works "
                  "are honestly blocked, never bypassed. C4 probe "
                  "2026-11-12: HTTP 418 'Request temporarily denied' "
                  "from plain fetch AND a browser-like fetch — the wall "
                  "is not client-specific. Do NOT add ao3 to "
                  "BOOK_SEARCH_SOURCES until a live-browser probe passes "
                  "it and pins the search-results markup.",
        ),
        SourceDescriptor(
            id="wattpad",
            name="wattpad",
            domains=("wattpad.com", "www.wattpad.com"),
            url_patterns=(r"wattpad\.com/story/",),
            # template recorded for when a key exists; requires_key
            # still gates search — never scraped around the key.
            search_url_template=(
                "https://www.wattpad.com/search/{query}/stories"),
            search_link_must_contain="/story/",
            body_selectors=(("class", "story-content"),),
            rate_limit_seconds=1.0,
            licence="Author-posted (Wattpad ToS)",
            licence_note="Official Wattpad API requires a key; without "
                         "one the source reports unavailable.",
            rights_class="author_posted",
            verified=False,
            requires_key=True,
            api_key_env="WATTPAD_API_KEY",
            notes="API-key source. Without WATTPAD_API_KEY every call "
                  "returns an honest unavailable error. C4 probe "
                  "2026-11-12: no search template and requires_key — "
                  "search raises the honest key error with no key set. "
                  "Do NOT add wattpad to BOOK_SEARCH_SOURCES until "
                  "WATTPAD_API_KEY is provisioned (owner's hand); no "
                  "keyless search path exists to verify. Re-probe "
                  "2026-12-11: /search/<q>/stories answers HTTP 200 "
                  "with /story/ links and story pages expose "
                  "Ongoing/Completed status, but the key gate above "
                  "stands — the template is recorded, not scraped.",
        ),
        SourceDescriptor(
            id="webnovel",
            name="webnovel",
            domains=("webnovel.com", "www.webnovel.com"),
            url_patterns=(r"webnovel\.com/book/",),
            search_url_template=(
                "https://www.webnovel.com/search?keywords={query}"),
            search_link_must_contain="/book/",
            novel_title_selectors=(("class", "book-name"),),
            chapter_list_selectors=(("class", "catalog"),),
            chapter_list_must_contain="chapter",
            body_selectors=(("class", "cha-words"), ("id", "content"),
                            ("class", "chapter-content")),
            rate_limit_seconds=1.0,
            licence="Licensed official (Webnovel / Qidian)",
            licence_note="Official Webnovel catalogue. Paywalled "
                         "chapters report blocked, never bypassed.",
            rights_class="licensed_official",
            verified=False,
            notes="Unverified markup; paywalled chapters are blocked, "
                  "never bypassed. C4 probe 2026-11-12: plain fetch gets "
                  "an empty reply, but a browser-like fetch passes the "
                  "wall — the search page is live and server-rendered "
                  "with real book results. The adapter's link-extraction "
                  "shape against the real markup is still unverified "
                  "(the browser fetch exposes rendered text, not raw "
                  "hrefs), and with no search_link_must_contain set the "
                  "adapter would return nav links as stories. Do NOT add "
                  "webnovel to BOOK_SEARCH_SOURCES until a live-browser "
                  "probe pins the search-page link shapes (and sets "
                  "search_link_must_contain='/book/' if verified). "
                  "search_link_must_contain='/book/' is now set for "
                  "the explicitly-requested expanded pool only "
                  "(search_all include_unverified / NM_NOVEL_SOURCES"
                  "=all); the default pool verdict above stands.",
        ),
        SourceDescriptor(
            id="novelbin",
            name="novelbin",
            domains=("novelbin.com", "www.novelbin.com"),
            url_patterns=(r"novelbin\.com/b/",),
            search_url_template=(
                "https://novelbin.com/search?keyword={query}"),
            search_link_must_contain="/b/",
            novel_title_selectors=(("class", "title"),),
            chapter_list_selectors=(("id", "list-chapter"),
                                    ("class", "list-chapter")),
            chapter_list_must_contain="chapter",
            body_selectors=(("id", "chr-content"), ("class", "chr-c"),
                            ("class", "chapter-content")),
            chapter_url_template=(
                "https://novelbin.com/b/{slug}/chapter-{number}"),
            novel_url_template="https://novelbin.com/b/{slug}",
            licence="Aggregator — rights vary per work; check the source work",
            rights_class="aggregator",
            verified=False,
            notes="Unverified markup — DescriptorAdapter self-tunes "
                  "via GenericAdapter scoring. Probe 2026-12-11 "
                  "(plain HTTP, 'Cultivation Online'): search and "
                  "/b/cultivation-online both HTTP 503 from this "
                  "box. Expanded-pool only until a live search + "
                  "chapter fetch succeeds.",
        ),
        SourceDescriptor(
            id="wuxiaworld",
            name="wuxiaworld",
            domains=("wuxiaworld.com", "www.wuxiaworld.com"),
            url_patterns=(r"wuxiaworld\.com/novel/",),
            # the site's own JSON search API (the HTML /search
            # route 404s; /novels?search= ignores the query)
            search_url_template=(
                "https://www.wuxiaworld.com/api/novels/search"
                "?query={query}"),
            search_link_must_contain="/novel/",
            chapter_list_must_contain="chapter",
            body_selectors=(("class", "chapter-content"),
                            ("id", "chapter-content")),
            novel_url_template="https://www.wuxiaworld.com/novel/{slug}",
            licence="Licensed official (Wuxiaworld)",
            licence_note="Licensed translations; paywalled chapters "
                         "report blocked, never bypassed.",
            rights_class="licensed_official",
            verified=True,
            notes="Verified live 2026-12-11 (plain HTTP): JSON "
                  "search API answered ('Cultivation Online' -> "
                  "items:[] — not catalogued there; 'Martial World' "
                  "-> hit with tags incl. 'Completed' and "
                  "chapterCount), novel page HTTP 200 exposing "
                  "Completed status, chapter "
                  "/novel/martial-world/mw-chapter-1 HTTP 200 with "
                  "prose. Chapter URLs carry per-novel prefixes "
                  "(mw-chapter-N), so no chapter_url_template — "
                  "the chapter list is the route. NOT in the "
                  "default BOOK_SEARCH_SOURCES pool yet (the "
                  "gutenberg precedent: verified != pool member); "
                  "searched via the expanded pool / by name.",
        ),
        SourceDescriptor(
            id="lightnovelworld",
            name="lightnovelworld",
            domains=("lightnovelworld.org", "www.lightnovelworld.org",
                     "lightnovelworld.com", "www.lightnovelworld.com"),
            url_patterns=(r"lightnovelworld\.(org|com)/novel/",),
            search_url_template=(
                "https://lightnovelworld.org/search?query={query}"),
            search_link_must_contain="/novel/",
            novel_title_selectors=(("class", "novel-title"),),
            chapter_list_selectors=(("id", "chapter-list"),
                                    ("class", "chapter-list")),
            chapter_list_must_contain="chapter",
            body_selectors=(("id", "chapter-container"),
                            ("class", "chapter-content"),
                            ("class", "txt")),
            chapter_url_template=(
                "https://lightnovelworld.org/novel/{slug}"
                "/chapter-{number}"),
            novel_url_template=(
                "https://lightnovelworld.org/novel/{slug}"),
            licence="Aggregator — rights vary per work; check the source work",
            rights_class="aggregator",
            verified=False,
            notes="Unverified markup — DescriptorAdapter self-tunes "
                  "via GenericAdapter scoring. Probe 2026-12-11 "
                  "(plain HTTP, 'Cultivation Online'): .org "
                  "search/novel dropped the connection, .com "
                  "search HTTP 403. Expanded-pool only until a "
                  "live search + chapter fetch succeeds.",
        ),
        SourceDescriptor(
            id="novelfire",
            name="novelfire",
            domains=("novelfire.net", "www.novelfire.net"),
            url_patterns=(r"novelfire\.net/book/",),
            search_url_template=(
                "https://novelfire.net/search?keyword={query}"),
            search_link_must_contain="/book/",
            novel_title_selectors=(("class", "novel-title"),),
            chapter_list_selectors=(("id", "chapter-list"),
                                    ("class", "chapter-list")),
            chapter_list_must_contain="chapter",
            body_selectors=(("id", "content"),
                            ("class", "chapter-content")),
            chapter_url_template=(
                "https://novelfire.net/book/{slug}/chapter-{number}"),
            novel_url_template="https://novelfire.net/book/{slug}",
            licence="Aggregator — rights vary per work; check the source work",
            rights_class="aggregator",
            verified=False,
            notes="Unverified markup — DescriptorAdapter self-tunes "
                  "via GenericAdapter scoring. Probe 2026-12-11 "
                  "(plain HTTP, 'Cultivation Online'): search and "
                  "/book/cultivation-online both HTTP 403 from "
                  "this box. Expanded-pool only until a live "
                  "search + chapter fetch succeeds.",
        ),
    ]


DESCRIPTORS: list[SourceDescriptor] = _descriptor_table()

#: Aggregators that already have dedicated adapters in sources.py —
#: labelled here so every result can carry a rights class.
KNOWN_AGGREGATORS: tuple[dict[str, str], ...] = (
    {"id": "freewebnovel", "rights_class": "aggregator",
     "licence": "Aggregator — rights vary per work; check the source work"},
    {"id": "novelfull", "rights_class": "aggregator",
     "licence": "Aggregator — rights vary per work; check the source work"},
    {"id": "royalroad", "rights_class": "author_posted",
     "licence": "Author-posted (Royal Road ToS)"},
    {"id": "pandanovel", "rights_class": "aggregator",
     "licence": "Aggregator (unverified) — rights vary per work"},
)

#: Legal-first sources, in priority order. Royal Road is served by its
#: dedicated adapter; the rest by descriptors / GutenbergAdapter.
LEGAL_SOURCES: tuple[str, ...] = (
    "gutenberg", "royalroad", "scribblehub", "ao3", "wattpad", "webnovel",
)


# ── owner-descriptor persistence (AA-63) ─────────────────────────────────────
#
# register_descriptor used to mutate this module's in-memory table
# only: an owner-added descriptor vanished on restart.  Owner
# descriptors now persist as full descriptor rows in the SAME KV
# store the book source registry binds (alongside the registry
# state), and load back on first use.  Db-less callers (no context,
# no store) keep the in-memory behaviour exactly.

#: KV key the owner descriptor rows live under.
_OWNER_KV_KEY = "books.owner_descriptors.v1"

#: Ids added through register_descriptor in this process (the
#: built-in table's rows are code, never persisted).
_OWNER_IDS: set[str] = set()

#: id(store) values whose owner rows have already been loaded —
#: loading is a first-use act per store, not a per-call one.
_LOADED_STORES: set[int] = set()

_TUPLE_FIELDS = ("domains", "url_patterns", "novel_title_selectors",
                 "chapter_list_selectors", "body_selectors")


def _descriptor_to_row(d: SourceDescriptor) -> dict[str, Any]:
    import dataclasses
    row = dataclasses.asdict(d)
    for name in _TUPLE_FIELDS:
        row[name] = [list(x) if isinstance(x, tuple) else x
                     for x in row.get(name) or ()]
    return row


def _descriptor_from_row(row: dict[str, Any]) -> SourceDescriptor:
    data = dict(row)
    for name in _TUPLE_FIELDS:
        value = data.get(name) or ()
        if name == "domains" or name == "url_patterns":
            data[name] = tuple(str(x) for x in value)
        else:
            data[name] = tuple(tuple(x) for x in value)
    known = {f for f in SourceDescriptor.__dataclass_fields__}
    return SourceDescriptor(
        **{k: v for k, v in data.items() if k in known})


def _owner_store(context: Any = None, store: Any = None) -> Any:
    """Resolve the KV store owner descriptors persist in: an
    explicit store wins; a store-shaped context (get/set) is used
    directly; a context carrying a database binds a KVStore over
    it — the same store the book registry binds.  None when no
    store is in reach.  Never raises."""
    try:
        if store is not None:
            return store
        if context is None:
            return None
        if hasattr(context, "get") and hasattr(context, "set"):
            return context
        db = getattr(context, "db", None)
        if db is None:
            return None
        from ..storage.kv import KVStore
        return KVStore(db)
    except Exception:  # noqa: BLE001
        return None


def persist_owner_descriptors(context: Any = None,
                              store: Any = None) -> int:
    """Write every owner-registered descriptor to the KV store.
    Returns how many rows were written (0 when no store is in
    reach).  Never raises."""
    try:
        kv = _owner_store(context, store)
        if kv is None:
            return 0
        rows = [_descriptor_to_row(d) for d in DESCRIPTORS
                if d.id in _OWNER_IDS]
        kv.set(_OWNER_KV_KEY, rows)
        return len(rows)
    except Exception as exc:  # noqa: BLE001
        _log.debug("owner descriptor persist failed: %s", exc)
        return 0


def load_owner_descriptors(context: Any = None,
                           store: Any = None) -> int:
    """Restore persisted owner descriptors into the table
    (replace-by-id, the register semantics), once per store.
    Returns how many rows were restored.  Never raises."""
    global DESCRIPTORS
    try:
        kv = _owner_store(context, store)
        if kv is None or id(kv) in _LOADED_STORES:
            return 0
        _LOADED_STORES.add(id(kv))
        rows = kv.get(_OWNER_KV_KEY) or []
        restored = 0
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            d = _descriptor_from_row(row)
            DESCRIPTORS = [x for x in DESCRIPTORS if x.id != d.id]
            DESCRIPTORS.append(d)
            _OWNER_IDS.add(d.id)
            restored += 1
        if restored:
            _log.info("restored %d owner story-source descriptor(s)",
                      restored)
        return restored
    except Exception as exc:  # noqa: BLE001
        _log.debug("owner descriptor load failed: %s", exc)
        return 0


def _ensure_owner_loaded(context: Any = None, store: Any = None) -> None:
    if context is not None or store is not None:
        load_owner_descriptors(context, store)


def register_descriptor(descriptor: SourceDescriptor,
                        context: Any = None) -> SourceDescriptor:
    """Add an owner-supplied descriptor (any site). The descriptor is
    data: the system records its licence label and never claims rights.
    Re-registering an id replaces it.

    AA-63: the descriptor is also PERSISTED (when a context/store
    is in reach) so it survives restarts — see
    :func:`load_owner_descriptors`."""
    global DESCRIPTORS
    DESCRIPTORS = [d for d in DESCRIPTORS if d.id != descriptor.id]
    DESCRIPTORS.append(descriptor)
    _OWNER_IDS.add(descriptor.id)
    _log.info("registered story-source descriptor %s (%s)",
              descriptor.id, descriptor.rights_class)
    if context is not None:
        persist_owner_descriptors(context)
    return descriptor


def descriptor_by_id(source_id: str,
                     context: Any = None) -> SourceDescriptor | None:
    _ensure_owner_loaded(context)
    for d in DESCRIPTORS:
        if d.id == (source_id or "").lower():
            return d
    return None


def descriptor_for_url(url: str,
                       context: Any = None) -> SourceDescriptor | None:
    _ensure_owner_loaded(context)
    for d in DESCRIPTORS:
        if d.matches(url or ""):
            return d
    return None


def list_sources(context: Any = None) -> list[dict[str, Any]]:
    """Every known source with its rights label — legal first."""
    _ensure_owner_loaded(context)
    out: list[dict[str, Any]] = []
    for d in DESCRIPTORS:
        out.append({
            "id": d.id, "name": d.name, "domains": list(d.domains),
            "rights_class": d.rights_class, "licence": d.licence,
            "verified": d.verified, "requires_key": d.requires_key,
            "bot_wall": d.bot_wall,
            "rate_limit_seconds": d.rate_limit_seconds,
        })
    for agg in KNOWN_AGGREGATORS:
        out.append({
            "id": agg["id"], "name": agg["id"],
            "domains": [], "rights_class": agg["rights_class"],
            "licence": agg["licence"],
            "verified": agg["id"] in (
                "freewebnovel", "novelfull", "royalroad"),
            "requires_key": False, "bot_wall": False,
            "rate_limit_seconds": 1.0,
        })
    return out


# ── descriptor-driven adapter ────────────────────────────────────────────────


class DescriptorAdapter(GenericAdapter):
    """A :class:`SourceAdapter` driven entirely by a descriptor.

    Body extraction reuses :class:`GenericAdapter`'s scored candidates
    (descriptor selectors first, then the generic list); chapter lists
    prefer the descriptor's list selectors, falling back to the generic
    chapter-link scan. ``verified`` comes from the descriptor.
    """

    def __init__(self, descriptor: SourceDescriptor,
                 fetcher: Fetcher | None = None) -> None:
        super().__init__(name=descriptor.id,
                         domains=descriptor.domains,
                         fetcher=fetcher)
        self.descriptor = descriptor
        self.verified = descriptor.verified
        self._candidates = tuple(descriptor.body_selectors) or self._CANDIDATES

    # -- helpers -------------------------------------------------------------
    def _pick(self, node: Any, kind: str, value: str) -> Any | None:
        from .sources import _by_id, _first_by_class
        if kind == "id":
            return _by_id(node, value)
        if kind == "class":
            return _first_by_class(node, value)
        found = node.find_all(value)
        return found[0] if found else None

    def _extract_body(self, dom: Any, host: str) -> tuple[list[str], str]:
        # descriptor selectors first, scored like the generic candidates
        best: tuple[int, list[str], tuple[str, str] | None] = (0, [], None)
        for cand in self._candidates:
            node = self._pick(dom, cand[0], cand[1])
            if node is None:
                continue
            words, paras = self._score(node)
            if words > best[0]:
                best = (words, paras, cand)
        if best[2] is not None and best[0] >= 120:
            return best[1], f"{best[2][0]}={best[2][1]}"
        return super()._extract_body(dom, host)

    # -- SourceAdapter surface -------------------------------------------------
    def search_url(self, query: str, *, page: int = 1) -> str:
        """The descriptor's search URL for *query* ("" if unmapped).

        Query-string templates get ``quote_plus``; path templates
        (wattpad's ``/search/{query}/stories``) get ``quote`` so a
        space stays ``%20``, never a literal ``+`` in the path."""
        template = self.descriptor.search_url_template
        if not template:
            return ""
        head = template.split("{query}", 1)[0]
        encode = (urllib.parse.quote_plus if "?" in head
                  else lambda q: urllib.parse.quote(q, safe=""))
        return template.format(query=encode(query), page=page)

    def _json_search_hits(self, raw: str,
                          limit: int) -> list[SearchHit] | None:
        """Hits from a JSON search API body (wuxiaworld's
        ``/api/novels/search`` shape: ``{"items": [{name, slug,
        tags, chapterCount, ...}]}``), or None when *raw* is not
        that shape — the caller then reads it as HTML."""
        text = (raw or "").strip()
        if not text.startswith("{"):
            return None
        try:
            data = json.loads(text)
        except Exception:  # noqa: BLE001 - not JSON, HTML path
            return None
        items = None
        if isinstance(data, dict):
            for key in ("items", "results", "books", "novels"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
        if items is None:
            return None
        d = self.descriptor
        out: list[SearchHit] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("name") or item.get("title") or "")
            url = str(item.get("url") or item.get("link")
                      or item.get("href") or "")
            slug = str(item.get("slug") or "")
            if not url and slug and d.novel_url_template:
                url = d.novel_url_template.format(slug=slug)
            if not title or not url:
                continue
            status = normalize_status(item.get("status"))
            if not status:
                tags = item.get("tags") or []
                status = normalize_status(
                    " ".join(str(t) for t in tags)
                    if isinstance(tags, list) else str(tags))
            latest = item.get("chapterCount") or item.get(
                "latest_chapter") or item.get("chapters") or 0
            synopsis = re.sub(r"<[^>]+>", " ",
                              str(item.get("synopsis") or ""))
            out.append(SearchHit(
                title=title, url=url, source=self.name,
                author=str(item.get("author") or ""),
                snippet=limits.persist_truncate(
                    re.sub(r"\s+", " ", synopsis).strip())[0],
                status=status,
                latest_chapter=int(latest) if isinstance(
                    latest, (int, float)) else 0))
            if limit and len(out) >= limit:
                break
        return out

    def search(self, query: str, *, limit: int = 10) -> list[SearchHit]:
        d = self.descriptor
        if d.requires_key:
            raise SourceError(
                f"{d.id}: official API needs {d.api_key_env} — set it, "
                "or paste the story URL directly")
        if not d.search_url_template:
            raise SourceError(
                f"{d.id}: search is not mapped — paste the novel URL directly")
        url = self.search_url(query)
        _final, dom, raw = self.fetcher.get(url)
        json_hits = self._json_search_hits(raw, limit)
        if json_hits is not None:
            return json_hits
        out: list[SearchHit] = []
        seen: set[str] = set()
        for href, text in _links(dom, url):
            title = text.strip().splitlines()[0].strip() \
                if text.strip() else ""
            if href in seen or not title:
                continue
            if d.search_link_must_contain and \
                    d.search_link_must_contain not in href:
                continue
            # the search page linking itself / nav search routes
            if "/search" in urllib.parse.urlparse(href).path:
                continue
            seen.add(href)
            status, latest = _hit_extras(dom, url, href)
            out.append(SearchHit(title=title, url=href,
                                 source=self.name, status=status,
                                 latest_chapter=latest))
            if limit and len(out) >= limit:
                break
        return out

    def chapter_url(self, novel_url: str, number: int) -> str:
        """Deterministic chapter URL from the descriptor template
        (``{slug}`` = last novel-URL path segment, ``{id}`` = first
        numeric segment); "" when the archive's chapter URLs are
        not predictable (wuxiaworld prefixes, ao3 chapter ids)."""
        template = self.descriptor.chapter_url_template
        if not template or number < 1:
            return ""
        segments = [seg for seg in
                    urllib.parse.urlparse(novel_url).path.split("/")
                    if seg]
        if not segments:
            return ""
        slug = re.sub(r"\.html?$", "", segments[-1])
        id_ = next((seg for seg in segments if seg.isdigit()), "")
        try:
            return template.format(slug=slug, id=id_, number=number)
        except (KeyError, IndexError):
            return ""

    def novel(self, url: str) -> StoryMeta:
        _final, dom, _ = self.fetcher.get(url)
        title = _meta(dom, "og:title")
        if not title:
            for kind, value in self.descriptor.novel_title_selectors:
                node = self._pick(dom, kind, value)
                if node is not None and node.inner_text().strip():
                    title = node.inner_text().strip()
                    break
        if not title:
            for h in dom.find_all("h1"):
                if h.inner_text().strip():
                    title = h.inner_text().strip()
                    break
        return StoryMeta(
            title=title or "Unknown", url=normalize_url(url),
            source=self.name, author=_meta(dom, "author"),
            synopsis=_meta(dom, "og:description"),
            status=_status_from_dom(dom),
            cover_url=_meta(dom, "og:image"),
            licence=self.descriptor.licence)

    def chapter_list(self, novel_url: str, *,
                     limit: int = 0) -> list[tuple[int, str, str]]:
        _final, dom, _ = self.fetcher.get(novel_url)
        out: list[tuple[int, str, str]] = []
        seen: set[str] = set()
        # descriptor list selectors first
        for kind, value in self.descriptor.chapter_list_selectors:
            node = self._pick(dom, kind, value)
            if node is None:
                continue
            for href, text in _links(node, novel_url):
                if href in seen:
                    continue
                if self.descriptor.chapter_list_must_contain not in \
                        href.lower() + text.lower():
                    continue
                seen.add(href)
                out.append((_chapter_number_from_text(text) or
                            _chapter_number_from_text(href), text, href))
            if out:
                break
        if not out:
            # fall back to the generic chapter-link scan
            return super().chapter_list(novel_url, limit=limit)
        out.sort(key=lambda t: (t[0] or 10 ** 9))
        return out[:limit] if limit else out

    def fetch_chapter(self, url: str) -> Chapter:
        if self.descriptor.requires_key:
            raise SourceError(
                f"{self.descriptor.id}: official API needs "
                f"{self.descriptor.api_key_env}")
        return super().fetch_chapter(url)


# ── Project Gutenberg (Gutendex JSON + plain text) ───────────────────────────


class GutenbergAdapter(SourceAdapter):
    """Project Gutenberg via the Gutendex catalogue API + plain-text
    ebooks. Public domain. Chapters = the book's own chapter splits
    (``library.split_chapters``); a book with no detectable chapters
    is one chapter.

    Failure discipline (52-websites #10, superseding the C4
    not-wired verdict for gutenberg only): Gutendex is a
    community-run API with no SLA and this box's egress to it is
    unreliable (CGNAT blackhole + Gutenberg maintenance windows),
    so a catalogue *search* — the speculative path — pays at most
    one short bounded wait: an 8s timeout, then a 15-minute
    cooldown during which search fails fast with an honest
    message instead of burning another timeout. Direct-URL paths
    (``novel`` / ``fetch_chapter`` — the owner pasted the URL or
    followed a found hit) are never cooldown-gated."""

    name = "gutenberg"
    domains = ("gutenberg.org", "www.gutenberg.org")
    verified = True
    _API = "https://gutendex.com/books"
    #: catalogue search is the speculative path: fail fast.
    _SEARCH_TIMEOUT_S = 8.0
    #: after a failed search, skip the API for this long.
    _SEARCH_COOLDOWN_S = 900.0

    #: Gutendex format keys → the label shown on the catalogue
    #: record, in display order (canonical first).
    _FORMAT_LABELS: tuple[tuple[str, str], ...] = (
        ("text/plain", "Plain text"),
        ("text/html", "HTML"),
        ("application/epub+zip", "EPUB"),
        ("application/x-mobipocket-ebook", "Kindle"),
        ("application/pdf", "PDF"),
    )

    def __init__(self, fetcher: Fetcher | None = None) -> None:
        super().__init__(fetcher)
        #: monotonic deadline of the current search cooldown (0 = none)
        self._search_down_until: float = 0.0

    def _api(self, url: str, *, timeout: float = 30.0) -> dict[str, Any]:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Devon-BookForge/1.0 (public-domain reader)",
            "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    @classmethod
    def _format_labels(cls, formats: dict[str, Any]) -> list[str]:
        """Friendly format labels for a Gutendex ``formats`` map.

        Matches on key prefix so ``text/plain; charset=utf-8`` and
        ``text/plain; charset=us-ascii`` both read 'Plain text';
        labels come out once each, in canonical display order."""
        out: list[str] = []
        keys = list((formats or {}).keys())
        for prefix, label in cls._FORMAT_LABELS:
            if any(k.startswith(prefix) for k in keys):
                out.append(label)
        return out

    def _search_cooled_down(self) -> str:
        """Non-empty reason when search is inside its cooldown."""
        remaining = self._search_down_until - time.monotonic()
        if remaining <= 0:
            return ""
        return (
            "gutenberg: Gutendex unreachable — search cooling down "
            f"for {int(remaining // 60)}m {int(remaining % 60)}s more "
            "(a failed search pauses it for 15 minutes); paste the "
            "gutenberg.org/ebooks/<id> URL directly to fetch anyway")

    def _book(self, book_id: int) -> dict[str, Any]:
        return self._api(f"{self._API}/{book_id}")

    @staticmethod
    def _book_id(url: str) -> int | None:
        m = re.search(r"/(?:ebooks|files|cache)/(\d+)", url or "")
        return int(m.group(1)) if m else None

    @staticmethod
    def _txt_url(book: dict[str, Any]) -> str:
        formats = book.get("formats") or {}
        for key in ("text/plain; charset=utf-8", "text/plain"):
            if formats.get(key):
                return formats[key]
        for key, val in formats.items():
            if key.startswith("text/plain"):
                return val
        raise SourceError("gutenberg: no plain-text format for this book")

    def _download_text(self, book_id: int) -> str:
        book = self._book(book_id)
        txt_url = self._txt_url(book)
        req = urllib.request.Request(txt_url, headers={
            "User-Agent": "Devon-BookForge/1.0 (public-domain reader)"})
        # Whole-book text: bounded only by a set
        # NM_BOOKS_CHAPTER_FETCH_BYTES, named in the log when it cuts.
        fetch_cap = limits.chapter_fetch_bytes()
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read(fetch_cap + 1) if fetch_cap else resp.read()
        if fetch_cap and len(data) > fetch_cap:
            _log.warning(
                "gutenberg text %s truncated at the %d-byte cap "
                "(NM_BOOKS_CHAPTER_FETCH_BYTES)", txt_url, fetch_cap)
            data = data[:fetch_cap]
        raw = data.decode("utf-8", "replace")
        # strip Gutenberg header/footer
        start = raw.find("*** START OF")
        if start != -1:
            raw = raw[raw.find("\n", start) + 1:]
        end = raw.find("*** END OF")
        if end != -1:
            raw = raw[:end]
        return raw

    def search(self, query: str, *, limit: int = 10) -> list[SearchHit]:
        """Gutendex search with a real pagination walk.

        ``limit<=0`` is unlimited: pages are walked until the API
        says there is no next page (bounded by its own total), never
        a baked-in 25. Page size is NM_BOOKS_GUTENDEX_PAGE_SIZE when
        set, else sized to the ask (the API's own default page when
        unlimited)."""
        cooled = self._search_cooled_down()
        if cooled:
            raise SourceError(cooled)
        page_size = limits.gutendex_page_size()
        if not page_size:
            page_size = limit if limit and limit > 0 else 32
        out: list[SearchHit] = []
        page = 1
        while True:
            try:
                data = self._api(
                    f"{self._API}?search={urllib.parse.quote_plus(query)}"
                    f"&page_size={page_size}&page={page}",
                    timeout=self._SEARCH_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001 - network, honest
                if not out:
                    self._search_down_until = (
                        time.monotonic() + self._SEARCH_COOLDOWN_S)
                    raise SourceError(
                        f"gutenberg search failed: {exc}") from exc
                _log.warning("gutenberg search page %d failed (%s) — "
                             "returning the %d hits already gathered",
                             page, exc, len(out))
                break
            self._search_down_until = 0.0
            results = data.get("results", []) or []
            for book in results:
                authors = ", ".join(
                    a.get("name", "") for a in book.get("authors", []))
                count = book.get("download_count")
                out.append(SearchHit(
                    title=book.get("title", "Unknown"),
                    url=f"https://www.gutenberg.org/ebooks/{book.get('id')}",
                    source=self.name, author=authors,
                    snippet=(f"{count} downloads"
                             if isinstance(count, int) else ""),
                    status="completed"))
                if limit and len(out) >= limit:
                    return out
            total = data.get("count")
            if not results or not data.get("next"):
                break
            if isinstance(total, int) and len(out) >= total:
                break
            page += 1
        return out

    def novel(self, url: str) -> StoryMeta:
        book_id = self._book_id(url)
        if book_id is None:
            raise SourceError(
                f"gutenberg: cannot parse a book id from {url!r} "
                "(expected gutenberg.org/ebooks/<id>)")
        try:
            book = self._book(book_id)
        except Exception as exc:  # noqa: BLE001
            raise SourceError(f"gutenberg: book {book_id} not found: {exc}") from exc
        authors = ", ".join(a.get("name", "") for a in book.get("authors", []))
        subjects = book.get("subjects") or []
        return StoryMeta(
            title=book.get("title", "Unknown"),
            url=f"https://www.gutenberg.org/ebooks/{book_id}",
            source=self.name, author=authors,
            synopsis="; ".join(subjects),
            status="completed",
            licence="Public domain (US)",
            formats=self._format_labels(book.get("formats") or {}))

    def chapter_list(self, novel_url: str, *,
                     limit: int = 0) -> list[tuple[int, str, str]]:
        book_id = self._book_id(novel_url)
        if book_id is None:
            raise SourceError(f"gutenberg: cannot parse a book id from {novel_url!r}")
        from .library import split_chapters
        text = self._download_text(book_id)
        chapters, _ = split_chapters(text)
        out = [(i + 1, title, f"{novel_url}#chapter-{i + 1}")
               for i, (title, _body) in enumerate(chapters)]
        return out[:limit] if limit else out

    def chapter_url(self, novel_url: str, number: int) -> str:
        return f"{normalize_url(novel_url)}#chapter-{number}"

    def fetch_chapter(self, url: str) -> Chapter:
        # chapter URLs are novel_url#chapter-N; the fragment carries N
        base, _, frag = url.partition("#")
        number = 1
        m = re.search(r"chapter-(\d+)", frag)
        if m:
            number = int(m.group(1))
        else:
            number = _chapter_number_from_text(url) or 1
        book_id = self._book_id(base)
        if book_id is None:
            raise SourceError(f"gutenberg: cannot parse a book id from {url!r}")
        from .library import split_chapters
        text = self._download_text(book_id)
        chapters, _ = split_chapters(text)
        if not chapters:
            raise SourceError("gutenberg: no chapters detected in this text")
        idx = min(max(1, number), len(chapters)) - 1
        title, body = chapters[idx]
        paras = [p for p in _clean_paragraphs(body.split("\n\n")) if p.strip()]
        return Chapter(number=idx + 1, title=title or f"Chapter {idx + 1}",
                       url=url, paragraphs=paras, source=self.name)


def descriptor_adapters(context: Any = None,
                        store: Any = None) -> list[SourceAdapter]:
    """One adapter per descriptor (Gutenberg gets its API adapter).

    AA-63: persisted owner descriptors are restored first when a
    context/store is in reach, so an owner-added source serves
    after a restart exactly as it did when it was added."""
    _ensure_owner_loaded(context, store)
    out: list[SourceAdapter] = [GutenbergAdapter()]
    for d in DESCRIPTORS:
        if d.id == "gutenberg":
            continue
        out.append(DescriptorAdapter(d))
    return out
