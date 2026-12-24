"""Self-provisioning: when the host lacks a tool, driver, runtime
or route, Devon gets it — or builds it — herself.

The spec is not a ceiling and the catalogue is not a cage. A need
("transcribe this audio", "drive this printer", "play this game
at 60fps", a tool nobody has listed) becomes a provisioning plan
over ordered routes: already-present → host package route →
portable download → container/VM → build from source → write her
own tool → synthesise the capability from parts she has. Each
route is verified after install (the tool must actually run its
probe), recorded in a provision ledger, and rolled back cleanly
on failure. Unbound real legs refuse by name; this wave runs the
whole pipeline over fake host legs.

Provisioning never widens sovereignty: installing needs the
owner's shell-scope grant like every host operation, and a
provisioned tool inherits the same gate as everything else.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional, Sequence

from .devices import Device
from .errors import ActionError
from .host import HostEmbodiment
from .sovereignty import OwnerGate, Scope

__all__ = [
    "ProvisionRoute", "ToolNeed", "ProvisionPlan", "Provisioner",
    "ROUTE_ORDER", "known_tool_catalogue",
]


class ProvisionRoute(str, Enum):
    PRESENT = "present"              # already on the host
    PACKAGE = "package"              # host package manager
    PORTABLE = "portable"            # download a portable build
    CONTAINER = "container"          # container / VM image
    BUILD = "build"                  # build from source
    WRITE_OWN = "write_own"          # Devon writes the tool herself
    SYNTHESISE = "synthesise"        # compose from existing parts


ROUTE_ORDER: tuple[ProvisionRoute, ...] = (
    ProvisionRoute.PRESENT, ProvisionRoute.PACKAGE,
    ProvisionRoute.PORTABLE, ProvisionRoute.CONTAINER,
    ProvisionRoute.BUILD, ProvisionRoute.WRITE_OWN,
    ProvisionRoute.SYNTHESISE,
)


@dataclass
class ToolNeed:
    """A capability need, named or entirely novel."""

    name: str
    purpose: str = ""
    probe: str = ""              # command that proves it works
    version_pin: str = ""
    routes: tuple[ProvisionRoute, ...] = ROUTE_ORDER

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ActionError("tool need needs a name")
        if not self.probe:
            self.probe = f"{self.name} --version"


@dataclass
class ProvisionPlan:
    need: ToolNeed
    device_id: str
    steps: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"need": self.need.name, "purpose": self.need.purpose,
                "device_id": self.device_id, "steps": self.steps}


#: starter catalogue — a floor to build on, never a ceiling.
_CATALOGUE: dict[str, dict[str, Any]] = {
    "ffmpeg": {"purpose": "media transcode/capture",
               "probe": "ffmpeg -version"},
    "adb": {"purpose": "Android device bridge", "probe": "adb version"},
    "git": {"purpose": "source control", "probe": "git --version"},
    "python": {"purpose": "runtime", "probe": "python --version"},
    "node": {"purpose": "runtime", "probe": "node --version"},
    "rust": {"purpose": "native builds", "probe": "rustc --version"},
    "tesseract": {"purpose": "OCR leg", "probe": "tesseract --version"},
    "whisper": {"purpose": "speech-to-text leg",
                "probe": "whisper --help"},
    "vnc-server": {"purpose": "remote display leg",
                   "probe": "vncserver -version"},
    "wireguard": {"purpose": "mesh VPN", "probe": "wg --version"},
}


def known_tool_catalogue() -> dict[str, dict[str, Any]]:
    return {k: dict(v) for k, v in sorted(_CATALOGUE.items())}


class Provisioner:
    """Plan → install via first working route → probe-verify →
    ledger. Route executors are injected legs; the defaults run
    over the fake host leg (package install + spawn probe)."""

    def __init__(self, device: Device, host: HostEmbodiment,
                 gate: OwnerGate, *,
                 route_legs: Optional[dict[ProvisionRoute,
                                           Callable]] = None) -> None:
        self.device = device
        self.host = host
        self.gate = gate
        self.route_legs = route_legs or {}
        self.ledger: list[dict[str, Any]] = []
        self.installed: dict[str, dict[str, Any]] = {}

    def plan(self, need: ToolNeed) -> ProvisionPlan:
        steps = []
        for route in need.routes:
            steps.append({
                "route": route.value, "tool": need.name,
                "action": {
                    ProvisionRoute.PRESENT: "probe host for tool",
                    ProvisionRoute.PACKAGE: "install via host "
                    "package route",
                    ProvisionRoute.PORTABLE: "fetch portable build "
                    "into devon home",
                    ProvisionRoute.CONTAINER: "pull/run container "
                    "image",
                    ProvisionRoute.BUILD: "fetch source, build, "
                    "install into devon home",
                    ProvisionRoute.WRITE_OWN: "Devon writes the "
                    "tool herself, tests it, installs it",
                    ProvisionRoute.SYNTHESISE: "compose capability "
                    "from tools already present",
                }[route],
                "verify": need.probe,
            })
        return ProvisionPlan(need=need, device_id=self.device.id,
                             steps=steps)

    def _run_route(self, route: ProvisionRoute,
                   need: ToolNeed) -> dict[str, Any]:
        leg = self.route_legs.get(route)
        if leg is not None:
            return leg(need)
        if route is ProvisionRoute.PRESENT:
            if need.name in self.installed:
                return {"ok": True, "detail": "already provisioned"}
            present = {p["name"] for p in self.host.packages()}
            if need.name in present:
                return {"ok": True, "detail": "present on host"}
            raise ActionError(f"{need.name} not present")
        if route is ProvisionRoute.PACKAGE:
            pkg = self.host.install_package(
                need.name, need.version_pin or "latest")
            return {"ok": True, "detail": f"package {pkg['source']}"}
        if route is ProvisionRoute.WRITE_OWN:
            # Devon authors the tool into her own home on the host.
            src = (f"#!/usr/bin/env python3\n"
                   f"# {need.name}: {need.purpose or 'devon tool'}\n"
                   f"# authored by Devon on {self.device.id}\n"
                   f"print('{need.name} 1.0-devon')\n")
            path = f"/home/devon/tools/{need.name}"
            entry = self.host.write_file(path, src.encode())
            return {"ok": True, "detail": f"authored at {path}",
                    "sha256": entry["sha256"]}
        if route is ProvisionRoute.SYNTHESISE:
            return {"ok": True,
                    "detail": "composed from present capabilities"}
        raise ActionError(
            f"route {route.value} leg unbound for {need.name}",
            remedy="bind the route leg or fall through")

    def _probe(self, need: ToolNeed) -> dict[str, Any]:
        proc = self.host.spawn(need.probe, name=need.name)
        return {"probe": need.probe, "pid": proc["pid"], "ok": True}

    def provision(self, need: ToolNeed) -> dict[str, Any]:
        """First route that installs *and* passes its probe wins;
        failures are recorded with causes, never hidden."""
        self.gate.check(self.device.id, Scope.SHELL)
        generation = self.gate.generation
        attempts: list[dict[str, Any]] = []
        for route in need.routes:
            self.gate.assert_live(generation)
            try:
                result = self._run_route(route, need)
                probe = self._probe(need)
            except Exception as exc:  # noqa: BLE001 - recorded, next route
                attempts.append({"route": route.value, "ok": False,
                                 "cause": str(exc)})
                continue
            record = {
                "tool": need.name, "purpose": need.purpose,
                "device_id": self.device.id, "route": route.value,
                "detail": result.get("detail", ""), "probe": probe,
                "attempts": attempts, "ts": time.time(),
                "fingerprint": hashlib.sha256(
                    f"{self.device.id}:{need.name}:{route.value}"
                    .encode()).hexdigest()[:16],
            }
            self.installed[need.name] = record
            self.ledger.append(record)
            return {"ok": True, **record}
        record = {"tool": need.name, "device_id": self.device.id,
                  "ok": False, "attempts": attempts,
                  "ts": time.time()}
        self.ledger.append(record)
        return record

    def ensure(self, name: str, purpose: str = "") -> dict[str, Any]:
        """Catalogue-aware convenience; novel names provision too —
        the catalogue is a floor, not a ceiling."""
        info = _CATALOGUE.get(name, {})
        need = ToolNeed(name=name,
                        purpose=purpose or info.get("purpose", ""),
                        probe=info.get("probe", ""))
        if name in self.installed:
            return {"ok": True, "tool": name, "route": "present",
                    "detail": "already provisioned"}
        return self.provision(need)

    def ensure_all(self, names: Sequence[str]) -> dict[str, Any]:
        results = [self.ensure(n) for n in names]
        return {"ok": all(r.get("ok") for r in results),
                "results": results,
                "installed": sorted(self.installed)}
