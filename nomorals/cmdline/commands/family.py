"""``nm family`` — CLI parity for the private household (family mode).

Census #15: family had chat ``/family`` verbs but no CLI. This is the
terminal surface, delegating ``family_registry`` (the closed
allowlist) exactly as ``_control_family`` does — same verbs, same
owner-actor resolution (first active roster owner), same kid-safe
item writes acting as the item's owner.

ISOLATION: unchanged. The CLI runs on the owner's own machine (like
chat's owner-gated surface); it adds no brain tool and does not widen
the family allowlist — a family-facing agent still cannot reach
memory/accounts/connectors. Root: ``--root`` > ``NM_FAMILY_ROOT`` >
context home ``<home>/family`` > ``~/.devon/family`` default.
Caps: none by default; ``NM_FAMILY_MAX_LIST`` / ``NM_FAMILY_MAX_AUDIT``
(positive int) bound rendering, 0/unset = unlimited, truncation said.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from ...core.limits import register_cap

__all__ = ["_cmd_family", "run_family_cli", "resolve_root", "FAMILY_VERBS"]

FAMILY_VERBS = ("status", "list", "add", "revoke", "role", "item",
                "items", "show", "share", "delete", "audit", "check",
                "policy", "safety", "actions", "board", "digests",
                "locales", "doctor", "health", "metrics", "learning",
                "lanes", "department", "qa", "capabilities", "search")

_USAGE = ("usage: nm family list | add <person_id> <name> "
          "[| role | locale] | revoke <person_id> [reason] "
          "| role <person_id> <role> | item <person_id> <kind> <title> "
          "[| body | shared|private] | items <person_id> "
          "| show <person_id> <item_id> | share <person_id> <item_id> "
          "| delete <person_id> <item_id> | audit [n] "
          "| check <role> <text> | policy | status "
          "| safety [show|on|off|child|teen off|mask|refuse|"
          "add-term <t>|remove-term <t>]")


def resolve_root(args: Any = None, context: Any = None) -> Path | None:
    root = getattr(args, "root", "") or os.environ.get("NM_FAMILY_ROOT")
    if root:
        return Path(root)
    home = getattr(getattr(context, "settings", None), "home_path", None)
    if home:
        return Path(home) / "family"
    return None


# Registration only (slice 33): _cap() already reads these knobs
# at call time; 0 (the default) = list / audit everything.
register_cap("NM_FAMILY_MAX_LIST", 0, area="family",
             what="most family rows shown by the list action (0 = unlimited)")
register_cap("NM_FAMILY_MAX_AUDIT", 0, area="family",
             what="most family audit rows shown (0 = unlimited)")


def _cap(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def run_family_cli(argv: list[str], root: Any = None) -> tuple[int, Any]:
    """(exit_code, payload dict with 'text' + structured fields)."""
    from ...family.locales import get_locale_pack, list_locale_packs
    from ...family.policy import family_policy
    from ...family.registry import family_registry

    _verb0 = (argv[0].lower() if argv else "status")
    if _verb0 in ("actions", "board", "digests", "locales",
                  "doctor", "health", "metrics", "learning",
                  "lanes", "department", "qa", "capabilities",
                  "search"):
        from ...family.query import family_query
        _kw = {"query": " ".join(argv[1:])} if _verb0 == "search" else {}
        _out = family_query(_verb0, root=root, **_kw)
        return (0 if _out.get("ok") else 1,
                {"text": _out.get("reply", ""), **_out})
    registry = family_registry(root) if root else family_registry()
    household = registry.household
    tail = " ".join(argv)
    parts = tail.strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""

    def owner_actor() -> str:
        for m in household.list_members(actor_role="owner"):
            if m.get("role") == "owner" and m.get("status") == "active":
                return str(m["person_id"])
        return "owner"

    def roster(members: list) -> list[str]:
        lines = [f"household ({len(members)} member(s)):"]
        for m in members:
            line = (f"  {m['person_id']} — {m['display_name']} "
                    f"({m['role']}, {m.get('locale', 'ng')})")
            if m.get("status") == "revoked":
                line += " [revoked]"
            lines.append(line)
        return lines

    try:
        if verb in ("status", "list", ""):
            members = household.list_members(actor_role="owner",
                                             include_revoked=True)
            if not members:
                text = ("no household yet — nm family add owner "
                        "<your name> sets you up as the first owner.")
                return 0, {"text": text, "members": [], "ready": False}
            cap = _cap("NM_FAMILY_MAX_LIST")
            shown = members[:cap] if cap else members
            lines = roster(shown)
            if cap and len(members) > cap:
                lines.append(f"… {len(members) - cap} more "
                             "(NM_FAMILY_MAX_LIST is set)")
            if verb == "status":
                lines.append("verbs: " + " | ".join(FAMILY_VERBS[1:]))
            return 0, {"text": "\n".join(lines), "members": shown,
                       "ready": True, "total": len(members)}
        if verb == "add":
            fields = [f.strip() for f in rest.split("|")]
            head = fields[0].split(None, 1) if fields else []
            if len(head) < 2:
                return 2, {"text": "usage: nm family add <person_id> "
                                   "<name> [| role | locale]"}
            person_id, display_name = head
            role = fields[1] if len(fields) > 1 and fields[1] else ""
            locale = fields[2] if len(fields) > 2 and fields[2] else "ng"
            if not role:
                role = "owner" if not household.list_members(
                    actor_role="owner") else "adult"
            added = registry.call(
                "family_person_add", actor_id=owner_actor(),
                actor_role="owner", person_id=person_id,
                display_name=display_name, role=role, locale=locale)
            return 0, {"text": f"added: {added['person_id']} — "
                               f"{added['display_name']} "
                               f"({added['role']}, {added.get('locale', 'ng')})",
                       "member": added}
        if verb == "revoke":
            head = rest.split(None, 1)
            if not head:
                return 2, {"text": "usage: nm family revoke <person_id> [reason]"}
            revoked = registry.call(
                "family_person_revoke", actor_id=owner_actor(),
                actor_role="owner", person_id=head[0],
                reason=head[1] if len(head) > 1 else "")
            return 0, {"text": f"revoked: {revoked['person_id']} — "
                               f"{revoked['display_name']} ({revoked['role']})",
                       "member": revoked}
        if verb == "role":
            head = rest.split(None, 1)
            if len(head) < 2:
                return 2, {"text": "usage: nm family role <person_id> <role>"}
            before = household.get_member(head[0])
            changed = household.set_role(
                actor_id=owner_actor(), actor_role="owner",
                person_id=head[0], role=head[1].strip())
            return 0, {"text": f"role: {changed['person_id']} is now "
                               f"{changed['role']} "
                               f"(was {before['role'] if before else ''})",
                       "member": changed}
        if verb == "item":
            fields = [f.strip() for f in rest.split("|")]
            head = fields[0].split(None, 2) if fields else []
            if len(head) < 3:
                return 2, {"text": "usage: nm family item <person_id> "
                                   "<kind> <title> [| body | shared|private]"}
            person_id, kind, title = head
            visibility = (fields[2].lower()
                          if len(fields) > 2 and fields[2] else "private")
            if visibility not in ("shared", "private"):
                return 2, {"text": "visibility must be shared or private"}
            stored = registry.call(
                "family_item_put", actor_id=person_id, actor_role="owner",
                person_id=person_id, item_id=uuid.uuid4().hex[:12],
                kind=kind, title=title,
                body=fields[1] if len(fields) > 1 else "",
                visibility=visibility)
            text = (f"stored: {stored['id']} — {stored['title']} "
                    f"({stored['kind']}, {stored['visibility']})")
            if stored.get("flags"):
                text += " — flagged: " + ", ".join(stored["flags"])
            return 0, {"text": text, "item": stored}
        if verb == "items":
            person_id = rest.strip()
            if not person_id:
                return 2, {"text": "usage: nm family items <person_id>"}
            items = registry.call(
                "family_item_list", actor_id=owner_actor(),
                actor_role="owner", person_id=person_id)
            cap = _cap("NM_FAMILY_MAX_LIST")
            shown = items[:cap] if cap else items
            lines = [f"items for {person_id} ({len(items)}):"] + [
                f"  {it['id']}: {it['kind']} — {it['title']} "
                f"({it['visibility']})" for it in shown]
            if cap and len(items) > cap:
                lines.append(f"… {len(items) - cap} more "
                             "(NM_FAMILY_MAX_LIST is set)")
            return 0, {"text": "\n".join(lines) if items
                       else f"no items for {person_id}.",
                       "items": shown, "total": len(items)}
        if verb == "show":
            head = rest.split(None, 1)
            if len(head) < 2:
                return 2, {"text": "usage: nm family show <person_id> <item_id>"}
            item = registry.call(
                "family_item_get", actor_id=owner_actor(),
                actor_role="owner", person_id=head[0],
                item_id=head[1].strip())
            lines = [item["title"],
                     f"  kind: {item['kind']} · visibility: "
                     f"{item['visibility']}"]
            if item.get("body"):
                lines.append(f"  {item['body']}")
            return 0, {"text": "\n".join(lines), "item": item}
        if verb == "share":
            head = rest.split(None, 1)
            if len(head) < 2:
                return 2, {"text": "usage: nm family share <person_id> <item_id>"}
            shared = registry.call(
                "family_item_share", actor_id=owner_actor(),
                actor_role="owner", person_id=head[0],
                item_id=head[1].strip())
            return 0, {"text": f"shared: {shared['id']} — {shared['title']}",
                       "item": shared}
        if verb == "delete":
            head = rest.split(None, 1)
            if len(head) < 2:
                return 2, {"text": "usage: nm family delete <person_id> <item_id>"}
            result = registry.call(
                "family_item_delete", actor_id=owner_actor(),
                actor_role="owner", person_id=head[0],
                item_id=head[1].strip())
            text = (f"deleted: {head[1].strip()}" if result.get("deleted")
                    else f"no item {head[1].strip()} for {head[0]}.")
            return 0, {"text": text, "result": result}
        if verb == "audit":
            try:
                limit = int(rest.strip()) if rest.strip() else _cap(
                    "NM_FAMILY_MAX_AUDIT")
            except ValueError:
                return 2, {"text": "nm family audit [n] — n must be a number."}
            entries = household.audit_log(actor_role="owner")
            shown = entries[-limit:] if limit > 0 else entries
            lines = [f"audit ({len(entries)} entries):"] + [
                f"  {_dt.datetime.fromtimestamp(e['ts']).strftime('%Y-%m-%d %H:%M')}"
                f" — {e['actor_id']} {e['action']} {e.get('target', '')}"
                f"{' ' + e['detail'] if e.get('detail') else ''}"
                for e in shown]
            return 0, {"text": "\n".join(lines) if entries
                       else "audit log is empty.",
                       "entries": shown, "total": len(entries)}
        if verb == "check":
            head = rest.split(None, 1)
            if len(head) < 2:
                return 2, {"text": "usage: nm family check <role> <text>"}
            result = registry.call("family_kid_check", text=head[1],
                                   role=head[0].strip(), locale="ng")
            flags = result.get("flags") or []
            if not result.get("allowed"):
                text = f"refused for {result['role']} — flagged: " \
                       + ", ".join(flags)
            elif result.get("text", "") != head[1]:
                text = f"masked for {result['role']}: {result['text']}"
            else:
                text = f"passes for {result['role']}" + (
                    " — flagged: " + ", ".join(flags) if flags else " — clean")
            return 0, {"text": text, "result": result}
        if verb == "safety":
            # Wave 59: same owner-config handler as chat /family
            # safety (CLI parity, one implementation).
            from ...social.chat.owner_config_command import (
                OwnerConfigContext,
                handle_owner_config_command,
            )
            has_owner = any(m.get("role") == "owner"
                            and m.get("status") == "active"
                            for m in household.list_members(
                                actor_role="owner"))
            result = handle_owner_config_command(
                "family", tail,
                OwnerConfigContext(
                    is_owner=True,
                    household=household if has_owner else None,
                    actor_id=owner_actor()))
            if result is None:
                return 2, {"text": _USAGE}
            return (0 if result.ok else 2), {
                "text": result.reply, "result": result.data}
        if verb == "policy":
            policy = family_policy()
            text = ("family policy — allowlist: "
                    + ", ".join(policy["allowlist"])
                    + " (everything else denied).\nlocales: "
                    + ", ".join(list_locale_packs())
                    + f" (default {get_locale_pack(None)['code']}).")
            return 0, {"text": text, "policy": policy}
        return 2, {"text": _USAGE}
    except (ValueError, KeyError, PermissionError, LookupError) as exc:
        return 1, {"text": str(exc)}


def _cmd_family(args: argparse.Namespace, context: Any) -> int:
    argv = list(getattr(args, "family_args", None)
                or getattr(args, "task", None) or [])
    code, payload = run_family_cli(argv, resolve_root(args, context))
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, default=str))
    elif code == 0:
        print(payload["text"])
    else:
        print(payload["text"], file=sys.stderr)
    return code
