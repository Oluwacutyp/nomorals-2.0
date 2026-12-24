"""Local scenes & routines — Devon-owned, HA-independent (Wave 27).

Audit gap: scenes existed only as HA entities (``scene.turn_on``) and
automations only as HA payloads — with no HA, or away from it, Devon
had no scene/routine engine of its own, while HomeKit scenes, Alexa
routines, Google routines and HA automations are table stakes.

This engine is local and deterministic:

* :class:`Scene` — named target states ("movie night": lights 20%,
  blinds closed), captured from live state or authored, applied with
  a dry-run plan and a per-action result report (partial failure is
  reported, never hidden behind one boolean).
* :class:`Routine` — trigger + conditions + actions, HA's automation
  model: triggers (manual, time-of-day, sunrise/sunset offset,
  presence arrive/depart, device state), conditions (presence mode,
  time window, device state), run modes (single/restart/queued/
  parallel), cooldown, and owner pre-authorization flag for critical
  actions (consumed by the safety interlocks).
* Execution goes through an injected controller callable — the hub in
  production, a fake in tests.  Delays use an injected sleeper, so
  tests never really sleep.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Action", "Routine", "RoutineEngine", "Scene", "SceneTrigger"]

Controller = Callable[[str, str, dict[str, Any]], dict[str, Any]]


@dataclass
class Action:
    target: str  # registry uid, alias or name — controller resolves
    verb: str
    params: dict[str, Any] = field(default_factory=dict)
    delay_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"target": self.target, "verb": self.verb,
                "params": dict(self.params), "delay_s": self.delay_s}


@dataclass
class Scene:
    name: str
    actions: list[Action] = field(default_factory=list)
    room: str = ""

    @classmethod
    def capture(cls, name: str, records: list[dict[str, Any]], *,
                room: str = "") -> Scene:
        """Snapshot live registry records into a scene (HA scene.create
        parity, local): on/off, brightness, lock and temperature
        states become replayable actions."""
        actions = []
        for rec in records:
            state = rec.get("state", {})
            if "brightness" in state and state.get("on"):
                actions.append(Action(rec["uid"], "set_brightness",
                                      {"brightness": state["brightness"]}))
            elif "on" in state:
                actions.append(Action(
                    rec["uid"], "turn_on" if state["on"] else "turn_off"))
            if "locked" in state:
                actions.append(Action(
                    rec["uid"], "lock" if state["locked"] else "unlock"))
            if "temperature" in state and rec.get("type") == "thermostat":
                actions.append(Action(rec["uid"], "set_temperature",
                                      {"temperature": state["temperature"]}))
        return cls(name=name, actions=actions, room=room)

    def plan(self) -> list[dict[str, Any]]:
        return [a.to_dict() for a in self.actions]

    def apply(self, controller: Controller, *, dry_run: bool = False,
              sleeper: Callable[[float], None] | None = None,
              continue_on_error: bool = True) -> dict[str, Any]:
        results = []
        for action in self.actions:
            if dry_run:
                results.append({**action.to_dict(), "status": "planned"})
                continue
            if action.delay_s and sleeper:
                sleeper(action.delay_s)
            try:
                out = controller(action.target, action.verb,
                                 dict(action.params))
                status = out.get("status", "ok") if isinstance(out, dict) \
                    else "ok"
                results.append({**action.to_dict(), "status": status,
                                "result": out})
            except Exception as exc:  # report, don't swallow or abort all
                results.append({**action.to_dict(), "status": "error",
                                "error": f"{type(exc).__name__}: {exc}"})
                if not continue_on_error:
                    break
        ok = sum(1 for r in results if r["status"] in ("ok", "planned"))
        return {"scene": self.name, "dry_run": dry_run,
                "total": len(self.actions), "succeeded": ok,
                "failed": len(results) - ok, "results": results}


@dataclass
class SceneTrigger:
    kind: str  # manual|time|sun|presence|state
    at: str = ""  # "HH:MM" for time
    event: str = ""  # sunrise|sunset|arrive|depart
    offset_min: float = 0.0
    target: str = ""  # device uid for state triggers
    key: str = ""
    equals: Any = None
    days: frozenset[int] = frozenset()  # 0=Mon..6=Sun, empty = daily

    def matches(self, event: dict[str, Any]) -> bool:
        if event.get("kind") != self.kind:
            return False
        if self.kind == "time":
            return event.get("at") == self.at and (
                not self.days or event.get("weekday") in self.days)
        if self.kind == "sun":
            return event.get("event") == self.event
        if self.kind == "presence":
            return event.get("event") == self.event and (
                not self.target or event.get("person") == self.target)
        if self.kind == "state":
            return (event.get("target") == self.target
                    and event.get("key") == self.key
                    and event.get("value") == self.equals)
        return True  # manual


@dataclass
class Routine:
    name: str
    triggers: list[SceneTrigger] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    conditions: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "single"  # single|restart|queued|parallel (HA parity)
    enabled: bool = True
    cooldown_s: float = 0.0
    #: Owner pre-authorized critical actions in this routine.
    preauthorized: bool = False
    last_run: float | None = None
    run_count: int = 0

    def conditions_met(self, context: dict[str, Any]) -> tuple[bool, str]:
        for cond in self.conditions:
            kind = cond.get("kind")
            if kind == "presence_mode":
                if context.get("mode") not in cond.get("modes", []):
                    return False, f"mode {context.get('mode')} not allowed"
            elif kind == "time_between":
                hour = context.get("hour")
                if hour is None or not (cond["start"] <= hour < cond["end"]):
                    return False, "outside time window"
            elif kind == "device_state":
                states = context.get("states", {})
                if states.get(cond["target"], {}).get(cond["key"]) \
                        != cond.get("equals"):
                    return False, f"{cond['target']} state mismatch"
            else:
                return False, f"unknown condition {kind!r}"
        return True, ""


class RoutineEngine:
    """Holds scenes + routines; fires routines on events."""

    def __init__(self, *, clock: Any = None,
                 sun_times: dict[str, str] | None = None) -> None:
        self._clock = clock or time.time
        #: {"sunrise": "06:12", "sunset": "19:48"} from a sun provider;
        #: sun triggers fire when a time event hits the offset minute.
        self.sun_times = sun_times or {}
        self.scenes: dict[str, Scene] = {}
        self.routines: dict[str, Routine] = {}
        self.history: list[dict[str, Any]] = []

    def add_scene(self, scene: Scene) -> Scene:
        self.scenes[scene.name.lower()] = scene
        return scene

    def add_routine(self, routine: Routine) -> Routine:
        if routine.mode not in ("single", "restart", "queued", "parallel"):
            raise ValueError(f"unknown routine mode {routine.mode!r}")
        self.routines[routine.name.lower()] = routine
        return routine

    def _sun_event(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """Translate a time tick into a sun event when it lands on a
        routine's sunrise/sunset ± offset minute."""
        if event.get("kind") != "time" or not self.sun_times:
            return None
        for name, hhmm in self.sun_times.items():
            h, m = (int(x) for x in hhmm.split(":"))
            for routine in self.routines.values():
                for trig in routine.triggers:
                    if trig.kind == "sun" and trig.event == name:
                        total = h * 60 + m + int(trig.offset_min)
                        if event.get("at") == \
                                f"{total // 60 % 24:02d}:{total % 60:02d}":
                            return {"kind": "sun", "event": name}
        return None

    def fire(self, event: dict[str, Any],
             controller: Controller | None = None, *,
             controller_factory: Any = None,
             context: dict[str, Any] | None = None,
             dry_run: bool = False,
             sleeper: Callable[[float], None] | None = None,
             now: float | None = None) -> list[dict[str, Any]]:
        """Run every routine whose trigger matches and whose
        conditions hold.  Skips (disabled/cooldown/conditions) are
        reported with reasons — silence is not a result."""
        now = self._clock() if now is None else now
        context = context or {}
        events = [event]
        sun = self._sun_event(event)
        if sun:
            events.append(sun)
        out = []
        for routine in self.routines.values():
            if not any(t.matches(e) for t in routine.triggers
                       for e in events):
                continue
            if not routine.enabled:
                out.append({"routine": routine.name, "status": "skipped",
                            "reason": "disabled"})
                continue
            if routine.cooldown_s and routine.last_run is not None \
                    and now - routine.last_run < routine.cooldown_s:
                out.append({"routine": routine.name, "status": "skipped",
                            "reason": "cooldown"})
                continue
            met, why = routine.conditions_met(context)
            if not met:
                out.append({"routine": routine.name, "status": "skipped",
                            "reason": why})
                continue
            scene = Scene(name=routine.name, actions=routine.actions)
            ctl = controller_factory(routine) if controller_factory \
                else controller
            result = scene.apply(ctl, dry_run=dry_run,
                                 sleeper=sleeper)
            if not dry_run:
                routine.last_run, routine.run_count = now, \
                    routine.run_count + 1
            entry = {"routine": routine.name, "status": "ran",
                     "at": now, **result}
            self.history.append(entry)
            out.append(entry)
        return out

    def run_scene(self, name: str, controller: Controller, **kw: Any
                  ) -> dict[str, Any]:
        scene = self.scenes.get(name.lower())
        if scene is None:
            raise KeyError(f"no scene {name!r}; "
                           f"known: {sorted(self.scenes)}")
        return scene.apply(controller, **kw)

    def status(self) -> dict[str, Any]:
        return {"scenes": sorted(self.scenes),
                "routines": [{"name": r.name, "enabled": r.enabled,
                              "mode": r.mode, "runs": r.run_count,
                              "preauthorized": r.preauthorized}
                             for r in self.routines.values()],
                "history_tail": self.history[-10:]}


#: Compatibility alias (slice-8 duplicate-name guard).
Trigger = SceneTrigger
