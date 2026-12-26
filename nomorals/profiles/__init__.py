"""Switchable per-person profiles (profile-runtime Track B)."""

from .service import ProfileService, render_profile, render_profiles
from .store import (
    DEFAULT_DEVON_PROFILE_ID,
    DEFAULT_OWNER_PROFILE_ID,
    Profile,
    ProfileStore,
)

__all__ = [
    "DEFAULT_DEVON_PROFILE_ID",
    "DEFAULT_OWNER_PROFILE_ID",
    "Profile",
    "ProfileService",
    "ProfileStore",
    "render_profile",
    "render_profiles",
]

# -- wave-230 composed query (lazy: query.py reaches the service
# and department lazily, so importing the package stays cheap) --
_QUERY_NAMES = (
    "PROFILES_QUERY_ACTIONS", "profiles_is_write",
    "profiles_query", "format_profiles_query",
)
__all__ += list(_QUERY_NAMES)


def __getattr__(name: str):
    """Lazy query surface (PEP 562)."""
    if name in _QUERY_NAMES:
        from . import query as _query

        return getattr(_query, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
