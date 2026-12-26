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
import math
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

HOUSEHOLD_VERBS = ("status", "home", "actions", "commitments",
                   "calendar", "assets", "add", "done", "reopen",
                   "cancel", "audit", "members", "visible",
                   "search", "help")


# Registration only (slice 33): _env_cap() already reads these knobs
# at call time; 0 (the default) = list / audit everything.
register_cap("NM_HOUSEHOLD_MAX_LIST", 0, area="household",
             what="most household rows shown by the list action (0 = unlimited)")
register_cap("NM_HOUSEHOLD_MAX_AUDIT", 0, area="household",
             what="most household audit rows shown (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default).

    Garbage/negative raises by name — ``"false"`` never launders
    into unlimited (wave 226, decisions pattern)."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return 0
    if not raw.lstrip("+").isdigit():
        raise ValueError(f"{name} must be a whole number >= 0")
    return int(raw)


def _check_limit(limit: Any) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise ValueError("limit must be a whole number >= 0")
    return limit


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
    if ts is None:
        return "—"
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
            or not math.isfinite(float(ts)):
        return "—"  # garbage is unknown, never echoed
    try:
        return _dt.datetime.fromtimestamp(
            float(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "—"


def parse_when(text: Any) -> float:
    """Epoch number or ISO date/datetime → epoch. Raises ValueError.

    0 is a real instant; NaN/inf/bool/garbage refuse, and the
    caller's text is never echoed in the error."""
    if isinstance(text, bool):
        raise ValueError("cannot parse time — use YYYY-MM-DD[ HH:MM] "
                         "or an epoch number")
    if isinstance(text, (int, float)):
        if not math.isfinite(float(text)):
            raise ValueError("cannot parse time — use "
                             "YYYY-MM-DD[ HH:MM] or an epoch number")
        return float(text)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("cannot parse time — use YYYY-MM-DD[ HH:MM] "
                         "or an epoch number")
    text = text.strip()
    try:
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("not finite")
        return value
    except ValueError:
        pass
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            "cannot parse time — use YYYY-MM-DD[ HH:MM] "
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
        if not isinstance(include_revoked, bool):
            raise ValueError("include_revoked must be a boolean")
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
        if actor is not None:
            if not isinstance(actor, str) or not actor.strip():
                raise ValueError("actor must be a non-blank id string")
            return actor.strip()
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
        if kind not in ("commitments", "calendar", "assets"):
            raise ValueError(
                "kind must be commitments, calendar or assets")
        limit = _check_limit(limit)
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
        limit = _check_limit(limit)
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
    Wave 226: parses the legacy plain-words tail and delegates to
    the one composed ``household_query`` over the same service;
    the preview rides the query's internal service seam only.
    Garbage audit counts refuse by name; caller text is never
    echoed in an error.  Buttons via :func:`buttons_for_household`.
    """
    from .query import household_query

    if tail is not None and not isinstance(tail, str):
        return render_frame("usage", _USAGE,
                            commands=["/household status"])
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""
    usage = render_frame("usage", _USAGE,
                         commands=["/household status"])

    def run(action: str, **kwargs: Any) -> str:
        out = household_query(action, service=service,
                              preview_actor=actor, **kwargs)
        return str(out.get("reply") or "household failed")

    def cap_limit(name: str) -> int | None:
        try:
            cap = _env_cap(name)
        except ValueError:
            return None
        return cap if cap > 0 else 1_000_000

    if verb == "as":
        head = rest.split(None, 1)
        if len(head) < 2:
            return usage
        return handle_household_command(head[1], service,
                                        actor=head[0])
    if verb in ("help", "usage", "?", "actions"):
        return run("actions", query=rest.strip(), limit=100)
    if verb in ("status", "home"):
        return run(verb) if not rest.strip() else usage
    if verb in ("commitments", "calendar", "assets", "members"):
        if rest.strip():
            return usage
        limit = cap_limit("NM_HOUSEHOLD_MAX_LIST")
        if limit is None:
            return ("NM_HOUSEHOLD_MAX_LIST must be a whole "
                    "number >= 0 (0 = unlimited)")
        return run(verb, limit=limit)
    if verb == "search":
        if not rest.strip():
            return usage
        return run("search", query=rest.strip(), limit=1_000_000)
    if verb == "add":
        fields = [f.strip() for f in rest.split("|")]
        head = fields[0].split(None, 1) if fields else []
        if len(head) < 2:
            return usage
        kind, text = head[0].lower(), head[1]
        if kind == "commitment":
            return run(
                "add", kind=kind, what=text,
                owner_person=fields[1] if len(fields) > 1
                and fields[1] else None,
                due=fields[2] if len(fields) > 2 and fields[2]
                else None)
        if kind == "calendar":
            if len(fields) < 2 or not fields[1]:
                return render_frame("usage", [
                    "add calendar <title> | <YYYY-MM-DD[ HH:MM]> "
                    "[| person_id]"],
                    commands=["/household calendar"])
            return run(
                "add", kind=kind, title=text, when=fields[1],
                person_id=fields[2] if len(fields) > 2
                and fields[2] else None)
        if kind == "asset":
            return run(
                "add", kind=kind, name=text,
                owner_person=fields[1] if len(fields) > 1
                and fields[1] else None)
        return usage
    if verb in ("done", "reopen", "cancel"):
        cid = rest.strip()
        if not cid or len(cid.split()) != 1:
            return render_frame(
                "usage", [f"{verb} needs a commitment id"],
                commands=["/household commitments"])
        return run(verb, commitment_id=cid)
    if verb == "audit":
        n = None
        if rest.strip():
            bits = rest.strip().split()
            if len(bits) != 1 or not bits[0].lstrip("+").isdigit() \
                    or int(bits[0]) < 1:
                return "audit count must be a whole number >= 1"
            n = int(bits[0])
        limit = cap_limit("NM_HOUSEHOLD_MAX_AUDIT")
        if limit is None:
            return ("NM_HOUSEHOLD_MAX_AUDIT must be a whole "
                    "number >= 0 (0 = unlimited)")
        return run("audit", limit=min(n, limit) if n else limit)
    if verb == "visible":
        person = rest.strip()
        if not person or len(person.split()) != 1:
            return render_frame(
                "usage", ["visible needs a person_id"],
                commands=["/household members"])
        return run("visible", person_id=person, limit=1_000_000)
    return usage


def default_service(root: Any = None) -> HouseholdService:
    """Service on env root (NM_HOUSEHOLD_ROOT) or the family default."""
    if root is not None and (not isinstance(root, (str, os.PathLike))
                             or not str(root).strip()):
        raise ValueError("root must be a non-blank path")
    root = root or (os.environ.get("NM_HOUSEHOLD_ROOT") or "").strip() \
        or None
    if root:
        return HouseholdService.at_root(
            Path(os.path.expanduser(str(root).strip())))
    return HouseholdService()
