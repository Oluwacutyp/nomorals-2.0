"""Host embodiment: Devon as a native citizen of the machine,
not a remote hand wiggling its mouse.

Stephanie's correction, in architecture: using what she runs on
is the floor, not the ceiling. On any host Devon inhabits —
laptop, workstation, server, phone, anything — she lives inside
the OS: her own account and daemon, processes she spawns and
supervises, files she owns, network interfaces she configures,
peripherals she drives, drivers and packages she installs,
services she registers, sessions she holds alongside the owner's,
hardware she senses. Other apps and games are neighbours she can
talk to from inside (IPC, accessibility, intents, sockets, shared
files) as well as surfaces she can see and touch.

Everything here is a driver-leg abstraction: this wave ships fake
host legs and refuses unbound real legs by name. No real host is
touched by this code. Owner sovereignty (sovereignty.py) gates
every operation; the scopes map: observe→sense, control→input,
apps→apps, files→filesystem, shell→processes/shell,
power→power. Devon never self-grants, and the owner stop reaches
host operations exactly as it reaches clicks.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from .devices import Device, OSKind
from .errors import ActionError, DriverUnboundError
from .sovereignty import OwnerGate, Scope

__all__ = [
    "HostSubsystem", "SUBSYSTEMS", "ProcessInfo", "FileEntry",
    "NetworkInterface", "Peripheral", "DriverInfo", "PackageInfo",
    "ServiceInfo", "SessionInfo", "HardwareSense", "HostEmbodiment",
    "FakeHostLeg", "UnboundHostLeg", "native_presence_plan",
    "os_internals_map",
]


class HostSubsystem(str, Enum):
    PROCESSES = "processes"
    FILESYSTEM = "filesystem"
    NETWORK = "network"
    PERIPHERALS = "peripherals"
    DRIVERS = "drivers"
    PACKAGES = "packages"
    SERVICES = "services"
    SESSIONS = "sessions"
    HARDWARE = "hardware"
    OS_INTERNALS = "os_internals"
    IPC = "ipc"                  # talking to neighbouring apps
    PRESENCE = "presence"        # her own account/daemon/autostart


#: subsystem → (scope required, what Devon does there)
SUBSYSTEMS: dict[HostSubsystem, dict[str, Any]] = {
    HostSubsystem.PROCESSES: {
        "scope": Scope.SHELL,
        "does": "spawn, supervise, signal, inspect, resource-limit "
                "processes; her own workers and the owner's apps"},
    HostSubsystem.FILESYSTEM: {
        "scope": Scope.FILES,
        "does": "read/write/watch files anywhere the owner grants; "
                "her own home, shared folders, app data"},
    HostSubsystem.NETWORK: {
        "scope": Scope.SHELL,
        "does": "interfaces, routes, DNS, firewall rules, listening "
                "services, mesh membership, traffic sense"},
    HostSubsystem.PERIPHERALS: {
        "scope": Scope.CONTROL,
        "does": "camera, mic, speakers, printer, bluetooth, USB, "
                "sensors, lights, storage — enumerate and drive"},
    HostSubsystem.DRIVERS: {
        "scope": Scope.SHELL,
        "does": "enumerate, install, update, roll back drivers and "
                "kernel modules / device services"},
    HostSubsystem.PACKAGES: {
        "scope": Scope.SHELL,
        "does": "install/remove/update software via the host's own "
                "package routes; self-provision tooling"},
    HostSubsystem.SERVICES: {
        "scope": Scope.SHELL,
        "does": "register her own daemon/service, autostart, "
                "scheduled jobs, watchdogs; manage host services"},
    HostSubsystem.SESSIONS: {
        "scope": Scope.CONTROL,
        "does": "her own login session beside the owner's, virtual "
                "desktops, lock/unlock sense, multi-seat"},
    HostSubsystem.HARDWARE: {
        "scope": Scope.OBSERVE,
        "does": "CPU/GPU/RAM/storage/battery/thermal sense; route "
                "work to real cores and accelerators"},
    HostSubsystem.OS_INTERNALS: {
        "scope": Scope.SHELL,
        "does": "registry/config stores, environment, users/groups, "
                "event logs, clipboard, notifications, power policy"},
    HostSubsystem.IPC: {
        "scope": Scope.APPS,
        "does": "intents, D-Bus/COM/XPC, sockets, pipes, shared "
                "memory — neighbouring apps from the inside"},
    HostSubsystem.PRESENCE: {
        "scope": Scope.CONTROL,
        "does": "her own account, home directory, daemon, tray/menu "
                "presence, notifications in her own name"},
}

#: per-OS native routes into each subsystem (the real legs to bind)
_OS_ROUTES: dict[OSKind, dict[str, str]] = {
    OSKind.WINDOWS: {
        "processes": "Win32 ToolHelp + WMI", "filesystem": "Win32 FS",
        "network": "IP Helper + netsh", "peripherals": "PnP + WMI",
        "drivers": "PnP / pnputil", "packages": "winget / MSI",
        "services": "SCM", "sessions": "WTS sessions",
        "hardware": "WMI + PDH", "os_internals": "registry + event log",
        "ipc": "COM / named pipes", "presence": "service + tray app",
        "accessibility": "UI Automation (UIA)"},
    OSKind.MACOS: {
        "processes": "libproc + launchd", "filesystem": "POSIX FS",
        "network": "SystemConfiguration", "peripherals": "IOKit",
        "drivers": "DriverKit / system extensions",
        "packages": "Homebrew / pkg", "services": "launchd",
        "sessions": "loginwindow sessions", "hardware": "IOKit + sysctl",
        "os_internals": "defaults + unified log", "ipc": "XPC / Mach",
        "presence": "LaunchAgent + menu bar",
        "accessibility": "AXUIElement (AX)"},
    OSKind.LINUX: {
        "processes": "/proc + systemd", "filesystem": "POSIX FS",
        "network": "netlink + NetworkManager",
        "peripherals": "udev + PipeWire", "drivers": "kernel modules",
        "packages": "apt/dnf/pacman/flatpak", "services": "systemd",
        "sessions": "logind seats", "hardware": "/sys + hwmon",
        "os_internals": "sysctl + journald", "ipc": "D-Bus / sockets",
        "presence": "systemd user service + tray",
        "accessibility": "AT-SPI"},
    OSKind.ANDROID: {
        "processes": "ActivityManager + shell", "filesystem": "scoped "
        "storage + SAF", "network": "ConnectivityManager + VPN API",
        "peripherals": "USB host + Bluetooth + sensors",
        "drivers": "HAL services", "packages": "PackageManager / APK",
        "services": "foreground service + WorkManager",
        "sessions": "multi-user / work profile",
        "hardware": "BatteryManager + thermal API",
        "os_internals": "settings provider + logcat",
        "ipc": "intents + Binder", "presence": "own app + notification",
        "accessibility": "AccessibilityService / UIAutomator"},
    OSKind.IOS: {
        "processes": "own sandbox + extensions",
        "filesystem": "app container + Files",
        "network": "Network framework + VPN profile",
        "peripherals": "CoreBluetooth + sensors",
        "drivers": "DriverKit (macOS-paired)",
        "packages": "App Store / TestFlight",
        "services": "background modes + BGTask",
        "sessions": "single user", "hardware": "ProcessInfo + thermal",
        "os_internals": "UserDefaults + os_log", "ipc": "app groups / "
        "URL schemes / Shortcuts", "presence": "own app + widgets",
        "accessibility": "VoiceOver AX (owner-enabled)"},
    OSKind.CHROMEOS: {
        "processes": "ARC++/Crostini containers",
        "filesystem": "Files + Linux container",
        "network": "shill", "peripherals": "USB/Bluetooth APIs",
        "drivers": "kernel modules", "packages": "Play / apt in Crostini",
        "services": "upstart / systemd in container",
        "sessions": "multi-profile", "hardware": "cros healthd",
        "os_internals": "policy + logs", "ipc": "intents / sockets",
        "presence": "own app + shelf",
        "accessibility": "ChromeVox automation tree"},
    OSKind.UNKNOWN: {
        k: "agent bridge (probe at enrollment)"
        for k in ("processes", "filesystem", "network", "peripherals",
                  "drivers", "packages", "services", "sessions",
                  "hardware", "os_internals", "ipc", "presence",
                  "accessibility")},
}


def os_internals_map(device: Device) -> dict[str, Any]:
    """Native route into every subsystem for this host's OS."""
    routes = _OS_ROUTES.get(device.os, _OS_ROUTES[OSKind.UNKNOWN])
    return {"device_id": device.id, "os": device.os.value,
            "kind": device.kind.value, "routes": dict(routes),
            "subsystems": [s.value for s in HostSubsystem]}


def native_presence_plan(device: Device) -> dict[str, Any]:
    """How Devon takes up residence as a citizen of this host:
    own account, home, daemon, autostart, surface presence —
    beside the owner, never impersonating them."""
    routes = _OS_ROUTES.get(device.os, _OS_ROUTES[OSKind.UNKNOWN])
    return {
        "device_id": device.id,
        "account": "devon (own user, owner-created)",
        "home": "her own home directory / app container",
        "daemon": routes["services"],
        "presence_surface": routes["presence"],
        "autostart": True,
        "owner_visible": True,      # never hidden from the owner
        "impersonates_owner": False,
        "instant_stop_reach": "daemon honours owner stop latch",
        "self_provision": routes["packages"],
    }


# ------------------------------------------------------------- records

@dataclass
class ProcessInfo:
    pid: int
    name: str
    owner: str = ""
    cpu_pct: float = 0.0
    mem_mb: float = 0.0
    state: str = "running"       # running/sleeping/stopped/zombie
    command: str = ""
    devon_owned: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class FileEntry:
    path: str
    size: int = 0
    is_dir: bool = False
    modified: float = 0.0
    sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class NetworkInterface:
    name: str
    kind: str = "wifi"           # wifi/ethernet/mesh/vpn/loopback
    up: bool = True
    addresses: tuple[str, ...] = ()
    rx_mb: float = 0.0
    tx_mb: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        d = dict(vars(self))
        d["addresses"] = list(self.addresses)
        return d


@dataclass
class Peripheral:
    id: str
    kind: str                    # camera/mic/speaker/printer/…
    name: str = ""
    connected: bool = True
    capabilities: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = dict(vars(self))
        d["capabilities"] = list(self.capabilities)
        return d


@dataclass
class DriverInfo:
    name: str
    version: str = ""
    device: str = ""
    state: str = "loaded"        # loaded/disabled/error/missing
    signed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class PackageInfo:
    name: str
    version: str = ""
    source: str = ""             # winget/apt/brew/apk/…
    installed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class ServiceInfo:
    name: str
    state: str = "running"       # running/stopped/failed
    autostart: bool = False
    devon_owned: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class SessionInfo:
    id: str
    user: str
    kind: str = "graphical"      # graphical/console/remote/virtual
    active: bool = True
    locked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class HardwareSense:
    cpu_cores: int = 0
    cpu_pct: float = 0.0
    mem_total_mb: int = 0
    mem_used_mb: int = 0
    gpu: str = ""
    storage_free_gb: float = 0.0
    battery_pct: Optional[float] = None
    thermal: str = "nominal"     # nominal/warm/hot/throttling
    uptime_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))

    @property
    def headroom(self) -> dict[str, Any]:
        """Real capacity Devon may use, owner headroom kept."""
        return {"cpu_cores": self.cpu_cores,
                "mem_free_mb": max(0, self.mem_total_mb
                                   - self.mem_used_mb),
                "thermal": self.thermal,
                "battery_pct": self.battery_pct}


# ---------------------------------------------------------------- legs

class UnboundHostLeg:
    """Real host leg not bound: refuse by name, never fake it."""

    def __init__(self, device: Device) -> None:
        self.device = device

    def __getattr__(self, name: str):
        def refuse(*args: Any, **kwargs: Any):
            routes = _OS_ROUTES.get(self.device.os,
                                    _OS_ROUTES[OSKind.UNKNOWN])
            raise DriverUnboundError(
                f"host leg {name!r} unbound for "
                f"{self.device.id!r} ({self.device.os.value})",
                remedy=f"bind the on-host agent leg "
                       f"({routes.get('presence', 'agent')}); "
                       f"deployment state, not code")
        return refuse


class FakeHostLeg:
    """In-memory host: processes, files, network, peripherals,
    drivers, packages, services, sessions, hardware. Deterministic;
    failure injection for recovery tests. Touches nothing real."""

    def __init__(self, device: Device) -> None:
        self.device = device
        self.processes: dict[int, ProcessInfo] = {
            1: ProcessInfo(1, "init", "system", 0.1, 12),
            100: ProcessInfo(100, "devon-daemon", "devon", 1.2, 180,
                             devon_owned=True),
            200: ProcessInfo(200, "owner-shell", device.owner_id,
                             0.4, 90),
        }
        self._next_pid = 300
        self.files: dict[str, bytes] = {
            "/home/devon/notes.txt": b"devon was here\n",
            "/home/owner/document.txt": b"owner document\n",
        }
        self.interfaces = [
            NetworkInterface("wlan0", "wifi", True, ("192.168.1.50",)),
            NetworkInterface("mesh0", "mesh", True, ("100.64.0.7",)),
            NetworkInterface("lo", "loopback", True, ("127.0.0.1",)),
        ]
        self.peripherals = [
            Peripheral("cam0", "camera", "Integrated Camera", True,
                       ("video", "still")),
            Peripheral("mic0", "mic", "Array Mic", True, ("audio",)),
            Peripheral("spk0", "speaker", "Speakers", True, ("audio",)),
            Peripheral("bt0", "bluetooth", "BT radio", True,
                       ("pair", "audio", "input")),
        ]
        self.drivers = [DriverInfo("gpu-driver", "1.4", "GPU"),
                        DriverInfo("wifi-driver", "7.2", "wlan0")]
        self.packages: dict[str, PackageInfo] = {}
        self.services: dict[str, ServiceInfo] = {
            "devon-daemon": ServiceInfo("devon-daemon", "running",
                                        True, True),
        }
        self.sessions = [
            SessionInfo("seat0", device.owner_id, "graphical", True),
            SessionInfo("devon0", "devon", "virtual", True),
        ]
        self.hardware = HardwareSense(
            cpu_cores=8, cpu_pct=12.0, mem_total_mb=16384,
            mem_used_mb=6144, gpu="integrated",
            storage_free_gb=220.0,
            battery_pct=82.0 if device.kind.value in
            ("laptop", "phone", "tablet") else None,
            uptime_s=86400.0)
        self.clipboard = ""
        self.notifications: list[dict[str, Any]] = []
        self.env: dict[str, str] = {"DEVON_HOME": "/home/devon"}
        self.fail_next: set[str] = set()
        self.calls: list[str] = []

    def _gate_fail(self, op: str) -> None:
        self.calls.append(op)
        if op in self.fail_next:
            self.fail_next.discard(op)
            raise ActionError(f"injected host failure in {op}",
                              remedy="retry / alternate route")

    # processes ------------------------------------------------------
    def list_processes(self) -> list[ProcessInfo]:
        self._gate_fail("list_processes")
        return sorted(self.processes.values(), key=lambda p: p.pid)

    def spawn(self, command: str, *, name: str = "") -> ProcessInfo:
        self._gate_fail("spawn")
        pid = self._next_pid
        self._next_pid += 1
        proc = ProcessInfo(pid, name or command.split()[0], "devon",
                           0.5, 40, command=command, devon_owned=True)
        self.processes[pid] = proc
        return proc

    def signal_process(self, pid: int, signal: str = "term") -> dict:
        self._gate_fail("signal_process")
        proc = self.processes.get(pid)
        if proc is None:
            raise ActionError(f"no process {pid}")
        if signal in ("term", "kill", "stop"):
            proc.state = "stopped" if signal == "stop" else "zombie"
            if signal in ("term", "kill"):
                del self.processes[pid]
        elif signal == "cont":
            proc.state = "running"
        else:
            raise ActionError(f"unknown signal {signal!r}")
        return {"pid": pid, "signal": signal, "ok": True}

    # filesystem -----------------------------------------------------
    def list_files(self, prefix: str = "/") -> list[FileEntry]:
        self._gate_fail("list_files")
        return [FileEntry(p, len(b),
                          modified=1700000000.0,
                          sha256=hashlib.sha256(b).hexdigest()[:16])
                for p, b in sorted(self.files.items())
                if p.startswith(prefix)]

    def read_file(self, path: str) -> bytes:
        self._gate_fail("read_file")
        if path not in self.files:
            raise ActionError(f"no file {path!r}")
        return self.files[path]

    def write_file(self, path: str, data: bytes) -> FileEntry:
        self._gate_fail("write_file")
        self.files[path] = bytes(data)
        return FileEntry(path, len(data),
                         sha256=hashlib.sha256(data).hexdigest()[:16])

    def delete_file(self, path: str) -> dict:
        self._gate_fail("delete_file")
        if path not in self.files:
            raise ActionError(f"no file {path!r}")
        del self.files[path]
        return {"deleted": path}

    # network / peripherals / drivers --------------------------------
    def list_interfaces(self) -> list[NetworkInterface]:
        self._gate_fail("list_interfaces")
        return list(self.interfaces)

    def set_interface(self, name: str, up: bool) -> dict:
        self._gate_fail("set_interface")
        for iface in self.interfaces:
            if iface.name == name:
                iface.up = up
                return {"interface": name, "up": up}
        raise ActionError(f"no interface {name!r}")

    def list_peripherals(self) -> list[Peripheral]:
        self._gate_fail("list_peripherals")
        return list(self.peripherals)

    def drive_peripheral(self, peripheral_id: str, command: str,
                         **kw: Any) -> dict:
        self._gate_fail("drive_peripheral")
        for p in self.peripherals:
            if p.id == peripheral_id:
                if not p.connected:
                    raise ActionError(f"{peripheral_id} disconnected")
                return {"peripheral": peripheral_id, "command": command,
                        "ok": True, "args": kw}
        raise ActionError(f"no peripheral {peripheral_id!r}")

    def list_drivers(self) -> list[DriverInfo]:
        self._gate_fail("list_drivers")
        return list(self.drivers)

    def install_driver(self, name: str, version: str = "1.0") -> DriverInfo:
        self._gate_fail("install_driver")
        drv = DriverInfo(name, version, state="loaded")
        self.drivers = [d for d in self.drivers if d.name != name]
        self.drivers.append(drv)
        return drv

    # packages / services --------------------------------------------
    def install_package(self, name: str, version: str = "latest",
                        source: str = "") -> PackageInfo:
        self._gate_fail("install_package")
        pkg = PackageInfo(name, version, source or "host-native")
        self.packages[name] = pkg
        return pkg

    def remove_package(self, name: str) -> dict:
        self._gate_fail("remove_package")
        if name not in self.packages:
            raise ActionError(f"package {name!r} not installed")
        del self.packages[name]
        return {"removed": name}

    def list_packages(self) -> list[PackageInfo]:
        self._gate_fail("list_packages")
        return sorted(self.packages.values(), key=lambda p: p.name)

    def register_service(self, name: str, *,
                         autostart: bool = True) -> ServiceInfo:
        self._gate_fail("register_service")
        svc = ServiceInfo(name, "running", autostart, True)
        self.services[name] = svc
        return svc

    def control_service(self, name: str, action: str) -> dict:
        self._gate_fail("control_service")
        svc = self.services.get(name)
        if svc is None:
            raise ActionError(f"no service {name!r}")
        svc.state = {"start": "running", "restart": "running",
                     "stop": "stopped"}.get(action, svc.state)
        if action not in ("start", "stop", "restart"):
            raise ActionError(f"unknown service action {action!r}")
        return {"service": name, "action": action, "state": svc.state}

    def list_services(self) -> list[ServiceInfo]:
        self._gate_fail("list_services")
        return sorted(self.services.values(), key=lambda s: s.name)

    # sessions / hardware / os internals -----------------------------
    def list_sessions(self) -> list[SessionInfo]:
        self._gate_fail("list_sessions")
        return list(self.sessions)

    def sense_hardware(self) -> HardwareSense:
        self._gate_fail("sense_hardware")
        return self.hardware

    def notify(self, title: str, body: str = "") -> dict:
        self._gate_fail("notify")
        note = {"title": title, "body": body, "from": "devon",
                "ts": time.time()}
        self.notifications.append(note)
        return note

    def set_clipboard(self, text: str) -> dict:
        self._gate_fail("set_clipboard")
        self.clipboard = text
        return {"clipboard_chars": len(text)}

    def get_clipboard(self) -> str:
        self._gate_fail("get_clipboard")
        return self.clipboard

    def ipc_send(self, app: str, message: dict[str, Any]) -> dict:
        """Talk to a neighbouring app from inside the OS."""
        self._gate_fail("ipc_send")
        return {"app": app, "delivered": True, "echo": message,
                "route": _OS_ROUTES.get(
                    self.device.os, _OS_ROUTES[OSKind.UNKNOWN])["ipc"]}


class HostEmbodiment:
    """Gate-checked host operations for one device. Every method
    checks the owner's grant for the subsystem's scope first —
    embodiment never bypasses sovereignty."""

    def __init__(self, device: Device, leg: Any, gate: OwnerGate) -> None:
        self.device = device
        self.leg = leg
        self.gate = gate

    def _check(self, subsystem: HostSubsystem) -> None:
        self.gate.check(self.device.id, SUBSYSTEMS[subsystem]["scope"])

    def sense(self) -> dict[str, Any]:
        """Whole-host sense: hardware, sessions, interfaces,
        peripherals, services — the native citizen's awareness."""
        self._check(HostSubsystem.HARDWARE)
        return {
            "device_id": self.device.id,
            "hardware": self.leg.sense_hardware().to_dict(),
            "headroom": self.leg.sense_hardware().headroom,
            "sessions": [s.to_dict() for s in self.leg.list_sessions()],
            "interfaces": [i.to_dict()
                           for i in self.leg.list_interfaces()],
            "peripherals": [p.to_dict()
                            for p in self.leg.list_peripherals()],
            "services": [s.to_dict() for s in self.leg.list_services()],
            "presence": native_presence_plan(self.device),
        }

    def processes(self) -> list[dict[str, Any]]:
        self._check(HostSubsystem.PROCESSES)
        return [p.to_dict() for p in self.leg.list_processes()]

    def spawn(self, command: str, *, name: str = "") -> dict[str, Any]:
        self._check(HostSubsystem.PROCESSES)
        return self.leg.spawn(command, name=name).to_dict()

    def signal(self, pid: int, signal: str = "term") -> dict[str, Any]:
        self._check(HostSubsystem.PROCESSES)
        # Devon's own workers she may always reap; owner/system
        # processes still pass the same owner grant (shell scope).
        return self.leg.signal_process(pid, signal)

    def files(self, prefix: str = "/") -> list[dict[str, Any]]:
        self._check(HostSubsystem.FILESYSTEM)
        return [f.to_dict() for f in self.leg.list_files(prefix)]

    def read_file(self, path: str) -> bytes:
        self._check(HostSubsystem.FILESYSTEM)
        return self.leg.read_file(path)

    def write_file(self, path: str, data: bytes) -> dict[str, Any]:
        self._check(HostSubsystem.FILESYSTEM)
        return self.leg.write_file(path, data).to_dict()

    def network(self) -> list[dict[str, Any]]:
        self._check(HostSubsystem.NETWORK)
        return [i.to_dict() for i in self.leg.list_interfaces()]

    def set_interface(self, name: str, up: bool) -> dict[str, Any]:
        self._check(HostSubsystem.NETWORK)
        return self.leg.set_interface(name, up)

    def peripherals(self) -> list[dict[str, Any]]:
        self._check(HostSubsystem.PERIPHERALS)
        return [p.to_dict() for p in self.leg.list_peripherals()]

    def drive_peripheral(self, peripheral_id: str, command: str,
                         **kw: Any) -> dict[str, Any]:
        self._check(HostSubsystem.PERIPHERALS)
        return self.leg.drive_peripheral(peripheral_id, command, **kw)

    def drivers(self) -> list[dict[str, Any]]:
        self._check(HostSubsystem.DRIVERS)
        return [d.to_dict() for d in self.leg.list_drivers()]

    def install_driver(self, name: str,
                       version: str = "1.0") -> dict[str, Any]:
        self._check(HostSubsystem.DRIVERS)
        return self.leg.install_driver(name, version).to_dict()

    def install_package(self, name: str, version: str = "latest",
                        source: str = "") -> dict[str, Any]:
        self._check(HostSubsystem.PACKAGES)
        return self.leg.install_package(name, version, source).to_dict()

    def packages(self) -> list[dict[str, Any]]:
        self._check(HostSubsystem.PACKAGES)
        return [p.to_dict() for p in self.leg.list_packages()]

    def register_service(self, name: str, *,
                         autostart: bool = True) -> dict[str, Any]:
        self._check(HostSubsystem.SERVICES)
        return self.leg.register_service(name,
                                         autostart=autostart).to_dict()

    def control_service(self, name: str, action: str) -> dict[str, Any]:
        self._check(HostSubsystem.SERVICES)
        return self.leg.control_service(name, action)

    def ipc(self, app: str, message: dict[str, Any]) -> dict[str, Any]:
        self._check(HostSubsystem.IPC)
        return self.leg.ipc_send(app, message)

    def notify(self, title: str, body: str = "") -> dict[str, Any]:
        self._check(HostSubsystem.PRESENCE)
        return self.leg.notify(title, body)

    def clipboard(self, text: Optional[str] = None) -> Any:
        self.gate.check(self.device.id, Scope.CLIPBOARD)
        if text is None:
            return self.leg.get_clipboard()
        return self.leg.set_clipboard(text)

    def subsystem_map(self) -> dict[str, Any]:
        m = os_internals_map(self.device)
        m["does"] = {s.value: SUBSYSTEMS[s]["does"]
                     for s in HostSubsystem}
        m["scopes"] = {s.value: SUBSYSTEMS[s]["scope"].value
                       for s in HostSubsystem}
        return m
