"""Safety interlocks with owner sovereignty (Wave 27).

Audit gap: the only control protection was the binary per-device gate
— a lock unlock, a garage open and a lamp toggle were the same class
of act, with no notion of *who* asked (owner / household member /
guest / tenant / automation), no confirmation for critical actions,
no away-mode rules, no hazard response (smoke/CO/leak), and no
watchdogs (garage left open, oven on in an empty house).  HomeKit
requires confirmation for locks/garages from automations; HA has
alarm panels; Alexa guards against accidental unlocks.  Devon had
none of it.

Posture — sovereignty first, per the owner's standing rule: guards
protect Devon/the owner from hijack and accidents, they never cage
the owner.

* The **owner** is always allowed, immediately, logged.  No rule in
  this module can deny or delay the owner.
* **Emergency egress** (unlock/open from inside) is always allowed
  for anyone — a safety system that can trap people is not safe.
* Members confirm critical actions (short-lived, single-use,
  bound tokens); guests/tenants are denied critical actions unless
  the owner granted that scope; automations run critical actions
  only when the owner pre-authorized that routine.
* Away/vacation mode tightens member rules; it never tightens owner.
* Hazard plans (smoke/CO/water/intrusion) and watchdogs produce
  *plans/alerts as data*; execution goes through the hub so the
  gate + audit still apply.
* Every decision is audit-logged.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["InterlockEngine", "Principal"]

ROLES = frozenset({"owner", "member", "guest", "tenant", "automation"})

#: (device_type, action) -> risk tier.  Unlisted = "standard".
_RISK: dict[tuple[str, str], str] = {
    ("lock", "unlock"): "critical",
    ("lock", "lock"): "standard",
    ("garage", "open"): "critical",
    ("cover", "open"): "elevated",
    ("alarm", "disarm"): "critical",
    ("oven", "turn_on"): "critical",
    ("stove", "turn_on"): "critical",
    ("valve", "open"): "elevated",
    ("valve", "close"): "standard",
    ("thermostat", "set_temperature"): "elevated",
    ("camera", "disable"): "elevated",
    ("switch", "turn_on"): "standard",
}


def risk_tier(device_type: str, action: str) -> str:
    return _RISK.get((device_type.lower(), action.lower()), "standard")


@dataclass(frozen=True)
class Principal:
    name: str
    role: str = "owner"  # owner | member | guest | tenant | automation
    scopes: frozenset[str] = frozenset()  # owner-granted, e.g. {"lock"}

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"unknown principal role {self.role!r}")


@dataclass
class _Token:
    token: str
    principal: str
    uid: str
    action: str
    expires: float


@dataclass
class InterlockEngine:
    clock: Any = None
    confirm_ttl_s: float = 120.0
    garage_open_alert_s: float = 900.0
    _tokens: dict[str, _Token] = field(default_factory=dict)
    audit: list[dict[str, Any]] = field(default_factory=list)

    def _now(self, now: float | None) -> float:
        return (self.clock or time.time)() if now is None else now

    # ── confirmation tokens ──────────────────────────────────────────
    def issue_confirmation(self, principal: Principal, uid: str,
                           action: str, *,
                           now: float | None = None) -> str:
        now = self._now(now)
        # Prefixed: a bare token_urlsafe can start with "-", which
        # the CLI grammar then parses as a flag (wave-32 sibling fix).
        token = "cfm_" + secrets.token_urlsafe(18)
        self._tokens[token] = _Token(token, principal.name, uid, action,
                                     now + self.confirm_ttl_s)
        return token

    def _consume(self, token: str, principal: Principal, uid: str,
                 action: str, now: float) -> bool:
        rec = self._tokens.pop(token, None)  # single-use, win or lose
        return bool(rec and rec.principal == principal.name
                    and rec.uid == uid and rec.action == action
                    and now <= rec.expires)

    # ── the decision ─────────────────────────────────────────────────
    def evaluate(self, principal: Principal, *, uid: str,
                 device_type: str, action: str, mode: str = "home",
                 params: dict[str, Any] | None = None,
                 confirm_token: str = "",
                 preauthorized: bool = False,
                 now: float | None = None) -> dict[str, Any]:
        """Allow / confirm / deny, as data, audit-logged.

        ``preauthorized`` = the owner pre-approved this automation's
        critical action when creating the routine."""
        now = self._now(now)
        params = params or {}
        tier = risk_tier(device_type, action)
        decision, reason = "allow", "standard action"

        if params.get("inside") and action in ("unlock", "open"):
            decision, reason = "allow", "emergency egress from inside"
        elif principal.role == "owner":
            decision, reason = "allow", "owner sovereignty"
        elif tier == "critical":
            if principal.role == "automation":
                decision, reason = (
                    ("allow", "owner pre-authorized routine")
                    if preauthorized else
                    ("deny", "automation critical action not "
                             "pre-authorized by owner"))
            elif principal.role in ("guest", "tenant"):
                if device_type in principal.scopes or \
                        "critical" in principal.scopes:
                    decision, reason = "confirm", "scoped guest/tenant"
                else:
                    decision, reason = (
                        "deny", f"{principal.role} has no owner-granted "
                                f"scope for {device_type}")
            else:  # member
                decision, reason = "confirm", (
                    "critical action" + (" while away"
                                         if mode in ("away", "vacation")
                                         else ""))
        elif tier == "elevated" and principal.role in ("guest", "tenant") \
                and mode in ("away", "vacation"):
            decision, reason = "confirm", "elevated action while away"

        token = ""
        if decision == "confirm":
            if confirm_token and self._consume(
                    confirm_token, principal, uid, action, now):
                decision, reason = "allow", "confirmed"
            else:
                token = self.issue_confirmation(principal, uid, action,
                                                now=now)
        entry = {"at": now, "principal": principal.name,
                 "role": principal.role, "uid": uid,
                 "device_type": device_type, "action": action,
                 "tier": tier, "mode": mode, "decision": decision,
                 "reason": reason}
        self.audit.append(entry)
        out = dict(entry)
        if token:
            out["confirm_token"] = token
            out["confirm_expires_in_s"] = self.confirm_ttl_s
        return out

    # ── hazard response plans ────────────────────────────────────────
    @staticmethod
    def hazard_plan(kind: str) -> list[dict[str, Any]]:
        """Ordered response plan as data (hub executes / owner sees).
        Egress before property: smoke/CO unlocks and lights the way
        out; water closes the valve; intrusion lights + records."""
        plans: dict[str, list[dict[str, Any]]] = {
            "smoke": [
                {"target_type": "light", "action": "turn_on",
                 "why": "light egress paths"},
                {"target_type": "lock", "action": "unlock",
                 "params": {"inside": True}, "why": "egress"},
                {"target_type": "hvac", "action": "turn_off",
                 "why": "stop spreading smoke"},
                {"notify": "owner", "why": "smoke alarm"}],
            "co": [
                {"target_type": "lock", "action": "unlock",
                 "params": {"inside": True}, "why": "egress"},
                {"target_type": "hvac", "action": "turn_off",
                 "why": "stop CO source circulation"},
                {"notify": "owner", "why": "carbon monoxide"}],
            "water_leak": [
                {"target_type": "valve", "action": "close",
                 "why": "stop the leak at the main"},
                {"notify": "owner", "why": "water leak"}],
            "intrusion": [
                {"target_type": "light", "action": "turn_on",
                 "why": "deter + expose"},
                {"target_type": "camera", "action": "snapshot",
                 "why": "evidence"},
                {"notify": "owner", "why": "intrusion"}],
        }
        if kind not in plans:
            raise ValueError(f"unknown hazard {kind!r}; "
                             f"known: {sorted(plans)}")
        return [dict(step) for step in plans[kind]]

    # ── watchdogs ────────────────────────────────────────────────────
    def watchdogs(self, devices: list[dict[str, Any]], *, mode: str,
                  now: float | None = None) -> list[dict[str, Any]]:
        """State-based alerts: garage open too long, oven on while
        away, lock left unlocked while away, freezer warming.
        ``devices``: registry record dicts (type/state/last_seen…)."""
        now = self._now(now)
        alerts = []
        for dev in devices:
            state, dtype = dev.get("state", {}), dev.get("type", "")
            since = float(state.get("since", dev.get("last_seen", now)))
            if dtype == "garage" and state.get("open") \
                    and now - since > self.garage_open_alert_s:
                alerts.append({"uid": dev["uid"], "kind": "garage_open",
                               "open_for_s": round(now - since),
                               "suggested": "close"})
            if dtype in ("oven", "stove") and state.get("on") \
                    and mode in ("away", "vacation"):
                alerts.append({"uid": dev["uid"], "kind": "oven_unattended",
                               "suggested": "turn_off"})
            if dtype == "lock" and state.get("locked") is False \
                    and mode in ("away", "vacation"):
                alerts.append({"uid": dev["uid"], "kind": "unlocked_away",
                               "suggested": "lock"})
            if dtype == "freezer" and float(
                    state.get("temperature_c", -99)) > -12:
                alerts.append({"uid": dev["uid"], "kind": "freezer_warm",
                               "temperature_c": state["temperature_c"]})
        return alerts
