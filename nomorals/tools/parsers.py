"""Document parsers, stdlib only.

PDF, DOCX, XLSX, ODT, ODS, EPUB, PPTX, HTML, CSV, JSON, and plain
text — no pdfminer, no python-docx, no openpyxl. Every one of these
formats is a container (zip or a byte stream) with a documented
structure, and depending on four heavy libraries to read them is
what makes a project uninstallable on a phone.

The PDF text extractor is a real one: it walks the page content
streams, handles ``FlateDecode``, and pulls text out of ``Tj``/``TJ``
operators. It will not beat pdfplumber on scanned documents —
nothing will, without OCR — but it extracts cleanly from the
overwhelming majority of digitally-generated PDFs.

Wave 191 composes the organ into one validated query surface —
``parsers_query`` + ``format_parsers_query`` — for endpoint / brain
/ plain-words parity. No second parser: status/home/actions page
the action catalogue, formats/kinds page the organ's own format
table (the same table ``detect_kind`` classifies from), and
detect/parse/lines/meta/head run ``detect_kind``/``parse`` exactly
on a workspace-confined path. Every action is a read — nothing is
written — so path-bearing reads ride GET like the documents and
codecard-plan surfaces; POST is accepted with the same fields.
``max_chars`` caps extracted text (0 = unlimited, named via
``truncated``/``total_chars`` whenever it bites).
"""

from __future__ import annotations

import csv
import html as _html
import io
import json
import os
import posixpath
import re
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from xml.etree import ElementTree

from ..core.errors import ParseError, UnsupportedFormat
from ..core.policy import Capability
from ..core.text import normalize_text

__all__ = ["detect_kind", "parse", "parse_pdf", "register",
           "PARSERS_QUERY_ACTIONS", "parsers_is_write",
           "parsers_query", "format_parsers_query"]

WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ODT_NS = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
EPUB_NS = "{http://www.idpf.org/2007/opf}"
DRAWING_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

DEFAULT_MAX_CHARS = 200_000

# The organ's format table: (name, kind, extensions, detection,
# extraction). detect_kind classifies from this table and the
# formats/kinds catalogue pages it — one table, never a second
# hand-kept list that can drift from the classifier.
_FORMAT_TABLE: tuple[tuple[str, str, tuple[str, ...], str, str],
                     ...] = (
    ("pdf", "pdf", (".pdf",), "magic %PDF",
     "content-stream Tj/TJ text, FlateDecode handled"),
    ("docx", "docx", (".docx",), "zip container + extension",
     "word/document.xml paragraphs"),
    ("xlsx", "xlsx", (".xlsx",), "zip container + extension",
     "worksheet cells, shared strings resolved"),
    ("odt", "odt", (".odt",), "zip container + extension",
     "content.xml text"),
    ("ods", "ods", (".ods",), "zip container + extension",
     "content.xml text (OpenDocument spreadsheet)"),
    ("epub", "epub", (".epub",), "zip container + extension",
     "spine chapters as text, in reading order"),
    ("pptx", "pptx", (".pptx",), "zip container + extension",
     "slide text, in slide order"),
    ("zip", "zip", (".zip",), "zip magic",
     "entry listing (names, counts, uncompressed bytes)"),
    ("html", "html", (".html", ".htm"), "extension",
     "visible text, title named"),
    ("csv", "csv", (".csv",), "extension",
     "rows as tab-joined lines, row/column counts"),
    ("tsv", "tsv", (".tsv",), "extension",
     "rows as tab-joined lines, row/column counts"),
    ("json", "json", (".json",), "extension",
     "strict JSON, pretty-printed"),
    ("xml", "xml", (".xml",), "extension", "decoded as text"),
    ("text", "text", (".txt", ".md"), "extension or fallback",
     "decoded as text (unknown extensions land here)"),
    ("image", "image", (".png", ".jpg", ".jpeg", ".gif", ".webp"),
     "image magic or extension", "image metadata, no text"),
    ("media", "media",
     (".mp4", ".mov", ".m4a", ".mp3", ".wav", ".avi", ".webm",
      ".mkv", ".ogg"),
     "media magic or extension", "byte count, no text"),
)
_EXT_KINDS = {ext: kind for _name, kind, exts, _det, _ext
              in _FORMAT_TABLE for ext in exts}
_ZIP_KINDS = {ext: kind for _name, kind, exts, det, _ext
              in _FORMAT_TABLE if det.startswith("zip")
              for ext in exts}
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_RIFF_FORMS = {b"WEBP": "image", b"WAVE": "media", b"AVI ": "media"}


def detect_kind(path: str | Path, head: bytes = b"") -> str:
    """Classify by magic bytes first, extension second.

    Garbage types are a named ParseError, never a crash or a
    silently-invented kind; a known extension still classifies
    when no magic matches (a corrupt .docx is a docx that fails
    to parse, not text garbage), and unknown extensions are text.
    """
    if not isinstance(path, (str, os.PathLike)):
        raise ParseError(
            f"path must be a string, got {type(path).__name__}")
    if isinstance(head, (bytearray, memoryview)):
        head = bytes(head)
    if not isinstance(head, bytes):
        raise ParseError(
            f"head must be bytes, got {type(head).__name__}")
    suffix = Path(path).suffix.lower()
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(_ZIP_MAGICS):
        return _ZIP_KINDS.get(suffix, "zip")
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
        return "image"
    if head[:4] == b"RIFF" and head[8:12] in _RIFF_FORMS:
        return _RIFF_FORMS[head[8:12]]
    if head[4:8] == b"ftyp" and len(head) >= 8:
        return "media"
    if head.startswith((b"\x1aE\xdf\xa3", b"OggS", b"ID3")):
        return "media"
    return _EXT_KINDS.get(suffix, "text")


def _check_max_chars(max_chars: Any) -> int:
    """max_chars exactly: a non-negative int, 0 = unlimited.

    A negative cap used to slice from the end of the text, True
    truncated to one character, and a float crashed the slice —
    all named here instead."""
    if isinstance(max_chars, bool) \
            or not isinstance(max_chars, int):
        raise ParseError("max_chars must be an integer "
                         "(0 = unlimited)")
    if max_chars < 0:
        raise ParseError(f"max_chars must be >= 0 (0 = unlimited), "
                         f"got {max_chars}")
    return max_chars


def parse(path: str | Path, *,
          max_chars: int = DEFAULT_MAX_CHARS) -> dict[str, Any]:
    """Parse any supported document into ``{kind, title, text,
    chars, total_chars, truncated, meta}``. ``max_chars`` caps
    the text (0 = unlimited); ``truncated``/``total_chars`` name
    the cut whenever the cap bites."""
    max_chars = _check_max_chars(max_chars)
    if not isinstance(path, (str, os.PathLike)):
        raise ParseError(
            f"path must be a string, got {type(path).__name__}")
    target = Path(path).expanduser()
    if target.is_dir():
        raise ParseError(f"path is a directory, not a file: {target}")
    if not target.is_file():
        raise ParseError(f"no such file: {target}")
    try:
        data = target.read_bytes()
    except OSError as exc:
        raise ParseError(f"could not read {target.name}: {exc}") \
            from exc
    kind = detect_kind(target, data[:16])

    try:
        if kind == "pdf":
            text, meta = parse_pdf(data)
        elif kind == "docx":
            text, meta = _parse_docx(data)
        elif kind == "xlsx":
            text, meta = _parse_xlsx(data)
        elif kind in {"odt", "ods"}:
            text, meta = _parse_odt(data)
        elif kind == "epub":
            text, meta = _parse_epub(data)
        elif kind == "pptx":
            text, meta = _parse_pptx(data)
        elif kind == "zip":
            text, meta = _parse_zip(data)
        elif kind == "html":
            from .web import html_to_text

            body = data.decode("utf-8-sig", errors="replace")
            match = re.search(r"(?is)<title[^>]*>(.*?)</title>", body)
            title = " ".join(_html.unescape(match.group(1)).split()) \
                if match else ""
            text, meta = html_to_text(body), {"title": title}
        elif kind == "csv":
            text, meta = _parse_csv(data, delimiter=",")
        elif kind == "tsv":
            text, meta = _parse_csv(data, delimiter="\t")
        elif kind == "json":
            parsed = json.loads(
                data.decode("utf-8-sig", errors="replace"),
                parse_constant=_reject_json_constant)
            text, meta = json.dumps(parsed, indent=2,
                                    ensure_ascii=False), {"json": True}
        elif kind == "image":
            from .vision import image_metadata

            return {"kind": "image", "title": target.name, "text": "",
                    "chars": 0, "total_chars": 0, "truncated": False,
                    "meta": image_metadata(data)}
        elif kind == "media":
            return {"kind": "media", "title": target.name, "text": "",
                    "chars": 0, "total_chars": 0, "truncated": False,
                    "meta": {"bytes": len(data)}}
        else:
            text = data.decode("utf-8-sig", errors="replace")
            meta = {}
    except (zipfile.BadZipFile, zlib.error, ElementTree.ParseError,
            ValueError, KeyError, csv.Error, RuntimeError,
            NotImplementedError) as exc:
        raise ParseError(
            f"could not parse {target.name} as {kind}: {exc}") from exc

    text = normalize_text(text)
    total = len(text)
    truncated = bool(max_chars) and total > max_chars
    if truncated:
        text = text[:max_chars]
    meta.setdefault("title", target.name)
    return {
        "kind": kind,
        "title": meta.get("title") or target.name,
        "text": text,
        "chars": len(text),
        "total_chars": total,
        "truncated": truncated,
        "meta": {k: v for k, v in meta.items() if k != "title"},
    }


def _reject_json_constant(name: str) -> Any:
    # NaN/Infinity are not JSON; json.loads accepts them by
    # default and would launder an invalid document into a parse.
    raise ValueError(f"invalid JSON constant {name}")


# ── PDF ──────────────────────────────────────────────────────────

_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
_TJ = re.compile(rb"\((?:\\.|[^()\\])*\)|\bTJ\b|\bTj\b|\bTd\b|\bTD\b|\bT\*\b|\bET\b")
_LITERAL = re.compile(rb"\(((?:\\.|[^()\\])*)\)")
_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


def parse_pdf(data: bytes) -> tuple[str, dict[str, Any]]:
    """Extract text from a PDF's content streams."""
    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        raise ParseError(
            f"pdf data must be bytes, got {type(data).__name__}")
    if not data.startswith(b"%PDF"):
        raise ParseError("not a PDF")
    chunks: list[str] = []
    for match in _STREAM.finditer(data):
        raw = match.group(1)
        try:
            stream = zlib.decompress(raw)
        except zlib.error:
            stream = raw  # uncompressed or a non-content stream
        if b"BT" not in stream and b"Tj" not in stream \
                and b"TJ" not in stream:
            continue
        page_parts: list[str] = []
        for piece in _LITERAL.finditer(stream):
            page_parts.append(_unescape_pdf_string(piece.group(1)))
        if page_parts:
            chunks.append(" ".join(p for p in page_parts if p.strip()))
    text = "\n".join(chunks)
    # /Type /Pages is the page tree, not a page; a document with
    # no page objects reports 0, never a fabricated 1.
    pages = len(_PAGE.findall(data))
    title = ""
    match = re.search(rb"/Title\s*\(((?:\\.|[^()\\])*)\)", data)
    if match:
        title = _unescape_pdf_string(match.group(1))
    return text, {"title": title, "pages": pages}


def _unescape_pdf_string(raw: bytes) -> str:
    out = raw.replace(b"\\(", b"(").replace(b"\\)", b")") \
        .replace(b"\\\\", b"\\")
    out = re.sub(rb"\\[0-7]{1,3}",
                 lambda m: bytes([int(m.group(0)[1:], 8) & 0xFF]), out)
    return out.decode("latin-1", errors="replace")


# ── OOXML / ODF ──────────────────────────────────────────────────


def _parse_docx(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml")
        title = ""
        if "docProps/core.xml" in archive.namelist():
            core = ElementTree.fromstring(
                archive.read("docProps/core.xml"))
            node = core.find(
                "{http://purl.org/dc/elements/1.1/}title")
            title = (node.text or "").strip() if node is not None else ""
    root = ElementTree.fromstring(xml)
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{WORD_NS}p"):
        runs: list[str] = []
        for node in paragraph.iter():
            if node.tag == f"{WORD_NS}t":
                runs.append(node.text or "")
            elif node.tag == f"{WORD_NS}tab":
                runs.append("\t")
            elif node.tag in (f"{WORD_NS}br", f"{WORD_NS}cr"):
                runs.append("\n")
        line = "".join(runs).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs), {"title": title,
                                   "paragraphs": len(paragraphs)}


def _sheet_number(name: str) -> int:
    match = re.search(r"sheet(\d+)\.xml$", name)
    return int(match.group(1)) if match else 0


def _column_index(ref: str) -> int | None:
    """Cell reference letters (``C1``) to a 0-based column."""
    match = re.match(r"([A-Z]+)", ref or "")
    if not match:
        return None
    index = 0
    for letter in match.group(1):
        index = index * 26 + (ord(letter) - ord("A") + 1)
    return index - 1


def _parse_xlsx(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(
                archive.read("xl/sharedStrings.xml"))
            for item in root.iter(f"{SHEET_NS}si"):
                shared.append("".join(
                    node.text or ""
                    for node in item.iter(f"{SHEET_NS}t")))
        names = [n for n in archive.namelist()
                 if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
        lines: list[str] = []
        cells = 0
        for name in sorted(names, key=_sheet_number):
            root = ElementTree.fromstring(archive.read(name))
            for row in root.iter(f"{SHEET_NS}row"):
                values: list[str] = []
                for cell in row.iter(f"{SHEET_NS}c"):
                    column = _column_index(cell.get("r", ""))
                    if column is not None:
                        while len(values) <= column:
                            values.append("")
                        slot = column
                    else:
                        slot = len(values)
                        values.append("")
                    cell_type = cell.get("t")
                    if cell_type == "inlineStr":
                        inline = cell.find(f"{SHEET_NS}is")
                        value = "".join(
                            node.text or "" for node in
                            inline.iter(f"{SHEET_NS}t")) \
                            if inline is not None else ""
                    else:
                        value_node = cell.find(f"{SHEET_NS}v")
                        if value_node is None \
                                or value_node.text is None:
                            continue
                        raw = value_node.text
                        if cell_type == "s":
                            index = int(raw)
                            # A negative index wrapped to the last
                            # shared string; out of range is empty.
                            value = shared[index] \
                                if 0 <= index < len(shared) else ""
                        elif cell_type == "b":
                            value = "TRUE" if raw == "1" else "FALSE"
                        else:
                            value = raw
                    values[slot] = value
                    cells += 1
                if any(v.strip() for v in values):
                    lines.append("\t".join(values))
    return "\n".join(lines), {"sheets": len(names), "cells": cells}


def _parse_odt(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("content.xml")
    root = ElementTree.fromstring(xml)
    parts = [node.text for node in root.iter()
             if node.text and node.text.strip()]
    return "\n".join(p.strip() for p in parts), {}


def _parse_pptx(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = [n for n in archive.namelist()
                 if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        slides: list[str] = []
        for name in sorted(
                names,
                key=lambda n: int(re.search(r"(\d+)", n).group(1))):
            root = ElementTree.fromstring(archive.read(name))
            texts = [node.text or ""
                     for node in root.iter(f"{DRAWING_NS}t")]
            slides.append(" ".join(t for t in texts if t.strip()))
    return "\n".join(s for s in slides if s), {"slides": len(names)}


def _parse_zip(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
    names = [info.filename for info in infos]
    return "\n".join(names), {
        "entries": len(infos),
        "uncompressed_bytes": sum(info.file_size for info in infos)}


def _parse_epub(data: bytes) -> tuple[str, dict[str, Any]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        title = ""
        container = ElementTree.fromstring(
            archive.read("META-INF/container.xml"))
        rootfile = container.find(
            ".//{urn:oasis:names:tc:opendocument:xmlns:container}"
            "rootfile")
        opf_path = rootfile.get("full-path", "") \
            if rootfile is not None else ""
        chapters: list[str] = []
        if opf_path and opf_path in archive.namelist():
            opf = ElementTree.fromstring(archive.read(opf_path))
            node = opf.find(
                f".//{EPUB_NS}metadata/"
                "{http://purl.org/dc/elements/1.1/}title")
            title = (node.text or "").strip() \
                if node is not None else ""
            manifest = {
                item.get("id", ""): item.get("href", "")
                for item in opf.iter(f"{EPUB_NS}item")
            }
            base = posixpath.dirname(opf_path)
            for reference in opf.iter(f"{EPUB_NS}itemref"):
                href = manifest.get(reference.get("idref", ""), "")
                if not href:
                    continue
                # Hrefs are URL-escaped and may carry fragments
                # or ../ segments; the archive name is neither.
                href = unquote(href.split("#", 1)[0])
                full = posixpath.normpath(
                    posixpath.join(base, href) if base else href)
                if full in archive.namelist() and full.endswith(
                        (".xhtml", ".html", ".htm")):
                    from .web import html_to_text

                    chapters.append(html_to_text(
                        archive.read(full).decode("utf-8", "replace")))
    return "\n\n".join(chapters), {"title": title,
                                   "chapters": len(chapters)}


def _parse_csv(data: bytes, *,
               delimiter: str = ",") -> tuple[str, dict[str, Any]]:
    if b"\x00" in data:
        # The csv reader silently drops NUL-bearing rows; name
        # the corruption instead of returning a shorter table.
        raise ValueError("csv data contains NUL bytes")
    text = data.decode("utf-8-sig", errors="replace")
    # The default 128k field limit is an artificial cap, and
    # strict quoting names bad CSV instead of laundering it.
    previous = csv.field_size_limit()
    csv.field_size_limit(2**31 - 1)
    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter,
                            strict=True)
        rows = [row for row in reader]
    finally:
        csv.field_size_limit(previous)
    if not rows:
        return "", {"rows": 0, "columns": 0, "truncated": False}
    header = rows[0]
    # No silent row cap: max_chars is the caller's one named cap,
    # and it reports truncated/total_chars when it bites.
    lines = ["\t".join(row) for row in rows]
    return "\n".join(lines), {"rows": len(rows),
                              "columns": len(header),
                              "truncated": False}


# ── parsers_query: parity composition (Wave 191) ─────────────────
# Composes the parsers organ exactly: formats/kinds page the same
# format table detect_kind classifies from, detect/head read the
# confined file's own bytes, parse/lines/meta run parse() and page
# or trim its result — never a second parser. All validation
# (unknown action, bool/non-int paging or max_chars, negative
# max_chars, missing path, fields that do not belong to the
# action) runs before any file is touched; a missing file is
# not_found, a workspace escape is refused, an unparseable
# document is upstream — never an invented extraction. Every
# action is a read, so nothing is POST-only: the path rides a
# query string confined to the workspace, exactly like the
# documents read and codecard plan surfaces.

PARSERS_QUERY_ACTIONS = (
    "status", "home", "actions", "formats", "kinds", "detect",
    "parse", "lines", "meta", "head")
_PARSERS_ALIASES = {"catalogue": "actions", "catalog": "actions",
                    "kind": "detect", "file_kind": "detect",
                    "read": "parse", "extract": "parse",
                    "metadata": "meta", "bytes": "head"}
_PARSERS_PATH_ACTIONS = frozenset(
    ("detect", "parse", "lines", "meta", "head"))
_PARSERS_SOURCE = ("Devon parsers organ (nomorals.tools.parsers — "
                   "stdlib-only local parsers, offline; kind by "
                   "magic bytes first, extension second; no "
                   "pdfminer/python-docx/openpyxl)")


def parsers_is_write(action: Any) -> bool:
    """True when the action writes (POST-only). Parsing writes
    nothing, so no action is — the check exists for surface
    parity and stays honest if that ever changes."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PARSERS_ALIASES.get(act, act) in frozenset()


def _pq_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _PARSERS_SOURCE}


def _pq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _pq_workspace(home: Any, context: Any) -> Path | None:
    if home:
        return Path(str(home)).expanduser() / "workspace"
    workspace = getattr(context, "workspace", None) \
        if context is not None else None
    if workspace:
        return Path(str(workspace)).expanduser()
    settings = getattr(context, "settings", None) \
        if context is not None else None
    workspace_dir = getattr(settings, "workspace_dir", None) \
        if settings is not None else None
    if workspace_dir:
        return Path(str(workspace_dir)).expanduser()
    return None


def _pq_confine(path: str, workspace: Path | None,
                action: str):
    """(resolved Path, error) — confined to the workspace when one
    is known (endpoint/brain surface), taken as given otherwise.
    Nothing is created here."""
    candidate = Path(path).expanduser()
    if workspace is None:
        return candidate, None
    root = workspace.resolve()
    resolved = (candidate if candidate.is_absolute()
                else root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        return None, _pq_err(
            "path escapes the workspace — give a workspace path",
            kind="refused", action=action)
    return resolved, None


def _format_rows() -> list[dict[str, Any]]:
    return [{"name": name, "kind": kind,
             "extensions": list(exts), "detection": detection,
             "extraction": extraction}
            for name, kind, exts, detection, extraction
            in _FORMAT_TABLE]


def _kind_rows() -> list[dict[str, Any]]:
    kinds: dict[str, dict[str, Any]] = {}
    for name, kind, exts, detection, _ext in _FORMAT_TABLE:
        row = kinds.setdefault(kind, {"kind": kind, "formats": [],
                                      "extensions": [],
                                      "detection": detection})
        row["formats"].append(name)
        row["extensions"] += [e for e in exts
                              if e not in row["extensions"]]
    return list(kinds.values())


def parsers_query(action: str = "status", *, path: str = "",
                  query: str = "", max_chars: Any = None,
                  limit: Any = 20, offset: Any = 0,
                  home: Any = None,
                  context: Any = None) -> dict[str, Any]:
    """Compose the parsers organ exactly. ``max_chars`` (parse/
    lines only) caps extracted text, 0 = unlimited, default
    200,000; ``limit``/``offset`` page the catalogues, the text
    lines, and the head bytes with count/total/has_more and no
    repeat or skip."""
    if action is not None and not isinstance(action, str):
        return _pq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PARSERS_ALIASES.get(raw, raw)
    if action not in PARSERS_QUERY_ACTIONS:
        return _pq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(PARSERS_QUERY_ACTIONS)}",
                       action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if max_chars is not None:
        if isinstance(max_chars, bool) \
                or not isinstance(max_chars, int):
            return _pq_err("max_chars must be an integer "
                           "(0 = unlimited)", action=action)
        if max_chars < 0:
            return _pq_err("max_chars must be >= 0 "
                           "(0 = unlimited)", action=action)
    for label, value in (("path", path), ("query", query)):
        if value is not None and not isinstance(value, str):
            return _pq_err(f"{label} must be a string",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _pq_err("home must be a string", action=action)
    path = (path or "").strip()
    query = (query or "").strip().lower()

    # Field relevance: a field the action cannot use is refused
    # by name, never silently dropped.
    if path and action not in _PARSERS_PATH_ACTIONS:
        return _pq_err(
            f"{action} takes no path — path actions are "
            f"{', '.join(sorted(_PARSERS_PATH_ACTIONS))}",
            action=action)
    if query and action not in ("formats", "kinds"):
        return _pq_err(
            "query filters the formats/kinds catalogues; "
            f"{action} does not take it", action=action)
    if max_chars is not None and action not in ("parse", "lines"):
        return _pq_err(
            "max_chars caps parse/lines text; "
            f"{action} does not take it", action=action)
    if action in _PARSERS_PATH_ACTIONS and not path:
        return _pq_err(f"{action} needs path= a workspace file",
                       action=action)

    workspace = _pq_workspace(home, context)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PARSERS_QUERY_ACTIONS),
        "post_only": [a for a in PARSERS_QUERY_ACTIONS
                      if parsers_is_write(a)],
        "default_max_chars": DEFAULT_MAX_CHARS,
        "source": _PARSERS_SOURCE}

    if action in ("status", "home", "actions"):
        rows = [{"name": a, "write": parsers_is_write(a),
                 "path": a in _PARSERS_PATH_ACTIONS}
                for a in PARSERS_QUERY_ACTIONS]
        page, meta = _pq_page(rows, limit, offset)
        return {**base, "catalogue": page, **meta,
                "formats": [r["name"] for r in _format_rows()],
                "kinds": [r["kind"] for r in _kind_rows()],
                "home": str(home) if home else None,
                "workspace": str(workspace) if workspace else None,
                "note": ("reads only — nothing is written; paths "
                         "are confined to the workspace when one "
                         "is known; max_chars caps parse/lines "
                         "text (0 = unlimited) and truncation is "
                         "named, never silent")}
    if action in ("formats", "kinds"):
        rows = _format_rows() if action == "formats" \
            else _kind_rows()
        if query:
            rows = [r for r in rows
                    if query in str(r.get("name", "")).lower()
                    or query in r["kind"].lower()
                    or query in r["detection"].lower()
                    or any(query in e for e in r["extensions"])]
        page, meta = _pq_page(rows, limit, offset)
        return {**base, action: page, **meta}

    target, err = _pq_confine(path, workspace, action)
    if err is not None:
        return err
    assert target is not None
    if target.is_dir():
        return _pq_err(f"path is a directory, not a file: {path}",
                       action=action)
    if not target.is_file():
        return _pq_err(f"no such file: {path}",
                       kind="not_found", action=action)
    try:
        size = target.stat().st_size
        with target.open("rb") as handle:
            head = handle.read(16)
    except OSError as exc:
        return _pq_err(f"could not read {path}: {exc}",
                       kind="upstream", action=action)
    kind = detect_kind(target, head)
    file_base = {**base, "path": str(target), "kind": kind,
                 "size_bytes": size}

    if action == "detect":
        return {**file_base,
                "extension": target.suffix.lower(),
                "magic_hex": head.hex(),
                "note": "kind by magic bytes first, "
                        "extension second"}
    if action == "head":
        try:
            with target.open("rb") as handle:
                handle.seek(offset)
                chunk = handle.read(limit)
        except OSError as exc:
            return _pq_err(f"could not read {path}: {exc}",
                           kind="upstream", action=action)
        return {**file_base, "offset": offset,
                "count": len(chunk), "total": size,
                "has_more": offset + len(chunk) < size,
                "hex": chunk.hex(),
                "ascii": "".join(
                    chr(b) if 32 <= b < 127 else "."
                    for b in chunk)}

    effective = DEFAULT_MAX_CHARS if max_chars is None else max_chars
    try:
        # meta reports the whole document: parse uncapped and
        # drop the body, so chars is never a capped fiction.
        result = parse(target, max_chars=0 if action == "meta"
                       else effective)
    except ParseError as exc:
        if not target.is_file():
            return _pq_err(f"no such file: {path}",
                           kind="not_found", action=action)
        return _pq_err(str(exc), kind="upstream", action=action)
    parsed = {**file_base, "kind": result["kind"],
              "title": result["title"], "chars": result["chars"],
              "total_chars": result["total_chars"],
              "truncated": result["truncated"],
              "meta": result["meta"]}
    if action == "meta":
        return {**parsed, "max_chars": 0}
    if action == "parse":
        return {**parsed, "text": result["text"],
                "max_chars": effective}
    rows = [{"n": i + 1, "text": line}
            for i, line in enumerate(
                result["text"].split("\n") if result["text"]
                else [])]
    page, meta = _pq_page(rows, limit, offset)
    return {**parsed, "lines": page, **meta, "offset": offset,
            "max_chars": effective}


def format_parsers_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Parsers: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        lines.append("Parsers actions:")
        lines += [f"• {r['name']}"
                  + (" (path)" if r.get("path") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Formats: {', '.join(out.get('formats') or [])}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "formats":
        lines.append(f"Formats ({out.get('total')}):")
        lines += [f"• {r['name']} "
                  f"({', '.join(r['extensions'])}) — "
                  f"{r['extraction']}"
                  for r in out.get("formats") or []]
    elif action == "kinds":
        lines.append(f"Kinds ({out.get('total')}):")
        lines += [f"• {r['kind']} "
                  f"({', '.join(r['extensions'])}) — "
                  f"detected by {r['detection']}"
                  for r in out.get("kinds") or []]
    elif action == "detect":
        lines.append(f"{out.get('path')} is {out.get('kind')} "
                     f"({out.get('size_bytes')} bytes).")
    elif action == "head":
        lines.append(
            f"Bytes {out.get('offset')}–"
            f"{(out.get('offset') or 0) + (out.get('count') or 0)} "
            f"of {out.get('total')} ({out.get('kind')}):")
        lines.append(str(out.get("ascii") or ""))
        lines.append(str(out.get("hex") or ""))
    elif action == "meta":
        lines.append(
            f"{out.get('title')} — {out.get('kind')}, "
            f"{out.get('total_chars')} characters, "
            f"{out.get('size_bytes')} bytes.")
        if out.get("meta"):
            lines.append(f"Meta: {out['meta']}")
    elif action == "parse":
        lines.append(
            f"{out.get('title')} — {out.get('kind')}, "
            f"{out.get('chars')} of {out.get('total_chars')} "
            "characters"
            + (" (truncated at max_chars; 0 = unlimited)"
               if out.get("truncated") else "") + ":")
        lines.append(str(out.get("text") or ""))
    elif action == "lines":
        lines.append(
            f"{out.get('title')} — lines "
            f"{(out.get('offset') or 0) + 1}–"
            f"{(out.get('offset') or 0) + (out.get('count') or 0)} "
            f"of {out.get('total')} ({out.get('kind')})"
            + ("; text truncated at max_chars"
               if out.get("truncated") else "") + ":")
        lines += [f"{r['n']}. {r['text']}"
                  for r in out.get("lines") or []]
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the parsing tools to a registry."""
    context = registry.context

    def _raise(out: dict[str, Any]) -> None:
        # The brain tools keep their raising contract; the query
        # surface's named kinds map back to the organ's errors.
        from ..core.errors import NotFound, ValidationError

        kind = out.get("error_kind")
        message = str(out.get("error") or "parse failed")
        if kind == "not_found":
            raise NotFound(message)
        if kind in ("bad_input", "refused"):
            raise ValidationError(message, field="path")
        raise ParseError(message)

    @registry.register(
        "parse_file",
        description="Extract text from a document (pdf, docx, xlsx, odt, epub, html, csv, json, text).",
        capability=Capability.FS_READ,
    )
    def parse_file(path: str, *,
                   max_chars: int = DEFAULT_MAX_CHARS
                   ) -> dict[str, Any]:
        out = parsers_query("parse", path=path,
                            max_chars=max_chars, context=context)
        if not out.get("ok"):
            _raise(out)
        return {k: out[k] for k in
                ("kind", "title", "text", "chars", "total_chars",
                 "truncated", "meta")}

    @registry.register(
        "file_kind",
        description="Detect a file's format from its magic bytes.",
        capability=Capability.FS_READ,
    )
    def file_kind(path: str) -> dict[str, Any]:
        out = parsers_query("detect", path=path, context=context)
        if not out.get("ok"):
            _raise(out)
        return {"path": out["path"], "kind": out["kind"]}
