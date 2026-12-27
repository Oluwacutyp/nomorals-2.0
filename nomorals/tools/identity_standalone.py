"""Brain tool ``iddocs`` — identity document expiry tracking.

The brain front door over the one composed ``identity_query``
(wave 231; the same query chat ``/iddocs``, ``nm iddocs`` and
``GET/POST /v1/devon/identity`` delegate to).  Vault references
only — a raw document number is refused before the store and
never echoed.  Owner-context only: an ``actor`` naming anyone
else (or blank) is refused fail-closed.

Actions: status | home | actions | list | search | show |
expiring | overdue | renew | config | capabilities | doctor |
health | metrics | learning | lanes | department | qa | add |
add_many | update | delete | remind.  Legacy result shapes for
list/add/expiring/overdue/renew/show/status/remind are rebuilt
here.
"""

from __future__ import annotations

import math
from typing import Any

from ..core.policy import Capability
from ..identity.service import run_identity_expiry_tick_once

__all__ = ["handle_iddocs", "register"]

_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "expiring", "overdue", "renew", "config", "capabilities",
    "doctor", "health", "metrics", "learning", "lanes",
    "department", "qa", "add", "add_many", "update", "delete",
    "remind")
_FIELDS = {
    "action", "actor", "query", "ref", "id", "doc_type", "type",
    "expiry", "expiry_date", "issued", "number_ref", "country",
    "issuing_country", "notes", "owner_id", "days", "state",
    "rows", "confirm", "mark_sent", "limit", "offset",
}
_LIST_ACTIONS = ("list", "search", "expiring", "overdue",
                 "actions", "capabilities", "department",
                 "add_many", "remind", "renew")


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


def _parse_days(value: Any) -> float | None:
    """Legacy days: absent = configured lead; garbage refuses
    instead of silently defaulting to the lead window."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("days must be a number >= 0")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError("days must be a number >= 0") from None
    if not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0:
        raise ValueError("days must be a number >= 0")
    return float(value)


def handle_iddocs(context: Any = None, *, service: Any = None,
                  **kwargs: Any) -> dict[str, Any]:
    """One ``iddocs`` tool call. Never raises."""
    from ..identity.query import identity_query
    from ..identity.service import identity_config

    raw_action = kwargs.get("action", "list")
    if raw_action is not None and not isinstance(raw_action, str):
        return {"ok": False, "error": "action must be a string"}
    action = str(raw_action or "list").strip().lower() \
        .replace("-", "_")
    unknown = sorted(set(kwargs) - _FIELDS)
    if unknown:
        return {"ok": False,
                "error": "unknown field(s): " + ", ".join(unknown)}
    if action not in _ACTIONS:
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    try:
        limit = _parse_limit(kwargs.get("limit"))
        days = _parse_days(kwargs.get("days"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    fields: dict[str, Any] = {}
    if "actor" in kwargs:
        fields["actor"] = kwargs["actor"]
    for name in ("query", "state", "notes", "rows", "confirm",
                 "mark_sent", "offset"):
        if name in kwargs:
            fields[name] = kwargs[name]
    doc_type = kwargs.get("doc_type", kwargs.get("type"))
    if doc_type is not None:
        fields["doc_type"] = doc_type
    expiry = kwargs.get("expiry", kwargs.get("expiry_date"))
    if expiry is not None:
        fields["expiry"] = expiry
    if kwargs.get("issued") is not None:
        fields["issued"] = kwargs["issued"]
    # Legacy add accepted the vault ref as ``ref`` too; renew/
    # show/update/delete take the document id as id/ref.
    if action in ("add", "update"):
        number_ref = kwargs.get("number_ref")
        if number_ref is None and action == "add":
            number_ref = kwargs.get("ref")
        if number_ref is not None:
            fields["number_ref"] = number_ref
    if action in ("show", "renew", "update", "delete"):
        ref = kwargs.get("ref", kwargs.get("id"))
        if ref is not None:
            fields["ref"] = ref
    country = kwargs.get("country", kwargs.get("issuing_country"))
    if country is not None:
        fields["country"] = country
    owner_id = kwargs.get("owner_id")
    if owner_id is not None:
        if not isinstance(owner_id, str):
            return {"ok": False, "error": "owner_id must be a string"}
        if owner_id.strip():
            fields["owner_id"] = owner_id
        elif action == "add":
            pass  # legacy blank binding = the owner
    if days is not None:
        fields["days"] = days
    if action == "delete" and "confirm" not in fields:
        fields["confirm"] = True
    if action in _LIST_ACTIONS:
        # Legacy list/expiring/overdue honoured the env result
        # cap; an explicit limit wins, 0/absent = unlimited.
        cap = identity_config()["max_results"]
        effective = limit if limit is not None else (
            cap if cap > 0 and action in (
                "list", "expiring", "overdue") else None)
        fields["limit"] = effective or 1_000_000
    elif limit is not None:
        fields["limit"] = limit
    try:
        out = identity_query(action, context=context,
                             service=service, **fields)
    except Exception as exc:  # noqa: BLE001 — never raises
        return {"ok": False,
                "error": f"iddocs failed ({type(exc).__name__})"}
    if not out.get("ok"):
        result = {"ok": False, "error": out.get("error"),
                  "error_kind": out.get("error_kind")}
        if out.get("ambiguous"):
            result["ambiguous"] = True
            result["candidates"] = out.get("candidates", [])
        return result
    # Legacy shapes rebuilt at this surface.
    if action in ("list", "search", "expiring", "overdue"):
        docs = out.get("documents", [])
        return {"ok": True, "documents": docs,
                "count": len(docs), "total": out.get("total"),
                "buttons": out.get("buttons", []),
                "reply": out.get("reply", "")}
    if action in ("add", "show", "update"):
        return {"ok": True, "document": out.get("document"),
                "buttons": out.get("buttons", []),
                "reply": out.get("reply", "")}
    if action == "renew":
        return {"ok": True, "document": out.get("document"),
                "checklist": out.get("checklist", []),
                "buttons": out.get("buttons", []),
                "reply": out.get("reply", "")}
    if action == "status":
        status = dict(out.get("status") or {})
        return {"ok": True, "store": "identity_documents.sqlite",
                **status, "reply": out.get("reply", "")}
    if action == "remind":
        return {"ok": True, "due": out.get("due", []),
                "due_count": out.get("due_count", 0),
                "overdue_count": out.get("overdue_count", 0),
                "expiring_count": out.get("expiring_count", 0),
                "suppressed_ids": [],
                "lead_days": out.get("lead_days"),
                "repeat_days": out.get("repeat_days"),
                "buttons": out.get("buttons", []),
                "message": out.get("message", ""),
                "notified": False,
                "reply": out.get("reply", "")}
    if action == "delete":
        return {"ok": True, "deleted": out.get("deleted"),
                "reply": out.get("reply", "")}
    return out


def register(registry: Any) -> None:
    """Attach the ``iddocs`` tool (+ the scheduler-internal tick)."""
    context = getattr(registry, "context", None)

    @registry.register(
        "iddocs",
        description=(
            "Identity document expiry tracker (owner-only, vault "
            "references only — never raw document numbers): "
            "action=status|home|actions|list|search|show|"
            "expiring|overdue|renew|config|capabilities|doctor|"
            "health|metrics|learning|lanes|department|qa|add|"
            "add_many|update|delete|remind. add takes doc_type "
            "(passport|visa|licence|id_card|permit|other), expiry "
            "(YYYY-MM-DD), number_ref (vault:<name>), optional "
            "country/notes/issued. expiring/remind take optional "
            "days (default NM_IDENTITY_REMINDER_LEAD_DAYS, 90). "
            "renew/show/update/delete take id; delete needs "
            "confirm=true. remind probes one expiry-reminder "
            "pass (mark_sent=true records it) and returns the "
            "due set + message."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — status | home | actions | list | "
                      "search | show | expiring | overdue | renew "
                      "| config | capabilities | doctor | health "
                      "| metrics | learning | lanes | department "
                      "| qa | add | add_many | update | delete | "
                      "remind",
            "query": "str — search words (search/list)",
            "doc_type": "str — passport | visa | licence | id_card "
                        "| permit | other (add/update/list filter)",
            "expiry": "str — expiry date YYYY-MM-DD (add/update)",
            "issued": "str — issued date YYYY-MM-DD (add/update)",
            "number_ref": "str — vault:<name> reference, never the "
                          "raw number (add/update)",
            "country": "str — issuing country, free text "
                       "(add/update)",
            "notes": "str — free-text notes (add/update)",
            "days": "float — expiring/remind window in days",
            "id": "str — document id or unique prefix "
                  "(renew/show/update/delete)",
            "rows": "list — document mappings (add_many)",
            "confirm": "bool — delete confirmation",
            "mark_sent": "bool — record the reminder send",
            "limit": "int — max results; 0 = unlimited (default)",
            "offset": "int — page offset",
        },
    )
    def _iddocs_tool(action: Any = None, query: Any = None, doc_type: Any = None,
            expiry: Any = None, issued: Any = None, number_ref: Any = None,
            country: Any = None, notes: Any = None, days: Any = None, id: Any = None,
            rows: Any = None, confirm: Any = None, mark_sent: Any = None,
            limit: Any = None, offset: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"action": action, "query": query, "doc_type": doc_type, "expiry": expiry, "issued": issued, "number_ref": number_ref, "country": country, "notes": notes, "days": days, "id": id, "rows": rows, "confirm": confirm, "mark_sent": mark_sent, "limit": limit, "offset": offset}.items()
               if v is not None}
        return handle_iddocs(context, **_kw)

    @registry.register(
        "__identity_expiry_tick__",
        description=(
            "Run one identity expiry-reminder tick: documents "
            "overdue or expiring within the lead window "
            "(NM_IDENTITY_REMINDER_LEAD_DAYS, default 90) ping the "
            "owner, deduped by NM_IDENTITY_REMINDER_REPEAT_DAYS. "
            "Scheduler-internal; routine and silent when nothing "
            "is due."
        ),
        capability=Capability.DB_READ,
        result_protocol="dict_ok",
    )
    def _identity_expiry_tick_tool() -> dict[str, Any]:
        try:
            from ..agents.notifier import Notifier

            return run_identity_expiry_tick_once(
                context=context, notifier=Notifier(context))
        except Exception as exc:  # noqa: BLE001 - tick never dies
            return {"ok": False,
                    "error": f"identity expiry tick failed: {exc}"}
