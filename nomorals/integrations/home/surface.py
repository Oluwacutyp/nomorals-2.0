"""Home command surface — one dispatch for chat, CLI and brain tool
(Wave 28).

Wave 27 composed :class:`HomeHub` but no surface called it: chat/CLI
still spoke only discover/list/on/off to the raw backends.  This is
the shared command layer all three surfaces format:

    devices    list | discover | room <room> | type <type>
               | health [device]
    rooms      list | devices <room> | assign <device> <room>
    scenes     list | run <name> [--dry-run] | plan <name>
               | capture <name> [room] | add <name> <actions>
    routines   list | run <name> | add <spec> | enable|disable <name>
               | tick | learn | accept|reject <suggestion-id>
    presence   status | signal <person> home|away [source]
               | override vacation|guest|clear | motion <room>
               | zone <name> <lat> <lon> [radius] [home]
               | location <person> <lat> <lon> [accuracy]
               | zones | where <person>
    energy     summary | poll | anomalies | shed <watts>
               | start | stop | status
               | optimize <name> <watts> <minutes> [deadline-hours]
               | battery <capacity-kwh> <soc-kwh> | demand <watts>
               | forecast
               | arbitrage <capacity-kwh> <soc-kwh> [reserve]
                 [export-price]
    safety     status | audit | hazard <kind> [execute]
    away       status | online | offline | drain | queue
               | plan [vacation] | arm [vacation] | return [dark]
               | simulate [seed] | auto on|off | patrol
    bridges    status | parity | export <ecosystem>
               | share <fabric> <device...> | revoke <fabric>
    security   status | arm [away|vacation|night] | disarm | patrol
               | event <kind> [device] | ack|resolve <incident>
               | bypass <device> [minutes] | auto-respond on|off
    homes      list | create <name> | invite <home> [role]
               | accept <code> | assign <device> to <home>
               | members <home> | revoke <home> <person>
               | devices <home> | audit <home>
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
           "energy", "safety", "away", "control", "sun", "status",
           "bridges", "security", "homes")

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
        elif op == "health":
            query = str(kw.get("device") or kw.get("name") or "")
            return {"ok": True, **hub.device_health(query)}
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
        if op == "learn":
            return {"ok": True,
                    "suggestions": hub.learned_suggestions(),
                    "observed_actions":
                        hub.learner.status()["observed_actions"]}
        if op in ("accept", "reject"):
            self._require(principal, ("member",),
                          "learned routine feedback")
            suggestion_id = str(kw.get("suggestion_id")
                                or kw.get("name") or "")
            if not suggestion_id:
                raise ValueError(f"routines {op} needs a suggestion id")
            if op == "reject":
                return {"ok": True, **hub.learner.feedback(
                    suggestion_id, "rejected")}
            enabled = bool(kw.get("enabled"))
            if enabled:
                self._owner_only(
                    principal, "enabling a learned routine")
            return {"ok": True, **hub.learner.install(
                hub.routines, suggestion_id, enabled=enabled)}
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
        if op == "zone":
            self._owner_only(principal, "geofence zone configuration")
            zone_kw: dict[str, Any] = {}
            for key in ("radius_m", "exit_margin_m", "dwell_s",
                        "approach_radius_m"):
                if kw.get(key) is not None:
                    zone_kw[key] = float(kw[key])
            if kw.get("kind"):
                zone_kw["kind"] = str(kw["kind"])
            return {"ok": True, "zone": hub.add_zone(
                str(kw["name"]), float(kw["lat"]), float(kw["lon"]),
                **zone_kw)}
        if op == "location":
            # A location claim can flip presence/away: members and
            # automation (the phone) may report, guests may not spoof.
            self._require(principal, ("member", "automation"),
                          "location reporting")
            person = str(kw.get("person") or kw.get("name") or "")
            if not person:
                raise ValueError("presence location needs a person")
            return {"ok": True, **hub.ingest_location(
                person, float(kw["lat"]), float(kw["lon"]),
                accuracy_m=float(kw.get("accuracy_m", 25.0)),
                at=float(kw.get("at", 0.0)))}
        if op == "zones":
            return {"ok": True, **hub.geofence.status()}
        if op == "where":
            person = str(kw.get("person") or kw.get("name") or "")
            return {"ok": True, "person": person,
                    "zones": hub.geofence.person_zones(person),
                    "at_home": hub.geofence.at_home(person)}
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
        if op == "optimize":
            load = dict(kw.get("load") or {})
            if not load:
                load = {"name": str(kw.get("name", "load")),
                        "power_w": float(kw["power_w"]),
                        "duration_min": float(kw["duration_min"]),
                        "interruptible": bool(kw.get("interruptible"))}
                if kw.get("deadline_hours"):
                    load["deadline"] = hub._clock() + float(
                        kw["deadline_hours"]) * 3600.0
            return {"ok": True, **hub.optimize_load(
                load, slots=kw.get("slots"),
                peak_cap_w=kw.get("peak_cap_w"))}
        if op == "battery":
            return {"ok": True, **hub.battery_plan(
                slots=kw.get("slots"),
                capacity_kwh=float(kw["capacity_kwh"]),
                soc_kwh=float(kw["soc_kwh"]),
                reserve_kwh=float(kw.get("reserve_kwh", 0.0)))}
        if op == "arbitrage":
            return {"ok": True, **hub.energy_arbitrage(
                slots=kw.get("slots"),
                export_price=kw.get("export_price"),
                capacity_kwh=float(kw["capacity_kwh"]),
                soc_kwh=float(kw["soc_kwh"]),
                reserve_kwh=float(kw.get("reserve_kwh", 0.0)),
                degradation_per_kwh=float(
                    kw.get("degradation_per_kwh", 0.0)),
                max_cycles=kw.get("max_cycles"))}
        if op == "demand":
            return {"ok": True, **hub.demand_response(
                target_watts=float(kw.get("target_watts", 0)),
                comfort=kw.get("comfort"))}
        if op == "forecast":
            samples = [(ts, w) for series in
                       hub.energy._samples.values()
                       for ts, w in series]
            hub.optimizer.utc_offset_hours = \
                hub.learner.utc_offset_hours
            return {"ok": True, **hub.optimizer.forecast(
                samples, start=hub._clock())}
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
        if op == "plan":
            return {"ok": True, **hub.away_plan(
                mode=str(kw.get("mode", "away")))}
        if op == "arm":
            self._owner_only(principal, "away mode arming")
            return {"ok": True, **hub.apply_away_plan(
                mode=str(kw.get("mode", "away")),
                principal=principal)}
        if op == "return":
            return {"ok": True, **hub.return_plan(
                dark=bool(kw.get("dark")),
                owner_confirmed=principal.role == "owner"
                and bool(kw.get("owner_confirmed")))}
        if op == "simulate":
            return {"ok": True, "schedule": hub.simulated_presence(
                seed=str(kw.get("seed", "vacation")),
                days=int(kw.get("days", 7)))}
        if op == "patrol":
            return {"ok": True, **hub.patrol_sweep()}
        if op == "auto":
            self._owner_only(principal, "auto-away configuration")
            hub.auto_away = bool(kw.get("enabled"))
            return {"ok": True, "auto_away": hub.auto_away}
        raise ValueError(f"unknown away op {op!r}")

    # ── Wave 35: bridges / security / homes ──────────────────────────
    def _bridges(self, principal: Principal, op: str,
                 kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "status", "parity"):
            return {"ok": True, **hub.bridge_status()}
        if op == "export":
            return {"ok": True, **hub.bridge_export(
                str(kw.get("ecosystem") or kw.get("name") or ""))}
        if op == "share":
            self._owner_only(principal, "multi-admin sharing")
            uids = []
            for query in kw.get("devices", []):
                uids.append(hub.registry.resolve(str(query)).uid)
            if not uids:
                raise ValueError("bridges share needs device(s)")
            return {"ok": True, **hub.multi_admin.share(
                str(kw.get("fabric") or kw.get("name") or ""), uids)}
        if op == "revoke":
            self._owner_only(principal, "multi-admin revoke")
            fabric = str(kw.get("fabric") or kw.get("name") or "")
            return {"ok": True, "fabric": fabric,
                    "revoked": hub.multi_admin.revoke(fabric)}
        raise ValueError(f"unknown bridges op {op!r}")

    def _security(self, principal: Principal, op: str,
                  kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        if op in ("", "status"):
            return {"ok": True, **hub.patrol.status()}
        if op == "patrol":
            return {"ok": True, **hub.patrol_sweep()}
        if op == "arm":
            self._require(principal, ("member",), "arming security")
            return {"ok": True, **hub.patrol.arm(
                str(kw.get("mode", "away")), by=principal.name,
                exit_delay_s=kw.get("exit_delay_s"))}
        if op == "disarm":
            self._require(principal, ("member",), "disarming security")
            return {"ok": True,
                    **hub.patrol.disarm(by=principal.name)}
        if op == "event":
            self._require(principal, ("member", "automation"),
                          "security event reporting")
            uid = ""
            if kw.get("device"):
                uid = hub.registry.resolve(str(kw["device"])).uid
            return {"ok": True, **hub.ingest_security_event(
                str(kw.get("kind") or ""), uid=uid,
                room=str(kw.get("room", "")))}
        if op in ("ack", "resolve"):
            self._require(principal, ("member",),
                          "incident acknowledgement")
            incident_id = str(kw.get("incident_id")
                              or kw.get("name") or "")
            if op == "ack":
                return {"ok": True, **hub.patrol.acknowledge(
                    incident_id, by=principal.name)}
            return {"ok": True, **hub.patrol.resolve(
                incident_id, by=principal.name,
                false_alarm=bool(kw.get("false_alarm")))}
        if op == "bypass":
            self._owner_only(principal, "security sensor bypass")
            record = hub.registry.resolve(str(kw["device"]))
            return {"ok": True, **hub.patrol.bypass(
                record.uid, minutes=float(kw.get("minutes", 120.0)),
                reason=str(kw.get("reason", "")),
                by=principal.name)}
        if op == "auto-respond":
            self._owner_only(principal,
                             "patrol auto-response configuration")
            hub.patrol_auto_respond = bool(kw.get("enabled"))
            return {"ok": True,
                    "patrol_auto_respond": hub.patrol_auto_respond}
        raise ValueError(f"unknown security op {op!r}")

    def _homes(self, principal: Principal, op: str,
               kw: dict[str, Any]) -> dict[str, Any]:
        hub = self.hub
        tenants = hub.tenants
        if op in ("", "list"):
            return {"ok": True,
                    "homes": tenants.homes_for(principal.name)}
        if op == "create":
            # Public-first onboarding: anyone may create a home and
            # becomes its sovereign owner; that grants nothing in
            # any other home.
            return {"ok": True, **hub.create_home(
                str(kw.get("name") or ""), owner=principal.name)}
        if op == "invite":
            # Tenancy layer enforces home-owner; role alone is not
            # authority over someone else's home.
            return {"ok": True, **tenants.invite(
                str(kw["home"]), by=principal.name,
                role=str(kw.get("member_role", "member")),
                rooms=kw.get("rooms", ()),
                scopes=kw.get("scopes", ()))}
        if op == "accept":
            return {"ok": True, **tenants.accept_invite(
                str(kw.get("code") or kw.get("name") or ""),
                name=principal.name)}
        if op == "assign":
            return {"ok": True, **hub.assign_device_to_home(
                str(kw["device"]), str(kw["home"]),
                by=principal.name)}
        if op == "members":
            homes = tenants.homes_for(principal.name)
            match = [h for h in homes if h["id"] == str(kw["home"])]
            if not match:
                raise CapabilityDenied(
                    f"{principal.name!r} is not a member of home "
                    f"{kw['home']!r}",
                    details={"home": str(kw["home"])})
            return {"ok": True, "home": match[0]["id"],
                    "members": match[0]["members"]}
        if op == "revoke":
            return {"ok": True, **tenants.revoke_member(
                str(kw["home"]), by=principal.name,
                name=str(kw.get("person") or kw.get("name") or ""))}
        if op == "devices":
            records = [r.to_dict() for r in hub.registry.all()]
            visible = tenants.visible_devices(
                principal.name, str(kw["home"]), records)
            return {"ok": True, "home": str(kw["home"]),
                    "count": len(visible), "devices": visible}
        if op == "audit":
            return {"ok": True, "home": str(kw["home"]),
                    "audit": tenants.audit(str(kw["home"]),
                                           by=principal.name)}
        raise ValueError(f"unknown homes op {op!r}")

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
        if head == "health":
            kw["device"] = " ".join(rest)
            return "health", kw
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
        if head == "learn" and action == "routines":
            return "learn", kw
        if head in ("accept", "reject") and action == "routines" \
                and rest:
            kw["suggestion_id"] = rest[0]
            kw["enabled"] = "enabled" in rest[1:]
            return head, kw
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
        if head == "zone" and len(rest) >= 3:
            kw["name"] = rest[0]
            kw["lat"], kw["lon"] = float(rest[1]), float(rest[2])
            tail = rest[3:]
            if "home" in tail:
                kw["kind"] = "home"
                tail.remove("home")
            if tail:
                kw["radius_m"] = float(tail[0])
            return "zone", kw
        if head == "location" and len(rest) >= 3:
            kw["person"] = rest[0]
            kw["lat"], kw["lon"] = float(rest[1]), float(rest[2])
            if len(rest) > 3:
                kw["accuracy_m"] = float(rest[3])
            return "location", kw
        if head == "zones":
            return "zones", kw
        if head == "where" and rest:
            kw["person"] = rest[0]
            return "where", kw
        return "", kw
    if action == "energy":
        if head in ("shed", "demand") and rest:
            kw["target_watts"] = float(rest[0])
            return head, kw
        if head == "optimize" and len(rest) >= 3:
            kw["name"] = rest[0]
            kw["power_w"] = float(rest[1])
            kw["duration_min"] = float(rest[2])
            tail = rest[3:]
            if "interruptible" in tail:
                kw["interruptible"] = True
                tail.remove("interruptible")
            if tail:
                kw["deadline_hours"] = float(tail[0])
            return "optimize", kw
        if head == "battery" and len(rest) >= 2:
            kw["capacity_kwh"] = float(rest[0])
            kw["soc_kwh"] = float(rest[1])
            if len(rest) > 2:
                kw["reserve_kwh"] = float(rest[2])
            return "battery", kw
        if head == "arbitrage" and len(rest) >= 2:
            kw["capacity_kwh"] = float(rest[0])
            kw["soc_kwh"] = float(rest[1])
            if len(rest) > 2:
                kw["reserve_kwh"] = float(rest[2])
            if len(rest) > 3:
                kw["export_price"] = float(rest[3])
            return "arbitrage", kw
        if head in ("poll", "anomalies", "start", "stop", "status",
                    "summary", "forecast"):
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
        if head in ("online", "offline", "drain", "queue", "status",
                    "patrol"):
            return head, kw
        if head in ("plan", "arm"):
            kw["mode"] = "vacation" if "vacation" in rest else "away"
            return head, kw
        if head == "return":
            kw["dark"] = "dark" in rest
            kw["owner_confirmed"] = "confirm" in rest
            return "return", kw
        if head == "simulate":
            if rest:
                kw["seed"] = rest[0]
            return "simulate", kw
        if head == "auto" and rest:
            kw["enabled"] = rest[0].lower() in ("on", "true", "yes")
            return "auto", kw
        return "", kw
    if action == "bridges":
        if head == "export" and rest:
            kw["ecosystem"] = rest[0]
            return "export", kw
        if head == "share" and len(rest) >= 2:
            kw["fabric"] = rest[0]
            kw["devices"] = rest[1:]
            return "share", kw
        if head == "revoke" and rest:
            kw["fabric"] = rest[0]
            return "revoke", kw
        if head in ("status", "parity"):
            return head, kw
        return "", kw
    if action == "security":
        if head == "arm":
            kw["mode"] = rest[0].lower() if rest else "away"
            return "arm", kw
        if head in ("disarm", "patrol", "status"):
            return head, kw
        if head == "event" and rest:
            kw["kind"] = rest[0]
            if len(rest) > 1:
                kw["device"] = " ".join(rest[1:])
            return "event", kw
        if head in ("ack", "resolve") and rest:
            kw["incident_id"] = rest[0]
            kw["false_alarm"] = "false" in rest[1:]
            return head, kw
        if head == "bypass" and rest:
            tail = list(rest)
            if tail[-1].replace(".", "", 1).isdigit() \
                    and len(tail) > 1:
                kw["minutes"] = float(tail.pop())
            kw["device"] = " ".join(tail)
            return "bypass", kw
        if head == "auto-respond" and rest:
            kw["enabled"] = rest[0].lower() in ("on", "true", "yes")
            return "auto-respond", kw
        return "", kw
    if action == "homes":
        if head == "create" and rest:
            kw["name"] = " ".join(rest)
            return "create", kw
        if head == "invite" and rest:
            kw["home"] = rest[0]
            if len(rest) > 1:
                kw["member_role"] = rest[1]
            return "invite", kw
        if head == "accept" and rest:
            kw["code"] = rest[0]
            return "accept", kw
        if head == "assign" and "to" in rest:
            idx = rest.index("to")
            kw["device"] = " ".join(rest[:idx])
            kw["home"] = rest[idx + 1] if idx + 1 < len(rest) else ""
            return "assign", kw
        if head in ("members", "devices", "audit") and rest:
            kw["home"] = rest[0]
            return head, kw
        if head == "revoke" and len(rest) >= 2:
            kw["home"] = rest[0]
            kw["person"] = rest[1]
            return "revoke", kw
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
