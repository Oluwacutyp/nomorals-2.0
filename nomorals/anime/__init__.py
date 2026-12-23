"""Anime & manga organ — lookup, schedules, pictures, favorites.

Devon's own anime suite (FEI gap wave B, owner order 2026-11-05):
title/character/staff/studio records, episode lists, the weekly
airing grid and next-episode countdowns, rankings, recommendations,
random picks, quotes, image pools and reverse image identification —
blended into her research/media organs rather than bolted on.

Data comes from public sources treated as SEEDS, never a closed
list: AniList (GraphQL) is the primary record source, Jikan
(MyAnimeList) the second seed and cross-check, waifu.pics /
nekos.best feed the image pools, trace.moe identifies a frame,
animechan serves quotes.  Every client validates the response
shape it reads — a changed API shape is a named failure, never a
crash and never a fabricated record.
"""

from .service import AnimeService, Outcome
from .sources import (
    AniListClient,
    ImagePoolClient,
    JikanClient,
    PoolHit,
    QuoteClient,
    TraceMoeClient,
)

__all__ = [
    "AniListClient",
    "AnimeService",
    "ImagePoolClient",
    "JikanClient",
    "Outcome",
    "PoolHit",
    "QuoteClient",
    "TraceMoeClient",
]


# -- department corporation surface (lazy: importing the package
# must stay cheap; the lanes/learning organ loads on first use) --
_DEPARTMENT_NAMES = (
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC", "AnimePipeline",
    "SyntheticTransport", "build_service",
    "build_synthetic_service", "capability_matrix",
    "department_status", "doctor", "health", "learning_stats",
    "lookup", "metrics", "anime_sizing", "outcome_dict",
    "qa_self_check", "record_anime_outcome",
    "run_anime_department", "search_many", "self_test",
    "specialist_registry", "speed_proof", "synthetic_queries",
)
__all__ += list(_DEPARTMENT_NAMES)


def __getattr__(name: str):
    """Lazy department surface (PEP 562)."""
    if name in _DEPARTMENT_NAMES:
        from . import department as _department

        return getattr(_department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
