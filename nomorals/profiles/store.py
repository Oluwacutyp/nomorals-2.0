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
import math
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
    "ProfileStoreError",
    "SCHEMA_VERSION",
    "default_profiles_path",
    "DEFAULT_OWNER_PROFILE_ID",
    "DEFAULT_DEVON_PROFILE_ID",
    "PROFILE_KINDS",
    "VERBOSITIES",
    "validate_profile_id",
]

#: Persisted schema version (migration: v0 = bare profiles map).
SCHEMA_VERSION = 1


class ProfileStoreError(RuntimeError):
    """A store operation refused in words (unreadable state)."""


#: The profile every chat starts on.
DEFAULT_OWNER_PROFILE_ID = "owner"
#: Devon's own profile id.
DEFAULT_DEVON_PROFILE_ID = "devon"

PROFILE_KINDS = ("owner", "member", "devon", "custom")
VERBOSITIES = ("", "terse", "normal", "verbose")

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def validate_profile_id(profile_id: str) -> str:
    """A profile id is a short slug (``custom:``-prefixed ids allowed).

    Garbage types refuse by name; the caller's value is never echoed.
    """
    if not isinstance(profile_id, str):
        raise ValueError("profile id must be a string")
    pid = profile_id.strip()
    if not pid or not _ID_RE.match(pid):
        raise ValueError("invalid profile id")
    return pid


def _home_base(home: Any = None) -> Path:
    """The data home: explicit > NM_HOME > NOMORALS_HOME > ~/.nomorals.

    A blank home is never the cwd (wave-230 root fix: a blank
    ``NM_HOME`` used to root the store in whatever directory the
    process happened to start in).
    """
    if home is not None:
        if not isinstance(home, (str, Path)) or not str(home).strip() \
                or "\x00" in str(home):
            raise ValueError("home must be a non-blank path")
        return Path(os.path.expanduser(str(home).strip()))
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return Path(os.path.expanduser(env))
    return Path(os.path.expanduser("~/.nomorals"))


def default_profiles_path(home: Any = None) -> Path:
    """``<home>/data/profiles.json`` — the owner/custom profile record."""
    return _home_base(home) / "data" / "profiles.json"


def _atomic_write_text(path: Path, text: str) -> None:
    """Unique tmp + fsync + replace + dir fsync (durable write)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        # O_EXCL: a pre-planted symlink at the tmp name is refused,
        # never followed out of the store directory.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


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
        """Strict row decode: garbage types refuse by name instead
        of laundering (a bare-string fallback_chain used to
        char-split into one-letter providers; a bool timestamp
        read as 1.0; a dict name stringified)."""
        if not isinstance(data, dict):
            raise ValueError("profile row must be a mapping")
        unknown = sorted(set(data) - {
            "id", "name", "kind", "locale", "timezone", "provider",
            "fallback_chain", "verbosity", "person_id",
            "created_ts", "updated_ts"})
        if unknown:
            raise ValueError("profile row has unknown field(s)")

        def _str(key: str, default: str = "") -> str:
            value = data.get(key, default)
            if value is None:
                return default
            if not isinstance(value, str):
                raise ValueError(f"profile {key} must be a string")
            return value

        def _ts(key: str) -> float:
            value = data.get(key, 0.0)
            if value is None:
                return 0.0
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) \
                    or not math.isfinite(float(value)) \
                    or float(value) < 0:
                raise ValueError(
                    f"profile {key} must be a finite timestamp")
            return float(value)

        chain = data.get("fallback_chain", [])
        if chain is None:
            chain = []
        if isinstance(chain, str) or not isinstance(chain, (list, tuple)):
            raise ValueError(
                "profile fallback_chain must be a list of strings, "
                "not a bare string")
        if any(not isinstance(c, str) for c in chain):
            raise ValueError(
                "profile fallback_chain must be a list of strings")
        return cls(
            id=_str("id"),
            name=_str("name") or _str("id"),
            kind=_str("kind", "custom") or "custom",
            locale=_str("locale"),
            timezone=_str("timezone"),
            provider=_str("provider").strip().lower(),
            fallback_chain=[c.strip().lower() for c in chain
                            if c.strip()],
            verbosity=_str("verbosity"),
            person_id=_str("person_id"),
            created_ts=_ts("created_ts"),
            updated_ts=_ts("updated_ts"),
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
    """Validate + normalise one stored profile.

    Kind/id coherence is structural (wave-230 root fix): the
    owner record is id ``owner`` kind ``owner``, Devon is
    ``devon``/``devon``, stored customs are ``custom:<slug>``,
    and member profiles are views over the family roster —
    never stored rows a put/import can mint or clobber.
    Error messages name the field, never echo the value.
    """
    if not isinstance(profile, Profile):
        raise ValueError("profile must be a Profile")
    profile.id = validate_profile_id(profile.id)
    if not isinstance(profile.name, str) or not profile.name.strip():
        raise ValueError("a profile needs a name")
    profile.name = profile.name.strip()
    for field_name in ("locale", "timezone", "provider",
                       "verbosity", "person_id", "kind"):
        value = getattr(profile, field_name)
        if not isinstance(value, str):
            raise ValueError(f"profile {field_name} must be a string")
        setattr(profile, field_name, value.strip())
    profile.kind = profile.kind.lower() or "custom"
    profile.provider = profile.provider.lower()
    profile.verbosity = profile.verbosity.lower()
    if profile.locale and not re.match(
            r"^[A-Za-z]{2,3}([_-][A-Za-z0-9]{2,8})*$", profile.locale):
        raise ValueError("unknown locale")
    if profile.provider and re.search(r"[\s\x00-\x1f\x7f]",
                                      profile.provider):
        raise ValueError("provider must be one token")
    if isinstance(profile.fallback_chain, str) or not isinstance(
            profile.fallback_chain, (list, tuple)):
        raise ValueError(
            "fallback_chain must be a list of strings, "
            "not a bare string")
    seen: set[str] = set()
    chain: list[str] = []
    for entry in profile.fallback_chain:
        if not isinstance(entry, str):
            raise ValueError("fallback_chain must be a list of strings")
        name = entry.strip().lower()
        if name and re.search(r"[\s\x00-\x1f\x7f]", name):
            raise ValueError("fallback providers must be one token each")
        if name and name not in seen and name != profile.provider:
            seen.add(name)
            chain.append(name)
    profile.fallback_chain = chain
    if profile.kind not in PROFILE_KINDS:
        raise ValueError(
            "unknown profile kind (one of "
            + ", ".join(PROFILE_KINDS) + ")")
    if profile.kind == "member":
        raise ValueError(
            "member profiles are roster views, never stored rows")
    if profile.kind == "owner" and profile.id != DEFAULT_OWNER_PROFILE_ID:
        raise ValueError("the owner profile is the owner record")
    if profile.kind == "devon" and profile.id != DEFAULT_DEVON_PROFILE_ID:
        raise ValueError("the devon profile is the devon record")
    if profile.kind == "custom" and not profile.id.startswith("custom:"):
        raise ValueError("custom profiles carry a custom: id")
    if profile.id in (DEFAULT_OWNER_PROFILE_ID,
                      DEFAULT_DEVON_PROFILE_ID) \
            and profile.kind != profile.id:
        raise ValueError("built-in profiles keep their kind")
    if profile.verbosity not in VERBOSITIES:
        raise ValueError(
            "unknown verbosity (one of "
            + ", ".join(v or "(none)" for v in VERBOSITIES) + ")")
    if profile.timezone:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(profile.timezone)
        except Exception:
            raise ValueError("unknown timezone") from None
    if profile.kind in ("owner", "devon") and profile.person_id:
        raise ValueError("a built-in profile carries no person_id")
    if profile.person_id:
        validate_profile_id(profile.person_id)
    for field_name in ("created_ts", "updated_ts"):
        value = getattr(profile, field_name)
        if isinstance(value, bool) or not isinstance(
                value, (int, float)) \
                or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError(
                f"profile {field_name} must be a finite timestamp")
        setattr(profile, field_name, float(value))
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
        if path is not None and (not isinstance(path, (str, Path))
                                 or not str(path).strip()
                                 or "\x00" in str(path)):
            raise ValueError("profile store path must be a non-blank path")
        self.path = Path(path) if path is not None \
            else default_profiles_path(home)
        self._lock = threading.RLock()
        #: :memory: stores keep their rows here (a put must read
        #: back — the old no-op save silently lost every write).
        self._memory: dict[str, Profile] | None = \
            {} if str(self.path) == ":memory:" else None
        self._unreadable: str | None = None
        self.recovered_from_backup = False
        # No mkdir here (wave 230): constructing/reading a store
        # creates nothing; the first write makes the directory.

    # ── persistence ──────────────────────────────────────────────
    def _backup_path(self) -> Path:
        """The backup mirror path."""
        return self.path.with_suffix(self.path.suffix + ".bak")

    def _corrupt_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".corrupt")

    def _symlink_refusal(self) -> str | None:
        """A symlinked store file, backup or data directory is
        refused — never read or written through (traversal)."""
        if self._memory is not None:
            return None
        for candidate in (self.path, self._backup_path(),
                          self.path.parent):
            try:
                if candidate.is_symlink():
                    return ("profile store is a symlink — refused, "
                            "nothing read or written through it")
            except OSError:
                return "profile store is unreadable"
        return None

    def _parse(self, raw: Any) -> dict[str, Profile] | None:
        """Rows from a decoded payload (v0/v1), or None if corrupt.

        Wave-230 root fix: a garbage row used to be silently
        dropped, so a damaged store read as a smaller, fabricated
        truth.  Any bad row, id/key mismatch or unknown schema
        version makes the whole payload corrupt — named, then
        backup recovery or quarantine decides, never silent loss.
        """
        if not isinstance(raw, dict):
            return None
        if "profiles" in raw:
            version = raw.get("version", SCHEMA_VERSION)
            if isinstance(version, bool) or version != SCHEMA_VERSION:
                return None
            if set(raw) - {"version", "profiles"}:
                return None
            rows = raw.get("profiles")
        elif raw and all(isinstance(v, dict) for v in raw.values()):
            rows = raw  # v0: bare profiles map (migration on save)
        else:
            return None
        if not isinstance(rows, dict):
            return None
        out: dict[str, Profile] = {}
        for pid, row in rows.items():
            if not isinstance(row, dict):
                return None
            if row.get("id", pid) != pid:
                return None
            try:
                prof = Profile.from_dict({**row, "id": pid})
                _validate_profile(prof)
            except ValueError:
                return None
            out[pid] = prof
        return out

    @staticmethod
    def _decode(text: str) -> Any:
        """JSON decode refusing duplicate keys (last-wins would
        silently drop a profile row)."""
        def _no_dupes(pairs: list) -> dict:
            out: dict[str, Any] = {}
            for key, value in pairs:
                if key in out:
                    raise ValueError("duplicate key in profile store")
                out[key] = value
            return out

        return json.loads(text, object_pairs_hook=_no_dupes)

    def _load(self) -> dict[str, Profile]:
        """Load profiles: built-ins + stored, backup recovery, quarantine.

        Corrupt main bytes recover from the ``.bak`` mirror (only
        a real mirror — one carrying both built-ins — counts; an
        empty backup never launders corruption into a
        builtins-only rewrite).  With no usable backup the bytes
        are quarantined to ``profiles.json.corrupt`` (an existing
        quarantine is never overwritten) and saves then REFUSE
        rather than overwriting them.  A quarantine with no main
        file is still named unreadable on every later load —
        never a silent empty store.
        """
        now = time.time()
        out = _builtin_profiles(now)
        # recovered_from_backup is sticky for the instance: it
        # names that a recovery happened, even after the
        # rewritten main file loads cleanly on the next read.
        if self._memory is not None:
            self._unreadable = None
            out.update(self._memory)
            return out
        refusal = self._symlink_refusal()
        if refusal:
            self._unreadable = refusal
            raise ProfileStoreError(refusal)
        if not self.path.exists():
            if self._corrupt_path().exists():
                self._unreadable = (
                    "profile store is corrupt — original bytes "
                    "quarantined as profiles.json.corrupt, "
                    "refusing to read it as empty")
            else:
                self._unreadable = None
            return out
        try:
            parsed = self._parse(
                self._decode(self.path.read_text(encoding="utf-8")))
            if parsed is None:
                raise ValueError("profiles file is not a profiles map")
        except (OSError, ValueError):
            backup = None
            try:
                backup = self._parse(self._decode(
                    self._backup_path().read_text(encoding="utf-8")))
            except (OSError, ValueError):
                backup = None
            if backup is not None and {
                    DEFAULT_OWNER_PROFILE_ID,
                    DEFAULT_DEVON_PROFILE_ID} <= set(backup):
                self._unreadable = None
                self.recovered_from_backup = True
                out.update(backup)
                try:
                    self._write(out)
                except (OSError, ProfileStoreError):
                    pass
                return out
            if not self._corrupt_path().exists():
                try:
                    self.path.replace(self._corrupt_path())
                except OSError:
                    pass
            self._unreadable = (
                "profile store is corrupt — original bytes "
                "quarantined as profiles.json.corrupt, "
                "refusing to overwrite or empty them")
            return out
        self._unreadable = None
        out.update(parsed)
        return out

    def unreadable(self) -> str | None:
        """The named unreadable reason after a load, or None."""
        with self._lock:
            self._load()
            return self._unreadable

    def _write(self, profiles: dict[str, Profile]) -> None:
        """Atomic write + backup mirror (schema-versioned payload)."""
        refusal = self._symlink_refusal()
        if refusal:
            raise ProfileStoreError(refusal)
        payload = {"version": SCHEMA_VERSION, "profiles": {
            pid: prof.to_dict()
            for pid, prof in sorted(profiles.items())}}
        text = json.dumps(payload, indent=2, sort_keys=True)
        _atomic_write_text(self.path, text)
        if (os.environ.get("NM_PROFILES_BACKUP") or "1").strip() \
                not in ("0", "false", "no"):
            try:
                _atomic_write_text(self._backup_path(), text)
            except OSError:
                pass  # insurance, not the save itself

    def _save(self, profiles: dict[str, Profile]) -> None:
        """Persist; refuse over quarantined unreadable bytes."""
        if self._memory is not None:
            self._memory = dict(profiles)
            return
        if self._unreadable is not None:
            raise ProfileStoreError(self._unreadable)
        self._write(profiles)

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
                "built-in profiles cannot be deleted")
        if not pid.startswith("custom:"):
            raise ValueError(
                "only custom profiles can be deleted from the store")
        with self._lock:
            profiles = self._load()
            if pid not in profiles:
                return False
            del profiles[pid]
            self._save(profiles)
            return True

    # ── export / import / doctor ─────────────────────────────────
    def export_rows(self) -> list[dict[str, Any]]:
        """Every stored profile as rows (backup / migration shape)."""
        with self._lock:
            return [p.to_dict() for p in self.list()]

    def import_rows(self, rows: list[dict[str, Any]], *,
                    replace: bool = False) -> dict[str, Any]:
        """Import profile rows in ONE transaction, per-row isolation.

        Existing ids are skipped (named) unless ``replace=True`` —
        an import never silently clobbers the owner's profiles.
        Built-ins may be updated (their settings are the owner's).
        """
        if isinstance(rows, str) or not isinstance(rows, (list, tuple)):
            raise ValueError(
                "import rows must be a list of profile mappings, "
                "not a bare string")
        if not isinstance(replace, bool):
            raise ValueError("replace must be a boolean")
        added: list[str] = []
        skipped: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        with self._lock:
            profiles = self._load()
            if self._unreadable is not None:
                raise ProfileStoreError(self._unreadable)
            for i, row in enumerate(rows):
                try:
                    if not isinstance(row, dict):
                        raise ValueError("row must be a mapping")
                    prof = Profile.from_dict(row)
                    _validate_profile(prof)
                    if prof.id in profiles and not replace \
                            and prof.kind not in ("owner", "devon"):
                        skipped.append({"id": prof.id,
                                        "reason": "already exists"})
                        continue
                    now = time.time()
                    existing = profiles.get(prof.id)
                    if existing is not None and not prof.created_ts:
                        prof.created_ts = existing.created_ts
                    prof.created_ts = prof.created_ts or now
                    prof.updated_ts = now
                    profiles[prof.id] = prof
                    added.append(prof.id)
                except Exception as exc:  # noqa: BLE001 — isolate row
                    # Sanitized: field named, caller value never echoed.
                    errors.append({"index": i, "error": str(exc)})
            if added:
                self._save(profiles)
        return {"ok": not errors, "added": added,
                "skipped": skipped, "errors": errors}

    def search(self, query: str = "") -> list[Profile]:
        """Profiles matching free text (id/name/kind/provider/locale)."""
        if not isinstance(query, str):
            raise ValueError("search query must be a string")
        needle = query.strip().casefold()
        rows = self.list()
        if not needle:
            return rows
        return [p for p in rows if needle in " ".join(
            [p.id, p.name, p.kind, p.provider, p.locale,
             p.timezone]).casefold()]

    def doctor(self) -> dict[str, Any]:
        """Store health: counts by kind, backup, recovery state."""
        with self._lock:
            try:
                profiles = self.list()
            except ProfileStoreError:
                profiles = []
            by_kind: dict[str, int] = {}
            for prof in profiles:
                by_kind[prof.kind] = by_kind.get(prof.kind, 0) + 1
            return {
                "ok": self._unreadable is None,
                "path": str(self.path),
                "schema_version": SCHEMA_VERSION,
                "profiles": len(profiles), "by_kind": by_kind,
                "backup_exists": (
                    self._backup_path().exists()
                    if self._memory is None else False),
                "recovered_from_backup": self.recovered_from_backup,
                "corrupt_quarantine": (
                    self._corrupt_path().exists()
                    if self._memory is None else False),
                "unreadable": self._unreadable,
            }
