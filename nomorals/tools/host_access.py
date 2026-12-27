"""The ``host_access`` brain tool: the host OS, reached directly.

A thin surface over :mod:`nomorals.os.host_access` — processes,
host services, clipboard, notifications, volume, brightness,
display, system settings, camera and mic. Every capability reports
available/unavailable with the reason; nothing is faked.

Host services here are the *operating system's* services (systemd /
Windows SCM / launchd). Devon's own in-process services
(browser/model/bridge/queue) are the ``devon_os`` tool — a different
surface for a different thing.

Service start/stop/restart, clipboard write, volume/brightness set,
notify, settings-open, camera and mic are host-mutating actions, so
the tool carries ``EXEC_SHELL`` like the ``computer`` tool; reads
(processes, service list, clipboard read, volume/brightness get)
ride the same tool because the brain calls one surface.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..os import host_access as _host

__all__ = ["register", "host_access", "host_access_sync"]

_ACTIONS = ("status", "processes", "services", "service", "clipboard",
            "notify", "volume", "brightness", "display", "settings",
            "camera", "mic")


def host_access(action: str = "status", name: Any = None,
                limit: Any = None, sort: Any = None,
                verb: Any = None, service_action: Any = None,
                text: Any = None, title: Any = None,
                body: Any = None, level: Any = None,
                target: Any = None, path: Any = None,
                device: Any = None, width: Any = None,
                height: Any = None, seconds: Any = None,
                **kwargs: Any) -> dict[str, Any]:
    """The host-access family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown host_access action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    if action == "status":
        return _host.capabilities()
    if action == "processes":
        return _host.list_processes(
            name=name or None,
            limit=int(limit or 0),
            sort=str(sort or "cpu"))
    if action == "services":
        return _host.list_host_services(name=name or None)
    if action == "service":
        return _host.host_service(str(name or ""),
                                  str(verb
                                      or service_action
                                      or "status"))
    if action == "clipboard":
        verb = str(verb or "read").lower()
        if verb == "write":
            return _host.clipboard_write(str(text or ""))
        if verb == "read":
            return _host.clipboard_read()
        raise ValueError("clipboard needs verb=read|write")
    if action == "notify":
        return _host.notify(str(title or "Devon"),
                            str(body or ""))
    if action == "volume":
        verb = str(verb or "get").lower()
        if verb == "get":
            return _host.volume_get()
        if verb == "set":
            return _host.volume_set(int(kwargs.get("level", 50)))
        if verb in ("mute", "unmute"):
            return _host.volume_mute(verb == "mute")
        raise ValueError("volume needs verb=get|set|mute|unmute")
    if action == "brightness":
        verb = str(verb or "get").lower()
        if verb == "get":
            return _host.brightness_get()
        if verb == "set":
            return _host.brightness_set(int(kwargs.get("level", 50)))
        raise ValueError("brightness needs verb=get|set")
    if action == "display":
        return _host.display_info()
    if action == "settings":
        return _host.open_settings(str(target or ""))
    if action == "camera":
        out = str(path or "") or str(
            Path.home() / ".nomorals" / "camera-frame.jpg")
        return _host.capture_camera_image(
            out, device=int(device or 0),
            width=int(width or 1280),
            height=int(height or 720))
    # mic
    out = str(path or "") or str(
        Path.home() / ".nomorals" / "mic-recording.wav")
    return _host.record_microphone(
        out, seconds=float(seconds or 5.0))


def host_access_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return host_access(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the host-access family to a registry."""
    @registry.register(
        "host_access",
        description=(
            "The host machine itself, reached directly: running "
            "processes (find the PID before killing it), host OS "
            "services (systemd / Windows SCM / launchd — NOT Devon's "
            "own in-process services, those are devon_os), clipboard "
            "read/write, OS notifications, speaker volume, display "
            "brightness, display info, system-settings shortcuts, "
            "live camera frame capture and mic recording. Every "
            "capability reports available/unavailable with the reason "
            "— nothing is faked. Actions: status=<capability table>; "
            "processes=<params {name, limit (0=unlimited), sort "
            "cpu|mem|pid|name}>; services=<params {name}>; service=<"
            "params {name, verb start|stop|restart|status}>; "
            "clipboard=<params {verb read|write, text}>; notify=<"
            "params {title, body}>; volume=<params {verb get|set|"
            "mute|unmute, level 0-100}>; brightness=<params {verb "
            "get|set, level 0-100}>; display; settings=<params "
            "{target wifi|bluetooth|sound|display|network|privacy|"
            "about}>; camera=<params {path, device, width, height}>; "
            "mic=<params {path, seconds}>."
        ),
        capability=Capability.EXEC_SHELL,
    )
    def host_access_tool(action: str = "status", name: Any = None,
                         limit: Any = None, sort: Any = None,
                         verb: Any = None,
                         service_action: Any = None,
                         text: Any = None, title: Any = None,
                         body: Any = None, level: Any = None,
                         target: Any = None, path: Any = None,
                         device: Any = None, width: Any = None,
                         height: Any = None,
                         seconds: Any = None) -> dict[str, Any]:
        return host_access(
            action, name=name, limit=limit, sort=sort, verb=verb,
            service_action=service_action, text=text, title=title,
            body=body, level=level, target=target, path=path,
            device=device, width=width, height=height,
            seconds=seconds)
