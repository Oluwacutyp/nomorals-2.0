"""Owner sovereignty: the one authority over a taken-over device.

Devon is free and autonomous; the guard here does not cage her, it
keeps the *owner* sovereign over their own machines and keeps
anyone else from hijacking either of them:

* **No self-grant.** Grants are issued by the device owner only.
  Devon cannot enroll a device, widen a scope, or resume herself.
* **Instant stop.** ``stop_all`` / ``stop_device`` latch
  synchronously, bump the stop generation (in-flight batches check
  it between every action and abort), and drain registered action
  queues. Stop is not a request queued behind work — it preempts.
* **Take-back / override.** Owner input on the device yields the
  floor immediately (``owner_took_over``); Devon pauses control
  until the owner hands it back or the yield window lapses.
* **Scoped, expiring grants.** observe / control / apps / games /
  files / shell / clipboard / power, per device, with expiry.
  Sensitive scopes (shell, power) need the owner's explicit
  ``confirmed_sensitive`` on the grant — the owner's own call,
  recorded, not a moral filter.
* **Hash-chained audit.** Every grant, stop, resume, yield and
  executed action batch is chained; tampering breaks verification.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Optional

from .errors import (GrantExpiredError, NotGrantedError,
                     OwnerActiveError, SovereigntyError, StoppedError)

__all__ = ["Scope", "Grant", "OwnerGate", "AuditLedger",
           "SENSITIVE_SCOPES"]


class Scope(str, Enum):
    OBSERVE = "observe"
    CONTROL = "control"      # mouse / keyboard / touch / gamepad
    APPS = "apps"            # launch + automate applications
    GAMES = "games"          # play games on the device
    FILES = "files"
    SHELL = "shell"
    CLIPBOARD = "clipboard"
    POWER = "power"          # sleep / wake / restart


SENSITIVE_SCOPES = frozenset({Scope.SHELL, Scope.POWER})

# control-class scopes yield when the owner is actively using it
_YIELDING = frozenset({Scope.CONTROL, Scope.APPS, Scope.GAMES})


@dataclass
class Grant:
    device_id: str
    owner_id: str
    scopes: frozenset[Scope]
    issued_at: float
    expires_at: float           # 0 = until revoked (owner's choice)
    session_id: str = ""
    confirmed_sensitive: bool = False

    def expired(self, now: float) -> bool:
        return bool(self.expires_at) and now >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {"device_id": self.device_id, "owner_id": self.owner_id,
                "scopes": sorted(s.value for s in self.scopes),
                "issued_at": self.issued_at,
                "expires_at": self.expires_at,
                "session_id": self.session_id,
                "confirmed_sensitive": self.confirmed_sensitive}


class AuditLedger:
    """Append-only hash chain over sovereignty events."""

    def __init__(self) -> None:
        self._entries: list[dict[str, Any]] = []

    def append(self, event: str, *, device_id: str = "", actor: str = "",
               detail: Optional[dict[str, Any]] = None,
               now: Optional[float] = None) -> dict[str, Any]:
        prev = self._entries[-1]["hash"] if self._entries else "genesis"
        entry: dict[str, Any] = {
            "seq": len(self._entries), "event": event,
            "device_id": device_id, "actor": actor,
            "detail": detail or {},
            "ts": time.time() if now is None else now, "prev": prev,
        }
        blob = json.dumps(entry, sort_keys=True, default=str)
        entry["hash"] = hashlib.sha256(blob.encode()).hexdigest()
        self._entries.append(entry)
        return entry

    def entries(self) -> list[dict[str, Any]]:
        return [dict(e) for e in self._entries]

    def verify(self) -> bool:
        prev = "genesis"
        for e in self._entries:
            if e["prev"] != prev:
                return False
            body = {k: v for k, v in e.items() if k != "hash"}
            blob = json.dumps(body, sort_keys=True, default=str)
            if hashlib.sha256(blob.encode()).hexdigest() != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def __len__(self) -> int:
        return len(self._entries)


@dataclass
class _DeviceState:
    stopped: bool = False
    stop_reason: str = ""
    owner_active_until: float = 0.0
    queues: list = field(default_factory=list)


class OwnerGate:
    """The sovereignty gate every capture and action passes through."""

    def __init__(self, *, clock=time.time) -> None:
        self._clock = clock
        self._grants: dict[str, Grant] = {}
        self._states: dict[str, _DeviceState] = {}
        self._global_stop = False
        self._generation = 0
        self.audit = AuditLedger()

    # ---------------------------------------------------------- grants
    def grant(self, device_id: str, *, owner_id: str, actor: str,
              scopes: Iterable, ttl_s: float = 0,
              session_id: str = "",
              confirmed_sensitive: bool = False) -> Grant:
        if actor != owner_id:
            raise SovereigntyError(
                f"only owner {owner_id!r} can grant takeover of "
                f"{device_id!r}; actor {actor!r} refused — Devon "
                f"never self-grants",
                remedy="owner issues the grant from their surface")
        scope_set = frozenset(Scope(s) for s in scopes)
        if not scope_set:
            raise SovereigntyError("grant needs at least one scope")
        sensitive = scope_set & SENSITIVE_SCOPES
        if sensitive and not confirmed_sensitive:
            raise SovereigntyError(
                f"scopes {sorted(s.value for s in sensitive)} need "
                f"the owner's explicit sensitive confirmation",
                remedy="owner re-issues with confirmed_sensitive=True")
        now = self._clock()
        g = Grant(device_id=device_id, owner_id=owner_id,
                  scopes=scope_set, issued_at=now,
                  expires_at=(now + ttl_s) if ttl_s else 0,
                  session_id=session_id,
                  confirmed_sensitive=confirmed_sensitive)
        self._grants[device_id] = g
        self.audit.append("grant", device_id=device_id, actor=actor,
                          detail=g.to_dict(), now=now)
        return g

    def revoke(self, device_id: str, *, actor: str) -> bool:
        g = self._grants.get(device_id)
        if g is None:
            return False
        if actor != g.owner_id:
            raise SovereigntyError(
                f"only owner {g.owner_id!r} can revoke {device_id!r}")
        del self._grants[device_id]
        self._bump()
        self.audit.append("revoke", device_id=device_id, actor=actor,
                          now=self._clock())
        return True

    def grant_for(self, device_id: str) -> Optional[Grant]:
        return self._grants.get(device_id)

    # ------------------------------------------------------------ stop
    @property
    def generation(self) -> int:
        """Stop generation; loops/batches capture it and abort when
        it moves — that is what makes stop *instant* mid-flight."""
        return self._generation

    def _bump(self) -> None:
        self._generation += 1

    def _state(self, device_id: str) -> _DeviceState:
        return self._states.setdefault(device_id, _DeviceState())

    def register_queue(self, device_id: str, queue: deque) -> None:
        """Register a pending-action queue so stop drains it too."""
        self._state(device_id).queues.append(queue)

    def stop_device(self, device_id: str, *, actor: str,
                    reason: str = "owner stop") -> dict[str, Any]:
        st = self._state(device_id)
        st.stopped = True
        st.stop_reason = reason
        drained = 0
        for q in st.queues:
            drained += len(q)
            q.clear()
        self._bump()
        self.audit.append("stop_device", device_id=device_id,
                          actor=actor, detail={"reason": reason,
                                               "drained": drained},
                          now=self._clock())
        return {"device_id": device_id, "stopped": True,
                "drained_queued_actions": drained,
                "generation": self._generation}

    def stop_all(self, *, actor: str,
                 reason: str = "owner stop all") -> dict[str, Any]:
        self._global_stop = True
        drained = 0
        for st in self._states.values():
            for q in st.queues:
                drained += len(q)
                q.clear()
        self._bump()
        self.audit.append("stop_all", actor=actor,
                          detail={"reason": reason, "drained": drained},
                          now=self._clock())
        return {"stopped": True, "scope": "all",
                "drained_queued_actions": drained,
                "generation": self._generation}

    def resume(self, device_id: str = "", *, actor: str) -> dict[str, Any]:
        """Only the owner resumes, and only explicitly."""
        g = self._grants.get(device_id) if device_id else None
        owners = {g.owner_id} if g else {
            gr.owner_id for gr in self._grants.values()}
        if owners and actor not in owners:
            raise SovereigntyError(
                f"only the owner can resume takeover; actor "
                f"{actor!r} refused")
        if device_id:
            st = self._state(device_id)
            st.stopped = False
            st.stop_reason = ""
        else:
            self._global_stop = False
            for st in self._states.values():
                st.stopped = False
                st.stop_reason = ""
        self.audit.append("resume", device_id=device_id, actor=actor,
                          now=self._clock())
        return {"resumed": True, "device_id": device_id or "all"}

    def is_stopped(self, device_id: str) -> bool:
        if self._global_stop:
            return True
        st = self._states.get(device_id)
        return bool(st and st.stopped)

    def assert_live(self, generation: int) -> None:
        """Mid-batch / mid-loop stop check."""
        if generation != self._generation:
            raise StoppedError(
                "owner stop landed mid-flight; aborting before the "
                "next action",
                remedy="owner resumes when ready")

    # -------------------------------------------------------- take-back
    def owner_took_over(self, device_id: str, *, yield_s: float = 30.0,
                        now: Optional[float] = None) -> dict[str, Any]:
        """Owner touched their own device: Devon yields instantly."""
        t = self._clock() if now is None else now
        st = self._state(device_id)
        st.owner_active_until = t + max(0.0, yield_s)
        self._bump()
        self.audit.append("owner_takeover", device_id=device_id,
                          actor="owner", detail={"yield_s": yield_s},
                          now=t)
        return {"device_id": device_id, "yielded": True,
                "until": st.owner_active_until}

    def owner_handed_back(self, device_id: str) -> dict[str, Any]:
        st = self._state(device_id)
        st.owner_active_until = 0.0
        self.audit.append("owner_handback", device_id=device_id,
                          actor="owner", now=self._clock())
        return {"device_id": device_id, "yielded": False}

    def owner_active(self, device_id: str,
                     now: Optional[float] = None) -> bool:
        st = self._states.get(device_id)
        if not st:
            return False
        t = self._clock() if now is None else now
        return t < st.owner_active_until

    # ------------------------------------------------------------ check
    def check(self, device_id: str, scope: Scope, *,
              now: Optional[float] = None) -> Grant:
        """Gate one operation. Raises typed sovereignty errors."""
        t = self._clock() if now is None else now
        if self.is_stopped(device_id):
            raise StoppedError(
                f"takeover of {device_id!r} is owner-stopped",
                remedy="owner resumes explicitly")
        g = self._grants.get(device_id)
        if g is None:
            raise NotGrantedError(
                f"no owner grant for {device_id!r}",
                remedy="owner grants scopes for this device")
        if g.expired(t):
            raise GrantExpiredError(
                f"grant for {device_id!r} expired",
                remedy="owner re-grants")
        if scope not in g.scopes:
            raise NotGrantedError(
                f"scope {scope.value!r} not granted for "
                f"{device_id!r} (granted: "
                f"{sorted(s.value for s in g.scopes)})",
                remedy="owner widens the grant")
        if scope in _YIELDING and self.owner_active(device_id, t):
            raise OwnerActiveError(
                f"owner is actively using {device_id!r}; Devon "
                f"yields the floor",
                remedy="wait for hand-back or yield window lapse")
        return g

    def status(self) -> dict[str, Any]:
        return {
            "global_stop": self._global_stop,
            "generation": self._generation,
            "grants": {k: g.to_dict()
                       for k, g in sorted(self._grants.items())},
            "stopped_devices": sorted(
                k for k, st in self._states.items() if st.stopped),
            "audit_entries": len(self.audit),
            "audit_verified": self.audit.verify(),
        }


