"""Devices Devon can take over: laptop, workstation, server, phone,
tablet, desktop, VM, console, TV, embedded — anything with a screen
or anything that can grow a virtual one.

Two laws live here:

* **Capability invariant.** Every enrolled device exposes the *same*
  capability set. A phone has no mouse, a headless server has no
  display, a TV has no keyboard — so the missing native route is
  *synthesised* (touch emulation, virtual display, on-screen
  keyboard, gamepad mapping, relay), never dropped. Profile and
  hardware change routes and widths, never capability.
* **Profile-aware sizing.** Lanes, frame rate, frame width, batch
  size and perception budget scale with the environment profile
  (``nomorals.core.profile`` envelopes) and the device kind. The
  weakest device still gets a working lane plus an owner-reserve
  lane that never queues behind background work. Speed comes from
  architecture, not from designing capability down.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Optional

from .errors import UnknownDeviceError

__all__ = [
    "DeviceKind", "OSKind", "Transport", "Display", "Device",
    "DeviceRegistry", "CAPABILITIES", "capability_plan",
    "Sizing", "sizing_for", "TRANSPORT_PREFERENCE",
    "best_route", "route_failover",
]


class DeviceKind(str, Enum):
    LAPTOP = "laptop"
    WORKSTATION = "workstation"
    SERVER = "server"
    PHONE = "phone"
    TABLET = "tablet"
    DESKTOP = "desktop"
    VM = "vm"
    CONSOLE = "console"
    TV = "tv"
    EMBEDDED = "embedded"
    WATCH = "watch"


class OSKind(str, Enum):
    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"
    ANDROID = "android"
    IOS = "ios"
    CHROMEOS = "chromeos"
    UNKNOWN = "unknown"


class Transport(str, Enum):
    """How Devon reaches the device. Best route wins; failover is
    ordered, so a dropped LAN agent falls to mesh, then relay."""

    LOCAL_AGENT = "local_agent"      # agent on the same host
    LAN_AGENT = "lan_agent"          # agent on the local network
    MESH = "mesh"                    # Tailscale/Headscale-style mesh
    USB = "usb"                      # wired: ADB / usbmux / serial
    ADB = "adb"                      # Android Debug Bridge
    SSH = "ssh"                      # shell + forwarded display
    RDP = "rdp"
    VNC = "vnc"
    WEBRTC = "webrtc"                # streamed screen + input channel
    CLOUD_RELAY = "cloud_relay"      # last-resort relay


#: preference order (latency + fidelity), best first
TRANSPORT_PREFERENCE: tuple[Transport, ...] = (
    Transport.LOCAL_AGENT, Transport.USB, Transport.LAN_AGENT,
    Transport.ADB, Transport.MESH, Transport.WEBRTC, Transport.RDP,
    Transport.VNC, Transport.SSH, Transport.CLOUD_RELAY,
)

#: rough one-way latency budget per transport, ms (planning only)
_TRANSPORT_LATENCY_MS = {
    Transport.LOCAL_AGENT: 2, Transport.USB: 5, Transport.LAN_AGENT: 8,
    Transport.ADB: 15, Transport.MESH: 35, Transport.WEBRTC: 60,
    Transport.RDP: 45, Transport.VNC: 55, Transport.SSH: 40,
    Transport.CLOUD_RELAY: 140,
}

#: The invariant capability set. Every device, every profile.
CAPABILITIES: frozenset[str] = frozenset({
    "observe_screen", "semantic_tree", "mouse", "keyboard", "touch",
    "gamepad", "app_launch", "app_automate", "window_manage",
    "clipboard", "file_transfer", "shell", "game_play",
    "notifications", "audio", "power",
    # host embodiment: Devon as native citizen, not a remote hand
    "os_internals", "process_manage", "file_system", "network_manage",
    "peripheral_control", "driver_manage", "package_manage",
    "service_manage", "self_provision", "native_presence",
    "session_manage", "hardware_sense",
})

# Native routes per kind; anything not native is synthesised below.
_NATIVE: dict[DeviceKind, frozenset[str]] = {
    DeviceKind.LAPTOP: CAPABILITIES - {"touch", "gamepad"},
    DeviceKind.WORKSTATION: CAPABILITIES - {"touch", "gamepad"},
    DeviceKind.DESKTOP: CAPABILITIES - {"touch", "gamepad"},
    DeviceKind.SERVER: CAPABILITIES - {"observe_screen", "touch",
                                       "gamepad", "audio"},
    DeviceKind.PHONE: CAPABILITIES - {"mouse", "keyboard", "gamepad",
                                      "window_manage", "shell",
                                      "driver_manage"},
    DeviceKind.TABLET: CAPABILITIES - {"mouse", "gamepad", "shell"},
    DeviceKind.VM: CAPABILITIES - {"touch", "gamepad"},
    DeviceKind.CONSOLE: CAPABILITIES - {"mouse", "keyboard", "touch",
                                       "shell", "window_manage",
                                       "driver_manage", "package_manage"},
    DeviceKind.TV: CAPABILITIES - {"mouse", "keyboard", "touch",
                                  "shell", "window_manage",
                                  "driver_manage"},
    DeviceKind.EMBEDDED: CAPABILITIES - {"mouse", "keyboard", "touch",
                                        "gamepad", "window_manage"},
    DeviceKind.WATCH: CAPABILITIES - {"mouse", "keyboard", "gamepad",
                                     "window_manage", "shell",
                                     "file_transfer"},
}

#: how a non-native capability is synthesised, by capability
_SYNTHESIS: dict[str, str] = {
    "observe_screen": "virtual_display",   # headless grows a screen
    "semantic_tree": "vision_grounding",   # pixels + OCR + detector
    "mouse": "touch_emulation",
    "keyboard": "on_screen_keyboard",
    "touch": "pointer_emulation",
    "gamepad": "virtual_gamepad",
    "app_launch": "deep_link_or_intent",
    "app_automate": "pixel_and_keyboard",
    "window_manage": "single_window_focus",
    "clipboard": "relay_clipboard",
    "file_transfer": "relay_transfer",
    "shell": "agent_shell",
    "game_play": "mapped_input",
    "notifications": "agent_notifications",
    "audio": "streamed_audio",
    "power": "wake_on_lan_or_agent",
    "os_internals": "agent_os_bridge",
    "process_manage": "agent_process_bridge",
    "file_system": "agent_file_bridge",
    "network_manage": "agent_network_bridge",
    "peripheral_control": "agent_peripheral_bridge",
    "driver_manage": "agent_driver_bridge",
    "package_manage": "agent_package_bridge",
    "service_manage": "agent_service_bridge",
    "self_provision": "provisioning_pipeline",
    "native_presence": "own_account_and_daemon",
    "session_manage": "agent_session_bridge",
    "hardware_sense": "agent_sensor_bridge",
}


def capability_plan(device: "Device") -> dict[str, dict[str, Any]]:
    """Per-capability route for a device. Invariant: keys are always
    exactly :data:`CAPABILITIES`; only the route varies."""
    native = _NATIVE.get(device.kind, frozenset())
    plan: dict[str, dict[str, Any]] = {}
    for cap in sorted(CAPABILITIES):
        if cap in native:
            plan[cap] = {"route": "native", "via": device.transport.value}
        else:
            plan[cap] = {"route": "synthesised",
                         "via": _SYNTHESIS[cap]}
    return plan


@dataclass(frozen=True)
class Display:
    id: str = "main"
    width: int = 1920
    height: int = 1080
    scale: float = 1.0          # DPI scale factor
    rotation: int = 0           # 0/90/180/270 (phones rotate)
    offset_x: int = 0           # multi-monitor origin
    offset_y: int = 0
    primary: bool = True
    virtual: bool = False       # synthesised for headless devices

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("display dimensions must be positive")
        if self.rotation not in (0, 90, 180, 270):
            raise ValueError(f"bad rotation {self.rotation}")

    @property
    def effective_size(self) -> tuple[int, int]:
        if self.rotation in (90, 270):
            return (self.height, self.width)
        return (self.width, self.height)


@dataclass
class Device:
    id: str
    name: str
    kind: DeviceKind
    os: OSKind
    owner_id: str
    transport: Transport = Transport.LAN_AGENT
    transports: tuple[Transport, ...] = ()
    displays: tuple[Display, ...] = ()
    online: bool = True
    enrolled_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.id or not self.owner_id:
            raise ValueError("device needs id and owner_id")
        if not self.transports:
            self.transports = (self.transport,)
        if not self.displays:
            self.displays = (self._default_display(),)

    def _default_display(self) -> Display:
        if self.kind is DeviceKind.SERVER:
            # Headless is not screenless: Devon grows a virtual one.
            return Display("virtual-0", 1920, 1080, virtual=True)
        if self.kind in (DeviceKind.PHONE, DeviceKind.WATCH):
            return Display("main", 1080, 2400, scale=2.625)
        if self.kind is DeviceKind.TABLET:
            return Display("main", 1600, 2560, scale=2.0)
        if self.kind is DeviceKind.TV:
            return Display("main", 3840, 2160)
        return Display("main", 1920, 1080)

    @property
    def primary_display(self) -> Display:
        for d in self.displays:
            if d.primary:
                return d
        return self.displays[0]

    def capabilities(self) -> dict[str, dict[str, Any]]:
        return capability_plan(self)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "kind": self.kind.value,
            "os": self.os.value, "owner_id": self.owner_id,
            "transport": self.transport.value,
            "transports": [t.value for t in self.transports],
            "online": self.online, "last_seen": self.last_seen,
            "displays": [{"id": d.id, "width": d.width,
                          "height": d.height, "scale": d.scale,
                          "rotation": d.rotation,
                          "virtual": d.virtual}
                         for d in self.displays],
            "tags": list(self.tags),
        }


def best_route(device: Device,
               available: Optional[Iterable[Transport]] = None
               ) -> Optional[Transport]:
    """Highest-preference transport both offered and available."""
    offered = set(device.transports)
    if available is not None:
        offered &= set(available)
    for t in TRANSPORT_PREFERENCE:
        if t in offered:
            return t
    return None


def route_failover(device: Device,
                   available: Optional[Iterable[Transport]] = None
                   ) -> list[dict[str, Any]]:
    """Ordered failover chain with planning latency per hop."""
    offered = set(device.transports)
    if available is not None:
        offered &= set(available)
    return [{"transport": t.value,
             "latency_ms": _TRANSPORT_LATENCY_MS[t]}
            for t in TRANSPORT_PREFERENCE if t in offered]


# ---------------------------------------------------------------- sizing

@dataclass(frozen=True)
class Sizing:
    """Widths for one (device kind, environment profile) pair.

    ``capabilities`` is carried here to make the invariant explicit:
    it is identical at every size; only the widths move.
    """

    lanes: int                  # parallel task lanes for the device
    owner_reserve_lanes: int    # never queued behind background work
    frame_fps: int              # perception frame rate target
    frame_max_width: int        # downscale width for the brain
    batch_actions: int          # actions per verified batch
    perception_budget_ms: int   # capture+ground budget per step
    parallel_sessions: int
    capabilities: frozenset[str] = CAPABILITIES

    def to_dict(self) -> dict[str, Any]:
        return {"lanes": self.lanes,
                "owner_reserve_lanes": self.owner_reserve_lanes,
                "frame_fps": self.frame_fps,
                "frame_max_width": self.frame_max_width,
                "batch_actions": self.batch_actions,
                "perception_budget_ms": self.perception_budget_ms,
                "parallel_sessions": self.parallel_sessions,
                "capabilities": sorted(self.capabilities)}


# profile name -> (lanes, fps, frame width, batch, budget ms, sessions)
_PROFILE_WIDTHS: dict[str, tuple[int, int, int, int, int, int]] = {
    "embedded":    (1, 2, 800, 4, 900, 1),
    "termux":      (2, 4, 1024, 6, 700, 1),
    "mobile":      (2, 6, 1024, 6, 600, 2),
    "vps":         (4, 8, 1280, 10, 450, 4),
    "pc":          (4, 10, 1440, 12, 350, 4),
    "workstation": (8, 20, 1920, 20, 200, 8),
}

# kind multipliers on lanes/fps (a server fans out; a watch sips)
_KIND_FACTOR: dict[DeviceKind, float] = {
    DeviceKind.SERVER: 2.0, DeviceKind.WORKSTATION: 1.5,
    DeviceKind.VM: 1.5, DeviceKind.LAPTOP: 1.0, DeviceKind.DESKTOP: 1.0,
    DeviceKind.TABLET: 0.75, DeviceKind.PHONE: 0.5,
    DeviceKind.CONSOLE: 1.0, DeviceKind.TV: 0.5,
    DeviceKind.EMBEDDED: 0.5, DeviceKind.WATCH: 0.25,
}


def sizing_for(kind: DeviceKind, profile: str = "pc", *,
               cpu: int = 0, mem_mb: int = 0) -> Sizing:
    """Profile-aware sizing. Unknown profiles resolve to ``pc``
    widths (never to zero); cpu/mem, when known, can only widen
    within reason — they never narrow below the profile floor and
    never touch the capability set."""
    lanes, fps, width, batch, budget, sessions = _PROFILE_WIDTHS.get(
        (profile or "pc").lower(), _PROFILE_WIDTHS["pc"])
    factor = _KIND_FACTOR.get(kind, 1.0)
    lanes = max(1, round(lanes * factor))
    fps = max(1, round(fps * max(factor, 0.5)))
    if cpu >= 16:
        lanes = min(lanes * 2, 32)
        sessions = min(sessions * 2, 16)
    if mem_mb and mem_mb < 1024:
        width = min(width, 800)     # frame width adapts; capability not
    return Sizing(lanes=lanes, owner_reserve_lanes=1, frame_fps=fps,
                  frame_max_width=width, batch_actions=batch,
                  perception_budget_ms=budget,
                  parallel_sessions=max(1, sessions))


class DeviceRegistry:
    """Enrolled devices. Enrollment is an owner act: ``actor`` must
    be the owner named on the device — Devon never self-enrolls a
    machine (that is hijack, the one thing sovereignty forbids)."""

    def __init__(self) -> None:
        self._devices: dict[str, Device] = {}

    def enroll(self, device: Device, *, actor: str) -> Device:
        from .errors import SovereigntyError
        if actor != device.owner_id:
            raise SovereigntyError(
                f"only owner {device.owner_id!r} can enroll "
                f"{device.id!r}; actor {actor!r} refused",
                remedy="owner enrolls the device from their surface")
        self._devices[device.id] = device
        return device

    def get(self, device_id: str) -> Device:
        try:
            return self._devices[device_id]
        except KeyError:
            raise UnknownDeviceError(
                f"no enrolled device {device_id!r}",
                remedy="owner enrolls it first") from None

    def list(self, *, owner_id: str = "",
             kind: Optional[DeviceKind] = None) -> list[Device]:
        out = list(self._devices.values())
        if owner_id:
            out = [d for d in out if d.owner_id == owner_id]
        if kind is not None:
            out = [d for d in out if d.kind is kind]
        return sorted(out, key=lambda d: d.id)

    def heartbeat(self, device_id: str, *,
                  now: Optional[float] = None) -> Device:
        d = self.get(device_id)
        d.last_seen = time.time() if now is None else now
        d.online = True
        return d

    def mark_offline(self, device_id: str) -> Device:
        d = self.get(device_id)
        d.online = False
        return d

    def remove(self, device_id: str, *, actor: str) -> Device:
        d = self.get(device_id)
        from .errors import SovereigntyError
        if actor != d.owner_id:
            raise SovereigntyError(
                f"only owner {d.owner_id!r} can remove {device_id!r}")
        del self._devices[device_id]
        return d

    def __len__(self) -> int:
        return len(self._devices)
