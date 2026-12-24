"""RuntimeSmarthomeMixin: PartnerRuntime command group (smart home)."""

from __future__ import annotations

from typing import Any

from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)


class RuntimeSmarthomeMixin:
    """RuntimeSmarthomeMixin for :class:`PartnerRuntime`."""

    # ── smart home: /smarthome ────────────────────────────────────────
    def _control_smarthome(self, tail: str, chat_key: str,
                           message: Any = None) -> str:
        """Smart home devices — WeMo + Z-Wave, live from any chat.

        /smarthome discover               scan for devices (SSDP)
        /smarthome list                   cached devices, no scan
        /smarthome status <device>        one device's state
        /smarthome on|off|toggle <device> control (owner-enabled only)
        /smarthome brightness <device> <0-100>
                                          dimmer brightness, percent
        /smarthome enable|disable <device>
                                          owner: allow/forbid control
        /smarthome gate                   recorded control enables
        /smarthome subscribe <device>     listen to state changes
        /smarthome unsubscribe <sid>      end one subscription
        /smarthome subscriptions          live subscriptions
        /smarthome events [sid]           recorded state-change events
        /smarthome health                 backends + gate status

        HomeHub groups (Wave 28, shared chat/CLI grammar):
        /smarthome devices [discover|room <room>|type <type>
                            |health [device]]
        /smarthome rooms [devices <room>|assign <device> to <room>]
        /smarthome scenes [run|plan|capture <name>] [--dry-run]
        /smarthome routines [run|enable|disable <name>|tick
                             |learn|accept|reject <id>]
        /smarthome presence [signal <person> home|away [source]
                             |override vacation|guest|clear
                             |motion <room>
                             |zone <name> <lat> <lon> [radius] [home]
                             |location <person> <lat> <lon> [accuracy]
                             |zones|where <person>]
        /smarthome energy [poll|anomalies|shed <watts>|start|stop
                           |optimize <name> <watts> <minutes> [hours]
                           |battery <kwh> <soc>|demand <watts>|forecast]
        /smarthome safety [audit|hazard <kind> [execute]]
        /smarthome away [online|offline|drain|queue
                         |plan|arm [vacation]|return [dark]
                         |simulate [seed]|auto on|off]
        /smarthome control <verb> <device> [confirm <token>] [inside]
        /smarthome sun [refresh] | hub | tick

        The chat lane is the owner: sovereign, never confirm-gated.
        ``/smarthome as member <name> control unlock Front Door``
        acts as that household member instead (downgrade only) —
        risky actions then return a single-use confirm token to
        resend as ``... confirm <token>``.
        """
        from ...tools.smarthome import smarthome_sync

        parts = (tail or "").split()
        if not parts:
            return self._control_smarthome_help()
        # Optional principal downgrade: `as member <name> <verb> ...`
        role, principal_name = "owner", "owner"
        if parts[0] == "as" and len(parts) >= 4 and parts[1] in (
                "member", "guest", "tenant", "automation"):
            role, principal_name = parts[1], parts[2]
            parts = parts[3:]
        verb = parts[0]
        rest = parts[1:]
        from ...tools.smarthome import HUB_ACTIONS
        if verb in HUB_ACTIONS:
            return self._smarthome_hub(verb, rest, role=role,
                                       principal_name=principal_name)
        try:
            if verb == "discover":
                result = smarthome_sync(action="discover")
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                return self._smarthome_devices_text(
                    result.get("devices", []))
            if verb == "list":
                result = smarthome_sync(action="list")
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                return self._smarthome_devices_text(
                    result.get("devices", []))
            if verb == "health":
                result = smarthome_sync(action="health")
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                lines = ["smarthome health:"]
                for backend in result.get("backends", []):
                    lines.append(
                        f"  {backend.get('backend')}: "
                        f"{backend.get('devices_known', '?')} device(s)"
                        f"{'' if backend.get('configured', True) else ' (not configured)'}")
                return "\n".join(lines)
            if verb == "gate":
                result = smarthome_sync(action="gate")
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                gate = result.get("gate", [])
                if not gate:
                    return "smarthome gate: no device has control enabled"
                lines = ["smarthome gate:"]
                for record in gate:
                    lines.append(
                        f"  {record.get('backend')} "
                        f"{record.get('device_id')}: "
                        f"{'enabled' if record.get('enabled') else 'disabled'}")
                return "\n".join(lines)
            if verb == "subscriptions":
                result = smarthome_sync(action="subscriptions")
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                subs = result.get("subscriptions", [])
                if not subs:
                    return "smarthome: no live subscriptions"
                lines = ["smarthome subscriptions:"]
                for sub in subs:
                    lines.append(
                        f"  {sub.get('sid')} — {sub.get('device_name')} "
                        f"({sub.get('events', 0)} events, "
                        f"{sub.get('renewals', 0)} renewals)")
                return "\n".join(lines)
            if verb == "events":
                sid = rest[0] if rest else None
                result = smarthome_sync(action="events", sid=sid)
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                events = result.get("events", [])
                if not events:
                    return "smarthome: no subscription events yet"
                lines = ["smarthome events:"]
                for event in events[-10:]:
                    lines.append(
                        f"  {event.get('device_id')}: "
                        f"{event.get('state')} "
                        f"({event.get('binary_state')})")
                return "\n".join(lines)
            if verb == "unsubscribe":
                if not rest:
                    return self._control_smarthome_help()
                result = smarthome_sync(action="unsubscribe", sid=rest[0])
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                return (f"smarthome: subscription {rest[0]} "
                        f"{'ended' if result.get('removed') else 'not found'}")
            if verb in ("status", "on", "off", "toggle", "subscribe",
                        "enable", "disable"):
                if not rest:
                    return self._control_smarthome_help()
                device = " ".join(rest)
                result = smarthome_sync(action=verb, device_id=device)
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                if verb == "status":
                    attrs = result.get("state", {})
                    line = (f"{result.get('device_id')}: "
                            f"{attrs.get('state', '')}")
                    if result.get("is_on") is True:
                        line += " (on)"
                    elif result.get("is_on") is False:
                        line += " (off)"
                    if attrs.get("brightness") is not None:
                        line += f" brightness {attrs['brightness']}"
                    if attrs.get("current_power_mw") is not None:
                        line += (f" {attrs['current_power_mw']} mW")
                    line += (" — control "
                             + ("enabled" if result.get("control_enabled")
                                else "off"))
                    return line
                if verb == "subscribe":
                    return (f"smarthome: subscribed to "
                            f"{result.get('device_name')} "
                            f"(sid {result.get('sid')}) — state changes "
                            f"will be recorded")
                if verb in ("enable", "disable"):
                    return (f"smarthome: control {verb}d for "
                            f"{result.get('device_id')}")
                attrs = result.get("state", {})
                return (f"{result.get('device_id')}: "
                        f"{attrs.get('state', '')}"
                        f"{' (on)' if result.get('is_on') is True else ''}"
                        f"{' (off)' if result.get('is_on') is False else ''}")
            if verb == "brightness":
                if len(rest) < 2:
                    return self._control_smarthome_help()
                try:
                    value = int(rest[-1])
                except ValueError:
                    return self._control_smarthome_help()
                device = " ".join(rest[:-1])
                result = smarthome_sync(action="brightness",
                                        device_id=device, value=value)
                if not result.get("ok"):
                    return f"smarthome: {result.get('error')}"
                return (f"{result.get('device_id')}: brightness "
                        f"{result.get('brightness', value)}%")
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_smarthome.RuntimeSmarthomeMixin._control_smarthome",
                exc)
            return f"smarthome failed: {exc}"
        return self._control_smarthome_help()

    def _smarthome_devices_text(self, devices: list[dict]) -> str:
        if not devices:
            return ("smarthome: no devices "
                    "(run /smarthome discover to scan)")
        lines = ["smarthome devices:"]
        for device in devices:
            state = device.get("state", {})
            line = (f"  {device.get('name')} "
                    f"({device.get('device_id')}) — {device.get('type')}")
            if isinstance(state, dict) and state.get("state"):
                line += f" {state['state']}"
            if device.get("control_enabled") is True:
                line += " [control enabled]"
            lines.append(line)
        return "\n".join(lines)

    def _smarthome_hub(self, verb: str, rest: list[str], *,
                       role: str, principal_name: str) -> str:
        """One HomeHub command group, formatted for chat."""
        from ...integrations.home.surface import parse_tokens
        from ...tools.smarthome import smarthome_sync

        op, kw = parse_tokens(verb, rest)
        try:
            result = smarthome_sync(
                action=verb, op=op, role=role,
                principal_name=principal_name, **kw)
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_smarthome.RuntimeSmarthomeMixin._smarthome_hub",
                exc)
            return f"smarthome {verb} failed: {exc}"
        if result.get("status") == "needs_confirmation":
            return (f"smarthome: confirmation needed: {result.get('action')} "
                    f"{result.get('uid')} — resend with "
                    f"`confirm {result.get('confirm_token')}` "
                    f"(single-use, expires in "
                    f"{result.get('confirm_expires_in_s')}s)")
        if not result.get("ok"):
            return f"smarthome: {result.get('error')}"
        return self._smarthome_hub_text(verb, result)

    def _smarthome_hub_text(self, verb: str, result: dict) -> str:
        # Wave 32 shapes first: health counts, learned suggestions,
        # geofence transitions, optimizer + away plans.
        if verb == "devices" and "counts" in result:
            lines = [f"smarthome device health: {result['devices']} "
                     f"device(s), mean score {result.get('mean_score')}, "
                     f"{result['counts']}"]
            for task in result.get("maintenance", []):
                lines.append(f"  {task['priority']}: {task['task']} "
                             f"{task['uid']} — {task['detail']}")
            return "\n".join(lines)
        if verb == "devices" and "score" in result:
            return (f"smarthome health {result.get('name')}: "
                    f"{result['score']}/100 ({result['grade']}, "
                    f"{result['status']}) "
                    f"{[d['kind'] for d in result['deductions']]}")
        if verb == "routines" and "suggestions" in result:
            if not result["suggestions"]:
                return "smarthome learned routines: no suggestions yet"
            return "smarthome learned routines:\n" + "\n".join(
                f"  [{s['id']}] {s['evidence']} "
                f"(confidence {s['confidence']})"
                for s in result["suggestions"])
        if verb == "presence" and "transitions" in result:
            return (f"smarthome location {result.get('person')}: "
                    f"mode={result.get('mode')}, "
                    f"transitions={result['transitions']}")
        if verb == "presence" and "zones" in result:
            return f"smarthome geofence: {result['zones']}"
        if verb == "energy" and "scheduled" in result:
            if not result["scheduled"]:
                return (f"smarthome energy optimize {result['load']}: "
                        f"not scheduled ({result.get('reason')})")
            return (f"smarthome energy optimize {result['load']}: "
                    f"cost {result['cost']} {result['currency']}, "
                    f"savings {result['savings']}")
        if verb == "away" and "steps" in result:
            steps = ", ".join(f"{s['verb']} {s['name']}"
                              for s in result["steps"]) or "none"
            return (f"smarthome away plan ({result.get('mode')}): "
                    f"{steps}; checklist={result.get('checklist', [])}")
        if verb == "away" and "all_verified" in result:
            return (f"smarthome away armed: "
                    f"all_verified={result['all_verified']}")
        if verb == "devices":
            devices = result.get("devices", [])
            if not devices:
                return ("smarthome: no devices in the registry "
                        "(run /smarthome devices discover)")
            lines = ["smarthome devices:"]
            for d in devices:
                line = (f"  {d.get('name')} ({d.get('uid')}) — "
                        f"{d.get('type')}")
                if d.get("room"):
                    line += f" in {d['room']}"
                if d.get("stale"):
                    line += " [stale]"
                lines.append(line)
            return "\n".join(lines)
        if verb == "rooms" and "rooms" in result:
            if not result["rooms"]:
                return "smarthome: no rooms yet (discover devices first)"
            return "smarthome rooms:\n" + "\n".join(
                f"  {r['room']}: {r['devices']} device(s)"
                for r in result["rooms"])
        if verb == "scenes" and "scenes" in result:
            names = [s["name"] for s in result["scenes"]]
            return ("smarthome scenes: " + (", ".join(names) or "none"))
        if verb == "routines" and "routines" in result:
            lines = ["smarthome routines:"]
            for r in result["routines"]:
                lines.append(
                    f"  {r['name']} ({'on' if r['enabled'] else 'off'}, "
                    f"{r['runs']} run(s))")
            if result.get("sun_times"):
                lines.append(f"  sun: {result['sun_times']}")
            return "\n".join(lines)
        if verb == "presence" and "mode" in result:
            people = ", ".join(
                f"{p['name']}={p['state']}"
                for p in result.get("people", [])) or "nobody tracked"
            return (f"smarthome presence: mode={result['mode']} "
                    f"({people}); occupied: "
                    f"{result.get('occupied_rooms', [])}")
        if verb == "energy" and "kwh" in result:
            return (f"smarthome energy: {result['kwh']} kWh, "
                    f"{result['cost']} {result['currency']}, now "
                    f"{result['current_watts']} W")
        if verb == "energy" and "sampled" in result:
            return (f"smarthome energy poll: "
                    f"{len(result['sampled'])} metered device(s), "
                    f"{result['total_watts']} W total"
                    + (f"; errors: {result['errors']}"
                       if result.get("errors") else ""))
        if verb == "safety" and "watchdogs" in result:
            alerts = result["watchdogs"]
            return ("smarthome safety: no watchdog alerts"
                    if not alerts else "smarthome safety alerts:\n"
                    + "\n".join(f"  {a['kind']} {a['uid']}"
                                 for a in alerts))
        if verb == "away" and "online" in result:
            return (f"smarthome away: "
                    f"{'online' if result['online'] else 'offline'}, "
                    f"{result.get('queue', {}).get('pending', 0)} "
                    f"queued command(s)")
        if verb == "sun":
            if not result.get("configured"):
                return f"smarthome sun: not configured — {result.get('reason')}"
            return (f"smarthome sun {result['date']}: sunrise "
                    f"{result['sunrise']}, sunset {result['sunset']}, "
                    f"solar noon {result['solar_noon']}")
        if verb == "control":
            return (f"smarthome: {result.get('action')} "
                    f"{result.get('name')} — {result.get('status')} "
                    f"{result.get('state', '')}")
        lines = [f"{k}: {v}" for k, v in result.items() if k != "ok"]
        return "\n".join(lines) if lines else "smarthome: ok"

    def _control_smarthome_help(self) -> str:
        return ("/smarthome discover | list | status <device> | "
                "on|off|toggle <device> | brightness <device> <0-100> | "
                "enable|disable <device> | gate | subscribe <device> | "
                "unsubscribe <sid> | subscriptions | events [sid] | "
                "health | devices | rooms | scenes | routines | "
                "presence | energy | safety | away | "
                "control <verb> <device> | sun | hub")
