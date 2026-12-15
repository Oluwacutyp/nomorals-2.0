"""Contract review for documents — a bridge, not a second reviewer.

The contract playbook lives in :mod:`nomorals.legal.contracts`
(``review_contract``: clause extraction, playbook rules, letter
grade, rights extraction, ``format_review``). This module only does
the documents-side half: parse any supported file into a
:class:`~nomorals.documents.model.Document`, hand its text to the
legal reviewer, and carry the review back — plus the version-to-version
comparison (review v1, review v2, diff the findings) that only makes
sense once documents have versions (see
:mod:`nomorals.documents.versions`).

Deliberately thin: no rule, playbook, or grade lives here, so a fix
to the legal playbook fixes document contract review too. The legal
import is lazy (inside the call) so importing ``nomorals.documents``
never drags the legal package in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import DocumentError
from .model import Document, full_text
from .parsers import parse_bytes, parse_path

__all__ = [
    "contract_review_available",
    "review_document_contract",
    "format_contract_reply",
    "diff_document_contract",
]


def contract_review_available() -> bool:
    """True when the legal contract reviewer imports cleanly."""
    try:
        from ..legal import contracts as _contracts  # noqa: F401
        return hasattr(_contracts, "review_contract")
    except Exception:  # noqa: BLE001 - availability probe, never raise
        return False


def _load_text(doc: Document | bytes | str | Path, *,
               filename: str = "") -> tuple[Document, str]:
    if isinstance(doc, Document):
        parsed = doc
    elif isinstance(doc, (str, Path)) and not isinstance(doc, bytes):
        parsed = parse_path(Path(doc))
    else:
        parsed = parse_bytes(bytes(doc), filename=filename)
    text = full_text(parsed)
    if not text.strip():
        raise DocumentError("contract review needs readable text; "
                            "the document parsed empty", kind="parse")
    return parsed, text


def review_document_contract(doc: Document | bytes | str | Path, *,
                             contract_type: str = "auto",
                             filename: str = "") -> Any:
    """Review a contract document with the legal playbook.

    ``doc`` is a parsed :class:`Document`, raw bytes, or a file path.
    Returns the legal :class:`~nomorals.legal.contracts.Review`
    (``contract_type``, ``score``, ``grade``, ``findings``,
    ``clauses_seen``, ``rights``) — never raises on bad contract text;
    the legal reviewer fails closed to a low-information review, and
    an unparseable document raises :class:`DocumentError`.
    """
    from ..legal.contracts import review_contract

    _, text = _load_text(doc, filename=filename)
    return review_contract(text, contract_type=contract_type)


def format_contract_reply(review: Any, *, style: str = "full",
                          title: str = "") -> str:
    """Plain-language reply for a legal review.

    Delegates to ``legal.contracts.format_review`` (disclaimer always
    attached); ``title`` prefixes the document's name when given.
    """
    from ..legal.contracts import format_review

    rendered = format_review(review, style=style)
    if title:
        return f"Contract: {title}\n{rendered}"
    return rendered


def diff_document_contract(old: Document | bytes | str | Path,
                           new: Document | bytes | str | Path, *,
                           contract_type: str = "auto") -> Any:
    """Review two versions of a contract and diff the findings.

    Returns the legal ``ReviewDiff`` (``old_grade``/``new_grade``,
    ``resolved_findings``, ``new_findings``) — the version-aware half
    of contract review, built on :func:`review_document_contract`.
    """
    from ..legal.contracts import compare_reviews

    return compare_reviews(
        review_document_contract(old, contract_type=contract_type),
        review_document_contract(new, contract_type=contract_type))
