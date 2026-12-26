"""Paper-record intelligence — the Semantic Scholar full record (52-websites #37).

The Elicit organ retrieves papers and the Connected Papers organ walks
the citation neighbourhood, but neither exposes the full record of a
paper itself. This organ is that record, as an extension of the
research family (verdict: extend, not a new organ): authors, venue,
year, citation counts, the influential citations named, a one-line
TLDR, fields of study, and the open-access PDF when one exists — plus
topic feeds that surface new papers.

Sources: the Semantic Scholar Academic Graph API, keyless
(100 requests / 5 minutes unauthenticated). The record's TLDR is
Semantic Scholar's own model TLDR when the API carries one; when it
does not, one is generated locally from the abstract with the
documents summarizer and stored — generated once, reused, never
recomputed per read. Citation intent comes from Semantic Scholar's
own classification when present; when a citing paper carries no
intents, a local cue-word classifier reads the citation contexts.

Never raises on the fetch paths: a dead source, an unknown paper, or
a record with no TLDR and no PDF is reported honestly — no paper,
author, citation or TLDR is ever invented.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..scheduler.ensure import ensure_job

__all__ = [
    "CitationEdge",
    "PaperRecord",
    "PaperRecordStore",
    "check_feeds",
    "classify_citation_intent",
    "ensure_paper_feed_job",
    "ensure_tldr",
    "fetch_influential_citations",
    "fetch_paper_record",
    "format_record_reply",
    "local_tldr",
    "open_record_store",
    "run_paper_feed_tick_once",
    "search_records",
]

_log = logging.getLogger(__name__)

S2_BASE = "https://api.semanticscholar.org/graph/v1"
UA = "Mozilla/5.0 (compatible; NoMoralsPaperRecords/1.0; +personal research)"
TIMEOUT = 20

#: Fields for a full paper record. ``tldr`` is the model's own
#: one-sentence summary; ``openAccessPdf`` the PDF handoff.
RECORD_FIELDS = (
    "title,abstract,venue,year,authors,citationCount,referenceCount,"
    "influentialCitationCount,externalIds,url,openAccessPdf,"
    "fieldsOfStudy,tldr"
)
CITATION_FIELDS = (
    "citingPaper.title,citingPaper.authors,citingPaper.year,"
    "citingPaper.citationCount,contexts,intents,isInfluential"
)
SEARCH_FIELDS = "paperId,title,year,authors"

RECORD_FILENAME = "paper_records.json"

PAPER_FEED_JOB = "paper feed tick"
PAPER_FEED_TOOL = "__paper_feed_tick__"
#: Daily 08:00 local — 02:00 is the backup drill's, 03:00 the AV
#: sweep's, 04:00 the airport refresh's, 05:00 the breach watch's.
PAPER_FEED_SPEC = "cron 0 8 * * *"

_DOI_RE = re.compile(r"10\.\d{4,9}/\S+")

#: Cue words for the local citation-intent classifier, used only
#: when Semantic Scholar carries no intents for a citing paper.
_INTENT_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("methodology", ("method", "methods", "methodology", "using the",
                     "we employ", "we use", "we applied", "protocol",
                     "procedure")),
    ("result", ("results confirm", "results show", "found that",
                "showed that", "demonstrated that", "consistent with",
                "in agreement with")),
    ("background", ("introduced", "proposed", "first described",
                    "pioneered", "established", "reviewed")),
)


def _clean_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _clean_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _clean_str_list(value: Any) -> list[str]:
    """A string is one item, never char-split; garbage drops."""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [v.strip() for v in value
                if isinstance(v, str) and v.strip()]
    return []


def _author_names(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if not isinstance(value, (list, tuple)):
        return []
    names = []
    for author in value:
        if isinstance(author, dict):
            name = _clean_str(author.get("name"))
        else:
            name = _clean_str(author)
        if name:
            names.append(name)
    return names


def _default_home(home: str | Path | None) -> Path:
    if home:
        if not isinstance(home, (str, Path)):
            raise ValueError(
                f"home must be a string, got {type(home).__name__}")
        return Path(home).expanduser()
    from ..core.paths import nm_home
    return nm_home()


def _default_fetch_json(url: str, timeout: int = TIMEOUT) -> Any | None:
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, ValueError,
            OSError, TypeError, AttributeError):
        return None


def _norm_doi(value: Any) -> str:
    value = _clean_str(value)
    value = re.sub(r"^https?://(dx\.)?doi\.org/", "", value, flags=re.I)
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    return value


def _looks_like_doi(query: Any) -> bool:
    return bool(_DOI_RE.search(_clean_str(query)))


# ── records ────────────────────────────────────────────────────────────────


@dataclass
class CitationEdge:
    """One citing paper, with the intelligence Semantic Scholar carries.

    ``intents`` is Semantic Scholar's own classification
    (background / methodology / result) when present; when the API
    carries none, the local cue-word classifier fills it from the
    citation contexts.
    """

    citing_title: str
    citing_authors: list[str] = field(default_factory=list)
    citing_year: int | None = None
    citing_citations: int | None = None
    influential: bool = False
    intents: list[str] = field(default_factory=list)
    contexts: list[str] = field(default_factory=list)

    @classmethod
    def from_s2(cls, data: Any) -> CitationEdge:
        data = data if isinstance(data, dict) else {}
        paper = data.get("citingPaper")
        paper = paper if isinstance(paper, dict) else {}
        intents = _clean_str_list(data.get("intents"))
        contexts = _clean_str_list(data.get("contexts"))
        if not intents and contexts:
            intent = classify_citation_intent(contexts)
            if intent != "other":
                intents = [intent]
        return cls(
            citing_title=_clean_str(paper.get("title")),
            citing_authors=_author_names(paper.get("authors")),
            citing_year=_clean_int(paper.get("year")),
            citing_citations=_clean_int(paper.get("citationCount")),
            influential=data.get("isInfluential") is True,
            intents=intents,
            contexts=contexts,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "citing_title": _clean_str(self.citing_title),
            "citing_authors": _clean_str_list(self.citing_authors),
            "citing_year": _clean_int(self.citing_year),
            "citing_citations": _clean_int(self.citing_citations),
            "influential": self.influential is True,
            "intents": _clean_str_list(self.intents),
            "contexts": _clean_str_list(self.contexts),
        }

    @classmethod
    def from_dict(cls, data: Any) -> CitationEdge:
        data = data if isinstance(data, dict) else {}
        return cls(
            citing_title=_clean_str(data.get("citing_title")),
            citing_authors=_clean_str_list(
                data.get("citing_authors")),
            citing_year=_clean_int(data.get("citing_year")),
            citing_citations=_clean_int(
                data.get("citing_citations")),
            influential=data.get("influential") is True,
            intents=_clean_str_list(data.get("intents")),
            contexts=_clean_str_list(data.get("contexts")),
        )


@dataclass
class PaperRecord:
    """The full record of one paper, as Semantic Scholar carries it."""

    paper_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    venue: str = ""
    year: int | None = None
    doi: str = ""
    arxiv_id: str = ""
    url: str = ""
    abstract: str = ""
    citation_count: int | None = None
    reference_count: int | None = None
    influential_citation_count: int | None = None
    fields_of_study: list[str] = field(default_factory=list)
    tldr: str = ""
    tldr_model: str = ""
    #: "semantic-scholar" (the API's own TLDR), "local" (generated
    #: from the abstract and stored), or "none" (nothing to say).
    tldr_source: str = "none"
    open_access_pdf: str | None = None
    external_ids: dict[str, str] = field(default_factory=dict)
    influential: list[CitationEdge] = field(default_factory=list)
    fetched_at: str = ""

    @classmethod
    def from_s2(cls, data: Any) -> PaperRecord:
        data = data if isinstance(data, dict) else {}
        title = _clean_str(data.get("title"))
        if not title:
            raise ValueError("a Semantic Scholar record needs a title")
        tldr = data.get("tldr")
        tldr = tldr if isinstance(tldr, dict) else {}
        tldr_text = _clean_str(tldr.get("text"))
        ext = data.get("externalIds")
        ext = ext if isinstance(ext, dict) else {}
        oa = data.get("openAccessPdf")
        oa = oa if isinstance(oa, dict) else {}
        return cls(
            paper_id=_clean_str(data.get("paperId")),
            title=title,
            authors=_author_names(data.get("authors")),
            venue=_clean_str(data.get("venue")),
            year=_clean_int(data.get("year")),
            doi=_norm_doi(ext.get("DOI")),
            arxiv_id=_clean_str(ext.get("ArXiv")),
            url=_clean_str(data.get("url")),
            abstract=_clean_str(data.get("abstract")),
            citation_count=_clean_int(data.get("citationCount")),
            reference_count=_clean_int(data.get("referenceCount")),
            influential_citation_count=_clean_int(
                data.get("influentialCitationCount")),
            fields_of_study=_clean_str_list(
                data.get("fieldsOfStudy")),
            tldr=tldr_text,
            tldr_model=_clean_str(tldr.get("model")),
            tldr_source="semantic-scholar" if tldr_text else "none",
            open_access_pdf=_clean_str(oa.get("url")) or None,
            external_ids={str(k): v.strip()
                          for k, v in ext.items()
                          if isinstance(v, str) and v.strip()},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "paper_id": _clean_str(self.paper_id),
            "title": _clean_str(self.title),
            "authors": _clean_str_list(self.authors),
            "venue": _clean_str(self.venue),
            "year": _clean_int(self.year),
            "doi": _clean_str(self.doi),
            "arxiv_id": _clean_str(self.arxiv_id),
            "url": _clean_str(self.url),
            "abstract": _clean_str(self.abstract),
            "citation_count": _clean_int(self.citation_count),
            "reference_count": _clean_int(self.reference_count),
            "influential_citation_count": _clean_int(
                self.influential_citation_count),
            "fields_of_study": _clean_str_list(
                self.fields_of_study),
            "tldr": _clean_str(self.tldr),
            "tldr_model": _clean_str(self.tldr_model),
            "tldr_source": _clean_str(self.tldr_source) or "none",
            "open_access_pdf": _clean_str(
                self.open_access_pdf) or None,
            "external_ids": {str(k): v for k, v in
                             self.external_ids.items()
                             if isinstance(v, str)}
            if isinstance(self.external_ids, dict) else {},
            "influential": [e.to_dict() for e in self.influential
                            if isinstance(e, CitationEdge)]
            if isinstance(self.influential, (list, tuple)) else [],
            "fetched_at": _clean_str(self.fetched_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperRecord:
        if not isinstance(data, dict):
            data = {}
        authors = data.get("authors")
        if isinstance(authors, str):
            # one author, never char-split into letters
            authors = [authors] if authors.strip() else []
        elif isinstance(authors, (list, tuple)):
            authors = [a for a in authors
                       if isinstance(a, str) and a.strip()]
        else:
            authors = []
        year = data.get("year")
        if isinstance(year, bool) or not isinstance(year, int):
            year = int(year.strip()) if isinstance(year, str) \
                and year.strip().isdigit() else None
        record = cls(
            paper_id=data.get("paper_id")
            if isinstance(data.get("paper_id"), str) else "",
            title=data.get("title")
            if isinstance(data.get("title"), str) else "",
            authors=authors,
            venue=data.get("venue")
            if isinstance(data.get("venue"), str) else "",
            year=year,
            doi=data.get("doi")
            if isinstance(data.get("doi"), str) else "",
            arxiv_id=data.get("arxiv_id")
            if isinstance(data.get("arxiv_id"), str) else "",
            url=data.get("url")
            if isinstance(data.get("url"), str) else "",
            abstract=data.get("abstract")
            if isinstance(data.get("abstract"), str) else "",
            citation_count=_clean_int(data.get("citation_count")),
            reference_count=_clean_int(data.get("reference_count")),
            influential_citation_count=_clean_int(
                data.get("influential_citation_count")),
            fields_of_study=_clean_str_list(
                data.get("fields_of_study")),
            tldr=data.get("tldr")
            if isinstance(data.get("tldr"), str) else "",
            tldr_model=data.get("tldr_model")
            if isinstance(data.get("tldr_model"), str) else "",
            tldr_source=data.get("tldr_source")
            if isinstance(data.get("tldr_source"), str)
            and data.get("tldr_source") else "none",
            open_access_pdf=data.get("open_access_pdf")
            if isinstance(data.get("open_access_pdf"), str) else None,
            external_ids={str(k): v for k, v in
                          data.get("external_ids", {}).items()
                          if isinstance(v, str)}
            if isinstance(data.get("external_ids"), dict) else {},
            fetched_at=data.get("fetched_at")
            if isinstance(data.get("fetched_at"), str) else "",
        )
        influential = data.get("influential")
        record.influential = [
            CitationEdge.from_dict(e) for e in influential
            if isinstance(e, dict)] \
            if isinstance(influential, list) else []
        return record


def classify_citation_intent(contexts: list[str]) -> str:
    """Local cue-word intent for a citation, when S2 carries none.

    Reads the sentences where the paper is cited: methodology words
    (method, using the, we employ) mean the citing paper builds on
    the method; result words (found that, results confirm) mean it
    leans on the finding; background words (introduced, proposed)
    mean it cites the origin. Nothing matching is "other" — never
    a confident label from no evidence.
    """
    text = " ".join(_clean_str_list(contexts)).lower()
    if not text.strip():
        return "other"
    for intent, cues in _INTENT_CUES:
        if any(cue in text for cue in cues):
            return intent
    return "other"


def local_tldr(abstract: str) -> str:
    """A one-line TLDR generated locally from an abstract.

    The documents summarizer's extractive TLDR, one line, never
    raises — an abstract too short to summarize returns its first
    sentence, and an empty abstract returns "".
    """
    abstract = _clean_str(abstract)
    if not abstract:
        return ""
    try:
        from ..documents.summarize import tldr as _summarize_tldr

        text = _summarize_tldr(abstract, words=60)
        return " ".join(text.split())
    except Exception:  # noqa: BLE001 — fall back to the first sentence
        first = re.split(r"(?<=[.!?])\s+", abstract, maxsplit=1)[0]
        return first.strip()


def ensure_tldr(record: PaperRecord) -> PaperRecord:
    """Give a record its TLDR: Semantic Scholar's own first.

    A record that already carries the API's TLDR is untouched. One
    without it gets a locally generated TLDR from the abstract —
    generated once, stored with the record, and reused on every
    later read. A record with neither gets tldr "" and source
    "none", named honestly by the reply.
    """
    if not isinstance(record, PaperRecord):
        raise ValueError("ensure_tldr needs a PaperRecord")
    record.tldr = _clean_str(record.tldr)
    if record.tldr:
        return record
    text = local_tldr(record.abstract)
    if text:
        record.tldr = text
        record.tldr_model = "local-extractive"
        record.tldr_source = "local"
    else:
        record.tldr_source = "none"
    return record


# ── fetching ───────────────────────────────────────────────────────────────


def _record_url(paper_id: str) -> str:
    return (f"{S2_BASE}/paper/"
            f"{urllib.parse.quote(paper_id, safe='')}"
            f"?fields={urllib.parse.quote(RECORD_FIELDS, safe=',')}")


def _search_url(query: str, limit: int, fields: str) -> str:
    return (f"{S2_BASE}/paper/search?"
            + urllib.parse.urlencode(
                {"query": query, "limit": max(1, limit), "fields": fields}))


def fetch_paper_record(
        query: str, *,
        fetch_json: Callable[..., Any] | None = None) -> tuple[PaperRecord | None, str]:
    """Fetch the full record for a paper by DOI, S2 id, or title.

    A DOI or Semantic Scholar id goes straight to the paper
    endpoint; a title searches first and fetches the top hit's full
    record. Never raises: a dead source or an unknown paper returns
    (None, reason) — no record is ever invented.
    """
    if fetch_json is not None and not callable(fetch_json):
        return None, ("Semantic Scholar: unavailable — the "
                      "fetcher is not callable. No record invented.")
    fetch_json = fetch_json or _default_fetch_json
    query = _clean_str(query)
    if not query:
        return None, "no paper given — hand me a title or a DOI"
    def _fetch(url: str) -> Any:
        try:
            return fetch_json(url)
        except Exception:  # noqa: BLE001 — a dead source is named
            return None

    paper_id: str | None = None
    if _looks_like_doi(query):
        paper_id = f"DOI:{_norm_doi(query)}"
    elif re.fullmatch(r"[0-9a-f]{40}", query):
        paper_id = query
    if paper_id is not None:
        data = _fetch(_record_url(paper_id))
        if data is None:
            return None, ("Semantic Scholar: unavailable — no response "
                          "(rate limit 100 req/5min unauthenticated). "
                          "No record invented.")
        if not isinstance(data, dict) or not _clean_str(data.get("title")):
            return None, (f"Semantic Scholar: no paper for '{query}' "
                          "— the DOI or id is unknown there.")
        try:
            return ensure_tldr(PaperRecord.from_s2(data)), \
                "Semantic Scholar: full record"
        except ValueError:
            return None, (f"Semantic Scholar: no usable record for "
                          f"'{query}'.")
    data = _fetch(_search_url(query, 1, "paperId"))
    if not isinstance(data, dict):
        return None, ("Semantic Scholar: unavailable — no response "
                      "(rate limit 100 req/5min unauthenticated). "
                      "No record invented.")
    hits = [h for h in data.get("data") or []
            if isinstance(h, dict)] \
        if isinstance(data.get("data"), list) else []
    if not hits:
        return None, f"Semantic Scholar: no paper for '{query}'."
    full = _fetch(_record_url(_clean_str(hits[0].get("paperId"))))
    if full is None:
        return None, ("Semantic Scholar: unavailable — no response "
                      "(rate limit 100 req/5min unauthenticated). "
                      "No record invented.")
    if not isinstance(full, dict) or not _clean_str(full.get("title")):
        return None, (f"Semantic Scholar: no full record for "
                      f"'{query}'.")
    try:
        return ensure_tldr(PaperRecord.from_s2(full)), \
            "Semantic Scholar: full record"
    except ValueError:
        return None, f"Semantic Scholar: no usable record for '{query}'."


def search_records(
        query: str, *, limit: int = 5,
        fetch_json: Callable[..., Any] | None = None) -> tuple[list[dict[str, Any]], str]:
    """Thin search rows (id, title, year, authors) for a topic."""
    if fetch_json is not None and not callable(fetch_json):
        return [], ("Semantic Scholar: unavailable — the "
                    "fetcher is not callable. No results invented.")
    fetch_json = fetch_json or _default_fetch_json
    query = _clean_str(query)
    if not query:
        return [], "no topic given"
    limit = _clean_int(limit)
    limit = max(1, min(limit, 1000)) if limit else 5
    try:
        data = fetch_json(_search_url(query, limit, SEARCH_FIELDS))
    except Exception:  # noqa: BLE001 — named, never invented
        data = None
    if not isinstance(data, dict):
        return [], ("Semantic Scholar: unavailable — no response "
                    "(rate limit 100 req/5min unauthenticated). "
                    "No results invented.")
    hits = data.get("data")
    rows = [{
        "paper_id": _clean_str(h.get("paperId")),
        "title": _clean_str(h.get("title")),
        "year": _clean_int(h.get("year")),
        "authors": _author_names(h.get("authors")),
    } for h in hits if isinstance(h, dict)] \
        if isinstance(hits, list) else []
    rows = [r for r in rows if r["paper_id"] and r["title"]]
    if not rows:
        return [], f"Semantic Scholar: no papers for '{query}'."
    return rows, f"Semantic Scholar: {len(rows)} paper(s)"


def fetch_influential_citations(
        paper_id: str, *, limit: int = 100,
        fetch_json: Callable[..., Any] | None = None) -> list[CitationEdge]:
    """The influential citations of a paper, named, most-cited first.

    Semantic Scholar flags the citations that shaped the citing
    paper; this keeps only those, with their intents (the API's
    own, or the local classifier's when the API carries none).
    Never raises — a dead source returns [].
    """
    if fetch_json is not None and not callable(fetch_json):
        return []
    fetch_json = fetch_json or _default_fetch_json
    paper_id = _clean_str(paper_id)
    if not paper_id:
        return []
    limit = _clean_int(limit)
    limit = limit if limit and limit > 0 else 100
    url = (f"{S2_BASE}/paper/"
           f"{urllib.parse.quote(paper_id, safe='')}/citations?"
           + urllib.parse.urlencode(
               {"fields": CITATION_FIELDS,
                "limit": max(1, min(limit, 1000))}))
    try:
        data = fetch_json(url)
    except Exception:  # noqa: BLE001 — a source never kills the read
        return []
    if not isinstance(data, dict):
        return []
    hits = data.get("data")
    edges = [CitationEdge.from_s2(c)
             for c in hits if isinstance(c, dict)] \
        if isinstance(hits, list) else []
    influential = [e for e in edges if e.influential and e.citing_title]
    influential.sort(key=lambda e: (-(e.citing_citations or 0),
                                    e.citing_title))
    return influential


# ── durable store + feeds ──────────────────────────────────────────────────


class PaperRecordStore:
    """Durable paper records + topic feeds: <home>/data/paper_records.json.

    Atomic writes (temp file + replace). A record is stored with the
    TLDR it carries — Semantic Scholar's own, or the locally
    generated one — so the TLDR is generated once and reused on
    every later read. A feed is a watched topic: the tick checks it
    against Semantic Scholar search and reports only papers the
    store has never seen. A corrupt store is quarantined aside
    (``<path>.corrupt-<epoch>``) and re-seeded, never silently
    emptied; ``quarantined`` names the aside path. Garbage rows
    inside a valid shape are skipped/cleaned on load.
    """

    def __init__(self, path: str | Path = "") -> None:
        if path and not isinstance(path, (str, Path)):
            raise ValueError(
                f"store path must be a string, "
                f"got {type(path).__name__}")
        self.path = str(path) if path else str(
            _default_home(None) / "data" / RECORD_FILENAME)
        self._data: dict[str, Any] = {"records": {}, "feeds": {}}
        self.quarantined = ""
        self._load()

    def _load(self) -> None:
        if not Path(self.path).exists():
            return
        try:
            raw = Path(self.path).read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(
                    data.get("records", {}), dict) or not isinstance(
                    data.get("feeds", {}), dict):
                raise ValueError(
                    "paper-record store shape is corrupt")
            feeds: dict[str, Any] = {}
            for topic, state in data.get("feeds", {}).items():
                if not isinstance(topic, str) or not topic.strip():
                    continue
                state = state if isinstance(state, dict) else {}
                feeds[topic.strip().lower()] = {
                    "last_checked": _clean_str(
                        state.get("last_checked")),
                    "seen_ids": sorted(set(_clean_str_list(
                        state.get("seen_ids")))),
                }
            self._data = {
                "records": {
                    str(k): v
                    for k, v in data.get("records", {}).items()
                    if isinstance(v, dict)},
                "feeds": feeds,
            }
        except (OSError, ValueError, TypeError) as exc:
            _log.warning("paper-record store corrupt at %s: %s — "
                         "quarantining and re-seeding",
                         self.path, exc)
            try:
                stamp = int(time.time())
                aside = Path(self.path).with_name(
                    f"{Path(self.path).name}.corrupt-{stamp}")
                Path(self.path).replace(aside)
                self.quarantined = str(aside)
            except OSError:
                _log.debug("could not quarantine corrupt store",
                           exc_info=True)
            self._data = {"records": {}, "feeds": {}}

    def _save(self) -> None:
        path = Path(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2),
                       encoding="utf-8")
        tmp.replace(path)

    def save(self, record: PaperRecord) -> None:
        if not isinstance(record, PaperRecord) \
                or not _clean_str(record.paper_id):
            raise ValueError(
                "a stored paper record needs a paper_id")
        self._data["records"][_clean_str(record.paper_id)] = \
            record.to_dict()
        self._save()

    def get(self, paper_id: str) -> PaperRecord | None:
        if not isinstance(paper_id, str):
            return None
        row = self._data["records"].get(paper_id.strip())
        if not isinstance(row, dict):
            return None
        try:
            return PaperRecord.from_dict(row)
        except Exception:  # noqa: BLE001 — a corrupt row reads as absent
            return None

    def list(self) -> list[dict[str, Any]]:
        rows = []
        for key, row in self._data["records"].items():
            if not isinstance(row, dict):
                continue
            paper_id = _clean_str(row.get("paper_id")) or str(key)
            title = _clean_str(row.get("title"))
            if not paper_id and not title:
                continue
            rows.append({
                "paper_id": paper_id,
                "title": title,
                "year": _clean_int(row.get("year")),
                "citation_count": _clean_int(
                    row.get("citation_count")),
            })
        return rows

    def watch(self, topic: str) -> bool:
        topic = _clean_str(topic).lower()
        if not topic:
            return False
        if topic not in self._data["feeds"]:
            self._data["feeds"][topic] = {"last_checked": "",
                                          "seen_ids": []}
            self._save()
        return True

    def unwatch(self, topic: str) -> bool:
        topic = _clean_str(topic).lower()
        if topic in self._data["feeds"]:
            del self._data["feeds"][topic]
            self._save()
            return True
        return False

    def feeds(self) -> list[str]:
        return sorted(self._data["feeds"])

    def feed_state(self, topic: str) -> dict[str, Any] | None:
        state = self._data["feeds"].get(_clean_str(topic).lower())
        if not isinstance(state, dict):
            return None
        return {"last_checked": _clean_str(
                    state.get("last_checked")),
                "seen_ids": _clean_str_list(state.get("seen_ids"))}


def open_record_store(home: str | Path | None = None) -> PaperRecordStore:
    """Open (creating if needed) the durable record store."""
    return PaperRecordStore(_default_home(home) / "data" / RECORD_FILENAME)


def check_feeds(
        store: PaperRecordStore, *,
        fetch_json: Callable[..., Any] | None = None) -> list[tuple[str, list[dict[str, Any]]]]:
    """Check every watched topic; report only papers never seen.

    Returns [(topic, [new rows])] for topics with new papers; topics
    with nothing new are silent. Seen ids and the check stamp
    persist on every successful check, so a paper is reported
    exactly once. A dead source leaves the feed state untouched —
    the next tick retries instead of marking it checked.
    """
    if not isinstance(store, PaperRecordStore):
        raise ValueError("check_feeds needs a PaperRecordStore")
    found: list[tuple[str, list[dict[str, Any]]]] = []
    checked = False
    for topic in store.feeds():
        state = store.feed_state(topic) or {}
        seen = set(_clean_str_list(state.get("seen_ids")))
        rows, note = search_records(topic, limit=10,
                                    fetch_json=fetch_json)
        if "unavailable" in note:
            continue
        new = [r for r in rows if r["paper_id"] not in seen]
        seen.update(r["paper_id"] for r in rows)
        state["seen_ids"] = sorted(seen)
        state["last_checked"] = datetime.now(UTC).isoformat()
        store._data["feeds"][topic] = state
        checked = True
        if new:
            found.append((topic, new))
    if checked:
        store._save()
    return found


def run_paper_feed_tick_once(
        home: str | Path | None, *, context: Any = None,
        notifier: Any = None,
        fetch_json: Callable[..., Any] | None = None) -> dict[str, Any]:
    """One feed tick: check watched topics, page the owner on new papers.

    Routine and silent — a tick with no watched topics, or with
    nothing new, publishes nothing. Never raises.
    """
    try:
        store = open_record_store(home)
        found = check_feeds(store, fetch_json=fetch_json)
        if not found:
            return {"ok": True, "new": 0, "topics": []}
        if notifier is not None:
            for topic, rows in found:
                lines = [f"new on '{topic}':"]
                for row in rows[:5]:
                    lines.append(f"  {row['title']} ({row.get('year') or '?'})")
                notifier.publish("paper_feed", f"new papers: {topic}",
                                 "\n".join(lines),
                                 output_meta={"topic": topic})
        return {"ok": True,
                "new": sum(len(rows) for _, rows in found),
                "topics": [t for t, _ in found]}
    except Exception as exc:  # noqa: BLE001 — one bad tick never kills the job
        return {"ok": False, "error": f"paper feed tick failed: {exc}"}


def ensure_paper_feed_job(scheduler: Any, *,
                          spec: str = PAPER_FEED_SPEC) -> Any | None:
    """Register the daily paper-feed job; idempotent by name.

    A job with the same name but a stale spec is replaced; a job
    that already matches is returned untouched. Best-effort — a
    scheduler that cannot store the job returns None rather than
    raising.
    """
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler,
            PAPER_FEED_JOB, spec, "tool",
            {"tool": PAPER_FEED_TOOL, "args": {}}, routine=True)
    except Exception:
        return None


# ── reply rendering ────────────────────────────────────────────────────────


def _fmt_count(value: Any) -> str:
    count = _clean_int(value)
    return f"{count:,}" if count is not None else "?"


def format_record_reply(result: dict[str, Any]) -> str:
    """One chat/CLI rendering for any paper-record result."""
    if not isinstance(result, dict) or not result.get("ok"):
        error = _clean_str(
            result.get("error")) if isinstance(result, dict) else ""
        return f"paper record failed: {error or 'paper record failed'}"
    raw = result.get("record")
    if isinstance(raw, dict):
        record = PaperRecord.from_dict(raw)
    elif isinstance(raw, PaperRecord):
        record = PaperRecord.from_dict(raw.to_dict())
    else:
        return "paper record failed: no record in the answer"
    if not record.title:
        return "paper record failed: no record in the answer"
    lines = [f"📄 {record.title}"]
    authors = ", ".join(record.authors[:6])
    if len(record.authors) > 6:
        authors += f" +{len(record.authors) - 6} more"
    meta = " · ".join(p for p in [
        authors,
        record.venue or "",
        str(record.year) if record.year else "",
    ] if p)
    if meta:
        lines.append(meta)
    lines.append(
        f"cited {_fmt_count(record.citation_count)} times · "
        f"{_fmt_count(record.reference_count)} references · "
        f"{_fmt_count(record.influential_citation_count)} influential citations")
    if record.fields_of_study:
        lines.append("fields: " + ", ".join(record.fields_of_study))
    if record.tldr:
        lines.append(f"TLDR ({record.tldr_source}): {record.tldr}")
    else:
        lines.append("TLDR: no TLDR — Semantic Scholar carries none and "
                     "there is no abstract to summarize.")
    if record.open_access_pdf:
        lines.append(f"open-access PDF: {record.open_access_pdf}")
    else:
        lines.append("open-access PDF: no open-access PDF found for this paper.")
    if record.influential:
        lines.append(f"influential citations ({len(record.influential)}):")
        for edge in record.influential[:8]:
            intent = f" [{', '.join(edge.intents)}]" if edge.intents else ""
            lines.append(
                f"  • {edge.citing_title} ({edge.citing_year or '?'})"
                f"{intent}")
    elif record.influential_citation_count:
        lines.append("influential citations: the count is known but the "
                     "citation list could not be read.")
    if record.doi:
        lines.append(f"DOI: {record.doi}")
    return "\n".join(lines)
