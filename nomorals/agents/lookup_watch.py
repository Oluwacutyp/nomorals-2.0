"""Brain-initiated lookup: opt-in new-member auto-dossier (B1).

Devon never ran the lookup/OSINT tools on her own behalf — the only
route was the reactive ``/lookup`` command.  This module is the
proactive one: when a member joins a group that opted in, Devon
builds a small dossier from the public identifiers the join itself
carried (username / phone / email) using the existing OSINT tools
(``osint_people`` — which fans out to ``username_check`` and
``email_investigate`` internally — plus ``phone_investigate``),
called through the tool registry with the existing minimal
``NET_OUT`` grant pattern (one named capability, never ``all()``).

Opt-in, default OFF: nothing happens for a group until a group admin
turns the watch on for that group (``set_opt_in`` — the coordinator
wires the admin command; this module only stores and honours the
flag).  A member is dossiered at most once per group (re-joins do
not re-run the lookups unless ``force=True``).

Privacy: the dossier is built only from identifiers the member
already presented to the group, it is returned — never posted — by
this module, and the runtime hook that calls it is responsible for
delivering it to group admins only (the §31 notice layer), never to
the group at large.  No phone-number or breach-corpus escalation
happens here: ``phone_investigate`` is offline normalisation, and
the breach rung inside ``osint_people`` is the key-gated HIBP one —
without a key it reports itself unavailable, never a clean negative.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger("nomorals.lookup_watch")

__all__ = [
    "LOOKUP_WATCH_TABLE",
    "LOOKUP_WATCH_DOSSIERS_TABLE",
    "LookupWatchStore",
    "is_opted_in",
    "set_opt_in",
    "dossier_for_new_member",
    "handle_new_member",
]

LOOKUP_WATCH_TABLE = "lookup_watch_optin"
LOOKUP_WATCH_DOSSIERS_TABLE = "lookup_watch_dossiers"


# ── opt-in store ─────────────────────────────────────────────────────────

class LookupWatchStore:
    """Per-group opt-in flag + dossier ledger.

    Backed by the context db when one is available (two small tables,
    created lazily); in-memory otherwise (tests, contexts without a
    db).  The flag is the whole privacy story: default OFF, per-group.
    """

    def __init__(self, db: Any = None) -> None:
        self.db = db
        self._memory: dict[str, bool] = {}
        self._dossiers: dict[tuple[str, str], float] = {}
        if db is not None:
            try:
                db.execute(
                    f"CREATE TABLE IF NOT EXISTS {LOOKUP_WATCH_TABLE} "
                    "(group_key TEXT PRIMARY KEY, enabled INTEGER NOT NULL "
                    "DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0)")
                db.execute(
                    f"CREATE TABLE IF NOT EXISTS {LOOKUP_WATCH_DOSSIERS_TABLE} "
                    "(group_key TEXT NOT NULL, user_id TEXT NOT NULL, "
                    "created_at REAL NOT NULL DEFAULT 0, "
                    "summary TEXT NOT NULL DEFAULT '', "
                    "PRIMARY KEY (group_key, user_id))")
            except Exception as exc:  # noqa: BLE001 - store degrades to memory
                _log.debug("lookup watch store tables unavailable: %s", exc)
                self.db = None

    # -- opt-in ------------------------------------------------------------
    def is_opted_in(self, group_key: str) -> bool:
        if not group_key:
            return False
        if self.db is not None:
            try:
                row = self.db.query_one(
                    f"SELECT enabled FROM {LOOKUP_WATCH_TABLE} "
                    "WHERE group_key = ?", (group_key,))
                return bool(row and row.get("enabled"))
            except Exception:  # noqa: BLE001 - a dead store reads as off
                return False
        return bool(self._memory.get(group_key, False))

    def set_opt_in(self, group_key: str, enabled: bool) -> bool:
        """Set the per-group flag. Returns False when group_key is empty."""
        if not group_key:
            return False
        if self.db is not None:
            try:
                self.db.execute(
                    f"INSERT INTO {LOOKUP_WATCH_TABLE} "
                    "(group_key, enabled, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(group_key) DO UPDATE SET "
                    "enabled = excluded.enabled, "
                    "updated_at = excluded.updated_at",
                    (group_key, 1 if enabled else 0, time.time()))
                return True
            except Exception as exc:  # noqa: BLE001 - fall back to memory
                _log.debug("lookup watch opt-in write failed: %s", exc)
                self.db = None
        self._memory[group_key] = bool(enabled)
        return True

    # -- dossier ledger ------------------------------------------------------
    def has_dossier(self, group_key: str, user_id: str) -> bool:
        if not group_key or not user_id:
            return False
        if self.db is not None:
            try:
                row = self.db.query_one(
                    f"SELECT 1 AS one FROM {LOOKUP_WATCH_DOSSIERS_TABLE} "
                    "WHERE group_key = ? AND user_id = ?",
                    (group_key, user_id))
                return row is not None
            except Exception:  # noqa: BLE001
                return False
        return (group_key, user_id) in self._dossiers

    def record_dossier(self, group_key: str, user_id: str,
                       summary: str = "") -> None:
        if not group_key or not user_id:
            return
        if self.db is not None:
            try:
                self.db.execute(
                    f"INSERT INTO {LOOKUP_WATCH_DOSSIERS_TABLE} "
                    "(group_key, user_id, created_at, summary) "
                    "VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(group_key, user_id) DO UPDATE SET "
                    "created_at = excluded.created_at, "
                    "summary = excluded.summary",
                    (group_key, user_id, time.time(), summary or ""))
                return
            except Exception as exc:  # noqa: BLE001
                _log.debug("lookup watch dossier record failed: %s", exc)
                self.db = None
        self._dossiers[(group_key, user_id)] = time.monotonic()  # presence only


def _store_for(context: Any, store: Any = None) -> LookupWatchStore:
    if isinstance(store, LookupWatchStore):
        return store
    return LookupWatchStore(getattr(context, "db", None))


def is_opted_in(context: Any, group_key: str, *,
                store: Any = None) -> bool:
    """True when this group opted into the new-member auto-dossier."""
    return _store_for(context, store).is_opted_in(group_key)


def set_opt_in(context: Any, group_key: str, enabled: bool, *,
               store: Any = None) -> bool:
    """Turn the per-group auto-dossier on/off. Group-admin-gated by caller."""
    return _store_for(context, store).set_opt_in(group_key, enabled)


# ── the dossier ────────────────────────────────────────────────────────────

def _member_seeds(member: dict[str, Any]) -> dict[str, list[str]]:
    username = str(member.get("username") or "").strip().lstrip("@")
    phone = str(member.get("phone") or "").strip()
    email = str(member.get("email") or "").strip()
    seeds: dict[str, list[str]] = {}
    if username:
        seeds["handles"] = [username]
    if phone:
        seeds["phones"] = [phone]
    if email:
        seeds["emails"] = [email]
    return seeds


def _call_tool(tools: Any, name: str, **kwargs: Any) -> dict[str, Any]:
    """One OSINT tool call with the minimal NET_OUT grant. Never raises."""
    from ..core.policy import Capability, CapabilitySet

    try:
        outcome = tools.call(
            name, actor="lookup-watch",
            capabilities=CapabilitySet.of(Capability.NET_OUT), **kwargs)
    except Exception as exc:  # noqa: BLE001 - a broken registry is a failed rung
        return {"ok": False, "error": str(exc)[:200]}
    if not getattr(outcome, "ok", False):
        error = getattr(outcome, "error", None)
        return {"ok": False,
                "error": str(getattr(error, "message", error) or "")[:200]}
    value = outcome.value
    if isinstance(value, dict):
        return {"ok": True, **value}
    return {"ok": True, "value": value}


def _render(member: dict[str, Any],
            sections: dict[str, Any]) -> str:
    name = str(member.get("name") or member.get("username") or
               member.get("user_id") or "new member")
    lines = [f"🔍 new-member dossier — {name}"]
    graph = sections.get("osint") or {}
    handles = (graph.get("sections") or {}).get("handles") or {}
    for handle, sites in handles.items():
        if isinstance(sites, list) and sites:
            lines.append(f"  @{handle} — profiles on: {', '.join(sites[:8])}")
        elif isinstance(sites, list):
            lines.append(f"  @{handle} — no public profiles found")
    phone = sections.get("phone") or {}
    if phone.get("ok") and phone.get("country"):
        lines.append(f"  phone — {phone.get('country')}"
                     + (f" ({phone.get('carrier')})"
                        if phone.get("carrier") else ""))
    elif phone and not phone.get("ok"):
        lines.append(f"  phone — lookup unavailable "
                     f"({phone.get('error', '')[:80]})")
    if graph.get("nodes") is not None:
        lines.append(f"  identity graph — {len(graph.get('nodes') or [])} "
                     f"nodes, {len(graph.get('edges') or [])} links")
    if len(lines) == 1:
        lines.append("  no public identifiers to check")
    return "\n".join(lines)


def dossier_for_new_member(
    context: Any,
    group_key: str,
    member: dict[str, Any] | Any,
    *,
    store: Any = None,
    force: bool = False,
) -> dict[str, Any]:
    """Build a new-member dossier — only for opted-in groups. Never raises.

    ``member`` carries ``user_id`` plus any of ``username`` / ``name`` /
    ``phone`` / ``email``.  Returns ``{"ok", "ran", "reason", "text",
    "sections"}``: ``ran`` False with a reason when the group never
    opted in, the member was already dossiered here, or the join
    carried no identifiers — none of those is an error.
    """
    member = dict(member or {})
    user_id = str(member.get("user_id") or "")
    watch = _store_for(context, store)
    if not group_key or not user_id:
        return {"ok": False, "ran": False,
                "reason": "group_key and user_id are required",
                "text": "", "sections": {}}
    if not watch.is_opted_in(group_key):
        return {"ok": True, "ran": False, "reason": "group not opted in",
                "text": "", "sections": {}}
    if not force and watch.has_dossier(group_key, user_id):
        return {"ok": True, "ran": False, "reason": "already dossiered",
                "text": "", "sections": {}}
    seeds = _member_seeds(member)
    if not seeds:
        return {"ok": True, "ran": False, "reason": "no identifiers",
                "text": "", "sections": {}}
    tools = getattr(context, "tools", None)
    if tools is None:
        return {"ok": False, "ran": False,
                "reason": "no tool registry on this context",
                "text": "", "sections": {}}
    sections: dict[str, Any] = {}
    sections["osint"] = _call_tool(
        tools, "osint_people", seeds=json.dumps(seeds))
    if seeds.get("phones"):
        sections["phone"] = _call_tool(
            tools, "phone_investigate", phone=seeds["phones"][0])
    text = _render(member, sections)
    try:
        watch.record_dossier(group_key, user_id, summary=text[:500])
    except Exception:  # noqa: BLE001 - the ledger never breaks the dossier
        pass
    return {"ok": True, "ran": True, "reason": "", "text": text,
            "sections": sections}


def handle_new_member(
    context: Any,
    group_key: str,
    member: dict[str, Any] | Any,
    *,
    store: Any = None,
    deliver: Any = None,
    force: bool = False,
) -> dict[str, Any]:
    """Join-hook entry: dossier a new member, deliver to admins if asked.

    ``deliver`` (optional) is a callable taking the dossier text —
    the runtime hook supplies one that routes through the §31 notice
    layer to group admins only.  With no deliverable the dossier is
    returned in the result instead of posted anywhere.  Never raises.
    """
    try:
        result = dossier_for_new_member(
            context, group_key, member, store=store, force=force)
    except Exception as exc:  # noqa: BLE001 - the hook never breaks the join
        _log.warning("lookup watch failed: %s", exc)
        return {"ok": False, "ran": False, "reason": str(exc)[:200],
                "text": "", "sections": {}, "delivered": False}
    delivered = False
    if result.get("ran") and deliver is not None:
        try:
            deliver(result["text"])
            delivered = True
        except Exception as exc:  # noqa: BLE001 - delivery failure is reported
            _log.warning("lookup watch delivery failed: %s", exc)
            result = {**result, "ok": False,
                      "reason": f"delivery failed: {exc}"[:200]}
    result["delivered"] = delivered
    return result
