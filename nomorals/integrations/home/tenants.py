"""Multi-home tenants — isolated homes, per-home principals (W35).

The public-first correction (Wave 32 era): Devon will run in homes
Stephanie is not in, for owners who are principals of *their* home —
not guests in hers.  Until now the hub had exactly one implicit
household: one registry, roles (owner/member/guest/tenant) with no
home boundary, so a tenant in flat A was, structurally, a tenant of
every device the hub knew.  Benchmarks: HA users/areas per instance,
Google Home household members per home, SmartThings locations,
multi-tenant SaaS isolation generally.

Model:

* A :class:`HomeTenancy` holds homes (id, name, owner, quotas), each
  with its own membership table.  A principal's role exists *inside*
  a home: owner of home A is a stranger to home B — no cross-home
  rights, no cross-home visibility, audit logs are per-home.
* Anyone may create a home and become its owner (stranger
  onboarding); inside it they are sovereign exactly like the
  single-home owner.  A platform operator may list homes but gains
  **no device rights** in a tenant's home from that alone.
* Devices belong to exactly one home (assignment is that home's
  owner's act; reassignment is audited in both homes).  Unassigned
  devices keep the legacy single-home behaviour.
* Invitations are expiring, single-use, role+room+scope carrying
  codes (prefixed, the Wave 32 token lesson).  Memberships can
  expire (a tenant's lease, a guest's weekend); expiry is swept and
  audited, never silently extended.
* Guests/tenants see and control only their allowed rooms/devices,
  standard actions only unless the home owner granted a scope;
  members run the home but cannot reconfigure tenancy; only the home
  owner invites/revokes/assigns.
* Quotas (devices/members) are named refusals, not silent caps.

The hub consults this layer only when a device is assigned to a
home, so existing single-home hubs are untouched; once assigned,
cross-home control is denied before safety/transport.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from ...core.errors import CapabilityDenied
from .safety import Principal, risk_tier

__all__ = ["HomeTenancy"]

ROLES = ("owner", "member", "guest", "tenant")


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "home"


@dataclass
class _Membership:
    name: str
    role: str
    rooms: frozenset[str] = frozenset()      # empty = all rooms
    devices: frozenset[str] = frozenset()    # empty = room rule decides
    scopes: frozenset[str] = frozenset()
    expires_at: float | None = None
    joined_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "role": self.role,
                "rooms": sorted(self.rooms),
                "devices": sorted(self.devices),
                "scopes": sorted(self.scopes),
                "expires_at": self.expires_at,
                "joined_at": self.joined_at}


@dataclass
class _Home:
    id: str
    name: str
    owner: str
    created_at: float
    max_devices: int = 200
    max_members: int = 50
    members: dict[str, _Membership] = field(default_factory=dict)
    audit: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self, *, device_count: int = 0) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "owner": self.owner,
                "created_at": self.created_at,
                "members": [m.to_dict() for m in
                            sorted(self.members.values(),
                                   key=lambda m: m.name)],
                "devices": device_count,
                "max_devices": self.max_devices,
                "max_members": self.max_members}


class HomeTenancy:
    def __init__(self, *, clock: Any = None,
                 platform_operator: str = "") -> None:
        self._clock = clock or time.time
        self.platform_operator = platform_operator
        self._homes: dict[str, _Home] = {}
        self._device_home: dict[str, str] = {}   # uid -> home id
        self._invites: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else now

    # ── homes ────────────────────────────────────────────────────────
    def create_home(self, name: str, *, owner: str,
                    max_devices: int = 200, max_members: int = 50,
                    now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        self._seq += 1
        home_id = f"{_slug(name)}-{self._seq}"
        home = _Home(id=home_id, name=name, owner=owner,
                     created_at=now, max_devices=max_devices,
                     max_members=max_members)
        home.members[owner] = _Membership(owner, "owner",
                                          joined_at=now)
        home.audit.append({"at": now, "action": "create_home",
                           "by": owner})
        self._homes[home_id] = home
        return home.to_dict()

    def home(self, home_id: str) -> _Home:
        home = self._homes.get(home_id)
        if home is None:
            raise KeyError(f"no home {home_id!r}; known: "
                           f"{sorted(self._homes)}")
        return home

    def homes_for(self, principal_name: str) -> list[dict[str, Any]]:
        """Homes this principal belongs to.  The platform operator
        sees the roster (ids/names/owners) but that listing carries
        no device rights — isolation is not an admin backdoor."""
        out = []
        for home in self._homes.values():
            member = home.members.get(principal_name)
            if member is not None:
                out.append({**home.to_dict(
                    device_count=self._device_count(home.id)),
                    "your_role": member.role})
            elif principal_name and \
                    principal_name == self.platform_operator:
                out.append({"id": home.id, "name": home.name,
                            "owner": home.owner,
                            "your_role": "platform_operator",
                            "members": [], "devices":
                                self._device_count(home.id)})
        return out

    def _device_count(self, home_id: str) -> int:
        return sum(1 for h in self._device_home.values()
                   if h == home_id)

    def _require_owner(self, home: _Home, principal_name: str,
                       what: str) -> None:
        if principal_name != home.owner:
            raise CapabilityDenied(
                f"{what} is the owner of home {home.id!r} only; "
                f"{principal_name!r} is not",
                details={"home": home.id, "what": what,
                         "principal": principal_name})

    # ── membership / invitations ─────────────────────────────────────
    def invite(self, home_id: str, *, by: str, role: str = "member",
               rooms: Any = (), devices: Any = (), scopes: Any = (),
               ttl_s: float = 7 * 86400.0,
               membership_days: float | None = None,
               now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        home = self.home(home_id)
        self._require_owner(home, by, "inviting members")
        if role not in ROLES or role == "owner":
            raise ValueError(f"cannot invite role {role!r}; "
                             "ownership is not an invitation")
        if len(home.members) >= home.max_members:
            raise CapabilityDenied(
                f"home {home_id!r} member quota reached "
                f"({home.max_members})",
                details={"home": home_id, "quota": "members"})
        code = "inv_" + secrets.token_urlsafe(12)
        self._invites[code] = {
            "home": home_id, "role": role,
            "rooms": frozenset(str(r).lower() for r in rooms),
            "devices": frozenset(str(d) for d in devices),
            "scopes": frozenset(str(s) for s in scopes),
            "expires": now + ttl_s,
            "membership_days": membership_days, "redeemed": False}
        home.audit.append({"at": now, "action": "invite",
                           "role": role, "by": by})
        return {"code": code, "home": home_id, "role": role,
                "expires": now + ttl_s}

    def accept_invite(self, code: str, *, name: str,
                      now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        invite = self._invites.get(code)
        if invite is None or invite["redeemed"] \
                or now > invite["expires"]:
            raise CapabilityDenied(
                "invite code invalid, redeemed, or expired",
                details={"code_hint": code[:8] + "…"})
        home = self.home(invite["home"])
        if name in home.members:
            raise CapabilityDenied(
                f"{name!r} is already a member of {home.id!r}",
                details={"home": home.id, "principal": name})
        invite["redeemed"] = True
        expires_at = None
        if invite["membership_days"]:
            expires_at = now + invite["membership_days"] * 86400.0
        member = _Membership(
            name, invite["role"], rooms=invite["rooms"],
            devices=invite["devices"], scopes=invite["scopes"],
            expires_at=expires_at, joined_at=now)
        home.members[name] = member
        home.audit.append({"at": now, "action": "join",
                           "principal": name, "role": member.role})
        return {"home": home.id, "membership": member.to_dict()}

    def add_member(self, home_id: str, *, by: str, name: str,
                   role: str = "member", rooms: Any = (),
                   devices: Any = (), scopes: Any = (),
                   expires_at: float | None = None,
                   now: float | None = None) -> dict[str, Any]:
        """Direct add by the home owner (the invite path is for
        strangers; this is for people already known)."""
        now = self._now(now)
        home = self.home(home_id)
        self._require_owner(home, by, "adding members")
        if role not in ROLES or role == "owner":
            raise ValueError(f"cannot add role {role!r}")
        if len(home.members) >= home.max_members \
                and name not in home.members:
            raise CapabilityDenied(
                f"home {home_id!r} member quota reached",
                details={"home": home_id, "quota": "members"})
        member = _Membership(
            name, role,
            rooms=frozenset(str(r).lower() for r in rooms),
            devices=frozenset(str(d) for d in devices),
            scopes=frozenset(str(s) for s in scopes),
            expires_at=expires_at, joined_at=now)
        home.members[name] = member
        home.audit.append({"at": now, "action": "add_member",
                           "principal": name, "role": role, "by": by})
        return member.to_dict()

    def revoke_member(self, home_id: str, *, by: str, name: str,
                      now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        home = self.home(home_id)
        self._require_owner(home, by, "revoking members")
        if name == home.owner:
            raise CapabilityDenied(
                "the home owner cannot be revoked from their home",
                details={"home": home_id})
        removed = home.members.pop(name, None) is not None
        home.audit.append({"at": now, "action": "revoke_member",
                           "principal": name, "by": by,
                           "removed": removed})
        return {"home": home_id, "principal": name,
                "removed": removed}

    def sweep_expired(self, *, now: float | None = None
                      ) -> list[dict[str, Any]]:
        """Expired memberships end, audited per home.  Owners never
        expire out of their own home."""
        now = self._now(now)
        out = []
        for home in self._homes.values():
            for name, member in list(home.members.items()):
                if member.role != "owner" \
                        and member.expires_at is not None \
                        and now > member.expires_at:
                    del home.members[name]
                    home.audit.append(
                        {"at": now, "action": "membership_expired",
                         "principal": name, "role": member.role})
                    out.append({"home": home.id, "principal": name,
                                "role": member.role})
        return out

    # ── device assignment ────────────────────────────────────────────
    def assign_device(self, uid: str, home_id: str, *, by: str,
                      now: float | None = None) -> dict[str, Any]:
        now = self._now(now)
        home = self.home(home_id)
        self._require_owner(home, by, "assigning devices")
        previous = self._device_home.get(uid)
        if previous and previous != home_id:
            # Taking a device from another home needs that home's
            # owner too — assignment is not a land grab.
            old = self.home(previous)
            self._require_owner(old, by,
                                "reassigning a device away from "
                                f"home {previous!r}")
        if previous != home_id \
                and self._device_count(home_id) >= home.max_devices:
            raise CapabilityDenied(
                f"home {home_id!r} device quota reached "
                f"({home.max_devices})",
                details={"home": home_id, "quota": "devices"})
        self._device_home[uid] = home_id
        home.audit.append({"at": now, "action": "assign_device",
                           "uid": uid, "from": previous, "by": by})
        if previous and previous != home_id:
            self.home(previous).audit.append(
                {"at": now, "action": "device_reassigned_away",
                 "uid": uid, "to": home_id, "by": by})
        return {"uid": uid, "home": home_id, "previous": previous}

    def unassign_device(self, uid: str, *, by: str,
                        now: float | None = None) -> dict[str, Any]:
        home_id = self._device_home.get(uid)
        if home_id is None:
            return {"uid": uid, "home": None, "removed": False}
        home = self.home(home_id)
        self._require_owner(home, by, "unassigning devices")
        del self._device_home[uid]
        home.audit.append({"at": self._now(now),
                           "action": "unassign_device", "uid": uid,
                           "by": by})
        return {"uid": uid, "home": home_id, "removed": True}

    def home_of_device(self, uid: str) -> str | None:
        return self._device_home.get(uid)

    def devices_of(self, home_id: str) -> list[str]:
        return sorted(uid for uid, h in self._device_home.items()
                      if h == home_id)

    # ── authorization / visibility ───────────────────────────────────
    def membership(self, home_id: str, principal_name: str,
                   *, now: float | None = None) -> _Membership | None:
        home = self._homes.get(home_id)
        if home is None:
            return None
        member = home.members.get(principal_name)
        if member is None:
            return None
        if member.expires_at is not None \
                and self._now(now) > member.expires_at \
                and member.role != "owner":
            return None
        return member

    def authorize(self, principal: Principal, *, uid: str,
                  device_type: str, room: str, action: str,
                  now: float | None = None) -> dict[str, Any]:
        """Decision as data for one control on an assigned device.
        Unassigned devices are the legacy single-home world: allowed
        here, the interlocks still decide.  Assigned devices demand
        membership of *that* home — role elsewhere counts for
        nothing, and neither does being platform operator."""
        home_id = self._device_home.get(uid)
        if home_id is None:
            return {"decision": "allow", "reason": "unassigned_device",
                    "home": None}
        if principal.role == "automation":
            return {"decision": "allow",
                    "reason": "home_automation", "home": home_id}
        member = self.membership(home_id, principal.name, now=now)
        if member is None:
            return {"decision": "deny",
                    "reason": f"{principal.name!r} is not a member "
                              f"of home {home_id!r}",
                    "home": home_id}
        if member.role == "owner":
            return {"decision": "allow", "reason": "home_owner",
                    "home": home_id, "role": "owner"}
        if member.devices and uid not in member.devices:
            return {"decision": "deny",
                    "reason": "device not in membership allowance",
                    "home": home_id, "role": member.role}
        if member.rooms and room.lower() not in member.rooms:
            return {"decision": "deny",
                    "reason": f"room {room!r} not in membership "
                              "allowance",
                    "home": home_id, "role": member.role}
        tier = risk_tier(device_type, action)
        if tier == "critical" and member.role in ("guest", "tenant") \
                and device_type not in member.scopes \
                and "critical" not in member.scopes:
            return {"decision": "deny",
                    "reason": f"{member.role} has no owner-granted "
                              f"scope for {device_type}",
                    "home": home_id, "role": member.role}
        return {"decision": "allow", "reason": "member",
                "home": home_id, "role": member.role,
                "scopes": sorted(member.scopes)}

    def visible_devices(self, principal_name: str, home_id: str,
                        records: list[dict[str, Any]], *,
                        now: float | None = None
                        ) -> list[dict[str, Any]]:
        """What this principal may see of one home: nothing at all
        for non-members (not even names), room/device-filtered for
        guests/tenants, everything for owner/members."""
        member = self.membership(home_id, principal_name, now=now)
        if member is None:
            return []
        mine = [r for r in records
                if self._device_home.get(r["uid"]) == home_id]
        if member.role in ("owner", "member"):
            return mine
        return [r for r in mine
                if (not member.devices or r["uid"] in member.devices)
                and (not member.rooms
                     or r.get("room", "").lower() in member.rooms)]

    def audit(self, home_id: str, *, by: str) -> list[dict[str, Any]]:
        """Per-home audit, owner/member eyes only — one tenant never
        reads another home's log."""
        home = self.home(home_id)
        member = self.membership(home_id, by)
        if member is None or member.role not in ("owner", "member"):
            raise CapabilityDenied(
                f"audit of home {home_id!r} is owner/member only",
                details={"home": home_id, "principal": by})
        return list(home.audit)

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        return {"homes": [
                    {**home.to_dict(
                        device_count=self._device_count(home.id)),
                     "devices_assigned": self.devices_of(home.id)}
                    for home in sorted(self._homes.values(),
                                       key=lambda h: h.id)],
                "assigned_devices": len(self._device_home),
                "pending_invites": sum(
                    1 for i in self._invites.values()
                    if not i["redeemed"]
                    and self._now(now) <= i["expires"])}
