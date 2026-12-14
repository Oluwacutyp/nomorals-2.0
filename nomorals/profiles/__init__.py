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
