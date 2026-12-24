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
from .away import Command, CommandQueue, StateSync
from .bridges import MultiAdmin, parity_report
from .contract import HomeBackend
from .energy import EnergyLedger
from .energy_poll import EnergyPoller
from .errors import ControlNotEnabledError
from .gate import ControlGate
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
        result = backend.control(route.device_id, action, **params)
        record.state.update(result.get("state", {}))
        record.last_seen = self._clock()
        self.sync.set(uid, record.state)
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
        return {"at": now, "local_time": local.strftime("%H:%M"),
                "mode": self.presence.mode(now=now),
                "sun_refreshed": sun is not None,
                "presence_transitions": transitions,
                "routines_fired": fired}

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
        }
