"""``nm calendar`` — owner's personal Google Calendar, read-only.

The CLI door for the slice-1 composition
(``nomorals.tools.calendar_query.calendar_query``), answering
identically to the HTTP door (``GET /v1/devon/calendar``,
slice 2) and the brain tool ``personal_calendar`` (slice 3)
by construction — this module only parses console words and
renders; every honesty rule lives in the composition:

    nm calendar [status|home]
    nm calendar agenda [--days N] [--limit N] [--offset N]
        [--calendar-id ID] [--json]
    nm calendar search QUERY... [--days N] [--limit N]
        [--offset N] [--calendar-id ID] [--json]
    nm calendar calendars [--json]
    nm calendar get EVENT_ID [--calendar-id ID] [--json]
    nm calendar add|create|update|delete ... (refuses
        write_gate — writes are confirm-gated, separate claim)

This is the PERSONAL calendar (canonical ``gcalendar``
connector, vault resolved from the dispatch context exactly
as the service bridge resolves it).  Chat ``/calendar`` is
the CONTENT calendar and the household shared calendar is a
separate member-visible list; neither is merged in, and
``status`` names every stack.  Attendee addresses are never
echoed (count only).  Not connected answers
``not_configured`` and provider failure
``provider_unavailable`` — never an empty agenda dressed as
"nothing on".

Exit codes mirror the cmdline contract: 0 ok, 1 command
failed (write gate, not configured, provider unavailable),
2 usage (unknown action, extra words, garbage days/limit/
offset, composition ``bad_input``).  ``--json`` prints the
composition payload verbatim on success and failure alike;
the exit code carries the verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

__all__ = ["_cmd_calendar"]

_USAGE = (
    "usage: nm calendar [status|home]\n"
    "       nm calendar agenda [--days N] [--limit N] "
    "[--offset N] [--calendar-id ID] [--json]\n"
    "       nm calendar search QUERY... [--days N] "
    "[--limit N] [--offset N] [--calendar-id ID] [--json]\n"
    "       nm calendar calendars [--json]\n"
    "       nm calendar get EVENT_ID [--calendar-id ID] "
    "[--json]\n"
    "       nm calendar add|create|update|delete ... "
    "(refuses write gate — read-only)")
_ACTIONS = ("status", "home", "agenda", "search",
            "calendars", "get")
_WRITE_ACTIONS = ("add", "create", "create_event", "update",
                  "update_event", "delete", "delete_event",
                  "remove", "cancel")
_INT = re.compile(r"^-?\d+$")


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _parse_int(label: str, raw: Any) -> int | None:
    """Strict console integer, or None when garbage.

    ``--days 1.5`` / ``--days true`` refuse named here instead
    of argparse laundering or a traceback; range refusal stays
    the composition's ``bad_input`` so every door agrees.
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not _INT.match(str(raw).strip()):
        raise ValueError(f"--{label} must be an integer, "
                         f"got {raw!r}")
    return int(str(raw).strip())


def _cmd_calendar(args: argparse.Namespace,
                  context: Any = None) -> int:
    """``nm calendar [action] [words...] [--days N]``."""
    from ...tools.calendar_query import (calendar_query,
                                         format_calendar_query)

    raw_action = getattr(args, "calendar_action", None) \
        or "status"
    if not isinstance(raw_action, str):
        return _usage_error(_USAGE)
    action = raw_action.strip().lower() or "status"
    rest = list(getattr(args, "calendar_rest", None) or [])
    if not all(isinstance(token, str) for token in rest):
        return _usage_error(_USAGE)
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS + _WRITE_ACTIONS:
        return _usage_error(
            f"unknown calendar action {action!r} — "
            + " | ".join(_ACTIONS) + "\n" + _USAGE)
    calendar_id = getattr(args, "calendar_id", None)
    if calendar_id is not None and \
            not isinstance(calendar_id, str):
        return _usage_error("--calendar-id must be a string")
    try:
        days = _parse_int("days", getattr(args, "days", None))
        limit = _parse_int("limit",
                           getattr(args, "limit", None))
        offset = _parse_int("offset",
                            getattr(args, "offset", None))
    except ValueError as exc:
        return _usage_error(str(exc))
    # Extra words/flags after a verb that takes none refuse
    # instead of being silently ignored (places pattern);
    # only provided parameters pass through, so defaults
    # cannot launder a status+args call into a clean status.
    if action in ("status", "home") and (
            rest or calendar_id or days is not None
            or limit is not None or offset is not None):
        return _usage_error(_USAGE)
    if action in ("agenda", "calendars") and rest:
        return _usage_error(_USAGE)
    if action == "get" and len(rest) > 1:
        return _usage_error(_USAGE)
    kw: dict[str, Any] = {}
    if days is not None:
        kw["days"] = days
    if limit is not None:
        kw["limit"] = limit
    if offset is not None:
        kw["offset"] = offset
    if calendar_id:
        kw["calendar_id"] = calendar_id
    if action == "search":
        kw["query"] = " ".join(rest)
    if action == "get" and rest:
        kw["event_id"] = rest[0]
    try:
        payload = calendar_query(action, context=context, **kw)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("calendar unavailable", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    elif payload.get("ok"):
        print(format_calendar_query(payload))
    else:
        print(format_calendar_query(payload), file=sys.stderr)
    if payload.get("ok"):
        return 0
    if payload.get("error_kind") == "bad_input":
        return 2
    return 1
