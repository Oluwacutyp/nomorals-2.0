"""Documents caps — every converted hard cap in the package, resolved.

Each resolver returns the live value of its ``NM_DOCUMENTS_*`` env knob
(read at call time, so a knob takes effect without a restart); ``0``
means unlimited. Defaults reproduce today's behaviour, except where
today's behaviour silently drops user-visible content — those default
to unlimited (see :func:`max_json_depth`,
:func:`max_xml_parse_depth` and :func:`max_read_chars`), the same rule as
:mod:`nomorals.games.limits`.

Hostile-input guards (package/part sizes, XML depth and element
counts, InDesign nesting depth, the OCR page window, the formula-cell
bound) keep today's finite defaults: they are protective bounds in the
sense of :mod:`nomorals.core.limits` — a hostile ``.docx``/``.indd``
must fail with an error, never blow up the box — and ``0`` opts into
unlimited explicitly. The registry lives in :mod:`nomorals.core.limits`;
the caps-status view (``/core caps``, ``nm core caps``) lists every
knob here.
"""

from __future__ import annotations

__all__ = [
    "max_package_bytes",
    "max_part_bytes",
    "max_xml_depth",
    "max_xml_elements",
    "max_item_depth",
    "max_group_depth",
    "max_ocr_pages",
    "max_json_depth",
    "max_xml_parse_depth",
    "max_sheet_cells",
    "max_read_chars",
]


def _resolve(env_key: str, default: int, *, what: str,
             protective: bool = False) -> int:
    """Env value: unset/invalid -> ``default``; 0 -> unlimited (0)."""
    from ..core.limits import register_cap

    return int(register_cap(env_key, default, area="documents", what=what,
                            protective=protective))


def max_package_bytes() -> int:
    """Largest total (decompressed) size of an OOXML package, bytes.

    Zip-bomb guard shared by the word/sheets/decks package readers
    (default 64 MiB). Set ``NM_DOCUMENTS_MAX_PACKAGE_BYTES=0`` for
    unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_PACKAGE_BYTES", 64 * 1024 * 1024,
                    what="largest total size of an OOXML package, bytes",
                    protective=True)


def max_part_bytes() -> int:
    """Largest single part inside an OOXML package, bytes.

    Default 32 MiB. Set ``NM_DOCUMENTS_MAX_PART_BYTES=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_PART_BYTES", 32 * 1024 * 1024,
                    what="largest single part in an OOXML package, bytes",
                    protective=True)


def max_xml_depth() -> int:
    """Deepest XML nesting accepted in one OOXML part (default 100).

    Set ``NM_DOCUMENTS_MAX_XML_DEPTH=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_XML_DEPTH", 100,
                    what="deepest XML nesting accepted in an OOXML part",
                    protective=True)


def max_xml_elements() -> int:
    """Most elements in one OOXML part (default 500,000).

    Set ``NM_DOCUMENTS_MAX_XML_ELEMENTS=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_XML_ELEMENTS", 500_000,
                    what="most elements in one OOXML part",
                    protective=True)


def max_item_depth() -> int:
    """Deepest InDesign page-item nesting kept (default 100).

    Deeper items are left out with a warning, and cycles are still
    caught by the item-path check. Set
    ``NM_DOCUMENTS_MAX_ITEM_DEPTH=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_ITEM_DEPTH", 100,
                    what="deepest InDesign page-item nesting kept",
                    protective=True)


def max_group_depth() -> int:
    """Deepest InDesign style-group nesting kept (default 100).

    Deeper groups are left out with a warning; groups listed twice are
    still caught by the seen-set check. Set
    ``NM_DOCUMENTS_MAX_GROUP_DEPTH=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_GROUP_DEPTH", 100,
                    what="deepest InDesign style-group nesting kept",
                    protective=True)


def max_ocr_pages() -> int:
    """Most pages OCR'd from one PDF by default (default 25).

    Fail-fast, never a silent cut: a wider window raises with a hint
    to pass a larger ``max_pages``. Set
    ``NM_DOCUMENTS_OCR_MAX_PAGES=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_OCR_MAX_PAGES", 25,
                    what="most pages OCR'd from one PDF by default",
                    protective=True)


def max_json_depth() -> int:
    """Deepest JSON nesting lowered into a document (default unlimited).

    The old hard cut at 6 silently replaced deeper values with a
    ``[nested too deep — truncated]`` marker, so the default here is
    unlimited (0); set the knob to opt back into a cap.
    """
    return _resolve("NM_DOCUMENTS_JSON_MAX_DEPTH", 0,
                    what="deepest JSON nesting lowered into a document")


def max_xml_parse_depth() -> int:
    """Deepest XML nesting lowered into a document (default unlimited).

    The old hard cut at 6 silently dropped deeper elements with no
    marker at all, so the default here is unlimited (0); set the knob
    to opt back into a cap.
    """
    return _resolve("NM_DOCUMENTS_XML_MAX_DEPTH", 0,
                    what="deepest XML nesting lowered into a document")


def max_sheet_cells() -> int:
    """Most formula cells recalculated in one workbook (default 1M).

    Fail-fast: over the bound raises instead of silently skipping
    cells. Set ``NM_DOCUMENTS_MAX_SHEET_CELLS=0`` for unlimited.
    """
    return _resolve("NM_DOCUMENTS_MAX_SHEET_CELLS", 1_000_000,
                    what="most formula cells recalculated in one workbook",
                    protective=True)


def max_read_chars() -> int:
    """Most characters of full text a ``documents`` read returns
    (default unlimited).

    The old hard cut at 4,000 characters silently dropped the rest of
    the document from the read reply, so the default here is unlimited
    (0) — the same rule as :func:`max_json_depth` and
    :func:`max_xml_parse_depth`: a bound that silently drops
    user-visible content defaults to unlimited. Set the knob to opt
    back into a cap, e.g. ``NM_DOCUMENTS_READ_MAX_CHARS=4000`` to
    restore the old cut.
    """
    return _resolve("NM_DOCUMENTS_READ_MAX_CHARS", 0,
                    what="most characters of full text a documents read "
                         "returns")


# Populate the central registry at import so the caps-status view is
# complete without a prior call (same pattern as media/caps.py).
for _resolver in (max_package_bytes, max_part_bytes, max_xml_depth,
                  max_xml_elements, max_item_depth, max_group_depth,
                  max_ocr_pages, max_json_depth, max_xml_parse_depth,
                  max_sheet_cells, max_read_chars):
    _resolver()
del _resolver
