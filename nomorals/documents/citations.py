"""Citation verification — do a document's citations check out?

Extracts every in-text citation (numeric ``[12]``, author-year
``(Smith, 2020)`` / ``Smith (2020)``, markdown footnotes ``[^1]``)
and every bibliography entry (``References`` / ``Bibliography`` /
``Works Cited`` / ``Sources`` section), then cross-checks them:

* a citation with no matching bibliography entry (unmatched),
* a bibliography entry nothing cites (uncited),
* a DOI that fails the DOI shape, or a URL that fails the URL shape.

Verification is offline and shape-based: it proves the citation
*exists and is well-formed*, not that the cited work says what the
document claims — that needs the source in hand, and the report says
so. A missing bibliography section is reported honestly (``ok`` is
False, ``error`` names it) instead of scoring an empty document 100.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from .errors import DocumentError
from .model import Document, Section

__all__ = [
    "Citation",
    "BibliographyEntry",
    "CitationReport",
    "verify_citations",
    "format_citation_reply",
]

#: ``[12]``, ``[12-15]``, ``[12, 14]`` (not ``[see p. 3]``).
_NUMERIC_RE = re.compile(r"\[(\d{1,4}(?:\s*[-,]\s*\d{1,4})*)\]")
#: ``(Smith, 2020)``, ``(Smith & Jones, 2020a)``, ``(Smith et al., 1999)``.
_AUTHORYEAR_PAREN_RE = re.compile(
    r"\(([A-Z][A-Za-z'’\-]+(?:\s+(?:&|and)\s+[A-Z][A-Za-z'’\-]+)?"
    r"(?:\s+et al\.)?),\s*(\d{4}[a-z]?)\)")
#: ``Smith (2020)`` narrative form.
_AUTHORYEAR_NARRATIVE_RE = re.compile(
    r"([A-Z][A-Za-z'’\-]+(?:\s+et al\.)?)\s*\((\d{4}[a-z]?)\)")
#: Markdown footnotes ``[^1]`` / ``[^note]``.
_FOOTNOTE_RE = re.compile(r"\[\^([^\]]+)\]")
#: A section that holds the bibliography.
_BIB_HEADING_RE = re.compile(
    r"^\s*(references|bibliography|works cited|works consulted|sources)"
    r"\b", re.IGNORECASE)
#: Loose DOI-looking token — anything shaped ``10.<digits>/…`` is a
#: DOI *candidate*; :func:`_doi_wellformed` then judges it, so a
#: malformed DOI (``10.12/x`` — registrant too short) is flagged
#: instead of silently not being a DOI at all.
_DOI_LIKE_RE = re.compile(r"\b10\.\d+/[^\s\"'<>]+", re.IGNORECASE)
#: Any URL-looking token.
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
#: Leading ``[12]`` / ``12.`` / ``12)`` on a bibliography line.
_ENTRY_NUM_RE = re.compile(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)])\s+")
#: Leading ``Smith, J. (2020)`` / ``Smith (2020)`` on a bibliography line.
_ENTRY_AUTHORYEAR_RE = re.compile(
    r"^\s*([A-Z][A-Za-z'’\-]+)(?:,|\s+et al\.|\s*\()\s*"
    r"(?:[^()]*\()?(\d{4}[a-z]?)\)?")

_UNMATCHED_DEDUCTION = 15
_UNCITED_DEDUCTION = 10
_MALFORMED_DEDUCTION = 5


@dataclass
class Citation:
    """One in-text citation."""

    marker: str = ""
    style: str = ""  # numeric | author-year | footnote
    key: str = ""  # normalized: "12" or "smith2020" or "note"
    section: str = ""
    offset: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"marker": self.marker, "style": self.style,
                "key": self.key, "section": self.section,
                "offset": self.offset}


@dataclass
class BibliographyEntry:
    """One bibliography entry."""

    key: str = ""
    raw: str = ""
    doi: str = ""
    urls: list[str] = field(default_factory=list)
    #: Every normalized key this entry answers to — a numbered entry
    #: also answers to its author-year key (``[2] Smith, J. (2020)…``
    #: is citable as both ``[2]`` and ``(Smith, 2020)``).
    keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "raw": self.raw, "doi": self.doi,
                "urls": list(self.urls), "keys": list(self.keys)}


@dataclass
class CitationReport:
    """The verdict of :func:`verify_citations`."""

    ok: bool = False
    error: str = ""
    score: int = 0
    citations: list[Citation] = field(default_factory=list)
    entries: list[BibliographyEntry] = field(default_factory=list)
    unmatched_citations: list[Citation] = field(default_factory=list)
    uncited_entries: list[BibliographyEntry] = field(default_factory=list)
    malformed_dois: list[str] = field(default_factory=list)
    malformed_urls: list[str] = field(default_factory=list)
    #: What verification cannot prove (offline, shape-based).
    limits: str = ("Offline shape check only: it proves each citation "
                   "exists in the bibliography and is well-formed, not "
                   "that the cited work supports the claim.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "error": self.error, "score": self.score,
            "citations": [c.to_dict() for c in self.citations],
            "entries": [e.to_dict() for e in self.entries],
            "unmatched_citations": [c.to_dict()
                                    for c in self.unmatched_citations],
            "uncited_entries": [e.to_dict()
                                for e in self.uncited_entries],
            "malformed_dois": list(self.malformed_dois),
            "malformed_urls": list(self.malformed_urls),
            "limits": self.limits,
        }


def _numeric_keys(marker: str) -> list[str]:
    """Expand ``12``, ``12-15``, ``12, 14`` into individual keys."""
    keys: list[str] = []
    for part in marker.split(","):
        part = part.strip()
        if "-" in part:
            try:
                start, end = (int(p) for p in part.split("-", 1))
            except ValueError:
                continue
            if start > end or end - start > 500:
                continue
            keys.extend(str(n) for n in range(start, end + 1))
        elif part.isdigit():
            keys.append(str(int(part)))
    return keys


def _authoryear_key(author: str, year: str) -> str:
    return f"{author.strip().lower().replace(' ', '')}{year.strip().lower()}"


def _extract_citations(sections: list[Section]) -> list[Citation]:
    citations: list[Citation] = []
    offset = 0
    for section in sections:
        heading = section.heading or ""
        # The bibliography lists entries; its ``[1]``/``(2020)`` leads
        # are entries, not citations — never count them as citations.
        if _BIB_HEADING_RE.match(heading):
            offset += len(section.text or "") + 1
            continue
        for text in (heading, section.text):
            if not text:
                continue
            for match in _NUMERIC_RE.finditer(text):
                for key in _numeric_keys(match.group(1)):
                    citations.append(Citation(
                        marker=match.group(0), style="numeric", key=key,
                        section=heading, offset=offset + match.start()))
            for match in _AUTHORYEAR_PAREN_RE.finditer(text):
                citations.append(Citation(
                    marker=match.group(0), style="author-year",
                    key=_authoryear_key(match.group(1), match.group(2)),
                    section=heading, offset=offset + match.start()))
            for match in _AUTHORYEAR_NARRATIVE_RE.finditer(text):
                citations.append(Citation(
                    marker=match.group(0), style="author-year",
                    key=_authoryear_key(match.group(1), match.group(2)),
                    section=heading, offset=offset + match.start()))
            for match in _FOOTNOTE_RE.finditer(text):
                citations.append(Citation(
                    marker=match.group(0), style="footnote",
                    key=match.group(1).strip().lower(),
                    section=heading, offset=offset + match.start()))
            offset += len(text) + 1
    # De-duplicate identical (style, key, section) hits from heading+text
    # overlap while keeping first-seen order.
    seen: set[tuple[str, str, str]] = set()
    unique: list[Citation] = []
    for citation in citations:
        sig = (citation.style, citation.key, citation.section)
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(citation)
    return unique


def _split_bibliography(text: str) -> list[str]:
    """One entry per line-group: a new entry starts at a line beginning
    with ``[n]``, ``n.`` or an author-year lead; continuation lines
    (wrapped entries) join the previous entry."""
    entries: list[str] = []
    current = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        starts = bool(_ENTRY_NUM_RE.match(line)
                      or _ENTRY_AUTHORYEAR_RE.match(line))
        if starts and current:
            entries.append(current.strip())
            current = line
        elif current:
            current += " " + line
        else:
            current = line
    if current:
        entries.append(current.strip())
    return entries


def _entry_keys(raw: str) -> list[str]:
    """Every normalized key an entry answers to: its number (``[2]``)
    and/or its author-year (``Smith, J. (2020)`` → ``smith2020``)."""
    keys: list[str] = []
    rest = raw
    num = _ENTRY_NUM_RE.match(raw)
    if num:
        keys.append(str(int(num.group(1) or num.group(2))))
        rest = raw[num.end():]
    ay = _ENTRY_AUTHORYEAR_RE.match(rest)
    if ay:
        key = _authoryear_key(ay.group(1), ay.group(2))
        if key not in keys:
            keys.append(key)
    return keys


def _extract_entries(sections: list[Section]) -> list[BibliographyEntry]:
    entries: list[BibliographyEntry] = []
    for section in sections:
        if not _BIB_HEADING_RE.match(section.heading or ""):
            continue
        for raw in _split_bibliography(section.text or ""):
            doi_match = _DOI_LIKE_RE.search(raw)
            keys = _entry_keys(raw)
            entries.append(BibliographyEntry(
                key=keys[0] if keys else "", raw=raw,
                doi=doi_match.group(0) if doi_match else "",
                urls=_URL_RE.findall(raw), keys=keys))
    return entries


def _doi_wellformed(doi: str) -> bool:
    """DOI shape: ``10.<4-9 digits>/<suffix>`` with no spaces or
    trailing punctuation-only suffix."""
    candidate = doi.rstrip(".,;)]")
    return bool(re.fullmatch(r"10\.\d{4,9}/\S+", candidate))


def _url_wellformed(url: str) -> bool:
    candidate = url.rstrip(".,;)]")
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return False
    return bool(parsed.scheme in ("http", "https") and parsed.netloc
                and "." in parsed.netloc)


def verify_citations(doc: Document | str) -> CitationReport:
    """Verify the citations of a parsed :class:`Document` (or raw
    text, treated as one untitled section).

    Never raises on bad input — a document with no bibliography
    section reports ``ok=False`` with ``error`` naming it.
    """
    if isinstance(doc, Document):
        sections = list(doc.sections)
        if doc.title:
            sections = [Section(level=1, heading=doc.title, text="")] \
                + sections
    elif isinstance(doc, str):
        if not doc.strip():
            return CitationReport(ok=False, score=0,
                                  error="empty text: nothing to verify")
        sections = [Section(level=1, heading="", text=doc)]
    else:
        raise DocumentError("verify_citations needs a Document or str",
                            kind="invalid_argument")
    citations = _extract_citations(sections)
    entries = _extract_entries(sections)
    if not entries:
        return CitationReport(
            ok=False, score=0, citations=citations, entries=[],
            error="no References/Bibliography/Works Cited section found — "
                  "citations cannot be checked without one")
    entry_keys = {key for entry in entries for key in entry.keys}
    cited_keys = {c.key for c in citations}
    unmatched = [c for c in citations if c.key not in entry_keys]
    uncited = [e for e in entries
               if e.keys and not (set(e.keys) & cited_keys)]
    malformed_dois: list[str] = []
    malformed_urls: list[str] = []
    for entry in entries:
        if entry.doi and not _doi_wellformed(entry.doi):
            malformed_dois.append(entry.doi.rstrip(".,;)]"))
        for url in entry.urls:
            if not _url_wellformed(url):
                malformed_urls.append(url.rstrip(".,;)]"))
    score = 100
    score -= _UNMATCHED_DEDUCTION * len(unmatched)
    score -= _UNCITED_DEDUCTION * len(uncited)
    score -= _MALFORMED_DEDUCTION * (len(malformed_dois)
                                     + len(malformed_urls))
    score = max(0, score)
    ok = not unmatched and not uncited and not malformed_dois \
        and not malformed_urls
    return CitationReport(
        ok=ok, score=score, citations=citations, entries=entries,
        unmatched_citations=unmatched, uncited_entries=uncited,
        malformed_dois=malformed_dois, malformed_urls=malformed_urls)


def format_citation_reply(report: CitationReport) -> str:
    """Plain-language reply for a :class:`CitationReport`."""
    if report.error:
        lines = [f"Citation check failed: {report.error}"]
        if report.citations:
            lines.append(f"Found {len(report.citations)} in-text "
                         f"citation(s) with nowhere to check them against.")
        lines.append(report.limits)
        return "\n".join(lines)
    verdict = "all citations check out" if report.ok \
        else "citations need attention"
    lines = [f"Citations: {verdict} "
             f"({report.score}/100 — {len(report.citations)} citation(s), "
             f"{len(report.entries)} bibliography entries)."]
    for citation in report.unmatched_citations:
        lines.append(f"  • {citation.marker!r} ({citation.style}) in "
                     f"{citation.section or 'the text'} has no "
                     f"bibliography entry.")
    for entry in report.uncited_entries:
        lines.append(f"  • Bibliography entry {entry.key or '?'} is never "
                     f"cited: {entry.raw[:80]}")
    for doi in report.malformed_dois:
        lines.append(f"  • Malformed DOI: {doi}")
    for url in report.malformed_urls:
        lines.append(f"  • Malformed URL: {url}")
    lines.append(report.limits)
    return "\n".join(lines)
