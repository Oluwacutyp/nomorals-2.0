"""Location layer — MORE_TO_ADD gap 5.

Location PRIMITIVES, not location tracking. This package never
collects a position by itself: there is no GPS access, no polling,
no background thread, no watch. Every function takes a location
update SUPPLIED by the caller (e.g. the owner's phone reporting
"I'm here") and evaluates it against geofences / reminders.

PRIVACY-FIRST, enforced in code (``privacy.py``):

* Owner-only: location state belongs to the single owner household
  context; there is no multi-person location sharing here.
* Opt-in consent required: every evaluation function takes
  ``consent=True`` explicitly. ``consent=False`` (or missing) →
  ``ConsentError`` and NOTHING is evaluated, stored, or returned.
* Consent is per-person + per-scope, grantable and revocable
  (``ConsentStore``). Revoking consent makes later evaluations refuse.

UNIVERSAL — N PACKS, NIGERIA DEFAULT, NEVER A BOUNDARY: the default
place is Lagos, Nigeria (``primitives.DEFAULT_PLACE``). Any lat/lon
on Earth works through the same code; no coordinate is rejected for
not being in Nigeria.

Surfaces (``control.py``): ``/location`` in chat, ``nm location``
on the console, the ``location`` brain tool — consent, fences,
reminders, supplied-pin evaluation and live shares over the same
stores ``/map fence`` and ``/map share`` use.  The live-share
ceiling is ``NM_LOCATION_MAX_SHARE_S`` (``0`` = unlimited, the
default); staleness is ``NM_LOCATION_STALE_AFTER_S`` (``0`` =
never stale).
"""

from __future__ import annotations

from . import department, fences, geofence, live, primitives, privacy, reminders, triggers
from .control import USAGE as LOCATION_USAGE
from .control import control_location, location_root
from .fences import (
    SCOPE_GEOFENCE,
    SCOPE_REMINDERS,
    FenceStore,
    evaluate_fence_update,
    new_fence_id,
    new_reminder_id,
)
from .geofence import Geofence, circle_fence, polygon_fence
from .live import (
    LiveLocationBroker,
    LiveLocationError,
    ShareSession,
)
from .primitives import (
    DEFAULT_PLACE,
    NIGERIA_LAGOS,
    LatLon,
    Place,
    default_place,
    haversine_m,
)
from .privacy import ConsentError, ConsentStore, require_consent
from .reminders import LocationReminder, check_reminders
from .triggers import FenceState, evaluate_update

__all__ = [
    "department",
    "geofence", "live", "fences", "privacy", "primitives", "reminders",
    "triggers",
    "control_location", "location_root", "LOCATION_USAGE",
    "SCOPE_GEOFENCE", "SCOPE_REMINDERS",
    "FenceStore", "evaluate_fence_update",
    "new_fence_id", "new_reminder_id",
    "Geofence", "circle_fence", "polygon_fence",
    "LiveLocationBroker", "LiveLocationError", "ShareSession",
    "DEFAULT_PLACE", "NIGERIA_LAGOS", "LatLon", "Place",
    "default_place", "haversine_m",
    "ConsentError", "ConsentStore", "require_consent",
    "LocationReminder", "check_reminders",
    "FenceState", "evaluate_update",
]
