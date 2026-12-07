"""Federations (Rose build 3, Phase 3) — one ban across many groups.

A federation is a named set of groups sharing one ban list: a fed
admin's ``/fban`` writes a global-scope ban tagged with the fed id,
and every group subscribed to that fed enforces it.  The bans
themselves live in the BanList (``welcome_moderation``) — this
module owns only the fed records: who runs the fed, which groups
subscribe, and the fed's own event slice (readable via ``/fedinfo``;
the group side of every fed action is also in the acting group's
held audit log, read via ``/glog`` — log channels are pull-only).

Scope is per-federation, never Devon-global: a fed ban applies
only to groups subscribed to that fed.  The owner's own global
bans (no fed id) still apply everywhere — that is the owner's
scope, not a fed's.

Persistence mirrors BanList's discipline: one JSON file beside
the group store (``federations.json``), saved on every mutation,
loaded at construction.  A corrupt file is quarantined aside and
construction raises — fed membership is enforcement state, never
silently reset.  Fed bans always carry the appeal path: a fed ban
is a BanList ban, so ``/appeal`` files and reviews it like any
other ban (an approved appeal lifts the record; the platform
unbans ride the fed-ban execution path).
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

__all__ = [
    "Federation",
    "FederationStore",
    "FederationStoreError",
]


class FederationStoreError(RuntimeError):
    """The federations file is unreadable — quarantined, never
    silently reset."""


@dataclass
class Federation:
    id: str = ""
    name: str = ""
    owner: str = ""
    admins: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    created_at: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def is_admin(self, user_id: str) -> bool:
        return str(user_id) == str(self.owner) \
            or str(user_id) in [str(a) for a in self.admins]

    def subscribes(self, group_key: str) -> bool:
        return str(group_key) in [str(g) for g in self.groups]


def _dataclass_from(raw: dict[str, Any], cls: Any) -> Any:
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in (raw or {}).items() if k in known})


class FederationStore:
    """Durable federation records.  Construct with a ``path`` for
    the file-backed store the runtime uses, or with no path for
    an in-memory store (bare rigs, tests)."""

    _EVENT_CAP = 200

    def __init__(self, path: str | Path | None = None) -> None:
        self._feds: dict[str, Federation] = {}
        self._seq = 0
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            self.load()

    # ── persistence ────────────────────────────────────────────────

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) \
                    or not isinstance(raw.get("feds"), dict):
                raise ValueError("federation store shape is wrong")
            self._feds = {
                k: _dataclass_from(v, Federation)
                for k, v in raw["feds"].items()}
            self._seq = int(raw.get("seq") or 0)
        except (OSError, ValueError) as exc:
            stamp = int(time.time())
            aside = self.path.with_suffix(f".corrupt-{stamp}")
            try:
                self.path.replace(aside)
            except OSError:
                aside = self.path
            raise FederationStoreError(
                f"federation store at {self.path} is unreadable "
                f"({exc}); quarantined to {aside}, NOT reset — "
                f"restore or adjudicate it by hand") from exc

    def save(self) -> None:
        if self.path is None:
            return
        # WinError 32 (owner report 2026-12-06): same shared-file
        # race as GroupStore.save — unique tmp + retry on a held
        # file, via the one atomic writer.
        from ..storage.atomic_write import atomic_write_json

        atomic_write_json(self.path, {
            "seq": self._seq,
            "feds": {k: v.to_dict() for k, v in self._feds.items()},
        })

    def _persist(self) -> None:
        self.save()

    def _next_id(self) -> str:
        self._seq += 1
        return f"fed-{self._seq:06d}"

    # ── records ────────────────────────────────────────────────────

    def create(self, name: str, *, owner: str) -> Federation:
        name = str(name or "").strip()
        if not name:
            raise ValueError("a federation needs a name")
        if len(name) > 80:
            raise ValueError("federation name is too long (80 max)")
        fed = Federation(
            id=self._next_id(), name=name, owner=str(owner or ""),
            created_at=time.time())
        self._feds[fed.id] = fed
        self.log_event(fed.id, "created", by=str(owner or ""),
                       name=name)
        self._persist()
        return fed

    def get(self, fed_id: str) -> Federation | None:
        return self._feds.get(str(fed_id or ""))

    def all(self) -> list[Federation]:
        return sorted(self._feds.values(),
                      key=lambda f: f.created_at)

    def feds_for_owner(self, user_id: str) -> list[Federation]:
        return [f for f in self.all()
                if str(f.owner) == str(user_id)]

    def feds_for_admin(self, user_id: str) -> list[Federation]:
        return [f for f in self.all() if f.is_admin(user_id)]

    def feds_for_group(self, group_key: str) -> list[Federation]:
        return [f for f in self.all()
                if f.subscribes(group_key)]

    def fed_ids_for_group(self, group_key: str) -> set[str]:
        return {f.id for f in self.feds_for_group(group_key)}

    def require(self, fed_id: str) -> Federation:
        fed = self.get(fed_id)
        if fed is None:
            raise ValueError(f"no federation {fed_id!r} — "
                             f"see /myfeds for the ones you run")
        return fed

    def require_owner(self, fed_id: str, user_id: str) -> Federation:
        fed = self.require(fed_id)
        if str(fed.owner) != str(user_id):
            raise ValueError("only the federation's owner can do "
                             "that")
        return fed

    # ── membership ─────────────────────────────────────────────────

    def subscribe(self, fed_id: str, group_key: str, *,
                  by: str = "") -> Federation:
        fed = self.require(fed_id)
        key = str(group_key)
        if key not in [str(g) for g in fed.groups]:
            fed.groups.append(key)
            self.log_event(fed.id, "subscribed", by=str(by),
                           group=key)
            self._persist()
        return fed

    def unsubscribe(self, fed_id: str, group_key: str, *,
                    by: str = "") -> Federation:
        fed = self.require(fed_id)
        key = str(group_key)
        before = len(fed.groups)
        fed.groups = [g for g in fed.groups if str(g) != key]
        if len(fed.groups) != before:
            self.log_event(fed.id, "unsubscribed", by=str(by),
                           group=key)
            self._persist()
        return fed

    def add_admin(self, fed_id: str, user_id: str, *,
                  by: str = "") -> Federation:
        fed = self.require_owner(fed_id, by)
        uid = str(user_id)
        if uid == str(fed.owner):
            raise ValueError("the owner already runs the fed")
        if uid not in [str(a) for a in fed.admins]:
            fed.admins.append(uid)
            self.log_event(fed.id, "admin_added", by=str(by),
                           user_id=uid)
            self._persist()
        return fed

    def remove_admin(self, fed_id: str, user_id: str, *,
                     by: str = "") -> Federation:
        fed = self.require_owner(fed_id, by)
        uid = str(user_id)
        before = len(fed.admins)
        fed.admins = [a for a in fed.admins if str(a) != uid]
        if len(fed.admins) != before:
            self.log_event(fed.id, "admin_removed", by=str(by),
                           user_id=uid)
            self._persist()
        return fed

    def delete(self, fed_id: str, *, by: str = "") -> Federation:
        fed = self.require_owner(fed_id, by)
        del self._feds[fed.id]
        self._persist()
        return fed

    # ── the fed's own event slice ──────────────────────────────────

    def log_event(self, fed_id: str, kind: str,
                  **details: Any) -> None:
        fed = self._feds.get(str(fed_id or ""))
        if fed is None:
            return
        fed.events.append({"ts": time.time(), "kind": kind,
                           **details})
        fed.events = fed.events[-self._EVENT_CAP:]
