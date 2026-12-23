"""Ingestion chunking — the retrieval department's missing specialist.

The spine embeds/searches whole documents and the durable index
stores them as given; until now nothing split a long document into
retrievable passages, so a 200-page manual was one diluted vector
and one keyword bag.  This specialist owns that stage of the
pipeline:

- **Structure-aware splitting** — paragraphs first, then sentences,
  then a hard character window only for a single over-long unit.
  Chunks never split a sentence that fits, and every chunk is an
  exact substring of the source (``text[start:end] == chunk.text``)
  so offsets stay auditable for citation/highlighting.
- **Overlap** — neighbouring chunks share a bounded tail so a fact
  straddling a boundary is retrievable from either side.
- **Provenance** — chunk documents carry ``parent_id``,
  ``chunk_index``, ``chunk_count`` and source offsets, and inherit
  the parent document's metadata; the parent id is recoverable from
  any hit (``<parent>#<n>``).
- **Owner-unlimited sizing** — ``max_chars`` / ``overlap_chars`` are
  parameters (``0`` = no bound: one chunk, whole document); nothing
  is capped by profile, only lane width adapts for batch work.
- **Parallel batch** — :func:`chunk_documents` runs on the
  department lanes (per-document order preserved, one bad document
  isolated and reported, never sinking the batch) and records
  true-label department learning, fail-open.

Standalone: pure standard library; ``python -m
nomorals.retrieval.chunking`` runs a self-check demo.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

_log = logging.getLogger(__name__)

__all__ = [
    "Chunk",
    "ChunkingError",
    "chunk_text",
    "chunk_document",
    "chunk_documents",
    "parent_id_of",
    "main",
]

#: Default passage size: large enough for context, small enough that
#: one passage is about one thing.  A default, never a cap.
DEFAULT_MAX_CHARS = 1200
DEFAULT_OVERLAP_CHARS = 150

_PARAGRAPH_RE = re.compile(r"\n\s*\n")
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+(?=[A-Z0-9\"'(\[])")


class ChunkingError(ValueError):
    """A document cannot be chunked (bad shape, impossible bounds)."""


@dataclass(frozen=True)
class Chunk:
    """One retrievable passage with exact source provenance."""

    text: str
    start: int
    end: int
    index: int = 0
    parent_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        """Stable chunk id: ``<parent>#<index>`` (or bare index)."""
        return f"{self.parent_id}#{self.index}" if self.parent_id \
            else f"chunk#{self.index}"

    def to_dict(self) -> dict[str, Any]:
        """Index-ready document dict (id/text + provenance fields)."""
        out = dict(self.metadata)
        out.update({
            "id": self.id,
            "text": self.text,
            "parent_id": self.parent_id,
            "chunk_index": self.index,
            "chunk_start": self.start,
            "chunk_end": self.end,
        })
        return out


def parent_id_of(chunk_id: str) -> str:
    """Parent document id for a chunk id (itself if not a chunk id)."""
    head, sep, tail = str(chunk_id or "").rpartition("#")
    return head if sep and tail.isdigit() and head else str(chunk_id or "")


def _units(text: str) -> list[tuple[int, int]]:
    """(start, end) spans of paragraphs, sentences inside long ones.

    Spans are exact substrings (whitespace-trimmed at the edges only)
    so chunk offsets always slice the original text.
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    for match in _PARAGRAPH_RE.finditer(text):
        spans.append((pos, match.start()))
        pos = match.end()
    spans.append((pos, len(text)))
    units: list[tuple[int, int]] = []
    for start, end in spans:
        seg = text[start:end]
        if not seg.strip():
            continue
        # Sentence-split every paragraph; packing re-joins them, so
        # short paragraphs stay whole and long ones break cleanly.
        cursor = start
        for sent in _SENTENCE_RE.finditer(seg):
            cut = start + sent.start()
            units.append((cursor, cut))
            cursor = start + sent.end()
        units.append((cursor, end))
    trimmed: list[tuple[int, int]] = []
    for start, end in units:
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            trimmed.append((start, end))
    return trimmed


def chunk_text(text: str, *, max_chars: int = DEFAULT_MAX_CHARS,
               overlap_chars: int = DEFAULT_OVERLAP_CHARS,
               parent_id: str = "",
               metadata: dict[str, Any] | None = None) -> list[Chunk]:
    """Split ``text`` into provenance-carrying passages.

    ``max_chars <= 0`` means unbounded (one chunk).  Overlap is
    clamped below ``max_chars`` so packing always makes progress.
    Empty/whitespace text yields no chunks (honest absence, the
    caller decides whether that is an error).
    """
    if not isinstance(text, str):
        raise ChunkingError(
            f"text must be a string, got {type(text).__name__}")
    if not text.strip():
        return []
    meta = dict(metadata or {})
    if max_chars is None or int(max_chars) <= 0:
        start = len(text) - len(text.lstrip())
        end = len(text.rstrip())
        return [Chunk(text=text[start:end], start=start, end=end,
                      index=0, parent_id=parent_id, metadata=meta)]
    limit = int(max_chars)
    overlap = max(0, min(int(overlap_chars or 0), limit - 1)) \
        if limit > 1 else 0
    units = _units(text)
    # Hard-split any single unit longer than the limit (a wall of
    # text with no sentence breaks) at word boundaries where possible.
    pieces: list[tuple[int, int]] = []
    for start, end in units:
        while end - start > limit:
            cut = text.rfind(" ", start + limit // 2, start + limit)
            if cut <= start:
                cut = start + limit
            pieces.append((start, cut))
            start = cut
            while start < end and text[start].isspace():
                start += 1
        if start < end:
            pieces.append((start, end))
    # Greedy packing: whole units per chunk, overlap from the tail.
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(pieces):
        start, end = pieces[i]
        j = i
        while j + 1 < len(pieces) \
                and pieces[j + 1][1] - start <= limit:
            j += 1
            end = pieces[j][1]
        spans.append((start, end))
        if j + 1 >= len(pieces):
            break
        if overlap:
            # Next chunk re-includes trailing units up to the overlap
            # budget, but always advances at least one unit.
            k = j
            while k > i and end - pieces[k][0] <= overlap:
                k -= 1
            i = max(i + 1, k + 1)
        else:
            i = j + 1
    return [Chunk(text=text[start:end], start=start, end=end,
                  index=n, parent_id=parent_id, metadata=dict(meta))
            for n, (start, end) in enumerate(spans)]


def chunk_document(doc: dict[str, Any], *,
                   max_chars: int = DEFAULT_MAX_CHARS,
                   overlap_chars: int = DEFAULT_OVERLAP_CHARS,
                   ) -> list[dict[str, Any]]:
    """One index document -> chunk documents (metadata inherited).

    A document that fits stays a single chunk keeping its own id
    shape (``<id>#0``) so chunked and unchunked corpora share one
    provenance grammar.  Bad shape raises :class:`ChunkingError`.
    """
    if not isinstance(doc, dict):
        raise ChunkingError(
            f"document must be a mapping, got {type(doc).__name__}")
    doc_id = str(doc.get("id") or "").strip()
    text = doc.get("text")
    if not doc_id:
        raise ChunkingError("document needs an id to chunk")
    if not isinstance(text, str) or not text.strip():
        raise ChunkingError(f"document {doc_id!r} needs text to chunk")
    meta = {k: v for k, v in doc.items() if k not in ("id", "text")}
    chunks = chunk_text(text, max_chars=max_chars,
                        overlap_chars=overlap_chars,
                        parent_id=doc_id, metadata=meta)
    out = []
    for chunk in chunks:
        row = chunk.to_dict()
        row["chunk_count"] = len(chunks)
        out.append(row)
    return out


def chunk_documents(docs: Iterable[dict[str, Any]], *,
                    max_chars: int = DEFAULT_MAX_CHARS,
                    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
                    workers: int | None = None,
                    ) -> dict[str, Any]:
    """Chunk many documents on department lanes, order preserved.

    Returns ``{"ok", "documents", "chunks", "errors"}`` — one bad
    document is isolated into ``errors`` with its input index; the
    rest still chunk (recovery).  Outcomes record into department
    learning under true labels, fail-open.
    """
    seq = list(docs)
    started = time.perf_counter()
    from .department import parallel_map

    results = parallel_map(
        lambda d: chunk_document(d, max_chars=max_chars,
                                 overlap_chars=overlap_chars),
        seq, workers=workers, capture_errors=True)
    documents: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for i, result in enumerate(results):
        if isinstance(result, list):
            documents.extend(result)
        else:
            errors.append({"index": i,
                           "error": (result or {}).get("error", "?")})
    ok = not errors
    try:
        from .department import record_outcome

        record_outcome(
            "chunk_documents", ok,
            detail=f"{len(seq)} docs -> {len(documents)} chunks, "
                   f"{len(errors)} isolated",
            latency_ms=(time.perf_counter() - started) * 1000,
            status=None if ok else "errored")
    except Exception:  # noqa: BLE001 — learning never breaks work
        _log.debug("chunking learning record unavailable", exc_info=True)
    return {"ok": ok, "documents": documents,
            "chunks": len(documents), "total": len(seq),
            "errors": errors}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone self-check: offsets exact, overlap, provenance."""
    import json

    text = ("Retrieval splits long documents into passages. "
            "Each passage keeps its source offsets.\n\n"
            "Overlap keeps boundary facts findable. "
            "Provenance names the parent document.")
    chunks = chunk_text(text, max_chars=80, overlap_chars=30,
                        parent_id="demo")
    ok = bool(chunks) and all(
        text[c.start:c.end] == c.text for c in chunks) \
        and all(parent_id_of(c.id) == "demo" for c in chunks)
    print(json.dumps({"ok": ok, "chunks": len(chunks),
                      "ids": [c.id for c in chunks]}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
