"""Switchable per-person profiles — the runtime's "who is speaking" view.

A :class:`Profile` is a view over a person, not a new identity system:

* ``owner`` — the owner's own profile (stored record, see
  :class:`ProfileStore`).
* ``devon`` — Devon's own profile (built-in stored record).
* ``<person_id>`` with ``kind="member"`` — a view over a family
  roster member: the roster record in ``members.json`` plus the
  member's per-person settings in their family ``profile.json``
  (read through :class:`~nomorals.family.store.PerPersonStore` —
  the read side that used to be dead).
* ``custom:<slug>`` — a standalone custom profile (stored record).

The *active* profile is per ``chat_key`` and lives alongside the
per-chat mined profile in the ``chat_profiles`` table
(``nomorals.partner.chat_profile``); the default is ``owner``.

Per-profile settings: locale, timezone, model/provider override,
verbosity. A blank provider means "the global chain" — the profile
never overrides what it does not name.

Stdlib only, plus sibling-relative imports (profiles is layer L2).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "Profile",
    "ProfileStore",
    "default_profiles_path",
    "DEFAULT_OWNER_PROFILE_ID",
    "DEFAULT_DEVON_PROFILE_ID",
    "PROFILE_KINDS",
    "VERBOSITIES",
    "validate_profile_id",
]

#: The profile every chat starts on.
DEFAULT_OWNER_PROFILE_ID = "owner"
#: Devon's own profile id.
DEFAULT_DEVON_PROFILE_ID = "devon"

PROFILE_KINDS = ("owner", "member", "devon", "custom")
VERBOSITIES = ("", "terse", "normal", "verbose")

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def validate_profile_id(profile_id: str) -> str:
    """A profile id is a short slug (``custom:``-prefixed ids allowed)."""
    pid = (profile_id or "").strip()
    if not pid or not _ID_RE.match(pid):
        raise ValueError(f"invalid profile id {profile_id!r}")
    return pid


def default_profiles_path(home: Any = None) -> Path:
    """``<home>/data/profiles.json`` — the owner/custom profile record."""
    if home is not None:
        base = Path(os.path.expanduser(str(home)))
    else:
        env_home = os.environ.get("NM_HOME")
        base = Path(os.path.expanduser(env_home)) if env_home else Path.cwd()
    return base / "data" / "profiles.json"


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class Profile:
    """One switchable per-person profile.

    ``provider`` / ``fallback_chain`` name the model override: empty
    means "the global provider chain rules". ``verbosity`` is "" (no
    preference), "terse", "normal" or "verbose". ``person_id`` links a
    member profile to its family roster person; "" for owner/devon.
    """

    id: str
    name: str
    kind: str = "custom"
    locale: str = ""
    timezone: str = ""
    provider: str = ""
    fallback_chain: list[str] = field(default_factory=list)
    verbosity: str = ""
    person_id: str = ""
    created_ts: float = 0.0
    updated_ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or data.get("id") or ""),
            kind=str(data.get("kind") or "custom"),
            locale=str(data.get("locale") or ""),
            timezone=str(data.get("timezone") or ""),
            provider=str(data.get("provider") or "").strip().lower(),
            fallback_chain=[str(c).strip().lower()
                            for c in (data.get("fallback_chain") or [])
                            if str(c).strip()],
            verbosity=str(data.get("verbosity") or ""),
            person_id=str(data.get("person_id") or ""),
            created_ts=float(data.get("created_ts") or 0.0),
            updated_ts=float(data.get("updated_ts") or 0.0),
        )

    def settings(self) -> dict[str, Any]:
        """The per-person settings this profile carries (blanks omitted)."""
        out: dict[str, Any] = {}
        if self.locale:
            out["locale"] = self.locale
        if self.timezone:
            out["timezone"] = self.timezone
        if self.provider:
            out["provider"] = self.provider
        if self.fallback_chain:
            out["fallback_chain"] = list(self.fallback_chain)
        if self.verbosity:
            out["verbosity"] = self.verbosity
        return out


def _validate_profile(profile: Profile) -> Profile:
    profile.id = validate_profile_id(profile.id)
    if profile.kind not in PROFILE_KINDS:
        raise ValueError(
            f"unknown profile kind {profile.kind!r} "
            f"(one of {', '.join(PROFILE_KINDS)})")
    if profile.verbosity not in VERBOSITIES:
        raise ValueError(
            f"unknown verbosity {profile.verbosity!r} "
            f"(one of {', '.join(v or '(none)' for v in VERBOSITIES)})")
    if profile.timezone:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(profile.timezone)
        except Exception:
            raise ValueError(
                f"unknown timezone {profile.timezone!r}") from None
    if profile.kind == "member" and not profile.person_id:
        raise ValueError("a member profile needs a person_id")
    if profile.kind in ("owner", "devon") and profile.person_id:
        raise ValueError(
            f"a {profile.kind} profile carries no person_id")
    return profile


def _builtin_profiles(now: float) -> dict[str, Profile]:
    return {
        DEFAULT_OWNER_PROFILE_ID: Profile(
            id=DEFAULT_OWNER_PROFILE_ID, name="Owner", kind="owner",
            created_ts=now, updated_ts=now),
        DEFAULT_DEVON_PROFILE_ID: Profile(
            id=DEFAULT_DEVON_PROFILE_ID, name="Devon", kind="devon",
            created_ts=now, updated_ts=now),
    }


class ProfileStore:
    """The owner/custom profile record (``<home>/data/profiles.json``).

    Member profiles are NOT stored here — they are views over the
    family roster + family ``profile.json`` (see
    :class:`~nomorals.profiles.service.ProfileService`); this store
    only holds the profiles with no other home (owner, devon,
    custom). The two built-ins are created on first load.
    """

    def __init__(self, path: str | Path | None = None, *,
                 home: Any = None) -> None:
        self.path = Path(path) if path is not None \
            else default_profiles_path(home)
        self._lock = threading.RLock()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)

    # ── persistence ──────────────────────────────────────────────
    def _load(self) -> dict[str, Profile]:
        now = time.time()
        out = _builtin_profiles(now)
        if str(self.path) == ":memory:" or not self.path.exists():
            return out
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return out
        if not isinstance(raw, dict):
            return out
        for pid, row in (raw.get("profiles") or {}).items():
            if not isinstance(row, dict):
                continue
            try:
                prof = Profile.from_dict({**row, "id": pid})
                _validate_profile(prof)
            except ValueError:
                continue
            out[pid] = prof
        return out

    def _save(self, profiles: dict[str, Profile]) -> None:
        if str(self.path) == ":memory:":
            return
        payload = {"profiles": {
            pid: prof.to_dict()
            for pid, prof in sorted(profiles.items())}}
        _atomic_write_text(
            self.path, json.dumps(payload, indent=2, sort_keys=True))

    # ── API ──────────────────────────────────────────────────────
    def list(self) -> list[Profile]:
        """Stored profiles, owner first, then devon, then the rest."""
        with self._lock:
            profiles = self._load()
        order = {DEFAULT_OWNER_PROFILE_ID: 0,
                 DEFAULT_DEVON_PROFILE_ID: 1}
        return sorted(profiles.values(),
                      key=lambda p: (order.get(p.id, 2), p.id))

    def get(self, profile_id: str) -> Profile | None:
        with self._lock:
            return self._load().get(validate_profile_id(profile_id))

    def put(self, profile: Profile) -> Profile:
        """Create or replace a stored profile (validated first)."""
        _validate_profile(profile)
        now = time.time()
        with self._lock:
            profiles = self._load()
            existing = profiles.get(profile.id)
            if existing is not None and not profile.created_ts:
                profile.created_ts = existing.created_ts
            if not profile.created_ts:
                profile.created_ts = now
            profile.updated_ts = now
            profiles[profile.id] = profile
            self._save(profiles)
        return profile

    def delete(self, profile_id: str) -> bool:
        """Delete a stored profile. The built-ins refuse (owner/devon
        always exist); member views live elsewhere and are not here."""
        pid = validate_profile_id(profile_id)
        if pid in (DEFAULT_OWNER_PROFILE_ID, DEFAULT_DEVON_PROFILE_ID):
            raise ValueError(
                f"profile {pid!r} is built-in and cannot be deleted")
        with self._lock:
            profiles = self._load()
            if pid not in profiles:
                return False
            del profiles[pid]
            self._save(profiles)
            return True
