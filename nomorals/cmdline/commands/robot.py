"""``nm robot`` — the robot daemon, live from the terminal.

Thin CLI over the ``robot`` brain tool: the same robots the tool
drives, from the terminal. Driving a robot with no hardware
attached drives its model and says so — the status always names
whether the pose is simulated.

Wave 215: delegates to ``robot_query`` — the same composed organ
the brain tool, ``/robot`` chat verb and ``/v1/devon/robot``
endpoint drive — legacy shapes and exit codes kept, plus the
paged plain-words reads (home/actions/errors).
"""
from __future__ import annotations

__all__ = [
    "_cmd_robot",
]

import argparse
import json
import sys
from typing import Any


def _out(args: argparse.Namespace, obj: Any) -> int:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, default=str))
        return 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            print(f"{key}: {value}")
    elif isinstance(obj, list):
        for item in obj:
            print(item)
    else:
        print(obj)
    return 0


def _status_text(status: dict[str, Any]) -> str:
    pose = status.get("pose", {})
    motors = status.get("motors", {})
    lines = [
        f"robot {status.get('name')}: "
        f"{'running' if status.get('running') else 'stopped'} — "
        f"backend {status.get('backend')} "
        f"({'simulated' if status.get('simulated') else 'hardware'})",
        f"  pose x={pose.get('x', 0):.2f} y={pose.get('y', 0):.2f} "
        f"heading={pose.get('heading_deg', 0):.1f}°",
        f"  motors m1={motors.get('m1')} m2={motors.get('m2')} "
        f"(written: {'yes' if status.get('motors_written') else 'no'})",
        f"  battery: {status.get('battery')}",
        f"  map: {status.get('map', {})}",
    ]
    return "\n".join(lines)


def _cmd_robot(args: argparse.Namespace, context: Any) -> int:
    """Route `nm robot` subcommands."""
    from ...tools.robot import robot_query

    action = args.robot_action
    if not isinstance(action, str):
        print("unknown robot action", file=sys.stderr)
        return 2
    robot = (getattr(args, "robot", "") or "")
    if not isinstance(robot, str):
        print("robot name must be a string", file=sys.stderr)
        return 2
    robot = robot.strip() or "default"
    kwargs: dict[str, Any] = {"context": context, "limit": 100}
    try:
        if action in ("home", "actions", "errors"):
            arg = getattr(args, "robot_arg", None)
            if arg:
                kwargs["query"] = str(arg)
        elif action in ("list", "served"):
            pass
        elif action == "drive":
            # A bare number in the robot slot is seconds, not a name:
            # `nm robot drive 100 100 2` means two seconds, not a
            # robot called "2".
            robot_arg = (getattr(args, "robot", "") or "").strip()
            seconds = getattr(args, "seconds", None)
            if seconds is None and robot_arg:
                try:
                    seconds = float(robot_arg)
                    robot_arg = ""
                except ValueError:
                    pass
            kwargs.update(name=robot_arg or robot, m1=args.left,
                          m2=getattr(args, "right", None),
                          seconds=seconds)
        elif action in ("scan", "localize"):
            kwargs["name"] = robot
            if getattr(args, "ranges", None):
                kwargs["ranges"] = json.loads(args.ranges)
            if getattr(args, "source", None):
                kwargs["source"] = args.source
            if getattr(args, "session", None):
                kwargs["session"] = args.session
            if getattr(args, "depths", None):
                kwargs["depths"] = json.loads(args.depths)
            if getattr(args, "fov", None) is not None:
                kwargs["fov"] = args.fov
            if getattr(args, "max_range", None) is not None:
                kwargs["max_range"] = args.max_range
            if getattr(args, "beams", None) is not None:
                kwargs["beams"] = args.beams
        elif action == "map":
            kwargs.update(name=robot,
                          width=getattr(args, "width", 80))
        elif action == "plan":
            kwargs.update(name=robot,
                          steps=json.loads(args.steps))
        elif action == "serve":
            kwargs.update(
                name=robot,
                host=getattr(args, "host", "127.0.0.1") or "",
                port=getattr(args, "port", 0))
        elif action == "blink":
            kwargs.update(name=robot,
                          l1=getattr(args, "l1", 1),
                          l2=getattr(args, "l2", 0))
        elif action == "attach":
            kwargs.update(name=robot, kind=args.kind,
                          device=getattr(args, "port", "") or "",
                          baud=getattr(args, "baud", 9600))
        elif action == "export":
            kwargs.update(name=robot, output=args.output)
        elif action == "tick":
            kwargs.update(name=robot, dt=getattr(args, "dt", None))
        elif action in ("create", "status", "stop", "start",
                        "unserve", "battery", "detach", "drop"):
            kwargs["name"] = robot
        else:
            print(f"unknown robot action {action!r}",
                  file=sys.stderr)
            return 2
        result = robot_query(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 — the CLI reports, never traces
        print(f"robot {action} failed: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
        if result.get("ok"):
            return 0
        return 2 if result.get("error_kind") == "bad_input" else 1
    if not result.get("ok"):
        print(result.get("reply") or f"{action} failed",
              file=sys.stderr)
        return 2 if result.get("error_kind") == "bad_input" else 1
    if action == "list":
        for entry in result.get("robots", []):
            print(_status_text(entry))
        if not result.get("robots"):
            print(result.get("reply"))
        return 0
    if action in ("create", "status", "drive"):
        print(_status_text(result))
        return 0
    if action == "map":
        print(result.get("ascii", ""))
        print(f"cells={result.get('cells')} observed="
              f"{result.get('observed')} occupied="
              f"{result.get('occupied')} free={result.get('free')}")
        return 0
    print(result.get("reply") or "robot: ok")
    return 0
