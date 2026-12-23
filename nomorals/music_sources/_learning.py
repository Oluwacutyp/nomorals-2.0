"""Department-learning seam for music_sources real operation paths.

Every real operation (probe, enrich, download, play, radio sweep,
directory growth, focus refresh) records success AND failure here
under its true label via the shared contract
``nomorals.core.department_learning.record_outcome`` — errored is
failure, denied is the access-path slice, stale is failure,
permission/pending is never success. Recording is fail-open: a
learning failure never breaks a play/probe/download flow. The
department organ (``department.py``) owns metrics + the stats
surface; this seam routes through it lazily so local metrics and
the shared ledger stay one truth, without an import cycle.
"""
from __future__ import annotations

import os
from typing import Any

__all__ = ["record", "learning_enabled"]

DEPARTMENT = "music_sources"


def learning_enabled() -> bool:
    """Owner override: ``NM_MUSIC_SOURCES_LEARNING=off`` stops it."""
    raw = (os.environ.get("NM_MUSIC_SOURCES_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record(action: str, success: bool, *, detail: str = "",
           latency_ms: float | None = None,
           status: str | None = None) -> dict[str, Any]:
    """Record one music_sources outcome; never raises."""
    if not learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "recorded": False,
                "reason": "owner disabled learning"}
    try:
        from .department import record_music_sources_outcome

        return record_music_sources_outcome(
            action, bool(success), detail=detail,
            latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - fall back to the shared ledger
        try:
            from ..core.department_learning import record_outcome

            if status:
                return record_outcome(DEPARTMENT, action, False,
                                      detail=detail,
                                      latency_ms=latency_ms,
                                      status=status)
            return record_outcome(DEPARTMENT, action, bool(success),
                                  detail=detail, latency_ms=latency_ms)
        except Exception as exc:  # noqa: BLE001 - fail-open learning
            return {"department": DEPARTMENT, "action": action,
                    "success": bool(success), "recorded": False,
                    "error": str(exc)}
