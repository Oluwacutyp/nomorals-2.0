"""HomeHub — the composed home department (Wave 27).

One facade over the audit-gap layers, so surfaces (chat, CLI, away
app) call one API instead of seven modules:

    discover_all()  every backend -> unified registry (dedupe/routes)
    control()       resolve -> safety interlock -> owner gate ->
                    best route -> backend; identical local/remote,
                    queued with TTL+idempotency when offline
    scene/routine   local engine, executed through control()
    presence/energy/safety/bridges/away status as data

Invariants preserved from earlier waves: reads open, control gated
per device by the owner, refusals are named and happen *before* any
transport use, and the owner is never denied by an interlock.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ...core.errors import CapabilityDenied
from .arbitrage import EnergyArbitrage, MarketSlot
from .away import Command, CommandQueue, StateSync
from .bridges import MultiAdmin, export_devices, parity_report
from .matter_ha import (
    FakeHATransport,
    FakeMatterTransport,
    HomeAssistantBridgeBackend,
    MatterBridgeBackend,
)
from .patrol import SecurityPatrol
from .tenants import HomeTenancy
from .contract import HomeBackend
from .energy import EnergyLedger
from .energy_opt import DeferrableLoad, EnergyOptimizer, Slot
from .energy_poll import EnergyPoller
from .errors import ControlNotEnabledError
from .gate import ControlGate
from .geofence import AwayPlanner, GeofenceEngine, LocationFix, Zone
from .health import DeviceHealthMonitor
from .learning import ObservedAction, RoutineLearner
from .presence import PresenceTracker
from .registry import DeviceRegistry
from .safety import InterlockEngine, Principal
from .scenes import RoutineEngine
from .sun import SunTimesProvider, provider_from_env

__all__ = ["HomeHub"]


class HomeHub:
    def __init__(self, backends: dict[str, HomeBackend] | None = None, *,
                 gate: ControlGate | None = None,
                 registry: DeviceRegistry | None = None,
                 clock: Any = None,
                 sun_provider: SunTimesProvider | None = None,
                 energy_interval_s: float = 60.0) -> None:
        self._clock = clock or time.time
        self.gate = gate or ControlGate()
        self.backends: dict[str, HomeBackend] = dict(backends or {})
        self.registry = registry or DeviceRegistry(clock=self._clock)
        self.presence = PresenceTracker(clock=self._clock)
        self.energy = EnergyLedger(clock=self._clock)
        self.safety = InterlockEngine(clock=self._clock)
        self.routines = RoutineEngine(clock=self._clock)
        self.queue = CommandQueue(clock=self._clock)
        self.sync = StateSync(origin="hub")
        self.multi_admin = MultiAdmin(clock=self._clock)
        self.online = True
        #: Wave 32 departments: geofence/away, energy optimization,
        #: device health, routine learning.  ``auto_away`` is owner
        #: opt-in: a confirmed last-person departure only *arms* the
        #: away plan when the owner turned that on.
        self.geofence = GeofenceEngine(clock=self._clock)
        self.away_planner = AwayPlanner()
        self.auto_away = False
        self.optimizer = EnergyOptimizer()
        self.health = DeviceHealthMonitor(clock=self._clock)
        self.learner = RoutineLearner(clock=self._clock)
        #: Wave 35 departments: away security patrol, energy
        #: arbitrage, multi-home tenancy.  ``patrol_auto_respond``
        #: is owner opt-in: confirmed-intrusion/hazard plans execute
        #: through gated control only when the owner enabled it;
        #: plans are data either way and never unlock anything.
        self.patrol = SecurityPatrol(clock=self._clock)
        self.patrol_auto_respond = False
        self.arbitrage = EnergyArbitrage()
        self.tenants = HomeTenancy(clock=self._clock)
        #: Sun-times feed (Wave 28): explicit provider wins, else the
        #: owner's NM_HOME_LATITUDE/LONGITUDE env, else None — a named
        #: absence, never a guessed location.
        self.sun_provider = (sun_provider
                             if sun_provider is not None
                             else provider_from_env())
        self._sun_feed_date: date | None = None
        self.energy_poller = EnergyPoller(
            self, interval_s=energy_interval_s, clock=self._clock)
        if self.sun_provider is not None:
            self.refresh_sun_times()
            offset = self.sun_provider.utc_offset_hours
            self.learner.utc_offset_hours = offset
            self.optimizer.utc_offset_hours = offset

    def add_backend(self, backend: HomeBackend) -> None:
        self.backends[backend.name] = backend

    # ── discovery ────────────────────────────────────────────────────
    def discover_all(self, *, now: float | None = None) -> dict[str, Any]:
        """Ingest every backend; one backend failing degrades to a
        named error entry, the rest still land.  All failing raises
        the first error — an empty home is never fabricated."""
        now = self._clock() if now is None else now
        report: dict[str, Any] = {"backends": {}, "errors": {}}
        first_error: Exception | None = None
        for name, backend in self.backends.items():
            try:
                devices = backend.discover()
            except Exception as exc:
                report["errors"][name] = f"{type(exc).__name__}: {exc}"
                first_error = first_error or exc
                continue
            report["backends"][name] = self.registry.ingest(
                devices, now=now)
        if self.backends and len(report["errors"]) == len(self.backends):
            raise first_error  # type: ignore[misc]
        report["registry"] = self.registry.status(now=now)
        return report

    # ── control (local/remote parity) ────────────────────────────────
    def control(self, query: str, action: str, *,
                principal: Principal | None = None,
                origin: str = "local",
                confirm_token: str = "",
                preauthorized: bool = False,
                idempotency_key: str = "",
                queue_if_offline: bool = True,
                now: float | None = None,
                **params: Any) -> dict[str, Any]:
        principal = principal or Principal("owner", "owner")
        now = self._clock() if now is None else now
        record = self.registry.resolve(query)
        # Wave 35 tenancy: an assigned device demands membership of
        # its home (cross-home roles count for nothing).  Unassigned
        # devices keep the legacy single-home behaviour.
        tenancy = self.tenants.authorize(
            principal, uid=record.uid, device_type=record.device_type,
            room=record.room, action=action, now=now)
        if tenancy["decision"] == "deny":
            raise CapabilityDenied(
                f"{principal.name} may not {action} {record.name}: "
                f"{tenancy['reason']}",
                details={"uid": record.uid, "action": action,
                         "home": tenancy["home"],
                         "reason": tenancy["reason"]})
        if tenancy.get("scopes"):
            # Owner-granted membership scopes feed the interlocks:
            # a scoped tenant confirms, an unscoped one was denied
            # above.  Scopes only ever come from the home owner.
            principal = Principal(
                principal.name, principal.role,
                principal.scopes | frozenset(tenancy["scopes"]))
        decision = self.safety.evaluate(
            principal, uid=record.uid, device_type=record.device_type,
            action=action, mode=self.presence.mode(now=now),
            params=params, confirm_token=confirm_token,
            preauthorized=preauthorized, now=now)
        if decision["decision"] == "deny":
            raise CapabilityDenied(
                f"{principal.name} ({principal.role}) may not "
                f"{action} {record.name}: {decision['reason']}",
                details={"uid": record.uid, "action": action,
                         "reason": decision["reason"]})
        if decision["decision"] == "confirm":
            return {"status": "needs_confirmation", "uid": record.uid,
                    "action": action, **decision}
        if not self.online and queue_if_offline:
            queued = self.queue.enqueue(Command(
                target=record.uid, action=action, params=params,
                principal=principal.name, origin=origin,
                idempotency_key=idempotency_key), now=now)
            return {"status": "queued", "uid": record.uid,
                    "action": action, "origin": origin, **queued}
        return self._execute(record.uid, action, params,
                             principal=principal, origin=origin)

    def _execute(self, uid: str, action: str, params: dict[str, Any], *,
                 principal: Principal, origin: str) -> dict[str, Any]:
        record = self.registry.resolve(uid)
        route = record.best_route(enabled=self.gate.is_enabled)
        if route is None:
            raise ControlNotEnabledError(backend="", device_id=uid,
                                         action=action)
        backend = self.backends.get(route.backend)
        if backend is None:
            raise CapabilityDenied(
                f"route backend {route.backend!r} not attached to hub",
                details={"uid": uid, "backend": route.backend})
        # Backend.control re-checks the gate on its seam; if the best
        # route is not owner-enabled it refuses before transport.
        try:
            result = backend.control(route.device_id, action, **params)
        except Exception as exc:
            self.health.observe(uid, now=self._clock(), available=False,
                                error=f"{type(exc).__name__}: {exc}")
            raise
        record.state.update(result.get("state", {}))
        record.last_seen = self._clock()
        self.sync.set(uid, record.state)
        self.health.observe(uid, now=record.last_seen, available=True)
        # Wave 32 learning: manual actions only — the learner itself
        # refuses automation sources, so routines cannot teach it.
        self.learner.observe(ObservedAction(
            at=record.last_seen, target=uid, verb=action,
            params=dict(params), source=principal.role,
            mode=self.presence.mode()))
        return {"status": "ok", "uid": uid, "name": record.name,
                "action": action, "origin": origin,
                "principal": principal.name,
                "route": {"backend": route.backend,
                          "device_id": route.device_id,
                          "local": route.local},
                "state": result.get("state", {})}

    def drain_queue(self, *, now: float | None = None) -> dict[str, Any]:
        """Reconnect: run queued away commands (expired ones drop)."""
        def run(cmd: Command) -> dict[str, Any]:
            return self._execute(
                cmd.target, cmd.action, cmd.params,
                principal=Principal(cmd.principal, "owner"),
                origin=cmd.origin)
        return self.queue.drain(run, now=now)

    # ── scenes / routines / hazards ──────────────────────────────────
    def _controller(self, *, preauthorized: bool = False):
        def run(target: str, verb: str,
                params: dict[str, Any]) -> dict[str, Any]:
            return self.control(
                target, verb,
                principal=Principal("routine", "automation"),
                preauthorized=preauthorized, **params)
        return run

    def run_scene(self, name: str, **kw: Any) -> dict[str, Any]:
        return self.routines.run_scene(name, self._controller(), **kw)

    def run_routine(self, name: str, *, dry_run: bool = False
                    ) -> dict[str, Any]:
        """Run one routine's actions now (manual trigger), through
        the gated control path with only that routine's own owner
        pre-authorization."""
        routine = self.routines.routines.get(name.lower())
        if routine is None:
            raise KeyError(f"no routine {name!r}; "
                           f"known: {sorted(self.routines.routines)}")
        from .scenes import Scene
        scene = Scene(name=routine.name, actions=routine.actions)
        result = scene.apply(
            self._controller(preauthorized=routine.preauthorized),
            dry_run=dry_run)
        if not dry_run:
            routine.last_run = self._clock()
            routine.run_count += 1
        return {"routine": routine.name, **result}

    def fire(self, event: dict[str, Any], **kw: Any) -> list[dict]:
        local = self._local_now(self._clock())
        context = {"mode": self.presence.mode(),
                   "hour": local.hour + local.minute / 60.0,
                   "states": {r.uid: r.state
                              for r in self.registry.all()}}
        context.update(kw.pop("context", {}))
        # Pre-authorization is per routine: each routine gets its
        # own controller carrying only its own owner pre-authorization.
        return self.routines.fire(
            event, context=context,
            controller_factory=lambda r: self._controller(
                preauthorized=r.preauthorized), **kw)

    def hazard(self, kind: str, *, execute: bool = False) -> dict:
        """Hazard plan; executes only when asked (owner/automation
        policy decides), through the same gated control path."""
        plan = self.safety.hazard_plan(kind)
        out: dict[str, Any] = {"hazard": kind, "plan": plan,
                               "executed": []}
        if execute:
            for step in plan:
                if "target_type" not in step:
                    out["executed"].append({**step, "status": "notify"})
                    continue
                for record in self.registry.by_type(step["target_type"]):
                    try:
                        res = self.control(
                            record.uid, step["action"],
                            principal=Principal("hazard", "automation"),
                            preauthorized=True,
                            **step.get("params", {}))
                        out["executed"].append(
                            {"uid": record.uid, **res})
                    except Exception as exc:
                        out["executed"].append(
                            {"uid": record.uid, "status": "error",
                             "error": f"{type(exc).__name__}: {exc}"})
        return out

    # ── sun feed / energy ingest / tick (Wave 28) ────────────────────
    def _local_now(self, now: float) -> datetime:
        """Wall-clock at the home: provider offset when configured,
        else the host's local zone."""
        if self.sun_provider is not None:
            tz = timezone(timedelta(
                hours=self.sun_provider.utc_offset_hours))
            return datetime.fromtimestamp(now, tz=tz)
        return datetime.fromtimestamp(now).astimezone()

    def refresh_sun_times(self, day: date | None = None
                          ) -> dict[str, Any]:
        """Feed today's NOAA sun times into the routine engine.
        Unconfigured → named absence, engine feed left empty."""
        if self.sun_provider is None:
            return {"configured": False,
                    "reason": "set NM_HOME_LATITUDE and "
                              "NM_HOME_LONGITUDE for sun routines"}
        day = day or self._local_now(self._clock()).date()
        times = self.sun_provider.for_date(day)
        self.routines.sun_times = {
            k: times[k] for k in ("sunrise", "sunset") if times[k]}
        self._sun_feed_date = day
        return {"configured": True, **times}

    def sun_status(self) -> dict[str, Any]:
        if self.sun_provider is None:
            return {"configured": False,
                    "reason": "set NM_HOME_LATITUDE and "
                              "NM_HOME_LONGITUDE for sun routines"}
        today = self._local_now(self._clock()).date()
        if self._sun_feed_date != today:
            self.refresh_sun_times(today)
        return {"configured": True,
                **self.sun_provider.for_date(today),
                "engine_feed": dict(self.routines.sun_times)}

    def poll_energy(self, **kw: Any) -> dict[str, Any]:
        """One energy ingest sweep into the ledger."""
        return self.energy_poller.poll_once(**kw)

    def tick(self, *, now: float | None = None) -> dict[str, Any]:
        """One heartbeat: refresh the sun feed on date change, apply
        presence silence transitions (firing presence routines), and
        fire time/sun routines for the current local minute.  The
        partner/CLI surfaces call this; a scheduler may call it every
        minute.  Deterministic under an injected clock."""
        now = self._clock() if now is None else now
        local = self._local_now(now)
        sun = None
        if self.sun_provider is not None \
                and self._sun_feed_date != local.date():
            sun = self.refresh_sun_times(local.date())
        transitions = self.presence.tick(now=now)
        fired: list[dict[str, Any]] = []
        for event in transitions:
            fired.extend(self.fire(
                {"kind": "presence",
                 "event": "arrive" if event["to"] == "home" else "depart",
                 "person": event["person"]}, now=now))
        fired.extend(self.fire(
            {"kind": "time", "at": local.strftime("%H:%M"),
             "weekday": local.weekday()}, now=now))
        health = self.device_health(now=now)
        patrol_tick = self.patrol.tick(now=now)
        if patrol_tick.get("expired_entry") \
                and self.patrol_auto_respond:
            patrol_tick["response"] = self._execute_patrol_plan(
                patrol_tick["expired_entry"]["plan"])
        expired_members = self.tenants.sweep_expired(now=now)
        return {"at": now, "local_time": local.strftime("%H:%M"),
                "security_patrol": patrol_tick,
                "expired_memberships": expired_members,
                "mode": self.presence.mode(now=now),
                "sun_refreshed": sun is not None,
                "presence_transitions": transitions,
                "routines_fired": fired,
                "device_health": {"counts": health["counts"],
                                  "maintenance": health["maintenance"]},
                "learned_suggestions": len(self.learned_suggestions())}

    # ── Wave 32: geofence / away / optimize / health / learning ─────
    def _records(self, now: float | None = None) -> list[dict[str, Any]]:
        now = self._clock() if now is None else now
        return [r.to_dict(now=now) for r in self.registry.all()]

    def add_zone(self, name: str, lat: float, lon: float, **kw: Any
                 ) -> dict[str, Any]:
        zone = self.geofence.add_zone(Zone(name=name, lat=lat, lon=lon,
                                           **kw))
        return zone.to_dict()

    def ingest_location(self, person: str, lat: float, lon: float, *,
                        accuracy_m: float = 25.0,
                        at: float = 0.0, source: str = "phone",
                        now: float | None = None) -> dict[str, Any]:
        """One location fix → geofence transitions → presence fusion.

        Confirmed home-zone enter/exit feeds the Wave 27 presence
        tracker as a strong ``geofence`` signal and fires presence
        routines; ``approaching`` is reported (return preparation)
        but never unlocks anything.  When the last person departs
        and the owner opted into ``auto_away``, the away plan arms
        through the gated control path."""
        now = self._clock() if now is None else now
        result = self.geofence.ingest(
            LocationFix(person, lat, lon, accuracy_m, at, source),
            now=now)
        fired: list[dict[str, Any]] = []
        armed = None
        for event in result.get("transitions", []):
            if event.get("zone_kind") != "home" \
                    or event.get("kind") != "geofence":
                continue
            arriving = event["to"] == "enter"
            self.presence.signal(person, home=arriving,
                                 source="geofence", now=now)
            fired.extend(self.fire(
                {"kind": "presence",
                 "event": "arrive" if arriving else "depart",
                 "person": person}, now=now))
            if not arriving and self.auto_away \
                    and self.presence.mode(now=now) == "away":
                armed = self.apply_away_plan()
        return {**result, "mode": self.presence.mode(now=now),
                "routines_fired": fired, "auto_away": armed}

    def away_plan(self, *, mode: str = "away",
                  now: float | None = None) -> dict[str, Any]:
        return self.away_planner.away_plan(self._records(now), mode=mode)

    def apply_away_plan(self, *, mode: str = "away",
                        principal: Principal | None = None
                        ) -> dict[str, Any]:
        """Execute the away plan through gated control, then verify
        post-state from the registry — partial failure is reported
        per step, never hidden behind one boolean."""
        plan = self.away_plan(mode=mode)
        executed = []
        for step in plan["steps"]:
            try:
                res = self.control(
                    step["uid"], step["verb"],
                    principal=principal or Principal("away", "automation"),
                    preauthorized=True, **step["params"])
                executed.append({**step, "status": res.get("status"),
                                 "result": res})
            except Exception as exc:
                executed.append({**step, "status": "error",
                                 "error": f"{type(exc).__name__}: {exc}"})
        verify = []
        for step in plan["steps"]:
            record = self.registry.resolve(step["uid"])
            state = record.state
            ok = {"lock": state.get("locked") is True,
                  "close": state.get("open") is False,
                  "turn_off": state.get("on") is False,
                  "set_temperature": state.get("temperature")
                  == step["params"].get("temperature"),
                  "snapshot": True}.get(step["verb"], True)
            verify.append({"uid": step["uid"], "verb": step["verb"],
                           "verified": bool(ok)})
        return {"mode": mode, "plan": plan, "executed": executed,
                "verify": verify,
                "all_verified": all(v["verified"] for v in verify)}

    def return_plan(self, *, dark: bool = False,
                    owner_confirmed: bool = False) -> dict[str, Any]:
        return self.away_planner.return_plan(
            self._records(), dark=dark,
            owner_confirmed=owner_confirmed)

    def simulated_presence(self, **kw: Any) -> list[dict[str, Any]]:
        return self.away_planner.simulated_presence(self._records(), **kw)

    def _optimizer_slots(self, slots: list[dict[str, Any]] | None,
                         hours: float) -> list[Slot]:
        if slots:
            return [Slot(**s) if isinstance(s, dict) else s
                    for s in slots]
        self.optimizer.tariffs = self.energy.tariffs
        self.optimizer.currency = self.energy.currency
        return self.optimizer.slots_from_tariffs(
            self._clock(), hours=hours)

    def optimize_load(self, load: dict[str, Any] | DeferrableLoad, *,
                      slots: list[dict[str, Any]] | None = None,
                      hours: float = 24.0,
                      peak_cap_w: float | None = None) -> dict[str, Any]:
        spec = load if isinstance(load, DeferrableLoad) \
            else DeferrableLoad(**load)
        return self.optimizer.schedule_load(
            spec, self._optimizer_slots(slots, hours),
            peak_cap_w=peak_cap_w)

    def optimize_loads(self, loads: list[Any], *,
                       slots: list[dict[str, Any]] | None = None,
                       hours: float = 24.0,
                       peak_cap_w: float | None = None) -> dict[str, Any]:
        specs = [item if isinstance(item, DeferrableLoad)
                 else DeferrableLoad(**item) for item in loads]
        return self.optimizer.schedule_many(
            specs, self._optimizer_slots(slots, hours),
            peak_cap_w=peak_cap_w)

    def battery_plan(self, *, slots: list[dict[str, Any]] | None = None,
                     hours: float = 24.0, **kw: Any) -> dict[str, Any]:
        return self.optimizer.battery_plan(
            self._optimizer_slots(slots, hours), **kw)

    def demand_response(self, *, target_watts: float,
                        comfort: dict[str, float] | None = None
                        ) -> dict[str, Any]:
        """Shed plan from live metered loads + registry criticality."""
        devices = []
        for record in self.registry.all():
            watts = self.energy.latest_watts(record.uid)
            if watts is None:
                continue
            devices.append({
                "uid": record.uid, "watts": watts, "room": record.room,
                "critical": AwayPlanner._critical(record.to_dict()),
                "comfort_cost": (comfort or {}).get(record.uid, 1.0)})
        return self.optimizer.demand_response(
            devices, target_watts=target_watts)

    def device_health(self, query: str = "", *,
                      now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        records = self._records(now)
        self.health.observe_records(records, now=now)
        if query:
            record = self.registry.resolve(query)
            return self.health.assess(record.to_dict(now=now), now=now)
        return self.health.fleet(records, now=now)

    def learned_suggestions(self) -> list[dict[str, Any]]:
        return self.learner.suggestions(now=self._clock())

    # ── Wave 35: bridges / patrol / arbitrage / tenancy ─────────────
    def attach_matter_bridge(self, transport: FakeMatterTransport
                             ) -> MatterBridgeBackend:
        """Attach a Matter fabric (fake transport) as a backend and
        discover its nodes into the unified registry."""
        backend = MatterBridgeBackend(transport, gate=self.gate)
        self.add_backend(backend)
        self.discover_all()
        return backend

    def attach_ha_bridge(self, transport: FakeHATransport
                         ) -> HomeAssistantBridgeBackend:
        """Attach a Home Assistant instance (fake transport) as a
        backend and discover its entities into the registry."""
        backend = HomeAssistantBridgeBackend(transport, gate=self.gate)
        self.add_backend(backend)
        self.discover_all()
        return backend

    def bridge_status(self) -> dict[str, Any]:
        records = self._records()
        return {"backends": sorted(self.backends),
                "parity": parity_report(records),
                "multi_admin": self.multi_admin.status()}

    def bridge_export(self, ecosystem: str) -> dict[str, Any]:
        return export_devices(self._records(), ecosystem)

    def _execute_patrol_plan(self, plan: list[dict[str, Any]]
                             ) -> list[dict[str, Any]]:
        """Execute a patrol response plan through gated control.
        Lights/snapshots/siren only — a plan step can never unlock
        or open, whatever it claims."""
        executed = []
        verb_by_action = {"lights_on": ("light", "turn_on"),
                          "snapshot": ("camera", "snapshot"),
                          "siren": ("siren", "turn_on")}
        for step in plan:
            action = step.get("action", "")
            if action == "notify":
                executed.append({**step, "status": "notify"})
                continue
            target = verb_by_action.get(action)
            if target is None:
                executed.append({**step, "status": "skipped",
                                 "reason": "not an executable "
                                           "patrol action"})
                continue
            dtype, verb = target
            for record in self.registry.by_type(dtype):
                try:
                    res = self.control(
                        record.uid, verb,
                        principal=Principal("patrol", "automation"),
                        preauthorized=True)
                    executed.append({"uid": record.uid, **step,
                                     "status": res.get("status")})
                except Exception as exc:
                    executed.append(
                        {"uid": record.uid, **step, "status": "error",
                         "error": f"{type(exc).__name__}: {exc}"})
        return executed

    def ingest_security_event(self, kind: str, *, uid: str = "",
                              room: str = "",
                              execute: bool | None = None,
                              now: float | None = None
                              ) -> dict[str, Any]:
        """One sensor event -> patrol classification; confirmed
        intrusion/hazard plans execute only under owner opt-in
        (``patrol_auto_respond``) or an explicit ``execute=True``."""
        if uid and not room:
            try:
                room = self.registry.resolve(uid).room
            except Exception:
                pass
        result = self.patrol.ingest_event(kind, uid=uid, room=room,
                                          now=now)
        should = self.patrol_auto_respond if execute is None \
            else execute
        if should and result["verdict"] in ("intrusion", "hazard"):
            result["response"] = self._execute_patrol_plan(
                result["plan"])
        return result

    def patrol_sweep(self, *, now: float | None = None
                     ) -> dict[str, Any]:
        return self.patrol.patrol_sweep(self._records(now), now=now)

    def energy_arbitrage(self, *, slots: list[dict[str, Any]] | None
                         = None, hours: float = 24.0,
                         export_price: float | None = None,
                         export_ratio: float = 0.5,
                         **kw: Any) -> dict[str, Any]:
        """Arbitrage plan over market slots; without explicit slots,
        tariff slots are converted with the export price/ratio."""
        if slots:
            market = [MarketSlot(**s) if isinstance(s, dict) else s
                      for s in slots]
        else:
            market = [MarketSlot.from_slot(
                slot, export_price=export_price,
                export_ratio=export_ratio)
                for slot in self._optimizer_slots(None, hours)]
        self.arbitrage.currency = self.energy.currency
        return self.arbitrage.plan(market, **kw)

    def create_home(self, name: str, *, owner: str,
                    **kw: Any) -> dict[str, Any]:
        return self.tenants.create_home(name, owner=owner, **kw)

    def assign_device_to_home(self, query: str, home_id: str, *,
                              by: str) -> dict[str, Any]:
        record = self.registry.resolve(query)
        return self.tenants.assign_device(record.uid, home_id, by=by)

    # ── status as data ───────────────────────────────────────────────
    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        records = [r.to_dict(now=now) for r in self.registry.all()]
        return {
            "online": self.online,
            "backends": sorted(self.backends),
            "registry": self.registry.status(now=now),
            "presence": self.presence.status(now=now),
            "energy": self.energy.summary(end=now),
            "scenes_routines": self.routines.status(),
            "queue": self.queue.status(),
            "watchdogs": self.safety.watchdogs(
                records, mode=self.presence.mode(now=now), now=now),
            "sun": self.sun_status(),
            "energy_poll": self.energy_poller.status(),
            "ecosystem_parity": parity_report(records),
            "audit_tail": self.safety.audit[-10:],
            "geofence": self.geofence.status(),
            "auto_away": self.auto_away,
            "away_plan": self.away_plan(now=now),
            "device_health": self.device_health(now=now),
            "learning": self.learner.status(now=now),
            "security": self.patrol.status(now=now),
            "tenancy": {"homes": len(self.tenants.status(now=now)
                                     ["homes"]),
                        "assigned_devices":
                            self.tenants.status(now=now)
                            ["assigned_devices"]},
            "bridges": self.bridge_status(),
        }
