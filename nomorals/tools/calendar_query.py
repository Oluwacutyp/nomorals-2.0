"""calendar_query — personal-calendar query composition (6b).

The calendar plane is fragmented (scout D6): the canonical
personal calendar is the ``gcalendar`` connector (OAuth,
confirm-gated writes, chat door ``/gcal``); a second async
stack (``integrations/calendar_integration.py``) re-implements
Google with its own token/sync store; the household shared
calendar is a separate member-visible list; and chat
``/calendar`` is the *content* calendar, not personal events.
There is no brain tool, CLI, or HTTP door for the personal
calendar — plain-word "what's on my calendar tomorrow" only
works if the brain discovers the generic service bridge.

First slice, mirroring the places/weather parity compositions:
ONE composed, read-only query surface over the canonical
``gcalendar`` connector that every future door (brain tool,
CLI, HTTP, chat) delegates to, so answers are identical by
construction and the fragmentation is named in every status
answer instead of hidden.  No new network code, no new
credential path: the connector is built exactly as the
service bridge builds it (vault from context, else
``open_vault``), or injected by tests/wiring.

Honesty rules:

* garbage refuses structured (``bad_input``) before the
  connector is touched — bool/non-int days/limit/offset,
  unknown action, non-string query/calendar_id/event_id,
  unknown kwargs, days outside 1..31 (never laundered);
* not connected / locked vault / provider failure are named
  (``not_configured`` / ``provider_unavailable``) — never an
  empty agenda dressed as "nothing on";
* event rows carry only id/title/start/end/all_day/location/
  status/attendee_count — attendee and organizer addresses
  are never echoed; rows with no usable id/title/start are
  dropped and counted, never repaired;
* paging is measured: one extra row is probed so
  ``has_more`` is a fact, not a guess;
* writes (add/create/update/delete) are NOT this slice:
  they refuse ``write_gate`` by name — the connector's
  confirm/checkpoint flow is a separate claim;
* ``status``/``home`` touch nothing — no vault, no socket —
  and name every stack/door so no door can claim the whole
  calendar when it only sees one stack.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

__all__ = ["calendar_query", "format_calendar_query", "ACTIONS",
           "STACKS"]

ACTIONS = ("status", "home", "agenda", "search", "calendars",
           "get")
_WRITE_ACTIONS = ("add", "create", "create_event", "update",
                  "update_event", "delete", "delete_event",
                  "remove", "cancel")
_SOURCE = "Google Calendar (gcalendar connector)"

#: Every calendar-shaped stack/door, named so status answers
#: cannot overclaim.  Only ``gcalendar`` is read by this slice.
STACKS = (
    {"id": "gcalendar", "canonical": True,
     "what": "owner's Google Calendar via OAuth connector; "
             "confirm-gated writes",
     "doors": ("chat /gcal", "service bridge service_call",
                   "HTTP GET /v1/devon/calendar")},
    {"id": "integrations.calendar_integration",
     "canonical": False,
     "what": "second async Google stack, own token/sync store; "
             "CalDAV/browser advertised only, never implemented",
     "doors": ("/integrations calendar (index only)",)},
    {"id": "household.shared_calendar", "canonical": False,
     "what": "member-visible shared list (title/ts/person), "
             "not synced with Google",
     "doors": ("chat /household calendar",)},
    {"id": "content_calendar", "canonical": False,
     "what": "chat /calendar is the unified CONTENT calendar "
             "(drafts/series/posts), not personal events",
     "doors": ("chat /calendar",)},
)

_ALLOWED = {"days", "limit", "offset", "query", "calendar_id",
            "event_id"}


def _bad(action: str, msg: str,
         kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "action": action, "error_kind": kind,
            "error": msg, "source": _SOURCE}


def _int_arg(value: Any, name: str, lo: int,
             hi: int) -> int | str:
    """Validated int, or an error string.  Bool is not an int
    here, and out-of-range refuses instead of clamping."""
    if isinstance(value, bool) or not isinstance(value, int):
        return f"{name} must be an integer"
    if not lo <= value <= hi:
        return f"{name} must be between {lo} and {hi}"
    return value


def _default_connector(context: Any) -> Any:
    """Build gcalendar exactly as the service bridge does."""
    from ..connectors.registry import create_connector

    vault = getattr(context, "vault", None)
    if vault is None:
        from ..accounts.vault import open_vault

        vault = open_vault(getattr(context, "db", None),
                           context=context)
    return create_connector("gcalendar", vault)


def _when(node: Any) -> tuple[str, bool] | None:
    """(start/end text, all_day) from a Google date/dateTime
    node, or None when neither is a usable string."""
    if not isinstance(node, dict):
        return None
    stamp = node.get("dateTime")
    if isinstance(stamp, str) and stamp.strip():
        return stamp.strip(), False
    day = node.get("date")
    if isinstance(day, str) and day.strip():
        return day.strip(), True
    return None


def _row(event: Any) -> dict[str, Any] | None:
    if not isinstance(event, dict):
        return None
    event_id = event.get("id")
    title = event.get("summary")
    start = _when(event.get("start"))
    if not isinstance(event_id, str) or not event_id.strip() \
            or not isinstance(title, str) or not title.strip() \
            or start is None:
        return None
    end = _when(event.get("end"))
    attendees = event.get("attendees")
    location = event.get("location")
    status = event.get("status")
    return {
        "id": event_id.strip(),
        "title": title.strip(),
        "start": start[0],
        "end": end[0] if end else None,
        "all_day": start[1],
        "location": location.strip()
        if isinstance(location, str) and location.strip()
        else None,
        "status": status.strip()
        if isinstance(status, str) and status.strip() else None,
        # Count only: addresses are personal data and no door
        # needs them to answer "what's on".
        "attendee_count": len(attendees)
        if isinstance(attendees, list) else 0,
    }


def _status(action: str) -> dict[str, Any]:
    return {
        "ok": True, "action": action, "source": _SOURCE,
        "canonical_stack": "gcalendar",
        "stacks": [dict(s) for s in STACKS],
        "actions": list(ACTIONS),
        "writes": "write_gate — create/update/delete need the "
                  "connector confirm/checkpoint claim",
        "doors": "HTTP GET /v1/devon/calendar wired; brain "
                 "tool, CLI and chat delegation are follow-on "
                 "claims; chat /gcal and the generic service "
                 "bridge also reach the personal calendar",
    }


def calendar_query(action: Any = "status", *,
                   connector: Any = None,
                   context: Any = None,
                   now: datetime | None = None,
                   **kw: Any) -> dict[str, Any]:
    """One composed personal-calendar read.

    ``connector``/``now`` are the test/wiring seams; doors
    pass ``context`` so the vault resolves as the bridge's.
    """
    if not isinstance(action, str) or not action.strip():
        return _bad(str(action), "action must be a string")
    action = action.strip().lower()
    if action in _WRITE_ACTIONS:
        return _bad(action,
                    "calendar writes are confirm-gated and "
                    "not part of this read slice",
                    kind="write_gate")
    if action not in ACTIONS:
        return _bad(action, f"unknown action {action!r}; "
                            f"expected one of {ACTIONS}")
    unknown = sorted(set(kw) - _ALLOWED)
    if unknown:
        return _bad(action,
                    f"unknown argument(s): {', '.join(unknown)}")
    if action in ("status", "home"):
        if kw:
            return _bad(action, f"{action} takes no arguments")
        return _status(action)

    days = _int_arg(kw.get("days", 7), "days", 1, 31)
    if isinstance(days, str):
        return _bad(action, days)
    limit = _int_arg(kw.get("limit", 20), "limit", 1, 50)
    if isinstance(limit, str):
        return _bad(action, limit)
    offset = _int_arg(kw.get("offset", 0), "offset", 0, 500)
    if isinstance(offset, str):
        return _bad(action, offset)
    query = kw.get("query", "")
    if not isinstance(query, str):
        return _bad(action, "query must be a string")
    query = query.strip()
    calendar_id = kw.get("calendar_id", "primary")
    if not isinstance(calendar_id, str) \
            or not calendar_id.strip():
        return _bad(action, "calendar_id must be a string")
    calendar_id = calendar_id.strip()
    event_id = kw.get("event_id", "")
    if not isinstance(event_id, str):
        return _bad(action, "event_id must be a string")
    event_id = event_id.strip()
    if action == "search" and not query:
        return _bad(action, "search needs a query")
    if action == "agenda" and query:
        return _bad(action, "agenda takes no query; use search")
    if action == "get" and not event_id:
        return _bad(action, "get needs an event_id")
    if action != "get" and event_id:
        return _bad(action, "event_id is only for get")
    if now is not None and not isinstance(now, datetime):
        return _bad(action, "now must be a datetime")

    if connector is None:
        try:
            connector = _default_connector(context)
        except Exception as exc:  # vault locked / unbuilt
            return _bad(action,
                        f"calendar not configured: {exc}",
                        kind="not_configured")
    try:
        if action == "calendars":
            items = connector.list_calendars()
            rows = [
                {"id": str(c["id"]), "name": str(c.get("summary")
                                                 or c["id"]),
                 "primary": bool(c.get("primary"))}
                for c in items if isinstance(c, dict)
                and isinstance(c.get("id"), str) and c["id"]
            ] if isinstance(items, list) else []
            return {"ok": True, "action": action,
                    "source": _SOURCE, "rows": rows,
                    "count": len(rows)}
        if action == "get":
            event = connector.get_event(
                event_id, calendar_id=calendar_id)
            row = _row(event)
            if row is None:
                return _bad(action,
                            "event payload had no usable "
                            "id/title/start",
                            kind="provider_unavailable")
            return {"ok": True, "action": action,
                    "source": _SOURCE, "row": row,
                    "calendar_id": calendar_id}
        start_at = now or datetime.now(timezone.utc)
        if start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone.utc)
        # Probe one extra row so has_more is measured.
        probe = offset + limit + 1
        data = connector.list_events(
            calendar_id=calendar_id,
            time_min=start_at.isoformat(),
            time_max=(start_at
                      + timedelta(days=days)).isoformat(),
            query=query, max_results=probe)
    except Exception as exc:
        return _bad(action, f"calendar provider failed: {exc}",
                    kind="provider_unavailable")

    events = data.get("events") if isinstance(data, dict) \
        else None
    if not isinstance(events, list):
        return _bad(action, "calendar payload had no event list",
                    kind="provider_unavailable")
    rows, dropped = [], 0
    for event in events:
        row = _row(event)
        if row is None:
            dropped += 1
        else:
            rows.append(row)
    rows.sort(key=lambda r: (r["start"], r["id"]))
    page = rows[offset:offset + limit]
    return {
        "ok": True, "action": action, "source": _SOURCE,
        "calendar_id": calendar_id, "days": days,
        "query": query or None,
        "time_zone": data.get("time_zone") or None,
        "rows": page, "count": len(page),
        "has_more": len(rows) > offset + limit
        or bool(data.get("next_page_token")),
        "dropped": dropped,
    }


def format_calendar_query(result: dict[str, Any]) -> str:
    """One human rendering every door can share."""
    if not isinstance(result, dict) or not result.get("ok"):
        msg = (result or {}).get("error", "calendar unavailable")
        return f"📅 calendar: {msg}"
    action = result.get("action")
    if action in ("status", "home"):
        lines = ["📅 personal calendar — canonical stack: "
                 "gcalendar (Google, OAuth)"]
        for stack in result.get("stacks", []):
            mark = "canonical" if stack.get("canonical") \
                else "separate"
            lines.append(f"- {stack['id']} ({mark}): "
                         f"{stack['what']}")
        lines.append(f"writes: {result.get('writes')}")
        return "\n".join(lines)
    if action == "calendars":
        if not result["rows"]:
            return "📅 no calendars returned by Google"
        return "\n".join(
            f"📅 {r['name']} ({r['id']})"
            + (" · primary" if r["primary"] else "")
            for r in result["rows"])
    rows = [result["row"]] if action == "get" \
        else result.get("rows", [])
    if not rows:
        return ("📅 nothing on the calendar in that window "
                "(checked Google Calendar)")
    lines = []
    for row in rows:
        when = row["start"] + (" (all day)" if row["all_day"]
                               else "")
        extra = f" @ {row['location']}" if row["location"] \
            else ""
        lines.append(f"📅 {when} — {row['title']}{extra}")
    if result.get("has_more"):
        lines.append("… more events beyond this page")
    return "\n".join(lines)
