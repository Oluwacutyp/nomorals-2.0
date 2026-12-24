"""Fake home backend — a strict in-memory HomeBackend (Wave 27).

The hub/registry/scene/safety layers need a backend double that
behaves like the real contract (gated control seam, read-back state,
named failures) without sockets — the same emulator-as-oracle idiom
as :mod:`.emulators`, at the backend layer instead of the wire layer.
It records every actuation so tests can prove a refused control
never reached a device.
"""

from __future__ import annotations

from typing import Any

from ...core.errors import NetworkError
from .contract import BackendCapabilities, HomeBackend, HomeDevice
from .gate import ControlGate

__all__ = ["FakeHomeBackend"]

_VERBS = ("turn_on", "turn_off", "set_brightness", "set_temperature",
          "lock", "unlock", "open", "close", "snapshot")


class FakeHomeBackend(HomeBackend):
    name = "fake"

    def __init__(self, devices: list[dict[str, Any]], *,
                 gate: ControlGate | None = None,
                 name: str = "fake") -> None:
        super().__init__(gate)
        self.name = name
        self._specs = {d["device_id"]: dict(d) for d in devices}
        self.control_log: list[dict[str, Any]] = []
        self.fail_discovery = False
        self.fail_control = ""
        #: Next N read_state calls raise (energy-poll failure oracle).
        self.fail_reads = 0
        self.read_log: list[str] = []

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            backend=self.name, transport="fake", discovery="static",
            readable=("state",), controllable=_VERBS,
            notes="in-memory oracle backend")

    def discover(self) -> list[HomeDevice]:
        if self.fail_discovery:
            raise NetworkError(f"backend {self.name}: nothing answered",
                               details={"backend": self.name})
        devices = []
        for spec in self._specs.values():
            devices.append(HomeDevice(
                backend=self.name, device_id=spec["device_id"],
                name=spec["name"], device_type=spec["type"],
                room=spec.get("room", ""),
                state=dict(spec.get("state", {})),
                capabilities=tuple(spec.get("capabilities", _VERBS)),
                address=dict(spec.get("address", {})),
                available=spec.get("available", True)))
        return self._register(devices)

    def set_state(self, device_id: str, **state: Any) -> None:
        """Mutate a device's live state (meter watts drift, a lock
        flips) so polling/presence tests see change over time."""
        self._resolve(device_id)
        self._specs[device_id].setdefault("state", {}).update(state)

    def read_state(self, device_id: str) -> dict[str, Any]:
        self._resolve(device_id)
        self.read_log.append(device_id)
        if self.fail_reads > 0:
            self.fail_reads -= 1
            raise NetworkError(f"backend {self.name}: read failed",
                               details={"backend": self.name})
        return dict(self._specs[device_id].get("state", {}))

    def _control(self, device: HomeDevice, action: str,
                 params: dict[str, Any]) -> dict[str, Any]:
        if self.fail_control:
            err, self.fail_control = self.fail_control, ""
            raise NetworkError(f"backend {self.name}: {err}",
                               details={"backend": self.name})
        self.control_log.append({"device_id": device.device_id,
                                 "action": action,
                                 "params": dict(params)})
        state = self._specs[device.device_id].setdefault("state", {})
        if action == "turn_on":
            state["on"] = True
        elif action == "turn_off":
            state["on"] = False
        elif action == "set_brightness":
            state["brightness"] = params.get("brightness", 100)
            state["on"] = state["brightness"] > 0
        elif action == "set_temperature":
            state["temperature"] = params.get("temperature")
        elif action == "lock":
            state["locked"] = True
        elif action == "unlock":
            state["locked"] = False
        elif action == "open":
            state["open"] = True
        elif action == "close":
            state["open"] = False
        return dict(state)
