"""Home command surface — one dispatch for chat, CLI and brain tool
(Wave 28).

Wave 27 composed :class:`HomeHub` but no surface called it: chat/CLI
still spoke only discover/list/on/off to the raw backends.  This is
the shared command layer all three surfaces format:

    devices    list | discover | room <room> | type <type>
    rooms      list | devices <room> | assign <device> <room>
    scenes     list | run <name> [--dry-run] | plan <name>
               | capture <name> [room] | add <name> <actions>
    routines   list | run <name> | add <spec> | enable|disable <name>
               | tick
    presence   status | signal <person> home|away [source]
               | override vacation|guest|clear | motion <room>
    energy     summary | poll | anomalies | shed <watts>
               | start | stop | status
    safety     status | audit | hazard <kind> [execute]
    away       status | online | offline | drain | queue
    control    <verb> <device> [confirm_token=…]   (lock/unlock/open…)
    sun        status | refresh
    status     the whole hub as data

Authorization posture (owner sovereignty, Wave 27 rules preserved):
the **owner is never denied or confirm-gated** here either.  Confirm
tokens bite exactly where the interlocks say — a member's critical
action (unlock, garage open, oven on) returns ``needs_confirmation``
with a single-use expiring token; resending with that token executes.
Reconfiguration (presence override, away online/offline, hazard
execution, pre-authorized routines, energy loop start/stop) is
owner-only; guests/tenants get reads and standard control within the
interlocks, never the keys to the house's configuration.  Every
refusal is a named :class:`CapabilityDenied`, raised before transport.
"""

from __future__ import annotations

from typing import Any

from ...core.errors import CapabilityDenied
from .safety import Principal
from .scenes import Action, Routine, Scene, Trigger

__all__ = ["ACTIONS", "HomeSurface", "principal_from"]

ACTIONS = ("devices", "rooms", "scenes", "routines", "presence",
           "energy", "safety", "away", "control", "sun", "status")

_OWNER_ONLY = "owner-only"


def principal_from(kw: dict[str, Any]) -> Principal:
    """Principal from surface kwargs: an explicit Principal, or
    role/name/scopes.  Default owner — the CLI and the owner's chat
    lane are the owner; other lanes pass their role explicitly and
    can only ever *downgrade* themselves."""
    principal = kw.pop("principal", None)
    if isinstance(principal, Principal):
        return principal
    role = str(kw.pop("role", "") or "owner").lower()
    name = str(kw.pop("principal_name", "") or role)
    scopes = kw.pop("scopes", ()) or ()
    if isinstance(scopes, str):
        scopes = tuple(s.strip() for s in scopes.split(",") if s.strip())
    return Principal(name, role, frozenset(scopes))


def _actions(spec: Any) -> list[Action]:
    out = []
    for item in spec or []:
        if isinstance(item, Action):
            out.append(item)
        elif isinstance(item, dict):
            out.append(Action(
                target=str(item["target"]), verb=str(item["verb"]),
                params=dict(item.get("params", {})),
                delay_s=float(item.get("delay_s", 0.0))))
        else:
            raise ValueError(f"action spec must be a dict, got {item!r}")
    return out


def _triggers(spec: Any) -> list[Trigger]:
    out = []
    for item in spec or []:
        if isinstance(item, Trigger):
            out.append(item)
        elif isinstance(item, dict):
            out.append(Trigger(
                kind=str(item["kind"]), at=str(item.get("at", "")),
                event=str(item.get("event", "")),
                offset_min=float(item.get("offset_min", 0.0)),
                target=str(item.get("target", "")),
                key=str(item.get("key", "")),
                equals=item.get("equals"),
                days=frozenset(item.get("days", ()))))
        else:
            raise ValueError(f"trigger spec must be a dict, got {item!r}")
    return out


class HomeSurface:
    """Dispatch over one :class:`HomeHub`; surfaces only format."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub

    # ── authorization helpers ────────────────────────────────────────
    @staticmethod
    def _require(principal: Principal, roles: tuple[str, ...],
                 what: str) -> None:
        if principal.role == "owner":
            return  # sovereignty: never denied, never delayed
        if principal.role not in roles:
            raise CapabilityDenied(
                f"{what} is {_OWNER_ONLY if roles == () else '/'.join(roles)}"
                f"; {principal.name} is {principal.role}",
                details={"principal": principal.name,
                         "role": principal.role, "what": what})

    def _owner_only(self, principal: Principal, what: str) -> None:
        self._require(principal, (), what)

    # ── entry ────────────────────────────────────────────────────────
    def handle(self, action: str, **kw: Any) -> dict[str, Any]:
        principal = principal_from(kw)
        op = str(kw.pop("op", "") or "").lower()
        handler = getattr(self, f"_{action}", None)
        if action not in ACTIONS or handler is None:
            raise ValueError(
                f"unknown home action {action!r}; known: {list(ACTIONS)}")
        return handler(principal, op, kw)

    # ── devices / rooms ──────────────────────────────────────────────
    def _devices(self, principal: Principal, op: str,
                 kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "list"):
            records = hub.registry.all()
        elif op == "discover":
            self._require(principal, ("member", "automation"),
                          "device discovery scan")
            if not hub.backends:
                raise ValueError(
                    "no home backend configured (WeMo/Z-Wave/Home "
                    "Assistant); discovery has nothing to scan")
            report = hub.discover_all()
            return {"ok": True, "discovery": report,
                    "devices": [r.to_dict() for r in hub.registry.all()]}
        elif op == "room":
            records = hub.registry.by_room(str(kw.get("room", "")))
        elif op == "type":
            records = hub.registry.by_type(str(kw.get("type", "")))
        else:
            raise ValueError(f"unknown devices op {op!r}")
        return {"ok": True, "count": len(records),
                "devices": [r.to_dict() for r in records]}

    def _rooms(self, principal: Principal, op: str,
               kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "list"):
            return {"ok": True, "rooms": hub.registry.rooms()}
        if op == "devices":
            room = str(kw.get("room") or kw.get("name") or "")
            return {"ok": True, "room": room,
                    "devices": [r.to_dict()
                                for r in hub.registry.by_room(room)]}
        if op == "assign":
            self._require(principal, ("member",), "room assignment")
            record = hub.registry.resolve(str(kw["device"]))
            return {"ok": True, "device": hub.registry.set_room(
                record.uid, str(kw["room"]),
                floor=str(kw.get("floor", "")))}
        raise ValueError(f"unknown rooms op {op!r}")

    # ── scenes / routines ────────────────────────────────────────────
    def _scenes(self, principal: Principal, op: str,
                kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "list"):
            return {"ok": True, "scenes": [
                {"name": s.name, "room": s.room,
                 "actions": s.plan()}
                for s in hub.routines.scenes.values()]}
        name = str(kw.get("name") or "")
        if not name:
            raise ValueError(f"scenes {op} needs a name")
        if op == "run":
            self._require(principal, ("member", "automation"),
                          "scene run")
            return {"ok": True, **hub.run_scene(
                name, dry_run=bool(kw.get("dry_run")))}
        if op == "plan":
            scene = hub.routines.scenes.get(name.lower())
            if scene is None:
                raise KeyError(f"no scene {name!r}")
            return {"ok": True, "scene": scene.name,
                    "plan": scene.plan()}
        if op == "capture":
            self._require(principal, ("member",), "scene capture")
            room = str(kw.get("room", ""))
            records = [r.to_dict() for r in hub.registry.all()
                       if not room or r.room.lower() == room.lower()]
            scene = hub.routines.add_scene(
                Scene.capture(name, records, room=room))
            return {"ok": True, "scene": scene.name,
                    "plan": scene.plan()}
        if op == "add":
            self._require(principal, ("member",), "scene authoring")
            scene = hub.routines.add_scene(Scene(
                name=name, actions=_actions(kw.get("actions")),
                room=str(kw.get("room", ""))))
            return {"ok": True, "scene": scene.name,
                    "plan": scene.plan()}
        raise ValueError(f"unknown scenes op {op!r}")

    def _routines(self, principal: Principal, op: str,
                  kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "list"):
            return {"ok": True, **hub.routines.status(),
                    "sun_times": dict(hub.routines.sun_times)}
        if op == "tick":
            return {"ok": True, **hub.tick()}
        if op == "add":
            spec = dict(kw.get("routine") or kw)
            if spec.get("preauthorized"):
                self._owner_only(
                    principal, "pre-authorized routine authoring")
            else:
                self._require(principal, ("member",),
                              "routine authoring")
            routine = hub.routines.add_routine(Routine(
                name=str(spec["name"]),
                triggers=_triggers(spec.get("triggers")),
                actions=_actions(spec.get("actions")),
                conditions=list(spec.get("conditions", [])),
                mode=str(spec.get("mode", "single")),
                cooldown_s=float(spec.get("cooldown_s", 0.0)),
                preauthorized=bool(spec.get("preauthorized"))))
            return {"ok": True, "routine": routine.name,
                    "preauthorized": routine.preauthorized}
        name = str(kw.get("name") or "")
        if not name:
            raise ValueError(f"routines {op} needs a name")
        if op == "run":
            self._require(principal, ("member", "automation"),
                          "routine run")
            return {"ok": True, **hub.run_routine(
                name, dry_run=bool(kw.get("dry_run")))}
        if op in ("enable", "disable"):
            self._require(principal, ("member",), "routine enable")
            routine = hub.routines.routines.get(name.lower())
            if routine is None:
                raise KeyError(f"no routine {name!r}")
            routine.enabled = op == "enable"
            return {"ok": True, "routine": routine.name,
                    "enabled": routine.enabled}
        raise ValueError(f"unknown routines op {op!r}")

    # ── presence / energy / safety / away / sun ──────────────────────
    def _presence(self, principal: Principal, op: str,
                  kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "status"):
            return {"ok": True, **hub.presence.status()}
        if op == "signal":
            person = str(kw.get("person") or kw.get("name") or "")
            if not person:
                raise ValueError("presence signal needs a person")
            return {"ok": True, **hub.presence.signal(
                person, home=bool(kw.get("home", True)),
                source=str(kw.get("source", "manual")))}
        if op == "override":
            self._owner_only(principal, "presence mode override")
            mode = str(kw.get("mode", ""))
            return {"ok": True,
                    "mode": hub.presence.set_override(
                        "" if mode == "clear" else mode)}
        if op == "motion":
            hub.presence.motion(str(kw.get("room", "")))
            return {"ok": True,
                    "occupied_rooms": hub.presence.occupied_rooms()}
        raise ValueError(f"unknown presence op {op!r}")

    def _energy(self, principal: Principal, op: str,
                kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "summary"):
            budget = kw.get("budget_kwh")
            return {"ok": True, **hub.energy.summary(
                budget_kwh=float(budget) if budget is not None else None),
                "poll": hub.energy_poller.status()}
        if op == "poll":
            return {"ok": True, **hub.poll_energy()}
        if op == "anomalies":
            return {"ok": True, "anomalies": hub.energy.anomalies()}
        if op == "shed":
            return {"ok": True, **hub.energy.load_shed_plan(
                target_watts=float(kw.get("target_watts", 0)))}
        if op in ("start", "stop", "status"):
            if op != "status":
                self._require(principal, ("member",),
                              "energy polling loop control")
            poller = hub.energy_poller
            if op == "start" and kw.get("interval_s"):
                poller.interval_s = max(1.0, float(kw["interval_s"]))
            result = {"start": poller.start, "stop": poller.stop,
                      "status": poller.status}[op]()
            return {"ok": True, **result}
        raise ValueError(f"unknown energy op {op!r}")

    def _safety(self, principal: Principal, op: str,
                kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        records = [r.to_dict() for r in hub.registry.all()]
        if op in ("", "status"):
            return {"ok": True, "mode": hub.presence.mode(),
                    "watchdogs": hub.safety.watchdogs(
                        records, mode=hub.presence.mode()),
                    "audit_tail": hub.safety.audit[-10:]}
        if op == "audit":
            self._require(principal, ("member",), "safety audit log")
            return {"ok": True, "audit": hub.safety.audit[-50:]}
        if op == "hazard":
            kind = str(kw.get("kind") or kw.get("name") or "")
            execute = bool(kw.get("execute"))
            if execute:
                self._owner_only(principal, "hazard plan execution")
            return {"ok": True, **hub.hazard(kind, execute=execute)}
        raise ValueError(f"unknown safety op {op!r}")

    def _away(self, principal: Principal, op: str,
              kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "status", "queue"):
            return {"ok": True, "online": hub.online,
                    "queue": hub.queue.status(),
                    "sync": hub.sync.snapshot()}
        if op in ("online", "offline"):
            self._owner_only(principal, "away online/offline switch")
            hub.online = op == "online"
            drained = hub.drain_queue() if hub.online else None
            return {"ok": True, "online": hub.online,
                    "drained": drained}
        if op == "drain":
            self._require(principal, ("member",), "away queue drain")
            return {"ok": True, **hub.drain_queue()}
        raise ValueError(f"unknown away op {op!r}")

    def _sun(self, principal: Principal, op: str,
             kw: dict[str, Any]) -> dict[str, Any]:
        if op in ("", "status"):
            return {"ok": True, **self.hub.sun_status()}
        if op == "refresh":
            return {"ok": True, **self.hub.refresh_sun_times()}
        raise ValueError(f"unknown sun op {op!r}")

    def _status(self, principal: Principal, op: str,
                kw: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, **self.hub.status()}

    # ── control (confirm-token path) ─────────────────────────────────
    def _control(self, principal: Principal, op: str,
                 kw: dict[str, Any]) -> dict[str, Any]:
        verb = op or str(kw.get("verb", ""))
        device = str(kw.get("device") or kw.get("device_id") or "")
        if not verb or not device:
            raise ValueError("control needs a verb and a device")
        params = dict(kw.get("params") or {})
        for key in ("brightness", "temperature", "inside"):
            if kw.get(key) is not None:
                params[key] = kw[key]
        result = self.hub.control(
            device, verb, principal=principal,
            origin=str(kw.get("origin", "local")),
            confirm_token=str(kw.get("confirm_token", "") or ""),
            idempotency_key=str(kw.get("idempotency_key", "") or ""),
            **params)
        return {"ok": result.get("status") in ("ok", "queued"),
                **result}


def parse_tokens(action: str, tokens: list[str]
                 ) -> tuple[str, dict[str, Any]]:
    """Chat/CLI grammar → ``(op, kwargs)`` for :meth:`HomeSurface.handle`.

    One grammar for both text surfaces, so ``/smarthome scenes run
    movie night`` and ``nm smarthome scenes run movie night`` mean the
    same thing.  ``confirm <token>`` anywhere completes a risky
    control; ``--dry-run`` anywhere previews a scene/routine.
    """
    tokens = list(tokens)
    kw: dict[str, Any] = {}
    if "--dry-run" in tokens:
        tokens.remove("--dry-run")
        kw["dry_run"] = True
    if "confirm" in tokens:
        idx = tokens.index("confirm")
        if idx + 1 < len(tokens):
            kw["confirm_token"] = tokens[idx + 1]
            del tokens[idx:idx + 2]
    if not tokens:
        return "", kw
    head, rest = tokens[0].lower(), tokens[1:]
    if action == "devices":
        if head == "discover":
            return "discover", kw
        if head in ("room", "type"):
            kw[head] = " ".join(rest)
            return head, kw
        return "", kw
    if action == "rooms":
        if head == "devices":
            kw["room"] = " ".join(rest)
            return "devices", kw
        if head == "assign" and "to" in rest:
            idx = rest.index("to")
            kw["device"] = " ".join(rest[:idx])
            kw["room"] = " ".join(rest[idx + 1:])
            return "assign", kw
        return "", kw
    if action in ("scenes", "routines"):
        if head in ("run", "plan", "capture", "enable", "disable"):
            kw["name"] = " ".join(rest)
            return head, kw
        if head == "tick" and action == "routines":
            return "tick", kw
        return "", kw
    if action == "presence":
        if head == "signal" and len(rest) >= 2:
            kw["person"] = rest[0]
            kw["home"] = rest[1].lower() != "away"
            if len(rest) > 2:
                kw["source"] = rest[2]
            return "signal", kw
        if head == "override" and rest:
            kw["mode"] = rest[0].lower()
            return "override", kw
        if head == "motion":
            kw["room"] = " ".join(rest)
            return "motion", kw
        return "", kw
    if action == "energy":
        if head == "shed" and rest:
            kw["target_watts"] = float(rest[0])
            return "shed", kw
        if head in ("poll", "anomalies", "start", "stop", "status",
                    "summary"):
            return head, kw
        return "", kw
    if action == "safety":
        if head == "hazard" and rest:
            kw["kind"] = rest[0]
            kw["execute"] = "execute" in rest[1:]
            return "hazard", kw
        if head in ("audit", "status"):
            return head, kw
        return "", kw
    if action == "away":
        if head in ("online", "offline", "drain", "queue", "status"):
            return head, kw
        return "", kw
    if action == "control":
        kw["device"] = " ".join(
            t for t in rest if t != "inside")
        if "inside" in rest:
            kw["inside"] = True
        return head, kw
    if action == "sun":
        return ("refresh" if head == "refresh" else ""), kw
    return "", kw
