"""Citation verification — do a document's citations check out?

Extracts every in-text citation (numeric ``[12]``, author-year
``(Smith, 2020)`` / ``Smith (2020)``, markdown footnotes ``[^1]``)
and every bibliography entry (``References`` / ``Bibliography`` /
``Works Cited`` / ``Sources`` section, plus markdown footnote
definitions ``[^key]: ...``, which are entries keyed to their
reference marker), then cross-checks them:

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
#: A footnote *definition* line: ``[^key]: definition text``.
_FOOTNOTE_DEF_RE = re.compile(r"^\s*\[\^([^\]]+)\]:\s*(.*)$")
#: Words/phrases that mark a sentence as *talking about a source*
#: rather than narrating prose: a bare ``Name (Year)`` only counts as
#: a citation when it resolves to the bibliography or sits in such a
#: sentence (see :func:`_in_citation_context`). The parenthetical
#: form ``(Smith, 2020)`` is a strong enough shape on its own and is
#: not gated.
_CITATION_CUE_RE = re.compile(
    r"(?:\baccording to\b|\bas (?:shown|described|noted|discussed|"
    r"reported|argued|demonstrated|established)\b|\bsee\b|\bcf\.|"
    r"\be\.g\.|\bfor example\b|\bcited (?:in|by)\b|"
    r"\b(?:argues?|argued|shows?|showed|shown|finds?|found|reports?|"
    r"reported|claims?|claimed|notes?|noted|suggests?|suggested|"
    r"demonstrates?|demonstrated|concludes?|concluded|observes?|"
    r"observed|states?|stated|proposes?|proposed|describes?|described|"
    r"discusses?|discussed|reviews?|reviewed|presents?|presented|"
    r"establishes?|established|writes?|wrote)\b)",
    re.IGNORECASE)
#: Sentence boundaries for :func:`_sentence_spans`.
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s|$)|\n+")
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


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` spans of the sentences in ``text``
    (newline- and terminal-punctuation-delimited)."""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(text):
        spans.append((start, match.end()))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    elif not spans:
        spans.append((0, len(text)))
    return spans


def _in_citation_context(text: str, match: re.Match[str]) -> bool:
    """Does the sentence holding ``match`` talk about a source?

    True when the sentence carries a citation cue (``according to``,
    ``see``, a citing verb such as ``argues``/``shows``/``found``) or
    another citation marker (numeric, parenthetical author-year, or
    footnote). A bare ``Name (Year)`` in a sentence with neither is
    ordinary prose — ``Mars (2020)`` as a mission date, ``Smith
    (2020) retired`` — not a citation.
    """
    for start, end in _sentence_spans(text):
        if not start <= match.start() < end:
            continue
        sentence = text[start:end]
        if _CITATION_CUE_RE.search(sentence):
            return True
        rest = sentence[:match.start() - start] \
            + sentence[match.end() - start:]
        return bool(_NUMERIC_RE.search(rest)
                    or _AUTHORYEAR_PAREN_RE.search(rest)
                    or _FOOTNOTE_RE.search(rest))
    return False


def _strip_footnote_definitions(text: str) -> str:
    """Blank out footnote-definition lines (same length, so offsets
    hold): a definition's own ``[^key]`` is not a citation."""
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        if _FOOTNOTE_DEF_RE.match(stripped):
            lines.append(" " * len(stripped) + line[len(stripped):])
        else:
            lines.append(line)
    return "".join(lines)


def _extract_citations(sections: list[Section],
                       entry_keys: set[str] | None = None) -> list[Citation]:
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
            # A footnote definition's own ``[^key]`` is not a
            # citation; mask definition lines before scanning.
            scan = _strip_footnote_definitions(text) \
                if text is section.text else text
            for match in _NUMERIC_RE.finditer(scan):
                for key in _numeric_keys(match.group(1)):
                    citations.append(Citation(
                        marker=match.group(0), style="numeric", key=key,
                        section=heading, offset=offset + match.start()))
            for match in _AUTHORYEAR_PAREN_RE.finditer(scan):
                citations.append(Citation(
                    marker=match.group(0), style="author-year",
                    key=_authoryear_key(match.group(1), match.group(2)),
                    section=heading, offset=offset + match.start()))
            for match in _AUTHORYEAR_NARRATIVE_RE.finditer(scan):
                key = _authoryear_key(match.group(1), match.group(2))
                # Narrative ``Name (Year)`` is ambiguous in prose:
                # it only counts when it resolves to the bibliography
                # or sits in citation context (a cue, or another
                # citation in the same sentence).
                if entry_keys is not None and key in entry_keys:
                    pass
                elif _in_citation_context(scan, match):
                    pass
                else:
                    continue
                citations.append(Citation(
                    marker=match.group(0), style="author-year",
                    key=key, section=heading,
                    offset=offset + match.start()))
            for match in _FOOTNOTE_RE.finditer(scan):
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
        if _FOOTNOTE_DEF_RE.match(line):
            # A footnote definition is its own keyed entry (see
            # _extract_footnote_definitions), not a bibliography line.
            if current:
                entries.append(current.strip())
                current = ""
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


def _extract_footnote_definitions(
        sections: list[Section]) -> list[BibliographyEntry]:
    """Footnote definitions, keyed to their reference markers.

    A ``[^key]: ...`` line anywhere in the document (usually at the
    end, often with no ``References`` heading at all) is a
    bibliography entry answering to ``key`` — so ``[^key]`` in the
    text resolves to it, and a definition nothing cites is reported
    uncited instead of being invisible. Continuation lines (up to the
    next blank line, definition, or bibliography-entry lead) join the
    definition.
    """
    entries: list[BibliographyEntry] = []
    for section in sections:
        current_key: str | None = None
        current_parts: list[str] = []

        def flush() -> None:
            nonlocal current_key, current_parts
            if current_key is not None:
                raw = " ".join(p for p in current_parts if p).strip()
                doi_match = _DOI_LIKE_RE.search(raw)
                entries.append(BibliographyEntry(
                    key=current_key, raw=raw,
                    doi=doi_match.group(0) if doi_match else "",
                    urls=_URL_RE.findall(raw), keys=[current_key]))
            current_key = None
            current_parts = []

        for raw_line in (section.text or "").splitlines():
            line = raw_line.strip()
            def_match = _FOOTNOTE_DEF_RE.match(line)
            if def_match:
                flush()
                current_key = def_match.group(1).strip().lower()
                current_parts = [def_match.group(2).strip()]
            elif current_key is not None:
                if not line:
                    flush()
                elif (_ENTRY_NUM_RE.match(line)
                        or _ENTRY_AUTHORYEAR_RE.match(line)):
                    # A bibliography entry lead ends the definition;
                    # the line itself belongs to the bibliography.
                    flush()
                else:
                    current_parts.append(line)
        flush()
    return entries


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
    # Footnote definitions are entries too, keyed to their markers —
    # a footnote-only document has a bibliography to check against.
    entries.extend(_extract_footnote_definitions(sections))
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
    entries = _extract_entries(sections)
    if not entries:
        # Narrative ``Name (Year)`` is only a citation when it
        # resolves to an entry or sits in citation context, so
        # citations are extracted against the entry keys.
        citations = _extract_citations(sections)
        return CitationReport(
            ok=False, score=0, citations=citations, entries=[],
            error="no References/Bibliography/Works Cited section or "
                  "footnote definitions found — citations cannot be "
                  "checked without one")
    entry_keys = {key for entry in entries for key in entry.keys}
    citations = _extract_citations(sections, entry_keys=entry_keys)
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
