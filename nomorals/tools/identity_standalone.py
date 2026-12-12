"""Brain tool ``iddocs`` — identity document expiry tracking.

The brain front door over ``nomorals.identity.service.IdentityService``
(the same service chat ``/iddocs``'s store, ``nm iddocs`` and the
expiry-reminder job use). Vault references only — a raw document
number is rejected by the tracker and never stored. Owner-only at
the organ; the tool surface is the owner's brain.

Actions: list | add | expiring | overdue | renew | show | status |
remind (probe/fire one expiry-reminder pass).
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..identity.service import (
    IdentityService,
    render_documents,
    render_identity_status,
    render_renewal,
    run_identity_expiry_tick_once,
)

__all__ = ["handle_iddocs", "register"]

_ACTIONS = ("list", "add", "expiring", "overdue", "renew", "show",
            "status", "remind")


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def handle_iddocs(context: Any = None, *, service: Any = None,
                  **kwargs: Any) -> dict[str, Any]:
    """One ``iddocs`` tool call. Never raises."""
    action = str(kwargs.get("action", "list") or "list").strip().lower()
    own = service is None
    if own:
        service = IdentityService.from_context(context)
    try:
        limit = _int_or_none(kwargs.get("limit"))
        if action == "list":
            docs = service.list(
                str(kwargs.get("owner_id") or "") or None, limit=limit)
            return {"ok": True, "documents": docs, "count": len(docs),
                    "buttons": _buttons(docs),
                    "reply": render_documents(
                        docs, title="identity documents")}
        if action == "add":
            doc = service.add(
                str(kwargs.get("doc_type") or kwargs.get("type")
                    or "other"),
                kwargs.get("expiry") or kwargs.get("expiry_date") or "",
                str(kwargs.get("number_ref") or kwargs.get("ref") or ""),
                issuing_country=str(kwargs.get("country")
                                    or kwargs.get("issuing_country") or ""),
                owner_id=str(kwargs.get("owner_id") or "owner"),
                notes=str(kwargs.get("notes") or ""))
            return {"ok": True, "document": doc, "buttons": _buttons([doc]),
                    "reply": render_documents(
                        [doc], title="tracked 🪪")}
        if action == "expiring":
            days = _float_or_none(kwargs.get("days"))
            docs = service.expiring(days, limit=limit)
            label = (f"expiring within {days:.0f} days" if days is not None
                     else "expiring soon")
            return {"ok": True, "documents": docs, "count": len(docs),
                    "buttons": _buttons(docs),
                    "reply": render_documents(docs, title=f"⏰ {label}")}
        if action == "overdue":
            docs = service.overdue(limit=limit)
            return {"ok": True, "documents": docs, "count": len(docs),
                    "buttons": _buttons(docs),
                    "reply": render_documents(
                        docs, title="🔴 overdue documents")}
        if action in ("renew", "show"):
            ref = str(kwargs.get("id") or kwargs.get("ref") or "")
            if not ref:
                return {"ok": False,
                        "error": f"{action} needs id=<document id>"}
            if action == "show":
                doc = service.resolve(ref)
                if doc is None:
                    return {"ok": False,
                            "error": f"no identity document matches {ref!r}"}
                return {"ok": True, "document": doc,
                        "buttons": _buttons([doc]),
                        "reply": render_documents([doc], title="🪪 document")}
            result = service.renew(ref)
            if result is None:
                return {"ok": False,
                        "error": f"no identity document matches {ref!r}"}
            return {"ok": True, **result,
                    "buttons": _buttons([result["document"]]),
                    "reply": render_renewal(result)}
        if action == "status":
            status = service.status()
            return {**status, "reply": render_identity_status(status)}
        if action == "remind":
            return run_identity_expiry_tick_once(
                service=service,
                lead_days=_float_or_none(kwargs.get("days")))
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    except (ValueError, TypeError, PermissionError, KeyError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if own:
            service.close()


def _buttons(docs: list[dict[str, Any]]) -> list[dict[str, str]]:
    from ..identity.service import doc_buttons

    return doc_buttons(docs)


def register(registry: Any) -> None:
    """Attach the ``iddocs`` tool (+ the scheduler-internal tick)."""
    context = getattr(registry, "context", None)

    @registry.register(
        "iddocs",
        description=(
            "Identity document expiry tracker (owner-only, vault "
            "references only — never raw document numbers): "
            "action=list|add|expiring|overdue|renew|show|status|"
            "remind. add takes doc_type (passport|visa|licence|"
            "id_card|permit|other), expiry (YYYY-MM-DD), number_ref "
            "(vault:<name>), optional country/notes. expiring takes "
            "optional days (default NM_IDENTITY_REMINDER_LEAD_DAYS, "
            "90). renew/show take id. remind probes one expiry-"
            "reminder pass and returns the due set + message."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list | add | expiring | overdue | renew "
                      "| show | status | remind",
            "doc_type": "str — passport | visa | licence | id_card "
                        "| permit | other (add)",
            "expiry": "str — expiry date YYYY-MM-DD (add)",
            "number_ref": "str — vault:<name> reference, never the "
                          "raw number (add)",
            "country": "str — issuing country, free text (add)",
            "notes": "str — free-text notes (add)",
            "days": "float — expiring/remind window in days",
            "id": "str — document id or unique prefix (renew/show)",
            "limit": "int — max results; 0 = unlimited (default)",
        },
    )
    def _iddocs_tool(**kwargs: Any) -> dict[str, Any]:
        return handle_iddocs(context, **kwargs)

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
