"""``nm places`` — food / hotels / places search from the console.

The CLI door for the slice-1 composition
(``nomorals.tools.places.places_query``), answering identically
to the HTTP door (``GET /v1/devon/places``, slice 2) and the
brain tool (slice 3) by construction — this module only parses
console words and renders; every honesty rule lives in the
composition:

    nm places [status|home]
    nm places search [query...] [--category food|cafe|hotel|
        grocery|pharmacy|place] [--near PLACE]
        [--limit N] [--offset N] [--json]
    nm places food|cafe|hotel|grocery|pharmacy|place
        [query...] [--near PLACE]
    nm places book|reserve|order ...   (refuses spend_gate)

Live search runs only when owner policy
``NM_MAPS_GEOCODE_FEDERATION`` permits the keyless
OpenStreetMap federation; policy off answers ``not_configured``
by name.  Rating / price / opening hours / availability are
unknown from OSM and stay unknown, never invented.  No silent
default city: a search without query or near refuses.

Exit codes mirror the cmdline contract: 0 ok, 1 command failed
(spend gate, policy off, provider unavailable), 2 usage
(unknown action, extra words, garbage limit/offset, composition
``bad_input``).  ``--json`` prints the composition payload
verbatim on success and failure alike; the exit code carries
the verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

__all__ = ["_cmd_places"]

_USAGE = (
    "usage: nm places [status|home]\n"
    "       nm places search [query...] [--category "
    "food|cafe|hotel|grocery|pharmacy|place] [--near PLACE] "
    "[--limit N] [--offset N] [--json]\n"
    "       nm places food|cafe|hotel|grocery|pharmacy|place "
    "[query...] [--near PLACE]\n"
    "       nm places book|reserve|order ... (refuses spend "
    "gate — search only)")
_ACTIONS = ("status", "home", "search", "food", "cafe", "hotel",
            "grocery", "pharmacy", "place")
_SPEND_ACTIONS = ("book", "booking", "reserve", "reservation",
                  "order", "checkout", "pay")
_INT = re.compile(r"^-?\d+$")


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _parse_int(label: str, raw: Any) -> int | None:
    """Strict console integer, or None when garbage.

    ``--limit 1.5`` / ``--limit true`` refuse named here instead
    of argparse laundering or a traceback; range refusal stays
    the composition's ``bad_input`` so every door agrees.
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not _INT.match(str(raw).strip()):
        raise ValueError(f"--{label} must be an integer, "
                         f"got {raw!r}")
    return int(str(raw).strip())


def _cmd_places(args: argparse.Namespace,
                context: Any = None) -> int:
    """``nm places [action] [query...] [--near PLACE]``."""
    from ...tools.places import format_places_query, places_query

    raw_action = getattr(args, "places_action", None) or "status"
    if not isinstance(raw_action, str):
        return _usage_error(_USAGE)
    action = raw_action.strip().lower() or "status"
    rest = list(getattr(args, "places_rest", None) or [])
    if not all(isinstance(token, str) for token in rest):
        return _usage_error(_USAGE)
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS + _SPEND_ACTIONS:
        return _usage_error(
            f"unknown places action {action!r} — "
            + " | ".join(_ACTIONS) + "\n" + _USAGE)
    category = getattr(args, "category", None)
    near = getattr(args, "near", None)
    for label, value in (("category", category), ("near", near)):
        if value is not None and not isinstance(value, str):
            return _usage_error(f"--{label} must be a string")
    try:
        limit = _parse_int("limit", getattr(args, "limit", None))
        offset = _parse_int("offset",
                            getattr(args, "offset", None))
    except ValueError as exc:
        return _usage_error(str(exc))
    if action in ("status", "home") and (
            rest or category or near
            or limit is not None or offset is not None):
        # Extra words/flags after a verb that takes none refuse
        # instead of being silently ignored (decisions pattern).
        return _usage_error(_USAGE)
    try:
        payload = places_query(
            action,
            query=" ".join(rest),
            category=category or "",
            near=near or "",
            limit=10 if limit is None else limit,
            offset=0 if offset is None else offset)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("places unavailable", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    elif payload.get("ok"):
        print(format_places_query(payload))
    else:
        print(format_places_query(payload), file=sys.stderr)
    if payload.get("ok"):
        return 0
    if payload.get("error_kind") == "bad_input":
        return 2
    return 1
