"""Periodic synthesis — weekly + monthly reviews.

See :mod:`nomorals.reviews.review`: composes the focus weekly review,
adds slipped / blocked / carry-overs, aggregates weeks into months.
"""

from __future__ import annotations

from .archive import ArchiveError, ReviewArchive, archive_path, build_period_review
from .query import (
                      REVIEWS_QUERY_ACTIONS,
                      control_reviews,
                      format_reviews_query,
                      reviews_is_write,
                      reviews_query,
)
from .review import (
                      MonthlyReview,
                      WeeklyReview,
                      build_monthly_review,
                      build_weekly_review,
                      render_markdown,
)

__all__ = [
    "WeeklyReview",
    "MonthlyReview",
    "build_weekly_review",
    "build_monthly_review",
    "render_markdown",
    "ReviewArchive",
    "ArchiveError",
    "archive_path",
    "build_period_review",
    "REVIEWS_QUERY_ACTIONS", "reviews_query", "reviews_is_write",
    "format_reviews_query", "control_reviews",
]
