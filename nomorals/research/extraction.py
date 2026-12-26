"""Evidence tables + question answering over papers (Elicit core).

Ask a research question, get a paper set from open scholarly sources,
screen it against inclusion criteria, extract a cited cell matrix
(claim / method / result / stance per paper), and synthesise what
agrees, what disagrees and what is still unanswered.

The one structural rule, from the report and from grounded.py: a cell
without a quote is not allowed to exist. Every cell carries a verbatim
quote from the paper it came from, and the table drops any cell whose
quote does not string-match its source paper.

Corpus (honest boundary, named in every answer): the paper set is
assembled per question from open scholarly sources — OpenAlex,
Semantic Scholar and arXiv, all keyless — plus nothing else. There is
no rented 138M-paper index here; a question with no papers is
answered "no papers found", never invented.

Retrieval fetches FULL abstracts (OpenAlex reconstructs its inverted
index; Semantic Scholar and arXiv return the whole summary), because
extraction over a 300-character stub would be guessing. Every fetcher
is injectable (``fetch_json`` / ``fetch_text``) so tests run offline
and the organ never raises on a dead network: a failed source is
named in the answer, never faked.
"""

from __future__ import annotations

__all__ = [
    "UA",
    "TIMEOUT",
    "FETCH_MAX_BODY_BYTES",
    "FETCH_MAX_DECOMPRESSED_BYTES",
    "DEFAULT_LIMIT",
    "MAX_PER_SOURCE",
    "REVIEWS_FILENAME",
    "TABLE_DIRNAME",
    "SOURCES",
    "SOURCE_NAMES",
    "paper_id_for",
    "Paper",
    "PaperSet",
    "ExtractionColumn",
    "ExtractionSchema",
    "default_schema",
    "Cell",
    "extract_cells",
    "EvidenceTable",
    "export_csv",
    "export_ris",
    "synthesize",
    "retrieve_papers",
    "EvidenceReviewStore",
    "open_review_store",
    "answer_question",
    "format_evidence_reply",
]

import csv
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.limits import register_cap, take
from ..core.logging_setup import get_logger

_log = get_logger("nomorals.research.extraction")

UA = "nomorals-research/1.0 (evidence; contact: owner)"
TIMEOUT = 15

#: Fetch response bounds, matching tools/web.py (Dec-11
#: GHSA-hv7x-73r7-c6pf): 5 MiB + 64 KiB on the wire, 5 MiB after
#: decompression. The scholarly fetchers have no settings object;
#: these are the fixed bounds for them.
FETCH_MAX_BODY_BYTES = 5_308_416
FETCH_MAX_DECOMPRESSED_BYTES = 5_242_880
#: Default papers a retrieval returns. Registered cap
#: (slice 24); 0 = unlimited (every paper fetched).
DEFAULT_LIMIT = register_cap(
    "NM_RESEARCH_EXTRACTION_DEFAULT_LIMIT", 10, area="research",
    what="default papers a research retrieval returns (0 = unlimited)",
)
#: Most papers fetched per source. Registered cap (slice 24);
#: 0 = unlimited (no per-source clamp — the API's own max
#: applies instead).
MAX_PER_SOURCE = register_cap(
    "NM_RESEARCH_EXTRACTION_MAX_PER_SOURCE", 25, area="research",
    what="most papers fetched per source (0 = unlimited)",
)


def _per_page(limit: int, api_max: int) -> int:
    """One source's page size: the caller's limit, clamped by
    MAX_PER_SOURCE when set, else the API's own max (0 =
    unlimited → the API max)."""
    if limit and limit > 0:
        cap = MAX_PER_SOURCE if MAX_PER_SOURCE > 0 else api_max
        return max(1, min(limit, cap))
    return MAX_PER_SOURCE if MAX_PER_SOURCE > 0 else api_max


REVIEWS_FILENAME = "evidence_reviews.json"
TABLE_DIRNAME = "evidence"

#: the open scholarly sources the corpus is assembled from, in order.
SOURCES: tuple[str, ...] = ("openalex", "semantic_scholar", "arxiv")

#: display names for the sources, used in notes and replies.
_SOURCE_NAMES: dict[str, str] = {
    "openalex": "OpenAlex",
    "semantic_scholar": "Semantic Scholar",
    "arxiv": "arXiv",
}
#: display names for the sources (public: surfaces page this table
#: instead of keeping a second hand-written copy).
SOURCE_NAMES = _SOURCE_NAMES

_STOPWORDS = frozenset(
    "a an the and or but if then else when at by for with about into through "  # noqa: SIM905
    "during before after above below to from up down in out on off over under "
    "again further once here there all any both each few more most other some "
    "such no nor not only own same so than too very can will just should now "
    "me my i you your we us is are was were be been being have has had do "
    "does did of as it its this that these those am s t tell said says say "
    "also per what does how why which who".split()
)

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[a-z0-9]+")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")

#: negation signals for a yes/no (stance) read of a sentence.
_NEGATION = (
    "no significant", "no difference", "no effect", "no evidence",
    "did not", "does not", "do not", "not support", "failed to",
    "no benefit", "no improvement", "not associated",
)
#: positive-outcome signals for a yes/no (stance) read.
_POSITIVE = (
    "reduced", "improved", "increased", "decreased", "significant",
    "effective", "benefit", "support", "associated with",
)


# ── helpers ───────────────────────────────────────────────────────────────

def _stem(word: str) -> str:
    """Light stem so 'infection' matches 'infections', 'reduced' 'reducing'."""
    if len(word) > 4 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 3 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    if len(word) > 4 and word.endswith("e"):
        return word[:-1]
    return word


def _content_words(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall((text or "").lower())
            if w not in _STOPWORDS and len(w) > 2]


def _sentences(text: str) -> list[str]:
    """Split text into sentences, dropping fragments and headers."""
    out: list[str] = []
    for s in _SENT_SPLIT.split(re.sub(r"\s+", " ", text or "").strip()):
        s = s.strip()
        if not s or s.startswith("#") or len(s.split()) < 4:
            continue
        out.append(s)
    return out


def _norm_text(value: str) -> str:
    return " ".join(sorted(set(_content_words(value))))


def _norm_doi(doi: Any) -> str:
    # DOIs are case-insensitive; normalising case is what makes
    # cross-source dedupe actually dedupe.  A non-string DOI from
    # an upstream payload is no DOI, never a crash.
    if not isinstance(doi, str):
        return ""
    doi = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.lower().startswith(prefix):
            doi = doi[len(prefix):]
            break
    return doi.strip().lower()


def paper_id_for(title: str, doi: str = "", url: str = "") -> str:
    """Stable paper id: the DOI when there is one, else a title hash."""
    norm = _norm_doi(doi)
    if norm:
        return norm
    title = title if isinstance(title, str) else ""
    url = url if isinstance(url, str) else ""
    seed = (title.strip().lower() + "|" + url.strip())
    return "paper-" + hashlib.sha1(seed.encode()).hexdigest()[:12]


def _default_home(home: str | Path | None) -> Path:
    from ..core.paths import nm_home
    if home is None:
        return nm_home()
    if not isinstance(home, (str, Path)):
        raise TypeError("home must be a string path")
    if not str(home).strip():
        # A blank home is no home named — never a directory
        # literally named "  " under the cwd.
        return nm_home()
    return Path(str(home).strip()).expanduser()


# ── garbage-type guards ───────────────────────────────────────────────────
# Constructors name a wrong type instead of crashing deep inside
# (.strip on an int) or laundering it (a string authors field
# char-split into one-letter authors).  ``from_dict`` loaders and
# upstream payload parsers sanitize instead: stored/upstream data
# with a junk field degrades that field, never the whole review.

def _require_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _str_or_empty(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _int_or_none(value: Any) -> int | None:
    """An int from upstream/stored data: bools are not ints, a
    digit string is, anything else is honestly unknown (None)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _str_list(value: Any, field_name: str) -> list[str]:
    """A list of strings.  One bare string is one entry — never
    char-split into one-letter entries."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{field_name} must be a list of strings")
    return [item.strip() for item in value
            if isinstance(item, str) and item.strip()]


def _str_list_or_empty(value: Any) -> list[str]:
    try:
        return _str_list(value, "value")
    except TypeError:
        return []


# ── shapes ────────────────────────────────────────────────────────────────

@dataclass
class Paper:
    """One paper in the corpus: title + full abstract + provenance."""

    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str = ""
    url: str = ""
    source: str = ""
    abstract: str = ""
    citations: int | None = None
    id: str = ""

    def __post_init__(self) -> None:
        self.title = _require_str(self.title, "title")
        self.authors = _str_list(self.authors, "authors")
        year = _int_or_none(self.year)
        # Year 0/negative is unknown, not a publication year;
        # citations 0 is a real count and stays 0.
        self.year = year if year is not None and year > 0 else None
        citations = _int_or_none(self.citations)
        self.citations = (citations if citations is not None
                          and citations >= 0 else None)
        self.doi = _norm_doi(_require_str(self.doi, "doi"))
        self.url = _require_str(self.url, "url")
        self.source = _require_str(self.source, "source")
        self.abstract = _require_str(self.abstract, "abstract")
        self.id = _require_str(self.id, "id")
        if not self.id:
            self.id = paper_id_for(self.title, self.doi, self.url)

    @property
    def text(self) -> str:
        """The source text extraction may quote from: title + abstract."""
        if self.abstract.strip():
            return self.title.strip() + ". " + self.abstract.strip()
        return self.title.strip()

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "authors": list(self.authors), "year": self.year,
                "doi": self.doi, "url": self.url, "source": self.source,
                "abstract": self.abstract, "citations": self.citations}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Paper:
        if not isinstance(data, dict):
            data = {}
        return cls(title=_str_or_empty(data.get("title")),
                   authors=_str_list_or_empty(data.get("authors")),
                   year=data.get("year"),
                   doi=_str_or_empty(data.get("doi")),
                   url=_str_or_empty(data.get("url")),
                   source=_str_or_empty(data.get("source")),
                   abstract=_str_or_empty(data.get("abstract")),
                   citations=data.get("citations"),
                   id=_str_or_empty(data.get("id")))


@dataclass
class PaperSet:
    """The screened paper set for one question."""

    id: str
    query: str
    papers: list[Paper] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        self.id = _require_str(self.id, "id")
        self.query = _require_str(self.query, "query")
        if not isinstance(self.papers, (list, tuple)) or not all(
                isinstance(paper, Paper) for paper in self.papers):
            raise TypeError("papers must be a list of Paper")
        self.papers = list(self.papers)
        created = self.created_at
        self.created_at = (float(created) if isinstance(
            created, (int, float)) and not isinstance(created, bool)
            else 0.0)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "query": self.query,
                "papers": [p.to_dict() for p in self.papers],
                "created_at": self.created_at}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperSet:
        if not isinstance(data, dict):
            data = {}
        raw = data.get("papers")
        return cls(id=_str_or_empty(data.get("id")),
                   query=_str_or_empty(data.get("query")),
                   papers=[Paper.from_dict(p) for p in raw
                           if isinstance(p, dict)]
                   if isinstance(raw, list) else [],
                   created_at=data.get("created_at", 0.0))


@dataclass
class ExtractionColumn:
    """One column of the extraction table: what to pull from each paper."""

    name: str
    question: str
    value_type: str = "text"  # text | number | yes_no
    keywords: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.name = _require_str(self.name, "name")
        self.question = _require_str(self.question, "question")
        if self.value_type not in ("text", "number", "yes_no"):
            raise ValueError(
                f"value_type must be text|number|yes_no, "
                f"not {self.value_type!r}")
        self.keywords = _str_list(self.keywords, "keywords")

    def cue_words(self) -> list[str]:
        if self.keywords:
            return [_stem(w) for w in self.keywords]
        return _content_words(self.question)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "question": self.question,
                "value_type": self.value_type,
                "keywords": list(self.keywords)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExtractionColumn:
        if not isinstance(data, dict):
            data = {}
        value_type = data.get("value_type")
        return cls(name=_str_or_empty(data.get("name")),
                   question=_str_or_empty(data.get("question")),
                   value_type=value_type if value_type in (
                       "text", "number", "yes_no") else "text",
                   keywords=_str_list_or_empty(data.get("keywords")))


@dataclass
class ExtractionSchema:
    """The columns of one extraction table."""

    columns: list[ExtractionColumn] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.columns, (list, tuple)) or not all(
                isinstance(c, ExtractionColumn) for c in self.columns):
            raise TypeError(
                "columns must be a list of ExtractionColumn")
        self.columns = list(self.columns)

    def to_dict(self) -> dict[str, Any]:
        return {"columns": [c.to_dict() for c in self.columns]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExtractionSchema:
        if not isinstance(data, dict):
            data = {}
        raw = data.get("columns")
        return cls(columns=[ExtractionColumn.from_dict(c) for c in raw
                            if isinstance(c, dict)]
                   if isinstance(raw, list) else [])


def default_schema(question: str) -> ExtractionSchema:
    """The standard question schema: claim / method / result / stance.

    The stance column is what lets the synthesis say, per paper,
    whether it supports the question's proposition — the per-paper
    verdict a consensus meter is built from.
    """
    q = _require_str(question, "question").strip()
    return ExtractionSchema(columns=[
        ExtractionColumn(
            name="claim",
            question=f"What does this paper claim about: {q}",
            value_type="text",
            keywords=["claim", "show", "shows", "found", "report",
                      "conclude", "demonstrate"]),
        ExtractionColumn(
            name="method",
            question=f"How was the claim studied — design, population, "
                     f"intervention? ({q})",
            value_type="text",
            keywords=["trial", "study", "cohort", "participants",
                      "method", "design", "randomized", "controlled",
                      "survey", "review"]),
        ExtractionColumn(
            name="result",
            question=f"What did the paper find — outcome and effect? ({q})",
            value_type="text",
            keywords=["found", "result", "outcome", "effect", "reduced",
                      "increased", "difference", "compared", "percent"]),
        ExtractionColumn(
            name="stance",
            question=f"Does this paper support the proposition in: {q}",
            value_type="yes_no",
            keywords=["support", "reduce", "increase", "effect",
                      "difference", "significant"]),
    ])


@dataclass
class Cell:
    """One filled extraction cell. A cell without a quote cannot exist."""

    paper_id: str
    column: str
    value: str
    quote: str
    location: str = "abstract"  # abstract | title

    def __post_init__(self) -> None:
        self.paper_id = _require_str(self.paper_id, "paper_id")
        self.column = _require_str(self.column, "column")
        self.value = _require_str(self.value, "value")
        self.quote = _require_str(self.quote, "quote")
        if self.location not in ("abstract", "title"):
            raise ValueError(
                f"location must be abstract|title, "
                f"not {self.location!r}")
        if not self.quote.strip():
            raise ValueError(
                "an extraction cell needs a verbatim quote — "
                "a cell without a quote is not allowed to exist")

    def to_dict(self) -> dict[str, Any]:
        return {"paper_id": self.paper_id, "column": self.column,
                "value": self.value, "quote": self.quote,
                "location": self.location}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Cell:
        if not isinstance(data, dict):
            data = {}
        location = data.get("location")
        return cls(paper_id=_str_or_empty(data.get("paper_id")),
                   column=_str_or_empty(data.get("column")),
                   value=_str_or_empty(data.get("value")),
                   quote=_str_or_empty(data.get("quote")),
                   location=location if location in (
                       "abstract", "title") else "abstract")


def _score_sentence(sentence: str, cue_words: list[str],
                    question_words: list[str]) -> int:
    """Cue words count double — they name the column, not the topic."""
    words = set(_content_words(sentence))
    cue_hit = len(set(cue_words) & words)
    q_hit = len(set(question_words) & words)
    return 2 * cue_hit + q_hit


def _yes_no_value(sentence: str) -> str:
    lowered = sentence.lower()
    if any(neg in lowered for neg in _NEGATION):
        return "no"
    if any(pos in lowered for pos in _POSITIVE):
        return "yes"
    return "unclear"


def extract_cells(paper: Paper, schema: ExtractionSchema,
                  question: str = "") -> list[Cell]:
    """Fill the schema's columns from one paper's text, deterministically.

    Each cell's quote is a verbatim sentence from the paper. A column
    with no matching sentence leaves no cell — an honest gap the
    synthesis reports as unanswered, never a filled-in guess.
    """
    if not isinstance(paper, Paper):
        raise TypeError("paper must be a Paper")
    if not isinstance(schema, ExtractionSchema):
        raise TypeError("schema must be an ExtractionSchema")
    _require_str(question, "question")
    title_sents = [(s, "title") for s in _sentences(paper.title)]
    abstract_sents = [(s, "abstract") for s in _sentences(paper.abstract)]
    sentences = title_sents + abstract_sents
    if not sentences:
        return []
    # No question given means no topic context: score on the column's
    # own cue words only, so an unrelated column stays unfilled instead
    # of matching any sentence that shares a title word.
    question_words = _content_words(question) if question else []
    # The abstract is the evidence text; the title is metadata that
    # names the topic and so shares question words by construction.
    # Abstract sentences score +2 so the evidence wins over the label.
    cells: list[Cell] = []
    for column in schema.columns:
        cue = column.cue_words()
        ranked: list[tuple[int, str, str]] = []
        for sent, loc in sentences:
            # Eligibility is the RAW score: a sentence must share a
            # cue or question word to be considered at all. The +2
            # abstract bonus only orders eligible sentences — it must
            # never admit a sentence with zero overlap.
            raw = _score_sentence(sent, cue, question_words)
            if raw <= 0:
                continue
            ranked.append((raw + (2 if loc == "abstract" else 0),
                           sent, loc))
        ranked.sort(key=lambda item: item[0], reverse=True)
        if column.value_type == "yes_no":
            # A stance read needs a decidable sentence (a negation or
            # a positive outcome). Prefer the best decidable one; only
            # fall back to the best overall when nothing decides.
            decidable = [item for item in ranked
                         if _yes_no_value(item[1]) != "unclear"]
            pool = decidable if decidable else ranked
        else:
            pool = ranked
        best = pool[0] if pool else None
        if best is None:
            continue
        _, quote, loc = best
        if column.value_type == "number":
            match = _NUMBER.search(quote)
            if not match:
                # A number may live in another sentence of the paper.
                found = None
                for sent, loc2 in sentences:
                    if _score_sentence(sent, cue, question_words) > 0:
                        m = _NUMBER.search(sent)
                        if m:
                            found = (m.group(0).replace(",", ""), sent, loc2)
                            break
                if found is None:
                    continue
                value, quote, loc = found
            else:
                value = match.group(0).replace(",", "")
        elif column.value_type == "yes_no":
            value = _yes_no_value(quote)
        else:
            value = quote
        cells.append(Cell(paper_id=paper.id, column=column.name,
                          value=value, quote=quote, location=loc))
    return cells


@dataclass
class EvidenceTable:
    """Paper set × extraction schema → cited cell matrix.

    Construction verifies every cell: a cell whose quote does not
    string-match its source paper is dropped and counted in
    ``dropped_unverified`` — it never renders.
    """

    paper_set: PaperSet
    schema: ExtractionSchema
    cells: list[Cell] = field(default_factory=list)
    dropped_unverified: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.paper_set, PaperSet):
            raise TypeError("paper_set must be a PaperSet")
        if not isinstance(self.schema, ExtractionSchema):
            raise TypeError("schema must be an ExtractionSchema")
        if not isinstance(self.cells, (list, tuple)) or not all(
                isinstance(c, Cell) for c in self.cells):
            raise TypeError("cells must be a list of Cell")
        by_id = {p.id: p for p in self.paper_set.papers}
        kept: list[Cell] = []
        dropped = 0
        for cell in self.cells:
            paper = by_id.get(cell.paper_id)
            if paper is None or cell.quote not in paper.text:
                dropped += 1
                continue
            kept.append(cell)
        self.cells = kept
        # A count carried in from a stored table (cells already
        # dropped when it was built) is preserved, not reset.
        carried = _int_or_none(self.dropped_unverified)
        self.dropped_unverified = (
            carried if carried is not None and carried > 0 else 0
        ) + dropped

    @property
    def verified_cells(self) -> list[Cell]:
        return list(self.cells)

    def coverage(self) -> dict[str, tuple[int, int]]:
        """Per column: (papers with a cell, papers in the set)."""
        total = len(self.paper_set.papers)
        out: dict[str, tuple[int, int]] = {}
        for column in self.schema.columns:
            filled = {c.paper_id for c in self.cells
                      if c.column == column.name}
            out[column.name] = (len(filled), total)
        return out

    def render_markdown(self) -> str:
        """The extraction table as a markdown table (quote per cell)."""
        by_paper: dict[str, dict[str, Cell]] = {}
        for cell in self.cells:
            by_paper.setdefault(cell.paper_id, {})[cell.column] = cell
        header = ["paper"] + [c.name for c in self.schema.columns]
        lines = ["| " + " | ".join(header) + " |",
                 "| " + " | ".join("---" for _ in header) + " |"]
        for paper in self.paper_set.papers:
            # A title/value newline or pipe must not break the
            # table's rows/columns (unencoded interpolation).
            title = " ".join(paper.title.split()).replace("|", "/")
            year = paper.year if paper.year is not None else "n.d."
            row = [f"{title} ({year})"]
            cells = by_paper.get(paper.id, {})
            for column in self.schema.columns:
                cell = cells.get(column.name)
                row.append(" ".join(cell.value.split())
                           .replace("|", "/") if cell else "—")
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {"paper_set": self.paper_set.to_dict(),
                "schema": self.schema.to_dict(),
                "cells": [c.to_dict() for c in self.cells],
                "dropped_unverified": self.dropped_unverified}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceTable:
        if not isinstance(data, dict):
            data = {}
        raw = data.get("cells")
        cells: list[Cell] = []
        invalid = 0
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                invalid += 1
                continue
            try:
                cells.append(Cell.from_dict(item))
            except ValueError:
                # A stored cell with no quote cannot exist; it is
                # dropped and counted, never a crash on re-read.
                invalid += 1
        return cls(
            paper_set=PaperSet.from_dict(data.get("paper_set") or {}),
            schema=ExtractionSchema.from_dict(data.get("schema") or {}),
            cells=cells,
            dropped_unverified=(
                (_int_or_none(data.get("dropped_unverified")) or 0)
                + invalid))


def _export_path(path: str | Path) -> Path:
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise ValueError("export path must be a non-blank path")
    return Path(str(path).strip()).expanduser()


def export_csv(table: EvidenceTable, path: str | Path) -> str:
    """Write the extraction table (with quotes) as CSV. Returns the path."""
    if not isinstance(table, EvidenceTable):
        raise TypeError("table must be an EvidenceTable")
    path = _export_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    by_id = {p.id: p for p in table.paper_set.papers}
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["paper_id", "paper", "year", "source", "doi",
                         "url", "column", "value", "quote"])
        for cell in table.cells:
            paper = by_id.get(cell.paper_id)
            writer.writerow([
                cell.paper_id,
                paper.title if paper else "",
                paper.year if paper else "",
                paper.source if paper else "",
                paper.doi if paper else "",
                paper.url if paper else "",
                cell.column, cell.value, cell.quote])
    return str(path)


def export_ris(papers: list[Paper], path: str | Path) -> str:
    """Write the paper set as RIS (Zotero / reference-manager import)."""
    if not isinstance(papers, (list, tuple)) or not all(
            isinstance(paper, Paper) for paper in papers):
        raise TypeError("papers must be a list of Paper")
    path = _export_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def field(value: str) -> str:
        # RIS is line-oriented: a newline inside a title/abstract
        # would forge extra fields, so fields ride one line.
        return " ".join(str(value).split())

    lines: list[str] = []
    for paper in papers:
        lines.append("TY  - JOUR")
        for author in paper.authors:
            lines.append(f"AU  - {field(author)}")
        lines.append(f"TI  - {field(paper.title)}")
        if paper.year is not None:
            lines.append(f"PY  - {paper.year}")
        if paper.doi:
            lines.append(f"DO  - {field(paper.doi)}")
        if paper.url:
            lines.append(f"UR  - {field(paper.url)}")
        if paper.abstract:
            lines.append(f"AB  - {field(paper.abstract)}")
        lines.append("ER  - ")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


# ── synthesis ─────────────────────────────────────────────────────────────

def synthesize(table: EvidenceTable, question: str) -> dict[str, Any]:
    """What agrees, what disagrees, what is still unanswered — from cells only.

    yes/no columns tally: one value across papers is agreement, mixed
    values are disagreement with both sides named. Text columns agree
    only when the normalized wording is identical; differing wordings
    are listed as differing findings, never forced into agree/disagree.
    Number columns report their range. A column with no cells at all
    is unanswered.
    """
    if not isinstance(table, EvidenceTable):
        raise TypeError("table must be an EvidenceTable")
    _require_str(question, "question")
    agreements: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    differing: list[dict[str, Any]] = []
    ranges: list[dict[str, Any]] = []
    unanswered: list[str] = []
    for column in table.schema.columns:
        filled = [c for c in table.cells if c.column == column.name]
        if not filled:
            unanswered.append(column.name)
            continue
        if column.value_type == "yes_no":
            by_value: dict[str, list[str]] = {}
            for cell in filled:
                by_value.setdefault(cell.value, []).append(cell.paper_id)
            if len(by_value) == 1:
                value = next(iter(by_value))
                agreements.append({"column": column.name, "value": value,
                                   "papers": by_value[value]})
            else:
                disagreements.append(
                    {"column": column.name,
                     "values": sorted(by_value),
                     "papers": by_value})
        elif column.value_type == "number":
            try:
                nums = sorted(float(c.value) for c in filled)
            except ValueError:
                nums = []
            if nums:
                ranges.append({"column": column.name, "min": nums[0],
                               "max": nums[-1],
                               "papers": [c.paper_id for c in filled]})
        else:
            norms = {_norm_text(c.value) for c in filled}
            if len(norms) == 1:
                agreements.append({"column": column.name,
                                   "value": filled[0].value,
                                   "papers": [c.paper_id for c in filled]})
            else:
                differing.append(
                    {"column": column.name,
                     "values": sorted({c.value for c in filled}),
                     "papers": [c.paper_id for c in filled]})
    parts: list[str] = []
    for item in agreements:
        parts.append(
            f"agree on {item['column']}: {item['value']} "
            f"({len(item['papers'])} paper(s))")
    for item in disagreements:
        parts.append(
            f"disagree on {item['column']}: "
            + " vs ".join(str(v) for v in item["values"]))
    for item in differing:
        parts.append(
            f"differ on {item['column']} wording — "
            f"{len(item['values'])} distinct findings")
    for item in ranges:
        parts.append(
            f"{item['column']} ranges {item['min']:g}–{item['max']:g}")
    for name in unanswered:
        parts.append(f"unanswered: {name} — no paper stated it")
    summary = "; ".join(parts) if parts else (
        "no cells extracted — nothing to synthesise")
    return {"agreements": agreements, "disagreements": disagreements,
            "differing": differing, "ranges": ranges,
            "unanswered": unanswered, "summary": summary}


# ── retrieval (open scholarly sources, full abstracts) ─────────────────────

def _default_fetch_json(url: str, timeout: int = TIMEOUT) -> Any | None:
    # Bounded like web_fetch (Dec-11 GHSA-hv7x-73r7-c6pf): the old
    # resp.read() was unbounded on the wire and after decompression.
    from ..core.http import HttpClient, RequestError
    try:
        client = HttpClient(
            timeout=timeout, max_body_bytes=FETCH_MAX_BODY_BYTES,
            max_decompressed_bytes=FETCH_MAX_DECOMPRESSED_BYTES)
        resp = client.get(url, headers={"User-Agent": UA,
                                         "Accept": "application/json"})
        return json.loads(resp.body.decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError,
            RequestError):
        return None


def _default_fetch_text(url: str, timeout: int = TIMEOUT) -> str | None:
    from ..core.http import HttpClient, RequestError
    try:
        client = HttpClient(
            timeout=timeout, max_body_bytes=FETCH_MAX_BODY_BYTES,
            max_decompressed_bytes=FETCH_MAX_DECOMPRESSED_BYTES)
        resp = client.get(url, headers={"User-Agent": UA})
        return resp.body.decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError, RequestError):
        return None


def _reconstruct_openalex_abstract(index: dict[str, Any]) -> str:
    """OpenAlex ships abstracts as {word: [positions]} — invert it."""
    if not isinstance(index, dict) or not index:
        return ""
    placed: list[tuple[int, str]] = []
    for word, positions in index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            # bool is an int subclass: True must not place a word
            # at position 1, and a negative position is junk.
            if isinstance(pos, int) and not isinstance(pos, bool) \
                    and pos >= 0:
                placed.append((pos, str(word)))
    placed.sort()
    return " ".join(word for _, word in placed)


def _fetch_openalex(query: str, limit: int,
                    fetch_json: Callable[..., Any]) -> tuple[list[Paper], str]:
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(
        {"search": query, "per_page": _per_page(limit, 200),
         "sort": "cited_by_count:desc"})
    data = fetch_json(url, timeout=TIMEOUT)
    if not isinstance(data, dict) \
            or not isinstance(data.get("results"), list):
        return [], ("OpenAlex: unavailable — no response (network down "
                    "or rate-limited). No results invented.")
    papers: list[Paper] = []
    for work in take(data["results"], limit):
        # One junk item degrades itself, never the whole source.
        if not isinstance(work, dict):
            continue
        title = _str_or_empty(work.get("title")).strip()
        if not title:
            continue
        authors: list[str] = []
        authorships = work.get("authorships")
        if isinstance(authorships, list):
            for entry in authorships:
                author = entry.get("author") \
                    if isinstance(entry, dict) else None
                name = _str_or_empty(
                    author.get("display_name")) \
                    if isinstance(author, dict) else ""
                if name.strip():
                    authors.append(name.strip())
        papers.append(Paper(
            title=title, authors=authors,
            year=work.get("publication_year"),
            doi=_norm_doi(work.get("doi")),
            url=_str_or_empty(work.get("doi"))
            or _str_or_empty(work.get("id")),
            source="OpenAlex",
            abstract=_reconstruct_openalex_abstract(
                work.get("abstract_inverted_index") or {}),
            citations=work.get("cited_by_count")))
    if not papers:
        return [], f"OpenAlex: no papers for '{query}'."
    return papers, f"OpenAlex: {len(papers)} paper(s)"


def _fetch_semantic_scholar(
        query: str, limit: int,
        fetch_json: Callable[..., Any]) -> tuple[list[Paper], str]:
    url = ("https://api.semanticscholar.org/graph/v1/paper/search?"
           + urllib.parse.urlencode(
               {"query": query, "limit": _per_page(limit, 100),
                "fields": "title,abstract,year,citationCount,"
                          "externalIds,url,authors"}))
    data = fetch_json(url, timeout=TIMEOUT)
    if not isinstance(data, dict) \
            or not isinstance(data.get("data"), list):
        return [], ("Semantic Scholar: unavailable — no response "
                    "(rate limit 100 req/5min unauthenticated). "
                    "No results invented.")
    papers: list[Paper] = []
    for item in take(data["data"], limit):
        if not isinstance(item, dict):
            continue
        title = _str_or_empty(item.get("title")).strip()
        if not title:
            continue
        ext = item.get("externalIds")
        ext = ext if isinstance(ext, dict) else {}
        raw_authors = item.get("authors")
        authors = [_str_or_empty(a.get("name")).strip()
                   for a in raw_authors if isinstance(a, dict)] \
            if isinstance(raw_authors, list) else []
        papers.append(Paper(
            title=title,
            authors=[a for a in authors if a],
            year=item.get("year"),
            doi=_norm_doi(ext.get("DOI")),
            url=_str_or_empty(item.get("url")),
            source="Semantic Scholar",
            abstract=_str_or_empty(item.get("abstract")).strip(),
            citations=item.get("citationCount")))
    if not papers:
        return [], f"Semantic Scholar: no papers for '{query}'."
    return papers, f"Semantic Scholar: {len(papers)} paper(s)"


def _fetch_arxiv(query: str, limit: int,
                 fetch_text: Callable[..., Any]) -> tuple[list[Paper], str]:
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": f"all:{query}", "start": 0,
         "max_results": _per_page(limit, 200)})
    text = fetch_text(url, timeout=TIMEOUT)
    if not isinstance(text, (str, bytes)):
        return [], ("arXiv: unavailable — no response from the export "
                    "API. No results invented.")
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, TypeError, ValueError):
        return [], "arXiv: unavailable — unparseable XML."
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    papers: list[Paper] = []
    for entry in root.findall("atom:entry", ns):
        title_el = entry.find("atom:title", ns)
        link_el = entry.find("atom:id", ns)
        summary_el = entry.find("atom:summary", ns)
        published_el = entry.find("atom:published", ns)
        year = None
        if published_el is not None and published_el.text:
            year = int(published_el.text[:4]) if \
                published_el.text[:4].isdigit() else None
        title = (" ".join((title_el.text or "").split())
                 if title_el is not None else "")
        if not title:
            continue
        papers.append(Paper(
            title=title,
            authors=[(a.text or "").strip()
                     for a in entry.findall("atom:author/atom:name", ns)
                     if (a.text or "").strip()],
            year=year,
            url=link_el.text.strip() if link_el is not None
            and link_el.text else "",
            source="arXiv",
            abstract=(" ".join((summary_el.text or "").split())
                      if summary_el is not None else "")))
    if not papers:
        return [], f"arXiv: no papers for '{query}'."
    return papers, f"arXiv: {len(papers)} paper(s)"


def retrieve_papers(
        query: str, *, limit: int = DEFAULT_LIMIT,
        fetch_json: Callable[..., Any] | None = None,
        fetch_text: Callable[..., Any] | None = None,
        sources: tuple[str, ...] = SOURCES) -> tuple[list[Paper], list[str]]:
    """Assemble the paper set for a question from open sources.

    Never raises: a failed source contributes a note naming the
    failure, never invented papers. Papers dedupe by DOI/title
    across sources; the combined set is capped at ``limit``, most
    cited first.
    """
    query = _require_str(query, "query").strip()
    if not query:
        raise ValueError("query must be a non-blank research question")
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError(
            "limit must be an integer (0 = unlimited)")
    if fetch_json is not None and not callable(fetch_json):
        raise TypeError("fetch_json must be callable")
    if fetch_text is not None and not callable(fetch_text):
        raise TypeError("fetch_text must be callable")
    if isinstance(sources, str):
        # One bare source name is one source — never char-split
        # into unknown one-letter sources.
        sources = (sources,)
    if not isinstance(sources, (list, tuple)) or not all(
            isinstance(name, str) for name in sources):
        raise TypeError("sources must be a list of source names")
    fetch_json = fetch_json or _default_fetch_json
    fetch_text = fetch_text or _default_fetch_text
    # 0 = unlimited combined set; each source still fetches at
    # most MAX_PER_SOURCE (or 25 when that is unlimited too).
    fetch_limit = (limit if limit > 0
                   else MAX_PER_SOURCE if MAX_PER_SOURCE > 0 else 25)
    papers: list[Paper] = []
    notes: list[str] = []
    seen: set[str] = set()
    for name in sources:
        try:
            if name == "openalex":
                found, note = _fetch_openalex(query, fetch_limit, fetch_json)
            elif name == "semantic_scholar":
                found, note = _fetch_semantic_scholar(
                    query, fetch_limit, fetch_json)
            elif name == "arxiv":
                found, note = _fetch_arxiv(query, fetch_limit, fetch_text)
            else:
                notes.append(f"{name}: unknown source — skipped.")
                continue
        except Exception as exc:  # noqa: BLE001 — a source never kills retrieval
            _log.warning("evidence source %s failed: %s", name, exc)
            notes.append(
                f"{_SOURCE_NAMES.get(name, name)}: unavailable — {exc}. "
                "No results invented.")
            continue
        notes.append(note)
        for paper in found:
            key = paper.id
            if key in seen:
                continue
            seen.add(key)
            papers.append(paper)
    papers.sort(key=lambda p: (p.citations or 0), reverse=True)
    return take(papers, limit), notes


# ── durable review store ──────────────────────────────────────────────────

class EvidenceReviewStore:
    """Durable evidence reviews: <home>/data/evidence_reviews.json.

    Atomic writes (temp file + replace). A review holds the question,
    the paper set, the screening decisions, the schema, the cited
    cells and the synthesis — so a review can be re-read, re-rendered
    and re-exported across restarts.
    """

    def __init__(self, path: str | Path = "") -> None:
        if path is None or (isinstance(path, str)
                            and not path.strip()):
            self.path = str(_default_home(None) / "data"
                            / REVIEWS_FILENAME)
        elif isinstance(path, (str, Path)):
            self.path = str(Path(str(path).strip()).expanduser())
        else:
            raise TypeError("path must be a string path")
        self._data: dict[str, Any] = {"reviews": {}}
        #: Why the on-disk store could not be read, when it
        #: exists but is corrupt.  Named and refused on save —
        #: the owner's bytes are never silently blanked and
        #: then overwritten by the next review.
        self.load_error = ""
        self._load()

    def _load(self) -> None:
        try:
            raw = Path(self.path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_error = f"could not read review store: {exc}"
            return
        try:
            data = json.loads(raw)
        except ValueError as exc:
            self.load_error = f"corrupt review store: {exc}"
            return
        if isinstance(data, dict) and isinstance(
                data.get("reviews"), dict):
            self._data = data
        else:
            self.load_error = ("corrupt review store: expected "
                               "{reviews: {...}}")

    def _save(self) -> None:
        if self.load_error:
            raise RuntimeError(
                f"{self.load_error} at {self.path} — refusing to "
                "overwrite it; move it aside to start fresh")
        path = Path(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique temp name: a fixed .tmp lets two concurrent
        # saves clobber each other's half-written file.
        tmp = path.with_name(
            f".{path.name}.{time.time_ns()}.tmp")
        try:
            tmp.write_text(json.dumps(self._data, indent=2),
                           encoding="utf-8")
            tmp.replace(path)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def save(self, review: dict[str, Any]) -> None:
        if not isinstance(review, dict):
            raise TypeError("review must be an object")
        review_id = review.get("id")
        if not isinstance(review_id, str) or not review_id.strip():
            raise ValueError("review needs a non-blank string id")
        if self.load_error:
            raise RuntimeError(
                f"{self.load_error} at {self.path} — refusing to "
                "overwrite it; move it aside to start fresh")
        self._data["reviews"][review_id] = review
        self._save()

    def get(self, review_id: str) -> dict[str, Any] | None:
        if not isinstance(review_id, str):
            return None
        review = self._data["reviews"].get(review_id)
        return review if isinstance(review, dict) else None

    def list(self) -> list[dict[str, Any]]:
        """Review metadata, newest first.  A junk stored row
        degrades itself, never the whole listing."""
        out: list[dict[str, Any]] = []
        for r in self._data["reviews"].values():
            if not isinstance(r, dict):
                continue
            created = r.get("created_at")
            included = _int_or_none(r.get("papers_included"))
            out.append({
                "id": _str_or_empty(r.get("id")),
                "question": _str_or_empty(r.get("question")),
                "created_at": (float(created) if isinstance(
                    created, (int, float))
                    and not isinstance(created, bool) else 0.0),
                "papers_included": (included if included is not None
                                    and included >= 0 else 0),
            })
        out.sort(key=lambda r: r["created_at"], reverse=True)
        return out

    def latest(self) -> dict[str, Any] | None:
        listed = self.list()
        if not listed:
            return None
        return self.get(listed[0]["id"])


def open_review_store(home: str | Path | None = None) -> EvidenceReviewStore:
    """Open (creating if needed) the durable review store."""
    return EvidenceReviewStore(_default_home(home) / "data" / REVIEWS_FILENAME)


# ── the question flow ─────────────────────────────────────────────────────

def answer_question(
        home: str | Path | None, question: str, *,
        schema: ExtractionSchema | None = None,
        criteria: Any = None, limit: int = DEFAULT_LIMIT,
        store: EvidenceReviewStore | None = None,
        fetch_json: Callable[..., Any] | None = None,
        fetch_text: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Retrieve → screen → extract → synthesise, durably recorded.

    Never raises on a dead network or an empty corpus: an unanswered
    question returns ok False with the reason named, and the empty
    review is still recorded so the miss is visible.
    """
    from .screening import InclusionCriteria, screen_papers

    if criteria is not None and not isinstance(
            criteria, InclusionCriteria):
        raise TypeError("criteria must be InclusionCriteria")

    question = _require_str(question, "question").strip()
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError(
            "limit must be an integer (0 = unlimited)")
    if schema is not None and not isinstance(
            schema, ExtractionSchema):
        raise TypeError("schema must be an ExtractionSchema")
    if fetch_json is not None and not callable(fetch_json):
        raise TypeError("fetch_json must be callable")
    if fetch_text is not None and not callable(fetch_text):
        raise TypeError("fetch_text must be callable")
    if not question:
        return {"ok": False, "question": question, "review_id": "",
                "papers_screened": 0, "papers_included": 0,
                "error": "give me a research question",
                "reply": "give me a research question — "
                         "/evidence <what does the evidence say about …?>"}
    store = store or open_review_store(home)
    papers, notes = retrieve_papers(
        question, limit=limit, fetch_json=fetch_json,
        fetch_text=fetch_text)
    review_id = ("ev" + hashlib.sha1(
        f"{question}|{time.time()}".encode()).hexdigest()[:10])
    if not papers:
        review = {"id": review_id, "question": question,
                  "query": question, "created_at": time.time(),
                  "papers": [], "papers_screened": 0,
                  "papers_included": 0, "decisions": [],
                  "schema": (schema or default_schema(question)).to_dict(),
                  "table": {"paper_set": {"id": review_id, "query": question,
                                          "papers": []},
                            "schema": (schema or default_schema(question)
                                       ).to_dict(), "cells": [],
                            "dropped_unverified": 0},
                  "synthesis": {"agreements": [], "disagreements": [],
                                "differing": [], "ranges": [],
                                "unanswered": ["everything"],
                                "summary": "no papers found"},
                  "sources": notes, "csv_path": ""}
        store.save(review)
        return {"ok": False, "question": question, "review_id": review_id,
                "papers_screened": 0, "papers_included": 0,
                "error": f"no papers found for “{question}” in the open "
                         f"corpus (OpenAlex, Semantic Scholar, arXiv)",
                "reply": (f"no papers found for “{question}” in the open "
                          f"corpus (OpenAlex, Semantic Scholar, arXiv) — "
                          f"nothing to extract from, so nothing invented. "
                          f"Try a broader question."),
                "table": review["table"], "synthesis": review["synthesis"],
                "sources": notes, "csv_path": ""}
    criteria = criteria if criteria is not None else InclusionCriteria()
    decisions = screen_papers(papers, criteria)
    included_ids = {d.paper_id for d in decisions
                    if d.decision == "include"}
    included = [p for p in papers if p.id in included_ids]
    schema = schema or default_schema(question)
    cells: list[Cell] = []
    for paper in included:
        cells.extend(extract_cells(paper, schema, question=question))
    paper_set = PaperSet(id=review_id, query=question, papers=included)
    table = EvidenceTable(paper_set=paper_set, schema=schema, cells=cells)
    synthesis = synthesize(table, question)
    home_path = _default_home(home)
    csv_path = export_csv(
        table, home_path / TABLE_DIRNAME / f"{review_id}.csv")
    review = {"id": review_id, "question": question, "query": question,
              "created_at": time.time(),
              "papers": [p.to_dict() for p in included],
              "papers_screened": len(papers),
              "papers_included": len(included),
              "decisions": [d.to_dict() for d in decisions],
              "schema": schema.to_dict(),
              "table": table.to_dict(), "synthesis": synthesis,
              "sources": notes, "csv_path": csv_path}
    store.save(review)
    answer = {"ok": True, "question": question, "review_id": review_id,
              "papers_screened": len(papers),
              "papers_included": len(included),
              "table": table.to_dict(), "synthesis": synthesis,
              "sources": notes, "csv_path": csv_path}
    answer["reply"] = format_evidence_reply(answer)
    return answer


def format_evidence_reply(answer: dict[str, Any]) -> str:
    """Render an answer (or a stored review) as plain chat text.
    A stored review with junk fields renders what is sound —
    it never crashes the chat surface re-reading it."""
    if not isinstance(answer, dict):
        return "no answer"
    if not answer.get("ok", True):
        return (_str_or_empty(answer.get("reply"))
                or _str_or_empty(answer.get("error")) or "no answer")
    table_data = answer.get("table") or {}
    table = table_data if isinstance(table_data, EvidenceTable) \
        else EvidenceTable.from_dict(table_data)
    synthesis = answer.get("synthesis")
    synthesis = synthesis if isinstance(synthesis, dict) else {}
    lines = [
        f"Evidence on “{answer.get('question', '')}” — "
        f"{answer.get('papers_included', 0)} of "
        f"{answer.get('papers_screened', 0)} papers included.",
    ]
    raw_sources = answer.get("sources")
    sources = [s for s in raw_sources if isinstance(s, str)] \
        if isinstance(raw_sources, list) else []
    if sources:
        lines.append("Sources: " + "; ".join(sources) + ".")
    by_paper: dict[str, dict[str, Cell]] = {}
    for cell in table.cells:
        by_paper.setdefault(cell.paper_id, {})[cell.column] = cell
    for idx, paper in enumerate(table.paper_set.papers, 1):
        year = paper.year if paper.year is not None else "n.d."
        lines.append(
            f"[{idx}] {paper.title} ({year}, "
            f"{paper.source}"
            # 0 citations is a real count, named like any other.
            + (f", {paper.citations} citations"
               if paper.citations is not None else "")
            + (f", {paper.url}" if paper.url else "") + ")")
        cells = by_paper.get(paper.id, {})
        for column in table.schema.columns:
            cell = cells.get(column.name)
            if cell is None:
                lines.append(f"    {column.name}: — (not stated)")
            elif column.value_type == "yes_no":
                lines.append(
                    f"    {column.name}: {cell.value} — “{cell.quote}”")
            else:
                lines.append(f"    {column.name}: “{cell.quote}”")
    lines.append("Synthesis — "
                 + _str_or_empty(synthesis.get("summary")) + ".")
    disagreements = synthesis.get("disagreements")
    for item in disagreements if isinstance(
            disagreements, list) else []:
        if not isinstance(item, dict) or not item.get("column"):
            continue
        values = item.get("values")
        lines.append(
            f"  Disagrees on {item['column']}: "
            + " vs ".join(str(v) for v in values
                          if isinstance(v, str))
            + ".")
    unanswered = synthesis.get("unanswered")
    for name in unanswered if isinstance(unanswered, list) else []:
        if isinstance(name, str):
            lines.append(f"  Still unanswered: {name}.")
    csv_path = answer.get("csv_path")
    if isinstance(csv_path, str) and csv_path:
        lines.append(f"Extraction table saved to {csv_path}.")
    lines.append("Corpus: open scholarly sources only (OpenAlex, "
                 "Semantic Scholar, arXiv). Every cell quotes its paper — "
                 "no paper, no claim.")
    return "\n".join(lines)
