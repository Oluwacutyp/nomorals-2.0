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
    #: Slice 3 — the automatic federation.  One fed covers every
    #: group/channel Devon knows, with no manual setup: that is
    #: the user rule (2026-12-10) — a ban in one group where Devon
    #: is admin must reach ALL the user's other groups/channels
    #: where Devon is admin, and an unban spreads the same way.
    #: An auto fed's ``groups`` list stays empty: its effective
    #: groups are computed from the known groups (see
    #: :meth:`FederationStore.effective_groups`), minus
    #: ``excluded``.  ``enabled=False`` switches the whole auto
    #: fed off (``/fedauto off``); ``spread_any_admin`` is the
    #: literal reading of the rule — any group admin's ban
    #: spreads — off by default, so only the owner and fed
    #: admins spread until the owner says otherwise.
    auto: bool = False
    enabled: bool = True
    excluded: list[str] = field(default_factory=list)
    spread_any_admin: bool = False
    #: Fedban-global — a group owner's personal federation:
    #: the fed that carries ONE owner's bans across the groups
    #: they own.  Non-empty exactly for those feds, holding the
    #: owner's id; the fed's explicit ``groups`` list is the
    #: set of groups recorded as owned by them (kept in sync
    #: by :meth:`FederationStore.record_group_owner`), so the
    #: join gate — which only lets a fed ban reach a group
    #: subscribed to that fed — enforces the tier boundary in
    #: the record itself: a group owner's ban can never reach
    #: another owner's groups, because those groups never
    #: subscribe to this fed.  A manual fed an owner happens
    #: to own has an empty ``owner_scope`` and is untouched.
    owner_scope: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def is_admin(self, user_id: str) -> bool:
        return str(user_id) == str(self.owner) \
            or str(user_id) in [str(a) for a in self.admins]

    def subscribes(self, group_key: str) -> bool:
        if self.auto:
            # The auto fed subscribes every group/channel it
            # knows, unless the group opted out (/fedleave) or
            # the whole auto fed is switched off.  A group key
            # Devon has never seen still counts: she is in it
            # now, so a fed ban must reach it at the join gate.
            return bool(self.enabled) and str(group_key) not in [
                str(g) for g in self.excluded]
        return str(group_key) in [str(g) for g in self.groups]


def _dataclass_from(raw: dict[str, Any], cls: Any) -> Any:
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in (raw or {}).items() if k in known})


class FederationStore:
    """Durable federation records.  Construct with a ``path`` for
    the file-backed store the runtime uses, or with no path for
    an in-memory store (bare rigs, tests)."""

    #: The automatic federation's stable id — one record, never
    #: re-created, so the join gate and the ban records can name
    #: it without chasing a sequence number.
    AUTO_FED_ID = "fed-auto"
    AUTO_FED_NAME = "All my groups (automatic)"

    #: The fed event log's bound — slice 3: this was a hard
    #: ``_EVENT_CAP = 200`` cap, and the honest per-group status
    #: view (``fedban.latest_outcomes``) reads ONLY this log, so
    #: a busy fed silently forgot its older bans' enforcement
    #: state and reported them "unknown".  The user rule is no
    #: hard caps: the bound is now a constructor option,
    #: ``None`` (the default) keeps every event — unlimited —
    #: and a number bounds the log to that many newest events.
    #: ``0`` keeps none.
    def __init__(self, path: str | Path | None = None, *,
                 event_cap: int | None = None) -> None:
        self._feds: dict[str, Federation] = {}
        self._seq = 0
        self.event_cap = event_cap
        #: Fedban-global: which sender owns which group, as
        #: the platform reported it (``record_group_owner``).
        #: A group owner spreads a ban only across the groups
        #: THEY own — this record is what proves that without
        #: a live probe of every group on every command.  A
        #: group with no record here has an unknown owner
        #: until a live probe learns it; unknown is never
        #: guessed as owned.
        self._group_owners: dict[str, str] = {}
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
            owners = raw.get("group_owners") or {}
            self._group_owners = {
                str(k): str(v) for k, v in owners.items()
                if isinstance(k, str) and isinstance(v, str)
                and str(k) and str(v)}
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
            "group_owners": dict(self._group_owners),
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

    # ── the automatic federation (slice 3) ─────────────────────

    def auto_fed(self) -> Federation | None:
        """The automatic federation, or None when it was never
        created (a store built before slice 3, or a bare rig
        that never ensured it)."""
        fed = self._feds.get(self.AUTO_FED_ID)
        if fed is not None and not fed.auto:
            return None
        return fed

    def ensure_auto_fed(self) -> Federation:
        """Get-or-create the automatic federation: one fed that
        covers every group/channel Devon knows, owner "the
        owner" (no single sender id owns it — the runtime
        treats the operator as its admin), so a plain /ban
        spreads by default with no /newfed + /fedjoin setup.
        Idempotent; an existing auto fed is returned untouched
        (a disabled one stays disabled)."""
        fed = self.auto_fed()
        if fed is not None:
            return fed
        fed = Federation(
            id=self.AUTO_FED_ID, name=self.AUTO_FED_NAME,
            owner="", auto=True, enabled=True,
            created_at=time.time())
        self._feds[fed.id] = fed
        self.log_event(fed.id, "created", by="",
                       name=self.AUTO_FED_NAME)
        self._persist()
        return fed

    # ── group owners' personal federations (fedban-global) ───

    def owner_fed(self, owner_id: str) -> Federation | None:
        """The personal federation carrying ``owner_id``'s bans
        across the groups they own — or None when they have no
        groups recorded yet.  Found by ``owner_scope``, never
        by ``owner`` alone: a manual fed the same sender
        happens to own is a different fed."""
        owner = str(owner_id or "")
        if not owner:
            return None
        for fed in self._feds.values():
            if str(getattr(fed, "owner_scope", "") or "") == owner:
                return fed
        return None

    def ensure_owner_fed(self, owner_id: str) -> Federation:
        """Get-or-create the personal federation for
        ``owner_id``: its owner is the group owner, its groups
        are the groups recorded as theirs (kept in sync by
        :meth:`record_group_owner`).  Idempotent; an existing
        one is returned untouched."""
        owner = str(owner_id or "").strip()
        if not owner:
            raise ValueError("a personal federation needs an owner")
        fed = self.owner_fed(owner)
        if fed is not None:
            return fed
        fed = Federation(
            id=self._next_id(), name=f"Groups of {owner}",
            owner=owner, owner_scope=owner,
            created_at=time.time())
        self._feds[fed.id] = fed
        self.log_event(fed.id, "created", by=owner,
                       name=fed.name)
        self._persist()
        return fed

    def effective_groups(self, fed: Federation,
                         known_keys: Any = ()) -> list[str]:
        """The groups a fed actually covers: its explicit list,
        or — for the automatic federation — every known group/
        channel key minus the opted-out ones.  ``known_keys``
        is the group store's keys (groups Devon has seen, plus
        channels noted via note_channel_seen)."""
        if fed is None:
            return []
        if not fed.auto:
            return list(fed.groups)
        if not fed.enabled:
            return []
        excluded = {str(g) for g in (fed.excluded or [])}
        return sorted({str(k) for k in (known_keys or ())}
                      - excluded)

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

    # ── group ownership (fedban-global) ────────────────────────

    def record_group_owner(self, group_key: str, owner_id: str,
                           *, by: str = "") -> bool:
        """Record that ``owner_id`` owns ``group_key`` — a fact
        a live platform check just proved (or a scope probe
        just learned).  Save-on-mutation, like every other
        record here.  Returns True when the record changed; a
        re-record of the same owner is a no-op, and an empty
        owner never overwrites a known one.  A different owner
        replaces the old one — ownership does change hands —
        and the event log on the auto fed notes the change so
        /glog can show why a scope moved."""
        key = str(group_key or "").strip()
        owner = str(owner_id or "").strip()
        if not key or not owner:
            return False
        if self._group_owners.get(key) == owner:
            return False
        previous = self._group_owners.get(key)
        self._group_owners[key] = owner
        # The personal federations follow the record: the group
        # leaves its previous owner's fed (ownership changed
        # hands) and joins the new owner's — so the join gate,
        # which reads fed membership, enforces the tier
        # boundary without any other code having to remember
        # who owns what.
        if previous and previous != owner:
            old_fed = self.owner_fed(previous)
            if old_fed is not None and key in [
                    str(g) for g in old_fed.groups]:
                old_fed.groups = [
                    g for g in old_fed.groups if str(g) != key]
                self.log_event(old_fed.id, "unsubscribed",
                               by=str(by or owner), group=key)
        fed = self.ensure_owner_fed(owner)
        if key not in [str(g) for g in fed.groups]:
            fed.groups.append(key)
            self.log_event(fed.id, "subscribed", by=str(by or owner),
                           group=key)
        auto = self.auto_fed()
        if auto is not None:
            self.log_event(auto.id, "group_owner_recorded",
                           by=str(by or owner), group=key,
                           user_id=owner)
        self._persist()
        return True

    def group_owner(self, group_key: str) -> str | None:
        """The recorded owner of a group, or None when nobody
        has proved it yet — unknown, never guessed."""
        return self._group_owners.get(str(group_key or ""))

    def groups_owned_by(self, user_id: str,
                        known_keys: Any = ()) -> list[str]:
        """The known groups whose recorded owner is
        ``user_id``, oldest-key order (sorted).  Groups with
        no recorded owner are absent — the caller probes those
        live when it needs a complete scope."""
        owner = str(user_id or "")
        return sorted(
            str(k) for k in (known_keys or ())
            if self._group_owners.get(str(k)) == owner)

    # ── membership ─────────────────────────────────────────────────

    def subscribe(self, fed_id: str, group_key: str, *,
                  by: str = "") -> Federation:
        fed = self.require(fed_id)
        key = str(group_key)
        if fed.auto:
            # Joining the auto fed means re-including a group
            # that opted out — it was never in an explicit list.
            if key in [str(g) for g in fed.excluded]:
                fed.excluded = [g for g in fed.excluded
                                if str(g) != key]
                self.log_event(fed.id, "subscribed", by=str(by),
                               group=key)
                self._persist()
            return fed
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
        if fed.auto:
            # Leaving the auto fed is an opt-out: the group
            # stops receiving fed bans (and the join gate stops
            # counting them), while bans already on members
            # there stay until lifted — same as a manual fed.
            if key not in [str(g) for g in fed.excluded]:
                fed.excluded.append(key)
                self.log_event(fed.id, "unsubscribed", by=str(by),
                               group=key)
                self._persist()
            return fed
        before = len(fed.groups)
        fed.groups = [g for g in fed.groups if str(g) != key]
        if len(fed.groups) != before:
            self.log_event(fed.id, "unsubscribed", by=str(by),
                           group=key)
            self._persist()
        return fed

    def add_admin(self, fed_id: str, user_id: str, *,
                  by: str = "", force: bool = False) -> Federation:
        # ``force`` is the runtime's operator bypass for the
        # automatic federation (no sender id owns it): the
        # caller already proved the actor is the operator.
        fed = self.require(fed_id) if force \
            else self.require_owner(fed_id, by)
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
                     by: str = "", force: bool = False) -> Federation:
        fed = self.require(fed_id) if force \
            else self.require_owner(fed_id, by)
        uid = str(user_id)
        before = len(fed.admins)
        fed.admins = [a for a in fed.admins if str(a) != uid]
        if len(fed.admins) != before:
            self.log_event(fed.id, "admin_removed", by=str(by),
                           user_id=uid)
            self._persist()
        return fed

    def delete(self, fed_id: str, *, by: str = "") -> Federation:
        fed = self.require(fed_id)
        if fed.auto:
            raise ValueError(
                "the automatic federation can't be deleted — "
                "switch it off with /fedauto off instead")
        if str(getattr(fed, "owner_scope", "") or ""):
            raise ValueError(
                "a personal federation can't be deleted — its "
                "bans lift with /fedban unban, and its groups "
                "follow the ownership record")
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
        if self.event_cap is not None:
            cap = int(self.event_cap)
            fed.events = fed.events[-cap:] if cap > 0 else []
