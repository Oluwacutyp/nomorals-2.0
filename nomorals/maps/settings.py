"""Atlas settings + feature flags (docs 19+21 M1).

Atlas is shipped (packs, renderer, surfaces, marks): have-all
means ``enabled`` defaults ON — a missing pack is a named
rung-down, never a dark feature. Explicit ``NM_MAPS_ENABLED=0``
still turns it off.  Env-seeded,
following the repo's ``NM_*`` settings idiom (``core/config.py``):
``NM_MAPS_ENABLED`` and ``NM_MAPS_PACKS_DIR``.

M4 adds the geocoder's federation posture (doc 21 S3: local
first, federation only after owner policy permits):
``NM_MAPS_GEOCODE_FEDERATION`` — ON by default (have-all); it
only *permits* the fall-through, a provider still has to be wired
for anything to answer from outside, and local answers win first.

M5 mirrors it for routing: ``NM_MAPS_ROUTING_FEDERATION`` — ON
by default (have-all); a local no-route may fall to a wired
RouteProvider, and the honest unconfigured result is named when
none is wired.

M6 adds the live-share posture: ``NM_MAPS_LIVE_SHARE`` — permit ON by
default (have-all); the per-share ConsentStore grant remains the
gate that actually shares anything.

M9 personal marks ride the master ``enabled`` posture — marks
are part of the shipped /map surface, not a second gate.  Their
pending arms are durable in the marks store (never in-memory),
so an armed mark survives a runtime restart between the arm and
the completing pin; expiry is lazy at the store, not a timer.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

__all__ = ["MapSettings", "map_settings"]

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


def _on(source, key):
    """Have-all default ON; only an explicit off turns it off."""
    return source.get(key, "").strip().lower() not in _FALSE


@dataclass(frozen=True)
class MapSettings:
    """Atlas posture: the master flag + where packs live."""

    enabled: bool = True
    packs_dir: str = ""
    #: Owner policy for the geocoder (M4): may a query with no
    #: local answer fall through to a wired provider?  Default
    #: True (have-all) — local answer wins, federation permits.
    geocode_federation: bool = True
    #: Owner policy for the router (M5): may a route with no
    #: local answer fall through to a wired provider?  Default
    #: True (have-all) — local route wins, federation permits.
    routing_federation: bool = True
    #: Owner policy for live sharing (M6): may the broker's verbs
    #: and inbound hook run at all?  Default False — consent alone
    #: does not light the surface; this flag is the second gate.
    live_share_enabled: bool = True


def map_settings(env: Mapping[str, str] | None = None) -> MapSettings:
    """Resolve settings from ``env`` (defaults to ``os.environ``)."""
    source = os.environ if env is None else env
    return MapSettings(
        enabled=_on(source, "NM_MAPS_ENABLED"),
        packs_dir=source.get("NM_MAPS_PACKS_DIR", "").strip(),
        geocode_federation=_on(source, "NM_MAPS_GEOCODE_FEDERATION"),
        routing_federation=_on(source, "NM_MAPS_ROUTING_FEDERATION"),
        live_share_enabled=_on(source, "NM_MAPS_LIVE_SHARE"))
