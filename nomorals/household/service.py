"""Household service + chat surface — the reachable layer.

Census (2026-12-12, base 4f0beb8): ``nomorals/household/household.py``
was import-only — zero production importers, ``/family`` deliberately
did not expose it, ``library.json`` said wiring follow-up. This module
is that wiring's organ-side half: a service delegating the existing
:class:`Household` store (never duplicating it), a designed
``/household`` chat handler, and button data. The shared-file wiring
(control table, runtime dispatch, tool registry, cmdline parser) is
reported as exact snippets in ``docs/HEALTH_LIFE_PEOPLE.md``.

Identity / visibility design (checked against ``_control_family``):
chat has no per-member identity — the surface is owner-gated (absent
from PUBLIC_COMMANDS) and speaks as the roster's first active owner,
exactly like ``/family``. Role visibility still applies *inside*:
every operation takes an explicit actor resolved from the roster
(never a claimed role), the audit log is owner-only, commitment
transitions are owner/creator/household-owner only, and per-person
private items stay behind the family store's rules. The owner may
preview another member's view with ``/household as <person_id> …``
(owner-gated surface, so this is the owner choosing a viewpoint, not
an impersonation path for members). The service API itself takes an
explicit actor, so a future member-authenticated surface can call it
per-member without redesign.

Caps: none by default. ``NM_HOUSEHOLD_MAX_LIST`` / ``NM_HOUSEHOLD_MAX_AUDIT``
bound list/audit rendering only when set to a positive integer;
``0``/unset = unlimited. Truncation is always reported, never silent.
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .household import Household

__all__ = [
    "HouseholdService", "handle_household_command",
    "buttons_for_household", "render_frame", "copyable",
    "HOUSEHOLD_VERBS",
]

HOUSEHOLD_VERBS = ("status", "commitments", "calendar", "assets",
                   "add", "done", "reopen", "cancel", "audit",
                   "members", "visible", "help")


# Registration only (slice 33): _env_cap() already reads these knobs
# at call time; 0 (the default) = list / audit everything.
register_cap("NM_HOUSEHOLD_MAX_LIST", 0, area="household",
             what="most household rows shown by the list action (0 = unlimited)")
register_cap("NM_HOUSEHOLD_MAX_AUDIT", 0, area="household",
             what="most household audit rows shown (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default)."""
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def _capped(rows: list, cap: int) -> tuple[list, bool]:
    if cap and len(rows) > cap:
        return rows[:cap], True
    return rows, False


# ── designed output helpers (local mirror of output_style patterns) ──
# household/ is layer L0 and must not import social/; these helpers
# follow the same house rules: framed header, divider, each command
# in its own copyable span, facts never restyled.

def copyable(command: str) -> str:
    """One command in its own copyable span (house code span)."""
    cmd = command.strip()
    if not cmd.startswith("/"):
        cmd = "/" + cmd
    return f"`{cmd}`"


def render_frame(title: str, lines: list[str], *,
                 commands: list[str] | None = None) -> str:
    out = [f"🏠 𝗛𝗢𝗨𝗦𝗘𝗛𝗢𝗟𝗗 — {title}", "━" * 24]
    out.extend(lines)
    if commands:
        out.append("─" * 24)
        out.extend(copyable(c) for c in commands)
    return "\n".join(out)


def buttons_for_household(view: str = "status",
                          rows: list[dict] | None = None,
                          ) -> list[list[tuple[str, str]]]:
    """Inline-button data: (label, callback) rows, family-corresponding.

    Callback data is the command without the slash (tgbot_buttons
    convention, ≤47 bytes). Every button lands on the thing shown or
    its family — commitment rows get their own Done button.
    """
    nav = [("📋 Commitments", "household commitments"),
           ("🗓 Calendar", "household calendar"),
           ("🎒 Assets", "household assets")]
    rows_out: list[list[tuple[str, str]]] = []
    if view == "commitments" and rows:
        for r in rows:
            if r.get("status") == "open":
                rows_out.append(
                    [(f"✅ Done: {str(r.get('what', ''))[:24]}",
                      f"household done {r['id']}")])
    rows_out.append(nav)
    rows_out.append([("🏠 Status", "household status"),
                     ("🧾 Audit", "household audit"),
                     ("👥 Members", "household members")])
    return rows_out


def _fmt_ts(ts: Any) -> str:
    if not ts:
        return "—"
    try:
        return _dt.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return str(ts)


def parse_when(text: str) -> float:
    """Epoch float or ISO date/datetime → epoch. Raises ValueError."""
    text = (text or "").strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"cannot parse time {text!r} — use YYYY-MM-DD[ HH:MM] "
            "or an epoch number") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.datetime.now().astimezone().tzinfo)
    return parsed.timestamp()


class HouseholdService:
    """Operations over the shared household layer, actor-explicit."""

    def __init__(self, household: Household | None = None, *,
                 root: Any = None, registry: Any = None) -> None:
        self.household = household or Household(registry=registry, root=root)

    @classmethod
    def at_root(cls, root: Any) -> "HouseholdService":
        return cls(root=root)

    def close(self) -> None:
        self.household.close()

    # ── identity ─────────────────────────────────────────────────
    def members(self, include_revoked: bool = False) -> list[dict]:
        try:
            return self.household.list_members(
                actor_role="owner", include_revoked=include_revoked)
        except Exception:  # noqa: BLE001 — empty roster reads as []
            return []

    def owner_actor(self) -> str | None:
        """First active owner on the roster, or None (no household yet)."""
        for m in self.members():
            if m.get("role") == "owner" and m.get("status") == "active":
                return str(m["person_id"])
        return None

    def resolve_actor(self, actor: str | None = None) -> str:
        """Explicit actor, else the owner. Honest error if no household."""
        if actor:
            return actor
        owner = self.owner_actor()
        if owner is None:
            raise LookupError(
                "no household yet — /family add owner <your name> "
                "sets up the first owner, then /household works")
        return owner

    # ── operations (all delegate the store; role checks live there) ──
    def status(self, actor: str | None = None) -> dict[str, Any]:
        members = self.members(include_revoked=True)
        active = [m for m in members if m.get("status") == "active"]
        out: dict[str, Any] = {
            "root": str(self.household.root),
            "members": len(active),
            "revoked": len(members) - len(active),
            "owner": self.owner_actor(),
            "ready": bool(active),
        }
        if not active:
            out["hint"] = ("no household yet — /family add owner "
                           "<your name> sets up the first owner")
            return out
        who = self.resolve_actor(actor)
        commitments = self.household.list_shared_commitments(who)
        out.update(
            actor=who,
            commitments=len(commitments),
            commitments_open=sum(1 for c in commitments
                                 if c.get("status") == "open"),
            commitments_done=sum(1 for c in commitments
                                 if c.get("status") == "done"),
            calendar=len(self.household.list_shared_calendar(who)),
            assets=len(self.household.list_shared_assets(who)),
        )
        return out

    def list_kind(self, kind: str, actor: str | None = None, *,
                  limit: int | None = None) -> dict[str, Any]:
        who = self.resolve_actor(actor)
        fn = {"commitments": self.household.list_shared_commitments,
              "calendar": self.household.list_shared_calendar,
              "assets": self.household.list_shared_assets}[kind]
        rows = fn(who)
        cap = limit if limit is not None else _env_cap("NM_HOUSEHOLD_MAX_LIST")
        shown, truncated = _capped(rows, cap or 0)
        return {"kind": kind, "actor": who, "rows": shown,
                "total": len(rows), "truncated": truncated}

    def add_commitment(self, what: str, actor: str | None = None, *,
                       owner_person: str | None = None,
                       due: float | None = None) -> dict:
        return self.household.add_shared_commitment(
            self.resolve_actor(actor), what,
            owner_person=owner_person, due=due)

    def add_calendar(self, title: str, ts: float,
                     actor: str | None = None, *,
                     person_id: str | None = None) -> dict:
        return self.household.add_shared_calendar(
            self.resolve_actor(actor), title, ts, person_id=person_id)

    def add_asset(self, name: str, actor: str | None = None, *,
                  owner_person: str | None = None) -> dict:
        return self.household.add_shared_asset(
            self.resolve_actor(actor), name, owner_person=owner_person)

    def complete(self, commitment_id: str,
                 actor: str | None = None) -> dict:
        return self.household.complete_shared_commitment(
            self.resolve_actor(actor), commitment_id)

    def set_status(self, commitment_id: str, status: str,
                   actor: str | None = None) -> dict:
        return self.household.set_commitment_status(
            self.resolve_actor(actor), commitment_id, status)

    def audit(self, actor: str | None = None, *,
              limit: int | None = None) -> dict[str, Any]:
        who = self.resolve_actor(actor)
        rows = self.household.audit_log(who)  # owner-only in the store
        cap = limit if limit is not None else _env_cap("NM_HOUSEHOLD_MAX_AUDIT")
        shown, truncated = _capped(rows[-cap:] if cap else rows, 0) \
            if cap else (rows, False)
        return {"actor": who, "rows": shown, "total": len(rows),
                "truncated": bool(cap and len(rows) > cap)}

    def visible(self, person_id: str,
                actor: str | None = None) -> list[dict]:
        return self.household.get_visible(
            self.resolve_actor(actor), person_id)


# ── chat surface ─────────────────────────────────────────────────────

_USAGE = [
    "status · commitments · calendar · assets · members · audit [n]",
    "add commitment <what> [| owner_person | due YYYY-MM-DD]",
    "add calendar <title> | <YYYY-MM-DD[ HH:MM]> [| person_id]",
    "add asset <name> [| owner_person]",
    "done <id> · reopen <id> · cancel <id> · visible <person_id>",
    "as <person_id> <verb>… — preview that member's view (owner-only surface)",
]


def _rows_lines(kind: str, rows: list[dict]) -> list[str]:
    if not rows:
        return [f"no shared {kind} yet."]
    lines = []
    for r in rows:
        if kind == "commitments":
            mark = {"open": "◻", "done": "✅", "cancelled": "🚫"}.get(
                r.get("status", "open"), "◻")
            lines.append(f"{mark} {r['id']} — {r['what']} "
                         f"({r['owner_person']}, due {_fmt_ts(r.get('due'))}, "
                         f"{r.get('status', 'open')})")
        elif kind == "calendar":
            lines.append(f"🗓 {r['id']} — {r['title']} "
                         f"({_fmt_ts(r['ts'])}, {r['person_id']})")
        else:
            lines.append(f"🎒 {r['id']} — {r['name']} ({r['owner_person']})")
    return lines


def handle_household_command(tail: str, service: HouseholdService, *,
                             actor: str | None = None) -> str:
    """``/household`` handler body. Owner-gated by the dispatch layer
    (kind absent from PUBLIC_COMMANDS, like /family); speaks as the
    roster owner unless ``as <person_id>`` previews a member's view.
    Returns designed text; buttons via :func:`buttons_for_household`.
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""
    try:
        if verb == "as":
            head = rest.split(None, 1)
            if len(head) < 2:
                return render_frame("usage", _USAGE,
                                    commands=["/household status"])
            return handle_household_command(head[1], service, actor=head[0])
        if verb in ("help", "usage", "?"):
            return render_frame("verbs", _USAGE, commands=[
                "/household status", "/household commitments",
                "/household add commitment <what>"])
        if verb == "status":
            st = service.status(actor)
            if not st["ready"]:
                return render_frame("status", [st["hint"]],
                                    commands=["/family add owner <your name>"])
            return render_frame("status", [
                f"👥 {st['members']} active member(s) · owner {st['owner']}",
                f"📋 commitments {st['commitments_open']} open / "
                f"{st['commitments_done']} done",
                f"🗓 calendar {st['calendar']} · 🎒 assets {st['assets']}",
            ], commands=["/household commitments", "/household calendar",
                         "/household assets", "/household audit"])
        if verb in ("commitments", "calendar", "assets"):
            got = service.list_kind(verb, actor)
            lines = _rows_lines(verb, got["rows"])
            if got["truncated"]:
                lines.append(f"… {got['total'] - len(got['rows'])} more "
                             "(NM_HOUSEHOLD_MAX_LIST is set)")
            cmds = [f"/household add {verb[:-1]} <…>"]
            if verb == "commitments":
                cmds += [f"/household done {r['id']}"
                         for r in got["rows"] if r.get("status") == "open"]
            return render_frame(verb, lines, commands=cmds)
        if verb == "members":
            rows = service.members(include_revoked=True)
            lines = [f"  {m['person_id']} — {m['display_name']} "
                     f"({m['role']})"
                     + (" [revoked]" if m.get("status") == "revoked" else "")
                     for m in rows] or ["no members yet."]
            return render_frame("members", lines,
                                commands=["/family list",
                                          "/household status"])
        if verb == "add":
            return _handle_add(rest, service, actor)
        if verb in ("done", "reopen", "cancel"):
            cid = rest.strip()
            if not cid:
                return render_frame("usage", [f"{verb} needs a commitment id"],
                                    commands=["/household commitments"])
            status = {"done": "done", "reopen": "open",
                      "cancel": "cancelled"}[verb]
            entry = service.set_status(cid, status, actor)
            return render_frame(verb, [
                f"{entry['id']} — {entry['what']} is now {entry['status']}"],
                commands=["/household commitments"])
        if verb == "audit":
            limit = int(rest.strip()) if rest.strip() else None
            got = service.audit(actor, limit=limit)
            lines = [f"  {_fmt_ts(e['ts'])} — {e['actor_id']} {e['action']} "
                     f"{e.get('target', '')} {e.get('detail', '')}".rstrip()
                     for e in got["rows"]] or ["audit log is empty."]
            if got["truncated"]:
                lines.insert(0, f"(last {len(got['rows'])} of "
                                f"{got['total']})")
            return render_frame("audit", lines,
                                commands=["/household status"])
        if verb == "visible":
            person = rest.strip()
            if not person:
                return render_frame("usage", ["visible needs a person_id"],
                                    commands=["/household members"])
            items = service.visible(person, actor)
            lines = [f"  {i['id']}: {i['kind']} — {i['title']} "
                     f"({i['visibility']})" for i in items] \
                or [f"nothing visible for {person}."]
            return render_frame(f"visible · {person}", lines,
                                commands=["/household members"])
        return render_frame("usage", _USAGE,
                            commands=["/household status"])
    except (ValueError, KeyError, PermissionError, LookupError) as exc:
        return render_frame("refused", [str(exc)],
                            commands=["/household status",
                                      "/household help"])


def _handle_add(rest: str, service: HouseholdService,
                actor: str | None) -> str:
    fields = [f.strip() for f in rest.split("|")]
    head = fields[0].split(None, 1) if fields else []
    if len(head) < 2:
        return render_frame("usage", _USAGE,
                            commands=["/household add commitment <what>"])
    kind, text = head[0].lower(), head[1]
    if kind == "commitment":
        due = parse_when(fields[2]) if len(fields) > 2 and fields[2] else None
        entry = service.add_commitment(
            text, actor,
            owner_person=fields[1] if len(fields) > 1 and fields[1] else None,
            due=due)
        return render_frame("added", [
            f"📋 {entry['id']} — {entry['what']} "
            f"({entry['owner_person']}, due {_fmt_ts(entry.get('due'))})"],
            commands=[f"/household done {entry['id']}",
                      "/household commitments"])
    if kind == "calendar":
        if len(fields) < 2 or not fields[1]:
            return render_frame("usage", [
                "add calendar <title> | <YYYY-MM-DD[ HH:MM]> [| person_id]"],
                commands=["/household calendar"])
        entry = service.add_calendar(
            text, parse_when(fields[1]), actor,
            person_id=fields[2] if len(fields) > 2 and fields[2] else None)
        return render_frame("added", [
            f"🗓 {entry['id']} — {entry['title']} "
            f"({_fmt_ts(entry['ts'])}, {entry['person_id']})"],
            commands=["/household calendar"])
    if kind == "asset":
        entry = service.add_asset(
            text, actor,
            owner_person=fields[1] if len(fields) > 1 and fields[1] else None)
        return render_frame("added", [
            f"🎒 {entry['id']} — {entry['name']} ({entry['owner_person']})"],
            commands=["/household assets"])
    return render_frame("usage", _USAGE,
                        commands=["/household add commitment <what>"])


def default_service(root: Any = None) -> HouseholdService:
    """Service on env root (NM_HOUSEHOLD_ROOT) or the family default."""
    root = root or os.environ.get("NM_HOUSEHOLD_ROOT") or None
    if root:
        return HouseholdService.at_root(Path(root))
    return HouseholdService()
