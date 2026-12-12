"""Behavioural fabric / commitment ledger — the obligation layer.

See :mod:`nomorals.commitments.ledger` for the design rules: extract
only explicit promises, append-only audit, reliability from the ledger
alone, universal language packs.
"""

from __future__ import annotations

from .ledger import (
    Commitment,
    CommitmentLedger,
    LedgerEntry,
    extract_commitments,
    format_deadline,
    nudge_text,
    parse_deadline,
    register_language_pack,
    LANGUAGE_PACKS,
)
from .service import (
    COMMITMENT_VERBS,
    CommitmentService,
    buttons_for_commitments,
    copyable,
    handle_commitments_command,
    render_frame,
)

__all__ = [
    "Commitment",
    "CommitmentLedger",
    "LedgerEntry",
    "extract_commitments",
    "format_deadline",
    "nudge_text",
    "parse_deadline",
    "register_language_pack",
    "LANGUAGE_PACKS",
    "CommitmentService",
    "COMMITMENT_VERBS",
    "buttons_for_commitments",
    "copyable",
    "handle_commitments_command",
    "render_frame",
]
