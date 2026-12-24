"""App automation: use other people's apps like a native.

Route ladder for every interaction, best first, each attempt
recorded and the result verified against a fresh capture:

1. **IPC / intent** — talk to the app from inside the OS.
2. **Semantic accessibility** — UIA (Windows), AX (macOS),
   AT-SPI (Linux), UIAutomator/AccessibilityService (Android),
   VoiceOver AX (iOS, owner-enabled), ChromeVox tree (ChromeOS):
   invoke / set_value / toggle on exact elements.
3. **Keyboard** — focus + shortcuts + typing.
4. **Pixel** — grounded click/tap at element centre.

A rung failing is a cause to climb down, never a dead end; all
rungs failing is a typed error naming every cause. Honest limits
are named per backend (iOS semantic control is owner-enabled and
narrower — the ladder routes around it, it does not fake it).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from .devices import Device, OSKind
from .errors import ActionError, VerificationError
from .inputs import Click, InputExecutor, KeyPress, TypeText
from .sovereignty import OwnerGate, Scope
from .vision import Element, Frame, VisionPipeline, find_elements

__all__ = [
    "Backend", "BACKENDS", "backend_for", "AppAutomator",
]


@dataclass(frozen=True)
class Backend:
    name: str
    os: OSKind
    semantic_actions: tuple[str, ...]
    ipc: str
    limits: str = ""             # named honestly, routed around


BACKENDS: dict[OSKind, Backend] = {
    OSKind.WINDOWS: Backend(
        "UIA", OSKind.WINDOWS,
        ("invoke", "set_value", "toggle", "select", "focus", "scroll"),
        "COM / named pipes"),
    OSKind.MACOS: Backend(
        "AX", OSKind.MACOS,
        ("invoke", "set_value", "toggle", "select", "focus"),
        "XPC / Apple Events"),
    OSKind.LINUX: Backend(
        "AT-SPI", OSKind.LINUX,
        ("invoke", "set_value", "toggle", "select", "focus"),
        "D-Bus"),
    OSKind.ANDROID: Backend(
        "UIAutomator", OSKind.ANDROID,
        ("invoke", "set_value", "toggle", "select", "focus", "scroll"),
        "intents / Binder"),
    OSKind.IOS: Backend(
        "VoiceOverAX", OSKind.IOS, ("invoke", "focus"),
        "URL schemes / Shortcuts / app groups",
        limits="semantic control is owner-enabled and narrower; "
               "ladder falls to keyboard/pixel/Shortcuts routes"),
    OSKind.CHROMEOS: Backend(
        "ChromeVoxTree", OSKind.CHROMEOS,
        ("invoke", "set_value", "focus"), "intents / sockets"),
    OSKind.UNKNOWN: Backend(
        "PixelGrounding", OSKind.UNKNOWN, (),
        "agent bridge",
        limits="no semantic tree known; vision grounding route"),
}


def backend_for(device: Device) -> Backend:
    return BACKENDS.get(device.os, BACKENDS[OSKind.UNKNOWN])


class AppAutomator:
    """Gate-checked app use over a bound driver + vision pipeline."""

    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 *, vision: Optional[VisionPipeline] = None,
                 host: Any = None) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.vision = vision or VisionPipeline()
        self.host = host          # HostEmbodiment for IPC rung
        self.executor = InputExecutor(gate)
        self.attempts: list[dict[str, Any]] = []

    # ------------------------------------------------------------ see
    def capture(self) -> Frame:
        self.gate.check(self.device.id, Scope.OBSERVE)
        return self.vision.enrich(self.driver.capture())

    def apps(self) -> list[dict[str, Any]]:
        self.gate.check(self.device.id, Scope.APPS)
        return self.driver.list_apps()

    def windows(self) -> list[dict[str, Any]]:
        self.gate.check(self.device.id, Scope.APPS)
        return self.driver.list_windows()

    def launch(self, app: str) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.APPS)
        result = self.driver.launch_app(app)
        frame = self.capture()
        if frame.foreground_app != app:
            raise VerificationError(
                f"launched {app!r} but foreground is "
                f"{frame.foreground_app!r}",
                remedy="re-capture; app may still be starting")
        return {**result, "verified_foreground": app}

    def focus_window(self, window_id: str) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.APPS)
        return self.driver.focus_window(window_id)

    def find(self, *, role: str = "", name: str = "",
             frame: Optional[Frame] = None) -> list[Element]:
        frame = frame or self.capture()
        return find_elements(frame, role=role, name=name)

    # ------------------------------------------------------------ act
    def act_on(self, description: str, *, action: str = "invoke",
               value: str = "",
               verify: Optional[Callable[[Frame], bool]] = None,
               ) -> dict[str, Any]:
        """Ground ``description`` and act via the ladder, verifying
        the postcondition on a fresh capture when one is given."""
        self.gate.check(self.device.id, Scope.APPS)
        frame = self.capture()
        grounded = self.vision.ground(frame, description)
        el: Optional[Element] = grounded.get("element")
        point = grounded["point"]
        causes: list[str] = []

        def attempt(rung: str, fn: Callable[[], Any]) -> Optional[Any]:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - ladder cause
                causes.append(f"{rung}: {exc}")
                self.attempts.append({"rung": rung, "ok": False,
                                      "cause": str(exc)})
                return None
            self.attempts.append({"rung": rung, "ok": True})
            return result

        result = None
        rung_used = ""
        # rung 2: semantic (rung 1 IPC is app-specific, see ipc())
        if el is not None and action in el.actions:
            result = attempt("semantic", lambda: self.driver
                             .semantic_action(el.id, action, value))
            rung_used = "semantic" if result is not None else ""
        # rung 3: keyboard for set_value / invoke-on-focused
        if result is None and action == "set_value":
            def keyboard_set() -> dict[str, Any]:
                if el is not None:
                    cx, cy = el.bounds.center
                    self.executor.execute(self.device, self.driver,
                                          Click(cx, cy),
                                          scope=Scope.APPS)
                self.executor.execute(self.device, self.driver,
                                      KeyPress("ctrl+a"),
                                      scope=Scope.APPS)
                return self.executor.execute(
                    self.device, self.driver, TypeText(value),
                    scope=Scope.APPS)
            result = attempt("keyboard", keyboard_set)
            rung_used = "keyboard" if result is not None else ""
        # rung 4: pixel
        if result is None and action in ("invoke", "toggle", "select"):
            result = attempt("pixel", lambda: self.executor.execute(
                self.device, self.driver,
                Click(int(point[0]), int(point[1])), scope=Scope.APPS))
            rung_used = "pixel" if result is not None else ""
        if result is None:
            raise ActionError(
                f"could not {action} {description!r} on "
                f"{self.device.id!r}; ladder causes: {causes}",
                remedy="re-capture / provision a route / owner look")
        after = self.capture()
        verified = True
        if verify is not None:
            verified = bool(verify(after))
            if not verified:
                raise VerificationError(
                    f"{action} {description!r} via {rung_used} did "
                    f"not produce the expected state",
                    remedy="inspect after-frame; retry alternate rung")
        return {"description": description, "action": action,
                "rung": rung_used, "grounded_via": grounded["route"],
                "element": el.id if el else None, "result": result,
                "verified": verified,
                "after_fingerprint": after.fingerprint}

    def type_into(self, description: str, text: str, *,
                  submit: bool = False) -> dict[str, Any]:
        out = self.act_on(description, action="set_value", value=text)
        if submit:
            self.executor.execute(self.device, self.driver,
                                  KeyPress("enter"), scope=Scope.APPS)
            out["submitted"] = True
        return out

    def ipc(self, app: str, message: dict[str, Any]) -> dict[str, Any]:
        """Rung 1: talk to the neighbouring app from inside."""
        if self.host is None:
            raise ActionError(
                "IPC rung unbound (no host embodiment)",
                remedy="bind host leg; ladder still has "
                       "semantic/keyboard/pixel")
        return self.host.ipc(app, message)

    def run_steps(self, steps: list[dict[str, Any]]) -> dict[str, Any]:
        """Declarative multi-step app workflow:
        [{launch: app}, {act: desc, action:…, value:…},
         {type_into: desc, text:…}, {key: chord}]"""
        results = []
        for step in steps:
            if "launch" in step:
                results.append(self.launch(step["launch"]))
            elif "act" in step:
                results.append(self.act_on(
                    step["act"], action=step.get("action", "invoke"),
                    value=step.get("value", "")))
            elif "type_into" in step:
                results.append(self.type_into(
                    step["type_into"], step.get("text", ""),
                    submit=bool(step.get("submit"))))
            elif "key" in step:
                results.append(self.executor.execute(
                    self.device, self.driver, KeyPress(step["key"]),
                    scope=Scope.APPS))
            else:
                raise ActionError(f"unknown workflow step {step!r}")
        return {"steps": len(steps), "results": results,
                "attempts": list(self.attempts)}
