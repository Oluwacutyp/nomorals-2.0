"""Per-person family store: one directory per person, no cross-person reads.

Layout under the family root (default ``~/.devon/family/``)::

    <root>/members.json          household roster (members.py owns it)
    <root>/audit.jsonl           household audit log (members.py owns it)
    <root>/safety.json           household owner's safety config
                                 (absent = shipped default for the
                                 owner-assigned child/teen roles)
    <root>/<person_id>/profile.json
    <root>/<person_id>/items.json

Every method takes an explicit ``person_id`` and touches ONLY that
person's directory. There is no "list everything for everyone" path:
``get_item`` / ``list_items`` enforce shared-vs-private visibility in
code — private items are returned only to their owner or to a member
with the ``read_private_other`` permission (the household owner), and
a revoked member's items are owner-only regardless of visibility.

This store imports stdlib only. It cannot see owner memory, accounts,
vaults, or connectors — there is no path to them.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from . import roles as roles_mod
from .safety import (SOURCE_OWNER, default_safety_config,
                     filter_for_role, normalize_safety_config,
                     scan_text)

__all__ = ["FamilyItem", "PerPersonStore", "default_family_root"]


def default_family_root() -> Path:
    """The family state root. Per-person state lives under this, always."""
    return Path.home() / ".devon" / "family"


_PERSON_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

#: Household-structural filenames that live AT the family root. A person
#: id equal to one of these would make the person's directory collide
#: with the roster / audit log / shared-layer DB file itself.
_RESERVED_PERSON_IDS = frozenset({
    "members.json",      # members.py roster file
    "audit.jsonl",       # members.py audit log
    "household_shared.db",  # household shared-layer SQLite file
    "safety.json",       # household owner's safety config file
})


def sanitize_person_id(person_id: str) -> str:
    """Reject anything that could escape the person's directory."""
    if not person_id or not isinstance(person_id, str):
        raise ValueError("person_id must be a non-empty string")
    if person_id in (".", "..") or "/" in person_id or "\\" in person_id:
        raise ValueError(f"invalid person_id {person_id!r}")
    if person_id.lower() in _RESERVED_PERSON_IDS:
        raise ValueError(
            f"person_id {person_id!r} collides with a household file name")
    if not _PERSON_RE.match(person_id):
        raise ValueError(f"invalid person_id {person_id!r}")
    return person_id


_ROOT_LOCKS: dict[str, threading.RLock] = {}
_ROOT_LOCKS_GUARD = threading.Lock()


def root_lock(root: Path | str) -> threading.RLock:
    """The one lock per family root, shared by every store on that root.

    Item and roster files are whole-file JSON: a load-modify-save from
    two store/household instances over the same root must serialise,
    or the later save silently drops the earlier one's changes.
    """
    key = str(Path(root).resolve())
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _ROOT_LOCKS[key] = lock
        return lock


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (tmp file + ``os.replace``).

    A crash mid-write must never leave a truncated JSON file behind:
    the previous complete file stays in place until the new one is
    fully written, so a reader can never observe a torn state file.
    """
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class FamilyItem:
    """One stored family item. ``visibility`` is the sharing boundary."""

    id: str
    owner_id: str
    kind: str
    title: str
    body: str = ""
    visibility: str = "private"  # "shared" | "private"
    kid_safe: bool = True
    locale: str = "ng"
    created_ts: float = 0.0
    updated_ts: float = 0.0
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FamilyItem":
        return cls(
            id=str(data["id"]),
            owner_id=str(data["owner_id"]),
            kind=str(data.get("kind", "")),
            title=str(data.get("title", "")),
            body=str(data.get("body", "")),
            visibility=str(data.get("visibility", "private")),
            kid_safe=bool(data.get("kid_safe", True)),
            locale=str(data.get("locale", "ng")),
            created_ts=float(data.get("created_ts", 0.0)),
            updated_ts=float(data.get("updated_ts", 0.0)),
            flags=list(data.get("flags", [])),
        )


class PerPersonStore:
    """Per-person item storage with visibility enforced on every read."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else default_family_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = root_lock(self.root)

    # ── paths (per-person only) ──────────────────────────────────────
    def person_dir(self, person_id: str) -> Path:
        return self.root / sanitize_person_id(person_id)

    def _items_path(self, person_id: str) -> Path:
        return self.person_dir(person_id) / "items.json"

    def _profile_path(self, person_id: str) -> Path:
        return self.person_dir(person_id) / "profile.json"

    # ── profiles ─────────────────────────────────────────────────────
    # Per-person settings (locale, timezone, provider override,
    # verbosity, ...). The same requester/visibility enforcement as
    # get_item/list_items: a profile is the member's own private
    # record — the member themself, or a ``read_private_other``
    # holder (the household owner), may read it; a revoked
    # requester reads nothing; a revoked member's profile is
    # owner-only. Writes: the member themself, or the household
    # owner acting on their behalf (the roster layer passes the
    # owner's own role). ``requester_role`` defaults to "owner"
    # for the roster's own internal writes (add_person), which run
    # as the household owner by construction.
    def put_profile(self, person_id: str, profile: dict[str, Any], *,
                    requester_id: str | None = None,
                    requester_role: str = "owner") -> dict[str, Any]:
        role = roles_mod.validate_role(requester_role)
        requester = requester_id or person_id
        if requester != person_id and not roles_mod.can(role, "read_private_other"):
            raise PermissionError(
                "only the member or the household owner may write a profile")
        # Schema: known keys only, typed. Unknown keys are refused
        # rather than stored — profile.json is read by the runtime
        # as settings, so a typo'd key must not silently do nothing.
        allowed: dict[str, Any] = {
            "display_name": str, "role": str, "locale": str,
            "timezone": str, "provider": str, "verbosity": str,
            "fallback_chain": list,
        }
        data: dict[str, Any] = {}
        for key, value in dict(profile).items():
            if key in ("person_id", "updated_ts", "created_ts"):
                continue
            if key not in allowed:
                raise ValueError(f"unknown profile setting {key!r}")
            if not isinstance(value, allowed[key]):
                raise ValueError(
                    f"profile setting {key!r} must be "
                    f"{allowed[key].__name__}, got "
                    f"{type(value).__name__}")
            data[key] = value
        if "verbosity" in data and data["verbosity"] not in (
                "", "terse", "normal", "verbose"):
            raise ValueError(
                f"unknown verbosity {data['verbosity']!r}")
        if data.get("timezone"):
            try:
                from zoneinfo import ZoneInfo
                ZoneInfo(str(data["timezone"]))
            except Exception:
                raise ValueError(
                    f"unknown timezone {data['timezone']!r}") from None
        if data.get("provider"):
            data["provider"] = str(data["provider"]).strip().lower()
        if data.get("fallback_chain") is not None:
            data["fallback_chain"] = [
                str(c).strip().lower() for c in data["fallback_chain"]
                if str(c).strip()]
        with self._lock:
            d = self.person_dir(person_id)
            d.mkdir(parents=True, exist_ok=True)
            # Merge: a partial write updates settings, never wipes
            # the ones it does not name.
            existing = self.get_profile(
                person_id, requester_id=requester,
                requester_role=requester_role) or {}
            merged = {**existing, **data}
            merged["person_id"] = sanitize_person_id(person_id)
            merged["updated_ts"] = time.time()
            atomic_write_text(
                self._profile_path(person_id),
                json.dumps(merged, indent=2, sort_keys=True))
            return merged

    def get_profile(self, person_id: str, *,
                    requester_id: str, requester_role: str,
                    requester_revoked: bool = False,
                    owner_revoked: bool = False) -> dict[str, Any] | None:
        """Read one member's per-person settings, visibility-enforced.

        Same boundary as ``get_item``: revoked requesters read
        nothing; a revoked member's profile is owner-only; anyone
        else must be the member or hold ``read_private_other``.
        """
        role = roles_mod.validate_role(requester_role)
        if requester_revoked:
            raise PermissionError("revoked members cannot read profiles")
        if owner_revoked and role != roles_mod.OWNER:
            raise PermissionError(
                "profiles of a revoked member are owner-only")
        if requester_id != person_id and not roles_mod.can(
                role, "read_private_other"):
            raise PermissionError("private profile: not the owner")
        p = self._profile_path(person_id)
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    # ── household safety config (owner-configured, per root) ────────
    # One config per household root: tenant isolation is structural
    # (a different root is a different household with its own file).
    # Absent file = the shipped default, which only ever applies to
    # child/teen roles the household owner explicitly assigned.
    # Authorization (roster owner only) lives in members.Household;
    # this layer persists + enforces.
    def _safety_path(self) -> Path:
        return self.root / "safety.json"

    def get_safety_config(self) -> dict[str, Any]:
        """This household's safety config, with provenance.

        A corrupt/invalid ``safety.json`` raises ValueError naming
        the file: silently falling back to the default could
        re-impose filtering the owner turned off, and silent
        behaviour is exactly what this config exists to remove.
        """
        p = self._safety_path()
        if not p.exists():
            return default_safety_config()
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(
                f"household safety config {p} is corrupt: {exc}"
            ) from None
        try:
            return normalize_safety_config(raw, source=SOURCE_OWNER)
        except ValueError as exc:
            raise ValueError(
                f"household safety config {p} is invalid: {exc}"
            ) from None

    def put_safety_config(self, config: dict[str, Any]) -> dict[str, Any]:
        """Persist the owner's safety config atomically; returns it."""
        cfg = normalize_safety_config(config, source=SOURCE_OWNER)
        if config.get("configured_by"):
            cfg["configured_by"] = str(config["configured_by"])
        cfg["updated_ts"] = time.time()
        with self._lock:
            atomic_write_text(
                self._safety_path(),
                json.dumps(cfg, indent=2, sort_keys=True))
        return dict(cfg)

    def _apply_safety_on_read(self, item: FamilyItem, role: str,
                              config: dict[str, Any],
                              ) -> FamilyItem | None:
        """The item as ``role`` may receive it under ``config``.

        ``refuse`` mode with flags -> None (withheld); ``mask`` mode
        -> a masked COPY (the stored item is never mutated by a
        read); ``off`` / adult / owner -> the item unchanged. This
        is the read-side twin of ``put_item`` enforcement, for both
        child and teen (previously only child reads were filtered,
        so a teen received shared flagged content unmasked even
        though teen writes were masked).
        """
        checked = filter_for_role(f"{item.title}\n{item.body}", role,
                                  item.locale, config)
        if not checked["allowed"]:
            return None
        if checked["mode"] == "mask" and checked["flags"]:
            # flags/kid_safe describe the copy as presented: carrying
            # the original flag list would hand the masked term back
            # to the very reader the owner asked to mask it from.
            # (The stored item keeps its original flags for the
            # owner's audit view.)
            return replace(
                item,
                title=str(filter_for_role(item.title, role, item.locale,
                                          config)["text"]),
                body=str(filter_for_role(item.body, role, item.locale,
                                         config)["text"]),
                flags=[], kid_safe=True)
        return item

    # ── items ────────────────────────────────────────────────────────
    def _load_items(self, person_id: str) -> list[FamilyItem]:
        p = self._items_path(person_id)
        if not p.exists():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = []
        for row in raw:
            # Defence in depth: a row stored under person A must SAY A.
            if str(row.get("owner_id")) != sanitize_person_id(person_id):
                raise ValueError(
                    f"item {row.get('id')!r} owner mismatch in {person_id!r} store")
            items.append(FamilyItem.from_dict(row))
        return items

    def _save_items(self, person_id: str, items: list[FamilyItem]) -> None:
        d = self.person_dir(person_id)
        d.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self._items_path(person_id),
            json.dumps([it.to_dict() for it in items], indent=2, sort_keys=True))

    def put_item(self, item: FamilyItem, *, requester_role: str) -> FamilyItem:
        """Store an item under this household's safety config.

        The writer must be the item's owner (or the household owner
        acting on their behalf is handled by the registry layer, which
        passes the owner's own role). Enforcement is the owner's
        config for the writer's role: ``off`` (or filtering disabled,
        or adult/owner) stores unchanged; ``mask`` stores masked
        here, at the single enforcement point, so no caller path can
        store unmasked teen/child content the owner asked to mask;
        ``refuse`` refuses flagged content with the mode + config
        source named. ``flags``/``kid_safe`` always describe the
        ORIGINAL text against the owner's effective term list.
        """
        if item.visibility not in ("shared", "private"):
            raise ValueError(f"bad visibility {item.visibility!r}")
        role = roles_mod.validate_role(requester_role)
        config = self.get_safety_config()
        text = f"{item.title}\n{item.body}"
        checked = filter_for_role(text, role, item.locale, config)
        if not checked["allowed"]:
            raise ValueError(
                f"content refused: household safety mode="
                f"{checked['mode']} for role {role} "
                f"(config: {checked['config_source']}); flagged: "
                + ", ".join(checked["flags"]))  # type: ignore[arg-type]
        flags = scan_text(text, item.locale, config)
        if checked["mode"] == "mask" and flags:
            item.title = str(filter_for_role(
                item.title, role, item.locale, config)["text"])
            item.body = str(filter_for_role(
                item.body, role, item.locale, config)["text"])
        item.flags = flags
        item.kid_safe = not flags
        now = time.time()
        if not item.created_ts:
            item.created_ts = now
        item.updated_ts = now
        # Load-modify-save under the per-root lock: two store instances
        # over one root must not interleave, or one save drops the
        # other's items.
        with self._lock:
            items = self._load_items(item.owner_id)
            for i, existing in enumerate(items):
                if existing.id == item.id:
                    items[i] = item
                    self._save_items(item.owner_id, items)
                    return item
            items.append(item)
            self._save_items(item.owner_id, items)
            return item

    def get_item(self, person_id: str, item_id: str, *,
                 requester_id: str, requester_role: str,
                 requester_revoked: bool = False,
                 owner_revoked: bool = False) -> FamilyItem:
        """Read one item with visibility enforced.

        * Revoked requesters read nothing.
        * A revoked owner's items are readable only by the household
          owner (audit) — never by peers.
        * Private items: owner, or ``read_private_other`` holders.
        * Shared items: any non-revoked household member.
        * The household safety config applies to the requester's
          role on read too: ``refuse`` withholds flagged content,
          ``mask`` returns a masked copy, ``off``/adult/owner
          unchanged.
        """
        role = roles_mod.validate_role(requester_role)
        if requester_revoked:
            raise PermissionError("revoked members cannot read family items")
        if owner_revoked and role != roles_mod.OWNER:
            raise PermissionError("items of a revoked member are owner-only")
        for it in self._load_items(person_id):
            if it.id == item_id:
                if not (it.visibility == "shared"
                        or requester_id == person_id
                        or roles_mod.can(role, "read_private_other")):
                    raise PermissionError("private item: not the owner")
                visible = self._apply_safety_on_read(
                    it, role, self.get_safety_config())
                if visible is None:
                    raise PermissionError(
                        "content withheld: household safety mode=refuse "
                        f"for role {role}")
                return visible
        raise KeyError(f"no item {item_id!r} for person {person_id!r}")

    def list_items(self, person_id: str, *,
                   requester_id: str, requester_role: str,
                   requester_revoked: bool = False,
                   owner_revoked: bool = False) -> list[FamilyItem]:
        """List what ``requester`` may see of ``person_id``'s items."""
        role = roles_mod.validate_role(requester_role)
        if requester_revoked:
            raise PermissionError("revoked members cannot read family items")
        if owner_revoked and role != roles_mod.OWNER:
            return []
        config = self.get_safety_config()
        out: list[FamilyItem] = []
        for it in self._load_items(person_id):
            if not (it.visibility == "shared"
                    or requester_id == person_id
                    or roles_mod.can(role, "read_private_other")):
                continue
            visible = self._apply_safety_on_read(it, role, config)
            if visible is not None:
                out.append(visible)
        return out

    def delete_item(self, person_id: str, item_id: str, *,
                    requester_id: str, requester_role: str) -> bool:
        """Delete your own item (owners may delete any household item)."""
        role = roles_mod.validate_role(requester_role)
        with self._lock:
            items = self._load_items(person_id)
            for i, it in enumerate(items):
                if it.id == item_id:
                    if requester_id != person_id and role != roles_mod.OWNER:
                        raise PermissionError("cannot delete another member's item")
                    del items[i]
                    self._save_items(person_id, items)
                    return True
            return False
