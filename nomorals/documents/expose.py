"""Expose documents — thin wrappers over the real document engine.

Delegates to :mod:`nomorals.documents` (parsers / converters /
compare / summarize / index). Parsing is stdlib-only and works
offline on the phone: PDF, DOCX, XLSX/XLS, PPTX, HTML, Markdown,
CSV/TSV, TXT, RTF, EPUB, ODT/ODS, JSON, XML — 16 formats verified
from ``parsers._EXTENSIONS`` (see :func:`supported_formats`).

Output caveat, stated honestly: ``to_docx`` needs the optional
``python-docx`` package and fails fast with an install hint when it
is missing (``convert.py:380``). Every other converter is stdlib —
including the Wave 2 ``to_xlsx`` / ``to_pptx`` writers
(``writers.py``, stdlib ``zipfile``).

Slice 12 adds the three deep capabilities on top of this facade:
document versioning (``snapshot_document`` / ``list_document_versions``
/ ``diff_document_versions`` / ``restore_document_version`` /
``prune_document_versions``), citation verification
(``verify_document_citations``), and contract review
(``review_document_contract``, a bridge to the legal playbook) —
plus ``convert_file``, the one-call "convert anything" entry.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .citations import verify_citations as _verify_citations
from .compare import compare_documents as _compare_documents
from .contracts import contract_review_available as _contract_available
from .contracts import review_document_contract as _review_doc_contract
from .convert import (
    to_csv as _to_csv,
)
from .convert import (
    to_csv_all as _to_csv_all,
)
from .convert import (
    to_docx as _to_docx,
)
from .convert import (
    to_epub as _to_epub,
)
from .convert import (
    to_html as _to_html,
)
from .convert import (
    to_json as _to_json,
)
from .convert import (
    to_markdown as _to_markdown,
)
from .convert import (
    to_pdf as _to_pdf,
)
from .convert import (
    to_pptx as _to_pptx,
)
from .convert import (
    to_text as _to_text,
)
from .convert import (
    to_xlsx as _to_xlsx,
)
from .model import Document
from .parsers import _EXTENSIONS
from .parsers import detect_format as _detect_format
from .parsers import parse_bytes as _parse_bytes
from .parsers import parse_path as _parse_path
from .summarize import summarize as _summarize
from .versions import diff_versions as _diff_versions
from .versions import list_versions as _list_versions
from .versions import prune_versions as _prune_versions
from .versions import restore_version as _restore_version
from .versions import snapshot_document as _snapshot_document

__all__ = [
    "SUPPORTED_FORMATS",
    "supported_formats",
    "list_formats",
    "detect_document_format",
    "read_document",
    "convert_document",
    "convert_file",
    "summarize_document",
    "compare_document_pair",
    "verify_document_citations",
    "review_document_contract",
    "snapshot_document",
    "list_document_versions",
    "diff_document_versions",
    "restore_document_version",
    "prune_document_versions",
    "document_capabilities",
]

#: Distinct format keys from ``parsers._EXTENSIONS`` — computed from the
#: real table, not a hand-typed list, so it cannot drift from the parser.
SUPPORTED_FORMATS: tuple[str, ...] = tuple(sorted(set(_EXTENSIONS.values())))

#: Converter targets ``convert_document`` accepts.
CONVERT_TARGETS: tuple[str, ...] = (
    "markdown", "text", "html", "pdf", "csv", "csv_all", "json", "epub", "docx",
    "xlsx", "pptx",
)

#: Notes that only apply to specific formats/targets.
_FORMAT_NOTES: dict[str, str] = {
    "csv": "delimited parser (encoding fallback); not in _PARSERS, handled by parse_bytes branch",
    "tsv": "delimited parser (encoding fallback); not in _PARSERS, handled by parse_bytes branch",
    "xls": "legacy OLE compound document parser (stdlib)",
    "pdf": "stdlib PDF text extraction + /Info metadata + whitespace table recovery",
    "docx": "stdlib zipfile XML — lists, hyperlinks, footnotes, tables (no python-docx needed to READ)",
    "pptx": "stdlib zipfile XML — no python-pptx needed",
    "epub": "stdlib zipfile",
    "odt": "stdlib ODF parser",
    "ods": "stdlib ODF parser",
    "rtf": "stdlib, incl. tables",
    "html": "with meta harvesting",
}


def _record(action: str, success: bool, detail: str = "",
            status: str | None = None) -> None:
    """Department learning, true labels, fail-open."""
    try:
        from .department import record_documents_outcome
        record_documents_outcome(action, success, detail=detail,
                                 status=status)
    except Exception:  # noqa: BLE001 - learning never breaks work
        pass


def supported_formats() -> list[str]:
    """Format keys the parser accepts (16, from ``parsers._EXTENSIONS``)."""
    return list(SUPPORTED_FORMATS)


def list_formats() -> list[dict[str, Any]]:
    """One entry per supported format: extensions, parser, notes.

    ``stdlib_only`` is True for parsing every format. Output is
    stdlib-only except ``docx`` output, which needs optional
    ``python-docx`` (see :func:`document_capabilities`).
    """
    exts: dict[str, list[str]] = {}
    for ext, fmt in sorted(_EXTENSIONS.items()):
        exts.setdefault(fmt, []).append(ext)
    return [
        {
            "format": fmt,
            "extensions": exts.get(fmt, []),
            "parser": True,
            "stdlib_only": True,
            "note": _FORMAT_NOTES.get(fmt, ""),
        }
        for fmt in SUPPORTED_FORMATS
    ]


def detect_document_format(data: bytes, *, filename: str = "",
                           mime: str = "") -> str:
    """Sniff a format without parsing (extension → magic → MIME → text)."""
    return _detect_format(data, filename=filename, mime=mime)


def read_document(*, path: str | Path | None = None,
                  data: bytes | None = None,
                  filename: str = "", mime: str = "") -> Document:
    """Parse a document from ``path`` or raw ``data`` (exactly one).

    Delegates to ``parse_path`` / ``parse_bytes``. Raises
    ``DocumentError`` on unknown or unparseable input — never returns
    a silently-empty Document.
    """
    if (path is None) == (data is None):
        raise ValueError("read_document needs exactly one of path= / data=")
    if path is not None:
        return _parse_path(path)
    assert data is not None
    return _parse_bytes(data, filename=filename, mime=mime)


def convert_document(doc: Document, target: str, **kw: Any) -> Any:
    """Convert a parsed :class:`Document` to ``target``.

    Targets: ``markdown``, ``text``, ``html``, ``pdf``, ``csv``
    (one table; ``table=`` index or name), ``csv_all`` (every table),
    ``json``, ``epub`` (stdlib zipfile), ``docx`` (needs optional
    ``python-docx`` — fails fast with an install hint when missing),
    ``xlsx`` / ``pptx`` (Wave 2 writers, stdlib zipfile — bytes out).
    """
    t = (target or "").strip().lower()
    try:
        if t == "markdown":
            result = _to_markdown(doc, **kw)
        elif t == "text":
            result = _to_text(doc)
        elif t == "html":
            result = _to_html(doc, **kw)
        elif t == "pdf":
            result = _to_pdf(doc)
        elif t == "csv":
            result = _to_csv(doc, **kw)
        elif t == "csv_all":
            result = _to_csv_all(doc)
        elif t == "json":
            result = _to_json(doc, **kw)
        elif t == "epub":
            result = _to_epub(doc, **kw)
        elif t == "docx":
            result = _to_docx(doc, **kw)
        elif t == "xlsx":
            result = _to_xlsx(doc, **kw)
        elif t == "pptx":
            result = _to_pptx(doc, **kw)
        else:
            raise ValueError(
                f"unknown convert target {target!r}; expected one of "
                f"{list(CONVERT_TARGETS)}")
    except Exception as exc:
        kind = str(getattr(exc, "kind", "") or "")
        denied = kind in ("missing_dependency", "permission")
        _record("convert", False,
                detail=f"{'denied' if denied else 'errored'}: "
                       f"target={t}: {exc}",
                status="denied" if denied else "errored")
        raise
    _record("convert", True, detail=f"converted to {t}")
    return result

def convert_file(source: str | Path | bytes, target: str, *,
                 filename: str = "", **kw: Any) -> Any:
    """Detect, parse and convert in one call — the universal
    "convert anything" entry: give it a path (or raw bytes plus a
    ``filename`` hint) and a target, get the converted output back.
    """
    if isinstance(source, bytes):
        doc = _parse_bytes(source, filename=filename)
    else:
        doc = _parse_path(source)
    return convert_document(doc, target, **kw)


def summarize_document(doc: Document, *, sentences: int = 5,
                       method: str = "tf", **kw: Any) -> Any:
    """Delegate to ``documents.summarize.summarize``."""
    try:
        result = _summarize(doc, sentences=sentences, method=method, **kw)
    except Exception as exc:
        _record("summarize", False, detail=f"errored: {exc}",
                status="errored")
        raise
    _record("summarize", True, detail=f"method={method}")
    return result


def compare_document_pair(old: Document, new: Document) -> Any:
    """Delegate to ``documents.compare.compare_documents`` (diff + score)."""
    try:
        result = _compare_documents(old, new)
    except Exception as exc:
        _record("compare", False, detail=f"errored: {exc}",
                status="errored")
        raise
    _record("compare", True,
            detail=f"similarity={result.similarity:.3f}")
    return result


def verify_document_citations(doc: Document | str | Path | bytes, *,
                              filename: str = "") -> Any:
    """Verify a document's citations (numeric, author-year, footnotes)
    against its bibliography. Accepts a parsed :class:`Document`, a
    file path, raw bytes, or plain text. Returns a
    :class:`CitationReport`; render it with ``format_citation_reply``.
    """
    if isinstance(doc, Document):
        return _verify_citations(doc)
    if isinstance(doc, str):
        # An existing path is a file; multi-line text is text; a
        # one-line non-path goes to the parser and fails honestly.
        if "\n" in doc and not Path(doc).exists():
            return _verify_citations(doc)
        return _verify_citations(_parse_path(doc))
    if isinstance(doc, bytes):
        return _verify_citations(_parse_bytes(doc, filename=filename))
    return _verify_citations(_parse_path(doc))


def review_document_contract(doc: Document | str | Path | bytes, *,
                             contract_type: str = "auto",
                             filename: str = "") -> Any:
    """Review a contract document with the legal playbook (see
    :mod:`nomorals.documents.contracts`). Returns the legal ``Review``.
    """
    if isinstance(doc, Document):
        return _review_doc_contract(doc, contract_type=contract_type)
    if isinstance(doc, bytes):
        return _review_doc_contract(doc, contract_type=contract_type,
                                    filename=filename)
    return _review_doc_contract(doc, contract_type=contract_type)


def snapshot_document(data: Document | bytes | str | Path, *,
                      home: str | Path | None = None,
                      source: str = "", label: str = "",
                      filename: str = "") -> Any:
    """Snapshot a document as a new version; see
    :mod:`nomorals.documents.versions`."""
    try:
        result = _snapshot_document(data, home=home, source=source,
                                    label=label, filename=filename)
    except Exception as exc:
        _record("snapshot", False, detail=f"errored: {exc}",
                status="errored")
        raise
    _record("snapshot", True, detail=f"version {result.id}")
    return result


def list_document_versions(source: str, *,
                           home: str | Path | None = None) -> list[Any]:
    """All stored versions of ``source``, oldest first."""
    return _list_versions(source, home=home)


def diff_document_versions(source: str, old_id: str, new_id: str, *,
                           home: str | Path | None = None) -> Any:
    """Diff two stored versions of ``source``."""
    return _diff_versions(source, old_id, new_id, home=home)


def restore_document_version(source: str, version_id: str, *,
                             home: str | Path | None = None) -> bytes:
    """Raw bytes of one stored version."""
    return _restore_version(source, version_id, home=home)


def prune_document_versions(source: str, *, keep: int = 0,
                            home: str | Path | None = None) -> int:
    """Drop all but the ``keep`` newest versions (``0`` = keep all)."""
    return _prune_versions(source, keep=keep, home=home)


def document_capabilities() -> dict[str, Any]:
    """Capability card: formats, targets, stdlib/offline truth."""
    return {
        "formats": list(SUPPORTED_FORMATS),
        "format_count": len(SUPPORTED_FORMATS),
        "convert_targets": list(CONVERT_TARGETS),
        "parse_stdlib_only": True,
        "parse_offline": True,
        "versions": "snapshot/list/diff/restore/prune per document "
                    "(content-addressed store, keep-all by default)",
        "citations": "offline shape check — numeric, author-year and "
                     "footnote citations vs the bibliography, DOI/URL "
                     "shape, orphan report",
        "contract_review": ("legal playbook via documents.contracts "
                            if _contract_available() else
                            "legal playbook unavailable"),
        "optional_deps": {
            "docx_output": "python-docx (only for convert target 'docx'; "
                           "reading .docx is stdlib)",
            "xlsx_output": "none — stdlib zipfile writer (Wave 2)",
            "pptx_output": "none — stdlib zipfile writer (Wave 2)",
        },
        "notes": "Every parser is stdlib (zipfile / xml / csv / json). "
                 "No network, no API key, phone-offline safe.",
    }
