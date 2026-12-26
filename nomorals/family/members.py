"""Household roster + owner controls + audit log.

The household is the family boundary: members live in ``members.json``
at the family root, the audit log in ``audit.jsonl`` at the same
root, and each member's items in their own per-person directory
(``store.py``).

Owner controls, enforced here in code:

* Only an OWNER may add members, revoke members, or change roles.
* Bootstrap: the first member MUST be an owner (a household with no
  owner cannot exist).
* Revoking a member sets status ``revoked`` and cuts their access
  immediately (the store refuses revoked requesters). Their data is
  NOT deleted — it becomes owner-only for audit — and the revocation
  itself is audit-logged.
* The last owner cannot be revoked or demoted: a household always
  has exactly at least one owner.
* Every membership change is appended to the audit log. The audit
  log is append-only and readable only by an OWNER.
* Only an OWNER may read or change the household safety config
  (``get_safety_config`` / ``set_safety_config``) — the filtering
  applied to child/teen members is that owner's own configuration,
  including turning it entirely off. Authority is the roster
  record, never a claimed role; changes are audit-logged.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import roles as roles_mod
from . import safety as safety_mod
from .locales import DEFAULT_LOCALE
from .store import (
    PerPersonStore,
    atomic_write_text,
    default_family_root,
    root_lock,
    sanitize_person_id,
)

__all__ = ["Household", "Member"]


class Member(dict):
    """A household member record (plain dict subclass for JSON ease)."""


class Household:
    """Owns the roster + audit log. Item data lives in PerPersonStore."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else default_family_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = PerPersonStore(self.root)
        self._lock = root_lock(self.root)

    # ── persistence ──────────────────────────────────────────────
    def _members_path(self) -> Path:
        return self.root / "members.json"

    def _audit_path(self) -> Path:
        return self.root / "audit.jsonl"

    def _load_members(self) -> dict[str, dict[str, Any]]:
        p = self._members_path()
        if not p.exists():
            return {}
        return json.loads(p.read_text(encoding="utf-8"))

    def _save_members(self, members: dict[str, dict[str, Any]]) -> None:
        atomic_write_text(
            self._members_path(),
            json.dumps(members, indent=2, sort_keys=True))

    def _require_manager(self, actor_id: str,
                         members: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Verify the actor may manage members — from the ROSTER record.

        The caller's claimed ``actor_role`` is never trusted: authority
        is whatever role the roster holds for ``actor_id``, and the
        actor must be an active member. (A claimed role once let any
        active member — or, for revoke/set_role, any caller at all —
        perform owner-only membership changes.)
        """
        record = members.get(actor_id)
        if record is None or record.get("status") != "active":
            raise PermissionError("only an active owner may manage members")
        try:
            role = roles_mod.validate_role(str(record.get("role", "")))
        except ValueError:
            raise PermissionError(
                f"member {actor_id!r} has no valid roster role") from None
        roles_mod.require(role, "manage_members")
        return record

    def _audit(self, actor_id: str, action: str, target: str = "",
               detail: str = "") -> dict[str, Any]:
        entry = {
            "ts": time.time(), "actor_id": actor_id,
            "action": action, "target": target, "detail": detail,
        }
        with self._audit_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    # ── roster ───────────────────────────────────────────────────
    def add_person(self, *, actor_id: str, actor_role: str,
                   person_id: str, display_name: str,
                   role: str, locale: str = DEFAULT_LOCALE) -> dict[str, Any]:
        """Add a member. OWNER-only, except the bootstrap first owner."""
        with self._lock:
            return self._add_person(actor_id=actor_id, actor_role=actor_role,
                                    person_id=person_id,
                                    display_name=display_name, role=role,
                                    locale=locale)

    def _add_person(self, *, actor_id: str, actor_role: str,
                    person_id: str, display_name: str,
                    role: str, locale: str = DEFAULT_LOCALE) -> dict[str, Any]:
        role = roles_mod.validate_role(role)
        # Validate the new id BEFORE any state change: a reserved or
        # invalid id must refuse cleanly, never half-add a member.
        pid = sanitize_person_id(person_id)
        members = self._load_members()
        if members:
            self._require_manager(actor_id, members)
        elif role != roles_mod.OWNER:
            raise ValueError("the first household member must be an owner")
        if pid in members and members[pid].get("status") == "active":
            raise ValueError(f"person {pid!r} is already a member")
        now = time.time()
        members[pid] = {
            "person_id": pid, "display_name": display_name, "role": role,
            "locale": locale or DEFAULT_LOCALE, "status": "active",
            "created_ts": now, "updated_ts": now,
        }
        self._save_members(members)
        self.store.put_profile(pid, {"display_name": display_name,
                                     "role": role, "locale": locale})
        self._audit(actor_id, "person_add", pid, f"role={role}")
        return dict(members[pid])

    # ── per-person settings (profile.json, read-side) ─────────────
    def person_settings(self, person_id: str, *,
                        requester_id: str,
                        requester_role: str) -> dict[str, Any]:
        """A member's per-person settings: roster fields merged with
        their family ``profile.json`` (profile.json wins on overlap).

        This is the family service's read of ``profile.json`` — the
        read side that used to be dead. Visibility is enforced by
        the store (same boundary as items): the member themself, or
        a ``read_private_other`` holder; revoked requesters read
        nothing; a revoked member's settings are owner-only.
        """
        pid = sanitize_person_id(person_id)
        members = self._load_members()
        record = members.get(pid)
        if record is None:
            raise KeyError(f"no household member {pid!r}")
        requester = members.get(requester_id) or {}
        raw = self.store.get_profile(
            pid, requester_id=requester_id,
            requester_role=requester_role,
            requester_revoked=requester.get("status") == "revoked",
            owner_revoked=record.get("status") == "revoked")
        merged = {
            "person_id": pid,
            "display_name": record.get("display_name") or pid,
            "role": record.get("role") or "",
            "locale": record.get("locale") or DEFAULT_LOCALE,
            "status": record.get("status") or "",
        }
        if isinstance(raw, dict):
            for key, value in raw.items():
                if key not in ("person_id",):
                    merged[key] = value
        return merged

    def revoke_person(self, *, actor_id: str, actor_role: str,
                      person_id: str, reason: str = "") -> dict[str, Any]:
        """Revoke a member: immediate access cut, data kept owner-only."""
        with self._lock:
            return self._revoke_person(actor_id=actor_id,
                                       actor_role=actor_role,
                                       person_id=person_id, reason=reason)

    def _revoke_person(self, *, actor_id: str, actor_role: str,
                       person_id: str, reason: str = "") -> dict[str, Any]:
        members = self._load_members()
        self._require_manager(actor_id, members)
        pid = sanitize_person_id(person_id)
        target = members.get(pid)
        if target is None or target.get("status") != "active":
            raise KeyError(f"no active member {pid!r}")
        if target.get("role") == roles_mod.OWNER:
            owners = [m for m in members.values()
                      if m.get("role") == roles_mod.OWNER
                      and m.get("status") == "active"]
            if len(owners) <= 1:
                raise ValueError("cannot revoke the last owner")
        target["status"] = "revoked"
        target["revoked_ts"] = time.time()
        target["revoked_by"] = actor_id
        target["revoke_reason"] = reason
        self._save_members(members)
        self._audit(actor_id, "person_revoke", pid, reason)
        return dict(target)

    def set_role(self, *, actor_id: str, actor_role: str,
                 person_id: str, role: str) -> dict[str, Any]:
        """Change a member's role. OWNER-only; cannot demote the last owner."""
        with self._lock:
            return self._set_role(actor_id=actor_id, actor_role=actor_role,
                                  person_id=person_id, role=role)

    def _set_role(self, *, actor_id: str, actor_role: str,
                  person_id: str, role: str) -> dict[str, Any]:
        role = roles_mod.validate_role(role)
        members = self._load_members()
        self._require_manager(actor_id, members)
        pid = sanitize_person_id(person_id)
        target = members.get(pid)
        if target is None or target.get("status") != "active":
            raise KeyError(f"no active member {pid!r}")
        if (target.get("role") == roles_mod.OWNER and role != roles_mod.OWNER):
            owners = [m for m in members.values()
                      if m.get("role") == roles_mod.OWNER
                      and m.get("status") == "active"]
            if len(owners) <= 1:
                raise ValueError("cannot demote the last owner")
        old = target["role"]
        target["role"] = role
        target["updated_ts"] = time.time()
        self._save_members(members)
        self._audit(actor_id, "role_change", pid, f"{old} -> {role}")
        return dict(target)

    def get_member(self, person_id: str) -> dict[str, Any] | None:
        return self._load_members().get(sanitize_person_id(person_id))

    def list_members(self, *, actor_role: str,
                     include_revoked: bool = False) -> list[dict[str, Any]]:
        """Roster. Revoked members are visible only with the flag."""
        members = self._load_members()
        out = []
        for m in sorted(members.values(), key=lambda x: x["person_id"]):
            if m.get("status") == "revoked" and not include_revoked:
                continue
            out.append(dict(m))
        return out

    def is_revoked(self, person_id: str) -> bool:
        m = self.get_member(person_id)
        return bool(m and m.get("status") == "revoked")

    def is_active(self, person_id: str) -> bool:
        m = self.get_member(person_id)
        return bool(m and m.get("status") == "active")

    # ── household safety config (owner's own configuration) ────────
    def get_safety_config(self, *, actor_id: str,
                          actor_role: str) -> dict[str, Any]:
        """This household's safety config. OWNER-only (roster record).

        Returns the shipped default (``source`` =
        ``default:owner-assigned-role``) until the owner saves their
        own, then the saved config (``source`` = ``owner-configured``).
        """
        roles_mod.validate_role(actor_role)  # format only; roster rules
        with self._lock:
            self._require_manager(actor_id, self._load_members())
            return self.store.get_safety_config()

    def set_safety_config(self, *, actor_id: str, actor_role: str,
                          enabled: bool | None = None,
                          child_mode: str | None = None,
                          teen_mode: str | None = None,
                          extra_terms: list[str] | None = None,
                          removed_terms: list[str] | None = None,
                          add_terms: list[str] | None = None,
                          remove_terms: list[str] | None = None,
                          ) -> dict[str, Any]:
        """Change this household's safety config. OWNER-only, audited.

        Partial update: only the named fields change. ``enabled=False``
        turns filtering entirely off for this household — no imposed
        filtering remains. ``child_mode``/``teen_mode`` are each
        ``off`` | ``mask`` | ``refuse`` (adult/owner always pass
        unchanged). ``extra_terms``/``removed_terms`` replace the
        owner's term lists outright; ``add_terms``/``remove_terms``
        adjust them incrementally (adding a term also un-removes it,
        removing a term also un-adds it), overriding the locale pack
        either way. Persisted in this household root's
        ``safety.json`` only — another household is unaffected.
        """
        roles_mod.validate_role(actor_role)  # format only; roster rules
        with self._lock:
            self._require_manager(actor_id, self._load_members())
            cfg = self.store.get_safety_config()
            if enabled is not None:
                cfg["enabled"] = enabled
            if child_mode is not None:
                cfg["child_mode"] = child_mode
            if teen_mode is not None:
                cfg["teen_mode"] = teen_mode
            if extra_terms is not None:
                cfg["extra_terms"] = list(extra_terms)
            if removed_terms is not None:
                cfg["removed_terms"] = list(removed_terms)
            # Validate the merged shape before term arithmetic so a
            # bad mode/type refuses cleanly with nothing persisted.
            cfg = safety_mod.normalize_safety_config(cfg)
            extra = list(cfg["extra_terms"])
            removed = list(cfg["removed_terms"])
            for term in safety_mod.normalize_safety_config(
                    {"extra_terms": add_terms or []})["extra_terms"]:
                if term in removed:
                    removed.remove(term)
                if term not in extra:
                    extra.append(term)
            for term in safety_mod.normalize_safety_config(
                    {"removed_terms": remove_terms or []})["removed_terms"]:
                if term in extra:
                    extra.remove(term)
                if term not in removed:
                    removed.append(term)
            cfg["extra_terms"] = extra
            cfg["removed_terms"] = removed
            cfg["configured_by"] = actor_id
            saved = self.store.put_safety_config(cfg)
            # Audit counts/modes only — the owner's term list itself
            # does not ride the log.
            self._audit(
                actor_id, "safety_config", "",
                f"enabled={saved['enabled']} "
                f"child={saved['child_mode']} teen={saved['teen_mode']} "
                f"extra_terms={len(saved['extra_terms'])} "
                f"removed_terms={len(saved['removed_terms'])}")
            return saved

    # ── audit ────────────────────────────────────────────────────
    def audit_log(self, *, actor_role: str,
                  actor_id: str | None = None) -> list[dict[str, Any]]:
        """Read the audit log. OWNER-only.

        When ``actor_id`` is given, authority is the actor's RECORDED
        roster role (the claimed ``actor_role`` is not trusted). The
        claimed-role path remains only for callers with no actor id.
        """
        if actor_id is not None:
            record = self._load_members().get(actor_id)
            if record is None or record.get("status") != "active":
                raise PermissionError("only an active owner may read the audit log")
            try:
                role = roles_mod.validate_role(str(record.get("role", "")))
            except ValueError:
                raise PermissionError(
                    f"member {actor_id!r} has no valid roster role") from None
            roles_mod.require(role, "view_audit")
        else:
            roles_mod.require(actor_role, "view_audit")
        p = self._audit_path()
        if not p.exists():
            return []
        return [json.loads(line) for line in
                p.read_text(encoding="utf-8").splitlines() if line.strip()]
