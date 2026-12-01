"""Open a document that arrived as a chat attachment (gapfix191).

The adapters already download attachments at arrival (WhatsApp bridge,
Telegram userbot / Bot API), so by the time the runtime sees the message
the bytes sit on local disk as a ``MediaRef``. This module is the only
place that turns such a ref into a parsed document:

* :func:`is_document_media` — is this media item a document at all
  (kind ``"document"`` / ``"file"``, or a MIME / extension the document
  engine parses), as opposed to image / audio / video / voice, which
  keep their own paths.
* :func:`open_chat_document` — no size limit, format detection and
  parsing through the real ``read_document`` engine (never a second
  reader), plus the existing OCR verb for a text-less PDF. Never writes
  the file to a user-visible path. Every failure raises
  :class:`ChatDocumentError` with an honest, user-facing reason.
* :func:`digest_document` — the deterministic digest: what the document
  IS, what it says (extractive summary), what matters (outline). The
  solid part the no-model reply serves, and the note the brain digests
  from when a model IS up. Never a raw dump.

The user's files are his: a chat attachment is read only to answer him
in that chat. Nothing is uploaded anywhere else.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from ...documents import errors as _doc_errors
from ...documents.expose import (
    detect_document_format,
    read_document,
    summarize_document,
)
from ...documents.model import Document, full_text

__all__ = [
    "OPEN_DOCUMENT_NOTE_CHARS",
    "OPEN_DOCUMENT_STORE_CHARS",
    "ChatDocumentError",
    "OpenedDocument",
    "is_document_media",
    "open_chat_document",
    "digest_document",
    "document_note_from_dict",
]

#: No size limit on a chat attachment (owner order, 2026-12-01: "No
#: mb limits"). She opens whatever arrives, however big. The bounded
#: excerpt/store below are context bounds for the brain, not open
#: limits — a huge document still opens, she just answers from a
#: bounded slice of it. If the box itself cannot hold the file the
#: open fails honestly (see open_chat_document), never by a limit.

#: Bounded excerpt of the parsed text fed to the brain per turn.
OPEN_DOCUMENT_NOTE_CHARS = 12_000

#: Bounded full text kept per open document (follow-up questions).
OPEN_DOCUMENT_STORE_CHARS = 200_000

#: Kinds that are documents on at least one surface. Telegram's Bot API
#: sends ``"document"``; its userbot collapses docx/pdf to ``"file"``
#: (``_kind_for_mime``); the WhatsApp bridge sends its own kind.
_DOCUMENT_KINDS = frozenset({"document", "file"})

#: Kinds with their own path — never documents, whatever the MIME says.
_NON_DOCUMENT_KINDS = frozenset({
    "image", "photo", "video", "video_note", "audio", "voice",
    "sticker", "animation", "gif",
})

#: Extensions the document engine parses (from ``parsers._EXTENSIONS``).
_DOCUMENT_EXTENSIONS = frozenset({
    ".docx", ".pdf", ".txt", ".md", ".markdown", ".xlsx", ".xls",
    ".csv", ".tsv", ".pptx", ".odt", ".ods", ".rtf", ".epub",
    ".html", ".htm", ".json", ".xml",
})

#: MIME types the document engine parses.
_DOCUMENT_MIMES = frozenset({
    "application/pdf",
    "application/vnd.openxmlformats-officedocument"
    ".wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument"
    ".spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument"
    ".presentationml.presentation",
    "application/vnd.ms-excel",
    "application/msword",
    "application/rtf",
    "application/epub+zip",
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.spreadsheet",
    "text/plain",
    "text/markdown",
    "text/csv",
    "text/html",
    "application/json",
    "application/xml",
    "text/xml",
})


class ChatDocumentError(Exception):
    """An honest, user-facing reason a chat document could not be opened."""


@dataclass
class OpenedDocument:
    """A parsed chat attachment, kept open in its chat for follow-ups."""

    name: str = ""
    format: str = ""
    title: str = ""
    author: str = ""
    pages: int = 0
    words: int = 0
    text: str = ""
    digest: str = ""
    # The local path the adapter downloaded to (for the note match in
    # the brain, and for debugging) — never sent anywhere.
    path: str = ""
    # True when the text came from OCR (scanned PDF), so the reply can
    # say the reading may have errors.
    via_ocr: bool = False

    def to_note_dict(self) -> dict[str, Any]:
        """The plain-dict shape the brain's media notes read."""
        return {
            "name": self.name,
            "format": self.format,
            "title": self.title,
            "author": self.author,
            "pages": self.pages,
            "words": self.words,
            "text": self.text[:OPEN_DOCUMENT_STORE_CHARS],
            "digest": self.digest,
            "path": self.path,
            "via_ocr": self.via_ocr,
        }

    @classmethod
    def from_note_dict(cls, data: dict[str, Any]) -> OpenedDocument:
        return cls(
            name=str(data.get("name", "") or ""),
            format=str(data.get("format", "") or ""),
            title=str(data.get("title", "") or ""),
            author=str(data.get("author", "") or ""),
            pages=int(data.get("pages", 0) or 0),
            words=int(data.get("words", 0) or 0),
            text=str(data.get("text", "") or ""),
            digest=str(data.get("digest", "") or ""),
            path=str(data.get("path", "") or ""),
            via_ocr=bool(data.get("via_ocr", False)),
        )


def _extension_of(name: str) -> str:
    return os.path.splitext(str(name or ""))[1].lower()


def is_document_media(media: Any) -> bool:
    """True when this media item is a document to open.

    Kind first (``"document"`` / ``"file"`` on the surfaces that send
    it), MIME / extension as a backstop for a bridge that labels it
    otherwise. Image / audio / video / voice never count, whatever
    their MIME says.
    """
    kind = str(getattr(media, "kind", "") or "").lower()
    if kind in _NON_DOCUMENT_KINDS:
        return False
    if kind in _DOCUMENT_KINDS:
        return True
    mime = str(getattr(media, "mime", "") or "").lower().split(";")[0].strip()
    if mime in _DOCUMENT_MIMES:
        return True
    return (_extension_of(getattr(media, "name", "") or "")
            in _DOCUMENT_EXTENSIONS)


def _pages_of(doc: Document) -> int:
    pages = 0
    for section in doc.sections:
        try:
            pages = max(pages, int(section.page or 0))
        except (TypeError, ValueError):
            continue
    if pages:
        return pages
    try:
        return int(doc.metadata.get("page_count", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _outline_lines(doc: Document, *, limit: int = 8) -> list[str]:
    out: list[str] = []
    for entry in doc.outline()[:limit]:
        heading = str(entry.get("heading", "") or "").strip()
        if heading:
            out.append(heading)
    return out


def digest_document(doc: Document, text: str, *, name: str = "") -> str:
    """Deterministic digest: what it is, what it says, what matters.

    Extractive summary + section outline + stats — never a raw dump.
    The brain reworks this into her own words when a model is up; the
    no-model reply serves it as the solid part. ``name`` is the file
    name the user sent — the parsed title is often generic ("Word
    Document"), so the name is what the answer should call it.
    """
    fmt = (doc.format or "document").strip()
    title = (name or "").strip() or (doc.title or "").strip()
    pages = _pages_of(doc)
    words = doc.word_count()
    head = title or "Untitled document"
    stats = f"{fmt} document"
    if pages:
        stats += f", {pages} page{'s' if pages != 1 else ''}"
    stats += f", about {words} words"
    if doc.author:
        stats += f", by {doc.author}"
    lines = [f"{head} — {stats}."]
    try:
        summary = summarize_document(doc, sentences=5)
    except Exception:  # noqa: BLE001 - short/empty text: outline carries it
        summary = []
    if summary:
        lines.append("In short: " + " ".join(summary))
    outline = _outline_lines(doc)
    if outline:
        lines.append("Inside: " + "; ".join(outline) + ".")
    if not summary and not outline and text.strip():
        first = " ".join(text.split())[:400]
        lines.append(f"It begins: {first}")
    return "\n".join(lines)


def document_note_from_dict(data: dict[str, Any]) -> str:
    """The brain note for an opened document (dict shape).

    Digest + a bounded excerpt of the parsed text, with the standing
    instruction: answer from this, in her own words, never dump it raw.
    """
    opened = OpenedDocument.from_note_dict(data)
    name = opened.name or "the document"
    fmt = opened.format or "document"
    header = f'document "{name}" ({fmt}'
    if opened.pages:
        header += f", {opened.pages} pages"
    header += f", about {opened.words} words"
    if opened.via_ocr:
        header += ", read by OCR so a word here or there may be off"
    header += ")"
    excerpt = opened.text[:OPEN_DOCUMENT_NOTE_CHARS].strip()
    parts = [header + ":", opened.digest]
    if excerpt:
        parts.append(
            "Text excerpt — answer from this, in your own words, "
            "never dump it raw:")
        parts.append(excerpt)
    return "\n".join(parts)


def open_chat_document(*, path: str, name: str = "",
                       mime: str = "") -> OpenedDocument:
    """Open an already-downloaded chat attachment.

    No size limit (owner order, 2026-12-01): whatever arrives is
    opened. Format detection, parse through the real ``read_document``
    engine. A text-less PDF goes through the existing OCR verb when
    it is installed; when it is not, the failure names what is
    missing instead of faking a summary. A file the box itself
    cannot hold fails honestly with the reason, never by a limit.
    """
    display = name or os.path.basename(path) or "the document"
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise ChatDocumentError(
            f"I couldn't read {display} — the file never landed "
            f"on my side ({exc}).") from exc
    if size == 0:
        raise ChatDocumentError(f"{display} arrived empty — nothing to open.")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise ChatDocumentError(
            f"I couldn't read {display} ({exc}).") from exc
    except MemoryError as exc:
        raise ChatDocumentError(
            f"I couldn't open {display} — it's too big for my side "
            f"to hold in one go right now ({exc}).") from exc
    try:
        fmt = detect_document_format(data, filename=name, mime=mime)
    except _doc_errors.DocumentError as exc:
        raise ChatDocumentError(
            f"I can't open {display} — I don't recognise that "
            f"format ({_label_for(name, mime)}).") from exc
    try:
        doc = read_document(data=data, filename=name, mime=mime)
    except _doc_errors.DocumentError as exc:
        raise ChatDocumentError(
            f"I couldn't open {display} — the file looks broken "
            f"({exc}).") from exc
    text = full_text(doc)
    via_ocr = False
    if fmt == "pdf" and not text.strip():
        # Scanned / image-only PDF: the existing OCR verb is the only
        # way in. It fails fast with an install hint when Tesseract
        # is missing — that hint becomes the honest reply, never a
        # faked summary.
        try:
            from ...documents import ocr_pdf
        except Exception as exc:  # noqa: BLE001 - OCR module missing
            raise ChatDocumentError(
                f"{display} looks like a scanned PDF — pictures of "
                f"text, no readable words in it — and I can't run "
                f"OCR here yet ({exc}).") from exc
        try:
            doc = ocr_pdf(data)
        except _doc_errors.DocumentError as exc:
            raise ChatDocumentError(
                f"{display} looks like a scanned PDF, and I can't "
                f"read the pictures in it yet ({exc}).") from exc
        text = full_text(doc)
        via_ocr = True
    if not text.strip() and not doc.sections and not doc.tables:
        raise ChatDocumentError(
            f"{display} opened but there is no readable text in it.")
    return OpenedDocument(
        name=display,
        format=fmt,
        title=doc.title or "",
        author=doc.author or "",
        pages=_pages_of(doc),
        words=doc.word_count(),
        text=text[:OPEN_DOCUMENT_STORE_CHARS],
        digest=digest_document(doc, text, name=display),
        path=path,
        via_ocr=via_ocr,
    )


def _label_for(name: str, mime: str) -> str:
    ext = _extension_of(name)
    if ext:
        return ext
    if mime:
        return mime.split(";")[0].strip()
    return "unknown format"


# Re-exported for the brain's media-note branch (kept local to avoid a
# circular import from brain.py at module level).
def document_media_note(data: dict[str, Any]) -> str:
    return document_note_from_dict(data)
