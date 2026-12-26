"""Focus sessions + weekly review — the week layer.

See :mod:`nomorals.focus.sessions` for the design rules: sessions are
a ledger (pauses subtracted, nothing estimated), the review aggregates
and never invents, next week is derived from this week.
"""

from __future__ import annotations

from .sessions import (
    FocusSession,
    FocusTimer,
    WeeklyReview,
    build_weekly_review,
    format_duration,
    week_bounds,
)
from .query import (
    FOCUS_QUERY_ACTIONS,
    focus_is_write,
    focus_query,
    format_focus_query,
)
from .service import (
    FOCUS_VERBS,
    FocusService,
    buttons_for_focus,
    copyable,
    handle_focus_command,
    render_frame,
)

__all__ = [
    "FOCUS_QUERY_ACTIONS",
    "FocusSession",
    "FocusTimer",
    "FOCUS_VERBS",
    "FocusService",
    "WeeklyReview",
    "build_weekly_review",
    "buttons_for_focus",
    "copyable",
    "focus_is_write",
    "focus_query",
    "format_duration",
    "format_focus_query",
    "handle_focus_command",
    "render_frame",
    "week_bounds",
]
