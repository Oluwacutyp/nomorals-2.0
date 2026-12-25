"""Drivers: the leg between the department and a real host.

This wave ships **fake drivers only** — an in-memory virtual
device with apps, elements, a game world and failure injection —
plus an unbound driver that refuses by name. No real device is
controlled by this code; binding a real leg (on-device agent,
ADB, UIA, AT-SPI, AX, RDP/VNC/WebRTC stream) is deployment
state. The department is complete over the protocol, so a real
leg drops in without redesign.
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .devices import Device, DeviceKind, OSKind, Transport
from .errors import ActionError, DeviceOfflineError, DriverUnboundError
from .host import FakeHostLeg
from .inputs import (
    Action,
    Click,
    Drag,
    GamepadInput,
    KeyPress,
    Pinch,
    Scroll,
    Swipe,
    TouchTap,
    TypeText,
    Wait,
)
from .vision import Element, Frame, Rect, TextBlock

__all__ = [
    "DeviceDriver", "FakeDeviceDriver", "UnboundDriver",
    "DriverRegistry", "make_fake_device", "VirtualApp",
]


class DeviceDriver(Protocol):
    """What a real leg must implement. Screen + input + apps +
    host; games ride the same capture/perform surface."""

    def capture(self) -> Frame: ...
    def perform(self, action: Action) -> dict[str, Any]: ...
    def semantic_action(self, element_id: str, action: str,
                        value: str = "") -> dict[str, Any]: ...
    def launch_app(self, app: str) -> dict[str, Any]: ...
    def list_apps(self) -> list[dict[str, Any]]: ...
    def list_windows(self) -> list[dict[str, Any]]: ...
    def focus_window(self, window_id: str) -> dict[str, Any]: ...
    def heartbeat(self) -> dict[str, Any]: ...
    def close(self) -> None: ...


@dataclass
class VirtualApp:
    name: str
    title: str = ""
    elements: list[Element] = field(default_factory=list)
    on_click: dict[str, Callable[["FakeDeviceDriver"], None]] = \
        field(default_factory=dict)
    text: str = ""               # document/message draft body


class FakeDeviceDriver:
    """A deterministic virtual host. Clicks land on elements and
    fire their effects; typing goes to the focused field; the
    game app exposes a playable world (games.py drives it)."""

    def __init__(self, device: Device) -> None:
        self.device = device
        self.host = FakeHostLeg(device)
        self.apps: dict[str, VirtualApp] = {}
        self.foreground: str = ""
        self.pointer: tuple[int, int] = (0, 0)
        self.action_log: list[dict[str, Any]] = []
        self.fail_next: set[str] = set()
        self.online = True
        self.owner_input_pending = False
        self._seq = 0
        self.game_state: dict[str, Any] = {}

    # ---------------------------------------------------------- apps
    def install_app(self, app: VirtualApp) -> None:
        self.apps[app.name] = app
        if not self.foreground:
            self.foreground = app.name

    def list_apps(self) -> list[dict[str, Any]]:
        self._check("list_apps")
        return [{"name": a.name, "title": a.title or a.name,
                 "foreground": a.name == self.foreground}
                for a in sorted(self.apps.values(),
                                key=lambda a: a.name)]

    def launch_app(self, app: str) -> dict[str, Any]:
        self._check("launch_app")
        if app not in self.apps:
            raise ActionError(
                f"app {app!r} not installed on {self.device.id!r}",
                remedy="provision/install it first")
        self.foreground = app
        return {"launched": app, "foreground": app}

    def list_windows(self) -> list[dict[str, Any]]:
        self._check("list_windows")
        return [{"id": f"win-{a.name}", "app": a.name,
                 "title": a.title or a.name,
                 "focused": a.name == self.foreground}
                for a in self.apps.values()]

    def focus_window(self, window_id: str) -> dict[str, Any]:
        self._check("focus_window")
        for a in self.apps.values():
            if f"win-{a.name}" == window_id:
                self.foreground = a.name
                return {"focused": window_id, "app": a.name}
        raise ActionError(f"no window {window_id!r}")

    # ------------------------------------------------------- capture
    def _check(self, op: str) -> None:
        if not self.online:
            raise DeviceOfflineError(
                f"{self.device.id!r} is offline",
                remedy="wait for heartbeat / failover route")
        if op in self.fail_next:
            self.fail_next.discard(op)
            raise ActionError(f"injected driver failure in {op}",
                              remedy="re-capture / alternate route")

    def capture(self) -> Frame:
        self._check("capture")
        self._seq += 1
        app = self.apps.get(self.foreground)
        d = self.device.primary_display
        w, h = d.effective_size
        elements = tuple(copy.deepcopy(el) for el in app.elements) if app else ()
        texts = tuple(TextBlock(el.name, el.bounds)
                      for el in elements if el.name)
        return Frame(device_id=self.device.id, width=w, height=h,
                     elements=elements, text_blocks=texts,
                     display_id=d.id,
                     source="game" if self.foreground == "game"
                     else "semantic",
                     sequence=self._seq,
                     foreground_app=self.foreground)

    def heartbeat(self) -> dict[str, Any]:
        return {"device_id": self.device.id, "online": self.online,
                "ts": time.time(), "foreground": self.foreground}

    def close(self) -> None:
        self.online = False

    # -------------------------------------------------------- input
    def _element_at(self, x: int, y: int) -> Element | None:
        app = self.apps.get(self.foreground)
        if not app:
            return None
        hits = [el for el in app.elements
                if el.bounds.contains(x, y) and el.enabled]
        if not hits:
            return None
        return min(hits, key=lambda e: e.bounds.area)

    def _activate(self, el: Element) -> dict[str, Any]:
        app = self.apps[self.foreground]
        for other in app.elements:
            other.focused = other.id == el.id
        effect = app.on_click.get(el.id)
        if effect is not None:
            effect(self)
        return {"activated": el.id, "name": el.name}

    def semantic_action(self, element_id: str, action: str,
                        value: str = "") -> dict[str, Any]:
        self._check("semantic_action")
        app = self.apps.get(self.foreground)
        el = next((e for e in (app.elements if app else [])
                   if e.id == element_id), None)
        if el is None:
            raise ActionError(f"no element {element_id!r} in "
                              f"{self.foreground!r}")
        if action not in el.actions:
            raise ActionError(
                f"element {element_id!r} does not support "
                f"{action!r} (supports {list(el.actions)})")
        if action == "set_value":
            el.value = value
            if app is not None:
                app.text = value
            return {"element": element_id, "action": action,
                    "value_set": True}
        if action in ("invoke", "toggle", "select"):
            return self._activate(el)
        if action == "focus":
            for other in app.elements:  # type: ignore[union-attr]
                other.focused = other.id == el.id
            return {"focused": element_id}
        return {"element": element_id, "action": action, "ok": True}

    def perform(self, action: Action) -> dict[str, Any]:
        self._check("perform")
        self.action_log.append(action.to_dict())
        app = self.apps.get(self.foreground)
        if isinstance(action, (Click, TouchTap)):
            self.pointer = (action.x, action.y)
            el = self._element_at(action.x, action.y)
            if el is not None:
                return self._activate(el)
            return {"clicked": [action.x, action.y], "hit": None}
        if isinstance(action, TypeText):
            focused = next((e for e in (app.elements if app else [])
                            if e.focused), None)
            if focused is not None:
                focused.value += action.text
                if app is not None:
                    app.text = focused.value
                return {"typed_into": focused.id,
                        "chars": len(action.text)}
            return {"typed": len(action.text), "hit": None}
        if isinstance(action, KeyPress):
            return {"key": action.chord}
        if isinstance(action, (Drag, Swipe)):
            self.pointer = (action.x2, action.y2)
            return {"dragged": [[action.x1, action.y1],
                                [action.x2, action.y2]]}
        if isinstance(action, Scroll):
            return {"scrolled": [action.dx, action.dy]}
        if isinstance(action, Pinch):
            return {"pinch_scale": action.scale}
        if isinstance(action, GamepadInput):
            return {"gamepad": action.to_dict()}
        if isinstance(action, Wait):
            return {"waited_ms": action.ms}
        return {"ok": True, "action": action.kind}


class UnboundDriver:
    """No real leg bound: refuse by name with the leg to bind."""

    def __init__(self, device: Device) -> None:
        self.device = device
        from .host import UnboundHostLeg
        self.host = UnboundHostLeg(device)

    def __getattr__(self, name: str):
        def refuse(*args: Any, **kwargs: Any):
            raise DriverUnboundError(
                f"driver leg {name!r} unbound for "
                f"{self.device.id!r} ({self.device.kind.value}/"
                f"{self.device.os.value} via "
                f"{self.device.transport.value})",
                remedy="bind the on-device agent / ADB / UIA / "
                       "AT-SPI / AX / stream leg; deployment state")
        return refuse


class DriverRegistry:
    def __init__(self) -> None:
        self._drivers: dict[str, Any] = {}

    def bind(self, device_id: str, driver: Any) -> Any:
        self._drivers[device_id] = driver
        return driver

    def get(self, device: Device) -> Any:
        return self._drivers.get(device.id) or UnboundDriver(device)

    def bound(self, device_id: str) -> bool:
        return device_id in self._drivers


# ------------------------------------------------------------ factories

def _el(id_: str, role: str, name: str, x: int, y: int, w: int,
        h: int, app: str, actions: tuple[str, ...] = ("invoke",),
        **kw: Any) -> Element:
    return Element(id=id_, role=role, name=name,
                   bounds=Rect(x, y, w, h), app=app,
                   actions=actions, **kw)


def make_fake_device(kind: DeviceKind = DeviceKind.LAPTOP, *,
                     device_id: str = "fake-1", owner_id: str = "owner",
                     os: OSKind | None = None) -> tuple[Device,
                                                            FakeDeviceDriver]:
    """A believable fake host per kind: browser + editor + files on
    a laptop, messaging + game on a phone, services console on a
    server (virtual display), game on a workstation/console."""
    os = os or {DeviceKind.PHONE: OSKind.ANDROID,
                DeviceKind.TABLET: OSKind.ANDROID,
                DeviceKind.SERVER: OSKind.LINUX,
                DeviceKind.WORKSTATION: OSKind.WINDOWS,
                }.get(kind, OSKind.LINUX)
    transport = (Transport.ADB if os is OSKind.ANDROID
                 else Transport.LAN_AGENT)
    device = Device(id=device_id, name=f"fake {kind.value}", kind=kind,
                    os=os, owner_id=owner_id, transport=transport,
                    transports=(transport, Transport.MESH,
                                Transport.CLOUD_RELAY))
    driver = FakeDeviceDriver(device)

    editor = VirtualApp("editor", "Editor")
    editor.elements = [
        _el("doc", "textfield", "Document", 100, 100, 800, 500,
            "editor", ("focus", "set_value"), focused=True),
        _el("save", "button", "Save", 100, 40, 90, 36, "editor"),
        _el("status", "label", "Unsaved", 220, 40, 200, 36, "editor",
            ()),
    ]

    def _save(drv: FakeDeviceDriver) -> None:
        app = drv.apps["editor"]
        for el in app.elements:
            if el.id == "status":
                el.name = "Saved"
        drv.host.files["/home/devon/document.txt"] = \
            app.text.encode()
    editor.on_click["save"] = _save

    browser = VirtualApp("browser", "Browser")
    browser.elements = [
        _el("addr", "textfield", "Address", 100, 40, 700, 36,
            "browser", ("focus", "set_value")),
        _el("go", "button", "Go", 820, 40, 70, 36, "browser"),
        _el("headline", "label", "Welcome", 100, 140, 600, 60,
            "browser", ()),
    ]

    def _go(drv: FakeDeviceDriver) -> None:
        app = drv.apps["browser"]
        addr = next(e for e in app.elements if e.id == "addr")
        head = next(e for e in app.elements if e.id == "headline")
        head.name = f"Loaded {addr.value}" if addr.value else "Welcome"
    browser.on_click["go"] = _go

    messaging = VirtualApp("messaging", "Messages")
    messaging.elements = [
        _el("thread", "label", "Chat with Sam", 40, 80, 600, 60,
            "messaging", ()),
        _el("compose", "textfield", "Message", 40, 2000, 760, 90,
            "messaging", ("focus", "set_value"), focused=True),
        _el("send", "button", "Send", 830, 2000, 180, 90,
            "messaging"),
        _el("sent", "label", "", 40, 180, 600, 60, "messaging", ()),
    ]

    def _send(drv: FakeDeviceDriver) -> None:
        app = drv.apps["messaging"]
        compose = next(e for e in app.elements if e.id == "compose")
        sent = next(e for e in app.elements if e.id == "sent")
        sent.name = f"You: {compose.value}"
        compose.value = ""
    messaging.on_click["send"] = _send

    console_app = VirtualApp("console", "Services Console")
    console_app.elements = [
        _el("svc-list", "list", "Services", 60, 80, 700, 500,
            "console", ()),
        _el("restart", "button", "Restart service", 60, 620, 260, 44,
            "console"),
        _el("svc-status", "label", "web: running", 360, 620, 300, 44,
            "console", ()),
    ]

    def _restart(drv: FakeDeviceDriver) -> None:
        app = drv.apps["console"]
        for el in app.elements:
            if el.id == "svc-status":
                el.name = "web: restarted"
    console_app.on_click["restart"] = _restart

    login = VirtualApp("login", "Sign in")
    login.elements = [
        _el("user", "textfield", "Username", 200, 200, 400, 44,
            "login", ("focus", "set_value")),
        _el("pass", "textfield", "Password", 200, 270, 400, 44,
            "login", ("focus", "set_value"), secure=True),
        _el("signin", "button", "Sign in", 200, 340, 160, 44,
            "login"),
    ]

    if kind in (DeviceKind.PHONE, DeviceKind.TABLET, DeviceKind.WATCH):
        driver.install_app(messaging)
        driver.install_app(browser)
    elif kind is DeviceKind.SERVER:
        driver.install_app(console_app)
        driver.install_app(editor)
    elif kind in (DeviceKind.CONSOLE, DeviceKind.TV):
        driver.install_app(browser)
    else:
        driver.install_app(editor)
        driver.install_app(browser)
        driver.install_app(login)
    return device, driver
