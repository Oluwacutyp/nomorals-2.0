"""Wave 47 — multi-tenant device takeover.

Wave 45 fused games + headed browser under one owner permission
(``play_browse.DeepTakeover``); wave 46 wired that lane into boot
for the *owner tenant only* and named the gap: per-group-admin
device tenants were not bound. This department closes it.

Public-first law (Stephanie, 2026-12-23): groups/communities are
NOT hers only — she will not be in every group when people use
Devon. So every tenant (a group, a DM owner, a household) is its
own device sovereign:

* **Per-tenant host/device registry.** Each tenant owns its own
  enrolled devices, its own sovereignty gates (one per device),
  browser profiles, game skill, preferences, queue, claim cache
  and hash-chained audit. The same ``device_id`` in two tenants
  is two different devices; nothing is shared by accident.
* **Permission is per tenant, per device.** "Take control" is
  said by THAT tenant's owner, for THAT tenant's device. A grant
  in tenant A permits nothing in tenant B. Tenant admins (group
  admins) may ask Devon to drive and may stop her — stopping is
  protective — but they can never grant, enroll, revoke, remove,
  delegate or resume. Members/strangers get a named refusal with
  no device/profile/game detail leaked. Devon never self-grants,
  never self-enrolls, never creates a tenant for someone else.
* **System owner != tenant owner.** The system owner may suspend
  a tenant's device lane (abuse break-glass, audited) but cannot
  take control of, drive, observe or stop a stranger tenant's
  device, and suspension grants her no access. Owner stop/status
  keep working while suspended.
* **Shared hosts arbitrate, never collide.** Two tenants may sit
  on one physical host (family PC, shared RDP, group server)
  only when the sovereigns match or an existing host owner has
  invited the other tenant. One active controller lease per
  host fingerprint: a second tenant's take-control is refused
  by name (without leaking who holds it) until stop/revoke/
  lease expiry. Browser profiles stay tenant+owner separated
  even on the shared screen.
* **Profile-aware.** Environment profile is per tenant (device
  override allowed); sizing widths move, the capability set
  never does, and an owner-reserve lane always exists. Group
  tenant ids (``tg:-100…``) are folded to a collision-proof
  profile tenant id before they reach browser-profile keys.
* **Fair queues.** Each tenant queues on its own lane (owner
  lane first, FIFO inside a lane); the registry drains tenants
  round-robin so one busy group cannot starve another. Stop
  drains only that device's queued work.
* **Cross-surface claims.** A ``claim_key`` (bot + userbot +
  WhatsApp delivering the same sentence) executes once per
  tenant+device+actor; the duplicate returns the first result
  flagged, and reusing a key for a different sentence is a
  named conflict.
* **Restore never carries permission.** Snapshots keep tenants,
  admins, devices, skill, preferences and audit; grants, leases
  and claim caches do not survive — the owner says take control
  again. Tampered audit refuses the whole restore.

Fake legs only in this wave: enrollment accepts the wave-44/45
fake device/browser/page legs and refuses anything else by name
until real legs are bound by the integrator. No real device,
browser or game is touched; live proof is owed
(docs/WAVE47_DEVICE.md). Standalone:
``python -m nomorals.device_takeover.tenants``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from .browser_host import FakeBrowserHostDriver
from .devices import (CAPABILITIES, Device, DeviceKind, DeviceRegistry,
                      OSKind, sizing_for)
from .drivers import FakeDeviceDriver, make_fake_device
from .errors import SovereigntyError, TakeoverError
from .play_browse import (DeepTakeover, FakeDeepGameWorld, FakePageLeg,
                          GameSpec, SkillBook, parse_say)
from .sovereignty import AuditLedger, OwnerGate

__all__ = [
    "ROLE_OWNER", "ROLE_ADMIN", "ROLE_MEMBER", "ROLE_STRANGER",
    "ROLE_DEVON", "ROLE_SYSTEM_OWNER",
    "DeviceTenantError", "UnknownTenantError",
    "TenantIsolationError", "HostBusyError",
    "profile_tenant_id", "DeviceTenantRegistry", "run_self_proof",
]

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"
ROLE_STRANGER = "stranger"
ROLE_DEVON = "devon"
ROLE_SYSTEM_OWNER = "system_owner"

_DRIVE_ROLES = (ROLE_OWNER, ROLE_ADMIN)
_CLAIM_CACHE_MAX = 256


class DeviceTenantError(TakeoverError):
    code = "device_tenant_failed"

    def __init__(self, message: str, *, remedy: str = "",
                 candidates: Optional[list] = None) -> None:
        super().__init__(message, remedy=remedy)
        self.candidates = list(candidates or [])


class UnknownTenantError(DeviceTenantError):
    code = "unknown_tenant"


class TenantIsolationError(DeviceTenantError):
    code = "tenant_isolation"


class HostBusyError(DeviceTenantError):
    code = "host_busy"


def profile_tenant_id(tenant_id: str) -> str:
    """Collision-proof profile-safe tenant id.

    Group keys carry ``:``/``-`` shapes browser profiles refuse,
    and naive slugifying would collide ``tg:1`` with ``tg-1`` —
    so the slug always carries a hash of the raw tenant id."""
    raw = str(tenant_id or "").strip()
    if not raw:
        raise DeviceTenantError("tenant_id must not be empty")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-.")[:64]
    digest = hashlib.sha256(raw.encode()).hexdigest()[:10]
    return f"{slug or 'tenant'}-{digest}"


def _profile_safe_id(raw: str) -> str:
    """Owner ids arrive as platform ids (``tg:123`` shapes
    included); browser profiles refuse ``:``. Safe ids pass
    through unchanged, others get slug+hash."""
    if re.fullmatch(r"[A-Za-z0-9._\-]{1,128}", raw or ""):
        return raw
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw or "").strip("-.")
    digest = hashlib.sha256((raw or "").encode()).hexdigest()[:10]
    return f"{slug[:64] or 'owner'}-{digest}"


@dataclass
class _DeviceRecord:
    device: Device
    driver: Any
    gate: OwnerGate
    deep: DeepTakeover
    env_profile: str
    host_fingerprint: str = ""
    leg_mode: str = "fake"
    deep_owner_id: str = ""
    enrolled_by: str = ""
    enrolled_at: float = 0.0
    lock: threading.RLock = field(default_factory=threading.RLock)


@dataclass
class _Tenant:
    tenant_id: str
    owner_id: str
    admins: set[str] = field(default_factory=set)
    env_profile: str = "pc"
    display_name: str = ""
    suspended: bool = False
    suspend_reason: str = ""
    devices: dict[str, _DeviceRecord] = field(default_factory=dict)
    registry: DeviceRegistry = field(default_factory=DeviceRegistry)
    skills: SkillBook = field(default_factory=SkillBook)
    preferences: dict[str, dict[str, Any]] = field(
        default_factory=dict)
    audit: AuditLedger = field(default_factory=AuditLedger)
    audit_lock: threading.Lock = field(default_factory=threading.Lock)
    queue: deque = field(default_factory=deque)
    claims: dict[str, dict[str, Any]] = field(default_factory=dict)
    seq: int = 0

    @property
    def profile_id(self) -> str:
        return profile_tenant_id(self.tenant_id)


class DeviceTenantRegistry:
    """Every tenant's devices, sovereign and isolated.

    One registry object hosts many tenants (the integrator binds
    chat surfaces to it); isolation lives inside — per-tenant
    records, per-device gates, no shared mutable state between
    tenants except the host-lease table, which exists precisely
    to keep shared screens from colliding."""

    def __init__(self, *, system_owner_id: str = "",
                 clock: Callable[[], float] = time.time,
                 lease_ttl_s: float = 900.0) -> None:
        self.system_owner_id = system_owner_id
        self.clock = clock
        self.lease_ttl_s = max(1.0, float(lease_ttl_s))
        self._tenants: dict[str, _Tenant] = {}
        # fingerprint -> {"tenant_id","device_id","owner_id","expires"}
        self._leases: dict[str, dict[str, Any]] = {}
        # fingerprint -> tenant ids an existing host owner invited
        self._shares: dict[str, set[str]] = {}
        self._lock = threading.RLock()
        self._registry_audit = AuditLedger()

    # ---------------------------------------------------------- audit
    def _audit(self, tenant: _Tenant, event: str, *, actor: str = "",
               device_id: str = "",
               detail: Optional[dict] = None) -> None:
        with tenant.audit_lock:
            tenant.audit.append(event, device_id=device_id,
                                actor=actor, detail=detail or {},
                                now=self.clock())

    def _refuse(self, tenant: Optional[_Tenant], event: str, *,
                actor: str, message: str, remedy: str = "",
                device_id: str = "",
                exc: type = SovereigntyError) -> Any:
        if tenant is not None:
            self._audit(tenant, f"refused_{event}", actor=actor,
                        device_id=device_id,
                        detail={"reason": message})
        raise exc(message, remedy=remedy)

    # -------------------------------------------------------- tenants
    def create_tenant(self, tenant_id: str, *, owner_id: str,
                      actor: str, admins: Iterable[str] = (),
                      env_profile: str = "pc",
                      display_name: str = "") -> dict[str, Any]:
        """A tenant is created by its own owner (group owner /
        DM owner onboarding themselves). Devon and the system
        owner cannot mint a tenant in someone else's name."""
        tid = str(tenant_id or "").strip()
        if not tid or not owner_id:
            raise DeviceTenantError(
                "tenant needs tenant_id and owner_id")
        if owner_id == "devon" or "devon" in set(admins):
            raise SovereigntyError(
                "Devon is never a tenant owner or admin — "
                "principals are the group's own people")
        if actor != owner_id:
            raise SovereigntyError(
                f"only tenant owner {owner_id!r} can create tenant "
                f"{tid!r}; actor {actor!r} refused — Devon never "
                "creates a tenant for someone else",
                remedy="the group/DM owner onboards their tenant")
        with self._lock:
            existing = self._tenants.get(tid)
            if existing is not None:
                if existing.owner_id != owner_id:
                    raise TenantIsolationError(
                        f"tenant {tid!r} is already registered to "
                        "another owner",
                        remedy="that owner keeps their tenant; use "
                               "your own group/DM tenant id")
                return {**self._tenant_dict(existing),
                        "created": False, "idempotent": True}
            tenant = _Tenant(
                tenant_id=tid, owner_id=owner_id,
                admins={a for a in admins if a and a != owner_id},
                env_profile=(env_profile or "pc").lower(),
                display_name=display_name)
            self._tenants[tid] = tenant
        self._audit(tenant, "tenant_created", actor=actor,
                    detail={"env_profile": tenant.env_profile,
                            "admins": sorted(tenant.admins)})
        return {**self._tenant_dict(tenant), "created": True}

    def _tenant_dict(self, tenant: _Tenant) -> dict[str, Any]:
        return {"tenant_id": tenant.tenant_id,
                "profile_tenant_id": tenant.profile_id,
                "owner_id": tenant.owner_id,
                "admins": sorted(tenant.admins),
                "env_profile": tenant.env_profile,
                "display_name": tenant.display_name,
                "suspended": tenant.suspended,
                "devices": sorted(tenant.devices),
                "leg_mode": "fake"}

    def _get(self, tenant_id: str) -> _Tenant:
        tenant = self._tenants.get(str(tenant_id or "").strip())
        if tenant is None:
            raise UnknownTenantError(
                f"no device tenant {tenant_id!r}",
                remedy="the tenant owner onboards first "
                       "(create_tenant), then enrolls a device")
        return tenant

    def tenant_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._tenants)

    def role_of(self, tenant_id: str, actor: str) -> str:
        tenant = self._get(tenant_id)
        if actor == tenant.owner_id:
            return ROLE_OWNER
        if actor in tenant.admins:
            return ROLE_ADMIN
        if actor == "devon":
            return ROLE_DEVON
        if self.system_owner_id and actor == self.system_owner_id:
            return ROLE_SYSTEM_OWNER
        return ROLE_STRANGER

    def add_admin(self, tenant_id: str, *, actor: str,
                  admin_id: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "add_admin", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        f"delegates admins; actor {actor!r} refused")
        if admin_id == "devon":
            raise SovereigntyError(
                "Devon is never a tenant admin")
        if not admin_id or admin_id == tenant.owner_id:
            raise DeviceTenantError(
                "admin_id must be someone other than the owner")
        tenant.admins.add(admin_id)
        self._audit(tenant, "admin_added", actor=actor,
                    detail={"admin_id": admin_id})
        return self._tenant_dict(tenant)

    def remove_admin(self, tenant_id: str, *, actor: str,
                     admin_id: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "remove_admin", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        f"removes admins; actor {actor!r} refused")
        tenant.admins.discard(admin_id)
        self._audit(tenant, "admin_removed", actor=actor,
                    detail={"admin_id": admin_id})
        return self._tenant_dict(tenant)

    # ----------------------------------------------------- enrollment
    def _check_host_claim(self, tenant: _Tenant, *,
                          actor: str, fingerprint: str) -> None:
        """Same physical host, different sovereign: refused
        unless an existing host owner invited this tenant.
        The refusal never names the other tenant/owner."""
        if not fingerprint:
            return
        for other in self._tenants.values():
            if other.tenant_id == tenant.tenant_id:
                continue
            for rec in other.devices.values():
                if rec.host_fingerprint != fingerprint:
                    continue
                if other.owner_id == tenant.owner_id:
                    return  # same sovereign, lease arbitrates
                if tenant.tenant_id in self._shares.get(
                        fingerprint, set()):
                    return  # invited co-tenant
                self._refuse(
                    tenant, "enroll_shared_host", actor=actor,
                    message="that host is already enrolled by "
                            "another tenant's owner",
                    remedy="the host owner invites your tenant "
                           "(share_host), or enroll your own host",
                    exc=TenantIsolationError)

    def enroll_device(self, tenant_id: str, device: Device,
                      driver: Any, *, actor: str,
                      page_leg: Any = None,
                      browser_driver_factory: Optional[Callable] = None,
                      env_profile: str = "",
                      host_fingerprint: str = "",
                      register_games: bool = True) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "enroll", actor=actor, device_id=device.id,
                message=f"only tenant owner {tenant.owner_id!r} "
                        f"enrolls devices; actor {actor!r} refused "
                        "— Devon never self-enrolls a machine")
        if device.owner_id != tenant.owner_id:
            self._refuse(
                tenant, "enroll", actor=actor, device_id=device.id,
                message=f"device {device.id!r} belongs to "
                        f"{device.owner_id!r}, not tenant owner "
                        f"{tenant.owner_id!r}",
                remedy="enroll a device you own, in your tenant",
                exc=TenantIsolationError)
        if not isinstance(driver, FakeDeviceDriver) or (
                page_leg is not None
                and not isinstance(page_leg, FakePageLeg)):
            self._refuse(
                tenant, "enroll_real_leg", actor=actor,
                device_id=device.id,
                message="real device legs are not bound in this "
                        "wave; enrollment refused by name, never "
                        "silently faked",
                remedy="integrator binds real legs, or enroll "
                       "the fake leg for proof",
                exc=DeviceTenantError)
        with self._lock:
            if device.id in tenant.devices:
                raise DeviceTenantError(
                    f"device {device.id!r} already enrolled in "
                    f"tenant {tenant.tenant_id!r}",
                    remedy="remove it first, or pick another id",
                    candidates=sorted(tenant.devices))
            self._check_host_claim(
                tenant, actor=actor,
                fingerprint=host_fingerprint)
            profile = (env_profile or tenant.env_profile).lower()
            gate = OwnerGate(clock=self.clock)
            owner = _profile_safe_id(tenant.owner_id)
            deep = DeepTakeover(
                device, driver, gate, owner_id=owner,
                tenant_id=tenant.profile_id, env_profile=profile,
                browser_driver_factory=browser_driver_factory or (
                    lambda: FakeBrowserHostDriver(
                        known_vault_refs={
                            f"vault://{owner}/example"})),
                page_leg=page_leg or FakePageLeg(),
                clock=self.clock)
            # skill + preferences are the tenant's, shared across
            # its devices, invisible to every other tenant
            deep.skills = tenant.skills
            deep.preferences = tenant.preferences
            if register_games:
                deep.register_game(GameSpec(
                    title="collector", genre="collector",
                    surface="either",
                    url="https://games.example/collector",
                    world_factory=lambda: FakeDeepGameWorld(
                        "collector", title="Collector", seed=11)))
                deep.register_game(GameSpec(
                    title="platformer", genre="platformer",
                    surface="native", app="game",
                    world_factory=lambda: FakeDeepGameWorld(
                        "platformer", title="Platformer", seed=5)))
            tenant.registry.enroll(device, actor=actor)
            rec = _DeviceRecord(
                device=device, driver=driver, gate=gate, deep=deep,
                env_profile=profile, deep_owner_id=owner,
                host_fingerprint=host_fingerprint,
                enrolled_by=actor, enrolled_at=self.clock())
            tenant.devices[device.id] = rec
        self._audit(tenant, "device_enrolled", actor=actor,
                    device_id=device.id,
                    detail={"kind": device.kind.value,
                            "os": device.os.value,
                            "env_profile": profile,
                            "shared_host": bool(host_fingerprint),
                            "leg_mode": "fake"})
        return self._device_dict(tenant, rec)

    def enroll_fake_device(
            self, tenant_id: str, *, actor: str,
            kind: DeviceKind = DeviceKind.LAPTOP,
            device_id: str = "host-1", name: str = "",
            os_kind: Optional[OSKind] = None,
            env_profile: str = "", host_fingerprint: str = "",
            tags: Iterable[str] = ()) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        device, driver = make_fake_device(
            kind, device_id=device_id, owner_id=tenant.owner_id,
            os=os_kind)
        if name:
            device.name = name
        if tags:
            device.tags = tuple(tags)
        return self.enroll_device(
            tenant_id, device, driver, actor=actor,
            env_profile=env_profile,
            host_fingerprint=host_fingerprint)

    def remove_device(self, tenant_id: str, device_id: str, *,
                      actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        rec = self._device(tenant, device_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "remove_device", actor=actor,
                device_id=device_id,
                message=f"only tenant owner {tenant.owner_id!r} "
                        f"removes devices; actor {actor!r} refused")
        self._stop_record(tenant, rec, actor=actor,
                          reason="device removed by owner")
        with self._lock:
            tenant.devices.pop(device_id, None)
            try:
                tenant.registry.remove(device_id, actor=actor)
            except TakeoverError:
                pass
            tenant.queue = deque(
                q for q in tenant.queue
                if q["device_id"] != device_id)
        self._audit(tenant, "device_removed", actor=actor,
                    device_id=device_id)
        return {"ok": True, "tenant_id": tenant.tenant_id,
                "removed": device_id,
                "devices": sorted(tenant.devices)}

    # ------------------------------------------------- device picking
    def _device(self, tenant: _Tenant,
                device_id: str) -> _DeviceRecord:
        rec = tenant.devices.get(device_id)
        if rec is None:
            raise DeviceTenantError(
                f"no device {device_id!r} in tenant "
                f"{tenant.tenant_id!r}",
                remedy="name one of this tenant's devices",
                candidates=sorted(tenant.devices))
        return rec

    def _match_hint(self, tenant: _Tenant,
                    hint: str) -> list[_DeviceRecord]:
        h = (hint or "").strip().lower()
        if not h:
            return []
        exact = [r for r in tenant.devices.values()
                 if h in (r.device.id.lower(),
                          r.device.name.lower())]
        if exact:
            return exact
        return [r for r in tenant.devices.values()
                if h == r.device.kind.value]

    def _resolve(self, tenant: _Tenant, device_id: str = "",
                 hint: str = "") -> _DeviceRecord:
        """One device, named or the tenant's only one. Ambiguity
        asks with THIS tenant's candidates — never a guess, and
        never another tenant's devices as candidates."""
        if device_id:
            return self._device(tenant, device_id)
        if hint:
            hits = self._match_hint(tenant, hint)
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise DeviceTenantError(
                    f"{hint!r} matches several of your devices",
                    remedy="name the device id",
                    candidates=sorted(r.device.id for r in hits))
            raise DeviceTenantError(
                f"no device matching {hint!r} in your tenant",
                remedy="name one of your devices",
                candidates=sorted(tenant.devices))
        if len(tenant.devices) == 1:
            return next(iter(tenant.devices.values()))
        if not tenant.devices:
            raise DeviceTenantError(
                f"tenant {tenant.tenant_id!r} has no enrolled "
                "device yet",
                remedy="the tenant owner enrolls a device first")
        raise DeviceTenantError(
            "which device?",
            remedy="name one, or say 'take control of all my "
                   "devices'",
            candidates=sorted(tenant.devices))

    def _device_dict(self, tenant: _Tenant,
                     rec: _DeviceRecord) -> dict[str, Any]:
        sizing = sizing_for(rec.device.kind, rec.env_profile)
        lease = self._leases.get(rec.host_fingerprint) \
            if rec.host_fingerprint else None
        return {
            "device_id": rec.device.id, "name": rec.device.name,
            "kind": rec.device.kind.value,
            "os": rec.device.os.value,
            "owner_id": rec.device.owner_id,
            "online": rec.device.online,
            "env_profile": rec.env_profile,
            "leg_mode": rec.leg_mode,
            "shared_host": bool(rec.host_fingerprint),
            "host_lease": (
                "held_by_this_device" if lease and
                lease["tenant_id"] == tenant.tenant_id and
                lease["device_id"] == rec.device.id else
                "held_elsewhere" if lease else "free"),
            "permission": rec.gate.grant_for(rec.device.id)
            is not None,
            "stopped": rec.gate.is_stopped(rec.device.id),
            "browser_profiles": [p.key for p in
                                 rec.deep.browser.registry.list(
                                     tenant_id=tenant.profile_id)],
            "games": sorted(g.title for g in
                            rec.deep.games.values()),
            "checkpoint": bool(rec.deep._checkpoint),
            "sizing": sizing.to_dict(),
            "capabilities": sorted(CAPABILITIES),
            "capability_count": len(CAPABILITIES),
        }

    # ---------------------------------------------------- host leases
    def _acquire_lease(self, tenant: _Tenant, rec: _DeviceRecord,
                       *, actor: str) -> None:
        fp = rec.host_fingerprint
        if not fp:
            return
        now = self.clock()
        with self._lock:
            lease = self._leases.get(fp)
            if lease and lease["expires"] > now and not (
                    lease["tenant_id"] == tenant.tenant_id
                    and lease["device_id"] == rec.device.id):
                same_owner = lease["owner_id"] == tenant.owner_id
                holder = (f"tenant {lease['tenant_id']!r} device "
                          f"{lease['device_id']!r}" if same_owner
                          else "another tenant on this shared host")
                self._refuse(
                    tenant, "host_lease", actor=actor,
                    device_id=rec.device.id,
                    message=f"this host is already being driven "
                            f"by {holder}; one controller at a "
                            "time on a shared screen",
                    remedy="they say stop, or the lease expires",
                    exc=HostBusyError)
            expired = bool(lease and lease["expires"] <= now
                           and lease["tenant_id"]
                           != tenant.tenant_id)
            self._leases[fp] = {
                "tenant_id": tenant.tenant_id,
                "device_id": rec.device.id,
                "owner_id": tenant.owner_id,
                "expires": now + self.lease_ttl_s}
        if expired:
            self._audit(tenant, "host_lease_expired_takeover",
                        actor=actor, device_id=rec.device.id)

    def _renew_lease(self, tenant: _Tenant,
                     rec: _DeviceRecord) -> None:
        fp = rec.host_fingerprint
        if not fp:
            return
        with self._lock:
            lease = self._leases.get(fp)
            if lease and lease["tenant_id"] == tenant.tenant_id \
                    and lease["device_id"] == rec.device.id:
                lease["expires"] = self.clock() + self.lease_ttl_s

    def _release_lease(self, tenant: _Tenant,
                       rec: _DeviceRecord) -> None:
        fp = rec.host_fingerprint
        if not fp:
            return
        with self._lock:
            lease = self._leases.get(fp)
            if lease and lease["tenant_id"] == tenant.tenant_id \
                    and lease["device_id"] == rec.device.id:
                del self._leases[fp]

    def share_host(self, tenant_id: str, *, actor: str,
                   host_fingerprint: str,
                   to_tenant_id: str) -> dict[str, Any]:
        """An existing host owner invites another tenant onto
        the same physical host (separate profiles, lease
        arbitration). Only a tenant that already has a device
        on that host, said by its owner, can invite."""
        tenant = self._get(tenant_id)
        target = self._get(to_tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "share_host", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        "shares their host")
        if not any(r.host_fingerprint == host_fingerprint
                   for r in tenant.devices.values()):
            raise DeviceTenantError(
                "your tenant has no device on that host to share",
                remedy="enroll your device on the host first")
        with self._lock:
            self._shares.setdefault(host_fingerprint,
                                    set()).add(to_tenant_id)
        self._audit(tenant, "host_shared", actor=actor,
                    detail={"to_tenant_id": to_tenant_id})
        self._audit(target, "host_share_received", actor=actor,
                    detail={"from_tenant_id": tenant_id})
        return {"ok": True, "shared_with": to_tenant_id,
                "note": "separate profiles; one controller lease"}

    def revoke_share(self, tenant_id: str, *, actor: str,
                     host_fingerprint: str,
                     to_tenant_id: str) -> dict[str, Any]:
        """Host owner withdraws the invitation: the co-tenant's
        device on that host is stopped and removed. Their other
        devices/tenants are untouched."""
        tenant = self._get(tenant_id)
        target = self._get(to_tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "revoke_share", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        "revokes a host share")
        with self._lock:
            self._shares.get(host_fingerprint, set()).discard(
                to_tenant_id)
        removed = []
        for rec in list(target.devices.values()):
            if rec.host_fingerprint == host_fingerprint:
                self._stop_record(target, rec, actor=target.owner_id,
                                  reason="host share revoked",
                                  audit_actor=actor)
                with self._lock:
                    target.devices.pop(rec.device.id, None)
                removed.append(rec.device.id)
        self._audit(tenant, "host_share_revoked", actor=actor,
                    detail={"to_tenant_id": to_tenant_id,
                            "removed_devices": removed})
        self._audit(target, "host_share_revoked", actor=actor,
                    detail={"removed_devices": removed})
        return {"ok": True, "removed_devices": removed}

    # ----------------------------------------------------- permission
    def _assert_drive_role(self, tenant: _Tenant, *, actor: str,
                           event: str) -> str:
        role = self.role_of(tenant.tenant_id, actor)
        if role not in _DRIVE_ROLES:
            extra = ("the system owner does not drive tenant "
                     "devices" if role == ROLE_SYSTEM_OWNER else
                     "Devon never self-grants" if role == ROLE_DEVON
                     else "tenant owner/admins only")
            self._refuse(
                tenant, event, actor=actor,
                message=f"actor {actor!r} ({role}) may not drive "
                        f"tenant {tenant.tenant_id!r}'s devices — "
                        f"{extra}",
                remedy=f"tenant owner {tenant.owner_id!r} or an "
                       "admin asks")
        return role

    def _assert_not_suspended(self, tenant: _Tenant, *,
                              actor: str, event: str) -> None:
        if tenant.suspended:
            self._refuse(
                tenant, event, actor=actor,
                message=f"tenant {tenant.tenant_id!r}'s device "
                        "lane is suspended by the system owner"
                        + (f": {tenant.suspend_reason}"
                           if tenant.suspend_reason else ""),
                remedy="system owner lifts the suspension; "
                       "owner stop/status still work",
                exc=DeviceTenantError)

    def take_control(self, tenant_id: str, *, actor: str,
                     device_id: str = "",
                     hint: str = "") -> dict[str, Any]:
        """THE one permission, per tenant per device. Owner only."""
        tenant = self._get(tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "take_control", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        f"can say take control in tenant "
                        f"{tenant.tenant_id!r}; actor {actor!r} "
                        "refused — Devon never self-grants, "
                        "admins cannot grant either",
                remedy="the tenant owner says take control")
        self._assert_not_suspended(tenant, actor=actor,
                                   event="take_control")
        rec = self._resolve(tenant, device_id, hint)
        if not rec.device.online:
            self._refuse(
                tenant, "take_control_offline", actor=actor,
                device_id=rec.device.id,
                message=f"device {rec.device.id!r} is offline",
                remedy="bring it online; Devon re-detects on "
                       "heartbeat",
                exc=DeviceTenantError)
        with rec.lock:
            self._acquire_lease(tenant, rec, actor=actor)
            try:
                out = rec.deep.take_control(
                    actor=rec.deep_owner_id)
            except Exception:
                self._release_lease(tenant, rec)
                raise
        self._audit(tenant, "take_control", actor=actor,
                    device_id=rec.device.id,
                    detail={"env_profile": rec.env_profile,
                            "leg_mode": rec.leg_mode})
        return {**out, "tenant_id": tenant.tenant_id,
                "profile_tenant_id": tenant.profile_id,
                "role": ROLE_OWNER, "leg_mode": rec.leg_mode}

    def take_control_all(self, tenant_id: str, *,
                         actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "take_control", actor=actor,
                message=f"only tenant owner {tenant.owner_id!r} "
                        "can say take control")
        results = {}
        for device_id in sorted(tenant.devices):
            try:
                results[device_id] = self.take_control(
                    tenant_id, actor=actor, device_id=device_id)
            except TakeoverError as exc:
                results[device_id] = {"ok": False,
                                      **exc.to_dict()}
        return {"ok": all(r.get("ok") for r in results.values())
                and bool(results),
                "tenant_id": tenant.tenant_id, "devices": results,
                "leg_mode": "fake"}

    def _stop_record(self, tenant: _Tenant, rec: _DeviceRecord, *,
                     actor: str, reason: str,
                     audit_actor: str = "") -> dict[str, Any]:
        """Stop bypasses the device lock on purpose: the gate
        latch is synchronous, so stop preempts an in-flight
        episode instead of queueing behind it."""
        out = rec.gate.stop_device(rec.device.id, actor=actor,
                                   reason=reason)
        self._release_lease(tenant, rec)
        with self._lock:
            before = len(tenant.queue)
            tenant.queue = deque(
                q for q in tenant.queue
                if q["device_id"] != rec.device.id)
            drained = before - len(tenant.queue)
        self._audit(tenant, "stop", actor=audit_actor or actor,
                    device_id=rec.device.id,
                    detail={"reason": reason,
                            "drained_queued": drained})
        return {"ok": True, **out, "tenant_id": tenant.tenant_id,
                "drained_tenant_queue": drained,
                "checkpoint_saved": bool(rec.deep._checkpoint),
                "note": "only the tenant owner resumes, by "
                        "saying take control"}

    def stop(self, tenant_id: str, *, actor: str,
             device_id: str = "", hint: str = "",
             reason: str = "owner stop") -> dict[str, Any]:
        """Owner or admin stop (protective). No device named =
        every device in THIS tenant; other tenants untouched."""
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor, event="stop")
        if device_id or hint:
            rec = self._resolve(tenant, device_id, hint)
            return self._stop_record(tenant, rec, actor=actor,
                                     reason=reason)
        results = {did: self._stop_record(
            tenant, rec, actor=actor, reason=reason)
            for did, rec in sorted(tenant.devices.items())}
        return {"ok": True, "tenant_id": tenant.tenant_id,
                "stopped_devices": sorted(results),
                "devices": results}

    def revoke(self, tenant_id: str, device_id: str, *,
               actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        rec = self._device(tenant, device_id)
        if actor != tenant.owner_id:
            self._refuse(
                tenant, "revoke", actor=actor, device_id=device_id,
                message=f"only tenant owner {tenant.owner_id!r} "
                        "revokes permission")
        revoked = rec.gate.revoke(device_id, actor=actor)
        self._release_lease(tenant, rec)
        self._audit(tenant, "revoked", actor=actor,
                    device_id=device_id,
                    detail={"revoked": revoked})
        return {"ok": True, "tenant_id": tenant.tenant_id,
                "device_id": device_id, "revoked": revoked,
                "permission": False}

    def heartbeat(self, tenant_id: str, device_id: str, *,
                  actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor,
                                event="heartbeat")
        rec = self._device(tenant, device_id)
        rec.device.online = True
        rec.device.last_seen = self.clock()
        return self._device_dict(tenant, rec)

    def mark_offline(self, tenant_id: str, device_id: str, *,
                     actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor,
                                event="mark_offline")
        rec = self._device(tenant, device_id)
        rec.device.online = False
        return self._device_dict(tenant, rec)

    # ------------------------------------------------------ suspension
    def suspend_tenant(self, tenant_id: str, *, actor: str,
                       reason: str = "") -> dict[str, Any]:
        """System-owner break-glass: stops the lane, grants no
        access. Owner stop/status keep working."""
        tenant = self._get(tenant_id)
        if not self.system_owner_id or actor != self.system_owner_id:
            self._refuse(
                tenant, "suspend", actor=actor,
                message="only the system owner suspends a "
                        "tenant device lane")
        tenant.suspended = True
        tenant.suspend_reason = reason
        for rec in list(tenant.devices.values()):
            self._stop_record(tenant, rec, actor=tenant.owner_id,
                              reason="tenant lane suspended",
                              audit_actor=actor)
        self._registry_audit.append(
            "tenant_suspended", actor=actor,
            detail={"tenant_id": tenant_id, "reason": reason},
            now=self.clock())
        self._audit(tenant, "suspended", actor=actor,
                    detail={"reason": reason})
        return {"ok": True, "tenant_id": tenant_id,
                "suspended": True,
                "note": "suspension grants the system owner no "
                        "device access"}

    def unsuspend_tenant(self, tenant_id: str, *,
                         actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        if not self.system_owner_id or actor != self.system_owner_id:
            self._refuse(
                tenant, "unsuspend", actor=actor,
                message="only the system owner lifts a suspension")
        tenant.suspended = False
        tenant.suspend_reason = ""
        self._audit(tenant, "unsuspended", actor=actor)
        return {"ok": True, "tenant_id": tenant_id,
                "suspended": False,
                "note": "owner says take control to resume; "
                        "permission never auto-carries"}

    def shutdown(self, *, actor: str = "system") -> dict[str, Any]:
        """Runtime shutdown: stop every tenant lane. Protective
        only — grants nobody drive/observe access."""
        stopped = {}
        for tenant in list(self._tenants.values()):
            for rec in list(tenant.devices.values()):
                self._stop_record(tenant, rec,
                                  actor=tenant.owner_id,
                                  reason="runtime shutdown",
                                  audit_actor=actor)
                stopped.setdefault(tenant.tenant_id, []).append(
                    rec.device.id)
        self._registry_audit.append("shutdown", actor=actor,
                                    now=self.clock())
        return {"ok": True, "stopped": stopped}

    # --------------------------------------------------------- saying
    _ALL_RE = re.compile(
        r"take\s?control of all|take over all", re.I)
    _STOP_RE = re.compile(
        r"^\s*/?(stop|halt|hands off)"
        r"(?:\s+(?:the|my)\s+([\w.\-]+))?\s*[.!]?\s*$", re.I)
    _TAKE_RE = re.compile(
        r"take\s?control(?:\s+of\s+(?:the|my)\s+([\w.\-]+))?",
        re.I)
    _ON_DEVICE_RE = re.compile(
        r"\bon\s+(?:my|the)\s+([\w.\-]+)\b", re.I)

    def _route(self, tenant: _Tenant,
               text: str) -> tuple[str, str, str]:
        """(action, device_hint, cleaned_text). Tenant layer
        peels device naming; the sentence itself is wave 45's."""
        raw = (text or "").strip()
        if self._ALL_RE.search(raw):
            return "take_all", "", raw
        m = self._STOP_RE.match(raw)
        if m:
            return "stop", (m.group(2) or ""), raw
        intent = parse_say(raw)
        if intent.kind == "take_control":
            m = self._TAKE_RE.search(raw)
            return "take", (m.group(1) if m and m.group(1)
                            else ""), raw
        if intent.kind in ("play", "browse", "compare", "resume",
                           "status"):
            m = self._ON_DEVICE_RE.search(raw)
            if m and self._match_hint(tenant, m.group(1)):
                cleaned = (raw[:m.start()] + raw[m.end():])
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                if intent.kind in ("play", "resume"):
                    cleaned += " on this device"
                return "say", m.group(1), cleaned
        return "say", "", raw

    def say(self, tenant_id: str, text: str, *, actor: str,
            device_id: str = "", claim_key: str = "",
            on_step: Optional[Callable] = None,
            on_clause: Optional[Callable] = None) -> dict[str, Any]:
        """The chat surface, per tenant. Sentences in, results
        out; refusals are named dicts, never exceptions, and
        never leak another tenant's devices/profiles/games."""
        try:
            tenant = self._get(tenant_id)
        except TakeoverError as exc:
            return {"ok": False, "refused": True, **exc.to_dict()}
        role = self.role_of(tenant_id, actor)
        if claim_key:
            cached = self._claim_lookup(tenant, claim_key,
                                        actor=actor, text=text,
                                        device_id=device_id)
            if cached is not None:
                return cached
        try:
            out = self._say_inner(
                tenant, text, actor=actor, role=role,
                device_id=device_id, on_step=on_step,
                on_clause=on_clause)
        except DeviceTenantError as exc:
            out = {"ok": False, "needs_clarification": bool(
                       exc.candidates),
                   "refused": not exc.candidates,
                   "question": exc.message, "remedy": exc.remedy,
                   "candidates": exc.candidates,
                   "error": exc.code}
        except TakeoverError as exc:
            out = {"ok": False, "refused": True, **exc.to_dict(),
                   "question": exc.message}
        out = {"tenant_id": tenant.tenant_id, "role": role,
               "leg_mode": "fake", **out}
        if claim_key:
            self._claim_store(tenant, claim_key, actor=actor,
                              text=text, device_id=device_id,
                              result=out)
        return out

    def _claim_lookup(self, tenant: _Tenant, claim_key: str, *,
                      actor: str, text: str,
                      device_id: str) -> Optional[dict[str, Any]]:
        entry = tenant.claims.get(claim_key)
        if entry is None:
            return None
        fingerprint = hashlib.sha256(
            f"{actor}\0{device_id}\0{text}".encode()).hexdigest()
        if entry["fingerprint"] != fingerprint:
            self._audit(tenant, "refused_claim_conflict",
                        actor=actor,
                        detail={"claim_key": claim_key})
            return {"ok": False, "refused": True,
                    "tenant_id": tenant.tenant_id,
                    "error": "claim_conflict",
                    "question": "that claim key was already used "
                                "for a different sentence in this "
                                "tenant",
                    "remedy": "mint a fresh claim key per "
                              "sentence"}
        self._audit(tenant, "claim_duplicate", actor=actor,
                    detail={"claim_key": claim_key})
        return {**copy.deepcopy(entry["result"]),
                "duplicate_claim": True, "executed": False}

    def _claim_store(self, tenant: _Tenant, claim_key: str, *,
                     actor: str, text: str, device_id: str,
                     result: dict[str, Any]) -> None:
        fingerprint = hashlib.sha256(
            f"{actor}\0{device_id}\0{text}".encode()).hexdigest()
        tenant.claims[claim_key] = {
            "fingerprint": fingerprint,
            "result": copy.deepcopy(result)}
        while len(tenant.claims) > _CLAIM_CACHE_MAX:
            tenant.claims.pop(next(iter(tenant.claims)))

    def _say_inner(self, tenant: _Tenant, text: str, *,
                   actor: str, role: str, device_id: str,
                   on_step: Optional[Callable],
                   on_clause: Optional[Callable]) -> dict[str, Any]:
        action, hint, cleaned = self._route(tenant, text)
        intent = parse_say(cleaned)
        if intent.kind == "help" and action == "say":
            return {"ok": True,
                    "memorable": ["take control",
                                  "play <game> …",
                                  "browse <site> …", "stop"],
                    "say_things_like": [
                        "take control",
                        "play collector in the browser until "
                        "score 50",
                        "browse example.com then click sign in",
                        "what's here?", "stop"]}
        if action == "take_all":
            return self.take_control_all(tenant.tenant_id,
                                         actor=actor)
        if action == "take":
            return self.take_control(tenant.tenant_id, actor=actor,
                                     device_id=device_id,
                                     hint=hint)
        if action == "stop":
            return self.stop(tenant.tenant_id, actor=actor,
                             device_id=device_id, hint=hint)
        # everything else: owner/admin only, no detail leak
        self._assert_drive_role(tenant, actor=actor, event="say")
        if intent.kind == "status":
            return {"ok": True,
                    **self.status(tenant.tenant_id, actor=actor)}
        self._assert_not_suspended(tenant, actor=actor,
                                   event="say")
        rec = self._resolve(tenant, device_id, hint)
        if not rec.device.online:
            return {"ok": False, "refused": True,
                    "error": "device_offline",
                    "device_id": rec.device.id,
                    "question": f"device {rec.device.id!r} is "
                                "offline",
                    "remedy": "bring it online, then ask again"}
        if rec.gate.grant_for(rec.device.id) is None:
            return {"ok": False, "needs_permission": True,
                    "device_id": rec.device.id,
                    "question": f"tenant owner "
                                f"{tenant.owner_id!r} says 'take "
                                "control' once and Devon sets "
                                "everything up — permission is "
                                "per tenant, per device"}
        # Devon drives under the owner's grant; the requesting
        # principal is audited here, never impersonated there.
        drive_actor = (rec.deep_owner_id
                       if role == ROLE_OWNER else "devon")
        with rec.lock:
            self._renew_lease(tenant, rec)
            out = rec.deep.say(cleaned, actor=drive_actor,
                               on_step=on_step,
                               on_clause=on_clause)
        self._audit(tenant, "say", actor=actor,
                    device_id=rec.device.id,
                    detail={"kind": intent.kind,
                            "role": role,
                            "ok": bool(out.get("ok"))})
        return {"device_id": rec.device.id,
                "requested_by": actor, **out}

    # ---------------------------------------------------------- queue
    def enqueue(self, tenant_id: str, text: str, *, actor: str,
                device_id: str = "",
                owner_lane: bool = False) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor,
                                event="enqueue")
        _action, hint, _cleaned = self._route(tenant, text)
        rec = self._resolve(tenant, device_id, hint)
        tenant.seq += 1
        lane = owner_lane or actor == tenant.owner_id
        tenant.queue.append({
            "seq": tenant.seq, "text": text, "actor": actor,
            "device_id": rec.device.id, "owner_lane": lane})
        return {"ok": True, "tenant_id": tenant.tenant_id,
                "queued": len(tenant.queue),
                "device_id": rec.device.id, "owner_lane": lane}

    def _next_queued(self, tenant: _Tenant) -> Optional[dict]:
        if not tenant.queue:
            return None
        for item in tenant.queue:      # owner lane first, FIFO
            if item["owner_lane"]:
                tenant.queue.remove(item)
                return item
        return tenant.queue.popleft()

    def run_queue(self, tenant_id: str, *,
                  max_items: int = 0) -> list[dict[str, Any]]:
        tenant = self._get(tenant_id)
        out = []
        while tenant.queue and (not max_items
                                or len(out) < max_items):
            item = self._next_queued(tenant)
            out.append(self.say(tenant_id, item["text"],
                                actor=item["actor"],
                                device_id=item["device_id"]))
        return out

    def run_fair(self, *, max_items: int = 0) -> list[dict[str, Any]]:
        """Round-robin across tenants: one queued sentence per
        tenant per round, so a busy group cannot starve others.
        Owner lane still wins inside each tenant."""
        out: list[dict[str, Any]] = []
        while True:
            progressed = False
            for tid in self.tenant_ids():
                if max_items and len(out) >= max_items:
                    return out
                tenant = self._tenants[tid]
                item = self._next_queued(tenant)
                if item is None:
                    continue
                progressed = True
                out.append(self.say(tid, item["text"],
                                    actor=item["actor"],
                                    device_id=item["device_id"]))
            if not progressed:
                return out

    # ------------------------------------------------- status / doctor
    def status(self, tenant_id: str, *,
               actor: str) -> dict[str, Any]:
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor,
                                event="status")
        return {
            **self._tenant_dict(tenant),
            "role": self.role_of(tenant_id, actor),
            "devices_detail": [
                self._device_dict(tenant, rec)
                for _did, rec in sorted(tenant.devices.items())],
            "queued": len(tenant.queue),
            "skills": tenant.skills.summary(),
            "audit_entries": len(tenant.audit),
            "audit_verified": tenant.audit.verify(),
        }

    def doctor(self, tenant_id: str = "", *,
               actor: str = "") -> dict[str, Any]:
        owed = ["real device/browser/page legs unbound "
                "(fake legs only this wave)",
                "live proof per tenant surface: group owner "
                "take control on a real host, admin drive/stop, "
                "shared-host lease with Stephanie watching",
                "integrator: chat/tool surface binding per "
                "group tenant, census/README"]
        if tenant_id:
            st = self.status(tenant_id, actor=actor)
            return {"ok": st["audit_verified"]
                    and not st["suspended"],
                    "status": st, "owed": owed,
                    "leg_mode": "fake",
                    "live_proof_owed": True}
        with self._lock:
            tenants = list(self._tenants.values())
        return {
            "ok": all(t.audit.verify() for t in tenants),
            "tenants": len(tenants),
            "devices": sum(len(t.devices) for t in tenants),
            "suspended_tenants": sorted(
                t.tenant_id for t in tenants if t.suspended),
            "host_leases_held": len(self._leases),
            "leg_mode": "fake", "owed": owed,
            "live_proof_owed": True}

    def buttons(self, tenant_id: str, *, actor: str,
                platform: str = "telegram",
                device_id: str = "") -> dict[str, Any]:
        """Same few buttons everywhere; callback data is scoped
        to tenant+device by hash so group ids do not ride in
        callback payloads."""
        tenant = self._get(tenant_id)
        self._assert_drive_role(tenant, actor=actor,
                                event="buttons")
        scope = hashlib.sha256(
            f"{tenant.tenant_id}\0{device_id}".encode()
        ).hexdigest()[:12]
        labels = [("Take control", "take control"),
                  ("Play", "play"), ("Browse", "browse"),
                  ("What's here", "what's here?"),
                  ("Stop", "stop")]
        btns = [{"text": label,
                 "callback_data": f"d:{scope}:{cmd}",
                 "command": cmd} for label, cmd in labels]
        if platform == "whatsapp":
            return {"platform": platform, "type": "list",
                    "tenant_id": tenant.tenant_id,
                    "rows": [{"id": b["callback_data"],
                              "title": b["text"]} for b in btns],
                    "commands": [b["command"] for b in btns]}
        return {"platform": platform,
                "tenant_id": tenant.tenant_id,
                "inline_keyboard": [[b] for b in btns],
                "commands": [b["command"] for b in btns]}

    # ------------------------------------------------------ snapshot
    def snapshot(self) -> dict[str, Any]:
        """Durable tenant state. Grants/leases/claims are NOT
        in here: permission never silently carries over."""
        with self._lock:
            tenants = list(self._tenants.values())
            shares = {fp: sorted(ids)
                      for fp, ids in self._shares.items()}
        return {
            "version": 1,
            "system_owner_id": self.system_owner_id,
            "shares": shares,
            "tenants": [{
                "tenant_id": t.tenant_id, "owner_id": t.owner_id,
                "admins": sorted(t.admins),
                "env_profile": t.env_profile,
                "display_name": t.display_name,
                "suspended": t.suspended,
                "suspend_reason": t.suspend_reason,
                "skills": t.skills.to_dict(),
                "preferences": copy.deepcopy(t.preferences),
                "audit": t.audit.entries(),
                "devices": [{
                    "device_id": r.device.id,
                    "name": r.device.name,
                    "kind": r.device.kind.value,
                    "os": r.device.os.value,
                    "tags": list(r.device.tags),
                    "online": r.device.online,
                    "env_profile": r.env_profile,
                    "host_fingerprint": r.host_fingerprint,
                } for r in t.devices.values()],
            } for t in tenants],
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any], *,
                      clock: Callable[[], float] = time.time,
                      lease_ttl_s: float = 900.0
                      ) -> "DeviceTenantRegistry":
        """Restore tenants/devices/skill/audit over fresh fake
        legs. Permission starts at zero for every device; a
        tampered audit chain refuses the whole restore."""
        if not isinstance(data, dict) or data.get("version") != 1:
            raise DeviceTenantError(
                "unsupported device-tenant snapshot",
                remedy="snapshot() from this department")
        registry = cls(
            system_owner_id=data.get("system_owner_id", ""),
            clock=clock, lease_ttl_s=lease_ttl_s)
        with registry._lock:
            registry._shares = {
                fp: set(ids) for fp, ids in
                (data.get("shares") or {}).items()}
        for entry in data.get("tenants", []):
            registry.create_tenant(
                entry["tenant_id"], owner_id=entry["owner_id"],
                actor=entry["owner_id"],
                admins=entry.get("admins", ()),
                env_profile=entry.get("env_profile", "pc"),
                display_name=entry.get("display_name", ""))
            tenant = registry._get(entry["tenant_id"])
            tenant.skills = SkillBook.from_dict(
                entry.get("skills", {}))
            tenant.preferences = copy.deepcopy(
                entry.get("preferences", {}))
            for dev in entry.get("devices", []):
                registry.enroll_fake_device(
                    entry["tenant_id"], actor=entry["owner_id"],
                    kind=DeviceKind(dev["kind"]),
                    device_id=dev["device_id"],
                    name=dev.get("name", ""),
                    os_kind=OSKind(dev["os"]),
                    env_profile=dev.get("env_profile", ""),
                    host_fingerprint=dev.get(
                        "host_fingerprint", ""),
                    tags=dev.get("tags", ()))
                if not dev.get("online", True):
                    tenant.devices[dev["device_id"]].device.online \
                        = False
            # audit restored last, verified before it is trusted;
            # enrollment events above are superseded by history
            ledger = AuditLedger()
            ledger._entries = copy.deepcopy(entry.get("audit", []))
            if not ledger.verify():
                raise TenantIsolationError(
                    f"audit chain for tenant "
                    f"{entry['tenant_id']!r} does not verify; "
                    "restore refused",
                    remedy="restore from an untampered snapshot")
            with tenant.audit_lock:
                tenant.audit = ledger
            tenant.suspended = bool(entry.get("suspended"))
            tenant.suspend_reason = entry.get("suspend_reason", "")
            registry._audit(tenant, "tenant_restored",
                            actor=entry["owner_id"],
                            detail={"permission_carried": False})
        return registry


def run_self_proof() -> dict[str, Any]:
    """Two tenants, fake legs: personal laptop + group server,
    per-tenant permission, admin drive/stop, cross-tenant
    refusal, shared-host lease, restore without permission."""
    reg = DeviceTenantRegistry(system_owner_id="stephanie")
    reg.create_tenant("dm:stephanie", owner_id="stephanie",
                      actor="stephanie", env_profile="pc")
    reg.enroll_fake_device("dm:stephanie", actor="stephanie",
                           kind=DeviceKind.LAPTOP,
                           device_id="laptop-1",
                           host_fingerprint="host-shared")
    reg.create_tenant("tg:-1001", owner_id="alice", actor="alice",
                      admins=["bob"], env_profile="vps")
    reg.enroll_fake_device("tg:-1001", actor="alice",
                           kind=DeviceKind.SERVER,
                           device_id="srv-1")
    before = reg.say("tg:-1001",
                     "play collector in the browser for 10 steps",
                     actor="bob")
    admin_grant = reg.say("tg:-1001", "take control", actor="bob")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    still_locked = reg.say(
        "tg:-1001", "play collector in the browser for 10 steps",
        actor="bob")
    reg.say("tg:-1001", "take control", actor="alice")
    played = reg.say(
        "tg:-1001",
        "play collector in the browser until score 30, carefully",
        actor="bob")
    browsed = reg.say("dm:stephanie",
                      "browse example.com then click sign in",
                      actor="stephanie")
    cross = reg.say("tg:-1001", "stop", actor="stephanie")
    stopped = reg.say("tg:-1001", "stop", actor="bob")
    admin_resume = reg.say("tg:-1001", "take control", actor="bob")
    # same sovereign, second tenant, same host: lease arbitrates
    reg.create_tenant("tg:-2002", owner_id="stephanie",
                      actor="stephanie")
    reg.enroll_fake_device("tg:-2002", actor="stephanie",
                           kind=DeviceKind.LAPTOP,
                           device_id="laptop-1",
                           host_fingerprint="host-shared")
    busy = reg.say("tg:-2002", "take control", actor="stephanie")
    reg.say("dm:stephanie", "stop", actor="stephanie")
    freed = reg.say("tg:-2002", "take control", actor="stephanie")
    restored = DeviceTenantRegistry.from_snapshot(reg.snapshot())
    restored_status = restored.status("tg:-1001", actor="alice")
    proof = {
        "needs_permission_first": before.get("needs_permission"),
        "admin_cannot_grant": not admin_grant.get("ok"),
        "grant_does_not_cross_tenants":
            still_locked.get("needs_permission"),
        "admin_played_score": played.get("score"),
        "owner_browsed_headed": browsed.get("headed"),
        "system_owner_cannot_stop_tenant": not cross.get("ok"),
        "admin_stopped": stopped.get("ok"),
        "admin_cannot_resume": not admin_resume.get("ok"),
        "shared_host_lease_busy": busy.get("error") == "host_busy",
        "lease_freed_by_stop": freed.get("ok"),
        "restore_permission_carried": any(
            d["permission"]
            for d in restored_status["devices_detail"]),
        "doctor": reg.doctor(),
        "live_proof_owed": True,
    }
    proof["ok"] = bool(
        proof["needs_permission_first"]
        and proof["admin_cannot_grant"]
        and proof["grant_does_not_cross_tenants"]
        and (played.get("score") or 0) >= 30
        and proof["owner_browsed_headed"]
        and proof["system_owner_cannot_stop_tenant"]
        and proof["admin_stopped"]
        and proof["admin_cannot_resume"]
        and proof["shared_host_lease_busy"]
        and proof["lease_freed_by_stop"]
        and not proof["restore_permission_carried"]
        and proof["doctor"]["ok"])
    return proof


if __name__ == "__main__":
    print(json.dumps(run_self_proof(), indent=2, default=str))
