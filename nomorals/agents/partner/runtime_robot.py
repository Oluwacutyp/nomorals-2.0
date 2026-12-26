"""RuntimeRobotMixin: PartnerRuntime command group (robot daemon)."""

from __future__ import annotations

import json
from typing import Any

from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)


class RuntimeRobotMixin:
    """RuntimeRobotMixin for :class:`PartnerRuntime`."""

    # ── robot daemon: /robot ───────────────────────────────────────
    def _control_robot(self, tail: str, chat_key: str,
                       message: Any = None) -> str:
        """Robot daemon — drive a robot, map where it is, find it again.

        /robot list                        robots now
        /robot create [name]               make a robot
        /robot status [name]               one robot's state + pose
        /robot drive <left> [right] [seconds] [name]
                                           mogo (-100..100 each)
        /robot stop [name]                 stop the motors + plan
        /robot start [name]                start the 20 Hz tick loop
        /robot tick [name]                 one manual step
        /robot scan <ranges-json> [name]   fold a scan into the map
        /robot scan cloudcam [session] [name]
                                           scan from a cloudcam session
        /robot map [name]                  counts + ascii map
        /robot localize <ranges-json> [name]
                                           re-find the robot in its map
        /robot plan <steps-json> [name]    scripted drive (loop running)
        /robot serve [name]                loopback TCP control
        /robot unserve [name]              stop serving
        /robot served                      servers running now
        /robot blink [l1] [l2] [name]      LEDs
        /robot battery [name]              attached hardware's battery
        /robot attach loopback|serial <port> [name]
                                           attach hardware
        /robot detach [name]               drop the hardware
        /robot drop [name]                 forget the robot
        /robot export <dir> [name]         map.pgm + map.json + map.txt
        /robot home | actions | errors     paged plain-words reads

        Wave 215: delegates to robot_query — the same composed
        organ the brain tool, CLI and endpoint drive — legacy
        chat shapes kept.
        """
        from ...tools.robot import robot_query

        parts = (tail or "").split()
        if not parts:
            return self._control_robot_help()
        verb = parts[0].lower()
        rest = parts[1:]
        try:
            kwargs: dict[str, Any] = {"limit": 100}
            if verb in ("list", "served", "home"):
                if rest:
                    return self._control_robot_help()
            elif verb in ("actions", "errors"):
                if len(rest) > 1:
                    return self._control_robot_help()
                if rest:
                    kwargs["query"] = rest[0]
            elif verb in ("create", "status", "stop", "start",
                          "tick", "map", "serve", "unserve",
                          "battery", "detach", "drop"):
                if len(rest) > 1:
                    return self._control_robot_help()
                kwargs["name"] = rest[0] if rest else "default"
            elif verb == "drive":
                if not rest or len(rest) > 4:
                    return self._control_robot_help()
                try:
                    left = int(rest[0])
                    right = int(rest[1]) if len(rest) > 1 else left
                    seconds = (float(rest[2])
                               if len(rest) > 2 else None)
                except ValueError:
                    return self._control_robot_help()
                kwargs.update(
                    name=rest[3] if len(rest) > 3 else "default",
                    m1=left, m2=right, seconds=seconds)
            elif verb in ("scan", "localize"):
                if not rest or len(rest) > 3:
                    return self._control_robot_help()
                if rest[0] == "cloudcam":
                    kwargs["source"] = "cloudcam"
                    if len(rest) > 1:
                        kwargs["session"] = rest[1]
                    kwargs["name"] = (rest[2] if len(rest) > 2
                                      else "default")
                else:
                    if len(rest) > 2:
                        return self._control_robot_help()
                    try:
                        kwargs["ranges"] = json.loads(rest[0])
                    except (ValueError, TypeError):
                        return self._control_robot_help()
                    kwargs["name"] = (rest[1] if len(rest) > 1
                                      else "default")
            elif verb == "plan":
                if not rest or len(rest) > 2:
                    return self._control_robot_help()
                try:
                    kwargs["steps"] = json.loads(rest[0])
                except (ValueError, TypeError):
                    return self._control_robot_help()
                kwargs["name"] = (rest[1] if len(rest) > 1
                                  else "default")
            elif verb == "blink":
                if len(rest) > 3:
                    return self._control_robot_help()
                try:
                    kwargs["l1"] = int(rest[0]) if rest else 1
                    kwargs["l2"] = (int(rest[1])
                                    if len(rest) > 1 else 0)
                except ValueError:
                    return self._control_robot_help()
                kwargs["name"] = (rest[2] if len(rest) > 2
                                  else "default")
            elif verb == "attach":
                if not rest or len(rest) > 3:
                    return self._control_robot_help()
                kwargs["kind"] = rest[0]
                if rest[0].lower() == "loopback":
                    if len(rest) > 2:
                        return self._control_robot_help()
                    kwargs["name"] = (rest[1] if len(rest) > 1
                                      else "default")
                else:
                    kwargs["device"] = (rest[1]
                                        if len(rest) > 1 else "")
                    kwargs["name"] = (rest[2] if len(rest) > 2
                                      else "default")
            elif verb == "export":
                if not rest or len(rest) > 2:
                    return self._control_robot_help()
                kwargs["output"] = rest[0]
                kwargs["name"] = (rest[1] if len(rest) > 1
                                  else "default")
            else:
                return self._control_robot_help()
            result = robot_query(verb, **kwargs)
            if not result.get("ok"):
                return f"robot: {result.get('error') or 'failed'}"
            name = kwargs.get("name", "default")
            if verb == "list":
                robots = result.get("robots", [])
                if not robots:
                    return result.get("reply") or "robot: no robots"
                lines = ["robot robots:"]
                for entry in robots:
                    pose = entry.get("pose", {})
                    lines.append(
                        f"  {entry.get('name')}: "
                        f"{'running' if entry.get('running') else 'stopped'} — "
                        f"backend {entry.get('backend')} "
                        f"({'simulated' if entry.get('simulated') else 'hardware'}) — "
                        f"pose x={pose.get('x', 0):.2f} y={pose.get('y', 0):.2f} "
                        f"heading={pose.get('heading_deg', 0):.1f}°")
                return "\n".join(lines)
            if verb == "served":
                servers = result.get("robots", [])
                if not servers:
                    return "robot: no robots served"
                lines = ["robot served:"]
                for server in servers:
                    lines.append(f"  {server.get('name')} — "
                                 f"port {server.get('port')}")
                return "\n".join(lines)
            if verb in ("create", "status", "drive", "tick"):
                return self._robot_status_text(result)
            if verb == "stop":
                return f"robot: {name} stopped"
            if verb == "start":
                return f"robot: {name} tick loop running"
            if verb == "detach":
                return (f"robot: {name} hardware detached "
                        "(simulated now)")
            if verb == "drop":
                return f"robot: {name} dropped"
            if verb == "scan":
                return (f"robot: {name} scan folded in — "
                        f"{result.get('hits')} hits, "
                        f"{result.get('free')} free cells, "
                        f"{result.get('hit')} occupied")
            if verb == "localize":
                pose = result.get("pose", {})
                return (f"robot: {name} localized — "
                        f"x={pose.get('x', 0):.2f} "
                        f"y={pose.get('y', 0):.2f} "
                        f"heading={pose.get('heading_deg', 0):.1f}° "
                        f"(score {result.get('score', 0):.1f})")
            if verb == "map":
                return (f"robot: {name} map — "
                        f"{result.get('observed')} observed cells, "
                        f"{result.get('occupied')} occupied, "
                        f"{result.get('free')} free\n"
                        f"{result.get('ascii', '')}")
            if verb == "plan":
                return (f"robot: {name} plan queued — "
                        f"{result.get('plan', {}).get('steps')} steps")
            if verb == "serve":
                return (f"robot: {name} serving control on "
                        f"127.0.0.1:{result.get('port')}")
            if verb == "unserve":
                return f"robot: {name} stopped serving"
            if verb == "blink":
                return (f"robot: {name} LEDs l1={kwargs['l1']} "
                        f"l2={kwargs['l2']}")
            if verb == "battery":
                return f"robot: {name} battery {result.get('battery')}%"
            if verb == "attach":
                return (f"robot: {name} attached "
                        f"({result.get('backend')}) — firmware "
                        f"{result.get('firmware')}, battery "
                        f"{result.get('battery')}%")
            if verb == "export":
                output = kwargs["output"].rstrip("/")
                return (f"robot: {name} map exported — "
                        f"{output}/map.pgm, {output}/map.json")
            return result.get("reply") or "robot: ok"
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure("robot.robot", exc)
            _log.exception("robot command failed: %s", exc)
            return f"robot: failed ({exc})"

    def _control_robot_help(self) -> str:
        return (
            "robot — robot daemon:\n"
            "/robot list | create [name] | status [name]\n"
            "/robot drive <left> [right] [seconds] [name]\n"
            "/robot stop | start | tick [name]\n"
            "/robot scan <ranges-json> | scan cloudcam [session]\n"
            "/robot map | localize <ranges-json> [name]\n"
            "/robot plan <steps-json> [name]\n"
            "/robot serve | unserve | served [name]\n"
            "/robot blink [l1] [l2] | battery [name]\n"
            "/robot attach loopback|serial <port> | detach [name]\n"
            "/robot drop [name] | export <dir> [name]\n"
            "/robot home | actions | errors")

    def _robot_status_text(self, status: dict[str, Any]) -> str:
        pose = status.get("pose", {})
        motors = status.get("motors", {})
        return (
            f"robot {status.get('name')}: "
            f"{'running' if status.get('running') else 'stopped'} — "
            f"backend {status.get('backend')} "
            f"({'simulated' if status.get('simulated') else 'hardware'})\n"
            f"  pose x={pose.get('x', 0):.2f} y={pose.get('y', 0):.2f} "
            f"heading={pose.get('heading_deg', 0):.1f}°\n"
            f"  motors m1={motors.get('m1')} m2={motors.get('m2')} "
            f"(written: {'yes' if status.get('motors_written') else 'no'})\n"
            f"  battery: {status.get('battery')}\n"
            f"  map: {status.get('map', {})}")
