"""Canonical technical-analysis error.

Slice 8 (census item #7): the identical two-line ``TAError`` was defined
in 18 ``nomorals.ta`` modules (byte-identical, verified by hash before
the unification). One canonical definition lives here; every module
re-exports it, so ``from nomorals.ta.<module> import TAError`` and
``except TAError`` keep working — and all 18 spellings are now the same
class object, so a ``TAError`` raised in one module is caught by a
handler importing it from any other.
"""
from __future__ import annotations

__all__ = ["TAError"]


class TAError(Exception):
    """Raised when a TA operation cannot be completed."""
