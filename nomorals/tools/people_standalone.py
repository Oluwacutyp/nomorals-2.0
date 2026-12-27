"""Brain tool ``people`` — the people identity spine.

The brain front door over the one composed ``people_query``
(wave 232; the same query chat ``/people``, ``nm people``,
the department tool and ``GET/POST /v1/devon/people``
delegate to).  Closeness is derived by the store from
interaction counters, never assigned; notes are append-only.
Owner-context only: an ``actor`` naming anyone else (or
blank) is refused fail-closed.

Actions: status | home | actions | list | search | show |
closeness | distribution | reconnect | graph | neighbours |
path | duplicates | config | capabilities | doctor | health |
metrics | learning | lanes | department | qa | add | note |
link | gift | obligation | obligation_status | merge |
import | export.  Legacy result shapes for list/search/show/
add/note/closeness/status are rebuilt here.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..people.service import (
    person_buttons,
    render_people,
    render_people_status,
    render_person,
)

__all__ = ["handle_people", "register"]

_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "closeness", "distribution", "reconnect", "graph",
    "neighbours", "path", "duplicates", "config",
    "capabilities", "doctor", "health", "metrics", "learning",
    "lanes", "department", "qa", "add", "note", "link", "gift",
    "obligation", "obligation_status", "merge", "import",
    "export")
_FIELDS = {
    "action", "actor", "query", "q", "ref", "name", "person_id",
    "text", "note", "other_ref", "kind", "description",
    "direction", "value_minor", "currency", "date", "what",
    "deadline", "commitment_id", "obligation_id", "status",
    "keep_id", "merge_id", "confirm", "rows", "people",
    "depth", "days", "min_closeness", "limit", "offset",
}
_LIST_ACTIONS = ("list", "search", "closeness", "reconnect",
                 "graph", "neighbours", "duplicates", "actions",
                 "capabilities", "department", "export",
                 "import")


def _parse_limit(value: Any) -> int | None:
    """Legacy limit: absent/0 = unlimited (the documented
    knob); garbage (``"false"``, bool, negative) refuses
    instead of laundering into unlimited."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("limit must be an integer (0 = unlimited)")
    if isinstance(value, str):
        text = value.strip()
        if not text.lstrip("+").isdigit():
            raise ValueError(
                "limit must be an integer (0 = unlimited)")
        value = int(text)
    if not isinstance(value, int) or value < 0:
        raise ValueError("limit must be an integer (0 = unlimited)")
    return value or None


def handle_people(context: Any = None, *, service: Any = None,
                  **kwargs: Any) -> dict[str, Any]:
    """One ``people`` tool call. Never raises."""
    from ..people.query import people_query
    from ..people.service import people_config

    raw_action = kwargs.get("action", "list")
    if raw_action is not None and not isinstance(raw_action, str):
        return {"ok": False, "error": "action must be a string"}
    action = str(raw_action or "list").strip().lower() \
        .replace("-", "_")
    if action == "neighbors":
        action = "neighbours"
    unknown = sorted(set(kwargs) - _FIELDS)
    if unknown:
        return {"ok": False,
                "error": "unknown field(s): " + ", ".join(unknown)}
    if action not in _ACTIONS:
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    try:
        limit = _parse_limit(kwargs.get("limit"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    ref = kwargs.get("ref", kwargs.get("name",
                                       kwargs.get("person_id")))
    fields: dict[str, Any] = {}
    if "actor" in kwargs:
        fields["actor"] = kwargs["actor"]
    for name in ("kind", "description", "direction",
                 "value_minor", "currency", "date", "what",
                 "deadline", "commitment_id", "obligation_id",
                 "status", "keep_id", "merge_id", "confirm",
                 "depth", "days", "min_closeness", "offset",
                 "other_ref"):
        if name in kwargs:
            fields[name] = kwargs[name]
    if action in ("show", "note", "closeness", "link", "gift",
                  "obligation", "neighbours", "path"):
        if ref is not None:
            fields["ref"] = ref
    if action == "add":
        if kwargs.get("name") is not None:
            fields["name"] = kwargs["name"]
        if kwargs.get("person_id") is not None:
            fields["person_id"] = kwargs["person_id"]
    if action == "note":
        text = kwargs.get("text", kwargs.get("note"))
        if text is not None:
            fields["text"] = text
    query = kwargs.get("query", kwargs.get("q"))
    if action == "search" and query is None:
        query = ref
    if query is not None and action in ("search", "list",
                                        "actions",
                                        "capabilities",
                                        "department"):
        fields["query"] = query
    if action == "import":
        fields["rows"] = kwargs.get("rows", kwargs.get("people"))
    if action == "merge" and "confirm" not in fields:
        fields["confirm"] = True
    if action in _LIST_ACTIONS:
        # Legacy list/search/closeness honoured the env result
        # cap; an explicit limit wins, 0/absent = unlimited.
        cap = people_config()["max_results"]
        effective = limit if limit is not None else (
            cap if cap > 0 and action in (
                "list", "search", "closeness") else None)
        fields["limit"] = effective or 1_000_000
    elif limit is not None:
        fields["limit"] = limit
    try:
        out = people_query(action, context=context,
                           service=service, **fields)
    except Exception as exc:  # noqa: BLE001 — never raises
        return {"ok": False,
                "error": f"people failed ({type(exc).__name__})"}
    if not out.get("ok"):
        result = {"ok": False, "error": out.get("error"),
                  "error_kind": out.get("error_kind")}
        if out.get("ambiguous"):
            candidates = out.get("candidates", [])
            result["ambiguous"] = True
            result["candidates"] = candidates
            if action in ("show", "note") and isinstance(ref, str):
                # Legacy brain shape names the owner's own ref.
                result["error"] = (
                    f"{out.get('matches')} matches for {ref!r} "
                    "— be more specific")
                result["people"] = candidates
                result["buttons"] = person_buttons(candidates)
                result["reply"] = render_people(
                    candidates, title=f"matches for {ref!r}")
        elif out.get("error_kind") == "not_found" \
                and action in ("show", "note") \
                and isinstance(ref, str) and ref.strip():
            result["error"] = (
                f"no one matching {ref!r} — "
                f"/people add {ref} first")
        return result
    # Legacy shapes rebuilt at this surface.
    if action in ("list", "search"):
        people = out.get("people", [])
        title = "people (closest first)"
        if action == "search" and isinstance(query, str):
            title = f"matches for {query!r}"
        return {"ok": True, "people": people,
                "count": len(people), "total": out.get("total"),
                "buttons": person_buttons(people),
                "reply": render_people(people, title=title)}
    if action in ("show", "add"):
        person = out.get("person")
        return {"ok": True, "person": person,
                "buttons": person_buttons([person]),
                "reply": render_person(person)}
    if action == "note":
        person = out.get("person")
        shown = people_query("show", context=context,
                             service=service,
                             ref=person["person_id"],
                             limit=1_000_000)
        detail = shown.get("person") or person
        return {"ok": True, "person": person,
                "note_id": out.get("note_id"),
                "note": out.get("note"),
                "buttons": person_buttons([person]),
                "reply": render_person(detail)}
    if action == "closeness":
        if out.get("person"):
            row = out["person"]
            return {"ok": True, "person": row,
                    "buttons": person_buttons([row]),
                    "reply": render_people(
                        [row],
                        title=f"closeness — {row['display_name']}")}
        ranking = out.get("ranking", [])
        return {"ok": True, "ranking": ranking,
                "needs_reconnect": out.get("needs_reconnect", []),
                "reconnect_days": out.get("reconnect_days"),
                "reconnect_min_closeness": out.get(
                    "reconnect_min_closeness"),
                "buttons": person_buttons(ranking),
                "reply": render_people(
                    ranking, title="closeness ranking")}
    if action == "status":
        status = {"ok": True, "store": "people.sqlite",
                  **(out.get("status") or {})}
        return {**status, "reply": render_people_status(status)}
    return out


def register(registry: Any) -> None:
    """Attach the ``people`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "people",
        description=(
            "The people identity spine — one durable record per "
            "person, closeness derived from interaction counters: "
            "action=status|home|actions|list|search|show|"
            "closeness|distribution|reconnect|graph|neighbours|"
            "path|duplicates|config|capabilities|doctor|health|"
            "metrics|learning|lanes|department|qa|add|note|link|"
            "gift|obligation|obligation_status|merge|import|"
            "export. show/note/closeness/link/gift/obligation/"
            "neighbours take name (id, exact name, or unique "
            "match); note also takes text; add takes name "
            "(optional person_id); search takes query; closeness "
            "with no name returns the ranking plus reconnect "
            "candidates; merge takes keep_id/merge_id with "
            "confirm=true."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — status | home | actions | list | "
                      "search | show | closeness | distribution "
                      "| reconnect | graph | neighbours | path | "
                      "duplicates | config | capabilities | "
                      "doctor | health | metrics | learning | "
                      "lanes | department | qa | add | note | "
                      "link | gift | obligation | "
                      "obligation_status | merge | import | "
                      "export",
            "name": "str — person name or id (show/add/note/"
                    "closeness)",
            "person_id": "str — explicit id (add; default: name "
                         "slug)",
            "text": "str — note text (note)",
            "query": "str — search text (search)",
            "other_ref": "str — second person (link/path)",
            "kind": "str — link kind (link)",
            "description": "str — gift description (gift)",
            "direction": "str — given | received (gift)",
            "what": "str — obligation text (obligation)",
            "keep_id": "str — merge keeper (merge)",
            "merge_id": "str — record folded in (merge)",
            "confirm": "bool — merge confirmation",
            "rows": "list — person mappings (import)",
            "limit": "int — max results; 0 = unlimited (default)",
            "offset": "int — page offset",
        },
    )
    def _people_tool(action: Any = None, name: Any = None, person_id: Any = None,
            text: Any = None, query: Any = None, other_ref: Any = None,
            kind: Any = None, description: Any = None, direction: Any = None,
            what: Any = None, keep_id: Any = None, merge_id: Any = None,
            confirm: Any = None, rows: Any = None, limit: Any = None,
            offset: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"action": action, "name": name, "person_id": person_id, "text": text, "query": query, "other_ref": other_ref, "kind": kind, "description": description, "direction": direction, "what": what, "keep_id": keep_id, "merge_id": merge_id, "confirm": confirm, "rows": rows, "limit": limit, "offset": offset}.items()
               if v is not None}
        return handle_people(context, **_kw)
