"""Devon takes over — and lives in — any host: laptop,
workstation, server, phone, tablet, console, TV, VM, embedded,
anything she runs on or is granted.

Not remote-control framing and not a spec ceiling. Devon is a
native citizen of the host: own account and daemon, processes,
files, network, peripherals, drivers, packages, services,
sessions, hardware sense, IPC with neighbouring apps — plus
screen vision, mouse/keyboard/touch/gamepad, app automation
(UIA/AX/AT-SPI/UIAutomator ladder), and playing games on the
system. She deploys herself through a host (Stephanie's
own system, e.g. her current RDP, included), provisions tools beyond any catalogue, and operates
beyond-human: many parallel hands, perfect recall, owner lane
first. Owner sovereignty is absolute: owner-only grants, instant
stop, take-back, hash-chained audit; Devon never self-grants.

Wave 44 ships the complete department over fake drivers/host
legs; real legs refuse by name until bound. Live proof owed.
Standalone: ``python -m nomorals.device_takeover``.
"""
from __future__ import annotations

__all__ = [
    "errors", "devices", "sovereignty", "vision", "inputs",
    "apps", "host", "provision", "deployment", "drivers",
    "loop", "games", "benchmark", "department",
    "browser_host", "commands",
]


def __getattr__(name: str):
    if name in __all__:
        import importlib

        return importlib.import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute "
                         f"{name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
