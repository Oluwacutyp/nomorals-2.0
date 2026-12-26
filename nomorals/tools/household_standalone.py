"""Household brain tool — the shared layer, owner-context only.

Census #15: ``nomorals/household`` (shared commitments / calendar /
assets over per-person family state) was import-only. This registers
the ``household`` brain tool (no name collision: no ``household``
tool existed in the registry module list) delegating
:class:`~nomorals.household.service.HouseholdService`.

ISOLATION: family per-person state stays behind its closed allowlist
(``nomorals/family/registry.py``) — this tool does NOT join that
allowlist and a family-facing agent can never reach it. The household
shared layer is owner/family-shared data, so the brain tool runs in
OWNER context only: it always speaks as the roster's first active
owner, and a ``params.actor`` naming anyone else is refused, never
honoured. Private per-person items are not exposed here at all
(``visible`` returns what the family store allows the owner to see,
for audit, exactly as ``/family items`` does).
"""

from __future__ import annotations

import os
from typing import Any

from ..core.policy import Capability
from ..household.query import (
    HOUSEHOLD_QUERY_ACTIONS,
    household_is_write,
    household_query,
    format_household_query,
)

__all__ = ["register", "household_tool", "ACTIONS",
           "HOUSEHOLD_QUERY_ACTIONS", "household_is_write",
           "household_query", "format_household_query"]

ACTIONS = HOUSEHOLD_QUERY_ACTIONS + ("list", "complete", "help")
_FIELDS = {"root", "home", "kind", "what", "title", "name",
           "owner_person", "person_id", "id", "commitment_id",
           "due", "when", "ts", "query", "q", "actor", "limit",
           "offset"}


def household_tool(action: str = "status", params: dict | None = None,
                   **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    Wave 226: delegates to the one composed ``household_query``
    (owner-context only — a non-owner ``actor`` refuses);
    legacy shapes kept.  params: root/home, kind, what/title/
    name, owner_person, person_id, due/when/ts (ISO or epoch,
    0 is real), id/commitment_id, query, limit, offset.
    Garbage types and irrelevant fields refuse by name.
    """
    if params is not None and not isinstance(params, dict):
        raise ValueError("params must be an object")
    p = dict(params or {})
    p.update(kw)
    if action is not None and not isinstance(action, str):
        raise ValueError("action must be a string")
    action = str(action or "status").strip().lower().replace("-", "_")
    if action == "help":
        action = "actions"
    if action == "complete":
        action = "done"
    if action not in HOUSEHOLD_QUERY_ACTIONS and action != "list":
        raise ValueError("unknown household action; use one of "
                         + ", ".join(ACTIONS))
    unknown = sorted(set(p) - _FIELDS)
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    fields: dict[str, Any] = {}
    for name in ("root", "home", "actor", "offset"):
        if p.get(name) is not None:
            fields[name] = p[name]
    if p.get("query") is not None or p.get("q") is not None:
        fields["query"] = p.get("query", p.get("q"))
    # Legacy limit 0 = unlimited (list/audit); query paging
    # refuses 0, so map the legacy form here, once.
    limit = p.get("limit")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            raise ValueError("limit must be a whole number >= 0")
        fields["limit"] = limit if limit > 0 else 1_000_000
    elif action in ("commitments", "calendar", "assets",
                    "members", "audit", "visible", "search",
                    "list"):
        fields["limit"] = 1_000_000
    if action == "list":
        kind = p.get("kind") or "commitments"
        if not isinstance(kind, str) or kind.strip().lower() \
                not in ("commitments", "calendar", "assets"):
            raise ValueError(
                "kind must be commitments, calendar or assets")
        action = kind.strip().lower()
    elif p.get("kind") is not None:
        fields["kind"] = p["kind"]
    for name in ("what", "title", "name", "owner_person",
                 "person_id"):
        if p.get(name) is not None:
            fields[name] = p[name]
    cid = p.get("commitment_id", p.get("id"))
    if cid is not None:
        fields["commitment_id"] = cid
    if p.get("due") is not None:
        fields["due"] = p["due"]
    when = p.get("when", p.get("ts"))
    if when is not None:
        fields["when"] = when
    out = household_query(action, **fields)
    if not out.get("ok"):
        if out.get("error_kind") == "refused":
            raise PermissionError(str(out.get("error")))
        if out.get("error_kind") == "not_found":
            raise LookupError(str(out.get("error")))
        raise ValueError(str(out.get("error")
                             or "household failed"))
    if action == "status":
        return {**out["status"], "ok": True,
                "reply": out["reply"], "source": out["source"]}
    if action in ("commitments", "calendar", "assets"):
        return {"kind": action, "rows": out["rows"],
                "total": out["total"],
                "truncated": out["has_more"],
                "reply": out["reply"], "source": out["source"]}
    if action == "members":
        return {"members": out["rows"], "reply": out["reply"],
                "source": out["source"]}
    if action == "add":
        return {"added": out["added"], "reply": out["reply"],
                "source": out["source"]}
    if action in ("done", "reopen", "cancel"):
        return {"commitment": out["commitment"],
                "reply": out["reply"], "source": out["source"]}
    if action == "audit":
        return {"rows": list(reversed(out["rows"])),
                "total": out["total"],
                "truncated": out["has_more"],
                "reply": out["reply"], "source": out["source"]}
    if action == "visible":
        return {"person_id": out["person_id"],
                "items": out["items"], "reply": out["reply"],
                "source": out["source"]}
    return out


def register(registry: Any) -> None:
    """Attach the household tool to a registry (tools/show.py pattern)."""
    @registry.register(
        "household",
        description=(
            "The shared household layer over family state: shared "
            "commitments, calendar and assets visible to every active "
            "household member, with an owner-only append-only audit "
            "log. Owner-context only (speaks as the roster owner; "
            "per-person private family items stay behind the family "
            "allowlist). Actions: status/home/actions/search; list/commitments/calendar/"
            "assets (params.kind, params.limit); add (params.kind="
            "commitment|calendar|asset, what/title/name, "
            "owner_person/person_id, due/when ISO or epoch); "
            "complete|done|reopen|cancel (params.id); audit "
            "(params.limit); members; visible (params.person_id). "
            "No caps by default (NM_HOUSEHOLD_MAX_LIST / "
            "NM_HOUSEHOLD_MAX_AUDIT, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
    )
    def household(action: str = "status",
                  params: dict | None = None,
                  **kw: Any) -> dict[str, Any]:
        return household_tool(action, params, **kw)
