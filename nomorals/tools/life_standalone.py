"""Brain tool ``life`` — the owner's append-only life archive.

The brain front door over ``nomorals.life.service.LifeService``
(the same service chat ``/life``'s store and ``nm life`` use).
Owner-only at the organ; append-only by design — no delete action
exists here either.

Actions: list | add | show | search | status.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..life.service import (
    LifeService,
    event_buttons,
    render_life_events,
    render_life_status,
)

__all__ = ["handle_life", "register"]

_ACTIONS = ("list", "add", "show", "search", "status")


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def handle_life(context: Any = None, *, service: Any = None,
                **kwargs: Any) -> dict[str, Any]:
    """One ``life`` tool call. Never raises."""
    action = str(kwargs.get("action", "list") or "list").strip().lower()
    own = service is None
    if own:
        service = LifeService.from_context(context)
    try:
        limit = _int_or_none(kwargs.get("limit"))
        if action == "list":
            events = service.list(
                str(kwargs.get("kind") or "") or None, limit=limit)
            return {"ok": True, "events": events, "count": len(events),
                    "buttons": event_buttons(events),
                    "reply": render_life_events(events)}
        if action == "add":
            text = str(kwargs.get("text") or "").strip()
            if not text:
                return {"ok": False, "error": "add needs text=<event>"}
            event = service.add(
                text,
                kind=str(kwargs.get("kind") or ""),
                source=str(kwargs.get("source") or ""),
                provenance=str(kwargs.get("provenance") or ""),
                ts=kwargs.get("date") or kwargs.get("ts"))
            return {"ok": True, "event": event,
                    "buttons": event_buttons([event]),
                    "reply": render_life_events(
                        [event], title="recorded 🕰️")}
        if action == "show":
            ref = str(kwargs.get("id") or kwargs.get("ref") or "")
            if not ref:
                return {"ok": False, "error": "show needs id=<event id>"}
            event = service.show(ref)
            if event is None:
                return {"ok": False,
                        "error": f"no event matching {ref!r}"}
            return {"ok": True, "event": event,
                    "buttons": event_buttons([event]),
                    "reply": render_life_events([event], title="📖 event")}
        if action == "search":
            query = str(kwargs.get("query") or kwargs.get("q") or "")
            if not query.strip():
                return {"ok": False, "error": "search needs query=<text>"}
            events = service.search(query, limit=limit)
            return {"ok": True, "events": events, "count": len(events),
                    "buttons": event_buttons(events),
                    "reply": render_life_events(
                        events, title=f"matches for {query!r}")}
        if action == "status":
            status = service.status()
            return {**status, "reply": render_life_status(status)}
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    except (ValueError, TypeError, PermissionError, KeyError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if own:
            service.close()


def register(registry: Any) -> None:
    """Attach the ``life`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "life",
        description=(
            "The owner's private append-only life archive "
            "(owner-only, no delete by design): "
            "action=list|add|show|search|status. add takes text, "
            "optional kind/source/provenance/date (YYYY-MM-DD). "
            "list takes optional kind. search takes query "
            "(substring over text+kind). show takes id."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list | add | show | search | status",
            "text": "str — event text (add)",
            "kind": "str — event kind, e.g. milestone (add/list)",
            "source": "str — where it came from (add)",
            "provenance": "str — verbatim provenance (add)",
            "date": "str — YYYY-MM-DD when it happened (add)",
            "query": "str — search text (search)",
            "id": "str — event id or unique prefix (show)",
            "limit": "int — max results; 0 = unlimited (default)",
        },
    )
    def _life_tool(**kwargs: Any) -> dict[str, Any]:
        return handle_life(context, **kwargs)
