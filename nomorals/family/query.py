"""Wave 234 parity composition: ``family_query``.

The family organ (private household: ``members`` roster/audit,
``store`` per-person items, ``roles``/``policy`` closed
allowlist, ``registry`` family tools, ``safety`` the household
owner's own filtering config, ``locales`` packs, ``department``
corporation) behind one composed query: status/home/actions/
list/search/show/items/item_show/board/audit/policy/safety/
locales/digests/capabilities/doctor/health/metrics/learning/
lanes/department/qa reads (paged, creating nothing) and add/
revoke/role/item_add/item_share/item_delete/check/safety_set/
export writes (POST-only, so a name, item body, check text,
safety term or export never rides a query string).  The brain
tool (``family_department``), the ``nm family`` CLI and the
``/family`` chat board (Telegram + WhatsApp share the handler)
delegate to this same query, legacy shapes kept there.  This
is the private household, distinct from the shared household
layer (``household_query``, wave 226).

Validation runs before the root is touched; garbage types,
bare-string term lists, ``"false"`` truthiness
(confirm/enabled/include_revoked), bool-as-number and
falsy-zero laundering (limit 0 refused, never widened) refuse
by name, and a field that does not belong to an action is
named.  Reads create nothing: a missing root/roster reads
empty not-ready (``Household`` mkdirs, so reads pre-check),
a symlinked root/roster is refused, and a corrupt roster is
named unavailable — never quarantined, rewritten or emptied
(the roster/audit are the household's own record).  Authority
is always the roster record for ``actor_id`` (default: first
active owner, the chat/CLI owner-context); a claimed role
gains nothing, revoked actors read nothing, private items
cross to nobody but their owner and the household owner, and
no caller-sent text, path or person id is echoed in an error.

Safety is the household owner's own configuration only —
per-role off/mask/refuse, owner terms, entirely disable-able,
adult/owner always pass unchanged.  No moral gate is added
here; controls are owner sovereignty, anti-hijack, privacy
isolation and reliability only.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

__all__ = ["FAMILY_QUERY_ACTIONS", "family_is_write",
           "family_query", "format_family_query"]

FAMILY_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "items", "item_show", "board", "audit", "policy", "safety",
    "locales", "digests", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa",
    "add", "revoke", "role", "item_add", "item_share",
    "item_delete", "check", "safety_set", "export")
_FQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "members": "list",
               "item": "item_add", "share": "item_share",
               "delete": "item_delete"}
_FQ_WRITE_ACTIONS = frozenset((
    "add", "revoke", "role", "item_add", "item_share",
    "item_delete", "check", "safety_set", "export"))
_FQ_SOURCE = (
    "Devon family organ (nomorals.family — private household, "
    "roster authority, per-person isolation, owner-configured "
    "safety)")
_FQ_FIELDS = {
    "query": ("actions", "search", "capabilities", "department"),
    "person_id": ("show", "items", "item_show", "add", "revoke",
                  "role", "item_add", "item_share", "item_delete"),
    "name": ("add",),
    "role": ("add", "role", "check"),
    "locale": ("add", "item_add", "check"),
    "reason": ("revoke",),
    "item_id": ("item_show", "item_add", "item_share",
                "item_delete"),
    "kind": ("item_add",),
    "title": ("item_add",),
    "body": ("item_add",),
    "visibility": ("item_add",),
    "text": ("check",),
    "scope": ("export", "search"),
    "actor_id": FAMILY_QUERY_ACTIONS,
    "include_revoked": ("list", "search"),
    "confirm": ("revoke", "item_delete"),
    "enabled": ("safety_set",),
    "child_mode": ("safety_set",),
    "teen_mode": ("safety_set",),
    "extra_terms": ("safety_set",),
    "removed_terms": ("safety_set",),
    "add_terms": ("safety_set",),
    "remove_terms": ("safety_set",),
}
_FQ_STR_FIELDS = ("query", "person_id", "name", "role", "locale",
                  "reason", "item_id", "kind", "title", "body",
                  "visibility", "text", "scope", "actor_id",
                  "child_mode", "teen_mode")
_FQ_BOOL_FIELDS = ("include_revoked", "confirm", "enabled")
_FQ_LIST_FIELDS = ("extra_terms", "removed_terms", "add_terms",
                   "remove_terms")
_NO_ROOT = frozenset(("home", "actions", "policy", "locales",
                      "capabilities", "health", "metrics",
                      "learning", "lanes", "department", "qa"))


def family_is_write(action: Any) -> bool:
    """True when the action writes / is POST-only."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _FQ_ALIASES.get(act, act) in _FQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None),
                       getattr(settings, "workspace_dir", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, Path)) and str(home).strip() \
                and "\x00" not in str(home):
            return os.path.expanduser(str(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, Path)) and str(home).strip():
        return os.path.expanduser(str(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _resolve_root(context: Any, home: Any, root: Any) -> Path:
    if isinstance(root, (str, Path)) and str(root).strip():
        return Path(os.path.expanduser(str(root).strip()))
    env = (os.environ.get("NM_FAMILY_ROOT") or "").strip()
    if env:
        return Path(os.path.expanduser(env))
    return Path(_resolve_home(context, home)) / "family"


def _fq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _FQ_SOURCE, **extra}
    out["reply"] = format_family_query(out)
    return out


def _fq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()
                if key not in ("path", "home", "root")}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", value)
        return re.sub(r"'[^']*'", "'<value>'", cleaned)
    return value


def _root_state(root: Path):
    """(state, members): missing|ready|corrupt|refused.
    Read-only; garbage roster rows are corruption."""
    members_path = root / "members.json"
    if root.is_symlink() or members_path.is_symlink():
        return "refused", None
    if not members_path.is_file():
        return "missing", {}
    try:
        data = json.loads(members_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "corrupt", None
    if not isinstance(data, dict):
        return "corrupt", None
    for pid, row in data.items():
        if not isinstance(pid, str) or not isinstance(row, dict) \
                or row.get("person_id") != pid \
                or not isinstance(row.get("display_name"), str) \
                or row.get("role") not in (
                    "owner", "adult", "teen", "child") \
                or row.get("status") not in ("active", "revoked"):
            return "corrupt", None
    return "ready", data


def family_query(action: str = "status", *, query: Any = "",
                 person_id: Any = None, name: Any = None,
                 role: Any = None, locale: Any = None,
                 reason: Any = None, item_id: Any = None,
                 kind: Any = None, title: Any = None,
                 body: Any = None, visibility: Any = None,
                 text: Any = None, scope: Any = None,
                 actor_id: Any = None,
                 include_revoked: Any = None, confirm: Any = None,
                 enabled: Any = None, child_mode: Any = None,
                 teen_mode: Any = None, extra_terms: Any = None,
                 removed_terms: Any = None, add_terms: Any = None,
                 remove_terms: Any = None, actor: Any = None,
                 limit: Any = 20, offset: Any = 0, home: Any = None,
                 root: Any = None,
                 context: Any = None) -> dict[str, Any]:
    """Compose the family organ exactly.  ``limit``/``offset``
    page every list.  Validation before the root is touched;
    reads create nothing; add/revoke/role/item_add/item_share/
    item_delete/check/safety_set/export are POST-only."""
    if action is not None and not isinstance(action, str):
        return _fq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _FQ_ALIASES.get(raw, raw)
    if action not in FAMILY_QUERY_ACTIONS:
        return _fq_err("unknown family action — "
                       + " | ".join(FAMILY_QUERY_ACTIONS),
                       action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _fq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _fq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for fname, val in (("home", home), ("root", root)):
        if val is not None and (not isinstance(val, (str, Path))
                                or not str(val).strip()
                                or "\x00" in str(val)):
            return _fq_err(f"{fname} must be a non-blank path",
                           action=action)
    if actor is not None:
        if not isinstance(actor, str):
            return _fq_err("actor must be a string", action=action)
        if actor.strip() != "owner":
            return _fq_err("the household is owner-context only "
                           "— actor refused", kind="refused",
                           action=action)
    supplied = {"query": query, "person_id": person_id,
                "name": name, "role": role, "locale": locale,
                "reason": reason, "item_id": item_id, "kind": kind,
                "title": title, "body": body,
                "visibility": visibility, "text": text,
                "scope": scope, "actor_id": actor_id,
                "include_revoked": include_revoked,
                "confirm": confirm, "enabled": enabled,
                "child_mode": child_mode, "teen_mode": teen_mode,
                "extra_terms": extra_terms,
                "removed_terms": removed_terms,
                "add_terms": add_terms,
                "remove_terms": remove_terms}
    for fname, allowed in _FQ_FIELDS.items():
        val = supplied[fname]
        if val is None:
            continue
        if fname in _FQ_STR_FIELDS:
            if not isinstance(val, str):
                return _fq_err(f"{fname} must be a string",
                               action=action)
            if val.strip() and action not in allowed:
                return _fq_err(
                    f"{fname} does not belong to family {action}",
                    action=action)
        elif fname in _FQ_BOOL_FIELDS:
            if not isinstance(val, bool):
                return _fq_err(
                    f"{fname} must be a boolean (true/false, "
                    "never a string)", action=action)
            if action not in allowed:
                return _fq_err(
                    f"{fname} does not belong to family {action}",
                    action=action)
        elif fname in _FQ_LIST_FIELDS:
            if isinstance(val, str) or not isinstance(val, list) \
                    or any(not isinstance(t, str) for t in val):
                return _fq_err(f"{fname} must be a list of strings",
                               action=action)
            if action not in allowed:
                return _fq_err(
                    f"{fname} does not belong to family {action}",
                    action=action)
    # Per-action required fields, before any touch.
    q = (query or "").strip()
    pid = (person_id or "").strip()
    if action in ("show", "items", "revoke", "item_share",
                  "item_delete") and not pid:
        return _fq_err(f"{action} needs person_id", action=action)
    if action == "item_show" and (not pid
                                  or not (item_id or "").strip()):
        return _fq_err("item_show needs person_id and item_id",
                       action=action)
    if action in ("item_share", "item_delete") \
            and not (item_id or "").strip():
        return _fq_err(f"{action} needs item_id", action=action)
    if action == "add" and (not pid or not (name or "").strip()):
        return _fq_err("add needs person_id and name",
                       action=action)
    if action == "role" and (not pid or not (role or "").strip()):
        return _fq_err("role needs person_id and role",
                       action=action)
    if role and role.strip().lower() not in (
            "owner", "adult", "teen", "child"):
        return _fq_err("role must be owner|adult|teen|child",
                       action=action)
    if action == "item_add" and (not pid
                                 or not (kind or "").strip()
                                 or not (title or "").strip()):
        return _fq_err("item_add needs person_id, kind and title",
                       action=action)
    if visibility and visibility.strip().lower() not in (
            "shared", "private"):
        return _fq_err("visibility must be shared or private",
                       action=action)
    if action == "check" and (not (text or "").strip()
                              or not (role or "").strip()):
        return _fq_err("check needs text and role", action=action)
    if action == "search" and not q:
        return _fq_err("search needs a query", action=action)
    if scope and scope.strip().lower() not in (
            "group", "owner", "visible", "owner-private"):
        return _fq_err("scope must be group|owner|visible",
                       action=action)
    for fname, val in (("child_mode", child_mode),
                       ("teen_mode", teen_mode)):
        if val and val.strip().lower() not in (
                "off", "mask", "refuse"):
            return _fq_err(f"{fname} must be off|mask|refuse",
                           action=action)
    if action in ("revoke", "item_delete") and confirm is not True:
        return _fq_err(f"{action} needs confirm=true",
                       action=action)
    if pid:
        from .store import sanitize_person_id
        try:
            sanitize_person_id(pid)
        except ValueError:
            return _fq_err("person_id is not a valid household id",
                           action=action)

    root_path = _resolve_root(context, home, root)
    state, members = _root_state(root_path)
    if state == "refused":
        return _fq_err("family root/roster is a symlink — refused",
                       kind="refused", action=action)
    if state == "corrupt" and action not in _NO_ROOT:
        return _fq_err(
            "household roster is corrupt — named unavailable, "
            "never quarantined, rewritten or emptied",
            kind="unavailable", action=action)

    def done(payload: dict[str, Any]) -> dict[str, Any]:
        out = {"ok": True, "action": action, "source": _FQ_SOURCE,
               **payload}
        out["reply"] = format_family_query(out)
        return out

    # Actor: roster authority only.
    members = members or {}
    actor_pid = (actor_id or "").strip()
    if actor_pid:
        record = members.get(actor_pid)
        if record is None or record.get("status") != "active":
            return _fq_err("actor is not an active household "
                           "member", kind="refused", action=action)
        actor_role = record["role"]
    else:
        owners = [m for m in members.values()
                  if m.get("role") == "owner"
                  and m.get("status") == "active"]
        owners.sort(key=lambda m: m["person_id"])
        actor_pid = owners[0]["person_id"] if owners else ""
        actor_role = "owner" if owners else ""

    try:
        if action == "home":
            return done({"home": str(root_path.parent),
                         "ready": state == "ready",
                         "root_state": state})
        if action in ("actions", "capabilities"):
            rows = [{"name": a, "write": family_is_write(a)}
                    for a in FAMILY_QUERY_ACTIONS
                    if not q or q.lower() in a]
            page, meta = _fq_page(rows, limit, offset)
            return done({"catalogue": page, **meta})
        if action == "policy":
            from .policy import family_policy
            from .registry import FAMILY_TOOL_NAMES
            return done({"policy": family_policy(),
                         "tools": list(FAMILY_TOOL_NAMES)})
        if action == "locales":
            from . import department as dept
            matrix = dept.locale_matrix()
            rows = [{"code": k, **v} for k, v in
                    sorted(matrix["packs"].items())]
            page, meta = _fq_page(rows, limit, offset)
            return done({"locales": page,
                         "default": matrix["default"], **meta})
        if action in ("health", "metrics", "learning", "lanes",
                      "department", "qa"):
            from . import department as dept
            if action == "health":
                return done({"health": _scrub(
                    dept.family_health())})
            if action == "metrics":
                return done({"metrics": _scrub(dept.metrics())})
            if action == "learning":
                return done({"learning": _scrub(
                    dept.learning_stats())})
            if action == "lanes":
                return done({"lanes": {
                    "workers": dept.resolve_workers(),
                    "owner_override_env": "NM_FAMILY_WORKERS",
                    "capability_invariant": True}})
            if action == "department":
                rows = [{"name": k, **v} for k, v in
                        dept.SPECIALISTS.items()
                        if not q or q.lower() in k]
                page, meta = _fq_page(rows, limit, offset)
                return done({"specialists": page, **meta})
            qa = dept.qa_self_check()
            return done({"qa": _scrub(qa),
                         "qa_ok": bool(qa.get("ok"))})
        if action in ("status", "list"):
            rows = [dict(m) for m in sorted(
                members.values(), key=lambda m: m["person_id"])
                if include_revoked or m.get("status") != "revoked"]
            if action == "status":
                return done({"ready": state == "ready"
                             and bool(members),
                             "root_state": state,
                             "members": rows[:limit],
                             "count": min(len(rows), limit),
                             "total": len(rows),
                             "has_more": len(rows) > limit})
            page, meta = _fq_page(rows, limit, offset)
            return done({"members": page,
                         "ready": bool(members), **meta})
        if action == "doctor":
            from . import department as dept
            if state != "ready":
                return done({"doctor": {"root_state": state,
                                        "ready": False,
                                        "members": 0}})
            report = dept.integrity_check(root_path)
            return done({"doctor": _scrub(report),
                         "ready": True})
        # Everything below needs a household; reads on a missing
        # root answer honestly without creating it.
        if state == "missing" and action != "add":
            if action in ("search", "board", "audit", "digests"):
                return done({"ready": False, "count": 0,
                             "total": 0, "has_more": False,
                             "items": [], "members": []})
            return _fq_err("no household yet", kind="not_found",
                           action=action)
        from .members import Household
        from .registry import FamilyRegistry
        household = Household(root_path)
        registry = FamilyRegistry(household)
        if action == "add":
            new_role = (role or "").strip().lower() or (
                "owner" if not members else "adult")
            added = registry.call(
                "family_person_add",
                actor_id=actor_pid or pid, actor_role="owner",
                person_id=pid, display_name=name.strip(),
                role=new_role,
                locale=(locale or "ng").strip() or "ng")
            return done({"member": _scrub(added), "ready": True})
        if not actor_pid:
            return _fq_err("no active household owner",
                           kind="refused", action=action)
        if action == "search":
            from . import department as dept
            found = dept.search_visible(
                household, actor_pid, q,
                scope=(scope or "visible").strip().lower())
            rows = found.get("hits") or found.get("items") or []
            page, meta = _fq_page(_scrub(rows), limit, offset)
            return done({"hits": page, **meta})
        if action == "show":
            if pid not in members:
                return _fq_err("no such household member",
                               kind="not_found", action=action)
            settings = household.person_settings(
                pid, requester_id=actor_pid,
                requester_role=actor_role)
            return done({"member": _scrub(settings)})
        if action == "items":
            rows = registry.call(
                "family_item_list", actor_id=actor_pid,
                actor_role=actor_role, person_id=pid)
            page, meta = _fq_page(_scrub(rows), limit, offset)
            return done({"items": page, **meta})
        if action == "item_show":
            item = registry.call(
                "family_item_get", actor_id=actor_pid,
                actor_role=actor_role, person_id=pid,
                item_id=item_id.strip())
            return done({"item": _scrub(item)})
        if action == "board":
            from . import department as dept
            board = dept.shared_board(household, actor_pid)
            rows = board.get("items", [])
            page, meta = _fq_page(_scrub(rows), limit, offset)
            return done({"items": page, "scope": "group", **meta})
        if action == "digests":
            from . import department as dept
            result = dept.member_digests(household, actor_pid)
            rows = result.get("digests", [])
            page, meta = _fq_page(_scrub(rows), limit, offset)
            return done({"digests": page,
                         "scope": result.get("scope"), **meta})
        if action == "audit":
            rows = registry.call(
                "family_audit_list", actor_id=actor_pid,
                actor_role=actor_role)
            page, meta = _fq_page(_scrub(rows), limit, offset)
            return done({"audit": page, **meta})
        if action == "safety":
            cfg = household.get_safety_config(
                actor_id=actor_pid, actor_role=actor_role)
            return done({"safety": _scrub(cfg)})
        if action == "revoke":
            if pid not in members:
                return _fq_err("no such household member",
                               kind="not_found", action=action)
            revoked = registry.call(
                "family_person_revoke", actor_id=actor_pid,
                actor_role=actor_role, person_id=pid,
                reason=(reason or "").strip())
            return done({"member": _scrub(revoked)})
        if action == "role":
            if pid not in members:
                return _fq_err("no such household member",
                               kind="not_found", action=action)
            changed = household.set_role(
                actor_id=actor_pid, actor_role=actor_role,
                person_id=pid, role=role.strip().lower())
            return done({"member": _scrub(changed)})
        if action == "item_add":
            # Legacy chat/CLI shape: item writes act as the
            # item's owner, so the owner's safety config for
            # that member's role applies (child refuse / teen
            # mask); an explicit actor_id overrides.
            item_actor = actor_pid if (actor_id or "").strip() else pid
            item_record = members.get(item_actor) or {}
            stored = registry.call(
                "family_item_put", actor_id=item_actor,
                actor_role=item_record.get("role", actor_role),
                person_id=pid,
                item_id=(item_id or "").strip()
                or uuid.uuid4().hex[:12],
                kind=kind.strip(), title=title.strip(),
                body=(body or ""),
                visibility=(visibility or "private")
                .strip().lower(),
                locale=(locale or "ng").strip() or "ng")
            return done({"item": _scrub(stored)})
        if action == "item_share":
            stored = registry.call(
                "family_item_share", actor_id=actor_pid,
                actor_role=actor_role, person_id=pid,
                item_id=item_id.strip())
            return done({"item": _scrub(stored)})
        if action == "item_delete":
            result = registry.call(
                "family_item_delete", actor_id=actor_pid,
                actor_role=actor_role, person_id=pid,
                item_id=item_id.strip())
            if not result.get("deleted"):
                return _fq_err("no such item", kind="not_found",
                               action=action)
            return done({"deleted": True})
        if action == "check":
            result = registry.call(
                "family_kid_check", text=text,
                role=role.strip().lower(),
                locale=(locale or "ng").strip() or "ng")
            return done({"check": _scrub(result)})
        if action == "safety_set":
            changes: dict[str, Any] = {}
            if enabled is not None:
                changes["enabled"] = enabled
            if child_mode:
                changes["child_mode"] = child_mode.strip().lower()
            if teen_mode:
                changes["teen_mode"] = teen_mode.strip().lower()
            for fname, val in (("extra_terms", extra_terms),
                               ("removed_terms", removed_terms),
                               ("add_terms", add_terms),
                               ("remove_terms", remove_terms)):
                if val is not None:
                    changes[fname] = val
            if not changes:
                return _fq_err("safety_set needs a change",
                               action=action)
            cfg = household.set_safety_config(
                actor_id=actor_pid, actor_role=actor_role,
                **changes)
            return done({"safety": _scrub(cfg)})
        if action == "export":
            from . import department as dept
            payload = dept.export_household(
                household, actor_pid,
                scope=(scope or "group").strip().lower()
                .replace("owner-private", "owner"))
            return done({"export": _scrub(payload)})
    except PermissionError:
        return _fq_err("household authority refused",
                       kind="refused", action=action)
    except KeyError:
        return _fq_err("no such household entry",
                       kind="not_found", action=action)
    except ValueError:
        return _fq_err("household refused that change",
                       kind="refused", action=action)
    except Exception:  # noqa: BLE001 - honest upstream, no echo
        return _fq_err("family organ failure", kind="upstream",
                       action=action)
    return _fq_err("unhandled family action", kind="upstream",
                   action=action)  # pragma: no cover


def format_family_query(out: dict[str, Any]) -> str:
    """Plain-words rendering shared by chat/CLI/brain surfaces."""
    if not out.get("ok"):
        return f"family: {out.get('error', 'failed')}"
    action = out.get("action", "status")
    if action in ("status", "list"):
        members = out.get("members", [])
        if not members:
            return ("no household yet — /family add owner "
                    "<your name> sets you up as the first owner.")
        lines = [f"household ({out.get('total', len(members))} "
                 "member(s)):"]
        for m in members:
            line = (f"  {m.get('person_id')} — "
                    f"{m.get('display_name')} ({m.get('role')}, "
                    f"{m.get('locale', 'ng')})")
            if m.get("status") == "revoked":
                line += " [revoked]"
            lines.append(line)
        return "\n".join(lines)
    if action in ("actions", "capabilities"):
        names = ", ".join(r["name"] for r in out.get("catalogue", []))
        return f"family actions ({out.get('total', 0)}): {names}"
    if action == "add":
        m = out.get("member", {})
        return (f"added: {m.get('person_id')} — "
                f"{m.get('display_name')} ({m.get('role')})")
    if action == "revoke":
        m = out.get("member", {})
        return f"revoked: {m.get('person_id')}"
    if action == "role":
        m = out.get("member", {})
        return f"role: {m.get('person_id')} is now {m.get('role')}"
    if action == "item_add":
        it = out.get("item", {})
        return (f"stored: {it.get('id')} — {it.get('title')} "
                f"({it.get('kind')}, {it.get('visibility')})")
    total = out.get("total")
    if total is not None:
        return f"family {action}: {out.get('count', 0)} of {total}"
    return f"family {action}: ok"
