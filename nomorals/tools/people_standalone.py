"""Brain tool ``people`` — the people identity spine.

The brain front door over ``nomorals.people.service.PeopleService``
(the same service chat ``/people``'s store and ``nm people`` use).
Closeness is derived by the store from interaction counters, never
assigned; notes are append-only.

Actions: list | show | add | note | search | closeness | status.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..people.service import (
    PeopleService,
    person_buttons,
    render_people,
    render_people_status,
    render_person,
)

__all__ = ["handle_people", "register"]

_ACTIONS = ("list", "show", "add", "note", "search", "closeness",
            "status")


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def handle_people(context: Any = None, *, service: Any = None,
                  **kwargs: Any) -> dict[str, Any]:
    """One ``people`` tool call. Never raises."""
    action = str(kwargs.get("action", "list") or "list").strip().lower()
    own = service is None
    if own:
        service = PeopleService.from_context(context)
    try:
        limit = _int_or_none(kwargs.get("limit"))
        ref = str(kwargs.get("name") or kwargs.get("ref")
                  or kwargs.get("person_id") or "")
        if action == "list":
            people = service.list(limit=limit)
            return {"ok": True, "people": people, "count": len(people),
                    "buttons": person_buttons(people),
                    "reply": render_people(people)}
        if action == "search":
            query = str(kwargs.get("query") or kwargs.get("q") or ref)
            if not query.strip():
                return {"ok": False, "error": "search needs query=<text>"}
            people = service.search(query, limit=limit)
            return {"ok": True, "people": people, "count": len(people),
                    "buttons": person_buttons(people),
                    "reply": render_people(
                        people, title=f"matches for {query!r}")}
        if action == "show":
            if not ref:
                return {"ok": False, "error": "show needs name=<person>"}
            person = service.show(ref)
            if person is None:
                matches = service.search(ref)
                if len(matches) > 1:
                    return {"ok": False,
                            "error": f"{len(matches)} matches for "
                                     f"{ref!r} — be more specific",
                            "people": matches,
                            "buttons": person_buttons(matches),
                            "reply": render_people(
                                matches,
                                title=f"matches for {ref!r}")}
                return {"ok": False,
                        "error": f"no one matching {ref!r} — "
                                 f"/people add {ref} first"}
            return {"ok": True, "person": person,
                    "buttons": person_buttons([person]),
                    "reply": render_person(person)}
        if action == "add":
            name = str(kwargs.get("name") or "").strip()
            if not name:
                return {"ok": False, "error": "add needs name=<person>"}
            person = service.add(
                name, person_id=str(kwargs.get("person_id") or ""))
            return {"ok": True, "person": person,
                    "buttons": person_buttons([person]),
                    "reply": render_person(person)}
        if action == "note":
            text = str(kwargs.get("text") or kwargs.get("note") or "")
            if not ref or not text.strip():
                return {"ok": False,
                        "error": "note needs name=<person> text=<note>"}
            result = service.note(ref, text)
            if result is None:
                return {"ok": False,
                        "error": f"no one matching {ref!r} — "
                                 f"/people add {ref} first"}
            person = result["person"]
            return {"ok": True, **result,
                    "buttons": person_buttons([person]),
                    "reply": render_person(service.show(
                        person["person_id"]) or person)}
        if action == "closeness":
            result = service.closeness(ref, limit=limit)
            if not result.get("ok"):
                return result
            if "person" in result:
                row = result["person"]
                reply = render_people(
                    [row], title=f"closeness — {row['display_name']}")
                return {**result, "buttons": person_buttons([row]),
                        "reply": reply}
            ranking = result["ranking"]
            return {**result, "buttons": person_buttons(ranking),
                    "reply": render_people(
                        ranking, title="closeness ranking")}
        if action == "status":
            status = service.status()
            return {**status, "reply": render_people_status(status)}
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    except (ValueError, TypeError, PermissionError, KeyError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if own:
            service.close()


def register(registry: Any) -> None:
    """Attach the ``people`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "people",
        description=(
            "The people identity spine — one durable record per "
            "person, closeness derived from interaction counters: "
            "action=list|show|add|note|search|closeness|status. "
            "show/note/closeness take name (id, exact name, or "
            "unique match); note also takes text; add takes name "
            "(optional person_id); search takes query; closeness "
            "with no name returns the ranking plus reconnect "
            "candidates (close contacts gone quiet)."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list | show | add | note | search | "
                      "closeness | status",
            "name": "str — person name or id (show/add/note/closeness)",
            "person_id": "str — explicit id (add; default: name slug)",
            "text": "str — note text (note)",
            "query": "str — search text (search)",
            "limit": "int — max results; 0 = unlimited (default)",
        },
    )
    def _people_tool(**kwargs: Any) -> dict[str, Any]:
        return handle_people(context, **kwargs)
