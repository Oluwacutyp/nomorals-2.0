"""Dated platform deadlines the radar must never sleep through.

Idea verification 2026-12-26: the radar tracked stale assumptions
but no dated platform switch, so a known breaking date could pass
silently. Each deadline names the route it touches, the date, and
the action owed; a route already handled is remembered by the
caller passing ``handled`` ids, and handled deadlines report
``handled`` instead of nagging forever. Unknown routes are never
invented: a deadline with no matching route in this codebase
reports ``route_absent`` (nothing to migrate), never ``handled``.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

# (id, route, date_iso, title, action)
DEADLINES = (
    ("wa-field-switch-2026-12-31", "whatsapp", "2026-12-31",
     "WhatsApp field switch",
     "audit every WhatsApp route for the Dec 31 field switch; "
     "migrate senders before the switch, verify live tap after"),
    ("wa-calls-account-id", "whatsapp-calls", "2026-12-31",
     "WhatsApp Calls API account id",
     "where the Calls API route is provisioned, send the account "
     "id the switch requires; absent route = nothing to migrate"),
    ("graph-v21-shutdown-2027-01-21", "meta-graph", "2027-01-21",
     "Graph API v21.0 shutdown",
     "no route may pin Graph API v21.0 past Jan 21; move pins to "
     "a supported version and re-verify"),
)


def _epoch(date_iso: str) -> float:
    return datetime.fromisoformat(date_iso).replace(
        tzinfo=timezone.utc).timestamp()


def platform_deadlines(*, now: float | None = None,
                       handled: object = (),
                       routes_present: object = None) -> list[dict]:
    """Deadline rows with honest state, soonest first.

    ``handled``: ids the owner/team already migrated (remembered,
    not re-nagged). ``routes_present``: route names actually
    provisioned in this deployment; when given, a deadline whose
    route is absent reports ``route_absent``. A bare string is
    never char-split; garbage types raise TypeError.
    """
    at = time.time() if now is None else now
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        raise TypeError("now must be a number")
    for label, value in (("handled", handled),
                         ("routes_present", routes_present)):
        if value is None and label == "routes_present":
            continue
        if isinstance(value, (str, bytes)) or not isinstance(
                value, (list, tuple, set, frozenset)):
            raise TypeError(f"{label} must be a list of ids")
        if any(not isinstance(v, str) for v in value):
            raise TypeError(f"{label} must contain only strings")
    handled_ids = set(handled or ())
    present = None if routes_present is None else set(routes_present)
    rows = []
    for did, route, date_iso, title, action in DEADLINES:
        due = _epoch(date_iso)
        if did in handled_ids:
            state = "handled"
        elif present is not None and route not in present:
            state = "route_absent"
        elif at >= due:
            state = "overdue"
        elif due - at <= 30 * 86400:
            state = "due_soon"
        else:
            state = "scheduled"
        rows.append({
            "id": did, "route": route, "date": date_iso,
            "title": title, "action": action, "state": state,
            "days_left": int((due - at) // 86400),
        })
    return sorted(rows, key=lambda r: (r["date"], r["id"]))
