"""Brain tool ``life`` — the owner's append-only life archive.

The brain front door over ``nomorals.life.service.LifeService``
(the same service chat ``/life``'s store and ``nm life`` use).
Owner-only at the organ; append-only by design — no delete action
exists here either.

Wave 223 parity composition: this tool delegates to the one
composed ``life_query`` (in :mod:`nomorals.life.query`, so the
endpoint, CLI and chat handler compose the same organ without a
second store), legacy framed shapes/buttons kept, garbage types
and irrelevant fields refused by name instead of coerced or
silently ignored.  Legacy limit semantics kept here: omitted =
configured cap (or all), explicit ``0`` = unlimited; the query
itself pages with ``limit >= 1``.

Actions: status | home | actions | list | show | search | kinds |
sources | add.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..life.query import (
    LIFE_QUERY_ACTIONS,
    format_life_query,
    life_is_write,
    life_query,
)
from ..life.service import (
    event_buttons,
    life_config,
    render_life_events,
    render_life_status,
)

__all__ = ["LIFE_QUERY_ACTIONS", "format_life_query", "handle_life",
           "life_is_write", "life_query", "register"]

_ACTIONS = LIFE_QUERY_ACTIONS
_FIELDS = {"action", "query", "q", "kind", "source", "text",
           "provenance", "id", "ref", "event_id", "date", "ts",
           "private", "limit", "offset"}


def _int_field(kwargs: dict, name: str) -> int | None:
    """A whole number or a digit string; garbage refuses by name
    (``1.5``/``"false"``/``True`` never launder or vanish)."""
    if name not in kwargs or kwargs[name] is None \
            or kwargs[name] == "":
        return None
    value = kwargs[name]
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        return int(value.strip())
    raise ValueError(f"{name} must be an integer")


def handle_life(context: Any = None, *, service: Any = None,
                **kwargs: Any) -> dict[str, Any]:
    """One ``life`` tool call. Never raises."""
    try:
        unknown = sorted(set(kwargs) - _FIELDS)
        if unknown:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "unknown field(s): "
                             + ", ".join(unknown)}
        raw_action = kwargs.get("action", "list")
        if raw_action is not None \
                and not isinstance(raw_action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        action = str(raw_action or "list").strip().lower() \
            .replace("-", "_")
        # Legacy aliases for the id/query fields; both supplied and
        # disagreeing refuses instead of silently picking one.
        event_id = kwargs.get("event_id")
        for alias in ("id", "ref"):
            if kwargs.get(alias) is not None:
                if event_id is not None \
                        and kwargs[alias] != event_id:
                    return {"ok": False, "error_kind": "bad_input",
                            "error": "id and event_id disagree"}
                event_id = kwargs[alias]
        query = kwargs.get("query")
        if kwargs.get("q") is not None:
            if query is not None and kwargs["q"] != query:
                return {"ok": False, "error_kind": "bad_input",
                        "error": "q and query disagree"}
            query = kwargs["q"]
        limit = _int_field(kwargs, "limit")
        offset = _int_field(kwargs, "offset")
        if limit is not None and limit < 0:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "limit must be >= 0"}
        if offset is not None and offset < 0:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "offset must be >= 0"}
        if limit is None:
            cap = life_config()["max_results"]
            page_limit = cap if cap > 0 else 1_000_000
        elif limit == 0:
            page_limit = 1_000_000  # legacy explicit 0 = unlimited
        else:
            page_limit = limit
        out = life_query(
            action, query=query or "", kind=kwargs.get("kind"),
            source=kwargs.get("source"), text=kwargs.get("text"),
            provenance=kwargs.get("provenance"),
            event_id=event_id, date=kwargs.get("date"),
            ts=kwargs.get("ts"), private=kwargs.get("private"),
            limit=page_limit, offset=offset or 0,
            context=context, service=service)
    except ValueError as exc:
        return {"ok": False, "error_kind": "bad_input",
                "error": str(exc)}
    if not out.get("ok"):
        return {"ok": False, "action": out.get("action", action),
                "error": out.get("error") or "life failed",
                "error_kind": out.get("error_kind") or "upstream",
                "source": out.get("source"), "reply": out.get("reply")}
    # Legacy framed shapes for the original five verbs.
    if action in ("list", "timeline", "events"):
        events = out["events"]
        return {"ok": True, "events": events,
                "count": len(events), "total": out["total"],
                "has_more": out["has_more"],
                "buttons": event_buttons(events),
                "reply": render_life_events(events)}
    if action in ("add", "record"):
        event = out["event"]
        return {"ok": True, "event": event,
                "quarantined": out.get("quarantined"),
                "buttons": event_buttons([event]),
                "reply": render_life_events(
                    [event], title="recorded 🕰️")}
    if action in ("show", "event", "get"):
        event = out["event"]
        return {"ok": True, "event": event,
                "buttons": event_buttons([event]),
                "reply": render_life_events([event], title="📖 event")}
    if action == "search":
        events = out["events"]
        return {"ok": True, "events": events,
                "count": len(events), "total": out["total"],
                "has_more": out["has_more"],
                "buttons": event_buttons(events),
                "reply": render_life_events(events, title="matches")}
    if action == "status":
        status = out["status"]
        return {**status, "reply": render_life_status(status)}
    return out


def register(registry: Any) -> None:
    """Attach the ``life`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "life",
        description=(
            "The owner's private append-only life archive "
            "(owner-only, no delete by design): "
            "action=status|home|actions|list|show|search|kinds|"
            "sources|add. add takes text, optional kind/source/"
            "provenance/date (YYYY-MM-DD)/private. "
            "list takes optional kind/source/query. search takes "
            "query (substring over text+kind, %/_ literal). show "
            "takes id (or unique prefix)."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — status | home | actions | list | show "
                      "| search | kinds | sources | add",
            "text": "str — event text (add)",
            "kind": "str — event kind, e.g. milestone (add/list)",
            "source": "str — where it came from (add/list)",
            "provenance": "str — verbatim provenance (add)",
            "date": "str — YYYY-MM-DD when it happened (add)",
            "query": "str — search/filter text (search/list)",
            "id": "str — event id or unique prefix (show)",
            "private": "bool — private flag (add, default true)",
            "limit": "int — max results; 0 = unlimited (default)",
            "offset": "int — page offset",
        },
    )
    def _life_tool(action: Any = None, text: Any = None, kind: Any = None,
            source: Any = None, provenance: Any = None, date: Any = None,
            query: Any = None, id: Any = None, private: Any = None, limit: Any = None,
            offset: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"action": action, "text": text, "kind": kind, "source": source, "provenance": provenance, "date": date, "query": query, "id": id, "private": private, "limit": limit, "offset": offset}.items()
               if v is not None}
        return handle_life(context, **_kw)
