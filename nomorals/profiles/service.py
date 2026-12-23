"""Profile service — the one front door chat / CLI / brain share.

A Profile is a view over a person:

* ``owner`` / ``devon`` — stored records (``ProfileStore``).
* ``<person_id>`` (kind ``member``) — a view over a family roster
  member: roster fields from ``members.json`` merged with the
  member's per-person settings from their family ``profile.json``
  (read through :class:`~nomorals.family.store.PerPersonStore` —
  the dead read-side, now wired, with the same requester/visibility
  enforcement as ``get_item``/``list_items``).
* ``custom:<slug>`` — a standalone stored profile.

The active profile is per ``chat_key`` (``chat_profiles`` table,
default ``owner``). Switching is owner-only at every surface; the
service itself takes no caller trust — surfaces gate, the service
validates the profile exists.

Stdlib + sibling imports only (profiles is layer L2).
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from pathlib import Path
from typing import Any

from .store import (
    DEFAULT_DEVON_PROFILE_ID,
    DEFAULT_OWNER_PROFILE_ID,
    Profile,
    ProfileStore,
    validate_profile_id,
)

__all__ = [
    "ProfileService",
    "default_db_path",
    "render_profile",
    "render_profiles",
    "profile_buttons",
]

_CUSTOM_RE = re.compile(r"^custom:[a-z0-9][a-z0-9._-]{0,62}$")


def _learn(action: str, success: bool, *, detail: str = "",
           status: str | None = None) -> None:
    """True-label department learning, fail-open (never breaks a turn)."""
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail[:200],
                       status=status)
    except Exception:  # noqa: BLE001 — learning is fail-open
        pass


def _home_of(context: Any = None, home: Any = None) -> Path | None:
    if home:
        return Path(os.path.expanduser(str(home)))
    settings = getattr(context, "settings", None) if context is not None else None
    for attr in ("home_path", "home", "workspace_dir"):
        value = getattr(settings, attr, None)
        if value:
            return Path(os.path.expanduser(str(value)))
    env_home = os.environ.get("NM_HOME")
    if env_home:
        return Path(os.path.expanduser(env_home))
    return None


def default_db_path(context: Any = None, home: Any = None) -> Path:
    """``<home>/data/devon.db`` — where active-profile switches live."""
    base = _home_of(context, home) or Path.cwd()
    return base / "data" / "devon.db"


class ProfileService:
    """Profiles over the owner record, Devon, and the family roster."""

    def __init__(self, store: ProfileStore | None = None, *,
                 db: Any = None, context: Any = None,
                 home: Any = None, db_path: str | Path | None = None) -> None:
        self._home = _home_of(context, home)
        self.store = store or ProfileStore(home=self._home)
        self.db = db if db is not None else getattr(context, "db", None)
        self.context = context
        self._db_path = db_path

    @classmethod
    def from_context(cls, context: Any = None) -> "ProfileService":
        return cls(context=context)

    # ── member views (family roster + profile.json) ──────────────
    def _household(self) -> Any | None:
        try:
            from ..family.members import Household
            root = (self._home / "family") if self._home is not None else None
            return Household(root) if root is not None else Household()
        except Exception:  # noqa: BLE001 - no household, no member views
            return None

    def _member_profile(self, person_id: str,
                        roster: dict[str, Any] | None = None) -> Profile | None:
        """A member's profile view, or None when not on the roster."""
        household = self._household()
        if household is None:
            return None
        members = household._load_members()
        record = (roster if roster is not None
                  else members.get(person_id))
        if record is None or record.get("status") != "active":
            return None
        settings: dict[str, Any] = {}
        try:
            # The owner reads a member's per-person settings (the
            # requester is the household owner, matching get_item's
            # read_private_other rule); a revoked requester reads
            # nothing, and a revoked member's settings are owner-only.
            raw = household.store.get_profile(
                person_id, requester_id="owner",
                requester_role="owner",
                owner_revoked=record.get("status") == "revoked")
            if isinstance(raw, dict):
                settings = raw
        except (PermissionError, KeyError, ValueError):
            settings = {}
        return Profile(
            id=person_id,
            name=str(record.get("display_name") or person_id),
            kind="member",
            locale=str(settings.get("locale")
                       or record.get("locale") or ""),
            timezone=str(settings.get("timezone") or ""),
            provider=str(settings.get("provider") or ""),
            fallback_chain=[str(c) for c in
                            (settings.get("fallback_chain") or [])],
            verbosity=str(settings.get("verbosity") or ""),
            person_id=person_id,
            created_ts=float(record.get("created_ts") or 0.0),
            updated_ts=float(settings.get("updated_ts")
                             or record.get("updated_ts") or 0.0),
        )

    # ── reads ────────────────────────────────────────────────────
    def list_profiles(self) -> list[Profile]:
        """Stored profiles + live member views (owner first)."""
        out = list(self.store.list())
        seen = {p.id for p in out}
        household = self._household()
        if household is not None:
            try:
                members = household._load_members()
            except Exception:  # noqa: BLE001
                members = {}
            for pid, record in sorted(members.items()):
                if record.get("status") != "active" or pid in seen:
                    continue
                view = self._member_profile(pid, roster=record)
                if view is not None:
                    out.append(view)
        return out

    def get_profile(self, profile_id: str) -> Profile | None:
        """One profile by id: stored record, else member view."""
        pid = validate_profile_id(profile_id)
        stored = self.store.get(pid)
        if stored is not None:
            return stored
        return self._member_profile(pid)

    def resolve(self, profile_id: str = "") -> Profile:
        """The profile for an id, or the owner default when unknown.

        Fail-open: a malformed stored id (corrupt chat_profiles row,
        a deleted member) resolves to owner instead of raising into
        the turn — per-turn resolution must never crash the chat.
        """
        pid = (profile_id or "").strip() or DEFAULT_OWNER_PROFILE_ID
        try:
            found = self.get_profile(pid)
        except ValueError:
            found = None
        if found is not None:
            return found
        return self.store.get(DEFAULT_OWNER_PROFILE_ID) or Profile(
            id=DEFAULT_OWNER_PROFILE_ID, name="Owner", kind="owner")

    # ── active profile per chat ──────────────────────────────────
    def active_profile_id(self, chat_key: str = "") -> str:
        """The active profile id for a chat ("" = owner default)."""
        if not self.db or not chat_key:
            return ""
        try:
            from ..partner.chat_profile import get_active_profile_id
            return get_active_profile_id(self.db, chat_key)
        except Exception:  # noqa: BLE001 - no stored profile, owner default
            return ""

    def active_profile(self, chat_key: str = "") -> Profile:
        """The resolved active profile for a chat (default owner)."""
        return self.resolve(self.active_profile_id(chat_key))

    def switch(self, chat_key: str, profile_id: str) -> Profile:
        """Set a chat's active profile. The profile must exist; an
        unknown id refuses instead of silently landing on owner."""
        if not chat_key:
            raise ValueError("switch needs a chat to switch in")
        profile = self.get_profile(profile_id)
        if profile is None:
            known = [p.id for p in self.list_profiles()]
            raise KeyError(
                f"no profile {profile_id!r} — known: "
                f"{', '.join(known) or '(none)'}")
        if self.db is None:
            _learn("switch", False, detail="no database",
                   status="errored")
            raise RuntimeError("no database — cannot store the switch")
        from ..partner.chat_profile import set_active_profile_id
        set_active_profile_id(self.db, chat_key, profile.id)
        _learn("switch", True, detail=f"kind={profile.kind}")
        return profile

    # ── creation ─────────────────────────────────────────────────
    def create_profile(self, name: str, *, kind: str = "custom",
                       person_id: str = "", locale: str = "",
                       timezone: str = "", provider: str = "",
                       fallback_chain: list[str] | None = None,
                       verbosity: str = "") -> Profile:
        """Create a profile.

        ``kind="member"`` needs a roster ``person_id`` — the settings
        are written into that member's family ``profile.json``
        (merged with what is already there), and the profile itself
        stays a view, never a stored duplicate. Any other kind stores
        a record (id ``custom:<slug>`` unless the caller names an
        explicit id-shaped name for owner/devon — which refuses: the
        built-ins are not re-creatable).
        """
        name = (name or "").strip()
        if not name:
            raise ValueError("create needs a name")
        kind = (kind or "custom").strip().lower()
        if kind not in ("member", "custom"):
            raise ValueError(
                "create makes member or custom profiles — "
                "owner and devon already exist")
        now = time.time()
        if kind == "member":
            pid = (person_id or "").strip()
            if not pid:
                raise ValueError("a member profile needs person_id=<id>")
            household = self._household()
            if household is None:
                raise KeyError(f"no household — no member {pid!r}")
            members = household._load_members()
            if pid not in members or \
                    members[pid].get("status") != "active":
                raise KeyError(f"no active household member {pid!r}")
            # Merge the new settings into the member's profile.json
            # (owner writes, matching put_profile's enforcement).
            try:
                existing = household.store.get_profile(
                    pid, requester_id="owner", requester_role="owner") or {}
            except (PermissionError, KeyError, ValueError):
                existing = {}
            merged = dict(existing)
            for key, value in (
                    ("locale", locale), ("timezone", timezone),
                    ("provider", provider),
                    ("verbosity", verbosity)):
                if str(value or "").strip():
                    merged[key] = str(value).strip()
            if fallback_chain:
                merged["fallback_chain"] = [
                    str(c).strip().lower() for c in fallback_chain
                    if str(c).strip()]
            merged["display_name"] = str(
                members[pid].get("display_name") or pid)
            household.store.put_profile(
                pid, merged, requester_id="owner",
                requester_role="owner")
            view = self._member_profile(pid, roster=members[pid])
            if view is None:  # pragma: no cover - roster just checked
                raise RuntimeError(f"member {pid!r} vanished mid-create")
            return view
        import unicodedata

        folded = unicodedata.normalize("NFKD", name).encode(
            "ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")
        if not slug:
            # A name with no ASCII-foldable letters still gets a
            # stable id (hash slug) instead of a refusal — the
            # owner's name is the owner's, in any script.
            import hashlib

            slug = "p" + hashlib.sha256(
                name.encode("utf-8")).hexdigest()[:12]
        pid = f"custom:{slug}"
        if self.store.get(pid) is not None:
            suffix = 2
            while self.store.get(f"{pid}-{suffix}") is not None:
                suffix += 1
            pid = f"{pid}-{suffix}"
        return self.store.put(Profile(
            id=pid, name=name, kind="custom",
            locale=(locale or "").strip(),
            timezone=(timezone or "").strip(),
            provider=(provider or "").strip().lower(),
            fallback_chain=[str(c).strip().lower()
                            for c in (fallback_chain or [])
                            if str(c).strip()],
            verbosity=(verbosity or "").strip(),
            created_ts=now, updated_ts=now))

    def delete_profile(self, profile_id: str) -> bool:
        """Delete a custom profile (built-ins and member views refuse)."""
        pid = validate_profile_id(profile_id)
        if not pid.startswith("custom:"):
            _learn("delete", False, detail="not custom",
                   status="denied")
            raise ValueError(
                f"only custom profiles can be deleted ({pid!r} is not one)")
        deleted = self.store.delete(pid)
        _learn("delete", deleted,
               detail="" if deleted else "unknown profile",
               status=None if deleted else "errored")
        return deleted

    # ── update / search / bulk ───────────────────────────────────
    def update_profile(self, profile_id: str, *,
                       name: str | None = None,
                       locale: str | None = None,
                       timezone: str | None = None,
                       provider: str | None = None,
                       fallback_chain: list[str] | None = None,
                       verbosity: str | None = None) -> Profile:
        """Edit a profile's settings (the missing verb: create had
        no counterpart, so changing the owner's model/locale meant
        delete-and-recreate).  ``None`` = leave unchanged; ``""``
        clears a setting back to the global default.  Member
        profiles write through to their family ``profile.json``;
        owner/devon/custom update the stored record.  Capability
        invariants hold: settings are preferences, never a
        capability cut — every profile keeps the full system.
        """
        profile = self.get_profile(profile_id)
        if profile is None:
            _learn("update", False, detail="unknown profile",
                   status="errored")
            raise KeyError(f"no profile {profile_id!r}")
        if profile.kind == "member":
            household = self._household()
            if household is None:
                raise KeyError(f"no household — no member {profile_id!r}")
            try:
                existing = household.store.get_profile(
                    profile.person_id, requester_id="owner",
                    requester_role="owner") or {}
            except (PermissionError, KeyError, ValueError):
                existing = {}
            merged = dict(existing)
            for key, value in (("locale", locale),
                               ("timezone", timezone),
                               ("provider", provider),
                               ("verbosity", verbosity)):
                if value is not None:
                    merged[key] = str(value).strip()
            if fallback_chain is not None:
                merged["fallback_chain"] = [
                    str(c).strip().lower() for c in fallback_chain
                    if str(c).strip()]
            household.store.put_profile(
                profile.person_id, merged, requester_id="owner",
                requester_role="owner")
            view = self._member_profile(profile.person_id)
            if view is None:
                raise RuntimeError(
                    f"member {profile_id!r} vanished mid-update")
            _learn("update", True, detail="kind=member")
            return view
        updated = Profile(
            id=profile.id,
            name=profile.name if name is None else str(name).strip(),
            kind=profile.kind,
            locale=profile.locale if locale is None else locale,
            timezone=(profile.timezone if timezone is None
                      else timezone),
            provider=(profile.provider if provider is None
                      else provider),
            fallback_chain=(list(profile.fallback_chain)
                            if fallback_chain is None
                            else list(fallback_chain)),
            verbosity=(profile.verbosity if verbosity is None
                       else verbosity),
            person_id=profile.person_id,
            created_ts=profile.created_ts,
            updated_ts=time.time())
        try:
            saved = self.store.put(updated)
        except ValueError:
            _learn("update", False, detail="validation refused",
                   status="errored")
            raise
        _learn("update", True, detail=f"kind={saved.kind}")
        return saved

    def search(self, query: str = "") -> list[Profile]:
        """Profiles matching free text across stored + member views."""
        needle = (query or "").casefold()
        rows = self.list_profiles()
        if not needle:
            return rows
        return [p for p in rows if needle in " ".join(
            [p.id, p.name, p.kind, p.provider, p.locale,
             p.timezone, p.person_id]).casefold()]

    def switch_many(self, switches: list[dict[str, Any]]) -> dict[str, Any]:
        """Switch many chats in parallel lanes, per-chat isolation.

        Each row ``{chat_key, profile_id}``; a bad row is named in
        ``errors`` and never sinks the batch.  Different chats are
        independent keys — no chat waits behind another's switch.
        """
        from .department import parallel_map

        def one(row: dict[str, Any]) -> dict[str, Any]:
            if not isinstance(row, dict):
                raise ValueError("row must be a mapping")
            chat_key = str(row.get("chat_key") or "")
            profile = self.switch(
                chat_key, str(row.get("profile_id") or ""))
            return {"chat_key": chat_key, "profile_id": profile.id}

        results = parallel_map(
            one, list(switches or []), capture_errors=True,
            key=lambda r: str(r.get("chat_key") or "")
            if isinstance(r, dict) else None)
        switched = [r for r in results
                    if isinstance(r, dict) and r.get("ok") is not False]
        errors = [{"index": i, "error": r.get("error")}
                  for i, r in enumerate(results)
                  if isinstance(r, dict) and r.get("ok") is False]
        _learn("switch_many", not errors,
               detail=f"{len(switched)}/{len(results)} switched",
               status=None if not errors else "errored")
        return {"ok": not errors, "switched": switched,
                "errors": errors}

    def status(self) -> dict[str, Any]:
        """Service status: counts by kind, store doctor, surface."""
        rows = self.list_profiles()
        by_kind: dict[str, int] = {}
        for prof in rows:
            by_kind[prof.kind] = by_kind.get(prof.kind, 0) + 1
        return {"ok": True, "profiles": len(rows), "by_kind": by_kind,
                "store": self.store.doctor(),
                "has_db": self.db is not None}

    # ── per-turn resolution ──────────────────────────────────────
    def profile_for_turn(self, chat_key: str = "") -> Profile:
        """The active profile for one turn (owner when nothing stored)."""
        return self.active_profile(chat_key)


def _setting_lines(profile: Profile) -> list[str]:
    settings = profile.settings()
    if not settings:
        return ["  settings: (global defaults — nothing overridden)"]
    labels = {"locale": "locale", "timezone": "timezone",
              "provider": "model/provider",
              "fallback_chain": "fallbacks",
              "verbosity": "verbosity"}
    lines = []
    for key, value in settings.items():
        label = labels.get(key, key)
        shown = ", ".join(value) if isinstance(value, list) else value
        lines.append(f"  {label}: {shown}")
    return lines


def render_profile(profile: Profile, *, active: bool = False) -> str:
    """The designed frame for one profile (copyable switch command)."""
    marker = " ● active here" if active else ""
    lines = ["╭─ 👤 ─────────────────────────────",
             f"│ {profile.name} (id {profile.id}){marker}",
             f"│ kind: {profile.kind}"
             + (f" · person: {profile.person_id}"
                if profile.person_id else ""),
             "├──────────────────────────────────"]
    lines.extend(_setting_lines(profile))
    lines.append("├──────────────────────────────────")
    lines.append(f"│ switch: `/profile switch {profile.id}`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_profiles(profiles: list[Profile], *,
                    active_id: str = "") -> str:
    """The designed frame for the profile list."""
    lines = ["╭─ 👤 ─────────────────────────────",
             f"│ profiles ({len(profiles)})",
             "├──────────────────────────────────"]
    if not profiles:
        lines.append("│ no profiles yet")
        lines.append("│ create one: `/profile create <name>`")
    for p in profiles:
        mark = " ●" if p.id == active_id else ""
        settings = p.settings()
        detail = ""
        if settings.get("provider"):
            detail = f" · model {settings['provider']}"
        if settings.get("timezone"):
            detail += f" · {settings['timezone']}"
        lines.append(f"│  {p.name} [{p.id}] ({p.kind}){detail}{mark}")
        lines.append(f"│     show: `/profile show {p.id}`"
                     f" · switch: `/profile switch {p.id}`")
    lines.append("├──────────────────────────────────")
    lines.append("│ `/profile list` · `/profile create <name>`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def profile_buttons(profiles: list[Profile]) -> list[dict[str, str]]:
    """Tappable per-profile buttons (each goes to its own profile)."""
    buttons = [
        {"label": f"👤 {p.name}",
         "command": f"/profile show {p.id}"}
        for p in profiles
    ]
    buttons.append({"label": "👥 All profiles",
                    "command": "/profile list"})
    return buttons
