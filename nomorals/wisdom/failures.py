"""wisdom failure ledger seam: core ledger truth + dept learning.

Wave-13. wisdom failures were journaled only into the shared core
ledger, so the wisdom department never learned from them. This
seam keeps ONE failure truth — entries still land in
``nomorals.core.failures`` exactly as before, readable by every
existing surface — and additionally teaches department learning
under the outcome's true label (``errored`` failure by default;
``denied`` for a protective hold, ``success`` for a recovery).
Fail-open, never raises.
"""
from __future__ import annotations

from ..core.failures import (  # noqa: F401 - re-exported ledger reads
    Failure,
    clear_failures,
    failure_count,
    format_failures,
    recent_failures,
)
from ..core.failures import record_failure as _core_record_failure

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures"]


def record_failure(site: str, exc: BaseException, *,
                   label: str = "errored") -> None:
    """Journal ``exc`` (core ledger) and teach wisdom learning."""
    _core_record_failure(site, exc)
    try:
        from .learning import record_failure_outcome
        record_failure_outcome(str(site or "wisdom"), exc,
                               label=label)
    except Exception:  # noqa: BLE001 - learning never breaks work
        pass
