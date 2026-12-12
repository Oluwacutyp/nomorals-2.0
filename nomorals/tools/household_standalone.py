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
from ..household.service import HouseholdService, parse_when

__all__ = ["register", "household_tool", "ACTIONS"]

ACTIONS = ("status", "list", "commitments", "calendar", "assets",
           "add", "complete", "done", "reopen", "cancel", "audit",
           "members", "visible")


def _service(params: dict) -> HouseholdService:
    root = params.get("root") or os.environ.get("NM_HOUSEHOLD_ROOT")
    if root:
        return HouseholdService.at_root(root)
    home = params.get("home")
    if home:
        from pathlib import Path
        return HouseholdService.at_root(Path(home) / "family")
    return HouseholdService()


def household_tool(action: str = "status", params: dict | None = None,
                   **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: root/home (state location), kind (list/add target:
    commitments|calendar|assets), what/title/name, owner_person,
    person_id, due/when (ISO or epoch), id (commitment), limit.
    """
    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"unknown household action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    svc = _service(p)
    try:
        owner = svc.owner_actor()
        claimed = p.get("actor")
        if claimed and owner and str(claimed) != owner:
            raise PermissionError(
                "household brain tool is owner-context only; "
                f"actor {claimed!r} refused")
        if action == "status":
            return svc.status()
        if action in ("list", "commitments", "calendar", "assets"):
            kind = p.get("kind") or (action if action != "list"
                                     else "commitments")
            return svc.list_kind(str(kind), limit=p.get("limit"))
        if action == "members":
            return {"members": svc.members(include_revoked=True)}
        if action == "add":
            kind = str(p.get("kind") or "commitment").lower()
            if kind in ("commitment", "commitments"):
                due = p.get("due")
                return {"added": svc.add_commitment(
                    str(p.get("what") or p.get("title") or ""),
                    owner_person=p.get("owner_person"),
                    due=parse_when(str(due)) if due else None)}
            if kind == "calendar":
                when = p.get("when") or p.get("ts") or p.get("due")
                if not when:
                    raise ValueError("add calendar needs params.when "
                                     "(ISO date/datetime or epoch)")
                return {"added": svc.add_calendar(
                    str(p.get("title") or p.get("what") or ""),
                    parse_when(str(when)),
                    person_id=p.get("person_id"))}
            if kind in ("asset", "assets"):
                return {"added": svc.add_asset(
                    str(p.get("name") or p.get("what") or ""),
                    owner_person=p.get("owner_person"))}
            raise ValueError(f"unknown add kind {kind!r}; use "
                             "commitment|calendar|asset")
        if action in ("complete", "done", "reopen", "cancel"):
            cid = str(p.get("id") or p.get("commitment_id") or "")
            if not cid:
                raise ValueError(f"{action} needs params.id")
            status = {"complete": "done", "done": "done",
                      "reopen": "open", "cancel": "cancelled"}[action]
            return {"commitment": svc.set_status(cid, status)}
        if action == "audit":
            return svc.audit(limit=p.get("limit"))
        if action == "visible":
            person = str(p.get("person_id") or "")
            if not person:
                raise ValueError("visible needs params.person_id")
            return {"person_id": person, "items": svc.visible(person)}
        raise ValueError(f"unhandled household action {action!r}")
    finally:
        svc.close()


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
            "allowlist). Actions: status; list/commitments/calendar/"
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
