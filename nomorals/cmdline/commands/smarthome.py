"""``nm smarthome`` — the home surface, live from the terminal.

Thin CLI over the ``smarthome`` brain tool: the same devices the
tool discovers, from the terminal. Discovery and reads are open;
control stays off per device until the owner enables it
(``nm smarthome enable``) — the gate lives in the backends' control
seam, so a refused control never reaches a device.

Wave 28 adds the HomeHub command groups — ``devices | rooms |
scenes | routines | presence | energy | safety | away | control |
sun | hub | tick`` — sharing the chat grammar.  Wave 32 deepens the
same groups: ``devices health``, ``presence zone|location|where``,
``energy optimize|battery|demand|forecast``, ``away plan|arm|return|
simulate|auto``, ``routines learn|accept|reject``.
(``integrations.home.surface.parse_tokens``): e.g.
``nm smarthome scenes run movie night``,
``nm smarthome control unlock "Front Door"`` (owner: immediate;
``--as member`` demonstrates the confirm-token flow:
``... control unlock "Front Door" confirm <token>``).
``register_hub_subparsers`` below is the parser wiring for the
integrator to call from ``cmdline/parser.py``'s smarthome builder.
"""

from __future__ import annotations

__all__ = [
    "_cmd_smarthome",
    "register_hub_subparsers",
    "HUB_ACTIONS",
]

import argparse
import asyncio
import json
import sys
from typing import Any

from ...tools.smarthome import HUB_ACTIONS, smarthome


def _out(args: argparse.Namespace, obj: Any) -> int:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2))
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


def _devices_text(devices: list[dict[str, Any]]) -> str:
    if not devices:
        return "no devices (run `nm smarthome discover` to scan)"
    lines = []
    for device in devices:
        state = device.get("state", {})
        on = state.get("on")
        state_text = ""
        if isinstance(state, dict) and state:
            state_text = f" — {state.get('state', '')}" if state.get(
                "state") else ""
            if on is True:
                state_text += " (on)"
            elif on is False:
                state_text += " (off)"
        enabled = device.get("control_enabled")
        gate = ""
        if enabled is True:
            gate = " [control enabled]"
        elif enabled is False:
            gate = " [control off]"
        lines.append(
            f"{device.get('name')} ({device.get('device_id')}) — "
            f"{device.get('type')}{state_text}{gate}")
    return "\n".join(lines)


def _cmd_smarthome(args: argparse.Namespace, context: Any) -> int:
    """Route `nm smarthome` subcommands."""
    action = args.smarthome_action
    device = (getattr(args, "device", "") or "").strip()
    try:
        if action == "discover":
            result = asyncio.run(smarthome(action="discover"))
            if not result.get("ok"):
                print(f"discover failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            print(_devices_text(result.get("devices", [])))
            return 0
        if action == "list":
            result = asyncio.run(smarthome(action="list"))
            if not result.get("ok"):
                print(f"list failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            print(_devices_text(result.get("devices", [])))
            return 0
        if action == "health":
            return _out(args, asyncio.run(smarthome(action="health")))
        if action == "gate":
            return _out(args, asyncio.run(smarthome(action="gate")))
        if action == "subscriptions":
            return _out(args, asyncio.run(
                smarthome(action="subscriptions")))
        if action == "events":
            sid = (getattr(args, "sid", "") or "").strip() or None
            return _out(args, asyncio.run(
                smarthome(action="events", sid=sid)))
        if action == "unsubscribe":
            sid = (getattr(args, "sid", "") or "").strip()
            if not sid:
                print("unsubscribe needs --sid SID", file=sys.stderr)
                return 2
            return _out(args, asyncio.run(
                smarthome(action="unsubscribe", sid=sid)))
        if action in ("status", "on", "off", "toggle", "subscribe",
                      "enable", "disable"):
            if not device:
                print(f"{action} needs --device ID|NAME",
                      file=sys.stderr)
                return 2
            result = asyncio.run(smarthome(action=action, device_id=device))
            if not result.get("ok"):
                print(f"{action} failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            return _out(args, result)
        if action == "brightness":
            if not device:
                print("brightness needs --device ID|NAME",
                      file=sys.stderr)
                return 2
            value = getattr(args, "value", None)
            if value is None:
                print("brightness needs --value 0-100", file=sys.stderr)
                return 2
            result = asyncio.run(smarthome(
                action="brightness", device_id=device, value=value))
            if not result.get("ok"):
                print(f"brightness failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            return _out(args, result)
        if action in HUB_ACTIONS:
            return _cmd_hub(args, action)
        print(f"unknown smarthome action {action!r}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — CLI prints, never traces
        print(f"smarthome {action} failed: {exc}", file=sys.stderr)
        return 1


def register_hub_subparsers(smarthome_sub: Any) -> None:
    """Parser wiring for the Wave 28 hub command groups.

    Called by ``cmdline/parser.py``'s smarthome builder (integrator
    lane); each group takes free ``rest`` tokens in the shared
    chat/CLI grammar plus ``--as ROLE`` to act as a non-owner
    principal (confirm-token flow) and ``--name`` for the principal.
    """
    for action in HUB_ACTIONS:
        sub = smarthome_sub.add_parser(
            action, help=f"home hub: {action} (see docs/WAVE28_HOME.md)")
        sub.add_argument("rest", nargs="*", default=[],
                         help="sub-verb and arguments, chat grammar")
        sub.add_argument("--as", dest="role", default="owner",
                         choices=["owner", "member", "guest",
                                  "tenant", "automation"],
                         help="principal role (default owner)")
        sub.add_argument("--name", dest="principal_name", default="",
                         help="principal name")


def _cmd_hub(args: argparse.Namespace, action: str) -> int:
    """Route one HomeHub command group through the brain tool."""
    from ...integrations.home.surface import parse_tokens

    rest = list(getattr(args, "rest", []) or [])
    # Explicit flags, when a parser provides them, win over tokens.
    op, kw = parse_tokens(action, rest)
    if getattr(args, "op", ""):
        op = args.op
    for attr in ("name", "room", "device", "kind", "mode", "person"):
        value = getattr(args, attr, "")
        if value:
            kw[attr] = value
    if getattr(args, "confirm_token", ""):
        kw["confirm_token"] = args.confirm_token
    if getattr(args, "dry_run", False):
        kw["dry_run"] = True
    role = getattr(args, "role", "") or "owner"
    result = asyncio.run(smarthome(
        action=action, op=op, role=role,
        principal_name=getattr(args, "principal_name", "") or role,
        **kw))
    if not result.get("ok") and result.get("status") != \
            "needs_confirmation":
        print(f"{action} failed: {result.get('error')}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        return _out(args, result)
    print(_hub_text(action, result))
    return 0


def _hub_text(action: str, result: dict[str, Any]) -> str:
    """Human rendering of hub results; --json carries the full data."""
    if result.get("status") == "needs_confirmation":
        return (f"confirmation needed: {result.get('action')} "
                f"{result.get('uid')} — rerun with "
                f"`confirm {result.get('confirm_token')}` "
                f"(expires in {result.get('confirm_expires_in_s')}s)")
    if action == "devices" and "counts" in result:  # Wave 32 health
        lines = [f"device health: {result['devices']} device(s), "
                 f"mean score {result.get('mean_score')}, "
                 f"{result['counts']}"]
        lines += [f"  {t['priority']}: {t['task']} {t['uid']} — "
                  f"{t['detail']}" for t in result.get("maintenance", [])]
        return "\n".join(lines)
    if action == "devices" and "score" in result:
        return (f"health {result.get('name')}: {result['score']}/100 "
                f"({result['grade']}, {result['status']}) "
                f"{[d['kind'] for d in result['deductions']]}")
    if action == "routines" and "suggestions" in result:
        if not result["suggestions"]:
            return "learned routines: no suggestions yet"
        return "learned routines:\n" + "\n".join(
            f"  [{s['id']}] {s['evidence']} "
            f"(confidence {s['confidence']})"
            for s in result["suggestions"])
    if action == "away" and "steps" in result:
        steps = ", ".join(f"{s['verb']} {s['name']}"
                          for s in result["steps"]) or "none"
        return (f"away plan ({result.get('mode')}): {steps}; "
                f"checklist={result.get('checklist', [])}")
    if action == "away" and "all_verified" in result:
        return f"away armed: all_verified={result['all_verified']}"
    if action == "devices":
        return _devices_text([
            {**d, "device_id": d.get("uid")} for d in
            result.get("devices", [])]) or "no devices"
    if action == "rooms" and "rooms" in result:
        if not result["rooms"]:
            return "no rooms yet (discover devices first)"
        return "\n".join(
            f"{r['room']}: {r['devices']} device(s) {r['types']}"
            for r in result["rooms"])
    if action == "energy" and "kwh" in result:
        return (f"energy: {result['kwh']} kWh, {result['cost']} "
                f"{result['currency']}, now "
                f"{result['current_watts']} W across "
                f"{len(result.get('devices', {}))} metered device(s)")
    if action == "presence" and "mode" in result:
        people = ", ".join(
            f"{p['name']}={p['state']}"
            for p in result.get("people", [])) or "nobody tracked"
        return (f"presence: mode={result['mode']} ({people}); "
                f"occupied: {result.get('occupied_rooms', [])}")
    if action == "sun":
        if not result.get("configured"):
            return f"sun: not configured — {result.get('reason')}"
        return (f"sun {result['date']}: sunrise {result['sunrise']}, "
                f"sunset {result['sunset']}, solar noon "
                f"{result['solar_noon']}")
    if action == "away" and "online" in result:
        queue = result.get("queue", {})
        return (f"away: {'online' if result['online'] else 'offline'}"
                f", {queue.get('pending', 0)} queued command(s)")
    if action == "safety" and "watchdogs" in result:
        alerts = result["watchdogs"]
        return ("safety: no watchdog alerts" if not alerts else
                "safety alerts:\n" + "\n".join(
                    f"  {a['kind']} {a['uid']}" for a in alerts))
    lines = [f"{key}: {value}" for key, value in result.items()
             if key != "ok"]
    return "\n".join(lines) if lines else "ok"
